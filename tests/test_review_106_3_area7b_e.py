"""ROADMAP-3 106.3, area 7, second part: archives, snapshots, copies and the checks around a merge (report 7C, 2026-12-29)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import contract_check, state_snapshot, suite_restore
from bridgeforge.agent_diff_check import check as agent_diff
from bridgeforge.build_tag import BuildTagError, apply_build_tag, record_current_manifest
from bridgeforge.bytecode.jar_batch import batch_exit
from bridgeforge.campaign_layout import survey_systems
from bridgeforge.cli import main
from bridgeforge.explain_proofs import LedgerError, read_copies, record_copies, record_install
from bridgeforge.fold import fold
from bridgeforge.library_api import _imported_class
from bridgeforge.live.live_trust import audit_shipped, auto_explain_shipped
from bridgeforge.merge_plan import ci_state
from bridgeforge.snapshot_restore import restore_check
from bridgeforge.state_snapshot import snapshot_after_archive, take_snapshot
from bridgeforge.system_reachability import entry_names
from bridgeforge.vendor_plan import copy_plan, vendor_plan
from tests import test_contract_check, test_local_kit
from tests.support import resolved_temp_dir, write_text as _write
from tests import test_suite_health
from tests.test_suite_health import _run

INFO = '{"id":"m","name":"M","version":"1.0","jars":["jars/M.jar"]}'


def _command(*argv: object) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main([str(part) for part in argv])
    return code, out.getvalue()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class BuildTagTests(unittest.TestCase):
    """C1, C14."""

    def test_a_workspace_gets_its_working_copy_tagged_and_the_original_never(self) -> None:
        with resolved_temp_dir() as root:
            for side in ("original", "working"):
                _write(root / "WS" / side / "mod_info.json", INFO)
            manifest = record_current_manifest(root / "WS", manifests_dir=root / "mf")
            recorded = _json(Path(str(manifest["path"])))["mod_dir"]
            apply_build_tag(root / "WS")
            original, working = ((root / "WS" / side / "mod_info.json").read_text(encoding="utf-8") for side in ("original", "working"))
            for refused in (lambda: apply_build_tag(root / "WS" / "original"), lambda: record_current_manifest(root / "WS" / "original", manifests_dir=root / "mf")):
                with self.assertRaisesRegex(BuildTagError, "original/"):
                    refused()
        self.assertEqual(recorded, str(root / "WS" / "working"))
        self.assertEqual(original, INFO)
        self.assertIn("[BF r1]", working)

    def test_a_manifest_of_other_files_is_refused_or_kept_aside_never_lost(self) -> None:
        with resolved_temp_dir() as root:
            mod, options = root / "New" / "working", ["--record-only", "--manifests-dir", root / "mf"]
            _write(mod / "mod_info.json", INFO)
            _write(mod / "data" / "x.csv", "one")
            first = _command("build-tag", mod, *options)
            same = _command("build-tag", mod, *options)
            _write(mod / "data" / "x.csv", "two")
            before = _json(root / "mf" / "m" / "r0.json")
            refused = _command("build-tag", mod, *options)
            after = _json(root / "mf" / "m" / "r0.json")
            forced = _command("build-tag", mod, *options, "--replace-manifest")
            kept = _json(root / "mf" / "m" / "r0.earlier-1.json")
            now = _json(root / "mf" / "m" / "r0.json")
        self.assertEqual((first[0], same[0], refused[0], forced[0]), (0, 0, 2, 0))
        self.assertIn(str(mod), refused[1])
        self.assertEqual(before, after)
        self.assertEqual(kept, before)
        self.assertNotEqual(now["files"], before["files"])
        self.assertIn("r0.earlier-1.json", forced[1])


def _state(root: Path) -> Path:
    _write(root / "Done" / "M" / "ARCHIVE_NOTE.md", "x")
    _write(root / "Done" / "M" / "readme.txt", "y")
    _write(root / "bridgeforge-state" / "a.json", "{}")
    _write(root / "In operation" / "M" / "working" / "mod_info.json", "{}")
    return root


class SnapshotTests(unittest.TestCase):
    """C2, C3."""

    def _take(self, root: Path, base: Path, stamp: str, **options: bool) -> dict:
        return take_snapshot(root, base / "dst", base / "home", quiet=True, stamp=stamp, **options)

    def test_a_run_from_another_folder_is_refused_until_told(self) -> None:
        with resolved_temp_dir() as base:
            data = _state(base / "data")
            self._take(data, base, "1")
            _write(base / "worktree" / "bridgeforge-state" / "target.json", "{}")
            with self.assertRaisesRegex(ValueError, "--new-root"):
                self._take(base / "worktree", base, "2")
            records = sorted(p.name for p in (base / "dst").glob("snapshot-*.json"))
            verdict = restore_check(base / "dst", base / "out", quiet=True)["verdict"]
            meant = self._take(base / "worktree", base, "3", new_root=True)
            with self.assertRaisesRegex(ValueError, "--new-root"):
                self._take(data, base, "4")
        self.assertEqual((records, verdict), (["snapshot-1.json"], "RESTORED_OFFLINE"))
        self.assertIn("Done", meant["gone_sources"])

    def test_a_run_without_the_done_folder_the_snapshot_holds_is_refused(self) -> None:
        with resolved_temp_dir() as base:
            data = _state(base / "data")
            self._take(data, base, "1")
            (data / "Done").rename(base / "elsewhere")
            with self.assertRaisesRegex(ValueError, "no Done/ folder"):
                self._take(data, base, "2")

    def test_the_command_takes_the_data_folder_and_an_archive_names_its_own(self) -> None:
        with resolved_temp_dir() as base:
            data = _state(base / "data")
            _write(data / "bridgeforge-state" / "snapshot.json", json.dumps({"to": str(base / "dst")}))
            with mock.patch.object(state_snapshot, "data_root", return_value=data):
                code, text = _command("state-snapshot", "--to", base / "dst", "--claude-home", base / "home", "--quiet")
            root = _json(next((base / "dst").glob("snapshot-*.json")))["root"]
            note = snapshot_after_archive(data / "Done", base / "home")  # whatever checkout runs it
        self.assertEqual((code, root), (0, str(data)), text)
        self.assertIn("0 error(s)", str(note))

    def test_a_file_missing_from_the_snapshot_fails_the_restore(self) -> None:
        with resolved_temp_dir() as base:
            self._take(_state(base / "data"), base, "1")
            (base / "dst" / "current" / "Done" / "M" / "ARCHIVE_NOTE.md").unlink()
            result = restore_check(base / "dst", base / "out", quiet=True)
            rest = (base / "out" / "Done" / "M" / "readme.txt").is_file()
        self.assertEqual((result["verdict"], result["completeness"]["problems"]), ("FAIL", ["Done: the snapshot recorded 2 file(s) and current/ holds 1"]))
        self.assertTrue(rest)  # what is left is restored all the same

    def test_deleted_files_are_counted_with_and_without_with_deleted(self) -> None:
        with resolved_temp_dir() as base:
            data = _state(base / "data")
            self._take(data, base, "1")
            (data / "Done" / "M" / "readme.txt").unlink()
            self._take(data, base, "2")
            verdicts = [restore_check(base / "dst", base / f"out{wanted}", quiet=True, with_deleted=wanted)["verdict"] for wanted in (False, True)]
        self.assertEqual(verdicts, ["RESTORED_OFFLINE", "RESTORED_OFFLINE"])

    def test_a_folder_that_cannot_be_opened_is_named_and_the_restore_is_not_whole(self) -> None:
        real = os.scandir

        def locked(path):
            if Path(os.fspath(path)).name == "M" and "data" in Path(os.fspath(path)).parts:
                raise PermissionError(13, "Access is denied", str(path))
            return real(path)

        with resolved_temp_dir() as base:
            data = _state(base / "data")
            (data / "In operation" / "M").rename(data / "In operation" / "N")
            _write(data / "Done" / "Other" / "readme.txt", "y")
            with mock.patch("os.scandir", side_effect=locked):
                taken = self._take(data, base, "1")
            result = restore_check(base / "dst", base / "out", quiet=True)
        self.assertEqual((taken["errors"], taken["unlisted"]), ([], ["Done/M"]))
        self.assertEqual((result["verdict"], result["completeness"]["unlisted"]), ("RESTORED_INCOMPLETE", ["Done/M"]))

    def test_a_snapshot_without_counts_says_so(self) -> None:
        with resolved_temp_dir() as base:
            self._take(_state(base / "data"), base, "1")
            record = base / "dst" / "snapshot-1.json"
            _write(record, json.dumps({k: v for k, v in _json(record).items() if k not in ("files", "unlisted")}))
            result = restore_check(base / "dst", base / "out", quiet=True)
        self.assertEqual((result["verdict"], result["completeness"]["status"]), ("RESTORED_OFFLINE", "NOT_RECORDED"))

    def test_a_file_that_became_a_folder_is_kept_as_an_older_version(self) -> None:
        with resolved_temp_dir() as base:
            data = _state(base / "data")
            self._take(data, base, "1")
            (data / "Done" / "M" / "readme.txt").unlink()
            _write(data / "Done" / "M" / "readme.txt" / "deep" / "a.txt", "z")
            second = self._take(data, base, "2")
            old = (base / "dst" / "versions" / "2" / "Done" / "M" / "readme.txt").read_text(encoding="utf-8")
            verdict = restore_check(base / "dst", base / "out", quiet=True)["verdict"]
        self.assertEqual((second["errors"], old, verdict), ([], "y", "RESTORED_OFFLINE"))


def _jar(path: Path, **classes: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in classes.items():
            archive.writestr(f"{name}.class", body)


class PatchedJarTests(unittest.TestCase):
    """C4: the record says a jar was patched once; whether that is the jar there now is read from the jar."""

    def _workspace(self, root: Path, jar: str = "jars/M.jar", **record: object) -> Path:
        ws = root / "WS"
        for side in ("original/M", "working"):
            _write(ws / side / "mod_info.json", INFO)
            _jar(ws / side / jar, A="a", B="b", C="c")
        folder = ws / "scratch" / "jar-patch-2026-10-01"
        _jar(folder / "M.jar.before", A="a", B="b", C="c")
        _write(folder / "PATCH-M.json", json.dumps({"jar": "jars/M.jar", "installed": True, "backup_jar": "C:\\x\\M.jar.before", "classes": [{"class": "A.class"}], **record}))
        return ws

    def _why(self, ws: Path, jar: str = "jars/M.jar") -> str | None:
        return next(row["explained_by"] for row in audit_shipped(ws)["differences"] if row["file"] == jar)

    def test_an_old_record_is_held_against_the_kept_jar(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            jar = ws / "working" / "jars" / "M.jar"
            _jar(jar, A="patched", B="b", C="c")
            proven = audit_shipped(ws)
            _jar(jar, A="patched", B="relinked", C="c")
            more = audit_shipped(ws)
            (ws / "scratch" / "jar-patch-2026-10-01" / "M.jar.before").unlink()
            nothing_kept = audit_shipped(ws)
            _jar(jar, Z="another jar")
            other = audit_shipped(ws)
            auto = auto_explain_shipped(ws)
        self.assertEqual((proven["status"], proven["not_proven_by_content"]), ("PASS", []))
        self.assertIn("only the classes it names differ", proven["differences"][0]["explained_by"])
        for result, said in ((more, "1 file(s) in it changed since that the record does not name: B.class"), (nothing_kept, "is not kept")):
            self.assertEqual((result["status"], result["not_proven_by_content"]), ("PASS", ["jars/M.jar"]))  # as before, and said
            self.assertIn(said, result["differences"][0]["explained_by"])
        self.assertEqual((other["status"], other["unexplained"], auto), ("FAIL", ["jars/M.jar"], {}))

    def test_the_name_alone_and_a_patch_that_was_not_installed_explain_nothing(self) -> None:
        for record, jar in (({}, "jars/libs/M.jar"), ({"installed": False}, "jars/M.jar")):
            with self.subTest(jar), resolved_temp_dir() as root:
                ws = self._workspace(root, jar, **record)
                _jar(ws / "working" / jar, A="patched", B="b", C="c")
                auto = auto_explain_shipped(ws)
                self.assertEqual((auto, audit_shipped(ws)["unexplained"]), ({}, [jar]))

    def test_with_a_recorded_hash_only_the_bytes_an_install_wrote_are_explained(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            jar = ws / "working" / "jars" / "M.jar"
            _jar(jar, A="patched", B="b", C="c")
            record_install(ws, jar, "patch-jar-class", "2026-12-29")
            _jar(jar, A="patched", B="relinked", C="c")
            record_install(ws, jar, "relink", "2026-12-30")
            why = self._why(ws)
            _jar(jar, A="patched", B="by hand", C="c")
            replaced = audit_shipped(ws)["unexplained"]
        self.assertIn("its bytes are those relink installed on 2026-12-30", str(why))
        self.assertEqual(replaced, ["jars/M.jar"])

    def test_every_command_that_writes_a_jar_records_it(self) -> None:
        from bridgeforge.bytecode.jar_patch import install_jar_classes

        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            jar = ws / "working" / "jars" / "M.jar"
            install_jar_classes(ws, jar, {"A.class": b"patched"})
            line = json.loads((ws / "reports" / "jar_installs.jsonl").read_text(encoding="utf-8"))
            why = self._why(ws)
        self.assertEqual((line["jar"], line["by"]), ("jars/M.jar", "patch-jar-class"))
        self.assertIn("installed on", str(why))

    def test_an_automatic_explanation_of_a_jar_ends_with_its_bytes(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, jar="jars/M.jar")
            record = ws / "scratch" / "jar-patch-2026-10-01" / "PATCH-M.json"
            record.rename(record.with_name("x.json"))  # only `audit-explain --auto` reads it
            jar = ws / "working" / "jars" / "M.jar"
            _jar(jar, A="patched", B="b", C="c")
            groups, first = auto_explain_shipped(ws), audit_shipped(ws)["status"]
            _jar(jar, Z="another jar")
            second = audit_shipped(ws)["status"]
        self.assertEqual((len(groups), first, second), (1, "PASS", "FAIL"))


class LedgerTests(unittest.TestCase):
    """C13."""

    def test_a_damaged_copy_ledger_is_never_written_over(self) -> None:
        with resolved_temp_dir() as root:
            damaged = '{"files": {"a.png": {"source":"s","sha256":"1"}},}'
            _write(root / "reports" / "COPIES.json", damaged)
            with self.assertRaisesRegex(LedgerError, "mend it first"):
                record_copies(root, {"b.png": {"source": "q", "sha256": "2"}}, "t")
            self.assertEqual((root / "reports" / "COPIES.json").read_text(encoding="utf-8"), damaged)
            (root / "reports" / "COPIES.json").unlink()
            record_copies(root, {"b.png": {"source": "q", "sha256": "2"}}, "t")
            self.assertEqual(list(read_copies(root)), ["b.png"])


class VendorTests(unittest.TestCase):
    """C5, C6."""

    def _provider(self, root: Path) -> tuple[Path, Path]:
        core, mod = root / "core", root / "provider"
        _write(core / "data" / "config" / "sounds.json", '{"vanilla_fire": {}}')
        _write(core / "data" / "config" / "hull_styles.json", '{"MIDLINE": {}}')
        _write(core / "data" / "config" / "engine_styles.json", '{"MIDLINE": {}}')
        _write(mod / "mod_info.json", '{"id": "p", "name": "P"}')
        _write(mod / "data" / "weapons" / "weapon_data.csv", "name,id\nBeam,my_beam\nPlain,plain\n")
        _write(mod / "data" / "weapons" / "my_beam.wpn", '{"id": "my_beam", "specClass": "beam", "fireSoundOne": "my_beam_fire"}')
        _write(mod / "data" / "weapons" / "plain.wpn", '{"id": "plain", "specClass": "beam", "fireSoundOne": "vanilla_fire"}')
        _write(mod / "data" / "hulls" / "ship_data.csv", "name,id\nShip,my_ship\n")
        _write(mod / "data" / "hulls" / "my_ship.ship", json.dumps({"hullId": "my_ship", "style": "MY_STYLE", "engineSlots": [{"style": "CUSTOM", "styleId": "my_engine"}]}))
        _write(mod / "data" / "config" / "sounds.json", '{"my_beam_fire": {"sounds": [{"file": "sounds/fire.ogg"}]}}')
        _write(mod / "data" / "config" / "hull_styles.json", '{"MY_STYLE": {}}')
        _write(mod / "data" / "config" / "engine_styles.json", '{"my_engine": {}}')
        return mod, core

    def test_shared_sounds_and_styles_are_missing_until_the_target_has_them(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._provider(root)
            target = root / "target"
            _write(target / "mod_info.json", '{"id": "t", "name": "T"}')
            wanted = ["weapon:my_beam", "hull:my_ship"]
            first = vendor_plan(mod, wanted, target=target, vanilla_core=core)
            status = copy_plan(first, target)["status"]
            for name in ("sounds", "hull_styles", "engine_styles"):
                _write(target / "data" / "config" / f"{name}.json", (mod / "data" / "config" / f"{name}.json").read_text(encoding="utf-8"))
            copied = vendor_plan(mod, wanted, target=target, vanilla_core=core)["missing"]
            plain = vendor_plan(mod, ["weapon:plain"], target=target, vanilla_core=core)["missing"]
            gene = vendor_plan(mod, wanted, vanilla_core=core, loaded=True)["missing"]
        self.assertEqual([line.split(":")[0] for line in first["missing"]], ["data/config/engine_styles.json [my_engine]", "data/config/sounds.json [my_beam_fire]",
                                                                             "data/config/hull_styles.json [MY_STYLE]"])
        self.assertEqual(status, "INCOMPLETE")
        self.assertEqual((copied, plain, gene), ([], [], []))

    def _copy(self, root: Path) -> tuple[dict, Path, bytes]:
        mod, core = self._provider(root)
        target = root / "target"
        _write(target / "mod_info.json", '{"id": "t", "name": "T"}')
        _write(root / "policy.json", '{"schema_version": 1, "mods": {}}')
        table = b"name,id\nCaf\xe9,cafe\n"  # Windows-1252, as an author's editor saves it
        (target / "data" / "weapons").mkdir(parents=True)
        (target / "data" / "weapons" / "weapon_data.csv").write_bytes(table)
        return vendor_plan(mod, ["weapon:plain"], target=target, vanilla_core=core), target, table

    def test_a_table_that_is_not_utf8_gets_its_row_and_keeps_its_bytes(self) -> None:
        with resolved_temp_dir() as root:
            plan, target, table = self._copy(root)
            result = copy_plan(plan, target, apply=True, policy_path=root / "policy.json")
            after = (target / "data" / "weapons" / "weapon_data.csv").read_bytes()
        self.assertEqual((result["status"], after), ("APPLIED", table + b"Plain,plain\n"), result)

    def test_a_copy_that_fails_half_way_leaves_the_target_as_it_was(self) -> None:
        from bridgeforge import vendor_plan as module

        real = module.atomic_write_bytes

        def failing(path: Path, data: bytes) -> object:
            if Path(path).suffix == ".csv" and data.endswith(b"Plain,plain\n"):
                raise OSError("disk full")
            return real(path, data)

        with resolved_temp_dir() as root:
            plan, target, table = self._copy(root)
            with mock.patch.object(module, "atomic_write_bytes", side_effect=failing), self.assertRaisesRegex(OSError, "disk full"):
                copy_plan(plan, target, apply=True, policy_path=root / "policy.json")
            left = {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob("*") if p.is_file()}
        self.assertEqual((sorted(left), left["data/weapons/weapon_data.csv"]), (["data/weapons/weapon_data.csv", "mod_info.json"], table))


class TranslateExportTests(unittest.TestCase):
    """C7."""

    def test_a_filled_file_is_never_blanked(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod" / "mod_info.json", INFO)
            _write(root / "mod" / "data" / "strings" / "descriptions.csv", "id,type,text1\na,SHIP,\u4f60\u597d\u4e16\u754c\n")
            out = root / "t.json"
            blank = [_command("translate-export", root / "mod", out)[0] for _ in range(2)]
            filled = _json(out)
            for entry in filled["entries"]:
                entry["translation"] = "Hello world"
            _write(out, json.dumps(filled))
            code, text = _command("translate-export", root / "mod", out)
            kept = _json(out)
        self.assertEqual((blank, code), ([0, 0], 2))
        self.assertIn("1 translation(s)", text)
        self.assertEqual(kept, filled)


def _check(workflow: str, conclusion: str, at: str) -> dict:
    return {"__typename": "CheckRun", "name": "test", "workflowName": workflow, "status": "COMPLETED", "conclusion": conclusion, "startedAt": at}


class MergeChecksTests(unittest.TestCase):
    """C8 to C12."""

    def test_two_workflows_with_a_job_of_one_name_are_two_checks(self) -> None:
        self.assertEqual(ci_state([_check("CI", "FAILURE", "1"), _check("Docs", "SUCCESS", "2")]), ("red", ["CI / test"]))
        self.assertEqual(ci_state([_check("CI", "FAILURE", "1"), _check("CI", "SUCCESS", "2")]), ("green", []))

    def test_a_file_that_was_renamed_and_cut_is_named_and_a_plain_rename_is_not(self) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)

        lines = "".join(f"line {number} of the module\n" for number in range(200))
        with resolved_temp_dir() as repo:
            git("init", "-q", "-b", "main")
            _write(repo / "a.py", lines)
            _write(repo / "same.py", lines.replace("line", "other"))
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            git("checkout", "-q", "-b", "agent")
            (repo / "a.py").unlink()
            _write(repo / "b.py", "".join(lines.splitlines(keepends=True)[:115]))
            (repo / "same.py").rename(repo / "moved.py")
            git("add", "-A")
            git("commit", "-q", "-m", "work")
            result = agent_diff(repo, "agent")
        self.assertEqual((result["deleted"], [(row["path"], row["removed"]) for row in result["shrunk"]]), ([], [("a.py -> b.py", 85)]))

    def test_checks_of_an_older_commit_are_not_healthy(self) -> None:
        helper = test_suite_health.HealthTests()
        behind = helper._health(head="d" * 40)
        self.assertEqual("LOOK", behind["verdict"])
        self.assertIn("the last run was for aaaaaaaa", behind["repos"][0]["rows"][-1]["why"])
        self.assertEqual("HEALTHY", helper._health(head="d" * 40, runs=[_run("schedule")])["verdict"])  # nothing here starts on a push
        self.assertEqual("HEALTHY", helper._health(head="d" * 40, runs=[_run(sha="a" * 40), _run("workflow_dispatch", day="2026-12-28", sha="d" * 40), _run("schedule", sha="d" * 40)])["verdict"])

    def test_a_consumer_whose_tests_were_all_skipped_was_not_checked(self) -> None:
        helper = test_contract_check.ContractCheckTests()
        reader = test_contract_check.READER
        for skipped in (reader.replace("    def test", "    @unittest.skip('no core')\n    def test"), "import unittest\nraise unittest.SkipTest('no core')\n"):
            row = helper._check(reader=skipped)["bridgeforge-gene", "Exxec/SPW"]
            self.assertEqual("NOT_RUN", row["outcome"], row)
        some = reader + "    @unittest.skip('no core')\n    def test_other(self):\n        pass\n"
        row = helper._check(reader=some)["bridgeforge-gene", "Exxec/SPW"]
        self.assertEqual("OK", row["outcome"])
        self.assertIn("1 skipped", row["detail"])

    def test_a_consumer_that_does_not_end_in_time_was_not_checked_and_the_others_were(self) -> None:
        real = contract_check._run

        def slow(command: list, cwd: Path | None = None, given: str = ""):
            if cwd is not None and cwd.name == "RevenantLib" and "git" not in command:
                raise subprocess.TimeoutExpired(command, 600)
            return real(command, cwd, given)

        with mock.patch.object(contract_check, "_run", side_effect=slow):
            rows = test_contract_check.ContractCheckTests()._check()
        self.assertEqual(("NOT_RUN", "OK"), tuple(rows["bridgeforge-gene", repo]["outcome"] for repo in ("Exxec/RevenantLib", "Exxec/SPW")))

    def test_every_folded_file_is_in_the_provenance(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Vacuum" / "mod_info.json", '{"id":"vac","name":"Vacuum","version":"1"}')
            page = root / "RL" / "reports" / "PROVENANCE.md"
            _write(page, "# P\n\n## Origin: Vacuum-Lib\n\n- x\n")
            _write(root / "succ.json", '{"schema_version":1,"successors":[]}')
            first = fold(root / "Vacuum", root / "RL", successors_path=root / "succ.json")
            _write(root / "Vacuum" / "data" / "new.csv", "x")
            second = fold(root / "Vacuum", root / "RL", overwrite=True, successors_path=root / "succ.json")
            again = fold(root / "Vacuum", root / "RL", overwrite=True, successors_path=root / "succ.json")
            text = page.read_text(encoding="utf-8")
        self.assertEqual((first["provenance_written"], second["provenance_written"], again["status"]), (True, True, "NOOP"))
        self.assertEqual([text.count(f"| `{name}` |") for name in ("mod_info.json", "data/new.csv")], [1, 1])
        self.assertIn("## Origin: Vacuum (files added ", text)
        self.assertIn("## Origin: Vacuum", text.splitlines())  # the first fold's own section


class CampaignTests(unittest.TestCase):
    """C15, and the rule commands of system_reachability."""

    def test_a_commented_out_system_is_not_created(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", INFO)
            _write(root / "data" / "scripts" / "G.java", 'package data.scripts;\nclass G { void g(S sector){\n // sector.createStarSystem("Alicerce");\n'
                                                         ' /* sector.createStarSystem("Old"); */\n sector.createStarSystem("Real"); } }')
            self.assertEqual(survey_systems(root), (["Real"], [], False))

    def test_a_command_in_the_mods_own_rule_package_is_an_entry_point(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data" / "config" / "settings.json", '{"ruleCommandPackages": ["org.m.cmd"],}')
            found = entry_names(root, {}, {"org.m.cmd.Spawn", "org.m.other.Spare"})
        self.assertIn("org.m.cmd.Spawn", found)
        self.assertNotIn("org.m.other.Spare", found)


class SmallOnesTests(unittest.TestCase):
    def test_an_archive_that_is_not_safe_to_extract_is_not_exit_0(self) -> None:
        with resolved_temp_dir() as root:
            for name, member in (("bad.zip", "../evil.txt"), ("good.zip", "M/mod_info.json")):
                with zipfile.ZipFile(root / name, "w") as archive:
                    archive.writestr(member, "{}")
            codes = [_command("archive-preflight", root / name)[0] for name in ("bad.zip", "good.zip")]
        self.assertEqual(codes, [1, 0])

    def test_a_changed_reference_and_a_compile_that_could_not_run_are_not_exit_0(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "m" / "mod_info.json", '{"id":"m","name":"M","version":"1"}')
            _command("workspace", root / "m", "--output", root / "ws")
            fine = _command("validate", root / "ws")
            original = root / "ws" / "original-reference" / "mod_info.json"
            original.chmod(0o666)
            _write(original, "{}")
            changed = _command("validate", root / "ws")
            with mock.patch("bridgeforge.cmd_workspace.run_compile", return_value={"status": "UNAVAILABLE", "findings": []}):
                unavailable = _command("compile", root / "ws")
        self.assertEqual((fine[0], changed[0], unavailable[0]), (0, 1, 1), (fine[1], changed[1]))

    def test_a_refused_jar_is_not_exit_0_and_a_dry_run_is(self) -> None:
        for jars, code in (([{"state": "WOULD_RELINK"}, {"state": "PARTIAL"}], 0), ([{"state": "NOT_PATCHED"}], 1), ([{"state": "NOT_PATCHED", "superseded_by": "bytecode"}], 0),
                           ([{"state": "SOURCE_NOT_FAITHFUL"}], 1), ([{"state": "READY", "errors": []}], 0), ([{"state": "REFUSED", "errors": []}], 1)):
            self.assertEqual(batch_exit([{"jars": jars}]), code, jars)
        self.assertEqual(batch_exit([{"state": "ERROR", "error": "x", "jars": []}, {"state": "CLEAN", "jars": []}]), 1)

    def test_the_command_passes_that_exit_code_on(self) -> None:
        refused = {"workspace": "M", "state": "PARTIAL", "classes": 1, "unported": [], "jars": [{"jar": "a.jar", "state": "NOT_PATCHED", "classes": {}, "files": []}], "not_in_any_jar": []}
        with resolved_temp_dir() as root:
            _write(root / "working" / "mod_info.json", INFO)
            _write(root / "core" / "starfarer.api.jar", "")
            for command, function in (("relink", "relink_workspace"), ("port-interfaces", "port_interfaces"), ("patch-jar-sources", "patch_jar_sources")):
                for more in ([], ["--json"]):
                    with self.subTest(command, more=more), mock.patch(f"bridgeforge.bytecode.jar_batch.{function}", return_value=refused):
                        self.assertEqual(_command(command, root, "--vanilla-core", root / "core", *more)[0], 1)

    def test_a_decompiler_plan_of_another_jar_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("A.jar", "B.jar", "tool.exe"):
                _write(root / name, name)
            made = _command("decompiler-review", root / "A.jar", "--output", root / "X", "--adapter", root / "tool.exe", "--adapter-argument", "{input}", "--adapter-argument", "{output}")
            other = _command("decompiler-review", root / "B.jar", "--output", root / "X", "--adapter", root / "tool.exe")
            same = _command("decompiler-review", root / "A.jar", "--output", root / "X", "--adapter", root / "tool.exe")
        self.assertEqual((made[0], other[0], same[0]), (0, 2, 0), made[1] + other[1] + same[1])

    def test_a_report_never_replaces_the_jar_it_is_about(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("a.jar", "b.jar", "r.json"):
                _write(root / name, "bytes")
            for argv in (("bytecode-inspect", root / "a.jar"), ("bytecode-diff", root / "b.jar", "--after", root / "a.jar")):
                with self.subTest(argv[0]):
                    code, text = _command(*argv, "--output", root / "a.jar")
                    self.assertEqual((code, (root / "a.jar").read_text(encoding="utf-8")), (2, "bytes"))
                    self.assertIn("one of the inputs", text)

    def test_an_import_of_an_inner_class_or_a_static_member_is_its_outer_class(self) -> None:
        held = {"org.lib.Outer", "org.lib.Plain"}
        self.assertEqual([_imported_class(name, held) in held for name in ("org.lib.Outer", "org.lib.Outer.Inner", "org.lib.Outer.method", "org.lib.Gone", "org.lib.Gone.Inner", "org.lib.sub.Outer")],
                         [True, True, True, False, False, False])

    def test_a_kit_whose_archive_fails_is_not_published_and_a_rerun_finishes_it(self) -> None:
        with resolved_temp_dir() as root:
            repo, wheel, assets, output = test_local_kit.fixture(root)
            build = test_local_kit.LocalKitTests().build
            with mock.patch.object(zipfile.ZipFile, "write", side_effect=OSError("disk full")), self.assertRaisesRegex(OSError, "disk full"):
                build(repo, wheel, assets, output)
            published = output.exists()
            state = build(repo, wheel, assets, output)["state"]
            left = sorted(path.name for path in output.parent.iterdir())
        self.assertEqual((published, state, left), (False, "LOCAL_TRIAL_KIT_READY", [".portfolio-lock", "kit", "kit.zip"]))

    def test_a_restore_says_that_changed_files_are_not_in_the_record(self) -> None:
        repo = suite_restore.SUITE[0]
        record = {"at": "x", "label": "NOT", "projects": {repo: {"commit": "a" * 40, "changed_files": 3}}}
        self.assertIn("NOT IN THE RECORD: 3 file(s)", suite_restore.render_restore(record, Path("t"), {}, True, []))
        record["projects"][repo]["changed_files"] = 0
        self.assertNotIn("NOT IN THE RECORD", suite_restore.render_restore(record, Path("t"), {}, True, []))

    def test_an_archive_whose_readme_copy_fails_is_still_archived_and_snapshotted(self) -> None:
        prepared = {"gate": {"allowed": True}, "standing_licence": None, "auto_explained": {}}
        archived = {"archive": "Done/M", "files": 1, "licence": "x", "status": "LIVE_VALIDATED", "changed": [], "added": [], "jars_identical": True, "licence_recorded": False,
                    "warnings": [], "allowed_unexplained": None, "note": "n"}
        with mock.patch("bridgeforge.archive.prepare_archive", return_value=prepared), mock.patch("bridgeforge.archive.archive_mod", return_value=dict(archived)), \
                mock.patch("bridgeforge.archive.write_readme_copies", side_effect=OSError("disk full")), \
                mock.patch("bridgeforge.state_snapshot.snapshot_after_archive", return_value="snapshot taken") as snapshot:
            code, text = _command("archive", "WS", "--done", "Done", "--readme-copy")
        self.assertEqual((code, snapshot.call_count), (1, 1))
        self.assertIn("Archived: Done/M", text)
        self.assertIn("disk full", text)


if __name__ == "__main__":
    unittest.main()

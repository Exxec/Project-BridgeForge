"""ROADMAP-3 106.3, area 7, second part: what the second review (report 7E2, 2026-12-29) found left after the first fixes."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.archive import _change_reasons, _unproven_jars
from bridgeforge.bootstrap import bootstrap_mods
from bridgeforge.build_tag import BuildTagError, apply_build_tag, record_current_manifest
from bridgeforge.bytecode.jar_batch import batch_exit
from bridgeforge.cli import main
from bridgeforge.live.live_trust import audit_shipped
from bridgeforge.merge_plan import ci_state
from bridgeforge.snapshot_restore import restore_check
from bridgeforge.state_snapshot import take_snapshot
from bridgeforge.strip_plan import vendor_copy
from bridgeforge.test_plan import TestPlanError, plan_tests
from bridgeforge.vendor_plan import copy_plan, vendor_plan
from tests.support import resolved_temp_dir, write_text as _write
from tests import test_suite_health

INFO = '{"id":"m","name":"M","version":"1.0"}'


def _command(*argv: object) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main([str(part) for part in argv])
    return code, out.getvalue()


class BuildTagTests(unittest.TestCase):
    def test_only_working_is_searched_when_there_is_one(self) -> None:
        for other in ("scratch", "original"):
            with self.subTest(other), resolved_temp_dir() as root:
                _write(root / other / "mod_info.json", INFO)
                _write(root / "working" / "Mod" / "mod_info.json", INFO)
                apply_build_tag(root)
                self.assertEqual((root / other / "mod_info.json").read_text(encoding="utf-8"), INFO)
                self.assertIn("[BF r1]", (root / "working" / "Mod" / "mod_info.json").read_text(encoding="utf-8"))

    def test_a_folder_named_original_far_above_is_not_the_authors_copy(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "original" / "games" / "ws"
            for side in ("original", "working"):
                _write(ws / side / "mod_info.json", INFO)
            apply_build_tag(ws / "working")
            with self.assertRaisesRegex(BuildTagError, "original/"):
                apply_build_tag(ws / "original")
            self.assertIn("[BF r1]", (ws / "working" / "mod_info.json").read_text(encoding="utf-8"))


class SnapshotTests(unittest.TestCase):
    def _data(self, base: Path) -> Path:
        for name in ("Done/A/a.txt", "bridgeforge-state/s.json", "bridgeforge-state/sub/k.txt", "In operation/M/working/mod_info.json"):
            _write(base / "data" / name, "{}")
        return base / "data"

    def _take(self, base: Path, stamp: str, **options: bool) -> dict:
        return take_snapshot(base / "data", base / "dst", base / "home", quiet=True, stamp=stamp, **options)

    def test_a_root_that_lost_a_folder_or_all_of_done_is_refused_until_told(self) -> None:
        for lost, said in (("In operation", "no In operation/"), ("bridgeforge-state", "no bridgeforge-state/"), ("Done", "all would read as deleted")):
            with self.subTest(lost), resolved_temp_dir() as base:
                data = self._data(base)
                self._take(base, "1")
                shutil.rmtree(data / lost)
                if lost == "Done":
                    (data / lost).mkdir()
                with self.assertRaisesRegex(ValueError, said):
                    self._take(base, "2")
                self.assertFalse((base / "dst" / "snapshot-2.json").exists())
                self.assertEqual(self._take(base, "3", new_root=True)["errors"], [])

    def test_older_files_of_a_folder_that_no_longer_opens_are_no_mismatch(self) -> None:
        real = os.scandir

        def locked(path):
            if Path(os.fspath(path)).name == "sub" and "data" in Path(os.fspath(path)).parts:
                raise PermissionError(13, "Access is denied", str(path))
            return real(path)

        with resolved_temp_dir() as base:
            self._data(base)
            self._take(base, "1")
            with mock.patch("os.scandir", side_effect=locked):
                self._take(base, "2")
            result = restore_check(base / "dst", base / "out", quiet=True)
            restored = (base / "out" / "bridgeforge-state" / "sub" / "k.txt").is_file()
            (base / "dst" / "current" / "bridgeforge-state" / "s.json").unlink()
            lost = restore_check(base / "dst", base / "out2", quiet=True)["verdict"]
        self.assertEqual((result["verdict"], result["completeness"]["problems"], restored), ("RESTORED_INCOMPLETE", [], True))
        self.assertEqual(lost, "FAIL")  # a file that is really missing is still noticed


def _jar(path: Path, **classes: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in classes.items():
            archive.writestr(f"{name}.class", body)


class PatchedJarTests(unittest.TestCase):
    def _workspace(self, ws: Path) -> Path:
        for side, body in (("original/M", "a"), ("working", "patched")):
            _write(ws / side / "mod_info.json", INFO)
            _jar(ws / side / "jars" / "M.jar", A=body, B=body)
        return ws

    def _record(self, ws: Path) -> None:
        _write(ws / "scratch" / "jar-patch-2026-10-01" / "PATCH-M.json", json.dumps({"jar": "jars/M.jar", "installed": True, "classes": [{"class": "A.class"}]}))

    def test_an_archive_names_a_jar_that_only_an_older_record_explains(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root / "WS")
            _write(ws / "working" / "reports" / "REVIVAL_REPORT.md", "# R\n")
            self._record(ws)
            told = _unproven_jars(_change_reasons(ws))
            prepared = {"auto_explained": {}, "gate": {"allowed": True, "problems": []}, "standing_licence": "2026-12-29"}
            policy = root / "policy.json"
            _write(policy, json.dumps({"schema_version": 1, "mods": {"m": {"local_only": True, "reason": "test"}}}))
            with mock.patch("bridgeforge.archive.prepare_archive", return_value=prepared):
                code, text = _command("archive", ws, "--done", root / "Done", "--policy", policy)
        self.assertEqual(len(told), 1)
        self.assertEqual(code, 0, text)  # told, not refused
        self.assertIn("jars/M.jar: patch-jar-class jar-patch-2026-10-01 (NOT PROVEN BY CONTENT", text)

    def test_an_automatic_reason_without_the_jars_hash_explains_no_jar(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root / "WS")
            answers = []
            for reason in ("auto-explained: jar patched in place; kept in scratch/jar-patch-2026-10-01/", "rebuilt by hand, checked"):
                _write(ws / "reports" / "SHIPPED_CHANGES.json", json.dumps({"files": {"jars/M.jar": {"reason": reason, "date": "2026-10-01"}}}))
                answers.append(audit_shipped(ws)["unexplained"])
        self.assertEqual(answers, [["jars/M.jar"], []])


class VendorTests(unittest.TestCase):
    def _mods(self, root: Path) -> tuple[Path, Path, Path]:
        provider, target = root / "provider", root / "ws" / "working"
        _write(root / "policy.json", '{"schema_version": 1, "mods": {}}')
        _write(provider / "mod_info.json", '{"id":"p","name":"P"}')
        _write(provider / "data" / "hullmods" / "hull_mods.csv", "name,id,script\nX,my_mod,data.hullmods.MyMod\n")
        _write(provider / "data" / "hullmods" / "MyMod.java", 'package data.hullmods;\npublic class MyMod { void a(){ Global.getSoundPlayer().playSound("my_snd",1f,1f,null,null); } }')
        _write(target / "mod_info.json", '{"id":"t","name":"T"}')
        _write(target / "data" / "hullmods" / "hull_mods.csv", "name,id,script\nY,other,\n")
        (root / "ws" / "original").mkdir()
        return provider, target, root / "policy.json"

    def _tree(self, folder: Path) -> dict[str, bytes]:
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def test_a_single_piece_and_an_older_plan_name_the_shared_sound(self) -> None:
        with resolved_temp_dir() as root:
            provider, target, policy = self._mods(root)
            _write(provider / "data" / "config" / "sounds.json", '{"my_snd": [{"file": "sounds/a.ogg"}]}')
            single = vendor_copy("hullmod", "my_mod", provider, target, policy)
            printed = _command("vendor-copy", "hullmod", "my_mod", provider, target, "--policy", policy)
            plan = vendor_plan(provider, ["hullmod:my_mod"], target=target)
            older = {key: value for key, value in plan.items() if key not in ("missing_shared", "vanilla_core")} | {"missing": []}
            stored = copy_plan(older, target, policy_path=policy)
            _write(target / "data" / "config" / "sounds.json", '{"my_snd": [{"file": "sounds/other.ogg"}]}')
            since = copy_plan(plan, target, policy_path=policy)  # the target has the entry by now
            again = vendor_plan(provider, ["hullmod:my_mod"], target=target)
        self.assertEqual((single["status"], len(single["missing_shared"])), ("PLANNED", 1))
        self.assertEqual(printed[0], 0)
        self.assertIn("MISSING data/config/sounds.json [my_snd]", printed[1])
        self.assertEqual((stored["status"], len(stored["left_out"])), ("INCOMPLETE", 1))
        self.assertEqual((since["status"], since["shared_differ"]), ("PLANNED", ["data/config/sounds.json [my_snd]"]))
        self.assertEqual((again["missing"], again["target_collisions"]), ([], [{"path": "data/config/sounds.json [my_snd]", "identical": False}]))

    def test_a_hull_style_that_nothing_defines_is_missing(self) -> None:
        with resolved_temp_dir() as root:
            provider, target, _policy = self._mods(root)
            _write(root / "core" / "data" / "config" / "hull_styles.json", '{"MIDLINE": {}}')
            _write(provider / "data" / "hulls" / "ship_data.csv", "name,id\nH,h\nK,k\n")
            for ident, style in (("h", "NOSTYLE"), ("k", "MIDLINE")):
                _write(provider / "data" / "hulls" / f"{ident}.ship", json.dumps({"hullId": ident, "style": style, "engineSlots": []}))
            missing = [vendor_plan(provider, [f"hull:{ident}"], target=target, vanilla_core=root / "core")["missing"] for ident in ("h", "k")]
        self.assertEqual(missing, [["hull style NOSTYLE: no hull_styles.json defines it (RC8-49)"], []])

    def test_a_plan_whose_game_folder_is_gone_is_made_again(self) -> None:
        with resolved_temp_dir() as root:
            provider, target, policy = self._mods(root)
            _write(root / "core" / "data" / "config" / "hull_styles.json", '{"MIDLINE": {}}')
            _write(provider / "data" / "hulls" / "ship_data.csv", "name,id\nH,h\n")
            _write(provider / "data" / "hulls" / "h.ship", json.dumps({"hullId": "h", "style": "NOSTYLE", "engineSlots": []}))
            plan = vendor_plan(provider, ["hull:h"], target=target, vanilla_core=root / "core")
            there = copy_plan(plan, target, policy_path=policy)
            gone = copy_plan({**plan, "vanilla_core": str(root / "elsewhere")}, target, apply=True, allow_partial=True, policy_path=policy)
        self.assertIn("MISSING hull style NOSTYLE: no hull_styles.json defines it (RC8-49)", there["left_out"])
        self.assertEqual(gone["status"], "STALE")
        self.assertIn("run vendor-plan again", gone["reason"])

    def test_a_copy_that_cannot_be_finished_or_recorded_leaves_the_target_as_it_was(self) -> None:
        from bridgeforge import vendor_plan as module

        real = module.atomic_write_bytes

        def no_table(path: Path, data: bytes) -> object:
            if Path(path).suffix == ".csv" and b"my_mod" in data:
                raise PermissionError(13, "read-only")
            return real(path, data)

        routes = {"single": lambda p, t, y: vendor_copy("hullmod", "my_mod", p, t, y, True),
                  "plan": lambda p, t, y: copy_plan(vendor_plan(p, ["hullmod:my_mod"], target=t), t, apply=True, policy_path=y)}
        for name, copy in routes.items():
            for fault in (mock.patch.object(module, "atomic_write_bytes", side_effect=no_table),
                          mock.patch("bridgeforge.explain_proofs._write_ledger", side_effect=PermissionError(13, "read-only"))):
                with self.subTest(name), resolved_temp_dir() as root:
                    provider, target, policy = self._mods(root)
                    before = self._tree(root / "ws")
                    with fault, self.assertRaises(PermissionError):
                        copy(provider, target, policy)
                    self.assertEqual(self._tree(root / "ws"), before)
                    self.assertEqual(copy(provider, target, policy)["status"], "APPLIED")

    def test_a_plan_that_names_a_path_outside_the_mod_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            provider, target, policy = self._mods(root)
            _write(root / "evil.txt", "evil")
            plan = vendor_plan(provider, ["hullmod:my_mod"], target=target)
            for entry in ({"what": "file", "path": "../evil.txt"}, {"what": "file", "path": str(root / "evil.txt")}, {"what": "csv-row", "path": "../x.csv [my_mod]"}):
                with self.subTest(entry["path"]):
                    result = copy_plan({**plan, "include": [*plan["include"], entry]}, target, apply=True, policy_path=policy)
                    self.assertEqual(result["status"], "REFUSED")
                    self.assertIn("outside the mod", result["reason"])
            self.assertEqual(sorted(p.name for p in (root / "ws").iterdir()), ["original", "working"])

    def test_no_row_goes_behind_a_quote_that_is_still_open(self) -> None:
        with resolved_temp_dir() as root:
            provider, target, policy = self._mods(root)
            _write(target / "data" / "hullmods" / "hull_mods.csv", 'name,id,script\nY,other,"open\n')
            before = self._tree(root / "ws")
            plan = vendor_plan(provider, ["hullmod:my_mod"], target=target)
            for result in (copy_plan(plan, target, apply=True, policy_path=policy), vendor_copy("hullmod", "my_mod", provider, target, policy, True)):
                self.assertEqual(result["status"], "REFUSED")
                self.assertIn("a quote is still open", result["reason"])
            self.assertEqual(self._tree(root / "ws"), before)


class ManifestTests(unittest.TestCase):
    def test_a_manifest_of_another_workspace_is_named(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("one", "two"):
                _write(root / name / "mod_info.json", INFO)
            record_current_manifest(root / "one", manifests_dir=root / "mf")
            own, other = (plan_tests(root / name, "r0", manifests_dir=root / "mf")["warning"] for name in ("one", "two"))
            code, text = _command("test-plan", root / "two", "--since", "r0", "--manifests-dir", root / "mf")
        self.assertIsNone(own)
        self.assertIn(str(root / "one"), other)
        self.assertEqual(code, 0)
        self.assertIn("WARNING: this manifest was recorded of", text)

    def test_bootstrap_names_the_manifest_it_kept_and_test_plan_reads_it(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod" / "mod_info.json", INFO)
            _write(root / "mod" / "data" / "x.csv", "1")
            _write(root / "core" / "starfarer.api.jar", "")
            record_current_manifest(root / "mod", manifests_dir=root / "mf")
            _write(root / "mod" / "data" / "x.csv", "2")
            options = {"vanilla_core": root / "core", "baselines_dir": root / "bl", "manifests_dir": root / "mf"}
            with mock.patch("bridgeforge.rig.cmd_rig.bootstrap_mods", side_effect=lambda dirs, **_options: bootstrap_mods(dirs, **options)):
                code, text = _command("bootstrap", root / "mod", "--vanilla-core", root / "core")
            again = bootstrap_mods([root / "mod"], **options)["m"]["manifest_earlier"]
            changed = plan_tests(root / "mod", "r0.earlier-1", manifests_dir=root / "mf")["changed_files"]["modified"]
            with self.assertRaises(TestPlanError):
                plan_tests(root / "mod", "r0.earlier-1/../../x", manifests_dir=root / "mf")
        self.assertEqual((code, again, changed), (0, None, ["data/x.csv"]), text)
        self.assertIn("--since r0.earlier-1", text)


class ChecksTests(unittest.TestCase):
    def test_a_clocks_run_at_the_newest_commit_does_not_stand_for_the_push_checks(self) -> None:
        head, old = "d" * 40, "a" * 40
        clock = [test_suite_health._run(sha=old), test_suite_health._run("schedule", sha=head)]
        self.assertEqual("LOOK", test_suite_health.HealthTests()._health(head=head, runs=clock)["verdict"])
        by_hand = [test_suite_health._run(day="2026-12-20", sha=old), test_suite_health._run("workflow_dispatch", day="2026-12-27", sha=head), test_suite_health._run("schedule", sha=head)]
        self.assertEqual("HEALTHY", test_suite_health.HealthTests()._health(head=head, runs=by_hand)["verdict"])  # the clock's later run decides, the one by hand still ran

    def test_two_runs_of_one_workflow_on_a_commit_are_two_checks(self) -> None:
        def check(run: int, conclusion: str, at: str) -> dict:
            return {"__typename": "CheckRun", "name": "test", "workflowName": "CI", "status": "COMPLETED", "conclusion": conclusion, "startedAt": at,
                    "detailsUrl": f"https://github.com/o/r/actions/runs/{run}/job/{run}{at}"}

        self.assertEqual(ci_state([check(1, "FAILURE", "1"), check(2, "SUCCESS", "2")]), ("red", ["test"]))
        self.assertEqual(ci_state([check(1, "FAILURE", "1"), check(1, "SUCCESS", "2")]), ("green", []))  # the same run, tried again
        self.assertEqual(ci_state([check(1, "CANCELLED", "1"), check(2, "SUCCESS", "2")]), ("green", []))
        self.assertEqual(ci_state([check(1, "SUCCESS", "1"), check(2, "CANCELLED", "2")]), ("red", ["test"]))

    def test_a_refused_class_is_exit_1_and_work_for_a_person_is_not(self) -> None:
        for row, code in (({"state": "PARTIAL", "jars": [{"state": "PARTIAL", "refused": [{"class": "A"}]}]}, 1), ({"jars": [], "unported": [{"class": "A"}]}, 1),
                          ({"jars": [{"state": "NOT_PATCHED"}]}, 1), ({"state": "NEEDS_PORT", "jars": []}, 0),
                          ({"state": "PARTIAL", "jars": [{"state": "PARTIAL", "refused": []}]}, 0)):
            self.assertEqual(batch_exit([row]), code, row)


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, area 7: what a release, a mass test and the audits over several mods say about what they did not look at."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import mass_test, mod_changelog
from bridgeforge.bytecode import java_matrix
from bridgeforge.build_tag import apply_build_tag
from bridgeforge.compat_sets import _rig_game_version, install_compat_set
from bridgeforge.content_parity import audit_shipped, mod_id_of, render_markdown
from bridgeforge.cross_mod import analyze_mod_set
from bridgeforge.gates import _state_matches
from bridgeforge.models import TargetProfile
from bridgeforge.release import release_mod
from bridgeforge.validate import validate_workspace
from bridgeforge.workspace import create_workspace
from tests.bound_runs import make_rig
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_mass_test import VARIANTS, _archive, _row
from tests.test_release import _clean_fixture_mod, _write_empty_baseline

INFO = '{"id": "m", "version": "1"}'


class ContentParityTests(unittest.TestCase):
    def _audit(self, root: Path, original: dict[str, str], shipped: dict[str, str]) -> dict:
        for base, files in ((root / "original" / "M", original), (root / "ship", shipped)):
            for name, body in {"mod_info.json": INFO, **files}.items():
                _write(base / name, body)
        return audit_shipped(root / "ship", root / "original", name="M")

    def test_lost_graphics_and_sounds_are_review_and_named(self) -> None:
        with resolved_temp_dir() as root:
            row = self._audit(root, {"data/a.txt": "a", "graphics/a.png": "1", "sounds/b.ogg": "22"}, {"data/a.txt": "a"})
        self.assertEqual((row["verdict"], row["asset_missing"]), ("REVIEW", ["graphics/a.png", "sounds/b.ogg"]))
        text = render_markdown({"mods": [row], "counts": {}})
        self.assertIn("graphics/sounds gone: 2 (graphics/a.png; sounds/b.ogg)", text)

    def test_litter_a_moved_file_and_a_recorded_removal_are_no_loss(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "ship" / "reports" / "REMOVALS.json", json.dumps({"schema": 1, "removals": [
                {"category": "files", "item": "sounds/gone.ogg", "reason": "silent", "source": "owner", "date": "2026-12-01"}]}))
            row = self._audit(root, {"data/a.txt": "a", "graphics/art.psd": "1", "graphics/a.png": "333", "sounds/gone.ogg": "22"},
                              {"data/a.txt": "a", "graphics/new/a.png": "333"})
        self.assertEqual((row["asset_missing"], row["notes"]), ([], []))
        self.assertEqual(row["verdict"], "CLEAN")
        self.assertEqual(row["asset_deficit"]["graphics"], 1)

    def _with_jars(self, root: Path, original: bytes | None, shipped: bytes | None) -> dict:
        for base, body in (("original/M", original), ("ship", shipped)):
            _write(root / base / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            (root / base / "jars").mkdir()
            if body is not None:
                (root / base / "jars" / "m.jar").write_bytes(body)
        _write(root / "original" / "M" / "data" / "scripts" / "Src.java", "package data.scripts; class Src {}")
        return audit_shipped(root / "ship", root / "original", name="M")

    def test_classes_of_a_jar_that_cannot_be_read_are_not_called_lost(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as jar:
            jar.writestr("data/scripts/Src.class", b"x")
            jar.writestr("a/Kept.class", b"x")
        good = buffer.getvalue()
        for original, shipped, verdict, note in ((good, b"torn", "UNDETERMINED", "shipped jars/m.jar"), (b"torn", good, "UNDETERMINED", "original jars/m.jar"),
                                                 (good, good, "REVIEW", ""), (good, None, "LOSS_SUSPECTED", "")):
            with self.subTest(verdict=verdict, note=note), resolved_temp_dir() as root:
                row = self._with_jars(root, original, shipped)
                self.assertEqual(row["verdict"], verdict)
                self.assertIn(note, " ".join(row["notes"]))
                self.assertEqual(bool(row["notes"]), bool(note))
                if note:
                    self.assertEqual((row["missing"], row["unexplained"]), ([], {}))

    def test_the_id_is_the_mods_own_when_its_dependencies_come_first(self) -> None:
        self.assertEqual(mod_id_of(b'\xef\xbb\xbf{"dependencies":[{"id":"lw_lazylib"}], # c\n"id":"own",}'), "own")
        self.assertEqual(mod_id_of(b'{{{ "id" : "torn"'), "torn")

    def test_a_mod_of_a_pack_without_an_original_is_never_clean(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "original" / "M" / "mod_info.json", INFO)
            _write(root / "ship" / "M" / "mod_info.json", INFO)
            self.assertEqual(audit_shipped(root / "ship", root / "original", name="P")["verdict"], "CLEAN")
            _write(root / "ship" / "N" / "mod_info.json", '{"id": "n"}')
            row = audit_shipped(root / "ship", root / "original", name="P")
        self.assertEqual((row["verdict"], row["notes"]), ("UNDETERMINED", ["N (n): no original with its id, not compared"]))


class ReleaseTests(unittest.TestCase):
    def _release(self, root: Path, policy: dict | None = None, info: str | None = None, **kwargs) -> dict:
        mod = root / "mod"
        _clean_fixture_mod(mod)
        if info:
            _write(mod / "mod_info.json", info)
        _write_empty_baseline(root / "baseline.json")
        apply_build_tag(mod, record_manifest=False)
        _write(root / "policy.json", json.dumps({"mods": policy or {}, "default": {"local_only": False}}))
        return release_mod(mod, original=mod / "jars" / "fixture.jar", baseline=root / "baseline.json", out_dir=root / "out", policy_path=root / "policy.json", **kwargs)

    def test_a_local_only_path_in_the_release_blocks_it(self) -> None:
        entry = {"local_only": False, "reason": "free", "paths": [{"prefix": "sounds", "local_only": True, "reason": "another author's"}]}
        with resolved_temp_dir() as root:
            self.assertEqual(self._release(root, {"fixture_mod": entry})["gates"]["licence"]["status"], "PASS")  # it holds no such file
            _write(root / "mod" / "sounds" / "a.ogg", "x")
            gate = self._release(root, {"fixture_mod": entry})
        self.assertIn("licence", gate["blocking_gates"])
        self.assertEqual(gate["gates"]["licence"]["reason"], "1 file(s) are local-only: sounds/a.ogg under sounds (another author's)")

    def test_a_jar_listed_in_another_case_is_shipped(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod" / "jars" / "old.JAR", "left over")
            result = self._release(root, info='{"id":"fixture_mod","name":"F","version":"1.0","jars":["./Jars//Fixture.jar"]}')
        self.assertEqual(result["excluded_unlisted_jars"], ["jars/old.JAR"])

    def test_a_scan_without_a_core_is_review_and_the_note_says_so(self) -> None:
        with resolved_temp_dir() as root:
            result = self._release(root, apply=True)
            note = Path(result["release_note"]).read_text(encoding="utf-8")
        self.assertEqual((result["status"], result["gates"]["scan"]["status"]), ("RELEASED", "REVIEW"))
        self.assertIn("scanned without --vanilla-core", note)

    def test_new_unknown_findings_are_named_by_the_scan_gate(self) -> None:
        from bridgeforge import release

        with resolved_temp_dir() as root:
            _write_empty_baseline(root / "baseline.json")
            finding = mock.Mock(id="unreadable-thing", classification="UNKNOWN")
            with mock.patch.object(release, "scan_mod", return_value=mock.Mock(findings=[finding])), \
                 mock.patch.object(release, "split_by_baseline", return_value=([finding], 0)):
                gate = release._scan_gate(root, root / "baseline.json", root / "core")[0]
        self.assertEqual((gate["status"], gate["new_unknown_count"], gate["reason"]), ("REVIEW", 1, "1 new UNKNOWN finding(s): unreadable-thing"))


class MassTestTests(unittest.TestCase):
    def test_a_flat_archive_is_a_target_and_what_is_left_out_is_named(self) -> None:
        with resolved_temp_dir() as root:
            _archive(root, "Alpha", "alpha")
            _write(root / "Flat" / "mod_info.json", '{"id": "flat", "version": "2"}')
            _write(root / "Flat" / "original" / "Flat" / "mod_info.json", '{"id": "flat"}')
            _write(root / "Empty" / "note.txt", "x")
            _write(root / "Broken" / "mod_info.json", "{")
            _write(root / "Pack" / "One" / "mod_info.json", '{"id": "one"}')
            _write(root / "Pack" / "Two" / "mod_info.json", '{"id": "two"}')
            targets, left_out = mass_test.survey(root)
            self.assertEqual([t["id"] for t in targets], ["alpha", "flat", "one"])
            self.assertEqual(targets[1]["folder"], str(root / "Flat"))
            self.assertEqual({row["name"]: row["reason"] for row in left_out},
                             {"Broken": "mod_info.json is unreadable or names no id", "Empty": "no mod_info.json",
                              "Pack": "several mod folders: only One is tested, not Two"})
            self.assertEqual(mass_test.survey(root, ["Nope"])[1], [{"name": "Nope", "reason": "no such archive"}])

    def _run(self, root: Path, calls: list, fail_at: str | None = None, rate: float = 1.0, statuses: list[str] | None = None) -> dict:
        def fake(rig, mods, variants, **kwargs):
            if fail_at in mods:
                raise KeyboardInterrupt
            calls.append(mods)
            rows = [_row(v["id"], rate) for v in variants]
            return {"matrix": [{**row, "statuses": statuses} for row in rows] if statuses else rows}

        targets, left_out = mass_test.survey(root / "Done")
        with mock.patch.object(java_matrix, "run_java_matrix", fake), contextlib.redirect_stderr(io.StringIO()):
            return mass_test.run_mass(root / "rig", targets, VARIANTS, {}, root / "out", left_out=left_out)

    def test_a_resumed_run_tests_a_mod_again_that_changed_since(self) -> None:
        for change in (False, True):
            with self.subTest(change=change), resolved_temp_dir() as root:
                for name in ("Alpha", "Beta"):
                    _archive(root / "Done", name, name.lower())
                calls: list = []
                with self.assertRaises(KeyboardInterrupt):
                    self._run(root, calls, fail_at="beta")
                if change:
                    _write(root / "Done" / "Alpha" / "Alpha" / "data" / "new.txt", "changed")
                result = self._run(root, calls)
                self.assertEqual(calls, [["alpha"], ["alpha"], ["beta"]] if change else [["alpha"], ["beta"]])
                self.assertNotIn("state", result["mods"][0])
                self.assertIn("Coverage: 2 mod(s) looked at, 0 beyond --limit, 0 left out.", (root / "out" / "MASS_TEST.md").read_text(encoding="utf-8"))

    def test_a_refused_boot_is_not_a_failing_mod(self) -> None:
        with resolved_temp_dir() as root:
            _archive(root / "Done", "Alpha", "alpha")
            result = self._run(root, [], rate=0.0, statuses=["REFUSED"])
            self.assertEqual(result["mods"][0]["verdict"], "REFUSED")
            self.assertIn("- Alpha: REFUSED", (root / "out" / "MASS_TEST.md").read_text(encoding="utf-8"))

    def test_a_known_failing_launcher_has_no_vote_and_a_variant_that_never_ran_is_no_pass(self) -> None:
        known = {**_row("k", 0.0), "pass_rate": None, "statuses": ["KNOWN_FAIL"]}
        self.assertEqual(mass_test.classify([_row("a", 1.0), known]), "ALL_PASS")  # java_matrix._verdict: the launcher fails there, not the mod
        self.assertEqual(mass_test.classify([_row("a", 1.0), {**known, "statuses": []}]), "NOT_RUN")
        self.assertEqual(mass_test.classify([known]), "NOT_RUN")


class CrossModTests(unittest.TestCase):
    def test_two_working_copies_are_two_mods(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("Alpha", "Beta"):
                _write(root / name / "working" / "mod_info.json", json.dumps({"id": name.lower()}))
                _write(root / name / "working" / "data" / "scripts" / "Shared.java", "package data.scripts;\npublic class Shared {}\n")
            both = [root / "Alpha" / "working", root / "Beta" / "working"]
            report = analyze_mod_set(both, TargetProfile())
            self.assertEqual([node["mod"] for node in report["mods"]], ["Alpha/working", "Beta/working"])
            self.assertEqual(report["duplicate_class_ownership"], [{"class": "data.scripts.Shared", "owners": ["Alpha/working", "Beta/working"]}])
            with self.assertRaisesRegex(ValueError, "name several selected directories: working"):
                analyze_mod_set(both, TargetProfile(), {"working": "x"})
            self.assertEqual([node["mod"] for node in analyze_mod_set(both[:1], TargetProfile())["mods"]], ["working"])


class SmallOnesTests(unittest.TestCase):
    def test_the_rig_version_is_the_cores_own_and_an_older_base_version_warns(self) -> None:
        with resolved_temp_dir() as root:
            rig = make_rig(root, core_build="0.98.5a-RC10")
            _write(root / "sets.json", json.dumps({"schema_version": 1, "sets": {"s": {"mods": {"old": {"role": "lib"}, "new": {"role": "lib"}}}}}))
            _write(root / "source" / "Old" / "mod_info.json", '{"id": "old", "gameVersion": "0.98a-RC8"}')
            _write(root / "source" / "New" / "mod_info.json", '{"id": "new", "gameVersion": "0.98.5a-RC3"}')
            result = install_compat_set("s", rig, root / "source", root / "sets.json", dry_run=True)
            self.assertEqual(result["rig_game_version"], "0.98.5a-RC10")
            self.assertEqual([w.split(":")[0] for w in result["warnings"]], ["old"])
            _write(root / "bare" / "mods" / "M" / "mod_info.json", '{"id": "m", "gameVersion": "0.98.5a-RC9"}')
            self.assertEqual(_rig_game_version(root / "bare"), "0.98.5a-RC9")

    def test_a_compile_of_sources_edited_since_is_stale(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "source" / "mod_info.json", '{"id": "fixture", "gameVersion": "0.98"}')
            _write(root / "source" / "src" / "First.java", "class First {}")
            workspace = create_workspace(root / "source", root / "workspace")
            source, result = workspace / "working-copy" / "src" / "First.java", workspace / "build-result.json"
            result.write_text(json.dumps({"success": True, "command": [str(source)]}), encoding="utf-8")
            os.utime(source, (1_000, 1_000))
            self.assertEqual(validate_workspace(workspace, TargetProfile("0.98", 17))["compile_validation"]["status"], "PASS")
            os.utime(source, (4_000_000_000, 4_000_000_000))
            found = validate_workspace(workspace, TargetProfile("0.98", 17))["compile_validation"]
            self.assertEqual((found["status"], "src/First.java" in found["reason"]), ("STALE", True))
            self.assertIn("compile again", (workspace / "VALIDATION_REPORT.md").read_text(encoding="utf-8"))

    def test_a_gate_state_is_a_word_of_its_own(self) -> None:
        for line in ("Status: PASS", "it passed on 2026-10-01", "**PASS** (R1)", "gate_a: Pass."):
            self.assertTrue(_state_matches(line, "PASS"), line)
        for line in ("bypass", "NOT PASSED", "no pass yet", "compass"):
            self.assertFalse(_state_matches(line, "PASS"), line)
        self.assertTrue(_state_matches("IMPLEMENTED, LIVE PENDING: x", "LIVE_PENDING"))
        self.assertTrue(_state_matches("NOT TESTED", "NOT_TESTED"))

    def test_a_changelog_fragment_nobody_reads_is_named(self) -> None:
        from bridgeforge.release_notes import run_cli

        with resolved_temp_dir() as root:
            path = root / "MOD_CHANGELOG.md"
            mod_changelog.add_entry("Radar", "Fixed.", day="2026-10-01", path=path)
            folder = mod_changelog.fragments_dir(path)
            _write(folder / "2026-10-01-prose.md", "Fixed the ring.")
            _write(folder / "undated.md", "- **Radar**: fixed")
            _write(folder / "README.md", "about")
            self.assertEqual([p.name for p in mod_changelog.unusable_fragments(path)], ["2026-10-01-prose.md", "undated.md"])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                run_cli(mock.Mock(root=root, check=True, action=None, json=False))
        self.assertIn("no reader shows it: mod-changelog.d/undated.md", out.getvalue())


if __name__ == "__main__":
    unittest.main()

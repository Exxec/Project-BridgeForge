"""Review 106.3, the root files, seventh batch (2026-12-31): each test is the case in which the fault did harm."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge import check_impact as ci, mass_test, measured_run as mr
from bridgeforge.battle_variants import shape_problems
from bridgeforge.behavior_discovery import build_archaeology
from bridgeforge.bytecode import java_matrix
from bridgeforge.cli import main
from bridgeforge.decision import apply_draft
from bridgeforge.jar_call_rewrites import mod_made_before
from bridgeforge.loose_script_names import asked_by_place
from bridgeforge.models import Finding
from bridgeforge.release import release_mod
from bridgeforge.revive_version import _declared_game_version, wildcard_target_refusal
from bridgeforge.runtime import create_runtime_profile, run_runtime_smoke
from bridgeforge.scan import scan_registry
from bridgeforge.build_tag import apply_build_tag, record_build_manifest
from bridgeforge.test_plan import plan_tests
from bridgeforge.workspace import create_workspace
from tests import test_measured_run as measured, test_release as releases, test_mass_test as masses
from tests.support import resolved_temp_dir, stub_core, write_text as _write

FINDING = "loose-script-compile-error"


class _InTemp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())


class CheckImpactTests(_InTemp):
    def _workspace(self, name: str, before: int, roots: list[str] | None = None) -> Path:
        _write(self.root / name / "working" / "mod_info.json", '{"id": "m"}')
        packet = {"findings": [{"id": FINDING}] * before, "provider_roots": roots or []}
        _write(self.root / name / "reports" / "escalations" / f"{FINDING}--mod.json", json.dumps(packet))
        return self.root / name

    def _run(self, found: list[str], core: Path | None, **options) -> tuple[dict, mock.Mock]:
        with mock.patch("bridgeforge.revive._scan", return_value=[{"id": one} for one in found]) as scan:
            return ci.check_impact(self.root, FINDING, vanilla_core=core, quiet=True, **options), scan

    def test_a_workspace_is_scanned_as_revive_scanned_it(self) -> None:
        library = self.root / "_libraries"
        library.mkdir()
        self._workspace("A", 1, [str(library)])
        core = stub_core(self.root / "_core")
        result, scan = self._run([FINDING], core)
        self.assertEqual(result["counts"], {"UNCHANGED": 1})  # a plain scan runs no compile check and said CLEARED
        self.assertEqual((scan.call_args.args[1], scan.call_args.kwargs), (core, {"provider_roots": [library], "record_settings": False}))

    def test_a_check_that_did_not_run_clears_nothing(self) -> None:
        self._workspace("A", 1)
        row = self._run([], None)[0]["mods"][0]
        self.assertEqual(row["verdict"], "NOT_CHECKED")
        self.assertIn("--vanilla-core", row["why"])
        core = stub_core(self.root / "_core")
        self.assertEqual(self._run(["loose-script-compile-unavailable"], core)[0]["counts"], {"NOT_CHECKED": 1})
        self.assertEqual(self._run([], core)[0]["counts"], {"CLEARED": 1})
        with mock.patch("bridgeforge.revive._scan", return_value=[]), redirect_stdout(StringIO()) as out:
            main(["check-impact", FINDING, str(self.root), "--quiet"])
        self.assertIn("NOT_CHECKED A: scanned without --vanilla-core", out.getvalue())

    def test_more_than_before_is_told(self) -> None:
        self._workspace("A", 2)
        with mock.patch("bridgeforge.revive._scan", return_value=[{"id": FINDING}] * 9), redirect_stdout(StringIO()) as out:
            main(["check-impact", FINDING, str(self.root), "--quiet", "--vanilla-core", str(stub_core(self.root / "_core"))])
        self.assertIn("INCREASED A (2 -> 9)", out.getvalue())

    def _cut_off_at_b(self) -> list[str]:
        """The workspaces a second run scans after a first that stopped at B."""
        seen: list[str] = []

        def scan(working: Path) -> list:
            seen.append(working.parent.name)
            if len(seen) == 2:
                raise KeyboardInterrupt
            return [SimpleNamespace(id=FINDING)]

        for name in "AB":
            self._workspace(name, 1)
        with self.assertRaises(KeyboardInterrupt):
            ci.check_impact(self.root, FINDING, quiet=True, scan=scan)
        return seen

    def test_a_resumed_run_keeps_only_what_the_same_scanner_said(self) -> None:
        seen = self._cut_off_at_b()
        ci.check_impact(self.root, FINDING, quiet=True, scan=lambda working: seen.append(working.parent.name) or [])
        self.assertEqual(seen, ["A", "B", "B"])
        seen = self._cut_off_at_b()
        with mock.patch.object(scan_registry, "scanner_identity", return_value="another"):
            ci.check_impact(self.root, FINDING, quiet=True, scan=lambda working: seen.append(working.parent.name) or [])
        self.assertEqual(seen, ["A", "B", "A", "B"])

    def test_a_workspace_that_could_not_be_read_is_tried_again(self) -> None:
        for name in "AB":
            self._workspace(name, 1)

        def locked(working: Path) -> list:
            if working.parent.name == "A":
                raise PermissionError(5, "Access is denied")
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            ci.check_impact(self.root, FINDING, quiet=True, scan=locked)
        self.assertEqual(ci.check_impact(self.root, FINDING, quiet=True, scan=lambda _working: [])["counts"], {"CLEARED": 2})


class RuntimeSmokeTests(_InTemp):
    def _profile(self, code: str, *, log: str | None = "runtime.log", markers: list[str] | None = None, timeout: int = 20, program: Path | None = None) -> None:
        if not (self.root / "ws").is_dir():
            (self.root / "source").mkdir()
            create_workspace(self.root / "source", self.root / "ws")
        create_runtime_profile(self.root / "ws", program or Path(sys.executable), ["-c", code] if program is None else [], self.root, timeout, log, markers,
                               ["campaign-load"], {"campaign-load": markers} if markers else None)

    def _smoke(self) -> dict:
        with mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            return run_runtime_smoke(self.root / "ws", execute=True)

    def test_the_log_of_an_earlier_run_passes_nothing(self) -> None:
        log = self.root / "runtime.log"
        _write(log, "READY from last week\n")
        self._profile("pass", markers=["READY"])
        result = self._smoke()
        self.assertEqual((result["status"], result["scenario_validation"]["campaign-load"]["status"]), ("FAILED", "FAILED"))
        self.assertIn("wrote nothing", result["log_validation"]["reason"])
        self._profile("open('runtime.log', 'a').write('started')", markers=["READY"])
        self.assertEqual(self._smoke()["status"], "FAILED")  # it wrote, but not that
        self._profile("open('runtime.log', 'a').write('READY')", markers=["READY"])
        self.assertEqual(self._smoke()["status"], "PASS")

    def test_markers_need_a_log(self) -> None:
        with self.assertRaisesRegex(ValueError, "looked for in a log file"):
            self._profile("pass", log=None, markers=["READY"])
        self._profile("pass", log=None)
        self.assertEqual(self._smoke()["status"], "PASS")
        path = self.root / "ws" / "runtime-profile.json"
        _write(path, json.dumps({**json.loads(path.read_text(encoding="utf-8")), "required_markers": ["READY"]}))
        self.assertEqual(self._smoke()["log_validation"]["reason"], "the profile names no log to look in")

    def test_output_that_is_not_utf_8_is_kept(self) -> None:
        self._profile("import sys; sys.stdout.buffer.write(b'caf\\xe9')", log=None)
        self.assertEqual(self._smoke()["stdout"], "caf\ufffd")

    @unittest.skipUnless(sys.platform == "win32", "a .bat")
    def test_a_timeout_ends_what_a_launcher_started(self) -> None:
        launcher, late = self.root / "run.bat", self.root / "late.txt"
        _write(launcher, f"@\"{sys.executable}\" -c \"import time; print('up', flush=True); time.sleep(12); open(r'{late}', 'w')\"\r\n")
        self._profile("", log=None, timeout=3, program=launcher)
        began = time.monotonic()
        result = self._smoke()
        self.assertEqual((result["status"], result["stdout"].strip()), ("TIMED_OUT", "up"))
        self.assertLess(time.monotonic() - began, 10)
        time.sleep(max(0.0, 13 - (time.monotonic() - began)))
        self.assertFalse(late.exists())


class DeclaredVersionTests(_InTemp):
    def _mod(self, folder: str, mod_id: str, version: str) -> None:
        _write(self.root / "ws" / folder / "mod_info.json", json.dumps({"id": mod_id, "gameVersion": version}))

    def test_the_version_is_the_authors_whatever_the_original_looks_like(self) -> None:
        self._mod("working", "worlds", "0.98.5a-RC10")
        self.assertEqual(_declared_game_version(self.root / "ws"), "0.98.5a-RC10")
        self._mod("original/Pack/Core", "core", "0.95a")
        self._mod("original/Pack/Worlds", "worlds", "0.97a")
        self.assertEqual(_declared_game_version(self.root / "ws"), "0.97a")  # not the other mod's
        self._mod("original", "worlds", "0.9.1a")  # unpacked straight into original/
        self.assertEqual(_declared_game_version(self.root / "ws"), "0.9.1a")
        self.assertTrue(mod_made_before(self.root / "ws" / "working", "0.95a"))

    def test_only_an_exact_version_is_written(self) -> None:
        for target in ("0.98.x", "0.98x", "0.98.5a-RCx", "0.98.*", "latest"):
            self.assertIn("wildcard", str(wildcard_target_refusal("mod-info-game-version-inexact", target)), target)
        for target in ("0.98.5a-RC10", "0.98a", "0.95.1a-RC6", "0.62a", "0.7.2a"):
            self.assertIsNone(wildcard_target_refusal("mod-info-game-version-inexact", target), target)


class SuitePartsTests(_InTemp):
    PARTS = """import pathlib, subprocess, sys, time
part = sys.argv[sys.argv.index("--shard") + 1].partition("/")[0]
subprocess.Popen([sys.executable, "-c", "import pathlib, time\\nfor n in range(200):\\n    pathlib.Path('child.txt').write_text(str(n))\\n    time.sleep(0.1)"])
while not pathlib.Path("child.txt").is_file():
    time.sleep(0.05)
if len(sys.argv) > 3 and pathlib.Path("wait").is_file():
    time.sleep(60)
print("Ran 1 test in 1s\\n\\nOK")
"""

    def _still_written(self) -> bool:
        time.sleep(0.5)
        first = (self.root / "child.txt").read_text(encoding="utf-8")
        time.sleep(0.6)
        return first != (self.root / "child.txt").read_text(encoding="utf-8")

    def test_what_a_part_started_ends_with_it(self) -> None:
        from bridgeforge.suite_jobs import run_in_parts
        from bridgeforge.test_guard import parse_unittest_output

        _write(self.root / "tests" / "run_partitioned.py", self.PARTS)
        with redirect_stdout(StringIO()):
            run_in_parts(self.root, 1, parse_unittest_output)
        self.assertFalse(self._still_written())

    @unittest.skipUnless(sys.platform == "win32", "a Windows job object")
    def test_no_part_goes_on_when_the_suite_is_killed(self) -> None:
        _write(self.root / "tests" / "run_partitioned.py", self.PARTS)
        _write(self.root / "wait", "")
        code = "import sys; from pathlib import Path; from bridgeforge.suite_jobs import run_in_parts; run_in_parts(Path(sys.argv[1]), 1, None)"
        suite = subprocess.Popen([sys.executable, "-c", code, str(self.root)], cwd=Path(__file__).resolve().parent.parent)
        try:
            deadline = time.monotonic() + 30
            while not (self.root / "child.txt").is_file() and time.monotonic() < deadline:
                time.sleep(0.1)
        finally:
            suite.kill()
            suite.wait()
        self.assertFalse(self._still_written())


class OneCaseTests(_InTemp):
    def test_a_mod_is_not_credited_with_a_java_it_never_ran_on(self) -> None:
        for name in ("Alpha", "Beta"):
            masses._archive(self.root, name, name.lower())
        targets, booted = mass_test.collect_targets(self.root), []

        def boot(_rig, mods, variants, **_options) -> dict:
            booted.append((mods[0], [one["id"] for one in variants]))
            if len(booted) == 2:
                raise KeyboardInterrupt
            return {"matrix": [masses._row(one["id"], 1.0) for one in variants]}

        providers = {one["id"]: Path(one["folder"]) for one in targets}
        with mock.patch.object(java_matrix, "run_java_matrix", boot), redirect_stderr(StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                mass_test.run_mass(self.root, targets, masses.VARIANTS[:1], providers, self.root / "out", screen=False)
            result = mass_test.run_mass(self.root, targets, masses.VARIANTS[:2], providers, self.root / "out", screen=False)
        self.assertEqual({len(row["matrix"]) for row in result["mods"]}, {2})

    def test_a_longer_class_name_does_not_ask_for_a_script(self) -> None:
        script = self.root / "data" / "scripts" / "Foo.java"
        _write(script, "package old; class Foo {}")
        _write(self.root / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
        name = "data.scripts.Foo"
        for text, asked in ((name + "Bar", set()), (name, {script}), (name + ";" + "x" * 48, {script})):  # the last: its length ends in a byte that is a letter
            releases._write_jar(self.root / "jars" / "m.jar", {"p/A.class": releases._build_minimal_class(text)})
            self.assertEqual(asked_by_place(self.root, [script]), asked, text)
        broken = b"\xca\xfe\xba\xbe\x00\x00\x00\x3d\x00\x09\x01\x00\x10" + name.encode()
        releases._write_jar(self.root / "jars" / "m.jar", {"p/A.class": broken})
        self.assertEqual(asked_by_place(self.root, [script]), {script})  # unreadable: it may ask

    def test_a_log_of_another_run_gives_no_figures(self) -> None:
        log = measured._played(self.root, measured.LAUNCH + measured.DAYS)
        own = json.loads(log.with_name("PERF-1.manifest.json").read_text(encoding="utf-8"))["manifest_id"]
        self.assertEqual(mr.measured_run(log)["limitations"], [mr.LIMITATION, mr.NOT_PROVEN, mr.NOT_FINISHED])
        _write(log.with_name("PERF-1.completed.json"), json.dumps({"manifest_id": own, "drift": []}))
        echo = "2 [t] INFO x - BF-PROBE|0.3.7|run|manifest_id={}\n"
        _write(log, measured.LAUNCH + echo.format(own) + measured.DAYS)
        self.assertEqual(mr.measured_run(log)["limitations"], [mr.LIMITATION])
        _write(log, measured.LAUNCH + echo.format("f" * 64) + measured.DAYS)
        with self.assertRaisesRegex(mr.MeasuredRunError, "another run"):
            mr.measured_run(log)

    def test_a_battle_that_ended_is_not_called_cut_off(self) -> None:
        log = measured._played(self.root, "5 INFO x - BF-DUEL|battle|END|battles=6 planned=6\n")
        self.assertIn("its end line gives no frame times", measured._figures(mr.measured_run(log)).values())

    def test_a_scheduled_line_may_follow_one_the_draft_adds(self) -> None:
        plan, draft = self.root / "PLAN.md", self.root / "DRAFT.md"
        _write(plan, "# Plan\n- start\n")
        steps = [{"when": f"Do {number}", "type": "schedule", "file": "PLAN.md", "anchor": anchor, "line": f"step {number}"} for number, anchor in (("one", "start"), ("two", "step one"))]
        _write(draft, "- [x] Do one\n- [x] Do two\n\n```bf-decision\n" + json.dumps({"schema": 1, "actions": steps}) + "\n```\n")
        apply_draft(draft, dry_run=True, today="2026-12-31")
        self.assertEqual(plan.read_text(encoding="utf-8"), "# Plan\n- start\n")
        apply_draft(draft, today="2026-12-31")
        self.assertEqual(plan.read_text(encoding="utf-8").splitlines()[2:], ["- 2026-12-31: step one", "- 2026-12-31: step two"])

    def test_a_quoted_hash_is_no_comment(self) -> None:
        for name in ("Eff", "Gone"):
            _write(self.root / "data" / "scripts" / f"{name}.java", f"package data.scripts; public class {name} {{}}")
        _write(self.root / "mod_info.json", '{"id": "m"}')
        table = self.root / "data" / "hullmods" / "hull_mods.csv"
        _write(table, 'name,id,script\n"#Light Mortar",x,data.scripts.Eff\n#Old,y,data.scripts.Gone\n')
        self.assertEqual([item["class"] for item in build_archaeology(self.root)["no_known_reference"]], ["data.scripts.Gone"])
        _write(table, 'name,id,script\n"Light Mortar,x,data.scripts.Eff\n')  # the game refuses the file at the open quote
        self.assertIn("data/hullmods/hull_mods.csv", json.dumps([node for node in build_archaeology(self.root)["nodes"] if node.get("unparsed")]))

    def test_a_variant_may_have_an_empty_display_name(self) -> None:
        variant = {"variantId": "a", "displayName": "", "hullId": "h", "fluxVents": 0, "fluxCapacitors": 0, "weaponGroups": []}
        self.assertEqual(shape_problems([variant]), [])
        self.assertEqual(shape_problems([{**variant, "hullId": ""}]), ["variant a: hullId is empty"])
        self.assertEqual(shape_problems([{**variant, "displayName": None}]), ["variant a: displayName must be a text"])

    def test_a_local_only_jar_that_is_not_shipped_does_not_block_the_release(self) -> None:
        mod = self.root / "mod"
        releases._clean_fixture_mod(mod)
        releases._write_jar(mod / "jars" / "old.jar", {"data/Old.class": releases._build_minimal_class("data/Old")})
        apply_build_tag(mod, record_manifest=False)
        releases._write_empty_baseline(self.root / "baseline.json")
        mod_id = json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))["id"]
        policy = self.root / "policy.json"
        for held, status in (("jars/old.jar", "PASS"), ("jars/fixture.jar", "FAIL")):
            _write(policy, json.dumps({"mods": {mod_id: {"local_only": False, "reason": "MIT", "paths": [{"prefix": held, "local_only": True, "reason": "another author's"}]}}}))
            result = release_mod(mod, original=mod / "jars" / "fixture.jar", baseline=self.root / "baseline.json", out_dir=self.root / "out", policy_path=policy)
            self.assertEqual(result["gates"]["licence"]["status"], status, held)

    def test_a_finding_of_the_compile_check_can_be_accepted_by_name(self) -> None:
        working, core = self.root / "q" / "Mod" / "working", stub_core(self.root / "core")
        _write(working / "mod_info.json", '{"id": "m", "version": "1.0"}')
        finding = Finding(id="loose-script-never-asked-for", category="c", severity="low", classification="UNKNOWN", confidence="high", explanation="e", evidence=["data/hullmods/A.java"])
        with mock.patch("bridgeforge.scan.scanner.scan_mod", side_effect=lambda *_args, **options: SimpleNamespace(findings=[finding] if options["compile_check"] else [])), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            asked = ["baseline-accept-finding", str(working.parent), finding.id, "--reason", "nothing asks for it by its place"]
            self.assertEqual((main(asked), main([*asked, "--vanilla-core", str(core)])), (2, 0))
        self.assertIn("data/hullmods/A.java", (working / "reports" / "baseline.json").read_text(encoding="utf-8"))

    def test_a_section_with_a_similar_name_is_named_not_used(self) -> None:
        mod = self.root / "mod"
        _write(mod / "mod_info.json", '{"id": "arma", "name": "Arma", "version": "1.0"}')
        record_build_manifest(mod, 1, manifests_dir=self.root / "manifests")
        _write(mod / "data" / "hullmods" / "hull_mods.csv", "id\nx\n")
        _write(self.root / "live.md", "## 1. Armaments Extended\n\n| ID | Step | Expected |\n|---|---|---|\n| AE-1 | Boot | Menu |\n")
        plan = plan_tests(mod, "r1", manifests_dir=self.root / "manifests", live_test_instructions=self.root / "live.md")
        self.assertIsNone(plan["live_test_section"])
        self.assertIn("similar, not used: Armaments Extended", " ".join(plan["probe_assertions"]))


if __name__ == "__main__":
    unittest.main()

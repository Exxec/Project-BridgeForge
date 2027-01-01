"""Review 106.3, the root files, eighth batch (2026-12-31): each test is the case in which the fault did harm. The first three are faults
of the seventh batch's own repairs, found by a second reader."""
from __future__ import annotations

import json
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge import check_impact as ci, decompile, measured_run as mr, supersession
from bridgeforge.agent_command import _Family, start_family
from bridgeforge.behavior_discovery import build_archaeology
from bridgeforge.cli import main
from bridgeforge.decision import apply_draft
from bridgeforge.descriptions import SHEET_FILE, build_sheet
from bridgeforge.evaluation import evaluate_releases
from bridgeforge.interface import export_patch
from bridgeforge.models import Finding
from bridgeforge.portfolio_process import _WindowsJob
from bridgeforge.project_board import ROOT_FILES
from bridgeforge.revive import _merge_same_file
from bridgeforge.revive_version import _declared_game_version
from bridgeforge.runtime import STARTED_AND_LEFT, create_runtime_profile, run_runtime_smoke
from bridgeforge.safeio import free_name
from bridgeforge.scan import scan_registry
from bridgeforge.workspace import create_workspace
from tests import test_measured_run as measured
from tests.support import resolved_temp_dir, stub_core, write_text as _write

FINDING = "loose-script-compile-error"
PROGRAM = "import time; time.sleep({seconds}); open(r'{log}', 'a').write('READY')"


class _InTemp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())


class CheckImpactTests(_InTemp):
    def _workspace(self, name: str, *packets: dict) -> Path:
        _write(self.root / name / "working" / "mod_info.json", '{"id": "m"}')
        for number, packet in enumerate(packets):
            _write(self.root / name / "reports" / "escalations" / f"{packet['finding']}--{number}.json", json.dumps(packet))
        return self.root / name

    def test_a_finding_in_another_findings_packet_is_counted(self) -> None:
        working = self.root / "A" / "working"
        _write(working / "data" / "A.java", "class A {}")
        packets = [{"kind": "agent", "file": "data/A.java", "allowed_files": ["data/A.java"], "finding": one, "hint": None, "findings": [{"id": one}]} for one in ("first", FINDING)]
        merged = _merge_same_file(packets, working)
        self.assertEqual(len(merged), 1)
        self._workspace("A", *merged)
        self._workspace("B", {"finding": "first", "findings": [{"id": "first"}]})
        result = ci.check_impact(self.root, FINDING, quiet=True, scan=lambda _working: [])
        self.assertEqual([(row["workspace"], row["before"], row["verdict"]) for row in result["mods"]], [("A", 1, "CLEARED")])
        result = ci.check_impact(self.root, "first", quiet=True, scan=lambda _working: [SimpleNamespace(id="first")])
        self.assertEqual(result["counts"], {"UNCHANGED": 2})  # one each: not the other finding of A's packet

    def test_a_script_the_games_compiler_never_saw_is_not_cleared(self) -> None:
        self._workspace("A", {"finding": FINDING, "findings": [{"id": FINDING}]})
        core = stub_core(self.root / "_core")
        for silent in ("loose-script-janino-not-run", "loose-script-compile-unavailable"):
            with mock.patch("bridgeforge.revive._scan", return_value=[{"id": silent}]):
                self.assertEqual(ci.check_impact(self.root, FINDING, vanilla_core=core, quiet=True)["counts"], {"NOT_CHECKED": 1}, silent)
        self._workspace("B", {"finding": "loose-script-compile-unavailable", "findings": [{"id": "loose-script-compile-unavailable"}] * 2})
        with mock.patch("bridgeforge.revive._scan", return_value=[{"id": "loose-script-compile-unavailable"}]):
            self.assertEqual(ci.check_impact(self.root, "loose-script-compile-unavailable", vanilla_core=core, quiet=True)["counts"], {"REDUCED": 1})

    def test_a_resumed_run_scans_a_changed_workspace_again(self) -> None:
        for name in "ABC":
            self._workspace(name, {"finding": FINDING, "findings": [{"id": FINDING}]})
        seen: list[str] = []

        def scan(working: Path) -> list:
            seen.append(working.parent.name)
            if len(seen) == 3:
                raise KeyboardInterrupt
            return [SimpleNamespace(id=FINDING)]

        with self.assertRaises(KeyboardInterrupt):
            ci.check_impact(self.root, FINDING, quiet=True, scan=scan)
        _write(self.root / "A" / "working" / "repaired.txt", "x")
        result = ci.check_impact(self.root, FINDING, quiet=True, scan=lambda working: seen.append(working.parent.name) or [])
        self.assertEqual((seen, result["counts"]), (["A", "B", "C", "A", "C"], {"CLEARED": 2, "UNCHANGED": 1}))
        self.assertNotIn("state", result["mods"][0])


class LauncherTests(_InTemp):
    """A launcher that starts the game and returns at once."""

    def _smoke(self, seconds: float, *, timeout: int = 20, markers: list[str] | None = None) -> dict:
        if not (self.root / "ws").is_dir():
            (self.root / "source").mkdir()
            create_workspace(self.root / "source", self.root / "ws")
        self.log = self.root / "runtime.log"
        code = PROGRAM.format(seconds=seconds, log=self.log)
        launcher = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {code!r}])"
        create_runtime_profile(self.root / "ws", Path(sys.executable), ["-c", launcher], self.root, timeout, "runtime.log" if markers else None, markers)
        with mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            return run_runtime_smoke(self.root / "ws", execute=True)

    def test_the_game_is_waited_for(self) -> None:
        self.assertEqual(self._smoke(1.5, markers=["READY"])["status"], "PASS")

    def test_a_game_that_runs_on_is_a_timeout_not_a_pass(self) -> None:
        self.assertEqual(self._smoke(9, timeout=3)["status"], "TIMED_OUT")
        time.sleep(7)
        self.assertFalse(self.log.exists())  # and it was ended

    def test_the_launchers_exit_code_alone_proves_nothing(self) -> None:
        result = self._smoke(4)
        self.assertEqual((result["status"], result["reason"]), ("FAILED", STARTED_AND_LEFT))

    @unittest.skipUnless(sys.platform == "win32", "a Windows job object")
    def test_a_program_outside_a_job_is_known_by_its_own_end(self) -> None:
        with mock.patch("bridgeforge.portfolio_process._WindowsJob", side_effect=OSError):
            process, family = start_family([sys.executable, "-c", "pass"])
        process.wait()
        self.assertIsInstance(family, _Family)
        self.assertFalse(family.running())

    def test_a_job_windows_will_not_tell_about_is_an_error_not_an_empty_job(self) -> None:
        job = object.__new__(_WindowsJob)  # no job object: the question itself is answered here, so this runs on every system
        job.handle, job.kernel = 1, SimpleNamespace(QueryInformationJobObject=lambda *_: 0)
        with mock.patch("ctypes.get_last_error", return_value=6, create=True), \
                mock.patch("ctypes.WinError", side_effect=lambda code: OSError(code, "refused"), create=True):
            with self.assertRaises(OSError) as refused:
                job.active()
        self.assertEqual(refused.exception.errno, 6)


class KeptCopyTests(_InTemp):
    def test_a_kept_copy_is_never_written_over(self) -> None:
        first = self.root / "S.previous.csv"
        self.assertEqual(free_name(first), first)
        _write(first, "1")
        _write(self.root / "S.previous-2.csv", "2")
        self.assertEqual(free_name(first).name, "S.previous-3.csv")

    def test_descriptions_that_left_the_sheet_at_two_times_are_both_kept(self) -> None:
        queue, sheet = self.root / "q", self.root / "q" / SHEET_FILE
        _write(queue / "m" / "working" / "mod_info.json", '{"id": "m", "name": "M"}')
        _write(queue / "m" / "working" / "data" / "strings" / "descriptions.csv", "id,type,text1,text2,text3,text4,text5,notes\n")
        build_sheet(queue, None)
        for words in ("First words", "Second words"):
            _write(sheet, sheet.read_text(encoding="utf-8") + f"Gone,SHIP,g,,,,{words}\n")
            build_sheet(queue, None)
        kept = [path.read_text(encoding="utf-8") for path in sorted(queue.glob("*.previous*"))]
        self.assertEqual([sum(words in text for text in kept) for words in ("First words", "Second words")], [1, 1])
        self.assertTrue(all(name.startswith("DESCRIPTIONS_NEEDED.previous") for name in (path.name for path in queue.glob("*.previous*"))))

    def test_only_a_result_of_another_comparison_is_set_aside(self) -> None:
        found = SimpleNamespace(coverage=dict, not_read=[])
        result = self.root / supersession.RESULT_FILE
        for references in (["pc one"], ["pc two"], ["pc two"], ["pc one"]):
            supersession._judged(self.root, [], found, {"references": references, "corpus_index": None}, True)
            self.assertEqual(json.loads(result.read_text(encoding="utf-8"))["references"], references)
        kept = [json.loads(path.read_text(encoding="utf-8"))["references"] for path in sorted(self.root.glob("*.previous*"), key=lambda path: len(path.name))]
        self.assertEqual(kept, [["pc one"], ["pc two"]])
        _write(result, "{")
        supersession._judged(self.root, [], found, {"references": ["pc one"], "corpus_index": None}, True)
        self.assertEqual(len(list(self.root.glob("*.previous*"))), 3)  # unreadable: kept too
        self.assertIn(supersession.RESULT_FILE, ROOT_FILES)


class DecompileTests(_InTemp):
    def _decompiled(self, code: int) -> dict:
        (self.root / "m.jar").write_bytes(b"PK")
        done = SimpleNamespace(returncode=code, stdout="", stderr="")
        with mock.patch.object(decompile, "find_vineflower", return_value=self.root / "v.jar"), mock.patch.object(decompile.subprocess, "run", return_value=done), \
                mock.patch.object(decompile, "find_jdk", return_value=SimpleNamespace(javac=self.root / "javac")):
            return decompile.decompile_jar(self.root / "m.jar", self.root / "out")

    def test_sources_of_another_jar_are_not_mixed_in(self) -> None:
        self.assertIn("rebuild-jar <workspace>", self._decompiled(0)["next"])  # an empty folder may be there
        _write(self.root / "out" / "Old.java", "class Old {}")
        with self.assertRaisesRegex(ValueError, "not an empty folder"):
            self._decompiled(0)

    def test_a_failed_run_is_not_to_be_rebuilt_from(self) -> None:
        self.assertEqual(self._decompiled(1)["next"], decompile.INCOMPLETE_NEXT)


class OneCaseTests(_InTemp):
    def test_a_packs_other_mod_is_not_asked_for_this_ones_version(self) -> None:
        for folder, mod_id, version in (("working", "renamed", "0.98a-RC8"), ("original/Pack/Core", "core", "0.95a"), ("original/Pack/Worlds", "worlds", "0.97a")):
            _write(self.root / "ws" / folder / "mod_info.json", json.dumps({"id": mod_id, "gameVersion": version}))
        self.assertEqual(_declared_game_version(self.root / "ws"), "0.98a-RC8")
        _write(self.root / "one" / "original" / "Download" / "Mod" / "mod_info.json", '{"id": "old", "gameVersion": "0.95a"}')
        _write(self.root / "one" / "working" / "mod_info.json", '{"id": "renamed", "gameVersion": "0.98a-RC8"}')
        self.assertEqual(_declared_game_version(self.root / "one"), "0.95a")  # the only mod there is this one

    def test_the_completion_record_must_be_this_runs_and_tell_of_no_change(self) -> None:
        log = measured._played(self.root, measured.LAUNCH + measured.DAYS)
        own = json.loads(log.with_name("PERF-1.manifest.json").read_text(encoding="utf-8"))["manifest_id"]
        record = log.with_name("PERF-1.completed.json")
        for text in ("{", "[]", json.dumps({"manifest_id": "f" * 64, "drift": []})):
            _write(record, text)
            self.assertIn(mr.NOT_FINISHED, mr.measured_run(log)["limitations"], text)
        _write(record, json.dumps({"manifest_id": own, "drift": ["mods/a changed"]}))
        said = mr.measured_run(log)["limitations"]
        self.assertNotIn(mr.NOT_FINISHED, said)
        self.assertEqual([one for one in said if "mods/a changed" in one], [f"{mr.DRIFTED} mods/a changed"])

    def test_four_of_five_gone_is_not_nothing(self) -> None:
        def scanned(folder: Path, _target: object) -> SimpleNamespace:
            lines = {"before": ["1", "2", "3"], "after": ["1"]}[folder.name]
            made = [("many", line) for line in lines] + [("same", folder.name), ("still", "x")]
            findings = [Finding(id=one, category="c", severity="low", classification="REVIEW", confidence="high", explanation="e", file="a.java", evidence=[line]) for one, line in made]
            return SimpleNamespace(findings=findings, metadata={"id": "m"}, files=[], jars=[], estimated_starsector="", estimated_java="")

        for name in ("before", "after"):
            _write(self.root / name / "mod_info.json", '{"id": "m"}')
        with mock.patch("bridgeforge.evaluation.scan_mod", scanned):
            delta = evaluate_releases(self.root / "before", self.root / "after")["finding_delta"]
        self.assertEqual([(row["id"], row["count"]) for row in delta["resolved"]], [("many", 2)])
        self.assertEqual((delta["introduced"], delta["shared_count"]), ([], 3))
        self.assertEqual([row["id"] for row in delta["evidence_changed"]], ["same"])

    def test_a_reference_names_the_line_of_the_file(self) -> None:
        _write(self.root / "mod_info.json", '{"id": "m"}')
        _write(self.root / "data" / "scripts" / "Eff.java", "package data.scripts; public class Eff {}")
        _write(self.root / "data" / "hullmods" / "hull_mods.csv", 'name,id,script\n#a comment\n\n"two\nlines",y,\nLight,x,data.scripts.Eff\n')
        self.assertIn("line 6, script", json.dumps(build_archaeology(self.root)))

    def test_rules_csv_is_read_as_the_game_reads_rules(self) -> None:
        _write(self.root / "mod_info.json", '{"id": "m"}')
        with mock.patch("bridgeforge.behavior_discovery.loader_table", side_effect=ValueError) as table:
            for name in ("campaign/rules.csv", "hulls/ship_data.csv"):
                _write(self.root / "data" / name, "id,script\nx,y\n")
                with self.assertRaises(ValueError):
                    build_archaeology(self.root)
                self.assertEqual(table.call_args.kwargs["rules"], name.endswith("rules.csv"))
                (self.root / "data" / name).unlink()

    def test_a_schedule_keeps_the_files_line_ends(self) -> None:
        plan, draft = self.root / "PLAN.md", self.root / "DRAFT.md"
        plan.write_bytes(b"# Plan\r\n- start\r\n- end\r\n")
        step = {"when": "Do it", "type": "schedule", "file": "PLAN.md", "anchor": "start", "line": "step"}
        _write(draft, "- [x] Do it\n\n```bf-decision\n" + json.dumps({"schema": 1, "actions": [step]}) + "\n```\n")
        apply_draft(draft, today="2026-12-31")
        self.assertEqual(plan.read_bytes(), b"# Plan\r\n- start\r\n- 2026-12-31: step\r\n- end\r\n")

    def test_a_draft_can_accept_what_the_compile_check_found(self) -> None:
        working, core, library = self.root / "q" / "Mod" / "working", stub_core(self.root / "core"), self.root / "lib"
        _write(working / "mod_info.json", '{"id": "m", "version": "1.0"}')
        finding = Finding(id=FINDING, category="c", severity="low", classification="UNKNOWN", confidence="high", explanation="e", evidence=["data/A.java"])
        action = {"when": "Accept", "type": "accept_findings", "workspace": "q/Mod", "selectors": [FINDING], "reason": "nothing asks for this script by its place"}
        draft = self.root / "DRAFT.md"
        _write(draft, "- [x] Accept\n\n```bf-decision\n" + json.dumps({"schema": 1, "actions": [action]}) + "\n```\n")

        def scan(_working: Path, **options) -> SimpleNamespace:
            return SimpleNamespace(findings=[finding] if options["compile_check"] and options["provider_roots"] == [library] else [])

        with mock.patch("bridgeforge.scan.scanner.scan_mod", scan), mock.patch("bridgeforge.revive._provider_roots", return_value=[library]), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual((main(["decision", "apply", str(draft)]), main(["decision", "apply", str(draft), "--vanilla-core", str(core)])), (2, 0))
        self.assertIn("data/A.java", (working / "reports" / "baseline.json").read_text(encoding="utf-8"))

    def test_a_patch_package_says_what_it_holds(self) -> None:
        _write(self.root / "source" / "mod_info.json", '{"id": "m", "gameVersion": "0.95"}')
        workspace = create_workspace(self.root / "source", self.root / "ws")
        with self.assertRaisesRegex(ValueError, "Nothing to export"):
            export_patch(workspace, self.root / "patch")
        _write(workspace / "migration-plan.json", '{"migrations": []}')
        for inside in ("working", "original"):
            folder = next(path for path in workspace.iterdir() if path.is_dir() and inside in path.name)
            with self.assertRaisesRegex(ValueError, "must not be written inside"):
                export_patch(workspace, folder / "patch")
        self.assertIn("no diff", (export_patch(workspace, self.root / "patch") / "README.md").read_text(encoding="utf-8"))
        _write(next(path for path in workspace.iterdir() if "working" in path.name) / "mod_info.json", '{"id": "m", "gameVersion": "0.98a"}')
        output = export_patch(workspace, self.root / "patch2")
        self.assertTrue((output / "modernization.diff").is_file())
        self.assertIn("and a diff", (output / "README.md").read_text(encoding="utf-8"))

    def test_a_changed_java_helper_is_another_scanner(self) -> None:
        package = self.root / "bridgeforge"
        _write(package / "scan" / "a.py", "x = 1\n")
        with mock.patch.object(scan_registry, "__file__", str(package / "scan" / "scan_registry.py")):
            said = []
            for text in ("class Helper {}", "class Helper { int x; }"):
                _write(package / "scan" / "Helper.java", text)
                with mock.patch.dict(scan_registry._SCANNER_CACHE, clear=True):
                    said.append(scan_registry.scanner_identity())
        self.assertNotEqual(*said)


if __name__ == "__main__":
    unittest.main()

"""Review 106.3, the root files, fifth batch (2026-12-31): each test is the case in which the fault did harm."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

import psutil

from bridgeforge import boot_test, ci_triage, launch, suite_impact_run as runner
from bridgeforge.behavior_evaluation import apply_behavior_decisions, check_expected_changes
from bridgeforge.env_check import env_check, verify_rig_launchers
from bridgeforge.forwarding_methods import _METHOD
from bridgeforge.game_csv import game_ids
from bridgeforge.live import live_run
from bridgeforge.suite_impact import taken_from
from bridgeforge.vendor_plan import _with_rows
from tests.bound_runs import make_rig, stage
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_boot_test import _make_rig
from tests.test_run_manifest import _two

Ended = namedtuple("Ended", "returncode stdout stderr")


class _Java:
    """A process as psutil gives it; `cwd` an exception is raised."""

    def __init__(self, exe: Path, cwd: Path | Exception, name: str = "java.exe") -> None:
        self.info, self._cwd = {"pid": 7, "name": name, "exe": str(exe)}, cwd

    def cwd(self) -> str:
        if isinstance(self._cwd, Exception):
            raise self._cwd
        return str(self._cwd)


class RunningJavaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())
        self.rig, self.beside = self.root / "_rig-0985a", self.root / "_rig"
        for rig in (self.rig, self.beside):
            (rig / "starsector-core").mkdir(parents=True)
        self.shared = self.beside / "jdk-25" / "bin" / "java.exe"

    def _found(self, java: _Java, rig: Path) -> bool:
        with mock.patch.object(psutil, "process_iter", return_value=[java]):
            return bool(boot_test._running_java_under(rig))

    def test_a_game_on_the_jdk_of_the_rig_beside_it_belongs_to_its_own_rig(self) -> None:
        game = _Java(self.shared, self.rig / "starsector-core")
        self.assertTrue(self._found(game, self.rig))
        self.assertFalse(self._found(game, self.beside))  # stopping `_rig` would have ended it

    def test_the_java_file_decides_only_when_the_folder_is_not_told(self) -> None:
        self.assertTrue(self._found(_Java(self.shared, psutil.AccessDenied(7)), self.beside))
        self.assertFalse(self._found(_Java(self.rig / "jdk" / "java.exe", psutil.AccessDenied(7)), self.beside))  # `_rig` begins `_rig-0985a`
        self.assertFalse(self._found(_Java(self.shared, psutil.NoSuchProcess(7)), self.beside))
        self.assertFalse(self._found(_Java(self.shared, self.root), self.beside))
        self.assertFalse(self._found(_Java(self.shared, self.beside, "javac.exe"), self.beside))

    @unittest.skipUnless(sys.platform == "win32", "a rig's launcher is a Windows .bat")
    def test_a_process_started_as_the_launcher_starts_it_is_found_through_the_junction(self) -> None:
        from tests.support import link_dir

        core, rig = self.root / "core", self.root / "_rig-x"
        core.mkdir()
        rig.mkdir()
        link_dir(core, rig / "starsector-core")
        bat = _write(rig / "run.bat", f'@echo off\r\nSET RT=%~dp0\r\nCD /D "%RT%starsector-core"\r\n"{sys.executable}" -c "import time; time.sleep(60)"\r\n') or rig / "run.bat"
        process = launch.start_game(rig, bat, self.root / "o.log", self.root / "e.log")
        try:
            name = Path(sys.executable).name.lower()
            deadline = time.monotonic() + 20
            places: list[str] = []
            while not places and time.monotonic() < deadline:
                time.sleep(0.2)
                for child in psutil.Process(process.pid).children(recursive=True):
                    if child.name().lower() == name:
                        places.append(child.cwd())
            self.assertTrue(places and Path(places[0].lower()).is_relative_to(str(rig).lower()), places)
        finally:
            boot_test._terminate_tree(process.pid)
            process.wait(timeout=20)


class _Process:
    pid = 1
    returncode = None

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


class StartAndStopTests(unittest.TestCase):
    def test_the_log_of_an_earlier_run_is_gone_before_the_game_starts(self) -> None:
        with resolved_temp_dir() as root:
            logs = [root / "a.stdout.log", root / "a.stderr.log"]
            for log in logs:
                _write(log, boot_test.MAIN_MENU_MARKER)
            with mock.patch.object(subprocess, "Popen", side_effect=lambda *_a, **_k: [log.exists() for log in logs]):
                self.assertEqual(launch.start_game(root, root / "x.bat", *logs), [False, False])
                _write(logs[0], "old")
                with mock.patch.object(Path, "unlink", side_effect=PermissionError("open")), self.assertRaisesRegex(launch.GameRefused, "earlier run's log"):
                    launch.start_game(root, root / "x.bat", *logs)

    def test_a_log_that_stays_is_no_boot_and_the_rig_gets_its_list_back(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            rig = _make_rig(root)
            _write(rig / boot_test.BAT_NAME, "rem")
            _write(rig / "mods" / "enabled_mods.json", "own")
            with mock.patch.object(boot_test, "_running_java_under", return_value=[]), mock.patch.object(launch, "start_game", side_effect=launch.GameRefused("held open")):
                result = boot_test.run_boot_test(rig, ["m"])
            self.assertEqual((result["status"], (rig / "mods" / "enabled_mods.json").read_text(encoding="utf-8")), (boot_test.LAUNCH_NO_PROCESS, "own"))

    def test_the_game_is_stopped_whatever_the_exit_observation_does(self) -> None:
        for error in (KeyboardInterrupt(), OSError("disk full")):
            with self.subTest(error=error), resolved_temp_dir() as root, mock.patch.object(boot_test, "_running_java_under", return_value=[{"pid": 5}]), \
                    mock.patch.object(boot_test, "_terminate_tree") as killed, mock.patch.object(launch, "settle_exit", side_effect=error):
                watcher = mock.MagicMock()
                with self.assertRaises(type(error)):
                    launch.stop_game(root, "X", _Process(), record_exit=True, await_exit=True, watcher=watcher)
                self.assertEqual([call.args[0] for call in killed.call_args_list], [5, 1])
                watcher.stop.assert_called_once()

    def test_a_window_watcher_that_cannot_start_leaves_no_game_behind(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            rig = _make_rig(root)
            _write(rig / boot_test.BAT_NAME, "rem")
            with mock.patch.object(boot_test, "_running_java_under", return_value=[]), mock.patch.object(launch, "start_game", return_value=_Process()), \
                    mock.patch.object(launch, "watch_windows", side_effect=OSError("no thread")), mock.patch.object(boot_test, "_terminate_tree") as killed, \
                    mock.patch.object(launch, "prepare_manifest"), mock.patch.object(launch, "release_manifest") as released, self.assertRaises(OSError):
                boot_test.run_boot_test(rig, ["m"], bind=True)
            killed.assert_called_once_with(1)
            released.assert_called_once()

    def test_a_live_run_whose_setup_fails_leaves_no_game_behind(self) -> None:
        for broken in ("bridgeforge.launch.watch_windows", "bridgeforge.live.live_run.real_hands"):
            with self.subTest(broken), resolved_temp_dir() as root:
                _, targets = _two(root)
                rig = make_rig(root, {"lib": []})
                stage(rig, {"mod_b": targets["mod_b"]}, ["lib"])
                _write(rig / "run-j25-direct.bat", "@echo off")
                with mock.patch.object(launch, "start_game", return_value=_Process()), mock.patch.object(boot_test, "_running_java_under", return_value=[]), \
                        mock.patch.object(launch, "watch_windows", return_value=mock.MagicMock()), mock.patch.object(boot_test, "_terminate_tree") as killed, \
                        mock.patch("bridgeforge.rig.rig_prefs.pinned_launcher_prefs", mock.MagicMock()) as prefs, \
                        mock.patch.object(launch, "release_manifest") as released, mock.patch(broken, side_effect=OSError("no")), self.assertRaises(OSError):
                    with live_run.running_game(rig, "E-1"):
                        self.fail("the run went on")
                killed.assert_called_once_with(1)
                prefs.return_value.__exit__.assert_called_once()
                released.assert_called_once()

    def test_the_copy_of_the_mod_list_stays_when_the_list_cannot_be_written_back(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            rig = _make_rig(root)
            _write(rig / boot_test.BAT_NAME, "rem")
            listing = rig / "mods" / "enabled_mods.json"
            _write(listing, "own")
            real = boot_test.atomic_write_bytes

            def write(path: Path, data: bytes) -> None:
                if path == listing:
                    raise PermissionError("held open")
                real(path, data)

            with mock.patch.object(boot_test, "_running_java_under", return_value=[]), mock.patch.object(launch, "start_game", side_effect=OSError("no")), \
                    mock.patch.object(boot_test, "atomic_write_bytes", side_effect=write), self.assertRaises(PermissionError):
                boot_test.run_boot_test(rig, ["m"])
            self.assertEqual((listing.parent / "enabled_mods.json.bootbak").read_text(encoding="utf-8"), "own")


class ImpactRunTests(unittest.TestCase):
    def test_the_limit_holds_when_the_test_left_something_running(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(runner, "LIMIT", 3):
            _write(root / "tests" / "test_a.py", "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'import time; time.sleep(40)'])\n")
            started = time.monotonic()
            told = runner.run_test(root, "tests/test_a.py", root)
            self.assertEqual((told.outcome, told.detail), (runner.NOT_RUN, "it did not end within 3 s"))
            self.assertLess(time.monotonic() - started, 25)

    def test_a_crash_after_ok_is_a_failure(self) -> None:
        self.assertEqual(runner.judge(3221225477, "Ran 3 tests in 1s\n\nOK\n"), runner.Ran(runner.FAILED, "exit code 3221225477 after: OK"))

    def test_another_failure_without_a_named_test_is_this_changes_doing(self) -> None:
        def outcome(now: runner.Ran, then: runner.Ran) -> runner.Ran:
            here, old = Path("here"), Path("old")
            with mock.patch.object(runner, "run_test", side_effect=lambda _folder, _test, code: now if code == here else then):
                return runner._outcomes({("Exxec/A", "tests/test_a.py"): Path("a")}, here, lambda: old, lambda _line: None)["Exxec/A", "tests/test_a.py"]

        named, crash = runner.Ran(runner.FAILED, "FAIL: x", frozenset({"FAIL: x"})), runner.Ran(runner.FAILED, "exit code 9 after: OK")
        self.assertEqual(outcome(crash, named).outcome, runner.FAILED)
        self.assertEqual(outcome(crash, runner.Ran(runner.FAILED, "ImportError: y")).outcome, runner.FAILED)
        self.assertEqual(outcome(crash, crash).outcome, runner.FAILED_BEFORE)
        self.assertEqual(outcome(named, named).outcome, runner.FAILED_BEFORE)

    def test_a_script_beside_the_packages_is_read_too(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("bf/bridgeforge/__init__.py", "bf/bridgeforge/doctor.py", "go/tools/no_package.txt"):
                _write(root / name, "")
            _write(root / "go" / "tools" / "check.py", "from bridgeforge.doctor import x\n")
            _write(root / "go" / ".venv" / "lib.py", "this is no python 3\n")
            self.assertIn("bridgeforge/doctor.py", taken_from(root / "bf", root / "go"))


class SmallOnesTests(unittest.TestCase):
    def test_a_copied_row_whose_name_starts_with_a_hash_is_kept_by_the_game(self) -> None:
        with resolved_temp_dir() as root:
            table = root / "weapon_data.csv"
            _write(table, "name,id\nA,a\n")
            rows = [{"name": "#Light, fast", "id": "b"}, {"name": '#Odd "one"', "id": "c"}, {"name": "#Plain", "id": "d"}, {"name": "Last", "id": "e"}]
            added, lost = _with_rows(table, [], rows)
            table.write_bytes(added)
            self.assertEqual((game_ids(table), lost), ({"a", "b", "c", "d", "e"}, []))
            self.assertIn(b'\n"#Plain",d\nLast,e\n', added)

    def test_a_launcher_that_starts_nothing_is_named(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "run-a.bat", f'"{root / "gone" / "java.exe"}" -Xmx4g Main\n')
            _write(root / "run-b.bat", "echo nothing\n")
            self.assertEqual([(row["bat"], row["id"]) for row in verify_rig_launchers(root)], [("run-a.bat", "launcher-java-missing"), ("run-b.bat", "java-command-not-found")])

    def test_java_behind_a_change_of_folder_is_read_and_its_heap_is_the_jvms(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "run.bat", 'cd /d "%~dp0core" && java.exe -Xmx6g Main -Xmx1g\nREM x && java.exe -Xmx9g Other\n')
            told = env_check(root / "run.bat")
            self.assertEqual((told["java"], told["heap"]), ("java.exe", "6g"))

    def test_a_method_under_an_annotation_with_an_argument_is_seen(self) -> None:
        for text in ('    @SuppressWarnings("unchecked") public int getId() {', '    @java.lang.Override\n    @SuppressWarnings({"a", "b"})\n    public int getId() {'):
            found = _METHOD.search(text)
            self.assertEqual(found and found[1], "getId", text)

    def test_a_class_that_cannot_be_set_up_fails_and_passes_by_what_it_holds(self) -> None:
        def run(ends: dict[str, str]) -> str:
            def answer(command: list[str], _where: Path | None = None) -> Ended:
                return Ended(0, "ENDS " + json.dumps(ends) if command[0] == "py" else "", "")

            return ci_triage.run_in(answer, Path("."), "", ["tests.test_x.C"], "py")["results"]["tests.test_x.C"]  # type: ignore[arg-type]

        self.assertEqual(run({"tests.test_x.C.test_a": "PASSES", "tests.test_x.C.test_b": "SKIPPED"}), "PASSES")
        self.assertEqual(run({"tests.test_x.C.test_a": "PASSES", "tests.test_x.C.test_b": "FAILS"}), "FAILS")
        self.assertEqual(run({"setUpClass (tests.test_x.C)": "FAILS"}), "FAILS")
        self.assertEqual(run({"tests.test_x.Cc.test_a": "PASSES"}), "UNKNOWN")

    def test_a_link_list_that_is_null_is_told_not_raised(self) -> None:
        change = {"id": "EXP-FIX-001", "build": "r1", "layer": "static", "summary": "s", "why": "w", "links": {"risk": None, "test": ["T"]}, "status": "PROPOSED",
                  "match": {"observation": "static.class", "subject": "a.B", "field": "present", "change": "added"}}
        with resolved_temp_dir() as root:
            _write(root / "expected.json", json.dumps({"schema_version": 1, "mod_id": "m", "changes": [change]}))
            self.assertEqual(check_expected_changes(root / "expected.json")["errors"], [])

    def test_an_open_high_risk_counts_however_it_is_typed(self) -> None:
        from tests.test_behavior_decide import _decisions, _model

        with resolved_temp_dir() as root:
            _model(root)
            path = next(root.rglob("risks.json"))
            risks = json.loads(path.read_text(encoding="utf-8"))
            risks["risks"].append({"id": "R-TYPED", "level": "high", "status": "Open"})
            _write(path, json.dumps(risks))
            decided = [{"select": {"ids": ["RISK-1"]}, "applies_to": ["risks"], "status": "ACCEPTED", "why": "w", "by": "o", "on": "2026-12-31"}]
            told = apply_behavior_decisions(path.parent, _decisions(root, decided))
            self.assertIn("R-TYPED", told["summary"]["high_risks_open"])


if __name__ == "__main__":
    unittest.main()

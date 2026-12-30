import contextlib
import io
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from bridgeforge.test_guard import changed_paths, main, missing_dependencies, parse_unittest_output, save_result, snapshot, suite_line
from tests.support import resolved_temp_dir


class TestGuardTests(unittest.TestCase):
    def test_detects_dirty_file_edits_and_ignored_release_changes(self):
        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("probe-mod/releases/\n", encoding="utf-8")
            (root / "dirty.txt").write_text("before", encoding="utf-8")
            release = root / "probe-mod/releases/bridgeforge-probe"
            release.mkdir(parents=True)
            (release / "mod_info.json").write_text("before", encoding="utf-8")
            before = snapshot(root)
            self.assertEqual(changed_paths(before, snapshot(root)), [])
            (root / "dirty.txt").write_text("after", encoding="utf-8")
            (release / "mod_info.json").write_text("after", encoding="utf-8")
            changes = changed_paths(before, snapshot(root))
            self.assertIn("dirty.txt", changes)
            self.assertIn("probe-mod/releases/bridgeforge-probe/mod_info.json", changes)

    def test_temp_helper_returns_resolved_path(self):
        with resolved_temp_dir() as root:
            self.assertIsInstance(root, Path)
            self.assertEqual(root, root.resolve())

    def test_runner_fails_if_inputs_change_even_when_command_passes(self):
        with patch("bridgeforge.test_guard.snapshot", side_effect=[{"input": "a"}, {"input": "b"}]), patch(
            "bridgeforge.test_guard.subprocess.call", return_value=0
        ):
            self.assertEqual(main(["fake-test-command"]), 1)

    def test_runner_preserves_test_failure_when_unchanged(self):
        with patch("bridgeforge.test_guard.snapshot", return_value={"input": "a"}), patch(
            "bridgeforge.test_guard.subprocess.call", return_value=7
        ):
            self.assertEqual(main(["fake-test-command"]), 7)


class EnvironmentTests(unittest.TestCase):
    def test_a_missing_dependency_stops_the_suite_and_keeps_the_last_result(self):
        with resolved_temp_dir() as root:
            (root / "pyproject.toml").write_text('[project]\ndependencies = ["psutil>=5.9", "bf-no-such-package>=1"]\n', encoding="utf-8")
            self.assertEqual([name for name in missing_dependencies(root) if "psutil" not in name], ["bf-no-such-package>=1"])
            with patch("bridgeforge.test_guard.missing_dependencies", return_value=["psutil>=5.9"]), \
                    patch("bridgeforge.test_guard.run_recorded_suite") as suite, patch("bridgeforge.test_guard.save_result") as saved, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main([]), 2)
            self.assertFalse(suite.called or saved.called)
            self.assertIn("psutil>=5.9", err.getvalue())
        self.assertEqual(missing_dependencies(Path(__file__).resolve().parent.parent), [])


class SuiteLineTests(unittest.TestCase):
    def test_counts_and_failing_names_come_from_the_unittest_summary(self):
        lines = ["FAIL: test_a (mod.Cls.test_a)", "ERROR: test_b (mod.Cls.test_b)", "Ran 1592 tests in 408.8s", "FAILED (failures=1, errors=1, skipped=3)"]
        counts = parse_unittest_output(lines)
        self.assertEqual((counts["tests"], counts["failures"], counts["errors"], counts["skipped"]), (1592, 1, 1, 3))
        self.assertEqual(counts["failed_tests"], ["mod.Cls.test_a", "mod.Cls.test_b"])
        self.assertEqual(parse_unittest_output(["Ran 5 tests in 1s", "OK"])["failures"], 0)

    def test_the_line_quotes_the_run_and_says_when_code_changed_after_it(self):
        # 2026-10-11: a commit message claimed a failure count the suite run did not have
        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("bridgeforge-state/" + chr(10), encoding="utf-8")
            (root / "bridgeforge").mkdir()
            (root / "bridgeforge" / "code.py").write_text("one", encoding="utf-8")
            (root / "ROADMAP.md").write_text("notes", encoding="utf-8")
            counts = {"tests": 10, "failures": 1, "errors": 0, "skipped": 2, "failed_tests": ["test_x"], "verdict": "FAILED (failures=1, skipped=2)"}
            save_result(root, snapshot(root), counts, 1)
            fresh = suite_line(root)
            (root / "ROADMAP.md").write_text("more notes", encoding="utf-8")
            records_only = suite_line(root)
            (root / "bridgeforge" / "code.py").write_text("two", encoding="utf-8")
            stale = suite_line(root)
            missing = suite_line(root / "bridgeforge")
        self.assertIn("10 tests, 1 failure(s) (skipped=2) [test_x]", fresh)
        self.assertNotIn("NOT RERUN", fresh)
        self.assertIn("records only changed since: 1 file(s)", records_only)
        self.assertIn("NOT RERUN since code changed", stale)
        self.assertIn("bridgeforge/code.py", stale)
        self.assertIn("no recorded run", missing)


class KnownFailureTests(unittest.TestCase):
    """ROADMAP 70 H1.8: an environmental failure may be baselined with an expiry; any other failure still fails the run."""

    KNOWN = [{"test": "test_env", "reason": "this machine", "added": "2026-10-12", "expires": "2026-11-12"}]

    def test_a_known_failure_alone_is_expected_and_a_second_failure_is_not(self):
        from bridgeforge.test_guard import apply_known_failures

        only = apply_known_failures({"failed_tests": ["test_env"], "failures": 1, "errors": 0}, self.KNOWN, "2026-10-20")
        self.assertEqual((only["expected"], only["unexpected"], only["uncounted"]), (["test_env"], [], 0))
        two = apply_known_failures({"failed_tests": ["test_env", "test_real"], "failures": 2, "errors": 0}, self.KNOWN, "2026-10-20")
        self.assertEqual(two["unexpected"], ["test_real"])
        unnamed = apply_known_failures({"failed_tests": ["test_env"], "failures": 2, "errors": 0}, self.KNOWN, "2026-10-20")
        self.assertEqual(unnamed["uncounted"], 1)  # the summary counted a failure no FAIL/ERROR line named

    def test_an_expired_entry_counts_as_a_failure_again_and_a_passing_one_is_reported(self):
        from bridgeforge.test_guard import apply_known_failures

        expired = apply_known_failures({"failed_tests": ["test_env"], "failures": 1, "errors": 0}, self.KNOWN, "2026-12-01")
        self.assertEqual((expired["expected"], expired["unexpected"], expired["expired"]), ([], ["test_env"], ["test_env"]))
        passing = apply_known_failures({"failed_tests": [], "failures": 0, "errors": 0}, self.KNOWN, "2026-10-20")
        self.assertEqual(passing["now_passing"], ["test_env"])

    def test_the_known_failures_file_names_a_reason_and_an_expiry_for_every_entry(self):
        from bridgeforge.test_guard import load_known_failures

        # An empty list is the goal (the last entry, test_locks' child-cwd test, was fixed 2026-10-20).
        entries = load_known_failures(Path(__file__).resolve().parent.parent)
        for entry in entries:
            self.assertGreaterEqual(entry["test"].count("."), 2, "name the test by its full id: test_module.Class.test_name")
            self.assertTrue(entry.get("reason") and entry.get("added") and entry.get("expires"), entry)

    def test_the_suite_line_names_a_known_failure_instead_of_counting_it(self):
        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "a.py").write_text("x", encoding="utf-8")
            counts = {"tests": 10, "failures": 1, "errors": 0, "skipped": 0, "failed_tests": ["test_env"], "verdict": "FAILED", "known_failures": ["test_env"]}
            save_result(root, snapshot(root), counts, 0)
            self.assertIn("10 tests, OK (skipped=0), 1 known environmental failure(s): test_env", suite_line(root))

    def test_a_known_failure_does_not_excuse_the_same_method_name_elsewhere(self):
        from bridgeforge.test_guard import apply_known_failures

        lines = ["FAIL: test_x (test_a.Known.test_x)", "ERROR: test_x (test_b.Other.test_x) [case 1]", "Ran 9 tests in 1s", "FAILED (failures=1, errors=1)"]
        split = apply_known_failures(parse_unittest_output(lines), [{"test": "test_a.Known.test_x", "expires": "2999-01-01"}], "2026-12-29")
        self.assertEqual((split["expected"], split["unexpected"]), (["test_a.Known.test_x"], ["test_b.Other.test_x"]))


class UnfinishedSuiteTests(unittest.TestCase):
    """106.3 area 9: a suite ended by os._exit(3) was quoted as "None tests, OK", and an unexpected success as OK."""

    def _line(self, body: str) -> tuple[int, str]:
        import sys

        from bridgeforge import test_guard

        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("bridgeforge-state/\n", encoding="utf-8")
            (root / "suite.py").write_text("import os, unittest\nclass T(unittest.TestCase):\n" + body + "\nunittest.main()\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                before = snapshot(root)
                code, counts = test_guard.run_recorded_suite(root, [sys.executable, "-B", "suite.py", "-v"])
                save_result(root, before, counts, code)
            return code, suite_line(root)

    def test_a_suite_that_died_is_not_quoted_as_ok(self):
        code, line = self._line("    def test_a(self): os._exit(3)")
        self.assertEqual(code, 3)
        self.assertIn("DID NOT FINISH (exit code 3", line)
        self.assertNotIn("OK", line)

    def _guard(self, script: str, body: str, *command: str) -> tuple[int, str]:
        import sys

        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("bridgeforge-state/\n__pycache__/\n", encoding="utf-8")
            (root / script).parent.mkdir(exist_ok=True)
            (root / script).write_text(body, encoding="utf-8")
            said = io.StringIO()
            with contextlib.chdir(root), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
                return main([*(["--", sys.executable, "-B", *command] if command else [])]), said.getvalue()

    def test_exit_code_0_before_the_last_test_is_a_failure_of_the_full_suite(self):
        for body, expected in (("os._exit(0)", 1), ("pass", 0)):
            code, said = self._guard("tests/test_x.py", f"import os, unittest\nclass T(unittest.TestCase):\n    def test_a(self): {body}\n")
            self.assertEqual((code, "no count of tests" in said), (expected, bool(expected)), said)

    def test_exit_code_0_before_the_last_test_is_a_failure_of_a_shard(self):
        ending = "import os, pathlib\npathlib.Path(os.environ['BRIDGEFORGE_SUITE_FINISHED']).touch()\n"
        for body, expected in (("", 1), (ending, 0)):
            code, said = self._guard("tests/run_partitioned.py", body, "-m", "tests.run_partitioned")
            self.assertEqual((code, "before its last test" in said), (expected, bool(expected)), said)
        self.assertEqual(self._guard("other.py", "", "other.py")[0], 0)  # any other command keeps its own exit code

    PARTS = ("import os, pathlib, sys\n"
             "part = sys.argv[2]\n"
             "done = pathlib.Path(os.environ['BRIDGEFORGE_SUITE_FINISHED'])\n"
             "print('noise'); print({text}[part])\n"
             "{dies} or done.touch()\n"
             "sys.exit({codes}[part])\n")

    def _in_parts(self, text: dict[str, str], codes: dict[str, int], dies: str = "False", *options: str) -> tuple[int, str, str, dict]:
        import json

        from bridgeforge.test_guard import RESULT_FILE

        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("bridgeforge-state/\n__pycache__/\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "run_partitioned.py").write_text(self.PARTS.format(text=text, codes=codes, dies=dies), encoding="utf-8")
            said, err = io.StringIO(), io.StringIO()
            with contextlib.chdir(root), contextlib.redirect_stdout(said), contextlib.redirect_stderr(err):
                code = main(["--jobs", "2", *options])
            saved = json.loads((root / RESULT_FILE).read_text(encoding="utf-8"))
            return code, said.getvalue() + err.getvalue(), suite_line(root), saved

    def test_the_parts_are_counted_and_recorded_together(self):
        code, said, line, _saved = self._in_parts({"1/2": "Ran 3 tests in 1s\n\nOK (skipped=1)", "2/2": "Ran 4 tests in 1s\n\nOK (skipped=2)"}, {"1/2": 0, "2/2": 0})
        self.assertEqual(code, 0, said)
        self.assertIn("Full suite: 7 tests, OK (skipped=3)", line)
        self.assertNotIn("noise", said)

    def test_a_failure_in_one_part_fails_the_suite_and_is_shown(self):
        failure = "FAIL: test_a (test_x.T.test_a)\nbecause\nRan 4 tests in 1s\n\nFAILED (failures=1)"
        code, said, line, saved = self._in_parts({"1/2": "Ran 3 tests in 1s\n\nOK", "2/2": failure}, {"1/2": 0, "2/2": 1})
        self.assertEqual((code, saved["failed_tests"]), (1, ["test_x.T.test_a"]))
        self.assertIn("    because", said)
        self.assertIn("7 tests, 1 failure(s)", line)

    def test_a_part_that_ended_early_with_exit_code_0_fails_the_suite(self):
        fine = "Ran 3 tests in 1s\n\nOK"
        code, said, line, _saved = self._in_parts({"1/2": fine, "2/2": fine}, {"1/2": 0, "2/2": 0}, "part == '2/2'")
        self.assertEqual(code, 1)
        self.assertIn("part 2: None tests, DID NOT FINISH", said)
        self.assertIn("DID NOT FINISH", line)

    def test_jobs_are_asked_for_plainly(self):
        from pathlib import Path

        from bridgeforge.suite_jobs import default_jobs
        from bridgeforge.test_guard import _parts_asked

        self.assertEqual(_parts_asked(["--jobs"]), (default_jobs(), None))
        self.assertEqual(_parts_asked(["--jobs", "3", "--timings", "t"]), (3, Path("t").resolve()))
        self.assertIsNone(_parts_asked(["--", "x", "--jobs"]))
        for wrong in (["--jobs", "0"], ["--jobs", "many"], ["--jobs", "2", "more"], ["--jobs", "--timings"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(wrong), 2, wrong)

    def test_the_runner_says_that_it_finished(self):
        import os
        from unittest import mock

        from bridgeforge.test_guard import FINISHED_ENV
        from tests import run_partitioned

        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {FINISHED_ENV: str(root / "done")}), \
                mock.patch.object(run_partitioned.unittest, "TextTestRunner") as runner, contextlib.redirect_stdout(io.StringIO()):
            runner.return_value.run.return_value.wasSuccessful.return_value = True
            self.assertEqual(run_partitioned.main(["--modules", "test_progress"]), 0)
            self.assertTrue((root / "done").is_file())
            self.assertNotIn(FINISHED_ENV, os.environ)

    def test_a_folder_of_the_owners_that_a_test_made_must_be_removed(self):
        code, said = self._guard("make.py", "import os\nos.mkdir('Done')\n", "make.py")
        self.assertEqual(code, 1)
        self.assertIn("remove it, or the next run finds it there", said)

    def test_an_unexpected_success_is_a_failure(self):
        code, line = self._line("    @unittest.expectedFailure\n    def test_a(self): pass")
        self.assertEqual(code, 1)
        self.assertIn("1 tests, 1 failure(s) (skipped=0) [", line)
        self.assertIn("T.test_a", line)

    def test_a_passing_suite_is_ok_and_an_exit_code_without_a_failure_is_not(self):
        self.assertIn("1 tests, OK (skipped=0)", self._line("    def test_a(self): pass")[1])
        self.assertIn("1 tests, NOT OK (exit code 4)", self._line("    def test_a(self):\n        import atexit; atexit.register(os._exit, 4)")[1])

    def test_an_owners_folder_that_a_test_made_is_noticed(self):
        with resolved_temp_dir() as root:
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("Done/\n", encoding="utf-8")
            before = snapshot(root)
            (root / "Done").mkdir()
            self.assertEqual(changed_paths(before, snapshot(root)), ["<Done>"])

"""Why a pull request's checks are not green (ROADMAP-3 123.1)."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import ci_triage
from bridgeforge.merge_train import Result, subprocess_runner
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

HEAD, OLD = "a" * 40, "b" * 40
WIN, UBU = "windows-latest / Python 3.15 / shard 2 of 4", "ubuntu-latest / Python 3.15 / shard 2 of 4"
RULE = "-" * 70


def _log(job: str, *lines: str) -> str:
    """As `gh run view --log-failed` gives it, the start of a run's log with its byte order mark."""
    return "\n".join(f"{job}\tUNKNOWN STEP\t{chr(0xFEFF) if at == 0 else ''}2026-12-29T17:13:51.931{at:04d}Z {line}" for at, line in enumerate(lines)) + "\n"


FAILED = ("Run it", "MAVEN_ARGS: -ntp", "##[endgroup]", "=" * 70, "FAIL: test_a (test_x.C.test_a) [case one]", RULE, "Traceback (most recent call last):",
          '  File "x.py", line 3, in test_a', "    self.assertEqual(set(), reads)", "AssertionError: Items in the second set but not the first:", "'m.py' : read it",
          "", "=" * 70, "ERROR: tests.test_gone (unittest.loader._FailedTest.tests.test_gone)", RULE, "ImportError: Failed to import test module: tests.test_gone",
          "Traceback (most recent call last):", "ModuleNotFoundError: No module named 'gone'", RULE, "Ran 5 tests in 1.0s", "FAILED (failures=1, errors=1)", "##[error]Process completed with exit code 1.")


class Hub:
    """GitHub, for one PR: its runs, and the jobs and logs of run 7."""

    def __init__(self, jobs: list[tuple[str, str, str | None]], runs: list[dict] | None = None, step: str = "Run shard"):
        self.logs = {str(at): log for at, (_name, _end, log) in enumerate(jobs)}
        self.jobs = [{"id": at, "name": name, "conclusion": end, "html_url": f"https://x/job/{at}", "steps": [{"name": step, "conclusion": "failure"}] if step else []}
                     for at, (name, end, _log_) in enumerate(jobs)]
        self.runs = runs or [self.run_of(HEAD, "failure", 7)]
        self.whole: dict[str, str] = {}  # the API's logs, for a run that is not over

    @staticmethod
    def run_of(sha: str, end: str, number: int, event: str = "pull_request") -> dict:
        return {"id": number, "name": "CI", "event": event, "head_sha": sha, "status": "completed", "conclusion": end, "created_at": f"2026-12-29T10:{number:02d}:00Z",
                "html_url": f"https://github.com/o/r/actions/runs/{number}"}

    def __call__(self, command: list[str], cwd: Path | None = None) -> Result:
        text = " ".join(command)
        if command[0] != "gh":
            return subprocess_runner(command, cwd)
        if "pr view" in text:
            return Result(0, json.dumps({"headRefOid": HEAD, "headRefName": "feat", "state": "OPEN", "url": "u"}))
        if "/runs/7/jobs" in text:
            return Result(0, json.dumps({"jobs": self.jobs}))
        if "actions/runs?" in text:
            return Result(0, json.dumps({"workflow_runs": self.runs, "total_count": len(self.runs)}))
        if "--log-failed" in text:
            log = self.logs[command[command.index("--job") + 1]]
            return Result(0, log) if log is not None else Result(1, "", "gone")
        if text.endswith("/logs"):
            log = self.whole.get(text.split("/")[-2])
            return Result(0, log) if log else Result(1, "", "gone")
        raise AssertionError(text)


class CiTriageTests(unittest.TestCase):
    def _of(self, *jobs, **more) -> tuple[dict, str]:
        result = ci_triage.triage(Hub(list(jobs), **more), "o/r", 5)
        return result, "\n".join(ci_triage.lines_of(result))

    def test_a_failed_test_is_named_once_with_its_reason_and_a_module_that_did_not_load(self) -> None:
        result, text = self._of((WIN, "failure", _log(WIN, *FAILED)), (UBU, "failure", _log(UBU, *FAILED)), ("Lint", "success", None))
        self.assertEqual([(row["test"], row["why"], row["only_on"]) for row in result["tests"]],
                         [("tests.test_gone", "ImportError: Failed to import test module: tests.test_gone", []),
                          ("tests.test_x.C.test_a", "AssertionError: Items in the second set but not the first: 'm.py' : read it", [])])
        self.assertIn("tests.test_x.C.test_a (2 jobs)", text)

    def test_a_test_that_fails_on_one_system_says_which(self) -> None:
        result, text = self._of((WIN, "failure", _log(WIN, *FAILED)))
        self.assertEqual(result["tests"][0]["only_on"], ["windows-latest"])
        self.assertIn("(only on windows-latest)", text)
        other = [line.replace("test_a (test_x.C.test_a)", "test_b (test_x.C.test_b)") for line in FAILED]
        rows = self._of((WIN, "failure", _log(WIN, *FAILED)), (UBU, "failure", _log(UBU, *other)))[0]["tests"]
        self.assertEqual({row["test"]: row["only_on"] for row in rows},
                         {"tests.test_gone": [], "tests.test_x.C.test_a": ["windows-latest"], "tests.test_x.C.test_b": ["ubuntu-latest"]})

    def test_known_list_checks_say_how_they_are_mended(self) -> None:
        lines = [line.replace("test_x.C", "test_cli_golden.C") for line in FAILED]
        self.assertIn("usually: python tools/regen-generated.py", self._of((WIN, "failure", _log(WIN, *lines)))[1])
        for name in ci_triage.HINTS:
            self.assertTrue((Path(__file__).parent / f"{name}.py").is_file(), name)

    def test_one_fault_that_stops_every_shard_is_said_once(self) -> None:
        def stopped(job: str, python: str) -> tuple[str, str, str]:
            return job, "failure", _log(job, "PATH: here", "##[endgroup]", f"{python} -m tests.run: error: Duplicate discovered test IDs", "Test hermeticity PASS: unchanged.", "##[error]Process completed with exit code 2.")

        text = self._of(stopped(WIN, "python.exe"), stopped(UBU, "python"))[1]
        self.assertEqual(text.count("Duplicate discovered test IDs"), 1)
        self.assertIn(f'{WIN}, {UBU}: failed without naming a test, in "Run shard"', text)
        self.assertNotIn("PATH: here", text)

    def test_a_lost_machine_a_cancelled_job_and_an_unreadable_log_are_not_test_failures(self) -> None:
        self.assertIn("the machine was lost", self._of((WIN, "failure", None), step="Set up job")[1])
        self.assertIn("the machine was lost", self._of((WIN, "failure", None), step="")[1])
        self.assertIn("cancelled, so it says nothing", self._of((WIN, "cancelled", None))[1])
        self.assertIn("its log could not be read", self._of((WIN, "failure", None))[1])

    def test_a_job_that_failed_is_read_while_the_others_go_on(self) -> None:
        # PR 441, 2026-12-30: two shards were red for ten minutes and the answer was only PENDING.
        hub = Hub([(UBU, "failure", None), (WIN, None, None)], runs=[{**Hub.run_of(HEAD, "", 7), "status": "in_progress", "conclusion": None}])  # type: ignore[list-item]
        hub.whole["0"] = "\n".join(f"2026-12-29T17:13:51.931{at:04d}Z {line}" for at, line in enumerate(FAILED))
        result = ci_triage.triage(hub, "o/r", 5)
        self.assertEqual((result["runs"]["verdict"], [row["test"] for row in result["tests"]]), ("PENDING", ["tests.test_gone", "tests.test_x.C.test_a"]))

    def test_a_run_waiting_for_approval_and_an_older_commits_green_are_told(self) -> None:
        # Salvor #29, 2026-12-28 (108.6): the dispatched run was green, the PR's own waited for a person.
        runs = [Hub.run_of(HEAD, "action_required", 9), Hub.run_of(HEAD, "success", 8, "workflow_dispatch"), Hub.run_of(OLD, "success", 6, "push")]
        result, text = self._of(runs=runs)
        self.assertEqual((result["runs"]["verdict"], result["jobs"]), ("MISSING", []))
        self.assertIn("NEEDS_APPROVAL", text)
        self.assertIn("does not count", text)


class RunInTests(unittest.TestCase):
    """The failed tests, run in a real checkout."""

    def _checkout(self, root: Path) -> str:
        _write(root / "tests" / "__init__.py", "")
        _write(root / "tests" / "test_x.py", "import unittest\n\n\nclass C(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 2)\n\n    def test_b(self):\n        pass\n")
        _write(root / "tests" / "test_y.py", "import unittest\n\n\nclass D(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise ValueError('no')\n\n    def test_c(self):\n        pass\n")
        _write(root / ".gitignore", "__pycache__/\n")
        for words in (("init", "-q"), ("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x")):
            self.assertEqual(subprocess_runner(["git", *words], root).returncode, 0)
        return subprocess_runner(["git", "rev-parse", "HEAD"], root).stdout.strip()

    def test_the_same_commit_reproduces_and_a_changed_one_checks_the_fix(self) -> None:
        a, b, c = "tests.test_x.C.test_a", "tests.test_x.C.test_b", "tests.test_y.D.test_c"
        with resolved_temp_dir() as root:
            head = self._checkout(root)
            first = ci_triage.run_in(subprocess_runner, root, head, [a, b])
            self.assertEqual((first["is_the_head"], first["results"]), (True, {a: "FAILS", b: "PASSES"}))
            whole = ci_triage.run_in(subprocess_runner, root, head, [b, c])
            self.assertEqual(whole["results"], {b: "PASSES", c: "UNKNOWN"})  # the class failed, and no test of it says so itself
            self.assertTrue(any("ValueError: no" in line for line in whole["said"]))
            path = root / "tests" / "test_x.py"
            _write(path, path.read_text(encoding="utf-8").replace("(1, 2)", "(2, 2)"))
            fixed = ci_triage.run_in(subprocess_runner, root, head, [a, b])
            self.assertEqual((fixed["is_the_head"], set(fixed["results"].values())), (False, {"PASSES"}))
            with self.assertRaises(ci_triage.PlanError):
                ci_triage.run_in(lambda *_a: Result(1, "", "not a repository"), root, head, [a])

    def test_a_skipped_test_and_one_whose_subtest_fails_have_not_passed(self) -> None:
        with resolved_temp_dir() as root:
            head = self._checkout(root)
            _write(root / "tests" / "test_z.py", "import unittest\n\n\nclass E(unittest.TestCase):\n    @unittest.skip('not here')\n    def test_s(self):\n        pass\n\n    def test_t(self):\n        with self.subTest(1):\n            self.fail()\n")
            found = ci_triage.run_in(subprocess_runner, root, head, ["tests.test_z.E.test_s", "tests.test_z.E.test_t"])
        self.assertEqual(found["results"], {"tests.test_z.E.test_s": "SKIPPED", "tests.test_z.E.test_t": "FAILS"})

    def test_the_command_ends_with_what_was_found(self) -> None:
        from bridgeforge.cli import main

        lines = [line.replace("tests.test_gone (unittest.loader._FailedTest.tests.test_gone)", "test_b (test_x.C.test_b)") for line in FAILED]

        def run(hub: Hub, *more: str) -> tuple[int, str]:
            out = io.StringIO()
            with mock.patch.object(ci_triage, "subprocess_runner", hub), contextlib.redirect_stdout(out):
                code = main(["ci-triage", "5", "--repo", "o/r", "--python", sys.executable, *more])
            return code, out.getvalue()

        with resolved_temp_dir() as root:
            self._checkout(root)
            hub = Hub([(WIN, "failure", _log(WIN, *lines))])
            self.assertEqual(run(hub)[0], 1)
            code, text = run(hub, "--run-in", str(root))
            self.assertEqual(code, 1, text)
            self.assertIn("not the PR's commit as it stands", text)
            self.assertIn("FAILS: tests.test_x.C.test_a", text)
            path = root / "tests" / "test_x.py"
            _write(path, path.read_text(encoding="utf-8").replace("(1, 2)", "(2, 2)"))
            self.assertEqual(run(hub, "--run-in", str(root))[0], 0)
            lint = Hub([(WIN, "failure", _log(WIN, *lines)), ("Lint", "failure", "Lint\tRun ruff\t2026-12-29T10:00:00Z Found 1 error.")])
            code, text = run(lint, "--run-in", str(root))
            self.assertEqual(code, 1, text)
            self.assertIn("something red or missing above that is no test", text)
        self.assertEqual(run(Hub([], runs=[Hub.run_of(HEAD, "success", 7)]))[0], 0)


if __name__ == "__main__":
    unittest.main()

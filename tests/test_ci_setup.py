"""96.5 C7/C8: CI jobs share one setup step, carry a timeout, run tests buffered, and use the ruff the hooks use.

weekly.yml kept its own copy of the setup steps, drifted from ci.yml's and failed five weeks running (2026-10-19 to
2026-11-16). ruff was unpinned in CI and in the hooks, so a ruff release could fail one and not the other."""
from __future__ import annotations

import contextlib
import io
import json
import re
import tomllib
import unittest
from pathlib import Path

from bridgeforge.source_paths import python_sources
from tests import run_reversed

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SHARED_SETUP = "./.github/actions/setup-bridgeforge"
JOB = re.compile(r"^  ([A-Za-z0-9_-]+):\n", re.MULTILINE)


def jobs(workflow_text: str) -> dict[str, str]:
    """Each job's text under `jobs:`, by job id."""
    body = workflow_text[workflow_text.index("\njobs:\n"):]
    marks = list(JOB.finditer(body))
    return {match.group(1): body[match.end():(marks[i + 1].start() if i + 1 < len(marks) else len(body))]
            for i, match in enumerate(marks)}


def ruff_pin() -> str:
    match = re.search(r'^required-version = "==(.+)"$', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    assert match, "pyproject.toml [tool.ruff] has no required-version pin"
    return match.group(1)


class WorkflowShapeTests(unittest.TestCase):
    def all_jobs(self) -> dict[str, str]:
        found = {}
        for workflow in sorted(WORKFLOWS.glob("*.yml")):
            for job, text in jobs(workflow.read_text(encoding="utf-8")).items():
                found[f"{workflow.name}:{job}"] = text
        self.assertGreater(len(found), 5)
        return found

    def test_every_job_has_a_timeout(self) -> None:
        # Without one, a hung job holds a runner for GitHub's default, six hours.
        for name, text in self.all_jobs().items():
            with self.subTest(job=name):
                self.assertRegex(text, r"\n    timeout-minutes: \d+\n")

    def test_jobs_that_run_the_suite_use_the_shared_setup(self) -> None:
        for name, text in self.all_jobs().items():
            if "bridgeforge.test_guard" not in text:
                continue
            with self.subTest(job=name):
                self.assertIn(f"uses: {SHARED_SETUP}", text)
                self.assertNotIn("actions/setup-java", text)

    def test_the_jdk_is_set_up_only_in_the_shared_action(self) -> None:
        for workflow in sorted(WORKFLOWS.glob("*.yml")):
            with self.subTest(workflow=workflow.name):
                self.assertNotIn("actions/setup-java", workflow.read_text(encoding="utf-8"))
        self.assertIn("actions/setup-java", (ROOT / SHARED_SETUP / "action.yml").read_text(encoding="utf-8"))

    def test_the_job_reader_splits_jobs(self) -> None:
        text = "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: one\n  b-c:\n    runs-on: y\n"
        self.assertEqual(sorted(jobs(text)), ["a", "b-c"])
        self.assertIn("run: one", jobs(text)["a"])
        self.assertNotIn("run: one", jobs(text)["b-c"])


class RuffRuleTests(unittest.TestCase):
    """105.2: security and blind-except rules hold new code; the exceptions for older code only shrink."""
    BASELINE = ROOT / "tests" / "ruff_exceptions_baseline.json"  # take an entry out when its hit goes; never add one

    def setUp(self) -> None:
        self.lint = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]["lint"]

    def test_the_security_and_blind_except_rules_are_on(self) -> None:
        self.assertLessEqual({"S", "BLE"}, set(self.lint["select"]))
        self.assertEqual({code for code in self.lint["ignore"] if code.startswith(("S", "BLE"))}, {"S101", "S110", "S112", "S603", "S607"})

    def test_the_per_file_exceptions_only_shrink(self) -> None:
        entries = self.lint["per-file-ignores"]
        self.assertEqual(entries, json.loads(self.BASELINE.read_text(encoding="utf-8")), "fix the code, or give a `# noqa: CODE - reason` on its line")
        self.assertEqual([path for path in entries if "*" not in path and not (ROOT / path).is_file()], [])

    def test_no_other_way_around_the_rules(self) -> None:
        self.assertEqual({key for key in self.lint if key.startswith("extend-")}, set())
        whole_file = re.compile(r"^\s*#\s*(ruff|flake8)\s*:\s*noqa", re.MULTILINE | re.IGNORECASE)
        self.assertEqual([path.name for path in python_sources(ROOT / "bridgeforge") if whole_file.search(path.read_text(encoding="utf-8"))], [])


class RuffPinTests(unittest.TestCase):
    def test_ci_runs_the_pinned_ruff(self) -> None:
        lint = jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["lint"]
        self.assertIn(f'version: "{ruff_pin()}"', lint)

    def test_the_hooks_and_the_pr_script_run_the_pinned_ruff(self) -> None:
        for path in ("tools/precommit-check.ps1", "tools/prepush-check.ps1"):
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn('"ruff@$ruffPin"', text)
                self.assertIn("required-version", text)
        checks = (ROOT / ".claude" / "skills" / "bridgeforge-pr" / "scripts" / "checks.sh").read_text(encoding="utf-8")
        self.assertIn('uvx "ruff@${RUFF_PIN', checks)
        self.assertIn("required-version", checks)

    def test_the_pr_script_runs_the_tests_that_hold_a_limit(self) -> None:
        # 104.63: they read every module, so only CI's full run found a module over its ceiling.
        checks = (ROOT / ".claude" / "skills" / "bridgeforge-pr" / "scripts" / "checks.sh").read_text(encoding="utf-8")
        named = next(line for line in checks.splitlines() if line.startswith("LIMIT_TESTS=")).split('"')[1].split()
        for module in ("test_module_size", "test_silent_handlers", "test_duplication_audit", "test_safeio_ratchet"):
            self.assertIn(module, named)
        self.assertEqual([name for name in named if not (ROOT / "tests" / f"{name}.py").is_file()], [])


class BufferedRunnerTests(unittest.TestCase):
    def test_suite_runners_buffer_test_output(self) -> None:
        # A passing test's prints buried the failures in CI logs; buffer=True shows a test's output only when it fails.
        for path in ("tests/run_partitioned.py", "tests/run_reversed.py"):
            with self.subTest(path=path):
                self.assertRegex((ROOT / path).read_text(encoding="utf-8"), r"TextTestRunner\([^)]*buffer=True")
        test = jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["test"]
        runs = [line for line in test.splitlines() if line.strip().startswith("run: python -m bridgeforge.test_guard")]
        self.assertEqual(len(runs), 2)  # the Ubuntu shards under coverage, the Windows ones without (96.5 C2)
        for run in runs:
            self.assertIn("tests.run_partitioned --shard", run)

    def test_the_reversed_suite_runs_whole_in_its_parts(self) -> None:
        cases = list(range(11))
        self.assertEqual([case for part in ("1/3", "2/3", "3/3") for case in run_reversed.stretch(cases, part)], cases)
        self.assertEqual(run_reversed.stretch(cases, "1/1"), cases)
        for wrong in ("0/3", "4/3", "3", "a/b", "1/0"):
            with self.subTest(wrong), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as left:
                run_reversed.main(["--part", wrong])
            self.assertEqual(left.exception.code, 2)
        weekly = jobs((WORKFLOWS / "weekly.yml").read_text(encoding="utf-8"))["reversed-order"]
        parts = [int(part) for part in weekly.split("part: [")[1].split("]")[0].split(",")]
        self.assertEqual(parts, list(range(1, len(parts) + 1)))
        self.assertIn(f"run_reversed.py --part ${{{{ matrix.part }}}}/{len(parts)}\n", weekly)


if __name__ == "__main__":
    unittest.main()

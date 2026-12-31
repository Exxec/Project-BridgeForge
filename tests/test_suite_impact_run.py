"""ROADMAP-3 111.2: the tests a change reaches in another project run against the changed code, and only that counts as a pass."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from bridgeforge import suite_graph as graph, suite_impact_run as runner
from bridgeforge.contract_check import GENE_CONSUMERS
from bridgeforge.genome.contract import contract_files, contract_sha256
from bridgeforge.suite_graph import BRIDGEFORGE, GO, REVENANTLIB, SALVOR, SPW, Edge
from bridgeforge.suite_impact_run import FAILED, FAILED_BEFORE, NOT_RUN, PASSED, SAME
from tests.support import resolved_temp_dir, write_text as _write

USES = "import unittest\nfrom bridgeforge.reader import answer\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(answer(), 42)\n"
EDGES = (Edge("code", BRIDGEFORGE, SALVOR, ("bridgeforge/reader.py",), ("salvor/use.py",), ("tests/test_use.py",), graph.COMMIT, "bridgeforge.pin"),
         Edge("notes", BRIDGEFORGE, GO, ("docs/notes",), ("Main.java",), ("NotesTest.java",), graph.COPY, "notes"),
         Edge("numbers", BRIDGEFORGE, SPW, ("bridgeforge/reader.py",), ("spw/x.py",), ("tests/test_x.py",)),
         Edge("back", SALVOR, BRIDGEFORGE, ("salvor/use.py",), ("bridgeforge/reader.py",), ("tests/test_back.py",), graph.COMMIT, "salvor.pin"))


def _reached(*names: str) -> dict:
    return {"changed": [], "reached": [{"producer": edge.producer, "consumer": edge.consumer, "what": edge.what} for edge in EDGES if edge.what in names]}


class RunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())
        self.here, self.old = self.root / "bf", self.root / "old"
        for place in (self.here, self.old):
            _write(place / "bridgeforge/__init__.py", "")
            _write(place / "bridgeforge/reader.py", "def answer():\n    return 42\n")
        _write(self.here / "docs/notes/a.md", "one\n")
        _write(self.root / "go/notes/a.md", "one\n")
        _write(self.root / "salvor/tests/test_use.py", USES)
        self.changed = ["bridgeforge/reader.py"]
        self.folders: dict[str, Path | None] = {BRIDGEFORGE: self.here, SALVOR: self.root / "salvor", GO: self.root / "go", SPW: self.root / "spw"}

    def _run(self, *names: str) -> tuple[list[tuple[str, str]], int]:
        rows = runner.run({**_reached(*names), "changed": self.changed}, self.folders, EDGES, self.here, lambda: self.old)
        self.text = runner.render(rows)
        return [(test["outcome"], test["detail"]) for row in rows for test in row["tests"]], runner.exit_code(rows)

    def test_the_other_projects_test_runs_against_the_changed_code(self) -> None:
        self.assertEqual(self._run("code"), ([(PASSED, "1 tests")], 0))
        _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 41\n")
        told, code = self._run("code")
        self.assertEqual((told[0][0], code), (FAILED, 1))
        self.assertIn("FAILED        Project-Salvor: code: tests/test_use.py: FAIL: test_it", self.text)

    def test_what_failed_before_the_change_too_is_not_blamed_on_it(self) -> None:
        for place in (self.here, self.old):
            _write(place / "bridgeforge/reader.py", "def other():\n    return 41\n")
        told, code = self._run("code")
        self.assertEqual((told[0][0], code), (FAILED_BEFORE, 2))
        self.assertIn("with the code before the change", told[0][1])

    def test_a_new_break_beside_an_old_one_is_this_changes_doing(self) -> None:
        _write(self.root / "salvor/tests/test_use.py", USES + "\n    def test_old(self):\n        self.fail('always')\n")
        self.assertEqual(self._run("code")[0][0][0], FAILED_BEFORE)
        _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 41\n")
        told, code = self._run("code")
        self.assertEqual((told[0][0], code), (FAILED, 1))
        self.assertIn("FAIL: test_it", told[0][1])

    def test_a_test_nobody_recorded_runs_when_it_imports_what_changed(self) -> None:
        _write(self.root / "salvor/salvor/__init__.py", "")
        _write(self.root / "salvor/salvor/more.py", "from bridgeforge.middle import answer\n")
        _write(self.root / "salvor/tests/test_more.py", USES.replace("bridgeforge.reader", "salvor.more"))
        _write(self.root / "salvor/tests/test_nothing.py", "import json\n")
        _write(self.here / "bridgeforge/middle.py", "from .reader import answer\n")
        _write(self.here / "bridgeforge/other.py", "")
        self.changed = ["bridgeforge/other.py"]
        self.assertEqual(self._run("code"), ([(PASSED, "1 tests")], 0))
        self.changed = ["bridgeforge/reader.py"]
        _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 41\n")
        _write(self.root / "salvor/tests/test_use.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n")
        told, code = self._run("code")
        self.assertEqual(([outcome for outcome, _detail in told], code), ([PASSED, FAILED], 1))
        self.assertIn("its other tests that import what changed: tests/test_more.py", self.text)

    def test_a_test_that_stands_in_for_our_code_does_not_pass_it(self) -> None:
        rows = runner.run(_reached("code"), self.folders, (replace(EDGES[0], stand_in=True),), self.here, lambda: self.old)
        self.assertEqual((rows[0]["tests"][0]["outcome"], runner.exit_code(rows)), (NOT_RUN, 2))

    def test_a_copy_equal_to_ours_is_the_same_and_another_one_was_not_run(self) -> None:
        self.assertEqual(self._run("notes"), ([(SAME, "its copy equals ours, so nothing it reads changed")], 0))
        _write(self.here / "docs/notes/a.md", "two\n")
        told, code = self._run("notes")
        self.assertEqual((told[0][0], code), (NOT_RUN, 2))
        self.assertIn("a.md differs", told[0][1])

    def test_what_says_nothing_of_the_change_is_not_run(self) -> None:
        self.assertIn("written by hand", self._run("numbers")[0][0][1])
        self.assertIn("whose own files did not change", self._run("back")[0][0][1])
        self.folders[SALVOR] = None
        self.assertEqual(self._run("code", "numbers"), ([(NOT_RUN, "the project could not be read"), (NOT_RUN, self._run("numbers")[0][0][1])], 2))

    def test_a_test_in_another_language_is_named_and_not_run(self) -> None:
        java = (Edge("code", BRIDGEFORGE, SALVOR, (), (), ("a/UseTest.java",), graph.COMMIT, "p"),)
        rows = runner.run(_reached("code"), self.folders, java, self.here, lambda: self.old)
        self.assertEqual(rows[0]["tests"], [{"test": "a/UseTest.java", "outcome": NOT_RUN, "detail": "not Python: its own CI runs it"}])

    def test_the_gene_contract_is_judged_by_its_consumers_own_tests(self) -> None:
        digest = contract_sha256(contract_files())
        for repo, expected in ((REVENANTLIB, FAILED), (SALVOR, SAME)):
            folder = self.root / repo
            _write(folder / "bridgeforge-pins/gene-contract.sha256", digest + "\n")
            _write(folder / "tests/test_gene_contract.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.fail('no')\n")
            self.assertEqual(runner._contract(repo, folder).outcome, expected, repo)
        self.assertEqual((runner._own_tests(SPW), runner._own_tests(SALVOR)), (["tests/test_gene_contract.py"], []))
        self.assertEqual({one.repo for one in GENE_CONSUMERS}, {edge.consumer for edge in graph.EDGES if edge.pin == graph.CONTRACT})


class JudgeTests(unittest.TestCase):
    def test_only_tests_that_ran_make_a_pass(self) -> None:
        for code, said, outcome in ((0, "Ran 3 tests in 1s\n\nOK\n", PASSED), (0, "Ran 3 tests in 1s\n\nOK (skipped=2)\n", PASSED), (0, "Ran 3 tests in 1s\n\nOK (skipped=3)\n", NOT_RUN),
                                    (5, "Ran 0 tests in 0s\n\nNO TESTS RAN\n", NOT_RUN), (5, "Ran 1 test in 0s\n\nNO TESTS RAN (skipped=1)\n", NOT_RUN), (0, "", NOT_RUN), (1, "ERROR: x\nRan 2 tests in 1s\n\nFAILED (errors=1)\n", FAILED),
                                    (1, "ERROR: x\nRan 2 tests in 1s\n\nFAILED (errors=1, skipped=1)\n", FAILED), (1, "ImportError: no\n", FAILED),
                                    (1, "ERROR: setUpClass (x)\nRan 1 test in 1s\n\nFAILED (errors=1, skipped=1)\n", FAILED), (1, "Ran 1 test in 1s\n\nFAILED (unexpected successes=1)\n", FAILED)):
            with self.subTest(said=said):
                self.assertEqual(runner.judge(code, said).outcome, outcome)
        self.assertEqual(runner.judge(1, "ERROR: x\nRan 2 tests in 1s\n").detail, "ERROR: x")

    def test_a_test_that_does_not_end_is_not_run(self) -> None:
        process = mock.MagicMock(**{"wait.side_effect": subprocess.TimeoutExpired("python", 1), "poll.return_value": 0})
        with mock.patch.object(runner, "start_family", return_value=(process, mock.MagicMock())):
            self.assertEqual(runner.run_test(Path("x"), "tests/test_a.py", Path("y")).outcome, NOT_RUN)


class CommandTests(unittest.TestCase):
    def _git(self, *words: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *words], cwd=self.here, check=True, capture_output=True, text=True).stdout.strip()

    def test_the_command_from_a_commit_to_the_answer(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            self.here = root / "bf"
            _write(self.here / "bridgeforge/__init__.py", "")
            _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 42\n")
            _write(root / "salvor/tests/test_use.py", USES)
            self._git("init", "-q")
            self._git("add", "-A")
            self._git("commit", "-qm", "one")
            start = self._git("rev-parse", "HEAD")
            _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 41\n")

            def command(*words: str) -> tuple[int, str, str]:
                folders = {**{name: None for name in graph.SUITE}, BRIDGEFORGE: self.here, SALVOR: root / "salvor"}
                with (mock.patch.object(graph, "EDGES", EDGES[:1]), mock.patch.object(graph, "fetch_all", return_value=folders), mock.patch("bridgeforge.paths.checkout_root", return_value=self.here),
                      contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said):
                    return main(["suite-graph", *words]), out.getvalue(), said.getvalue()

            code, text, said = command("--changed-since", start, "--run")
            self.assertEqual(code, 1, text + said)
            self.assertIn("FAILED        Project-Salvor: code: tests/test_use.py: FAIL: test_it", text)
            self.assertIn("Project-Salvor tests/test_use.py: FAILED", said)
            _write(self.here / "bridgeforge/reader.py", "def answer():\n    return 40 + 2\n")
            code, text, _said = command("--changed-since", start, "--run", "--json")
            self.assertEqual((code, json.loads(text)["ran"][0]["tests"][0]["outcome"]), (0, PASSED))
            self.assertEqual(command("--changed", "bridgeforge/reader.py", "--run")[0], 2)
            with self.assertRaisesRegex(ValueError, "could not be taken out"):
                runner.code_of(self.here, "no-such-commit", root / "x")


class RenderTests(unittest.TestCase):
    def test_what_needs_action_is_told_before_what_passed(self) -> None:
        rows = [{"consumer": "Exxec/A", "what": "import", "tests": [{"test": name, "outcome": name, "detail": "d"} for name in ("PASSED", "NOT_RUN", "SAME", "FAILED", "FAILED_BEFORE")]}]
        self.assertEqual([line.split()[0] for line in runner.render(rows).splitlines()], ["FAILED", "FAILED_BEFORE", "NOT_RUN", "PASSED", "SAME"])


if __name__ == "__main__":
    unittest.main()

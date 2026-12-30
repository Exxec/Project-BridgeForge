"""`tests/run_mutants.py`: a weak test lets a broken line live, a strengthened one does not, and what proves nothing is counted apart (ROADMAP-3 117.1)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from tests import run_mutants as rm, test_worktrees as made_there
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
CODE = '''LIMIT = 3


def allowed(count, blocked=()):
    if count in blocked:
        raise ValueError("blocked")
    return count <= LIMIT and not count < 0
'''
WEAK = "import unittest\nfrom guard import allowed\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue(allowed(1))\n"
STRONG = WEAK + '''        for count in (3, 0):
            self.assertTrue(allowed(count))
        for count in (4, -1):
            self.assertIs(allowed(count), False)
        with self.assertRaises(ValueError):
            allowed(1, (1,))
'''


class MutantTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        _write(self.repo / "tests/__init__.py", "")
        self.targets()
        self.commit(WEAK)

    def targets(self, **equivalent: str) -> None:
        _write(self.repo / rm.TARGETS, json.dumps({"targets": {"guard.py": ["test_guard"]}, "equivalent": equivalent}))

    def commit(self, test: str, code: str = CODE) -> None:
        _write(self.repo / "guard.py", code)
        _write(self.repo / "tests/test_guard.py", test)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "x", "--allow-empty")

    def run_it(self, *words: str) -> tuple[int, dict, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ):
            for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY"):
                os.environ.pop(name, None)
            code = rm.main(["--here", "--jobs", "4", "--round", "0", "--report", str(self.root / "report.json"), *words], repo=self.repo)
        return code, json.loads((self.root / "report.json").read_text(encoding="utf-8")), out.getvalue()

    def test_a_weak_test_lets_a_fault_live_and_a_strengthened_one_does_not(self) -> None:
        code, report, said = self.run_it()
        self.assertEqual(code, 0)
        survived = {row["name"] for row in report["mutants"] if row["answer"] == rm.SURVIVED}
        self.assertLessEqual({"guard.py:allowed:<= -> <:1", "guard.py:allowed:and -> or:1", "guard.py:allowed:raise ValueError(\"blocked\") -> pass:1", "guard.py:<module>:3 -> 4:1"}, survived)
        self.assertIn("SURVIVED guard.py:allowed:<= -> <:1 (line 7)", said)
        self.assertEqual((self.repo / "guard.py").read_text(encoding="utf-8"), CODE)  # this checkout is never broken
        self.commit(STRONG)
        code, report, _said = self.run_it()
        self.assertEqual((code, report["counts"][rm.SURVIVED], report["counts"][rm.CAUGHT]), (0, 0, report["all"]))

    def test_what_proves_nothing_is_counted_apart(self) -> None:
        mutants = {mutant.name: mutant for mutant in rm.mutants_of("guard.py", rm.committed(self.repo, "guard.py"))}
        one = mutants["guard.py:allowed:<= -> <:1"]

        def answers(test: str) -> str:
            self.commit(test)
            return rm.judge(self.repo, {"guard.py": ["test_guard"]}, [one], 1, 5, quiet=True)[0][0]["answer"]

        when = "import unittest, guard\nBROKEN = b'<= LIMIT' not in open('guard.py', 'rb').read()\n{}\nclass T(unittest.TestCase):\n    def test_it(self):\n        {}\n"
        self.assertEqual(answers(when.format("if BROKEN: raise ImportError('no')", "pass")), rm.INVALID)
        self.assertEqual(answers(when.format("", "BROKEN and self.skipTest('no')")), rm.SKIPPED)
        with mock.patch.multiple(rm, LEAST_SECONDS=3.0, TIMES_BASELINE=0.0):
            self.assertEqual(answers(when.format("import time", "BROKEN and time.sleep(120)")), rm.TIMED_OUT)
        self.assertEqual(rm.judge(self.repo, {"guard.py": ["test_guard"]}, [one], 1, 0, quiet=True)[0][0]["answer"], rm.NOT_RUN)

    def test_a_module_whose_tests_do_not_pass_unbroken_is_not_judged(self) -> None:
        for test in (WEAK.replace("assertTrue", "assertFalse"), WEAK.replace("self.assertTrue(allowed(1))", "self.skipTest('no')"), "import no_such_module\n"):
            self.commit(test)
            code, report, said = self.run_it("--count", "3")
            with self.subTest(test):
                self.assertEqual((code, report["mutants"]), (1, []))
                self.assertIn("NOT JUDGED guard.py", said)

    def test_the_rounds_reach_every_mutant_and_a_name_outlives_a_moved_line(self) -> None:
        mutants = rm.mutants_of("guard.py", CODE.encode())
        moved = rm.mutants_of("guard.py", ("# more\n\nOTHER = 'x'\n" + CODE).encode())
        self.assertEqual([mutant.name for mutant in mutants], [mutant.name for mutant in moved])
        tried = {mutant.name for number in range(len(mutants) // 3 + 1) for mutant in rm.sample(mutants, 3, number)}
        self.assertEqual(tried, {mutant.name for mutant in mutants})
        self.assertEqual(len(rm.sample(mutants, 1000, 5)), len(mutants))

    def test_what_was_judged_equivalent_is_left_out_and_one_that_is_gone_is_named(self) -> None:
        self.targets(**{"guard.py:allowed:<= -> <:1": "why", "guard.py:gone:1 -> 2:1": "why"})
        self.commit(STRONG)
        _code, report, said = self.run_it()
        self.assertNotIn("guard.py:allowed:<= -> <:1", {row["name"] for row in report["mutants"]})
        self.assertIn("not there any more: guard.py:gone:1 -> 2:1", said)

    def test_a_change_takes_the_operator_itself(self) -> None:
        source = "def f(a, b):\n    if (a  # a == b, not in\n            not in b) or 'é' == a:\n        return True\n    return not (a) is  not b\n"
        broken = [source.encode()[:one.start].decode() + one.new + source.encode()[one.end:].decode() for one in rm.mutants_of("m.py", source.encode())]
        for text in (source.replace("\n            not in b", "\n            in b"), source.replace(") or 'é'", ") and 'é'"), source.replace("'é' == a", "'é' != a"), source.replace("return True", "return False"),
                     source.replace("is  not b", "is b"), source.replace("return not (a) is  not b", "return None"), source.replace("not (a)", "(a)")):
            self.assertIn(text, broken)
        self.assertEqual(len(broken), 7)

    def test_a_machine_that_is_kept_must_be_named(self) -> None:
        with mock.patch.dict(os.environ), contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            os.environ.pop("GITHUB_ACTIONS", None)
            rm.main([], repo=self.repo)
        self.assertIn("--here", said.getvalue())

    def test_the_real_list(self) -> None:
        held = json.loads((rm.ROOT / rm.TARGETS).read_text(encoding="utf-8"))
        names = {mutant.name for module in held["targets"] for mutant in rm.mutants_of(module, (rm.ROOT / module).read_bytes())}
        self.assertEqual(set(held["equivalent"]) - names, set())
        self.assertTrue(all(isinstance(reason, str) and reason for reason in held["equivalent"].values()))
        for tests in held["targets"].values():
            self.assertTrue(tests and all((rm.ROOT / f"tests/{name}.py").is_file() for name in tests))


if __name__ == "__main__":
    unittest.main()

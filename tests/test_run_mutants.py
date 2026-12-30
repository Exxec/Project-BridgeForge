"""`tests/run_mutants.py`: a weak test lets a broken line live, a strengthened one does not, and what proves nothing is counted apart (ROADMAP-3 117.1)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import run_mutants as rm, test_worktrees as made_there
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
LAST = "return count <= LIMIT and not count < 0"
LESS = f"guard.py:allowed:<= -> <:{LAST}:1"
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
            code = rm.main(["--here", "--jobs", "4", "--rounds", "1", "--round", "0", "--report", str(self.root / "report.json"), *words], repo=self.repo)
        return code, json.loads((self.root / "report.json").read_text(encoding="utf-8")), out.getvalue()

    def test_a_weak_test_lets_a_fault_live_and_a_strengthened_one_does_not(self) -> None:
        code, report, said = self.run_it()
        self.assertEqual(code, 0)
        survived = {row["name"] for row in report["mutants"] if row["answer"] == rm.SURVIVED}
        self.assertLessEqual({LESS, f"guard.py:allowed:and -> or:{LAST}:1", "guard.py:allowed:raise ValueError(\"blocked\") -> pass:raise ValueError(\"blocked\"):1",
                              "guard.py:<module>:3 -> 4:LIMIT = 3:1"}, survived)
        self.assertIn(f"SURVIVED {LESS} (line 7)", said)
        self.assertEqual((self.repo / "guard.py").read_text(encoding="utf-8"), CODE)  # this checkout is never broken
        self.commit(STRONG)
        code, report, _said = self.run_it()
        self.assertEqual((code, report["counts"][rm.SURVIVED], report["counts"][rm.CAUGHT]), (0, 0, report["all"]))

    def test_what_proves_nothing_is_counted_apart(self) -> None:
        mutants = {mutant.name: mutant for mutant in rm.mutants_of("guard.py", rm.committed(self.repo, "guard.py"))}
        one = mutants[LESS]

        def answers(test: str) -> str:
            self.commit(test)
            return rm.judge(self.repo, {"guard.py": ["test_guard"]}, [one], 1, 5, quiet=True)[0][0]["answer"]

        when = "import unittest, guard\nBROKEN = b'<= LIMIT' not in open('guard.py', 'rb').read()\n{}\nclass T(unittest.TestCase):\n    def test_it(self):\n        {}\n"
        self.assertEqual(answers(when.format("if BROKEN: raise ImportError('no')", "pass")), rm.INVALID)
        self.assertEqual(answers(when.format("", "BROKEN and self.skipTest('no')")), rm.SKIPPED)
        with mock.patch.multiple(rm, LEAST_SECONDS=3.0, TIMES_BASELINE=0.0):
            self.assertEqual(answers(when.format("import time", "BROKEN and time.sleep(120)")), rm.TIMED_OUT)
        self.assertEqual(answers(when.format("def setUpModule():\n    assert not BROKEN", "pass")), rm.CAUGHT)  # unittest then says that it ran no test
        self.assertEqual(rm.judge(self.repo, {"guard.py": ["test_guard"]}, [one], 1, 0, quiet=True)[0][0]["answer"], rm.NOT_RUN)

    def test_a_module_whose_tests_do_not_pass_unbroken_is_not_judged(self) -> None:
        for test in (WEAK.replace("assertTrue", "assertFalse"), WEAK.replace("self.assertTrue(allowed(1))", "self.skipTest('no')"), "import no_such_module\n"):
            self.commit(test)
            code, report, said = self.run_it()
            with self.subTest(test):
                self.assertEqual((code, report["mutants"]), (1, []))
                self.assertIn("NOT JUDGED guard.py", said)

    def test_the_rounds_reach_every_mutant_and_a_name_outlives_a_moved_line(self) -> None:
        mutants = rm.mutants_of("guard.py", CODE.encode())
        moved = rm.mutants_of("guard.py", ("# more\n\nOTHER = 'x'\n" + CODE).encode())
        self.assertEqual([mutant.name for mutant in mutants], [mutant.name for mutant in moved])
        # Each has a week of its own: what comes and goes between two rounds changes nobody else's turn.
        many = rm.mutants_of("m.py", "".join(f"def f{number}(a):\n    return a == {number}\n" for number in range(40)).encode())
        tried = [mutant.name for number in range(100, 107) for mutant in rm.sample(many[number - 100:], 7, number)]
        self.assertLessEqual({mutant.name for mutant in many[7:]}, set(tried))
        self.assertEqual(len(tried), len(set(tried)))
        # The same change in a guard put above it is another mutant, so a reason given for one never covers the other.
        old, new = b"def f(a, b):\n    if a == 0:\n        return 1\n", b"def f(a, b):\n    if b == 9:\n        return 2\n    if a == 0:\n        return 1\n"
        only = {mutant.name for mutant in rm.mutants_of("m.py", new)} - {mutant.name for mutant in rm.mutants_of("m.py", old)}
        self.assertIn("m.py:f:== -> !=:if b == 9::1", only)
        self.assertNotIn("m.py:f:== -> !=:if a == 0::1", only)

    def test_what_a_broken_guard_did_in_the_clone_is_undone_before_the_next(self) -> None:
        code = "from pathlib import Path\ndef remove(name):\n    if name != 'data':\n        Path(name).unlink()\n        Path('left').write_text('x')\ndef a(x):\n    return x > 1\n"
        test = ("import os, unittest, guard\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertFalse(os.path.exists('left'))\n        guard.remove('data')\n"
                "        self.assertTrue(os.path.exists('data'))\n        guard.a(1)\n")
        _write(self.repo / "data", "kept")
        self.commit(test, code)
        mutants = {mutant.name: mutant for mutant in rm.mutants_of("guard.py", code.encode())}
        guard = next(mutant for name, mutant in mutants.items() if ":!= -> ==:" in name)
        other = next(mutant for name, mutant in mutants.items() if ":> -> >=:" in name)
        rows, unjudged = rm.judge(self.repo, {"guard.py": ["test_guard"]}, [guard, other, guard, other], 1, 5, quiet=True)
        self.assertEqual(([row["answer"] for row in rows], unjudged), ([rm.CAUGHT, rm.SURVIVED] * 2, {}))
        self.assertIn("AssertionError", rows[0]["said"])

    def test_tests_that_stop_passing_by_themselves_catch_nothing(self) -> None:
        marker = (self.root / "marker").as_posix()  # what is outside the clone cannot be put back
        self.commit(f"import os, unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertFalse(os.path.exists({marker!r}))\n        if b'<= LIMIT' not in open('guard.py', 'rb').read():\n"
                    f"            open({marker!r}, 'w').close()\n            self.fail('seen')\n")
        code, _report, said = self.run_it("--jobs", "1")
        self.assertEqual(code, 1)
        self.assertIn("NOT JUDGED guard.py: its tests do not pass unbroken after the round", said)

    def test_the_tests_have_folders_of_their_own_and_leave_no_program_running(self) -> None:
        told = self.root / "told.json"
        self.commit(f"import json, os, subprocess, sys, tempfile, unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                    f"        one = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                    f"        Path({str(told)!r}).write_text(json.dumps([one.pid, tempfile.gettempdir(), str(Path.home()), *(os.environ[name] for name in ('LOCALAPPDATA', 'APPDATA'))]))\n        self.fail('and nobody stops it')\n")
        answer, _seconds, _said = rm.run_tests(self.repo, ["test_guard"], 60)
        pid, *folders = json.loads(told.read_text(encoding="utf-8"))
        self.assertEqual(answer, rm.CAUGHT)
        for folder in folders:
            self.assertFalse(Path(folder).exists(), folder)  # made for this run, and gone with it
        import psutil

        def alive() -> bool:
            try:
                return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                return False

        ends = time.monotonic() + 10
        while alive() and time.monotonic() < ends:
            time.sleep(0.1)
        self.assertFalse(alive())

    def test_the_last_words_of_the_tests_decide(self) -> None:
        ran = "Ran 1 test in 0.1s\n\n"
        for code, text, answer in ((0, ran + "OK", rm.SURVIVED), (0, ran + "OK (skipped=1)", rm.SKIPPED), (0, ran + "OK (skipped=2)", rm.SURVIVED), (0, "Ran 0 tests in 0.0s\n\nOK", rm.SKIPPED),
                                   (1, "Ran 9 tests in 1s\n" + ran + "FAILED (failures=1)", rm.CAUGHT), (1, "Ran 0 tests in 0.0s\n\nFAILED (errors=1)", rm.CAUGHT), (3, "", rm.INVALID),
                                   (1, ran + "Traceback", rm.INVALID), (None, ran + "OK", rm.TIMED_OUT), (0, "Ran 9 tests in 1s\nOK\nRan 2 tests in 1s\nOK (skipped=2)", rm.SKIPPED)):
            with self.subTest(text, code=code):
                self.assertEqual(rm.answer_of(code, text), answer)

    def test_the_commit_is_judged_and_github_is_told(self) -> None:
        _write(self.repo / "guard.py", "def allowed(:\n")  # an unfinished change in the checkout
        page = self.root / "page.md"
        with mock.patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_STEP_SUMMARY=str(page)), contextlib.redirect_stdout(io.StringIO()) as said:
            code = rm.main(["--jobs", "4", "--rounds", "1"], repo=self.repo)
        self.assertEqual(code, 0)
        self.assertIn("::warning", said.getvalue())
        self.assertIn(LESS, page.read_text(encoding="utf-8"))
        with contextlib.redirect_stdout(io.StringIO()) as said, mock.patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_STEP_SUMMARY=str(page)):
            self.assertEqual(rm.main(["--minutes", "0", "--rounds", "1"], repo=self.repo), 1)  # nothing ran: neither good news nor silence
        self.assertIn("0 small change(s) no test noticed, ", said.getvalue())

    def test_a_module_without_a_place_to_change_is_named(self) -> None:
        self.commit(STRONG, "from os import sep as allowed\n")
        code, _report, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("NOT JUDGED guard.py: no place", said)

    def test_what_was_judged_equivalent_is_left_out_and_one_that_is_gone_is_named(self) -> None:
        self.targets(**{LESS: "why", "guard.py:gone:1 -> 2:1": "why"})
        self.commit(STRONG)
        _code, report, said = self.run_it()
        self.assertNotIn(LESS, {row["name"] for row in report["mutants"]})
        self.assertIn("not there any more: guard.py:gone:1 -> 2:1", said)

    def test_a_change_takes_the_operator_itself(self) -> None:
        source = "def f(a, b):\n    if (a  # a == b, not in\n            not in b) or 'é' == a:\n        return True\n    return not (a) is  not b\n"
        broken = [source.encode()[:one.start].decode() + one.new + source.encode()[one.end:].decode() for one in rm.mutants_of("m.py", source.encode())]
        for text in (source.replace("\n            not in b", "\n            in b"), source.replace(") or 'é'", ") and 'é'"), source.replace("'é' == a", "'é' != a"), source.replace("return True", "return False"),
                     source.replace("is  not b", "is b"), source.replace("return not (a) is  not b", "return None"), source.replace("not (a)", " (a)")):
            self.assertIn(text, broken)
        self.assertEqual(len(broken), 7)

    def test_brackets_line_ends_marks_and_defaults_are_read_too(self) -> None:
        source = b"\xef\xbb\xbfONE = 1\ndef f(a, b=True, *, c=2):\n    if not (a and b) and a not \\\n        in c:\n        f(a, b=False)\n"
        broken = [source[:one.start] + one.new.encode() + source[one.end:] for one in rm.mutants_of("m.py", source)]
        for old, new in ((b"ONE = 1", b"ONE = 2"), (b"b=True", b"b=False"), (b"c=2", b"c=3"), (b"if not (", b"if  ("), (b"not \\\n        in", b"in"), (b"b=False)", b"b=True)")):
            self.assertIn(source.replace(old, new), broken)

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

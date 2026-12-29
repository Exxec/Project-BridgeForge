"""ROADMAP-3 112.1: a bisection names a commit only when it fails and the one before it passes; everything else is a range."""
from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import suite_bisect, suite_restore
from bridgeforge.agent_command import run_to_end
from bridgeforge.cli import main
from bridgeforge.suite_bisect import BUILD_FAILED, FAILED, FLAKY, OTHER_FAILURE, PASSED, TIMED_OUT, expected_tests, judge, search
from bridgeforge.suite_graph import BRIDGEFORGE, REVENANTLIB, SUITE
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

WORDS = {".": PASSED, "x": FAILED, "?": FLAKY, "b": BUILD_FAILED, "o": OTHER_FAILURE, "t": TIMED_OUT}


class SearchTests(unittest.TestCase):
    def _search(self, line: str, *, runs: int = 99, repeat: int = 1) -> dict:
        def test(commit: str, _code: int | None) -> dict:
            return {"commit": commit, "outcome": WORDS[line[int(commit)]], "runs": repeat, "exit": 1, "said": ""}
        return search([str(n) for n in range(len(line))], test, runs=runs, cost=repeat)

    def test_every_place_of_the_first_bad_commit_is_found_in_few_steps(self) -> None:
        for size in range(2, 20):
            for first in range(1, size):
                found = self._search("." * first + "x" * (size - first))
                self.assertEqual((found["stop"], found["first_bad"], found["last_good"]), ("FOUND", str(first), str(first - 1)))
                self.assertLessEqual(len(found["tested"]), expected_tests(size))

    def test_an_undecided_commit_is_gone_around(self) -> None:
        for line, first in ((".?..xx", "4"), ("..b.xxx", "4"), (".xoox", "1"), ("...t.x", "5")):
            with self.subTest(line=line):
                found = self._search(line)
                self.assertEqual((found["stop"], found["first_bad"]), ("FOUND", first))

    def test_next_to_the_fault_it_leaves_a_range_and_names_no_commit(self) -> None:
        found = self._search("..?bxx")
        self.assertEqual((found["stop"], found["first_bad"], found["last_good"]), ("UNRESOLVED", None, "1"))
        self.assertEqual([(row["commit"], row["outcome"]) for row in found["range"]], [("2", FLAKY), ("3", BUILD_FAILED), ("4", FAILED)])

    def test_the_budget_counts_every_run_and_is_never_passed(self) -> None:
        found = self._search("." * 8 + "x" * 8, runs=9, repeat=2)
        self.assertEqual((found["stop"], found["runs"], found["first_bad"]), ("BUDGET", 8, None))
        self.assertGreater(len(found["range"]), 1)
        found = self._search("...x", runs=3, repeat=2)
        self.assertEqual((found["stop"], found["last_good"], found["range"]), ("BUDGET", None, []))

    def test_an_end_that_is_not_as_stated_stops_it(self) -> None:
        for line, said in (("xx", "the good end 0 is FAILED"), ("..", "the bad end 1 is PASSED"), (".?", "the bad end 1 is FLAKY"), ("bx", "the good end 0 is BUILD_FAILED")):
            found = self._search(line)
            self.assertEqual((found["stop"], found["first_bad"], found["range"]), ("ENDS", None, []))
            self.assertIn(said, found["why"])


class JudgeTests(unittest.TestCase):
    def test_only_the_same_failure_counts_as_the_failure(self) -> None:
        boom = re.compile("boom")
        for runs, code, wanted in (([(0, "")] * 2, 1, PASSED), ([(1, "boom")] * 2, 1, FAILED), ([(1, "boom"), (0, "")], 1, FLAKY), ([(2, "boom")] * 2, 1, OTHER_FAILURE), ([(1, "bang")], 1, OTHER_FAILURE),
                                   ([(None, "boom")], 1, TIMED_OUT), ([(7, "boom")], None, FAILED), ([(7, "boom"), (8, "boom")], None, FLAKY), ([(1, "boom"), (1, "bang")], 1, FLAKY)):
            with self.subTest(runs=runs):
                self.assertEqual(judge(runs, boom, code), wanted)

    def test_a_run_that_does_not_end_is_stopped_with_what_it_started(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "wait.py", "import time; print('on', flush=True); time.sleep(60)")
            ended, said = run_to_end(f'"{sys.executable}" wait.py', root, 3)
            self.assertEqual((ended, said.strip()), (None, "on"))
            self.assertEqual(run_to_end(f'"{sys.executable}" -c "import sys; sys.exit(3)"', root, 60), (3, ""))


class CommandTests(unittest.TestCase):
    """A real project of six commits: the fault comes in with the fourth, which is a merge; the fifth does not build."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = cls.enterClassContext(resolved_temp_dir())
        cls.repo = cls.root / "origin"
        cls.repo.mkdir()
        cls._git("init", "-q", "-b", "main")
        cls.commits = [cls._commit("one", state="good"), cls._commit("two", state="good"), cls._commit("three", state="good")]
        cls._git("checkout", "-q", "-b", "side")
        cls.inside = cls._commit("the edit", state="bad")
        cls._git("checkout", "-q", "main")
        cls._git("merge", "-q", "--no-ff", "-m", "Merge the edit", "side")
        cls.commits += [cls._git("rev-parse", "HEAD"), cls._commit("five", state="bad", build="broken"), cls._commit("six", state="bad", build="")]
        _write(cls.root / "check.py", "import pathlib, sys\nfolder = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None\n"
                                      "if folder: print('lib', (folder / 'a.txt').read_text())\nleft = pathlib.Path('left'); print('left over' if left.exists() else 'clean'); left.write_text('x')\n"
                                      "sys.exit(5 if pathlib.Path('state').read_text() == 'bad' else 0)\n")
        _write(cls.root / "build.py", "import pathlib, sys\nsys.exit(1 if pathlib.Path('build').read_text() == 'broken' else 0)\n")
        cls.run_it = f'"{sys.executable}" "{cls.root / "check.py"}"'

    @classmethod
    def _git(cls, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd or cls.repo, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()

    @classmethod
    def _commit(cls, subject: str, **files: str) -> str:
        for name, text in {"build": "", "subject": subject, **files}.items():
            _write(cls.repo / name, text)
        cls._git("add", "-A")
        cls._git("commit", "-qm", subject)
        return cls._git("rev-parse", "HEAD")

    def _main(self, out: Path, *more: str, good: str = "", bad: str = "main", source: Path | None = None) -> tuple[int, str, str]:
        with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()) as errors:
            code = main(["suite-bisect", "Project-BridgeForge", good or self.commits[0], bad, "--from", str(source or self.repo), "--to", str(out), "--repeat", "1", *more])
        return code, said.getvalue(), errors.getvalue()

    def test_the_merge_that_brought_the_fault_is_named_and_nothing_else_is_touched(self) -> None:
        with resolved_temp_dir() as out:
            before = (self._git("status", "--porcelain"), self._git("worktree", "list"), self._git("rev-parse", "HEAD"))
            code, said, errors = self._main(out, "--run", self.run_it, "--build", f'"{sys.executable}" "{self.root / "build.py"}"', "--match", "clean")
            self.assertEqual((code, before), (0, (self._git("status", "--porcelain"), self._git("worktree", "list"), self._git("rev-parse", "HEAD"))), said + errors)
            self.assertIn(f"first bad commit: {self.commits[3][:12]} Merge the edit", said)
            self.assertIn(f"passes: {self.commits[2][:12]} three", said)
            self.assertIn("] " + self.commits[0][:12] + ": PASSED (", errors)
            [kept] = out.iterdir()  # the result; the checkpoint is gone
            result = json.loads(kept.read_text(encoding="utf-8"))
        self.assertEqual((result["project"], result["good"], result["bad"], result["others"]), (BRIDGEFORGE, self.commits[0], self.commits[5], None))
        self.assertEqual({row["exit"] for row in result["tested"] if row["outcome"] == FAILED}, {5})

    def test_a_used_up_budget_goes_on_from_there(self) -> None:
        with resolved_temp_dir() as out:
            code, said, _errors = self._main(out, "--run", self.run_it, "--runs", "3")
            self.assertEqual((code, said.split(":")[0]), (1, "BUDGET"))
            self.assertIn("it came in with one of", said)
            code, said, errors = self._main(out, "--run", self.run_it, "--runs", "3")
            self.assertEqual((code, said.split(",")[0]), (0, "FOUND"))
            self.assertEqual(errors.count("(from checkpoint)"), 3)

    def test_the_other_projects_come_from_the_record(self) -> None:
        library = self.root / "library"
        _write(library / "a.txt", "recorded")
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "library")):
            self._git(*args, cwd=library)
        spoils = self.root / "spoils.py"  # fails from the commit after the first one that ran with this folder
        _write(spoils, "import pathlib, sys\nused = pathlib.Path(sys.argv[1]) / 'used.txt'\nwas = used.exists(); used.write_text('x')\nsys.exit(5 if was or pathlib.Path('state').read_text() == 'bad' else 0)\n")

        def fetched(record: dict, _target: Path) -> tuple[dict, dict]:
            return {repo: library if repo == REVENANTLIB else None for repo in SUITE}, record["wrong"]

        with resolved_temp_dir() as out:
            record = {"projects": {REVENANTLIB: {"commit": "a" * 40}, BRIDGEFORGE: {"commit": "b" * 40}}, "wrong": {}}
            with mock.patch.object(suite_bisect, "read_record", return_value=record), mock.patch.object(suite_bisect, "fetch_recorded", side_effect=fetched):
                more = ("--run", self.run_it + " {RevenantLib}", "--with", "r.json")
                code, _said, errors = self._main(out, *more)
                self.assertEqual(code, 0, errors)
                [kept] = out.iterdir()
                result = json.loads(kept.read_text(encoding="utf-8"))
                self.assertIn("lib recorded", result["tested"][0]["said"])
                self.assertEqual(result["others"], {REVENANTLIB: "a" * 40})
                spoiled = self._main(out / "again", "--run", f'"{sys.executable}" "{spoils}" {{RevenantLib}}', "--with", "r.json")
                self.assertIn(self.commits[3][:12], spoiled[1], "what one commit's test wrote into the library was seen by the next")
                self.assertFalse((library / "used.txt").exists())
                self.assertIn("needs --with RECORD", self._main(out, "--run", "x {Project-BridgeForge}", "--with", "r.json")[2])  # the project under test has no fixed folder
                record["wrong"] = {REVENANTLIB: "HTTP 404"}
                self.assertEqual(self._main(out, *more)[0::2], (2, "suite-bisect: RevenantLib: HTTP 404\n"))

    def test_what_cannot_be_asked_is_refused(self) -> None:
        with resolved_temp_dir() as out:
            for said, more, ends in (("needs --with RECORD", ("--run", "x {RevenantLib}"), {}), ("is no commit", ("--run", "x"), {"bad": "nowhere"}), ("is no commit", ("--run", "x"), {"good": self.commits[0], "bad": "0" * 40}),
                                     ("not on the main line", ("--run", "x"), {"good": self.inside}), ("not on the main line", ("--run", "x"), {"good": self.commits[4], "bad": self.commits[1]}),
                                     ("are the same", ("--run", "x"), {"good": "main"}), ("--match", ("--run", "x", "--match", "("), {}), ("above 0", ("--run", "x", "--runs", "0"), {}), ("--runs must be 4 or more", ("--run", "x", "--build", "y", "--runs", "3"), {}),
                                     ("above 0", ("--run", "x", "--minutes", "nan"), {}), ("fatal: ", ("--run", "x"), {"source": self.root / "none"})):
                with self.subTest(said=said, ends=ends):
                    code, _out, errors = self._main(out, *more, **ends)
                    self.assertEqual(code, 2)
                    self.assertIn(said, errors)
            self.assertEqual(list(out.iterdir()), [])

    def test_old_code_does_not_see_this_machines_data(self) -> None:
        with resolved_temp_dir() as out, mock.patch.dict("os.environ", {suite_bisect.DATA_ROOT_ENV: "secret-place"}):
            script = out / "env.py"
            _write(script, f"import os, pathlib, sys\nprint(os.environ.get('{suite_bisect.DATA_ROOT_ENV}'))\nsys.exit(pathlib.Path('state').read_text() == 'bad')\n")
            code, _said, _errors = self._main(out / "to", "--run", f'"{sys.executable}" "{script}"')
            text = next((out / "to").iterdir()).read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertNotIn("secret-place", text)

    def _script(self, folder: Path, text: str) -> str:
        _write(folder / "script.py", "import os, pathlib, subprocess, sys\nbad = pathlib.Path('state').read_text() == 'bad'\n" + text)
        return f'"{sys.executable}" "{folder / "script.py"}"'

    def test_an_earlier_answer_of_another_script_is_not_used(self) -> None:
        with resolved_temp_dir() as out:
            run_it = self._script(out, "sys.exit(5 if pathlib.Path('subject').read_text() != 'one' else 0)\n")
            self.assertEqual(self._main(out / "to", "--run", run_it, "--runs", "2")[0], 1)
            run_it = self._script(out, "sys.exit(5 if bad else 0)\n")
            code, said, errors = self._main(out / "to", "--run", run_it)
            self.assertIn(f"first bad commit: {self.commits[3][:12]}", said)
            self.assertEqual((code, errors.count("(from checkpoint)")), (0, 0))

    def test_an_earlier_answer_is_seen_again_before_a_commit_is_named(self) -> None:
        with resolved_temp_dir() as out:
            _write(out / "first", "two")  # a file the command does not name
            run_it = self._script(out, f"names = ['one', 'two', 'three', 'Merge the edit', 'five', 'six']\nfirst = pathlib.Path(r'{out / 'first'}').read_text()\n"
                                       "here = subprocess.run(['git', 'log', '-1', '--format=%s'], capture_output=True, text=True).stdout.strip()\nsys.exit(5 if names.index(here) >= names.index(first) else 0)\n")
            self.assertEqual(self._main(out / "to", "--run", run_it, "--runs", "3")[1].split(":")[0], "BUDGET")
            _write(out / "first", "five")
            code, said, _errors = self._main(out / "to", "--run", run_it)
            self.assertEqual((code, said.split(":")[0]), (1, "CHANGED"))
            self.assertNotIn("first bad commit", said)
            code, said, errors = self._main(out / "to", "--run", run_it)
            self.assertEqual((code, errors.count("(from checkpoint)")), (0, 0))
            self.assertIn(f"first bad commit: {self.commits[4][:12]}", said)

    def test_what_a_test_leaves_in_git_or_read_only_does_not_reach_the_next_commit(self) -> None:
        with resolved_temp_dir() as out:
            run_it = self._script(out, "odd = subprocess.run(['git', 'config', 'test.mode'], capture_output=True, text=True).stdout\nsubprocess.run(['git', 'config', 'test.mode', 'odd'], check=True)\n"
                                       "odd += subprocess.run(['git', 'branch', '-r', '--list', '*odd'], capture_output=True, text=True).stdout\nsubprocess.run(['git', 'push', '-q', 'origin', 'HEAD:refs/heads/odd'])\n"
                                       "locked = pathlib.Path('sub/locked'); locked.parent.mkdir(); locked.write_text('x'); locked.chmod(0o444)\nsys.exit(5 if bad or odd else 0)\n")
            code, said, errors = self._main(out / "to", "--run", run_it)
            self.assertIn(f"first bad commit: {self.commits[3][:12]}", said, errors)
            self.assertNotIn("is left for the end", errors)

    def test_a_caller_that_is_a_git_hook_keeps_its_own_repository(self) -> None:
        with resolved_temp_dir() as out:
            mine = out / "mine"
            _write(mine / "a", "x")
            for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "mine")):
                self._git(*args, cwd=mine)
            config, objects = (mine / ".git" / "config").read_bytes(), sorted(self.repo.glob(".git/objects/??/*"))
            before = [(path.stat().st_mode, path.stat().st_nlink) for path in objects]
            run_it = self._script(out, "subprocess.run(['git', 'config', 'leak.x', '1'], check=True)\nsys.exit(5 if bad else 0)\n")
            with mock.patch.dict("os.environ", {"GIT_DIR": str(mine / ".git"), "GIT_WORK_TREE": str(mine)}):
                code, said, errors = self._main(out / "to", "--run", run_it)
            self.assertEqual((code, (mine / ".git" / "config").read_bytes()), (0, config), said + errors)
            self.assertEqual([(path.stat().st_mode, path.stat().st_nlink) for path in objects], before)

    def test_a_clone_on_this_disk_shares_no_file_with_its_source(self) -> None:
        with resolved_temp_dir() as out:
            suite_restore.clone_history(str(self.repo), out / "copy")
            self.assertEqual({path.stat().st_nlink for path in (out / "copy" / ".git" / "objects").rglob("*") if path.is_file()}, {1})

    def test_builds_count_as_runs(self) -> None:
        with resolved_temp_dir() as out:
            code, said, errors = self._main(out, "--run", self.run_it, "--build", f'"{sys.executable}" -c ""', "--runs", "5")
            self.assertEqual((code, said.splitlines()[0]), (1, "BUDGET: 4 of 5 runs used, 4 run(s) in this call"), errors)

    def test_a_commit_that_cannot_be_checked_out_is_gone_around(self) -> None:
        real = suite_bisect.clone_at

        def clone_at(source: Path, commit: str, folder: Path) -> None:
            if commit == self.commits[2]:
                raise suite_bisect.Inaccessible("invalid path 'a:b'")
            real(source, commit, folder)

        with resolved_temp_dir() as out, mock.patch.object(suite_bisect, "clone_at", side_effect=clone_at):
            code, said, _errors = self._main(out, "--run", self.run_it)
        self.assertEqual((code, said.split(":")[0]), (1, "UNRESOLVED"))
        self.assertIn(f"{self.commits[2][:12]} NO_CHECKOUT", said)

    def test_an_end_that_is_not_as_stated_shows_what_it_said(self) -> None:
        with resolved_temp_dir() as out:
            code, said, _errors = self._main(out, "--run", self._script(out, "print('no module named x'); sys.exit(1)\n"))
        self.assertEqual((code, said.split(":")[0]), (1, "ENDS"))
        self.assertIn("the end of its output:\n  no module named x\n", said)
        self.assertIn("note: without --match", said)

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe looks in the current folder")
    def test_a_script_of_the_checkout_is_found_by_its_name(self) -> None:
        with resolved_temp_dir() as out, mock.patch.dict("os.environ", {suite_bisect.NO_CURRENT_FOLDER: "1"}):
            _write(out / "origin" / "check.bat", "@exit /b 0\n")
            for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "good")):
                self._git(*args, cwd=out / "origin")
            good = self._git("rev-parse", "HEAD", cwd=out / "origin")
            _write(out / "origin" / "check.bat", "@exit /b 5\n")
            self._git("commit", "-qam", "bad", cwd=out / "origin")
            code, said, errors = self._main(out / "to", "--run", "check.bat", good=good, source=out / "origin")
        self.assertEqual(code, 0, said + errors)


if __name__ == "__main__":
    unittest.main()

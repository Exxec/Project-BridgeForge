"""`tests/behaviour_map.py`: a command no test runs and a refusal no test reaches are named, and what a test only passes through is no check (ROADMAP-3 114.1)."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests import behaviour, behaviour_map as bm
from tests.support import resolved_temp_dir, write_text as _write

CODE = '''def _main(parser, value):
    if value < 0:
        raise ValueError("below nothing")
    if value > 9:
        return 2
    if value == 5:
        parser.error("not five")
    try:
        return int(value)
    except TypeError:
        raise
'''


def small_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    groups = parser.add_subparsers(dest="command")
    live = groups.add_parser("live").add_subparsers(dest="action")
    for name in ("wait", "hold"):
        live.add_parser(name)
    groups.add_parser("scan").add_argument("mod")
    return parser


class RecorderTests(unittest.TestCase):
    def test_a_command_is_known_by_its_words_and_how_it_ended(self) -> None:
        self.assertEqual(behaviour.leaves(small_parser()), ["live wait", "live hold", "scan"])
        for words, name in ((["live", "wait"], "live wait"), (["scan", "live"], "scan"), (["live"], "live"), (["--help"], "")):
            self.assertEqual(behaviour.command_of(small_parser(), words), name)

        def main(argv: list[str] | None = None) -> int:
            if argv == ["live", "wait"]:
                raise SystemExit(2)
            if argv == ["live", "hold"]:
                raise OSError("x")
            return 0

        recorder = behaviour.Recorder()
        recorded = recorder._main(main, small_parser)
        self.assertEqual(recorded(["scan", "x"]), 0)
        for words, error in ((["live", "wait"], SystemExit), (["live", "hold"], OSError)):
            with self.assertRaises(error):
                recorded(words)
        self.assertEqual(recorder.commands, {"scan": {"0"}, "live wait": {"2"}, "live hold": {"raised"}})

    def test_the_program_a_test_starts(self) -> None:
        for executable, args, name in ((None, ["C:\\jdk\\bin\\javac.exe", "x"], "javac"), ("/usr/bin/git", ["git"], "git"), (None, '"C:\\Program Files\\jdk\\java.exe" -jar x', "java"), (None, "gh run list", "gh"), (None, 5, None)):
            self.assertEqual(behaviour._program(executable, args), name)

    def test_a_shard_writes_what_its_tests_did(self) -> None:
        """In a process of its own: the recorder stays for the rest of one."""
        with resolved_temp_dir() as root:
            _write(root / "test_made.py", "import subprocess, sys, unittest\nfrom unittest import mock\nfrom bridgeforge.cli import main\nclass T(unittest.TestCase):\n"
                   "    def test_checks(self):\n        self.assertNotEqual(1, 0)\n"
                   "    def test_fails_a_command(self):\n        with self.assertRaises(SystemExit):\n            main(['scan'])\n"
                   "    def test_only_runs(self):\n        subprocess.run([sys.executable, '-c', ''], check=True)\n"
                   "    def test_asks_a_stand_in(self):\n        one = mock.Mock()\n        one()\n        one.assert_called_once()\n"
                   "    def test_skipped(self):\n        self.skipTest('no Java')\n")
            code = f"import sys; sys.path[:0] = [{str(root)!r}, {str(bm.ROOT)!r}]; from tests import run_partitioned; sys.exit(run_partitioned.main(['--modules', 'test_made', '--behaviour', {str(root / 'out.json')!r}]))"
            done = subprocess.run([sys.executable, "-c", code], cwd=bm.ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            record = json.loads((root / "out.json").read_text(encoding="utf-8"))
        checks = {name.rpartition(".")[2]: count > 0 for name, count in record["checks"].items()}
        self.assertEqual(checks, {"test_checks": True, "test_fails_a_command": True, "test_only_runs": False, "test_asks_a_stand_in": True, "test_skipped": False})
        self.assertEqual(record["commands"], {"scan": ["2"]})
        self.assertEqual(list(record["skipped"].values()), ["no Java"])
        self.assertTrue(any(name.startswith("python") for name in record["programs"]), record["programs"])


class MapTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        _write(self.root / "bridgeforge/x.py", CODE)
        self.baseline()

    def baseline(self, **more: object) -> None:
        _write(self.root / bm.BASELINE, json.dumps({"boundaries": {"git": "commits", "gh": "GitHub"}, "commands_never_run": [], "commands_that_never_fail": [], "tests_without_a_check": [], "unreached_refusals": {}, **more}))

    def record(self, name: str, **more: object) -> Path:
        whole = {"schema_version": 1, "commands": {"live wait": ["0", "2"], "live hold": ["0", "2"], "scan": ["0", "1"]}, "programs": ["git", "gh"], "checks": {"t.a": 3}, "skipped": {}, **more}
        _write(self.root / name, json.dumps(whole))
        return self.root / name

    def run_it(self, *words: object, missing: tuple[int, ...] = ()) -> tuple[int, str]:
        _write(self.root / "coverage.json", json.dumps({"files": {"bridgeforge/x.py": {"missing_lines": list(missing)}}}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch("bridgeforge.cli.build_parser", small_parser), mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            code = bm.main([*map(str, words), "--coverage", str(self.root / "coverage.json")], root=self.root)
        return code, out.getvalue()

    def test_an_uncovered_command_and_a_missing_failure_check_are_named(self) -> None:
        self.assertEqual(self.run_it(self.record("a.json"))[0], 0)
        code, said = self.run_it(self.record("a.json", commands={"live wait": ["0"], "scan": ["0", "1"]}), missing=(3, 5))
        self.assertEqual(code, 1)
        self.assertIn("Command(s) no test runs: live hold", said)
        self.assertIn("Command(s) no test sees fail: live wait", said)
        self.assertIn("bridgeforge/x.py has 2, 0 allowed: line 3: _main: raise ValueError('below nothing'); line 5: _main: return 2", said)

    def test_what_counts_as_a_refusal(self) -> None:
        self.assertEqual([line for _text, line in bm.refusals(CODE)], [3, 5, 7])

    def test_a_test_that_checks_nothing_is_not_one_that_was_skipped(self) -> None:
        one = self.record("a.json", checks={"t.a": 0, "t.b": 0, "t.c": 0}, skipped={"t.b": "no Java", "t.c": "no Java"})
        other = self.record("b.json", checks={"t.b": 2, "t.c": 0}, skipped={"t.c": "no Java"})
        code, said = self.run_it(one, other)
        self.assertEqual(code, 1)
        self.assertIn("Test(s) that check nothing: t.a", said)
        self.assertNotIn("t.b", said)
        self.assertNotIn("t.c", said)
        self.assertIn("2 test(s) ran, 1 were skipped on every system", said)

    def test_the_baseline_allows_what_was_so_and_can_only_lose(self) -> None:
        self.baseline(commands_never_run=["live hold", "scan"], unreached_refusals={"bridgeforge/x.py": 2, "bridgeforge/gone.py": 1})
        code, said = self.run_it(self.record("a.json", commands={"live wait": ["0", "2"], "scan": ["1"]}, programs=["git"]), "--write", missing=(3,))
        self.assertEqual(code, 0)
        for text in ("can lose commands_never_run: scan", "bridgeforge/x.py has 1, not 2", "bridgeforge/gone.py has 0, not 1", "No test really starts gh: GitHub"):
            self.assertIn(text, said)
        kept = json.loads((self.root / bm.BASELINE).read_text(encoding="utf-8"))
        self.assertEqual((kept["commands_never_run"], kept["unreached_refusals"], list(kept["boundaries"])), (["live hold"], {"bridgeforge/x.py": 1}, ["git", "gh"]))

    def test_a_record_that_cannot_be_read_is_an_error(self) -> None:
        _write(self.root / "bad.json", '{"schema_version": 2}')
        for name in ("bad.json", "none.json"):
            self.assertEqual(self.run_it(self.root / name)[0], 2)

    def test_the_real_baseline_names_commands_that_exist(self) -> None:
        from bridgeforge.cli import build_parser

        kept = json.loads((bm.ROOT / bm.BASELINE).read_text(encoding="utf-8"))
        self.assertLessEqual({*kept["commands_never_run"], *kept["commands_that_never_fail"]}, set(behaviour.leaves(build_parser())))
        self.assertTrue(all((bm.ROOT / name).is_file() for name in kept["unreached_refusals"]))


if __name__ == "__main__":
    unittest.main()

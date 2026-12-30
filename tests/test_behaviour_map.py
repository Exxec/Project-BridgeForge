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
    if value == 6: raise KeyError(value)
    try:
        return int(value)
    except TypeError:
        raise
'''
ONE_LINE = f"_main: raise KeyError(value){bm.ON_ONE_LINE}"


def small_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    groups = parser.add_subparsers(dest="command")
    live = groups.add_parser("live").add_subparsers(dest="action", required=True)
    for name in ("wait", "hold"):
        live.add_parser(name)
    groups.add_parser("scan").add_argument("mod")
    return parser


class RecorderTests(unittest.TestCase):
    def test_a_command_is_known_by_its_words_and_how_it_ended(self) -> None:
        self.assertEqual(behaviour.leaves(small_parser()), ["live wait", "live hold", "scan"])
        for words, name in ((["live", "wait"], "live wait"), (["scan", "live"], "scan"), (["live"], "live"), (["--help"], "")):
            self.assertEqual(behaviour.command_of(small_parser(), words), name)
        alone = argparse.ArgumentParser()
        alone.add_subparsers(required=True).add_parser("inbox").add_subparsers().add_parser("answer")
        self.assertEqual(behaviour.leaves(alone), ["inbox", "inbox answer"])  # the group does something by itself too

        def handler(args: argparse.Namespace) -> int | None:
            how = args.mod
            if isinstance(how, BaseException):
                raise how
            return how

        def main(argv: list[str] | None = None) -> int:
            args = small_parser().parse_args(argv)
            args.mod = self.how
            return dispatched(args) or 0

        recorder = behaviour.Recorder()
        recorded, dispatched = recorder._main(main, small_parser), recorder._dispatch(handler)
        for words in (["scan", "--help"], ["scan", "x", "--no-such-option"], ["live"]):  # answered before the command is asked
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                recorded(words)
        self.assertEqual(recorder.commands, {})
        for how, ended in ((0, "0"), (2, "2"), (None, "2"), (SystemExit(3), "3"), (SystemExit("text"), "1"), (SystemExit(None), "0"), (OSError("x"), "raised")):
            recorder.commands.clear()
            self.how = how
            with self.subTest(how), contextlib.suppress(SystemExit, OSError):
                recorded(["live", "wait"])
            self.assertEqual(recorder.commands, {"live wait": {ended}})

    def test_the_program_a_test_starts(self) -> None:
        for executable, args, name in ((None, ("C:\\jdk\\bin\\javac.exe", "x"), "javac"), ("/usr/bin/git", ["git"], "git"), (None, '"C:\\Program Files\\jdk\\java.exe" -jar x', "java"), (None, "gh run list", "gh"), (None, 5, None)):
            self.assertEqual(behaviour._program(executable, args), name)

    def test_a_shard_writes_what_its_tests_did(self) -> None:
        """In a process of its own: the recorder stays for the rest of one."""
        with resolved_temp_dir() as root:
            _write(root / "test_made.py", "import subprocess, sys, unittest\nfrom unittest import mock\nfrom bridgeforge.cli import main\nclass T(unittest.TestCase):\n"
                   "    def test_checks(self):\n        self.assertNotEqual(1, 0)\n"
                   "    def test_fails_a_command(self):\n        with self.assertRaises(SystemExit):\n            main(['target', 'show', '--no'])\n"
                   "    def test_a_command(self):\n        self.assertIn(main(['owner-inbox', '--queue', 'no-such-folder']), (0, 1, 2))\n"
                   "    def test_only_fails(self):\n        try:\n            self.fail('x')\n        except AssertionError:\n            return\n"
                   "    def test_not_started(self):\n        with self.assertRaises(OSError):\n            subprocess.run(['C:/no/where/javac.exe'])\n"
                   "    def test_only_runs(self):\n        subprocess.run([sys.executable, '-c', ''], check=True)\n"
                   "    def test_asks_a_stand_in(self):\n        one = mock.Mock()\n        one()\n        one.assert_called_once()\n"
                   "    def test_skipped(self):\n        self.skipTest('no Java')\n")
            code = f"import sys; sys.path[:0] = [{str(root)!r}, {str(bm.ROOT)!r}]; from tests import run_partitioned; sys.exit(run_partitioned.main(['--modules', 'test_made', '--behaviour', {str(root / 'out.json')!r}]))"
            done = subprocess.run([sys.executable, "-c", code], cwd=bm.ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            record = json.loads((root / "out.json").read_text(encoding="utf-8"))
        checks = {name.rpartition(".")[2]: count > 0 for name, count in record["checks"].items()}
        self.assertEqual(checks, {"test_checks": True, "test_fails_a_command": True, "test_a_command": True, "test_only_fails": True, "test_not_started": True, "test_only_runs": False, "test_asks_a_stand_in": True, "test_skipped": False})
        self.assertEqual(list(record["commands"]), ["owner-inbox"])  # the wrong option never reached `target show`
        self.assertEqual(record["shard"], "1/1")
        self.assertNotIn("javac", record["programs"])
        self.assertEqual(list(record["skipped"].values()), ["no Java"])
        self.assertTrue(any(name.startswith("python") for name in record["programs"]), record["programs"])

    def test_the_hook_can_start_the_file_by_its_path(self) -> None:
        done = subprocess.run([sys.executable, "-I", str(bm.ROOT / "tests/run_partitioned.py"), "--help"], cwd=bm.ROOT / "tests", capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_failed_check_counts_and_is_told_without_the_recorder(self) -> None:
        recorder = behaviour.Recorder()
        fail = recorder._counts(self.fail)
        recorder.begin()
        with self.assertRaises(AssertionError):
            fail("x")
        recorder.end("t")
        self.assertEqual(recorder.checks, {"t": 1})
        self.assertIn("__unittest", vars(behaviour))


class MapTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        _write(self.root / "bridgeforge/x.py", CODE)
        self.excluded: list[int] = []
        self.baseline()

    def baseline(self, **more: object) -> None:
        _write(self.root / bm.BASELINE, json.dumps({"systems": ["linux"], "boundaries": {"git": "commits", "gh": "GitHub"}, "commands_never_run": [], "commands_that_never_fail": [], "commands_that_never_work": [], "tests_without_a_check": [], "unreached_refusals": {"bridgeforge/x.py": [ONE_LINE]}, **more}))

    def record(self, name: str, **more: object) -> Path:
        whole = {"schema_version": 1, "platform": "linux", "shard": "1/1", "commands": {"live wait": ["0", "2"], "live hold": ["0", "2"], "scan": ["0", "1"]}, "programs": ["git", "gh"], "checks": {"t.a": 3}, "skipped": {}, **more}
        _write(self.root / name, json.dumps(whole))
        return self.root / name

    def run_it(self, *words: object, missing: tuple[int, ...] = ()) -> tuple[int, str]:
        _write(self.root / "coverage.json", json.dumps({"files": {str(self.root / "bridgeforge" / "x.py"): {"missing_lines": list(missing), "excluded_lines": self.excluded}}}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch("bridgeforge.cli.build_parser", small_parser), mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            code = bm.main([*map(str, words), "--coverage", str(self.root / "coverage.json")], root=self.root)
        return code, out.getvalue()

    def test_an_uncovered_command_and_a_missing_failure_check_are_named(self) -> None:
        self.assertEqual(self.run_it(self.record("a.json"))[0], 0)
        code, said = self.run_it(self.record("a.json", commands={"live wait": ["0", "raised"], "scan": ["1"]}), missing=(3, 5))
        self.assertEqual(code, 1)
        self.assertIn("Command(s) no test runs: live hold", said)
        self.assertIn("Command(s) no test sees fail: live wait", said)
        self.assertIn("Command(s) no test sees work: scan", said)
        self.assertIn("Refusal no test reaches: bridgeforge/x.py line 3: _main: raise ValueError('below nothing')", said)
        self.assertIn("Refusal no test reaches: bridgeforge/x.py line 5: _main: return 2", said)

    def test_one_refusal_does_not_take_the_place_of_another(self) -> None:
        self.baseline(unreached_refusals={"bridgeforge/x.py": ["_main: return 2", ONE_LINE]}, commands_never_run=["scan"])
        one = self.record("a.json")
        self.assertEqual(self.run_it(one, missing=(5,))[0], 0)
        code, said = self.run_it(one, missing=(3,))
        self.assertEqual(code, 1)
        self.assertIn("line 3: _main: raise ValueError", said)
        self.assertIn("can lose unreached_refusals: bridgeforge/x.py: _main: return 2", said)
        self.assertEqual(self.run_it(self.record("a.json", commands={"scan": ["0", "1"]}))[0], 1)  # one name in the list allows no other
        self.excluded = [7]
        self.assertIn("line 7: _main: parser.error('not five')", self.run_it(one)[1])
        self.baseline(unreached_refusals={})
        self.assertIn(ONE_LINE, self.run_it(one)[1])

    def test_the_shards_are_put_together_and_all_must_be_there(self) -> None:
        self.baseline(systems=["linux", "win32"])
        one = self.record("a.json", shard="1/2", commands={"live wait": ["2"], "live hold": ["0", "2"]}, checks={"t.a": 3})
        two = self.record("b.json", shard="2/2", commands={"live wait": ["0"], "scan": ["0", "1"]}, checks={"t.b": 1}, programs=["gh"])
        other = self.record("c.json", platform="win32", commands={"live wait": ["0"]}, checks={"t.a": 0, "t.b": 1}, programs=[])
        code, said = self.run_it(one, two, other)
        self.assertEqual((code, "really starts" in said), (0, False), said)
        for some, missing in (((one, other), "linux shard 2/2"), ((two, other), "linux shard 1/2"), ((one, two), "win32 shard 1/1")):
            code, said = self.run_it(*some)
            self.assertEqual(code, 2)
            self.assertIn(missing, said)
            self.assertIn(self.run_it(*some, "--partial")[0], (0, 1))
        with self.assertRaises(SystemExit):
            self.run_it(one, "--partial", "--write")

    def test_the_workflow_measures_what_the_map_asks_for(self) -> None:
        text = (bm.ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        job = text[text.index("\n  coverage:"):text.index("\n  test:")]
        self.assertIn("install: '. coverage'", job)  # the command line cannot be built without the package's dependencies
        self.assertIn("pattern: behaviour-*", job)
        self.assertNotIn("name: behaviour-", job)  # a second attempt would read the report as a record
        self.assertEqual(text.count("--behaviour "), 2)
        systems = json.loads((bm.ROOT / bm.BASELINE).read_text(encoding="utf-8"))["systems"]
        self.assertEqual(systems, ["linux", "win32"])

    def test_the_summary_on_github_names_what_is_new(self) -> None:
        page = self.root / "page.md"
        with mock.patch("bridgeforge.cli.build_parser", small_parser), mock.patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(page)), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bm.main([str(self.record("a.json", checks={"t.a": 0}))], root=self.root), 1)
        self.assertIn("## What no test touches\n\n- Test(s) that check nothing: t.a", page.read_text(encoding="utf-8"))

    def test_what_counts_as_a_refusal(self) -> None:
        self.assertEqual([line for _text, line in bm.refusals(CODE)], [3, 5, 7, 8])
        self.assertEqual([text for text, _line in bm.refusals(CODE) if text.endswith(bm.ON_ONE_LINE)], [ONE_LINE])
        self.assertEqual(bm.refusals("def f(helper):\n    helper.error('x')\n    return 1\n"), [])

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
        self.baseline(commands_never_run=["live hold", "scan"], unreached_refusals={"bridgeforge/x.py": ["_main: return 2", "_main: raise ValueError('below nothing')", ONE_LINE], "bridgeforge/gone.py": ["f: return 2"]})
        code, said = self.run_it(self.record("a.json", commands={"live wait": ["0", "2"], "scan": ["0", "1"]}, programs=["git"]), "--write", missing=(3,))
        self.assertEqual(code, 0)
        for text in ("can lose commands_never_run: scan", "bridgeforge/x.py: _main: return 2", "bridgeforge/gone.py: f: return 2", "No test really starts gh: GitHub"):
            self.assertIn(text, said)
        kept = json.loads((self.root / bm.BASELINE).read_text(encoding="utf-8"))
        self.assertEqual((kept["commands_never_run"], kept["unreached_refusals"], list(kept["boundaries"])), (["live hold"], {"bridgeforge/x.py": ["_main: raise ValueError('below nothing')", ONE_LINE]}, ["git", "gh"]))

    def test_a_record_that_cannot_be_read_is_an_error(self) -> None:
        self.record("bad.json", schema_version=2)
        for name in ("bad.json", "none.json"):
            self.assertEqual(self.run_it(self.root / name)[0], 2)
        with mock.patch.dict(sys.modules, {"bridgeforge.cli": None}), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bm.main([str(self.record("a.json"))], root=self.root), 2)

    def test_the_real_baseline_names_commands_that_exist(self) -> None:
        from bridgeforge.cli import build_parser

        kept = json.loads((bm.ROOT / bm.BASELINE).read_text(encoding="utf-8"))
        self.assertLessEqual({*kept["commands_never_run"], *kept["commands_that_never_fail"], *kept["commands_that_never_work"]}, set(behaviour.leaves(build_parser())))
        self.assertTrue(all((bm.ROOT / name).is_file() for name in kept["unreached_refusals"]))


if __name__ == "__main__":
    unittest.main()

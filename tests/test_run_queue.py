"""ROADMAP-3 128.3: one queue for every kind of live run, with made-up commands, gate and game."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.live import idle_gate
from bridgeforge.live.run_queue import FAILED, PASSED, SKIPPED, STOPPED, execute, read_plan, run_queue
from tests.support import resolved_temp_dir


class _Rig:
    """Stands in for the commands: `codes` gives an exit code (or output) per word, and every start is remembered."""

    def __init__(self, folder: Path, runs: list[dict], **codes: object) -> None:
        self.plan, self.out, self.codes, self.started = folder / "plan.json", folder / "out" / "queue.json", codes, []
        self.gates: list[int] = []
        self.game_open = False
        self.plan.write_text(json.dumps({"runs": runs}), encoding="utf-8")

    def run(self, command: list[str], log: Path, _seconds: float) -> int | None:
        self.started.append(command[0])
        answer = self.codes.get(command[0], 0)
        if isinstance(answer, str):
            log.write_text(answer, encoding="utf-8")
            return 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    def queue(self, **options) -> dict:
        gate = lambda: self.gates.pop(0) if self.gates else idle_gate.READY  # noqa: E731
        return run_queue(self.plan, self.out, quiet=True, gate=gate, runner=self.run, running=lambda: self.game_open, **options)


def _results(result: dict) -> dict[str, str]:
    return {row["id"]: row["result"] for row in result["runs"]}


class RunQueueTests(unittest.TestCase):
    def test_a_failed_run_stops_what_depends_on_it_and_nothing_else(self):
        runs = [{"id": "A", "command": ["a"]}, {"id": "A2", "command": ["a2"], "after": ["A"]},
                {"id": "A3", "command": ["a3"], "after": ["A2"]}, {"id": "B", "command": ["b"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, a=1)
            result = rig.queue()
        self.assertEqual(_results(result), {"A": FAILED, "A2": SKIPPED, "A3": SKIPPED, "B": PASSED})
        self.assertEqual(rig.started, ["a", "b"])
        self.assertIsNone(result["stopped"])
        self.assertEqual([row["id"] for row in result["attention"]], ["A", "A2", "A3"])

    def test_a_pause_stops_all_and_the_same_command_goes_on_without_repeating_a_failure(self):
        runs = [{"id": name, "command": [name.lower()]} for name in "ABC"]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, a=1)
            rig.gates = [idle_gate.READY, idle_gate.PAUSED]
            first = rig.queue()
            self.assertEqual((first["stopped"], first["not_played"]), ("live testing is paused", ["B", "C"]))
            second = rig.queue()
            self.assertEqual(rig.started, ["a", "b", "c"])
            self.assertEqual(_results(second), {"A": FAILED, "B": PASSED, "C": PASSED})
            self.assertFalse(rig.out.with_name("queue.partial.jsonl").exists())

    def test_a_computer_in_use_stops_the_queue(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}])
            rig.gates = [idle_gate.NOT_IDLE]
            self.assertEqual(rig.queue()["stopped"], "the computer was not free in time")
        self.assertEqual(rig.started, [])

    def test_an_interrupted_run_stops_the_queue_puts_the_rig_back_and_is_played_again(self):
        runs = [{"id": "A", "command": ["a"], "put_back": ["back"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, a="verdict LIVE_INTERRUPTED at campaign")
            result = rig.queue(record=True)
            self.assertEqual(_results(result), {"A": STOPPED})
            self.assertIn("a person used the computer during A", result["stopped"])
            self.assertEqual(rig.started, ["a", "back"])
            rig.codes = {}
            self.assertEqual(_results(rig.queue(record=True)), {"A": PASSED, "B": PASSED})

    def test_the_rig_is_put_back_after_a_failure_and_a_failed_put_back_stops_the_queue(self):
        runs = [{"id": "A", "command": ["a"], "put_back": ["back"]}, {"id": "B", "command": ["b"], "put_back": ["broken"], "when_passed": ["record"]},
                {"id": "C", "command": ["c"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, a=1, broken=7)
            result = rig.queue(record=True)
        self.assertEqual(rig.started, ["a", "back", "b", "broken"])
        self.assertIn("the rig was not put back after B: exit code 7", result["stopped"])
        self.assertEqual(result["not_played"], ["C"])

    def test_nothing_is_changed_under_a_game_that_is_still_open(self):
        runs = [{"id": "A", "command": ["a"], "put_back": ["back"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, a=None)
            rig.game_open = True
            result = rig.queue(record=True)
        self.assertEqual(rig.started, ["a"])
        self.assertEqual(result["runs"][0]["detail"], "stopped after 60 minutes")
        self.assertIn("still runs after A", result["stopped"])

    def test_a_pass_is_recorded_only_when_asked_and_a_failure_never(self):
        runs = [{"id": "A", "command": ["a"], "when_passed": ["record-a"]}, {"id": "B", "command": ["b"], "when_passed": ["record-b"]}]
        for record, expected in ((False, ["a", "b"]), (True, ["a", "record-a", "b"])):
            with self.subTest(record=record), resolved_temp_dir() as root:
                rig = _Rig(root, runs, b=1)
                result = rig.queue(record=record)
                self.assertEqual(rig.started, expected)
                self.assertEqual([row["id"] for row in result["attention"]], ["B"])

    def test_a_record_that_fails_is_brought_to_attention_and_the_queue_goes_on(self):
        runs = [{"id": "A", "command": ["a"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, record=2)
            result = rig.queue(record=True)
        self.assertEqual(_results(result), {"A": PASSED, "B": PASSED})
        self.assertEqual([row["when_passed"] for row in result["attention"]], ["exit code 2"])

    def test_a_command_that_cannot_start_is_a_failure(self):
        with resolved_temp_dir() as root:
            result = _Rig(root, [{"id": "A", "command": ["a"]}], a=FileNotFoundError("no a")).queue()
        self.assertEqual(result["runs"][0]["detail"], "could not start: no a")
        self.assertEqual(_results(result), {"A": FAILED})


class PlanTests(unittest.TestCase):
    def test_a_wrong_plan_is_refused_before_anything_is_played(self):
        good = {"id": "A", "command": ["a"]}
        cases = {"no runs": [], "used twice": [good, {"id": "a", "command": ["b"]}], "list of words": [{"id": "A", "command": "a b"}],
                 "no earlier run: B": [{**good, "after": ["B"]}, {"id": "B", "command": ["b"]}], "unknown mintues": [{**good, "mintues": 3}],
                 "minutes must be": [{**good, "minutes": 0}], "must be letters": [{"id": "../A", "command": ["a"]}],
                 "put_back must be": [{**good, "put_back": []}], "after must be": [{**good, "after": "A"}], "an object": ["A"]}
        for words, runs in cases.items():
            with self.subTest(words=words), resolved_temp_dir() as root:
                rig = _Rig(root, runs)
                with self.assertRaisesRegex(ValueError, words):
                    read_plan(rig.plan)


class CommandTests(unittest.TestCase):
    def test_execute_keeps_the_output_and_stops_a_command_that_takes_too_long(self):
        with resolved_temp_dir() as root:
            log = root / "a.log"
            self.assertEqual(execute([sys.executable, "-c", "print('hello'); raise SystemExit(3)"], log, 60), 3)
            self.assertIn("hello", log.read_text(encoding="utf-8"))
            self.assertIsNone(execute([sys.executable, "-c", "import time; time.sleep(60)"], log, 0.5))

    def _main(self, root: Path) -> tuple[int, str]:
        plan = root / "plan.json"
        plan.write_text(json.dumps({"runs": [{"id": "A", "command": ["a"]}]}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(idle_gate, "wait", return_value=idle_gate.READY):
            return main(["live", "run-queue", str(plan), "--write", str(root / "q.json"), "--quiet"]), out.getvalue()

    def test_the_command_line_says_what_passed(self):
        with resolved_temp_dir() as root:
            with mock.patch("bridgeforge.live.run_queue._play", return_value=({"id": "A", "result": PASSED, "detail": "exit code 0"}, None)):
                self.assertEqual(self._main(root), (0, "PASSED   A: exit code 0\n"))
            with mock.patch("bridgeforge.live.run_queue._play", return_value=({"id": "A", "result": STOPPED, "detail": "exit code 1"}, "why")):
                code, text = self._main(root)
        self.assertEqual(code, 1)
        self.assertIn("Stopped: why. Not played: nothing.", text)

    def test_a_plan_that_cannot_be_read_is_exit_2(self):
        with resolved_temp_dir() as root, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["live", "run-queue", str(root / "none.json"), "--write", str(root / "q.json")]), 2)
        self.assertIn("none.json", err.getvalue())


if __name__ == "__main__":
    unittest.main()

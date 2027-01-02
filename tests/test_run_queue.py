"""ROADMAP-3 128.3: one queue for every kind of live run, with made-up commands, gate and game."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import run_manifest
from bridgeforge.cli import main
from bridgeforge.live import idle_gate
from bridgeforge.live.run_queue import FAILED, NEEDS_PERSON, PASSED, SKIPPED, STOPPED, execute, read_plan, run_queue
from bridgeforge.probe.strict_exit import finish
from tests.support import resolved_temp_dir, room_on_disk


def setUpModule() -> None:
    room_on_disk()


PAUSE_REFUSAL = "stuck at refused: live testing is paused since 2026: the owner. Nothing was started"


class _Rig:
    """Stands in for the commands: `codes` gives an exit code (or output) per word, and every start is remembered."""

    def __init__(self, folder: Path, runs: list[dict], **codes: object) -> None:
        self.plan, self.out, self.codes, self.started = folder / "plan.json", folder / "out" / "queue.json", codes, []
        self.gates: list[int] = []
        self.game_open, self.slept, self.state = False, 0.0, folder / "state"
        self.rig = folder / "rig"
        (self.rig / "mods").mkdir(parents=True)
        self.change(*runs)

    def run(self, command: list[str], log: Path, _seconds: float) -> int | None:
        self.started.append(command[0])
        answer = self.codes.get(command[0], 0)
        if callable(answer):
            answer = answer()
        if isinstance(answer, str):
            log.write_text(answer, encoding="utf-8")
            return 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    def change(self, *runs: dict) -> None:
        self.plan.write_text(json.dumps({"rig": str(self.rig), "runs": list(runs)}), encoding="utf-8")

    def _sleep(self, seconds: float) -> None:
        self.slept += seconds

    def queue(self, **options) -> dict:
        gate = lambda: self.gates.pop(0) if self.gates else idle_gate.READY  # noqa: E731
        with mock.patch.object(idle_gate, "machine_dir", return_value=self.state):
            return run_queue(self.plan, self.out, quiet=True, gate=gate, runner=self.run, running=lambda: self.game_open,
                             sleep=self._sleep, state=self.state, **options)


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

    def test_a_run_that_ends_well_without_saying_it_passed_is_a_failure(self):
        """Salvor ends with 0 for AUTO_RUN_INCOMPLETE too: SALVOR-RC10-2-20270101 read as PASSED, and would have been recorded."""
        runs = [{"id": name, "command": [name], "pass_says": "AUTO_RUN_COMPLETE", "when_passed": ["record"]} for name in ("good", "bad")]
        said = {"good": "state: AUTO_RUN_COMPLETE", "bad": "state: AUTO_RUN_INCOMPLETE"}
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs)
            plain = rig.run

            def run(command: list[str], log: Path, seconds: float) -> int | None:
                if command[0] in said:
                    log.write_text(said[command[0]], encoding="utf-8")
                return plain(command, log, seconds)

            rig.run = run
            result = rig.queue(record=True)
        self.assertEqual(_results(result), {"good": PASSED, "bad": FAILED})
        self.assertEqual(rig.started, ["good", "record", "bad"])
        self.assertIn("never said 'AUTO_RUN_COMPLETE'", result["attention"][0]["detail"])

    def test_pass_says_must_be_a_text(self):
        for wrong in ("", "  ", 3, ["x"]):
            with self.subTest(wrong=wrong), resolved_temp_dir() as root:
                rig = _Rig(root, [{"id": "A", "command": ["a"], "pass_says": wrong}])
                with self.assertRaisesRegex(ValueError, "pass_says must be a text"):
                    read_plan(rig.plan)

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
            rig.codes = {}  # the log still holds the first try's words
            again = rig.queue(record=True)
            self.assertEqual(_results(again), {"A": PASSED, "B": PASSED})
            self.assertIn("played again", again["runs"][0]["detail"])
            self.assertEqual(rig.started[2:], ["a", "back", "record", "b"])

    def test_an_interruption_ends_go_now(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}], a="LIVE_INTERRUPTED")
            idle_gate.set_marker(idle_gate.SKIP_NAME, True, folder=rig.state)
            rig.queue()
            self.assertFalse((rig.state / idle_gate.SKIP_NAME).exists())

    def test_a_pause_that_came_before_the_launch_is_not_a_failure(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}, {"id": "A2", "command": ["a2"], "after": ["A"]}], a=PAUSE_REFUSAL)
            first = rig.queue()
            self.assertEqual((_results(first), first["stopped"]), ({"A": STOPPED}, "live testing was paused during A"))
            rig.codes = {}
            self.assertEqual(_results(rig.queue()), {"A": PASSED, "A2": PASSED})

    def test_what_was_owed_is_done_first(self):
        runs = [{"id": "A", "command": ["a"], "put_back": ["back"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, back=7)
            rig.queue(record=True)
            rig.gates = [idle_gate.PAUSED]
            self.assertEqual(rig.queue(record=True)["stopped"], "live testing is paused")
            self.assertEqual(rig.started, ["a", "back"])
            rig.queue(record=True)  # still broken: B may not be played on that rig
            self.assertEqual(rig.started, ["a", "back", "back"])
            rig.codes = {}
            result = rig.queue(record=True)
        self.assertEqual(rig.started[3:], ["back", "record", "b"])
        self.assertEqual((_results(result), result["attention"]), ({"A": PASSED, "B": PASSED}, []))

    def _owned(self, rig: _Rig) -> Path:
        owner = rig.rig / "logs" / run_manifest.OWNER_FILE
        owner.parent.mkdir(exist_ok=True)
        owner.write_text('{"run_id": "OLD", "manifest_id": "m"}', encoding="utf-8")
        return owner

    def test_the_rig_of_a_run_that_was_cut_off_is_given_back(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}, {"id": "B", "command": ["b"]}])
            rig.codes = {"a": lambda: self._owned(rig) and None}
            with mock.patch("bridgeforge.live.run_queue.release_run", side_effect=lambda folder, _id: (folder / "logs" / run_manifest.OWNER_FILE).unlink()) as released:
                result = rig.queue()
            self.assertEqual(released.call_args.args, (rig.rig, "OLD"))
            self.assertEqual(_results(result), {"A": FAILED, "B": PASSED})

    def test_a_rig_that_belongs_to_somebody_stops_the_queue_and_fails_nobody(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}])
            owner = self._owned(rig)
            result = rig.queue()
            self.assertEqual((rig.started, result["stopped"], result["not_played"]), ([], "the rig belongs to run OLD", ["A"]))
            owner.unlink()
            rig.codes = {"a": lambda: 0 if self._owned(rig) else 1}  # it ended by itself, so the owner is not its remains
            self.assertEqual(rig.queue()["stopped"], "the rig belongs to run OLD")
            owner.unlink()
            self.assertEqual(_results(rig.queue()), {"A": PASSED})
            self.assertEqual(rig.started, ["a"])

    def test_another_queue_does_not_play_on_a_rig_that_waits_to_be_put_back(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"], "put_back": ["back"]}], back=1)
            other = _Rig(root / "other", [{"id": "B", "command": ["b"]}])
            other.state = rig.state
            rig.queue()
            with self.assertRaisesRegex(ValueError, "not put back after A"):
                other.queue()
            rig.codes = {}
            rig.queue()
            self.assertEqual(_results(other.queue()), {"B": PASSED})

    def test_a_pass_from_before_record_was_asked_for_is_shown(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}])
            rig.gates = [idle_gate.READY, idle_gate.NOT_IDLE]
            self.assertEqual(rig.queue()["attention"], [])
            self.assertEqual([row["id"] for row in rig.queue(record=True)["attention"]], ["A"])

    def test_a_gate_elsewhere_sees_the_queue_between_two_runs(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}])
            seen = []
            rig.codes = {"a": lambda: seen.append(idle_gate.queue_at_work()) or 0}
            rig.queue()
            with mock.patch.object(idle_gate, "machine_dir", return_value=rig.state):
                self.assertEqual((seen, idle_gate.queue_at_work()), ([True], False))

    def _died(self, rig: _Rig, word: str) -> None:
        class Died(BaseException):
            pass

        def die() -> None:
            raise Died

        rig.codes = {word: die}
        with self.assertRaises(Died):
            rig.queue(record=True)
        rig.codes = {}

    def test_a_queue_that_died_during_a_run_puts_the_rig_back_before_playing_it_again(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"], "put_back": ["back"]}])
            self._died(rig, "a")
            rig.gates = [idle_gate.NOT_IDLE]
            self.assertEqual(_results(rig.queue()), {"A": STOPPED})
            rig.gates = [idle_gate.READY, idle_gate.NOT_IDLE]  # somebody sat down while it was put back
            self.assertEqual(rig.queue()["stopped"], "the computer was not free in time")
            self.assertEqual(rig.started, ["a", "back"])
            result = rig.queue()
        self.assertEqual(rig.started, ["a", "back", "a", "back"])
        self.assertEqual(result["runs"][0]["detail"], "played again (the queue ended during this run); exit code 0")

    def test_a_record_step_that_was_cut_off_is_not_repeated_but_shown(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"], "when_passed": ["record"]}])
            self._died(rig, "record")
            result = rig.queue(record=True)
        self.assertEqual(rig.started, ["a", "record"])
        self.assertIn("not known", result["attention"][0]["when_passed"])

    def test_nothing_is_played_twice_when_the_plan_or_the_options_change(self):
        a, b = {"id": "A", "command": ["a"]}, {"id": "B", "command": ["b"]}
        with resolved_temp_dir() as root:
            rig = _Rig(root, [a, b], a=1)
            rig.gates = [idle_gate.READY, idle_gate.NOT_IDLE]
            rig.queue()
            rig.change({**a, "minutes": 5}, b)
            with self.assertRaisesRegex(ValueError, "A; give a changed run a new id"):
                rig.queue()
            rig.change(a, {**b, "minutes": 5}, {"id": "C", "command": ["c"]})  # B was not begun
            rig.queue(record=True)
            self.assertEqual(rig.started, ["a", "b", "c"])
            with self.assertRaisesRegex(ValueError, "result of a finished queue"):
                rig.queue()

    def test_a_run_that_owes_something_may_not_leave_the_plan(self):
        a = {"id": "A", "command": ["a"], "put_back": ["back"]}
        with resolved_temp_dir() as root:
            rig = _Rig(root, [a], back=1)
            rig.queue()
            rig.change({"id": "B", "command": ["b"]})
            with self.assertRaisesRegex(ValueError, "not finished: A"):
                rig.queue()

    def test_two_queues_never_play_at_once(self):
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "A", "command": ["a"]}])
            other = _Rig(root / "other", [{"id": "B", "command": ["b"]}])
            other.state = rig.state

            def second() -> int:
                with self.assertRaisesRegex(ValueError, "another run queue is at work"):
                    other.queue()
                return 0

            rig.codes = {"a": second}
            self.assertEqual(_results(rig.queue()), {"A": PASSED})
            self.assertEqual(_results(other.queue()), {"B": PASSED})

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
            self.assertEqual(rig.slept, 60)
            rig.game_open = False
            rig.queue(record=True)
        self.assertEqual(rig.started, ["a", "back", "b"])  # a run that was stopped at its limit failed: it is not played again

    def test_a_pass_is_recorded_only_when_asked_and_a_failure_never(self):
        runs = [{"id": "A", "command": ["a"], "when_passed": ["record-a"]}, {"id": "B", "command": ["b"], "when_passed": ["record-b"]}]
        for record, expected in ((False, ["a", "b"]), (True, ["a", "record-a", "b"])):
            with self.subTest(record=record), resolved_temp_dir() as root:
                rig = _Rig(root, runs, b=1)
                result = rig.queue(record=record)
                self.assertEqual(rig.started, expected)
                self.assertEqual([row["id"] for row in result["attention"]], ["B"])

    def test_a_run_that_leaves_a_question_is_not_a_failure_and_is_never_recorded(self):
        """129.6: a pass, a pass with an open finding, a crash, a DIAG- run: only what needs a decision comes back."""
        runs = [{"id": "A", "command": ["a"], "when_passed": ["record-a"]}, {"id": "B", "command": ["b"], "when_passed": ["record-b"]}, {"id": "B-RELOAD", "command": ["b2"], "after": ["B"]},
                {"id": "C", "command": ["c"], "when_passed": ["record-c"]}, {"id": "DIAG-1", "command": ["d"]}]
        with resolved_temp_dir() as root:
            rig = _Rig(root, runs, b=40, c=3)
            result = rig.queue(record=True)
            self.assertEqual(_results(result), {"A": PASSED, "B": NEEDS_PERSON, "B-RELOAD": PASSED, "C": FAILED, "DIAG-1": PASSED})
            self.assertEqual(rig.started, ["a", "record-a", "b", "b2", "c", "d"])
            self.assertEqual([row["id"] for row in result["attention"]], ["B", "C"])
        with resolved_temp_dir() as root:
            rig = _Rig(root, [{"id": "Diag-1", "command": ["d"], "when_passed": ["record"]}])
            with self.assertRaisesRegex(ValueError, "a diagnosis is never recorded"):
                rig.queue(record=True)
            self.assertEqual(rig.started, [])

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
        with resolved_temp_dir() as root:
            rig = _Rig(root, [good])
            (rig.rig / "mods").rmdir()
            with self.assertRaisesRegex(ValueError, "not a rig folder"):
                read_plan(rig.plan)


class CommandTests(unittest.TestCase):
    def test_execute_keeps_the_output_and_stops_a_command_that_takes_too_long(self):
        with resolved_temp_dir() as root:
            log = root / "a.log"
            self.assertEqual(execute([sys.executable, "-c", "print('hello'); raise SystemExit(3)"], log, 60), 3)
            self.assertIn("hello", log.read_text(encoding="utf-8"))

    def test_what_a_stopped_command_started_ends_with_it(self):
        with resolved_temp_dir() as root:
            # the inner program acts only when told to, after the stop: with fixed times a busy machine stopped it too late (2027-01-01)
            started, go, late = root / "started", root / "go", root / "late"
            inner = ("import time, pathlib; p = pathlib.Path; "
                     f"p({str(started)!r}).touch(); end = time.monotonic() + 60\n"
                     f"while time.monotonic() < end and not p({str(go)!r}).exists(): time.sleep(0.05)\n"
                     f"if p({str(go)!r}).exists(): p({str(late)!r}).touch()")
            outer = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {inner!r}])"
            for limit in (2, 10, 40):
                self.assertIsNone(execute([sys.executable, "-c", outer], root / "a.log", limit))
                if started.exists():
                    break
            self.assertTrue(started.exists())
            go.touch()
            time.sleep(1.5)
            self.assertFalse(late.exists())

    def test_the_command_line_says_what_passed(self):
        def said(result: dict, *options: str) -> tuple[int, str]:
            out = io.StringIO()
            with mock.patch("bridgeforge.live.run_queue.run_queue", return_value={"attention": [], "stopped": None, "not_played": [], **result}) as ran, \
                    contextlib.redirect_stdout(out):
                code = main(["live", "run-queue", "plan.json", "--write", "q.json", "--quiet", *options])
            self.assertEqual(ran.call_args.kwargs["record"], "--record" in options)
            return code, out.getvalue()

        row = {"id": "A", "result": PASSED, "detail": "exit code 0", "put_back": "done"}
        self.assertEqual(said({"runs": [row]}, "--record"), (0, "PASSED       A: exit code 0; put back: done\n"))
        self.assertEqual(said({"runs": [row], "attention": [row]})[0], 1)
        code, text = said({"runs": [], "stopped": "why", "not_played": ["A"]})
        self.assertEqual(code, 1)
        self.assertIn("Stopped: why. Not played: A.", text)

    def test_a_plan_that_cannot_be_read_is_exit_2(self):
        with resolved_temp_dir() as root, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["live", "run-queue", str(root / "none.json"), "--write", str(root / "q.json")]), 2)
        self.assertIn("none.json", err.getvalue())


class StrictTests(unittest.TestCase):
    """`probe-group report` ends with 0 also for a FAIL, which a queue would have read as a pass."""

    def test_only_a_complete_pass_is_0(self):
        passed, failed = {"m": {"verdict": "PASS"}}, {"m": {"verdict": "PASS"}, "n": {"verdict": "UNCLEAR"}}
        finding = {"m": {"verdict": "PASS"}, "n": {"verdict": "FAIL"}}
        cases = [({"members": passed}, 0), ({"members": failed}, 1), ({"members": finding}, 40), ({"members": finding, "fatal": 1}, 1), ({"members": {"m": {"verdict": "FAIL", "crashes": ["x"]}}}, 1), ({"members": finding, "interruption": {"foreign": 1}}, 1), ({"members": {}}, 1), ({"members": passed, "interruption": {"foreign": 1}}, 1),
                 ({"members": passed, "fatal": 1}, 1), ({"members": passed, "unattributed": ["FAIL x"]}, 1), ({"members": finding, "content_ids_ran": False}, 1), ({"members": finding, "content_ids_ran": True}, 40),
                 ({"groups": [{"unattributed": ["FAIL x"]}], "attention": []}, 1), ({"groups": [{}], "attention": []}, 0), ({"groups": [{}], "attention": [{}]}, 1),
                 ({"groups": [], "attention": []}, 1), ({"groups": [{}], "attention": [], "stopped": "paused"}, 1)]
        for result, expected in cases:
            with self.subTest(result=result):
                self.assertEqual(finish(argparse.Namespace(json=False, strict=True, probe_group_command="report"), result), expected)
                self.assertEqual(finish(argparse.Namespace(json=False, strict=False, probe_group_command="report"), result), 0)


if __name__ == "__main__":
    unittest.main()

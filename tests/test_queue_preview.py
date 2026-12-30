"""ROADMAP-3 110.7: `live run-queue --dry-run` says what a queue would do and starts nothing."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.live import idle_gate, queue_preview
from bridgeforge.live.pause import pause
from bridgeforge.live.queue_preview import exit_code, minutes_left, preview, render
from bridgeforge.live.run_queue import run_queue
from bridgeforge.run_manifest import OWNER_FILE
from tests.support import resolved_temp_dir, room_on_disk


def setUpModule() -> None:
    room_on_disk()


GO = [sys.executable, "-c", "pass"]
EVENING, NIGHT = datetime(2026, 12, 30, 21, 0), datetime(2026, 12, 31, 4, 0)


class QueuePreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = self.enterContext(resolved_temp_dir())
        self.folder, self.rig, self.state = folder, folder / "rig", folder / "state"
        self.plan, self.out = folder / "plan.json", folder / "out.json"
        (self.rig / "mods").mkdir(parents=True)
        (self.rig / "logs").mkdir()

    def look(self, *runs: dict, now: datetime = EVENING, **options) -> dict:
        self.plan.write_text(json.dumps({"rig": str(self.rig), "runs": list(runs)}), encoding="utf-8")
        before = self.files()
        result = preview(self.plan, self.out, now=lambda: now, state=self.state, **options)
        self.assertEqual(self.files(), before)  # it only looks
        return result

    def files(self) -> dict[str, bytes]:
        return {str(path): path.read_bytes() for path in sorted(self.folder.rglob("*")) if path.is_file() and path != self.plan}

    def test_a_plan_that_can_run_has_nothing_to_say_against_it(self) -> None:
        result = self.look({"id": "A", "command": GO, "minutes": 40, "when_passed": GO}, {"id": "B", "command": GO, "after": ["A"]}, record=True)
        self.assertEqual([(row["would"], row["problems"], row["recorded"]) for row in result["runs"]], [("PLAY", [], True), ("PLAY", [], False)])
        self.assertEqual((exit_code(result), result["stops"], result["minutes_at_most"]), (0, [], 100))
        self.assertIn("2 run(s) to play, at most 100 min; no free hours are set. Nothing was started.", render(result))

    def test_a_file_a_program_and_an_id_that_would_fail_at_night_are_named(self) -> None:
        (self.rig / "logs" / "OLD.stdout.log").touch()
        gone = str(self.folder / "moved.cmd")
        result = self.look({"id": "A", "command": [*GO, gone]}, {"id": "B", "command": ["no-such-program-here"]}, {"id": "OLD", "command": GO, "put_back": [*GO, gone]})
        self.assertEqual([row["problems"] for row in result["runs"]], [
            [f"command: {gone} does not exist"], ["command: there is no program no-such-program-here"],
            [f"put_back: {gone} does not exist", "this rig has a log of that id already: give the run a new one"]])
        self.assertEqual(exit_code(result), 1)
        self.assertIn(f"PROBLEM command: {gone} does not exist", render(result))

    def test_what_a_begun_queue_did_is_not_told_as_still_to_do(self) -> None:
        runs = [{"id": "A", "command": ["bad"]}, {"id": "A2", "command": GO, "after": ["A"]}, {"id": "B", "command": GO}, {"id": "C", "command": GO}]
        self.look(*runs)
        gates = [idle_gate.READY, idle_gate.READY, idle_gate.PAUSED]
        run_queue(self.plan, self.out, quiet=True, gate=lambda: gates.pop(0), runner=lambda command, _log, _seconds: int(command[0] == "bad"), running=lambda: False,
                  sleep=lambda _seconds: None, state=self.state)
        result = self.look(*runs)
        self.assertEqual([(row["id"], row["would"], row["result"]) for row in result["runs"]], [("A", "DONE", "FAILED"), ("A2", "DONE", "SKIPPED"), ("B", "DONE", "PASSED"), ("C", "PLAY", None)])
        self.assertEqual((result["stops"], result["minutes_at_most"]), ([], 60))
        changed = self.look({**runs[0], "minutes": 5}, *runs[1:])
        self.assertIn("changed since the queue played it: A", changed["stops"][0])

    def test_a_run_that_needs_a_failed_one_and_its_own_followers_are_skipped(self) -> None:
        rows = {"A": {"step": "done", "result": "FAILED"}}
        with mock.patch.object(queue_preview, "_saved", return_value=rows), mock.patch.object(queue_preview.queue, "_refuse_changed"):
            result = self.look({"id": "A", "command": GO}, {"id": "A2", "command": GO, "after": ["A"]}, {"id": "A3", "command": GO, "after": ["A2"]}, {"id": "B", "command": GO})
        self.assertEqual([row["would"] for row in result["runs"]], ["DONE", "SKIP", "SKIP", "PLAY"])
        self.assertIn("A3 (needs A2)", render(result))

    def test_what_would_stop_the_queue_is_told_first(self) -> None:
        pause("the owner said so", state=self.state)
        (self.rig / "logs" / OWNER_FILE).write_text('{"run_id": "OTHER"}', encoding="utf-8")
        owed = self.state / "live-run-queue" / "owed.json"
        owed.parent.mkdir(parents=True)
        owed.write_text('{"queue": "elsewhere.json", "run": "X"}', encoding="utf-8")
        self.out.write_text("{}", encoding="utf-8")
        result = self.look({"id": "A", "command": GO})
        said = " | ".join(result["stops"])
        for part in ("the result of a finished queue", "not put back after X", "paused: the owner said so", "belongs to run OTHER"):
            self.assertIn(part, said)
        self.assertTrue(render(result).startswith("would not start: "))
        self.assertEqual(exit_code(result), 1)

    def test_the_free_hours_that_are_left_are_filled_in_order(self) -> None:
        idle_gate.write_hours("00:00-06:00", state=self.state)
        runs = [{"id": "A", "command": GO, "minutes": 90}, {"id": "B", "command": GO, "minutes": 60}]
        self.assertEqual([row["in_free_hours"] for row in self.look(*runs)["runs"]], [True, True])  # the whole night lies ahead
        late = self.look(*runs, now=NIGHT)
        self.assertEqual((late["free_minutes"], [row["in_free_hours"] for row in late["runs"]]), (120, [True, False]))
        self.assertIn("B, at most 60 min; may end after the free hours", render(late))
        across = idle_gate.parse_hours("22:00-02:30")
        self.assertEqual([minutes_left(across, datetime(2026, 12, 30, hour, 0)) for hour in (12, 23, 1)], [270, 210, 90])

    def test_the_command_starts_nothing_and_says_so_with_its_exit_code(self) -> None:
        self.plan.write_text(json.dumps({"rig": str(self.rig), "runs": [{"id": "A", "command": GO}]}), encoding="utf-8")
        said = io.StringIO()
        words = ["live", "run-queue", str(self.plan), "--write", str(self.out), "--dry-run"]
        with mock.patch.object(queue_preview, "machine_dir", return_value=self.state), mock.patch("bridgeforge.live.run_queue.run_queue", side_effect=AssertionError("it played")), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(words), 0)
            self.plan.write_text('{"rig": "nowhere", "runs": [{}]}', encoding="utf-8")
            self.assertEqual(main(words), 2)
        self.assertIn("PLAY     A, at most 60 min", said.getvalue())
        self.assertFalse(Path(self.out).exists())


if __name__ == "__main__":
    unittest.main()

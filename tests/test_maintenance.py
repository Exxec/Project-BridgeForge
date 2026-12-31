"""`maintenance`: only what the owner approved runs, when it is due, once per event, and never beside a game (ROADMAP-3 127.1, 127.2)."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from bridgeforge import maintenance as mt
from bridgeforge.cli import build_parser, main
from bridgeforge.skill_check import check_command
from tests.support import resolved_temp_dir, write_text as _write

NOW = datetime(2026, 12, 30, 2, 0)
LOOK = mt.Job("look", "day", ("look",), 5, "looks")
WEEKLY = mt.Job("weekly", "week", ("weigh", "--all"), 30, "weighs", alone=True)
MERGED = mt.Job("merged", "merge", ("after", "{key}"), 1, "follows")
CALENDAR = (LOOK, WEEKLY, MERGED)
REAL = {job.id: job for job in mt.CALENDAR}


class MaintenanceTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.played: list[list[str]] = []
        self.code: int | None = 0
        self.free = {"bridgeforge.live.idle_gate.game_running": False, "bridgeforge.live.idle_gate.queue_at_work": False, "bridgeforge.live.pause.paused": None,
                     "bridgeforge.live.idle_gate.read_hours": (None, None), "bridgeforge.maintenance.low_space": None}
        for name, value in self.free.items():
            self.enter(mock.patch(name, return_value=value))
        self.enter(mock.patch.object(mt, "CALENDAR", CALENDAR))
        self.enter(mock.patch.object(mt, "home_of", return_value=self.root))
        self.enter(mock.patch("bridgeforge.live.pause.machine_dir", return_value=self.root / "machine"))
        self.enter(mock.patch("bridgeforge.live.idle_gate.machine_dir", return_value=self.root / "machine"))
        self.said: str | None = None
        self.enter(mock.patch.object(mt, "_play", side_effect=self.play))

    def enter(self, patch) -> None:
        patch.start()
        self.addCleanup(patch.stop)

    def play(self, command: list[str], _root: Path, log: Path, _seconds: float) -> int | None:
        self.played.append(command)
        _write(log, self.said or f"said by {command[0]}\n")
        return self.code

    def book(self, *approved: mt.Job) -> mt.Book:
        if approved:
            _write(self.root / mt.FOLDER / mt.APPROVED, json.dumps({job.id: {**mt._asked(job), "words": "yes"} for job in approved}))
        return mt.Book(self.root, NOW + timedelta(days=30))

    def at(self, days: float = 0, *, only: tuple[str, ...] = (), event: str | None = None, key: str | None = None) -> tuple[list[tuple[str, str]], list[str]]:
        """What `run` does so many days after NOW."""
        now = NOW + timedelta(days=days)
        book = self.book()
        todo, left = mt.chosen(book, now, list(only), event, key)
        return [(row["job"], row["result"]) for row in mt.run(book, todo, key=key, clock=lambda: now, quiet=True)], left

    def test_nothing_runs_without_the_owners_approval_of_that_very_command(self) -> None:
        self.assertEqual(self.at(), ([], ["look: not approved by the owner", "weekly: not approved by the owner"]))
        self.book(LOOK)
        changed = mt.Job("look", "day", ("look", "--deeper"), 5, "looks")
        with mock.patch.object(mt, "CALENDAR", (changed,)):
            self.assertEqual(self.at(), ([], ["look: not approved by the owner, or for another command"]))
        with mock.patch.object(mt, "CALENDAR", (mt.Job("look", "week", ("look",), 5, "looks"),)):
            self.assertEqual(self.at()[0], [])
        with mock.patch.object(mt, "CALENDAR", (mt.Job("look", "day", ("look",), 5, "looks", alone=True),)):
            self.assertEqual(self.at()[0], [])
        self.assertEqual(self.played, [])
        self.assertEqual(self.at()[0], [("look", mt.CLEAN)])

    def test_a_pause_or_a_withdrawal_counts_for_the_jobs_still_to_come(self) -> None:
        for words, said in ((("pause", "--reason", "stop"), "maintenance is paused: stop"), (("withdraw", "weekly"), "its approval was taken away")):
            with self.subTest(words[0]):
                self.book(LOOK, WEEKLY)

                def play(command: list[str], *_rest: object, words=words) -> int:
                    _write(_rest[1], "")
                    self.assertEqual(command, ["look"])
                    self.assertEqual(self.run_it(*words)[0], 0)
                    return 0

                with mock.patch.object(mt, "_play", side_effect=play):
                    self.assertEqual(self.at(10 if words[0] == "withdraw" else 0)[0], [("look", mt.CLEAN), ("weekly", mt.SKIPPED)])
                self.assertEqual(self.book().records[-1]["detail"], said)
                self.run_it("resume")

    def test_how_a_job_ended_is_read_as_its_command_means_it(self) -> None:
        board = "1 disagreement(s) between Status lines and pull requests\n  5 is merged"
        for name, code, said, expected in (
                ("recovery", 2, "", mt.FAILED), ("contracts", 3, "", mt.FAILED), ("recovery", mt.CRASHED, "", mt.FAILED), ("recovery", None, "", mt.FAILED),
                ("after-merge", 0, "x BEHIND by 3", mt.READ_IT), ("after-merge", 1, "", mt.FAILED), ("after-merge-board", 0, board, mt.FOUND), ("after-merge-board", 0, board.replace("1 dis", "12 dis"), mt.FOUND),
                ("after-merge-board", 0, board.replace("1 dis", "0 dis"), mt.CLEAN), ("after-merge-board", 2, "could not read", mt.FAILED), ("contracts", 1, "", mt.FOUND), ("contracts", 2, "", mt.PARTLY), ("evidence", 0, "", mt.READ_IT), ("evidence", 1, "", mt.FOUND),
                ("archives", 0, "Counts: STALE 1", mt.READ_IT), ("archives", 3, "", mt.READ_IT), ("archives", 1, "", mt.FAILED), ("cost", 1, "", mt.FOUND), ("cost", 2, "", mt.FAILED), ("recovery", 0, "", mt.CLEAN), ("recovery", 1, "", mt.FOUND), ("recovery", 3, "2 NOT CHECKED", mt.PARTLY),
                ("recovery", 3, "bridgeforge: a game is running: nothing was rehearsed, ask again later", mt.SKIPPED), ("start", 0, "", mt.READ_IT), ("start", 2, "", mt.FAILED), ("task", 0, "", mt.READ_IT), ("reviews", 0, "3 not read", mt.READ_IT)):
            with self.subTest(name, code=code, said=said):
                self.assertEqual(mt.outcome(REAL[name], code, said)[0], expected)
        self.assertEqual(set(REAL), {"contracts", "evidence", "archives", "cost", "recovery", "start", "task", "reviews", "after-merge", "after-merge-board"})

    def test_a_job_is_due_again_after_its_time(self) -> None:
        self.book(LOOK, WEEKLY)
        self.assertEqual(self.at()[0], [("look", mt.CLEAN), ("weekly", mt.CLEAN)])
        self.assertEqual(self.at(0.5), ([], ["look: due 2026-12-30 20:00", "weekly: due 2027-01-05 20:00"]))
        self.assertEqual(self.at(0.99)[0], [("look", mt.CLEAN)])  # a little early is the same night
        self.assertEqual([job for job, _ in self.at(7)[0]], ["look", "weekly"])

    def test_what_was_found_counts_as_done_and_what_failed_is_tried_the_next_day(self) -> None:
        self.book(WEEKLY)
        self.code = 1
        self.assertEqual(self.at()[0], [("weekly", mt.FOUND)])
        self.code = 2
        self.assertEqual(self.at(7)[0], [("weekly", mt.FAILED)])
        self.assertEqual(self.at(7.5), ([], ["look: not approved by the owner", "weekly: due 2027-01-06 20:00, and the last try failed"]))
        self.assertEqual(self.at(8)[0], [("weekly", mt.FAILED)])
        self.code = None
        self.assertEqual(self.at(9)[0], [("weekly", mt.FAILED)])
        self.assertIn("ended after 120 minutes, far longer than the 30", self.book().records[-1]["detail"])

    def test_a_job_that_was_cut_off_is_named_and_due_again(self) -> None:
        self.book(LOOK)
        with mock.patch.object(mt, "_play", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.at()
        book = self.book()
        self.assertEqual(book.cut_off(LOOK), "2026-12-30T02:00:00")
        self.assertIn("the run of 2026-12-30 02:00 was cut off", mt.render_report(book, NOW))
        self.assertEqual(self.at(0.1)[0], [("look", mt.CLEAN)])
        self.assertIsNone(self.book().cut_off(LOOK))

    def test_a_repeated_event_does_nothing_twice(self) -> None:
        self.book(LOOK, MERGED)
        self.assertEqual(self.at(event="merge", key="abc")[0], [("merged", mt.CLEAN)])
        self.assertEqual(self.at(event="merge", key="abc"), ([], ["merged: already done for abc"]))
        self.assertEqual(self.at(event="merge", key="def")[0], [("merged", mt.CLEAN)])
        self.assertEqual(self.played, [["after", "abc"], ["after", "def"]])
        self.code = 2
        self.at(event="merge", key="ghi")
        self.code = 0
        self.assertEqual(self.at(event="merge", key="ghi")[0], [("merged", mt.CLEAN)])  # one that could not do its work is done again
        self.assertEqual(self.at(event="merge", key="abc@2")[0], [("merged", mt.CLEAN)])  # the same thing at another time
        self.assertEqual(self.played[-1], ["after", "abc"])
        self.code = 2
        self.at(event="merge", key="jkl")
        self.code = 0
        self.at(event="merge", key="mno")
        said = mt.render_report(self.book(), NOW)
        self.assertIn("NOTHING FOUND on 2026-12-30 02:00 for mno", said)
        self.assertIn("for jkl: NOT DONE (2026-12-30 02:00); it is done again with the same --key", said)
        self.assertNotIn("for ghi:", said)
        with self.assertRaisesRegex(mt.Refused, "no such job at merge: look"):
            self.at(event="merge", key="x", only=("look",))

    def test_a_job_that_needs_the_machine_waits_and_the_reason_is_kept(self) -> None:
        self.book(LOOK, WEEKLY)
        for name, value, said in (("bridgeforge.live.idle_gate.game_running", True, "a game is running"), ("bridgeforge.live.idle_gate.queue_at_work", True, "a live run queue is at work"),
                                  ("bridgeforge.live.pause.paused", {"reason": ""}, "live testing is paused"), ("bridgeforge.maintenance.low_space", "only 1 GB is free", "only 1 GB is free")):
            with self.subTest(said), mock.patch(name, return_value=value):
                self.assertEqual(self.at(only=("weekly",))[0], [("weekly", mt.SKIPPED)])
                self.assertIn(said, self.book().records[-1]["detail"])
                self.assertIsNone(mt.hindrance(self.book(), LOOK, NOW))  # it needs seconds only
        _write(self.root / "machine" / "live-hold", "")
        self.assertEqual(self.at(only=("weekly",))[0], [("weekly", mt.SKIPPED)])
        self.assertIn("live runs are held", self.book().records[-1]["detail"])
        (self.root / "machine" / "live-hold").unlink()
        self.assertEqual(self.played, [])
        with mock.patch("bridgeforge.maintenance.low_space", return_value="only 1 GB is free"):
            self.at(only=("weekly",))
        self.assertIn("passed over on 2026-12-30 02:00: only 1 GB is free", mt.render_report(self.book(), NOW))
        self.assertEqual(self.at(only=("weekly",))[0], [("weekly", mt.CLEAN)])  # it stayed due

    def test_a_live_run_that_waits_goes_on_waiting_while_a_job_has_the_machine(self) -> None:
        from bridgeforge.live.idle_gate import NOT_IDLE, READY, job_at_work, wait

        def gate() -> int:
            return wait(1, 1, folder=self.root / "gate", now=lambda: NOW, quiet=lambda: 9999, running=lambda: False, queued=lambda: False, paused=lambda: None, sleep=lambda _s: None, say=lambda _t: None)

        self.book(LOOK, WEEKLY)
        self.assertEqual((job_at_work(), gate()), (False, READY))
        seen = {}

        def play(command: list[str], _root: Path, log: Path, _seconds: float) -> int:
            _write(log, "")
            seen[command[0]] = (job_at_work(), gate())
            return 0

        with mock.patch.object(mt, "_play", side_effect=play):
            self.at()
        self.assertEqual(seen, {"look": (False, READY), "weigh": (True, NOT_IDLE)})
        self.assertEqual((job_at_work(), gate()), (False, READY))

    def test_a_record_from_a_day_to_come_does_not_keep_a_job_from_running(self) -> None:
        self.book(LOOK)
        self.at(200)
        self.assertEqual(self.at()[0], [("look", mt.CLEAN)])
        self.assertIn("2 line(s) of the record are damaged or from a day to come", mt.render_report(mt.Book(self.root, NOW), NOW))

    def test_a_night_job_waits_for_the_free_hours(self) -> None:
        nightly = mt.Job("restore", "quarter", ("restore",), 60, "restores", night=True)
        with mock.patch.object(mt, "CALENDAR", (nightly,)):
            self.book(nightly)
            self.assertEqual(self.at(0.5)[0], [("restore", mt.SKIPPED)])
            self.assertIn("at night only: 00:00 to 06:00", self.book().records[-1]["detail"])
            hours = ((datetime(1, 1, 1, 13).time(), datetime(1, 1, 1, 15).time()), None)
            with mock.patch("bridgeforge.live.idle_gate.read_hours", return_value=hours):
                self.assertEqual(self.at(1)[0], [("restore", mt.SKIPPED)])
                self.assertEqual(self.at(1.5)[0], [("restore", mt.CLEAN)])
            self.assertEqual(self.at(91), ([], ["restore: due 2027-04-01 08:00"]))
            self.assertEqual(self.at(93)[0], [("restore", mt.CLEAN)])
            # Approved for the night: allowed by day it would be another thing.
            with mock.patch.object(mt, "CALENDAR", (mt.Job("restore", "quarter", ("restore",), 60, "restores"),)):
                self.assertIn("for another command", self.at(200)[1][0])

    def test_a_pause_and_a_missing_need_stop_a_job(self) -> None:
        book = self.book(LOOK)
        needy = mt.Job("x", "day", ("x",), 1, "", needs=("Done", "nosuchprogram"))
        self.assertEqual(mt.hindrance(book, needy, NOW), "not here: Done, nosuchprogram")
        (self.root / "Done").mkdir()
        self.assertEqual(mt.hindrance(book, needy, NOW), "not here: nosuchprogram")
        self.assertEqual(self.run_it("pause", "--reason", "moving house")[0], 0)
        self.assertEqual(self.at()[0], [("look", mt.SKIPPED)])
        self.assertIn("Paused: moving house", self.run_it()[1])
        self.run_it("resume")
        self.assertEqual(self.at()[0], [("look", mt.CLEAN)])

    def test_the_plan_runs_nothing_and_adds_up_the_days(self) -> None:
        book = self.book(LOOK, WEEKLY)
        with mock.patch("bridgeforge.live.idle_gate.read_hours", return_value=((datetime(1, 1, 1, 23, 50).time(), datetime(1, 1, 1, 0, 10).time()), None)):
            result = mt.plan(book, NOW, 8)
        self.assertEqual([row["jobs"] for row in result["ahead"]], [["look", "weekly"], *[["look"]] * 6, ["look", "weekly"]])
        self.assertEqual([(row["minutes"], row["alone"], row["too_much"]) for row in result["ahead"][:2]], [(35, 30, True), (5, 0, False)])
        self.assertIn("2026-12-30: look, weekly (35 min, 30 alone): more than the 20 free minutes of a night", mt.render_plan(result))
        self.assertEqual([(row["id"], row["approved"], row["due_now"]) for row in result["jobs"]], [("look", True, True), ("weekly", True, True), ("merged", False, False)])
        self.assertEqual((self.played, self.book().records), ([], []))

    def test_the_report_shows_what_was_said_and_what_is_late(self) -> None:
        self.book(LOOK, MERGED)
        self.code = 1
        self.at()
        said = mt.render_report(self.book(), NOW + timedelta(days=3))
        self.assertIn("**look** (looks): TO LOOK AT on 2026-12-30 02:00\n  - LATE: it should run every day\n      said by look", said)
        self.assertIn("**merged** (follows): has not ended yet", said)
        self.assertIn("Not approved, so never run: weekly.", said)
        for file in (self.root / mt.FOLDER / "output").iterdir():
            file.unlink()
        self.assertIn("its output is not there any more", mt.render_report(self.book(), NOW))

    def run_it(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return main(["maintenance", *words]), out.getvalue()

    def test_the_command(self) -> None:
        self.assertEqual(self.run_it("approve", "look", "--words", " ")[0], 2)
        self.assertEqual(self.run_it("approve", "nothing", "--words", "yes")[0], 2)
        self.assertEqual(self.run_it("approve", "look", "--words", "yes, 2026-12-30"), (0, "look: may run `bridgeforge look`\n"))
        self.assertEqual(json.loads((self.root / mt.FOLDER / mt.APPROVED).read_text(encoding="utf-8"))["look"]["words"], "yes, 2026-12-30")
        self.assertEqual(self.run_it("run", "--preview"), (0, "would run look: bridgeforge look\nweekly: not approved by the owner\n"))
        self.assertEqual(self.played, [])
        self.code = 1
        code, said = self.run_it("run")
        self.assertEqual((code, said.splitlines()[-3:]), (1, ["TO LOOK AT     look", "    said by look", "weekly: not approved by the owner"]))
        self.assertEqual(self.run_it("run", "--quiet")[0], 0)  # nothing is due
        self.assertIn("**look**", self.run_it("report")[1])
        self.assertEqual(json.loads(self.run_it("--json")[1])["mode"], "MAINTENANCE_PLAN")
        self.run_it("approve", "merged", "--words", "yes")
        self.code = 7
        self.assertEqual(self.run_it("run", "--event", "merge", "--key", "abc", "--quiet")[0], 2)
        self.assertIn("exit code 7", self.book().records[-1]["detail"])
        with mock.patch("bridgeforge.live.idle_gate.game_running", return_value=True):
            self.run_it("approve", "weekly", "--words", "yes")
            self.assertEqual(self.run_it("run", "--only", "weekly")[0], 2)  # passed over is not done
        for wrong in (("--event", "merge"), ("--key", "x"), ("--event", "merge", "--key", "a b"), ("--event", "merge", "--key=-x"), ("--event", "merge", "--key=a@"), ("--only", "nothing")):
            with self.subTest(wrong):
                self.assertEqual(self.run_it("run", *wrong)[0], 2)
        self.assertEqual(self.run_it("plan", "--days", "0")[0], 2)
        self.run_it("withdraw", "look")
        self.assertIn("look: not approved by the owner", self.run_it("run", "--preview")[1].splitlines())

    def test_one_runner_at_a_time_and_a_damaged_record_is_told(self) -> None:
        from bridgeforge.portfolio import output_lease

        self.book(LOOK)
        with output_lease(self.root / mt.FOLDER):
            self.assertEqual(self.run_it("run")[0], 2)
        self.assertEqual(self.played, [])
        _write(self.root / mt.FOLDER / mt.LOG, '{"job": "look"}\n{"job": "look", "at": "never", "result": "STARTED"}\n{"cut')
        self.assertEqual(self.book().records, [])
        for text in ("{", "[]"):
            _write(self.root / mt.FOLDER / mt.APPROVED, text)
            self.assertEqual(self.run_it("run")[0], 2)
        self.assertEqual(self.played, [])
        self.book(LOOK)
        self.assertIn("3 line(s) of the record are damaged", self.run_it("report")[1])
        _write(self.root / mt.FOLDER / mt.LOG, json.dumps({"job": "look", "command": ["look"], "at": "2026-12-30T02:00:00", "result": mt.FAILED}) + "\n")
        self.assertIn("NOT DONE on 2026-12-30 02:00", self.run_it("report")[1])  # a row without its reason
        _write(self.root / mt.FOLDER / mt.PAUSE, "{")
        self.assertEqual(self.run_it("run")[0], 2)
        self.assertEqual(self.run_it("resume"), (0, "No pause.\n"))
        self.assertEqual(self.run_it("run", "--preview")[0], 0)

    def test_every_word_says_when_the_approvals_cannot_be_read(self) -> None:
        self.book(LOOK)
        self.assertEqual(self.run_it("plan", "--days", "2")[0], 0)
        _write(self.root / mt.FOLDER / mt.APPROVED, "{")
        for words in ((), ("plan",), ("report",), ("withdraw", "look"), ("pause", "--reason", "x")):
            with self.subTest(words):
                self.assertEqual(self.run_it(*words)[0], 2)
        self.assertEqual((self.root / mt.FOLDER / mt.APPROVED).read_text(encoding="utf-8"), "{")
        self.assertFalse((self.root / mt.FOLDER / mt.PAUSE).exists())
        (self.root / mt.FOLDER / mt.PAUSE).mkdir()  # no pause this program wrote, so it is not taken away
        self.assertEqual(self.run_it("resume")[0], 2)
        self.assertTrue((self.root / mt.FOLDER / mt.PAUSE).is_dir())

    def test_the_approvals_are_read_again_under_the_lock(self) -> None:
        self.book(LOOK)
        old = mt.Book(self.root)
        self.run_it("withdraw", "look")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mt._run_action(build_parser().parse_args(["maintenance", "run"]), old), 0)
        self.assertEqual(self.played, [])


class CalendarTests(unittest.TestCase):
    def test_every_job_is_a_command_of_this_program_with_a_time_and_a_reason(self) -> None:
        self.assertEqual(len({job.id for job in mt.CALENDAR}), len(mt.CALENDAR))
        for job in mt.CALENDAR:
            with self.subTest(job.id):
                if job.command[0].endswith(".py"):
                    self.assertTrue((mt.checkout_root() / job.command[0]).is_file())
                else:
                    self.assertEqual(check_command(build_parser(), [word.replace("{key}", "1") for word in job.command], True), [])
                self.assertIn(job.when, (*mt.EVERY, *mt.EVENTS))
                self.assertTrue(job.why and job.minutes)
                self.assertEqual(job.id in ("contracts", "evidence", "archives", "cost", "recovery"), job.alone)
                self.assertFalse({"--apply", "--write", "--forward", "--remember", "--accept"} & set(job.command), "a job only looks")
        self.assertEqual({job.when for job in mt.CALENDAR}, {"quarter", *mt.EVENTS})

    def test_a_job_runs_as_a_program_of_its_own_and_ends_at_its_limit(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(mt._play(["maintenance", "plan", "--days", "0"], root, root / "a.txt", 60), 2)
            self.assertIn("--days must be at least 1", (root / "a.txt").read_text(encoding="utf-8"))
            with mock.patch.object(mt, "start_family", side_effect=lambda command, **more: mt_start([sys.executable, "-c", "import time; time.sleep(60)"], **more)):
                self.assertIsNone(mt._play(["x"], root, root / "b.txt", 0.5))
            self.assertEqual(mt._play(["maintenance", "approve", "recovery", "--words", "yes"], root, root / "c.txt", 60), 0)
            self.assertTrue((root / mt.FOLDER / mt.APPROVED).is_file())  # it worked in the folder it was given
            with mock.patch.object(mt, "STARTER", mt.STARTER.replace("sys.exit(main(sys.argv[1:]))", "raise RuntimeError('boom')")):
                self.assertEqual(mt._play(["x"], root, root / "d.txt", 60), mt.CRASHED)
            self.assertIn("boom", (root / "d.txt").read_text(encoding="utf-8"))

    def test_a_script_of_the_checkout_is_run_with_the_folders_of_this_machine(self) -> None:
        """108.3: speed and memory are measured once for a new game version, not every week (owner 2026-12-30)."""
        job = REAL["cost"]
        self.assertEqual((job.when, job.codes), ("game-version", {0: mt.CLEAN, 1: mt.FOUND}))
        self.assertTrue(mt._program(job.command).startswith("tests/run_cost.py --corpus"))
        with resolved_temp_dir() as root:
            said = mt._spelled(list(job.command), root)
            self.assertEqual(said[2], str(Path.home() / "BridgeForge-cost"))
            self.assertEqual(said[4], root.as_posix() + "/bridgeforge-state/run-cost.jsonl")
            script = root / "look.py"
            _write(script, "import sys\nprint(sys.argv[1:], __name__)\nif sys.argv[1] == 'x': raise RuntimeError('boom')\nsys.exit(int(sys.argv[1]))\n")
            for word, code in (("1", 1), ("0", 0), ("x", mt.CRASHED)):  # a crash is not read as "something was found"
                self.assertEqual(mt._play([str(script), word], root, root / f"{word}.txt", 60), code)
            self.assertIn("['1'] __main__", (root / "1.txt").read_text(encoding="utf-8"))
            self.assertIn("not here: ~/BridgeForge-cost", self._without_home(root, job))

    @staticmethod
    def _without_home(root: Path, job: mt.Job) -> str:
        with mock.patch.dict("os.environ", {"HOME": str(root), "USERPROFILE": str(root)}):
            return mt.hindrance(mt.Book(root), job, NOW) or ""

    def test_the_archives_are_compared_with_the_target_and_a_limit_is_minutes(self) -> None:
        self.assertEqual(REAL["archives"].command[-2:], ("--vanilla-core", "@target"))
        with resolved_temp_dir() as root, mock.patch.object(mt, "_play", side_effect=lambda _c, _r, log, seconds: _write(log, "") or limits.append(seconds) or 0):
            limits: list[float] = []
            _write(root / mt.FOLDER / mt.APPROVED, json.dumps({"look": mt._asked(LOOK)}))
            mt.run(mt.Book(root), [LOOK], clock=lambda: NOW, quiet=True)
        self.assertEqual(limits, [5 * 60 * mt.PATIENCE])


mt_start = mt.start_family


if __name__ == "__main__":
    unittest.main()

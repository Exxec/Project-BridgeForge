"""ROADMAP-3 129.3: when a live run may start, with a made-up clock, keyboard and list of programs."""
from __future__ import annotations

import contextlib
import io
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from bridgeforge.live import idle_gate, pause
from bridgeforge.live.idle_gate import NOT_IDLE, PAUSED, READY, inside, needed_seconds, parse_hours, read_hours, wait, write_hours
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

NIGHT = parse_hours("00:00-06:00")


class _Computer:
    """Time passes only while the gate sleeps, and nobody touches the keys unless `touched_at` says so."""

    def __init__(self, start: str, idle: float, touched_after: float | None = None) -> None:
        self.start, self.elapsed, self.idle, self.touched_after = datetime.fromisoformat(f"2026-12-30T{start}"), 0.0, idle, touched_after
        self.said: list[str] = []

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.elapsed)

    def quiet(self) -> float:
        if self.touched_after is not None and self.elapsed >= self.touched_after:
            return self.elapsed - self.touched_after
        return self.idle + self.elapsed

    def sleep(self, seconds: float) -> None:
        self.elapsed += seconds

    def wait(self, folder: Path, checks: int = 3, **changes) -> int:
        options = {"folder": folder, "now": self.now, "quiet": self.quiet, "running": lambda: False, "queued": lambda: False,
                   "paused": lambda: None, "sleep": self.sleep, "say": self.said.append, **changes}
        return wait(checks, 300, **options)


class HoursTests(unittest.TestCase):
    def test_the_start_belongs_to_the_window_and_the_end_does_not(self) -> None:
        for text, free in (("00:00", True), ("05:59", True), ("06:00", False), ("23:59", False), ("12:00", False)):
            self.assertEqual(inside(NIGHT, datetime.strptime(text, "%H:%M").time()), free, text)
        over_midnight = parse_hours("22:30-01:00")
        for text, free in (("22:29", False), ("22:30", True), ("00:59", True), ("01:00", False)):
            self.assertEqual(inside(over_midnight, datetime.strptime(text, "%H:%M").time()), free, text)

    def test_hours_are_kept_shown_and_taken_away(self) -> None:
        with resolved_temp_dir() as state:
            self.assertEqual(read_hours(state=state), (None, None))
            write_hours("00:00-06:00", state=state)
            self.assertEqual(read_hours(state=state), (NIGHT, None))
            write_hours(None, state=state)
            self.assertEqual(read_hours(state=state), (None, None))
            for wrong in ("0-6", "24:00-06:00", "06:00-06:00", "00:00-06:60", ""):
                with self.assertRaises(ValueError, msg=wrong):
                    write_hours(wrong, state=state)

    def test_a_damaged_hours_file_gives_no_free_hours_and_says_so(self) -> None:
        for content in ("{", '{"hours": 5}', "[]", '{"hours": "all night"}'):
            with resolved_temp_dir() as state:
                _write(state / idle_gate.HOURS_FILE_NAME, content)
                window, problem = read_hours(state=state)
            self.assertIsNone(window, content)
            self.assertIn("the usual wait applies", problem)

    def test_the_command_sets_and_shows_them(self) -> None:
        with resolved_temp_dir() as state, mock.patch.object(idle_gate, "machine_dir", return_value=state):
            shown = [_cli(*words) for words in (["free-hours"], ["free-hours", "00:00-06:00"], ["free-hours", "soon"], ["free-hours"], ["free-hours", "OFF"])]
        self.assertEqual([code for code, _text in shown], [0, 0, 2, 0, 0])
        self.assertIn("always waits ten minutes", shown[0][1])
        self.assertIn("00:00 to 06:00", shown[1][1])
        self.assertIn("00:00 to 06:00", shown[3][1])  # a wrong value leaves the hours as they were
        self.assertIn("always waits ten minutes", shown[4][1])


def _cli(*words: str) -> tuple[int, str]:
    import argparse

    parser = argparse.ArgumentParser()
    pause.add_parser(parser.add_subparsers())
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        return pause.run_cli(parser.parse_args(["live", *words])), out.getvalue()


class WaitTests(unittest.TestCase):
    def test_by_day_ten_quiet_minutes_are_needed(self) -> None:
        with resolved_temp_dir() as folder:
            write_hours("00:00-06:00", state=folder)
            self.assertEqual(_Computer("14:00", idle=599).wait(folder, checks=1), NOT_IDLE)
            self.assertEqual(_Computer("14:00", idle=600).wait(folder, checks=1), READY)

    def test_in_the_free_hours_one_quiet_minute_is_enough_but_somebody_at_the_keys_still_stops_it(self) -> None:
        with resolved_temp_dir() as folder:
            write_hours("00:00-06:00", state=folder)
            self.assertEqual(_Computer("00:00", idle=60).wait(folder, checks=1), READY)
            self.assertEqual(_Computer("02:00", idle=59).wait(folder, checks=1), NOT_IDLE)
            self.assertEqual(_Computer("06:00", idle=60).wait(folder, checks=1), NOT_IDLE)

    def test_the_free_hours_begin_while_it_waits(self) -> None:
        with resolved_temp_dir() as folder:
            write_hours("00:00-06:00", state=folder)
            computer = _Computer("23:58", idle=0)
            self.assertEqual(computer.wait(folder), READY)
        self.assertEqual(computer.now().strftime("%H:%M"), "00:03")

    def test_a_pause_wins_also_in_the_free_hours_and_while_waiting(self) -> None:
        with resolved_temp_dir() as folder:
            write_hours("00:00-06:00", state=folder)
            self.assertEqual(_Computer("01:00", idle=9999).wait(folder, paused=lambda: "live testing is paused"), PAUSED)
            computer = _Computer("14:00", idle=0)
            self.assertEqual(computer.wait(folder, paused=lambda: "paused" if computer.elapsed else None), PAUSED)
            _write(folder / idle_gate.HOLD_NAME, "")  # a hold must not hide a pause
            self.assertEqual(_Computer("01:00", idle=9999).wait(folder, paused=lambda: "paused"), PAUSED)

    def test_a_running_game_or_an_unknown_idle_time_never_starts_a_run(self) -> None:
        with resolved_temp_dir() as folder:
            self.assertEqual(_Computer("14:00", idle=9999).wait(folder, running=lambda: True), NOT_IDLE)
            self.assertEqual(_Computer("14:00", idle=9999).wait(folder, quiet=lambda: None), NOT_IDLE)

    def test_a_short_wait_looks_more_often_and_not_for_a_shorter_time(self) -> None:
        for name in (None, idle_gate.SKIP_NAME):
            with self.subTest(marker=name), resolved_temp_dir() as folder:
                write_hours("00:00-06:00", state=folder)
                if name:
                    idle_gate.set_marker(name, True, folder=folder)
                computer = _Computer("01:00", idle=9999)
                self.assertEqual(computer.wait(folder, checks=12, running=lambda c=computer: c.elapsed < 900), READY)
                self.assertGreaterEqual(computer.elapsed, 900)
                self.assertEqual(_Computer("01:00", idle=9999).wait(folder, checks=12, running=lambda: True), NOT_IDLE)

    def test_who_is_here_is_asked_after_the_list_of_programs(self) -> None:
        with resolved_temp_dir() as folder:
            computer = _Computer("14:00", idle=600, touched_after=30)

            def slow_list() -> bool:
                computer.elapsed += 40
                return False

            self.assertEqual(computer.wait(folder, checks=1, running=slow_list), NOT_IDLE)
            paused_meanwhile = _Computer("14:00", idle=9999)
            self.assertEqual(paused_meanwhile.wait(folder, checks=1, running=lambda: bool(paused_meanwhile.sleep(1)),
                                                   paused=lambda: "paused" if paused_meanwhile.elapsed else None), PAUSED)

    def test_input_is_unknown_outside_the_session_at_the_screen(self) -> None:
        with mock.patch.object(idle_gate.sys, "platform", "win32"), mock.patch.object(idle_gate, "_at_the_screen", return_value=False):
            self.assertIsNone(idle_gate.quiet_seconds())

    def test_the_command_puts_and_takes_away_both_markers(self) -> None:
        with resolved_temp_dir() as state, mock.patch.object(idle_gate, "machine_dir", return_value=state):
            for words, name, there in ((["hold"], idle_gate.HOLD_NAME, True), (["hold", "off"], idle_gate.HOLD_NAME, False), (["go-now"], idle_gate.SKIP_NAME, True)):
                self.assertEqual(_cli(*words)[0], 0)
                self.assertEqual((state / name).exists(), there, words)

    def test_a_run_queue_at_work_keeps_every_other_run_waiting(self) -> None:
        with resolved_temp_dir() as folder:
            self.assertEqual(_Computer("14:00", idle=9999).wait(folder, queued=lambda: True), NOT_IDLE)

    def test_a_hold_uses_up_no_check(self) -> None:
        with resolved_temp_dir() as folder:
            hold = folder / idle_gate.HOLD_NAME
            _write(hold, "")
            computer = _Computer("14:00", idle=600)

            def sleep(seconds: float) -> None:
                computer.elapsed += seconds
                if computer.elapsed >= 100:
                    hold.unlink(missing_ok=True)

            self.assertEqual(computer.wait(folder, checks=1, sleep=sleep), READY)
        self.assertEqual(computer.elapsed, 100)

    def test_go_now_lasts_until_somebody_touches_the_computer(self) -> None:
        with resolved_temp_dir() as folder:
            skip = folder / idle_gate.SKIP_NAME
            _write(skip, "")
            self.assertEqual(_Computer("14:00", idle=15).wait(folder, checks=1), READY)
            self.assertTrue(skip.exists())
            busy = _Computer("14:00", idle=3)
            self.assertEqual(busy.wait(folder, checks=1, running=lambda: True), NOT_IDLE)
            self.assertTrue(skip.exists())  # input beside a running game may be the harness's own
            self.assertEqual(_Computer("14:00", idle=3).wait(folder, checks=1), NOT_IDLE)
            self.assertFalse(skip.exists())
            self.assertEqual(needed_seconds(datetime(2026, 12, 30, 14), None, False), 600)

    def test_a_list_of_programs_that_cannot_be_read_counts_as_a_running_game(self) -> None:
        def listed(text: str, code: int = 0) -> bool:
            with mock.patch.object(idle_gate.subprocess, "run", return_value=mock.Mock(stdout=text, returncode=code)):
                return idle_gate.game_running()

        self.assertTrue(listed('"java.exe","12"\n"notepad.exe","9"\n'))
        self.assertFalse(listed('"notepad.exe","9"\n'))
        self.assertTrue(listed(""))
        self.assertTrue(listed('"notepad.exe","9"\n', 1))
        with mock.patch.object(idle_gate.subprocess, "run", side_effect=OSError):
            self.assertTrue(idle_gate.game_running())


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 100.10: input the harness did not send makes a live run LIVE_INTERRUPTED (inconclusive, run it again).

The fixtures in tests/fixtures/live_input are the input records and actions files of five real runs on Test1's 0.98.5a rig
(2026-12-17/18): RC10-CTB2 was ended by a person (input from the first second, cursor at the screen's top-right corner, no
harness action yet); WH1, WH2 (Nexerelin's page reads) and SA1 passed with nobody there; CTB3 crashed natively 4 s in with no
input at all.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.live import interruption
from bridgeforge.live.input_recorder import HEADER

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "live_input"


def _real(run: str) -> tuple[str, list[dict]]:
    text = (FIXTURES / f"{run}.input.csv").read_text(encoding="ascii")
    return text, json.loads((FIXTURES / f"{run}.actions.json").read_text(encoding="utf-8"))


def _csv(rows: list[tuple[int, int, int, int, str]]) -> str:
    """Rows of (tick, last input tick, cursor x, cursor y, foreground)."""
    return HEADER + "\n" + "".join(f"00:00:{i:02d},{tick},{last},{tick - last},{x},{y},{kind}\n"
                                   for i, (tick, last, x, y, kind) in enumerate(rows))


BASE = 1_000_000


class RealRunTests(unittest.TestCase):
    def test_the_run_a_person_ended_is_interrupted(self) -> None:
        text, actions = _real("RC10-CTB2-0985a-20261218")
        found = interruption.foreign_events(text, actions)
        self.assertEqual(len(found), 18)
        self.assertEqual((found[0].time, found[0].cursor, found[0].foreground), ("00:01:50", (1493, 835), "other"))
        self.assertIn((1919, 0), [e.cursor for e in found])

    def test_runs_with_nobody_there_are_not(self) -> None:
        for run in ("RC10-WH1-0985a-20261217", "RC10-WH2-0985a-20261218", "RC10-SA1-0985a-20261217", "RC10-CTB3-0985a-20261218"):
            with self.subTest(run=run):
                self.assertEqual(interruption.foreign_events(*_real(run)), [])

    def test_real_runs_replayed_as_stamped_runs_show_no_moved_cursor(self) -> None:
        # Review of 100.10: a click moves the cursor right after its stamp and clicks 0.4 s later, so a row sampled in between
        # shows the moved cursor with the front's Alt tap still the last input (SA1 at 50.2 s and 138.4 s, WH2 at 60.1 s). Each
        # action is given the stamp it would have had, with a front 0.5 s before it (the screen-read leads are not known here,
        # so only the moved-cursor events are asserted).
        for run in ("RC10-WH1-0985a-20261217", "RC10-WH2-0985a-20261218", "RC10-SA1-0985a-20261217"):
            with self.subTest(run=run):
                text, actions = _real(run)
                origin, _ = interruption.input_events(text)
                stamped = [{**a, "tick": origin + int(a["t"] * 1000), "fronts": [origin + int(a["t"] * 1000) - 500]} for a in actions]
                moved = [e for e in interruption.foreign_events(text, stamped) if e.cursor_moved]
                self.assertEqual(moved, [])

    def test_judge_names_when_and_where(self) -> None:
        found = interruption.judge(FIXTURES / "RC10-CTB2-0985a-20261218.input.csv", [])
        self.assertEqual(found["foreign"], 18)
        self.assertEqual(found["first"], "00:01:50 (cursor 1493,835, other in front)")
        self.assertEqual(found["last"], "00:02:18 (cursor 977,584, other in front)")
        text = interruption.detail(found, "LIVE_STUCK", "main-menu", "the game never logged that the main menu was up")
        self.assertIn("18 inputs the harness did not send, the first at 00:01:50 (cursor 1493,835", text)
        self.assertIn("run it again", text)
        self.assertIn("LIVE_STUCK at main-menu: the game never logged", text)


class StampedActionTests(unittest.TestCase):
    """Since 100.10 each action carries the recorder's tick and its front() ticks: a new run is judged by exactly what it sent."""

    def test_a_click_and_its_front_are_the_harness(self) -> None:
        rows = [(BASE, BASE - 900_000, 5, 5, "game"), (BASE + 1000, BASE + 600, 5, 5, "game"),  # the Alt tap, cursor still
                (BASE + 2000, BASE + 1500, 300, 400, "game")]  # the click moved the cursor
        actions = [{"t": 1.0, "action": "click 0.5,0.5", "log_bytes": 1, "tick": BASE + 1050, "fronts": [BASE + 550]}]
        self.assertEqual(interruption.foreign_events(_csv(rows), actions), [])

    def test_a_cursor_that_moves_at_a_front_is_a_person(self) -> None:
        rows = [(BASE, BASE - 900_000, 5, 5, "game"), (BASE + 1000, BASE + 600, 70, 80, "game")]
        actions = [{"t": 9.0, "action": "click 0.5,0.5", "log_bytes": 1, "tick": BASE + 9000, "fronts": [BASE + 550]}]
        self.assertEqual(len(interruption.foreign_events(_csv(rows), actions)), 1)

    def test_a_cursor_moved_while_the_screen_is_read_is_a_person(self) -> None:
        # The front's window excuses a moved cursor only in a row sampled after the click's stamp (SetCursorPos comes after it).
        rows = [(BASE, BASE - 900_000, 5, 5, "game"), (BASE + 1000, BASE + 600, 70, 80, "game"),  # sampled before the click
                (BASE + 4200, BASE + 3700, 300, 400, "game")]
        actions = [{"t": 3.5, "action": "click 0.5,0.5", "log_bytes": 1, "tick": BASE + 3500, "fronts": [BASE + 550]}]
        self.assertEqual([e.tick for e in interruption.foreign_events(_csv(rows), actions)], [BASE + 600])
        rows[1] = (BASE + 3600, BASE + 600, 70, 80, "game")  # the same input, seen after the click's stamp: the harness's
        self.assertEqual(interruption.foreign_events(_csv(rows), actions), [])

    def test_input_long_after_an_action_is_a_person(self) -> None:
        rows = [(BASE, BASE - 900_000, 5, 5, "game"), (BASE + 1000, BASE + 600, 5, 5, "game"),
                (BASE + 9000, BASE + 8800, 5, 5, "game")]
        actions = [{"t": 0.5, "action": "key 0x20", "log_bytes": 1, "tick": BASE + 550, "fronts": []}]
        found = interruption.foreign_events(_csv(rows), actions)
        self.assertEqual([e.tick for e in found], [BASE + 8800])

    def test_a_scroll_covers_its_notches(self) -> None:
        rows = [(BASE, BASE - 900_000, 5, 5, "game")] + [(BASE + s * 1000, BASE + s * 1000 - 10, 5, 5, "game") for s in range(2, 7)]
        actions = [{"t": 1.0, "action": "scroll 0.31,0.6,-40", "log_bytes": 1, "tick": BASE + 1000, "fronts": []}]
        self.assertEqual(interruption.foreign_events(_csv(rows), actions), [])

    def test_the_tick_wrap(self) -> None:
        top = 2 ** 32 - 300
        rows = [(top, top - 900_000, 5, 5, "game"), (top + 1000 - 2 ** 32, top + 600 - 2 ** 32, 9, 9, "game")]
        actions = [{"t": 0.6, "action": "click 0.5,0.5", "log_bytes": 1, "tick": top + 500 - 2 ** 32, "fronts": []}]
        self.assertEqual(interruption.foreign_events(_csv(rows), actions), [])

    def test_the_first_samples_input_is_from_before_the_run(self) -> None:
        rows = [(BASE, BASE - 10, 5, 5, "other"), (BASE + 1000, BASE - 10, 5, 5, "other")]
        self.assertEqual(interruption.foreign_events(_csv(rows), []), [])


class JudgeTests(unittest.TestCase):
    def test_one_stray_input_is_tolerated(self) -> None:
        from tests.support import resolved_temp_dir

        rows = [(BASE, BASE - 900_000, 5, 5, "game"), (BASE + 1000, BASE + 600, 70, 80, "game")]
        with resolved_temp_dir() as base:
            path = base / "run.stdout.log.input.csv"
            path.write_text(_csv(rows), encoding="ascii")
            self.assertIsNone(interruption.judge(path, []))
            rows.append((BASE + 2000, BASE + 1600, 90, 80, "game"))
            path.write_text(_csv(rows), encoding="ascii")
            self.assertEqual(interruption.judge(path, [])["foreign"], interruption.MIN_FOREIGN_EVENTS)

    def test_no_record_no_judgement(self) -> None:
        self.assertIsNone(interruption.judge(FIXTURES / "missing.input.csv", []))


class ConsumerTests(unittest.TestCase):
    """LIVE_INTERRUPTED is never a pass: `probe-group live` exits 1 and plays no reload after it, and says it was interrupted;
    `probe-group report` warns and `record` refuses the log, which a LIVE_DONE turned LIVE_INTERRUPTED keeps whole."""

    @staticmethod
    def _log(base: Path, run: str = "RC10-CTB2-0985a-20261218", actions: bool = True) -> Path:
        log = base / f"{run}.stdout.log"
        log.write_text("", encoding="utf-8")
        Path(f"{log}.input.csv").write_bytes((FIXTURES / f"{run}.input.csv").read_bytes())
        if actions:
            Path(f"{log}.actions.json").write_bytes((FIXTURES / f"{run}.actions.json").read_bytes())
        return log

    def test_the_files_beside_a_log_are_judged(self) -> None:
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as base:
            self.assertEqual(interruption.judge_run(self._log(base))["foreign"], 18)
            self.assertIsNone(interruption.judge_run(self._log(base, "RC10-WH1-0985a-20261217")))
            # No actions file: the harness did not drive the run (--interactive); the operator's input is the run.
            self.assertIsNone(interruption.judge_run(self._interactive(base)))

    def _interactive(self, base: Path) -> Path:
        folder = base / "interactive"
        folder.mkdir()
        return self._log(folder, actions=False)

    def test_record_refuses_an_interrupted_run_and_report_warns(self) -> None:
        from bridgeforge.probe.probe_record import group_report, record_group
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as base:
            log = self._log(base)
            recorded = record_group(log, {}, base / "queue", base / "rig", test_id="RC10-CTB2-0985a-20261218", archive=True)
            report = group_report(log, {})
        self.assertEqual((recorded["recorded"], recorded["archived"]), ([], []))
        self.assertTrue(recorded["stopped"]["why"].startswith("LIVE_INTERRUPTED: 18 inputs the harness did not send"))
        self.assertEqual(report["interruption"]["foreign"], 18)

    def test_probe_group_live_stops_and_says_interrupted(self) -> None:
        import argparse
        import contextlib
        import io
        from unittest import mock

        from bridgeforge.live import live_run
        from bridgeforge.probe import cmd_probe_group
        from bridgeforge.rig import rig_prefs
        from bridgeforge.save import save_reload_run

        args = argparse.Namespace(interactive=False, save_reload=True, json=False, test_id="T1", bat="run.bat", menu_timeout=1,
                                  natural_exit=False, exit_wait=1, no_graceful_close=False)
        first = live_run.LiveResult("LIVE_INTERRUPTED", "combat-round-1", "a person used the test machine during the run: ...",
                                    log="T1.stdout.log", stages=["main-menu", "campaign", "combat-1"], rounds=1)
        out = io.StringIO()
        with mock.patch.object(live_run, "live_run", return_value=first), \
                mock.patch.object(rig_prefs, "owner_prefs_kept", contextlib.nullcontext), \
                mock.patch.object(save_reload_run, "save_reload_configured", return_value=True), \
                mock.patch.object(save_reload_run, "clear_stale_fingerprint"), \
                mock.patch.object(save_reload_run, "reload_run") as reload_run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cmd_probe_group._probe_live(args, Path("queue"), Path("rig"))
        self.assertEqual(code, 1)
        reload_run.assert_not_called()
        self.assertIn("interrupted (at combat-round-1): a person used the test machine", out.getvalue())
        self.assertNotIn("Next: bridgeforge probe-group report", out.getvalue())


if __name__ == "__main__":
    unittest.main()

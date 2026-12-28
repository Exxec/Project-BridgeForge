"""ROADMAP-3 104.42: a run ends when the game shows its Fatal dialog, instead of waiting out the stage."""
from __future__ import annotations

import contextlib
import time
import unittest
from unittest import mock

from bridgeforge import duel_run
from bridgeforge.live import live_run, window_gone
from bridgeforge.save import save_reload_run
from tests.support import resolved_temp_dir
from tests.test_live_run import FakeGame

# The line the watcher wrote for RC10's own dialog (Zorg, 2026-12-27).
FATAL = ("08:49:31 window: 'Starsector 0.98.5a-RC10'\n08:49:31 dialog: 'Starsector 0.98.5a-RC10' text: 'Fatal: java.lang.RuntimeException: Ship hull variant "
         "or fighter wing with id: [zorg_probe_Configurated] not found! Check starsector.log for more info.'\n")
LONG = 30.0  # a stage's wait in these tests: the run must end long before it


class FatalDialogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = self.enterContext(resolved_temp_dir())
        self.log = self.folder / "T1.stdout.log"
        self.windows = self.folder / "T1.windows.txt"

    def _drive(self, game: FakeGame, drive=live_run.drive, **waits):
        started = time.monotonic()
        result = drive(self.log, game.hands(), **waits)
        self.assertLess(time.monotonic() - started, LONG / 2)
        return result

    def test_a_fatal_at_new_game_ends_the_run_with_the_dialogs_text(self) -> None:
        game = FakeGame(self.log, stall_at="new-game")
        game.window_gone_on = None
        click = game.click

        def click_then_fatal(fx: float, fy: float) -> None:
            click(fx, fy)
            if (fx, fy) == live_run.START_GAME:
                self.windows.write_text(FATAL, encoding="utf-8")

        with mock.patch.object(game, "click", click_then_fatal):
            result = self._drive(game, campaign_timeout=LONG)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))
        self.assertIn("Fatal: java.lang.RuntimeException: Ship hull variant or fighter wing with id: [zorg_probe_Configurated]", result.detail)

    def test_a_fatal_before_the_main_menu_ends_the_run_there(self) -> None:
        game = FakeGame(self.log)
        self.log.write_text("loading\n", encoding="utf-8")
        self.windows.write_text(FATAL, encoding="utf-8")
        result = self._drive(game, menu_timeout=LONG)
        self.assertEqual((result.verdict, result.stage, result.stages), ("LIVE_STUCK", "main-menu", []))
        self.assertIn("Fatal dialog", result.detail)
        self.assertEqual(game.actions, [])

    def test_a_fatal_in_the_reload_ends_it_too(self) -> None:
        game = FakeGame(self.log)
        self.log.write_text("loading\n", encoding="utf-8")
        self.windows.write_text(FATAL, encoding="utf-8")
        result = self._drive(game, save_reload_run.drive_reload, menu_timeout=LONG)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "main-menu"))
        self.assertIn("zorg_probe_Configurated", result.detail)

    def test_other_windows_and_dialogs_do_not_end_a_run(self) -> None:
        self.windows.write_text("08:49:31 window: 'Fatal: not a dialog'\n08:49:31 dialog: 'Starsector' text: 'A newer version is available'\n", encoding="utf-8")
        self.assertIsNone(window_gone.fatal_dialog(self.log))
        self.assertEqual(self._drive(FakeGame(self.log), combat_timeout=LONG).verdict, "LIVE_DONE")

    def test_a_marker_already_logged_wins_over_the_dialog(self) -> None:
        self.log.write_text("the marker (x)\n", encoding="utf-8")
        self.windows.write_text(FATAL, encoding="utf-8")
        self.assertTrue(live_run.wait_for(self.log, "marker (x)", LONG, FakeGame.hands(FakeGame(self.folder / "other.stdout.log"))))


    def test_the_watcher_gets_time_for_its_screenshot_before_the_run_ends(self) -> None:
        self.windows.write_text(FATAL, encoding="utf-8")
        slept: list[float] = []
        with self.assertRaises(window_gone.GameFatal):
            window_gone.stop_on_fatal(self.log, slept.append)
        self.assertEqual(slept, [window_gone.SHOT_SECONDS])

    def test_a_fatal_before_or_during_a_duel_is_the_runs_problem(self) -> None:
        # Review of PR 406: at the menu wait it left run_duel as a raw error, and a duel's own wait never looked.
        hands = FakeGame(self.folder / "other.stdout.log").hands()

        @contextlib.contextmanager
        def game(*_args, **_kwargs):
            yield self.log, hands, 14

        def duel(*_args) -> str:
            self.windows.write_text(FATAL, encoding="utf-8")
            return f"ended: {duel_run.wait_for_end(self.log, 'a', LONG, hands, self.folder, 'T1')}"

        for name, menu, fatal in (("before the menu", "loading\n", FATAL), ("during a duel", "Playing music with id [miscallenous_main_menu.ogg]\n", "")):
            with self.subTest(name), mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(live_run, "running_game", game), \
                    mock.patch.object(duel_run, "_play_duels", side_effect=duel):
                self.log.write_text(menu, encoding="utf-8")
                self.windows.write_text(fatal, encoding="utf-8")
                started = time.monotonic()
                problem = duel_run.run_duel(self.folder, "T1")["problem"]
                self.assertLess(time.monotonic() - started, LONG / 2)
                self.assertTrue(problem.startswith("window: the game stopped with a Fatal dialog: Fatal: java.lang"), problem)


if __name__ == "__main__":
    unittest.main()

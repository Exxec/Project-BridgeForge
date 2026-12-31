"""probe-group duel: the log parser and summary, and the mod install (the clicks are proven live, not here)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import duel_run
from bridgeforge.live.live_run import GameRefused
from tests.support import link_dir, main_menu_rows, resolved_temp_dir

LOG = "\n".join([
    "1 [Thread-9] INFO  data.scripts.bfduel.BfDuelPlugin  - BF-DUEL|seeker|START|label=seeker",
    "2 [Thread-9] INFO  x - BF-DUEL|seeker|SECOND|t=1.0 frames=60 avgMs=16.7 maxMs=20.0 alive=1/1 hulks=0 ships=2 projectiles=5 missiles=0 beams=0 asteroids=0",
    "3 [Thread-9] INFO  x - BF-DUEL|seeker|FIGHT|gameSeconds=2.5 realSeconds=3.1 destroyed=ART_shockwave owner=0 ships=3 projectiles=40",
    "4 [Thread-9] INFO  x - BF-DUEL|seeker|SECOND|t=3.0 frames=20 avgMs=50.0 maxMs=120.5 alive=0/1 hulks=7 ships=9 projectiles=60 missiles=0 beams=0 asteroids=0",
    "5 [Thread-9] INFO  x - BF-DUEL|seeker|DESTRUCTION-COST|t=6.5 worstFrameMs=120.5 in the 4 s after the last destruction",
    "6 [Thread-9] INFO  x - BF-DUEL|seeker|END|t=15.0 frames=900 avgMs=20.1 worstMs=120.5 reason=side-gone",
    "7 [Thread-9] INFO  x - BF-DUEL|baseline|SECOND|t=1.0 frames=60 avgMs=16.7 maxMs=17.0 alive=1/1 hulks=0 ships=2 projectiles=5 missiles=0 beams=0 asteroids=0",
    "other line",
])


class ParseTests(unittest.TestCase):
    def test_summary_splits_frame_time_at_the_first_destruction(self) -> None:
        summary = duel_run.summarise(duel_run.parse_duel_log(LOG))
        seeker = summary["seeker"]
        self.assertEqual((seeker["avg_ms_before"], seeker["avg_ms_after"]), (16.7, 50.0))
        self.assertEqual((seeker["worst_frame_ms"], seeker["worst_after_destruction_ms"], seeker["peak_hulks"]), (120.5, 120.5, 7))
        self.assertEqual((seeker["fight_game_seconds"], seeker["fight_real_seconds"]), (2.5, 3.1))
        self.assertTrue(seeker["finished"])
        self.assertFalse(summary["baseline"]["finished"])
        self.assertIsNone(summary["baseline"]["first_destruction_t"])


class InstallTests(unittest.TestCase):
    def test_installs_the_mod_and_enables_it_beside_the_others(self) -> None:
        with resolved_temp_dir() as base:
            rig = base / "rig"
            (base / "core").mkdir()
            (rig / "mods").mkdir(parents=True)
            link_dir(base / "core", rig / "starsector-core")
            (rig / "mods" / "enabled_mods.json").write_text(json.dumps({"enabledMods": ["SEEKER"]}), encoding="utf-8")
            with mock.patch("bridgeforge.live.pause.refusal", return_value=None), mock.patch("bridgeforge.boot_test._running_java_under", return_value=[]):
                target = duel_run.install_duel_mod(rig)
            enabled = json.loads((rig / "mods" / "enabled_mods.json").read_text(encoding="utf-8"))["enabledMods"]
            self.assertTrue((target / "mod_info.json").is_file())
            self.assertTrue((target / "data" / "scripts" / "bfduel" / "BfDuelPlugin.java").is_file())
        self.assertEqual(enabled, ["SEEKER", "bf_duel"])

    def test_a_folder_that_is_not_a_rig_is_refused(self) -> None:
        with resolved_temp_dir() as base:
            with mock.patch("bridgeforge.live.pause.refusal", return_value=None), self.assertRaises(GameRefused):
                duel_run.install_duel_mod(base / "nope")

    def test_a_misread_main_menu_plays_no_duel(self) -> None:
        # 98.11: the Missions click is refused on a menu that reads as eleven buttons; no duel is played and the run says why.
        import contextlib

        from bridgeforge.live import live_run, main_menu

        with resolved_temp_dir() as base:
            log = base / "duel.stdout.log"
            log.write_text("1 [main] INFO  Reading save data from [x]\n", encoding="utf-8")
            clicks: list[tuple] = []
            hands = live_run.Hands(click=lambda fx, fy: clicks.append((fx, fy)), key=lambda v: None, scroll=lambda *a: None,
                                   sleep=lambda s: None, front=lambda: None, geometry=lambda: (0, 0, 0, 1920, 1440))

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                yield log, hands, 14

            menu = main_menu_rows(11)
            (base / "duel.stdout.log.input.csv").write_text(  # 98.13: the duel result carries the launch's desktop record
                "time,tick_ms,last_input_tick_ms,idle_ms,cursor_x,cursor_y,foreground\n00:00:01,1,1,0,1,2,game\n", encoding="ascii")
            with mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(live_run, "running_game", game), \
                    mock.patch.object(main_menu, "_menu_buttons", lambda _hands: menu):
                result = duel_run.run_duel(base, "DUEL-T")
        self.assertEqual((result["played"], clicks), ([], []))
        self.assertIn("main-menu: the main menu read as 11 buttons", result["problem"])
        self.assertEqual(result["desktop"]["segments"], "game 1s")

    def test_the_menu_music_line_alone_counts_as_the_menu_up(self) -> None:
        # 98.23 (j): with `continue` naming no save the rig has, the menu never logs "Reading save data from"; twice the
        # slot-fit runs were reported as never reaching a menu that was up. The music line must be enough.
        import contextlib

        from bridgeforge.live import live_run

        with resolved_temp_dir() as base:
            log = base / "duel.stdout.log"
            log.write_text("1 [main] INFO  Playing music with id [miscallenous_main_menu.ogg]\n", encoding="utf-8")
            hands = live_run.Hands(click=lambda fx, fy: None, key=lambda v: None, scroll=lambda *a: None,
                                   sleep=lambda s: None, front=lambda: None, geometry=lambda: (0, 0, 0, 1920, 1440))

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                yield log, hands, 14

            with mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(live_run, "running_game", game), \
                    mock.patch.object(live_run, "wait_for", wraps=live_run.wait_for) as waited, \
                    mock.patch.object(duel_run, "_play_duels", return_value="stub: played nothing") as played:
                result = duel_run.run_duel(base, "DUEL-T")
        self.assertEqual(result["problem"], "stub: played nothing")
        played.assert_called_once()
        self.assertIs(waited.call_args.args[1], live_run.MENU_READY)

    def test_another_screen_after_the_click_on_missions_plays_no_duel(self) -> None:
        # 98.11: the duel's row and Play clicks would go into whatever screen is up.

        from bridgeforge.live import live_run

        clicks: list[tuple] = []
        hands = live_run.Hands(click=lambda *at: clicks.append(at), key=lambda v: None, scroll=lambda *a: None, sleep=lambda s: None)
        with resolved_temp_dir() as base, mock.patch.object(live_run, "click_menu"), \
                mock.patch.object(live_run, "mission_list_up", return_value=False):
            problem = duel_run._play_duels(base / "x.log", hands, 14, 1.0, None, [], base, "DUEL-T")
        self.assertIn("mission-list:", problem)
        self.assertEqual(clicks, [])

    def _play_two(self, base: Path, lost_continues: int = 0, lost_plays: int = 0, list_seen=None) -> tuple:
        """Two duels against a small stand-in for the game: Play starts a battle only from the mission list, Continue leaves the results."""

        from bridgeforge.live import live_run

        log = base / "DUEL-T.stdout.log"
        log.write_text("", encoding="utf-8")
        game = {"screen": "list", "continues": lost_continues, "plays": lost_plays, "battles": 0, "clicks": []}

        def click(fx, fy):
            game["clicks"].append((fx, fy))
            if (fx, fy) == live_run.COMBAT_CONTINUE and game["screen"] == "results":
                game["continues"] -= 1
                game["screen"] = "results" if game["continues"] >= 0 else "list"
            elif (fx, fy) == live_run.PLAY_MISSION and game["screen"] == "list":
                game["plays"] -= 1
                if game["plays"] < 0:
                    label = ("one", "two")[game["battles"]]
                    game["battles"] += 1
                    with log.open("a", encoding="utf-8") as out:
                        out.write(f"BF-DUEL|{label}|START|label={label}\nBF-DUEL|{label}|END|t=1\n")
                    game["screen"] = "results"

        hands = live_run.Hands(click=click, key=lambda v: None, scroll=lambda *a: None, sleep=lambda s: None)
        seen = list_seen or (lambda _hands: game["screen"] == "list")
        played: list[str] = []
        with mock.patch.object(live_run, "click_menu"), mock.patch.object(live_run, "mission_list_up", side_effect=seen), \
                mock.patch.object(live_run, "mission_list_layout", return_value=(0, 2)), \
                mock.patch.object(duel_run, "DUEL_MISSIONS", ("one", "two")), mock.patch.object(duel_run, "START_TIMEOUT", 0.05):
            problem = duel_run._play_duels(log, hands, 14, 0.5, None, played, base, "DUEL-T")
        return problem, played, game

    def test_a_lost_click_on_continue_is_clicked_again(self) -> None:
        # 104.65: EXORENDER-15-20261229 clicked Continue once, stayed on the results and waited 900 s for a second battle.
        with resolved_temp_dir() as base:
            problem, played, _game = self._play_two(base, lost_continues=1)
        self.assertEqual((problem, played), (None, ["one", "two"]))

    def test_an_unreadable_screen_still_gets_its_second_continue_before_the_retry(self) -> None:
        with resolved_temp_dir() as base:
            problem, played, _game = self._play_two(base, lost_continues=1, list_seen=lambda _hands: None)
        self.assertEqual((problem, played), (None, ["one", "two"]))

    def test_a_mission_list_that_never_comes_back_stops_the_run_and_says_so(self) -> None:
        with resolved_temp_dir() as base:
            problem, played, game = self._play_two(base, lost_continues=99)
        self.assertIn("two: the mission list did not come back after one", problem)
        self.assertEqual((played, game["battles"]), (["one"], 1))

    def test_a_battle_that_does_not_start_is_tried_once_more_then_reported(self) -> None:
        with resolved_temp_dir() as base:
            self.assertEqual(self._play_two(base, lost_plays=1)[:2], (None, ["one", "two"]))
        with resolved_temp_dir() as base:
            problem, played, game = self._play_two(base, lost_plays=9)
        self.assertIn("one: the battle did not start, also on a second try", problem)
        self.assertEqual((played, game["plays"]), ([], 7))

    def test_a_game_not_in_front_plays_no_duel(self) -> None:
        # 98.12: a game that does not come to the front, also on a second try, gets no click, and the run says why.
        import contextlib

        from bridgeforge.live import live_run, main_menu

        with resolved_temp_dir() as base:
            log = base / "duel.stdout.log"
            log.write_text("1 [main] INFO  Reading save data from [x]\n", encoding="utf-8")
            clicks: list[tuple] = []
            hands = live_run.Hands(click=lambda fx, fy: clicks.append((fx, fy)), key=lambda v: None, scroll=lambda *a: None,
                                   sleep=lambda s: None, front=lambda: False, geometry=lambda: (0, 0, 0, 1920, 1440))

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                yield log, hands, 14

            # The menu reader is stubbed, so a regression that plays on never screenshots the real desktop (second review).
            menu = [(0.72, 0.30 + 0.05 * i) for i in range(9)]
            with mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(live_run, "running_game", game), \
                    mock.patch.object(main_menu, "_menu_buttons", lambda _hands: menu):
                # A short battle wait, so a regression that plays on fails in seconds rather than waiting out a battle.
                result = duel_run.run_duel(base, "DUEL-T", combat_timeout=0.5)
        self.assertEqual((result["played"], clicks), ([], []))
        self.assertIn("front: the game window did not come to the front", result["problem"])

    def test_a_window_that_is_gone_is_the_duels_problem_not_a_traceback(self) -> None:
        import contextlib

        from bridgeforge.live import live_run

        with resolved_temp_dir() as base:
            log = base / "duel.stdout.log"
            log.write_text("1 [main] INFO  Reading save data from [x]\n", encoding="utf-8")

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                yield log, live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None), 14

            with mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(live_run, "running_game", game), \
                    mock.patch.object(duel_run, "_play_duels", side_effect=live_run.GameWindowGone("the game window is gone")):
                result = duel_run.run_duel(base, "DUEL-T")
        self.assertEqual(result["problem"], "window: the game window is gone")


if __name__ == "__main__":
    unittest.main()

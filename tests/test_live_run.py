"""probe-group live (ROADMAP 60f(2)): the sequence and its log-confirmed stages, with fake hands and a scripted log."""
from __future__ import annotations

import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.live import live_run, main_menu
from tests.support import main_menu_rows, resolved_temp_dir


class FakeGame:
    """Hands that record every action and append log lines when the run reaches the stage that would produce them. As in the real
    game, a battle logs its round and 'combat START' as it begins, and after its END the game defines the mission again, which
    logs the next round's line (`late_redefinition`: only at the next pause, as when the game takes its time). `lost_starts` names
    DEPLOY clicks (1-based) that start nothing, like the round-2 restarts of UAF and SR3-LIVE-0985a-20261117. `dies_at_deploy`
    ends the game at that DEPLOY click; after it, clicks, scrolls and front() raise as real_hands' geometry() does (a key press
    needs no window)."""

    def __init__(self, log: Path, rounds: int = 1, stall_at: str | None = None, lost_starts: tuple[int, ...] = (),
                 late_redefinition: bool = False, dies_at_deploy: int | None = None, dies_in_battle: bool = False,
                 saves_after_end: bool = False, menu_after_exits: int | None = None, lost_spaces: int = 0,
                 round_seconds: float = 0.0, window_gone_on: tuple[float, float] | None = None,
                 window_gone_at_deploy: int | None = None, extra_bands: int = 0, front_fails: tuple[int, ...] = (),
                 closes_after_last: bool = False, lost_deploys: int = 0, lost_in_round: int = 1,
                 logs_ships: bool = False) -> None:
        # lost_deploys: in battle `lost_in_round`, that many DEPLOY clicks leave the deployment window open, where SPACE does nothing (RC10MS-20261224-G20,
        # 93.69). logs_ships: the probe names the ships once the battle runs (its advance() returns early while paused).
        self.lost_deploys, self.lost_in_round, self.logs_ships, self.window_open = lost_deploys, lost_in_round, logs_ships, False
        self.closes_after_last = closes_after_last  # the game window closes as the last round's battle ends (88.2)
        self.log, self.rounds, self.stall_at = log, rounds, stall_at
        self.extra_bands = extra_bands  # bands the menu reader sees below the nine buttons (98.11)
        # front_fails: these front() calls (1-based) report that the game did not come to the front (98.12)
        self.front_fails, self.fronts = set(front_fails), 0
        # window_gone_on: a click on this point finds no window (SR7-LIVE-0985a-20261117's New Game click, 93.50);
        # window_gone_at_deploy: the Nth DEPLOY click does
        self.window_gone_on, self.window_gone_at_deploy = window_gone_on, window_gone_at_deploy
        # lost_spaces: that many SPACE presses in battle land before the mission takes input (SA-SR2-20261119 lost the press
        # after deploying and the first retry). round_seconds: the battle runs that long after the press that takes, then
        # logs END (93.62); 0 ends it at once.
        self.lost_spaces, self.round_seconds, self.timers = lost_spaces, round_seconds, []
        self.dies_at_deploy, self.dies_in_battle, self.alive = dies_at_deploy, dies_in_battle, True
        self.lost_starts, self.late_redefinition = set(lost_starts), late_redefinition
        self.actions: list[tuple] = []
        self.combat_started = self.deploys = 0
        self.running, self.pending_redefinition = False, None
        self.captures: list[Path] = []
        self.list_shots: list[str] = []  # the pictures every run keeps of the main menu and the mission list (98.11)
        # saves_after_end: the probe saves after 'campaign END' and logs 'cmdSave returned' at the second pause after it (the New
        # Game flow's own pause after Start Game is shorter than the save); keys and clicks sent before that are lost to the save,
        # as in P962BS4 and P962YC2 (93.59). "never": the save never reports.
        self.saves_after_end, self.saving, self.save_pauses, self.lost_to_save = saves_after_end, False, 0, []
        # menu_after_exits (96.9): the fake has a readable screen, and the main menu shows after that many Exit-OK clicks (the
        # earlier ones are lost, as in a stall); a large number means it never shows.
        self.menu_after_exits, self.exit_oks, self.menu = menu_after_exits, 0, False
        self.log.write_text("1 [main] INFO  Reading save data from [x]\n", encoding="utf-8")

    def _append(self, text: str) -> None:
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def _round_line(self, ahead: int = 0) -> str:
        number = (self.combat_started - 1 + ahead) % self.rounds + 1
        return f"BF-PROBE|0.3.3|combat-round|INFO|round {number} of {self.rounds}|hulls 1-2 of 2"

    def _window(self) -> None:
        if not self.alive:
            raise live_run.GameWindowGone("the game window is gone")

    def front(self) -> bool | None:
        self._window()
        self.fronts += 1
        return False if self.fronts in self.front_fails else None

    def scroll(self, *args) -> None:
        self._window()
        self.actions.append(("scroll", *args))

    def click(self, fx: float, fy: float) -> None:
        self._window()
        if (fx, fy) == self.window_gone_on or ((fx, fy) == live_run.DEPLOY and self.deploys + 1 == self.window_gone_at_deploy):
            raise live_run.GameWindowGone("the game window is gone")
        self.actions.append(("click", fx, fy))
        if self.saving:
            self.lost_to_save.append(("click", fx, fy))
        if self.menu_after_exits is not None:
            if (fx, fy) == live_run.GAME_MENU_EXIT_OK:
                self.exit_oks += 1
                self.menu = self.exit_oks >= self.menu_after_exits
            elif self.menu:
                self.menu = False  # Missions clicked: the menu gives way to the mission list
        if (fx, fy) == live_run.START_GAME and self.stall_at != "new-game":
            self._append("BF-PROBE|0.2.23|probe|INFO|campaign|END")
            self.saving, self.save_pauses = bool(self.saves_after_end), 2
        if (fx, fy) == live_run.DEPLOY and self.running:
            self._deploy()  # the battle is loaded: this click is on its deployment window, or on a map without one
        elif (fx, fy) == live_run.DEPLOY:
            self.deploys += 1
            if self.deploys == self.dies_at_deploy:
                self.alive = False  # the java process exited while the battle loaded
                return
            if self.deploys in self.lost_starts:
                return  # the clicks landed nowhere: no mission, no battle
            self.combat_started += 1
            self.running = True
            self._append(self._round_line())
            self._append("BF-PROBE|0.3.3|probe|INFO|combat|START")
            self.window_open = True
            self._deploy()

    def _deploy(self) -> None:
        if not self.window_open:
            return
        if self.lost_deploys and self.combat_started == self.lost_in_round:
            self.lost_deploys -= 1
            return
        self.window_open = False

    def key(self, vk: int) -> None:
        self.actions.append(("key", vk))
        if self.saving:
            self.lost_to_save.append(("key", vk))
        if vk != live_run.SPACE_KEY or not self.running or self.window_open:
            return
        if self.dies_in_battle:
            self.alive = False  # the java process exited mid-battle
            return
        if self.stall_at == "first-space":
            self.stall_at = None  # the first press landed before the mission took input; the next one starts it
            return
        if self.lost_spaces:
            self.lost_spaces -= 1
            return
        if self.stall_at != "combat":
            self.running = False
            if self.logs_ships:
                self._append("BF-PROBE|0.3.3|combat-deployment|INFO|x|hull=x owner=0")
            if self.round_seconds:
                timer = threading.Timer(self.round_seconds, self._end_round)
                timer.daemon = True
                self.timers.append(timer)
                timer.start()
            else:
                self._end_round()

    def _end_round(self) -> None:
        self._append("BF-PROBE|0.3.3|probe|INFO|combat|END")
        if self.late_redefinition:
            self.pending_redefinition = self._round_line(1)
        else:
            self._append(self._round_line(1))
        if self.closes_after_last and self.combat_started == self.rounds:
            self.alive = False

    def sleep(self, _seconds: float) -> None:
        if self.saving and self.saves_after_end != "never":
            self.save_pauses -= 1
            if self.save_pauses == 0:
                self.saving = False
                self._append("BF-PROBE|0.3.3|save|INFO|campaign|cmdSave returned true")
        if self.pending_redefinition:
            self._append(self.pending_redefinition)
            self.actions.append(("logged", "redefinition"))
            self.pending_redefinition = None

    def capture(self, path: Path) -> bool:
        if path.name.endswith((".main-menu.png", ".mission-list.png")):
            self.list_shots.append(path.name)
            return True
        self.captures.append(path)
        return True

    def menu_buttons(self, _hands) -> list[tuple[float, float]]:
        """The main menu's nine buttons while it shows, none on any other screen (stands in for main_menu._menu_buttons);
        `extra_bands` more below them, as RC9NC-LIVE3's reading had (98.11)."""
        count = 9 + self.extra_bands
        return main_menu_rows(count) if self.menu else []

    def hands(self) -> live_run.Hands:
        geometry = (lambda: (0, 0, 0, 1920, 1440)) if self.menu_after_exits is not None else None
        return live_run.Hands(click=self.click, key=self.key, scroll=self.scroll, sleep=self.sleep, capture=self.capture,
                              alive=lambda: self.alive, front=self.front, geometry=geometry)


class CheckedFrontTests(unittest.TestCase):
    """98.12: `checked_front` retries a front() that reports False once, then raises; True and None (fakes) pass."""

    def _run(self, answers: list[bool | None]) -> tuple[int, list[str], bool]:
        replies, notes = iter(answers), []
        calls = []

        def front():
            calls.append(1)
            return next(replies)

        try:
            live_run.checked_front(front, notes.append)()
        except live_run.GameNotInFront:
            return len(calls), notes, True
        return len(calls), notes, False

    def test_in_front_at_once_is_one_call_and_no_note(self) -> None:
        self.assertEqual(self._run([True]), (1, [], False))
        self.assertEqual(self._run([None]), (1, [], False))

    def test_a_failure_then_success_is_two_calls_and_one_note(self) -> None:
        calls, notes, raised = self._run([False, True])
        self.assertEqual((calls, len(notes), raised), (2, 1, False))

    def test_two_failures_raise_after_two_notes(self) -> None:
        calls, notes, raised = self._run([False, False])
        self.assertEqual((calls, len(notes), raised), (2, 2, True))
        self.assertIn("stopping", notes[-1])

    def test_without_a_note_it_still_stops(self) -> None:
        with self.assertRaises(live_run.GameNotInFront):
            live_run.checked_front(lambda: False)()


class DriveTests(unittest.TestCase):
    def _drive(self, rounds: int = 1, stall_at: str | None = None, **fake):
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, rounds, stall_at, **fake)
            result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2)
        return result, game

    def test_full_run_clicks_new_game_then_plays_the_probe_mission(self) -> None:
        result, game = self._drive()
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(result.stages, ["main-menu", "campaign", "combat-1"])
        clicks = [a[1:] for a in game.actions if a[0] == "click"]
        self.assertEqual(clicks[0], live_run.MAIN_MENU_NEW_GAME)
        self.assertIn(live_run.START_GAME, clicks)
        self.assertLess(clicks.index(live_run.START_GAME), clicks.index(live_run.PROBE_MISSION))

    def test_a_passing_run_keeps_its_actions_file_too(self) -> None:
        # 98.13: only a stuck run wrote one, so RC9NC-LIVE3 (stuck) had no passing run to be compared with.
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, 1, None)
            result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2)
            saved = json.loads(Path(f"{log}.actions.json").read_text(encoding="utf-8"))
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(saved, result.actions)
        self.assertEqual(sum(1 for a in saved if a["action"].startswith("click")), sum(1 for a in game.actions if a[0] == "click"))

    def test_a_game_that_will_not_come_to_the_front_gets_nothing_more_and_the_run_stops(self) -> None:
        # 98.12: Hands.front() dropped bring_to_front's answer, so the next click went to whatever window was in front.
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, front_fails=(1, 2))
            result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2)
            saved = json.loads(Path(f"{log}.actions.json").read_text(encoding="utf-8"))
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))  # New Game's click is the first to bring it to the front
        self.assertIn("did not come to the front, also on a second try", result.detail)
        self.assertEqual([p.name for p in game.captures], ["run.new-game-front.png"])
        self.assertIn("run.new-game-front.png", result.detail)
        self.assertEqual([a for a in game.actions if a[0] in ("click", "key", "scroll")], [])
        notes = [a["action"] for a in result.actions]
        self.assertEqual(notes, ["front failed: the game window is not in front; trying again", "front failed again; stopping"])
        self.assertEqual(saved, result.actions)

    def test_one_failed_front_is_tried_again_and_noted(self) -> None:
        result, game = self._drive(front_fails=(1,))
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        notes = [a["action"] for a in result.actions if a["action"].startswith("front")]
        self.assertEqual(notes, ["front failed: the game window is not in front; trying again"])
        self.assertEqual(game.captures, [])

    def test_real_hands_report_whether_the_game_came_to_the_front(self) -> None:
        from unittest import mock

        with resolved_temp_dir() as rig, \
                mock.patch("bridgeforge.boot_test._running_java_under", return_value=[{"pid": 4}]), \
                mock.patch("bridgeforge.game_click.game_window", return_value=(7, 0, 0, 1920, 1440)), \
                mock.patch("bridgeforge.game_click.bring_to_front", side_effect=[False, True]) as bring:
            hands = live_run.real_hands(rig)
            self.assertIs(hands.front(), False)
            self.assertIs(hands.front(), True)
        self.assertEqual([c.args for c in bring.call_args_list], [(7,), (7,)])

    def test_every_round_of_the_combat_plan_is_played(self) -> None:
        result, game = self._drive(rounds=3)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(result.rounds, 3)
        self.assertEqual(game.combat_started, 3)

    def test_silent_new_game_is_stuck_there_and_never_reaches_combat(self) -> None:
        result, game = self._drive(stall_at="new-game")
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))
        self.assertEqual([p.name for p in game.captures], ["run.new-game-stuck.png"])  # 104.59: what stood on the screen
        self.assertIn("run.new-game-stuck.png", result.detail)
        self.assertEqual(game.combat_started, 0)

    def test_a_battle_that_never_ends_leaves_a_screenshot(self) -> None:
        # SR4-LIVE-0985a-20261117: the battle started and nothing more was logged, not even a ship (93.40).
        result, game = self._drive(stall_at="combat")
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-1"))
        self.assertEqual([path.name for path in game.captures], ["run.round1-no-end.png"])
        self.assertIn("run.round1-no-end.png", result.detail)

    def test_a_game_that_exits_mid_battle_is_named_and_not_photographed(self) -> None:
        result, game = self._drive(dies_in_battle=True)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-1"))
        self.assertIn("the game exited during", result.detail)
        self.assertEqual(game.captures, [])

    def test_silent_combat_is_stuck_at_its_round(self) -> None:
        result, _ = self._drive(stall_at="combat")
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-1"))
        self.assertIn("after the probe mission started", result.detail)

    def test_a_restart_that_starts_nothing_is_retried_once_after_a_screenshot(self) -> None:
        # UAF and SR3-LIVE-0985a-20261117: round 2's clicks back into the mission list started no battle (95.12(a)).
        result, game = self._drive(rounds=2, lost_starts=(2,))
        self.assertEqual((result.verdict, result.rounds), ("LIVE_DONE", 2), result)
        self.assertIn("combat-2-retry", result.stages)
        self.assertEqual([path.name for path in game.captures], ["run.round2-no-start.png"])
        clicks = [action[1:] for action in game.actions if action[0] == "click"]
        deploys = [index for index, click in enumerate(clicks) if click == live_run.DEPLOY]
        self.assertEqual(len(deploys), 3)
        # the retry clicks Continue first, in case the last battle's results are still up
        self.assertIn(live_run.COMBAT_CONTINUE, clicks[deploys[1]:deploys[2]])

    def test_a_mission_that_never_starts_is_stuck_at_its_round_naming_the_retry(self) -> None:
        result, game = self._drive(rounds=2, lost_starts=(2, 3))
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-2"))
        self.assertIn("also after one retry", result.detail)
        self.assertIn("run.round2-no-start.png", result.detail)
        self.assertEqual(game.combat_started, 1)

    def test_a_game_that_exits_while_a_round_loads_is_stuck_without_a_retry(self) -> None:
        # Review 2026-11-17: the retry clicked into a closed window (RuntimeError) where the old loop stopped cleanly.
        result, game = self._drive(rounds=2, dies_at_deploy=2)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-2"))
        self.assertIn("the game exited", result.detail)
        self.assertEqual((game.deploys, game.captures), (2, []))

    def test_a_first_round_that_starts_nothing_is_retried_without_a_continue_click(self) -> None:
        result, game = self._drive(lost_starts=(1,))
        self.assertEqual((result.verdict, result.rounds), ("LIVE_DONE", 1), result)
        self.assertIn("combat-1-retry", result.stages)
        self.assertNotIn(("click", *live_run.COMBAT_CONTINUE), game.actions)

    def test_continue_waits_for_the_game_to_define_the_mission_again(self) -> None:
        # The game defines the mission again about 2 s after a battle ends; a Continue click before that can land in the transition.
        result, game = self._drive(rounds=2, late_redefinition=True)
        self.assertEqual((result.verdict, result.rounds), ("LIVE_DONE", 2), result)
        self.assertLess(game.actions.index(("logged", "redefinition")), game.actions.index(("click", *live_run.COMBAT_CONTINUE)))

    def test_combat_left_paused_by_the_first_space_is_unpaused_by_a_retry(self) -> None:
        # EXO-RC4B-LIVE-20261026: combat stopped logging after deployment; the owner had been unpausing by hand.
        retry = live_run.COMBAT_UNPAUSE_RETRY
        live_run.COMBAT_UNPAUSE_RETRY = 0.05
        try:
            with resolved_temp_dir() as base:
                log = base / "run.stdout.log"
                game = FakeGame(log, stall_at="first-space")
                result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.5)
        finally:
            live_run.COMBAT_UNPAUSE_RETRY = retry
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(sum(1 for action in game.actions if action == ("key", live_run.SPACE_KEY)), 2)

    def _drive_deploys(self, **fake) -> tuple[live_run.LiveResult, FakeGame, list[tuple]]:
        with mock.patch.object(live_run, "COMBAT_UNPAUSE_RETRY", 0.05), resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, **fake)
            result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.5)
        clicks = [action[1:] for action in game.actions if action[0] == "click"]
        return result, game, [click for click in clicks if click in (live_run.DEPLOY, live_run.DEPLOY_ALL)]

    def test_a_deployment_window_left_open_is_clicked_again(self) -> None:
        # RC10MS-20261224-G20: round 2 (one ship a side) stopped with the window open; SPACE alone never closed it (93.69).
        result, game, clicks = self._drive_deploys(lost_deploys=1, logs_ships=True)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(clicks, [live_run.DEPLOY_ALL, live_run.DEPLOY, live_run.DEPLOY])
        self.assertEqual([path.name for path in game.captures], ["run.round1-no-ships-1.png"])

    def test_the_second_retry_selects_every_ship_first(self) -> None:
        result, _game, clicks = self._drive_deploys(lost_deploys=2, logs_ships=True)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(clicks[2:], [live_run.DEPLOY, live_run.DEPLOY_ALL, live_run.DEPLOY])

    def test_a_window_left_open_in_round_two_is_clicked_again_though_round_one_named_ships(self) -> None:
        result, game, clicks = self._drive_deploys(rounds=2, lost_deploys=1, lost_in_round=2, logs_ships=True)
        self.assertEqual((result.verdict, result.rounds), ("LIVE_DONE", 2), result)
        self.assertEqual(clicks[2:], [live_run.DEPLOY_ALL, live_run.DEPLOY, live_run.DEPLOY])
        self.assertEqual([path.name for path in game.captures], ["run.round2-no-ships-1.png"])

    def test_a_deployed_battle_still_paused_is_clicked_and_then_started(self) -> None:
        # The probe names no ship while the battle is paused, so this looks like an open window (93.62's lost SPACE).
        result, _game, clicks = self._drive_deploys(lost_spaces=1, logs_ships=True)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(clicks, [live_run.DEPLOY_ALL, live_run.DEPLOY, live_run.DEPLOY])

    def test_a_log_that_cannot_be_read_is_not_clicked_on(self) -> None:
        with resolved_temp_dir() as base:
            game = FakeGame(base / "run.stdout.log")
            self.assertFalse(live_run.deploy_again(game.hands(), "", 1, live_run.DEPLOY_ALL, live_run.DEPLOY, game.captures.append))
        self.assertEqual((game.actions, game.captures), ([], []))

    def test_a_running_battle_gets_no_deploy_click(self) -> None:
        result, game, clicks = self._drive_deploys(round_seconds=0.2, logs_ships=True)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertGreater(sum(action == ("key", live_run.SPACE_KEY) for action in game.actions), 1)  # a retry came due
        self.assertEqual(clicks, [live_run.DEPLOY_ALL, live_run.DEPLOY])
        self.assertEqual(game.captures, [])

    def _drive_slow_round(self, combat_timeout: float | None) -> tuple[live_run.LiveResult, FakeGame]:
        # SA-SR2-20261119 (93.62), scaled: the press after deploying and the first retry are lost, the second retry starts the
        # round and the round runs most of COMBAT_ROUND_SECONDS before its END. As in the game, a round is shorter than the retry
        # period (about 62 s against 90 s), so no retry lands in a running round and pauses it: three presses in all.
        saved = live_run.COMBAT_UNPAUSE_RETRY, live_run.COMBAT_ROUND_SECONDS
        live_run.COMBAT_UNPAUSE_RETRY, live_run.COMBAT_ROUND_SECONDS = 0.6, 0.55
        try:
            with resolved_temp_dir() as base:
                log = base / "run.stdout.log"
                game = FakeGame(log, lost_spaces=2, round_seconds=0.4)
                result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=combat_timeout)
                for timer in game.timers:
                    timer.join()
        finally:
            live_run.COMBAT_UNPAUSE_RETRY, live_run.COMBAT_ROUND_SECONDS = saved
        return result, game

    def test_the_default_combat_wait_holds_the_last_retry_and_a_whole_round(self) -> None:
        result, game = self._drive_slow_round(None)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(sum(1 for action in game.actions if action == ("key", live_run.SPACE_KEY)), 3)

    def test_a_wait_shorter_than_the_retries_and_a_round_gives_up_mid_round(self) -> None:
        # The flat 240 s of before, scaled: the round that the last retry started ends after the wait.
        result, _game = self._drive_slow_round(1.4)
        self.assertEqual(result.verdict, "LIVE_STUCK", result)
        self.assertEqual(result.stage, "combat-round-1")

    def test_the_real_combat_wait_covers_sa_sr2(self) -> None:
        # SA-SR2-20261119: the round began with the 180 s retry and its END came about 62 s later.
        self.assertEqual(live_run.combat_wait(), 255.0)
        self.assertGreater(live_run.combat_wait(), 2 * live_run.COMBAT_UNPAUSE_RETRY + 62)

    def test_a_longer_battle_is_not_paused_by_the_retry(self) -> None:
        # 109.2: SPACE pressed into a running battle pauses it. A planned battle beyond the usual 60 s needs the retry to come that much later.
        with mock.patch.object(live_run, "COMBAT_UNPAUSE_RETRY", 0.3), mock.patch.object(live_run, "COMBAT_ROUND_SECONDS", 0.3), resolved_temp_dir() as base:
            game = FakeGame(base / "run.stdout.log", round_seconds=0.9)
            hands = game.hands()
            hands.battle_extra = 1.5
            result = live_run.drive(base / "run.stdout.log", hands, menu_timeout=0.2, campaign_timeout=0.2)
            for timer in game.timers:
                timer.join()
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(sum(1 for action in game.actions if action == ("key", live_run.SPACE_KEY)), 1)
        self.assertEqual(live_run.combat_wait(180), 2 * 270 + 255)

    def test_a_probe_save_is_waited_for_before_leaving_the_campaign(self) -> None:
        # 93.59: P962BS4 (27.8 s save) and P962YC2 (20.3 s) lost the Escape and the Exit clicks to the probe's save.
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, saves_after_end=True)
            result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2, probe_saves=True)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(result.stages, ["main-menu", "campaign", "probe-saved", "combat-1"])
        self.assertEqual(game.lost_to_save, [])

    def test_without_the_wait_the_escape_lands_during_the_save(self) -> None:
        # What the stalled runs did: the fake keeps playing, the real game ignored these.
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, saves_after_end=True)
            live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2)
        self.assertIn(("key", live_run.ESCAPE_KEY), game.lost_to_save)

    def test_a_save_that_never_reports_is_stuck_at_probe_save(self) -> None:
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, saves_after_end="never")
            original = live_run.PROBE_SAVE_TIMEOUT
            live_run.PROBE_SAVE_TIMEOUT = 0.2
            try:
                result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2, probe_saves=True)
            finally:
                live_run.PROBE_SAVE_TIMEOUT = original
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "probe-save"))
        self.assertNotIn(("key", live_run.ESCAPE_KEY), game.actions)

    def test_probe_saves_after_checks_reads_the_rig_config(self) -> None:
        from bridgeforge.run_manifest import CONFIG_RELATIVE

        with resolved_temp_dir() as rig:
            self.assertFalse(live_run.probe_saves_after_checks(rig))  # no config
            config = rig / CONFIG_RELATIVE
            config.parent.mkdir(parents=True)
            for text, expected in (('{"save_after_checks": true}', True), ('{"save_after_checks": false}', False),
                                   ('{"save_after_checks": "true"}', False), ("not json", False), ("[]", False)):
                config.write_text(text, encoding="utf-8")
                self.assertIs(live_run.probe_saves_after_checks(rig), expected, text)

    def _drive_screen(self, menu_after_exits: int, extra_bands: int = 0, mission_list=lambda _hands: True):
        from unittest import mock

        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            game = FakeGame(log, menu_after_exits=menu_after_exits, extra_bands=extra_bands)
            with mock.patch.object(main_menu, "_menu_buttons", game.menu_buttons), mock.patch.object(live_run, "mission_list_up", mission_list):
                result = live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2,
                                        generic_fallback=False)
            actions_file = Path(f"{log}.actions.json")
            saved = json.loads(actions_file.read_text(encoding="utf-8")) if actions_file.is_file() else None
        return result, game, saved

    def test_a_lost_exit_is_seen_on_screen_and_sent_again(self) -> None:
        # 96.9: after 93.59's stalls the harness clicked Missions blind on the campaign map.
        result, game, _ = self._drive_screen(menu_after_exits=2)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual(game.exit_oks, 2)
        self.assertEqual([p.name for p in game.captures], ["run.stdout.log.leave-campaign.png"])

    def test_a_menu_that_never_shows_is_stuck_at_leave_campaign_with_its_actions(self) -> None:
        result, game, saved = self._drive_screen(menu_after_exits=99)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "leave-campaign"))
        self.assertEqual(game.exit_oks, 2)  # one retry, then nothing more is clicked
        self.assertNotIn(("click", *live_run.PLAY_MISSION), game.actions)
        self.assertEqual(saved, result.actions)
        escapes = [a for a in result.actions if a["action"] == "key 0x1B"]
        self.assertEqual(len(escapes), 2)
        self.assertTrue(all(isinstance(a["log_bytes"], int) and a["log_bytes"] > 0 for a in escapes))

    def test_a_menu_that_reads_with_extra_bands_is_not_clicked_and_the_run_stops(self) -> None:
        # 98.11, RC9NC-LIVE3-0985a-20261126: two extra bands shifted "Missions" onto "Load Game"; the row, Play and Deploy clicks
        # then loaded a save. Now nothing is clicked on a menu that is not eight or nine buttons, and the run stops with a
        # screenshot and its actions.
        result, game, saved = self._drive_screen(menu_after_exits=1, extra_bands=2)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "leave-campaign"))
        self.assertIn("11 buttons", result.detail)
        self.assertIn("leave-campaign-menu.png", result.detail)
        self.assertEqual([p.name for p in game.captures], ["run.leave-campaign-menu.png"])
        menu = game.menu_buttons(None)
        self.assertTrue(menu)  # the menu is still up: nothing was clicked on it
        clicks = [a[1:] for a in game.actions if a[0] == "click"]
        self.assertFalse(set(clicks) & set(menu))
        self.assertNotIn(live_run.PLAY_MISSION, clicks)
        self.assertNotIn(live_run.DEPLOY, clicks)
        self.assertEqual(saved, result.actions)
        self.assertEqual(game.exit_oks, 1)  # a menu that is up but misread is not taken for a missing one: no second Exit

    def test_another_screen_after_the_click_on_missions_gets_no_clicks(self) -> None:
        # 98.11, RC9NC-LIVE3-0985a-20261126: the Load Game screen was up, and the next clicks loaded a save.
        from unittest import mock

        with mock.patch.object(main_menu, "read_screen", return_value=object()), \
                mock.patch("bridgeforge.screen_read.mission_list_shown", return_value=False):
            result, game, saved = self._drive_screen(menu_after_exits=1, mission_list=main_menu.mission_list_up)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "mission-list"))
        self.assertIn("run.mission-list.png", result.detail)
        clicks = [a[1:] for a in game.actions if a[0] == "click"]
        self.assertNotIn(live_run.PLAY_MISSION, clicks)
        self.assertNotIn(live_run.DEPLOY, clicks)
        self.assertEqual([a for a in game.actions if a[0] == "scroll"], [])
        self.assertEqual(saved, result.actions)

    def test_a_mission_list_that_slides_in_late_is_waited_for(self) -> None:
        from unittest import mock

        with mock.patch.object(main_menu, "read_screen", return_value=object()), \
                mock.patch("bridgeforge.screen_read.mission_list_shown", side_effect=[False, False, True]):
            result, _, _ = self._drive_screen(menu_after_exits=1, mission_list=main_menu.mission_list_up)
        self.assertEqual(result.verdict, "LIVE_DONE", result)

    def test_an_unknown_mission_screen_under_a_theme_does_not_stop_the_run(self) -> None:
        from unittest import mock

        hands = live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None, alive=lambda: True,
                               front=lambda: True, geometry=lambda: (0, 0, 0, 1920, 1440), button_fills=((48, 48, 45),))
        with mock.patch.object(main_menu, "read_screen", return_value=object()), \
                mock.patch("bridgeforge.screen_read.mission_list_shown", return_value=False):
            self.assertIsNone(main_menu.mission_list_up(hands))

    def test_a_window_that_cannot_be_read_after_missions_gets_no_clicks(self) -> None:
        # 98.11: with a window there and no read of it, "the mission list is up" is a guess. Themed or not, whole picture or cut short.
        from unittest import mock

        def hands(**extra):
            return live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None, front=lambda: True, **extra)

        window = {"geometry": lambda: (0, 0, 0, 1920, 1440)}
        with mock.patch.object(main_menu, "read_screen", return_value=None):
            self.assertIs(main_menu.mission_list_up(hands(**window)), False)
            self.assertIs(main_menu.mission_list_up(hands(**window, button_fills=((48, 48, 45),))), False)
            self.assertIsNone(main_menu.mission_list_up(hands()))  # no window to read: the blind clicks stand
        with mock.patch.object(main_menu, "read_screen", return_value=object()), \
                mock.patch("bridgeforge.screen_read.mission_list_shown", side_effect=[IndexError, True]):
            self.assertIs(main_menu.mission_list_up(hands(**window)), True)
        with mock.patch.object(main_menu, "read_screen", side_effect=[None, None, object()]), \
                mock.patch("bridgeforge.screen_read.mission_list_shown", return_value=True):
            self.assertIs(main_menu.mission_list_up(hands(**window)), True)

    def test_a_menu_on_the_first_exit_needs_no_retry(self) -> None:
        result, game, _ = self._drive_screen(menu_after_exits=1)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertEqual((game.exit_oks, game.captures), (1, []))
        self.assertEqual(game.list_shots, ["run.main-menu.png", "run.mission-list.png"])

    def test_every_action_is_recorded_against_the_log(self) -> None:
        result, game = self._drive()
        self.assertEqual(len(result.actions), len(game.actions) - sum(1 for a in game.actions if a[0] == "logged"))
        sizes = [a["log_bytes"] for a in result.actions]
        self.assertEqual(sizes, sorted(sizes))  # the log only grows while the run acts

    def test_a_window_that_vanishes_at_new_game_is_stuck_there_with_the_logs_last_lines(self) -> None:
        # SR7-LIVE-0985a-20261117: New Game's click raised "the game window is gone" and the run gave no verdict (93.50).
        result, game = self._drive(window_gone_on=live_run.MAIN_MENU_NEW_GAME)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))
        self.assertIn("the game window is gone", result.detail)
        self.assertIn("Reading save data from [x]", result.detail)  # the log's last line, quoted
        self.assertEqual(game.combat_started, 0)

    def test_a_window_that_vanishes_while_leaving_the_campaign_names_that_stage(self) -> None:
        result, _ = self._drive(window_gone_on=live_run.GAME_MENU_EXIT_OK)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "leave-campaign"))
        self.assertIn("campaign|END", result.detail)

    def test_a_window_that_vanishes_at_a_battles_deploy_names_its_round(self) -> None:
        result, _ = self._drive(rounds=2, window_gone_on=live_run.DEPLOY)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-1"))
        self.assertIn("the game window is gone", result.detail)
        result, _ = self._drive(rounds=2, window_gone_at_deploy=2)  # review of #213: the round's number, not a fixed one
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "combat-round-2"))

    def test_a_window_that_closes_as_the_last_battle_ends_is_a_finished_run(self) -> None:
        # 88.2 (EXO-RC3-LIVE-20261026): the probe is done once the last battle ends; the run needs no window after that.
        for rounds in (1, 2):
            with self.subTest(rounds=rounds):
                result, game = self._drive(rounds=rounds, closes_after_last=True)
                self.assertFalse(game.alive)
                self.assertEqual((result.verdict, result.rounds), ("LIVE_DONE", rounds))

    def test_the_window_gone_detail_quotes_the_last_three_lines(self) -> None:
        from bridgeforge.live.window_gone import detail

        quoted = detail("one\ntwo\n\nthree\nfour\nfive\n")
        self.assertTrue(quoted.endswith("three | four | five"), quoted)
        self.assertNotIn("two", quoted)
        self.assertIn("(the log is empty)", detail("\n  \n"))

    def test_game_that_never_reaches_the_menu_is_stuck_at_the_menu(self) -> None:
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            log.write_text("nothing useful\n", encoding="utf-8")
            hands = live_run.Hands(click=lambda *a: None, key=lambda v: None, scroll=lambda *a: None, sleep=lambda s: None, alive=lambda: False)
            result = live_run.drive(log, hands, menu_timeout=0.2)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "main-menu"))


class RefusalTests(unittest.TestCase):
    def test_refuses_a_rig_whose_core_is_not_linked(self) -> None:
        with resolved_temp_dir() as base:
            (base / "rig" / "starsector-core").mkdir(parents=True)
            result = live_run.live_run(base / "rig", "T1")
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "refused"))


if __name__ == "__main__":
    unittest.main()


class MissionsBelowProbeTests(unittest.TestCase):
    """GRP1B-20261011: Neutrino's five missions sit below the probe's in the list, so a fixed click started one of them."""

    def _log(self, base: Path, rows: dict[str, int]) -> str:
        lines = ["1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  - Running with the following mods (in order of priority):"]
        order = ["BridgeForge Probe|bridgeforge_probe", "Other Mod|other", "Neutrino Corporation|Neutrino"]
        for entry in order:
            name, mod_id = entry.split("|")
            folder = base / mod_id
            (folder / "data" / "missions").mkdir(parents=True)
            body = "mission,\n" + "".join(f"m{i},\n" for i in range(rows.get(mod_id, 0))) + ",,\n"
            (folder / "data" / "missions" / "mission_list.csv").write_text(body, encoding="utf-8")
            lines.append(f"1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  -     {name} [id: {mod_id}] [version 1] (from {folder})")
        lines.append("1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  - Mod list finished")
        return "\n".join(lines) + "\n"

    def test_counts_only_the_missions_of_mods_listed_after_the_probe(self) -> None:
        with resolved_temp_dir() as base:
            text = self._log(base, {"bridgeforge_probe": 1, "other": 2, "Neutrino": 5})
            self.assertEqual(live_run.missions_below_probe(text), 7)

    def test_probe_alone_has_nothing_below_it(self) -> None:
        with resolved_temp_dir() as base:
            text = self._log(base, {"bridgeforge_probe": 1})
            self.assertEqual(live_run.missions_below_probe(text), 0)

    def test_a_log_without_a_mod_list_is_unknown(self) -> None:
        self.assertIsNone(live_run.missions_below_probe("nothing here\n"))

    def test_click_moves_up_one_row_per_mission_below(self) -> None:
        clicks = []
        hands = live_run.Hands(click=lambda fx, fy: clicks.append((fx, fy)), key=lambda v: None, scroll=lambda *a: None, sleep=lambda s: None)
        live_run.play_probe_combat(hands, rows_below=3)
        self.assertAlmostEqual(clicks[0][1], live_run.PROBE_MISSION[1] - 3 * live_run.MISSION_ROW_STEP)


class MissionListScrollTests(unittest.TestCase):
    """REG-20261012 group 10: 58 missions loaded; 40 wheel ticks stopped short of the probe's row."""

    def _scrolled(self, total: int | None) -> int:
        ticks = []
        hands = live_run.Hands(click=lambda fx, fy: None, key=lambda v: None, scroll=lambda fx, fy, n: ticks.append(n), sleep=lambda s: None)
        live_run.play_probe_combat(hands, 0, total)
        return ticks[0]

    def test_scrolls_at_least_forty_ticks_and_two_per_row_in_a_long_list(self) -> None:
        self.assertEqual(self._scrolled(None), -40)
        self.assertEqual(self._scrolled(17), -40)
        self.assertEqual(self._scrolled(48), -96)


class MissionListLayoutTests(unittest.TestCase):
    """GRP10Y2-20261011: Ironclads replaces the mission list (no vanilla missions) and the probe's mission is the last of its eight."""

    def _log(self, base: Path, mods: list[tuple[str, str, int, bool]]) -> str:
        lines = ["1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  - Running with the following mods (in order of priority):"]
        for name, mod_id, rows, replaces in mods:
            folder = base / mod_id
            (folder / "data" / "missions").mkdir(parents=True)
            (folder / "data" / "missions" / "mission_list.csv").write_text("mission,\n" + "".join(f"m{i},\n" for i in range(rows)), encoding="utf-8")
            info = {"id": mod_id, "replace": ["data/missions/mission_list.csv"] if replaces else []}
            (folder / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
            lines.append(f"1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  -     {name} [id: {mod_id}] [version 1] (from {folder})")
        lines.append("1 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  - Mod list finished")
        return "\n".join(lines) + "\n"

    def test_a_replacing_mod_hides_vanilla_and_holds_the_probe_row_last(self) -> None:
        with resolved_temp_dir() as base:
            text = self._log(base, [("BridgeForge Probe", "bridgeforge_probe", 1, False), ("Ironclads", "ironclads", 8, True), ("SpeedUp", "speedUp", 0, False)])
            self.assertEqual(live_run.mission_list_layout(text, 14), (0, 8))

    def test_a_probe_row_listed_by_both_the_replacer_and_the_probe_mod_counts_once(self) -> None:
        """REG2-20261012: the probe is listed after Ironclads; both csv files carry the probe mission, the game shows it once."""
        with resolved_temp_dir() as base:
            text = self._log(base, [("Ironclads", "ironclads", 7, True), ("SpeedUp", "speedUp", 0, False), ("BridgeForge Probe", "bridgeforge_probe", 0, False)])
            for mod_id in ("ironclads", "bridgeforge_probe"):
                csv_path = base / mod_id / "data" / "missions" / "mission_list.csv"
                csv_path.write_text(csv_path.read_text(encoding="utf-8") + "bfprobe_combat,\n", encoding="utf-8")
            self.assertEqual(live_run.mission_list_layout(text, 14), (0, 8))

    def test_without_a_replacement_vanilla_rows_count_and_mods_after_the_probe_sit_below(self) -> None:
        with resolved_temp_dir() as base:
            text = self._log(base, [("BridgeForge Probe", "bridgeforge_probe", 1, False), ("Neutrino", "Neutrino", 5, False)])
            self.assertEqual(live_run.mission_list_layout(text, 14), (5, 20))

    def test_a_short_list_is_top_anchored_and_a_long_one_bottom_anchored(self) -> None:
        self.assertAlmostEqual(live_run.probe_mission_y(0, 8), live_run.FIRST_MISSION_ROW_Y + 7 * live_run.MISSION_ROW_STEP)
        self.assertAlmostEqual(live_run.probe_mission_y(0, 15), live_run.PROBE_MISSION[1])
        self.assertAlmostEqual(live_run.probe_mission_y(2, 15), live_run.PROBE_MISSION[1] - 2 * live_run.MISSION_ROW_STEP)

    def test_a_group_with_ironclads_gets_its_own_new_game_flow(self) -> None:
        with resolved_temp_dir() as base:
            text = self._log(base, [("BridgeForge Probe", "bridgeforge_probe", 1, False), ("Ironclads", "ironclads", 8, True)])
        self.assertEqual(live_run.new_game_flow_for(text), "ironclads")
        self.assertEqual(live_run.new_game_flow_for("nothing\n"), "default")

    def test_nexerelin_new_game_uses_number_keys_the_fleet_select_and_g(self) -> None:
        """Nexerelin's own New Game dialog (EXPLORE-NEWGAME-20261011): option keys, then the fleet's Select button, then G."""
        with resolved_temp_dir() as base:
            text = self._log(base, [("BridgeForge Probe", "bridgeforge_probe", 1, False), ("Nexerelin", "nexerelin", 4, False)])
        self.assertEqual(live_run.new_game_flow_for(text), "nexerelin")
        actions: list[tuple] = []
        hands = live_run.Hands(click=lambda fx, fy: actions.append(("click", fx, fy)), key=lambda vk: actions.append(("key", vk)),
                               scroll=lambda *a: None, sleep=lambda _s: None)
        live_run.new_game(hands, "nexerelin")
        keys = [a[1] for a in actions if a[0] == "key"]
        self.assertEqual(keys, [live_run.KEY_1] * 8 + [live_run.KEY_G])
        self.assertIn(("click", *live_run.NEX_FLEET_SELECT), actions)
        self.assertLess(actions.index(("click", *live_run.NEX_FLEET_SELECT)), len(actions) - 3)


class FreshRigMenuTests(unittest.TestCase):
    def test_menu_playback_without_save_descriptors_drives_full_sequence(self):
        with resolved_temp_dir() as root:
            log = root / 'fresh.log'; game = FakeGame(log)
            log.write_text('9287 [Thread-8] INFO sound.H - Playing music with id [miscallenous_main_menu.ogg]\n')
            result = live_run.drive(log, game.hands(), menu_timeout=0.01, campaign_timeout=0.01, combat_timeout=0.01)
            self.assertEqual(result.verdict, 'LIVE_DONE', result)
            self.assertEqual(result.stages, ['main-menu', 'campaign', 'combat-1'])

    def test_preload_or_other_music_does_not_trigger_menu_clicks(self):
        with resolved_temp_dir() as root:
            log = root / 'not-ready.log'
            for text in ('Creating streaming player for music with id [miscallenous_main_menu.ogg]',
                         'Playing music with id [battle.ogg]'):
                with self.subTest(text=text):
                    game = FakeGame(log); log.write_text(text)
                    result = live_run.drive(log, game.hands(), menu_timeout=0.01)
                    self.assertEqual(result.verdict, 'LIVE_STUCK')
                    self.assertEqual(result.stage, 'main-menu')
                    self.assertEqual(game.actions, [])


class InterruptedRunTests(unittest.TestCase):
    """100.10: input the harness did not send makes the verdict LIVE_INTERRUPTED (RC10-CTB2-0985a-20261218 was ended by a person
    and needed triage by hand). The harness's own input, stamped by `recording`, never does."""

    FIXTURES = Path(__file__).resolve().parent / "fixtures" / "live_input"

    def _drive_stamped(self, base: Path, **fake) -> live_run.LiveResult:
        from unittest import mock

        clock = iter(range(5_000_000, 50_000_000, 3_000))  # each stamp 3 s after the last
        log = base / "run.stdout.log"
        game = FakeGame(log, 1, None, **fake)
        with mock.patch("bridgeforge.live.input_recorder.tick_now", lambda: next(clock)):
            return live_run.drive(log, game.hands(), menu_timeout=0.2, campaign_timeout=0.2, combat_timeout=0.2)

    @staticmethod
    def _record(log: Path, actions: list[dict], person: list[int] = ()) -> None:
        """The input record the harness's own input (and a person's at the `person` ticks) would leave: one row per input."""
        from bridgeforge.live.input_recorder import HEADER

        inputs = [(front + 300, None) for a in actions for front in a["fronts"]]  # an Alt tap: the cursor stays where it was
        inputs += [(a["tick"] + 400, (100 + i, 200)) for i, a in enumerate(actions)]
        inputs += [(tick, (1919, 0)) for tick in person]
        first = min(tick for tick, _ in inputs) - 1000
        rows, cursor = [f"00:00:00,{first},{first - 900_000},900000,5,5,game"], (5, 5)
        for i, (tick, moved_to) in enumerate(sorted(inputs, key=lambda item: item[0]), 1):
            cursor = moved_to or cursor
            rows.append(f"00:00:{i % 60:02d},{tick + 100},{tick},100,{cursor[0]},{cursor[1]},game")
        Path(f"{log}.input.csv").write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="ascii")

    def test_each_action_carries_its_tick_and_its_fronts(self) -> None:
        with resolved_temp_dir() as base:
            result = self._drive_stamped(base)
        self.assertEqual(result.verdict, "LIVE_DONE", result)
        self.assertTrue(all(isinstance(a["tick"], int) for a in result.actions))
        self.assertGreaterEqual(sum(len(a["fronts"]) for a in result.actions), len(result.actions) // 2)  # a front before most actions
        ticks = [a["tick"] for a in result.actions]
        self.assertEqual(ticks, sorted(ticks))

    def test_a_front_no_action_followed_is_written_too(self) -> None:
        # Review of 100.10: a run that ends after a front() (a misread menu) still sent that Alt tap; it is the last entry.
        from unittest import mock

        with resolved_temp_dir() as base, mock.patch("bridgeforge.live.input_recorder.tick_now", lambda: 7_000):
            log = base / "run.stdout.log"
            actions: list[dict] = []
            hands = live_run.recording(FakeGame(log).hands(), log, actions)
            hands.front()
            live_run._write_actions(log, actions, hands)
            saved = json.loads(Path(f"{log}.actions.json").read_text(encoding="utf-8"))
        self.assertEqual([(a["action"], a["fronts"]) for a in saved], [("front", [7_000])])

    def test_a_passing_run_with_only_the_harness_input_stays_passed(self) -> None:
        with resolved_temp_dir() as base:
            result = self._drive_stamped(base)
            self._record(Path(result.log), result.actions)
            judged = live_run.with_evidence(result, base, None)
        self.assertEqual((judged.verdict, judged.interruption), ("LIVE_DONE", None))

    def test_a_person_at_the_machine_makes_even_a_pass_interrupted(self) -> None:
        with resolved_temp_dir() as base:
            result = self._drive_stamped(base)
            last = result.actions[-1]["tick"]
            self._record(Path(result.log), result.actions, person=[last + 20_000, last + 21_000])
            judged = live_run.with_evidence(result, base, None)
        self.assertEqual(judged.verdict, "LIVE_INTERRUPTED")
        self.assertEqual(judged.stages, ["main-menu", "campaign", "combat-1"])  # what the run did is kept
        self.assertEqual(judged.interruption["foreign"], 2)
        self.assertIn("cursor 1919,0", judged.detail)
        self.assertIn("Before this the run read LIVE_DONE", judged.detail)

    def test_the_ctb2_run_is_interrupted_not_stuck(self) -> None:
        # RC10-CTB2-0985a-20261218: no harness input yet, a person's from the first second, then the game exited before its menu.
        with resolved_temp_dir() as base:
            log = base / "RC10-CTB2.stdout.log"
            game = FakeGame(log)
            log.write_text("", encoding="utf-8")
            game.alive = False
            result = live_run.drive(log, game.hands(), menu_timeout=0.2)
            fixture = self.FIXTURES / "RC10-CTB2-0985a-20261218.input.csv"
            Path(f"{log}.input.csv").write_text(fixture.read_text(encoding="ascii"), encoding="ascii")
            judged = live_run.with_evidence(result, base, None)
            interactive = live_run.with_evidence(live_run.LiveResult("LIVE_DONE", stages=["interactive"], log=str(log)), base, None,
                                                 judge_input=False)
        self.assertEqual((judged.verdict, judged.stage), ("LIVE_INTERRUPTED", "main-menu"))
        self.assertIn("the first at 00:01:50 (cursor 1493,835, other in front)", judged.detail)
        self.assertIn("LIVE_STUCK at main-menu", judged.detail)
        self.assertEqual(interactive.verdict, "LIVE_DONE")  # --interactive: the operator's input is the run

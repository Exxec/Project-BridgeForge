"""The stand-in for the game that the live-run tests play against (tests/test_live_run.py and others): no process, no window."""
from __future__ import annotations

import threading
from pathlib import Path

from bridgeforge.live import live_run
from tests.support import main_menu_rows


class FakeGame:
    """Hands that record every action and append log lines when the run reaches the stage that would produce them. As in the real
    game, a click counts only on the screen that has its button (`screen`): the campaign is left with Escape, Exit and OK, picking the
    probe's mission logs its round's line, Play starts the battle, and 'combat START' comes LOAD_SECONDS later, before any DEPLOY
    (RC10X-20261226-R1G11). A DEPLOY that comes sooner is lost. The stand-in before this one started the battle at any DEPLOY
    click, so a run that never clicked Play, never left the campaign or did not wait still read LIVE_DONE (106.3 area 9).
    After its END the game defines the mission again, which logs the next round's line (`late_redefinition`: only at the next pause,
    as when the game takes its time). `lost_starts` names Play clicks (1-based) that start nothing, like the round-2 restarts of UAF
    and SR3-LIVE-0985a-20261117. `dies_at_deploy` ends the game at the DEPLOY click after that Play, its battle still loading; after it,
    clicks, scrolls and front() raise as real_hands' geometry() does (a key press needs no window)."""

    LOAD_SECONDS = 2.3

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
        # start: the main menu and everything up to the campaign; then campaign, game-menu, leaving, menu, missions, picked, battle, results
        self.screen, self.loading = "start", None
        self.combat_started = self.deploys = self.plays = 0
        self.running, self.pending_redefinition = False, None
        self.captures: list[Path] = []
        self.list_shots: list[str] = []  # the pictures every run keeps of the main menu and the mission list (98.11)
        # saves_after_end: the probe saves after 'campaign END' and logs 'cmdSave returned' at the second pause after it (the New
        # Game flow's own pause after Start Game is shorter than the save); keys and clicks sent before that are lost to the save,
        # as in P962BS4 and P962YC2 (93.59). "never": the save never reports.
        self.saves_after_end, self.saving, self.save_pauses, self.lost_to_save = saves_after_end, False, 0, []
        # menu_after_exits (96.9): the fake has a readable screen, and the main menu shows after that many Exit-OK clicks (the
        # earlier ones are lost, as in a stall); a large number means it never shows.
        self.menu_after_exits, self.exit_oks = menu_after_exits, 0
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
        if (fx, fy) == live_run.START_GAME and self.stall_at != "new-game":
            self._append("BF-PROBE|0.2.23|probe|INFO|campaign|END")
            self.saving, self.save_pauses = bool(self.saves_after_end), 2
            self.screen = "campaign"
        elif self.screen != "start":
            self._navigate(fx, fy)
        if (fx, fy) == live_run.DEPLOY:
            self.deploys += self.screen in ("picked", "battle") and self.deploys < self.plays  # the first one after each Play
            if self.loading is not None and self.plays == self.dies_at_deploy:
                self.alive = False  # the java process exited while the battle loaded
            elif self.running:
                self._deploy()  # the battle is loaded: this click is on its deployment window, or on a map without one

    def _navigate(self, fx: float, fy: float) -> None:
        """The clicks that lead from one screen to the next, each only where its button is."""
        at, screen = (fx, fy), self.screen
        if screen == "game-menu" and at == live_run.GAME_MENU_EXIT:
            self.screen = "leaving"
        elif screen == "leaving" and at == live_run.GAME_MENU_EXIT_OK:
            self.exit_oks += 1
            self.screen = "menu" if self.exit_oks >= (self.menu_after_exits or 1) else "campaign"
        elif screen == "menu" and (at == live_run.MAIN_MENU_MISSIONS or self.menu_after_exits is not None):  # a read menu: its own row
            self.screen = "missions"
        elif screen in ("missions", "picked") and fx == live_run.PROBE_MISSION[0]:
            self.screen = "picked"
            self._append(self._round_line(1))
        elif screen == "picked" and at == live_run.PLAY_MISSION:
            self.plays += 1
            if self.plays not in self.lost_starts:  # else the click landed nowhere: no battle
                self.screen, self.loading = "battle", self.LOAD_SECONDS
        elif screen == "results" and at == live_run.COMBAT_CONTINUE and not self.pending_redefinition:
            self.screen = "missions"

    def _battle_loaded(self) -> None:
        self.loading = None
        self.combat_started += 1
        self.running = self.window_open = True
        self._append("BF-PROBE|0.3.3|probe|INFO|combat|START")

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
        if vk == live_run.ESCAPE_KEY and self.screen == "campaign":
            self.screen = "game-menu"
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
        self.screen = "results"
        if self.late_redefinition:
            self.pending_redefinition = self._round_line(1)
        else:
            self._append(self._round_line(1))
        if self.closes_after_last and self.combat_started == self.rounds:
            self.alive = False

    def sleep(self, seconds: float) -> None:
        if self.loading is not None and self.plays != self.dies_at_deploy:
            self.loading -= seconds
            if self.loading <= 0:
                self._battle_loaded()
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
        return main_menu_rows(count) if self.screen == "menu" else []

    def hands(self) -> live_run.Hands:
        geometry = (lambda: (0, 0, 0, 1920, 1440)) if self.menu_after_exits is not None else None
        return live_run.Hands(click=self.click, key=self.key, scroll=self.scroll, sleep=self.sleep, capture=self.capture,
                              alive=lambda: self.alive, front=self.front, geometry=geometry)

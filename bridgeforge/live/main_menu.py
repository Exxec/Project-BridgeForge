"""Reading and clicking Starsector's main menu for the live harness (split out of live_run.py for 98.11).

The menu's buttons are read from a screenshot (`screen_read.main_menu_buttons`) and named by position
(`screen_read.main_menu_target`). A steady reading that looks like a menu (eight bands or more) but cannot name the wanted
button raises MenuMisread rather than clicking a guess: in RC9NC-LIVE3-0985a-20261126 two extra bands shifted "Missions" onto
"Load Game", and the harness's next clicks loaded a save. A reading that does not look like a menu (fewer than eight bands, a
menu still sliding in, another screen) keeps the older behaviour: read again, then click the measured fraction. A window that
could mostly not be read raises MenuMisread too; only without a window to read (no `geometry`) is the click made blind.

Eight buttons and a stray band count as nine, and nine that lost a band count as eight; the row spacing tells them apart
(`screen_read.main_menu_spaced`), and such a reading is refused too.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from bridgeforge.live.window_gone import GameWindowGone

if TYPE_CHECKING:  # live_run imports this module, so Hands is only named for the type checker
    from bridgeforge.live.live_run import Hands
    from bridgeforge.screen_read import Bitmap

MENU_CHECK_READS = 6  # screen reads, a second apart, for the main menu to appear after leaving the campaign
CAPTURE_TRIES = 3
STEADY_READS = 10  # readings, a second apart, for the menu to stop moving before a click


class MenuMisread(RuntimeError):
    """The main menu's reading cannot name the button, or the window could not be read: nothing was clicked (98.11).
    live_run.drive and save_reload_run.drive_reload end the run LIVE_STUCK at the stage in progress, with a screenshot when one can be
    taken; duel_run.run_duel reports it as the run's problem."""


def read_screen(hands: Hands) -> Bitmap | None:
    """The game's picture, or None when it cannot be read: a capture that fails (a blank frame while loading, a window that does not
    answer) is tried CAPTURE_TRIES times, a second apart (review of 98.23 k). A window that is gone raises GameWindowGone: a crash is not
    an unreadable screen, and its log's last lines belong in the verdict (93.50; review of 98.11)."""
    if not hands.geometry:
        return None
    try:
        import tempfile

        from bridgeforge import game_click
        from bridgeforge.screen_read import Bitmap

        with tempfile.TemporaryDirectory() as directory:
            shot = Path(directory) / "screen.bmp"
            for attempt in range(CAPTURE_TRIES):
                if attempt:
                    hands.sleep(1.0)
                if game_click.capture_client(hands.geometry(), shot):
                    return Bitmap.load(shot)
    except GameWindowGone:
        raise
    except Exception:
        return None
    return None


def _menu_buttons(hands: Hands) -> list[tuple[float, float]] | None:
    """The main menu buttons on screen now, or None when the screen cannot be read."""
    from bridgeforge.screen_read import main_menu_buttons

    bitmap = read_screen(hands)
    try:
        return None if bitmap is None else main_menu_buttons(bitmap, hands.button_fills)
    except (IndexError, ValueError):  # a picture cut short: unreadable, as a failed capture is
        return None


# The key on its own line, first in the object, or after another key; quoted or not (Starsector's parser takes both); float values.
_BUTTON_BG_DARK = re.compile(r'(?:^|[{,])\s*"?buttonBgDark"?\s*:\s*\[\s*([\d.\s,]+?)\s*\]', re.MULTILINE)
# A fill this dark is the menu's own black backing: a near-black or transparent theme would make every dark pixel a button.
MIN_FILL_SUM = 30


def themed_button_fills(rig: Path) -> tuple[tuple[int, int, int], ...]:
    """The main menu's button fills the rig's enabled mods set (104.12): each enabled mod's `buttonBgDark` in its
    data/config/settings.json, blended as screen_read.blended_fill shows it. Every enabled override counts, not only the one the
    game's load order keeps: RemnantPad and S-TechPad carry the same value, so RC10LV-G14-0985a-20261221 could not show which wins.
    Empty without a mod list; a `#` line (Starsector's comment) is skipped. Never raises: real_hands calls it once the game is
    running, and a theme that cannot be read must not cost the run (review of 104.12); the teal test still stands."""
    try:
        return _themed_button_fills(Path(rig))
    except Exception:
        return ()


def _themed_button_fills(rig: Path) -> tuple[tuple[int, int, int], ...]:
    from bridgeforge.mod_files import read_mod_info  # lenient: RemnantPad's and S-TechPad's mod_info end objects with a comma
    from bridgeforge.screen_read import blended_fill

    mods = rig / "mods"
    try:
        listed = json.loads((mods / "enabled_mods.json").read_text(encoding="utf-8-sig")).get("enabledMods") or []
    except (OSError, ValueError, AttributeError):
        return ()
    enabled = {entry for entry in listed if isinstance(entry, str)}
    fills: list[tuple[int, int, int]] = []
    for folder in sorted(p for p in mods.iterdir() if p.is_dir()) if enabled else []:
        info = read_mod_info(folder) or {}
        if not isinstance(info.get("id"), str) or info["id"] not in enabled:
            continue
        try:
            text = (folder / "data" / "config" / "settings.json").read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue  # no settings: no theme
        text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for match in _BUTTON_BG_DARK.finditer(text):
            try:
                values = [round(float(v)) for v in match.group(1).replace(",", " ").split()]
            except ValueError:
                continue
            fill = blended_fill(values) if len(values) in (3, 4) else None
            if fill is not None and sum(fill) >= MIN_FILL_SUM and fill not in fills:
                fills.append(fill)
    return tuple(fills)


def menu_point(hands: Hands, name: str, fallback: tuple[float, float]) -> tuple[float, float]:
    """Where the main menu's `name` button is, read from the screen once the menu has stopped moving (it slides in after a return
    from the campaign, and a reading taken mid-slide sent a click to the wrong row, GRP-CMU3-20261011); the measured fraction when
    there is no window to read, or the screen never reads as a menu. A window none of STEADY_READS readings could read, and a menu-like reading that cannot name the button, steady or the last one, raise
    MenuMisread (see the module docstring)."""
    from bridgeforge.screen_read import main_menu_present, main_menu_spaced, main_menu_target

    if not hands.geometry:
        return fallback
    previous, failed = None, 0
    for _ in range(STEADY_READS):
        buttons = _menu_buttons(hands)
        if buttons is None:  # one failed picture is not an answer: read again
            failed += 1
            hands.sleep(1.0)
            continue
        if buttons and buttons == previous:
            target = main_menu_target(buttons, name)
            if target is not None:
                return target
            if main_menu_present(buttons):
                if len(buttons) in (8, 9) and not main_menu_spaced(buttons):
                    raise MenuMisread(f"the main menu read as {len(buttons)} buttons that are not spaced as the menu's are, so '{name}' was "
                                      "not clicked")
                if len(buttons) in (8, 9):  # a well-read menu without this button: Continue needs a save (RC8-29)
                    raise MenuMisread(f"the main menu has {len(buttons)} buttons and no '{name}', so nothing was clicked")
                raise MenuMisread(f"the main menu read as {len(buttons)} buttons, not 8 or 9, so '{name}' was not clicked")
        previous = buttons
        hands.sleep(1.0)
    if failed > STEADY_READS // 2:  # 98.11: a click nobody can check lands wherever the game happens to be
        raise MenuMisread(f"the game's window could not be read in {failed} of {STEADY_READS} tries, so '{name}' was not clicked")
    target = main_menu_target(previous, name) if previous else None
    if target is None and previous and main_menu_present(previous):  # up, never steady, and not readable: no blind click either
        raise MenuMisread(f"the main menu never held still and last read as {len(previous)} buttons, so '{name}' was not clicked")
    return target or fallback


def click_menu(hands: Hands, name: str, fallback: tuple[float, float], attempts: int = 3) -> bool:
    """Click a main menu button and check the menu went away; try again if it is still there (any menu-like reading, misread or
    not: review of 98.11). True once it has gone, or when the screen cannot be read, so the old blind click stands."""
    from bridgeforge.screen_read import main_menu_present

    for _ in range(attempts):
        hands.front()
        hands.click(*menu_point(hands, name, fallback))
        hands.sleep(2.5)
        after = _menu_buttons(hands)
        if after is None or not main_menu_present(after):
            return True
    return False


def mission_list_up(hands: Hands) -> bool | None:
    """Whether the mission screen came up after the click on Missions, waiting up to MENU_CHECK_READS reads (98.11); False too when a
    window is there and no read of it worked. None, meaning the clicks go on as before, when there is no window to read, and when a UI theme is enabled and its mission screen is not
    recognised: only the game's own colours have been seen on that screen."""
    from bridgeforge.screen_read import mission_list_shown

    if not hands.geometry:
        return None
    read = False
    for _ in range(MENU_CHECK_READS):
        bitmap = read_screen(hands)
        try:
            shown = bitmap is not None and mission_list_shown(bitmap, hands.button_fills)
        except IndexError:  # a picture cut short: unreadable, as a failed capture is
            bitmap, shown = None, False
        if shown:
            return True
        read = read or bitmap is not None
        hands.sleep(1.0)
    return None if read and hands.button_fills else False


def _main_menu_shown(hands: Hands) -> bool | None:
    """Whether the main menu is on screen (eight bands or more: a menu misread as too many is still up, and its click is refused
    later by menu_point, 98.11), waiting up to MENU_CHECK_READS reads; None when the screen cannot be read twice running."""
    from bridgeforge.screen_read import main_menu_present

    unread = False
    for _ in range(MENU_CHECK_READS):
        buttons = _menu_buttons(hands)
        if buttons is None and unread:
            return None
        unread = buttons is None
        if buttons is not None and main_menu_present(buttons):
            return True
        hands.sleep(1.0)
    return False

"""A game window that vanishes mid-run (ROADMAP-3 93.50) or will not come to the front (98.12): the errors, and the verdict text.

SR7-LIVE-0985a-20261117 raised "the game window is gone" from New Game's click and gave no verdict. live_run.drive turns
this error into LIVE_STUCK at the stage in progress, with `detail(log_text)`, and so does save_reload_run.drive_reload
(88.19/88.22).

`game_click.bring_to_front` returns whether the game is in front, and `Hands.front()` dropped it, so a click or key after a
failed foreground landed in whatever window was in front (98.12). `checked_front` retries once and then raises GameNotInFront:
`live_run.drive` and `save_reload_run.drive_reload` end LIVE_STUCK with a screenshot, and `duel_run.run_duel` reports it as
the run's problem. The retry's `bring_to_front` taps Alt once more; nothing else is sent.

A Fatal dialog leaves the process alive, so a run used to wait out its stage: 480 s each for RC10M-20261226-G3 and G7 (104.42).
The window watcher writes the dialog's text to `<TESTID>.windows.txt` within seconds; `stop_on_fatal` ends the run on it.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

SHOT_SECONDS = 3.0  # the watcher writes the dialog's text first and its screenshot after; ending the run stops the game
TAIL_LINES = 3  # log lines quoted when the window vanishes
# window_watch's line for the game's own error dialog. Only its "Fatal:" text counts: any other dialog may be one the run gets past.
FATAL_DIALOG = re.compile(r" dialog: '.*?' text: '(Fatal: .*)'\s*$", re.MULTILINE)


class GameWindowGone(RuntimeError):
    """The game's window vanished mid-run (it closed or crashed). A RuntimeError still, so a handler that caught the old error
    behaves as before."""


class GameFatal(GameWindowGone):
    """The game shows its Fatal dialog (104.42). A GameWindowGone, so every caller that ends a run on a vanished window ends it on
    this too."""


class GameNotInFront(RuntimeError):
    """The game window did not come to the front, also on a second try: the next click or key would land in another window."""


def checked_front(front: Callable[[], bool | None], note: Callable[[str], None] | None = None) -> Callable[[], None]:
    """`front`, retried once when it reports False and then raising GameNotInFront. None (test fakes, which have no other window)
    counts as in front. `note` records each failure, as `live_run.recording` does in the actions log."""
    def call() -> None:
        if front() is not False:
            return
        if note is not None:
            note("front failed: the game window is not in front; trying again")
        if front() is False:
            if note is not None:
                note("front failed again; stopping")
            raise GameNotInFront("the game window did not come to the front, also on a second try, so nothing more was sent to it")
    return call


def fatal_dialog(log: Path) -> str | None:
    """The text of the Fatal dialog the window watcher recorded for the run whose stdout is `log`, or None. The watcher moves an
    earlier attempt's file aside when it starts, so this is always the run's own."""
    windows = log.with_name(log.name.removesuffix(".stdout.log") + ".windows.txt")
    try:
        found = FATAL_DIALOG.search(windows.read_text(encoding="utf-8", errors="replace"))
    except OSError:  # no watcher (not Windows, a test) or no window yet
        return None
    return found.group(1) if found else None


def stop_on_fatal(log: Path, sleep: Callable[[float], object]) -> bool:
    """Raise GameFatal when the game shows its Fatal dialog, once the watcher had time for its screenshot; else False."""
    text = fatal_dialog(log)
    if text is not None:
        sleep(SHOT_SECONDS)
        raise GameFatal(f"the game stopped with a Fatal dialog: {text[:600]}")
    return False


def detail(log_text: str, error: GameWindowGone | None = None) -> str:
    """The LIVE_STUCK detail for a vanished window: what happened and the log's last non-empty lines. A Fatal dialog says it itself."""
    if isinstance(error, GameFatal):
        return str(error)
    last = [line.strip()[:200] for line in log_text.splitlines() if line.strip()][-TAIL_LINES:]
    return "the game window is gone (the game closed or crashed); the log's last lines: " + (" | ".join(last) or "(the log is empty)")

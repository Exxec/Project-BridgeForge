"""Close the game gracefully when the probe says its run is done (ROADMAP item 75 R1, exit evidence).

The probe writes `<rig>/saves/common/bf_probe_done.data` (JSON with the manifest id) when the campaign checks and the last combat round
have ended. The harness waits for that file, checks its manifest id is this run's, asks the game window to close, and waits for
the process to leave by itself: NATURAL with its return code, or KILLED with the reason when the marker never came or named another run
(no-marker), the window was not found (no-window), the game was still up at the bound (still-up) or a java stayed behind (java-left);
the caller then kills the tree, as before. A code is never inferred.

None of the 368 automated runs of the 0.98.5a rigs left by itself up to 2026-12-29: 347 of _rig-0985a's 350 were still up after the
60 s. LWJGL, which owns the window, does not know WM_CLOSE; it takes SC_CLOSE, which the title bar's button sends
(docs/RC8_BEHAVIOUR.md RC8-112). SC_CLOSE was never tried on the game, and a game that really shuts down may log errors or crash on the way out,
which triage would hold against a finished run. So it is asked for only with BRIDGEFORGE_GRACEFUL_CLOSE=title-bar until one live run
has shown a clean exit (docs/LOCAL_HANDOFF.md); then `close_message`'s default changes.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

DONE_FILE = "bf_probe_done.data"  # SettingsAPI appends ".data" to the name the probe writes ("bf_probe_done")
WM_CLOSE, WM_SYSCOMMAND, SC_CLOSE = 0x0010, 0x0112, 0xF060
CLOSE_VARIABLE, TITLE_BAR = "BRIDGEFORGE_GRACEFUL_CLOSE", "title-bar"
DONE_WAIT_SECONDS = 20.0
CLOSE_WAIT_SECONDS = 60.0
DONE_POLL_SECONDS = 1.0


def done_path(rig: Path) -> Path:
    return Path(rig) / "saves" / "common" / DONE_FILE


def clear_done(rig: Path) -> None:
    """Remove a marker an earlier run left, so only this run's can be seen."""
    try:
        done_path(rig).unlink()
    except OSError:
        pass


def read_done(rig: Path) -> dict | None:
    try:
        data = json.loads(done_path(rig).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def wait_for_done(rig: Path, manifest_id: str, timeout: float = DONE_WAIT_SECONDS, *, sleep: Callable[[float], None] = time.sleep,
                  clock: Callable[[], float] = time.monotonic) -> bool:
    """True once the marker exists and carries this run's manifest id; a marker naming another id is never accepted."""
    deadline = clock() + timeout
    while True:
        marker = read_done(rig)
        if marker is not None and marker.get("manifest_id") == manifest_id:
            return True
        if clock() >= deadline:
            return False
        sleep(DONE_POLL_SECONDS)


def close_message() -> tuple[str, int, int]:
    """(name for the exit record, message, wParam) of the close request."""
    if os.environ.get(CLOSE_VARIABLE, "").strip() == TITLE_BAR:  # `set X=y & ...` in a .cmd keeps the space
        return TITLE_BAR, WM_SYSCOMMAND, SC_CLOSE
    return "wm-close", WM_CLOSE, 0


def post_close(pids: set[int]) -> bool:
    """Post the close request (`close_message`) to the game's window. False when no window was found."""
    if sys.platform != "win32":
        return False
    from . import game_click

    found = game_click.game_window(pids)
    if found is None:
        return False
    _name, message, wparam = close_message()
    game_click._user32().PostMessageW(found[0], message, wparam, 0)
    return True


def graceful_close(rig: Path, manifest_id: str, process, *, settle: Callable[..., tuple[str, int | None]], pids: Callable[[], set[int]],
                   java_left: Callable[[], bool], close: Callable[[set[int]], bool] | None = None, done_wait: float | None = None,
                   close_wait: float | None = None, sleep: Callable[[float], None] = time.sleep,
                   clock: Callable[[], float] = time.monotonic) -> tuple[str, int | None, str | None]:
    """(observed, code, why KILLED) after asking the finished game to close: KILLED with no code unless it left by itself within `close_wait`."""
    from .exit_observation import KILLED, NO_MARKER, NO_WINDOW, killed_after_wait

    if not wait_for_done(rig, manifest_id, DONE_WAIT_SECONDS if done_wait is None else done_wait, sleep=sleep, clock=clock):
        return KILLED, None, NO_MARKER
    if not (close or post_close)(pids()):
        return KILLED, None, NO_WINDOW
    observed, code = settle(process, CLOSE_WAIT_SECONDS if close_wait is None else close_wait, sleep=sleep, clock=clock, java_left=java_left)
    return observed, code, killed_after_wait(process) if observed == KILLED else None

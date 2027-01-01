"""May a live run start now? (ROADMAP-3 129.3)

A run takes the mouse and the screen, so it waits until nobody has used the computer for ten minutes. The owner named hours in which
that wait is not needed (2026-12-29: "Easiest time would be 12 AM to 6 AM CST."): inside them a minute without input is enough, which
still keeps a run from starting under somebody's hands. The hours are this machine's local time and belong to this machine, like the
pause flag. Until 2026-12-29 the wait was a shell script in one session's personal folder, without a test.

Two files beside the pause flag steer it, so every checkout on this machine sees them: `live-hold` (`live hold`: a session is recording
or archiving, so wait, without using up time) and `live-skip-idle` (`live go-now`: the owner said go, so 15 seconds are enough until
somebody touches the computer, then the file is removed).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from datetime import time as clock_time
from pathlib import Path

from bridgeforge.live.pause import machine_dir, refusal
from bridgeforge.safeio import atomic_write_json

HOURS_FILE_NAME = "live-free-hours.json"
QUIET_SECONDS = 600
FREE_HOURS_QUIET_SECONDS = 60
SKIP_QUIET_SECONDS = 15
HOLD_POLL_SECONDS = 10
SHORT_POLL_SECONDS = 20
HOLD_NAME, SKIP_NAME = "live-hold", "live-skip-idle"
LEASE_FILE = ".portfolio-lock"  # what `portfolio.output_lease` locks
JOB_FOLDER = "maintenance-job"
GAME_PROGRAMS = ("java.exe", "javaw.exe", "starsector.exe")
READY, NOT_IDLE, PAUSED = 0, 3, 4
TICK_WRAP = 2 ** 32
_HOURS = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)-([01]?\d|2[0-3]):([0-5]\d)")

Window = tuple[clock_time, clock_time]


def parse_hours(text: str) -> Window:
    """"00:00-06:00" as (start, end); it may cross midnight. Raises ValueError for anything else."""
    match = _HOURS.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"free hours are written HH:MM-HH:MM, not {text!r}")
    start, end = clock_time(int(match[1]), int(match[2])), clock_time(int(match[3]), int(match[4]))
    if start == end:
        raise ValueError("free hours need a start and an end that differ")
    return start, end


def write_hours(text: str | None, *, state: Path | None = None) -> None:
    """Keep the free hours for this machine; None takes them away."""
    path = (Path(state) if state else machine_dir()) / HOURS_FILE_NAME
    if text is None:
        path.unlink(missing_ok=True)
        return
    parse_hours(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, {"hours": text.strip()}, indent=2)


def read_hours(*, state: Path | None = None) -> tuple[Window | None, str | None]:
    """(the free hours or None, what is wrong with the file or None). A file that cannot be read gives no free hours."""
    path = (Path(state) if state else machine_dir()) / HOURS_FILE_NAME
    if not path.exists():
        return None, None
    try:
        return parse_hours(str(json.loads(path.read_text(encoding="utf-8"))["hours"])), None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, f"{path.name} cannot be used ({exc}): the usual wait applies"


def inside(window: Window, now: clock_time) -> bool:
    """The start belongs to the window, the end does not."""
    start, end = window
    return start <= now < end if start < end else now >= start or now < end


def needed_seconds(now: datetime, window: Window | None, skip: bool) -> int:
    if skip:
        return SKIP_QUIET_SECONDS
    return FREE_HOURS_QUIET_SECONDS if window and inside(window, now.time()) else QUIET_SECONDS


def _at_the_screen() -> bool:
    """This program runs in the session of the person at the screen. Windows counts input per session, so over SSH nobody ever seems
    to touch the computer."""
    import ctypes

    kernel32, own = ctypes.WinDLL("kernel32"), ctypes.c_uint32()
    kernel32.WTSGetActiveConsoleSessionId.restype = ctypes.c_uint32
    kernel32.ProcessIdToSessionId.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    return bool(kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(own))) and own.value == kernel32.WTSGetActiveConsoleSessionId()


def quiet_seconds() -> float | None:
    """Seconds since the last key or mouse input; None when Windows does not say, which never lets a run start."""
    if sys.platform != "win32" or not _at_the_screen():
        return None
    from bridgeforge.live.input_recorder import _User32

    api = _User32()
    last = api.last_input()
    return None if last is None else ((api.tick() - last) % TICK_WRAP) / 1000


def game_running() -> bool:
    """A game or any other Java program runs; also True when the list of programs cannot be read."""
    return java_seen() is not False


def java_seen() -> bool | None:
    """Whether a game or any other Java program runs, or None when the list of programs cannot be read."""
    try:
        listed = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", timeout=60, check=False)
    except FileNotFoundError:  # no Windows
        import psutil

        return not {f"{(process.info['name'] or '').lower()}.exe" for process in psutil.process_iter(["name"])}.isdisjoint(GAME_PROGRAMS)
    except (OSError, subprocess.TimeoutExpired):
        return None  # not known: `game_running` takes it for a game, `machine-ready` says so
    names = {line.split('","')[0].strip('"').lower() for line in listed.stdout.splitlines()}
    return None if listed.returncode != 0 or not names else not names.isdisjoint(GAME_PROGRAMS)


def _in_use(folder: Path) -> bool:
    """Whether a program holds the folder's lock. It only looks: without a lock file nobody holds one, and none is made."""
    from bridgeforge.portfolio import output_lease

    if not (folder / LEASE_FILE).is_file():
        return False
    try:
        with output_lease(folder):
            return False
    except ValueError:
        return True


def queue_at_work(state: Path | None = None) -> bool:
    """A `live run-queue` has this machine, also between its runs when no game is open."""
    from bridgeforge.live.run_queue import LOCK_FOLDER

    return _in_use((state if state is not None else machine_dir()) / LOCK_FOLDER)


def job_at_work() -> bool:
    """A job of `bridgeforge maintenance` has the machine for itself: it reads or copies whole mods and touches no key."""
    return _in_use(machine_dir() / JOB_FOLDER)


def set_marker(name: str, on: bool, *, folder: Path | None = None) -> None:
    """Put or take away `live-hold` or `live-skip-idle`."""
    path = (folder if folder is not None else machine_dir()) / name
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    else:
        path.unlink(missing_ok=True)


def _wait_for_hold(hold: Path, paused: Callable[[], str | None], sleep: Callable[[float], None], say: Callable[[str], None]) -> None:
    if hold.exists():
        say(f"held: {hold} is there; `bridgeforge live hold off` takes it away")
    while hold.exists() and paused() is None:
        sleep(HOLD_POLL_SECONDS)


def wait(checks: int, every: float, *, folder: Path | None = None, now: Callable[[], datetime] = datetime.now,
         quiet: Callable[[], float | None] = quiet_seconds, running: Callable[[], bool] = game_running, queued: Callable[[], bool] = queue_at_work,
         paused: Callable[[], str | None] = refusal, at_a_job: Callable[[], bool] = job_at_work, sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print) -> int:
    """READY, NOT_IDLE or PAUSED. It waits as long as `checks` looks `every` seconds apart take, and looks more often when less quiet
    is needed. Everything is read again at each look, so a pause, a hold or new hours count at once."""
    folder = folder if folder is not None else machine_dir()
    skip_file, left = folder / SKIP_NAME, (checks - 1) * every
    while True:
        _wait_for_hold(folder / HOLD_NAME, paused, sleep, say)
        window, problem = read_hours(state=folder)
        if problem:
            say(f"WARN {problem}")
        busy, idle, stopped = queued() or at_a_job() or running(), quiet(), paused()  # the list of programs can take a while: who is here is asked after it
        if stopped:
            say(stopped)
            return PAUSED
        if skip_file.exists() and not busy and idle is not None and idle < SKIP_QUIET_SECONDS:
            skip_file.unlink(missing_ok=True)  # with no game running, that input is a person
            say("the computer is in use again: the usual wait is back")
        needed = needed_seconds(now(), window, skip_file.exists())
        say(f"{now():%H:%M:%S} quiet for {'?' if idle is None else round(idle)} of {needed} s{', a game, Java, a run queue or a maintenance job is at work' if busy else ''}")
        if idle is not None and idle >= needed and not busy:
            return READY
        if left <= 0:
            say("the computer was not free: nothing was started")
            return NOT_IDLE
        pause = min(every, left, SHORT_POLL_SECONDS if needed == SKIP_QUIET_SECONDS else needed)
        sleep(pause)
        left -= pause

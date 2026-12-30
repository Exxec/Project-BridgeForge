"""`machine-ready`: can this machine take a long job, and what did earlier ones leave behind (ROADMAP-3 118.1)? Read-only.

- **disk**: the free space where the data, the temporary files and this machine's notes lie. Under `LOW_GB` a long job does not start:
  `live run-queue` stops before its next run and goes on from there with the same command, and `test_guard --jobs` refuses. A full disk in the middle of
  either cuts a log or a record short.
- **jobs**: a queue that ended with work left or a rig not put back; a hold nobody took away, which keeps every queue waiting; programs that work in our folders for
  half a day although what started them has ended.
- **rigs**: a rig whose game folder is gone or names no build, that a run still holds although no game and no queue runs, or that still has a follow-up battle's
  config. `rig-doctor` looks deeper into one rig.
- **worktrees**: those that can go and those whose folder is gone (`worktrees` gives the reasons for each).

It proposes and changes nothing: no file is deleted, no program stopped, no rig released. A tree with unsaved work or in use is never proposed. Exit 0 when nothing
was found, 1 when something needs a look, 2 when something could not be looked at.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

LOW_GB = 10.0
HOLD_HOURS = 3.0  # a suite, an archive with its snapshot or a battle waited for takes less
ORPHAN_HOURS = 12.0
CANNOT = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)


def free_gb(place: Path) -> float:
    """The free space where a folder is or will be."""
    there = next(folder for folder in (place.absolute(), *place.absolute().parents) if folder.is_dir())
    return shutil.disk_usage(there).free / 2**30


def low_space(places: Iterable[Path], need: float = LOW_GB) -> str | None:
    """Why a long job must not start: the fullest of these places, or None when each has enough."""
    free, place = min((free_gb(place), str(place)) for place in places)
    return f"only {free:.1f} GB is free where {place} is, and a long job wants {need:g} GB" if free < need else None


def left_jobs(machine: Path, at_work: bool, now: float) -> list[str]:
    """What queues of this machine left undone. While a queue is at work nothing of this is left behind."""
    from .live.idle_gate import HOLD_NAME
    from .live.run_queue import KNOWN_FILE, LOCK_FOLDER, OWED_FILE, checkpoint_of, remembered_queues

    found, hold = [], machine / HOLD_NAME
    if hold.exists() and (hours := (now - hold.stat().st_mtime) / 3600) > HOLD_HOURS:
        found.append(f"queues are held since {hours:.0f} h: `bridgeforge live hold off`, unless somebody still records or archives")
    if at_work:
        return found
    known = machine / LOCK_FOLDER / KNOWN_FILE
    if known.is_file() and not isinstance(json.loads(known.read_text(encoding="utf-8")), list):  # `remembered_queues` takes a damaged list for an empty one
        raise ValueError(f"{known} holds no list")
    owed = machine / LOCK_FOLDER / OWED_FILE
    if owed.is_file():
        note = json.loads(owed.read_text(encoding="utf-8"))
        found.append(f"the rig was not put back after {note['run']}: run the queue that writes {note['queue']} again")
    return found + [f"a queue is not finished: run the one that writes {out} again" for out in remembered_queues(machine / LOCK_FOLDER) if checkpoint_of(out).is_file()]


def orphans(folders: list[Path], now: float) -> list[str]:
    """Programs that work in our folders for half a day although what started them has ended. One Windows does not show us is somebody else's."""
    import psutil

    from .worktrees import _inside, programs

    found = []
    for program in programs():
        places = [place for place in program["places"] if any(_inside(place, str(folder)) for folder in folders)]
        if not places:
            continue
        try:
            process = psutil.Process(int(program["name"].rpartition("(")[2].rstrip(")")))
            hours = (now - process.create_time()) / 3600
            if hours > ORPHAN_HOURS and process.parent() is None:
                found.append(f"{program['name']} has worked in {places[0]} for {hours:.0f} h, and what started it has ended")
        except psutil.Error:  # it ended meanwhile
            continue
    return found


def rig_faults(rig: Path, busy: bool) -> list[str]:
    """What keeps a rig from being used. While a game or queue runs, a rig that is held is as it should be."""
    from .live.rig_config import LENT
    from .rig.rig_doctor import core_build
    from .run_manifest import OWNER_FILE, rig_owner

    core = rig / "starsector-core"
    if not core.is_dir():
        return [f"{rig}: its game folder is gone"]
    found = [] if core_build(core) else [f"{rig}: its game names no build"]
    if busy:
        return found
    if (rig / "logs" / OWNER_FILE).is_file():
        owner = rig_owner(rig)
        name = owner.get("run_id") if owner else None
        found.append(f"{rig}: run {name} still holds it: `bridgeforge run-manifest release \"{rig}\" {name}`, when that run has died" if name else f"{rig}: its logs/{OWNER_FILE} cannot be read")
    if (rig / "logs" / LENT).is_file():
        found.append(f"{rig}: it still has a follow-up battle's config; the next follow-up puts it back, or install the group again")
    return found


def rigs_in(ops: Path) -> list[Path]:
    return [folder for folder in sorted(ops.glob("_rig*")) if folder.is_dir() and os.path.lexists(folder / "starsector-core")]


def stale_trees(repo: Path) -> tuple[list[str], list[str]]:
    """(what can go, what could not be looked at)."""
    from .worktrees import GONE, REMOVABLE, inventory

    trees = inventory(repo)["trees"]
    counts = [(sum(tree["state"] == state for tree in trees), said) for state, said in ((REMOVABLE, "can go"), (GONE, "have lost their folder"))]
    unread = [f"{tree['path']} {reason}" for tree in trees for reason in tree["reasons"] if reason.startswith("could not be looked at")]
    return [f"{count} worktree(s) {said} (`bridgeforge worktrees`)" for count, said in counts if count], unread


def look(repo: Path, data: Path, machine: Path, *, trees: bool = True, now: float | None = None) -> dict:
    """{"disk", "jobs", "rigs", "worktrees", "unread"}: what was found, part by part."""
    from .live.idle_gate import game_running, queue_at_work
    from .paths import OPS_DIR_NAME

    moment = time.time() if now is None else now
    found: dict[str, list[str]] = {"disk": [], "jobs": [], "rigs": [], "worktrees": [], "unread": []}

    def ask(part: str, name: str, question) -> None:
        try:
            found[part] += question()
        except CANNOT as exc:
            found["unread"].append(f"{name} could not be looked at: {type(exc).__name__}: {exc}")

    at_work = queue_at_work()
    busy = at_work or game_running()
    ask("disk", "the disk", lambda: [text for text in [low_space([data, Path(tempfile.gettempdir()), machine])] if text])
    ask("jobs", "the queues", lambda: left_jobs(machine, at_work, moment))
    ask("jobs", "the running programs", lambda: orphans([repo, data], moment))
    for rig in rigs_in(data / OPS_DIR_NAME):
        ask("rigs", str(rig), lambda rig=rig: rig_faults(rig, busy))
    if trees:
        def of_trees() -> list[str]:
            can_go, unread = stale_trees(repo)
            found["unread"] += unread
            return can_go
        ask("worktrees", "the worktrees", of_trees)
    return found


def lines_of(found: dict) -> list[str]:
    lines = [f"{part}: {text}" for part, texts in found.items() if part != "unread" for text in texts]
    return [*(lines or ["Nothing in the way of a long job was found."]), *(f"not known: {text}" for text in found["unread"])]


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("machine-ready", help="read-only: is there room for a long job, and what did earlier ones leave: unfinished queues, forgotten holds, held or broken rigs, worktrees that can go")
    parser.add_argument("--no-worktrees", action="store_true", help="leave the worktrees out, which take the longest to look at")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .live.pause import machine_dir
    from .paths import checkout_root
    from .suite_session import home_of

    repo = checkout_root()
    try:
        data = home_of(repo)
    except CANNOT as exc:
        print(f"machine-ready: {exc}", file=sys.stderr)
        return 2
    found = look(repo, data, machine_dir(), trees=not args.no_worktrees)
    print(json.dumps({"schema_version": 1, "mode": "MACHINE_READY", **found}, indent=2, ensure_ascii=False) if args.json else "\n".join(lines_of(found)))
    return 2 if found["unread"] else 1 if any(found.values()) else 0

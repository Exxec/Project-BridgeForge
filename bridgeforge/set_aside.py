"""`set-aside`: move the mods in Done/ that are not our revivals to `Done/_not-ours/` (owner 2026-12-31).

Done/ holds two kinds of folder: archives made by `archive`, each with an ARCHIVE_NOTE.md, and plain copies of other people's mods kept
beside them (193 of 461 on 2026-12-31). A new game build is judged by the first kind only. Every command that walks Done/ passes over a
folder whose name starts with `_`, so a copy set aside is still on the disk and no longer in the way.

Nothing is deleted or rewritten: each folder is renamed on the same disk, and `--back NAME` renames it back. What was recorded as
`Done/<name>` (the gene bank's sources) is found in its new place by `find_recorded`.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path, PurePosixPath

from bridgeforge import paths
from bridgeforge.report_status import closed_archive_status

NOT_OURS = "_not-ours"
NOTE = "ARCHIVE_NOTE.md"


class SetAsideError(ValueError):
    pass


def is_ours(archive: Path) -> bool:
    """An archive `archive` made, or one the owner closed."""
    return (archive / NOTE).is_file() or closed_archive_status(archive) is not None


def not_ours(done: Path) -> list[str]:
    """The folders directly in Done/ that are not our archives, without those already set aside."""
    return [folder.name for folder in sorted(done.iterdir()) if folder.is_dir() and not folder.name.startswith("_") and not is_ours(folder)]


def _why_left(folder: Path, target: Path) -> str | None:
    """Why this folder stays where it is, or None."""
    if folder.is_symlink() or folder.is_junction():
        return "it is a link"
    if (folder / "workspace").is_dir():
        return f"it has a workspace/ but no {NOTE}: it may be an archive of ours that is not complete"
    return f"{target} is there already" if os.path.lexists(target) else None


def _move(folder: Path, target: Path) -> str | None:
    """Rename, or say why it could not be (a folder Windows has locked)."""
    try:
        folder.rename(target)
    except OSError as error:
        return str(error)
    return None


def set_aside(done: Path, *, apply: bool = False) -> dict:
    if not done.is_dir():
        raise SetAsideError(f"{done} is not a folder")
    holder = done / NOT_OURS
    if holder.is_symlink() or holder.is_junction():
        raise SetAsideError(f"{holder} is a link: the copies would leave Done/")
    names = not_ours(done)
    if apply and names:
        holder.mkdir(exist_ok=True)
    moved, left = [], {}
    for name in names:
        why = _why_left(done / name, holder / name) or (_move(done / name, holder / name) if apply else None)
        if why:
            left[name] = why
        else:
            moved.append(name)
    return {"applied": apply, "folder": str(holder), "moved": moved, "left": left}


def bring_back(done: Path, name: str) -> Path:
    source, target = done / NOT_OURS / name, done / name
    if Path(name).name != name or not source.is_dir():
        raise SetAsideError(f"{name} is not a folder in {done / NOT_OURS}")
    if os.path.lexists(target):
        raise SetAsideError(f"{target} is there already")
    if why := _move(source, target):
        raise SetAsideError(why)
    return target


def recorded_as(relative: str) -> str:
    """The name a folder had before it was set aside, so that a record of it stays the same record."""
    parts = PurePosixPath(relative).parts
    return "/".join((parts[0], *parts[2:])) if len(parts) > 2 and parts[:2] == (paths.DONE_DIR_NAME, NOT_OURS) else relative


def find_recorded(base: Path, relative: str) -> Path:
    """Where a folder recorded as `relative` is now: there, or among the copies set aside."""
    recorded, parts = base / relative, PurePosixPath(relative).parts
    if recorded.exists() or len(parts) < 2 or parts[0] != paths.DONE_DIR_NAME:
        return recorded
    aside = base.joinpath(parts[0], NOT_OURS, *parts[1:])
    return aside if aside.exists() else recorded


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("set-aside", help="move the mods in Done/ that are not our archives (no ARCHIVE_NOTE.md) to Done/_not-ours/, which no command walks; without --apply only list them. Nothing is deleted")
    command.add_argument("--apply", action="store_true", help="move them")
    command.add_argument("--back", metavar="NAME", help="put one folder back into Done/")
    command.add_argument("--done", type=Path, help="the archive folder (default: Done/ in BridgeForge's data folder)")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    done = args.done or paths.done_dir()
    try:
        if args.back:
            print(f"back in {bring_back(done, args.back)}")
            return 0
        result = set_aside(done, apply=args.apply)
    except (SetAsideError, OSError) as error:
        print(f"set-aside: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{len(result['moved'])} folder(s) {'moved' if args.apply else 'would be moved'} to {result['folder']}")
        for name in result["moved"]:
            print(f"  {name}")
        for name, why in result["left"].items():
            print(f"  LEFT {name}: {why}")
    return 1 if args.apply and result["left"] else 0

"""`worktree`: a working folder of its own for each task, and the removal of finished ones (ROADMAP-3 121.2).

`worktree take ITEM --by WHO` makes `bf-wt-ITEM` beside the repository, on a new branch from the remote's default branch, and writes down whose it is.
The note lies in the tree's own part of the repository (`.git/worktrees/<name>/`), so it goes when the tree goes and is never committed. The
folder is made first and only once: of two sessions that take one item at the same moment, one is told it is taken.

Removal has two steps. `worktree preview FILE` writes down what `worktrees` finds removable. `worktree retire FILE --yes`, once a person has looked,
judges each tree again at that moment and removes it only when it is still removable and still at the commit that was seen. The branch
stays: only the folder goes. `git worktree remove` is never forced, so a file that appears in between stops it too.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from bridgeforge.safeio import atomic_write_json
from bridgeforge.worktrees import KEEP, REMOVABLE, default_branch, git_of, inventory, listed, owner_file, owner_of

_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}")


class TaskError(ValueError):
    """The folder cannot be given out, or the list not be used; the message says why."""


def take(repo: Path, item: str, by: str, *, branch: str | None = None, start: str | None = None, parent: Path | None = None) -> dict:
    """Make a working folder for `item` and record who has it. Raises TaskError when somebody has it already."""
    if not _ITEM.fullmatch(item) or item.endswith("."):
        raise TaskError(f"{item!r} is no name for a folder: letters, digits, '.', '-' and '_'")
    if not by.strip():
        raise TaskError("say who takes it (--by)")
    trees = listed(repo)
    for tree in trees:
        owner = None if tree["gone"] else owner_of(Path(tree["path"]))
        if owner and owner.get("item") == item:
            raise TaskError(f"{item} is taken by {owner.get('by')} since {owner.get('since')}: {tree['path']}")
    start = start or default_branch(repo)
    if not start:
        raise TaskError("no remote default branch is known; name the commit to start from (--at)")
    folder = Path(parent or Path(trees[0]["path"]).parent) / f"bf-wt-{item}"
    branch = branch or f"item/{item}"
    try:
        folder.mkdir()  # only one of two at the same moment gets past here
    except FileExistsError:
        raise TaskError(f"{folder} is there already: {item} is being taken, or the folder is left from before") from None
    try:
        git_of(Path(trees[0]["path"]), "worktree", "add", "--no-track", "-b", branch, str(folder), start)
        note = {"item": item, "by": by.strip(), "since": datetime.now(timezone.utc).isoformat(timespec="seconds"), "branch": branch,
                "start": git_of(folder, "rev-parse", "HEAD").strip()}
        atomic_write_json(owner_file(folder), note, indent=2)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if not any(folder.iterdir()):
            folder.rmdir()
        raise TaskError(f"{folder}: {exc}") from exc
    return {"path": str(folder), **note}


def give_back(repo: Path, item: str) -> str:
    """Take the note away: nobody has the item any more. The folder and its branch stay."""
    for tree in listed(repo):
        if not tree["gone"] and not tree["primary"] and (owner_of(Path(tree["path"])) or {}).get("item") == item:
            owner_file(Path(tree["path"])).unlink()
            return str(tree["path"])
    raise TaskError(f"nobody has {item}")


def preview(repo: Path, target: Path) -> dict:
    """Write down the trees that can go now."""
    found = inventory(repo)
    plan = {"schema_version": 1, "mode": "WORKTREE_RETIREMENT", "repo": found["repo"], "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "trees": [{"path": row["path"], "head": row["head"], "branch": row["branch"]} for row in found["trees"] if row["state"] == REMOVABLE]}
    atomic_write_json(target, plan, indent=2)
    return plan


def _why_not(seen: dict, now: dict | None) -> str | None:
    if now is None:
        return "it is no tree of this repository any more"
    if now["state"] != REMOVABLE:
        return "; ".join(now["reasons"])
    if now["head"] != seen.get("head"):
        return f"it moved from {str(seen.get('head'))[:8]} to {str(now['head'])[:8]} since the preview"
    return None


def retire(plan: dict) -> list[dict]:
    """Remove the trees of a preview that are still done with; one row for each, with why it stayed."""
    if plan.get("mode") != "WORKTREE_RETIREMENT" or not isinstance(plan.get("trees"), list) or not plan.get("repo"):
        raise TaskError("that file is no preview of `worktree preview`")
    repo, rows = Path(plan["repo"]), []
    for seen in plan["trees"]:
        # Looked at anew for each: removing one takes time, and somebody may start to work in the next.
        try:
            now = next((row for row in inventory(repo, only=str(seen.get("path")))["trees"] if row["path"] == seen.get("path")), None)
            why = _why_not(seen, now)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:  # the rows before it are still told
            why = f"could not be looked at: {exc}"
        if why is None:
            try:
                git_of(repo, "worktree", "remove", str(seen["path"]))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                why = f"git did not remove it: {exc}"
        rows.append({"path": seen.get("path"), "branch": seen.get("branch"), "state": KEEP if why else "REMOVED", "why": why})
    return rows


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("worktree", help="a git working folder of its own for each task, with who has it; and the removal of finished ones, each judged again just before")
    actions = command.add_subparsers(dest="action", required=True)
    make = actions.add_parser("take", help="make a folder and a branch for a task and record who has it; refused when somebody has it")
    make.add_argument("item", help="the task, e.g. 121.2: the folder becomes bf-wt-121.2")
    make.add_argument("--by", required=True, metavar="WHO")
    make.add_argument("--branch", help="its new branch (default: item/ITEM)")
    make.add_argument("--at", metavar="COMMIT", help="where it starts (default: the remote's default branch, as last fetched)")
    make.add_argument("--parent", type=Path, metavar="FOLDER", help="where to put it (default: beside the repository)")
    back = actions.add_parser("done", help="nobody works on the task any more: takes the note away, the folder stays")
    back.add_argument("item")
    look = actions.add_parser("preview", help="write down which folders can go; removes nothing")
    look.add_argument("file", type=Path)
    remove = actions.add_parser("retire", help="remove the folders of a preview that are still done with; needs --yes")
    remove.add_argument("file", type=Path)
    remove.add_argument("--yes", action="store_true", help="somebody looked at the preview and wants them gone")
    for one in (make, back, look):
        one.add_argument("--repo", type=Path, help="a checkout of the repository (default: this one)")


def _run(args: argparse.Namespace) -> int:
    from .paths import checkout_root

    if args.action == "take":
        made = take(args.repo or checkout_root(), args.item, args.by, branch=args.branch, start=args.at, parent=args.parent)
        print(f"{made['path']} [{made['branch']}] at {made['start'][:8]}, for {made['by']}")
        return 0
    if args.action == "done":
        print(f"{args.item} is given back; its folder stays: {give_back(args.repo or checkout_root(), args.item)}")
        return 0
    if args.action == "preview":
        plan = preview(args.repo or checkout_root(), args.file)
        print("\n".join([f"{len(plan['trees'])} folder(s) can go; written to {args.file}", *(f"  {tree['path']} [{tree['branch'] or 'detached'}]" for tree in plan["trees"])]))
        return 0
    plan = json.loads(args.file.read_text(encoding="utf-8"))
    if not args.yes:
        print(f"nothing removed: look at {args.file}, then say --yes")
        return 2
    rows = retire(plan if isinstance(plan, dict) else {})
    print("\n".join(f"{row['state']:8} {row['path']}{': ' + row['why'] if row['why'] else ''}" for row in rows) or "the preview names no folder")
    return 1 if any(row["why"] for row in rows) else 0


def run_cli(args: argparse.Namespace) -> int:
    try:
        return _run(args)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"worktree: {exc}", file=sys.stderr)
        return 2

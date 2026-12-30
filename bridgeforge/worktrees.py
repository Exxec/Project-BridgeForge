"""`worktrees`: every working folder of one or more repositories, and which can go (ROADMAP-3 121.1). Read-only.

A tree is REMOVABLE only when all of this was seen: it is not the repository's own checkout, not locked, its folder is there, no file
in it is changed, new or ignored (caches do not count), every commit of it is in the remote's default branch, no program works in it,
and nobody used it for a day. Anything else is KEEP with the reasons. What could not be found out is a reason too: a doubt keeps the
tree. Nothing is removed: the command to do it is printed, and `git worktree remove` refuses a changed tree by itself.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KEEP, REMOVABLE, GONE = "KEEP", "REMOVABLE", "GONE"
QUIET_HOURS = 24.0
# Made anew by the tools that wrote them; any other ignored file may be somebody's only copy.
CACHES = frozenset({"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".gradle", ".venv", "node_modules", "build"})
REMADE = ("bridgeforge-state/last-suite.json", "missions/bfprobe_combat/icon.jpg")  # the last suite's result, and an icon the rig build copies in
CACHE_ENDS = (".pyc", ".egg-info")
GIT_SECONDS = 120
GIT_WORKERS = 8


def git_of(folder: Path, *words: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GIT_SECONDS, check=False,
                          env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})  # a look must not rewrite the index of a tree somebody works in
    if done.returncode:
        raise ValueError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"git {words[0]} ended with {done.returncode}")
    return done.stdout


def listed(repo: Path) -> list[dict]:
    """What `git worktree list` says, the repository's own checkout first."""
    trees: list[dict] = []
    for block in git_of(repo, "worktree", "list", "--porcelain").split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.splitlines() if line)
        if "worktree" in fields:
            trees.append({"path": fields["worktree"], "head": fields.get("HEAD"), "branch": fields.get("branch", "").removeprefix("refs/heads/") or None,
                          "locked": "locked" in fields, "gone": "prunable" in fields or not Path(fields["worktree"]).is_dir(), "primary": not trees})
    return trees


def owner_file(folder: Path) -> Path:
    """Where a tree's owner is written down: the tree's own part of the repository, which goes with it."""
    return Path(git_of(folder, "rev-parse", "--path-format=absolute", "--git-dir").strip()) / "bf-task.json"


def owner_of(folder: Path) -> dict | None:
    """Who took the tree and for what (`worktree take`), or None. A note that cannot be read names nobody but is no free tree."""
    path = owner_file(folder)
    if not path.is_file():
        return None
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        note = None  # said below, and `_reasons` keeps the tree
    return note if isinstance(note, dict) else {"by": "somebody (the note cannot be read)"}


def default_branch(repo: Path) -> str | None:
    """The remote branch finished work ends in, as last fetched."""
    for name in ("refs/remotes/origin/HEAD", "refs/remotes/origin/main", "refs/remotes/origin/master"):
        try:
            return git_of(repo, "rev-parse", "--verify", "--quiet", "--symbolic-full-name", name).strip() or None
        except ValueError:
            continue  # the next name; none at all is said by the caller
    return None


def _inside(path: str, folder: str) -> bool:
    path, folder = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return path == folder or path.startswith(folder + os.sep)


def programs() -> list[dict]:
    """Each running program with the folders it works in: its own, its Python path and the paths on its command line."""
    import psutil

    found = []
    for process in psutil.process_iter(["pid", "name", "cwd", "cmdline"]):
        info = process.info
        try:
            python_path = process.environ().get("PYTHONPATH", "").split(os.pathsep)
        except (psutil.Error, OSError):  # another user's or a system program: Windows does not show it, and it works in no tree of ours
            python_path = []
        words = [word.strip('"') for word in info.get("cmdline") or []]
        found.append({"name": f"{info.get('name')} ({info.get('pid')})", "places": [place for place in [info.get("cwd"), *python_path, *words] if place and os.path.isabs(place)]})
    return found


def _is_cache(folder: Path, relative: str) -> bool:
    if relative.endswith(REMADE) or any(part in CACHES or part.endswith(CACHE_ENDS) for part in relative.rstrip("/").split("/")):
        return True
    inside = folder / relative  # git names an ignored folder, not what is in it
    return relative.endswith("/") and all(_is_cache(folder, path.relative_to(folder).as_posix()) for path in sorted(inside.rglob("*")) if not path.is_dir())


def _last_used(folder: Path) -> float:
    """When a commit, switch or merge last happened in the tree. The index says nothing: every `git status` writes it."""
    own = Path(git_of(folder, "rev-parse", "--path-format=absolute", "--git-dir").strip())
    return max(path.stat().st_mtime for path in (own / "HEAD", own / "logs" / "HEAD") if path.is_file())


def _reasons(tree: dict, target: str | None, running: Iterable[dict], now: float) -> list[str]:
    folder, reasons = Path(tree["path"]), []
    if tree["locked"]:
        reasons.append("locked")
    states = [entry for entry in git_of(folder, "status", "--porcelain", "-z", "--ignored=traditional", "--untracked-files=normal").split("\0") if entry]
    changed = [entry for entry in states if not entry.startswith("!!")]
    ignored = [entry[3:] for entry in states if entry.startswith("!!") and not _is_cache(folder, entry[3:])]
    if changed:
        reasons.append(f"{len(changed)} changed or new file(s)")
    hidden = [entry[2:] for entry in git_of(folder, "ls-files", "-v", "-z").split("\0") if entry and (entry[0] == "S" or entry[0].islower())]
    if hidden:  # skip-worktree and assume-unchanged: a change in them is in no status
        reasons.append(f"git was told not to look at {len(hidden)} file(s): {hidden[0]}")
    if ignored:
        reasons.append(f"ignored files: {', '.join(ignored[:3])}{' ...' if len(ignored) > 3 else ''}")
    if target is None:
        reasons.append("no remote default branch is known, so nothing says its commits are merged")
    elif commits := int(git_of(folder, "rev-list", "--count", "HEAD", f"^{target}")):
        reasons.append(f"{commits} commit(s) not in {target.removeprefix('refs/remotes/')}")
    owner = owner_of(folder)
    if owner and (target is None or tree["head"] in git_of(folder, "rev-list", "--first-parent", target).split()):
        # On main's own line, so at most main was taken in: a branch that was merged is beside that line.
        reasons.append(f"taken by {owner.get('by')} for {owner.get('item')}, no commit of its own yet (`worktree done` gives it back)")
    users = [program["name"] for program in running if any(_inside(place, tree["path"]) for place in program["places"])]
    if users:
        reasons.append(f"in use by {', '.join(users[:3])}")
    hours = (now - _last_used(folder)) / 3600
    if hours < QUIET_HOURS:
        reasons.append(f"used {hours:.0f} h ago")
    return reasons


def links_in(folder: Path) -> list[str]:
    """Links and junctions in a tree: a removal must never go through one into another folder, and leaves the folder behind."""
    found, open_folders = [], [str(folder)]
    while open_folders:
        with os.scandir(open_folders.pop()) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.is_junction():
                    found.append(entry.path)
                elif entry.is_dir(follow_symlinks=False):
                    open_folders.append(entry.path)
    return found


def _only_copy(repo: Path, tree: dict, target: str | None) -> bool:
    """Would pruning this gone tree lose commits? Those of a branch stay; a detached one is held by the tree's record alone."""
    if tree["branch"]:
        return False
    if not tree["head"]:
        return True
    try:
        return bool(git_of(repo, "rev-list", "-n", "1", tree["head"], "--not", "--branches", "--tags", "--remotes", *([target] if target else [])).strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return True  # not known, so not to be lost


def _judged(tree: dict, target: str | None, running: list[dict], others: list[dict], now: float) -> dict:
    row = {**tree, "reasons": [], "same_as": [other["path"] for other in others if other is not tree and other["head"] == tree["head"]]}
    if tree["gone"]:
        lost = _only_copy(Path(others[0]["path"]), tree, target)
        return {**row, "state": KEEP if tree["locked"] or lost else GONE, "reasons": ["its folder is gone", *(["no branch holds its last commit: make one before pruning"] if lost else [])]}
    if tree["primary"]:  # never one to remove, and with a data root in it git takes minutes to look
        return {**row, "state": KEEP, "reasons": ["the repository's own checkout"]}
    try:
        row["reasons"] = _reasons(tree, target, running, now)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        row["reasons"] = [f"could not be looked at: {exc}"]
    inner = [other["path"] for other in others if other is not tree and _inside(other["path"], tree["path"])]
    if inner:
        row["reasons"].append(f"holds another tree: {inner[0]}")
    if not row["reasons"]:
        try:
            links = links_in(Path(tree["path"]))
        except OSError as exc:
            row["reasons"] = [f"could not be looked at: {exc}"]
        else:
            row["reasons"] = [f"holds a link to somewhere else: {links[0]}"] if links else []
    return {**row, "state": KEEP if row["reasons"] else REMOVABLE}


def folder_size(folder: Path) -> int:
    total, open_folders = 0, [str(folder)]
    while open_folders:
        try:
            with os.scandir(open_folders.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        open_folders.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue  # an unreadable folder makes the estimate smaller, nothing else
    return total


def _owner_line(tree: dict) -> str | None:
    if tree["gone"] or tree["primary"]:
        return None
    try:
        owner = owner_of(Path(tree["path"]))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None  # the reasons already say that the tree cannot be looked at
    return f"{owner.get('item')}, {owner.get('by')}" if owner else None


def inventory(repo: Path, *, only: str | None = None, running: list[dict] | None = None, now: float | None = None, sizes: bool = False) -> dict:
    """{"repo", "target", "trees": [...]} with each tree's state and reasons. `only` judges the tree of that path alone."""
    trees: list[dict] = listed(repo)
    target = default_branch(repo)
    seen, moment = programs() if running is None else running, time.time() if now is None else now
    with ThreadPoolExecutor(GIT_WORKERS) as pool:
        rows: list[dict] = list(pool.map(lambda tree: {**_judged(tree, target, seen, trees, moment), "owner": _owner_line(tree)}, [t for t in trees if only in (None, t["path"])]))
    for row in rows if sizes else []:
        row["bytes"] = folder_size(Path(row["path"])) if row["state"] == REMOVABLE else None
    return {"repo": trees[0]["path"], "target": target, "trees": rows}


def report_lines(found: dict) -> list[str]:
    counts = {state: sum(row["state"] == state for row in found["trees"]) for state in (REMOVABLE, GONE, KEEP)}
    lines = [f"{found['repo']}: {len(found['trees'])} tree(s), {counts[REMOVABLE]} removable, {counts[GONE]} gone, {counts[KEEP]} to keep"]
    for row in sorted(found["trees"], key=lambda row: (row["state"] != REMOVABLE, row["state"] != GONE)):
        size = f", {row['bytes'] / 1e6:.0f} MB" if row.get("bytes") else ""
        same = f"; same commit as {len(row['same_as'])} other(s)" if row["same_as"] else ""
        lines.append(f"  {row['state']:9} {row['path']} [{row['branch'] or 'detached'}{'; ' + row['owner'] if row['owner'] else ''}]{size}{': ' if row['reasons'] else ''}{'; '.join(row['reasons'])}{same}")
    lines += [f'  git -C "{found["repo"]}" worktree remove "{row["path"]}"' for row in found["trees"] if row["state"] == REMOVABLE]
    if counts[GONE] and not any(row["gone"] and row["state"] == KEEP and not row["locked"] for row in found["trees"]):  # prune takes them all
        lines.append(f'  git -C "{found["repo"]}" worktree prune')
    return lines


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("worktrees", help="read-only: every git working folder of one or more repositories, whether it can be removed, and if not, why; a doubt keeps it")
    parser.add_argument("repo", type=Path, nargs="*", help="a checkout of each repository (default: this one)")
    parser.add_argument("--sizes", action="store_true", help="also how much space each removable folder takes")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import checkout_root

    running, found, failed = programs(), [], False
    for repo in args.repo or [checkout_root()]:
        try:
            found.append(inventory(repo, running=running, sizes=args.sizes))
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"worktrees: {repo}: {exc}", file=sys.stderr)
            failed = True
    print(json.dumps(found, indent=2, ensure_ascii=False) if args.json else "\n".join(line for one in found for line in report_lines(one)))
    return 2 if failed else 0

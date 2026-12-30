"""`suite-sync`: where the seven projects are cloned on this machine and how each clone stands to GitHub (ROADMAP-3 120.1).

It looks for clones directly under the given folders (default: beside this repository's own checkout, and in `In operation/`), and knows a project by its
`origin`, not by its folder's name. Per clone: branch, the branch it follows, commits ahead and behind (and behind the main branch, when it follows another), changed and new files, how many worktrees hang on it,
and when it was last fetched. A project without a clone is MISSING, one with several is said to have several. By default it only looks, at what was last fetched.

- `--fetch` asks GitHub first. A clone whose fetch failed is OFFLINE: it is described as last fetched, never as up to date.
- `--forward` (fetches too) moves a clone to the newest commit of the branch it follows, only when nothing can be lost or disturbed: it is BEHIND and not ahead,
  it is on the main branch, no file in it is changed or new, no ignored file would be written over, no merge or rebase is half done, its branch is in no other worktree, and no program works in it (a game started from its rig counts). It is judged again just before.
- `--prs` lists the open pull requests.

Exit 2 when something could not be looked at, fetched or moved; else 0. It never pushes, switches a branch, prunes or deletes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .merge_plan import PlanError, _gh_json
from .merge_train import Runner, subprocess_runner
from .suite_health import SUITE
from .worktrees import GIT_WORKERS, _inside, default_branch, git_of, listed, programs

CURRENT, BEHIND, AHEAD, DIVERGED, DETACHED, NO_UPSTREAM, UNREADABLE = "CURRENT", "BEHIND", "AHEAD", "DIVERGED", "DETACHED", "NO UPSTREAM", "UNREADABLE"
HALF_DONE = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply", "index.lock")
OUR_FETCH = "bf-fetched"  # in the clone's .git: when suite-sync last fetched all of it
_LOGIN = re.compile(r"//[^/@\s]+@")  # a name or a token in an address
_ADDRESS = re.compile(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", re.IGNORECASE)
_NAMES = {repo.lower(): repo for repo in SUITE}


def project_of(clone: Path) -> str | None:
    """Which project its `origin` is; None when it has no origin or another one."""
    try:
        address = git_of(clone, "config", "--get", "remote.origin.url").strip()
    except ValueError as exc:
        if str(exc) == "git config ended with 1":  # git says no more than that when there is no origin
            return None
        raise  # a clone git cannot read is not a missing one
    found = _ADDRESS.search(address)
    return _NAMES.get(found.group(1).lower()) if found else None


def clones_in(folders: Iterable[Path]) -> tuple[list[Path], list[str]]:
    """(folders directly below that hold a repository of their own, what could not be read). A worktree has a file `.git`, a clone a folder."""
    found: dict[str, Path] = {}
    unread: list[str] = []
    for folder in folders:
        try:
            below = sorted(folder.iterdir())
        except OSError as exc:
            unread.append(f"{folder}: {exc}")
            continue
        for path in below:
            if (path / ".git").is_dir():
                found.setdefault(os.path.normcase(path.resolve()), path.resolve())  # two folders may be one, through a junction
    return list(found.values()), unread


def _fetched(own: Path, main: str | None) -> str | None:
    """When the main branch was last fetched. A failed fetch leaves FETCH_HEAD empty, and one of another branch does not name main."""
    times = [own / OUR_FETCH] if (own / OUR_FETCH).is_file() else []
    theirs, name = own / "FETCH_HEAD", (main or "origin/main").removeprefix("origin/")
    if theirs.is_file() and f"branch '{name}' of" in theirs.read_text(encoding="utf-8", errors="replace"):
        times.append(theirs)
    return datetime.fromtimestamp(max(path.stat().st_mtime for path in times), timezone.utc).isoformat(timespec="minutes") if times else None


def look(clone: Path, repo: str) -> dict:
    """How a clone stands to what it last fetched."""
    row: dict = {"repo": repo, "path": str(clone), "branch": None, "upstream": None, "ahead": 0, "behind": 0, "main": None, "behind_main": 0, "changed": 0, "new": 0, "worktrees": 0, "also_in": [], "half_done": None, "fetched": None, "note": None}
    try:
        own = Path(git_of(clone, "rev-parse", "--path-format=absolute", "--git-dir").strip())
        row["half_done"] = next((name for name in HALF_DONE if (own / name).exists()), None)
        states = [entry for entry in git_of(clone, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=normal").split("\0") if entry]
        row["new"] = sum(entry.startswith("??") for entry in states)
        row["changed"] = len(states) - row["new"]
        trees = listed(clone)
        row["worktrees"], row["branch"] = len(trees) - 1, trees[0]["branch"]
        row["also_in"] = [tree["path"] for tree in trees[1:] if row["branch"] and tree["branch"] == row["branch"]]
        row["main"] = (default_branch(clone) or "").removeprefix("refs/remotes/") or None
        row["fetched"] = _fetched(own, row["main"])
        row["behind_main"] = int(git_of(clone, "rev-list", "--count", f"HEAD..{row['main']}")) if row["main"] else 0
        if row["branch"] is None:
            return {**row, "state": DETACHED}
        row["upstream"] = git_of(clone, "for-each-ref", "--format=%(upstream:short)", f"refs/heads/{row['branch']}").strip() or None
        if row["upstream"] is None:
            return {**row, "state": NO_UPSTREAM}
        if not git_of(clone, "for-each-ref", f"refs/remotes/{row['upstream']}").strip():
            return {**row, "state": NO_UPSTREAM, "note": f"the branch it followed, {row['upstream']}, is gone"}
        ahead, behind = map(int, git_of(clone, "rev-list", "--left-right", "--count", "HEAD...@{upstream}").split())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {**row, "state": UNREADABLE, "note": str(exc)}
    return {**row, "ahead": ahead, "behind": behind, "state": DIVERGED if ahead and behind else AHEAD if ahead else BEHIND if behind else CURRENT}


def fetch(clone: Path) -> str | None:
    """Ask GitHub; None, or why that failed. It never waits for a password, and only a fetch that worked leaves a time."""
    try:
        git_of(clone, "-c", "core.askPass=", "-c", "credential.interactive=false", "fetch", "--quiet", "--no-recurse-submodules", "--no-write-fetch-head", "origin", "+refs/heads/*:refs/remotes/origin/*")
        (Path(git_of(clone, "rev-parse", "--path-format=absolute", "--git-dir").strip()) / OUR_FETCH).touch()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return _LOGIN.sub("//", str(exc))
    return None


def _gone_there(clone: Path, row: dict) -> dict:
    """A fetch does not take away what was deleted on GitHub, so a branch beside the main one is asked for."""
    if not row["upstream"] or row["upstream"] == row["main"] or row["state"] in (UNREADABLE, NO_UPSTREAM):
        return row
    try:
        there = git_of(clone, "-c", "core.askPass=", "-c", "credential.interactive=false", "ls-remote", "--heads", "origin", f"refs/heads/{row['upstream'].removeprefix('origin/')}").strip()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {**row, "offline": _LOGIN.sub("//", str(exc))}
    return row if there else {**row, "state": NO_UPSTREAM, "note": f"the branch it followed, {row['upstream']}, is gone on GitHub"}


def why_not(row: dict, running: Iterable[dict]) -> str | None:
    """Why this clone may not be moved forward, or None. Only a clone that is BEHIND is asked about."""
    if row.get("offline"):
        return "GitHub could not be asked"
    if row["upstream"] != row["main"]:
        return "its branch is not the main one: whoever works on it moves it"
    if row["half_done"]:
        return f"{row['half_done']}: something is half done in it"
    if row["changed"] or row["new"]:
        return f"{row['changed']} changed and {row['new']} new file(s)"
    if row["also_in"]:
        return f"its branch is checked out in {row['also_in'][0]} too, where the new commits would look taken back"
    users = [program["name"] for program in running if any(_inside(place, row["path"]) for place in program["places"])]
    return f"in use by {', '.join(users[:3])}" if users else None


def _others() -> list[dict]:
    """The running programs without this one and what started it: a shell standing in a clone would else keep that clone back."""
    import psutil

    me = psutil.Process()
    own = {me.pid, *(parent.pid for parent in me.parents())}
    return [program for program in programs() if int(program["name"].rpartition("(")[2].rstrip(")")) not in own]


def forward(row: dict, running: Iterable[dict] | None = None) -> dict:
    """The row after moving the clone, or the row with why it stays."""
    if row["state"] != BEHIND:
        return row
    now = {**look(Path(row["path"]), row["repo"]), "offline": row.get("offline")}
    reason = why_not(now, _others() if running is None else running) if now["state"] == BEHIND else f"it is {now['state']} now"
    if reason is None:
        try:
            git_of(Path(row["path"]), "-c", f"core.hooksPath={Path(row['path']) / '.git' / 'no-hooks'}", "merge", "--ff-only", "--quiet", "--no-autostash", "--no-overwrite-ignore", "@{upstream}")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return {**look(Path(row["path"]), row["repo"]), "note": f"could not be moved: {exc}", "failed": True}
        return {**look(Path(row["path"]), row["repo"]), "note": f"moved {row['behind']} commit(s) forward"}
    return {**now, "note": f"not moved: {reason}"}


def pull_requests(runner: Runner, repo: str) -> dict:
    try:
        rows = _gh_json(runner, ["gh", "pr", "list", "-R", repo, "--state", "open", "--limit", "100", "--json", "number,title,headRefName,isDraft"])
    except (PlanError, OSError, subprocess.TimeoutExpired) as exc:
        return {"problem": str(exc), "open": []}
    return {"problem": None, "open": rows}


def sync(folders: list[Path], *, ask: bool = False, move: bool = False, prs: Runner | None = None, running: list[dict] | None = None) -> dict:
    clones, unread = clones_in(folders)

    def one(clone: Path) -> dict | None:
        try:
            repo = project_of(clone)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            unread.append(f"{clone}: {exc}")
            return None
        if repo is None:
            return None
        problem = fetch(clone) if ask or move else None
        row = look(clone, repo)
        return {**row, "offline": problem} if problem else _gone_there(clone, row) if ask or move else row

    with ThreadPoolExecutor(GIT_WORKERS) as pool:
        rows = [row for row in pool.map(one, clones) if row]
        asked = dict(zip(SUITE, pool.map(lambda repo: pull_requests(prs, repo), SUITE))) if prs else {}
    if move:
        rows = [forward(row, running) for row in rows]
    counts = {repo: sum(row["repo"] == repo for row in rows) for repo in SUITE}
    return {"schema_version": 1, "mode": "SUITE_SYNC", "folders": [str(folder) for folder in folders], "asked_github": ask or move, "clones": sorted(rows, key=lambda row: (SUITE.index(row["repo"]), row["path"])),
            "missing": [repo for repo, count in counts.items() if not count], "several": [repo for repo, count in counts.items() if count > 1], "unread": unread, "pull_requests": asked}


def lines_of_report(found: dict) -> list[str]:
    lines = []
    for row in found["clones"]:
        parts = [f"{row['ahead']} ahead" if row["ahead"] else "", f"{row['behind']} behind {row['upstream']}" if row["behind"] else "",
                 f"{row['behind_main']} behind {row['main']}" if row["behind_main"] and row["main"] != row["upstream"] else "", f"{row['changed']} changed" if row["changed"] else "",
                 f"{row['new']} new" if row["new"] else "", f"{row['half_done']} half done" if row["half_done"] else "", f"{row['worktrees']} worktree(s)" if row["worktrees"] else "",
                 "" if found["asked_github"] and not row.get("offline") else f"as fetched {row['fetched'] or 'when it was cloned'}", f"OFFLINE: {row['offline']}" if row.get("offline") else "", row["note"] or ""]
        lines.append(f"{row['repo'].partition('/')[2]:20} {row['state']:11} {row['path']} [{row['branch'] or 'detached'}]{': ' if any(parts) else ''}{'; '.join(filter(None, parts))}")
    lines += [f"{repo.partition('/')[2]:20} MISSING     no clone directly under {', '.join(found['folders'])}" for repo in found["missing"]]
    lines += [f"{repo.partition('/')[2]}: several clones; work done in one is not in the other until it is pushed" for repo in found["several"]]
    for repo, asked in found["pull_requests"].items():
        lines += [f"{repo.partition('/')[2]} #{pr['number']} {pr['title']} [{pr['headRefName']}{', draft' if pr['isDraft'] else ''}]" for pr in asked["open"]]
        lines += [f"{repo.partition('/')[2]}: its pull requests could not be read: {asked['problem']}"] if asked["problem"] else []
    return [*lines, *(f"could not be read: {text}" for text in found["unread"])]


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-sync", help="where the seven projects are cloned here and how each clone stands to GitHub; --forward moves only clean clones that are merely behind and that no program uses")
    parser.add_argument("--in", dest="folders", type=Path, action="append", metavar="FOLDER", help="look for clones directly under it; repeatable (default: beside this repository's own checkout, and In operation/)")
    parser.add_argument("--fetch", action="store_true", help="ask GitHub first; else the answer is as of the last fetch")
    parser.add_argument("--forward", action="store_true", help="fetch, then move the clones that can be moved without losing or disturbing anything")
    parser.add_argument("--prs", action="store_true", help="also the open pull requests")
    parser.add_argument("--json", action="store_true")


def _usual_folders() -> list[Path]:
    from .paths import checkout_root, data_root

    return [Path(listed(checkout_root())[0]["path"]).parent, *(folder for folder in [data_root() / "In operation"] if folder.is_dir())]


def run_cli(args: argparse.Namespace) -> int:
    try:
        found = sync(args.folders or _usual_folders(), ask=args.fetch, move=args.forward, prs=subprocess_runner if args.prs else None)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"suite-sync: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(found, indent=2, ensure_ascii=False) if args.json else "\n".join(lines_of_report(found)))
    wrong = found["unread"] or any(row["state"] == UNREADABLE or row.get("offline") or row.get("failed") for row in found["clones"]) or any(asked["problem"] for asked in found["pull_requests"].values())
    return 2 if wrong else 0

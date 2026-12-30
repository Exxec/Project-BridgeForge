"""`suite-start` and `suite-finish`: go on where the last session stopped, and leave a note the next one can check (ROADMAP-3 120.2).

`suite-finish --next "..."` looks at every worktree that holds work and names its open ends: files not committed, commits that are on this machine only, code
nobody reviewed, a suite that has not run on this code, a stale board, a contract another project reads. Then it writes a handoff to `bridgeforge-state/handoffs/`:
each worktree's branch, commit and the hash of every file not committed, the next step, and the evidence and pending jobs it is given. It is written also with open
ends: an interrupted session needs it most.

`suite-start` reads the newest handoff and compares it with what is there now: AS LEFT, MOVED ON (new commits), CHANGED (files, or another history), IN MAIN, or
GONE. The recorded next step and evidence are quoted as what somebody wrote then: they are no order and no proof. Then: what is under way and what can start
(`roadmap-next`), how many questions wait for the owner, whether a live run could start, how each clone stands, and what the machine has free. With `--github` also
the projects' checks. A part that cannot be read is named and makes the exit code 2; the others are still given.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .file_hash import sha256_file
from .roadmap_next import CAN_START, UNDER_WAY, places_of, plan
from .roadmap_status import DEFAULT_ACTIVE
from .safeio import atomic_write_json
from .worktrees import default_branch, git_of

FOLDER = "handoffs"
AS_LEFT, MOVED_ON, CHANGED, IN_MAIN, GONE, UNREAD = "AS LEFT", "MOVED ON", "CHANGED", "IN MAIN", "GONE", "NOT READ"
CANNOT = (OSError, ValueError, KeyError, subprocess.SubprocessError)
MISSING = "deleted"


class HandoffError(ValueError):
    """A handoff that cannot be used."""


def _loose(folder: Path, names: list[str]) -> dict[str, str]:
    return {name: sha256_file(folder / name) if (folder / name).is_file() else MISSING for name in names}


def capture(tree: dict) -> dict:
    """What the next session compares. A tree that could not be looked at is written down as such, so that it is not taken for clean."""
    row = {"path": tree["path"], "branch": tree["branch"], "head": tree["head"], "items": tree["items"], "problem": tree["problem"], "loose": {}}
    try:
        return {**row, "loose": _loose(Path(tree["path"]), tree["uncommitted"])}
    except OSError as exc:
        return {**row, "problem": f"could not be read: {exc}"}


def open_ends(repo: Path, tree: dict) -> list[str]:
    """What is not finished in one worktree."""
    folder, ends = Path(tree["path"]), [tree["problem"]] if tree["problem"] else []
    if tree["uncommitted"]:
        ends.append(f"{len(tree['uncommitted'])} file(s) not committed")
    if alone := int(git_of(repo, "rev-list", "--count", str(tree["head"]), "--not", "--remotes")):
        ends.append(f"{alone} commit(s) only on this machine")
    if not folder.is_dir() or tree["problem"]:
        return ends
    ends += _unreviewed(repo, tree)
    ends += _downstream(folder, tree["changed"])
    return ends


def _unreviewed(repo: Path, tree: dict) -> list[str]:
    from .suite_review import SAME, judge

    state = judge(Path(tree["path"]), "HEAD")
    changed = set(tree["changed"])
    waiting = [row["path"] for row in state["files"] if row["path"] in changed and row["state"] != SAME and row["area"] != "tests"]
    return [f"not reviewed as it is now: {', '.join(waiting[:4])}{f' and {len(waiting) - 4} more' if len(waiting) > 4 else ''}"] if waiting else []


def _downstream(folder: Path, changed: list[str]) -> list[str]:
    from .suite_graph import BRIDGEFORGE, EDGES
    from .suite_impact import reaches

    return [f"{edge.consumer.partition('/')[2]} uses the {edge.what}, which this changes: {', '.join(edge.tests)}" for edge in EDGES if edge.producer == BRIDGEFORGE and reaches(edge, changed, folder)]


def _here(repo: Path) -> list[str]:
    """What holds for the checkout the session works in: the suite, the board."""
    from .roadmap_board import DEFAULT_BOARD, render
    from .roadmap_status import done_archive, read_raw
    from .test_guard import suite_line

    ends, line = [], suite_line(repo)
    if ", OK (" not in line or "NOT RERUN" in line:
        ends.append(line)
    roadmap, archive = repo / DEFAULT_ACTIVE, done_archive(repo / DEFAULT_ACTIVE)
    board = repo / DEFAULT_BOARD
    if not board.is_file() or read_raw(board) != render(read_raw(roadmap), roadmap, board, read_raw(archive) if archive.is_file() else None):
        ends.append(f"{DEFAULT_BOARD.as_posix()} is stale")
    return ends


def finish(repo: Path, state: Path, next_step: str, evidence: list[str], pending: list[str], now: datetime | None = None) -> dict:
    if not next_step.strip():
        raise HandoffError("say the next step (--next)")
    found = plan(repo, repo / DEFAULT_ACTIVE)
    moment = now or datetime.now(timezone.utc)
    ends: dict[str, list[str]] = {}
    for tree in found["under_way"]:
        try:
            ends[tree["path"]] = open_ends(repo, tree)
        except CANNOT as exc:
            ends[tree["path"]] = [f"could not be looked at: {exc}"]
    try:
        ends[str(repo)] = [*ends.get(str(repo), []), *_here(repo)]
    except CANNOT as exc:
        ends[str(repo)] = [*ends.get(str(repo), []), f"the suite's result or the board could not be read: {exc}"]
    note = {"schema_version": 1, "kind": "handoff", "created": moment.isoformat(timespec="seconds"), "next": next_step.strip(), "evidence": evidence, "pending": pending,
            "trees": [capture(tree) for tree in found["under_way"]], "open_ends": {path: said for path, said in ends.items() if said}}
    path = state / FOLDER / f"{moment.strftime('%Y%m%dT%H%M%SZ')}.json"
    if path.exists():
        raise HandoffError(f"{path} is there already")
    path.parent.mkdir(parents=True, exist_ok=True)
    return {**note, "written": str(atomic_write_json(path, note))}


def newest(state: Path) -> tuple[Path, dict] | None:
    """The newest handoff. One that cannot be read is an error: an older one in its place would be taken for the last word."""
    paths = sorted((state / FOLDER).glob("*.json"))
    if not paths:
        return None
    note = json.loads(paths[-1].read_text(encoding="utf-8"))
    if not isinstance(note, dict) or note.get("schema_version") != 1 or note.get("kind") != "handoff" or not isinstance(note.get("trees"), list) or not isinstance(note.get("next"), str):
        raise HandoffError(f"{paths[-1].name} is no handoff of schema version 1")
    return paths[-1], note


def compare(repo: Path, left: dict, target: str | None) -> dict:
    """One worktree as it was left and as it is."""
    row, folder, head = {"path": left["path"], "branch": left["branch"], "items": left["items"]}, Path(left["path"]), str(left["head"])
    merged = target is not None and _is_in(repo, head, target)
    if not folder.is_dir():
        return {**row, "state": IN_MAIN if merged and not left["loose"] else GONE, "note": "its folder is gone" + ("" if merged else f"; its last commit was {head[:12]}")}
    try:
        now = git_of(folder, "rev-parse", "HEAD").strip()
        loose = [entry[3:] for entry in git_of(folder, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0") if entry] if not left["problem"] else []
        files = _loose(folder, loose)
        differ = sorted(name for name in files.keys() | left["loose"].keys() if files.get(name) != left["loose"].get(name))
        ahead = int(git_of(folder, "rev-list", "--count", f"{head}..{now}")) if now != head else 0
        behind = int(git_of(folder, "rev-list", "--count", f"{now}..{head}")) if now != head else 0
    except CANNOT as exc:
        return {**row, "state": UNREAD, "note": str(exc)}
    said = [f"{ahead} new commit(s)" if ahead else "", f"{behind} commit(s) of then are not in it" if behind else "", f"file(s) differ: {', '.join(differ[:5])}{' ...' if len(differ) > 5 else ''}" if differ else "", str(left["problem"] or "")]
    state = UNREAD if left["problem"] else CHANGED if behind or differ and not ahead else MOVED_ON if ahead else IN_MAIN if merged else AS_LEFT
    return {**row, "state": state, "note": "; ".join(filter(None, said))}


def _is_in(repo: Path, commit: str, target: str) -> bool:
    try:
        git_of(repo, "merge-base", "--is-ancestor", commit, target)
    except ValueError:  # it is not, or git does not know the commit: then nothing says it is merged
        return False
    return True


def _handoff_lines(repo: Path, state: Path) -> list[str]:
    found = newest(state)
    if found is None:
        return ["No handoff was left (`suite-finish` writes one)."]
    path, note = found
    target = default_branch(repo)
    rows = [compare(repo, left, target) for left in note["trees"]]
    lines = [f"Handoff of {note.get('created')} ({path.name}). What was written then, to be checked and not to be followed blindly:", f"  next: {note['next']}"]
    lines += [f"  evidence: {text}" for text in note.get("evidence", [])] + [f"  pending: {text}" for text in note.get("pending", [])]
    return lines + [f"  {row['state']:9} {', '.join(row['items']) or 'no item'}: {row['path']} [{row['branch'] or 'detached'}]{': ' + row['note'] if row['note'] else ''}" for row in rows]


def _roadmap_lines(repo: Path) -> list[str]:
    found = plan(repo, repo / DEFAULT_ACTIVE)
    free = [item for item in found["items"].values() if item["place"] == CAN_START]
    busy = [item["id"] for item in found["items"].values() if item["place"] == UNDER_WAY]
    lines = [f"Roadmap: {len(busy)} item(s) under way ({', '.join(busy) or 'none'}), {len(free)} can start: {', '.join(item['id'] for item in free[:8])}{' ...' if len(free) > 8 else ''} (`roadmap-next`)"]
    return lines + [f"  {name} is changed in {len(places)} worktrees" for name, places in places_of(found["overlaps"]).items()]


def _owner_lines(repo: Path, state: Path) -> list[str]:
    from .owner_inbox import collect, waiting
    from .paths import ops_dir

    found = collect(state, ops_dir(), repo / DEFAULT_ACTIVE)
    return [f"Owner: {waiting(found)} question(s) wait (`owner-inbox`)", *(f"  not in that number: {text}" for text in found["unreadable"][:5])]


def _live_lines() -> list[str]:
    from .live.idle_gate import HOLD_NAME, game_running, queue_at_work, quiet_seconds
    from .live.pause import machine_dir, paused

    stopped, quiet = paused(), quiet_seconds()
    said = [f"paused: {stopped.get('reason')}" if stopped else "", "held (`live hold off` ends it)" if (machine_dir() / HOLD_NAME).exists() else "", "a queue is at work" if queue_at_work() else "",
            "a game or another Java program runs" if game_running() else "", "Windows does not say when it was last used" if quiet is None else f"untouched for {quiet / 60:.0f} min"]
    return [f"Live runs: {'; '.join(filter(None, said))}"]


def _clone_lines() -> list[str]:
    from .suite_sync import CURRENT, _usual_folders, sync

    found = sync(_usual_folders())
    away = [f"{row['repo'].partition('/')[2]} {row['state']}{f' by {row['behind']}' if row['behind'] else ''}" for row in found["clones"] if row["state"] != CURRENT or row["changed"] or row["new"]]
    return [f"Clones, as last fetched: {', '.join(away) or 'all current'}{'; not here: ' + ', '.join(repo.partition('/')[2] for repo in found['missing']) if found['missing'] else ''} (`suite-sync --fetch`)"]


def _machine_lines(state: Path) -> list[str]:
    import psutil

    place = next(folder for folder in (state, *state.parents) if folder.is_dir())
    return [f"This machine: {os.cpu_count()} processors, {psutil.cpu_percent(0.5):.0f}% busy; {psutil.virtual_memory().available / 2**30:.0f} GB memory and {shutil.disk_usage(place).free / 2**30:.0f} GB disk free"]


def _github_lines(repo: Path) -> list[str]:
    from .morning_report import _ask_github, _health_line

    return [_health_line(_ask_github(repo / DEFAULT_ACTIVE))]


def start(repo: Path, state: Path, github: bool = False) -> tuple[list[str], list[str]]:
    """(the page, the parts that could not be read)."""
    parts: list[tuple[str, Callable[[], list[str]]]] = [("the handoff", lambda: _handoff_lines(repo, state)), ("the roadmap", lambda: _roadmap_lines(repo)), ("the owner's questions", lambda: _owner_lines(repo, state)),
                                                       ("the live runs", _live_lines), ("the clones", _clone_lines), ("the machine", lambda: _machine_lines(state))]
    if github:
        parts.append(("GitHub", lambda: _github_lines(repo)))
    lines: list[str] = []
    unread: list[str] = []
    for name, read in parts:
        try:
            lines += read()
        except CANNOT as exc:
            unread.append(f"{name} could not be read: {exc}")
    return lines, unread


def add_parser(subcommands) -> None:
    begin = subcommands.add_parser("suite-start", help="where the last session stopped and whether it is still so, what is under way, what can start, what waits for the owner, and what this machine has free; it changes nothing")
    begin.add_argument("--github", action="store_true", help="also ask GitHub for the projects' checks")
    end = subcommands.add_parser("suite-finish", help="name the open ends of every worktree that holds work, and write a handoff the next suite-start compares; exit 1 when there are open ends")
    end.add_argument("--next", required=True, metavar="TEXT", help="the next step")
    end.add_argument("--evidence", action="append", default=[], metavar="TEXT", help="what was seen to work: a test run, a pull request, a live run; repeatable")
    end.add_argument("--pending", action="append", default=[], metavar="TEXT", help="a job still running or a question still open; repeatable")
    for one in (begin, end):
        one.add_argument("--repo", type=Path, help="a checkout of the repository (default: this one)")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import checkout_root, state_dir

    repo, state = (args.repo or checkout_root()).resolve(), state_dir()
    if args.command == "suite-start":
        lines, unread = start(repo, state, args.github)
        print("\n".join([*lines, *unread]))
        return 2 if unread else 0
    try:
        note = finish(repo, state, args.next, args.evidence, args.pending)
    except CANNOT as exc:
        print(f"suite-finish: {exc}", file=sys.stderr)
        return 2
    for path, ends in note["open_ends"].items():
        print("\n".join([path, *(f"  {end}" for end in ends)]))
    print(f"written: {note['written']}")
    return 1 if note["open_ends"] else 0

"""`suite-start` and `suite-finish`: go on where the last session stopped, and leave a note the next one can check (ROADMAP-3 120.2).

`suite-finish --next "..."` looks at every worktree that holds work and names its open ends: files not committed, commits that are on this machine only, code
nobody reviewed or with a finding still open, a suite that has not run on this commit, a stale board; and a branch that has no folder and was not pushed. What another
project reads of the changed files is listed to be looked at. Then it writes a handoff to `bridgeforge-state/handoffs/`:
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
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from .file_hash import sha256_file
from .paths import DATA_ROOT_ENV, OPS_DIR_NAME, STATE_DIR_NAME, checkout_root, data_root
from .roadmap_next import CAN_START, UNDER_WAY, places_of, plan
from .roadmap_status import DEFAULT_ACTIVE
from .safeio import atomic_write_json
from .worktrees import default_branch, git_of, listed

FOLDER = "handoffs"
ROADMAP = "the roadmap"
CODE = (".py", ".java", ".ps1", ".sh")
TREE_FIELDS = {"path", "branch", "head", "items", "commits", "primary", "problem", "loose"}
AS_LEFT, MOVED_ON, CHANGED, IN_MAIN, GONE, UNREAD = "AS LEFT", "MOVED ON", "CHANGED", "IN MAIN", "GONE", "NOT READ"
CANNOT = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)  # a damaged note is any of these
MISSING, A_FOLDER = "deleted", "a folder"


class HandoffError(ValueError):
    """A handoff that cannot be used."""


def _loose(folder: Path, names: list[str]) -> dict[str, str]:
    return {name: sha256_file(folder / name) if (folder / name).is_file() else A_FOLDER if (folder / name).is_dir() else MISSING for name in names}


def _status(folder: Path, primary: bool) -> list[str]:
    """The files not committed. In the main checkout the data folders lie too, so a new folder is named there and not each file in it."""
    return [entry[3:] for entry in git_of(folder, "status", "--porcelain", "-z", "--no-renames", f"--untracked-files={'normal' if primary else 'all'}").split("\0") if entry]


def home_of(repo: Path) -> Path:
    """Where the data folders are: the named one, else the repository's main checkout. A worktree's own state folder is seen by no other session."""
    return data_root() if os.environ.get(DATA_ROOT_ENV, "").strip() else Path(listed(repo)[0]["path"])


def work_here(repo: Path) -> tuple[list[dict], list[dict], list[str]]:
    """(every worktree that holds work, the main checkout always; branches without a folder; what could not be found out)."""
    problems: list[str] = []
    try:
        found = plan(repo, repo / DEFAULT_ACTIVE)
        trees, branches = found["under_way"], found["branches"]
    except CANNOT as exc:  # a roadmap left half edited is a reason to write a handoff, not to have none
        problems.append(f"the roadmap could not be read, so no item is named: {exc}")
        trees, branches = [], []
    seen = {tree["path"]: tree for tree in trees}
    rows = []
    for tree in listed(repo):
        row = {"items": [], "commits": 0, "changed": [], "uncommitted": [], "problem": "its folder is gone" if tree["gone"] else None, **{key: tree[key] for key in ("path", "branch", "head")}, **seen.get(tree["path"], {}), "primary": tree["primary"]}
        if tree["primary"] or problems and not tree["gone"]:
            try:
                loose = _status(Path(tree["path"]), tree["primary"])
                row.update(uncommitted=loose, changed=sorted({*row["changed"], *loose}), problem=None)
            except CANNOT as exc:
                row["problem"] = f"could not be looked at: {exc}"
        if tree["primary"] or tree["path"] in seen or problems and (row["uncommitted"] or row["problem"]):
            rows.append(row)
    return rows, branches, problems


def capture(tree: dict) -> dict:
    """What the next session compares. A tree that could not be looked at is written down as such, so that it is not taken for clean."""
    row = {"path": tree["path"], "branch": tree["branch"], "head": tree["head"], "items": tree["items"], "commits": tree["commits"], "primary": tree["primary"], "problem": tree["problem"], "loose": {}}
    try:
        return {**row, "loose": _loose(Path(tree["path"]), tree["uncommitted"])}
    except OSError as exc:
        return {**row, "problem": f"could not be read: {exc}"}


def _only_here(repo: Path, head: str) -> list[str]:
    alone = int(git_of(repo, "rev-list", "--count", head, "--not", "--remotes"))
    return [f"{alone} commit(s) only on this machine"] if alone else []


def open_ends(repo: Path, tree: dict, trees: list[dict]) -> list[str]:
    """What is not finished in one worktree."""
    ends = [tree["problem"]] if tree["problem"] else []
    if tree["uncommitted"]:
        ends.append(f"{len(tree['uncommitted'])} file(s) not committed")
    ends += _only_here(repo, str(tree["head"]))
    if tree["problem"] or not any(name.endswith(CODE) for name in tree["changed"]):
        return ends
    return [*ends, *_suite(tree, trees), *_unreviewed(tree)]


def _suite(tree: dict, trees: list[dict]) -> list[str]:
    """The suite may have run on the same commit in another worktree; here it must have run on the files as they are."""
    from .test_guard import suite_line

    lines = [suite_line(Path(other["path"])) for other in [tree, *(other for other in trees if other is not tree and other["head"] == tree["head"] and not other["problem"] and not tree["uncommitted"])]]
    return [] if any(", OK (" in line and "NOT RERUN" not in line for line in lines) else [lines[0]]


def _unreviewed(tree: dict) -> list[str]:
    from .suite_review import OPEN, SAME, UNVERIFIED, judge

    state = judge(Path(tree["path"]), "HEAD")
    changed = set(tree["changed"])
    waiting = [row["path"] for row in state["files"] if row["path"] in changed and row["state"] != SAME and row["area"] != "tests"]
    found = [f"finding {finding['id']} of {finding['review']} is {finding['status']}: {finding['file']}: {finding['fault']}" for finding in state["findings"] if finding["file"] in changed and finding["status"] in (UNVERIFIED, OPEN)]
    return [*([f"not reviewed as it is now: {', '.join(waiting[:4])}{f' and {len(waiting) - 4} more' if len(waiting) > 4 else ''}"] if waiting else []), *found]


def _downstream(folder: Path, changed: list[str]) -> list[str]:
    from .suite_graph import BRIDGEFORGE, EDGES
    from .suite_impact import reaches

    return [f"{edge.consumer.partition('/')[2]} uses the {edge.what}, which this changes: {', '.join(edge.tests)}" for edge in EDGES if edge.producer == BRIDGEFORGE and reaches(edge, changed, folder)]


def _board(repo: Path) -> list[str]:
    from .roadmap_board import DEFAULT_BOARD, render
    from .roadmap_status import done_archive, read_raw

    roadmap, archive, board = repo / DEFAULT_ACTIVE, done_archive(repo / DEFAULT_ACTIVE), repo / DEFAULT_BOARD
    fresh = board.is_file() and read_raw(board) == render(read_raw(roadmap), roadmap, board, read_raw(archive) if archive.is_file() else None)
    return [] if fresh else [f"{DEFAULT_BOARD.as_posix()} is stale"]


def _asked(question: Callable[[], list[str]]) -> list[str]:
    try:
        return question()
    except CANNOT as exc:
        return [f"could not be looked at: {type(exc).__name__}: {exc}"]


def _one_line(text: str) -> str:
    """A line break in a note must not make a second line that looks like the page's own."""
    return " ".join(str(text).split())


def finish(repo: Path, state: Path, next_step: str, evidence: list[str], pending: list[str], now: datetime | None = None, known: list[dict] | None = None) -> dict:
    if not next_step.strip():
        raise HandoffError("say the next step (--next)")
    trees, branches, problems = work_here(repo)
    moment = now or datetime.now(timezone.utc)
    ends = {tree["path"]: _asked(partial(open_ends, repo, tree, trees)) for tree in trees}
    ends[ROADMAP] = [*problems, *_asked(partial(_board, repo))]
    ends |= {f"branch {branch['branch']} ({', '.join(branch['items'])}), no folder": _asked(partial(_only_here, repo, str(branch["head"]))) for branch in branches}
    readers = sorted({said for tree in trees if not tree["problem"] for said in _asked(partial(_downstream, Path(tree["path"]), tree["changed"]))})
    note = {"schema_version": 1, "kind": "handoff", "created": moment.isoformat(timespec="seconds"), "next": _one_line(next_step), "evidence": list(map(_one_line, evidence)), "pending": list(map(_one_line, pending)), "known": known or [],
            "trees": [capture(tree) for tree in trees], "open_ends": {place: said for place, said in ends.items() if said}, "readers": readers}
    path = state / FOLDER / f"{moment.strftime('%Y%m%dT%H%M%SZ')}.json"
    if path.exists():
        raise HandoffError(f"{path} is there already")
    path.parent.mkdir(parents=True, exist_ok=True)
    return {**note, "written": str(atomic_write_json(path, note))}


def _is_note(note: object) -> bool:
    texts = lambda value: isinstance(value, list) and all(isinstance(text, str) for text in value)  # noqa: E731
    return (isinstance(note, dict) and note.get("schema_version") == 1 and note.get("kind") == "handoff" and isinstance(note.get("next"), str) and texts(note.get("evidence")) and texts(note.get("pending"))
            and isinstance(note.get("known", []), list) and all(isinstance(one, dict) and isinstance(one.get("id"), str) and isinstance(one.get("hash"), str) for one in note.get("known", []))
            and isinstance(note.get("trees"), list) and all(isinstance(tree, dict) and TREE_FIELDS <= tree.keys() and isinstance(tree["loose"], dict) and texts(tree["items"]) for tree in note["trees"]))


def newest(state: Path) -> tuple[Path, dict] | None:
    """The newest handoff. One that cannot be read is an error: an older one in its place would be taken for the last word."""
    paths = sorted((state / FOLDER).glob("*.json"))
    if not paths:
        return None
    note = json.loads(paths[-1].read_text(encoding="utf-8"))
    if not _is_note(note):
        raise HandoffError(f"{paths[-1].name} is no handoff of schema version 1")
    return paths[-1], note


def compare(repo: Path, left: dict, target: str | None) -> dict:
    """One worktree as it was left and as it is. IN MAIN is said only of work that was all committed: a file that was not is in no branch."""
    row, folder, head = {"path": left["path"], "branch": left["branch"], "items": left["items"]}, Path(left["path"]), str(left["head"])
    merged = bool(left["commits"]) and not left["loose"] and not left["problem"] and target is not None and _is_in(repo, head, target)
    if not folder.is_dir():
        lost = [f"its last commit was {head[:12]}", f"{len(left['loose'])} file(s) were not committed" if left["loose"] else "", str(left["problem"] or "")]
        return {**row, "state": IN_MAIN if merged else GONE, "note": "; ".join(filter(None, ["its folder is gone", *([] if merged else lost)]))}
    if left["problem"]:
        return {**row, "state": UNREAD, "note": f"nothing to compare with, it was written down as: {left['problem']}"}
    try:
        now = git_of(folder, "rev-parse", "HEAD").strip()
        files = _loose(folder, _status(folder, left["primary"]))
        differ = sorted(name for name in files.keys() | left["loose"].keys() if files.get(name) != left["loose"].get(name))
        ahead = int(git_of(folder, "rev-list", "--count", f"{head}..{now}")) if now != head else 0
        behind = int(git_of(folder, "rev-list", "--count", f"{now}..{head}")) if now != head else 0
    except CANNOT as exc:
        return {**row, "state": UNREAD, "note": f"could not be looked at: {exc}", "failed": True}
    said = [f"{ahead} new commit(s)" if ahead else "", f"{behind} commit(s) of then are not in it" if behind else "", f"file(s) differ: {', '.join(differ[:5])}{' ...' if len(differ) > 5 else ''}" if differ else "",
            f"{len(files)} file(s) not committed" if files else ""]
    state = CHANGED if behind or differ and not ahead else MOVED_ON if ahead else IN_MAIN if merged and not files else AS_LEFT
    return {**row, "state": state, "note": "; ".join(filter(None, said))}


def _is_in(repo: Path, commit: str, target: str) -> bool:
    try:
        git_of(repo, "merge-base", "--is-ancestor", commit, target)
    except ValueError:  # it is not, or git does not know the commit: then nothing says it is merged
        return False
    return True


def _known_lines(repo: Path, known: list[dict], unread: list[str]) -> list[str]:
    """The records a handoff named, as they are now: a proof that no longer holds must not be followed because it held then."""
    if not known:
        return []
    from .knowledge import compared, records, target_build

    try:
        rows = records(repo, target_build(repo))
    except CANNOT as exc:
        unread.append(f"the records the handoff names could not be read: {exc}")
        return []
    return [f"  known: {_one_line(compared(rows, one))}" for one in known]


def _handoff_lines(repo: Path, state: Path, unread: list[str]) -> list[str]:
    found = newest(state)
    if found is None:
        return ["No handoff was left (`suite-finish` writes one)."]
    path, note = found
    target = default_branch(repo)
    rows = [compare(repo, left, target) for left in note["trees"]]
    unread += [f"{row['path']} {row['note']}" for row in rows if row.get("failed")]
    lines = [f"Handoff of {_one_line(note.get('created', ''))} ({path.name}). What was written then, to be checked and not to be followed blindly:", f"  next: {_one_line(note['next'])}"]
    lines += [f"  evidence: {_one_line(text)}" for text in note["evidence"]] + [f"  pending: {_one_line(text)}" for text in note["pending"]]
    lines += _known_lines(repo, note.get("known", []), unread)
    return lines + [f"  {row['state']:9} {', '.join(row['items']) or 'no item'}: {row['path']} [{row['branch'] or 'detached'}]{': ' + row['note'] if row['note'] else ''}" for row in rows]


def _roadmap_lines(repo: Path, unread: list[str]) -> list[str]:
    found = plan(repo, repo / DEFAULT_ACTIVE)
    unread += [f"{tree['path']} {tree['problem']}" for tree in found["under_way"] if (tree["problem"] or "").startswith("could not be")]
    free = [item for item in found["items"].values() if item["place"] == CAN_START]
    busy = [item["id"] for item in found["items"].values() if item["place"] == UNDER_WAY]
    lines = [f"Roadmap: {len(busy)} item(s) under way ({', '.join(busy) or 'none'}), {len(free)} can start: {', '.join(item['id'] for item in free[:8])}{' ...' if len(free) > 8 else ''} (`roadmap-next`)"]
    lines += [f"  {', '.join(branch['items'])}: in branch {branch['branch']}, which has no folder here" for branch in found["branches"]]
    return lines + [f"  {name} is changed in {len(places)} worktrees" for name, places in places_of(found["overlaps"]).items()]


def _owner_lines(repo: Path, home: Path) -> list[str]:
    from .owner_inbox import collect, waiting

    found = collect(home / STATE_DIR_NAME, home / OPS_DIR_NAME, repo / DEFAULT_ACTIVE)
    return [f"Owner: {waiting(found)} question(s) wait (`owner-inbox`)", *(f"  not in that number: {text}" for text in found["unreadable"][:5])]


def _live_lines() -> list[str]:
    from .live.idle_gate import HOLD_NAME, game_running, queue_at_work, quiet_seconds
    from .live.pause import machine_dir, paused

    stopped, quiet = paused(), quiet_seconds()
    said = [f"paused: {stopped.get('reason')}" if stopped else "", "held (`live hold off` ends it)" if (machine_dir() / HOLD_NAME).exists() else "", "a queue is at work" if queue_at_work() else "",
            "a game or another Java program runs" if game_running() else "", "Windows does not say when it was last used" if quiet is None else f"untouched for {quiet / 60:.0f} min"]
    return [f"Live runs: {'; '.join(filter(None, said))}"]


def _clone_lines(unread: list[str]) -> list[str]:
    from .suite_sync import CURRENT, UNREADABLE, _usual_folders, sync

    found = sync(_usual_folders())
    unread += [*found["unread"], *(f"{row['path']}: {row['note']}" for row in found["clones"] if row["state"] == UNREADABLE)]
    away = [f"{row['repo'].partition('/')[2]} {row['state']}{f' by {row['behind']}' if row['behind'] else ''}" for row in found["clones"] if row["state"] != CURRENT or row["changed"] or row["new"]]
    return [f"Clones, as last fetched: {', '.join(away) or 'all current'}{'; not here: ' + ', '.join(repo.partition('/')[2] for repo in found['missing']) if found['missing'] else ''} (`suite-sync --fetch`)"]


def _machine_lines(repo: Path, home: Path, unread: list[str]) -> list[str]:
    import psutil

    from .live.pause import machine_dir
    from .machine_ready import free_gb, look

    found = look(repo, home, machine_dir(), trees=False)
    unread += found.pop("unread")
    return [f"This machine: {os.cpu_count()} processors, {psutil.cpu_percent(0.5):.0f}% busy; {psutil.virtual_memory().available / 2**30:.0f} GB memory and {free_gb(home):.0f} GB disk free",
            *(f"  {part}: {text}" for part, texts in found.items() for text in texts)]


def _github_lines(repo: Path, unread: list[str]) -> list[str]:
    from .morning_report import _ask_github, _health_line

    checks = _ask_github(repo / DEFAULT_ACTIVE)
    other = [(one["state"], _one_line(f"GitHub: {one['repo']}: {one['state']}" + (f" ({one['why']})" if one.get("why") else ""))) for one in checks["repos"] if one["state"] != "HEALTHY"]
    unread += [line for state, line in other if state == "UNREADABLE"]
    unread += [_one_line(f"GitHub: {what}: {said}") for what, said in (("the roadmap", checks["roadmap"].get("error")), ("the target", checks.get("target_problem"))) if said]
    return [f"GitHub: {_health_line(checks)}", *(line for state, line in other if state != "UNREADABLE"), *(_one_line(f"GitHub: roadmap: {said}") for said in checks["roadmap"]["disagree"])]


def _maintenance_lines(home: Path) -> list[str]:
    """The approved jobs that are due: nothing starts them by itself."""
    from datetime import datetime

    from . import maintenance

    book, now = maintenance.Book(home), datetime.now()
    due = [job for job in maintenance.CALENDAR if job.when in maintenance.EVERY and book.is_approved(job) and maintenance.due_at(book, job, now) <= now]
    return [f"Due: `bridgeforge maintenance run --only {job.id}`: {job.why} ({job.minutes} min{', at night only' if job.night else ''})." for job in due]


def start(repo: Path, home: Path, github: bool = False) -> tuple[list[str], list[str]]:
    """(the page, the parts that could not be read)."""
    lines: list[str] = []
    unread: list[str] = []
    parts: list[tuple[str, Callable[[], list[str]]]] = [
        ("the handoff", lambda: _handoff_lines(repo, home / STATE_DIR_NAME, unread)), ("the roadmap", lambda: _roadmap_lines(repo, unread)), ("the owner's questions", lambda: _owner_lines(repo, home)),
        ("the live runs", lambda: _live_lines()), ("the clones", lambda: _clone_lines(unread)), ("the machine", lambda: _machine_lines(repo, home, unread)), ("the maintenance calendar", lambda: _maintenance_lines(home))]
    if github:
        parts.append(("GitHub", lambda: _github_lines(repo, unread)))
    for name, read in parts:
        try:
            lines += read()
        except CANNOT as exc:
            unread.append(f"{name} could not be read: {type(exc).__name__}: {exc}")
    return lines, list(dict.fromkeys(unread))


def add_parser(subcommands) -> None:
    begin = subcommands.add_parser("suite-start", help="where the last session stopped and whether it is still so, what is under way, what can start, what waits for the owner, and what this machine has free; it changes nothing")
    begin.add_argument("--github", action="store_true", help="also ask GitHub for the projects' checks")
    end = subcommands.add_parser("suite-finish", help="name the open ends of every worktree that holds work, and write a handoff the next suite-start compares; exit 1 when there are open ends")
    end.add_argument("--next", required=True, metavar="TEXT", help="the next step")
    end.add_argument("--evidence", action="append", default=[], metavar="TEXT", help="what was seen to work: a test run, a pull request, a live run; repeatable")
    end.add_argument("--pending", action="append", default=[], metavar="TEXT", help="a job still running or a question still open; repeatable")
    end.add_argument("--known", action="append", default=[], metavar="ID", help="a record the work rests on, as `knowledge` names it (F-..., RC8-57); suite-start says whether it still holds; repeatable")
    for one in (begin, end):
        one.add_argument("--repo", type=Path, help="a checkout of the repository (default: this one)")


def _named(repo: Path, names: list[str]) -> tuple[list[dict], list[str]]:
    """The records to keep, and how each stands: what is not proved goes into the handoff too, but not without a word."""
    if not names:
        return [], []
    from .knowledge import compared, named, records, target_build

    rows = records(repo, target_build(repo))
    known = [{"id": row["id"], "hash": row["hash"]} for row in (named(rows, name) for name in names)]
    return known, [f"known: {_one_line(compared(rows, one))}" for one in known]


def run_cli(args: argparse.Namespace) -> int:
    repo = (args.repo or checkout_root()).resolve()
    try:
        home = home_of(repo)
    except CANNOT as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 2
    if args.command == "suite-start":
        lines, unread = start(repo, home, args.github)
        print("\n".join([*lines, *unread]))
        return 2 if unread else 0
    try:
        known, said = _named(repo, args.known)
        note = finish(repo, home / STATE_DIR_NAME, args.next, args.evidence, args.pending, known=known)
    except CANNOT as exc:
        print(f"suite-finish: {exc}", file=sys.stderr)
        return 2
    for path, ends in note["open_ends"].items():
        print("\n".join([path, *(f"  {end}" for end in ends)]))
    print("\n".join([*said, *(f"To be looked at: {said}" for said in note["readers"]), f"written: {note['written']}"]))
    return 1 if note["open_ends"] else 0

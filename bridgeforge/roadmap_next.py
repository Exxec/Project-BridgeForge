"""`roadmap-next`: what can be started now, what waits and for what, and what is already under way (ROADMAP-3 122.1).

It reads three things that knew nothing of each other: the roadmap's Status lines, the roadmap items each open item names in its own task, and
this repository's worktrees with what is changed in them. From these it says, for every open item, one of:

- UNDER WAY: a worktree was taken for it, or a branch or a commit that is not in the main branch names it. This is where to go on;
- CAN START: open, nothing it names is unfinished, and nobody has it;
- WAITS FOR ITEMS: its task names items that are not finished;
- WAITS: for the owner, a live run or a pull request, as its Status says.

That an item is named is not proof that it is needed first: the line says which, and a person decides. A task that speaks of the owner or of
approval is marked, because a green light here is none for that. Two worktrees that change the same file are named before they conflict.
`roadmap-next ITEM` gives one item's task, what it names, and for work under way the changed files and the tests that cover them. Nothing is taken, changed
or started: `worktree take ITEM --by WHO` does that.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from .merge_train import CHANGELOG, GENERATED_FILES, select_test_modules
from .paths import checkout_root
from .roadmap_board import _titled_ids
from .roadmap_status import DEFAULT_ACTIVE, FINISHED, analyse, done_archive, id_sort_key, lines_of, read_raw
from .worktrees import GIT_WORKERS, default_branch, git_of, listed, owner_of

UNDER_WAY, CAN_START, WAITS_FOR_ITEMS, WAITS = "UNDER WAY", "CAN START", "WAITS FOR ITEMS", "WAITS"
AT_ONCE = 4  # 110.6: two to four coding agents beside each other, until that item has measured it
SHARED = {CHANGELOG, *GENERATED_FILES, DEFAULT_ACTIVE.as_posix()}  # every item writes its own lines there, or they are made anew
_DOTTED = re.compile(r"(?<![\w.#-])(\d{2,3}\.(?:\d+|G\d+))(?![\w]|\.\d)")
_WHOLE = re.compile(r"(?<![\w.#-])([1-9]\d\d)(?![\w%-]|\.\d)")  # below 100 a bare number is mostly just a number
_REPORT = re.compile(r"^\s+(?:(?:Built|First part|Part \w+|Trial|Independent review|Done)\b|Open:|Status:)|^  \*\*(?:Built|Done)")
_GATE = re.compile(r"\b(?:owner(?!-)|approv\w*|permission|paid|licen[cs]e)\b", re.IGNORECASE)
_IN_BRANCH = re.compile(r"(?<!\d)(\d{2,3})[-.](\d{1,2}|g\d+)(?!\d)", re.IGNORECASE)


def task_of(lines: list[str]) -> str:
    """What the item asks for: its lines up to the first one that reports what was built."""
    kept = [lines[0]]
    for line in lines[1:]:
        if _REPORT.match(line):
            break
        kept.append(line)
    return " ".join(line.strip() for line in kept)


def named_in(task: str, own: str, known: Iterable[str]) -> list[str]:
    ids = {*_DOTTED.findall(task), *_WHOLE.findall(task)} & set(known) - {own, own.partition(".")[0]}
    return sorted(ids, key=id_sort_key)


def read_items(roadmap: Path) -> dict[str, dict]:
    """{id: {"title", "state", "detail", "task", "names": unfinished ones it names, "gate"}} of the items that carry a Status."""
    text = read_raw(roadmap)
    found, lines = analyse(text), lines_of(text)
    if found["errors"]:
        raise ValueError("fix the roadmap first (`roadmap-lint`): " + "; ".join(f"line {error['line']}: {error['error']}" for error in found["errors"]))
    states = {item_id: status["state"] for item_id, status in found["statuses"].items()}
    for item in found["items"]:
        if item.has_subs:
            below = [states.get(sub.id) for sub in found["items"] if sub.kind == "sub" and sub.parent == item.id]
            states[item.id] = "DONE" if below and all(state in FINISHED for state in below) else "OPEN"
        elif item.kind == "pointer":
            states[item.id] = "DONE"
    archive = done_archive(roadmap)
    if archive.is_file():
        states = {**dict.fromkeys((item.id for item in analyse(read_raw(archive))["items"]), "DONE"), **states}
    rows = {}
    for item in found["items"]:
        status = found["statuses"].get(item.id)
        if item.statusable and status:
            task = task_of(lines[item.index:item.end])
            rows[item.id] = {"id": item.id, "title": item.title, "state": status["state"], "detail": status["detail"], "line": item.line, "task": task,
                             "names": [name for name in named_in(task, item.id, states) if states[name] not in FINISHED], "gate": bool(_GATE.search(task))}
    return rows


def items_of(tree: dict, owner: dict | None, subjects: list[str], known: Iterable[str]) -> list[str]:
    """The roadmap items a worktree works on: what it was taken for, what its branch is called, and what its own commits say."""
    said = {str((owner or {}).get("item"))} | {f"{top}.{sub.upper() if sub[0] in 'gG' else sub}" for top, sub in _IN_BRANCH.findall(tree["branch"] or "")}
    for subject in subjects:
        said |= set(_titled_ids(subject))
    return sorted(said & set(known), key=id_sort_key)


def _look(tree: dict, target: str | None, known: Iterable[str]) -> dict:
    folder = Path(tree["path"])
    row = {"path": tree["path"], "branch": tree["branch"], "head": tree["head"], "by": None, "items": [], "commits": 0, "changed": [], "uncommitted": [], "problem": None}
    try:
        owner = owner_of(folder)
        loose = [entry[3:] for entry in git_of(folder, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0") if entry]
        subjects = git_of(folder, "log", "--no-merges", "--format=%s", f"{target}..HEAD").splitlines() if target else []
        done = [name for name in git_of(folder, "diff", "--name-only", "--no-renames", "-z", f"{target}...HEAD").split("\0") if name] if target else []
        row.update(by=(owner or {}).get("by"), items=items_of(tree, owner, subjects, known), commits=len(subjects), changed=sorted({*loose, *done}), uncommitted=loose)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        row["problem"] = f"could not be looked at: {exc}"
    return row


def under_way(repo: Path, known: Iterable[str]) -> list[dict]:
    """The worktrees that hold work: commits or files the main branch does not have, or somebody's name."""
    target, trees = default_branch(repo), [tree for tree in listed(repo) if not tree["gone"] and not tree["primary"]]
    with ThreadPoolExecutor(GIT_WORKERS) as pool:
        rows = list(pool.map(lambda tree: _look(tree, target, known), trees))
    return [row for row in rows if row["commits"] or row["uncommitted"] or row["by"] or row["problem"]]


def overlaps(repo: Path, trees: list[dict]) -> list[dict]:
    """Two worktrees that change the same file. Of a branch and one built on it, only what is not committed below can still collide."""
    found = []
    for one, two in combinations([tree for tree in trees if tree["changed"]], 2):
        sides = {tree["path"]: set(tree["changed"]) for tree in (one, two)}
        for below, above in ((one, two), (two, one)):
            if below["head"] == above["head"] or _is_in(repo, below["head"], above["head"]):
                sides[below["path"]] = set(below["uncommitted"])
        both = sorted((sides[one["path"]] & sides[two["path"]]) - SHARED)
        if both:
            found.append({"trees": [one["path"], two["path"]], "files": both})
    return found


def places_of(clashes: list[dict]) -> dict[str, list[str]]:
    """{file: the worktrees that change it, which do not hold each other's change}."""
    places: dict[str, set[str]] = {}
    for clash in clashes:
        for name in clash["files"]:
            places.setdefault(name, set()).update(clash["trees"])
    return {name: sorted(places[name]) for name in sorted(places)}


def _is_in(repo: Path, commit: str, other: str) -> bool:
    try:
        git_of(repo, "merge-base", "--is-ancestor", commit, other)
    except ValueError:  # it is not; a commit git cannot find ends here too, and then one overlap too many is named
        return False
    return True


def plan(repo: Path, roadmap: Path) -> dict:
    items = read_items(roadmap)
    trees = under_way(repo, items)
    busy = {item_id for tree in trees for item_id in tree["items"]}
    for item in items.values():
        open_ones = item["state"] == "OPEN"
        item["place"] = None if item["state"] in FINISHED else UNDER_WAY if item["id"] in busy and item["state"] != "PARKED" else WAITS if not open_ones else WAITS_FOR_ITEMS if item["names"] else CAN_START
    return {"schema_version": 1, "mode": "ROADMAP_NEXT", "roadmap": str(roadmap), "items": items, "under_way": trees, "overlaps": overlaps(repo, trees), "at_once": AT_ONCE}


def lines_all(found: dict) -> list[str]:
    def of(place: str) -> list[dict]:
        return [item for item in found["items"].values() if item["place"] == place]

    trees = found["under_way"]
    lines = [f"{UNDER_WAY}: {len(trees)} worktree(s)"]
    for tree in trees:
        said = tree["problem"] or f"{tree['commits']} commit(s), {len(tree['uncommitted'])} file(s) not committed"
        lines.append(f"  {', '.join(tree['items']) or 'no item named'}: {tree['path']} [{tree['branch'] or 'detached'}{', ' + tree['by'] if tree['by'] else ''}] {said}")
    lines += [f"  {name} is changed in {', '.join(places)}" for name, places in places_of(found["overlaps"]).items()]
    lines += ["", f"{CAN_START}: {len(of(CAN_START))} item(s); no more than {found['at_once']} at once"]
    lines += [f"  {item['id']} {item['title']}{' (its task speaks of the owner or an approval: read it first)' if item['gate'] else ''}" + (f" [{item['detail']}]" if item["detail"] else "") for item in of(CAN_START)]
    lines += ["", f"{WAITS_FOR_ITEMS}: its task names unfinished ones", *(f"  {item['id']} {item['title']}: {', '.join(item['names'])}" for item in of(WAITS_FOR_ITEMS))]
    waiting = [item for item in of(WAITS) if item["state"] != "PARKED"]
    lines += ["", f"{WAITS}: for a person, a live run or a pull request", *(f"  {item['id']} {item['title']}: {item['state']}{' ' + item['detail'] if item['detail'] else ''}" for item in waiting)]
    parked = [item["id"] for item in of(WAITS) if item["state"] == "PARKED"]
    return [*lines, "", f"Parked by the owner: {', '.join(parked) or 'none'}"]


def lines_one(found: dict, item_id: str, tests: Path) -> list[str]:
    item = found["items"][item_id]
    lines = [f"{item_id} {item['title']}: {item['place'] or item['state']}{' (' + item['detail'] + ')' if item['detail'] else ''}, {found['roadmap']}:{item['line']}", "", item["task"], ""]
    if item["gate"]:
        lines.append("Its task speaks of the owner or of an approval: read it before starting.")
    if item["names"]:
        lines.append(f"Names unfinished items: {', '.join(item['names'])}")
    trees = [tree for tree in found["under_way"] if item_id in tree["items"]]
    for tree in trees:
        modules, notes = select_test_modules(tree["changed"], tests)
        lines += [f"Under way in {tree['path']} [{tree['branch'] or 'detached'}], {tree['commits']} commit(s)", *(f"  not committed: {name}" for name in tree["uncommitted"][:20]),
                  f"  tests for its {len(tree['changed'])} changed file(s): python -m unittest {' '.join(modules)}", *(f"  {note}" for note in notes)]
        lines += [f"  {other} changes {', '.join(clash['files'][:6])} too" for clash in found["overlaps"] if tree["path"] in clash["trees"] for other in clash["trees"] if other != tree["path"]]
    if item["place"] == CAN_START:
        lines.append(f"To take it: bridgeforge worktree take {item_id} --by WHO")
    return lines


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("roadmap-next", help="which roadmap items can be started now, which wait and for what, what is under way in which worktree, and which worktrees change the same file; it changes nothing")
    parser.add_argument("item", nargs="?", help="only this item: its task, what it names, and for work under way its files and their tests")
    parser.add_argument("--repo", type=Path, help="a checkout of the repository (default: this one)")
    parser.add_argument("--roadmap", type=Path, help=f"default: {DEFAULT_ACTIVE} of that checkout")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    repo = args.repo or checkout_root()
    try:
        found = plan(repo, args.roadmap or repo / DEFAULT_ACTIVE)
        if args.item and args.item not in found["items"]:
            raise ValueError(f"no item {args.item} with a Status line in {found['roadmap']}")
        lines = lines_one(found, args.item, repo / "tests") if args.item else lines_all(found)
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(found, indent=2, ensure_ascii=False) if args.json else "\n".join(lines))
    return 0

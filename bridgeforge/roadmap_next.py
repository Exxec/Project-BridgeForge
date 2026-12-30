"""`roadmap-next`: what can be started now, what waits and for what, and what is already under way (ROADMAP-3 122.1).

It reads three things that knew nothing of each other: the roadmap's Status lines, the roadmap items each open item names in its own task, and
this repository's worktrees with what is changed in them. From these it says, for every open item, one of:

- UNDER WAY: a worktree was taken for it, or a branch or a commit that is not in the main branch names it, also one pushed from elsewhere, also when it names
  the whole item (120) and this is a part of it (120.1). This is where to go on;
- CAN START: open, nothing it names is unfinished, and nobody has it;
- WAITS FOR ITEMS: its task names items that are not finished;
- WAITS: for the owner, a live run or a pull request, as its Status says.

That an item is named is not proof that it is needed first: the line says which, and a person decides. A task that speaks of the owner or of
approval is marked, because a green light here is none for that, and so is what the whole item's own text says. Two worktrees that change the same file are named before they conflict.
`roadmap-next ITEM` gives one item's task, what it names, and for work under way the changed files and the tests that cover them. Nothing is taken, changed
or started: `worktree take ITEM --by WHO` does that. Exit 2 when a worktree could not be looked at.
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
_REPORT = re.compile(r"^\s+(?:(?:Built|First part built|Trial|Independent review|Done)\b[^.;]{0,30}?(?:\d{4}-\d\d-\d\d|:)|Open:|Status:)|^  \*\*(?:Built|Done)")
_GATE = re.compile(r"\b(?:owner(?!-)|approv\w*|permission|paid|licen[cs]e)\b", re.IGNORECASE)
_IN_BRANCH = re.compile(r"(?<!\d)(\d{2,3})[-.](\d{1,2}|g\d+)(?!\d)", re.IGNORECASE)
_WHOLE_IN_BRANCH = re.compile(r"(?:^|/)([1-9]\d\d)(?=-|$)")  # feat/120-suite-session
_WHOLE_IN_TITLE = re.compile(r"\bitem ([1-9]\d\d)(?=:)")  # Add item 120: ...
_RANGE = re.compile(r"(?<![\w.#-])([1-9]\d\d)(?:\.(\d+))?\s?[-\u2013]\s?([1-9]\d\d)?(?:\.?(\d+))?(?![\w.]\d)")


def task_of(lines: list[str]) -> str:
    """What the item asks for: its lines up to the first one that reports what was built."""
    kept = [lines[0]]
    for line in lines[1:]:
        if _REPORT.match(line):
            break
        kept.append(line)
    return " ".join(line.strip() for line in kept)


def _between(match: re.Match[str], known: Iterable[str]) -> set[str]:
    """201.2-201.4, 201.2-4 and 201-203: every item from the first to the last."""
    top, sub, last_top, last_sub = match.groups()
    if sub is None:
        return {name for name in known if last_top and "." not in name and name.isdigit() and int(top) <= int(name) <= int(last_top)}
    if last_top not in (None, top) or last_sub is None:
        return set()
    return {name for name in known if (parts := name.split("."))[0] == top and len(parts) == 2 and parts[1].isdigit() and int(sub) <= int(parts[1]) <= int(last_sub)}


def named_in(task: str, own: str, known: Iterable[str]) -> list[str]:
    ranges = set().union(*(_between(match, known) for match in _RANGE.finditer(task)))
    ids = ({*_DOTTED.findall(task), *_WHOLE.findall(task)} | ranges) & set(known) - {own, own.partition(".")[0]}
    return sorted(ids, key=id_sort_key)


def read_items(roadmap: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """({id: {"title", "state", "detail", "task", "names": unfinished ones it names, "gate", and both for its parent's text}} of the items that carry a Status,
    {id: state} of all, whole ones and finished ones too)."""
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
    rows, parents = {}, {item.id: task_of(lines[item.index:item.own_end]) for item in found["items"] if item.kind == "top"}
    for item in found["items"]:
        status = found["statuses"].get(item.id)
        if item.statusable and status:
            task = f"{task_of(lines[item.index:item.end])} {status['detail']}".strip()
            parent = parents.get(str(item.parent), "")
            rows[item.id] = {"id": item.id, "title": item.title, "state": status["state"], "detail": status["detail"], "line": item.line, "task": task,
                             "names": [name for name in named_in(task, item.id, states) if states[name] not in FINISHED], "gate": bool(_GATE.search(task)),
                             "parent_names": [name for name in named_in(parent, item.id, states) if states[name] not in FINISHED], "parent_gate": bool(_GATE.search(parent))}
    return rows, states


def items_of(branch: str | None, owner: dict | None, subjects: list[str], known: Iterable[str]) -> list[str]:
    """The roadmap items some work is for: what its folder was taken for, what its branch is called, and what its own commits say. `known` has whole items too."""
    said = {str((owner or {}).get("item"))} | {f"{top}.{sub.upper() if sub[0] in 'gG' else sub}" for top, sub in _IN_BRANCH.findall(branch or "")}
    if not _IN_BRANCH.search(branch or ""):
        said |= set(_WHOLE_IN_BRANCH.findall(branch or ""))
    for subject in subjects:
        said |= {*_titled_ids(subject), *_WHOLE_IN_TITLE.findall(subject)}
    return sorted(said & set(known), key=id_sort_key)


def _look(tree: dict, target: str, known: Iterable[str]) -> dict:
    """One worktree. What cannot be read later does not take away what is known already: the branch's name says whose work it is."""
    folder = Path(tree["path"])
    row = {"path": tree["path"], "branch": tree["branch"], "head": tree["head"], "by": None, "items": items_of(tree["branch"], None, [], known), "commits": 0, "changed": [], "uncommitted": [], "problem": None}
    if tree["gone"]:
        return {**row, "problem": "its folder is gone"}
    owner = None
    try:
        owner = owner_of(folder)
        row.update(by=(owner or {}).get("by"), items=items_of(tree["branch"], owner, [], known))
        subjects = git_of(folder, "log", "--no-merges", "--format=%s", f"{target}..HEAD").splitlines()
        row.update(items=items_of(tree["branch"], owner, subjects, known), commits=len(subjects))
        done = [name for name in git_of(folder, "diff", "--name-only", "--no-renames", "-z", f"{target}...HEAD").split("\0") if name]
        row["changed"] = sorted(done)
        if tree["primary"]:  # the data folders lie in it, and git takes minutes over them
            return {**row, "problem": "the main checkout: its files not committed were not looked at"} if tree["branch"] and subjects else row
        loose = [entry[3:] for entry in git_of(folder, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0") if entry]
        row.update(changed=sorted({*loose, *done}), uncommitted=loose)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        row["problem"] = f"could not be looked at: {exc}"
    return row


def _branches(repo: Path, target: str, known: dict[str, str], in_trees: set[str]) -> list[dict]:
    """Work that lies in a branch without a folder here: pushed from another PC, or its folder was removed. Only a branch that names an unfinished item, and of
    branches built on each other only the last."""
    rows, seen = [], set()
    listing = git_of(repo, "for-each-ref", "--no-merged", target, "--format=%(objectname) %(refname) %(committerdate:short)", "refs/heads", "refs/remotes/origin")
    for line in listing.splitlines():
        head, name, day = line.split(" ")
        branch = name.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/")
        if branch in in_trees or branch == "HEAD" or (branch, head) in seen:
            continue
        seen.add((branch, head))
        subjects = git_of(repo, "log", "--no-merges", "--format=%s", f"{target}..{head}").splitlines()
        items = items_of(branch, None, subjects, known)
        if any(known[item_id] not in FINISHED for item_id in items):
            rows.append({"branch": name.removeprefix("refs/heads/").removeprefix("refs/remotes/"), "head": head, "items": items, "commits": len(subjects), "last": day})
    last = set(git_of(repo, "merge-base", "--independent", *{str(row["head"]) for row in rows}).split()) if rows else set()
    return [row for row in rows if row["head"] in last]


def under_way(repo: Path, known: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """(worktrees that hold work: commits or files the main branch does not have, or somebody's name; branches that hold work and have no worktree)."""
    target = default_branch(repo)
    if target is None:
        raise ValueError("no remote default branch is known, so nothing says which commits are finished work; fetch it first")
    trees = listed(repo)
    with ThreadPoolExecutor(GIT_WORKERS) as pool:
        rows = list(pool.map(lambda tree: _look(tree, target, known), trees))
    held = [row for row, tree in zip(rows, trees) if not (tree["gone"] and not row["items"]) and (row["commits"] or row["uncommitted"] or row["by"] or row["problem"])]
    return held, _branches(repo, target, known, {row["branch"] for row in held if row["branch"]})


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


def _newer(repo: Path, roadmap: Path, items: dict[str, dict]) -> dict[str, str]:
    """{id: its state in the main branch as last fetched} where that is another one: another session has gone on since this checkout."""
    try:
        text = git_of(repo, "show", f"{default_branch(repo)}:{roadmap.resolve().relative_to(repo.resolve()).as_posix()}")
    except ValueError:  # a roadmap outside the repository, or one the main branch does not have: nothing to compare with
        return {}
    return {item_id: status["state"] for item_id, status in analyse(text)["statuses"].items() if item_id in items and status["state"] in FINISHED and items[item_id]["state"] not in FINISHED}


def plan(repo: Path, roadmap: Path) -> dict:
    items, states = read_items(roadmap)
    trees, branches = under_way(repo, states)
    newer = _newer(repo, roadmap, items)
    busy = {item_id for held in (*trees, *branches) for item_id in held["items"]}
    for item in items.values():
        taken = item["id"] in busy or item["id"].partition(".")[0] in busy
        item["place"] = None if item["state"] in FINISHED or item["id"] in newer else WAITS if item["state"] == "PARKED" else UNDER_WAY if taken else WAITS if item["state"] != "OPEN" else \
            WAITS_FOR_ITEMS if item["names"] else CAN_START
    return {"schema_version": 1, "mode": "ROADMAP_NEXT", "roadmap": str(roadmap), "items": items, "under_way": trees, "branches": branches, "newer": newer, "overlaps": overlaps(repo, trees), "at_once": AT_ONCE}


def _notes(item: dict) -> str:
    said = [text for text, true in (("its task speaks of the owner or an approval: read it first", item["gate"]), ("its parent speaks of the owner or an approval: read it first", item["parent_gate"] and not item["gate"]),
                                    (f"its parent names {', '.join(item['parent_names'][:6])}", item["parent_names"])) if true]
    return f" ({'; '.join(said)})" if said else ""


def _tree_line(tree: dict, items: dict[str, dict]) -> str:
    said = [*([tree["problem"]] if tree["problem"] else []), f"{tree['commits']} commit(s), {len(tree['uncommitted'])} file(s) not committed"]
    return f"  {_with_states(tree['items'], items)}: {tree['path']} [{tree['branch'] or 'detached'}{', ' + tree['by'] if tree['by'] else ''}] {'; '.join(said)}"


def _with_states(ids: list[str], items: dict[str, dict]) -> str:
    return ", ".join(f"{name} ({items[name]['state']})" if name in items and items[name]["state"] not in ("OPEN", "PR") else name for name in ids) or "no item named"


def _branch_line(branch: dict, items: dict[str, dict]) -> str:
    return f"  {_with_states(branch['items'], items)}: branch {branch['branch']}, no folder here, {branch['commits']} commit(s), last {branch['last']}"


def lines_all(found: dict) -> list[str]:
    items = found["items"]

    def of(place: str) -> list[dict]:
        return [item for item in items.values() if item["place"] == place]

    lines = [f"{UNDER_WAY}: {len(found['under_way'])} worktree(s), {len(found['branches'])} branch(es) without one", *(_tree_line(tree, items) for tree in found["under_way"]), *(_branch_line(branch, items) for branch in found["branches"])]
    lines += [f"  {name} is changed in {', '.join(places)}" for name, places in places_of(found["overlaps"]).items()]
    lines += [f"  {item_id} is {state} in the main branch; this checkout is older" for item_id, state in found["newer"].items()]
    lines += ["", f"{CAN_START}: {len(of(CAN_START))} item(s); no more than {found['at_once']} at once"]
    lines += [f"  {item['id']} {item['title']}{_notes(item)}" + (f" [{item['detail']}]" if item["detail"] else "") for item in of(CAN_START)]
    lines += ["", f"{WAITS_FOR_ITEMS}: its task names unfinished ones", *(f"  {item['id']} {item['title']}: {', '.join(item['names'])}" for item in of(WAITS_FOR_ITEMS))]
    waiting = [item for item in of(WAITS) if item["state"] != "PARKED"]
    lines += ["", f"{WAITS}: for a person, a live run or a pull request", *(f"  {item['id']} {item['title']}: {item['state']}{' ' + item['detail'] if item['detail'] else ''}" for item in waiting)]
    parked = [item["id"] for item in of(WAITS) if item["state"] == "PARKED"]
    return [*lines, "", f"Parked by the owner: {', '.join(parked) or 'none'}"]


def lines_one(found: dict, item_id: str) -> list[str]:
    item, whole = found["items"][item_id], item_id.partition(".")[0]
    lines = [f"{item_id} {item['title']}: {item['place'] or item['state']}{' (' + item['detail'] + ')' if item['detail'] else ''}, {found['roadmap']}:{item['line']}", "", item["task"], ""]
    if note := _notes(item):
        lines.append(f"Before starting:{note}")
    if item["names"]:
        lines.append(f"Names unfinished items: {', '.join(item['names'])}")
    if item_id in found["newer"]:
        lines.append(f"It is {found['newer'][item_id]} in the main branch; this checkout is older.")
    lines += [_branch_line(branch, found["items"]).strip() for branch in found["branches"] if {item_id, whole} & set(branch["items"])]
    for tree in found["under_way"]:
        if {item_id, whole} & set(tree["items"]):
            lines += _tree_lines(found, tree)
    lines += [f"May hold more: {tree['path']} {tree['problem']}" for tree in found["under_way"] if tree["problem"] and not tree["items"]]
    if item["place"] == CAN_START:
        lines.append(f"To take it: bridgeforge worktree take {item_id} --by WHO")
    return lines


def _tree_lines(found: dict, tree: dict) -> list[str]:
    tests = Path(tree["path"]) / "tests"  # its own: a new test is only there
    modules, notes = select_test_modules(tree["changed"], tests) if tests.is_dir() else ([], [])
    lines = [f"Under way in {tree['path']} [{tree['branch'] or 'detached'}], {tree['commits']} commit(s){'; ' + tree['problem'] if tree['problem'] else ''}", *(f"  not committed: {name}" for name in tree["uncommitted"][:20]),
             f"  tests for its {len(tree['changed'])} changed file(s): {'python -m unittest ' + ' '.join(modules) if modules else 'none found'}", *(f"  {note}" for note in notes)]
    return lines + [f"  {other} changes {', '.join(clash['files'][:6])} too" for clash in found["overlaps"] if tree["path"] in clash["trees"] for other in clash["trees"] if other != tree["path"]]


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
        lines = lines_one(found, args.item) if args.item else lines_all(found)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.item:
        found = {**found, "items": {args.item: found["items"][args.item]}}
    print(json.dumps(found, indent=2, ensure_ascii=False) if args.json else "\n".join(lines))
    return 2 if any((tree["problem"] or "").startswith("could not be") for tree in found["under_way"]) else 0

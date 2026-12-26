"""Plan items 106–127 from the board. Never execute test text or start an agent."""
import argparse
import json
import re
from pathlib import Path

from bridgeforge.roadmap_status import analyse, done_archive
from tools.suite_layout import ROOT
from tools.suite_session import busy, git
from tools.suite_handoff import compare, snapshot, validate
from tools.task_worktrees import allocate
from tools.worktree_inventory import ERRORS, registrations


def rules():
    # Ordered by priority. Paths are conservative edit scopes, not permission to edit other projects.
    graph = {}

    def add(ids, depends, scopes):
        for task in ids.split():
            graph[task] = (depends.split(), scopes.split())

    add("106.1", "", "docs/WHOLE_REPO_REVIEW_LOG.md tools/review_inventory.py")
    add("106.2", "106.1", "docs/WHOLE_REPO_REVIEW_LOG.md bridgeforge/live bridgeforge/rig bridgeforge/probe")
    add("106.3", "106.2", "bridgeforge tests docs/WHOLE_REPO_REVIEW_LOG.md")
    add("106.4", "106.3", "bridgeforge tests")
    add("107.1", "106.4", "bridgeforge/target_impact.py bridgeforge/scan tests/test_target_impact.py")
    add("107.2", "106.4", "bridgeforge/regress_changed.py tests/test_regress_changed.py")
    add("107.3", "106.4", "bridgeforge/spw_bridge.py tests/test_spw_bridge.py SPW")
    add("108.6", "107.1 107.2 107.3", "Project-Salvor")
    add("108.7", "107.1 107.2 107.3", "SpriteForge")
    add("108.1 108.2 108.3 108.4 108.5", "108.6 108.7", ".github/workflows tests")
    add("111.1", "108.6 108.7", "tools/suite_layout.py bridgeforge/genome")
    add("111.2", "111.1 108.1", "tools tests .github/workflows")
    add("113.1", "111.2 108.2 108.3 108.4 108.5", "bridgeforge tests")
    add("113.2", "113.1", "bridgeforge tests")
    add("109.1", "113.2", "bridgeforge/live tests")
    add("109.2", "109.1", "bridgeforge/live bridgeforge/rig tests")
    add("109.3", "109.2", "docs/WHOLE_REPO_REVIEW_LOG.md")
    add("112.1 112.2", "109.3", "bridgeforge tests")
    for index, scope in enumerate(["Project-VoidSmith", "SPW", "Project-Go", "Project-Salvor",
                                   "SpriteForge", "bridgeforge/genome", "bridgeforge", "RevenantLib"], 1):
        add(f"110.{index}", "110.6 109.2" if index == 7 else "112.1 112.2", scope)
    add("114.1 114.2 114.3", "108.5", "tests tools")
    add("115.1", "113.2", ".github/workflows tools")
    add("115.2", "115.1 110.8 110.4", "bridgeforge tests")
    add("116.1", "108.4", "bridgeforge tests")
    add("117.1", "114.1", ".claude/skills/bridgeforge-pr .github/workflows")
    add("118.1", "108.5", "tools")
    add("118.2", "118.1 113.2", "tools")
    previous = ""
    for task in "119.1 119.2 120.1 120.2 121.1 121.2 122.1".split():
        add(task, previous, "tools .claude/skills .agents/skills")
        previous = task
    add("122.2", "122.1 106.1", "tools .claude/skills .agents/skills docs/WHOLE_REPO_REVIEW_LOG.md")
    add("123.1", "122.2 108.6", "tools .claude/skills")
    add("123.2", "122.2", "bridgeforge/merge_train.py .claude/skills/bridgeforge-pr")
    add("123.3", "122.2 111.2 112.1 112.2", "tools .claude/skills")
    add("124.1 124.2", "122.2", "tools .claude/skills")
    add("125.1", "122.2 110.1", ".claude/skills Project-VoidSmith")
    add("125.2", "122.2 110.2 110.3", ".claude/skills SPW Project-Go")
    add("125.3", "122.2 110.4 110.5 110.8", ".claude/skills Project-Salvor SpriteForge RevenantLib")
    add("125.4", "122.2 115.1", ".claude/skills")
    add("126.1", "122.2", "tools .claude/skills")
    add("126.2", "122.2 116.1", "tools .claude/skills")
    add("127.1", "123.1 123.2 123.3 124.1 124.2", "tools .github/workflows")
    add("127.2", "127.1 118.2 126.1", "tools .github/workflows")
    return graph


def overlap(left, right):
    return any((a + "/").casefold().startswith((b + "/").casefold()) or
               (b + "/").casefold().startswith((a + "/").casefold()) for a in left for b in right)


def schedule(graph, states, slots, reserved, pilot_approved=False):
    if not 1 <= slots <= 4:
        raise ValueError("Choose a total budget of 1–4 task slots")
    selected, blocked = [], {}
    for task, (deps, paths) in graph.items():
        reasons = []
        if states.get(task) != "OPEN":
            reasons.append(states.get(task, "missing status"))
        reasons.extend(key for key in deps if states.get(key) != "DONE")
        if task == "106.3" and not pilot_approved:
            reasons.append("owner")
        if task in reserved:
            reasons.append("reserved")
        for other in sorted(reserved.union(selected)):
            if other != task and (other not in graph or overlap(paths, graph[other][1])):
                reasons.append(f"edit conflict with {other}" if other in graph else f"unknown scope for {other}")
        if len(reserved) + len(selected) >= slots:
            reasons.append("budget")
        if reasons:
            blocked[task] = reasons
        else:
            selected.append(task)
    return selected, blocked


def plan(slots=1, reserved=(), pilot_approved=False, root=ROOT):
    text = (root / "ROADMAP-3.md").read_text(encoding="utf8")
    board = analyse(text)
    if board["errors"] or board["unstatused"]:
        raise ValueError("Resolve roadmap lint errors before planning")
    states = {key: row["state"] for key, row in board["statuses"].items()}
    archive = done_archive(root / "ROADMAP-3.md")
    if archive.is_file():
        history = analyse(archive.read_text(encoding="utf8"))
        if history["errors"]:
            raise ValueError("Resolve archived roadmap errors before planning")
        for key, row in history["statuses"].items():
            if row["state"] == "DONE":
                states.setdefault(key, "DONE")
    graph = rules()
    selected, blocked = schedule(graph, states, slots, set(reserved), pilot_approved)
    items = {item.id: item for item in board["items"]}
    lines = text.splitlines()
    details = {}
    for task in selected:
        item = items[task]
        details[task] = {"title": item.title, "paths": graph[task][1],
                         "acceptance": " ".join(line.strip() for line in lines[item.index:item.own_end]
                                                if not line.strip().startswith("Status:")),
                         "tests": ["Reproduce the failure or refusal case", "Exercise the success case",
                                   "Run impacted modules under test_guard and verify roadmap-lint"]}
    return {"selected": details, "blocked": blocked, "reserved": sorted(reserved),
            "unmapped": sorted(key for key, state in states.items() if state == "OPEN" and key not in graph)}


def current(repo):
    rows = list(registrations(repo))
    active = {r["branch"].removeprefix("task/") for r in rows if r["branch"].startswith("task/")}
    for row in rows:
        match = re.match(r"task ([0-9.]+) owner ", row["reason"] or "")
        if match:
            active.add(match[1])
    return active


def resume(file, worktrees):
    saved = json.loads(file.read_text(encoding="utf8"))
    validate(saved)
    previous = saved["checkouts"]
    live = snapshot(worktrees)
    changed = {name: reasons for name in sorted(previous.keys() | live.keys())
               if (reasons := compare(previous.get(name), live.get(name)))}
    if changed:
        raise ValueError(f"Review handoff before planning: {changed}")
    return {"recorded_next": saved["next"], "recorded_evidence": saved["evidence"]}


def execute(repo, slots, pilot, task=None, owner=None, expected=None):
    head = git(repo, "rev-parse", "HEAD")
    data = plan(slots, current(repo), pilot, repo)
    data["head"] = head
    if task is not None:
        if data["unmapped"]:
            raise ValueError("Review unmapped work before reserving a task")
        if not owner or expected != head or task not in data["selected"]:
            raise ValueError("Reservation requires a selected task, owner and current preview SHA")
        if busy(repo) or git(repo, "status", "--porcelain", "--untracked-files=normal"):
            raise ValueError("Review local changes or unfinished Git operations first")
        data["allocation"] = allocate(repo, task, owner, apply=True, expected=head, source="HEAD")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slots", type=int, default=1)
    parser.add_argument("--pilot-approved", action="store_true", help="only after the owner approves phase 3")
    parser.add_argument("--reserve", metavar="TASK")
    parser.add_argument("--owner")
    parser.add_argument("--expected", help="preview HEAD")
    parser.add_argument("--resume", type=Path, help="require a matching session handoff")
    parser.add_argument("--worktree", type=Path, action="append", default=[], help="additional handoff checkout")
    args = parser.parse_args()
    try:
        handoff = resume(args.resume, args.worktree) if args.resume else None
        if args.reserve:
            lock = Path(git(ROOT, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bf-plan.lock"
            lock.touch(exist_ok=False)
            try:
                data = execute(ROOT, args.slots, args.pilot_approved, args.reserve, args.owner, args.expected)
            finally:
                lock.unlink()
        else:
            data = execute(ROOT, args.slots, args.pilot_approved)
        if handoff:
            data["handoff"] = handoff
        print(json.dumps(data, indent=2))
    except ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

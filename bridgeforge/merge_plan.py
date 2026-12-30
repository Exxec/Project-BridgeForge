"""`merge-plan`: one ordered, read-only merge list of the open pull requests (ROADMAP-3 item 102).

On 2026-12-18 about 23 PRs were open, several stacked (a PR whose base is another open PR's branch: 296 -> 292 -> 284,
289 -> 285, 280 -> 279), and the owner merges by hand. This reads them through `gh` and prints the order to merge in:
PRs into main first, a stacked PR only after its base (one tier per stack depth); within a tier green CI before pending,
conflict-free before unknown, then oldest first (`createdAt`, then number, so the same gh data gives the same list).
`--first N` pins a PR (and the open PRs it is stacked on) ahead of the rest, e.g. one that fixes CI for the others.

A draft, a red CI (the failing check names are listed), a PR GitHub calls CONFLICTING, a PR whose base is neither main
nor an open PR's branch, and every PR stacked on one of those go to a "blocked" section instead. Files changed by two
PRs into main are reported as likely conflicts once the first lands; CHANGELOG.md and the generated files are listed
apart, since the merge driver and regeneration resolve them (item 80.1). Two PRs whose titles name the same dotted
roadmap item (`item 99.3`, `items 98.23 (e), (h)`) are flagged as possible duplicates; a bare `item 99` is an umbrella
mention and is not.

It is not `merge-train plan`: merge-train's positional PR list would read "plan" as a PR. Nothing is pushed or merged.
It runs one `gh pr view` per PR and prints a progress line for each (`--quiet` to stop); it keeps no checkpoint, since a
resumed run would serve stale PR state and the whole run takes seconds.
"""
from __future__ import annotations

import argparse
import json
import re
import time

from . import progress
from .merge_train import CHANGELOG, GENERATED_FILES, Runner, subprocess_runner
from .safeio import atomic_write_text

MAIN = "main"
LIST_LIMIT = 200
LIST_FIELDS = "number,title,baseRefName,headRefName,headRefOid,isDraft,createdAt"
VIEW_FIELDS = "mergeable,mergeStateStatus,statusCheckRollup,files"
GREEN_CONCLUSIONS = ("SUCCESS", "SKIPPED", "NEUTRAL")
CI_RANK = {"green": 0, "pending": 1, "red": 2}
MERGEABLE_RANK = {"MERGEABLE": 0, "UNKNOWN": 1, "CONFLICTING": 2}
AUTO_RESOLVED = frozenset((CHANGELOG, *GENERATED_FILES))
_ITEM_ID = r"\d+(?:\.\d+)+(?:\s*\([a-z]{1,2}\)(?:\s*,\s*\([a-z]{1,2}\))*)?"
_ITEM_LIST = re.compile(rf"\bitems?\s+({_ITEM_ID}(?:\s*(?:,|and|&)\s*{_ITEM_ID})*)", re.IGNORECASE)
_RUN_ID = re.compile(r"/runs/(\d+)")
_ONE_ID = re.compile(r"(\d+(?:\.\d+)+)((?:\s*,?\s*\([a-z]{1,2}\))*)", re.IGNORECASE)


class PlanError(Exception):
    """The plan cannot be made; `code` is the exit code (2 for a bad argument, 1 for gh)."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def _gh_json(runner: Runner, command: list[str]):
    done = runner(command)
    if done.returncode != 0:
        raise PlanError(f"{' '.join(command)} failed: {(done.stderr or done.stdout).strip()}")
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as error:
        raise PlanError(f"{' '.join(command)} gave no JSON: {error}") from error


def ci_state(rollup: list[dict]) -> tuple[str, list[str]]:
    """('green'|'pending'|'red', sorted failing check names). A re-run check counts by its latest attempt; no checks is pending. Two
    workflows may each have a job of one name: they are two checks, and both names then say which workflow (106.3). So are two runs of
    one workflow on one commit (a push and a pull request; the run's number is in `detailsUrl`): a later success does not hide an
    earlier failure. A cancelled run gave no answer, so a later run of the same job stands for it."""
    latest: dict[tuple[str, str, str], dict] = {}
    for check in sorted(rollup or [], key=lambda c: str(c.get("startedAt") or "")):
        workflow, job = str(check.get("workflowName") or ""), str(check.get("name") or check.get("context") or "?")
        for key in [key for key, held in latest.items() if key[:2] == (workflow, job) and held.get("conclusion") == "CANCELLED"]:
            del latest[key]
        run = _RUN_ID.search(str(check.get("detailsUrl") or ""))
        latest[workflow, job, run[1] if run else ""] = check
    jobs = [job for _workflow, job in {key[:2] for key in latest}]
    failing, pending = [], not latest
    for (workflow, job, _run), check in latest.items():
        name = f"{workflow} / {job}" if workflow and jobs.count(job) > 1 else job
        if check.get("__typename") == "StatusContext":
            state = check.get("state")
            verdict = "green" if state == "SUCCESS" else "red" if state in ("FAILURE", "ERROR") else "pending"
        elif check.get("status") != "COMPLETED":
            verdict = "pending"
        else:
            verdict = "green" if check.get("conclusion") in GREEN_CONCLUSIONS else "red"
        if verdict == "red":
            failing.append(name)
        pending = pending or verdict == "pending"
    return ("red" if failing else "pending" if pending else "green"), sorted(set(failing))


def collect(runner: Runner, quiet: bool = False) -> list[dict]:
    """Every open PR with its gh view merged in: one `gh pr list`, then one `gh pr view` per PR."""
    listed = _gh_json(runner, ["gh", "pr", "list", "--state", "open", "--limit", str(LIST_LIMIT), "--json", LIST_FIELDS])
    if not isinstance(listed, list):
        raise PlanError("gh pr list gave no list")
    prs = []
    for index, entry in enumerate(sorted(listed, key=lambda p: p["number"]), 1):
        started = time.monotonic()
        view = _gh_json(runner, ["gh", "pr", "view", str(entry["number"]), "--json", VIEW_FIELDS])
        ci, failing = ci_state(view.get("statusCheckRollup") or [])
        record = {**entry, **view, "ci": ci, "failing": failing,
                  "file_paths": sorted({f["path"] for f in view.get("files") or []})}
        prs.append(record)
        if not quiet:
            progress.report(index, len(listed), f"#{entry['number']}", f"{ci}, {view.get('mergeable')}", time.monotonic() - started)
    return prs


def item_ids(title: str) -> set[str]:
    """Dotted roadmap items a title names after `item`/`items`: '98.23 (e), (h)' gives 98.23(e) and 98.23(h)."""
    found: set[str] = set()
    for listing in _ITEM_LIST.finditer(title):
        for number, letters in _ONE_ID.findall(listing.group(1)):
            marks = re.findall(r"\(([a-z]{1,2})\)", letters, re.IGNORECASE)
            found.update([f"{number}({m.lower()})" for m in marks] or [number])
    return found


def _duplicates(prs: list[dict]) -> list[dict]:
    named: dict[str, list[int]] = {}
    for record in prs:
        for item in item_ids(record["title"]):
            named.setdefault(item, []).append(record["number"])
    return [{"item": item, "prs": sorted(numbers)} for item, numbers in sorted(named.items()) if len(numbers) > 1]


def _ancestors(number: int, parent: dict[int, int | None]) -> list[int]:
    chain: list[int] = []
    while (above := parent.get(number)) is not None:
        number = above
        chain.insert(0, number)
    return chain


def _own_block_reasons(record: dict, by_head: dict) -> list[str]:
    reasons = []
    if record.get("isDraft"):
        reasons.append("draft")
    if record["ci"] == "red":
        reasons.append("red CI: " + ", ".join(record["failing"]))
    if record.get("mergeable") == "CONFLICTING":
        reasons.append("conflicts with its base (CONFLICTING)")
    if record["baseRefName"] != MAIN and record["baseRefName"] not in by_head:
        reasons.append(f"base {record['baseRefName']} is neither {MAIN} nor an open PR's branch: retarget it")
    return reasons


def _overlaps(prs: list[dict]) -> dict[int, dict[str, dict[str, list[str]]]]:
    """For each PR into main: {'real'|'auto': {other PR: shared files}} with every other PR into main."""
    into_main = [r for r in prs if r["baseRefName"] == MAIN]
    found: dict[int, dict[str, dict[str, list[str]]]] = {r["number"]: {"real": {}, "auto": {}} for r in prs}
    for a in into_main:
        for b in into_main:
            shared = sorted(set(a["file_paths"]) & set(b["file_paths"])) if a is not b else []
            real = [f for f in shared if f not in AUTO_RESOLVED]
            auto = [f for f in shared if f in AUTO_RESOLVED]
            if real:
                found[a["number"]]["real"][str(b["number"])] = real
            if auto:
                found[a["number"]]["auto"][str(b["number"])] = auto
    return found


def build_plan(prs: list[dict], first: tuple[int, ...] = ()) -> dict:
    """{'plan': [...], 'blocked': [...], 'duplicates': [...]} in merge order; raises PlanError for a --first not open."""
    by_number = {r["number"]: r for r in prs}
    by_head = {r["headRefName"]: r["number"] for r in prs}
    unknown = [n for n in first if n not in by_number]
    if unknown:
        raise PlanError("--first names PR(s) that are not open: " + ", ".join(f"#{n}" for n in unknown), code=2)
    parent = {r["number"]: by_head.get(r["baseRefName"]) for r in prs}
    depth = {n: len(_ancestors(n, parent)) for n in by_number}

    def rank(n: int) -> tuple:
        r = by_number[n]
        return (depth[n], CI_RANK[r["ci"]], MERGEABLE_RANK.get(str(r.get("mergeable")), 1), r["createdAt"], n)

    ordered: list[int] = []
    for pin in first:
        ordered += [n for n in (*_ancestors(pin, parent), pin) if n not in ordered]
    ordered += sorted((n for n in by_number if n not in ordered), key=rank)

    reasons = {n: _own_block_reasons(by_number[n], by_head) for n in by_number}
    for n in sorted(by_number, key=lambda m: depth[m]):
        waits = [a for a in _ancestors(n, parent) if reasons[a]]
        if waits and not reasons[n]:
            reasons[n] = [f"waits on blocked #{waits[-1]}"]
    overlaps = _overlaps(prs)
    plan, placed = list[dict](), list[int]()
    for n in ordered:
        r = by_number[n]
        if reasons[n]:
            continue
        needs = []
        if parent[n] is not None:
            needs.append(f"#{parent[n]} first (stacked on it), then rebase onto {MAIN}")
        earlier = [m for m in placed if str(m) in overlaps[n]["real"]]
        if earlier:
            needs.append(f"rebase after #{earlier[-1]}")
        plan.append({"position": len(plan) + 1, "number": n, "title": r["title"], "ci": r["ci"],
                     "mergeable": r.get("mergeable"), "pinned": n in first, "stacked_on": parent[n],
                     "conflicts_with": overlaps[n]["real"], "regenerated_overlap": overlaps[n]["auto"], "needs": needs})
        placed.append(n)
    blocked = [{"number": n, "title": by_number[n]["title"], "reasons": reasons[n]} for n in ordered if reasons[n]]
    return {"plan": plan, "blocked": blocked, "duplicates": _duplicates(prs)}


def _conflict_text(conflicts: dict[str, list[str]]) -> str:
    return ", ".join(f"#{n} ({', '.join(files) if len(files) <= 3 else f'{len(files)} files'})"
                     for n, files in sorted(conflicts.items(), key=lambda kv: int(kv[0])))


def render_text(plan: dict) -> str:
    lines = [f"Merge plan: {len(plan['plan'])} PR(s) in order, {len(plan['blocked'])} blocked"]
    for e in plan["plan"]:
        parts = [e["ci"], str(e["mergeable"] or "UNKNOWN").lower()]
        if e["pinned"]:
            parts.append("pinned (--first)")
        line = f"{e['position']}. merge #{e['number']} ({e['title']}) - {', '.join(parts)}"
        if e["conflicts_with"]:
            line += "; conflicts with: " + _conflict_text(e["conflicts_with"])
        if e["needs"]:
            line += "; needs: " + "; ".join(e["needs"])
        lines.append(line)
    if plan["blocked"]:
        lines += ["", "Blocked:"] + [f"- #{b['number']} ({b['title']}): {'; '.join(b['reasons'])}" for b in plan["blocked"]]
    if plan["duplicates"]:
        lines += ["", "Possible duplicates (same roadmap item in the title):"]
        lines += [f"- item {d['item']}: {', '.join(f'#{n}' for n in d['prs'])}" for d in plan["duplicates"]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("merge-plan", help="read-only: list the open PRs in the order to merge them (stacks after their base, green and conflict-free first, oldest first), with blocked PRs, file overlaps and duplicate roadmap items")
    parser.add_argument("--first", action="append", type=int, default=[], metavar="N", help="merge this PR (and the PRs it is stacked on) before the rest, e.g. one that fixes CI; repeatable")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--write", default=None, metavar="FILE", help="also write the output to FILE")
    parser.add_argument("--quiet", action="store_true", help="no progress line per PR")


def run_cli(args: argparse.Namespace) -> int:
    try:
        plan = build_plan(collect(subprocess_runner, quiet=args.quiet), first=tuple(args.first))
    except PlanError as error:
        print(f"merge-plan: {error}")
        return error.code
    text = json.dumps(plan, indent=2, ensure_ascii=False) + "\n" if args.json else render_text(plan)
    if args.write:
        atomic_write_text(args.write, text)
    print(text, end="")
    return 0

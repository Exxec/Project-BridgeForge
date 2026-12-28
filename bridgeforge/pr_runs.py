"""`pr-runs`: every workflow run of a pull request's head commit, side by side, and what is still missing (ROADMAP-3 108.6).

Salvor's pin bot opens a PR and dispatches CI on the same commit. The dispatched run succeeds; the PR's own run ends
`action_required`, because GitHub holds a bot's PR until a person approves it (Salvor #29, 2026-12-28; the same on every pin
since 2026-12-19). `gh pr checks` lists neither, and a run list shows the older commits' green runs beside them. This reads the
runs by the head commit alone, so a green run of an earlier commit never counts, and names each expected run the head lacks.

A run is expected when the same workflow and event ran for an earlier commit of the branch, or when `--expect WORKFLOW:EVENT` names it.
Read-only: it links the run that waits for approval and approves nothing.
"""
from __future__ import annotations

import argparse
import json
from urllib.parse import quote

from .merge_plan import PlanError, _gh_json
from .merge_train import Runner, subprocess_runner

GREEN = ("success", "skipped", "neutral")
NOT_THE_PRS = ("schedule",)  # runs of a clock, not of a commit under review
PAGE = 100  # GitHub's most per page; the total it reports is compared, so a cut list is named, never taken as complete
# Worst first: the PR's verdict is the first of these any run has.
ORDER = ("FAILED", "MISSING", "NEEDS_APPROVAL", "PENDING", "GREEN")


def outcome(run: dict) -> str:
    if run.get("conclusion") == "action_required" or run.get("status") in ("action_required", "waiting"):
        return "NEEDS_APPROVAL"
    if run.get("status") != "completed":
        return "PENDING"
    return "GREEN" if run.get("conclusion") in GREEN else "FAILED"


def _key(run: dict) -> tuple[str, str]:
    return str(run.get("name") or run.get("path") or "?"), str(run.get("event") or "?")


def judge(head: str, runs: list[dict], expect: tuple[tuple[str, str], ...] = ()) -> dict:
    """{"head", "verdict", "runs": [...]} from a branch's runs. Only runs of `head` count; per workflow and event the newest one."""
    newest: dict[tuple[str, str], dict] = {}
    earlier: dict[tuple[str, str], dict] = {}
    for run in sorted(runs, key=lambda r: (str(r.get("created_at") or ""), int(r.get("id") or 0))):
        if run.get("event") in NOT_THE_PRS:
            continue
        (newest if run.get("head_sha") == head else earlier)[_key(run)] = run
    rows = []
    for key in sorted({*newest, *earlier, *expect}):
        now, old = newest.get(key), earlier.get(key)
        row = {"workflow": key[0], "event": key[1], "outcome": outcome(now) if now else "MISSING", "url": (now or {}).get("html_url")}
        if now is None and old is not None:
            row["earlier"] = {"head": old.get("head_sha"), "outcome": outcome(old)}
        rows.append(row)
    found = {row["outcome"] for row in rows}
    return {"head": head, "verdict": next((state for state in ORDER if state in found), "MISSING"), "runs": rows}


def read(runner: Runner, repo: str, pr: int, expect: tuple[tuple[str, str], ...] = ()) -> dict:
    view = _gh_json(runner, ["gh", "pr", "view", str(pr), "-R", repo, "--json", "headRefOid,headRefName,state,url"])
    head, branch = view["headRefOid"], view["headRefName"]
    found: dict[object, dict] = {}
    cut = []
    for what, query in (("this commit", f"head_sha={head}"), ("the branch", f"branch={quote(branch, safe='')}")):
        page = _gh_json(runner, ["gh", "api", f"repos/{repo}/actions/runs?{query}&per_page={PAGE}"])
        listed = page.get("workflow_runs")
        if not isinstance(listed, list):
            raise PlanError(f"GitHub gave no run list for {what} of {repo}#{pr}")
        if int(page.get("total_count") or 0) > len(listed):
            cut.append(what)
        found.update({run.get("id"): run for run in listed})
    result = judge(head, list(found.values()), expect)
    return {"repo": repo, "pr": pr, "state": view.get("state"), "url": view.get("url"), **result,
            **({"cut": cut} if cut else {})}


def render_text(result: dict) -> str:
    lines = [f"{result['repo']}#{result['pr']} ({result['state']}) at {result['head'][:8]}: {result['verdict']}"]
    for row in result["runs"]:
        text = f"  {row['outcome']:<14} {row['workflow']} ({row['event']})"
        if row["outcome"] == "MISSING":
            old = row.get("earlier")
            text += f": no run for this commit; {old['head'][:8]}'s was {old['outcome']} and does not count" if old else ": expected, no run at all"
        elif row["outcome"] != "GREEN":
            text += f": {row['url']}"
        lines.append(text)
    if not result["runs"]:
        lines.append("  no run for this commit or an earlier one of its branch")
    if any(row["outcome"] == "NEEDS_APPROVAL" for row in result["runs"]):
        lines.append("  A run waits for a person: open its link and approve it there. Another event's green run does not stand in for it.")
    if result.get("cut"):
        lines.append(f"  Only the newest {PAGE} runs of {' and '.join(result['cut'])} were read: an expected run may be missing here without being named.")
    return "\n".join(lines) + "\n"


def _expected(value: str) -> tuple[str, str]:
    workflow, colon, event = value.rpartition(":")
    if not (workflow and colon and event):
        raise argparse.ArgumentTypeError(f"{value!r} is not WORKFLOW:EVENT, e.g. CI:pull_request")
    return workflow, event


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("pr-runs", help="read-only: every workflow run of a PR's head commit side by side, with runs that wait for approval (linked) and runs the head lacks; an older commit's green run never counts")
    parser.add_argument("pr", type=int)
    parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    parser.add_argument("--expect", action="append", type=_expected, default=[], metavar="WORKFLOW:EVENT", help="a run the head must have, e.g. CI:pull_request; repeatable (runs an earlier commit of the branch had are expected without it)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")


def run_cli(args: argparse.Namespace) -> int:
    try:
        result = read(subprocess_runner, args.repo, args.pr, tuple(args.expect))
    except PlanError as error:
        print(f"pr-runs: {error}")
        return 2
    print(json.dumps(result, indent=2) + "\n" if args.json else render_text(result), end="")
    return 0 if result["verdict"] == "GREEN" else 1

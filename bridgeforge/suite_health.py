"""`suite-health`: the state of every project's checks on its main branch and version tags, in one page by repository (ROADMAP-3 108.5).

It names a failed workflow, a run that waits for approval (also on an open pull request), a clock-driven workflow that has stopped
running (GitHub switches a schedule off after 60 quiet days, and nothing turns red), a repository that cannot be read, and where the
roadmap's Status lines and the pull requests disagree. It also names a project last checked against another game build than the target
(ROADMAP-3 128.1), read from the project's own `bridgeforge-pins/target-build.json`: {"build", "checked": the day, "how": what was run}. A repository or a list that could not be read is UNREADABLE, never healthy.
Read-only: it links the run to look at and starts, approves and changes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from .merge_plan import PlanError, _gh_json
from .merge_train import Runner, subprocess_runner
from .pr_runs import PAGE, outcome
from .paths import state_dir
from .roadmap_board import GH_LIST, gh_findings
from .roadmap_status import DEFAULT_ACTIVE, analyse, read_raw
from .targets import TargetError, load_target

# The seven projects of ROADMAP-3 107, 2026-12-26.
SUITE = tuple(f"Exxec/{name}" for name in ("Project-BridgeForge", "Project-VoidSmith", "SPW", "Project-Go", "Project-Salvor", "SpriteForge", "RevenantLib"))
STALE_AFTER = timedelta(days=9)  # a weekly clock, and two days for a late runner
CHECKED = ("push", "schedule", "workflow_dispatch")  # what runs for the main branch itself
TAG = "tag"  # our name for a push of a version tag: a release workflow runs for those and hardly ever for the main branch
OK, NEVER_RUN = "GREEN", "NEVER_RUN"
TARGET_PIN = "bridgeforge-pins/target-build.json"
HOME = "Exxec/Project-BridgeForge"  # sets the target itself: it keeps no such file
QUIET = (OK, "PENDING", NEVER_RUN)  # not a problem by itself; a release workflow, for one, may never have run


def _when(run: dict) -> datetime:
    return datetime.fromisoformat(str(run["created_at"]).replace("Z", "+00:00"))


def judge_workflow(workflow: dict, runs: list[dict], now: datetime) -> list[dict]:
    """One row per event the workflow ran for on the main branch (its newest run decides), or one row when it never ran or is off."""
    name = str(workflow.get("name") or workflow.get("path"))
    if workflow.get("state") != "active":
        return [{"workflow": name, "event": None, "outcome": "OFF", "why": str(workflow.get("state")), "url": workflow.get("html_url")}]
    newest: dict[str, dict] = {}
    for run in sorted((r for r in runs if r.get("workflow_id") == workflow.get("id") and r.get("event") in (*CHECKED, TAG)), key=_when):
        newest[str(run["event"])] = run
    if TAG in newest and "push" in newest and _when(newest["push"]) > _when(newest[TAG]):
        del newest[TAG]  # the main branch has been checked since
    # One started by hand repeats the others: it decides only when it is the newest of all, or the only one.
    by_hand = newest.pop("workflow_dispatch", None)
    if by_hand and (not newest or _when(by_hand) > max(_when(r) for r in newest.values())):
        clock = newest.get("schedule")
        newest = {"workflow_dispatch": by_hand, **({"schedule": clock} if clock else {})}
    rows = []
    for event, run in sorted(newest.items()):
        row = {"workflow": name, "event": event, "outcome": outcome(run), "date": str(run["created_at"])[:10], "when": str(run["created_at"]), "commit": run.get("head_sha"), "url": run.get("html_url")}
        if event == "schedule" and now - _when(run) > STALE_AFTER:
            row.update(outcome="STOPPED", why=f"its clock last ran {(now - _when(run)).days} days ago")
        elif event == "schedule" and by_hand and "workflow_dispatch" in newest:
            continue  # still ticking; the later run by hand decides
        rows.append(row)
    if rows and by_hand:
        rows[0]["by_hand"] = by_hand.get("head_sha")  # also when a later run of another event decides
    return rows or [{"workflow": name, "event": None, "outcome": NEVER_RUN, "url": workflow.get("html_url")}]


def _listed(runner: Runner, url: str, field: str) -> tuple[list[dict], bool]:
    """The list GitHub gives under `field`, and whether it is all of it."""
    page = _gh_json(runner, ["gh", "api", url])
    rows = page.get(field) if isinstance(page, dict) else None
    if not isinstance(rows, list):
        raise PlanError(f"GitHub gave no {field} for {url}")
    return rows, int(page.get("total_count") or 0) <= len(rows)


def _behind(rows: list[dict], head: str) -> list[dict]:
    """No push or run by hand checked the main branch's newest commit: every such result here is of an older one (106.3 C10). One workflow
    that did run for it is enough: a path filter may well keep the others quiet. A clock's run says nothing about the push checks, and a
    repository that only a clock or a tag starts is not asked."""
    ran = [row for row in rows if row["event"] in ("push", "workflow_dispatch")]
    if not ran or head in {row.get("commit") for row in ran} | {row.get("by_hand") for row in rows}:
        return []
    last = max(ran, key=lambda row: str(row["when"]))
    return [{"workflow": "main branch", "event": None, "outcome": "NOT_CHECKED", "url": last["url"],
             "why": f"its newest commit is {head[:8]}, and the last run was for {str(last.get('commit'))[:8]} on {last['date']} (a path filter may be the reason)"}]


def _target_row(runner: Runner, repo: str, target: str) -> list[dict]:
    """The project's own word on the build it was last checked against, when that is not the target; without the file nobody knows."""
    row = {"workflow": "target build", "event": None, "url": f"https://github.com/{repo}/blob/HEAD/{TARGET_PIN}"}
    try:
        pin = _gh_json(runner, ["gh", "api", "-H", "Accept: application/vnd.github.raw+json", f"repos/{repo}/contents/{TARGET_PIN}"])
    except PlanError as error:
        if "HTTP 404" not in str(error):
            raise
        return [{**row, "outcome": "NOT_CHECKED", "url": None, "why": f"it does not say which build it was last checked against ({TARGET_PIN}); the target is {target}"}]
    build = pin.get("build") if isinstance(pin, dict) else None
    if not isinstance(build, str) or not build:
        return [{**row, "outcome": "NOT_CHECKED", "why": f"{TARGET_PIN} names no build"}]
    return [] if build == target else [{**row, "outcome": "BEHIND", "why": f"last checked against {build} on {pin.get('checked')}; the target is {target}"}]


def read_repo(runner: Runner, repo: str, now: datetime, target: str | None = None) -> dict:
    """A repository's rows. Anything that cannot be read makes it UNREADABLE, with the reason."""
    try:
        branch = _gh_json(runner, ["gh", "api", f"repos/{repo}"])["default_branch"]
        workflows, _ = _listed(runner, f"repos/{repo}/actions/workflows?per_page={PAGE}", "workflows")
        tags = {str(tag["name"]) for tag in _gh_json(runner, ["gh", "api", f"repos/{repo}/tags?per_page={PAGE}"])}
        ours = [w for w in workflows if str(w.get("path", "")).startswith(".github/")]  # not Dependabot's own
        rows = []
        for workflow in ours:
            runs: list[dict] = []
            for event in CHECKED:
                page, _ = _listed(runner, f"repos/{repo}/actions/workflows/{workflow['id']}/runs?branch={quote(str(branch), safe='')}&event={event}&per_page=1", "workflow_runs")
                runs += page
            if tags:
                page, _ = _listed(runner, f"repos/{repo}/actions/workflows/{workflow['id']}/runs?event=push&per_page={PAGE}", "workflow_runs")
                runs += [{**run, "event": TAG} for run in page if run.get("head_branch") in tags]
            rows += judge_workflow(workflow, runs, now)
        if rows:
            rows += _behind(rows, str(_gh_json(runner, ["gh", "api", f"repos/{repo}/commits/{quote(str(branch), safe='')}"])["sha"]))
        if target and repo != HOME:
            rows += _target_row(runner, repo, target)
        waiting, _ = _listed(runner, f"repos/{repo}/actions/runs?status=action_required&per_page={PAGE}", "workflow_runs")
        heads = {p["headRefOid"]: p["number"] for p in _gh_json(runner, ["gh", "pr", "list", "-R", repo, "--state", "open", "--limit", str(PAGE), "--json", "number,headRefOid"])}
        for run in waiting:
            if run.get("head_sha") in heads:
                rows.append({"workflow": str(run.get("name")), "event": run.get("event"), "outcome": "NEEDS_APPROVAL", "why": f"pull request #{heads[run['head_sha']]}",
                             "date": str(run.get("created_at"))[:10], "url": run.get("html_url")})
    except (PlanError, KeyError, TypeError, ValueError, OSError) as error:
        return {"repo": repo, "state": "UNREADABLE", "why": str(error) if isinstance(error, PlanError) else f"unexpected answer: {error!r}", "rows": []}
    if not ours:
        return {"repo": repo, "state": "NO_CHECKS", "why": "the repository has no workflow", "rows": rows}
    return {"repo": repo, "state": "LOOK" if any(r["outcome"] not in QUIET for r in rows) else "HEALTHY", "rows": rows}


def read_roadmap(runner: Runner, roadmap: Path) -> dict:
    """Where the Status lines and the pull requests disagree, and the items that wait for the owner."""
    try:
        text = read_raw(roadmap)
        waiting = [f"{item_id}: {status['detail']}" for item_id, status in analyse(text)["statuses"].items() if status["state"] == "NEEDS-OWNER"]
        return {"disagree": gh_findings(text, _gh_json(runner, list(GH_LIST))), "needs_owner": waiting}
    except (PlanError, OSError) as error:
        return {"error": str(error), "disagree": [], "needs_owner": []}


def verdict(report: dict) -> str:
    states = {repo["state"] for repo in report["repos"]}
    if "UNREADABLE" in states or report["roadmap"].get("error"):
        return "INCOMPLETE"
    return "LOOK" if states - {"HEALTHY"} or report["roadmap"]["disagree"] else "HEALTHY"


def health(runner: Runner, repos: tuple[str, ...], roadmap: Path, now: datetime, target: str | None = None) -> dict:
    with ThreadPoolExecutor(len(repos) + 1) as pool:  # each is a few questions to GitHub, one after the other: 42 s in a row
        pages = pool.submit(read_roadmap, runner, roadmap)
        read = list(pool.map(lambda repo: read_repo(runner, repo, now, target), repos))
    report = {"schema_version": 1, "date": now.date().isoformat(), "repos": read, "roadmap": pages.result()}
    return {**report, "verdict": verdict(report)}


def render_text(report: dict) -> str:
    lines = [f"Suite health {report['date']}: {report['verdict']}"]
    for repo in report["repos"]:
        lines.append(f"{repo['repo']}: {repo['state']}" + (f" ({repo['why']})" if repo.get("why") else ""))
        for row in repo["rows"]:
            text = f"  {row['outcome']:<14} {row['workflow']}" + (f" ({row['event']}, {row['date']})" if row.get("date") else "")
            text += f": {row['why']}" if row.get("why") else ""
            lines.append(text + (f" {row['url']}" if row["outcome"] not in QUIET and row.get("url") else ""))
    roadmap = report["roadmap"]
    lines.append(f"Roadmap: could not compare it ({roadmap['error']})" if roadmap.get("error") else f"Roadmap: {len(roadmap['disagree'])} disagreement(s) with the pull requests, "
                 f"{len(roadmap['needs_owner'])} item(s) wait for the owner")
    lines += [f"  {line}" for line in [*roadmap["disagree"], *roadmap["needs_owner"]]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-health", help="read-only: failed, waiting, stopped and unreadable checks of the seven projects' main branches, and where the roadmap and the pull requests disagree")
    parser.add_argument("--repo", action="append", metavar="OWNER/NAME", help="only this repository; repeatable (default: the seven projects)")
    parser.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    parser.add_argument("--target", metavar="BUILD", help="the game build every project should have been checked against (default: this machine's target, `target show`; without one it is not asked)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")


def current_target() -> str | None:
    """This machine's target build; None where none is set (a cloud session)."""
    target = load_target(state_dir())
    return str(target["build"]) if target else None


def run_cli(args: argparse.Namespace) -> int:
    try:
        target = args.target or current_target()
    except TargetError as error:
        print(f"suite-health: {error}; name the build with --target", file=sys.stderr)
        return 2
    report = health(subprocess_runner, tuple(args.repo or SUITE), args.roadmap, datetime.now(timezone.utc), target)
    print(json.dumps(report, indent=2) + "\n" if args.json else render_text(report), end="")
    return {"HEALTHY": 0, "LOOK": 1}.get(report["verdict"], 2)

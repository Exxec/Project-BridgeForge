"""`evidence-audit`: is what we say about each mod's live test complete, consistent and of today (ROADMAP-3 124.1).

A claim is spread over several files: the revival report's status, the workspace's line in `live_runs.jsonl`, the run record in
`_live/`, the run's manifest and its log in the rig. Each reader trusts its own file; nobody compared them. This does, and changes nothing.

    CONTRADICTORY  two of them say different things (the record's manifest is another run's, the log is not the one judged)
    STALE          true once: the files, or the game, changed since
    INCOMPLETE     a piece was never recorded
    UNAVAILABLE    recorded, but the file is not on this machine, so it could not be compared
    SOUND          none of these

What the evidence is made of is told apart from that: LIVE (the mod was played), BOOT (the game only started with it), STATIC (no game run at all,
only checks and tests, whatever the report says) and UNREADABLE (a run is named, and none of its own files can be read here).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bridgeforge import paths
from bridgeforge.file_hash import sha256_file
from bridgeforge.jsonl_log import read_records
from bridgeforge.live.live_trust import LIVE_DIR, RUN_LOG, live_status
from bridgeforge.parallel import add_jobs_argument, jobs_of, side_by_side
from bridgeforge.mod_files import read_mod_info
from bridgeforge.progress import report
from bridgeforge.report_status import CLOSED_STATUSES, report_status
from bridgeforge.run_manifest import MANIFEST_SUFFIX, ManifestError, read_manifest

CONTRADICTORY, STALE, INCOMPLETE, UNAVAILABLE, SOUND = "CONTRADICTORY", "STALE", "INCOMPLETE", "UNAVAILABLE", "SOUND"
ORDER = (CONTRADICTORY, STALE, INCOMPLETE, UNAVAILABLE, SOUND)
LIVE, BOOT, STATIC, UNREADABLE = "LIVE", "BOOT", "STATIC", "UNREADABLE"
KINDS = {LIVE: "Played in the game", BOOT: "Only started in the game", STATIC: "No game run: checks and tests only",
         UNREADABLE: "A run is named, but none of its files can be read here"}
_BY_STATUS = {"CONTRADICTED": CONTRADICTORY, "STALE": STALE, "UNBOUND": INCOMPLETE, "UNREADABLE": INCOMPLETE,
              "UNKNOWN_BUILD": INCOMPLETE, "NOT_TESTED": INCOMPLETE}
_SAID = {"STALE": "the shipped files changed after the last passing run", "NOT_TESTED": "no passing run is recorded",
         "UNKNOWN_BUILD": "the report says LIVE_VALIDATED, but no run record holds what was tested"}
_COMPARED = ("verdict", "shipped_sha256", "provenance")  # what a run's line and its record both say of a mod


def _record(path: Path) -> tuple[dict | None, tuple[str, str] | None]:
    """A run record, or what is wrong with it."""
    if not path.is_file():
        return None, (UNAVAILABLE, f"the run record {path.name} is not here")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, (INCOMPLETE, f"the run record {path.name} cannot be read: {exc}")
    return (data, None) if isinstance(data, dict) else (None, (INCOMPLETE, f"the run record {path.name} holds no object"))


def _member(record: dict, workspace: str) -> dict | None:
    return next((m for m in record.get("members") or [] if isinstance(m, dict) and m.get("workspace") == workspace), None)


def _against_record(run: dict, record: dict, workspace: str, mod_id: object) -> list[tuple[str, str]]:
    member = _member(record, workspace)
    if workspace in (record.get("replaced_members") or []):
        return [(CONTRADICTORY, "the run was played again under the same id without recording this mod: the files are the second run's")]
    # Until 2026-12-30 recording one mod again dropped the others from the record. The manifest then says whether this mod was in the run.
    if member is None and not (run.get("provenance") == "BOUND" and run.get("manifest_id") and run["manifest_id"] == record.get("manifest_id")):
        return [(CONTRADICTORY, "the run record does not name this mod")]
    found = [(CONTRADICTORY, f"{key}: this mod's line says {run.get(key)}, the run record {member.get(key)}")
             for key in _COMPARED if member is not None and run.get(key) is not None and run.get(key) != member.get(key)]
    if run.get("verdict") != "PASS":
        found.append((CONTRADICTORY, f"the run passed, and was then recorded again as {run.get('verdict')}"))
    if not mod_id:
        found.append((INCOMPLETE, "the mod's id is not known, so the manifest could not be compared"))
    if record.get("jvm_crashes"):
        found.append((CONTRADICTORY, "the run record lists a crash of Java during the run"))
    if run.get("manifest_id") != record.get("manifest_id"):
        found.append((CONTRADICTORY, "this mod's line and the run record name different manifests"))
    evidence = record.get("evidence") or {}
    seen = evidence.get("milestones") or {}
    if evidence.get("status") not in (None, "ACCEPTABLE") or evidence.get("problems"):
        found.append((CONTRADICTORY, f"the run's own evidence was judged {evidence.get('status')}: {'; '.join(map(str, evidence.get('problems') or ['no reason given']))}"))
    missing = [str(step) for step in evidence.get("expected_milestones") or [] if not seen.get(step)]
    if missing:
        found.append((INCOMPLETE, f"the run did not show: {', '.join(missing)}"))
    return found


def _against_manifest(run: dict, mod_id: object, logs: list[Path]) -> list[tuple[str, str]]:
    """The manifest file of the run, wherever a rig of this queue keeps it: the recorded one, and of these files."""
    name = str(run.get("test_id"))
    if not run.get("manifest_id"):
        return [(INCOMPLETE, "the run was recorded without a manifest of what was staged")]
    holding = [folder for folder in logs if (folder / f"{name}{MANIFEST_SUFFIX}").is_file()]
    if not holding:
        return [(UNAVAILABLE, "the run's manifest is not here")]
    found: list[tuple[str, str]] = []
    for folder in holding:
        try:
            manifest = read_manifest(folder.parent, name)
        except ManifestError as exc:
            found.append((CONTRADICTORY, f"the run's manifest cannot be trusted: {exc}"))
            continue
        if manifest["manifest_id"] != run["manifest_id"]:
            found.append((CONTRADICTORY, "the manifest of that name is another run's (the id was used again)"))
            continue
        target = (manifest.get("targets") or {}).get(str(mod_id))
        if not target:
            return [(CONTRADICTORY, "the run's manifest does not name this mod as one it tests")]
        if target.get("candidate_sha256") != run.get("shipped_sha256"):
            return [(CONTRADICTORY, "the run's manifest was made for other files of this mod")]
        return []  # the recorded manifest itself: a same-named one in another rig says nothing against it
    return found


def _against_log(record: dict, logs: list[Path]) -> list[tuple[str, str]]:
    log = (record.get("evidence") or {}).get("log") or {}
    if not log.get("sha256") or not log.get("path"):
        return [(INCOMPLETE, "the record does not say which log it judged")]
    named = Path(str(log["path"]))
    copies = [path for path in dict.fromkeys([named, *(folder / named.name for folder in logs)]) if path.is_file()]
    if not copies:
        return [(UNAVAILABLE, "the run's log is not here")]
    if any(sha256_file(path) == log["sha256"] for path in copies):
        return []
    return [(CONTRADICTORY, "the log of that name is not the one the run was judged by")]


def _of_the_run(workspace: Path, run: dict, logs: list[Path]) -> tuple[str, list[tuple[str, str]]]:
    """What the run is evidence of, and what its own files say against each other."""
    record, trouble = _record(workspace.parent / LIVE_DIR / f"{run.get('test_id')}.json")
    mod_id = None
    found = [trouble] if trouble else []
    kind = None
    if record is not None:
        named = _member(record, workspace.name)
        mod_id = (named if named is not None else read_mod_info(workspace / "working") or {}).get("id" if named is None else "mod_id")
        found += _against_record(run, record, workspace.name, mod_id) + _against_log(record, logs)
        kind = BOOT if (record.get("manifest") or {}).get("kind") == "boot" else LIVE
    if mod_id is not None or not run.get("manifest_id"):
        found += _against_manifest(run, mod_id, logs)
    return kind or UNREADABLE, found


def audit_workspace(workspace: Path, target_build: str | None, logs: list[Path]) -> dict:
    workspace = Path(workspace)
    status = live_status(workspace)
    declared = report_status(workspace / "working" / "reports" / "REVIVAL_REPORT.md")
    name, found, kind = status["status"], [], STATIC
    if name in _BY_STATUS:
        found.append((_BY_STATUS[name], status.get("reason") or _SAID.get(name, name)))
    runs = [r for r in read_records(workspace / "reports" / RUN_LOG).records if r.get("test_id") == status.get("test_id")]
    if status.get("test_id") and runs:
        kind, more = _of_the_run(workspace, runs[-1], logs)
        found += more
        build = status.get("game_build")
        if name == "CURRENT" and build == "not recorded":
            found.append((INCOMPLETE, "the game build of the run was not recorded"))
        elif name == "CURRENT" and target_build and build != target_build:
            found.append((STALE, f"tested on {build}; the target is {target_build}"))
    if name == "CURRENT" and declared != "LIVE_VALIDATED":
        found.append((CONTRADICTORY, f"the run passed, but the report says {declared or 'nothing'}"))
    if name == "NOT_TESTED" and declared is None:
        found.append((INCOMPLETE, "there is no revival report"))
    groups = {group for group, _text in found} or {SOUND}
    return {"mod": workspace.name, "verdict": next(g for g in ORDER if g in groups), "evidence": kind, "test_id": status.get("test_id"),
            "date": status.get("date"), "report": declared, "problems": [{"kind": group, "text": text} for group, text in found]}


def workspaces_of(queue: Path) -> tuple[list[Path], list[str], list[str]]:
    """Every workspace; the names of those the owner closed; and those of folders without a working copy to look at."""
    folders = [p for p in sorted(Path(queue).iterdir()) if p.is_dir() and not p.name.startswith("_")]
    every = [p for p in folders if (p / "working" / "mod_info.json").is_file()]
    closed = [p.name for p in every if report_status(p / "working" / "reports" / "REVIVAL_REPORT.md") in CLOSED_STATUSES]
    return [p for p in every if p.name not in closed], closed, [p.name for p in folders if p not in every]


def audit(queue: Path, target_build: str | None = None, *, names: list[str] | None = None, jobs: int = 1, quiet: bool = False) -> dict:
    queue = Path(queue).resolve()
    chosen, closed, without = workspaces_of(queue)
    if names:
        unknown = sorted(set(names) - {p.name for p in chosen})
        if unknown:
            raise ValueError(f"no open workspace named {', '.join(unknown)} in {queue}")
        chosen = [p for p in chosen if p.name in names]
    logs = sorted(p for p in queue.glob("_rig*/logs") if p.is_dir())
    by_name: dict[str, dict] = {}
    tasks = [(p.name, (p, target_build, logs)) for p in chosen]
    for name, row, seconds in side_by_side(audit_workspace, tasks, jobs):
        by_name[name] = row
        if not quiet:
            report(len(by_name), len(tasks), name, f"{row['verdict']} ({row['evidence']})", seconds)
    rows = [by_name[p.name] for p in chosen]
    return {"schema_version": 1, "mode": "EVIDENCE_AUDIT", "queue": str(queue), "target_build": target_build, "closed": closed, "without_working_copy": without,
            "counts": {verdict: sum(r["verdict"] == verdict for r in rows) for verdict in ORDER}, "mods": rows}


def lines_of(result: dict) -> list[str]:
    counts = ", ".join(f"{count} {verdict}" for verdict, count in result["counts"].items() if count) or "no workspace"
    lines = [f"Evidence of {len(result['mods'])} mod(s): {counts}.",
             f"Compared with {result['target_build']}." if result["target_build"] else "No target build is set, so the build of a run was not compared."]
    for kind, title in KINDS.items():
        rows = [r for r in result["mods"] if r["evidence"] == kind]
        if not rows:
            continue
        sound = [r["mod"] for r in rows if r["verdict"] == SOUND]
        lines += ["", f"{title} ({len(rows)}, {len(sound)} sound):"]
        for row in sorted(rows, key=lambda r: (ORDER.index(r["verdict"]), r["mod"])):
            if row["verdict"] != SOUND:
                lines.append(f"  {row['mod']}: {row['verdict']}" + (f" ({row['test_id']})" if row["test_id"] else ""))
                lines += [f"    {p['kind'].lower()}: {p['text']}" for p in row["problems"]]
    if result["without_working_copy"]:
        lines += ["", f"No working copy with a mod_info.json, so not looked at: {', '.join(result['without_working_copy'])}."]
    if result["closed"]:
        lines += ["", f"{len(result['closed'])} closed by the owner, not looked at (`--json` names them)."]
    return lines


def _target_build() -> str | None:
    from bridgeforge.targets import load_target, state_dir

    target = load_target(state_dir())
    return target["build"] if target else None


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("evidence-audit", help="is each mod's live-test evidence complete, consistent and current? Compares the report, the run line, the record, the manifest and the log; read-only")
    command.add_argument("queue", type=Path, nargs="?", default=None, help="the queue (default: In operation)")
    command.add_argument("--mod", action="append", metavar="WORKSPACE", help="only this workspace; may be repeated")
    command.add_argument("--build", metavar="BUILD", help="the game build a run must be of (default: the target)")
    command.add_argument("--json", action="store_true")
    command.add_argument("--quiet", action="store_true", help="no progress lines")
    add_jobs_argument(command)


def run_cli(args: argparse.Namespace) -> int:
    from bridgeforge.targets import TargetError

    try:
        result = audit(args.queue or paths.data_root() / "In operation", args.build or _target_build(), names=args.mod,
                       jobs=jobs_of(args), quiet=args.quiet)
    except (TargetError, ValueError, OSError) as exc:
        print(f"evidence-audit: {exc}")
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(lines_of(result)))
    if not result["mods"]:
        print(f"evidence-audit: no open workspace in {result['queue']}, so nothing was looked at", file=sys.stderr)
        return 2
    return 1 if result["counts"][CONTRADICTORY] or result["counts"][STALE] else 0

"""`bridgeforge revalidate-plan`: which archived groups a new build needs smoked, and which need a full live run (ROADMAP-3
item 95.11; order approved by the owner 2026-12-18, item 103).

On a new game build every archive in Done/ was validated on the old one. Playing all of them live again costs about five
minutes a group; most of them `target-impact` finds CLEAN. The plan therefore:

- keeps the groups the archives were live-validated in: an archive's group is the test id of the last live run its revival
  report records (`## Live run <id> (...)` or `## Live probe run <id> (...)`, in the order they were written; else the archive
  note's `Live-validated ... (test <id>)`; `archive` copies no `live_runs.jsonl`). An archive with no recorded
  run is a group of its own. The archive note's test id is compared with the report's and a disagreement is listed;
- smokes every group (`probe-group install N --stage-providers`, then `probe-group smoke`: boot to the main menu);
- adds a full live run (`probe-group live-queue --group N`) when any member's verdict is not CLEAN. A member with no verdict in
  the impact report, or one for another id or version (the archive was refreshed after the report), is not CLEAN either: it
  is planned live, its prerequisite is a new `target-impact` run, and the coverage line counts it as not read;
- lists each member's prerequisites: target-impact's own `next` (fixers, relink, hand port), verbatim, and a
  `restore-from-done` when the queue holds no workspace of that name (`install` and `live-queue` read `<queue>/<name>/working`).
  A group with a prerequisite other than restoring a workspace is `blocked`: its live run means something only after it.

The plan is a `probe-group` plan: `groups[].group` and each member's `workspace`, `mod_id` and `dependencies` are what
`install_group` and `live_queue` read, so both take the plan file as it is. It never suggests `--archive`.

Skipped by rule and named: `_` folders, archives the owner closed (SUPERSEDED, NOT_REVIVABLE; 95.15) and flat folders
(mod_info.json at the top of `Done/<X>/`, not written by `archive`; PARKED by the owner 2026-12-19, 100.20), the last with
their impact verdict, so a parked BREAKS stays visible. A folder holding no archived mod could not be read.

The planner reads Done/, the queue's folder names, the impact report and, with `--rig`, the mod ids in the rig's mods/. It
runs nothing and writes only the plan.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from bridgeforge import corpus_coverage as cov

SCHEMA_VERSION = 1
MODE = "REVALIDATE_PLAN"
CLEAN = "CLEAN"
NO_VERDICT = cov.Reason("no current target-impact verdict (none, or one for another id or version)", cov.UNREAD)
RESTORE = "bridgeforge restore-from-done"
# target-impact's own workspace step for an archive the queue already held (target_impact._workspace_for).
QUEUE_HOLDS = "the queue already holds"
_NOTE_TEST = re.compile(r"Live-validated [^\n(]*\(test ([^)\s]+)\)")


class RevalidatePlanError(ValueError):
    """An impact report or Done/ folder that cannot be read."""


def _report_test(archive: Path) -> str | None:
    from bridgeforge.previous_build import _LIVE_HEADING
    from bridgeforge.report_status import archive_report

    report = archive_report(archive)
    text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
    runs = [test for test, _ in _LIVE_HEADING.findall(text)]
    return runs[-1] if runs else None


def _note_test(archive: Path) -> str | None:
    note = archive / "ARCHIVE_NOTE.md"
    found = _NOTE_TEST.findall(note.read_text(encoding="utf-8", errors="replace")) if note.is_file() else []
    return found[-1] if found else None


def archive_group_key(archive: Path) -> dict:
    """`{"test_id", "source", "note"}`: the live run that validated the archive last (None when none is recorded) and the
    archive note's test id."""
    archive = Path(archive)
    note = _note_test(archive)
    for source, test in (("report", _report_test(archive)), ("note", note)):
        if test:
            return {"test_id": test, "source": source, "note": note}
    return {"test_id": None, "source": None, "note": note}


def _discover(done: Path) -> tuple[list[dict], list[dict]]:
    """(archives, skipped): each `Done/` child folder is one or the other."""
    from bridgeforge.archive import _version_text
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.report_status import closed_archive_status
    from bridgeforge.workspace_tools import _shipped_folder

    archives, skipped = [], []
    for folder in sorted(p for p in done.iterdir() if p.is_dir()):
        status = None
        if folder.name.startswith("_"):
            reason = cov.UNDERSCORE
        elif status := closed_archive_status(folder):
            reason = cov.CLOSED
        elif (folder / "mod_info.json").is_file():
            reason = cov.FLAT_UNSUPPORTED
        else:
            try:
                shipped = _shipped_folder(folder)
            except ValueError:
                shipped = None
            info = read_mod_info(shipped) if shipped is not None else None
            if info is not None and isinstance(info.get("id"), str) and info["id"]:
                deps = sorted({d["id"] for d in info.get("dependencies") or [] if isinstance(d, dict) and isinstance(d.get("id"), str)
                               and d["id"] and d["id"] != info["id"]})
                archives.append({"folder": folder, "id": info["id"], "version": _version_text(info.get("version")), "dependencies": deps,
                                 "total_conversion": str(info.get("totalConversion", "")).lower() == "true"})
                continue
            reason = cov.NO_MOD_ROOT
        skipped.append({"archive": folder.name, "reason": reason.text, "kind": reason.kind, "_reason": reason,
                        **({"status": status} if status else {})})
    return archives, skipped


def _records_by_archive(impact: dict, done: Path) -> dict[str, dict]:
    """Impact records of Done/'s archives by folder name. Matched by label (`Done/<name>`), not by path: the report may come
    from the other machine, and the queue holds workspaces with the same names."""
    found = {}
    for record in impact.get("records") or []:
        if not isinstance(record, dict):
            continue
        root, _, name = str(record.get("mod") or "").partition("/")
        if root == done.name and name and "/" not in name:
            found[name] = record
    return found


def _is_setup(step: str) -> bool:
    return step.startswith(RESTORE) or step.startswith(QUEUE_HOLDS)


def _member(archive: dict, record: dict | None, queue: Path, impact: dict, done: Path) -> dict:
    from bridgeforge.archive import _version_text

    folder: Path = archive["folder"]
    current = (record is not None and isinstance(record.get("verdict"), str) and record.get("id") == archive["id"]
               and _version_text(record.get("version")) == archive["version"])
    verdict = record["verdict"] if current else NO_VERDICT.text
    if not current:
        steps = [f'rerun target-impact, then plan again: bridgeforge target-impact "{impact.get("old_core")}" '
                 f'"{impact.get("new_core")}" "{done}" --write DIR'
                 + (f" (the report has {record.get('id')} {_version_text(record.get('version'))}, the archive {archive['version']})" if record else "")]
    else:
        # target-impact's own next, verbatim, except its workspace step: that one names the queue of the machine and the day the
        # report was made, so it is worked out again here.
        steps = [str(step) for step in record.get("next") or [] if not _is_setup(str(step))] if verdict != CLEAN else []
    if (queue / folder.name / "working").is_dir():
        steps.insert(0, f"{QUEUE_HOLDS} {queue / folder.name}: install tests that copy; if it changed since this archive "
                        f"(`done-audit` shows the archive STALE), restore the archive over it with `{RESTORE} ... --for-retarget`")
    else:
        steps.insert(0, f'{RESTORE} "{folder}" --queue "{queue}" --for-retarget')
    return {"workspace": folder.name, "mod_id": archive["id"], "version": archive["version"], "dependencies": archive["dependencies"],
            "total_conversion": archive["total_conversion"], "archive": str(folder), "verdict": verdict,
            "fixers_only": bool(current and record.get("fixers_only")), "steps": steps, "current": current}


def _rig_ids(rig: Path | None) -> set[str] | None:
    """Mod ids installed in the rig's mods/ (read only), or None when no rig is given or it has no mods/."""
    from bridgeforge.probe.probe_group import rig_mod_ids

    mods = Path(rig) / "mods" if rig else None
    return set(rig_mod_ids(mods)) if mods is not None and mods.is_dir() else None


def _missing_dependencies(members: list[dict], rig_ids: set[str] | None, rig: Path | None) -> None:
    """A dependency neither the rig nor the group provides is a prerequisite: `install_group` stages only the providers
    `probe-group plan` found, and this plan finds none, so such a group would not boot (review 2026-12-19)."""
    if rig_ids is None:
        return
    in_group = {m["mod_id"] for m in members}
    for member in members:
        for dep in member["dependencies"]:
            if dep not in rig_ids and dep not in in_group:
                member["steps"].append(f"dependency {dep} is not in the rig ({rig}): install its provider there first")


def _commands(number: int, live: bool, plan_path: str, queue: Path, rig: Path | None) -> list[str]:
    rig_arg = f' --rig "{rig}"' if rig else ""
    commands = [f'bridgeforge probe-group install {number} --plan "{plan_path}" --queue "{queue}"{rig_arg} --stage-providers',
                f'bridgeforge probe-group smoke --queue "{queue}"{rig_arg}']
    if live:
        commands.append(f'bridgeforge probe-group live-queue --plan "{plan_path}" --queue "{queue}"{rig_arg} --group {number}')
    return commands


def _group(members: list[dict], test_id: str | None) -> dict:
    live = any(m["verdict"] != CLEAN for m in members)
    return {"validated_by": test_id, "smoke": True, "live": live,
            "reasons": [{"workspace": m["workspace"], "verdict": m["verdict"]} for m in members if m["verdict"] != CLEAN],
            "prerequisites": [{"workspace": m["workspace"], "steps": m["steps"], "fixers_only": m["fixers_only"]}
                              for m in members if m["steps"]],
            "blocked": any(not _is_setup(step) for m in members for step in m["steps"]),
            "members": [{k: v for k, v in m.items() if k not in ("steps", "current")} for m in members]}


def plan_revalidation(impact: dict, done: Path, queue: Path, *, plan_path: Path | None = None, rig: Path | None = None) -> dict:
    """The plan (see the module docstring). `plan_path` fills in the commands' text; `rig` too, and its mods/ is read (never
    written) for dependencies no member provides."""
    done, queue = Path(done).expanduser().resolve(), Path(queue).expanduser().resolve()
    if not done.is_dir():
        raise RevalidatePlanError(f"{done} is not a directory.")
    archives, skipped = _discover(done)
    records = _records_by_archive(impact, done)
    for skip in skipped:
        if skip["_reason"] is cov.FLAT_UNSUPPORTED and skip["archive"] in records:
            skip["verdict"] = records[skip["archive"]].get("verdict")
    rig_ids = _rig_ids(rig)
    by_key: dict[str, list[dict]] = {}
    keys, disagree, unread = {}, [], []
    for archive in archives:
        name = archive["folder"].name
        member = _member(archive, records.get(name), queue, impact, done)
        if not member["current"]:
            unread.append(NO_VERDICT)
        key = archive_group_key(archive["folder"])
        if key["source"] == "report" and key["note"] and key["note"] != key["test_id"]:
            disagree.append({"archive": name, "report": key["test_id"], "note": key["note"]})
        group_key = key["test_id"] or f"\0solo:{name}"  # no recorded run: a group of its own
        keys[group_key] = key["test_id"]
        by_key.setdefault(group_key, []).append(member)
    for members in by_key.values():
        _missing_dependencies(members, rig_ids, rig)
    groups = [_group(sorted(members, key=lambda m: m["workspace"].casefold()), keys[k]) for k, members in by_key.items()]
    groups.sort(key=lambda g: (not g["live"], g["validated_by"] is None, g["validated_by"] or "", g["members"][0]["workspace"].casefold()))
    shown_plan = str(plan_path) if plan_path else "PLAN.json"
    for number, group in enumerate(groups, 1):
        group["group"] = number
        group["commands"] = _commands(number, group["live"], shown_plan, queue, rig)
    ready = [g["group"] for g in groups if g["live"] and not g["blocked"]]
    rig_arg = f' --rig "{rig}"' if rig else ""
    coverage = cov.tally(len(archives) - len(unread), [s["_reason"] for s in skipped] + unread)
    return {
        "schema_version": SCHEMA_VERSION, "mode": MODE, "done": str(done), "queue": str(queue),
        "impact": {"old_core": impact.get("old_core"), "new_core": impact.get("new_core")},
        "groups": [{"group": g["group"], **{k: v for k, v in g.items() if k != "group"}} for g in groups],
        "summary": {"groups": len(groups), "archives": len(archives), "smoke_only": sum(not g["live"] for g in groups),
                    "live": sum(g["live"] for g in groups), "live_blocked": sum(g["live"] and g["blocked"] for g in groups),
                    "smoke_only_blocked": sum(not g["live"] and g["blocked"] for g in groups),
                    "no_recorded_run": sum(g["validated_by"] is None for g in groups)},
        "live_queue": (f'bridgeforge probe-group live-queue --plan "{shown_plan}" --queue "{queue}"{rig_arg} '
                       + " ".join(f"--group {n}" for n in ready)) if ready else None,
        "skipped": [{k: v for k, v in s.items() if k != "_reason"} for s in skipped],
        "note_disagrees": disagree, "coverage": coverage,
        "note": "Nothing was run. Smoke every group; run live only the groups marked live, after their prerequisites. "
                "Never pass --archive from this plan: recording is the owner's decision per batch.",
    }


def render(plan: dict) -> str:
    s = plan["summary"]
    lines = [f"# Re-validation plan: {s['groups']} groups, {s['archives']} archives", "",
             f"Old core: `{plan['impact']['old_core']}`", f"New core: `{plan['impact']['new_core']}`", "",
             f"Smoke every group. Full live: {s['live']} group(s), {s['live_blocked']} of them blocked until their prerequisites "
             f"are done; smoke only: {s['smoke_only']}, {s['smoke_only_blocked']} of them blocked (a dependency the rig lacks); groups with "
             f"no recorded live run: {s['no_recorded_run']}.", "",
             cov.line(plan["coverage"]), "", plan["note"], ""]
    if plan.get("live_queue"):
        lines += ["Live runs ready now (after each group's restore step):", "", f"    {plan['live_queue']}", ""]
    lines += ["## Groups", ""]
    for g in plan["groups"]:
        kind = ("full live" if g["live"] else "smoke only") + (" (blocked)" if g["blocked"] else "")
        lines.append(f"### Group {g['group']}: {kind}; validated by {g['validated_by'] or 'no recorded live run'}")
        lines.append("Members: " + ", ".join(f"{m['workspace']} ({m['verdict']})" for m in g["members"]))
        for p in g["prerequisites"]:
            lines.append(f"- {p['workspace']} first:")
            lines += [f"  - `{step}`" if step.startswith("bridgeforge ") else f"  - {step}" for step in p["steps"]]
        lines += [f"- `{c}`" for c in g["commands"]] + [""]
    if plan["skipped"]:
        lines += ["## Skipped", ""]
        lines += [f"- {s['archive']}: {s['reason']}" + (f" ({s['status']})" if s.get("status") else "")
                  + (f"; target-impact verdict {s['verdict']}" if s.get("verdict") else "") for s in plan["skipped"]]
        lines.append("")
    if plan["note_disagrees"]:
        lines += ["## Archive notes naming another run than the report", ""]
        lines += [f"- {d['archive']}: report {d['report']}, note {d['note']}" for d in plan["note_disagrees"]] + [""]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("revalidate-plan", help="plan re-validation on a new build from a TARGET_IMPACT.json: smoke every "
                                     "archived group, a full live run where a member is not CLEAN, with prerequisites; runs nothing "
                                     "(ROADMAP-3 95.11)")
    command.add_argument("--impact", type=Path, required=True, help="TARGET_IMPACT.json from `target-impact` (old build to new) over Done/")
    command.add_argument("--done", type=Path, help="the archive folder (default: <data root>/Done)")
    command.add_argument("--queue", type=Path, help="where restored workspaces go (default: In operation beside Done/)")
    command.add_argument("--rig", type=Path, help="the rig: named in the printed commands, and its mods/ is read (never written) to list dependencies it lacks")
    command.add_argument("--write", type=Path, metavar="FILE", help="write the plan JSON (a probe-group plan) and a .md beside it")
    command.add_argument("--json", action="store_true")
    cov.add_argument(command)


def run_cli(args: argparse.Namespace) -> int:
    from bridgeforge.paths import done_dir
    from bridgeforge.safeio import atomic_write_json, atomic_write_text

    done = Path(args.done) if args.done else done_dir()
    queue = Path(args.queue) if args.queue else done.parent / "In operation"
    if args.write and args.write.suffix.lower() == ".md":
        print("bridgeforge: --write names the plan JSON; the .md is written beside it.", file=sys.stderr)
        return 2
    try:
        impact = json.loads(Path(args.impact).read_text(encoding="utf-8"))
        if not isinstance(impact, dict) or not isinstance(impact.get("records"), list):
            raise RevalidatePlanError(f"{args.impact} is not a TARGET_IMPACT.json (no records list).")
        plan = plan_revalidation(impact, done, queue, plan_path=args.write.resolve() if args.write else None, rig=args.rig)
    except (RevalidatePlanError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        atomic_write_json(args.write, plan, indent=2, ensure_ascii=False)
        atomic_write_text(args.write.with_suffix(".md"), render(plan))
        print(f"Written: {args.write}", file=sys.stderr)
    print(json.dumps(plan, indent=2, ensure_ascii=False) if args.json else render(plan), end="")
    return cov.finish(plan["coverage"], cov.limit(args))

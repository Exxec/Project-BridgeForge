"""`bridgeforge revalidate-plan`: which archived groups a new build needs smoked, and which need a full live run (ROADMAP-3
item 95.11; order approved by the owner 2026-12-18, item 103).

On a new game build every archive in Done/ was validated on the old one. Playing all of them live again costs about five
minutes a group; most of them `target-impact` finds CLEAN. The plan therefore:

- keeps the groups the archives were live-validated in: an archive's group is the test id of the last live run its revival
  report records (`## Live run <id> (...)` or `## Live probe run <id> (...)`, in the order they were written; else the archive
  note's `Live-validated ... (test <id>)`; `archive` copies no `live_runs.jsonl`). An archive with no recorded
  run is a group of its own. The archive note's test id is compared with the report's and a disagreement is listed;
- starts with `done-audit` on the current code (owner 2026-12-19);
- exempts a group whose members' last recorded live run was on the target build, by the build that run's core reported;
- smokes every other group (`probe-group install N --stage-providers`, then `probe-group smoke`: boot to the main menu), after
  `target-impact` and `retarget --apply` over its CLEAN members' queue copies, so the run tests the version to be archived;
- adds a full live run (`probe-group live-queue --group N`) when any member's verdict is not CLEAN. A member with no verdict in
  the impact report, or one for another id or version (the archive was refreshed after the report), is not CLEAN either: it
  is planned live, its prerequisite is a new `target-impact` run, and the coverage line counts it as not read;
- lists each member's prerequisites: target-impact's own `next` (fixers, relink, hand port), verbatim; a `restore-from-done
  --for-retarget` when the queue's copy is missing, behind the archive, or the same version with other files; a `check` where
  nothing decides it; "newer than archive" for a copy at a later, unarchived version, which is smoked as it is and archived
  after it passes (`revalidate_steps.queue_copy`, owner 2026-12-19); with `--rig`, providers `probe-group plan`'s resolver
  finds, in the queue, then Done/'s live-validated archives, then the outside sources, are staged, a provider the rig's mods/
  already holds is listed with its folder and version (`providers_held`), and a dependency none covers is listed; without
  `--rig` the sources' providers are listed (`providers_no_rig`) and nothing is staged or blocked (95.11 follow-up,
  2026-12-20). A group with a prerequisite other than a restore, a check or that note is `blocked`.

The plan is a `probe-group` plan: `groups[].group` and each member's `workspace`, `mod_id` and `dependencies` are what
`install_group` and `live_queue` read, so both take the plan file as it is. It never suggests `--archive`.

Skipped by rule and named: `_` folders, archives the owner closed (SUPERSEDED, NOT_REVIVABLE; 95.15) and flat folders
(mod_info.json at the top of `Done/<X>/`, not written by `archive`; PARKED by the owner 2026-12-19, 100.20), the last with
their impact verdict, so a parked BREAKS stays visible. A folder holding no archived mod could not be read.

The planner reads Done/, the queue's mod_info and revival reports, the impact report, a done-audit and, with `--rig`, the
rig's mods/ and the provider sources. It runs nothing and writes only the plan. It is exempt from the per-item progress and
checkpoint rule (owner 2026-12-19; `progress.NOT_LONG_RUNNING`).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from bridgeforge import corpus_coverage as cov
from bridgeforge.probe import revalidate_steps as steps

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


def _report_run(archive: Path) -> tuple[str | None, str | None]:
    """(test id, build its core reported) of the last live run the revival report records."""
    from bridgeforge.previous_build import _LIVE_HEADING
    from bridgeforge.report_status import archive_report

    report = archive_report(archive)
    text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
    runs = _LIVE_HEADING.findall(text)
    return (runs[-1][0], steps.run_build(runs[-1][1])) if runs else (None, None)


def _note_test(archive: Path) -> str | None:
    note = archive / "ARCHIVE_NOTE.md"
    found = _NOTE_TEST.findall(note.read_text(encoding="utf-8", errors="replace")) if note.is_file() else []
    return found[-1] if found else None


def archive_group_key(archive: Path) -> dict:
    """`{"test_id", "source", "note", "build"}`: the live run that validated the archive last (None when none is recorded), the
    archive note's test id, and the build that run's core reported (only a revival report heading records it)."""
    archive = Path(archive)
    note = _note_test(archive)
    test, build = _report_run(archive)
    if test:
        return {"test_id": test, "source": "report", "note": note, "build": build}
    if note:
        return {"test_id": note, "source": "note", "note": note, "build": None}
    return {"test_id": None, "source": None, "note": note, "build": None}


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
                archives.append({"folder": folder, "shipped": shipped, "id": info["id"], "version": _version_text(info.get("version")), "dependencies": deps,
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
    return step.startswith((RESTORE, QUEUE_HOLDS, steps.CHECK, steps.NEWER))


def _member(archive: dict, record: dict | None, queue: Path, impact: dict, done: Path, audit: dict[str, dict] | None) -> dict:
    from bridgeforge.archive import _version_text

    folder: Path = archive["folder"]
    current = record if (record is not None and isinstance(record.get("verdict"), str) and record.get("id") == archive["id"]
                         and _version_text(record.get("version")) == archive["version"]) else None
    verdict = current["verdict"] if current else NO_VERDICT.text
    if not current:
        todo = [f'rerun target-impact, then plan again: bridgeforge target-impact "{impact.get("old_core")}" '
                 f'"{impact.get("new_core")}" "{done}" --write DIR'
                 + (f" (the report has {record.get('id')} {_version_text(record.get('version'))}, the archive {archive['version']})" if record else "")]
    else:
        # target-impact's own next, verbatim, except its workspace step: that one names the queue of the machine and the day the
        # report was made, so it is worked out again here.
        todo = [str(step) for step in current.get("next") or [] if not _is_setup(str(step))] if verdict != CLEAN else []
    # The queue's copy is restored only when it differs from the archive by evidence (revalidate_steps.queue_copy).
    copy = steps.queue_copy(archive, queue, audit)
    return {"workspace": folder.name, "mod_id": archive["id"], "version": archive["version"], "dependencies": archive["dependencies"],
            "total_conversion": archive["total_conversion"], "archive": str(folder), "verdict": verdict,
            "fixers_only": bool(current and current.get("fixers_only")), "queue_copy": copy,
            "steps": steps.queue_steps(archive, copy, queue, done) + todo, "current": current}


def _commands(group: dict, plan_path: str, queue: Path, rig: Path | None, impact: dict, members: list[dict], build: str | None) -> list[str]:
    """Retarget the CLEAN members to the plan's target build, then install with their providers and smoke; live only where a
    member is not CLEAN."""
    if group["exempt"]:
        return []
    number, rig_arg = group["group"], f' --rig "{rig}"' if rig else ""
    out_dir = str(Path(plan_path).parent / f"retarget-group-{number}") if plan_path != "PLAN.json" else f"retarget-group-{number}"
    if not build and any(m["verdict"] == CLEAN for m in members):
        group["notes"].append("no retarget step: the target build was not read from the impact's new core (retarget names it, "
                              "never target.json's)")
    commands = steps.retarget_commands(members, impact, queue, out_dir, build) + [
        f'bridgeforge probe-group install {number} --plan "{plan_path}" --queue "{queue}"{rig_arg} --stage-providers',
        f'bridgeforge probe-group smoke --queue "{queue}"{rig_arg}']
    if group["live"]:
        commands.append(f'bridgeforge probe-group live-queue --plan "{plan_path}" --queue "{queue}"{rig_arg} --group {number}')
    return commands


def _group(members: list[dict], key: dict, target_build: str | None) -> dict:
    """One group. Exempt when every member's last recorded run was on the target build, as its core reported (owner 2026-12-19)."""
    exempt = ({"test_id": key["test_id"], "build": target_build}
              if target_build and all(k["build"] == target_build and k["source"] == "report" for k in key["keys"]) else None)
    live = not exempt and any(m["verdict"] != CLEAN for m in members)
    todo = [] if exempt else [m for m in members if m["steps"]]
    providers = sorted({steps.provider_label(p) for m in members for p in m.get("stage_providers") or []}) if not exempt else []
    # The plan names every provider a smoke runs against (95.11 follow-up, 2026-12-20), not only the ones it stages.
    held = sorted({steps.held_label(p) for m in members for p in m.get("rig_providers") or []}) if not exempt else []
    no_rig = sorted({steps.provider_label(p) for m in members for p in m.get("providers_no_rig") or []}) if not exempt else []
    return {"validated_by": key["test_id"], "exempt": exempt, "smoke": not exempt, "live": live,
            "reasons": [{"workspace": m["workspace"], "verdict": m["verdict"]} for m in members if m["verdict"] != CLEAN],
            "prerequisites": [{"workspace": m["workspace"], "steps": m["steps"], "fixers_only": m["fixers_only"]} for m in todo],
            "blocked": any(not _is_setup(step) for m in todo for step in m["steps"]), "providers": providers,
            "providers_held": held, "providers_no_rig": no_rig, "notes": [],
            "members": [{k: v for k, v in m.items() if k not in ("steps", "current")} for m in members]}


def _note_archived_providers(groups: list[tuple[dict, list[dict]]]) -> None:
    """A provider staged from Done/ whose mod another group smokes from its queue copy: both land in the rig's mods/ (install
    leaves a group's members there), and `stage_providers` refuses a rig copy that differs, so the order matters (review
    2026-12-19: ORA, staged from its archive for GRP2D, is smoked as its newer queue copy in its own group)."""
    smoked = {m["mod_id"]: group["group"] for group, members in groups if not group["exempt"] for m in members}
    for group, members in groups:
        for provider in sorted({(p["mod_id"], p["source"]) for m in members for p in m.get("stage_providers") or []
                                if p.get("provided_by") == "Done" and p["mod_id"] in smoked and smoked[p["mod_id"]] != group["group"]}):
            group["notes"].append(f"{provider[0]} is staged from its archive ({provider[1]}), and group {smoked[provider[0]]} smokes its "
                                  f"queue copy: run this group first, or remove group {smoked[provider[0]]}'s copy from the rig's mods/ "
                                  "before it (stage_providers will not overwrite a differing copy)")


def _summary(groups: list[dict], archives: int) -> dict:
    tested = [g for g in groups if not g["exempt"]]
    members = [m for g in tested for m in g["members"]]
    return {"groups": len(groups), "archives": archives, "exempt": len(groups) - len(tested),
            "smoke_only": sum(not g["live"] for g in tested), "live": sum(g["live"] for g in tested),
            "live_blocked": sum(g["live"] and g["blocked"] for g in tested),
            "smoke_only_blocked": sum(not g["live"] and g["blocked"] for g in tested),
            "no_recorded_run": sum(g["validated_by"] is None for g in groups),
            "restores": sum(m["queue_copy"]["state"] in ("absent", "differs") for m in members),
            "checks": sum(m["queue_copy"]["state"] == "check" for m in members),
            "newer": sum(m["queue_copy"]["state"] == "newer" for m in members),
            "retargets": sum(m["verdict"] == CLEAN for m in members),
            "providers_staged": len({p["mod_id"] for m in members for p in m.get("stage_providers") or []}),
            "providers_held": len({p["mod_id"] for m in members for p in m.get("rig_providers") or []})}


def plan_revalidation(impact: dict, done: Path, queue: Path, *, plan_path: Path | None = None, rig: Path | None = None,
                      target_build: str | None = None, provider_sources: list[Path] | tuple = (), audit: dict | None = None) -> dict:
    """The plan (see the module docstring). `plan_path` fills in the commands' text; `rig` too, and its mods/ is read (never
    written) for dependencies, with `provider_sources` as `probe-group plan` takes them. `target_build` (the build the new core
    reports) exempts groups already live-validated on it; `audit` (a DONE_AUDIT.json of this Done/ and queue) says which
    queue copies of the same version differ from their archive."""
    done, queue = Path(done).expanduser().resolve(), Path(queue).expanduser().resolve()
    if not done.is_dir():
        raise RevalidatePlanError(f"{done} is not a directory.")
    archives, skipped = _discover(done)
    records = _records_by_archive(impact, done)
    audited = steps.audit_by_archive(audit, done, queue)
    for skip in skipped:
        if skip["_reason"] is cov.FLAT_UNSUPPORTED and skip["archive"] in records:
            skip["verdict"] = records[skip["archive"]].get("verdict")
    by_key: dict[str, list[dict]] = {}
    keys: dict[str, dict] = {}
    disagree, unread = [], []
    for archive in archives:
        name = archive["folder"].name
        member = _member(archive, records.get(name), queue, impact, done, audited)
        if not member["current"]:
            unread.append(NO_VERDICT)
        key = archive_group_key(archive["folder"])
        if key["source"] == "report" and key["note"] and key["note"] != key["test_id"]:
            disagree.append({"archive": name, "report": key["test_id"], "note": key["note"]})
        group_key = key["test_id"] or f"\0solo:{name}"  # no recorded run: a group of its own
        keys.setdefault(group_key, {"test_id": key["test_id"], "keys": []})["keys"].append(key)
        by_key.setdefault(group_key, []).append(member)
    resolver = steps.ProviderResolver(rig, queue, list(provider_sources), steps.archive_providers(archives))
    for members in by_key.values():
        resolver.resolve(members)
    ordered = {k: sorted(members, key=lambda m: m["workspace"].casefold()) for k, members in by_key.items()}
    pairs = [(_group(ordered[k], keys[k], target_build), ordered[k]) for k in ordered]
    pairs.sort(key=lambda gm: (bool(gm[0]["exempt"]), not gm[0]["live"], gm[0]["validated_by"] is None, gm[0]["validated_by"] or "",
                                gm[0]["members"][0]["workspace"].casefold()))
    shown_plan = str(plan_path) if plan_path else "PLAN.json"
    for number, (group, members) in enumerate(pairs, 1):
        group["group"] = number
        group["commands"] = _commands(group, shown_plan, queue, rig, impact, members, target_build)
        # After install, before the smoke: whether the enabled mods link against each other (95.11 follow-up, 2026-12-20). Over
        # the 62 RC10 groups it found two references that fail only when their code runs, both in groups whose smoke passed,
        # so it reports and does not gate the smoke.
        group["link_check"] = None if group["exempt"] else f'bridgeforge probe-group links --queue "{queue}"' + (f' --rig "{rig}"' if rig else "")
    _note_archived_providers(pairs)
    groups = [group for group, _ in pairs]
    ready = [g["group"] for g in groups if g["live"] and not g["blocked"]]
    rig_arg = f' --rig "{rig}"' if rig else ""
    coverage = cov.tally(len(archives) - len(unread), [s["_reason"] for s in skipped] + unread)
    return {
        "schema_version": SCHEMA_VERSION, "mode": MODE, "done": str(done), "queue": str(queue),
        "impact": {"old_core": impact.get("old_core"), "new_core": impact.get("new_core")}, "target_build": target_build,
        "done_audit": ({"used": True, "code": (audit or {}).get("code")} if audited is not None else
                       {"used": False, "why": "none given" if audit is None else "an audit of another Done/ or queue"}),
        # Owner 2026-12-19: done-audit first, on the current code; its STALE records decide which same-version copies differ.
        "first_steps": [f'bridgeforge done-audit --done "{done}" --queue "{queue}" --vanilla-core @target'],
        "groups": [{"group": g["group"], **{k: v for k, v in g.items() if k != "group"}} for g in groups],
        "summary": _summary(groups, len(archives)),
        "live_queue": (f'bridgeforge probe-group live-queue --plan "{shown_plan}" --queue "{queue}"{rig_arg} '
                       + " ".join(f"--group {n}" for n in ready)) if ready else None,
        "skipped": [{k: v for k, v in s.items() if k != "_reason"} for s in skipped],
        "note_disagrees": disagree, "coverage": coverage,
        "note": "Nothing was run. Run the first steps, then smoke every group not exempt; run live only the groups marked live, after their prerequisites. "
                "Never pass --archive from this plan: recording is the owner's decision per batch.",
    }


def render(plan: dict) -> str:
    s = plan["summary"]
    lines = [f"# Re-validation plan: {s['groups']} groups, {s['archives']} archives", "",
             f"Old core: `{plan['impact']['old_core']}`", f"New core: `{plan['impact']['new_core']}`", "",
             f"Smoke every group not exempt. Full live: {s['live']} group(s), {s['live_blocked']} of them blocked until their prerequisites "
             f"are done; smoke only: {s['smoke_only']}, {s['smoke_only_blocked']} of them blocked (a dependency the rig lacks); groups with "
             f"no recorded live run: {s['no_recorded_run']}; exempt (already live-validated on {plan['target_build'] or 'the target'}): "
             f"{s['exempt']}.", "",
             f"Before the smoke runs: {s['restores']} restore(s), {s['checks']} copy(ies) to check, {s['newer']} copy(ies) newer than "
             f"the archive (smoked as they are, never restored over), {s['retargets']} CLEAN member(s) to retarget, "
             f"{s['providers_staged']} provider(s) to stage, {s['providers_held']} the rig already holds.", "",
             cov.line(plan["coverage"]), "", plan["note"], "", "## First", ""]
    lines += [f"1. `{step}`" for step in plan["first_steps"]] + [""]
    if plan.get("live_queue"):
        lines += ["Live runs ready now (after each group's restore step):", "", f"    {plan['live_queue']}", ""]
    lines += ["## Groups", ""]
    for g in plan["groups"]:
        kind = (f"exempt: live-validated on {g['exempt']['build']} ({g['exempt']['test_id']})" if g["exempt"] else
                ("full live" if g["live"] else "smoke only") + (" (blocked)" if g["blocked"] else ""))
        lines.append(f"### Group {g['group']}: {kind}; validated by {g['validated_by'] or 'no recorded live run'}")
        lines.append("Members: " + ", ".join(f"{m['workspace']} ({m['verdict']}; queue copy {m['queue_copy']['state']})"
                                             for m in g["members"]))
        lines += [f"- stage provider {p}" for p in g["providers"]] + [f"- provider the rig holds: {p}" for p in g["providers_held"]]
        lines += [f"- provider (no rig's mods/ was read, so whether to stage it is not known): {p}" for p in g["providers_no_rig"]]
        lines += [f"- note: {n}" for n in g["notes"]]
        for p in g["prerequisites"]:
            lines.append(f"- {p['workspace']} first:")
            lines += [f"  - `{step}`" if step.startswith("bridgeforge ") else f"  - {step}" for step in p["steps"]]
        for command in g["commands"]:
            lines.append(f"- `{command}`")
            if g.get("link_check") and command.startswith("bridgeforge probe-group install "):
                # Straight after install: a later live-queue changes the rig's enabled mods (review 2026-12-20).
                lines.append(f"- then check links (reports references that fail when their code runs; does not gate the smoke): `{g['link_check']}`")
        lines.append("")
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
    command.add_argument("--rig", type=Path, help="the rig: named in the printed commands, and its mods/ is read (never written) to "
                         "find the dependencies it lacks and their providers")
    command.add_argument("--provider-source", action="append", type=Path, default=None, metavar="MODS_DIR",
                         help="a mods/ folder providers may be staged from, as `probe-group plan` takes it (default: the same as there); repeatable")
    command.add_argument("--done-audit", type=Path, metavar="FILE", help="a DONE_AUDIT.json of this Done/ and queue (default: "
                         "<done>/DONE_AUDIT.json when present): its STALE records say which same-version queue copies to restore")
    command.add_argument("--write", type=Path, metavar="FILE", help="write the plan JSON (a probe-group plan) and a .md beside it")
    command.add_argument("--json", action="store_true")
    cov.add_argument(command)


def _cli_inputs(args: argparse.Namespace, done: Path, impact: dict) -> dict:
    """The target build the impact's new core reports, the done-audit and the provider sources."""
    from bridgeforge import game_version
    from bridgeforge.probe.probe_group import DEFAULT_PROVIDER_SOURCES

    new_core = impact.get("new_core")
    audit_path = args.done_audit or (done / "DONE_AUDIT.json")
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if args.done_audit or audit_path.is_file() else None
    sources = args.provider_source if args.provider_source is not None else [p for p in DEFAULT_PROVIDER_SOURCES if p.is_dir()]
    if isinstance(audit, dict):
        audit = {**audit, steps.AUDIT_TIME: audit_path.stat().st_mtime}  # a copy changed after it is a check, not "same"
    return {"target_build": game_version.core_game_version(Path(new_core)) if isinstance(new_core, str) and new_core else None,
            "audit": audit if isinstance(audit, dict) else None, "provider_sources": sources}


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
        plan = plan_revalidation(impact, done, queue, plan_path=args.write.resolve() if args.write else None, rig=args.rig,
                                 **_cli_inputs(args, done, impact))
    except (RevalidatePlanError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        atomic_write_json(args.write, plan, indent=2, ensure_ascii=False)
        atomic_write_text(args.write.with_suffix(".md"), render(plan))
        print(f"Written: {args.write}", file=sys.stderr)
    print(json.dumps(plan, indent=2, ensure_ascii=False) if args.json else render(plan), end="")
    return cov.finish(plan["coverage"], cov.limit(args))

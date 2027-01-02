"""Revival queue, escalation and changelog commands (ROADMAP 70 H2.1)."""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import BrokenExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from .agent_command import DEFAULT_AGENT
from .parallel import positive_int
from .paths import data_root

if TYPE_CHECKING:
    from .progress import Checkpoint


def add_parser(subcommands) -> None:
    review_cmd = subcommands.add_parser("revive-review", help="every fix revive applied since a date, as diffs against the first backup, with placement checks (lookup guards, jar-source edits)")
    review_cmd.add_argument("queue", type=Path)
    review_cmd.add_argument("--since", required=True, help="YYYY-MM-DD")
    review_cmd.add_argument("--json", action="store_true")
    modlog_cmd = subcommands.add_parser("mod-changelog", help="MOD_CHANGELOG.md: bigger updates to revived mods by date (archive adds one per archived mod)")
    modlog_sub = modlog_cmd.add_subparsers(dest="modlog_command", required=True)
    modlog_add = modlog_sub.add_parser("add", help="add one line under its date")
    modlog_add.add_argument("mod", help="the mod's display name")
    modlog_add.add_argument("text", help="what changed, one line")
    modlog_add.add_argument("--version")
    modlog_add.add_argument("--date", help="YYYY-MM-DD (default today)")
    modlog_add.add_argument("--file", type=Path, help="default: <repo>/MOD_CHANGELOG.md")
    modlog_seed = modlog_sub.add_parser("seed", help="one 'archived' line per Done/*/ARCHIVE_NOTE.md, under its archive date")
    modlog_seed.add_argument("--done", type=Path, help="default: <repo>/Done")
    modlog_seed.add_argument("--file", type=Path)
    ready_cmd = subcommands.add_parser("ready-list", help="the queue's mods ready for live testing (revival report READY_FOR_LIVE_TEST and latest revive UNATTENDED_DONE), with how to launch them")
    ready_cmd.add_argument("queue", type=Path)
    ready_cmd.add_argument("--json", action="store_true")
    rq_cmd = subcommands.add_parser("revive-queue", help="run revive across a queue: all workspaces, those never revived, or those with a given last status; progress lines, resumable, writes REVIVE_QUEUE.json")
    rq_cmd.add_argument("queue", type=Path)
    rq_cmd.add_argument("--only-status", action="append", default=[], metavar="STATUS", help="only workspaces whose last revive status is this (e.g. ESCALATED); repeatable")
    rq_cmd.add_argument("--never-revived", action="store_true", help="only workspaces with no REVIVE.json yet")
    rq_cmd.add_argument("--apply", action="store_true")
    rq_cmd.add_argument("--draft-report", action="store_true")
    rq_cmd.add_argument("--vanilla-core", type=Path)
    rq_cmd.add_argument("--restart", action="store_true", help="ignore an earlier run's checkpoint")
    rq_cmd.add_argument("--jobs", type=int, default=1, help="workspaces revived side by side (each writes only its own workspace; default 1)")
    rq_cmd.add_argument("--quiet", action="store_true", help="no per-workspace progress lines on stderr")
    rq_cmd.add_argument("--json", action="store_true")
    revive_cmd = subcommands.add_parser("revive", help="run the mechanical part of a revival unattended (scan, permitted fixers, rescan, until nothing changes) and write escalation packets for the rest (roadmap P15 item 2)")
    revive_cmd.add_argument("workspace", type=Path, help="a workspace folder holding working/mod_info.json")
    revive_cmd.add_argument("--apply", action="store_true", help="write fixes into working/ (default: dry run; reports and packets are still written)")
    revive_cmd.add_argument("--approve", action="append", default=[], metavar="FINDING_ID", help="approve this fixer for this run even though its findings are not all SAFE; repeatable")
    revive_cmd.add_argument("--policy", type=Path, help="standing fixer approvals (default: AUTOMATION_POLICY.json in the workspace's parent folder)")
    revive_cmd.add_argument("--vanilla-core", type=Path, help="the target build's starsector-core (@target): enables the loose-script compile check and the fixers that compare against vanilla")
    revive_cmd.add_argument("--target", help="target game version for mod_info.json (default: the --vanilla-core's own version, read from its starfarer_obf.jar; else 0.98a-RC8)")
    revive_cmd.add_argument("--max-rounds", type=int, default=5)
    revive_cmd.add_argument("--providers", type=Path, action="append", default=[], help="where to look for mods that provide missing content, for the options in missing-content packets (default: the workspace's queue folder and its rig's mods); the scan and --draft-report's compile check also resolve libraries there; repeatable")
    revive_cmd.add_argument("--reference-core", type=Path, help="the older starsector-core the mod was made for (default: the installed core matching the original mod_info gameVersion): variant-op-over-budget trims only what the target pushed over, src-to-jar proves src/ against it, missing-content packets propose renamed replacements")
    revive_cmd.add_argument("--relink-from", type=Path, metavar="CORE", help="the starsector-core the working copy's jars link against, for obf-relink of renamed game internals (default: the installed core whose version is exactly working/mod_info gameVersion); obf-relink applies only with --approve obf-relink")
    revive_cmd.add_argument("--lib", type=Path, action="append", default=[], help="a library jar the mod compiles against without declaring it (LazyLib, Nexerelin, ...), for src-to-jar; repeatable")
    revive_cmd.add_argument("--provider-index", type=Path, help="saved `provider-index build` output, as for dependency-substitutes")
    revive_cmd.add_argument("--draft-report", action="store_true", help="when the run ends UNATTENDED_DONE, draft REVIVAL_REPORT.md/REVIVAL_PLAN.md with revival-report-draft (written only with --apply, never over an existing report unless bump-version extended it: that pair is kept as REVIVAL_*.<old version>.md and redrafted; needs --vanilla-core for its compile check)")
    revive_cmd.add_argument("--json", action="store_true")
    esc_cmd = subcommands.add_parser("escalation", help="list, show, verify or run the escalation packets revive wrote (roadmap P15 item 3)")
    esc_sub = esc_cmd.add_subparsers(dest="escalation_command", required=True)
    esc_list = esc_sub.add_parser("list", help="the workspace's packets")
    esc_show = esc_sub.add_parser("show", help="print a packet as its agent prompt or owner question")
    esc_verify = esc_sub.add_parser("verify", help="rescan and say whether the packet's finding is gone with no new actionable findings")
    esc_verify.add_argument("--working", type=Path, help="check this copy instead of <workspace>/working (an agent's sandbox)")
    esc_run = esc_sub.add_parser("run", help="run an AI agent on a packet in a throwaway copy; only a verified result is kept")
    esc_run.add_argument("--agent", default=DEFAULT_AGENT, help=f'the agent command; it gets the packet on stdin and BF_PACKET/BF_PROMPT/BF_NOTE/BF_WORKING in its environment (default: "{DEFAULT_AGENT}"; a `claude` missing from PATH resolves to the binary bundled with the VS Code extension)')
    esc_run.add_argument("--apply", action="store_true", help="copy a verified result into working/ (backups kept)")
    esc_run.add_argument("--reference-core", type=Path, help="with --apply, for a source compiled into a jar: the starsector-core the mod was made for, to prove the rebuild (default: what revive used)")
    esc_run.add_argument("--lib", type=Path, action="append", default=[], help="with --apply, for a source compiled into a jar: a library jar it needs (repeatable; default: what revive used)")
    esc_run.add_argument("--auto-accept", action="store_true", help="NOT ENABLED yet: refuses, naming the prerequisites (item 75 R1, R2, R4). The report-only ELIGIBLE / NOT ELIGIBLE verdict is in `escalation review`")
    esc_run.add_argument("--retries", type=int, default=1, help="re-runs after a failed attempt, with the failure appended (default 1)")
    esc_run.add_argument("--timeout", type=int, default=1800, help="seconds per attempt")
    esc_apply = esc_sub.add_parser("apply", help="copy an attempt already VERIFIED (and reviewed) into working/, without re-running the agent")
    esc_apply.add_argument("--attempt", type=int, help="which attempt (default: the newest VERIFIED one)")
    esc_apply.add_argument("--patch-class", action="store_true", help="the attempt edits jar sources: patch just the edited classes into their jar (patch-jar-class checks) and copy the sources back")
    esc_apply.add_argument("--allow-removed", action="append", default=[], help="with --patch-class: a member whose removal is intended (fields moved to per-ship state); repeatable")
    esc_apply.add_argument("--rebuild-jar", action="store_true", help="the attempt edits jar sources: rebuild the jar from them (refused on any lost class or member, on a translation the sources would undo, and when the jar in working/ changed since the attempt) and install it")
    esc_rule = esc_sub.add_parser("rule", help="record one owner ruling for a finding id across the queue: accept it in every escalated mod's baseline, or approve its fixer as a standing approval")
    esc_rule.add_argument("finding")
    esc_rule.add_argument("queue", type=Path)
    esc_rule.add_argument("--accept", action="store_true")
    esc_rule.add_argument("--approve-fixer", action="store_true")
    esc_rule.add_argument("--reason", required=True)
    esc_rule.add_argument("--json", action="store_true")
    esc_accept = esc_sub.add_parser("accept", help="accept one mod's findings as authored: add them to its baseline and the reason (the evidence) to reports/ESCALATION_REVIEW.md")
    esc_accept.add_argument("workspace", type=Path)
    esc_accept.add_argument("selectors", nargs="+", help="FINDING_ID or FINDING_ID:FILE_PART (a substring of the finding's file)")
    esc_accept.add_argument("--reason", required=True, help="why it is right as written, with the evidence")
    esc_accept.add_argument("--json", action="store_true")
    esc_queue = esc_sub.add_parser("queue",help="across a queue: which findings block the ESCALATED mods, and which mods one decision would clear; writes ESCALATIONS_BY_FINDING.md")
    esc_queue.add_argument("queue", type=Path)
    esc_queue.add_argument("--quiet", action="store_true", help="no per-workspace progress lines on stderr")
    esc_queue.add_argument("--json", action="store_true")
    esc_triage = esc_sub.add_parser("triage", help="the open decision packets across a queue, grouped by the decision they wait on: mods each group would clear, shared evidence, near-matching standing rulings and ready-to-run commands (printed, never run; ROADMAP 80.7)")
    esc_triage.add_argument("queue", type=Path)
    esc_triage.add_argument("--write", type=Path, metavar="DIR", help="write ESCALATION_TRIAGE.json and .md into DIR")
    esc_triage.add_argument("--json", action="store_true")
    esc_sheet = esc_sub.add_parser("sheet", help="one CSV answering every open decision-tier finding across a queue, grouped by question, with earlier rulings as precedent (three agreeing rulings only suggest an answer); --apply records the answered rows through `escalation rule`, plus standing rulings for mods that meet the versioned-predicate rules")
    esc_sheet.add_argument("queue", type=Path, nargs="?", help="the queue folder (for --apply it is read from the sheet when omitted)")
    esc_sheet_mode = esc_sheet.add_mutually_exclusive_group(required=True)
    esc_sheet_mode.add_argument("--write", type=Path, metavar="SHEET.csv", help="write the decision sheet")
    esc_sheet_mode.add_argument("--apply", type=Path, metavar="SHEET.csv", help="apply the answered rows (an untouched suggestion is not an answer unless confirm=yes) and eligible standing rulings")
    esc_sheet.add_argument("--quiet", action="store_true", help="no per-workspace progress lines on stderr")
    esc_sheet.add_argument("--json", action="store_true")
    esc_revoke = esc_sub.add_parser("revoke", help="withdraw one ruling by id (see ESCALATION_RULINGS.jsonl); standing applications derived from it fall with it and the baseline keys they added are removed. A mod that cannot be reached, and a copy no ruling names that holds one of the keys, is named (exit code 1); the same command goes on with the first, --also cleans the second. --fixer withdraws a fixer approval recorded without an id (ROADMAP-3 98.23 h)")
    esc_revoke.add_argument("queue", type=Path)
    esc_revoke.add_argument("ruling_id", nargs="?", help="the ruling's id (omit with --fixer)")
    esc_revoke.add_argument("--fixer", metavar="FIXER_ID", help="take this fixer out of AUTOMATION_POLICY.json (a dated backup is kept) and log a dated revokes_fixer line; refused when no standing approval exists, or when one with a ruling id does (revoke that by id)")
    esc_revoke.add_argument("--reason", required=True)
    esc_revoke.add_argument("--renamed", action="append", default=[], metavar="OLD=NEW", help="a workspace the ruling names OLD is now called NEW; refused while OLD exists; repeatable")
    esc_revoke.add_argument("--also", action="append", default=[], metavar="NAME", help="take the keys out of this workspace too, which no ruling names (a copy of the mod); works on a finished revocation; repeatable")
    esc_revoke.add_argument("--json", action="store_true")
    esc_prune = esc_sub.add_parser("prune", help="drop the mod copy inside each finished agent attempt (scratch/escalations/<packet>/attempt-N/working), keeping prompt, note, output and the changed files; dry run unless --apply (ROADMAP-3 92.36)")
    esc_prune.add_argument("workspace", type=Path)
    esc_prune.add_argument("--apply", action="store_true")
    esc_prune.add_argument("--json", action="store_true")
    for command in (esc_list, esc_show, esc_verify, esc_run, esc_apply):
        command.add_argument("workspace", type=Path)
        command.add_argument("--json", action="store_true")
    for command in (esc_show, esc_verify, esc_run, esc_apply):
        command.add_argument("packet", nargs="?" if command is esc_run else None, help="packet id (see `escalation list`)")
    esc_run.add_argument("--all", action="store_true", help="run every agent packet in turn; an interrupted run resumes after the last packet that finished, whatever its outcome (name a packet to run it again)")
    esc_run.add_argument("--jobs", type=positive_int, default=1, metavar="N", help="with --all: run N packets side by side, each with its own agent and copy (default 1). Not with --apply: a packet is compared with working/, which another packet's fix would change under it; apply the verified ones afterwards with `escalation apply`, where the second of two packets on one file must be run again")
    esc_run.add_argument("--quiet", action="store_true", help="with --all: no per-packet progress lines on stderr")
    esc_run.add_argument("--watch-dir", type=Path, action="append", default=[], help="a directory the agent must not touch (e.g. the session's memory folder); what changed in it during the run is reported, whoever wrote it; repeatable")
    esc_review = esc_sub.add_parser("review", help="write reports/ESCALATION_REVIEW_SHEET.md: each packet's newest attempt with its diff and flags for changes that need a human (removed hints, Random/save logic, loop rewrites, swallowed exceptions)")
    esc_review.add_argument("workspace", type=Path)
    esc_review.add_argument("--json", action="store_true")


def _packets_side_by_side(args: argparse.Namespace, names: list[str], checkpoint: Checkpoint) -> list[dict]:
    """`run_packets` with --jobs above 1 (93.17): the packets the checkpoint lacks, a few agents at a time. This process alone writes
    the checkpoint and the ledger, as each packet finishes (a packet that raises leaves no ledger line for its earlier attempts); the results come back in the packets' order."""
    from bridgeforge.escalation import escalation
    from bridgeforge.parallel import side_by_side
    from bridgeforge.progress import report
    from bridgeforge.revive import append_ledger

    results: dict[str, dict] = {}
    for name in names:
        if (saved := checkpoint.get(name)) is not None:
            results[name] = saved
            if not args.quiet:
                report(len(results), len(names), name, saved["outcome"], None)
    tasks = [(name, (args.workspace, name, args.agent, args.retries, args.timeout, args.reference_core, args.lib or None))
             for name in names if name not in results]
    for name, result, seconds in side_by_side(_run_one_packet, tasks, args.jobs):
        for entry in escalation.ledger_entries(result):
            append_ledger(args.workspace, entry)
        checkpoint.add(name, result)
        results[name] = result
        if not args.quiet:
            report(len(results), len(names), name, result["outcome"], seconds)
    return [results[name] for name in names]


def _run_one_packet(workspace: Path, name: str, agent: str, retries: int, timeout: int, reference_core: Path | None, libs: list[Path] | None) -> dict:
    """One packet in a worker process; the ledger line is the parent's to write."""
    from bridgeforge.escalation import escalation

    return escalation.run_packet(workspace, name, agent, retries=retries, timeout=timeout, reference_core=reference_core, libs=libs, ledger=False)


def run_packets(args: argparse.Namespace, names: list[str]) -> list[dict]:
    """Run each packet in turn. With --all: one progress line per packet, and finished packets go to a checkpoint beside the
    packets, so an interrupted run resumes after the last packet that finished (ROADMAP-3 96.5 A3). An agent attempt can take
    half an hour; `--all` used to run every packet with no output until the end and keep nothing when stopped.
    The header holds every option that changes a run and each packet file's SHA-256, so packets that `revive` wrote afresh
    in between are run again, not skipped."""
    import hashlib
    import time

    from bridgeforge.escalation import escalation
    from bridgeforge.progress import Checkpoint, report

    def packet_digest(name: str) -> str | None:
        try:
            return hashlib.sha256((escalation.packets_dir(args.workspace) / f"{name}.json").read_bytes()).hexdigest()
        except OSError:
            return None  # a missing packet: run_packet says so

    path = escalation.packets_dir(args.workspace) / "run-all.partial.jsonl" if args.all else None
    header = {"command": "escalation run --all", "workspace": str(Path(args.workspace).resolve()), "packets": names,
              "agent": args.agent, "apply": bool(args.apply), "retries": args.retries, "timeout": args.timeout,
              "auto_accept": bool(args.auto_accept), "reference_core": str(args.reference_core or ""), "libs": [str(lib) for lib in args.lib],
              "packet_sha256": {name: packet_digest(name) for name in names} if path else {}}
    if getattr(args, "jobs", 1) > 1:
        with Checkpoint(path, header) as checkpoint:
            results = _packets_side_by_side(args, names, checkpoint)
            checkpoint.finish()
        return results
    results = []
    with Checkpoint(path, header) as checkpoint:
        for number, name in enumerate(names, 1):
            started = time.perf_counter()
            result = checkpoint.get(name)
            seconds = None
            if result is None:
                result = escalation.run_packet(args.workspace, name, args.agent, apply=args.apply, retries=args.retries,
                                               timeout=args.timeout, auto_accept=args.auto_accept, reference_core=args.reference_core, libs=args.lib or None)
                checkpoint.add(name, result)
                seconds = time.perf_counter() - started
            if args.all and not args.quiet:
                report(number, len(names), name, result["outcome"], seconds)
            results.append(result)
        checkpoint.finish()
    return results


def _run_revive_review(args: argparse.Namespace) -> int:
    from .workspace_tools import review_applied
    result = review_applied(args.queue, args.since)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"{result['applied']} applied fix(es) since {args.since}; {len(result['flagged'])} flagged")
    for row in result["flagged"]:
        print(f"  {row['workspace']}: {row['finding']} {row['file']}: {', '.join(row['flags'])}")
    if result["auto_accepted"]:
        print(f"{len(result['auto_accepted'])} escalation attempt(s) auto-accepted without a person since {args.since} (review these):")
        for row in result["auto_accepted"]:
            print(f"  {row['workspace']}: {row['packet']} ({', '.join(row['changed'])})")
    return 0


def _run_mod_changelog(args: argparse.Namespace) -> int:
    from .mod_changelog import DEFAULT_PATH, add_entry, seed_from_archives
    if args.modlog_command == "add":
        print(add_entry(args.mod, args.text, version=args.version, day=args.date, path=args.file))
    else:
        done_dir = args.done or data_root() / "Done"
        print(f"{seed_from_archives(done_dir, args.file or DEFAULT_PATH)} line(s) added to {args.file or DEFAULT_PATH}")
    return 0


def _run_ready_list(args: argparse.Namespace) -> int:
    from bridgeforge.probe.probe_group import ProbeGroupError, ready_workspaces
    try:
        ready = ready_workspaces(args.queue)
    except ProbeGroupError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    rows = []
    for workspace in ready:
        revive_record = workspace / "reports" / "revive" / "REVIVE.json"
        compiled = json.loads(revive_record.read_text(encoding="utf-8")).get("compile_checked") if revive_record.is_file() else None
        rows.append({"workspace": workspace.name, "compile_checked": compiled})
    if args.json:
        print(json.dumps({"ready": rows, "count": len(rows)}, indent=2))
        return 0
    print(f"{len(rows)} mod(s) ready for live testing:")
    for row in rows:
        print(f"  {row['workspace']}" + ("" if row["compile_checked"] else "  (revive did not compile-check it)"))
    if rows:
        print(f'Next: bridgeforge probe-group plan "{args.queue}", then install a group and `.\\tools\\bf-test.ps1 launch <TESTID>`.')
    return 0


def _run_revive_queue(args: argparse.Namespace) -> int:
    from .revive_queue import revive_queue
    result = revive_queue(args.queue, only_status=set(args.only_status) or None, never_revived=args.never_revived, apply=args.apply,
                          draft_report=args.draft_report, vanilla_core=args.vanilla_core, quiet=args.quiet, restart=args.restart,
                          jobs=args.jobs)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(result["counts"].items(), key=lambda kv: str(kv[0]))))
        print(f"Written: {result['result_path']}")
    return 0


def _run_revive(args: argparse.Namespace) -> int:
    from .revive import ReviveError, render as render_revive, revive
    try:
        result = revive(args.workspace, target=args.target, vanilla_core=args.vanilla_core, policy_path=args.policy,
                        approve=args.approve, apply=args.apply, max_rounds=args.max_rounds, draft_report=args.draft_report,
                        providers=args.providers, provider_index=args.provider_index, reference_core=args.reference_core, libs=args.lib,
                        relink_from=args.relink_from)
    except (ReviveError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_revive(result), end="\n" if args.json else "")
    # ROADMAP-3 104.6: a fixer whose tool could not build or run fails the command, with its reason, so a batch notices; only
    # when this run would have applied it (owner 2026-12-19): a dry run or an unapproved fixer is reported and exits 0.
    for item in result.get("fixers_not_run") or []:
        print(f"bridgeforge: the fixer {item['finding']} could not run: {item['reason']}" + ("" if item.get("fails_run", True) else
              " (a dry run or an unapproved fixer: it does not fail this run)"), file=sys.stderr)
    return 1 if any(item.get("fails_run", True) for item in result.get("fixers_not_run") or []) else 0


def _run_escalation(args: argparse.Namespace) -> int:
    if args.escalation_command == 'rule':
        from bridgeforge.escalation.escalation_queue import rule
        try:
            entry = rule(args.queue, args.finding, accept=args.accept, approve_fixer=args.approve_fixer, reason=args.reason)
        except (ValueError, OSError) as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(entry, indent=2, ensure_ascii=False) if args.json else
              f"Ruling recorded ({entry['ruling']}) for {entry['finding']}: {len(entry['mods'])} mod baseline(s) updated. Re-run revive-queue --only-status ESCALATED to apply.")
        return 0
    if args.escalation_command == 'accept':
        from bridgeforge.escalation.escalation_queue import accept_in_mod
        try:
            entry = accept_in_mod(args.workspace, args.selectors, args.reason)
        except (ValueError, OSError) as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(entry, indent=2, ensure_ascii=False) if args.json else
              f"Accepted {len(entry['keys'])} finding(s) as authored in {entry['baseline']}. Re-run revive to apply.")
        return 0
    if args.escalation_command == 'queue':
        from bridgeforge.escalation.escalation_queue import summarize_queue
        result = summarize_queue(args.queue, quiet=args.quiet)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            for row in result["findings"][:15]:
                print(f"{len(row['only_blocker']):4} only / {len(row['mods']):4} mods  {row['finding']} ({row['tier']}, {row['kind']})")
            print(f"Escalated mods: {result['escalated']}. Written: {result['result_md']}")
        return 0
    if args.escalation_command == 'triage':
        from bridgeforge.escalation.escalation_triage import summary, triage, write_result
        if not args.queue.expanduser().is_dir():
            print(f"bridgeforge: no queue folder at {args.queue}", file=sys.stderr)
            return 2
        result = triage(args.queue)
        written = write_result(result, args.write) if args.write else None
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        print(summary(result))
        print(f"{len(result['groups'])} group(s). Written: {written['md']}" if written else f"{len(result['groups'])} group(s); pass --write DIR for the commands.")
        return 0
    if args.escalation_command == 'revoke':
        from bridgeforge.escalation.escalation_revoke import revocation_text, revoke_fixer_approval, revoke_ruling
        if (args.ruling_id is None) == (args.fixer is None):
            print("bridgeforge: escalation revoke takes a ruling id or --fixer FIXER_ID, not both or neither.", file=sys.stderr)
            return 2
        try:
            if args.fixer:
                result = revoke_fixer_approval(args.queue, args.fixer, args.reason)
                print(json.dumps(result, indent=2) if args.json
                      else f"Revoked the approval of fixer {result['revoked_fixer']}; policy backup: {result['backup']}.")
                return 0
            pairs = [text.partition("=") for text in args.renamed]
            if any(not (old and new) for old, _, new in pairs):
                raise ValueError("--renamed takes OLD=NEW, two workspace names.")
            result = revoke_ruling(args.queue, args.ruling_id, args.reason, renamed={old: new for old, _, new in pairs}, also=args.also)
        except (ValueError, OSError) as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2) if args.json else revocation_text(result))
        return 0 if result["finished"] else 1
    if args.escalation_command == 'sheet':
        from bridgeforge.escalation.escalation_sheet import SheetError, applied_text, apply_sheet, write_sheet
        try:
            if args.write:
                if args.queue is None:
                    raise SheetError("--write needs the queue folder.")
                result = write_sheet(args.queue, args.write, quiet=args.quiet)
                text = f"{result['rows']} question(s) for {result['mods']} mod(s), {result['prefilled']} suggested from precedent, {result['standing']} mod(s) eligible for a standing ruling. Written: {result['sheet']}"
            else:
                result = apply_sheet(args.apply, args.queue)
                text = applied_text(result)
        except (SheetError, OSError) as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else text)
        return 1 if args.apply and (result["errors"] or result["unused"] or result["standing_refused"]) else 0
    if args.escalation_command == 'review':
        from bridgeforge.escalation.escalation_review import review_sheet
        result = review_sheet(args.workspace)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(f"{len(result['reviews'])} attempt(s) reviewed; flagged: {', '.join(result['flagged']) or 'none'}" + (f"\n  {result['sheet']}" if result["sheet"] else ""))
        return 0
    from bridgeforge.escalation.escalation import EscalationError, list_packets, load_packet, verify
    from .revive import render_packet
    try:
        if args.escalation_command == "prune":
            from bridgeforge.escalation.prune import prune_sandboxes
            result = prune_sandboxes(args.workspace, apply=args.apply)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                done = [a for a in result["attempts"] if a["state"] != "KEPT"]
                print(f"{'Pruned' if args.apply else 'Would prune'} {len(done)} attempt sandbox(es), "
                      f"{result['bytes_freed'] / 1_000_000:.1f} MB; kept {len(result['attempts']) - len(done)}.")
                kept: dict[str, list[str]] = {}
                for item in result["attempts"]:
                    if item["state"] == "KEPT":
                        kept.setdefault(item["reason"], []).append(f"{item['packet']} attempt {item['attempt']}")
                for why, names in kept.items():
                    print(f"  kept, {why}: {', '.join(names)}")
            return 0
        if args.escalation_command == "list":
            packets = list_packets(args.workspace)
            if args.json:
                print(json.dumps(packets, indent=2, ensure_ascii=False))
            for packet in [] if args.json else packets:
                print(f"{packet['id']}  {packet['kind']:5}  {packet['tier']:10}  {packet.get('file') or '(mod-wide)'}")
            return 0
        if args.escalation_command == "show":
            packet = load_packet(args.workspace, args.packet)
            print(json.dumps(packet, indent=2, ensure_ascii=False) if args.json else render_packet(packet), end="\n" if args.json else "")
            return 0
        if args.escalation_command == "verify":
            packet = load_packet(args.workspace, args.packet)
            working = args.working or Path(packet["workspace"]) / "working"
            result = verify(packet, working.expanduser().resolve())
            print(json.dumps(result, indent=2) if args.json else f"{result['status']}: {args.packet}" + "".join(f"\n  {r}" for r in [*result["reasons"], *(f"note: {n}" for n in result["notes"])]))
            return 0 if result["status"] == "PASS" else 1
        if args.escalation_command == "apply":
            from bridgeforge.escalation.escalation import apply_verified
            result = apply_verified(args.workspace, args.packet, attempt=args.attempt, rebuild_jar=args.rebuild_jar,
                                    patch_classes=args.patch_class, allow_removed=args.allow_removed)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(f"APPLIED: {result['packet']} attempt {result['attempt']} (verified again first)")
                for note in result["verify"].get("notes") or []:
                    print(f"  note: {note}")
                for item in result["written"]:
                    print(f"  {item['path']}" + (f" (backup {item['backup']})" if item.get("backup") else ""))
                uncovered = (result["rebuilt_jar"] or {}).get("classes_without_source") or []
                if uncovered:
                    print(f"  {len(uncovered)} class(es) of the jar have no source and keep their old bytes: {', '.join(uncovered[:10])}")
            return 0
        from bridgeforge.escalation.escalation import jar_only

        if args.jobs > 1 and (args.apply or args.auto_accept or not args.all):
            raise EscalationError("--jobs runs --all's packets side by side without applying them: a packet is compared with working/, which another "
                                  "packet's fix would change under it. Leave out --apply, then `escalation apply` the verified ones.")
        local_only = []
        if args.all:
            # A packet whose only files are jar entries ("x.jar!path/Cls.class") cannot be fixed in an agent sandbox:
            # it has no jar, javap or python (Fast Engine Rendering and Magellan Protectorate agents changed nothing,
            # 2026-09-30). --all leaves them out and lists them for the main session; naming one still runs it.
            agent_packets = [p for p in list_packets(args.workspace) if p["kind"] == "agent"]
            local_only = [p["id"] for p in agent_packets if jar_only(p)]
            names = [p["id"] for p in agent_packets if p["id"] not in local_only]
            for name in local_only:
                print(f"SKIPPED (jar-only, fix in the main session): {name}", file=sys.stderr)
            if not names and local_only:
                return 0
        else:
            names = [args.packet]
        if not names or names == [None]:
            raise EscalationError("Name a packet, or pass --all.")
        from bridgeforge.escalation.escalation_review import diff_snapshots, review_sheet, snapshot_dir
        watched = {d: snapshot_dir(d) for d in args.watch_dir}
        from bridgeforge.escalation.escalation import run_lock
        with run_lock(args.workspace):
            results = run_packets(args, names)
        for directory, before in watched.items():
            touched = diff_snapshots(before, snapshot_dir(directory))
            if any(touched.values()):
                # Comparing before and after cannot name the writer: the parent session's own memory notes were blamed on the agent (92.8).
                print(f"WARNING: {directory} changed during the agent run (by the agent, or by anything else writing there meanwhile, "
                      f"such as the session that started it): {json.dumps(touched)}", file=sys.stderr)
        review = review_sheet(args.workspace)
        if review["flagged"] and not args.json:
            print(f"Review first (flagged): {', '.join(review['flagged'])} -> {review['sheet']}", file=sys.stderr)
    except (EscalationError, OSError, BrokenExecutor) as exc:  # BrokenExecutor: a --jobs worker died; finished packets are in the checkpoint
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    for result in [] if args.json else results:
        last = result["attempts"][-1]
        print(f"{result['outcome']}: {result['packet']} after {len(result['attempts'])} attempt(s)" + (" [AUTO-ACCEPTED]" if result.get("auto_accepted") else "") + "".join(f"\n  {r}" for r in last["reasons"]))
        if result.get("auto_accept_blocked"):
            print(f"  not auto-accepted: {result['auto_accept_blocked']}")
        rebuild = result.get("jar_rebuild") or {}
        for jar in rebuild.get("built") or []:
            print(f"  rebuilt {jar} with the fix: {', '.join(rebuild.get('classes') or [])}")
        for why in rebuild.get("refused") or []:
            print(f"  NOT IN THE JAR: the game still runs the old class. {why}")
    accepted = [r["packet"] for r in results if r.get("auto_accepted")]
    if args.auto_accept and not args.json:
        print(f"Auto-accepted {len(accepted)} of {len(results)} packet(s)" + (": " + ", ".join(accepted) if accepted else "") + "; the rest wait in the review sheet.")
    return 0 if all(r["outcome"] in ("VERIFIED", "APPLIED") and not r.get("not_applied") and not (r.get("jar_rebuild") or {}).get("refused") for r in results) else 1


_HANDLERS = {
    "revive-review": _run_revive_review,
    "mod-changelog": _run_mod_changelog,
    "ready-list": _run_ready_list,
    "revive-queue": _run_revive_queue,
    "revive": _run_revive,
    "escalation": _run_escalation,
}


def run_cli(args: argparse.Namespace) -> int:
    handler = _HANDLERS.get(args.command)
    return handler(args) if handler is not None else 2

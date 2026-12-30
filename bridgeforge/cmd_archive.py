"""Archive, intake, promote and release commands (ROADMAP 70 H2.1)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .parallel import add_jobs_argument, jobs_of
from .archive_intake import inspect_zip_archive, stage_zip_archive
from .build_tag import apply_build_tag, BuildTagError, DEFAULT_LABEL, record_current_manifest
from .intake import intake_archive
from .project_board import project_board, render_board, write_board
from .promote import promote_mod
from .release import release_mod, ReleaseError
from .paths import data_root, state_dir
from .targets import TargetError, load_target, target_core


def add_parser(subcommands) -> None:
    archive_cmd = subcommands.add_parser("archive", help="package a finished revival into Done/<Mod>/: mod folder, zip, original, reports and an archive note (needs a licence decision; never deletes the workspace)")
    archive_cmd.add_argument("workspace", type=Path)
    archive_cmd.add_argument("--done", type=Path, help="default: <repo>/Done")
    archive_cmd.add_argument("--policy", type=Path)
    archive_cmd.add_argument("--refresh", action="store_true", help="replace an existing archive of this mod in Done/: the old one is moved to Done/_replaced-<date>/<Mod>[-N], never deleted, and put back if the new write fails (only a folder holding an ARCHIVE_NOTE.md directly inside Done/)")
    archive_cmd.add_argument("--readme-copy", action="store_true", help="also write <zip>-with-readme.zip and readme.txt for this archive")
    archive_cmd.add_argument("--allow-unexplained", metavar="REASON", help="archive past the dropped-feature and content-parity refusals, recording REASON (at least 20 characters) and the refused items in ARCHIVE_NOTE.md")
    archive_cmd.add_argument("--json", action="store_true")
    archive_preflight = subcommands.add_parser("archive-preflight", help="inspect a ZIP archive without extracting it")
    archive_preflight.add_argument("archive", type=Path)
    archive_preflight.add_argument("--output", type=Path)
    archive_preflight.add_argument("--original", type=Path, help="the author's unpacked mod: warn about data/ files it has that the archive lacks")
    archive_stage = subcommands.add_parser("archive-stage", help="extract a preflight-safe ZIP into a new explicit destination")
    archive_stage.add_argument("archive", type=Path)
    archive_stage.add_argument("--output", required=True, type=Path)
    archive_stage.add_argument("--select-root", help="one preflight candidate mod root when the archive contains multiple")
    archive_stage.add_argument("--manifest-output", type=Path, help="optional manifest path outside the staged directory")
    intake_cmd = subcommands.add_parser("intake", help="preserve a ZIP and create a fresh convention-layout assessment copy")
    intake_cmd.add_argument("archive", type=Path, nargs="+", help="mod ZIPs, .7z or .rar archives (read with 7-Zip) or raw mod folders (an archive or folder is zipped into In operation/_raw-zips/ first and left alone); with --from-mods, loose mod names")
    intake_cmd.add_argument("--from-mods", type=Path, help="a mods folder: each source that is not a path is matched to one of its folders by name words (\"koch\" -> Everybody loves KoC-1.05.49a); a tie or no match is refused")
    intake_cmd.add_argument("--repo-root", type=Path, default=Path.cwd())
    intake_cmd.add_argument("--name", help="portable mod folder name (default: sanitized metadata id)")
    intake_cmd.add_argument("--selected-root", help="exact ZIP mod-root candidate when ambiguous")
    intake_cmd.add_argument("--archaeology", action="store_true", help="also collect static D0 discovery evidence")
    intake_cmd.add_argument("--strip-junk", action="store_true", help="when the only preflight hazards are junk members (*~, desktop.ini, copies), intake <name>-clean.zip without exactly those; the raw archive is kept and the dropped list recorded in intake.json")
    intake_cmd.add_argument("--json", action="store_true")
    board_cmd = subcommands.add_parser("board", help="read-only declared-evidence status board; missing evidence remains unknown")
    board_cmd.add_argument("--repo-root", type=Path, default=Path.cwd())
    board_cmd.add_argument("--write", nargs="?", const=True, default=False, type=Path, metavar="FILE", help="write STATUS.generated.json/.md; never replaces manual STATUS.md (with --live-pending: write the plan to FILE)")
    board_cmd.add_argument("--json", action="store_true")
    board_cmd.add_argument("--live-pending", action="store_true", help="instead of the evidence board: read each --repos DIR's gates.json and print one rig session plan (markdown)")
    board_cmd.add_argument("--repos", nargs="+", type=Path, default=[], help="repo directories holding gates.json (with --live-pending)")
    promote_cmd = subcommands.add_parser("promote", help="stage/audit a release and retain prior builds; dry-run by default")
    promote_cmd.add_argument("mod", help="folder name under In operation (not a source path)")
    promote_cmd.add_argument("--repo-root", type=Path, default=Path.cwd())
    for option in ("original", "baseline", "behavior-diff", "behavior-risks", "behavior-unknowns"):
        promote_cmd.add_argument("--" + option, required=True, type=Path)
    for option in ("expected-changes", "vanilla-core", "rig", "corpus-dir", "policy"):
        promote_cmd.add_argument("--" + option, type=Path)
    promote_cmd.add_argument("--apply", action="store_true")
    promote_cmd.add_argument("--json", action="store_true")
    release_cmd = subcommands.add_parser("release", help="run the release gates and, with --apply and all gates passing, package the mod (dry run by default)")
    release_cmd.add_argument("mod_dir", type=Path)
    release_cmd.add_argument("--original", required=True, type=Path, help="original jar or archive for jar-audit")
    release_cmd.add_argument("--baseline", required=True, type=Path, help="reviewed scan baseline; any new MANUAL finding blocks")
    release_cmd.add_argument("--out-dir", required=True, type=Path)
    release_cmd.add_argument("--vanilla-core", type=Path)
    release_cmd.add_argument("--rig", type=Path, help="rig copy of the mod for the copy-drift gate")
    release_cmd.add_argument("--corpus-dir", type=Path, help="save corpus to re-check (default: In operation/save_corpus/<mod-id>/)")
    for command in (promote_cmd, release_cmd):
        command.add_argument("--mods", type=Path, help="the mods folder the corpus saves are loaded with, so the names of their other mods are recognised")
    release_cmd.add_argument("--policy", type=Path, help="licence policy JSON (default: bundled release_policy.json)")
    release_cmd.add_argument("--behavior-diff", type=Path, help="D5 behavior-diff JSON; required by the D-series release gate")
    release_cmd.add_argument("--behavior-risks", type=Path, help="D1 risks.json consumed by the behavior release gate")
    release_cmd.add_argument("--behavior-unknowns", type=Path, help="D1 unknowns.json consumed by the behavior release gate")
    release_cmd.add_argument("--expected-changes", type=Path, help="D4 expected-changes.json used for validation and release notes")
    release_cmd.add_argument("--apply", action="store_true", help="write the release (only if every gate passes)")
    release_cmd.add_argument("--json", action="store_true")
    policy_cmd = subcommands.add_parser("release-policy", help="show or record a mod's publishing decision in release_policy.json (read by the release gate and dependency-substitutes)")
    policy_sub = policy_cmd.add_subparsers(dest="policy_command", required=True)
    policy_show = policy_sub.add_parser("show", help="the recorded decision for a mod id or name")
    policy_show.add_argument("mod")
    policy_set = policy_sub.add_parser("set", help="record a decision (updates an existing entry in place)")
    policy_set.add_argument("mod")
    policy_choice = policy_set.add_mutually_exclusive_group(required=True)
    policy_choice.add_argument("--local-only", action="store_true", help="may be used locally, not published")
    policy_choice.add_argument("--releasable", action="store_true", help="may be published")
    policy_set.add_argument("--reason", required=True, help="the evidence the decision rests on (licence file, forum post, owner decision and date)")
    policy_set.add_argument("--on", help="decision date (default: today)")
    policy_path = policy_sub.add_parser("path", help="mark part of a mod local-only although the mod is releasable (another author's sprites, a bundled library); the mod's decision is kept")
    policy_path.add_argument("mod")
    policy_path.add_argument("prefix", help="folder or file relative to the mod root, posix form (graphics/ships/other_author); matches whole path segments")
    policy_path_choice = policy_path.add_mutually_exclusive_group(required=True)
    policy_path_choice.add_argument("--reason", help="the evidence: whose content it is and why it may not be published")
    policy_path_choice.add_argument("--remove", action="store_true", help="drop this exception")
    for command in (policy_show, policy_set, policy_path):
        command.add_argument("--policy", type=Path, help=argparse.SUPPRESS)
    build_tag = subcommands.add_parser("build-tag", help="iterate a visible build tag in a revived mod's mod_info.json name/version, surgically (never re-serializes the file)")
    build_tag.add_argument("mod_dir", type=Path)
    build_tag.add_argument("--label", default=DEFAULT_LABEL, help=f"suffix label used in the name tag, e.g. '[LABEL rN]' (default: {DEFAULT_LABEL})")
    build_tag.add_argument("--set", dest="set_value", type=int, help="force the build number instead of incrementing")
    build_tag.add_argument("--dry-run", action="store_true", help="print the proposed change without writing mod_info.json")
    build_tag.add_argument("--no-manifest", action="store_true", help="don't record the per-tag file hash manifest that test-plan diffs against")
    build_tag.add_argument("--record-only", action="store_true", help="record the manifest for the CURRENT build (r0 if untagged) without bumping or writing mod_info.json")
    build_tag.add_argument("--replace-manifest", action="store_true", help="with --record-only: replace a manifest of this build that records other files (it is kept beside the new one)")
    build_tag.add_argument("--manifests-dir", type=Path, help="where build manifests go (default: <repo>/bridgeforge-state/build-manifests; never inside the mod)")
    build_tag.add_argument("--json", action="store_true")
    bump_cmd = subcommands.add_parser("bump-version", help="a shipped mod changed after archiving: +bf.N in mod_info, a dated revival-report section ending READY_FOR_LIVE_TEST, and a MOD_CHANGELOG line")
    bump_cmd.add_argument("workspace", type=Path)
    bump_cmd.add_argument("--note", required=True, help="what changed and the evidence (first line goes to the mod changelog)")
    bump_cmd.add_argument("--date")
    declare_cmd = subcommands.add_parser("declare-providers", help="apply a content-reference-unresolved SWAP: declare the visible 0.98 mods that provide every needed id (nothing else changes); any other strategy is left for a person")
    declare_cmd.add_argument("workspace", type=Path, nargs="+")
    declare_cmd.add_argument("--apply", action="store_true")
    close_cmd = subcommands.add_parser("close", help="end revival work on a mod: a dated report section ending SUPERSEDED or NOT_REVIVABLE; queue commands skip it after, and done-audit and target-impact list a closed Done/<Mod> archive instead of checking it")
    close_cmd.add_argument("workspace", type=Path, help="a queue workspace, or a Done/<Mod> archive (its workspace/REVIVAL_REPORT.md)")
    close_cmd.add_argument("--status", required=True, choices=["SUPERSEDED", "NOT_REVIVABLE"])
    close_cmd.add_argument("--reason", required=True, help="the evidence: what supersedes it, or what the game build removed")
    restore_cmd = subcommands.add_parser("restore-from-done", help="rebuild an In operation workspace from a Done/ archive (shipped folder, original, reports and baseline)")
    restore_cmd.add_argument("archive", type=Path, help="Done/<Mod>")
    restore_cmd.add_argument("--queue", type=Path, help="default: <repo>/In operation")
    restore_cmd.add_argument("--for-retarget", action="store_true",
                             help="porting to a new game build: move a workspace of the same name to <queue>/_stale-<date>/ (never "
                                  "deleted) and keep the archived report and plan as *.previous-build.md, so revive drafts the new build's; "
                                  "then carry its records whose files are byte-identical (carry-records)")
    done_audit_cmd = subcommands.add_parser("done-audit", help="re-scan every archived revival in Done/: STALE when the queue copy changed since archiving, plus crash-class and MANUAL/UNKNOWN findings the baseline does not accept (writes Done/DONE_AUDIT.md)")
    done_audit_cmd.add_argument("--done", type=Path, help="default: <repo>/Done")
    done_audit_cmd.add_argument("--queue", type=Path, help="default: <repo>/In operation")
    done_audit_cmd.add_argument("--vanilla-core", type=Path, help="the core to judge against (default for this machine's own Done/: the target build; with --done: none, and nothing found then reads NO_CORE)")
    done_audit_cmd.add_argument("--all-findings", action="store_true", help="also list every finding per archive, accepted ones marked, for findings-diff (ROADMAP-3 98.19)")
    done_audit_cmd.add_argument("--quiet", action="store_true", help="no per-mod progress lines")
    done_audit_cmd.add_argument("--json", action="store_true")
    done_audit_cmd.add_argument("--content-parity", action="store_true", help="instead compare each shipped zip with its original/ (77.18): MISSING, SHADOW_REMOVAL, RENAMED, JUNK, SOURCE_OMITTED per mod and a verdict (writes CONTENT_PARITY.md/.json)")
    done_audit_cmd.add_argument("--write", type=Path, metavar="DIR", help="with --content-parity: write the report to DIR instead of Done/")
    add_jobs_argument(done_audit_cmd)
    from .corpus_coverage import add_argument as add_coverage_argument
    add_coverage_argument(done_audit_cmd)
    audit_cmd = subcommands.add_parser("audit-shipped", help="compare a workspace's shipped copy with original/: every changed, added or removed file must be explained by a recorded change (ROADMAP 36.3); also shows its live status (36.7)")
    audit_cmd.add_argument("workspace", type=Path)
    audit_cmd.add_argument("--json", action="store_true")
    explain_cmd = subcommands.add_parser("audit-explain", help="record why shipped files differ from original/, or (--live) why the mod may be archived without a current live result")
    explain_cmd.add_argument("workspace", type=Path)
    explain_cmd.add_argument("files", nargs="*", help="shipped paths relative to working/")
    explain_cmd.add_argument("--reason", help="why; required unless --auto")
    explain_cmd.add_argument("--auto", action="store_true", help="record every difference whose category the files prove (credits, syntax-only JSON, manufacturer column, unloaded archive, translation); no files or reason needed")
    explain_cmd.add_argument("--live", action="store_true")
    explain_cmd.add_argument("--json", action="store_true")
    relink_cmd = subcommands.add_parser("relink", help="recompile classes whose game calls the target build changed only by return type (jar-linkage-unresolved), from shipped or decompiled source, unedited; patch only when nothing else changes. A class with no source, or whose source does not compile, is relinked in its bytecode when its void return became a value (new descriptor, then pop). A queue folder or one workspace")
    relink_cmd.add_argument("path", type=Path, help="a queue (In operation) or one workspace")
    relink_cmd.add_argument("--vanilla-core", type=Path, required=True)
    relink_cmd.add_argument("--apply", action="store_true", help="install (backups in scratch/jar-patch-<date>/); default: report only")
    relink_cmd.add_argument("--restart", action="store_true", help="ignore an earlier run's checkpoint")
    relink_cmd.add_argument("--quiet", action="store_true", help="no per-workspace progress lines on stderr")
    relink_cmd.add_argument("--json", action="store_true")
    fold_cmd = subcommands.add_parser("fold", help="fold a discontinued library-like mod into a RevenantLib-shaped target directory (roadmap P14 item 10): copy it byte-for-byte, keeping its ids and class names, and record provenance plus a dependency_successors.json entry")
    fold_cmd.add_argument("source", type=Path, help="the library mod's own directory (holding mod_info.json), e.g. a working copy")
    fold_cmd.add_argument("target", type=Path, help="the RevenantLib-shaped target directory (holds/gets original/<source name>/ and reports/PROVENANCE.md)")
    fold_cmd.add_argument("--overwrite", action="store_true", help="allow folding into an existing original/<source name>/ (files that differ from the source are still never overwritten -- reported as conflicts instead)")
    fold_cmd.add_argument("--dry-run", action="store_true", help="report what would happen; write nothing")
    fold_cmd.add_argument("--successors-path", type=Path, help="dependency_successors.json to update (default: bridgeforge's own copy)")
    fold_cmd.add_argument("--json", action="store_true")


def _run_audit_shipped(args: argparse.Namespace) -> int:
    from bridgeforge.live.live_trust import audit_shipped, live_status
    result = {"audit": audit_shipped(args.workspace), "live": live_status(args.workspace)}
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        audit = result["audit"]
        print(f"Shipped-copy audit: {audit['status']}" + (f" ({audit['reason']})" if audit.get("reason") else ""))
        for row in audit.get("differences") or []:
            print(f"  {row['kind']:<8} {row['file']}: {row['explained_by'] or 'UNEXPLAINED'}")
        if audit.get("not_proven_by_content"):
            print(f"  {len(audit['not_proven_by_content'])} jar(s) explained by an older patch record and not proven by content; see above")
        live = result["live"]
        print(f"Live result: {live['status']}" + (f" (last PASS {live['test_id']}, {live.get('date')})" if live.get("test_id") else ""))
    return 0 if result["audit"]["status"] == "PASS" else 1


def _run_audit_explain(args: argparse.Namespace) -> int:
    from bridgeforge.live.live_trust import auto_explain_shipped, explain_shipped
    if args.auto:
        groups = auto_explain_shipped(args.workspace)
        if args.json:
            print(json.dumps(groups, indent=2))
        else:
            for reason, files in groups.items():
                print(f"{len(files)} file(s): {reason}")
            print("Nothing could be proven; explain the rest with --reason." if not groups else "Anything still unexplained needs --reason.")
        return 0
    if not args.reason:
        print("bridgeforge: --reason is required (or pass --auto).", file=sys.stderr)
        return 2
    try:
        path = explain_shipped(args.workspace, args.files, args.reason, live=args.live)
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"written": str(path)}) if args.json else f"Recorded in {path}.")
    return 0


def _run_archive(args: argparse.Namespace) -> int:
    from .archive import ArchiveError, archive_mod, prepare_archive
    from .substitutes import REPO_ROOT
    # 96.6: proven differences, the gate and the owner's standing licence rule, as `probe-group record --archive` has them.
    try:
        prepared = prepare_archive(args.workspace)
    except (ValueError, OSError) as exc:  # an unreadable record (SHIPPED_CHANGES.json, a report) refuses; it never tracebacks
        print(f"bridgeforge: archive refused: {exc}", file=sys.stderr)
        return 2
    gate = prepared["gate"]
    if not gate["allowed"]:
        # ROADMAP 36.11: no archive for an unaudited or stale-tested mod unless the owner recorded why.
        print("bridgeforge: archive refused: " + "; ".join(gate["problems"]), file=sys.stderr)
        for reason, files in prepared["auto_explained"].items():
            print(f"  proven and recorded: {len(files)} file(s): {reason}", file=sys.stderr)
        print(f'  explain the rest with: bridgeforge audit-explain "{args.workspace}" FILE... --reason "..." (or --live --reason for the live result)', file=sys.stderr)
        return 2
    try:
        result = archive_mod(args.workspace, args.done or REPO_ROOT / "Done", policy_path=args.policy, refresh=args.refresh,
                             allow_unexplained=args.allow_unexplained, standing_licence=prepared["standing_licence"])
    except (ArchiveError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    readme_failed = None
    if args.readme_copy:
        from .archive import write_readme_copies
        try:
            result["readme_copies"] = write_readme_copies(Path(result["archive"]))
        except (ArchiveError, OSError) as exc:  # the archive is there: it is reported and gets its snapshot
            readme_failed = result["readme_copies_error"] = str(exc)
    result["auto_explained"] = prepared["auto_explained"]
    from .state_snapshot import snapshot_after_archive
    result["snapshot"] = snapshot_after_archive(args.done or REPO_ROOT / "Done")  # with --json too: it took none (106.3 B9)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Archived: {result['archive']} ({result['files']} files, {result['licence']}, status {result['status']})")
        print(f"  {len(result['changed'])} file(s) changed, {len(result['added'])} added vs original; jars identical: {result['jars_identical']}")
        for reason, files in prepared["auto_explained"].items():
            print(f"  auto-explained {len(files)} file(s): {reason}")
        if result["licence_recorded"]:
            print("  Licence: LOCAL_ONLY recorded, the owner's standing decision of 2026-09-27 (`release-policy set` changes it)")
        for warning in result["warnings"]:
            print(f"  WARN {warning}")
        if result["allowed_unexplained"]:
            print(f"  Archived past its checks with --allow-unexplained: {'; '.join(result['allowed_unexplained']['problems'])}")
        if result["snapshot"]:
            print(f"  {result['snapshot']}")
        print(f"  Note: {result['note']}. The workspace is untouched; remove it yourself once the archive is checked.")
    if readme_failed:
        print(f"bridgeforge: archived, but the copies with a readme were not made: {readme_failed}", file=sys.stderr)
    return 1 if readme_failed else 0


def _run_relink(args: argparse.Namespace) -> int:
    from bridgeforge.bytecode.bytecode import BytecodeUnavailable
    from bridgeforge.bytecode.jar_batch import batch_exit, relink_queue, relink_workspace
    path = args.path.expanduser().resolve()
    try:
        if (path / "working" / "mod_info.json").is_file():
            result = relink_workspace(path, args.vanilla_core, apply=args.apply)
            rows = [result]
        else:
            result = relink_queue(path, args.vanilla_core, apply=args.apply, quiet=args.quiet, restart=args.restart)
            rows = result["workspaces"]
    except BytecodeUnavailable as exc:  # the bytecode route's helper could not build or run (104.6)
        print(f"bridgeforge: relink could not run its bytecode helper: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    code = batch_exit(rows)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return code
    for row in rows:
        print(f"{row['state']:13} {row['workspace']}" + "".join(f"\n  {j['jar']}: {j['state']} ({j['classes']} class(es)"
                                                          + (f", {j['route']} {j['classification']}" if j.get("route") else "")
                                                          + (f", replaced by the {j['superseded_by']} route" if j.get("superseded_by") else "") + ")"
                                                          + "".join(f"\n    why: {why}" for why in j.get("why") or [] if not j.get("refused"))
                                                          + "".join(f"\n    refused {r['class']}: {r['why']}" for r in j.get("refused") or [])
                                                          for j in row.get("jars") or [])
              + (f"\n  no source: {', '.join(row['missing_source'])}" if row.get("missing_source") else "")
              + "".join(f"\n  unread: {text}" for text in row.get("unreadable_source") or [])
              + (f"\n  error: {row['error']}" if row.get("error") else "")
              + (f"\n  removed in RC8: {', '.join(row['port'])}" if row.get("port") else ""))
    if "counts" in result:
        print("counts: " + ", ".join(f"{k} {v}" for k, v in sorted(result["counts"].items())))
    return code


def _run_bump_version(args: argparse.Namespace) -> int:
    from .workspace_tools import bump_version
    try:
        result = bump_version(args.workspace, args.note, day=args.date)
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(f"{result['old']} -> {result['new']}\n  {result['changelog']}")
    return 0


def _run_declare_providers(args: argparse.Namespace) -> int:
    from .workspace_tools import declare_providers
    for workspace in args.workspace:
        result = declare_providers(workspace, apply=args.apply)
        print(f"{result['state']:16} {result['workspace']}: " + (", ".join(result["declared"]) or str(result.get("strategy") or "")))
    return 0


def _run_close(args: argparse.Namespace) -> int:
    from .workspace_tools import close_workspace
    try:
        print(f"{args.status}: {close_workspace(args.workspace, args.status, args.reason)}")
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    return 0


def _run_restore_from_done(args: argparse.Namespace) -> int:
    from .workspace_tools import restore_from_done
    try:
        result = restore_from_done(args.archive, args.queue or data_root() / "In operation", for_retarget=args.for_retarget)
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(f"restored {result['workspace']} from {result['shipped_folder']} (reports: {', '.join(result['restored_reports']) or 'none'})"
          + (f"\n  moved the existing workspace to {result['moved_aside']}" if result["moved_aside"] else "")
          + (f"\n  kept as the previous build's: {', '.join(result['previous_build_reports'])}" if result["previous_build_reports"] else "")
          + (f"\n  NOTE: {result['note']}" if result["note"] else ""))
    carried = result.get("carried")
    if carried and carried.get("error"):
        print(f"  the restore is complete, but carrying the moved workspace's records failed: {carried['error']}\n"
              f"  finish it with: {carried['rerun']}")
    elif carried:
        print(f"  carried from the moved workspace: {carried['carried']} record(s), {carried['present']} already there, "
              f"{len(carried['left_behind'])} left behind (a file changed)")
        for row in carried["left_behind"]:
            print(f"    leave {row['kind']} {row['subject']}: {row['reason']}")
        if carried["baseline_note"]:
            print(f"  NOTE: {carried['baseline_note']}")
    return 0


def _run_promote(args: argparse.Namespace) -> int:
    try:
        result = promote_mod(args.mod, args.repo_root, original=args.original, baseline=args.baseline,
            behavior_diff=args.behavior_diff, behavior_risks=args.behavior_risks,
            behavior_unknowns=args.behavior_unknowns, expected_changes=args.expected_changes,
            vanilla_core=args.vanilla_core, rig=args.rig, corpus_dir=args.corpus_dir, mods_dir=args.mods,
            policy=args.policy, apply=args.apply)
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True) if args.json else f"{result['status']}: {args.mod}")
    return 1 if result["status"] == "BLOCKED" else 0


def _run_intake_or_board(args: argparse.Namespace) -> int:
    try:
        if args.command == "intake":
            # Several sources in one call, and loose names resolved in a mods folder (ROADMAP-3 item 92.5, 2026-11-16).
            from .intake import resolve_mod_folder, zip_raw_folder
            if len(args.archive) > 1 and (args.name or args.selected_root):
                raise ValueError("--name and --selected-root apply to one source; intake the others separately")
            results, failed = [], 0
            for source in args.archive:
                try:
                    if not source.expanduser().exists() and args.from_mods is not None:
                        match = resolve_mod_folder(str(source), args.from_mods)
                        print(f"{source} -> {match.name}", file=sys.stderr)
                        source = match
                    if source.expanduser().is_dir():
                        source = zip_raw_folder(source, args.repo_root)
                        print(f"Zipped the raw folder to {source}", file=sys.stderr)
                    result = intake_archive(source, args.repo_root, name=args.name,
                                            selected_root=args.selected_root, archaeology=args.archaeology,
                                            strip_junk=args.strip_junk)
                except (OSError, ValueError) as exc:
                    failed += 1
                    print(f"bridgeforge: {source}: {exc}", file=sys.stderr)
                    continue
                results.append(result)
                if not args.json:
                    print(f"{result['status']}: {result['destination']}")
            if args.json:
                print(json.dumps(results[0] if len(args.archive) == 1 and results else results, indent=2, sort_keys=True))
            elif results:
                print("Archive/upstream bytes preserved. Complete and score a revival plan before editing.")
            if failed:
                return 2
        elif args.live_pending:
            from .gates import live_pending_plan
            from .safeio import atomic_write_text
            if not args.repos:
                raise ValueError("--live-pending needs --repos DIR...")
            plan = live_pending_plan(args.repos)
            if isinstance(args.write, Path):
                atomic_write_text(args.write, plan + "\n")
            print(plan)
        else:
            result = project_board(args.repo_root)
            if args.write:
                write_board(result, args.repo_root)
            print(json.dumps(result, indent=2, sort_keys=True) if args.json else render_board(result), end="\n" if args.json else "")
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    return 0


def _run_archive_preflight(args: argparse.Namespace) -> int:
    try:
        result = inspect_zip_archive(args.archive, original=args.original)
        archive = args.archive.expanduser().resolve()
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    payload = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        output = args.output.expanduser().resolve()
        if output == archive:
            print("bridgeforge: Archive preflight output must not replace the input archive.", file=sys.stderr)
            return 2
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload + "\n", encoding="utf-8")
        print(f"Archive preflight: {output}")
    else:
        print(payload)
    return 0 if result["safe_to_extract"] else 1


def _run_archive_stage(args: argparse.Namespace) -> int:
    try:
        destination = stage_zip_archive(args.archive, args.output, args.select_root, args.manifest_output)
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(f"Staged archive to: {destination}")
    return 0


def _run_build_tag(args: argparse.Namespace) -> int:
    if args.record_only:
        try:
            manifest = record_current_manifest(args.mod_dir, manifests_dir=args.manifests_dir, replace=args.replace_manifest)
        except BuildTagError as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(manifest, indent=2, sort_keys=True, default=str))
        else:
            print(f"Recorded manifest r{manifest['build']} for {manifest['mod_id']}: {manifest['path']} ({manifest['file_count']} files); mod_info.json untouched."
                  + (f" The earlier one is kept as {manifest['earlier']}." if manifest["earlier"] else ""))
        return 0
    try:
        result = apply_build_tag(
            args.mod_dir,
            label=args.label,
            set_value=args.set_value,
            dry_run=args.dry_run,
            manifests_dir=args.manifests_dir,
            record_manifest=not (args.dry_run or args.no_manifest),
        )
    except BuildTagError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"mod_info: {result['mod_info']}")
        print(f"name: {result['old_name']} -> {result['new_name']}")
        if result["version_is_object"]:
            print(f"version: unchanged (an object, not a string): {result['old_version']}")
        else:
            print(f"version: {result['old_version']} -> {result['new_version']}")
        print("Dry run: mod_info.json was not written." if args.dry_run else "mod_info.json updated.")
        if result.get("manifest_path"):
            print(f"Build manifest: {result['manifest_path']} ({result['manifest_file_count']} files)")
        if result.get("manifest_earlier"):
            print(f"  An earlier manifest of this build recorded other files; it is kept as {result['manifest_earlier']}")
    return 0


def _run_release(args: argparse.Namespace) -> int:
    try:
        result = release_mod(
            args.mod_dir,
            original=args.original,
            baseline=args.baseline,
            out_dir=args.out_dir,
            vanilla_core=args.vanilla_core,
            rig=args.rig,
            corpus_dir=args.corpus_dir,
            mods_dir=args.mods,
            policy_path=args.policy,
            behavior_diff_path=args.behavior_diff,
            behavior_risks_path=args.behavior_risks,
            behavior_unknowns_path=args.behavior_unknowns,
            expected_changes_path=args.expected_changes,
            require_behavior_evidence=True,
            apply=args.apply,
        )
    except (ReleaseError, ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
    else:
        print(f"Release: {result['status']}")
        for name, gate in result["gates"].items():
            detail = gate.get("reason") or gate.get("error") or ""
            print(f"  {gate['status']:<8} {name}" + (f" - {detail}" if detail else ""))
        for path in result.get("written", []):
            print(f"  wrote {path}")
    return 1 if result["status"] == "BLOCKED" else 0


def _run_release_policy(args: argparse.Namespace) -> int:
    from .licence_ledger import decision as ledger_decision, explicit_entry
    from .release import ReleaseError as PolicyError, record_path_exception, record_policy_decision  # alias: a bare ReleaseError here would shadow main()'s
    try:
        if args.policy_command == "show":
            decision = ledger_decision(args.mod, args.mod, args.policy)
            print(f"{args.mod}: {decision['decision']}" + (f" ({decision['reason']})" if decision.get("reason") else ""))
            for item in (explicit_entry(args.mod, args.mod, args.policy) or {}).get("paths") or []:
                print(f"  local-only path {item['prefix']}: {item['reason']}")
        elif args.policy_command == "path":
            result = record_path_exception(args.mod, args.prefix, reason=args.reason, remove=args.remove, policy_path=args.policy)
            print(f"{'removed' if args.remove else 'recorded'} path exception {args.prefix.rstrip('/')} for {result['mod']} in {result['file']}")
        else:
            result = record_policy_decision(args.mod, local_only=args.local_only, reason=args.reason, on=args.on, policy_path=args.policy)
            verb = "updated" if result["previous"] else "recorded"
            print(f"{verb} {result['mod']}: {'LOCAL_ONLY' if result['current']['local_only'] else 'RELEASABLE'} in {result['file']}")
    except PolicyError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    return 0


def _own_target_core() -> Path | None:
    """The target build this machine recorded, or None where none was: left out by hand, 148 of 461 archives came back unjudged (2026-12-30)."""
    state = state_dir()
    return target_core(state) if load_target(state) else None


def _run_done_audit(args: argparse.Namespace) -> int:
    from .done_audit import RESULT_MD, done_audit
    from .substitutes import REPO_ROOT
    done = args.done or REPO_ROOT / "Done"
    missing = [str(folder) for folder in (done, args.queue or REPO_ROOT / "In operation") if not Path(folder).is_dir()]
    if missing:
        print(f"bridgeforge: no such folder: {', '.join(missing)}", file=sys.stderr)
        return 2
    if args.write and not args.content_parity:
        print("bridgeforge: --write needs --content-parity.", file=sys.stderr)
        return 2
    if args.content_parity:
        from .content_parity import RESULT_MD as PARITY_MD, content_parity
        out = args.write or done
        result = content_parity(done, args.queue or REPO_ROOT / "In operation", out, vanilla_core=args.vanilla_core, quiet=args.quiet)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print("Counts: " + ", ".join(f"{k} {v}" for k, v in result["counts"].items()) + f". Report: {Path(out) / PARITY_MD}")
        return 0
    try:
        core = args.vanilla_core or (None if args.done else _own_target_core())
    except TargetError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if core is None:
        print("bridgeforge: no core given: the checks against the game do not run, and an archive with nothing found reads NO_CORE.", file=sys.stderr)
    result = done_audit(done, args.queue or REPO_ROOT / "In operation", vanilla_core=core, quiet=args.quiet,
                        all_findings=args.all_findings, jobs=jobs_of(args))
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(result["counts"].items())) + f". Report: {Path(done) / RESULT_MD}")
    from .corpus_coverage import finish, limit
    return finish(result["coverage"], limit(args))


def _run_fold(args: argparse.Namespace) -> int:
    from .fold import FoldError, fold
    try:
        result = fold(args.source, args.target, dry_run=args.dry_run, overwrite=args.overwrite, successors_path=args.successors_path)
    except FoldError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{result['status']}: {result['source']} -> {result['destination']}" + (" (dry run)" if result["dry_run"] else ""))
        if result["status"] == "CONFLICT":
            print("  conflicts: " + ", ".join(result["conflicts"][:10]) + (" ..." if len(result["conflicts"]) > 10 else ""))
        elif result["status"] == "REFUSED":
            print(f"  {result['message']}")
        else:
            print(f"  files copied: {len(result['files_copied'])}; provenance written: {result['provenance_written']}; successors entry written: {result['successors_entry_written']}")
    return 0 if result["status"] in ("OK", "NOOP") else 1


_HANDLERS = {
    "audit-shipped": _run_audit_shipped,
    "audit-explain": _run_audit_explain,
    "archive": _run_archive,
    "relink": _run_relink,
    "bump-version": _run_bump_version,
    "declare-providers": _run_declare_providers,
    "close": _run_close,
    "restore-from-done": _run_restore_from_done,
    "promote": _run_promote,
    "board": _run_intake_or_board,
    "intake": _run_intake_or_board,
    "archive-preflight": _run_archive_preflight,
    "archive-stage": _run_archive_stage,
    "build-tag": _run_build_tag,
    "release": _run_release,
    "release-policy": _run_release_policy,
    "done-audit": _run_done_audit,
    "fold": _run_fold,
}


def run_cli(args: argparse.Namespace) -> int:
    handler = _HANDLERS.get(args.command)
    return handler(args) if handler is not None else 2

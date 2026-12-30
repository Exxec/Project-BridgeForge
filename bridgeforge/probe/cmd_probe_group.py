"""The `probe-group` command and its sub-commands (ROADMAP 70 H2.1)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from bridgeforge.probe.probe_config import ProbeConfigError
from bridgeforge.probe.strict_exit import add_strict, finish
from bridgeforge.rig.default_launcher import launcher_for
from bridgeforge.safeio import atomic_write_text
from bridgeforge.save.save_fingerprint import reload_next_step


BAT_HELP = ("rig launcher to start (default: the rig's Fast Rendering + Prepatcher launcher when it has one and enables "
            "Prepatcher, else run-j25-direct.bat)")


def _add_direct_args(parser) -> None:
    """95.4: start the game without its launcher (what live-wrappers/live_direct.py and smoke_direct.py did)."""
    parser.add_argument("--direct", action="store_true",
                        help="start the game directly (-DlaunchDirect; needs a stored licence key) and place its window instead of "
                             "clicking the launcher")
    parser.add_argument("--resolution", default="1920x1440", metavar="WxH", help="with --direct: the game window's size (default 1920x1440, "
                                                                                  "the size the click points were measured in)")
    parser.add_argument("--client-top", type=int, metavar="Y", help="with --direct: move the window so its client area starts at screen "
                                                                     "y Y (-200 keeps the click points above a 1080-pixel taskbar)")


def _direct_from(args):
    """The DirectStart the arguments ask for, or None. Raises ValueError for a malformed --resolution or options without --direct."""
    from bridgeforge.live.direct_start import DEFAULT_RESOLUTION, DirectStart

    if not getattr(args, "direct", False):
        if getattr(args, "client_top", None) is not None or getattr(args, "resolution", DEFAULT_RESOLUTION) != DEFAULT_RESOLUTION:
            raise ValueError("--resolution and --client-top apply only with --direct")
        return None
    return DirectStart(resolution=args.resolution, client_top=args.client_top)


def add_parser(subcommands) -> None:
    group_cmd = subcommands.add_parser("probe-group", help="probe several finished mods in one live session: plan compatible groups, install one into the rig, report per mod (ROADMAP P15 item 24)")
    group_sub = group_cmd.add_subparsers(dest="probe_group_command", required=True)
    group_plan = group_sub.add_parser("plan", help="group READY_FOR_LIVE_TEST workspaces that share no mod or content id and whose dependencies are in the rig")
    group_plan.add_argument("--queue", type=Path, help="default: <repo>/In operation")
    group_plan.add_argument("--rig", type=Path, help="default: <queue>/_rig")
    group_plan.add_argument("--size", type=int, default=8, help="most mods per group (default 8)")
    group_plan.add_argument("--write", type=Path, help="save the plan as JSON (default: <queue>/PROBE_GROUPS.json)")
    group_plan.add_argument("--exclude", action="append", default=[], metavar="WORKSPACE", help="leave this workspace out; repeatable")
    group_plan.add_argument("--solo", action="append", default=[], metavar="WORKSPACE", help="give this workspace a group of its own; repeatable")
    group_plan.add_argument("--retest", action="append", default=[], metavar="WORKSPACE", help="add an already live-validated workspace as a group of its own to run again, e.g. under another Java or Fast Rendering; its recorded status is not touched until `record`; repeatable")
    group_plan.add_argument("--provider-source", action="append", type=Path, default=None, metavar="MODS_DIR", help="a mods/ folder to copy missing providers from when the queue has none (default: the real install's mods/ and the 0.98 modpack in Downloads, when present); repeatable")
    group_plan.add_argument("--no-auto-solo", action="store_true", help="also group large campaign mods (by default a mod that creates systems and has 60+ content ids runs alone)")
    group_plan.add_argument("--json", action="store_true")
    group_install = group_sub.add_parser("install", help="copy/sync one group's mods into the rig, write the merged probe config, set enabled_mods.json")
    group_install.add_argument("group", type=int)
    group_install.add_argument("--plan", type=Path, help="default: <queue>/PROBE_GROUPS.json")
    group_install.add_argument("--queue", type=Path)
    group_install.add_argument("--rig", type=Path)
    group_install.add_argument("--stage-providers", action="store_true", help="also copy the queue workspaces that provide missing dependencies into the rig, verifying id, version and files (ROADMAP 36.1)")
    group_install.add_argument("--with-lunalib", action="store_true", help="also enable LunaLib whenever GraphicsLib (any version) is enabled without it (RC8-25: GraphicsLib 1.12.1 needs it under Fast Rendering; 1.12.1 gets it automatically)")
    group_install.add_argument("--no-lunalib", action="store_true", help="do not enable LunaLib automatically for GraphicsLib 1.12.1 (to show the dependency gap, RC8-25)")
    group_install.add_argument("--setup", action="append", default=[], metavar="SPEC", help="probe setup applied once per save, as for probe-config --setup; also swap-industry:<from>:<to>:<count>[:<condition-prefix>] (probe 0.2.25); repeatable")
    group_install.add_argument("--keep-saves", action="store_true", help="leave the rig's earlier game saves in place (by default they move to <rig>/_saves-moved/<time>/ so every run starts the same way; ROADMAP-3 93.50)")
    group_install.add_argument("--also-enable", action="append", default=[], metavar="MOD_OR_SET", help="also enable this mod id (with its dependencies) or named set (aotd: Vaults of Knowledge, Toolbox fork, Prepatcher, BMO, Ashlib); repeatable; every id must be in the rig or in --libs-from")
    group_install.add_argument("--libs-from", type=Path, metavar="MODS_FOLDER", help="copy the libraries the group needs and the rig lacks from this mods folder, by id, highest version first; without it a missing library stops the install (ROADMAP-3 93.5)")
    group_install.add_argument("--save-after-checks", action="store_true", help="the probe saves the game once after the day-1 checks, so the save can be read and reloaded (probe 0.2.26)")
    group_install.add_argument("--save-reload-after-days", type=int, default=0, metavar="N", help="opt in to the save-and-reload fingerprint stage: at in-game day N the probe logs a fingerprint, saves, and stores it; `live --save-reload` then reloads that save (next probe version)")
    group_install.add_argument("--save-reload-note", default="", help="free text recorded with the fingerprint (slot or scenario note)")
    group_install.add_argument("--expect-supply", action="append", default=[], metavar="COMMODITY@INDUSTRY", help="the probe's market-supply check FAILs unless INDUSTRY supplies COMMODITY in some market (probe 0.2.25); repeatable")
    group_install.add_argument("--json", action="store_true")
    group_bisect = group_sub.add_parser("bisect", help="split a failed group into two new groups at the end of the plan, each dependency-closed (ROADMAP 36.8)")
    group_bisect.add_argument("group", type=int)
    group_bisect.add_argument("--plan", type=Path, help="default: <queue>/PROBE_GROUPS.json")
    group_bisect.add_argument("--queue", type=Path)
    group_bisect.add_argument("--rig", type=Path)
    group_bisect.add_argument("--json", action="store_true")
    group_record = group_sub.add_parser("record", help="after a run: mark PASS members LIVE_VALIDATED; with --archive also record the standing local-only licence, archive into Done/ and copy each zip to Done/'s top")
    group_record.add_argument("test_id", help="the bf-test.ps1 test id; reads <rig>/logs/<TESTID>.stdout.log")
    group_record.add_argument("--archive", action="store_true")
    group_record.add_argument("--refresh", action="store_true", help="with --archive: replace an earlier archive of the same mod in Done/ (the old one is moved to Done/_replaced-<date>/, never deleted; Done/ must hold an ARCHIVE_NOTE.md there)")
    group_record.add_argument("--accept", action="store_true", help="record each PASS member through the single-mod acceptance checks (main menu, campaign load, no FATAL or MOD-ERROR) and write a dated 'Live run' section; probe FAIL lines and caught exceptions are carried only when an earlier acceptance of the same mod version covers them (reports/live_accepted.jsonl, working/reports/probe_accepted.json), otherwise nothing is recorded and the uncovered ones are listed; needs --note")
    group_record.add_argument("--note", help="with --accept: what was run and seen, written into each report as the owner's account")
    group_record.add_argument("--observe-exit", action="store_true", help="put the exit `live --natural-exit` observed (<rig>/logs/<TESTID>.exit.json) into the run record's process_exit_code / process_exit_observed; without the file it stays UNKNOWN")
    group_record.add_argument("--queue", type=Path)
    group_record.add_argument("--rig", type=Path)
    group_record.add_argument("--json", action="store_true")
    group_rule = group_sub.add_parser("class-rule", help="after a run: which class-sweep FAIL lines the owner's standing rule accepts (another mod's class, that mod not enabled, an optional integration, and the class loaded in a run of the same files with that mod enabled); prints them, --apply writes them to the workspace's probe_accepted.json")
    group_rule.add_argument("test_id", help="reads <rig>/logs/<TESTID>.stdout.log, its manifest and its probe config")
    group_rule.add_argument("--apply", action="store_true", help="write the settled lines; without it nothing is written")
    group_rule.add_argument("--queue", type=Path)
    group_rule.add_argument("--rig", type=Path)
    group_rule.add_argument("--json", action="store_true")
    group_smoke = group_sub.add_parser("smoke", help="after `install`: boot the rig unattended to the main menu and triage the startup log (clicks the launcher's Play, no New Game); catches load-time failures before a person plays")
    group_smoke.add_argument("--bat", help=BAT_HELP)
    group_smoke.add_argument("--timeout", type=int, default=240)
    group_smoke.add_argument("--log-name")
    _add_direct_args(group_smoke)
    group_smoke.add_argument("--rig", type=Path)
    group_smoke.add_argument("--queue", type=Path)
    group_smoke.add_argument("--json", action="store_true")
    group_links = group_sub.add_parser("links", help="after `install`: check that the mods the rig enables link against each other: a field or method another mod of the set references but does not declare, or declares private (ROADMAP-3 95.11); read only, exit 1 when a reference would fail when its code runs or a jar cannot be read")
    group_links.add_argument("--mod", action="append", type=Path, metavar="MOD_FOLDER", help="check these mod folders instead of the rig's enabled mods; repeatable")
    group_links.add_argument("--core", type=Path, help="the starsector-core to resolve game classes against (default: the rig's)")
    group_links.add_argument("--rig", type=Path)
    group_links.add_argument("--queue", type=Path)
    group_links.add_argument("--json", action="store_true")
    group_live = group_sub.add_parser("live", help="after `install`: play the group's live run unattended with real mouse clicks (launcher, New Game, the campaign probe's day, the probe combat mission) and confirm each stage from the log; leave the mouse and keyboard alone")
    group_live.add_argument("test_id", help="log name: writes <rig>/logs/<TESTID>.stdout.log, readable by `probe-group report` and `record`")
    group_live.add_argument("--bat", help=BAT_HELP)
    group_live.add_argument("--menu-timeout", type=int, default=240)
    _add_direct_args(group_live)
    group_live.add_argument("--natural-exit", action="store_true", help="after the run, do not kill the game: wait for you to quit it from the main menu and record its return code (NATURAL), or KILLED if it is still up after --exit-wait")
    group_live.add_argument("--no-graceful-close", action="store_true", help="do not close the game by itself when the probe's done marker appears; stop it as before (the exit is then not recorded)")
    group_live.add_argument("--exit-wait", type=int, default=180, help="with --natural-exit: seconds to wait for the game to exit by itself (default 180)")
    group_live.add_argument("--save-reload", action="store_true", help="after the live run, start the game a second time, Continue the save the probe wrote at save_reload.after_days and wait for the fingerprint compare line (install with --save-reload-after-days); the reload run gets its own log <TESTID>-reload and manifest")
    group_live.add_argument("--interactive", action="store_true", help="start the game with the manifest, window watcher and exit observation but do not touch the mouse or keyboard: you play and close the game; the run records NATURAL with the exit code")
    group_live.add_argument("--rig", type=Path)
    group_live.add_argument("--queue", type=Path)
    group_live.add_argument("--json", action="store_true")
    group_queue = group_sub.add_parser("live-queue", help="run a plan's groups one after another: install (staging providers, probe save "
                                       "after checks), play (`live`) and report each; with --archive, record and archive the PASS "
                                       "members of each group that ended LIVE_DONE; anything else goes to the summary's attention list "
                                       "(ROADMAP-3 95.3); leave the mouse and keyboard alone")
    group_queue.add_argument("--plan", type=Path, required=True, help="plan JSON from `probe-group plan --write`")
    group_queue.add_argument("--group", type=int, action="append", default=[], metavar="N", help="only these group numbers; repeatable")
    group_queue.add_argument("--variant", action="append", default=[], metavar="NAME=FOLDER", help="compare builds of one mod: play the one --group "
                             "once per build, the member taken from FOLDER (a workspace, a mod folder or an archive folder; only read) "
                             "and staged as <workspace>--<NAME>, then print the results side by side; give two or more; never recorded "
                             "(ROADMAP-3 88.4)")
    group_queue.add_argument("--archive", action="store_true", help="record and archive passing members (the owner's word for this batch)")
    group_queue.add_argument("--refresh", action="store_true", help="with --archive: replace an earlier archive (moved to Done/_replaced-<date>/)")
    group_queue.add_argument("--note", default="", help="with --archive: the record note (the owner's words; what ran)")
    group_queue.add_argument("--also-enable", action="append", default=[], metavar="MOD_OR_SET", help="as for install; repeatable")
    group_queue.add_argument("--libs-from", type=Path, metavar="MODS_FOLDER", help="as for install: copy libraries the rig lacks from this mods folder")
    group_queue.add_argument("--bat", help="launcher bat (default: live's)")
    _add_direct_args(group_queue)
    group_queue.add_argument("--out", type=Path, help="summary JSON (default: <queue>/_live-queue/live-queue-<date>.json, or live-variants-<date>.json with --variant)")
    group_queue.add_argument("--test-prefix", help="test id prefix (default LQ-<date>, or AB-<date> with --variant)")
    group_queue.add_argument("--quiet", action="store_true", help="no per-group progress lines")
    group_queue.add_argument("--rig", type=Path)
    group_queue.add_argument("--queue", type=Path)
    group_queue.add_argument("--json", action="store_true")
    group_regress = group_sub.add_parser("regress", help="unattended regression pass: group every LIVE_VALIDATED workspace, then install, play (`live`) and report each group; never records, writes a summary of what needs a look (ROADMAP 60g)")
    group_regress.add_argument("--bat", help=BAT_HELP)
    group_regress.add_argument("--size", type=int, default=8)
    group_regress.add_argument("--limit", type=int, help="only the first N groups")
    group_regress.add_argument("--only", action="append", default=[], metavar="WORKSPACE", help="only these workspaces; repeatable")
    group_regress.add_argument("--out", type=Path, help="summary JSON (default: <queue>/_regress/regress-<date>.json)")
    group_regress.add_argument("--test-prefix", help="test id prefix (default REG-<date>)")
    group_regress.add_argument("--rejudge", type=Path, metavar="SOURCE", help="no game: judge a finished (or running) pass's saved logs again with the current report; SOURCE is its summary JSON or .partial.jsonl checkpoint")
    group_regress.add_argument("--changed-since", metavar="COMMIT", help="rerun only the workspaces whose shipped files changed since their last PASS run, or all of them when the probe or harness changed since COMMIT; writes every archive's verdict, prints only the changed ones, never records. A regression (PASS before, not now) writes <queue>/_regress/REGRESSION_HOLD.json and later --changed-since runs refuse to start until --clear-hold (rig must be a junction)")
    group_regress.add_argument("--clear-hold", action="store_true", help="with --changed-since: remove an earlier regression hold after looking at it")
    group_regress.add_argument("--quiet",action="store_true", help="no per-group progress lines")
    group_regress.add_argument("--rig", type=Path)
    group_regress.add_argument("--queue", type=Path)
    group_regress.add_argument("--json", action="store_true")
    for command in (group_install, group_queue):
        command.add_argument("--without-last-pass-mods", action="store_true", help="do not enable the mods a member's last pass had besides its own dependencies (ROADMAP-3 129.5)")
    group_duel = group_sub.add_parser("duel", help="after `install` of the mod that owns the hulls: play the rig-only duel missions (SEEKER's Bone-Breaker against Betelgeuse, and two vanilla Onslaughts as the baseline) unattended and report the frame cost of a destruction; leave the mouse and keyboard alone")
    group_duel.add_argument("test_id", help="log name: writes <rig>/logs/<TESTID>.stdout.log")
    group_duel.add_argument("--bat", default="run-j25-direct.bat")
    group_duel.add_argument("--only", action="append", default=[], choices=["seeker", "baseline", "overwhelm", "ubique", "probestop"], help="play just this duel (repeatable)")
    group_duel.add_argument("--rig", type=Path)
    group_duel.add_argument("--queue", type=Path)
    group_duel.add_argument("--json", action="store_true")
    for command in (group_install, group_smoke, group_live, group_queue, group_regress, group_duel):
        command.add_argument("--other-build", metavar="REASON", help="the rig's core is not the target build, on purpose; say why (else the command refuses)")
    group_coverage = group_sub.add_parser("fix-coverage", help="what a live run shows about the things a revival changed: each changed hull, variant, "
                                          "weapon, wing, system, hull mod and class as FOUGHT, ABOARD (on a ship that fought), LOADED or NOT_SEEN; "
                                          "read-only (ROADMAP-3 93.10)")
    group_coverage.add_argument("workspace", type=Path)
    group_coverage.add_argument("test_id", help="a run of this mod on the rig")
    group_coverage.add_argument("--rig", type=Path)
    group_coverage.add_argument("--queue", type=Path)
    group_coverage.add_argument("--json", action="store_true")
    group_followup = group_sub.add_parser("followup", help="plan the next battles for the changed weapons, systems and ships a live run did not show working: "
                                          "which ships, how long, why, and what only a person can check; launches nothing without --run (ROADMAP-3 109.1, 109.2)")
    group_followup.add_argument("workspace", type=Path)
    group_followup.add_argument("test_id", help="a run of this mod on the rig")
    group_followup.add_argument("--seed", type=int, default=1, help="chooses the other ships of each battle (default 1); the game's own AI has no seed")
    group_followup.add_argument("--attempts", type=int, default=3, help="the most battles to plan (default 3)")
    group_followup.add_argument("--run", action="store_true", help="play the planned battles on the rig, each as its own live run <TESTID>-F1, -F2, ..., until every "
                                "open item was seen, a run crashes or fails, or a limit is reached; the rig must still hold what TESTID ran with; records nothing")
    group_followup.add_argument("--minutes", type=float, default=45.0, help="with --run: start no further battle after this many minutes (default 45)")
    _add_direct_args(group_followup)
    group_followup.add_argument("--other-build", metavar="REASON", help="with --run: the rig's core is not the target build, on purpose; say why")
    group_followup.add_argument("--rig", type=Path)
    group_followup.add_argument("--queue", type=Path)
    group_followup.add_argument("--json", action="store_true")
    group_report_cmd = group_sub.add_parser("report", help="per-mod verdicts for a group's run log")
    add_strict(group_report_cmd, group_queue, group_regress)
    group_report_cmd.add_argument("log", type=Path, help="the run's stdout log (bf-test launch) or the rig's starsector.log")
    group_report_cmd.add_argument("--rig", type=Path)
    group_report_cmd.add_argument("--queue", type=Path)
    group_report_cmd.add_argument("--config", type=Path, metavar="FILE",
                                  help="judge with this probe config instead of the run's own (which the run keeps beside its manifest, 93.29)")
    group_report_cmd.add_argument("--json", action="store_true")


def _probe_plan(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group plan`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.probe_group import ProbeGroupError
    from bridgeforge.probe.probe_group import plan_groups
    from bridgeforge.probe.probe_group import DEFAULT_PROVIDER_SOURCES
    sources = args.provider_source if args.provider_source is not None else [p for p in DEFAULT_PROVIDER_SOURCES if p.is_dir()]
    from bridgeforge.probe.probe_group import ready_workspaces
    # Workspace arguments take a path ("In operation/<name>") or a bare name; the plan matches folder names
    # (`--retest "In operation/X"` was read as In operation/In operation/X, 2026-10-13).
    args.retest = [Path(name).name for name in args.retest]
    args.exclude = [Path(name).name for name in args.exclude]
    args.solo = [Path(name).name for name in args.solo]
    retest = [Path(queue) / name for name in args.retest]
    missing = [str(p) for p in retest if not (p / "working" / "mod_info.json").is_file()]
    if missing:
        raise ProbeGroupError("--retest needs a workspace with working/mod_info.json: " + ", ".join(missing))
    result = plan_groups(queue, rig, size=args.size, exclude=set(args.exclude), solo=set(args.solo) | set(args.retest), auto_solo=not args.no_auto_solo,
                         extra_sources=sources, workspaces=[*ready_workspaces(queue), *[p for p in retest if p not in ready_workspaces(queue)]])
    target = args.write or queue / "PROBE_GROUPS.json"
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")
    if not args.json:
        for group in result["groups"]:
            print(f"Group {group['group']} ({len(group['members'])} mod(s)): " + ", ".join(m["workspace"] for m in group["members"]))
        for item in result.get("raw_folders") or []:
            print(f"Not taken in: {item['folder']} is a raw mod folder, no workspace yet. Run: {item['next']}")
        for item in result["unplaced"]:
            print(f"Not grouped: {item['workspace']} - {item['reason']}")
            for problem in item.get("providers") or []:
                print(f"    {problem}")
        staging = sorted({f"{p['mod_id']} from {p.get('source') or p['workspace']}" for g in result["groups"] for m in g["members"] for p in m.get("stage_providers") or []})
        if staging:
            print("Providers to stage (install those groups with --stage-providers): " + "; ".join(staging))
        print(f"Plan written: {target}. Next: bridgeforge probe-group install <N>, then bf-test.ps1 launch <TESTID>.")
    return result


def _probe_install(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group install`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.last_pass_mods import left_out_lines, repeated_lines
    from bridgeforge.probe.probe_config import NO_ICON
    from bridgeforge.probe.probe_group import install_group
    from bridgeforge.rig.rig_libraries import library_lines
    plan = json.loads((args.plan or queue / "PROBE_GROUPS.json").read_text(encoding="utf-8"))
    result = install_group(plan, args.group, queue, rig, stage=args.stage_providers, with_lunalib=args.with_lunalib,
                           setups=args.setup, expect_supply=args.expect_supply, save_after_checks=args.save_after_checks,
                           save_reload_after_days=args.save_reload_after_days, save_reload_note=args.save_reload_note,
                           no_lunalib=args.no_lunalib, also_enable=args.also_enable, keep_saves=args.keep_saves, libs_from=args.libs_from,
                           repeat_last_pass=not args.without_last_pass_mods)
    if not args.json:
        print(f"Group {result['group']} installed: {', '.join(result['members'])}")
        saves = result.get("saves_aside") or {}
        if saves.get("moved"):
            print(f"  moved {len(saves['moved'])} earlier save(s) aside to {saves['to']} (93.50; --keep-saves keeps them)")
        if saves.get("left"):
            print(f"  WARN {saves['left']}")
        for item in result["staged_providers"]:
            dropped = item.get("dropped_resources") or []
            print(f"  provider {item['mod_id']} {item['version']} from {item['workspace']}: {item['action']} (id, version and files verified)")
            if dropped:
                print(f"  WARN {len(dropped)} file(s) of {item['workspace']} left out by the shipped-copy filter, not only code: "
                      f"{', '.join(dropped[:5])}{' ...' if len(dropped) > 5 else ''}")
        for line in library_lines(result["libraries"]):
            print(line)
        for item in result["copied"]:
            print(f"  {item['workspace']}: {item['action']}")
        print(f"  enabled_mods.json -> {result['enabled_mods']}")
        for line in [*repeated_lines(result["as_in_last_pass"]), *left_out_lines(queue, result["members"], rig, result["enabled_mods"])]:
            print(line)
        for folder in result.get("probe_mission_added", []):
            print(f"  added the probe mission to {folder}'s mission list (it replaces the list; RC8 would hide the probe)")
        for item in result.get("moved_aside", []):
            print(f"  moved {item['folder']} to mods-disabled-providers: it shares mod id {item['mod_id']} with {item['kept']}")
        for item in result.get("incomplete_providers", []):
            print(f"  WARN {item['folder']} lacks {', '.join(item['missing'])} that the real install has; recopy it")
        for item in result.get("dependency_version_conflicts", []):
            print(f"  WARN {item['mod_id']} wants {item['dependency']} {item['wanted']}, rig has {item['installed']}: "
                  "RC8 disables a mod whose dependency major differs (RC8-23); fix its mod_info.json")
        if not result["probe_icon"]:
            print(f"  WARN {NO_ICON}")
        if result.get("lunalib"):
            print(f"  LunaLib: {result['lunalib']}")
        if result.get("lunalib_advice"):
            print(f"  WARN {result['lunalib_advice']}")
        print(f"  probe will check {result['checked_ids']} content id(s). New Game, wait one in-game day, quit, then probe-group report <log>.")
    return result


def _play(args: argparse.Namespace, rig: Path, direct):
    """The live run and, with --save-reload after a LIVE_DONE, the reload: (live, reloaded or None).

    The owner's preferences are taken once for both launches and given back after the second: the first launch's save moves
    `continue` to the rig's save, and the reload's Continue loads that last save (RC8-29). Given back in between, `continue`
    named the owner's save instead (review of #269, ROADMAP-3 98.23 a)."""
    import contextlib

    from bridgeforge.live.live_run import live_run
    from bridgeforge.rig.rig_prefs import owner_prefs_kept

    with owner_prefs_kept() if args.save_reload else contextlib.nullcontext():
        live = live_run(rig, args.test_id, bat_name=args.bat, menu_timeout=args.menu_timeout,
                        natural_exit=args.natural_exit, exit_wait=args.exit_wait, save_reload=args.save_reload,
                        graceful_exit=not args.no_graceful_close, interactive=args.interactive, direct=direct)
        if not (args.save_reload and live.verdict == "LIVE_DONE"):
            return live, None
        from bridgeforge.save.save_reload_run import reload_run

        return live, reload_run(rig, f"{args.test_id}-reload", bat_name=args.bat, menu_timeout=args.menu_timeout, direct=direct)


def _probe_live(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group live`: its result, or an exit code when it stops early."""
    from bridgeforge.live.input_recorder import describe as describe_desktop
    from bridgeforge.live.prepatcher_log import describe as describe_prepatcher
    from bridgeforge.live.rig_config import give_back_config
    from bridgeforge.run_manifest import refuse_if_owned
    if args.interactive:
        print("Starting the game: play, then close it; nothing is clicked for you after the launcher's Play button.", file=sys.stderr)
    else:
        print("Starting the live run: leave the mouse and keyboard alone until it finishes (about three minutes after loading).", file=sys.stderr)
    print(f"  launcher: {launcher_for(rig, args.bat)}", file=sys.stderr)
    if args.save_reload and args.interactive:
        print("bridgeforge: --save-reload cannot be combined with --interactive", file=sys.stderr)
        return 2
    try:
        direct = _direct_from(args)
        refuse_if_owned(rig, "a live run")
        give_back_config(rig)  # a killed follow-up battle's
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.save_reload:
        from bridgeforge.save.save_reload_run import clear_stale_fingerprint, save_reload_configured
        if not save_reload_configured(rig):
            print("bridgeforge: --save-reload needs the rig probe config's save_reload.after_days (install with --save-reload-after-days N)", file=sys.stderr)
            return 2
        clear_stale_fingerprint(rig)
    live, reloaded = _play(args, rig, direct)
    result = {"verdict": live.verdict, "stage": live.stage, "detail": live.detail, "rounds": live.rounds, "stages": live.stages, "log": live.log,
              "prepatcher": live.prepatcher, "desktop": live.desktop, "interruption": live.interruption, "jvm_crash": live.jvm_crash}
    first_prepatcher, first_desktop = describe_prepatcher(live.prepatcher), describe_desktop(live.desktop)
    if reloaded is not None:
        from bridgeforge.save.save_fingerprint import parse_fingerprint
        block = parse_fingerprint(Path(reloaded.log).read_text(encoding="utf-8", errors="replace")) if reloaded.log and Path(reloaded.log).is_file() else None
        result["reload"] = {"verdict": reloaded.verdict, "stage": reloaded.stage, "detail": reloaded.detail, "stages": reloaded.stages,
                            "log": reloaded.log, "reload_after_save": bool(block and block["compare_observed"]), "fingerprint": block,
                            "prepatcher": reloaded.prepatcher, "desktop": reloaded.desktop, "interruption": reloaded.interruption,
                            "jvm_crash": reloaded.jvm_crash}
        if not args.json:
            for line in (describe_prepatcher(reloaded.prepatcher), describe_desktop(reloaded.desktop)):
                if line:
                    print(f"  reload {line}")
            print(f"  reload: {reloaded.verdict}; reload_after_save={result['reload']['reload_after_save']}; "
                  f"equal={block['equal'] if block else None}; differing sections: {', '.join(block['diff_sections']) if block and block['diff_sections'] else 'none'}")
            print(reload_next_step(rig, args.test_id, block))
        if reloaded.verdict != "LIVE_DONE":
            live = reloaded
    if not args.json:
        print(f"{live.verdict}: stages {', '.join(live.stages) or 'none'}; combat rounds {live.rounds}")
        if first_prepatcher:  # after a failed reload the verdict above is the reload's: say whose this line is (review)
            print(f"  {'first launch: ' if args.save_reload else ''}{first_prepatcher}")
        if first_desktop:
            print(f"  {'first launch: ' if args.save_reload else ''}{first_desktop}")
        if live.verdict == "LIVE_INTERRUPTED":  # 100.10: a person used the machine; inconclusive, never a mod failure
            print(f"  interrupted (at {live.stage}): {live.detail}")
        elif live.verdict != "LIVE_DONE":
            print(f"  stuck at {live.stage}: {live.detail}")
        else:
            print(f"  Next: bridgeforge probe-group report \"{live.log}\", then record --archive.")
    if live.verdict != "LIVE_DONE":
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1
    return result


def _write_variant_plan(args: argparse.Namespace, queue: Path, rig: Path, out: Path) -> Path:
    """88.4: the chosen group once per build, written beside the summary for the queue to run."""
    from bridgeforge.live.live_variants import LiveVariantError, parse_variants, variant_plan

    if args.archive:
        raise LiveVariantError("--variant compares builds and is never recorded; leave out --archive")
    if len(args.group) != 1:
        raise LiveVariantError("--variant needs exactly one --group")
    source = json.loads(args.plan.read_text(encoding="utf-8"))
    target = out.with_name(out.stem + ".variants-plan.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, json.dumps(variant_plan(source, args.group[0], parse_variants(args.variant), queue, rig), indent=2, ensure_ascii=False))
    return target


def _probe_live_queue(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group live-queue`: its result."""
    from datetime import date as _date

    from bridgeforge.live_queue import live_queue
    out = args.out or Path(queue) / "_live-queue" / f"{'live-variants' if args.variant else 'live-queue'}-{_date.today():%Y%m%d}.json"
    if args.refresh and not args.archive:
        print("bridgeforge: --refresh only applies with --archive", file=sys.stderr)
        return 2
    if args.libs_from is not None and not args.libs_from.is_dir():
        print(f"bridgeforge: --libs-from {args.libs_from} is not a folder", file=sys.stderr)
        return 2
    plan, groups = args.plan, args.group
    try:
        direct = _direct_from(args)
        if args.variant:
            plan, groups = _write_variant_plan(args, queue, rig, out), []
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print("Starting the live queue: leave the mouse and keyboard alone until it finishes.", file=sys.stderr)
    result = live_queue(plan, queue, rig, out, groups=groups, archive=args.archive, refresh=args.refresh, note=args.note,
                        test_prefix=args.test_prefix or (f"AB-{_date.today():%Y%m%d}" if args.variant else None), bat=args.bat,
                        also_enable=args.also_enable, quiet=args.quiet, direct=direct,
                        libs_from=args.libs_from, repeat_last_pass=not args.without_last_pass_mods)
    if not args.json:
        print(f"{len(result['groups'])} group(s) run; summary {out}")
        for row in result["attention"]:
            print(f"  look at group {row['group']} ({', '.join(row['members'])}): {row['summary']}")
        if result.get("stopped"):  # pause or 100.10 interruption; shown under --quiet too
            print(f"STOPPED: {result['stopped']}")
    if args.variant:
        from bridgeforge.live.live_variants import compare_rows, comparison_lines

        result = {**result, "comparison": compare_rows(result["groups"])}
        atomic_write_text(out, json.dumps(result, indent=2, ensure_ascii=False))
        if not args.json:
            print("\n".join(["Builds compared:", *comparison_lines(result["comparison"])]))
            if json.loads(plan.read_text(encoding="utf-8"))["compares"]["scenarios_differ"]:
                print("  the builds carry different PROBE_SCENARIO.json files, so the probe did not take the same steps in each")
            if result.get("rig"):
                print(f"  {result['rig']}")
    return result


def _probe_regress(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group regress`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.probe_group import ProbeGroupError
    from bridgeforge.substitutes import REPO_ROOT
    from datetime import date as _date

    from bridgeforge.regress import rejudge, run_regression
    out = args.out or Path(queue) / "_regress" / f"regress-{_date.today():%Y%m%d}.json"
    if args.rejudge:
        out = args.out or Path(queue) / "_regress" / f"rejudged-{_date.today():%Y%m%d}.json"
        result = rejudge(queue, rig, args.rejudge, out)
    elif args.changed_since:
        from bridgeforge.regress_changed import RegressChangedError, run_changed
        out = args.out or Path(queue) / "_regress" / f"regress-changed-{_date.today():%Y%m%d}.json"
        try:
            print("Starting the changed-only regression pass: leave the mouse and keyboard alone until it finishes.", file=sys.stderr)
            result = run_changed(queue, rig, out, args.changed_since, repo_root=REPO_ROOT, bat=args.bat, size=args.size, limit=args.limit,
                                 quiet=args.quiet, test_prefix=args.test_prefix, clear_hold=args.clear_hold)
        except RegressChangedError as exc:
            raise ProbeGroupError(str(exc)) from exc
        if not args.json:
            print(f"{len(result['selected'])} workspace(s) rerun, {len(result['changed_verdicts'])} verdict(s) changed; summary {out}")
            for why, count in Counter(result["skipped"].values()).most_common():
                print(f"  {count} skipped: {why}")
            for name, row in result["changed_verdicts"].items():
                print(f"  {name}: {row['previous']} -> {row['verdict']} ({row['why']})")
            if result.get("hold"):
                print(f"  REGRESSION: later --changed-since runs stop until a person looks ({result['hold']}).")
    else:
        print("Starting the regression pass: leave the mouse and keyboard alone until it finishes (about five minutes a group).", file=sys.stderr)
        result = run_regression(queue, rig, out, bat=args.bat, size=args.size, limit=args.limit, only=args.only or None,
                            quiet=args.quiet, test_prefix=args.test_prefix)
    if not args.json and not args.changed_since:
        print(f"{len(result['groups'])} group(s); {len(result['attention'])} item(s) need a look; summary {out}")
        for item in result["attention"]:
            print(f"  group {item['group']}: {item.get('mod') or item.get('members')}: {item['why']}")
    return result


def _probe_duel(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group duel`: its result, or an exit code when it stops early."""
    from bridgeforge.duel_run import run_duel
    print("Starting the duel run: leave the mouse and keyboard alone until it finishes (about ten minutes).", file=sys.stderr)
    result = run_duel(rig, args.test_id, bat_name=args.bat, only=tuple(args.only) or None)
    if not args.json:
        print(f"played: {', '.join(result['played']) or 'none'}" + (f"; PROBLEM: {result['problem']}" if result["problem"] else ""))
        for label, row in result["summary"].items():
            print(f"  {label}: fight lasted {row['fight_game_seconds']} game s / {row['fight_real_seconds']} real s before the first kill; avg frame {row['avg_ms_before']} ms before the first destruction, {row['avg_ms_after']} ms after; worst frame {row['worst_frame_ms']} ms "
                  f"(worst after a destruction {row['worst_after_destruction_ms']} ms); peak hulks {row['peak_hulks']}, ships {row['peak_ships']}, projectiles {row['peak_projectiles']}")
        print(f"  log {result['log']}")
    if result["problem"]:
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1
    return result


def _probe_smoke(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group smoke`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.probe_record import smoke_group
    try:
        direct = _direct_from(args)
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    result = smoke_group(rig, bat_name=args.bat, timeout=args.timeout, log_name=args.log_name, direct=direct)
    if not args.json:
        boot = result["boot"]
        print(f"{result['verdict']}: {boot['status']} in {boot['elapsed_seconds'] or 0:.0f}s; FATAL={result['fatal']} MOD-ERROR={result['mod_errors']}; log {boot['log']}")
        if boot["status"] != "PASS":
            print(f"  {boot['reason']}")
        for line in result["load_errors"]:
            print(f"  load error: {line}")
        print("  Startup only: New Game generation and combat still need the real run.")
    if result["verdict"] != "SMOKE_PASS":
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1
    return result


def _probe_links(args: argparse.Namespace, queue: Path, rig: Path) -> int:
    """`probe-group links`: the cross-mod link check over the rig's enabled mods, or the folders given; exit 1 on a problem."""
    from bridgeforge.probe.probe_group import _mod_info
    from bridgeforge.probe.provider_links import check_links, enabled_rig_mods, render_lines
    if args.mod:
        mods: dict = {}
        for folder in args.mod:
            mod_id = _mod_info(folder).get("id")
            if not isinstance(mod_id, str) or not mod_id:
                print(f"bridgeforge: {folder} has no mod_info.json id", file=sys.stderr)
                return 2
            if mod_id in mods:  # two versions of one mod: only one could be enabled (review 2026-12-20)
                print(f"bridgeforge: {folder} and {mods[mod_id]} are both {mod_id}; check one at a time", file=sys.stderr)
                return 2
            mods[mod_id] = folder
    else:
        mods = enabled_rig_mods(rig)
    if args.core is not None and not (args.core / "starfarer.api.jar").is_file():
        print(f"bridgeforge: {args.core} holds no starfarer.api.jar: not a starsector-core", file=sys.stderr)
        return 2
    core = args.core or (rig / "starsector-core" if (rig / "starsector-core").is_dir() else None)
    result = check_links(mods, core)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(render_lines(result)))
    # A jar that cannot be read hides its classes: every reference to them would pass as "defined by no mod".
    return 1 if result["problems"] or result["unread"] else 0


def _probe_bisect(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group bisect`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.probe_group import bisect_group
    plan_path = args.plan or queue / "PROBE_GROUPS.json"
    result = bisect_group(json.loads(plan_path.read_text(encoding="utf-8")), args.group)
    atomic_write_text(plan_path, json.dumps(result, indent=2))
    if not args.json:
        for group in result["groups"][-2:]:
            print(f"Group {group['group']} ({len(group['members'])} mod(s)): " + ", ".join(m["workspace"] for m in group["members"]))
        print(f"Plan updated: {plan_path}. Install and run each half.")
    return result


def _probe_record(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group record`: its result, or an exit code when it stops early."""
    from bridgeforge.probe.probe_record import record_group
    from bridgeforge.run_manifest import ManifestError, run_inputs

    try:  # the run's own probe config and enabled list, not the next group's (93.29 review: it recorded the next group)
        inputs = run_inputs(rig, args.test_id)
        config = json.loads(inputs["config"].decode("utf-8"))
    except (ManifestError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    result = record_group(rig / "logs" / f"{args.test_id}.stdout.log", config, queue, rig, test_id=args.test_id, archive=args.archive, refresh=args.refresh,
                          accept=args.accept, note=args.note, observe_exit=args.observe_exit, enabled=inputs["enabled"])
    result["probe_config_source"] = inputs["source"]
    if not args.json:
        print(f"probe config: {inputs['source']}")
        if result.get("stopped"):
            print(f"STOPPED, not everything recorded: {result['stopped']}")
        for item in result.get("left_out") or []:  # 98.23 (m): the other members were recorded
            lines = item["uncovered_probe_fail"] + item["uncovered_caught_exceptions"]
            print(f"LEFT OUT {item['workspace']} ({item['mod_id']}): no acceptance covers {'; '.join(lines)}")
        print(f"Recorded LIVE_VALIDATED ({result['probe_version']}): {', '.join(result['recorded']) or 'none'}")
        if args.archive:
            print(f"Archived to Done/: {', '.join(result['archived']) or 'none'}")
        for item in result["skipped"]:
            print(f"  not recorded: {item['mod_id']} ({item['verdict']}) {item.get('archive', '')}")
        for item in result.get("warnings", []):
            print(f"  WARN {item}")
        for mod_id, warnings in sorted((result.get("probe_warnings") or {}).items()):
            for line in warning_lines(warnings):
                print(f"  {mod_id or '(group)'}: {line}")
        if result.get("exercised_note"):
            print(f"  Note: {result['exercised_note']}")
        if args.accept:
            from bridgeforge.archive_checks import archive_offer

            for line in archive_offer(result, queue):
                print(line)
    return result


def _probe_class_rule(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group class-rule`: exit 1 while a line is left for a person."""
    from bridgeforge.probe.class_rule import class_rule, render
    from bridgeforge.run_manifest import ManifestError

    try:
        result = class_rule(rig, queue, args.test_id, apply=args.apply)
    except ManifestError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(render(result)))
    return 1 if result["unowned"] or any(mod["left"] for mod in result["mods"]) else 0


def _run_followup(args: argparse.Namespace, rig: Path) -> int:
    from bridgeforge.live.live_run import live_run
    from bridgeforge.probe.battle_retry import CRASH, RUN_FAILED, SEEN, UNBOUND, report_lines, report_path, retry
    from bridgeforge.probe.strict_exit import NEEDS_PERSON_EXIT

    direct = _direct_from(args)
    report = retry(args.workspace, rig, args.test_id, lambda run_id, bat: live_run(rig, run_id, bat_name=bat, scenario="probe-group followup", direct=direct),
                   seed=args.seed, attempts=args.attempts, minutes=args.minutes, said=lambda line: print(line, file=sys.stderr, flush=True))
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else "\n".join([*report_lines(report), f"Report: {report_path(rig, args.test_id, report['workspace'])}"]))
    if report["stop"] == SEEN and not report["person"]:
        return 0
    return 1 if report["stop"] in (CRASH, RUN_FAILED, UNBOUND) else NEEDS_PERSON_EXIT  # the battles were played; what they did not show is a person's


def _probe_followup(args: argparse.Namespace, _queue: Path, rig: Path) -> dict | int:
    """`probe-group followup`: the plan, or with --run the battles played (109.2)."""
    from bridgeforge.probe.battle_followup import followup, plan_lines

    if args.run:
        return _run_followup(args, rig)
    try:
        result = followup(args.workspace, rig, args.test_id, seed=args.seed, attempts=args.attempts)
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        print("\n".join(plan_lines(result)))
    return result


def _probe_fix_coverage(args: argparse.Namespace, _queue: Path, rig: Path) -> dict | int:
    """`probe-group fix-coverage`: its result."""
    from bridgeforge.probe.fix_coverage import coverage_lines, fix_coverage

    try:
        result = fix_coverage(args.workspace, rig, args.test_id)
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        if result["warning"]:
            print(f"WARN: {result['warning']}")
        print("\n".join(coverage_lines(result)))
    return result


def _probe_report(args: argparse.Namespace, queue: Path, rig: Path) -> dict | int:
    """`probe-group report` (any other sub-command): its result."""
    from bridgeforge.probe.probe_record import accepted_probe_findings, group_report
    from bridgeforge.run_manifest import ManifestError, run_id_of_log, run_inputs

    try:  # the run's own probe config and enabled list, not whatever the rig holds now (93.29)
        if getattr(args, "config", None) is not None:
            inputs: dict = {"config": Path(args.config).read_bytes(), "source": f"the config given with --config ({args.config})", "enabled": None}
        else:
            inputs = run_inputs(rig, run_id_of_log(args.log))
        config = json.loads(inputs["config"].decode("utf-8"))
    except (ManifestError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        print(f"probe config: {inputs['source']}")
    result = group_report(args.log, config, mods_dir=rig / "mods", accepted=accepted_probe_findings(queue, rig / "mods"),
                          enabled=inputs["enabled"])
    result["probe_config_source"] = inputs["source"]
    if not args.json:
        print(f"FATAL={result['fatal']} MOD-ERROR={result['mod_errors']}; content-ids ran: {result['content_ids_ran']}")
        if result.get("interruption"):  # 100.10: LIVE_INTERRUPTED; record refuses this log
            found = result["interruption"]
            print(f"  WARN LIVE_INTERRUPTED: {found['foreign']} inputs the harness did not send (first at {found['first']}); "
                  "a person used the machine, so these verdicts are inconclusive and record refuses the run")
        for mod_id, verdict in sorted(result["members"].items()):
            print(f"  {verdict['verdict']:<10} {mod_id}")
            for item in verdict["failures"] + verdict["crashes"]:
                print(f"      {item}")
            for item in verdict.get("accepted", []):
                print(f"      (accepted, not a failure) {item}")
            for warning in warning_lines(verdict.get("warnings")):
                print(f"      {warning}")
        for item in result["unattributed"]:
            print(f"  (group) {item}")
        for warning in warning_lines(result.get("unattributed_warnings")):
            print(f"  (group) {warning}")
        if result.get("combat_filler_sides"):
            print(f"  combat: vanilla filler ships stood in for side(s) {', '.join(result['combat_filler_sides'])} (the group had no mod ships there)")
        rounds = result.get("combat_rounds") or {}
        if rounds.get("missing"):
            slices = ", ".join(f"round {r} (hulls {h})" for r, h in zip(rounds["missing"], rounds["missing_hulls"]))
            print(f"  WARN combat: {slices} of {rounds['planned']} never started a battle (battles fought rounds "
                  f"{', '.join(map(str, rounds['started'])) or 'none'}); those hulls were not in combat")
        for number, end in enumerate(rounds.get("ended") or [], 1):
            if end["reason"] in ("side-wiped", "engine-ended"):  # 96.13: won early, so later-deployed hulls may not have fought
                print(f"  combat: battle {number} ended early ({end['reason']}): {end['detail']}")
        for line in (undeployed_line(result.get("combat_undeployed")), loadouts_line(result.get("combat_undeployed"))):
            if line:
                print(line)
    return result


WARNINGS_SHOWN = 10


def warning_lines(warnings: list[str] | None) -> list[str]:
    """The probe's WARN lines of one member. They do not change its verdict, and until 106.3 nothing but `log-triage` showed them."""
    warnings = warnings or []
    more = [f"and {len(warnings) - WARNINGS_SHOWN} more warning(s); --json lists them all"] if len(warnings) > WARNINGS_SHOWN else []
    return [f"(warning, not a failure) {item}" for item in warnings[:WARNINGS_SHOWN]] + more


UNDEPLOYED_SHOWN = 10


def undeployed_line(undeployed: dict | None) -> str | None:
    """The report's WARN for planned hulls with no `combat-deployment` line (93.67: every planned hull should fight, hidden or
    not), or None when every one deployed or no battle was planned."""
    missing = undeployed.get("missing") if undeployed else None
    if not undeployed or not missing:
        return None
    more = f" and {len(missing) - UNDEPLOYED_SHOWN} more" if len(missing) > UNDEPLOYED_SHOWN else ""
    return (f"  WARN combat: {len(missing)} of {undeployed['planned']} planned hulls never deployed (in reserve when the battle "
            f"ended, or their round never started): {', '.join(missing[:UNDEPLOYED_SHOWN])}{more}")


def loadouts_line(undeployed: dict | None) -> str | None:
    """How many of the loadouts the mod's code names and the plan does not deploy fought (93.30), or None when the plan had none."""
    loadouts = (undeployed or {}).get("loadouts")
    if not loadouts:
        return None
    missing = loadouts["missing"]
    more = f" and {len(missing) - UNDEPLOYED_SHOWN} more" if len(missing) > UNDEPLOYED_SHOWN else ""
    return (f"  {'WARN ' if missing else ''}combat: {loadouts['planned'] - len(missing)} of {loadouts['planned']} extra loadouts the mod's code names fought"
            + (f"; not {', '.join(missing[:UNDEPLOYED_SHOWN])}{more}" if missing else ""))


_SUB_COMMANDS = {
    "plan": _probe_plan,
    "install": _probe_install,
    "live": _probe_live,
    "live-queue": _probe_live_queue,
    "fix-coverage": _probe_fix_coverage,
    "followup": _probe_followup,
    "regress": _probe_regress,
    "duel": _probe_duel,
    "smoke": _probe_smoke,
    "links": _probe_links,
    "bisect": _probe_bisect,
    "record": _probe_record,
    "class-rule": _probe_class_rule,
}


RUNS_THE_RIG = ("install", "smoke", "live", "live-queue", "regress", "duel")


def _refuse_other_build(rig: Path, reason: str | None) -> None:
    """Say which build the rig's core is, and stop when it is not the target's: a run there says nothing about the target (93.4)."""
    from bridgeforge.probe.probe_group import ProbeGroupError
    from bridgeforge.rig.rig_doctor import build_against_target
    from bridgeforge.targets import TargetError

    try:
        build, target = build_against_target(rig)
    except TargetError as exc:
        raise ProbeGroupError(str(exc)) from exc
    print(f"Rig {rig.name}: core {build or 'of an unknown build'}, target {target or 'not set'}"
          + (f"; other build allowed: {reason}" if reason and build != target else ""), file=sys.stderr)
    if build and target and build != target and not (reason or "").strip():
        raise ProbeGroupError(f"the rig's core is {build} and the target is {target}; use a rig on the target, or give --other-build REASON")


def _run_probe_group(args: argparse.Namespace) -> int:
    from bridgeforge.probe.probe_group import ProbeGroupError
    from bridgeforge.substitutes import REPO_ROOT
    queue = (args.queue or REPO_ROOT / "In operation").expanduser().resolve()
    rig = (args.rig or queue / "_rig").expanduser().resolve()
    try:
        if (args.probe_group_command in RUNS_THE_RIG or getattr(args, "run", False)) and not getattr(args, "rejudge", None):  # --rejudge reads old logs only
            _refuse_other_build(rig, args.other_build)
        outcome = _SUB_COMMANDS.get(args.probe_group_command, _probe_report)(args, queue, rig)
    except (ProbeGroupError, ProbeConfigError, OSError, ValueError, StopIteration) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    return outcome if isinstance(outcome, int) else finish(args, outcome)


def run_cli(args: argparse.Namespace) -> int:
    return _run_probe_group(args) if args.command == "probe-group" else 2

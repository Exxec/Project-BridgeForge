"""`probe-group regress --changed-since COMMIT`: rerun only the archives that need it (ROADMAP item 73 G2).

A full regression pass plays every LIVE_VALIDATED workspace (about five minutes a group). Most of that is wasted when nothing
that could change a verdict has changed. A workspace is rerun when

- the probe or the harness changed since COMMIT (`git diff COMMIT`: `probe-mod/`, the live driver, launcher click, rig preferences,
  boot test, probe-group install/report code): then every verdict is suspect, so every validated workspace reruns; or
- its own shipped files changed since its last PASS run record (`live_trust.live_status` is not CURRENT; `In operation/` is
  gitignored, so the run record's hash is the only history of a workspace).

Owner decision 4 (2026-10-14): an overnight run on the dedicated rig is allowed, results are reported and never acted on, and a
run that finds a regression stops further runs until a person looks. The stop is a hold file in `<queue>/_regress/`; a
`--changed-since` run refuses to start while it exists (`--clear-hold` removes it). Nothing here schedules anything.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Callable

from .jsonl_log import read_records
from .safeio import atomic_write_json

# Paths (relative to the repository root, forward slashes) whose change can alter any archive's live verdict. The three packages
# are named whole: when their modules moved out of the root, a list of single files went on naming the two-line shims left behind
# and a change to the real harness selected nothing (ROADMAP-3 107.2). A test checks that each path exists.
PROBE_HARNESS_PREFIXES = (
    "probe-mod/",
    "bridgeforge/live/",
    "bridgeforge/probe/",
    "bridgeforge/rig/",
    "bridgeforge/boot_test.py",
    "bridgeforge/campaign_layout.py",
    "bridgeforge/campaign_perf.py",
    "bridgeforge/compat_sets.py",
    "bridgeforge/compat_sets/",
    "bridgeforge/conversion_checks.py",
    "bridgeforge/copy_drift.py",
    "bridgeforge/crash_log.py",
    "bridgeforge/duel_run.py",
    "bridgeforge/env_check.py",
    "bridgeforge/exercised.py",
    "bridgeforge/exit_observation.py",
    "bridgeforge/game_click.py",
    "bridgeforge/graceful_exit.py",
    "bridgeforge/group_accept.py",
    "bridgeforge/launch.py",
    "bridgeforge/launcher_click.py",
    "bridgeforge/launcher_text.py",
    "bridgeforge/live_queue.py",
    "bridgeforge/log_triage.py",
    "bridgeforge/manifest_echo.py",
    "bridgeforge/new_game_generic.py",
    "bridgeforge/probe_profiles/",
    "bridgeforge/regress.py",
    "bridgeforge/run_manifest.py",
    "bridgeforge/save/save_fingerprint.py",
    "bridgeforge/save/save_reload_run.py",
    "bridgeforge/screen_read.py",
    "bridgeforge/soak_report.py",
    "bridgeforge/window_watch.py",
    "tools/bf-test.ps1",
)
# Files of those packages that take no part in playing or judging a run, with what they do instead.
NOT_HARNESS = {
    "bridgeforge/live/idle_gate.py": "decides when a run may start; never changes one",
    "bridgeforge/live/run_queue.py": "starts other commands in order; never changes one",
    "bridgeforge/live/live_ledger.py": "lists recorded runs",
    "bridgeforge/live/pause.py": "refuses to start a run; never changes one",
    "bridgeforge/probe/fix_coverage.py": "reports on a finished run",
    "bridgeforge/probe/revalidate_plan.py": "plans which groups to run",
    "bridgeforge/probe/revalidate_steps.py": "plans which groups to run",
    "bridgeforge/rig/queue_rig.py": "finds a rig for commands that play nothing",
    "probe-mod/README.md": "documentation",
    "probe-mod/battle-mod/": "fleet battles of a scenario file; no mod's validation plays them",
}
# What the harness imports besides itself, with why a change there selects no archive. A test follows every import of every harness
# file and fails for one that is neither listed above nor here, so a new helper is decided about and not forgotten.
SHARED_CODE = {
    "bridgeforge/archive.py": "archives a mod after its run",
    "bridgeforge/archive_checks.py": "archives a mod after its run",
    "bridgeforge/atlas/atlas_classfile.py": "reads class files",
    "bridgeforge/baseline_audit.py": "decides whether a mod is ready to run",
    "bridgeforge/bootstrap.py": "a command of its own beside the rig commands",
    "bridgeforge/build_tag.py": "names the build in a report",
    "bridgeforge/bytecode/jar_audit.py": "reads class files",
    "bridgeforge/bytecode/java_matrix.py": "finds Java installs",
    "bridgeforge/bytecode/java_toolchain.py": "finds javap",
    "bridgeforge/carry_records.py": "carries records after a run",
    "bridgeforge/corpus/corpus_releases.py": "reads a mod's version",
    "bridgeforge/cut_list.py": "words the line that ends a cut evidence list",
    "bridgeforge/dossier.py": "a command of its own beside the rig commands",
    "bridgeforge/explain_proofs.py": "explains shipped changes for a record",
    "bridgeforge/failure_index.py": "compares a log's failures with the ones on file",
    "bridgeforge/file_hash.py": "hashes files",
    "bridgeforge/game_csv.py": "reads the game's tables",
    "bridgeforge/game_version.py": "compares version texts",
    "bridgeforge/genome/boot.py": "judges gene boots, which record no archive",
    "bridgeforge/intake.py": "reads a mod's id",
    "bridgeforge/jsonl_log.py": "reads and adds to record files",
    "bridgeforge/linkage.py": "reads class files",
    "bridgeforge/locks.py": "keeps two runs apart; never changes one",
    "bridgeforge/machine_ready.py": "says whether there is room for a run; never changes one",
    "bridgeforge/mass_test.py": "a command of its own beside the rig commands",
    "bridgeforge/master_log.py": "reads recorded runs",
    "bridgeforge/mod_files.py": "reads a mod's files",
    "bridgeforge/mod_info_version.py": "reads a mod's version",
    "bridgeforge/paths.py": "says where the folders are",
    "bridgeforge/prepare_test.py": "a command of its own beside the rig commands",
    "bridgeforge/progress.py": "prints progress",
    "bridgeforge/project_board.py": "names a file the rig check reads",
    "bridgeforge/reference_rigs.py": "finds the installs",
    "bridgeforge/regress_changed.py": "chooses what to run",
    "bridgeforge/release.py": "records a licence after a run",
    "bridgeforge/report_status.py": "decides whether a mod is ready to run",
    "bridgeforge/revenantlib_contract.py": "checks RevenantLib",
    "bridgeforge/rig_guard.py": "refuses to write into a rig; puts a test mod of ours in it",
    "bridgeforge/safeio.py": "writes and deletes files",
    "bridgeforge/scan/scan_class_references.py": "lists the classes a mod's data names",
    "bridgeforge/scan/scan_classfile.py": "reads class files",
    "bridgeforge/scan/scan_game_version.py": "reads the core's version",
    "bridgeforge/scan/scan_javatext.py": "reads Java source",
    "bridgeforge/scan/scan_json.py": "reads the game's JSON for the scanner",
    "bridgeforge/scan/scan_json_load.py": "blanks the comments of mod_info.json when a fixer adds to its replace list",
    "bridgeforge/scan/scan_mission_classes.py": "reads the missions a mod ships in a jar",
    "bridgeforge/scan/scan_mission_variants.py": "reads the ships and wings a mission fields",
    "bridgeforge/scan/scan_spec_files.py": "lists the spec files the game reads",
    "bridgeforge/scan/scanner.py": "reads mod_info and other loose JSON",
    "bridgeforge/spw_bridge.py": "a command of its own beside the rig commands",
    "bridgeforge/state_snapshot.py": "copies records after a run",
    "bridgeforge/substitutes.py": "only its name for the repository folder is used",
    "bridgeforge/system_reachability.py": "says which systems a finished run could reach",
    "bridgeforge/targets.py": "names the target core",
    "bridgeforge/test_plan.py": "a command of its own beside the rig commands",
    "bridgeforge/translation_formats.py": "reads string files",
    "bridgeforge/zipsafe.py": "reads jar entries",
}
HOLD_FILE = "REGRESSION_HOLD.json"


class RegressChangedError(ValueError):
    """The commit is unknown, the rig is not isolated, or a regression hold is in place."""


def changed_paths(repo_root: Path, commit: str, git: Callable[[list[str], Path], str] | None = None) -> list[str]:
    """Paths changed between COMMIT and the working tree, forward slashes. Raises RegressChangedError for an unknown commit."""
    if not commit or commit.startswith("-"):
        raise RegressChangedError(f"not a commit: {commit!r}")
    run = git or _git
    try:
        run(["rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"], repo_root)
        # --no-renames: a file moved out of the harness would otherwise be listed under its new name only
        out = run(["diff", "--name-only", "--no-renames", "-z", commit, "--"], repo_root) + "\0" + run(["ls-files", "-z", "--others", "--exclude-standard"], repo_root)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RegressChangedError(f"cannot diff against {commit!r}: {exc}") from exc
    return sorted({line.strip().replace("\\", "/") for line in re.split("[\0\n]", out) if line.strip()})


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=120).stdout


def _left_out(path: str) -> bool:
    return path in NOT_HARNESS or any(entry.endswith("/") and path.startswith(entry) for entry in NOT_HARNESS)


def probe_or_harness_changes(paths: list[str]) -> list[str]:
    return [p for p in paths if not _left_out(p)
            and any(p == prefix or (prefix.endswith("/") and p.startswith(prefix)) for prefix in PROBE_HARNESS_PREFIXES)]


def harness_digest(repo_root: Path) -> str:
    """One digest over every harness file as it is now: a pass resumed under another harness must not keep the first one's verdicts."""
    from .file_hash import sha256_file

    root, digest = Path(repo_root), hashlib.sha256()
    files = {path for prefix in PROBE_HARNESS_PREFIXES for path in ((root / prefix).rglob("*") if prefix.endswith("/") else [root / prefix])
             if path.is_file() and "__pycache__" not in path.parts}
    for relative, path in sorted((path.relative_to(root).as_posix(), path) for path in files):
        if not _left_out(relative):
            digest.update(f"{relative}\0{sha256_file(path)}\n".encode("utf-8"))
    return digest.hexdigest()


def last_recorded_verdict(workspace: Path) -> str | None:
    """The verdict of the workspace's newest run in reports/live_runs.jsonl, or None."""
    try:
        runs = read_records(Path(workspace) / "reports" / "live_runs.jsonl").records
    except OSError:
        return None
    return next((run["verdict"] for run in reversed(runs) if run.get("verdict")), None)


def last_manifest_summary(queue: Path, workspace: Path) -> dict | None:
    """The manifest summary of the workspace's newest bound run record in <queue>/_live, or None (legacy runs have none)."""
    newest = None
    for path in sorted((Path(queue) / "_live").glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or not record.get("manifest"):
            continue
        if any(m.get("workspace") == workspace.name and m.get("provenance") == "BOUND" for m in record.get("members") or []):
            if newest is None or str(record.get("recorded_at", "")) >= str(newest.get("recorded_at", "")):
                newest = record
    # A summary from before 106.3 does not name its run, whose manifest says which game core it used.
    return {"run_id": newest.get("test_id"), **newest["manifest"]} if newest else None


def select_workspaces(queue: Path, changed: list[str], validated: list[Path] | None = None, rig: Path | None = None) -> dict[str, str]:
    """{workspace name: why it reruns} for the validated workspaces that do."""
    return decide_workspaces(queue, changed, validated, rig)[0]


def decide_workspaces(queue: Path, changed: list[str], validated: list[Path] | None = None, rig: Path | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """({workspace: why it reruns}, {workspace: why it is skipped}); every validated workspace is in one of the two (108.3). Besides git and
    the shipped hash, a workspace reruns when the providers, probe config or launcher files of its last bound run differ from the rig now (R1)."""
    from bridgeforge.live.live_trust import live_status
    from .regress import validated_workspaces
    from .run_manifest import environment_drift

    harness = probe_or_harness_changes(changed)
    chosen: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for workspace in validated if validated is not None else validated_workspaces(queue):
        if harness:
            chosen[workspace.name] = f"probe/harness changed ({harness[0]}" + (f" and {len(harness) - 1} more" if len(harness) > 1 else "") + ")"
            continue
        status = live_status(workspace)["status"]
        if status != "CURRENT":
            why = {"STALE": "shipped files changed since the last PASS run", "CONTRADICTED": "the same files failed after the last PASS run",
                   "UNREADABLE": "a line of the run log after the last PASS run cannot be read"}
            chosen[workspace.name] = f"{why.get(status, 'no recorded run hash')} ({status})"
            continue
        summary = last_manifest_summary(queue, workspace) if rig is not None else None
        if summary is None:  # a legacy run has no recorded environment to compare; git and the shipped hash are all there is
            skipped[workspace.name] = "no probe or harness file is among the changes, and its shipped files are unchanged since its last PASS run; " + (
                "that run recorded no environment to compare" if rig is not None else "the environment was not compared")
            continue
        drift = environment_drift(rig, summary)
        if drift:
            chosen[workspace.name] = "environment changed since the last bound run (" + "; ".join(drift[:3]) + ")"
        else:
            skipped[workspace.name] = "no probe or harness file is among the changes, and its shipped files and environment are unchanged since its last PASS run"
    return chosen, skipped


def hold_path(queue: Path) -> Path:
    return Path(queue) / "_regress" / HOLD_FILE


def run_changed(queue: Path, rig: Path, out: Path, commit: str, *, repo_root: Path, bat: str | None = None, size: int = 8,
                limit: int | None = None, quiet: bool = False, test_prefix: str | None = None, clear_hold: bool = False,
                runner: Callable | None = None, git: Callable | None = None) -> dict:
    """Rerun the workspaces `select_workspaces` picks and write per-archive verdicts (all of them) to `out`. Never records."""
    from .boot_test import _is_link

    queue, rig = Path(queue).expanduser().resolve(), Path(rig).expanduser().resolve()
    if not _is_link(rig / "starsector-core"):
        raise RegressChangedError(f"{rig / 'starsector-core'} is not a junction/symlink; unattended runs are for the dedicated rig only")
    hold = hold_path(queue)
    if hold.is_file():
        if not clear_hold:
            raise RegressChangedError(f"a regression hold is in place ({hold}); look at it, then rerun with --clear-hold")
        hold.unlink()
    changed = changed_paths(repo_root, commit, git)
    chosen, skipped = decide_workspaces(queue, changed, rig=rig)
    previous = {name: last_recorded_verdict(queue / name) for name in chosen}
    if runner is None:
        from .regress import run_regression
        runner = run_regression
    if chosen:
        result = runner(queue, rig, out, bat=bat, size=size, limit=limit, only=sorted(chosen), quiet=quiet, test_prefix=test_prefix)
    else:
        result = {"mode": "PROBE_GROUP_REGRESS", "date": f"{date.today():%Y-%m-%d}", "groups": [], "unplaced": [], "attention": []}
    archives = _archive_verdicts(queue, rig, result, chosen, previous)
    result = {**result, "mode": "PROBE_GROUP_REGRESS_CHANGED", "since": commit, "changed_paths": len(changed),
              "selected": chosen, "skipped": skipped, "archives": archives,
              "changed_verdicts": {name: row for name, row in archives.items() if row["changed"]}}
    if any(row["regression"] for row in archives.values()):
        atomic_write_json(hold, {"since": commit, "date": result.get("date"), "regressions": sorted(n for n, r in archives.items() if r["regression"]),
                                 "summary": str(out)})
        result["hold"] = str(hold)
    atomic_write_json(Path(out), result)
    return result


def _archive_verdicts(queue: Path, rig: Path, result: dict, chosen: dict[str, str], previous: dict[str, str | None]) -> dict[str, dict]:
    """Per selected workspace: its verdict now, the one before, and whether it changed or regressed (was PASS, is not)."""
    from bridgeforge.probe.probe_record import _workspaces_by_mod_id

    owners = {mod: ws.name for mod, ws in _workspaces_by_mod_id(queue, rig / "mods").items() if ws is not None}
    now: dict[str, str] = {}
    for row in result.get("groups", []):
        members = row.get("members")
        # 106.3: a member that failed nothing did not pass in a group that stopped half-way, or whose log holds a FAIL no member owns
        # (regress._attention says the same). A FAIL of its own stands either way.
        unclear = row.get("live", {}).get("verdict") != "LIVE_DONE" or bool(row.get("unattributed"))
        if isinstance(members, dict):
            for mod, verdict in members.items():
                if mod in owners:
                    now[owners[mod]] = "UNCLEAR" if unclear and verdict == "PASS" else str(verdict)
        else:  # the group never reached a verdict: every member is NOT_RUN
            for name in members or []:
                now.setdefault(name, "NOT_RUN")
    archives = {}
    for name, why in sorted(chosen.items()):
        verdict, before = now.get(name, "NOT_RUN"), previous.get(name)
        archives[name] = {"why": why, "previous": before, "verdict": verdict, "changed": verdict != before,
                          "regression": before == "PASS" and verdict != "PASS"}
    return archives

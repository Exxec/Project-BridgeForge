"""`measured-run`: the frame times of one played run, as a file SPW judges against budgets (ROADMAP-3 110.2).

SPW's `spw budget` compares runs before and after a change (docs/USAGE_GUIDE.md there; schema `spw-measured-run-1`). It needs from each run
what was measured, and everything that could explain a difference. Both are in the rig's `logs` folder: the probe's campaign-perf lines
(one per day) or a duel's end line, and the run's manifest, which names the mods by their staged files, Java, launcher and game.

The figures are those of the whole session. With `--hull` they are also given for that hull, which means "the session it was in", not its own share.
The game holds 60 frames a second: of 14 runs of 2026-12-28 to 30, 11 have a mean of 16.75 to 16.98 ms. What fits into 16.7 ms does not show.
No line of a kind means no number, with the reason: SPW calls that NO_DATA. Only the log and the manifest are read; nothing about the mod is judged.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path
from typing import Any

from .campaign_perf import campaign_perf_summary
from .duel_run import parse_duel_log
from .file_hash import sha256_file
from .game_version import launched_build
from .manifest_echo import MATCH, MISMATCH, echo_state
from .run_manifest import ManifestError, read_manifest, run_id_of_log
from .safeio import atomic_write_json

SCHEMA = "spw-measured-run-1"
# A day's p95 cannot be merged with another day's, so the highest day stands for the run. `max` is not given: a single hitch decides it.
LIMITATION = "The game holds 60 frames a second, so work that fits into 16.7 ms does not show in a frame time."
NOT_PROVEN = "The log does not say which run it is from: it is taken for this run's because of its name."
NOT_FINISHED = "The run has no completion record of its own: it may have been cut off."
DRIFTED = "Files changed while the run was played, so the environment below may not be what it ran with:"
CAMPAIGN = {"campaign_frame_ms_mean": "mean_ms", "campaign_frame_ms_p95_worst_day": "worst_p95_ms"}
DUEL = {"duel_frame_ms_mean": "avgMs"}


class MeasuredRunError(ValueError):
    pass


def _rows(subject: dict[str, str], names: dict[str, str], values: dict[str, Any] | None, why: str) -> list[dict[str, Any]]:
    frames = (values or {}).get("frames")
    row = {"subject": subject, "unit": "ms"}
    if not values or not frames:
        return [{**row, "metric": name, "value": None, "missing": why} for name in names]
    return [{**row, "metric": name, "value": values[key], "samples": int(frames)} for name, key in names.items()]


def environment_of(manifest: dict, log: Path) -> dict[str, Any]:
    runtime = manifest["runtime"]
    return {"game_build": launched_build(log) or (manifest.get("core") or {}).get("build"), "java_version": manifest.get("java_version"),
            "launcher": runtime.get("launcher_files"), "prepatcher": runtime.get("prepatcher_agent_sha256"), "machine": platform.node() or None,
            "mods": {entry["id"]: entry["staged_sha256"] for entry in manifest["enabled"]}}


def _completion_limits(logs: Path, manifest: dict) -> list[str]:
    """What the completion record leaves open: none for this very run, or files that changed while it was played."""
    try:
        record = json.loads((logs / f"{manifest['run_id']}.completed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):  # none, or unreadable: NOT_FINISHED says so below
        record = None
    if not isinstance(record, dict) or record.get("manifest_id") != manifest["manifest_id"]:
        return [NOT_FINISHED]
    return [f"{DRIFTED} {'; '.join(map(str, record['drift'][:5]))}"] if record.get("drift") else []


def measured_run(log: Path, *, scenario: Path | None = None, hull: str | None = None) -> dict[str, Any]:
    """`scenario`: the file that describes what was played. Without it the run's own probe configuration binds it, so runs of another
    configuration are not compared."""
    log = Path(log)
    if log.parent.name != "logs" or not log.is_file():
        raise MeasuredRunError(f"{log} is not a log in a rig's logs folder")
    try:
        manifest = read_manifest(log.parent.parent, run_id_of_log(log))
    except ManifestError as error:
        raise MeasuredRunError(str(error)) from None
    text = log.read_text(encoding="utf-8", errors="replace")
    echo, problem = echo_state(text, manifest["manifest_id"])
    if echo == MISMATCH:
        raise MeasuredRunError(f"{manifest['run_id']}: {problem}")
    limitations = [LIMITATION, *([NOT_PROVEN] if echo != MATCH else []), *_completion_limits(log.parent, manifest)]
    known = {"id": scenario.stem, "sha256": sha256_file(scenario)} if scenario else {"id": manifest["scenario"], "sha256": manifest["runtime"].get("probe_config_sha256")}
    if not known["id"] or not known["sha256"]:
        raise MeasuredRunError(f"{run_id_of_log(log)} was played without a probe configuration: name what was played with --scenario FILE")
    duels = parse_duel_log(text)
    if hull and len(duels) > 1:
        raise MeasuredRunError(f"{len(duels)} duels are in this log ({', '.join(duels)}); one hull cannot stand for all of them")
    subjects = [{"kind": "scenario", "id": known["id"]}, *([{"kind": "hull", "id": hull}] if hull else [])]
    measures = [row for subject in subjects for row in _rows(subject, CAMPAIGN, campaign_perf_summary(log), "the log has no campaign frame line")]
    for label, duel in duels.items():
        for subject in ({"kind": "scenario", "id": label}, *subjects[1:]):
            measures += _rows(subject, DUEL, duel["end"], "its end line gives no frame times" if duel["end"] else "the duel did not end")
    return {"schema_version": SCHEMA, "run_id": manifest["run_id"], "scenario": known, "environment": environment_of(manifest, log), "measures": measures, "limitations": limitations}


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("measured-run", help="write one played run's frame times and environment as a file for SPW's `spw budget`; reads the rig's log and manifest only")
    command.add_argument("log", type=Path, help="<rig>/logs/<TESTID>.stdout.log")
    command.add_argument("--scenario", type=Path, metavar="FILE", help="the file that describes what was played (default: the run's probe configuration)")
    command.add_argument("--hull", help="the hull this run was about: gets the same figures under its own name")
    command.add_argument("--write", type=Path, metavar="FILE", help="write here instead of printing")


def run_cli(args: argparse.Namespace) -> int:
    try:
        run = measured_run(args.log, scenario=args.scenario, hull=args.hull)
        if args.write:
            atomic_write_json(args.write, run, indent=2)
        else:
            print(json.dumps(run, indent=2))
    except (MeasuredRunError, OSError) as error:
        print(f"measured-run: {error}", file=sys.stderr)
        return 2
    found = sum(row["value"] is not None for row in run["measures"])
    print(f"{run['run_id']}: {found} of {len(run['measures'])} figures measured", file=sys.stderr)
    return 0 if found else 1

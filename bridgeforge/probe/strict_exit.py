"""The end of a `probe-group` command: its JSON and its exit code (ROADMAP-3 128.3).

`report`, `live-queue` and `regress` end with 0 once they have an answer, also when it is FAIL: a person reads it. A queue of runs reads
only the exit code, so `--strict` makes anything but a complete pass a 1, or a 40 when the game finished and only a finding waits for
a person's answer (129.6)."""
from __future__ import annotations

import argparse
import json

NEEDS_PERSON_EXIT = 40  # no small number: Windows programs end with 3 when they abort or miss a path, and that is a failure


def add_strict(*commands: argparse.ArgumentParser) -> None:
    for command in commands:
        command.add_argument("--strict", action="store_true", help="exit 1 unless every mod passed and nothing needs a look, 40 when the run finished but a finding needs a person (for `live run-queue`)")


def rounds_missing(report: dict) -> list[int]:
    """The rounds of the probe's battle plan that never started: every member reads PASS, and nothing was fought in them (106.3). `record` refuses such a run."""
    return list((report.get("combat_rounds") or {}).get("missing") or [])


def all_passed(result: dict) -> bool:
    """A report with members that all PASS, every battle fought and nobody at the keys, or a queue with groups, none of which needs a look."""
    if rounds_missing(result) or result.get("stopped") or result.get("attention") or result.get("interruption") or result.get("fatal") or result.get("unattributed"):
        return False
    judged = result.get("members") or result.get("groups")
    if any(isinstance(row, dict) and row.get("unattributed") for row in result.get("groups") or []):
        return False  # a FAIL no mod owns leaves every member at PASS
    if isinstance(judged, dict):
        return all(verdict["verdict"] == "PASS" for verdict in judged.values())
    return bool(judged)


def only_findings(result: dict) -> bool:
    """A report of a run that ended as it should, in which a check failed. A crash is no finding, and any other verdict says the run did not show enough.
    So does a run whose campaign checks never ran, or one with a battle that never started. What no mod owns may be a crash as well as a finding, so it counts as the worse."""
    if rounds_missing(result) or result.get("stopped") or result.get("interruption") or result.get("fatal") or result.get("unattributed") or not result.get("content_ids_ran", True):
        return False
    members = result.get("members")
    return isinstance(members, dict) and bool(members) and all(verdict["verdict"] in ("PASS", "FAIL") and not verdict.get("crashes") for verdict in members.values())


def finish(args: argparse.Namespace, result: dict) -> int:
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    if getattr(args, "strict", False):
        return 0 if all_passed(result) else NEEDS_PERSON_EXIT if only_findings(result) else 1
    return 1 if args.probe_group_command == "record" and (result.get("stopped") or result.get("left_out")) else 0

"""The end of a `probe-group` command: its JSON and its exit code (ROADMAP-3 128.3).

`report`, `live-queue` and `regress` end with 0 once they have an answer, also when it is FAIL: a person reads it. A queue of runs reads
only the exit code, so `--strict` makes anything but a complete pass a 1."""
from __future__ import annotations

import argparse
import json


def add_strict(*commands: argparse.ArgumentParser) -> None:
    for command in commands:
        command.add_argument("--strict", action="store_true", help="exit 1 unless every mod passed and nothing needs a look (for `live run-queue`)")


def all_passed(result: dict) -> bool:
    """A report with members that all PASS and nobody at the keys, or a queue with groups, none of which needs a look."""
    if result.get("stopped") or result.get("attention") or result.get("interruption") or result.get("fatal") or result.get("unattributed"):
        return False
    judged = result.get("members") or result.get("groups")
    if any(isinstance(row, dict) and row.get("unattributed") for row in result.get("groups") or []):
        return False  # a FAIL no mod owns leaves every member at PASS
    if isinstance(judged, dict):
        return all(verdict["verdict"] == "PASS" for verdict in judged.values())
    return bool(judged)


def finish(args: argparse.Namespace, result: dict) -> int:
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    if getattr(args, "strict", False):
        return 0 if all_passed(result) else 1
    return 1 if args.probe_group_command == "record" and (result.get("stopped") or result.get("left_out")) else 0

"""`bridgeforge check-impact`: what a scanner change does to one finding across the queue (ROADMAP P15 31.10).

After each false-positive fix on 2026-09-28 (hullmod-instance-state, runtime placeholders, sounds.json) the effect
was measured with a hand-written loop. This rescans the workspaces whose escalation packets hold the finding
(`reports/escalations/<id>--*.json`, the "before") and reports which are now cleared, reduced or unchanged; with
`all_workspaces` it also scans the rest for mods newly flagged. Read-only apart from its result and checkpoint.

The packets hold what `revive` left open, so each workspace is scanned as revive scans it: with the compile check, the libraries its
packets name and the mod's accepted findings taken out. A plain scan called an unfixed compile error CLEARED (106.3). What a scan
without the core, or without the compile check, does not find is NOT_CHECKED.
"""
from __future__ import annotations

import json
from pathlib import Path

from .file_hash import tree_state
from .parallel import side_by_side
from .progress import Checkpoint, report
from .recipe_trial import COMPILE_NOT_RUN

SCHEMA_VERSION = 1


NOT_READ, NOT_CHECKED = "NOT_READ", "NOT_CHECKED"
COMPILE_FINDINGS = "loose-script-"


def _packets(workspace: Path, finding_id: str) -> list[dict]:
    """The packets that hold the finding: one with several findings of a file is named after the first of them (`revive._merge_same_file`)."""
    packets = []
    for path in sorted((workspace / "reports" / "escalations").glob("*--*.json")):
        try:
            packet = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(packet, dict) and _count(packet, finding_id):
            packets.append(packet)
    return packets


def _count(packet: dict, finding_id: str) -> int:
    return sum(finding.get("id") == finding_id for finding in packet.get("findings") or [])


def _before(workspace: Path, finding_id: str) -> int:
    return sum(_count(packet, finding_id) for packet in _packets(workspace, finding_id))


def _state(workspace: Path) -> str:
    """What a row was made from: a checkpoint's row for files that have changed since is not taken over."""
    return tree_state(workspace / "working", workspace / "reports" / "escalations")


def _open_ids(workspace: Path, finding_id: str, vanilla_core: Path | None) -> list[str]:
    """The ids revive would write packets for today, and any that says the compile check did not run."""
    from bridgeforge.game_version import core_game_version
    from bridgeforge.revive import _scan, packet_provider_roots
    from bridgeforge.finding_asks import asks
    from bridgeforge.source_coverage import drop_covered_jar_findings

    roots = next((found for packet in _packets(workspace, finding_id) if (found := packet_provider_roots(packet))), None)
    target = core_game_version(vanilla_core) if vanilla_core else None
    opened = _scan(workspace / "working", vanilla_core, target, provider_roots=roots, record_settings=False)
    return [finding["id"] for finding in drop_covered_jar_findings(opened) if asks(finding) or finding["id"] in COMPILE_NOT_RUN]


def _verdict(before: int, now: int) -> str:
    if not before:
        return "NEW" if now else "NONE"
    return "CLEARED" if not now else "REDUCED" if now < before else "INCREASED" if now > before else "UNCHANGED"


def _not_checked(finding_id: str, ids: list[str], vanilla_core: Path | None) -> str | None:
    """Why fewer findings than before prove nothing, or None."""
    if vanilla_core is None:
        return "scanned without --vanilla-core, so the checks that need it did not run"
    if finding_id.startswith(COMPILE_FINDINGS) and finding_id not in COMPILE_NOT_RUN and any(one in ids for one in COMPILE_NOT_RUN):
        return "the compile check could not run"
    return None


def _check_one(workspace: Path, finding_id: str, vanilla_core: Path | None, scan=None) -> dict:
    before, state = _before(workspace, finding_id), _state(workspace)
    return {**_checked(workspace, finding_id, vanilla_core, scan, before), "state": state}


def _checked(workspace: Path, finding_id: str, vanilla_core: Path | None, scan, before: int) -> dict:
    try:
        ids = [finding.id for finding in scan(workspace / "working")] if scan else _open_ids(workspace, finding_id, vanilla_core)
    except OSError as exc:  # a folder Windows has locked: it ended the whole run (2026-12-30)
        return {"workspace": workspace.name, "before": before, "now": None, "verdict": NOT_READ, "why": str(exc)}
    now = ids.count(finding_id)
    why = None if scan or now >= max(before, 1) else _not_checked(finding_id, ids, vanilla_core)
    if why:
        return {"workspace": workspace.name, "before": before, "now": now, "verdict": NOT_CHECKED, "why": why}
    return {"workspace": workspace.name, "before": before, "now": now, "verdict": _verdict(before, now)}


def check_impact(queue: Path, finding_id: str, *, vanilla_core: Path | None = None, all_workspaces: bool = False,
                 quiet: bool = False, scan=None, jobs: int = 1) -> dict:
    """`scan` replaces the scanner, in this process only."""
    from bridgeforge.scan.scan_registry import scanner_identity
    from bridgeforge.targets import core_identity

    queue = Path(queue).expanduser().resolve()
    candidates = sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file())
    if not all_workspaces:
        candidates = [w for w in candidates if _before(w, finding_id)]
    header = {"schema_version": SCHEMA_VERSION, "queue": str(queue), "finding": finding_id, "all": all_workspaces,
              "workspaces": [w.name for w in candidates], "scanner": scanner_identity(), "core": core_identity(vanilla_core)}
    result_path = queue / f"CHECK_IMPACT_{finding_id}.json"
    by_name: dict[str, dict] = {}

    def finished(row: dict, seconds: float | None) -> None:
        by_name[row["workspace"]] = row
        if not quiet:
            report(len(by_name), len(candidates), row["workspace"], f"{row['verdict']} ({row['before']} -> {row['now']})", seconds)

    with Checkpoint(queue / f"CHECK_IMPACT_{finding_id}.partial.jsonl", header) as checkpoint:
        for workspace in candidates:
            cached = checkpoint.get(workspace.name)
            if cached is not None and cached["verdict"] not in (NOT_READ, NOT_CHECKED) and cached.get("state") == _state(workspace):
                finished(cached, None)
        pending = [(w.name, (w, finding_id, vanilla_core, scan)) for w in candidates if w.name not in by_name]
        for name, row, seconds in side_by_side(_check_one, pending, 1 if scan else jobs):
            checkpoint.add(name, row)
            finished(row, seconds)
        rows = [{key: value for key, value in by_name[w.name].items() if key != "state"} for w in candidates]
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        result = {"schema_version": SCHEMA_VERSION, "mode": "CHECK_IMPACT", "finding": finding_id, "counts": counts,
                  "mods": rows, "result_path": str(result_path)}
        result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        checkpoint.finish()
    return result

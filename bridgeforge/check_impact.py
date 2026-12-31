"""`bridgeforge check-impact`: what a scanner change does to one finding across the queue (ROADMAP P15 31.10).

After each false-positive fix on 2026-09-28 (hullmod-instance-state, runtime placeholders, sounds.json) the effect
was measured with a hand-written loop. This rescans the workspaces whose escalation packets hold the finding
(`reports/escalations/<id>--*.json`, the "before") and reports which are now cleared, reduced or unchanged; with
`all_workspaces` it also scans the rest for mods newly flagged. Read-only apart from its result and checkpoint.
"""
from __future__ import annotations

import json
from pathlib import Path

from .parallel import side_by_side
from .progress import Checkpoint, report

SCHEMA_VERSION = 1


NOT_READ = "NOT_READ"


def _before(workspace: Path, finding_id: str) -> int:
    count = 0
    for path in sorted((workspace / "reports" / "escalations").glob(f"{finding_id}--*.json")):
        try:
            count += len(json.loads(path.read_text(encoding="utf-8")).get("findings") or [])
        except (OSError, ValueError):
            continue
    return count


def _check_one(workspace: Path, finding_id: str, vanilla_core: Path | None, scan=None) -> dict:
    from bridgeforge.scan.scanner import scan_mod

    before = _before(workspace, finding_id)
    try:
        findings = scan(workspace / "working") if scan else scan_mod(workspace / "working", vanilla_core=vanilla_core).findings
    except OSError as exc:  # a folder Windows has locked: it ended the whole run (2026-12-30)
        return {"workspace": workspace.name, "before": before, "now": None, "verdict": NOT_READ, "why": str(exc)}
    now = sum(1 for f in findings if f.id == finding_id)
    verdict = ("CLEARED" if now == 0 else "REDUCED" if now < before else "UNCHANGED") if before else ("NEW" if now else "NONE")
    return {"workspace": workspace.name, "before": before, "now": now, "verdict": verdict}


def check_impact(queue: Path, finding_id: str, *, vanilla_core: Path | None = None, all_workspaces: bool = False,
                 quiet: bool = False, scan=None, jobs: int = 1) -> dict:
    """`scan` replaces the scanner, in this process only."""
    queue = Path(queue).expanduser().resolve()
    candidates = sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file())
    if not all_workspaces:
        candidates = [w for w in candidates if _before(w, finding_id)]
    header = {"schema_version": SCHEMA_VERSION, "queue": str(queue), "finding": finding_id, "all": all_workspaces,
              "workspaces": [w.name for w in candidates]}
    result_path = queue / f"CHECK_IMPACT_{finding_id}.json"
    by_name: dict[str, dict] = {}

    def finished(row: dict, seconds: float | None) -> None:
        by_name[row["workspace"]] = row
        if not quiet:
            report(len(by_name), len(candidates), row["workspace"], f"{row['verdict']} ({row['before']} -> {row['now']})", seconds)

    with Checkpoint(queue / f"CHECK_IMPACT_{finding_id}.partial.jsonl", header) as checkpoint:
        for workspace in candidates:
            cached = checkpoint.get(workspace.name)
            if cached is not None and cached["verdict"] != NOT_READ:
                finished(cached, None)
        pending = [(w.name, (w, finding_id, vanilla_core, scan)) for w in candidates if w.name not in by_name]
        for name, row, seconds in side_by_side(_check_one, pending, 1 if scan else jobs):
            checkpoint.add(name, row)
            finished(row, seconds)
        rows = [by_name[w.name] for w in candidates]
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        result = {"schema_version": SCHEMA_VERSION, "mode": "CHECK_IMPACT", "finding": finding_id, "counts": counts,
                  "mods": rows, "result_path": str(result_path)}
        result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        checkpoint.finish()
    return result

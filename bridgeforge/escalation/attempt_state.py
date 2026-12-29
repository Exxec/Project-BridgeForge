"""What is known of an agent attempt: its start, its outcome, and which ledger entry speaks for it (ROADMAP-3 106.3).

`escalation run` numbers attempts from 1 again on every run, so a folder `attempt-1` and an older ledger line "attempt 1 VERIFIED" may
speak of different work. An attempt's folder therefore holds, beside the copy the agent worked in:

- `START_TREE.json`: the hashes of the files it started from (ROADMAP P15 31.8);
- `START_FINDINGS.json`: the scan of those files, before the agent touched them, which says what an attempt made worse (C3);
- `SETTINGS_BASELINE.json`: the workspace's own, which the scan reads beside `working/` (C9). An attempt's scans never add to it;
- `OUTCOME.json`: how it ended, written when it ended. An attempt with a start and no outcome never finished.

Attempts from before 2026-12-28 have no START_FINDINGS.json and no OUTCOME.json: for them the ledger is all there is.
"""
from __future__ import annotations

import json
from pathlib import Path

from bridgeforge.escalation.new_damage import trimmed
from bridgeforge.file_hash import sha256_file, sha256_file_or_none
from bridgeforge.jsonl_log import read_records
from bridgeforge.safeio import atomic_write_bytes, atomic_write_json
from bridgeforge.scan.scan_common import SETTINGS_BASELINE_FILE

START_TREE_FILE = "START_TREE.json"
START_FINDINGS_FILE = "START_FINDINGS.json"
OUTCOME_FILE = "OUTCOME.json"
STOPPED = "STOPPED"  # the agent's usage limit ended the run: says nothing about the packet


def tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file() and ".pre-bf-" not in p.name}


def changed_since(start: dict[str, str], now: dict[str, str]) -> list[str]:
    return sorted(name for name in set(start) | set(now) if start.get(name) != now.get(name))


def moved_on(start: dict[str, str], working: Path, names: list[str]) -> list[str]:
    """Those of `names` that are not in `working` as the attempt found them: somebody edited them meanwhile."""
    return [name for name in names if sha256_file_or_none(working / name) != start.get(name)]


def read_json(path: Path) -> object | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _workspace_of(attempt_dir: Path) -> Path | None:
    """The workspace of `<ws>/scratch/escalations/<packet>/attempt-N`; None for any other folder."""
    parents = attempt_dir.parents
    if attempt_dir.name.startswith("attempt-") and len(parents) > 3 and parents[1].name == "escalations" and parents[2].name == "scratch":
        return parents[3]
    return None


def _take_settings_baseline(workspace: Path, attempt_dir: Path) -> None:
    """The workspace's settings baseline beside the attempt's copy, as it is beside `working/`. With none there, only the one recorded
    from the attempt's own start counts: a file left by a scan of an agent's result (before 2026-12-28) would accept what the agent added."""
    source, target = workspace / SETTINGS_BASELINE_FILE, attempt_dir / SETTINGS_BASELINE_FILE
    if source.is_file():
        atomic_write_bytes(target, source.read_bytes())
    elif not (attempt_dir / START_FINDINGS_FILE).is_file():
        target.unlink(missing_ok=True)


def scan_packet_tree(packet: dict, working: Path) -> list[dict]:
    """`revive._scan` of a packet's mod copy, for the version and with the libraries revive scanned with, and beside an attempt's copy the
    workspace's settings baseline: another way of scanning reads as other findings."""
    from bridgeforge.revive import _scan, packet_provider_roots

    working = Path(working)
    vanilla = Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None
    workspace = _workspace_of(working.parent)
    if workspace is None:
        return _scan(working, vanilla, packet.get("target"), provider_roots=packet_provider_roots(packet))
    _take_settings_baseline(workspace, working.parent)
    return _scan(working, vanilla, packet.get("target"), provider_roots=packet_provider_roots(packet), record_settings=False)


def record_start(packet: dict, attempt_dir: Path, earlier: tuple[dict, list[dict]] | None = None) -> tuple[dict[str, str], list[dict]]:
    """Store the state `attempt_dir/working` starts from: (its file hashes, its findings). `earlier` is the last attempt's pair, whose scan
    is used again when nothing changed since."""
    from bridgeforge.revive import _record_settings_baseline

    sandbox = attempt_dir / "working"
    start = tree(sandbox)
    if earlier is not None and earlier[0] == start:
        findings = earlier[1]
        workspace = _workspace_of(attempt_dir)
        if workspace is not None:
            _take_settings_baseline(workspace, attempt_dir)
    else:
        findings = trimmed(scan_packet_tree(packet, sandbox))
    _record_settings_baseline(sandbox, findings)
    atomic_write_json(attempt_dir / START_TREE_FILE, start)
    atomic_write_json(attempt_dir / START_FINDINGS_FILE, findings)
    return start, findings


def start_findings(sandbox: Path) -> list[dict] | None:
    """The findings the attempt around `sandbox` started from; None for `<ws>/working` and for an attempt from before they were kept."""
    found = read_json(Path(sandbox).parent / START_FINDINGS_FILE)
    return found if isinstance(found, list) else None


def record_outcome(attempt_dir: Path, outcome: str, reasons: list[str]) -> None:
    atomic_write_json(attempt_dir / OUTCOME_FILE, {"schema_version": 1, "outcome": outcome, "reasons": reasons})


def folder_outcome(attempt_dir: Path) -> dict | None:
    """How the attempt in this folder ended: {"outcome", "reasons"}, outcome None when it never finished. None for an older folder, which
    does not say."""
    found = read_json(attempt_dir / OUTCOME_FILE)
    if isinstance(found, dict):
        return found
    return {"outcome": None, "reasons": ["it never finished"]} if (attempt_dir / START_FINDINGS_FILE).is_file() else None


def ledger_attempts(workspace: Path, *, judged: bool = False) -> tuple[dict[tuple[str, int], dict], int]:
    """({(packet, attempt): its newest agent entry}, oldest first; lines that could not be read). `judged` leaves out the lines that only say
    a verified attempt was applied later, so the entry is the verdict on the agent's work."""
    records, unreadable = read_records(Path(workspace) / "reports" / "escalations" / "ledger.jsonl")
    entries: dict[tuple[str, int], dict] = {}
    for entry in records:
        attempt = entry.get("attempt")
        if not entry.get("packet") or not isinstance(attempt, int) or entry.get("runner") not in (None, "agent"):
            continue
        if judged and (entry.get("applied_without_rerun") or entry.get("auto_accepted")):
            continue
        entries.pop((entry["packet"], attempt), None)  # newest last
        entries[(entry["packet"], attempt)] = entry
    return entries, unreadable


def why_not_applicable(entry: dict, attempt_dir: Path) -> str | None:
    """Why the attempt of this (newest) ledger entry may not be copied into working/, or None. An entry from before 2026-12-28 could be
    VERIFIED although its agent was killed or failed (C2)."""
    if entry.get("outcome") != "VERIFIED":
        return f"its newest ledger entry is {entry.get('outcome')}" + "".join(f": {r}" for r in (entry.get("reasons") or [])[:1])
    if "agent_exit" in entry and entry["agent_exit"] != 0:
        return "its agent " + ("was stopped at the timeout" if entry["agent_exit"] is None else f"ended with exit code {entry['agent_exit']}")
    ended = folder_outcome(attempt_dir)
    if ended is not None and ended.get("outcome") not in ("VERIFIED", "APPLIED"):
        return f"the ledger's VERIFIED is an earlier run's, and the attempt now in the folder ended {ended.get('outcome') or 'UNFINISHED'}"
    return None

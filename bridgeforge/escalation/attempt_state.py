"""What is known of an agent attempt: its start, its outcome, and which ledger entry speaks for it (ROADMAP-3 106.3).

`escalation run` numbers attempts from 1 again (after a verified attempt that still waits to be applied, from the number after it), so a
folder `attempt-1` and an older ledger line "attempt 1 VERIFIED" may speak of different work. An attempt's folder therefore holds, beside the copy the agent worked in:

- `START_TREE.json`: the hashes of the files it started from (ROADMAP P15 31.8);
- `START_FINDINGS.json`: the scan of those files, before the agent touched them, which says what an attempt made worse (C3). It holds
  the accepted findings too: accepting one does not accept what an agent adds to it;
- `SETTINGS_BASELINE.json`: the workspace's own, which the scan reads beside `working/` (C9). An attempt's scans never add to it;
- `OUTCOME.json`: how it ended, written when it ended. An attempt with a start and no outcome never finished.

Attempts from before 2026-12-28 have no START_FINDINGS.json and no OUTCOME.json: for them the ledger is all there is.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from bridgeforge.escalation.new_damage import trimmed
from bridgeforge.file_hash import sha256_file, sha256_file_or_none
from bridgeforge.jsonl_log import read_records
from bridgeforge.safeio import atomic_write_bytes, atomic_write_json
from bridgeforge.scan.scan_common import SETTINGS_BASELINE_FILE
from bridgeforge.standing_acceptance import blocks_when_new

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


MOD_FOLDER = "<mod folder>"


def without_root(findings: list[dict], root: Path) -> list[dict]:
    """The findings with the scanned folder's own path taken out of their evidence, in any spelling: Janino names a script by its full path,
    and the copies of two attempts lie in different folders."""
    pattern = re.compile("|".join(sorted({r"[\\/]+".join(re.escape(part) for part in re.split(r"[\\/]+", str(path).rstrip("\\/")))
                                          for path in (root, root.absolute(), root.resolve())}, key=len, reverse=True)).join(("(?:", r")(?!\w)")),
                         re.IGNORECASE if os.name == "nt" else 0)
    return [{**f, "evidence": [pattern.sub(MOD_FOLDER, str(item)) for item in f["evidence"]]} if f.get("evidence") else f for f in findings]


def comparable(findings: list[dict], root: Path) -> list[dict]:
    """What a packet keeps of the scan of `root` it was made from, for `escalation verify`."""
    return trimmed(without_root([f for f in findings if blocks_when_new(f["id"])], root))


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
    """Every finding of a packet's mod copy, the accepted ones marked `accepted`: `revive._scan` for the version and with the libraries revive scanned with, and beside an attempt's copy the
    workspace's settings baseline: another way of scanning reads as other findings."""
    from bridgeforge.revive import _scan, packet_provider_roots

    working = Path(working)
    vanilla = Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None
    workspace = _workspace_of(working.parent)
    if workspace is None:
        found = _scan(working, vanilla, packet.get("target"), provider_roots=packet_provider_roots(packet), keep_accepted=True)
        return without_root(found, working)
    _take_settings_baseline(workspace, working.parent)
    found = _scan(working, vanilla, packet.get("target"), provider_roots=packet_provider_roots(packet), record_settings=False, keep_accepted=True)
    return without_root(found, working)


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


def waiting_attempt(workspace: Path, packet_id: str) -> int | None:
    """The packet's attempt that is VERIFIED and not applied yet: the one `escalation apply` takes. A later attempt that FAILED or was
    stopped does not replace it; one that was VERIFIED or APPLIED does."""
    entries, _unreadable = ledger_attempts(workspace)
    root = Path(workspace) / "scratch" / "escalations" / packet_id
    for (packet, number), entry in reversed(entries.items()):
        folder = root / f"attempt-{number}"
        if packet != packet_id or entry.get("outcome") not in ("VERIFIED", "APPLIED"):
            continue
        if entry["outcome"] == "APPLIED":
            return None
        if (folder / "working").is_dir() and why_not_applicable(entry, folder) is None:
            return number
    return None

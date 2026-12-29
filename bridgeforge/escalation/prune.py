"""Prune finished escalation sandboxes (ROADMAP-3 item 92.36, 2026-11-16).

Every agent attempt keeps a full copy of the mod in `scratch/escalations/<packet>/attempt-N/working`: Bultach Coalition's
workspace was 2.1 GB, 1.7 GB of it 33 such copies. Once the ledger records an attempt's outcome, the copy has served its
purpose. Pruning keeps the prompt, note, agent output and START_TREE.json, saves each file the attempt changed (the
ledger's `changed` list, checked against START_TREE.json) under `attempt-N/changed/`, then deletes only `working/`.

Kept whole: an attempt without a finished outcome, the packet's newest VERIFIED one while it is not applied (`escalation apply` needs its copy), and
everything while an escalation run holds the workspace's RUN.lock: attempts are numbered from 1 again on every run, so an old ledger line may
name the folder an agent is working in (ROADMAP-3 106.3 C11).
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from bridgeforge.escalation import attempt_state
from bridgeforge.safeio import atomic_write_json, safe_rmtree

TERMINAL = {"APPLIED", "FAILED", "REJECTED", "VERIFIED", "REFUSED", "ACCEPTED"}


def _size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def _changed(attempt: Path, entry: dict) -> list[str]:
    """Files the attempt changed: the ledger's list, plus anything whose hash differs from START_TREE.json."""
    working = attempt / "working"
    names = {c for c in entry.get("changed") or [] if isinstance(c, str)}
    try:
        start = json.loads((attempt / "START_TREE.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        start = None
    if isinstance(start, dict):
        for path in sorted(working.rglob("*")):
            if path.is_file() and ".pre-bf-" not in path.name:
                rel = path.relative_to(working).as_posix()
                if start.get(rel) != hashlib.sha256(path.read_bytes()).hexdigest():
                    names.add(rel)
    return sorted(n for n in names if (working / n).is_file())


def _kept_because(attempt: Path, entry: dict | None, waiting: bool) -> str | None:
    """Why this attempt's copy must stay, or None when it has served its purpose."""
    ended = attempt_state.folder_outcome(attempt)
    if entry is None or str(entry.get("outcome")) not in TERMINAL or (ended is not None and ended.get("outcome") is None):
        return "no finished outcome in the ledger"
    if waiting:
        return "verified and not applied yet: `bridgeforge escalation apply` needs this copy"
    if ended is not None and entry["outcome"] not in ("VERIFIED", "APPLIED") and ended.get("outcome") == "VERIFIED":
        return "verified, but the ledger does not say so yet"  # a --jobs run stopped before its ledger line
    return None


def _prune_one(attempt: Path, entry: dict, scratch: Path, apply: bool) -> dict:
    working = attempt / "working"
    size, changed = _size(working), _changed(attempt, entry)
    ended = (attempt_state.folder_outcome(attempt) or entry)["outcome"]
    if apply:
        for rel in changed:
            target = attempt / "changed" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(working / rel, target)
        atomic_write_json(attempt / "PRUNED.json", {"schema_version": 1, "outcome": ended, "bytes_freed": size, "changed_kept": changed})
        safe_rmtree(working, [scratch])
    return {"outcome": ended, "bytes": size, "changed_kept": changed, "state": "PRUNED" if apply else "WOULD_PRUNE"}


def _attempts(root: Path) -> list[tuple[Path, int]]:
    found = [(working.parent, working.parent.name.removeprefix("attempt-")) for working in sorted(root.glob("*/attempt-*/working"))]
    return [(attempt, int(number)) for attempt, number in found if number.isdecimal()]


def prune_sandboxes(workspace: Path, *, apply: bool = False) -> dict:
    from bridgeforge.escalation.escalation import EscalationError, run_lock

    workspace = Path(workspace).expanduser().resolve()
    scratch = workspace / "scratch"
    root = scratch / "escalations"
    rows: list[dict] = []
    if root.is_dir():
        try:
            with run_lock(workspace):
                ledger, _unreadable = attempt_state.ledger_attempts(workspace)
                for attempt, number in _attempts(root):
                    entry = ledger.get((attempt.parent.name, number))
                    why = _kept_because(attempt, entry, attempt_state.waiting_attempt(workspace, attempt.parent.name) == number)
                    rows.append({"packet": attempt.parent.name, "attempt": number,
                                 **({"state": "KEPT", "reason": why} if why or entry is None else _prune_one(attempt, entry, scratch, apply))})
        except EscalationError as exc:  # a run in progress
            rows = [{"packet": attempt.parent.name, "attempt": number, "state": "KEPT", "reason": str(exc)} for attempt, number in _attempts(root)]
    freed = sum(row.get("bytes", 0) for row in rows)
    return {"schema_version": 1, "workspace": str(workspace), "apply": apply, "bytes_freed": freed, "attempts": rows}

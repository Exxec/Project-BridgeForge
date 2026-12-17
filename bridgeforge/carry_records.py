"""Carry a workspace's records to a newer workspace of the same mod (`bridgeforge carry-records`, ROADMAP-3 item 98.23 d).

A re-intaked upstream version lost its probe acceptances and accepted-finding baseline, and `restore-from-done --for-retarget`
built the new workspace from the archive's shipped copy and left the old one's records in `_stale-<date>/`: the standing
`working/reports/probe_accepted.json`, and everything the shipped-copy audit reads (fixer `.pre-bf-*` backups, `scratch/`
jar-patch and work-file records, the escalation ledger, REVIVE.json, SHIPPED_CHANGES.json). So every retargeted archive came back
unexplained; on 2026-11-27 they were carried by a one-off script, each from the stale record and only for byte-identical files
(99.2). This module is that script, built in.

The rule: a record is carried only when every file it speaks about has the same SHA-256 in both working copies (absent from both
counts as the same). A record about a file that changed is left behind, listed with the changed files. A record that names no
file (a probe acceptance without `"files"`, a baseline key without a file, the SHIPPED_CHANGES `live`/`baseline` waivers) speaks
about the whole shipped copy (copy_drift's set). Nothing is ever deleted and the old workspace is only read. Carried entries keep
their text and gain a dated `carried_from` note.

Where each record goes:
- probe acceptances -> the new `working/reports/probe_accepted.json`; SHIPPED_CHANGES entries -> the new
  `reports/SHIPPED_CHANGES.json` (both are standing lists their readers already read);
- baseline keys -> the new baseline, with their reasons. The stamp is copied, never renewed: a baseline expires on a version
  change (ROADMAP 70), so keys carried across one stay STALE_VERSION until `baseline-accept` gives a reason. Keys are never
  merged into a baseline the new workspace already keeps at another version (they would count as accepted without a ruling);
- backups, `scratch/jar-patch-*/` folders and `scratch/work-files/` files -> copied to the same paths;
- REVIVE.json `applied` entries and APPLIED ledger lines -> `reports/CARRIED_RECORDS.json`, which the audit reads. Not into
  REVIVE.json (revive rewrites it every run, and its presence means "revive ran here" to several readers) nor into the ledger
  (its readers count attempts and refusals).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import date
from pathlib import Path

from .baseline import mod_baseline_path
from .baseline_audit import mod_version
from .file_hash import sha256_file
from .safeio import atomic_write_bytes, atomic_write_json, atomic_write_text

CARRIED_RECORDS = "CARRIED_RECORDS.json"
PROBE_ACCEPTED = Path("working") / "reports" / "probe_accepted.json"
SHIPPED_CHANGES = Path("reports") / "SHIPPED_CHANGES.json"
WHY = "every file it names is byte-identical (sha256) in both working copies"
WHOLE = "the whole shipped copy"
SHOWN_CHANGED = 5  # changed files named per left-behind record


class _Files:
    """Compares a working-relative path between the old and the new workspace (cached)."""

    def __init__(self, old: Path, new: Path) -> None:
        self.old, self.new = old, new
        self._whole: list[str] | None = None

    @staticmethod
    def _state(ws: Path, name: str) -> str | None:
        path = Path(os.path.normpath(ws / "working" / name))
        if os.path.commonpath([str(path), str(ws)]) != str(ws):
            raise ValueError(name)
        if path.is_file():
            return sha256_file(path)
        return "folder" if path.exists() else None

    def changed(self, names: list[str] | None) -> list[str]:
        if names is None:
            return self.whole()
        out = []
        for name in names:
            try:
                same = self._state(self.old, name) == self._state(self.new, name)
            except ValueError:
                out.append(f"{name} (outside the workspace)")
                continue
            if not same:
                out.append(name)
        return out

    def whole(self) -> list[str]:
        if self._whole is None:
            from .live.live_trust import shipped_files

            a, b = shipped_files(self.old / "working"), shipped_files(self.new / "working")
            self._whole = sorted(r for r in set(a) | set(b) if r not in a or r not in b or sha256_file(a[r]) != sha256_file(b[r]))
        return self._whole


def _row(kind: str, subject: str, names: list[str] | None, files: _Files, payload: object = None, *,
         present: bool = False, blocked: str | None = None) -> dict:
    row = {"kind": kind, "subject": subject, "files": WHOLE if names is None else names, "state": "CARRY", "reason": None,
           "payload": payload}
    if present:
        row["state"], row["reason"] = "PRESENT", "already in the new workspace"
        return row
    changed = [] if blocked else files.changed(names)
    if blocked or changed:
        shown = ", ".join(changed[:SHOWN_CHANGED]) + (f" and {len(changed) - SHOWN_CHANGED} more" if len(changed) > SHOWN_CHANGED else "")
        row["state"], row["reason"] = "LEAVE", blocked or f"changed: {shown}"
    return row


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _strip_note(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k != "carried_from"}


def _names(value: object) -> list[str] | None:
    names = [n for n in value if isinstance(n, str) and n] if isinstance(value, list) else []
    return names or None


def _plan_probe(old: Path, new: Path, files: _Files) -> list[dict]:
    have = {(e.get("check"), e.get("subject")) for e in _read_json(new / PROBE_ACCEPTED).get("accepted") or [] if isinstance(e, dict)}
    rows = []
    for entry in _read_json(old / PROBE_ACCEPTED).get("accepted") or []:
        if isinstance(entry, dict) and entry.get("check") and entry.get("subject"):
            rows.append(_row("probe-acceptance", f"{entry['check']}|{entry['subject']}", _names(entry.get("files")), files, entry,
                             present=(entry["check"], entry["subject"]) in have))
    return rows


def _plan_baseline(old: Path, new: Path, files: _Files) -> list[dict]:
    old_path = mod_baseline_path(old / "working")
    if old_path is None:
        return []
    keys = [k for k in _read_json(old_path).get("findings") or [] if isinstance(k, str)]
    new_path = mod_baseline_path(new / "working")
    have = set(_read_json(new_path).get("findings") or []) if new_path else set()
    old_v, new_v = mod_version(old / "working"), mod_version(new / "working")
    blocked = None
    if new_path is not None and old_v != new_v:
        blocked = (f"the mod's version changed ({old_v} -> {new_v}) and the new workspace keeps its own baseline: a key accepted at "
                   f"{old_v} would count as accepted at {new_v} without a ruling (ROADMAP 70)")
    rows = []
    for key in keys:
        parts = key.split("|", 2)
        names = [parts[1]] if len(parts) > 1 and parts[1] else None
        rows.append(_row("baseline-key", key, names, files, key, present=key in have, blocked=blocked))
    return rows


def _plan_copies(old: Path, new: Path, files: _Files) -> list[dict]:
    """Fixer backups, jar-patch folders and moved work files: copied to the same path when the file they speak about is the same."""
    rows = []
    working = old / "working"
    for backup in sorted(p for p in working.rglob("*.pre-bf-*") if p.is_file()):
        relative = backup.relative_to(working).as_posix()
        target = relative.partition(".pre-bf-")[0]
        rows.append(_copy_row("backup", relative, [target], f"working/{relative}", old, new, files))
    for folder in sorted(p for p in (old / "scratch").glob("jar-patch-*") if p.is_dir()):
        jars = [str(_read_json(r).get("jar") or "").replace("\\", "/") for r in sorted(folder.glob("PATCH-*.json"))]
        relative = f"scratch/{folder.name}"
        if not all(jars) or not jars:
            rows.append(_row("jar-patch", relative, [], files, blocked="no PATCH-*.json in it names a jar"))
            continue
        rows.append(_row("jar-patch", relative, jars, files, relative, present=(new / relative).exists()))
    kept = old / "scratch" / "work-files"
    for item in sorted(p for p in kept.rglob("*") if p.is_file()) if kept.is_dir() else []:
        relative = item.relative_to(kept).as_posix()
        rows.append(_copy_row("work-file", relative, [relative], f"scratch/work-files/{relative}", old, new, files))
    return rows


def _copy_row(kind: str, subject: str, names: list[str], relative: str, old: Path, new: Path, files: _Files) -> dict:
    there = new / relative
    if there.exists():
        if there.is_file() and sha256_file(there) == sha256_file(old / relative):
            return _row(kind, subject, names, files, relative, present=True)
        return _row(kind, subject, names, files, blocked=f"the new workspace has another file at {relative}")
    return _row(kind, subject, names, files, relative)


def _plan_history(old: Path, new: Path, files: _Files) -> list[dict]:
    """REVIVE.json `applied` entries and APPLIED ledger lines, for reports/CARRIED_RECORDS.json."""
    carried = _read_json(new / "reports" / CARRIED_RECORDS)
    have = {(section, json.dumps(_strip_note(e), sort_keys=True)) for section in ("revive_applied", "ledger_applied")
            for e in carried.get(section) or [] if isinstance(e, dict)}
    rows = []
    for entry in _read_json(old / "reports" / "revive" / "REVIVE.json").get("applied") or []:
        names = _names([str(n).replace(" (removed)", "") for n in entry.get("files") or []]) if isinstance(entry, dict) else None
        if names:
            rows.append(_row("revive-applied", str(entry.get("finding")), names, files, ("revive_applied", entry),
                             present=("revive_applied", json.dumps(entry, sort_keys=True)) in have))
    ledger = old / "reports" / "escalations" / "ledger.jsonl"
    for line in ledger.read_text(encoding="utf-8").splitlines() if ledger.is_file() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("outcome") != "APPLIED":
            continue
        names = _names(([entry["file"]] if entry.get("file") else []) + list(entry.get("files") or []))
        if names:
            subject = str(entry.get("packet") or entry.get("finding"))
            rows.append(_row("ledger", subject, [n.split("!", 1)[0] for n in names], files, ("ledger_applied", entry),
                             present=("ledger_applied", json.dumps(entry, sort_keys=True)) in have))
    return rows


def _plan_shipped(old: Path, new: Path, files: _Files) -> list[dict]:
    data, have = _read_json(old / SHIPPED_CHANGES), _read_json(new / SHIPPED_CHANGES)
    rows = []
    for relative, entry in (data.get("files") or {}).items():
        if isinstance(entry, dict):
            rows.append(_row("shipped-change", relative, [relative], files, ("files", relative, entry),
                             present=relative in (have.get("files") or {})))
    for waiver in ("live", "baseline"):
        if isinstance(data.get(waiver), dict):
            rows.append(_row("shipped-change", waiver, None, files, (waiver, None, data[waiver]), present=waiver in have))
    return rows


def _copy_file(src: Path, dst: Path) -> None:
    atomic_write_bytes(dst, src.read_bytes())
    shutil.copystat(src, dst)  # review_applied orders backups by time


def _apply(rows: list[dict], old: Path, new: Path, note: dict) -> None:
    by_kind: dict[str, list] = {}
    for row in rows:
        by_kind.setdefault(row["kind"], []).append(row["payload"])
    if by_kind.get("probe-acceptance"):
        data = _read_json(new / PROBE_ACCEPTED) or {"accepted": []}
        data.setdefault("accepted", []).extend({**e, "carried_from": note} for e in by_kind["probe-acceptance"])
        atomic_write_json(new / PROBE_ACCEPTED, data)
    if by_kind.get("baseline-key"):
        _apply_baseline(by_kind["baseline-key"], old, new, note)
    for relative in by_kind.get("backup", []) + by_kind.get("work-file", []):  # paths from the workspace root
        _copy_file(old / relative, new / relative)
    for relative in by_kind.get("jar-patch", []):
        for item in sorted(p for p in (old / relative).rglob("*") if p.is_file()):
            _copy_file(item, new / relative / item.relative_to(old / relative))
    if by_kind.get("revive-applied") or by_kind.get("ledger"):
        carried = _read_json(new / "reports" / CARRIED_RECORDS) or {"schema_version": 1}
        for section, entry in by_kind.get("revive-applied", []) + by_kind.get("ledger", []):
            carried.setdefault(section, []).append({**entry, "carried_from": note})
        atomic_write_json(new / "reports" / CARRIED_RECORDS, carried)
    if by_kind.get("shipped-change"):
        data = _read_json(new / SHIPPED_CHANGES) or {"schema_version": 1, "files": {}}
        for key, relative, entry in by_kind["shipped-change"]:
            if relative is None:
                data[key] = {**entry, "carried_from": note}
            else:
                data.setdefault("files", {})[relative] = {**entry, "carried_from": note}
        atomic_write_json(new / SHIPPED_CHANGES, data)


def _apply_baseline(keys: list[str], old: Path, new: Path, note: dict) -> None:
    old_path = mod_baseline_path(old / "working")
    source = _read_json(old_path)
    new_path = mod_baseline_path(new / "working")
    if new_path is None:
        new_path = new / "working" / "reports" / old_path.name
        payload = {"findings": [], **({"stamp": source["stamp"]} if isinstance(source.get("stamp"), dict) else {})}
    else:
        payload = _read_json(new_path)
    payload.setdefault("findings", []).extend(keys)
    reasons = source.get("reasons") or {}
    for key in keys:
        if reasons.get(key):
            payload.setdefault("reasons", {}).setdefault(key, reasons[key])
    payload["carried_from"] = {**note, "from_version": mod_version(old / "working"), "keys": len(keys)}
    atomic_write_text(new_path, json.dumps(payload, indent=2, sort_keys=True) + "\n", newline="")


def _baseline_note(new: Path) -> str | None:
    from .baseline_audit import audit_workspace

    row = audit_workspace(new)
    if row["status"] != "STALE_VERSION":
        return None
    return (f"the baseline is STALE_VERSION (accepted at {row['stamped_version']}, now {row['current_version']}): its keys are "
            "carried but not re-justified; `bridgeforge baseline-accept` with a reason, or archive refuses it")


def carry_records(old_ws: Path, new_ws: Path, *, apply: bool = False, day: str | None = None) -> dict:
    """Plan (and with `apply`, write) the records of `old_ws` that still hold for `new_ws`. Never deletes, never writes `old_ws`."""
    old, new = Path(old_ws).expanduser().resolve(), Path(new_ws).expanduser().resolve()
    for ws in (old, new):
        if not (ws / "working").is_dir():
            raise ValueError(f"{ws} is not a workspace (no working/ folder)")
    if old == new:
        raise ValueError("carry-records needs two different workspaces")
    files = _Files(old, new)
    rows = [row for plan in (_plan_probe, _plan_baseline, _plan_copies, _plan_history, _plan_shipped) for row in plan(old, new, files)]
    carry = [row for row in rows if row["state"] == "CARRY"]
    note = {"workspace": f"{old.parent.name}/{old.name}", "date": day or date.today().isoformat(), "why": WHY}
    if apply and carry:
        _apply(carry, old, new, note)
    public = [{k: v for k, v in row.items() if k != "payload"} for row in rows]
    return {"from": str(old), "to": str(new), "apply": apply, "carried": [r for r in public if r["state"] == "CARRY"],
            "left_behind": [r for r in public if r["state"] == "LEAVE"], "present": sum(r["state"] == "PRESENT" for r in public),
            "baseline_note": _baseline_note(new) if apply and any(r["kind"] == "baseline-key" for r in carry) else None}


def carried_changes(workspace: Path) -> dict[str, str]:
    """{working-relative path: why} from reports/CARRIED_RECORDS.json, for the shipped-copy audit (live_trust._recorded_changes)."""
    data = _read_json(Path(workspace) / "reports" / CARRIED_RECORDS)
    found: dict[str, str] = {}
    for entry in data.get("revive_applied") or []:
        for name in entry.get("files") or [] if isinstance(entry, dict) else []:
            found.setdefault(str(name).replace("\\", "/"), f"revive {entry.get('finding')} (carried)")
    for entry in data.get("ledger_applied") or []:
        if isinstance(entry, dict):
            why = f"escalation {entry['packet']} (carried)" if entry.get("packet") else f"fixer {entry.get('finding')} (carried ledger)"
            for name in ([entry["file"]] if entry.get("file") else []) + list(entry.get("files") or []):
                found.setdefault(str(name).split("!", 1)[0], why)
    return found


def summary(result: dict) -> dict:
    """The short form `restore-from-done` returns."""
    return {"carried": len(result["carried"]), "present": result["present"], "left_behind": result["left_behind"],
            "baseline_note": result["baseline_note"]}


def print_rows(result: dict) -> None:
    for row in result["carried"]:
        print(f"  carry  {row['kind']} {row['subject']}")
    for row in result["left_behind"]:
        print(f"  leave  {row['kind']} {row['subject']}: {row['reason']}")


def add_parser(subcommands) -> None:
    cmd = subcommands.add_parser("carry-records", help="carry an earlier workspace's probe acceptances, baseline and shipped-copy audit records (backups, jar-patch and work-file records, REVIVE/ledger entries, SHIPPED_CHANGES) to a newer workspace of the same mod, each only where every file it names is byte-identical; a dry run unless --apply; never deletes (ROADMAP-3 98.23 d)")
    cmd.add_argument("from_workspace", type=Path, help="the earlier workspace, e.g. \"In operation/_stale-<date>/<Mod>\"")
    cmd.add_argument("to_workspace", type=Path, help="the new workspace")
    cmd.add_argument("--apply", action="store_true", help="write the carried records (default: list them only)")
    cmd.add_argument("--date", help="the date of the carried_from note (default: today)")
    cmd.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        result = carry_records(args.from_workspace, args.to_workspace, apply=args.apply, day=args.date)
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    mode = "carried" if args.apply else "dry run; --apply writes"
    print(f"carry-records {result['from']} -> {result['to']} ({mode})")
    print_rows(result)
    print(f"{len(result['carried'])} carried, {len(result['left_behind'])} left behind, {result['present']} already there.")
    if result["baseline_note"]:
        print(f"  NOTE: {result['baseline_note']}")
    return 0

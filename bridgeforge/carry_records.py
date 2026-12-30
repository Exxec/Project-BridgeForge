"""Carry a workspace's records to a newer workspace of the same mod (`bridgeforge carry-records`, ROADMAP-3 item 98.23 d).

A re-intaked upstream version lost its probe acceptances and accepted-finding baseline, and `restore-from-done --for-retarget`
built the new workspace from the archive's shipped copy and left the old one's records in `_stale-<date>/`: the standing
`working/reports/probe_accepted.json`, and everything the shipped-copy audit reads (fixer `.pre-bf-*` backups, `scratch/`
jar-patch and work-file records, the escalation ledger, REVIVE.json, SHIPPED_CHANGES.json). So every retargeted archive came back
unexplained; on 2026-11-27 they were carried by a one-off script, each from the stale record and only for byte-identical files
(99.2). This module is that script, built in.

The rule: a record is carried only when every file it speaks about has the same SHA-256 in both working copies (absent from both
counts as the same, except for a baseline key or probe acceptance, which then proves nothing and is left behind; a jar member
`jars/x.jar!pkg/A.class` is compared as its jar). A name that leaves the working copy, through `..` or a link, is refused, and
linked folders in the old workspace are never walked. A record about a file that changed is left behind, listed with the changed files. A record that names no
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
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from .baseline import mod_baseline_path, normalised, stable_key
from .baseline_audit import key_versions, mod_version
from .file_hash import sha256_file
from .jsonl_log import read_records
from .safeio import atomic_write_bytes, atomic_write_json, atomic_write_text

CARRIED_RECORDS = "CARRIED_RECORDS.json"
PROBE_ACCEPTED = Path("working") / "reports" / "probe_accepted.json"
SHIPPED_CHANGES = Path("reports") / "SHIPPED_CHANGES.json"
WHY = "every file it names is byte-identical (sha256) in both working copies"
WHOLE = "the whole shipped copy"
SHOWN_ENTRY = 100  # characters of an unusable entry shown in its left-behind row
SHOWN_CHANGED = 5  # changed files named per left-behind record


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(os.path, "isjunction", lambda _p: False)(path))


def _named_path(ws: Path, name: str) -> Path:
    """The file or folder `name` means in the working copy. A jar member (`jars/x.jar!pkg/A.class`, as baseline keys and the ledger name
    them) means its jar: the name is cut at a `!` only where the part before it is a file, since `data/!hulls/x.ship` is a path of its own
    and was read as the folder `data/` (106.3). Raises ValueError for a name that leaves the working copy,
    through `..` or through a link: the old workspace is untrusted input (review 2026-12-17)."""
    base = Path(os.path.realpath(ws / "working"))
    cuts = [name[:mark.start()] for mark in re.finditer("!", name)]
    path = base / name
    if not path.exists():
        path = next((base / cut for cut in cuts if cut and (base / cut).is_file()), path)
    path = Path(os.path.realpath(path))
    if os.path.commonpath([str(path), str(base)]) != str(base):
        raise ValueError(name)
    return path


def file_state(ws: Path, name: str) -> str | None:
    """SHA-256 of what `name` means in `ws/working` (None when absent, "folder" for a folder); ValueError as `_named_path`."""
    path = _named_path(ws, name)
    if path.is_file():
        return sha256_file(path)
    return "folder" if path.exists() else None


def _walk_files(root: Path) -> list[Path]:
    """Files under `root`, never entering a linked folder (junction or symlink) and skipping linked files."""
    if not root.is_dir() or _is_link(root):
        return []
    found = []
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _is_link(Path(folder) / d))
        found += [Path(folder) / n for n in sorted(names) if not _is_link(Path(folder) / n)]
    return sorted(found)


def _strings(value: object) -> list[str]:
    """A record's list of names; anything else (a string, a number) names nothing."""
    return [n for n in value if isinstance(n, str) and n] if isinstance(value, list) else []


class _Files:
    """Compares a working-relative path between the old and the new workspace (cached)."""

    def __init__(self, old: Path, new: Path) -> None:
        self.old, self.new = old, new
        self._whole: list[str] | None = None

    def changed(self, names: list[str] | None, *, absent_leaves: bool = False) -> list[str]:
        """The names whose state differs. `absent_leaves`: a name absent from both copies counts as changed (a baseline key or
        probe acceptance about a file neither copy has proves nothing about the new one)."""
        if names is None:
            return self.whole()
        out = []
        for name in names:
            try:
                before, after = file_state(self.old, name), file_state(self.new, name)
            except ValueError:
                out.append(f"{name} (outside the workspace)")
                continue
            if before != after or (before == "folder" and not _same_tree(_named_path(self.old, name), _named_path(self.new, name))):
                out.append(name)
            elif before is None and absent_leaves:
                out.append(f"{name} (file absent)")
        return out

    def whole(self) -> list[str]:
        if self._whole is None:
            from .live.live_trust import shipped_files

            a, b = shipped_files(self.old / "working"), shipped_files(self.new / "working")
            self._whole = sorted(r for r in set(a) | set(b) if r not in a or r not in b or sha256_file(a[r]) != sha256_file(b[r]))
        return self._whole


def _row(kind: str, subject: str, names: list[str] | None, files: _Files, payload: object = None, *,
         present: bool = False, blocked: str | None = None, absent_leaves: bool = False) -> dict:
    row = {"kind": kind, "subject": subject, "files": WHOLE if names is None else names, "state": "CARRY", "reason": None,
           "payload": payload}
    if present:
        row["state"], row["reason"] = "PRESENT", "already in the new workspace"
        return row
    changed = [] if blocked else files.changed(names, absent_leaves=absent_leaves)
    if blocked or changed:
        shown = ", ".join(changed[:SHOWN_CHANGED]) + (f" and {len(changed) - SHOWN_CHANGED} more" if len(changed) > SHOWN_CHANGED else "")
        row["state"], row["reason"] = "LEAVE", blocked or f"changed: {shown}"
    return row


def _read_json(path: Path) -> dict:
    """The record's object, {} when there is no such file. One that is there and cannot be read raises ValueError: taken for empty, the
    new workspace's own acceptances were overwritten, and the old one's were "0 left behind" (106.3)."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path} cannot be read ({exc}); mend it first, nothing was carried") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} holds no JSON object; mend it first, nothing was carried")
    return data


def _entries(path: Path, key: str) -> list:
    """The list under `key` of a record; ValueError when something else stands there."""
    value = _read_json(path).get(key) or []
    if not isinstance(value, list):
        raise ValueError(f"{path}: `{key}` is no list; mend it first, nothing was carried")
    return value


def _patched_jar(record: Path) -> str:
    """The jar a PATCH-*.json names; "" when it names none or cannot be read, and its folder is then listed as left behind."""
    try:
        return str(_read_json(record).get("jar") or "").replace("\\", "/")
    except ValueError:
        return ""  # said by the row


def _strip_note(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k not in ("carried_from", "carried_sha256")}


def _strip_hashes(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k != "carried_sha256"}


def _names(value: object) -> list[str] | None:
    return _strings(value) or None


def _shown(entry: object) -> str:
    """A record entry nobody can use, short enough to find it by."""
    return json.dumps(entry, ensure_ascii=False)[:SHOWN_ENTRY]


def _plan_probe(old: Path, new: Path, files: _Files) -> list[dict]:
    have = {(e.get("check"), e.get("subject")) for e in _entries(new / PROBE_ACCEPTED, "accepted") if isinstance(e, dict)}
    rows = []
    for entry in _entries(old / PROBE_ACCEPTED, "accepted"):
        if not isinstance(entry, dict) or not entry.get("check") or not entry.get("subject"):
            rows.append(_row("probe-acceptance", _shown(entry), [], files, blocked="the entry names no check and subject, so it accepts nothing"))
        else:
            rows.append(_row("probe-acceptance", f"{entry['check']}|{entry['subject']}", _names(entry.get("files")), files, entry,
                             present=(entry["check"], entry["subject"]) in have, absent_leaves=True))
    return rows


def _plan_baseline(old: Path, new: Path, files: _Files) -> list[dict]:
    old_path = mod_baseline_path(old / "working")
    if old_path is None:
        return []
    keys = [k for k in _read_json(old_path).get("findings") or [] if isinstance(k, str)]
    new_path = mod_baseline_path(new / "working")
    have = set(normalised(_read_json(new_path))["findings"]) if new_path else set()
    old_v, new_v = mod_version(old / "working"), mod_version(new / "working")
    blocked = None
    if new_path is not None and old_v != new_v:
        blocked = (f"the mod's version changed ({old_v} -> {new_v}) and the new workspace keeps its own baseline: a key accepted at "
                   f"{old_v} would count as accepted at {new_v} without a ruling (ROADMAP 70)")
    rows = []
    for key in keys:
        parts = key.split("|", 2)
        names = [parts[1]] if len(parts) > 1 and parts[1] else None
        rows.append(_row("baseline-key", key, names, files, key, present=stable_key(key) in have, blocked=blocked, absent_leaves=True))
    return rows


def _plan_copies(old: Path, new: Path, files: _Files) -> list[dict]:
    """Fixer backups, jar-patch folders and moved work files: copied to the same path when the file they speak about is the same.
    Linked folders in the old workspace are never walked (review 2026-12-17)."""
    rows = []
    working = old / "working"
    for backup in (p for p in _walk_files(working) if ".pre-bf-" in p.name):
        relative = backup.relative_to(working).as_posix()
        target = relative.partition(".pre-bf-")[0]
        rows.append(_copy_row("backup", relative, [target], f"working/{relative}", old, new, files))
    scratch = old / "scratch"
    folders = [] if not scratch.is_dir() or _is_link(scratch) else sorted(p for p in scratch.glob("jar-patch-*") if p.is_dir() and not _is_link(p))
    for folder in folders:
        jars = [_patched_jar(r) for r in sorted(folder.glob("PATCH-*.json"))]
        relative = f"scratch/{folder.name}"
        if not all(jars) or not jars:
            rows.append(_row("jar-patch", relative, [], files, blocked="no PATCH-*.json in it names a jar"))
        elif (new / relative).exists() and not _same_tree(folder, new / relative):
            rows.append(_row("jar-patch", relative, jars, files, blocked=f"the new workspace has another {relative}"))
        else:
            rows.append(_row("jar-patch", relative, jars, files, relative, present=(new / relative).exists()))
    kept = scratch / "work-files"
    for item in _walk_files(kept) if not _is_link(scratch) else []:
        relative = item.relative_to(kept).as_posix()
        rows.append(_copy_row("work-file", relative, [relative], f"scratch/work-files/{relative}", old, new, files))
    return rows


def _same_tree(a: Path, b: Path) -> bool:
    """Every file of `a` is in `b` with the same bytes, and `b` holds no other file."""
    left = {p.relative_to(a).as_posix(): sha256_file(p) for p in _walk_files(a)}
    right = {p.relative_to(b).as_posix(): sha256_file(p) for p in _walk_files(b)}
    return left == right


def _copy_row(kind: str, subject: str, names: list[str], relative: str, old: Path, new: Path, files: _Files) -> dict:
    there = new / relative
    if there.exists():
        if there.is_file() and sha256_file(there) == sha256_file(old / relative):
            return _row(kind, subject, names, files, relative, present=True)
        return _row(kind, subject, names, files, blocked=f"the new workspace has another file at {relative}")
    return _row(kind, subject, names, files, relative)


def _audit_names(section: str, entry: dict) -> list[str]:
    """The working-relative names the shipped-copy audit reads from a REVIVE `applied` entry or an APPLIED ledger line. A REVIVE
    name under `../` is a file moved out to scratch/, which the audit never matches; ` (removed)` is dropped."""
    if section == "revive_applied":
        names = [n.replace("\\", "/").replace(" (removed)", "") for n in _strings(entry.get("files"))]
        return [n for n in names if not n.startswith("../")]
    raw = ([entry["file"]] if isinstance(entry.get("file"), str) and entry["file"] else []) + _strings(entry.get("files"))
    return [n.split("!", 1)[0] for n in raw]


def _history_entries(old: Path) -> list[tuple[str, dict]]:
    """REVIVE `applied` entries, APPLIED ledger lines, and what an earlier carry put in the old reports/CARRIED_RECORDS.json."""
    found = [("revive_applied", e) for e in _read_json(old / "reports" / "revive" / "REVIVE.json").get("applied") or []
             if isinstance(e, dict)]
    found += [("ledger_applied", entry) for entry in read_records(old / "reports" / "escalations" / "ledger.jsonl").records
              if entry.get("outcome") == "APPLIED"]
    earlier = _read_json(old / "reports" / CARRIED_RECORDS)
    for section in ("revive_applied", "ledger_applied"):
        found += [(section, e) for e in earlier.get(section) or [] if isinstance(e, dict)]
    return found


def _plan_history(old: Path, new: Path, files: _Files) -> list[dict]:
    """REVIVE.json `applied` entries and APPLIED ledger lines, for reports/CARRIED_RECORDS.json."""
    carried = _read_json(new / "reports" / CARRIED_RECORDS)
    have = {(section, json.dumps(_strip_note(e), sort_keys=True)) for section in ("revive_applied", "ledger_applied")
            for e in carried.get(section) or [] if isinstance(e, dict)}
    rows, seen = [], set()
    for section, entry in _history_entries(old):
        names = _audit_names(section, entry)
        identity = (section, json.dumps(_strip_note(entry), sort_keys=True))
        if not names or identity in seen:
            continue
        seen.add(identity)
        kind = "revive-applied" if section == "revive_applied" else "ledger"
        subject = str(entry.get("finding") if kind == "revive-applied" else entry.get("packet") or entry.get("finding"))
        rows.append(_row(kind, subject, names, files, (section, entry), present=identity in have))
    unread = read_records(old / "reports" / "escalations" / "ledger.jsonl").unreadable
    if unread:
        rows.append(_row("ledger", "ledger.jsonl", [], files, blocked=f"{unread} line(s) of it cannot be read"))
    return rows


def _plan_shipped(old: Path, new: Path, files: _Files) -> list[dict]:
    data, have = _read_json(old / SHIPPED_CHANGES), _read_json(new / SHIPPED_CHANGES)
    rows = []
    listed, known = data.get("files") or {}, have.get("files") or {}
    for where, value in ((old, listed), (new, known)):
        if not isinstance(value, dict):
            raise ValueError(f"{where / SHIPPED_CHANGES}: `files` is no object; mend it first, nothing was carried")
    for relative, entry in listed.items():
        blocked = None if isinstance(entry, dict) else "the entry is no object with a reason, so nothing reads it"
        rows.append(_row("shipped-change", relative, [relative], files, ("files", relative, entry), present=relative in known, blocked=blocked))
    for waiver in ("live", "baseline"):
        given = data.get(waiver)
        entry = {"reason": given.strip()} if isinstance(given, str) and given.strip() else given  # the archive gate takes a plain text too
        if entry:
            blocked = None if isinstance(entry, dict) else "the waiver is neither a text nor an object"
            rows.append(_row("shipped-change", waiver, None, files, (waiver, None, entry), present=waiver in have, blocked=blocked))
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
        data.setdefault("accepted", []).extend({"carried_from": note, **e} for e in by_kind["probe-acceptance"])
        atomic_write_json(new / PROBE_ACCEPTED, data)
    if by_kind.get("baseline-key"):
        _apply_baseline(by_kind["baseline-key"], old, new, note)
    for relative in by_kind.get("backup", []) + by_kind.get("work-file", []):  # paths from the workspace root
        _copy_file(old / relative, new / relative)
    for relative in by_kind.get("jar-patch", []):
        for item in _walk_files(old / relative):
            _copy_file(item, new / relative / item.relative_to(old / relative))
    if by_kind.get("revive-applied") or by_kind.get("ledger"):
        carried = _read_json(new / "reports" / CARRIED_RECORDS) or {"schema_version": 1}
        for section, entry in by_kind.get("revive-applied", []) + by_kind.get("ledger", []):
            # The first carry's note is kept; the hashes are of the new copy, so the audit excuses a file only while it matches
            hashes = {name: file_state(new, name) for name in _audit_names(section, entry)}
            carried.setdefault(section, []).append({"carried_from": note, **_strip_hashes(entry), "carried_sha256": hashes})
        atomic_write_json(new / "reports" / CARRIED_RECORDS, carried)
    if by_kind.get("shipped-change"):
        data = _read_json(new / SHIPPED_CHANGES) or {"schema_version": 1, "files": {}}
        for key, relative, entry in by_kind["shipped-change"]:
            if relative is None:
                data[key] = {"carried_from": note, **entry}
            else:
                data.setdefault("files", {})[relative] = {"carried_from": note, **entry}
        atomic_write_json(new / SHIPPED_CHANGES, data)


def _apply_baseline(keys: list[str], old: Path, new: Path, note: dict) -> None:
    old_path = mod_baseline_path(old / "working")
    if old_path is None:
        raise ValueError(f"{old} has no baseline to carry from")
    source = normalised(_read_json(old_path))
    new_path = mod_baseline_path(new / "working")
    if new_path is None:
        new_path = new / "working" / "reports" / old_path.name
        payload = {"findings": [], **({"stamp": source["stamp"]} if isinstance(source.get("stamp"), dict) else {}),
                   **({"stamp_history": source["stamp_history"]} if isinstance(source.get("stamp_history"), list) else {})}  # 104.7
    else:
        payload = normalised(_read_json(new_path))
    versions, reasons = key_versions(source), source.get("reasons") or {}
    stamped = (payload.get("stamp") or {}).get("version") if isinstance(payload.get("stamp"), dict) else None
    keys = sorted({stable_key(key) for key in keys} - set(payload["findings"]))
    payload["findings"] = sorted([*payload["findings"], *keys])
    for key in keys:
        if key in (source.get("details") or {}):
            payload.setdefault("details", {})[key] = source["details"][key]
        if reasons.get(key):
            payload.setdefault("reasons", {}).setdefault(key, reasons[key])
        if versions.get(key) != stamped:  # its own version, or none: under the new baseline's stamp it would read as accepted then
            payload.setdefault("accepted_at", {})[key] = versions.get(key)
    payload["carried_from"] = {**note, "from_version": mod_version(old / "working"), "keys": len(keys)}
    atomic_write_text(new_path, json.dumps(payload, indent=2, sort_keys=True) + "\n", newline="")


def _baseline_note(new: Path) -> str | None:
    from .baseline_audit import audit_workspace, staleness

    row = audit_workspace(new)
    if row["status"] not in ("STALE_VERSION", "UNSTAMPED"):
        return None
    return (f"the baseline is {staleness(row)}: its keys are "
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
    """{working-relative path: why} from reports/CARRIED_RECORDS.json, for the shipped-copy audit (live_trust._recorded_changes).
    A path is excused only while its file still has the hash recorded at carry time: an entry says why a file differed then,
    not why it differs after a later edit (review 2026-12-17)."""
    workspace = Path(workspace)
    try:
        data = _read_json(workspace / "reports" / CARRIED_RECORDS)
    except ValueError:
        return {}  # excuses nothing: the audit then lists every file the record spoke for
    found: dict[str, str] = {}
    for section in ("revive_applied", "ledger_applied"):
        for entry in data.get(section) or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("carried_sha256"), dict):
                continue
            if section == "revive_applied":
                why = f"revive {entry.get('finding')} (carried)"
            else:
                why = f"escalation {entry['packet']} (carried)" if entry.get("packet") else f"fixer {entry.get('finding')} (carried ledger)"
            for name in _audit_names(section, entry):
                try:
                    current = file_state(workspace, name)
                except ValueError:
                    continue
                if name in entry["carried_sha256"] and entry["carried_sha256"][name] == current:
                    found.setdefault(name, why)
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

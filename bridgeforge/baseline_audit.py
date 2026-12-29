"""Accepted-finding baselines expire when the mod's version changes (ROADMAP 70, H1.5; owner decision 2026-10-12).

A baseline hides findings someone accepted. Zorg18's scanner findings for two real star-system bugs sat in its accepted baseline while
V18+bf.7 shipped without the fixes that existed for them: an accepted finding was never looked at again. A baseline now carries a
stamp (the mod version it was accepted at and the date) and optional reasons per key. Any version change makes the stamp stale and
`baseline-audit` lists it; `record --archive` refuses a stale baseline unless the caller gives a written reason.

The file format stays `{"findings": [...]}` with optional extra keys, so every reader of baselines keeps working:
    "stamp":   {"version": "V18+bf.8", "date": "2026-10-12"}
    "reasons": {"<finding key>": "why this was accepted"}
    "accepted_at": {"<finding key>": "V18+bf.8"}   a key accepted at another version than the stamp's (95.17)
    "details": {"<finding key>": {"classification", "items": {"<item>": [count, how often]}, "notes"}}    what the finding said when it was
             accepted; a key without an entry was accepted before 2026-12-28 and covers whatever it lists (106.3 B2)
A stamp also records the `reason` it was given and the `previous_version`, and `stamp_history` lists every stamp, oldest
first, the current one last (ROADMAP-3 104.7).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .baseline import merged_details, mod_baseline_path, normalised
from .safeio import atomic_write_text
from bridgeforge.scan.scanner import _load_lenient_json_file

STATUSES = ("OK", "STALE_VERSION", "UNSTAMPED", "NO_BASELINE")


def mod_version(working: Path) -> str:
    info = _load_lenient_json_file(Path(working) / "mod_info.json")
    version = info.get("version") if isinstance(info, dict) else None
    if isinstance(version, dict):
        version = ".".join(str(version.get(k, "")) for k in ("major", "minor", "patch") if version.get(k, "") != "")
    return str(version) if version not in (None, "") else ""


def _load(path: Path) -> dict:
    return normalised(json.loads(Path(path).read_text(encoding="utf-8")))


def _history(payload: dict) -> list[dict]:
    """The stamps so far, oldest first, ending with the current one. A baseline from before 104.7 has only `stamp`; a tool
    that copies only `stamp` (carry_records) or a hand edit leaves a history that does not end with it, so it is added."""
    raw = payload.get("stamp_history")  # a hand edit may leave anything here; only a list of dicts is history
    history = [dict(entry) for entry in raw if isinstance(entry, dict)] if isinstance(raw, list) else []
    stamp = payload.get("stamp")
    if isinstance(stamp, dict) and (not history or history[-1] != stamp):
        history.append(dict(stamp))
    return history


def stamp_baseline(path: Path, working: Path, reason: str | None = None, today: str | None = None,
                   carried: dict | None = None, note: str | None = None) -> dict:
    """Record the mod's current version and today's date on the baseline; `reason` is kept for every key that has none.
    `note` goes on the stamp alone, for a reason that is not the other keys'. `carried` ({"from": old version, "why": ...}) records a re-stamp no one re-justified because nothing the keys depend on
    changed (`retarget`, ROADMAP-3 item 95.10).

    The stamp itself carries `reason` and the `previous_version`, and `stamp_history` keeps every stamp, the new one last,
    so neither a re-stamp's reason nor an earlier `carried` note is lost when every key already had a reason (104.7)."""
    payload = _load(path)
    payload.setdefault("findings", [])
    history = _history(payload)
    previous = history[-1].get("version") if history else None
    payload["stamp"] = {"version": mod_version(working), "date": today or date.today().isoformat(),
                        **({"reason": reason or note} if reason or note else {}), **({"previous_version": previous} if previous is not None else {}),
                        **({"carried": carried} if carried else {})}
    payload["stamp_history"] = [*history, dict(payload["stamp"])]
    payload.pop("accepted_at", None)  # every key is accepted at the stamp's version now
    if reason:
        reasons = payload.setdefault("reasons", {})
        for key in payload["findings"]:
            reasons.setdefault(key, reason)
    atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return payload


def key_versions(payload: dict) -> dict[str, str | None]:
    """{accepted key: the mod version it was accepted at}, None when that was never recorded. `payload` is `normalised`."""
    stamp, own = payload.get("stamp"), payload.get("accepted_at") or {}
    stamped = stamp.get("version") if isinstance(stamp, dict) else None
    return {key: own.get(key, stamped) for key in payload["findings"]}


def _stale_keys(payload: dict, version: str) -> list[str] | None:
    """The keys accepted at another version than `version`; None when one was never stamped."""
    versions = key_versions(payload)
    return None if None in versions.values() else sorted(key for key, at in versions.items() if at != version)


def _record_details(payload: dict, details: dict[str, dict], current: set[str]) -> set[str]:
    """Record what the accepted findings say. A key already accepted at this version keeps what it covered as well; one accepted at an
    older version covers only what is there now. Returns the current keys that cover more than before."""
    held, grown = dict(payload.get("details") or {}), set()
    for key, named in details.items():
        before = held.get(key) if key in current else None
        held[key] = merged_details(before, named) if before else named
        if before and held[key] != before:
            grown.add(key)
    if held:
        payload["details"] = held
    return grown


def stamp_keys(path: Path, working: Path, keys: set[str], reason: str | None = None, details: dict[str, dict] | None = None) -> dict:
    """Accept `keys` (in their `stable_key` form) at the mod's current version, adding those the baseline lacks. The baseline is
    stamped as a whole only when every other key is current too; else the stamp stays and `keys` get their own version.
    `details`: what each accepted finding names (`baseline.details_by_key`)."""
    payload, version = _load(path) if path.is_file() else normalised({}), mod_version(working)
    before = key_versions(payload)
    others = {**payload, "findings": [key for key in payload["findings"] if key not in keys]}
    payload["findings"] = sorted({*payload["findings"], *keys})
    grown = _record_details(payload, details or {}, {key for key, at in before.items() if at == version})
    if reason:
        reasons = payload.setdefault("reasons", {})
        for key in keys:
            if before.get(key) != version or not reasons.get(key):  # a key that is current keeps the reason it was accepted for
                reasons[key] = reason
            elif key in grown and reason not in reasons[key]:  # the same finding names more now: both reasons hold
                reasons[key] = f"{reasons[key]} | later items: {reason}"
    whole = _stale_keys(others, version) == []
    if not whole:
        payload["accepted_at"] = {**(payload.get("accepted_at") or {}), **{key: version for key in keys}}
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return stamp_baseline(path, working, note=reason) if whole else payload


def staleness(row: dict) -> str:
    """What an `audit_workspace` row that is not OK says, in words."""
    if row["status"] == "UNSTAMPED":
        return f"UNSTAMPED (no version recorded for at least one of its {row['entries']} entr(ies)), mod now {row['current_version']}"
    return (f"{row['status']} ({row['stale_entries']} of {row['entries']} entr(ies) accepted at another version; last stamp "
            f"{row['stamped_version']}), mod now {row['current_version']}")


def audit_workspace(workspace: Path) -> dict:
    working = Path(workspace) / "working"
    path = mod_baseline_path(working) if working.is_dir() else None
    row = {"workspace": Path(workspace).name, "baseline": str(path) if path else None, "status": "NO_BASELINE", "entries": 0,
           "without_reason": 0, "not_fully_recorded": 0, "stale_entries": 0, "stamped_version": None, "current_version": mod_version(working) if working.is_dir() else ""}
    if path is None:
        return row
    try:
        payload = _load(path)
    except (OSError, ValueError):
        row["status"] = "UNSTAMPED"
        return row
    findings = payload["findings"]
    row["entries"] = len(findings)
    row["without_reason"] = sum(1 for key in findings if not (payload.get("reasons") or {}).get(key))
    row["not_fully_recorded"] = sum(1 for key in findings if key not in (payload.get("details") or {}))
    stamp, stale = payload.get("stamp"), _stale_keys(payload, mod_version(working))
    if not isinstance(stamp, dict) or "version" not in stamp or stale is None:
        row["status"] = "UNSTAMPED"
        return row
    row["stamped_version"], row["stamped_on"], row["stale_entries"] = stamp["version"], stamp.get("date"), len(stale)
    row["stamp_reason"], row["stamps"] = stamp.get("reason"), len(_history(payload))
    row["status"] = "OK" if not stale and (findings or stamp["version"] == row["current_version"]) else "STALE_VERSION"
    return row


def audit_queue(queue: Path) -> list[dict]:
    queue = Path(queue)
    return [audit_workspace(ws) for ws in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_"))
            if (ws / "working" / "mod_info.json").is_file()]


def accept_workspace(workspace: Path, reason: str) -> dict:
    """Re-stamp a workspace's baseline at the mod's current version with a written reason (the owner's re-justification)."""
    if not reason.strip():
        raise ValueError("a reason is required to accept a baseline again")
    working = Path(workspace) / "working"
    if not working.is_dir():  # a bare name read against the current folder (archive's old hint, ROADMAP-3 100.13)
        raise ValueError(f"{workspace} is not a workspace: give its path, e.g. \"In operation/{Path(workspace).name}\"")
    path = mod_baseline_path(working)
    if path is None:
        raise ValueError(f"{workspace} has no baseline to accept")
    stamp_baseline(path, working, reason.strip())
    return audit_workspace(workspace)


def summary(rows: list[dict]) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        counts[row["status"]] += 1
    return counts


def add_parser(subcommands) -> None:
    audit = subcommands.add_parser("baseline-audit", help="list accepted-finding baselines by status: OK, STALE_VERSION (the mod's version changed since it was accepted), UNSTAMPED (older than stamping), NO_BASELINE")
    audit.add_argument("--queue", type=Path, default=Path("In operation"), help="default: In operation")
    audit.add_argument("--only", choices=STATUSES, help="list only this status")
    audit.add_argument("--json", action="store_true")
    accept = subcommands.add_parser("baseline-accept", help="re-stamp a workspace's baseline at the mod's current version with a written reason (or every UNSTAMPED one with --all-unstamped)")
    accept.add_argument("workspace", nargs="?", type=Path)
    accept.add_argument("--all-unstamped", action="store_true", help="stamp every UNSTAMPED baseline in --queue (the one-time start of the clock)")
    accept.add_argument("--queue", type=Path, default=Path("In operation"))
    accept.add_argument("--reason", required=True, help="why these accepted findings still stand")
    accept.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        if args.command == "baseline-audit":
            rows = audit_queue(args.queue)
            counts = summary(rows)
            shown = [r for r in rows if not args.only or r["status"] == args.only]
            if args.json:
                print(json.dumps({"summary": counts, "rows": shown}, indent=2))
            else:
                print("Baselines: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
                old = sum(row["not_fully_recorded"] for row in rows)
                if old:
                    print(f"{old} of {sum(row['entries'] for row in rows)} accepted finding(s) are not fully recorded (accepted before 2026-12-28): an item added to one later is not reported")
                for row in shown:
                    if row["status"] in ("STALE_VERSION", "UNSTAMPED") or args.only:
                        print(f"  {row['status']:<13} {row['workspace']}: {row['entries']} entr(ies), {row['without_reason']} without a reason"
                              + (f"; {row['stale_entries']} accepted at another version (stamp {row['stamped_version']}), now {row['current_version']}" if row["status"] == "STALE_VERSION" else ""))
            return 0
        if args.all_unstamped:
            done = []
            for row in audit_queue(args.queue):
                if row["status"] == "UNSTAMPED":
                    done.append(accept_workspace(args.queue / row["workspace"], args.reason))
            print(json.dumps(done, indent=2) if args.json else f"Stamped {len(done)} baseline(s) at their current versions.")
            return 0
        if args.workspace is None:
            print("bridgeforge: give a workspace or --all-unstamped", file=sys.stderr)
            return 2
        row = accept_workspace(args.workspace, args.reason)
        print(json.dumps(row, indent=2) if args.json else f"{row['workspace']}: {row['status']} at {row['current_version']}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2

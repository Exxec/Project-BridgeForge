"""`bridgeforge escalation revoke`: withdraw a ruling or a fixer approval (ROADMAP item 73 R4; ROADMAP-3 98.23 h, 106.3 C5).

The revocation is written to the ruling log first, then every mod baseline the ruling put a key into is changed. A mod that
cannot be reached (a baseline that does not parse, a workspace renamed or archived) is named and does not stop the others. Each
run ends with a `revocation_of` line saying which mods were done and which are outstanding, so running the same command again
goes on with the outstanding ones only. `Done/` is never edited: an archive that still holds the key is named.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from bridgeforge.baseline import mod_baseline_path, normalised, remove_findings, stable_key
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, invalid_ids, load_log
from bridgeforge.jsonl_log import append_record, read_records

POLICY_FILE = "AUTOMATION_POLICY.json"


def _derived_closure(log: list[dict], target_id: str) -> list[str]:
    """The ruling and everything derived from it, however many steps away."""
    found, grew = {target_id}, True
    while grew:
        more = {r["id"] for r in log if r.get("id") and r["id"] not in found and set(r.get("derived_from") or []) & found}
        found, grew = found | more, bool(more)
    return sorted(found)


def _still_held(log: list[dict], bad: set[str], mod: str) -> dict[str, str]:
    """{key: ruling id} of the keys another ruling that still stands accepts in this mod."""
    return {stable_key(key): str(r.get("id")) for r in log if r.get("ruling") == "accept" and r.get("id") not in bad
            for key in (r.get("baseline_keys") or {}).get(mod) or []}


def _read_baseline(path: Path) -> dict:
    return normalised(json.loads(path.read_text(encoding="utf-8")))


def _same_acceptance_elsewhere(queue: Path, log: list[dict], rulings: list[dict], skip: set[str]) -> list[str]:
    """Baselines of workspaces the rulings do not name, and of archives in Done/, that hold one of their keys for the same reason:
    a renamed or copied workspace, or an archive. Only named: whether it is the same mod is for a person to say."""
    bad = invalid_ids(log)
    revoked = {(stable_key(key), ruling["reason"]) for ruling in rulings for keys in ruling["keys"].values() for key in keys}
    named = {mod for ruling in rulings for mod in ruling["keys"]} | skip
    places = [(w.name, w.name, mod_baseline_path(w / "working")) for w in sorted(queue.iterdir()) if w.is_dir() and w.name not in named]
    places += [(str(p.parents[1]), p.parents[1].name, p) for p in sorted((queue.parent / "Done").glob("*/workspace/baseline*.json"))]
    found = []
    for shown, mod, path in places:
        try:
            payload = _read_baseline(path) if path else {}
        except (OSError, ValueError):
            continue  # it holds no acceptance anything can read
        reasons, held = payload.get("reasons") or {}, _still_held(log, bad, mod)
        if any((key, str(reasons.get(key) or "")) in revoked and key not in held for key in payload.get("findings") or []):
            found.append(shown)
    return found


def _take_back(workspace: Path, keys: list[str], reason: str, held: dict[str, str], unsure: bool) -> list[str]:
    """Take the ruling's keys out of one mod's baseline; returns what stays and why. `unsure`: an earlier run may have done this mod
    already, so a key accepted for another reason since then is not this ruling's any more."""
    path = mod_baseline_path(workspace / "working")
    payload = _read_baseline(path) if path else {}
    drop, stays = [], []
    for key in sorted({stable_key(k) for k in keys} & set(payload.get("findings") or [])):
        now = str((payload.get("reasons") or {}).get(key) or "")
        if key in held:
            stays.append(f"{workspace.name}: {key} stays accepted, by ruling {held[key]}")
        elif unsure and now and now != reason:
            stays.append(f"{workspace.name}: {key} stays accepted, for another reason ({now})")
        else:
            drop.append(key)
    if drop:
        remove_findings(workspace / "working", drop)
    return stays


def _drop_approval(queue: Path, log: list[dict], bad: set[str], ruling: dict, unsure: bool) -> list[str]:
    """Take the fixer out of the standing approvals; returns why it stays there, if it does."""
    from bridgeforge.safeio import atomic_write_json

    fixer, path = ruling["finding"], queue / POLICY_FILE
    data = json.loads(path.read_bytes().decode("utf-8-sig")) if path.is_file() else {}
    approved = data.get("approved_fixers") if isinstance(data, dict) else None
    if not isinstance(approved, dict) or fixer not in approved:
        return []
    others = [r["id"] for r in log if r.get("ruling") == "approve-fixer" and r.get("finding") == fixer and r.get("id") and r["id"] not in bad]
    if others:
        return [f"fixer {fixer} stays approved, by ruling {', '.join(others)}"]
    now = approved[fixer].get("reason") if isinstance(approved[fixer], dict) else None
    if unsure and now != ruling.get("reason"):
        return [f"fixer {fixer} stays approved, for another reason ({now})"]
    atomic_write_json(path, {**data, "approved_fixers": {k: v for k, v in approved.items() if k != fixer}})
    return []


def _progress(log: list[dict], target_id: str) -> tuple[bool, dict[str, set[str]], bool]:
    """(whether an earlier run left its own account, {ruling: places done}, whether anything is outstanding)."""
    accounts = [r for r in log if r.get("revocation_of") == target_id]
    done: dict[str, set[str]] = {}
    for account in accounts:
        for ident, places in (account.get("done") or {}).items():
            done.setdefault(ident, set()).update(places)
    return bool(accounts), done, bool(accounts and accounts[-1].get("outstanding"))


def _begin(queue: Path, target_id: str, reason: str, today: str) -> tuple[list[dict], bool]:
    """(the log with the revocation in it, whether this goes on with an earlier one)."""
    log, unreadable = read_records(queue / RULINGS_FILE)
    if not any(r.get("id") == target_id and r.get("ruling") for r in log):
        lost = f" ({unreadable} line(s) of it cannot be read; it may be one of them)" if unreadable else ""
        raise ValueError(f"no ruling with id {target_id} in {RULINGS_FILE}{lost}.")
    if any(r.get("revokes") == target_id for r in log):
        told, _, outstanding = _progress(log, target_id)
        if told and not outstanding:
            raise ValueError(f"ruling {target_id} is already invalid: it was revoked, and nothing is outstanding.")
        return log, True
    entry = {"date": today, "revokes": target_id, "reason": reason}
    append_record(queue / RULINGS_FILE, entry)
    return [*log, entry], False


def _one_mod(queue: Path, mod: str, ruling: dict, held: dict[str, str], renamed: dict[str, str], unsure: bool) -> list[str]:
    """`_take_back` for the workspace a ruling named, or ValueError saying why it was not reached and what to do."""
    workspace = queue / renamed.get(mod, mod)
    if not (workspace / "working").is_dir():
        raise ValueError(f"no workspace {workspace.name} in {queue}; if it was renamed, run this again with --renamed \"{mod}=<its name now>\"")
    try:
        return _take_back(workspace, ruling["keys"][mod], ruling["reason"], held, unsure)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{mod_baseline_path(workspace / 'working')} cannot be changed ({exc}); mend it, then run this again") from exc


def _affected(log: list[dict], target_id: str) -> list[dict]:
    """The target and what derives from it, one entry an id. Before 106.3 the same ruling given twice on a day got one id."""
    found: dict[str, dict] = {}
    for row in log:
        if row.get("ruling") and row.get("id"):
            entry = found.setdefault(row["id"], {"id": row["id"], "ruling": row["ruling"], "finding": row.get("finding"),
                                                 "reason": str(row.get("reason") or ""), "mods": set(), "keys": {}})
            entry["mods"] |= set(row.get("mods") or [])
            for mod, keys in (row.get("baseline_keys") or {}).items():
                entry["keys"][mod] = [*entry["keys"].get(mod, []), *keys]
    return [found[ident] for ident in _derived_closure(log, target_id) if ident in found]


def _undo(queue: Path, log: list[dict], ruling: dict, finished: set[str], renamed: dict[str, str], unsure: bool) -> tuple[list[dict], list[str]]:
    """Undo one ruling wherever `finished` does not name yet, adding each place done to it; (what was not reached, what stays)."""
    bad = invalid_ids(log)
    steps = {mod: lambda mod=mod: _one_mod(queue, mod, ruling, _still_held(log, bad, mod), renamed, unsure) for mod in ruling["keys"]}
    if ruling["ruling"] == "approve-fixer":
        steps[POLICY_FILE] = lambda: _drop_approval(queue, log, bad, ruling, unsure)
    outstanding, kept = [], []
    for place, step in steps.items():
        if place in finished:
            continue
        try:
            kept += step()
            finished.add(place)
        except (OSError, ValueError) as exc:
            why = f"{queue / POLICY_FILE} cannot be changed ({exc}); mend it, then run this again" if place == POLICY_FILE else str(exc)
            outstanding.append({"ruling": ruling["id"], "mod": place, "why": why})
    return outstanding, kept


def revoke_ruling(queue: Path, target_id: str, reason: str, today: str | None = None, renamed: dict[str, str] | None = None) -> dict:
    """Withdraw one ruling. Every standing application derived from it (transitively) falls with it, and the accepted-finding
    keys any of them put into mod baselines are taken back out, unless another ruling that still stands accepts the key too; a
    revoked fixer approval leaves AUTOMATION_POLICY.json.

    Returns `{"revoked", "invalidated", "resumed", "outstanding": [{"ruling", "mod", "why"}], "kept", "not_recorded",
    "also_accepted_in"}`. Run again while something is outstanding, it goes on with that. `renamed`: {old workspace name: new}."""
    queue, renamed, today = Path(queue), dict(renamed or {}), today or date.today().isoformat()
    if not reason.strip():
        raise ValueError("a revocation needs a reason.")
    for old, new in renamed.items():
        if not (queue / new / "working").is_dir():
            raise ValueError(f"--renamed {old}={new}: {queue / new} is not a workspace.")
    log, resumed = _begin(queue, target_id, reason, today)
    told, done, _ = _progress(log, target_id)
    unsure = resumed and not told  # the earlier run stopped before it could say what it had done
    affected = _affected(log, target_id)
    outstanding, kept, not_recorded = [], [], []
    for ruling in affected:
        missed, stays = _undo(queue, log, ruling, done.setdefault(ruling["id"], set()), renamed, unsure)
        outstanding, kept = [*outstanding, *missed], [*kept, *stays]
        if ruling["ruling"] == "accept":
            not_recorded += [f"ruling {ruling['id']} does not say which findings it accepted in {mod}" for mod in sorted(ruling["mods"] - set(ruling["keys"]))]
    append_record(queue / RULINGS_FILE, {"date": today, "revocation_of": target_id, "done": {i: sorted(p) for i, p in done.items() if p},
                                         "outstanding": outstanding})
    return {"revoked": target_id, "invalidated": [r["id"] for r in affected], "resumed": resumed, "outstanding": outstanding, "kept": kept,
            "not_recorded": not_recorded, "also_accepted_in": _same_acceptance_elsewhere(queue, log, affected, set(renamed.values()))}


def revocation_text(result: dict) -> str:
    """What `escalation revoke` prints: what fell, and by name everything that still holds the acceptance."""
    lines = [f"Revoked {result['revoked']}{' (continued)' if result['resumed'] else ''}; invalidated: {', '.join(result['invalidated'])}."]
    lines += [f"  Not recorded: {text}; look for it in that mod's baseline yourself." for text in result["not_recorded"]]
    lines += [f"  {text}." for text in result["kept"]]
    lines += [f"  STILL ACCEPTED, {item['mod']}: {item['why']}." for item in result["outstanding"]]
    lines += [f"  The same finding is accepted with this ruling's reason in {name}, which the ruling does not name; it was not changed." for name in result["also_accepted_in"]]
    if result["outstanding"]:
        lines.append(f"NOT finished: {len(result['outstanding'])} place(s) above. The same command goes on with them.")
    return "\n".join(lines)


def revoke_fixer_approval(queue: Path, fixer: str, reason: str, today: str | None = None) -> dict:
    """Withdraw a fixer approval recorded before rulings had ids (ROADMAP-3 98.23 h), as the 2026-11-27 script did on Test1.

    The fixer leaves AUTOMATION_POLICY.json (the old file is kept first as `AUTOMATION_POLICY.json.<date>.bak`, a free name),
    and one dated `{"revokes_fixer": fixer, "reason": ...}` line is appended to ESCALATION_RULINGS.jsonl. Refused without a
    reason, when the fixer has no standing approval, and when a standing approve-fixer ruling with an id covers it: that one
    is revoked by its id, so whatever derives from it falls too."""
    from bridgeforge.safeio import atomic_write_bytes, atomic_write_text

    queue = Path(queue)
    if not reason.strip():
        raise ValueError("a revocation needs a reason.")
    policy_path = queue / "AUTOMATION_POLICY.json"
    raw = policy_path.read_bytes() if policy_path.is_file() else b""
    data = json.loads(raw.decode("utf-8-sig")) if raw else {}
    approved = data.get("approved_fixers") if isinstance(data, dict) else None
    if not isinstance(approved, dict) or fixer not in approved:
        raise ValueError(f"fixer {fixer} has no standing approval in {policy_path}.")
    log = load_log(queue)
    bad = invalid_ids(log, today)
    with_id = [r["id"] for r in log if r.get("ruling") == "approve-fixer" and r.get("finding") == fixer and r.get("id")
               and r["id"] not in bad]
    if with_id:
        raise ValueError(f"fixer {fixer} is approved by ruling {', '.join(with_id)}; revoke it by id.")
    day = today or date.today().isoformat()
    backup, n = queue / f"AUTOMATION_POLICY.json.{day}.bak", 2
    while backup.exists():
        backup, n = queue / f"AUTOMATION_POLICY.json.{day}-{n}.bak", n + 1
    atomic_write_bytes(backup, raw)
    # The log line before the policy changes, as revoke_ruling does: a failed policy write leaves the revocation on record.
    entry = {"date": day, "revokes_fixer": fixer, "reason": reason}
    append_record(queue / RULINGS_FILE, entry)
    remaining = {key: value for key, value in approved.items() if key != fixer}
    atomic_write_text(policy_path, json.dumps({**data, "approved_fixers": remaining}, indent=2, ensure_ascii=False) + "\n")
    return {"revoked_fixer": fixer, "backup": str(backup), "entry": entry}

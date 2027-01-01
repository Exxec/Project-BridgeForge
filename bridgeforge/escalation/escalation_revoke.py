"""`bridgeforge escalation revoke`: withdraw a ruling or a fixer approval (ROADMAP item 73 R4; ROADMAP-3 98.23 h, 106.3 C5).

The revocation is written to the ruling log first, then every mod baseline the ruling put a key into is changed. A mod that
cannot be reached (a baseline that does not parse, a workspace renamed or archived) is named and does not stop the others. A
`revocation_of` line follows each mod done, and a last one says what is outstanding, so running the same command again goes on
where the last run ended, also one that was cut off.

A copy of a mod keeps the acceptance and no ruling names it: every place that holds one of the keys is named, and `--also NAME`
cleans a workspace, on a finished revocation too. `Done/` is never edited: an archive that still holds the key is only named.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from functools import partial
from pathlib import Path

from bridgeforge.baseline import mod_baseline_path, normalised, remove_findings, stable_key
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, invalid_ids, load_log
from bridgeforge.mod_files import read_mod_info
from bridgeforge.jsonl_log import append_record, read_records

POLICY_FILE = "AUTOMATION_POLICY.json"


def _derived_closure(log: list[dict], target_id: str) -> list[str]:
    """The ruling and everything derived from it, however many steps away."""
    found, grew = {target_id}, True
    while grew:
        more = {r["id"] for r in log if r.get("id") and r["id"] not in found and set(r.get("derived_from") or []) & found}
        found, grew = found | more, bool(more)
    return sorted(found)


def _still_held(log: list[dict], bad: set[str], *mods: str) -> dict[str, str]:
    """{key: ruling id} of the keys another ruling that still stands accepts in one of these mods."""
    return {stable_key(key): str(r.get("id")) for r in log if r.get("ruling") == "accept" and r.get("id") not in bad
            for mod in mods for key in (r.get("baseline_keys") or {}).get(mod) or []}


def _read_baseline(path: Path) -> dict:
    return normalised(json.loads(path.read_text(encoding="utf-8")))


def _revoked_keys(rulings: list[dict]) -> dict[str, dict[str, set[str]]]:
    """{key: {"mods": the mods it was accepted in, "reasons": with which reasons}} over the rulings."""
    found: dict[str, dict[str, set[str]]] = {}
    for ruling in rulings:
        for mod, keys in ruling["keys"].items():
            for key in map(stable_key, keys):
                entry = found.setdefault(key, {"mods": set(), "reasons": set()})
                entry["mods"].add(mod)
                entry["reasons"].add(ruling["reason"])
    return found


def _held_in_copy(log: list[dict], name: str, revoked: dict[str, dict[str, set[str]]]) -> dict[str, str]:
    """`_still_held` for a workspace no ruling names: what stands for the mod a key was accepted in stands for its copy."""
    bad = invalid_ids(log)
    held = _still_held(log, bad, name)
    for key, entry in revoked.items():
        by = _still_held(log, bad, *entry["mods"]).get(key)
        if by is not None:
            held.setdefault(key, by)
    return held


def _mod_id(folder: Path) -> str | None:
    found = (read_mod_info(folder) or {}).get("id")
    return str(found) if found else None


def _held_elsewhere(queue: Path, log: list[dict], rulings: list[dict], skip: set[str]) -> list[dict]:
    """Every other workspace, and every archive in Done/, that holds one of the revoked keys, as `{"place", "archive", "copy", "other_reasons"}`
    (`other_reasons` is empty when it holds them for this ruling's reason). `copy`: it is the same mod by its id, or, when the mod the ruling
    names is gone, it gives the same reason. The others are mods with an acceptance of their own: `library:Nexerelin` stands in dozens."""
    revoked = _revoked_keys(rulings)
    ids = {mod: _mod_id(queue / mod / "working") for entry in revoked.values() for mod in entry["mods"]}
    named = {mod for ruling in rulings for mod in ruling["keys"]} | skip
    places = [(w.name, w.name, mod_baseline_path(w / "working")) for w in sorted(queue.iterdir()) if w.is_dir() and w.name not in named]
    places += [(str(p.parents[1]), "", p) for p in sorted((queue.parent / "Done").glob("*/workspace/baseline*.json"))]
    found = []
    for shown, workspace, path in places:
        try:
            payload = _read_baseline(path) if path else {}
        except (OSError, ValueError):
            continue  # it holds no acceptance anything can read
        reasons, held = payload.get("reasons") or {}, _held_in_copy(log, workspace, revoked) if workspace else {}
        keys = [key for key in payload.get("findings") or [] if key in revoked and key not in held]
        if keys:
            now = {key: str(reasons.get(key) or "no reason recorded") for key in keys}
            own = _mod_id(path.parents[1]) if workspace and path else None
            same = any((own is not None and ids[mod] == own) or (ids[mod] is None and now[key] in revoked[key]["reasons"]) or (not workspace and mod == Path(shown).name)
                       for key in keys for mod in revoked[key]["mods"])
            found.append({"place": shown, "archive": not workspace, "copy": same,
                          "other_reasons": sorted({why for key, why in now.items() if why not in revoked[key]["reasons"]})})
    return found


def _take_back(workspace: Path, keys: list[str], reason: str, held: dict[str, str], unsure: bool) -> tuple[int, list[str]]:
    """Take the ruling's keys out of one mod's baseline; returns how many, and what stays and why. `unsure`: an earlier run may have
    done this mod already, so a key accepted for another reason since then is not this ruling's any more."""
    path = mod_baseline_path(workspace / "working")
    payload = _read_baseline(path) if path else {}
    drop, stays = [], []
    for key in sorted({stable_key(k) for k in keys} & set(payload.get("findings") or [])):
        now = str((payload.get("reasons") or {}).get(key) or "")
        if key in held:
            # A ruling does not record what its findings named, so what only the revoked one accepted cannot be told apart (B2).
            stays.append(f"{workspace.name}: {key} stays accepted, by ruling {held[key]}, together with anything in that finding only the "
                         f"revoked ruling accepted; if that is wrong, revoke {held[key]} too and answer the question again")
        elif unsure and now and now != reason:
            stays.append(f"{workspace.name}: {key} stays accepted, for another reason ({now})")
        else:
            drop.append(key)
    if drop:
        remove_findings(workspace / "working", drop)
    return len(drop), stays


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


def _progress(log: list[dict], target_id: str) -> dict:
    """What earlier runs of this revocation recorded: `done` {ruling: places}, `kept`, the `outstanding` list of the last run that
    came to its end (None when none did), and `finished`."""
    accounts = [r for r in log if r.get("revocation_of") == target_id]
    done: dict[str, set[str]] = {}
    for account in accounts:
        for ident, places in (account.get("done") or {}).items():
            done.setdefault(ident, set()).update(places)
    ended = [account["outstanding"] for account in accounts if "outstanding" in account]
    return {"done": done, "kept": [text for account in accounts for text in account.get("kept") or []], "outstanding": ended[-1] if ended else None,
            "finished": bool(accounts) and accounts[-1].get("outstanding") == []}


def _unaccounted(log: list[dict], target_id: str) -> bool:
    """A revocation of this ruling was begun by the code before 106.3, which wrote no account: what it had done is not known."""
    begun = [r for r in log if r.get("revokes") == target_id]
    return bool(begun) and _progress(log, target_id)["outstanding"] is None and not any(r.get("by_place") for r in begun)


def _fallen_before(log: list[dict], ruling: str, target_id: str) -> tuple[set[str], bool]:
    """(the places a revocation other than `target_id`'s already took this ruling out of, whether one may have done so unrecorded). What is accepted there
    now was accepted since, by a person, and is not this ruling's."""
    others = {r["revokes"] for r in log if r.get("revokes") not in (None, target_id) and ruling in _derived_closure(log, r["revokes"])}
    return {place for other in others for place in _progress(log, other)["done"].get(ruling, ())}, any(_unaccounted(log, other) for other in others)


def _change(workspace: Path, step):
    """`step()`, with a failure that names the baseline and what to do."""
    try:
        return step()
    except (OSError, ValueError) as exc:
        raise ValueError(f"{mod_baseline_path(workspace / 'working')} cannot be changed ({exc}); mend it, then run this again") from exc


def _one_mod(queue: Path, mod: str, ruling: dict, held: dict[str, str], renamed: dict[str, str], unsure: bool) -> list[str]:
    """`_take_back` for the workspace a ruling named, or ValueError saying why it was not reached and what to do."""
    workspace = queue / renamed.get(mod, mod)
    if not (workspace / "working").is_dir():
        raise ValueError(f"no workspace {workspace.name} in {queue}; if it was renamed, run this again with --renamed \"{mod}=<its name now>\"")
    return _change(workspace, lambda: _take_back(workspace, ruling["keys"][mod], ruling["reason"], held, unsure))[1]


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


def _undo(queue: Path, log: list[dict], ruling: dict, renamed: dict[str, str], unsure: bool, finished: set[str], record) -> tuple[list[dict], list[str]]:
    """Undo one ruling wherever `finished` does not name yet, and `record` each place done; (what was not reached, what stays)."""
    bad = invalid_ids(log)

    def in_mod(mod: str) -> list[str]:
        return _one_mod(queue, mod, ruling, _still_held(log, bad, mod, renamed.get(mod, mod)), renamed, unsure)

    steps: dict[str, Callable[[], list[str]]] = {mod: partial(in_mod, mod) for mod in ruling["keys"]}
    if ruling["ruling"] == "approve-fixer":
        steps[POLICY_FILE] = lambda: _drop_approval(queue, log, bad, ruling, unsure)
    outstanding, kept = [], []
    for place, step in steps.items():
        if place in finished:
            continue
        try:
            stays = step()
        except (OSError, ValueError) as exc:
            why = f"{queue / POLICY_FILE} cannot be changed ({exc}); mend it, then run this again" if place == POLICY_FILE else str(exc)
            outstanding.append({"ruling": ruling["id"], "mod": place, "why": why})
            continue
        record({"done": {ruling["id"]: [place]}, **({"kept": stays} if stays else {})})
        kept += stays
    return outstanding, kept


def _clean_copies(queue: Path, log: list[dict], target_id: str, affected: list[dict], names: list[str]) -> tuple[dict[str, int], list[dict], list[str]]:
    """Take every revoked key out of the workspaces a person named with --also; ({name: keys taken out}, what was not reached, what stays)."""
    revoked = _revoked_keys(affected)
    cleaned, outstanding, kept = {}, [], []
    for name in names:
        workspace = queue / name
        try:
            cleaned[name], stays = _change(workspace, lambda w=workspace, n=name: _take_back(w, list(revoked), "", _held_in_copy(log, n, revoked), False))
            kept += stays
        except ValueError as exc:
            outstanding.append({"ruling": target_id, "mod": name, "why": str(exc), "also": True})
    return cleaned, outstanding, kept


def _check_names(queue: Path, affected: list[dict], done: dict[str, set[str]], renamed: dict[str, str], also: list[str]) -> None:
    """Refuse a --renamed or --also that would leave an acceptance behind or reach nothing, before anything is written."""
    for option, name in [*((f"--renamed {old}={new}", new) for old, new in renamed.items()), *((f"--also {name}", name) for name in also)]:
        if Path(name).name != name or not (queue / name / "working").is_dir():
            raise ValueError(f"{option}: {queue / name} is not a workspace.")
    for old, new in renamed.items():
        naming = [ruling["id"] for ruling in affected if old in ruling["keys"]]
        if not naming:
            known = ", ".join(sorted({mod for ruling in affected for mod in ruling["keys"]})) or "none"
            raise ValueError(f"--renamed {old}={new}: no ruling this revokes recorded an acceptance in {old} (recorded: {known}). To clean {new} anyway: --also \"{new}\".")
        if (queue / old / "working").is_dir():
            raise ValueError(f"--renamed {old}={new}: {old} still exists in {queue} and would keep the acceptance. Leave --renamed out, and add --also \"{new}\" to clean the copy too.")
        if all(old in done.get(ident, ()) for ident in naming):
            raise ValueError(f"--renamed {old}={new}: an earlier run did {old} already. To clean {new} too: --also \"{new}\".")


def _start(queue: Path, target_id: str, reason: str, today: str, renamed: dict[str, str], also: list[str]) -> tuple[list[dict], list[dict], dict, bool]:
    """(the log with the revocation in it, the rulings it affects, what earlier runs recorded, whether one may have changed mods unrecorded)."""
    log, unreadable = read_records(queue / RULINGS_FILE)
    if not any(r.get("id") == target_id and r.get("ruling") for r in log):
        lost = f" ({unreadable} line(s) of it cannot be read; it may be one of them)" if unreadable else ""
        raise ValueError(f"no ruling with id {target_id} in {RULINGS_FILE}{lost}.")
    affected, earlier = _affected(log, target_id), _progress(log, target_id)
    _check_names(queue, affected, earlier["done"], renamed, also)
    begun = [r for r in log if r.get("revokes") == target_id]
    if not begun:
        entry = {"date": today, "revokes": target_id, "reason": reason, "by_place": True}  # by_place: each place done gets its own line
        append_record(queue / RULINGS_FILE, entry)
        return [*log, entry], affected, {**earlier, "resumed": False}, False
    if earlier["finished"] and not also:
        raise ValueError(f"ruling {target_id} is already invalid: it was revoked, and nothing is outstanding. A copy it does not name is cleaned with --also NAME.")
    return log, affected, {**earlier, "resumed": True}, _unaccounted(log, target_id)


def revoke_ruling(queue: Path, target_id: str, reason: str, today: str | None = None, renamed: dict[str, str] | None = None,
                  also: list[str] | None = None) -> dict:
    """Withdraw one ruling. Every standing application derived from it (transitively) falls with it, and the accepted-finding
    keys any of them put into mod baselines are taken back out, unless another ruling that still stands accepts the key too; a
    revoked fixer approval leaves AUTOMATION_POLICY.json.

    `renamed`: {old workspace name: new}. `also`: workspaces no ruling names (copies) to take the keys out of; this works on a
    finished revocation too. Returns `{"revoked", "invalidated", "resumed", "outstanding": [{"ruling", "mod", "why"}], "kept",
    "not_recorded", "also_cleaned": {name: keys}, "also_accepted_in": [{"place", "archive", "copy", "other_reasons"}], "finished"}`; run again
    while something is outstanding, it goes on with that. `finished` is false too while a copy that no ruling names holds a key."""
    queue, renamed, today = Path(queue), dict(renamed or {}), today or date.today().isoformat()
    if not reason.strip():
        raise ValueError("a revocation needs a reason.")
    log, affected, earlier, unsure = _start(queue, target_id, reason, today, renamed, list(also or []))

    def record(account: dict) -> None:
        append_record(queue / RULINGS_FILE, {"date": today, "revocation_of": target_id, **account})

    outstanding: list[dict] = []
    kept, not_recorded = list(earlier["kept"]), []
    for ruling in affected:
        before, unclear = _fallen_before(log, ruling["id"], target_id)
        missed, stays = _undo(queue, log, ruling, renamed, unsure or unclear, earlier["done"].get(ruling["id"], set()) | before, record)
        outstanding, kept = [*outstanding, *missed], [*kept, *stays]
        if ruling["ruling"] == "accept":
            not_recorded += [f"ruling {ruling['id']} does not say which findings it accepted in {mod}" for mod in sorted(ruling["mods"] - set(ruling["keys"]))]
    left = [item["mod"] for item in earlier["outstanding"] or [] if item.get("also") and (queue / item["mod"] / "working").is_dir()]
    copies = sorted({*left, *(also or [])})
    cleaned, missed, stays = _clean_copies(queue, log, target_id, affected, copies)
    outstanding, kept = [*outstanding, *missed], list(dict.fromkeys([*kept, *stays]))
    record({"outstanding": outstanding})
    elsewhere = _held_elsewhere(queue, log, affected, {*renamed.values(), *copies})
    return {"revoked": target_id, "invalidated": [r["id"] for r in affected], "resumed": earlier["resumed"], "outstanding": outstanding, "kept": kept,
            "not_recorded": not_recorded, "also_cleaned": cleaned, "also_accepted_in": elsewhere,
            "finished": not outstanding and all(place["archive"] or not place["copy"] for place in elsewhere)}


def _elsewhere_text(place: dict) -> str:
    why = f"for another reason ({'; '.join(place['other_reasons'])})" if place["other_reasons"] else "with this ruling's reason"
    if place["archive"]:
        return f"  The same finding is accepted {why} in the archive {place['place']}; archives are not changed."
    return (f"  The same finding is accepted {why} in {place['place']}, a copy of the mod that the ruling does not name; it was not changed. To clean it "
            f"too, run this again with --also \"{place['place']}\".")


def _others_text(places: list[dict]) -> list[str]:
    """One line for all the mods that accept the same finding themselves."""
    if not places:
        return []
    names = [Path(place["place"]).name for place in places]
    return [f"  {len(names)} other mod(s) or archive(s) have an acceptance of their own of the same finding, which stays: {', '.join(names[:5])}{', ...' if len(names) > 5 else ''}."]


def revocation_text(result: dict) -> str:
    """What `escalation revoke` prints: what fell, and by name everything that still holds the acceptance."""
    lines = [f"Revoked {result['revoked']}{' (continued)' if result['resumed'] else ''}; invalidated: {', '.join(result['invalidated'])}."]
    lines += [f"  Not recorded: {text}; look for it in that mod's baseline yourself." for text in result["not_recorded"]]
    lines += [f"  Taken out of {name}: {count} accepted finding(s)." for name, count in result["also_cleaned"].items()]
    lines += [f"  {text}." for text in result["kept"]]
    lines += [f"  STILL ACCEPTED, {item['mod']}: {item['why']}." for item in result["outstanding"]]
    lines += [_elsewhere_text(place) for place in result["also_accepted_in"] if place["copy"]]
    lines += _others_text([place for place in result["also_accepted_in"] if not place["copy"]])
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

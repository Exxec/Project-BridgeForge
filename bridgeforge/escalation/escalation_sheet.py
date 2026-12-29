"""`bridgeforge escalation sheet`: one CSV that answers every open decision across a queue (ROADMAP item 73, C1, revised by R4).

`escalation queue` says which findings block the ESCALATED mods; this turns the decision-tier ones into rows to answer.
Open decision findings are grouped by (finding id, question shape): the finding's explanation with ids, paths and
numbers replaced by placeholders. The grouping is presentation only. Each row carries the earlier answers
(`escalation_precedent`); when three or more agree, `answer` and `reason` are *suggested* (`prefilled=yes`).

What `--apply` does (owner decision 2, 2026-10-14, with the R4 limits):
- A row the owner answered is applied. A pre-filled row counts as answered only when the owner edited it or wrote
  `confirm=yes`: an untouched suggestion is not an approval. `skip` leaves the row, and every mod in it, open.
- A row with no answer (or an untouched suggestion) is applied to a mod only when that mod is *eligible for a standing
  ruling* (`escalation_precedent.standing_eligibility`): three other mods were ruled on the same versioned predicate with
  the same operation and intent, nothing valid conflicts, the evidence is complete, and the finding is not person-only.
  Each such application logs the source ruling ids and predicate hash with "standing approval from N prior rulings".
- An `accept` reaches a mod only while its question is the one the sheet was written for: `asked` holds, for each mod, a digest of the
  findings (every evidence item, classification and text) and of the files and folders they name. A question that changed since, or that a sheet
  without `asked` cannot vouch for, is refused by name, and the other mods of the row are still answered (ROADMAP-3 106.3 C4).
  Whatever part of an answer was not used is listed in `unused`, never counted as applied (C10).
- The owner's `intent` column makes an explicit `accept` reusable later; without it the ruling is precedent only.
Rows of findings the target build introduces or changes come first; `previous_build` says per mod whether the previous build
already had the finding and `check_newer` names a check newer than the mod's last live validation (ROADMAP-3 95.2).
Applying calls `escalation_queue.rule`, the one mechanism for rulings. Writes only the sheet, and on apply what `rule` writes.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
from pathlib import Path

from bridgeforge.baseline import finding_dict_baseline_key, is_accepted, mod_baseline_keys
from bridgeforge.file_hash import file_hashes, sha256_file_or_none
from bridgeforge.previous_build import GROUP_ORDER, TARGET, UNKNOWN, group_of, newer_text, phrase
from bridgeforge.escalation.escalation_precedent import precedents, question_predicate, question_shape, standing_answer, standing_eligibility
from bridgeforge.progress import Checkpoint, report
from bridgeforge.report_status import is_closed
from bridgeforge.safeio import atomic_write_text

SCHEMA_VERSION = 4  # 3: the previous-build columns (95.2); 4: `asked` (106.3)
CHECKPOINT_FILE = "ESCALATION_SHEET.partial.jsonl"
COLUMNS = ("group", "finding", "shape", "mods", "precedent_count", "precedent_answer", "precedent_reason", "prefilled",
           "standing_mods", "previous_build", "check_newer", "answer", "reason", "intent", "confirm", "asked", "queue")
ANSWERS = ("accept", "approve-fixer", "skip")
MODS_SEPARATOR = ";"
_KEPT_FIELDS = ("id", "classification", "category", "evidence")


# The machine's own path to a starsector-core, the one part of a finding that differs between machines asking the same question.
_CORE_FOLDER = re.compile(r"(?:(?<![A-Za-z])[A-Za-z]:|(?<![\w.)\\/-]))[\\/][^|:\"'`]*?[\\/]starsector-core(?=[\\/]|$)", re.IGNORECASE)


class SheetError(ValueError):
    pass


def _status(workspace: Path) -> str | None:
    try:
        data = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("status") if isinstance(data, dict) else None


def _packets(workspace: Path) -> list[dict]:
    found = []
    for path in sorted((workspace / "reports" / "escalations").glob("*--*.json")):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return found


def _content(working: Path, name: str) -> str | dict[str, str] | None:
    """The hash of a file a finding names, or of every file in a folder it names; `reports/` holds our own records, not the mod."""
    path = working / name
    if not path.is_dir():
        return sha256_file_or_none(path)
    inside = path.relative_to(working).as_posix()
    return {file: digest for file, digest in file_hashes(path).items() if not (inside == "." and file.startswith("reports/"))}


def _digest(working: Path, findings: list[dict]) -> str:
    """What one mod was asked: its findings as written (only the machine's path to a starsector-core is left out), and the content of
    the files and folders they name as they are now.

    It cannot show what a finding does not say. Many checks list only the first items (25, say): a change in an item after those is
    seen only when the total they print changes too, or when the file or folder the finding names does."""
    def text(value: object) -> str:
        return _CORE_FOLDER.sub("starsector-core", str(value or ""))

    asked = sorted([str(f.get("id")), str(f.get("file") or ""), str(f.get("classification") or ""), [text(e) for e in f.get("evidence") or []],
                    text(f.get("explanation"))] for f in findings)
    files = sorted({str(f["file"]).split("!", 1)[0] for f in findings if f.get("file")})
    content = [[name, _content(working, name)] for name in files]
    return hashlib.sha256(json.dumps([asked, content], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _open_decisions(workspace: Path, every_question: bool = False) -> list[dict]:
    """The workspace's open decision findings as `{finding, shape, tier, findings}`; accepted ones are left out. With
    `every_question` (`revive-batch`, 95.3): the findings of every packet a person must answer (kind `owner`), whatever their
    tier, also when only fixer approvals are left (FIXES_PENDING)."""
    status = _status(workspace)
    if status != "ESCALATED" and not (every_question and status == "FIXES_PENDING"):
        return []
    accepted = mod_baseline_keys(workspace / "working")
    found: dict[tuple[str, str], dict] = {}
    full: dict[tuple[str, str], list[dict]] = {}
    for packet in _packets(workspace):
        if packet.get("tier") != "decision" and not (every_question and packet.get("kind") == "owner"):
            continue
        for finding in packet.get("findings") or []:
            if is_accepted(finding, accepted):
                continue
            shape = question_shape(finding.get("explanation") or "")
            entry = found.setdefault((finding["id"], shape), {"finding": finding["id"], "shape": shape, "tier": packet.get("tier"), "findings": [], "previous": [], "check_newer": []})
            entry["findings"].append({k: finding.get(k) for k in ((*_KEPT_FIELDS, "file") if every_question else _KEPT_FIELDS)})
            full.setdefault((finding["id"], shape), []).append(finding)
            info, key = packet.get("previous_build") or {}, finding_dict_baseline_key(finding)  # 95.2; kept apart from the findings
            entry["previous"].append([(info.get("statuses") or {}).get(key, UNKNOWN), info.get("build"), info.get("target_build")])
            if key in (info.get("check_newer") or {}):
                entry["check_newer"].append(info["check_newer"][key])
    for question, findings in full.items():
        found[question].update(keys=sorted({finding_dict_baseline_key(f) for f in findings}), asked=_digest(workspace / "working", findings))
    return list(found.values())


def build_sheet(queue: Path, quiet: bool = False, only_mods: set[str] | None = None) -> list[dict]:
    """`only_mods` (`revive-batch`): these mods' rows only, with every question a person must answer."""
    queue = Path(queue).expanduser().resolve()
    workspaces = sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_")
                        and (p / "reports" / "revive" / "REVIVE.json").is_file() and not is_closed(p)
                        and (only_mods is None or p.name in only_mods))
    header = {"every_question": only_mods is not None, "schema_version": SCHEMA_VERSION, "queue": str(queue), "workspaces": [w.name for w in workspaces],
              "revive_mtimes": {w.name: (w / "reports" / "revive" / "REVIVE.json").stat().st_mtime for w in workspaces}}
    groups: dict[tuple[str, str], dict[str, list[dict]]] = {}
    previous: dict[tuple[str, str], dict[str, dict]] = {}
    with Checkpoint(queue / CHECKPOINT_FILE, header) as checkpoint:
        for number, workspace in enumerate(workspaces, 1):
            started = time.perf_counter()
            cached = checkpoint.get(workspace.name)
            record = cached if cached is not None else {"decisions": _open_decisions(workspace, only_mods is not None)}
            if cached is None:
                checkpoint.add(workspace.name, record)
            if not quiet:
                report(number, len(workspaces), workspace.name, f"{len(record['decisions'])} decision(s)", None if cached is not None else time.perf_counter() - started)
            for item in record["decisions"]:
                groups.setdefault((item["finding"], item["shape"]), {})[workspace.name] = item["findings"]
                previous.setdefault((item["finding"], item["shape"]), {})[workspace.name] = item
        checkpoint.finish()
    rows = []
    rank = {key: GROUP_ORDER.index(_row_group(by_mod)) for key, by_mod in previous.items()}
    for number, ((finding, shape), by_mod) in enumerate(sorted(groups.items(), key=lambda kv: (rank[kv[0]], -len(kv[1]), kv[0])), 1):
        mods = sorted(by_mod)
        # A mod's own earlier baseline reasons are not precedent for its own open question.
        earlier = [p for p in precedents(queue, finding) if not (p["mods"] and set(p["mods"]) <= set(mods))]
        suggestion = standing_answer(earlier)
        reasons = [p["reason"] for p in earlier if p["reason"]]
        standing = [m for m in mods if standing_eligibility(queue, by_mod[m], m)["eligible"]]
        rows.append({"group": f"G{number:03d}", "finding": finding, "shape": shape, "mods": MODS_SEPARATOR.join(mods),
                     "precedent_count": len(earlier),
                     "precedent_answer": suggestion["answer"] if suggestion else (earlier[0]["answer"] if earlier else ""),
                     "precedent_reason": suggestion["reason"] if suggestion else (reasons[0] if reasons else ""),
                     "prefilled": "yes" if suggestion else "no", "standing_mods": MODS_SEPARATOR.join(standing),
                     "previous_build": MODS_SEPARATOR.join(f"{m}: {_mod_phrase(previous[(finding, shape)][m])}" for m in mods),
                     "check_newer": MODS_SEPARATOR.join(f"{m}: {newer_text(e)}" for m in mods for e in previous[(finding, shape)][m].get("check_newer") or []),
                     "answer": suggestion["answer"] if suggestion else "", "reason": suggestion["reason"] if suggestion else "",
                     "intent": "", "confirm": "", "asked": MODS_SEPARATOR.join(f"{m}={previous[(finding, shape)][m]['asked']}" for m in mods), "queue": str(queue)})
    return rows


def _statuses(item: dict) -> list[str]:
    return [status for status, _, _ in item.get("previous") or []] or [UNKNOWN]


def _mod_phrase(item: dict) -> str:
    """One mod's answer: the target build's own finding wins over pre-existing, and UNKNOWN is never read as pre-existing."""
    entries = item.get("previous") or [[UNKNOWN, None, None]]
    group = group_of(_statuses(item))
    chosen = next((e for e in entries if group != TARGET or e[0] not in ("PRE_EXISTING", UNKNOWN)), entries[0])
    status = chosen[0] if group == TARGET else ("PRE_EXISTING" if group == "PRE_EXISTING" else UNKNOWN)
    return phrase(status, chosen[1], chosen[2])


def _row_group(by_mod: dict[str, dict]) -> str:
    return group_of([s for item in by_mod.values() for s in _statuses(item)])


def write_sheet(queue: Path, destination: Path, quiet: bool = False) -> dict:
    rows = build_sheet(queue, quiet=quiet)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    atomic_write_text(destination, buffer.getvalue(), newline="")
    return {"sheet": str(destination), "rows": len(rows), "prefilled": sum(1 for r in rows if r["prefilled"] == "yes"),
            "standing": sum(len(r["standing_mods"].split(MODS_SEPARATOR)) for r in rows if r["standing_mods"]),
            "mods": len({m for r in rows for m in r["mods"].split(MODS_SEPARATOR)})}


def read_sheet(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for column in ("group", "finding", "mods", "answer", "reason"):
        if rows and column not in rows[0]:
            raise SheetError(f"{path} has no '{column}' column; write the sheet with `escalation sheet QUEUE --write`.")
    return rows


def _explicit_answer(row: dict) -> tuple[str, str]:
    """(answer, reason) the owner gave, or ("", "") when the row is blank or still the untouched suggestion."""
    answer, reason = (row.get("answer") or "").strip(), (row.get("reason") or "").strip()
    if not answer:
        return "", ""
    untouched = (row.get("prefilled") == "yes" and answer == row.get("precedent_answer", "")
                 and reason == (row.get("precedent_reason") or "").strip())
    if untouched and (row.get("confirm") or "").strip().lower() != "yes":
        return "", ""
    return answer, reason


def _question(queue: Path, mod: str, finding: str, shape: str) -> dict | None:
    """This mod's open question for the row, as it is now."""
    return next((item for item in _open_decisions(queue / mod) if item["finding"] == finding and item["shape"] == shape), None)


def _is_accepted(workspace: Path, finding: str, shape: str) -> bool:
    """Whether the mod has findings of this question and its baseline covers every one of them."""
    accepted = mod_baseline_keys(workspace / "working")
    asked = [f for packet in _packets(workspace) for f in packet.get("findings") or []
             if f.get("id") == finding and question_shape(f.get("explanation") or "") == shape]
    return bool(asked) and all(is_accepted(f, accepted) for f in asked)


def _gone(queue: Path, mod: str) -> str | None:
    """Why no answer may reach this mod any more, or None. Asked for an owner's answer and for a standing ruling alike."""
    if not (queue / mod / "working").is_dir():
        return f"no workspace {mod} in {queue} (renamed or archived?)"
    return f"{mod} was closed or live-validated since the sheet was written" if is_closed(queue / mod) else None


def _why_unused(queue: Path, mod: str, row: dict, question: dict | None, asked: dict[str, str]) -> str | None:
    """Why this mod's answer cannot be used, or None. Every reason says what to do next."""
    again = "write a new sheet and answer it there"
    if gone := _gone(queue, mod):
        return gone
    if question is None:
        status = _status(queue / mod)
        return (f"{mod} has no open {row['finding']} question like this one any more (its last revive ended {status}); nothing to accept"
                if status else f"{mod} has no readable reports/revive/REVIVE.json; revive it, then {again}")
    if mod not in asked:
        return f"{mod}: the sheet does not say which {row['finding']} finding it asked about, so the answer may be for another one; {again}"
    if asked[mod] != question["asked"]:
        shown = "; ".join(sorted({", ".join([*([f["file"]] if f.get("file") else []), *map(str, (f.get("evidence") or [])[:3])]) for f in question["findings"]})[:3])
        return f"{mod}: its {row['finding']} finding, or a file it names, changed since the sheet was written (now: {shown}); {again}"
    return None


def _apply_accept(queue: Path, row: dict, reason: str, today: str | None, rule, outcome: dict) -> None:
    """Accept the row's finding in each mod whose question is still the one asked; everything else goes to `unused` or `already`."""
    shape, intent, group = row.get("shape") or "", (row.get("intent") or "").strip(), row["group"]
    asked = {mod: digest for mod, _, digest in (item.rpartition("=") for item in (row.get("asked") or "").split(MODS_SEPARATOR)) if mod}
    usable: dict[str, tuple[dict | None, dict[str, list[str]]]] = {}
    for mod in dict.fromkeys(m.strip() for m in row["mods"].split(MODS_SEPARATOR) if m.strip()):
        try:
            question = _question(queue, mod, row["finding"], shape)
        except OSError as exc:
            outcome["unused"].append({"group": group, "mod": mod, "why": f"{mod}: a file its question names cannot be read ({exc}); close what holds it, then apply this sheet again"})
            continue
        if question is None and _is_accepted(queue / mod, row["finding"], shape):
            outcome["already"].append({"group": group, "mod": mod})
        elif (why := _why_unused(queue, mod, row, question, asked)) is not None or question is None:
            outcome["unused"].append({"group": group, "mod": mod, "why": why})
        else:
            # No intent: still recorded and applied, but never a standing source, so one ruling serves every mod.
            predicate = question_predicate(question["findings"]) if intent else None
            usable.setdefault(json.dumps(predicate, sort_keys=True), (predicate, {}))[1][mod] = question["keys"]
    for predicate, keys in usable.values():
        entry = _ruled(outcome, row, lambda keys=keys, predicate=predicate: rule(
            queue, row["finding"], accept=True, reason=reason, today=today, only_mods=set(keys), shape=row.get("shape"), only_keys=keys,
            **({"predicate": predicate, "intent": intent} if intent else {})))
        if entry is None:
            continue
        outcome["unused"] += [{"group": group, "mod": mod, "why": f"{mod} was changed while the sheet was applied; write a new sheet"}
                              for mod in keys if mod not in entry["mods"]]


def _ruled(outcome: dict, row: dict, give) -> dict | None:
    """The ruling `give()` recorded, listed as applied; None when it failed, with the error and the mods that hold the key all the same."""
    from bridgeforge.escalation.escalation_queue import RulingIncomplete

    try:
        entry = give()
    except (ValueError, OSError) as exc:
        outcome["errors"].append({"group": row["group"], "error": str(exc)})
        if isinstance(exc, RulingIncomplete) and exc.accepted:
            outcome["applied"].append(_applied(row, {**exc.entry, "mods": exc.accepted}))
        return None
    outcome["applied"].append(_applied(row, entry))
    return entry


def _applied(row: dict, entry: dict) -> dict:
    return {"group": row["group"], "finding": row["finding"], "ruling": entry["ruling"], "mods": entry["mods"], "standing": entry.get("derived_from")}


def _apply_standing(queue: Path, row: dict, today: str | None, rule, outcome: dict) -> None:
    before = len(outcome["applied"])
    for mod in [m for m in (row.get("standing_mods") or "").split(MODS_SEPARATOR) if m]:
        if gone := _gone(queue, mod):
            outcome["standing_refused"].append({"group": row["group"], "mod": mod, "reasons": [gone]})
            continue
        question = _question(queue, mod, row["finding"], row.get("shape") or "")
        if question is None and _is_accepted(queue / mod, row["finding"], row.get("shape") or ""):
            outcome["already"].append({"group": row["group"], "mod": mod})
            continue
        verdict = standing_eligibility(queue, question["findings"], mod, today=today) if question else None
        if verdict is None or not verdict["eligible"]:
            outcome["standing_refused"].append({"group": row["group"], "mod": mod, "reasons": verdict["reasons"] if verdict else [f"{mod} has no open finding like this one"]})
            continue
        reason = (f"{verdict['reason']} (standing approval from {len(verdict['sources'])} prior rulings: {', '.join(verdict['sources'])}; "
                  f"predicate {verdict['predicate_hash']})")
        _ruled(outcome, row, lambda mod=mod, question=question, verdict=verdict, reason=reason: rule(
            queue, row["finding"], accept=True, today=today, only_mods={mod}, shape=row.get("shape"), only_keys={mod: question["keys"]},
            reason=reason, predicate=verdict["predicate"], intent=verdict["intent"], derived_from=verdict["sources"]))
    if len(outcome["applied"]) == before:
        outcome["skipped"].append(row["group"])


def apply_sheet(sheet: Path, queue: Path | None = None, today: str | None = None) -> dict:
    """Apply the explicitly answered rows, then standing rulings for mods the owner left open (see the module docstring). `unused`
    names each mod an answer did not reach, with the reason; `already` the mods where the finding is accepted already."""
    from bridgeforge.escalation.escalation_queue import rule

    outcome: dict[str, list] = {"applied": [], "skipped": [], "errors": [], "standing_refused": [], "unused": [], "already": []}
    for row in read_sheet(sheet):
        target = Path(queue or row.get("queue") or "")
        answer, reason = _explicit_answer(row)
        try:
            if not target.is_dir():
                raise ValueError(f"queue folder '{target}' not found; pass it explicitly")
            if answer and answer not in ANSWERS:
                raise ValueError(f"answer '{answer}' is not one of {', '.join(ANSWERS)}")
            if answer == "accept" and not reason:
                raise ValueError("`accept` needs a reason")
            if answer == "accept":
                _apply_accept(target, row, reason, today, rule, outcome)
            elif answer == "approve-fixer":
                _ruled(outcome, row, lambda t=target, r=row, why=reason: rule(t, r["finding"], approve_fixer=True, reason=why, today=today))
            elif answer == "skip":
                outcome["skipped"].append(row["group"])
            else:
                _apply_standing(target, row, today, rule, outcome)
        except (ValueError, OSError) as exc:
            outcome["errors"].append({"group": row["group"], "error": str(exc)})
    return {"sheet": str(sheet), **outcome}


def applied_text(result: dict) -> str:
    """What `sheet --apply` prints: what was applied, and by name every part of an answer that was not."""
    lines = [f"Applied {len(result['applied'])} answer(s), left open {len(result['skipped'])}, {len(result['errors'])} error(s), "
             f"{len(result['unused'])} mod(s) an answer did not reach."]
    lines += [f"  {item['group']}: {item['error']}" for item in result["errors"]]
    lines += [f"  {item['group']} NOT USED, {item['why']}" for item in result["unused"]]
    lines += [f"  {item['group']} left open, no standing ruling: {'; '.join(item['reasons'])}" for item in result["standing_refused"]]
    lines += [f"  {item['group']}: accepted already in {item['mod']}" for item in result["already"]]
    return "\n".join(lines)

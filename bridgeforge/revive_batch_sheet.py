"""The decision sheet of `revive-batch` (ROADMAP-3 95.3): the questions, the CSV a person fills in, and the check of the answers.

The batch record (`<sheet>.batch.json`) holds the questions as they were asked: the finding, the mods, and each mod's exact finding
keys. The CSV carries only answers back: `group`, `mods`, `answer` and `reason` are read. A row may be split to answer its mods
differently: each copy keeps the group and names its share of the mods. Whatever does not fit exactly is a problem, never a guess, and
with any problem nothing is applied (`check_answers`).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import secrets
from pathlib import Path

from .baseline import finding_dict_baseline_key, mod_baseline_keys
from .escalation.escalation_sheet import _open_decisions, build_sheet, MODS_SEPARATOR
from .report_status import is_closed
from .safeio import atomic_write_text

FIX, ACCEPT, SKIP = "fix", "accept", "skip"
COLUMNS = ("group", "finding", "mods", "question", "files", "can_answer", "fix_changes", "answer", "reason", "previous_build",
           "check_newer", "earlier_answer", "earlier_reason")
READ_COLUMNS = ("group", "finding", "mods", "answer", "reason")
SHOWN_FILES = 4
STALE = "clear its answers to finish the others: `finish` then asks about it again"


class SheetError(ValueError):
    pass


def mod_state(workspace: Path) -> dict[str, str]:
    """What a mod's questions rest on: `packets` (its last revive and the packets from it) and `working` (its files, reports aside)."""
    from .scan.scan_registry import _excluded, _hash_tree

    packets = hashlib.sha256()
    for path in [workspace / "reports" / "revive" / "REVIVE.json", *sorted((workspace / "reports" / "escalations").glob("*--*.json"))]:
        packets.update(path.name.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    unread: list[str] = []
    working = _hash_tree(workspace / "working", unread, skip=_excluded)
    if unread:
        raise OSError(f"{workspace.name}: {len(unread)} file(s) of the working copy cannot be read ({unread[0]})")
    return {"packets": packets.hexdigest(), "working": working}


def _shown(names: list[str]) -> str:
    return ", ".join(names[:SHOWN_FILES]) + (f" and {len(names) - SHOWN_FILES} more" if len(names) > SHOWN_FILES else "")


def _waiting_fixers(workspace: Path) -> dict[str, list[str]]:
    """{finding: files} of the automatic fixers whose plan waits for a yes, as revive worked them out. A fix revive holds back (a
    version stamp before a relink) or refused has no such plan, so it is not offered."""
    waiting: dict[str, list[str]] = {}
    for path in sorted((workspace / "reports" / "escalations").glob("*--*.json")):
        packet = json.loads(path.read_text(encoding="utf-8"))
        fixer = packet.get("fixer") or {}
        if packet.get("kind") == "owner" and packet.get("tier") == "auto" and fixer.get("state") == "AWAITING_APPROVAL" and fixer.get("files"):
            waiting[packet["finding"]] = [str(name) for name in fixer["files"]]
    return waiting


def _fix_text(finding: str, tier: str | None, waiting: dict[str, list[str]], found_in: set[str], preview) -> tuple[bool, str]:
    """(whether `fix` can be answered for this mod, what it changes or why it cannot run). `found_in`: the files the finding names. A
    packet keeps one plan of a fixer that runs once per file, so both are listed (review 2026-12-23)."""
    from .fixers import SUPPORTED_FINDINGS

    files, why = sorted({*waiting[finding], *found_in}) if finding in waiting else [], ""
    if tier == "input" and finding in SUPPORTED_FINDINGS:
        files, reasons = preview()
        why = f"cannot run: {reasons[0]}" if reasons else ""
    said = [f"changes {len(files)} file(s), {_shown(files)}"] if files else []
    return bool(files), ", but ".join([*said, *([why] if why else [])])


def build_questions(queue: Path, mods: set[str], preview) -> list[dict]:
    """The open questions of `mods`. `preview(mod, finding, findings)` gives an input-tier fixer's (files, reasons it cannot run)."""
    opened = {mod: {(d["finding"], d["shape"]): d for d in _open_decisions(queue / mod, every_question=True)} for mod in mods}
    waiting = {mod: _waiting_fixers(queue / mod) for mod in mods}
    # Groups are unique across sheets: an old row cannot answer a new question. The letter keeps Excel from reading one as a date.
    batch, questions = f"Q{secrets.token_hex(2)}", []
    for number, row in enumerate(build_sheet(queue, quiet=True, only_mods=mods), 1):
        finding, per_mod = row["finding"], {}
        for mod in [m for m in row["mods"].split(MODS_SEPARATOR) if m]:
            asked = opened[mod][(finding, row["shape"])]
            every = [f for (other, _), d in opened[mod].items() if other == finding for f in d["findings"]]
            can_fix, text = _fix_text(finding, asked.get("tier"), waiting[mod], {f["file"] for f in every if f.get("file")},
                                      lambda mod=mod, every=every: preview(mod, finding, every))
            per_mod[mod] = {"keys": sorted({finding_dict_baseline_key(f) for f in asked["findings"]}), "tier": asked.get("tier"),
                            "can_fix": can_fix, "fix": text, "files": sorted({f["file"] for f in asked["findings"] if f.get("file")})}
        questions.append({"group": f"{batch}-{number}", "finding": finding, "question": row["shape"], "mods": per_mod,
                          "can_answer": [*([FIX] if any(m["can_fix"] for m in per_mod.values()) else []), ACCEPT, SKIP],
                          "previous_build": row["previous_build"], "check_newer": row["check_newer"],
                          "earlier_answer": row["precedent_answer"], "earlier_reason": row["precedent_reason"]})
    return questions


def write_questions(questions: list[dict], sheet: Path) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for question in questions:
        mods = question["mods"]
        writer.writerow({**question, "mods": MODS_SEPARATOR.join(mods), "can_answer": MODS_SEPARATOR.join(question["can_answer"]),
                         "files": MODS_SEPARATOR.join(f"{m}: {_shown(d['files'])}" for m, d in mods.items() if d["files"]),
                         "fix_changes": MODS_SEPARATOR.join(f"{m}: {d['fix']}" for m, d in mods.items() if d["fix"]),
                         "answer": "", "reason": ""})
    atomic_write_text(sheet, buffer.getvalue(), newline="")


def read_answers(sheet: Path) -> list[dict]:
    """The sheet's rows. Excel's own forms are read too: a byte order mark, and `;` or a tab between the cells."""
    try:
        text = Path(sheet).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SheetError(f'{sheet} is not UTF-8; in Excel, save it as "CSV UTF-8"') from exc
    header = text.split("\n", 1)[0]
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=header.count))
    missing = [column for column in READ_COLUMNS if column not in (reader.fieldnames or [])]
    if missing:
        raise SheetError(f"{sheet} has no {', '.join(missing)} column; answers are read from {', '.join(READ_COLUMNS)}")
    return list(reader)


def _row_problem(row: dict, question: dict | None) -> str | None:
    if question is None:
        return "no such question on this sheet"
    if row.get(None):
        return "more cells than columns: put a text that holds the separator in quotes"
    if (row.get("finding") or "").strip() != question["finding"]:
        return f"this question is about {question['finding']}, not {(row.get('finding') or '').strip() or 'nothing'}"
    if not (row.get("mods") or "").strip():
        return "the row names no mod"
    return None


def _collect(rows: list[dict], by_group: dict[str, dict]) -> tuple[dict[str, dict[str, dict]], list[dict]]:
    """({group: {mod: answer}}, the problems): who answered what, whatever way the rows were split."""
    answers: dict[str, dict[str, dict]] = {}
    problems: list[dict] = []
    seen: dict[tuple[str, str], dict | None] = {}
    for row in rows:
        group = (row.get("group") or "").strip()
        question = by_group.get(group)
        problem = _row_problem(row, question)
        if question is None or problem:
            problems.append({"group": group or "?", "error": problem or "?"})
            continue
        answer = (row.get("answer") or "").strip()
        given = {"answer": answer, "reason": (row.get("reason") or "").strip()} if answer else None
        for mod in [m.strip() for m in row["mods"].split(MODS_SEPARATOR) if m.strip()]:
            if mod not in question["mods"]:
                problems.append({"group": group, "error": f"{mod} was not asked this question"})
            elif seen.get((group, mod), given) != given:
                problems.append({"group": group, "error": f"{mod} has two different answers"})
            elif given:
                answers.setdefault(group, {})[mod] = given
            seen[(group, mod)] = given
    return answers, problems


def _answered_otherwise(question: dict, mod: str, answer: str, questions: list[dict], answers: dict, same) -> list[str]:
    """The groups of this mod's other questions for which `same(question)` holds and the answer is not `answer`."""
    return [q["group"] for q in questions if q is not question and mod in q["mods"] and same(q)
            and (answers.get(q["group"], {}).get(mod) or {}).get("answer") != answer]


def _answer_problem(question: dict, mod: str, given: dict, questions: list[dict], answers: dict, queue: Path) -> str | None:
    finding, asked, answer = question["finding"], question["mods"][mod], given["answer"]
    if answer not in question["can_answer"]:
        return f"answer '{answer}' is not one of {', '.join(question['can_answer'])}"
    if answer == ACCEPT:
        if not given["reason"]:
            return f"{mod}: `accept` needs a reason"
        # The baseline knows a finding by its key alone, so two questions that share one are accepted together or not at all.
        shared = _answered_otherwise(question, mod, ACCEPT, questions, answers, lambda q: set(q["mods"][mod]["keys"]) & set(asked["keys"]))
        if shared:
            return f"{mod}: accepting this also accepts {', '.join(shared)}, which is not answered `accept` for it"
    if answer == FIX:
        if not asked["can_fix"]:
            return f"{mod}: the fixer {asked['fix'] or 'has nothing it can change'}"
        others = _answered_otherwise(question, mod, FIX, questions, answers, lambda q: q["finding"] == finding)
        if others:
            return f"{mod}: the fixer changes every `{finding}` finding of a mod, and {', '.join(others)} is not answered `fix` for it"
        if any(key.startswith(f"{finding}|") for key in mod_baseline_keys(queue / mod / "working")):
            return f"{mod}: an accepted `{finding}` finding would be changed too; run `bridgeforge fix` by hand"
    return None


def mod_problem(workspace: Path, asked: dict | None, *, begun: bool = False) -> str | None:
    """Why nothing may be applied to this mod any more, or None. `begun`: this batch had started on it, so its files may differ."""
    if is_closed(workspace):
        return f"{workspace.name} was closed or live-validated since the sheet was written; changing it is a versioned step"
    try:
        now = mod_state(workspace)
    except OSError as exc:
        return f"{workspace.name} cannot be read: {exc}"
    if asked is None or now["packets"] != asked["packets"]:
        return f"{workspace.name} was revived again since the sheet was written, so its questions may differ; {STALE}"
    if now["working"] != asked["working"] and not begun:
        return f"{workspace.name}'s working copy was changed since the sheet was written; {STALE}"
    return None


def check_answers(rows: list[dict], questions: list[dict], queue: Path, states: dict[str, dict]) -> tuple[dict[str, dict[str, dict]], list[dict]]:
    """({group: {mod: answer}}, the problems). With any problem nothing may be applied."""
    by_group = {question["group"]: question for question in questions}
    answers, problems = _collect(rows, by_group)
    for group, by_mod in answers.items():
        for mod, given in by_mod.items():
            if text := _answer_problem(by_group[group], mod, given, questions, answers, queue):
                problems.append({"group": group, "error": text})
    for mod in sorted({m for by_mod in answers.values() for m in by_mod}):
        if text := mod_problem(queue / mod, states.get(mod)):
            problems.append({"group": "-", "error": text})
    return answers, problems

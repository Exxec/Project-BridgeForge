"""The decision sheet of `revive-batch` (ROADMAP-3 95.3): the questions, the CSV a person fills in, and the check of the answers.

The batch record (`<sheet>.batch.json`) holds the questions as they were asked: finding, question shape, mods and each mod's finding
keys. The CSV carries only answers back: `group`, `mods`, `answer`, `reason`, `intent` and `confirm` are read, every other column is
for the reader, so deleting or editing one cannot widen an answer. A row may be split to answer its mods differently: each copy keeps
the group and names its share of the mods. `check_answers` finds every problem before anything is applied.
"""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from .baseline import finding_dict_baseline_key, mod_baseline_keys
from .escalation.escalation_sheet import _open_decisions, build_sheet, MODS_SEPARATOR
from .report_status import is_closed
from .safeio import atomic_write_text

FIX, ACCEPT, APPROVE, SKIP = "fix", "accept", "approve-fixer", "skip"
COLUMNS = ("group", "finding", "mods", "question", "files", "can_answer", "fix_changes", "answer", "reason", "intent", "confirm",
           "previous_build", "check_newer", "precedent_count", "precedent_answer", "precedent_reason", "prefilled", "standing_mods")
READ_COLUMNS = ("group", "mods", "answer", "reason")
KEPT_FROM_ROW = ("group", "finding", "shape", "previous_build", "check_newer", "precedent_count", "precedent_answer", "precedent_reason",
                 "prefilled", "standing_mods")
PERSON_ONLY = {"MANUAL", "UNKNOWN"}
FIXABLE_TIERS = ("auto", "input")
SHOWN_FILES = 4


class SheetError(ValueError):
    pass


def packets_digest(workspace: Path) -> str:
    """What the questions came from: the workspace's last revive and its packets. Another revive changes it."""
    digest = hashlib.sha256()
    for path in [workspace / "reports" / "revive" / "REVIVE.json", *sorted((workspace / "reports" / "escalations").glob("*--*.json"))]:
        digest.update(path.name.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _shown(names: list[str]) -> str:
    return ", ".join(names[:SHOWN_FILES]) + (f" and {len(names) - SHOWN_FILES} more" if len(names) > SHOWN_FILES else "")


def _question(row: dict, opened: dict[str, dict], preview) -> dict:
    """One row of `build_sheet` as the question the batch record keeps."""
    from .fixers import SUPPORTED_FINDINGS

    finding, names = row["finding"], [m for m in row["mods"].split(MODS_SEPARATOR) if m]
    details = {m: opened[m][(finding, row["shape"])] for m in names}
    tier = details[names[0]].get("tier")
    fixable = finding in SUPPORTED_FINDINGS and tier in FIXABLE_TIERS
    per_mod = {}
    for mod in names:
        findings = details[mod]["findings"]
        whole_mod = [f for (other, _), d in opened[mod].items() if other == finding for f in d["findings"]]
        can_fix, text = preview(mod, finding, whole_mod) if fixable else (False, "")
        per_mod[mod] = {"keys": sorted({finding_dict_baseline_key(f) for f in findings}), "can_fix": can_fix, "fix": text,
                        "files": sorted({f["file"] for f in findings if f.get("file")})}
    classes = {f.get("classification") for d in details.values() for f in d["findings"]}
    can_answer = [FIX] if any(m["can_fix"] for m in per_mod.values()) else []
    if fixable and tier == "auto" and not classes & PERSON_ONLY:  # a standing approval never covers a MANUAL or UNKNOWN finding
        can_answer.append(APPROVE)
    return {**{key: row[key] for key in KEPT_FROM_ROW}, "suggested": [row["answer"], row["reason"]], "mods": per_mod,
            "can_answer": [*can_answer, ACCEPT, SKIP]}


def build_questions(queue: Path, mods: set[str], preview) -> list[dict]:
    """The open questions of `mods`. `preview(mod, finding, findings)` gives (whether the fixer can run, what it would change or why
    it cannot)."""
    opened = {mod: {(d["finding"], d["shape"]): d for d in _open_decisions(queue / mod, every_question=True)} for mod in mods}
    return [_question(row, opened, preview) for row in build_sheet(queue, quiet=True, only_mods=mods)]


def write_questions(questions: list[dict], sheet: Path) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for question in questions:
        mods = question["mods"]
        writer.writerow({**question, "mods": MODS_SEPARATOR.join(mods), "question": question["shape"],
                         "can_answer": MODS_SEPARATOR.join(question["can_answer"]),
                         "files": MODS_SEPARATOR.join(f"{m}: {_shown(d['files'])}" for m, d in mods.items() if d["files"]),
                         "fix_changes": MODS_SEPARATOR.join(f"{m}: {d['fix']}" for m, d in mods.items() if d["fix"]),
                         "answer": question["suggested"][0], "reason": question["suggested"][1], "intent": "", "confirm": ""})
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


def _given(row: dict, question: dict) -> dict | None:
    """The answer a person gave in this row, or None for a blank row or an untouched suggestion."""
    answer, reason, intent, confirm = ((row.get(key) or "").strip() for key in ("answer", "reason", "intent", "confirm"))
    untouched = question["prefilled"] == "yes" and [answer, reason] == [s.strip() for s in question["suggested"]]
    if not answer or (untouched and confirm.lower() != "yes"):
        return None
    return {"answer": answer, "reason": reason, "intent": intent}


def _collect(rows: list[dict], by_group: dict[str, dict]) -> tuple[dict[str, dict[str, dict]], list[dict]]:
    """({group: {mod: answer}}, the problems): who answered what, whatever way the rows were split."""
    answers: dict[str, dict[str, dict]] = {}
    problems: list[dict] = []
    seen: dict[tuple[str, str], dict | None] = {}
    for row in rows:
        group = (row.get("group") or "").strip()
        question = by_group.get(group)
        if question is None:
            problems.append({"group": group or "?", "error": "no such question in this batch"})
            continue
        given = _given(row, question)
        for mod in [m.strip() for m in (row.get("mods") or "").split(MODS_SEPARATOR) if m.strip()]:
            if mod not in question["mods"]:
                problems.append({"group": group, "error": f"{mod} was not asked this question"})
            elif seen.get((group, mod), given) != given:
                problems.append({"group": group, "error": f"{mod} has two different answers"})
            elif given:
                answers.setdefault(group, {})[mod] = given
            seen[(group, mod)] = given
    return answers, problems


def _fix_problems(question: dict, mod: str, questions: list[dict], answers: dict, queue: Path) -> list[str]:
    """Why the fixer may not run on this mod: it works on the whole mod, so every finding of its id there must be answered `fix`."""
    asked, finding = question["mods"][mod], question["finding"]
    if not asked["can_fix"]:
        return [f"{mod}: the fixer {asked['fix']}"]
    others = [q["group"] for q in questions if q["finding"] == finding and mod in q["mods"]
              and (answers.get(q["group"], {}).get(mod) or {}).get("answer") != FIX]
    if others:
        return [f"{mod}: the fixer changes every `{finding}` finding of a mod, and {', '.join(others)} is not answered `fix` for it"]
    if any(key.startswith(f"{finding}|") for key in mod_baseline_keys(queue / mod / "working")):
        return [f"{mod}: an accepted `{finding}` finding would be changed too; run `bridgeforge fix` by hand"]
    return []


def _answer_problems(question: dict, mod: str, given: dict, questions: list[dict], answers: dict, queue: Path) -> list[str]:
    if given["answer"] not in question["can_answer"]:
        return [f"answer '{given['answer']}' is not one of {', '.join(question['can_answer'])}"]
    if given["answer"] in (ACCEPT, APPROVE) and not given["reason"]:
        return [f"{mod}: `{given['answer']}` needs a reason"]
    return _fix_problems(question, mod, questions, answers, queue) if given["answer"] == FIX else []


def _mod_problem(workspace: Path, digest: str | None) -> str | None:
    """Why no answer may be applied to this mod any more, or None."""
    if is_closed(workspace):
        return f"{workspace.name} was closed or live-validated since the sheet was written; changing it is a versioned step"
    try:
        current = packets_digest(workspace)
    except OSError as exc:
        return f"{workspace.name}: its last revive cannot be read ({exc})"
    if current != digest:
        return f"{workspace.name} was revived again since the sheet was written, so its questions may differ; start a new batch for it"
    return None


def check_answers(rows: list[dict], questions: list[dict], queue: Path, digests: dict[str, str]) -> tuple[dict[str, dict[str, dict]], list[dict]]:
    """({group: {mod: answer}}, the problems). With any problem nothing may be applied."""
    by_group = {question["group"]: question for question in questions}
    answers, problems = _collect(rows, by_group)
    for group, by_mod in answers.items():
        for mod, given in by_mod.items():
            problems += [{"group": group, "error": text} for text in _answer_problems(by_group[group], mod, given, questions, answers, queue)]
    for mod in sorted({m for by_mod in answers.values() for m in by_mod}):
        if why := _mod_problem(queue / mod, digests.get(mod)):
            problems.append({"group": "-", "error": why})
    return answers, problems


def question_row(question: dict, mods: list[str], intent: str = "") -> dict:
    """The question as the row `escalation_sheet`'s own appliers take, from the record and never from the CSV."""
    standing = [m for m in question["standing_mods"].split(MODS_SEPARATOR) if m in mods]
    return {"group": question["group"], "finding": question["finding"], "shape": question["shape"], "intent": intent,
            "mods": MODS_SEPARATOR.join(mods), "standing_mods": MODS_SEPARATOR.join(standing)}

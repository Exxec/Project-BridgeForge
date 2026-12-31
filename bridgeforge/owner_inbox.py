"""`owner-inbox`: every question that waits for the owner, in one list with a recommendation (ROADMAP-3 124.2, 129.2).

Three sources, none of which knew of the others:
- the open findings of escalated mods, grouped by question, with what earlier rulings on the same finding said. A standing ruling is named
  only where `escalation sheet --apply` could use it for that very mod;
- the roadmap items whose Status is NEEDS-OWNER;
- questions asked in a conversation, kept with `owner-inbox ask` in `bridgeforge-state/owner-inbox/<ID>.json`: without that they were
  lost whenever the conversation was.

`answer` keeps the owner's words. An answer may rest on files (`--depends-on`): when one of them changes, the question is open again and
says so, because the owner answered about another state. `park MOD` keeps a mod's findings out of the list on the owner's word; the list
still counts it. Nothing here accepts a finding or changes a mod: `escalation accept`, `escalation sheet --apply` and `decision apply` do.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from .decision import DecisionError, apply_draft, parse_checkboxes
from .escalation.escalation_precedent import precedents, standing_answer, standing_eligibility
from .escalation.escalation_sheet import _open_decisions, _packets
from .file_hash import sha256_file_or_none
from .paths import ops_dir, state_dir
from .previous_build import newer_text
from .report_status import is_closed
from .roadmap_status import DEFAULT_ACTIVE, analyse, read_raw
from .safeio import atomic_write_json

FOLDER = "owner-inbox"
PARKED = "parked"
_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}")


class InboxError(ValueError):
    """The question cannot be kept, or there is none of that name."""


def _path(state: Path, name: str) -> Path:
    if not _ID.fullmatch(name) or name == PARKED:  # that file is the list of parked mods
        raise InboxError(f"the name {name!r} must be small letters, digits, '.' or '-', and not '{PARKED}'")
    return state / FOLDER / f"{name}.json"


def _load(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InboxError(f"{path} cannot be read: {error}") from error
    if not isinstance(record, dict) or not isinstance(record.get("question"), str):
        raise InboxError(f"{path} is not a question")
    return record


def _hashes(files: list[str]) -> dict[str, str]:
    found = {}
    for name in files:
        path = Path(name).resolve()
        digest = sha256_file_or_none(path)
        if digest is None:
            raise InboxError(f"{path} is not a file that can be read")
        found[str(path)] = digest
    return found


def _with_history(record: dict) -> list[dict]:
    """The earlier answers with the present one added: the owner's words are never written over."""
    earlier = list(record.get("earlier") or [])
    return [*earlier, {key: record.get(key) for key in ("question", "answer", "answered", "depends_on")}] if record.get("answer") else earlier


def ask(state: Path, name: str, question: str, *, recommend: str = "", evidence: list[str] | None = None, blocks: list[str] | None = None, today: str | None = None) -> dict:
    """Keep a question. Asked again under the same name it replaces an open one; an answered one is kept under `earlier`."""
    path = _path(state, name)
    old = _load(path) if path.is_file() else {}
    record = {"schema_version": 1, "id": name, "question": question.strip(), "recommend": recommend, "evidence": evidence or [], "blocks": blocks or [],
              "asked": today or date.today().isoformat(), "answer": None, "answered": None, "depends_on": {}, "earlier": _with_history(old)}
    if not record["question"]:
        raise InboxError("a question needs words")
    atomic_write_json(path, record, indent=2)
    return record


def answer(state: Path, name: str, words: str, *, depends_on: list[str] | None = None, today: str | None = None) -> dict:
    path = _path(state, name)
    if not path.is_file():
        raise InboxError(f"no question {name}")
    if not words.strip():
        raise InboxError("an answer needs the owner's words")
    old = _load(path)
    record = {**old, "earlier": _with_history(old), "answer": words.strip(), "answered": today or date.today().isoformat(), "depends_on": _hashes(depends_on or [])}
    atomic_write_json(path, record, indent=2)
    return record


def _parked(state: Path) -> dict[str, dict]:
    path = state / FOLDER / f"{PARKED}.json"
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}  # nobody has parked a mod yet
    except (OSError, ValueError) as error:
        raise InboxError(f"the list of parked mods cannot be read: {error}") from error
    if not isinstance(kept, dict) or not all(isinstance(row, dict) for row in kept.values()):
        raise InboxError(f"{path} is not a list of parked mods")
    return kept


def park(state: Path, mod: str, words: str, *, today: str | None = None) -> dict:
    if not words.strip() or not mod.strip():
        raise InboxError("parking a mod needs its workspace name and the owner's words")
    kept = _parked(state)
    old = kept.get(mod) or {}
    earlier = [*(old.get("earlier") or []), {key: old.get(key) for key in ("words", "date")}] if old else []
    kept = {**kept, mod: {"words": words.strip(), "date": today or date.today().isoformat(), "earlier": earlier}}
    atomic_write_json(state / FOLDER / f"{PARKED}.json", kept, indent=2)
    return kept[mod]


def _changed(record: dict) -> list[str]:
    """The files an answer rests on that are no longer what they were."""
    changed = []
    for name, digest in (record.get("depends_on") or {}).items():
        try:
            now = sha256_file_or_none(Path(name))
        except OSError:  # it cannot be read now: nobody knows whether the answer still holds
            now = None
        if now != digest:
            changed.append(name)
    return changed


def read_questions(state: Path) -> tuple[list[dict], list[str]]:
    """(the open questions, what could not be read). An answer whose files changed is open again."""
    found, broken = [], []
    for path in sorted((state / FOLDER).glob("*.json")):
        if path.stem == PARKED:
            continue
        try:
            record = _load(path)
        except InboxError as error:
            broken.append(str(error))
            continue
        changed = _changed(record) if record.get("answer") else []
        if record.get("answer") and not changed:
            continue
        again = f"answered {record.get('answered')} with \"{record['answer']}\", but changed since: {', '.join(changed)}" if changed else ""
        found.append({**record, "id": path.stem, "again": again})
    return found, broken


def _advice(queue: Path, finding: str, mods: set[str]) -> str:
    """What other mods' rulings on this finding said. They need not have been asked the same question, and the text says so."""
    earlier = [each for each in precedents(queue, finding) if not each.get("revoked") and not (each["mods"] and set(each["mods"]) <= mods)]
    if not earlier:
        return "Nobody has ruled on this finding before."
    agreed = standing_answer(earlier)
    if agreed:
        return f"Suggested: {agreed['answer']}, as {agreed['count']} earlier rulings on this finding (perhaps on another question) all said: {agreed['reason']}"
    counts = Counter(each["answer"] for each in earlier)
    return f"Earlier rulings on this finding, too few or not agreed: {', '.join(f'{count} {given}' for given, count in counts.most_common())}; the newest: {earlier[0]['answer']}: {earlier[0]['reason']}"


def _questions_of(folder: Path) -> tuple[list[dict], list[str]]:
    """(a workspace's open questions, its questions that cannot be read). Nothing when it has no revive report or waits for nothing."""
    try:
        report = json.loads((folder / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], []  # nothing is asked
    status = report.get("status")
    if status not in ("ESCALATED", "FIXES_PENDING") or is_closed(folder):
        return [], []  # nothing is asked
    readable = {packet.get("id") for packet in _packets(folder)}
    lost = [str(packet.get("id")) for packet in report.get("packets") or [] if (packet.get("kind") == "owner" or packet.get("tier") == "decision") and packet.get("id") not in readable]
    return [{**each, "applies": status == "ESCALATED" and each["tier"] == "decision"} for each in _open_decisions(folder, every_question=True)], lost


def read_mods(queue: Path, parked: set[str]) -> tuple[list[dict], list[str], list[str]]:
    """(open questions about mods, the parked mods left out, what cannot be read). Reads only: it makes no sheet and no checkpoint."""
    groups: dict[tuple[str, str], dict[str, dict]] = {}
    left_out, broken = [], []
    for folder in sorted(each for each in queue.iterdir() if each.is_dir() and not each.name.startswith("_")):
        if folder.name in parked:
            left_out.append(folder.name)
            continue
        try:
            found, lost = _questions_of(folder)
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as error:
            broken.append(f"{folder.name} cannot be read: {error}")
            continue
        broken += [f"{folder.name}: its question {name} cannot be read" for name in lost]
        for each in found:
            groups.setdefault((each["finding"], each["shape"]), {})[folder.name] = each
    rows = []
    for (finding, shape), by_mod in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        # `escalation sheet --apply` reads the decision-tier questions of ESCALATED mods only: a ruling "covers" no other.
        standing = [mod for mod, each in by_mod.items() if each["applies"] and standing_eligibility(queue, each["findings"], mod)["eligible"]]
        rows.append({"finding": finding, "question": shape, "mods": list(by_mod), "advice": _advice(queue, finding, set(by_mod)), "standing": standing,
                     "newer": sorted({f"{mod}: {newer_text(e)}" for mod, each in by_mod.items() for e in each.get("check_newer") or []})})
    return rows, left_out, broken


def read_drafts(drafts: list[Path]) -> list[dict]:
    """What each decision draft would do as it is ticked now. Nothing is applied."""
    rows = []
    for draft in drafts:
        try:
            result = apply_draft(draft, dry_run=True)
            open_boxes = [label for label, ticked in parse_checkboxes(draft.read_text(encoding="utf-8")).items() if not ticked]
            rows.append({"draft": str(draft), "would": [f"{r['when']}: {r['status']}, {r['detail']}" for r in result["results"]], "open": open_boxes})
        except (DecisionError, OSError, ValueError) as error:
            rows.append({"draft": str(draft), "would": [], "open": [], "problem": str(error)})
    return rows


def collect(state: Path, queue: Path, roadmap: Path, drafts: list[Path] | None = None) -> dict:
    broken: list[str] = []
    try:
        parked = set(_parked(state))
    except InboxError as error:
        parked = set()
        broken.append(str(error))
    questions, unread = read_questions(state)
    mods, left_out, locked = read_mods(queue, parked)
    plan = analyse(read_raw(roadmap))
    items = [{"id": item, "question": status["detail"]} for item, status in plan["statuses"].items() if status["state"] == "NEEDS-OWNER"]
    broken += [f"the roadmap's line {each['line']} ({each['id']}): {each['error']}" for each in plan["errors"]] + [f"roadmap item {item} has no Status line" for item in plan["unstatused"]]
    return {"schema_version": 1, "questions": questions, "roadmap": items, "mods": mods, "drafts": read_drafts(drafts or []), "parked": left_out, "unreadable": [*broken, *unread, *locked]}


def waiting(result: dict) -> int:
    return len(result["questions"]) + len(result["roadmap"]) + len(result["mods"]) + len(result["drafts"])


def render(result: dict) -> str:
    lines, number = [f"{waiting(result)} question(s) wait for the owner."], 0

    def add(text: str, details: list[str]) -> None:
        nonlocal number
        number += 1
        lines.extend(["", f"{number}. {text}", *(f"   {detail}" for detail in details if detail)])

    for row in result["questions"]:
        add(row["question"], [row["again"], f"Recommended: {row['recommend']}" if row["recommend"] else "", *(f"Evidence: {each}" for each in row["evidence"]),
                              f"Waits for it: {', '.join(row['blocks'])}" if row["blocks"] else "", f"Asked {row['asked']}; answer with `owner-inbox answer {row['id']} \"...\"`"])
    for row in result["roadmap"]:
        add(f"Roadmap {row['id']}: {row['question']}", [])
    for row in result["mods"]:
        add(f"{row['finding']} in {', '.join(row['mods'])}: {row['question']}",
            [row["advice"], f"A standing ruling covers: {', '.join(row['standing'])} (`escalation sheet --apply` uses it)" if row["standing"] else "", *row["newer"]])
    for row in result["drafts"]:
        add(f"Decision draft {row['draft']}", [f"Cannot be used: {row['problem']}" if row.get("problem") else "", *(f"Would do: {each}" for each in row["would"]), *(f"Not ticked: {each}" for each in row["open"])])
    if result["parked"]:
        lines += ["", f"Left out, parked by the owner: {', '.join(result['parked'])}"]
    lines += [f"Not in this list: {each}" for each in result["unreadable"]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    inbox = subcommands.add_parser("owner-inbox", help="every question that waits for the owner, with recommendations: open findings of escalated mods, NEEDS-OWNER roadmap items, and questions kept with `ask`")
    inbox.add_argument("--queue", type=Path, help="default: `In operation`")
    inbox.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    inbox.add_argument("--draft", type=Path, action="append", default=[], metavar="FILE", help="also preview this decision draft (`decision apply --dry-run`); repeatable")
    inbox.add_argument("--json", action="store_true")
    actions = inbox.add_subparsers(dest="inbox_action")
    asked = actions.add_parser("ask", help="keep a question until it is answered")
    asked.add_argument("name", help="a short name, for example exotics-first")
    asked.add_argument("question")
    asked.add_argument("--recommend", default="", metavar="TEXT")
    asked.add_argument("--evidence", action="append", metavar="TEXT", help="repeatable")
    asked.add_argument("--blocks", action="append", metavar="WORK", help="what waits for the answer; repeatable")
    answered = actions.add_parser("answer", help="keep the owner's answer, in the owner's words")
    answered.add_argument("name")
    answered.add_argument("words")
    answered.add_argument("--depends-on", action="append", metavar="FILE", help="the answer holds while this file stays as it is; repeatable")
    parked = actions.add_parser("park", help="leave a mod's findings out of the list, on the owner's word")
    parked.add_argument("mod", help="the workspace's folder name")
    parked.add_argument("words")


def _workspace_name(queue: Path, asked: str) -> str:
    """The folder's own spelling: Windows finds `UAF` for `uaf`, the list of what is parked did not (106.3)."""
    names = [folder.name for folder in sorted(queue.iterdir()) if folder.is_dir()]
    same = [asked] if asked in names else [name for name in names if name.casefold() == asked.casefold()]
    if len(same) != 1:
        raise InboxError(f"no workspace {asked}: the name must be its folder's")
    return same[0]


def run_cli(args: argparse.Namespace) -> int:
    state = state_dir()
    try:
        if args.inbox_action == "ask":
            ask(state, args.name, args.question, recommend=args.recommend, evidence=args.evidence, blocks=args.blocks)
        elif args.inbox_action == "answer":
            answer(state, args.name, args.words, depends_on=args.depends_on)
        elif args.inbox_action == "park":
            park(state, _workspace_name(args.queue or ops_dir(), args.mod), args.words)
        else:
            result = collect(state, args.queue or ops_dir(), args.roadmap, args.draft)
            print(json.dumps(result, indent=2) if args.json else render(result), end="\n" if args.json else "")
            return 1 if waiting(result) or result["unreadable"] else 0
    except (ValueError, OSError) as error:
        print(f"owner-inbox: {error}", file=sys.stderr)
        return 2
    print("kept")
    return 0

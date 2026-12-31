"""Roadmap `Status:` lines: grammar, parsing, lint and `roadmap-status apply` (ROADMAP-3 item 101).

The active roadmap page (`ROADMAP-3.md`) is read raw, never through `roadmap_lint.roadmap_text`, so line numbers match the file.
Its forms (owner/coordinator 2026-12-18):

- a top-level item is a column-0 paragraph starting `**NN. Title.**`;
- a sub-item is a column-0 bullet `- NN.M ...`, `- NN.GM ...` or `- NN.M (S|M|L) ...`, bold title or not;
- lettered or labelled parts indented under a sub-item (`  - (a) ...`, `  - P1 ...`) belong to it and are not statused apart;
- older forms (`70. **...**`, `**77.14 ...**`, indented `- 77.1 **...`) are not statused.

A sub-item's body is its header and every following blank or indented line, ending at the first non-blank column-0 line (an
interstitial paragraph such as "Found during 98.4 ..." is not part of the sub-item before it). A top-level item's block runs to
the next top-level header, heading, page-nav marker or older-form item. A top-level item with no sub-item takes its own status.

Each statusable item carries exactly one line, indented two spaces, as the last line of its body:

    Status: OPEN [(note)] | PR #N[, #M] [(note)] | NEEDS-LIVE (what) | NEEDS-OWNER (what)
          | PARKED (owner YYYY-MM-DD[: until]) | DONE YYYY-MM-DD[ (#N[, #M])][ (note)] | CLOSED (why)

Every `#N` anywhere in the line counts as a pull request the item names (`roadmap-board --gh`).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .safeio import atomic_write_json, atomic_write_text

DEFAULT_ACTIVE = Path("ROADMAP-3.md")
DEFAULT_STATUS_BASELINE = Path("tests") / "roadmap_status_baseline.json"
TOP = re.compile(r"^\*\*(?P<id>\d+)\. ")
SUB = re.compile(r"^- (?P<id>\d+\.(?:\d+|G\d+))(?: \([SML]\))? ")
POINTER = re.compile(r"^\*\*\d+\. .*\*\* Moved to .+ \(all done\)\.\s*$")
BLOCK_STOP = re.compile(r"^(?:#|<!-- page-nav|\d+\. \*\*|\*\*\d+\.\d+ )")
STATUS_LINE = re.compile(r"^  Status: (?P<body>.*?)\s*$")
STATUS_LIKE = re.compile(r"^\s*Status:")
STATUS_INDENT = "  "
DATE = r"\d{4}-\d\d-\d\d"
PR_LIST = r"#\d+(?:, #\d+)*"
STATES = ("OPEN", "PR", "NEEDS-LIVE", "NEEDS-OWNER", "PARKED", "DONE", "CLOSED")
FINISHED = ("DONE", "CLOSED")
GRAMMAR = (
    ("OPEN", re.compile(r"^OPEN(?: \((?P<detail>.+)\))?$")),
    ("PR", re.compile(rf"^PR (?P<prs>{PR_LIST})(?: \((?P<detail>.+)\))?$")),
    ("NEEDS-LIVE", re.compile(r"^NEEDS-LIVE \((?P<detail>.+)\)$")),
    ("NEEDS-OWNER", re.compile(r"^NEEDS-OWNER \((?P<detail>.+)\)$")),
    ("PARKED", re.compile(rf"^PARKED \(owner (?P<date>{DATE})(?:: (?P<detail>.+))?\)$")),
    ("DONE", re.compile(rf"^DONE (?P<date>{DATE})(?: \((?P<prs>{PR_LIST})\))?(?: \((?P<detail>.+)\))?$")),
    ("CLOSED", re.compile(r"^CLOSED \((?P<detail>.+)\)$")),
)
PR_NUMBER = re.compile(r"#(\d+)")
BOLD = re.compile(r"\*\*(.+?)\*\*")
MARKER = re.compile(r"^(?:Done|Closed|Parked|Built|Open)\b")


def _is_day(text: str | None) -> bool:
    try:
        return text is None or bool(date.fromisoformat(text))
    except ValueError:  # the caller refuses the whole Status line
        return False


class StatusError(ValueError):
    """A table or roadmap that cannot be applied; nothing is written."""


@dataclass(frozen=True)
class Item:
    id: str
    kind: str  # "top", "sub" or "pointer"
    index: int  # 0-based header line
    end: int  # exclusive, trailing blank lines excluded: a sub-item's body, a top-level item's whole block
    own_end: int  # a top-level item's own text, before its first sub-item; a sub-item's body
    parent: str | None
    title: str
    has_subs: bool = False

    @property
    def line(self) -> int:
        return self.index + 1

    @property
    def statusable(self) -> bool:
        return self.kind == "sub" or (self.kind == "top" and not self.has_subs)


def parse_status(body: str) -> dict | None:
    """{"state", "detail", "prs", "date"} for a Status line's text after `Status: `, or None when it breaks the grammar."""
    for state, pattern in GRAMMAR:
        m = pattern.match(body)
        if m:
            groups = m.groupdict()
            if not _is_day(groups.get("date")):
                return None
            return {"state": state, "detail": groups.get("detail") or "", "date": groups.get("date") or "",
                    "prs": [int(n) for n in PR_NUMBER.findall(body)]}
    return None


def lines_of(text: str) -> list[str]:
    """The text's lines without their endings. Only CRLF and LF end a line (not the form feeds or U+2028 that str's own
    line splitting also breaks at), so a rewrite joins back exactly what was read."""
    parts = re.split(r"\r?\n", text)
    return parts[:-1] if parts and parts[-1] == "" else parts


def line_ending(text: str) -> str:
    """The text's one line ending; StatusError for a file that mixes CRLF and LF, which a rewrite would silently unify."""
    crlf = text.count("\r\n")
    if crlf and text.count("\n") > crlf:
        raise StatusError("the file mixes CRLF and LF line endings; normalise it first (.gitattributes keeps LF)")
    return "\r\n" if crlf else "\n"


def _trim(lines: list[str], start: int, end: int) -> int:
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def _title(kind: str, header: str) -> str:
    if kind != "sub":
        m = BOLD.match(header)
        text = re.sub(r"^\*\*\d+\. ", "", f"**{m.group(1)}" if m else header)
    else:
        spans = [s for s in BOLD.findall(header) if not MARKER.match(s)]
        text = spans[0] if spans else SUB.sub("", header)
    text = re.sub(r"\s+", " ", text.replace("**", "").replace("`", "")).strip().rstrip(".:")
    return text if len(text) <= 100 else text[:97].rstrip() + "..."


def segment(lines: list[str]) -> list[Item]:
    """Every top-level item, pointer and sub-item of the page, in file order."""
    headers = []
    for i, line in enumerate(lines):
        if top := TOP.match(line):
            headers.append((i, "pointer" if POINTER.match(line) else "top", top.group("id")))
        elif sub := SUB.match(line):
            headers.append((i, "sub", sub.group("id")))
    found, parent = [], None
    for i, kind, item_id in headers:
        if kind == "sub":
            end = i + 1
            while end < len(lines) and (not lines[end].strip() or lines[end][0] in " \t"):
                end += 1
            end = _trim(lines, i, end)
            found.append(Item(item_id, kind, i, end, end, parent, _title(kind, lines[i])))
            continue
        parent = item_id if kind == "top" else None
        end = i + 1
        while end < len(lines) and not TOP.match(lines[end]) and not BLOCK_STOP.match(lines[end]):
            end += 1
        end = _trim(lines, i, end)
        own_end = next((j for j in range(i + 1, end) if SUB.match(lines[j])), end)
        # After its sub-items, a column-0 bold paragraph is a separate record (79's "Owner follow-ups", 81's "Hygiene review",
        # 86's "S-series implementation"), not part of the item; in an item's own text it is (84's "Closed", 83's checkpoint).
        end = _trim(lines, i, next((j for j in range(own_end, end) if lines[j].startswith("**")), end))
        found.append(Item(item_id, kind, i, end, _trim(lines, i, own_end), parent, _title(kind, lines[i]), own_end < end))
    prefixes = {item.id.split(".")[0] for item in found if item.kind == "sub"}
    return [Item(**{**item.__dict__, "has_subs": item.has_subs or item.id in prefixes}) if item.kind == "top" else item
            for item in found]


def _owner(items: list[Item], index: int) -> Item | None:
    for item in items:
        if item.kind == "sub" and item.index < index < item.end:
            return item
        if item.kind == "top" and item.index < index < item.own_end:
            return item
    return None


def analyse(text: str) -> dict:
    """{"items": [Item], "statuses": {id: status}, "errors": [{"line", "id", "error"}], "unstatused": [id]}."""
    lines = lines_of(text)
    items = segment(lines)
    errors: list[dict[str, Any]] = []
    statuses: dict[str, dict[str, Any]] = {}
    seen = Counter(item.id for item in items if item.kind != "pointer")
    for item_id, count in sorted(seen.items()):
        if count > 1:
            errors.append({"line": 0, "id": item_id, "error": f"id {item_id} heads {count} items"})
    for k, line in enumerate(lines):
        if not STATUS_LIKE.match(line):
            continue
        owner, m = _owner(items, k), STATUS_LINE.match(line)
        parsed = parse_status(m.group("body")) if m else None
        error = (None if parsed else "malformed Status line") if owner and owner.statusable else \
            ("Status line on an item with sub-items" if owner else "Status line outside any statusable item")
        if error is None and owner and owner.id in statuses:
            error = f"second Status line for {owner.id} (first at line {statuses[owner.id]['line']})"
        if error or not owner or not parsed:
            errors.append({"line": k + 1, "id": owner.id if owner else "", "error": error})
            continue
        statuses[owner.id] = {**parsed, "line": k + 1, "raw": line.strip()[len("Status: "):]}
    unstatused = [item.id for item in items if item.statusable and item.id not in statuses]
    return {"items": items, "statuses": statuses, "errors": errors, "unstatused": unstatused}


def _status_line(value: str) -> str:
    return f"{STATUS_INDENT}Status: {value}"


def _apply_once(text: str, table: dict[str, str]) -> str:
    eol = line_ending(text)
    lines = lines_of(text)
    result = analyse(text)
    if result["errors"]:
        raise StatusError("fix the roadmap first: " + "; ".join(f"line {e['line']}: {e['error']}" for e in result["errors"]))
    by_id = {item.id: item for item in result["items"] if item.statusable}
    edits = []
    for item_id, value in table.items():
        item = by_id[item_id]
        current = result["statuses"].get(item_id)
        edits.append((current["line"] - 1, "replace", value) if current else (item.own_end, "insert", value))
    for index, action, value in sorted(edits, reverse=True):
        if action == "replace":
            lines[index] = _status_line(value)
        else:
            lines.insert(index, _status_line(value))
    return eol.join(lines) + (eol if text.endswith("\n") else "")


def _non_status(text: str) -> Counter:
    return Counter(line for line in lines_of(text) if not STATUS_LINE.match(line))


def validate_table(text: str, table: dict) -> None:
    if not isinstance(table, dict):
        raise StatusError("the table must be a JSON object of id -> status")
    result = analyse(text)
    statusable = {item.id for item in result["items"] if item.statusable}
    problems = []
    for item_id, value in table.items():
        if item_id not in statusable:
            problems.append(f"{item_id}: no statusable item with this id in the roadmap")
        elif not isinstance(value, str) or "\n" in value or "\r" in value or parse_status(value.strip()) is None:
            problems.append(f"{item_id}: {value!r} is not a valid status")
    if problems:
        raise StatusError("; ".join(problems))


def apply_table(text: str, table: dict[str, str]) -> str:
    """`text` with each listed id's Status line inserted (last line of its body) or replaced. Only Status lines change; raises
    StatusError, changing nothing, on an unknown id, a bad value or a roadmap with Status errors."""
    validate_table(text, table)
    table = {k: v.strip() for k, v in table.items()}
    out = _apply_once(text, table)
    if _non_status(out) != _non_status(text):
        raise StatusError("internal error: applying the table changed a line that is not a Status line")
    if _apply_once(out, table) != out:
        raise StatusError("internal error: applying the table twice gives a different text")
    return out


def merged_table(text: str, number: int, day: str) -> tuple[dict[str, str], list[str]]:
    """({id: "DONE <day> (#N)"} for each item whose Status is exactly `PR #N`, [what was left alone and why]). A Status with a note or
    another pull request has work left, so a person decides it."""
    table, left = {}, []
    for item_id, status in analyse(text)["statuses"].items():
        if status["state"] in FINISHED or number not in status["prs"]:
            continue
        if status["raw"] == f"PR #{number}":
            table[item_id] = f"DONE {day} (#{number})"
        else:
            left.append(f"{item_id}: {status['raw']}")
    return table, left


def read_raw(path: Path) -> str:
    """The file as written: no newline translation, so a rewrite keeps its line endings."""
    return Path(path).read_bytes().decode("utf-8")


def done_archive(roadmap: Path) -> Path:
    """Where `roadmap-archive-done` moves finished items of `roadmap`: docs/archive/<stem>-done<suffix> beside it."""
    roadmap = Path(roadmap)
    return roadmap.parent / "docs" / "archive" / f"{roadmap.stem}-done{roadmap.suffix}"


def load_status_baseline(path: Path) -> set[str]:
    try:
        return set(json.loads(Path(path).read_text(encoding="utf-8")).get("items", []))
    except (OSError, ValueError):
        return set()


def lint(text: str, baseline: set[str]) -> dict:
    """{"errors": malformed/duplicate/misplaced (always fail), "new": unstatused ids not in the baseline (fail the CLI),
    "stale": baseline ids that are no longer unstatused (prune them), "statused": the stale ones that gained a Status line
    (`roadmap-lint` fails on these; an id that left the page, say for another file, only asks for a prune)}."""
    result = analyse(text)
    unstatused = set(result["unstatused"])
    return {"errors": result["errors"], "new": [i for i in result["unstatused"] if i not in baseline],
            "stale": sorted(baseline - unstatused, key=id_sort_key),
            "statused": sorted(baseline & set(result["statuses"]), key=id_sort_key), "tolerated": len(unstatused & baseline)}


def prune_baseline(text: str, path: Path) -> list[str]:
    """Drop baseline ids that now have a status or are gone; never adds one. Returns the dropped ids."""
    old = load_status_baseline(path)
    keep = old & set(analyse(text)["unstatused"])
    if keep != old:
        atomic_write_json(path, {"schema_version": 1, "items": sorted(keep, key=id_sort_key)})
    return sorted(old - keep, key=id_sort_key)


def id_sort_key(item_id: str) -> tuple:
    return tuple((0, int(p), "") if p.isdigit() else (1, int(p[1:]) if p[1:].isdigit() else 0, p) for p in item_id.split("."))


def add_parser(subcommands) -> None:
    status = subcommands.add_parser("roadmap-status", help="the roadmap's per-item Status lines (ROADMAP-3 item 101): show them, or apply a JSON table of id -> status")
    actions = status.add_subparsers(dest="status_action", required=True)
    show = actions.add_parser("show", help="list each statusable item with its state, and any Status line errors")
    show.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    show.add_argument("--json", action="store_true")
    apply = actions.add_parser("apply", help="insert or replace the Status line of each id in TABLE (JSON {\"98.4\": \"OPEN (note)\"}); only Status lines change")
    apply.add_argument("table", type=Path)
    apply.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    apply.add_argument("--dry-run", action="store_true", help="say what would change; write nothing")
    merged = actions.add_parser("merged", help="set DONE on every item whose Status is exactly `PR #N`, once GitHub says N is merged; items with a note are listed, not changed")
    merged.add_argument("number", type=int, metavar="N")
    merged.add_argument("--date", type=date.fromisoformat, help="the day to write, without asking GitHub (default: the day the pull request was merged, by this computer's clock)")
    merged.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    prune = actions.add_parser("prune-baseline", help="drop ids that now have a status from the status baseline (it only ever shrinks)")
    prune.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    prune.add_argument("--baseline", type=Path, default=DEFAULT_STATUS_BASELINE)


def _show(args: argparse.Namespace) -> int:
    result = analyse(read_raw(args.roadmap))
    if args.json:
        rows = [{"id": i.id, "line": i.line, "title": i.title, **result["statuses"].get(i.id, {"state": None})}
                for i in result["items"] if i.statusable]
        print(json.dumps({"items": rows, "errors": result["errors"]}, indent=2))
    else:
        for item in result["items"]:
            if item.statusable:
                status = result["statuses"].get(item.id)
                print(f"{item.id:8} line {item.line:5}  {status['state'] + ' ' + status['detail'] if status else '-'}")
        for error in result["errors"]:
            print(f"ERROR line {error['line']}: {error['error']}")
    return 1 if result["errors"] else 0


def _apply(args: argparse.Namespace) -> int:
    text = read_raw(args.roadmap)
    try:
        table = json.loads(Path(args.table).read_text(encoding="utf-8"))
        out = apply_table(text, table)
    except (OSError, ValueError) as error:
        print(f"roadmap-status apply: {error}", file=sys.stderr)
        return 1
    if out == text:
        print(f"{args.roadmap}: already up to date ({len(table)} id(s))")
        return 0
    if args.dry_run:
        before, after = analyse(text)["statuses"], analyse(out)["statuses"]
        for item_id in sorted(table, key=id_sort_key):
            old = before.get(item_id, {}).get("raw")
            if old != after[item_id]["raw"]:
                print(f"  {item_id}: {old or '(none)'} -> {after[item_id]['raw']}")
        return 0
    atomic_write_text(args.roadmap, out, newline="")
    print(f"{args.roadmap}: {len(table)} Status line(s) set; then `roadmap-status prune-baseline` and `roadmap-board --write docs/ROADMAP_BOARD.md`")
    return 0


def _merged_day(number: int) -> str:
    from datetime import datetime

    from .roadmap_board import run_gh

    pull = json.loads(run_gh(["gh", "pr", "view", str(number), "--json", "state,mergedAt"]))
    if pull.get("state") != "MERGED":
        raise StatusError(f"pull request #{number} is {str(pull.get('state')).lower()}, not merged")
    return datetime.fromisoformat(pull["mergedAt"]).astimezone().date().isoformat()


def _merged(args: argparse.Namespace) -> int:
    text = read_raw(args.roadmap)
    try:
        table, left = merged_table(text, args.number, args.date.isoformat() if args.date else _merged_day(args.number))
        out = apply_table(text, table)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"roadmap-status merged: {error}", file=sys.stderr)
        return 1
    if table:
        atomic_write_text(args.roadmap, out, newline="")
    print(f"{args.roadmap}: {len(table)} item(s) set to DONE" + (f" ({', '.join(table)}); then `roadmap-board --write docs/ROADMAP_BOARD.md`" if table else ""))
    for line in left:
        print(f"  left for you: {line}")
    return 0


def run_cli(args: argparse.Namespace) -> int:
    if args.status_action == "merged":
        return _merged(args)
    if args.status_action == "show":
        return _show(args)
    if args.status_action == "apply":
        return _apply(args)
    dropped = prune_baseline(read_raw(args.roadmap), args.baseline)
    print(f"{args.baseline}: dropped {len(dropped)} id(s)" + (": " + ", ".join(dropped) if dropped else ""))
    return 0


if __name__ == "__main__":
    if "--write-baseline" in sys.argv:
        ids = analyse(read_raw(DEFAULT_ACTIVE))["unstatused"]
        atomic_write_json(DEFAULT_STATUS_BASELINE, {"schema_version": 1, "items": sorted(ids, key=id_sort_key)})
        print("wrote", DEFAULT_STATUS_BASELINE, len(ids))

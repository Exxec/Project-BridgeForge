"""`knowledge WORDS`: what is already known about something, how it was proved, where that holds, and whether it still does (ROADMAP-3 126.2).

It looks in what this repository keeps with evidence: the failure records (`docs/failures.d`, 116.1), the facts about the game (`docs/RC8_BEHAVIOUR.md`) and the bug classes
(`docs/BUG_CLASSES.md`); and in the handoffs on this machine (120.2), which are somebody's words and never an answer. Each find has one state:

- HOLDS: a failure that was seen on the build that is the target now, with a remedy a test here proves. That is no proof in the game;
- NAMES IT: a fact or a bug class whose text names the target build. No program can tell "confirmed there" from "by javap only": read it;
- OTHER BUILD: written down with evidence, but nobody wrote down that it was looked at on the target. Try it again before relying on it;
- STALE: what it rests on has changed: a remedy or test other than the proved one, a test that is gone, a registry row whose test file is gone;
- ONLY SAID: a suggestion or a handoff. Nobody proved it.

Every word must occur; a record's own name puts that record first, and the exit code speaks of it alone. Exit 0 only when something HOLDS, 3 when the best is NAMES IT (read it), 1 when
neither is there, 2 when a source cannot be read. `suite-finish --known ID` puts a find in the handoff with the
hash of what it said then, and `suite-start` says whether it still says the same and in which state it is. A handoff stays in this machine's `bridgeforge-state/`; nothing from it is
written into the repository.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path

from .failure_index import FOLDER as FAILURES, REGISTRY, VERIFIED, _problem_of
from .paths import checkout_root

FACTS = Path("docs") / "RC8_BEHAVIOUR.md"
HOLDS, NAMES_IT, OTHER_BUILD, STALE, ONLY_SAID = "HOLDS", "NAMES IT", "OTHER BUILD", "STALE", "ONLY SAID"
ORDER = (HOLDS, NAMES_IT, OTHER_BUILD, STALE, ONLY_SAID)
SHOWN, CUT = 8, 600
READ_IT = 3
_BUILD = re.compile(r"(?<![\w-])(0\.\d+(?:\.\d+)?a-)?(RC\d+)(?![\w-])")
_DENIED = re.compile(r"\bnot \w+ (?:on|in|with|under) " + _BUILD.pattern, re.IGNORECASE)
_RECORD = re.compile(r"rc8-\d+|f-[0-9a-f]{10}")
_NAME = re.compile(r"([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?: \([^)]*\))?")
_DATE = re.compile(r"20\d\d-\d\d-\d\d")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _cells(line: str) -> list[str]:
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]


def _table(repo: Path, name: Path, width: int) -> list[tuple[int, str, list[str], list[str]]]:
    """(line number, line, cells, names) of every row. A row that does not fit is an error: skipped, what it says would be called unknown."""
    found = []
    lines = [(number, line) for number, line in enumerate((repo / name).read_text(encoding="utf-8").splitlines(), 1) if line.strip().startswith("|")]
    for at, (number, line) in enumerate(lines):
        cells = _cells(line)
        names = [_NAME.fullmatch(part) for part in cells[0].split(" / ")]
        if len(cells) != width or not line.startswith("|") or (at > 1 and (not all(names) or not all(cells[1:3]))):
            raise ValueError(f"{name.as_posix()} line {number} is no row of {width} cells with a name in the first and text in the next two (write a | inside a cell as \\|)")
        if at > 1:
            found.append((number, line, cells, [one[1] for one in names if one]))
    if not found:
        raise ValueError(f"{name.as_posix()} holds no row")
    return found


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path.name} cannot be read: {exc}") from exc


def _builds(text: str) -> list[str]:
    """The builds a text names. `RC8-57` is a fact's name and no build, and "not reproduced on RC10" does not vouch for RC10. These texts write RC8 for 0.98a-RC8 and any other bare
    number for a 0.98.5a one; the numbers start again with every version of the game, so a later version has to be written out."""
    return sorted({(found[1] or ("0.98a-" if found[2] == "RC8" else "0.98.5a-")) + found[2] for found in _BUILD.finditer(_DENIED.sub("", text))})


def _test_exists(repo: Path, name: str) -> bool:
    """`tests.module.Class.test`, without importing it."""
    module, _, rest = name.removeprefix("tests.").partition(".")
    path = repo / "tests" / f"{module}.py"
    if not path.is_file():
        return False
    try:
        held: ast.AST = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:  # half merged: whether the test is there cannot be said
        raise ValueError(f"tests/{path.name} is no Python: {exc}") from exc
    for part in filter(None, rest.split(".")):
        found = next((node for node in getattr(held, "body", []) if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name == part), None)
        if found is None:
            return False
        held = found
    return True


def _failures(repo: Path, target: str) -> list[dict]:
    rows = []
    if not (repo / FAILURES).is_dir():
        raise ValueError(f"{FAILURES.as_posix()} is not there")
    for path in sorted((repo / FAILURES).glob("*.json")):
        entry = _json(path)
        problem = _problem_of(entry, path.stem)
        if problem and not problem.startswith("is VERIFIED without"):
            raise ValueError(f"{path.name} {problem}")
        seen = [one for one in entry["seen"] if isinstance(one.get("build"), str)]
        builds = sorted({one["build"] for one in seen})
        mods = sorted({f"{name} {version}" for one in seen for name, version in (one.get("mods") or {}).items()})
        if problem:
            state, why = STALE, "its remedy or test is not the one that was proved: `failures verify` it again"
        elif entry["state"] != VERIFIED:
            state, why = ONLY_SAID, f"it is {entry['state']}"
        elif entry.get("test") and not _test_exists(repo, entry["test"]):
            state, why = STALE, f"its test {entry['test']} is gone"
        else:
            state, why = (HOLDS, "") if target in builds else (OTHER_BUILD, "")
        remedy = entry["remedy"]
        signature = entry["signature"]
        said = {key: value for key, value in entry.items() if key not in ("state", "verified")}  # the state is shown as it is now
        rows.append({"id": entry["id"], "names": [entry["id"]], "kind": "failure", "state": state, "why": why, "scope": f"seen on {', '.join(builds) or 'no build'} with {', '.join(mods) or 'no mod named'}",
                     "text": f"{signature['exception']}: {signature['message'].rstrip('.')}. {entry['cause']} Remedy ({remedy['kind']}): {remedy['what']}",
                     "search": " ".join(_values(said)), "where": f"{FAILURES.as_posix()}/{path.name}", "hash": _hash(json.dumps(said, sort_keys=True))})
    return rows


def _values(held: object) -> list[str]:
    """Every text in a record, as it reads: quotes unescaped, and the mods' names but not the field names."""
    if isinstance(held, dict):
        return [text for key, value in held.items() for text in ([str(key), *_values(value)] if isinstance(value, str) else _values(value))]
    if isinstance(held, list):
        return [text for value in held for text in _values(value)]
    return [held] if isinstance(held, str) else []


def _by_build(text: str, target: str) -> tuple[str, str]:
    builds = _builds(text)
    return NAMES_IT if target in builds else OTHER_BUILD, f"names {', '.join(builds)}" if builds else "names no build"


def _facts(repo: Path, target: str) -> list[dict]:
    rows = []
    for number, line, cells, names in _table(repo, FACTS, 4):
        state, scope = _by_build(" ".join(cells[1:3]), target)
        rows.append({"id": names[0], "names": names, "kind": "fact", "state": state, "why": "", "scope": scope, "text": f"{cells[1]} Evidence: {cells[2]} Used by: {cells[3]}", "search": " ".join(cells),
                     "where": f"{FACTS.as_posix()}:{number}", "hash": _hash(line)})
    return rows


def _classes(repo: Path, target: str) -> list[dict]:
    rows = []
    for number, line, cells, names in _table(repo, REGISTRY, 6):
        state, scope = _by_build(line, target)
        files = re.findall(r"`([\w./-]+\.(?:py|java))`", cells[4])
        gone = [name for name in files if not (repo / name).is_file()]
        rows.append({"id": names[0], "names": names, "kind": "bug class", "state": STALE if gone else state, "why": f"its test {', '.join(gone)} is gone" if gone else "", "scope": f"{scope}; first in {cells[5]}",
                     "text": f"{cells[1]}. Cause: {cells[2]} Found by: {cells[3]}", "search": " ".join(cells), "where": f"{REGISTRY.as_posix()}:{number}", "hash": _hash(line)})
    return rows


def _handoffs(state: Path) -> tuple[list[dict], list[str]]:
    """The notes of this machine, and which could not be read: one old damaged note must not hide what the repository knows."""
    from .suite_session import CANNOT, FOLDER, _is_note

    rows, unread = [], []
    for path in sorted((state / FOLDER).glob("*.json"), reverse=True):
        try:
            note = _json(path)
        except CANNOT as exc:
            unread.append(str(exc))
            continue
        if not _is_note(note):
            unread.append(f"{path.name} is no handoff of schema version 1")
            continue
        for text in (note["next"], *note["evidence"], *note["pending"]):
            day = _DATE.match(str(note.get("created")))
            rows.append({"id": path.stem, "names": [path.stem], "kind": "handoff", "state": ONLY_SAID, "why": "somebody's note, on this machine only", "scope": f"written {day[0] if day else 'at no known time'}", "text": text, "search": text,
                         "where": str(path), "hash": _hash(text)})
    return rows, unread


def records(repo: Path, target: str) -> list[dict]:
    """Everything that is kept with evidence. A damaged source is an error: what it holds would be called unknown."""
    return [*_failures(repo, target), *_facts(repo, target), *_classes(repo, target)]


def _asked_for(row: dict, words: list[str]) -> bool:
    return not {name.casefold() for name in row["names"]}.isdisjoint(word.casefold() for word in words)


def _occurs(word: str, text: str) -> bool:
    """A record's name is a whole word: RC8-10 is not in RC8-101."""
    return re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text) is not None if _RECORD.fullmatch(word) else word in text


def find(rows: list[dict], words: list[str]) -> list[dict]:
    """The rows in which every word occurs: the ones named by a word first, then those that hold."""
    if not words:
        raise ValueError("say what to look for")
    wanted = [word.casefold() for word in words]
    return sorted((row for row in rows if all(_occurs(word, row["search"].casefold()) for word in wanted)), key=lambda row: (not _asked_for(row, words), ORDER.index(row["state"])))


def code_of(found: list[dict], words: list[str]) -> int:
    """Of the records that were named, else of all finds: another record that only refers to RC8-08 does not vouch for it."""
    states = {row["state"] for row in [row for row in found if _asked_for(row, words)] or found}
    return 0 if HOLDS in states else READ_IT if NAMES_IT in states else 1


def _cut(row: dict, length: int) -> str:
    text = row["text"]
    return text if len(text) <= length else f"{text[:length]} ... cut here, read {row['where']}"


def named(rows: list[dict], name: str) -> dict:
    found = [row for row in rows if _asked_for(row, [name])]
    if len(found) != 1:
        raise ValueError(f"{len(found) or 'no'} records are called {name}")
    return found[0]


def compared(rows: list[dict], known: dict) -> str:
    """One line about a record a handoff named: what it says now, never what it said then."""
    try:
        row = named(rows, known["id"])
    except ValueError as exc:
        return f"NOT USABLE  {known['id']}: {exc}"
    changed = "" if row["hash"] == known["hash"] else "; it was changed since: read it again"
    return f"{row['state']:11} {row['id']} ({row['scope']}{'; ' + row['why'] if row['why'] else ''}{changed}): {_cut(row, 200)}"


def target_build(repo: Path) -> str:
    """The machine's target, also from a worktree: it is kept beside the handoffs, in the main checkout or the named data folder."""
    from .paths import STATE_DIR_NAME
    from .suite_session import home_of
    from .targets import TargetError, load_target

    try:
        target = load_target(home_of(repo) / STATE_DIR_NAME)
    except TargetError as exc:
        raise ValueError(str(exc)) from exc
    if not target:
        raise ValueError("no target build is set on this machine (--build names one for a search)")
    return str(target["build"])


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("knowledge", help="what is already known about something, how it was proved, on which build, and whether that still holds: failure records, facts about the game, bug classes; exit 0 when something holds, 3 when a find has to be read first, 1 when neither")
    parser.add_argument("words", nargs="+", metavar="WORD", help="every word must occur; a record's own name (F-..., RC8-57) also finds what refers to it")
    parser.add_argument("--build", help="the game build it must hold on (default: this machine's target)")
    parser.add_argument("--all", action="store_true", help=f"show every find, not the first {SHOWN}")
    parser.add_argument("--repo", type=Path, help="the checkout with the records (default: this one)")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import STATE_DIR_NAME
    from .suite_session import CANNOT, home_of

    try:
        repo = (args.repo or checkout_root()).resolve()
        words = " ".join(args.words).split()
        notes, unread = _handoffs(home_of(repo) / STATE_DIR_NAME)
        found = find([*records(repo, args.build or target_build(repo)), *notes], words)
    except CANNOT as exc:
        print(f"knowledge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"schema_version": 1, "mode": "KNOWLEDGE", "unread": unread, "found": [{key: value for key, value in row.items() if key != "search"} for row in found]}, indent=2, ensure_ascii=False))
    else:
        for row in found if args.all else found[:SHOWN]:
            print(f"{row['state']:11} {row['id']} ({row['kind']}; {row['scope']}{'; ' + row['why'] if row['why'] else ''}; {row['where']})\n    {row['text'] if row['state'] == NAMES_IT else _cut(row, CUT)}")
        print(f"{len(found)} find(s)" + (f", {len(found) - SHOWN} not shown (--all)" if len(found) > SHOWN and not args.all else "") + ("" if found else ": nothing is on file, which is no proof that it is new"))
    for problem in unread:
        print(f"knowledge: {problem}", file=sys.stderr)
    return 2 if unread else code_of(found, words)

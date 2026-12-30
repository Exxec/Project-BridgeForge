"""`knowledge WORDS`: what is already known about something, how it was proved, where that holds, and whether it still does (ROADMAP-3 126.2).

It looks in what this repository keeps with evidence: the failure records (`docs/failures.d`, 116.1), the facts about the game (`docs/RC8_BEHAVIOUR.md`) and the bug classes
(`docs/BUG_CLASSES.md`); and in the handoffs on this machine (120.2), which are somebody's words and never an answer. Each find has one state:

- HOLDS: a failure whose remedy was proved by a test, seen on the build that is the target now;
- NAMES IT: a fact or a bug class whose text names the target build. No program can tell "confirmed there" from "not seen there": read it;
- OTHER BUILD: proved, but nobody wrote down that it was looked at on the target. Try it again before relying on it;
- STALE: what it rests on has changed: a remedy or test other than the proved one, a test that is gone, a registry row whose test file is gone;
- ONLY SAID: a suggestion or a handoff. Nobody proved it.

Every word must occur. Exit 0 only when something HOLDS or NAMES IT, 1 when nothing does, 2 when a source cannot be read. `suite-finish --known ID` puts a find in the handoff with the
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

from .failure_index import FOLDER as FAILURES, REGISTRY, VERIFIED, _problem_of, proved_of
from .paths import checkout_root

FACTS = Path("docs") / "RC8_BEHAVIOUR.md"
HOLDS, NAMES_IT, OTHER_BUILD, STALE, ONLY_SAID = "HOLDS", "NAMES IT", "OTHER BUILD", "STALE", "ONLY SAID"
ORDER = (HOLDS, NAMES_IT, OTHER_BUILD, STALE, ONLY_SAID)
SHOWN = 8
_BUILD = re.compile(r"(?<![\w-])(?:0\.\d+(?:\.\d+)?a-)?(RC\d+)(?![\w-])")
_FACT = re.compile(r"\| (RC8-\d+) \|")
_DATE = re.compile(r"20\d\d-\d\d-\d\d")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _builds(text: str) -> list[str]:
    """The builds a text names, newest last. `RC8-57` is a fact's name and no build."""
    return sorted({found[1] for found in _BUILD.finditer(text)}, key=lambda name: int(name[2:]))


def _test_exists(repo: Path, name: str) -> bool:
    """`tests.module.Class.test`, without importing it."""
    module, _, rest = name.removeprefix("tests.").partition(".")
    path = repo / "tests" / f"{module}.py"
    if not path.is_file():
        return False
    held: ast.AST = ast.parse(path.read_text(encoding="utf-8"))
    for part in filter(None, rest.split(".")):
        found = next((node for node in getattr(held, "body", []) if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name == part), None)
        if found is None:
            return False
        held = found
    return True


def _failures(repo: Path, target: str) -> list[dict]:
    rows = []
    for path in sorted((repo / FAILURES).glob("*.json")):
        text = path.read_text(encoding="utf-8")
        entry = json.loads(text)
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
        rows.append({"id": entry["id"], "kind": "failure", "state": state, "why": why, "scope": f"seen on {', '.join(builds) or 'no build'} with {', '.join(mods) or 'no mod named'}",
                     "text": f"{signature['exception']}: {signature['message'].rstrip('.')}. {entry['cause']} Remedy ({remedy['kind']}): {remedy['what']}", "search": text, "where": f"{FAILURES.as_posix()}/{path.name}", "hash": proved_of(entry)})
    return rows


def _by_build(text: str, target: str) -> tuple[str, str]:
    builds = _builds(text)
    return NAMES_IT if target.rpartition("-")[2] in builds else OTHER_BUILD, f"names {', '.join(builds)}" if builds else "names no build"


def _facts(repo: Path, target: str) -> list[dict]:
    rows = []
    for number, line in enumerate((repo / FACTS).read_text(encoding="utf-8").splitlines(), 1):
        if named := _FACT.match(line):
            cells = _cells(line)
            if len(cells) != 4 or not cells[2]:
                raise ValueError(f"{FACTS.as_posix()} line {number}: {named[1]} is not four cells with evidence in the third (write a | inside a cell as \\|)")
            state, scope = _by_build(" ".join(cells[1:3]), target)
            rows.append({"id": named[1], "kind": "fact", "state": state, "why": "", "scope": scope, "text": f"{cells[1]} Evidence: {cells[2]} Used by: {cells[3]}", "search": line, "where": f"{FACTS.as_posix()}:{number}", "hash": _hash(line)})
    return rows


def _classes(repo: Path, target: str) -> list[dict]:
    rows = []
    for number, line in enumerate((repo / REGISTRY).read_text(encoding="utf-8").splitlines(), 1):
        cells = _cells(line)
        if not line.startswith("|") or len(cells) < 6 or cells[0] == "Bug class" or set(cells[0]) <= {"-", ":", " "}:
            continue
        state, scope = _by_build(line, target)
        files = re.findall(r"`([\w./-]+\.(?:py|java))`", cells[4])
        gone = [name for name in files if not (repo / name).is_file()]
        rows.append({"id": cells[0].split()[0], "kind": "bug class", "state": STALE if gone else state, "why": f"its test {', '.join(gone)} is gone" if gone else "", "scope": f"{scope}; first in {cells[5]}",
                     "text": f"{cells[1]}. Cause: {cells[2]} Found by: {cells[3]}", "search": line, "where": f"{REGISTRY.as_posix()}:{number}", "hash": _hash(line)})
    return rows


def _handoffs(state: Path) -> list[dict]:
    from .suite_session import FOLDER, _is_note

    rows = []
    for path in sorted((state / FOLDER).glob("*.json"), reverse=True):
        note = json.loads(path.read_text(encoding="utf-8"))
        if not _is_note(note):
            raise ValueError(f"{path.name} is no handoff of schema version 1")
        for text in (note["next"], *note["evidence"], *note["pending"]):
            day = _DATE.match(str(note.get("created")))
            rows.append({"id": path.stem, "kind": "handoff", "state": ONLY_SAID, "why": "somebody's note, on this machine only", "scope": f"written {day[0] if day else 'at no known time'}", "text": text, "search": text,
                         "where": str(path), "hash": _hash(text)})
    return rows


def records(repo: Path, target: str) -> list[dict]:
    """Everything that is kept with evidence. A damaged source is an error: what it holds would be called unknown."""
    return [*_failures(repo, target), *_facts(repo, target), *_classes(repo, target)]


def find(rows: list[dict], words: list[str]) -> list[dict]:
    """The rows in which every word occurs, those that hold first."""
    wanted = [word.casefold() for word in words]
    return sorted((row for row in rows if all(word in row["search"].casefold() for word in wanted)), key=lambda row: ORDER.index(row["state"]))


def named(rows: list[dict], name: str) -> dict:
    found = [row for row in rows if row["id"].casefold() == name.casefold()]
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
    return f"{row['state']:11} {row['id']} ({row['scope']}{'; ' + row['why'] if row['why'] else ''}{changed}): {row['text'][:200]}"


def target_build() -> str:
    from .suite_health import current_target

    build = current_target()
    if not build:
        raise ValueError("no target build is set on this machine; name one with --build")
    return build


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("knowledge", help="what is already known about something, how it was proved, on which build, and whether that still holds: failure records, facts about the game, bug classes; exit 1 when nothing holds")
    parser.add_argument("words", nargs="+", metavar="WORD", help="every word must occur; a record's own name (F-..., RC8-57) also finds what refers to it")
    parser.add_argument("--build", help="the game build it must hold on (default: this machine's target)")
    parser.add_argument("--all", action="store_true", help=f"show every find, not the first {SHOWN}")
    parser.add_argument("--repo", type=Path, help="the checkout with the records (default: this one)")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import STATE_DIR_NAME
    from .suite_session import home_of

    try:
        repo = (args.repo or checkout_root()).resolve()
        words = " ".join(args.words).split()
        found = find([*records(repo, args.build or target_build()), *_handoffs(home_of(repo) / STATE_DIR_NAME)], words)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"knowledge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"schema_version": 1, "mode": "KNOWLEDGE", "found": [{key: value for key, value in row.items() if key != "search"} for row in found]}, indent=2, ensure_ascii=False))
    else:
        for row in found if args.all else found[:SHOWN]:
            print(f"{row['state']:11} {row['id']} ({row['kind']}; {row['scope']}{'; ' + row['why'] if row['why'] else ''}; {row['where']})\n    {row['text'][:600]}")
        print(f"{len(found)} find(s)" + (f", {len(found) - SHOWN} not shown (--all)" if len(found) > SHOWN and not args.all else "") + ("" if found else ": nothing is on file, which is no proof that it is new"))
    return 0 if any(row["state"] in (HOLDS, NAMES_IT) for row in found) else 1

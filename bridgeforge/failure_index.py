"""`failures`: was this failure seen before, what caused it, and is its remedy proved? (ROADMAP-3 116.1)

A failure's **signature** is its exception, its message and the first frames that are not a library's, without what differs from run to run and machine to machine:
folders, numbers, object hashes, line numbers, obfuscated names. A log's failures are compared with two sources:

- `docs/failures.d/*.json`, one file per signature: where it was seen (run, build, mods), its cause, its remedy, the regression test, and a state.
- `docs/BUG_CLASSES.md`: a row whose Symptom quotes the message. Those rows name a check by house rule, but not a signature.

`failures match LOG` answers per failure: SAME (the signature is on file), ALIKE (the same exception at the same place with another message, or the same message with
other names in it, or a registry row quotes it: read it, it may have another cause), or NEW. An ALIKE is never called known.

States: SUGGESTED (somebody's idea), VERIFIED (proved by `failures verify`), MANUAL (a person's decision, which no test can prove). `verify` proves a remedy on a copy:
a `code` remedy by its test, which must fail on the commit before it and pass on it and now; a `fixer` by a mod's copy (`--copy`), where the finding must be there before
and be gone after. What does not prove it leaves the state as it was. `match` changes nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from .safeio import atomic_write_json

FOLDER, REGISTRY = Path("docs") / "failures.d", Path("docs") / "BUG_CLASSES.md"
SAME, ALIKE, NEW = "SAME", "ALIKE", "NEW"
SUGGESTED, VERIFIED, MANUAL = "SUGGESTED", "VERIFIED", "MANUAL"
CODE, FIXER, BY_HAND = "code", "fixer", "manual"
FATAL_DIALOG = "Fatal dialog"
FRAMES = 4
QUOTED_WORDS = 4  # a shorter quotation in the registry, such as `SecurityException`, says too little to compare by
TEST_SECONDS = 1800
_NOT_THE_PLACE = ("java.", "javax.", "jdk.", "sun.", "org.json.")  # they throw for whoever called them
_FRAME = re.compile(r"^\s*at\s+(?:[\w.@-]+/)*([\w.$<>]+)\(")
_KEYWORDS = frozenset("abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new "
                      "null package private protected public return short static super switch synchronized this throw throws transient try void volatile while".split())
_ODD = "ÒÓÔÕÖòóôõö"  # letters only the obfuscator uses
_OBFUSCATED = re.compile(rf"\b[oO0{_ODD}]{{3,}}\b|\b\w*[{_ODD}]\w*\b")
_DIALOG_END, _DIALOG_CAUSE = "Check starsector.log for more info.", " Cause: "
_CLASS = re.compile(r"((?:[a-z]\w*\.)+[A-Z][\w$]*(?:Exception|Error)): ?")
_NAMES = re.compile(r"\[[^\]]*\]|\"[^\"]*\"|'[^']*'|\([^)]*\)")
_TEST = re.compile(r"tests\.[\w.]+")


def _plain(text: str) -> str:
    """A message without this machine's folders and this run's numbers. A file keeps its own name."""
    text = _OBFUSCATED.sub("~", text)
    text = re.sub(r"[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n\[\]]+[\\/])*", "", text)
    text = re.sub(r"(?<![\w.])/(?:[\w.+-]+/)+", "", text)
    text = re.sub(r"@[0-9a-f]{4,16}\b|\b0x[0-9a-fA-F]+\b|\b[0-9a-f]{12,64}\b", "#", text)
    text = re.sub(r"(?<![\w.])-?\d+(?:[.,:]\d+)*(?![\w.])", "#", text)
    return " ".join(text.split())


def _frame(line: str) -> str | None:
    """Class and method, or None for a library that throws for its caller. An obfuscated name is another one in the next build of the game."""
    match = _FRAME.match(line)
    if match is None or match[1].startswith(_NOT_THE_PLACE):
        return None
    parts = ["~" if part in _KEYWORDS or len(part) < 3 and match[1].startswith("com.fs.starfarer.") and part != "fs" or _OBFUSCATED.fullmatch(part) else part for part in re.split(r"[.$]", re.sub(r"\d+$|\$\d+(?=[.$])", "", match[1]))]
    return ".".join(part for part in parts if part)


def _unwrapped(exception: str, message: str) -> tuple[str, str]:
    """An exception that only passes another one on says that one's name and message as its own."""
    while match := _CLASS.match(message):
        exception, message = match[1], message[match.end():]
    return exception, message.strip()


def signature_of(exception: str, message: str, frames: list[str]) -> dict:
    exception, message = _unwrapped(exception, message)
    parts: list[list[str]] = [[]]
    for line in frames:
        if line.lstrip().startswith("Caused by:"):
            parts.append([])
        elif name := _frame(line):
            parts[-1].append(name)
    began = next((part for part in reversed(parts) if part), [])  # the innermost cause that has a place at all
    return {"exception": exception.rpartition(".")[2], "message": _plain(message), "frames": began[:FRAMES]}


def place_of(signature: dict) -> str | None:
    """The first frame whose class and method both have a readable name."""
    return next((frame for frame in signature["frames"] if "~" not in frame.split(".")[-2:]), None)


def id_of(signature: dict) -> str:
    return "F-" + hashlib.sha256(json.dumps([signature["exception"], signature["message"], place_of(signature)], ensure_ascii=False).encode("utf-8")).hexdigest()[:10]


def of_dialog(text: str) -> tuple[str, str]:
    """(exception, message) of a Fatal dialog, which wraps the exception in others, says its message twice and ends with the same sentence."""
    said = text.strip().removeprefix("Fatal:").strip().removesuffix(_DIALOG_END).strip()
    said = said.partition(_DIALOG_CAUSE)[0] if _DIALOG_CAUSE in said else said
    return _unwrapped(FATAL_DIALOG, said)


def failures_in(log: Path) -> list[dict]:
    """Each different failure of a run's log, its dialogs and its error output: {"id", "signature", "said", "count"}. Raises ValueError for a file without a line."""
    from .log_triage import _classify_event, _dialogs, _exception_of, _file_beside, _game_threads, _iter_events_and_milestones, _jvm_crashes_beside, _stderr_events

    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    if not any(line.strip() for line in lines):
        raise ValueError(f"{log} is empty")
    threads = _game_threads(lines)
    found: dict[str, dict] = {}

    def add(exception: str, message: str, frames: list[str]) -> None:
        signature = signature_of(exception, message, frames)
        row = found.setdefault(id_of(signature), {"id": id_of(signature), "signature": signature, "said": f"{exception}: {message}"[:300], "count": 0})
        row["count"] += 1

    for event in [*_iter_events_and_milestones(lines)[0], *_stderr_events(log)]:
        category = _classify_event(event, (), threads)["category"]
        named = _exception_of(event)
        if category == "KNOWN-NOISE" or named is None and category != "FATAL":
            continue
        exception, message = named or (event.level, event.head_message)
        add(exception, message, event.frames)
    windows = _file_beside(log, ".windows.txt")
    for dialog in _dialogs(windows)[0] if windows else []:
        exception, message = of_dialog(str(dialog["message"]))
        if not any(row["signature"]["message"] == _plain(message) for row in found.values()):  # the log has it too, with its stack
            add(exception, message, [])
    for crash in _jvm_crashes_beside(log, None):
        if crash["during_this_log"]:
            add("JVM crash", str(crash["message"]), [])
    return list(found.values())


def _problem_of(entry: object) -> str | None:
    if not isinstance(entry, dict) or entry.get("schema_version") != 1 or entry.get("kind") != "failure":
        return "is no failure record of schema version 1"
    signature, remedy = entry.get("signature"), entry.get("remedy")
    if not isinstance(signature, dict) or not all(isinstance(signature.get(key), str) for key in ("exception", "message")) or not isinstance(signature.get("frames"), list):
        return "has no whole signature"
    if entry.get("id") != id_of(signature):
        return "has an id that is not its signature's"
    if entry.get("state") not in (SUGGESTED, VERIFIED, MANUAL) or not isinstance(remedy, dict) or remedy.get("kind") not in (CODE, FIXER, BY_HAND):
        return "has no state or no remedy that is known here"
    if (entry["state"] == MANUAL) != (remedy["kind"] == BY_HAND) or entry["state"] == VERIFIED and not entry.get("verified"):
        return f"cannot be {entry['state']} with a {remedy['kind']} remedy and what it holds as proof"
    return None if isinstance(entry.get("seen"), list) and isinstance(entry.get("cause"), str) else "does not say where it was seen or why"


def read_index(repo: Path) -> dict[str, dict]:
    """Every record; a damaged one is an error, for its failure would be called NEW."""
    found = {}
    for path in sorted((repo / FOLDER).glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        if problem := _problem_of(entry):
            raise ValueError(f"{path.name} {problem}")
        found[entry["id"]] = entry
    return found


def registry(repo: Path) -> list[dict]:
    """The rows of docs/BUG_CLASSES.md whose Symptom quotes a message: {"name", "pattern", "cause", "check", "test"}."""
    rows = []
    for line in (repo / REGISTRY).read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 6:
            continue
        for quoted in re.findall(r"`([^`]+)`", cells[1]):
            said = quoted.partition(": ")[2] or quoted  # what stands before it is the class or "Fatal"
            if len(said.split()) >= QUOTED_WORDS:
                pattern = r"\s*".join(".*" if part in ("...", "<id>") else re.escape(part) for part in re.findall(r"\.\.\.|<id>|[^\s<.]+|[<.]", said))
                rows.append({"name": cells[0], "pattern": re.compile(pattern, re.IGNORECASE), "cause": cells[2], "check": cells[3], "test": cells[4]})
    return rows


def judge(failure: dict, index: dict[str, dict], rows: list[dict]) -> dict:
    """The failure with "answer", the records it is like, and in what they differ."""
    if failure["id"] in index:
        return {**failure, "answer": SAME, "records": [index[failure["id"]]], "why": None}
    here = failure["signature"]
    alike, why = [], []
    for entry in index.values():
        there = entry["signature"]
        if here["exception"] == there["exception"] and place_of(here) and place_of(here) == place_of(there):
            alike.append(entry)
            why.append(f"{entry['id']}: the same place, another message")
        elif here["exception"] == there["exception"] and here["message"] and _NAMES.sub("<>", here["message"]) == _NAMES.sub("<>", there["message"]):
            alike.append(entry)
            why.append(f"{entry['id']}: the same message " + ("with other names in it" if here["message"] != there["message"] else "from another place"))
    quoted = [row for row in rows if row["pattern"].search(failure["said"])]
    why += [f"{row['name']}: the registry quotes this message" for row in quoted]
    return {**failure, "answer": ALIKE if why else NEW, "records": alike, "registry": [{key: row[key] for key in ("name", "cause", "check", "test")} for row in quoted], "why": why}


def match(repo: Path, logs: list[Path]) -> list[dict]:
    index, rows = read_index(repo), registry(repo)
    return [{"log": str(log), "failures": [judge(failure, index, rows) for failure in failures_in(log)]} for log in logs]


def lines_of(judged: dict) -> list[str]:
    lines = [f"{judged['answer']:5} {judged['id']} x{judged['count']} {judged['said'][:200]}"]
    for entry in judged["records"]:
        remedy = entry["remedy"]
        lines.append(f"      {entry['id']} {entry['state']}: {entry['cause']} Remedy ({remedy['kind']}): {remedy['what']}" + (f"; test {entry['test']}" if entry.get("test") else ""))
    lines += [f"      {row['name']}: {row['cause']} Check: {row['check']}" for row in judged.get("registry", [])]
    return lines + [f"      {text}" for text in judged["why"] or []]


def add(repo: Path, failure: dict, cause: str, remedy: dict, test: str | None, seen: dict) -> Path:
    """Write a record, or add where it was seen to the one there is. A cause or remedy on file is never written over."""
    path, index = repo / FOLDER / f"{failure['id']}.json", read_index(repo)
    old = index.get(failure["id"])
    if old:
        if (cause and cause != old["cause"]) or (remedy["what"] and remedy != old["remedy"]):
            raise ValueError(f"{path.name} has a cause and a remedy; change them there, as a change somebody reviews")
        entry = {**old, "seen": [*old["seen"], *([seen] if seen not in old["seen"] else [])]}
    else:
        if not cause or not remedy["what"]:
            raise ValueError("a new record needs --cause and --remedy")
        entry = {"schema_version": 1, "kind": "failure", "id": failure["id"], "signature": failure["signature"], "seen": [seen], "cause": cause, "remedy": remedy, "test": test,
                 "state": MANUAL if remedy["kind"] == BY_HAND else SUGGESTED, "verified": None}
    if problem := _problem_of(entry):
        raise ValueError(f"the record {problem}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return atomic_write_json(path, entry, indent=2)


def _test_at(repo: Path, commit: str, test: str, tests_of: str, work: Path, name: str) -> tuple[bool | None, str]:
    """(whether the test passes on a clone at `commit` with the tests of `tests_of`, or None when it did not run; the end of what it said)."""
    from .contract_check import project_environment
    from .suite_restore import _run_git, clone_at

    folder = work / name
    clone_at(repo, commit, folder)
    _run_git("-C", str(folder), "checkout", "-q", tests_of, "--", "tests")
    done = subprocess.run([sys.executable, "-m", "unittest", test], cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TEST_SECONDS, check=False, env=project_environment())
    said = done.stderr.strip()[-400:]
    ran = re.search(r"^Ran (\d+) tests?", done.stderr, re.MULTILINE)
    if ran is None or ran[1] == "0" or "unittest.loader._FailedTest" in done.stderr or re.search(r"skipped=\d", done.stderr):
        return None, said or f"exit code {done.returncode}"
    return done.returncode == 0, said


def prove_code(repo: Path, entry: dict, work: Path) -> str:
    """The proof in words. Raises ValueError with why it is none."""
    from .suite_restore import SHA
    from .worktrees import git_of

    commit, test = str(entry["remedy"].get("commit") or ""), str(entry.get("test") or "")
    if not SHA.fullmatch(commit) or not _TEST.fullmatch(test):
        raise ValueError("a code remedy is proved by its commit (40 digits) and a test (tests.module.Class.test); the record lacks one")
    now = git_of(repo, "rev-parse", "HEAD").strip()
    for name, where, tests_of, wanted in (("before", f"{commit}^", commit, False), ("with", commit, commit, True), ("now", now, now, True)):
        passes, said = _test_at(repo, where, test, tests_of, work, name)
        if passes is not wanted:
            raise ValueError({"before": "the test does not fail without the remedy", "with": "the test does not pass with the remedy", "now": f"the test does not pass at {now[:12]}"}[name]
                             + (" (it did not run)" if passes is None else "") + f": {said}")
    return f"{test} fails on {commit[:12]}^ and passes on it and on {now[:12]}"


def prove_fixer(entry: dict, mod: Path, work: Path) -> str:
    """Try the fixer on a copy of a mod that has the fault."""
    from .fixers import apply_fix, compute_fix
    from .fixers.common import FixerError
    from .scan.scanner import scan_mod

    finding, copy = str(entry["remedy"]["what"]), work / "mod"
    shutil.copytree(mod, copy)
    plan = compute_fix(copy, finding)  # refuses when there is nothing to change: then the copy proves nothing
    apply_fix(plan)
    try:
        left = compute_fix(copy, finding).changes
    except FixerError as exc:  # each fixer has its own words for "nothing to change", so the scan is asked too
        after = str(exc)
    else:
        raise ValueError(f"{finding} still finds {len(left)} file(s) to change after it was applied")
    if named := [found.file or found.explanation for found in scan_mod(copy).findings if found.id == finding]:
        raise ValueError(f"the scan still reports {finding} after it was applied: {named[0]}")
    return f"{finding} changed {len(plan.changes)} file(s) in a copy of {mod.name}; asked again it said: {after}. Whether the game accepts it only a run shows"


def verify(repo: Path, name: str, mod: Path | None) -> dict:
    """The record, VERIFIED with its proof. Raises ValueError when nothing is proved; the record then stays as it was."""
    entry = read_index(repo).get(name)
    if entry is None:
        raise ValueError(f"no record {name}")
    if entry["remedy"]["kind"] == BY_HAND:
        raise ValueError(f"{name} is a person's decision; no test proves it")
    if entry["remedy"]["kind"] == FIXER and mod is None:
        raise ValueError("a fixer is proved on a mod that has the fault: --copy FOLDER")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held:
        proof = prove_code(repo, entry, Path(held)) if entry["remedy"]["kind"] == CODE else prove_fixer(entry, Path(str(mod)), Path(held))
    entry = {**entry, "state": VERIFIED, "verified": {"date": date.today().isoformat(), "how": proof}}
    atomic_write_json(repo / FOLDER / f"{name}.json", entry, indent=2)
    return entry


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("failures", help="was a failure in a log seen before, what caused it and is its remedy proved: a record per failure in docs/failures.d, and the bug-class registry")
    actions = parser.add_subparsers(dest="failures_action", required=True)
    find = actions.add_parser("match", help="compare the failures of a run's log with the ones on file; exit 1 when one is not proved to be known, 2 when a log cannot be read")
    find.add_argument("logs", type=Path, nargs="+", metavar="LOG")
    listing = actions.add_parser("list", help="the records and their state")
    new = actions.add_parser("add", help="put a failure of a log on file as a suggestion, or add where it was seen to its record")
    new.add_argument("log", type=Path)
    new.add_argument("--id", help="which failure, as `match` names it (needed when the log has more than one)")
    new.add_argument("--cause", default="", metavar="TEXT")
    new.add_argument("--remedy", default="", metavar="TEXT", help="what was changed; for a fixer the finding's id")
    new.add_argument("--kind", choices=(CODE, FIXER, BY_HAND), default=CODE, help="code: a commit of this repository with a test; fixer: a BridgeForge fixer; manual: a person's decision")
    new.add_argument("--commit", help="the commit that holds a code remedy (40 digits)")
    new.add_argument("--test", metavar="tests.MODULE.CLASS.TEST")
    new.add_argument("--run", required=True, metavar="TESTID", help="the run it was seen in")
    new.add_argument("--build", required=True, metavar="BUILD", help="the game build of that run")
    new.add_argument("--mod", action="append", default=[], metavar="ID=VERSION")
    prove = actions.add_parser("verify", help="prove a remedy on a copy: the test fails without it and passes with it, or the fixer clears a mod's copy")
    prove.add_argument("id")
    prove.add_argument("--copy", type=Path, metavar="FOLDER", help="a mod with the fault, for a fixer; it is copied, never changed")
    for one in (find, listing, new, prove):
        one.add_argument("--repo", type=Path, help="the checkout with the records (default: this one)")
        one.add_argument("--json", action="store_true")


def _add_from(args: argparse.Namespace, repo: Path) -> dict:
    found = failures_in(args.log)
    chosen = [failure for failure in found if args.id in (None, failure["id"])]
    if len(chosen) != 1:
        raise ValueError(f"name one failure with --id: {', '.join(failure['id'] for failure in found) or 'the log has none'}")
    mods = dict(sorted(text.split("=", 1) for text in args.mod if "=" in text))
    if len(mods) != len(args.mod):
        raise ValueError("--mod is ID=VERSION, each mod once")
    remedy = {"kind": args.kind, "what": args.remedy, **({"commit": args.commit} if args.commit else {})}
    path = add(repo, chosen[0], args.cause, remedy, args.test, {"run": args.run, "build": args.build, "mods": mods})
    return {"written": str(path)}


def run_cli(args: argparse.Namespace) -> int:
    from .paths import checkout_root

    repo = (args.repo or checkout_root()).resolve()
    code, lines = 0, []
    try:
        result: Any
        if args.failures_action == "match":
            result = match(repo, args.logs)
            judged = [failure for log in result for failure in log["failures"]]
            for log in result:
                lines += [f"{os.path.basename(log['log'])}: {len(log['failures'])} different failure(s)" + ("" if log["failures"] else "; that alone does not say the run went well"), *(line for failure in log["failures"] for line in lines_of(failure))]
            code = 0 if all(failure["answer"] == SAME and failure["records"][0]["state"] != SUGGESTED for failure in judged) else 1
        elif args.failures_action == "list":
            result = list(read_index(repo).values())
            lines = [f"{entry['id']} {entry['state']:9} {entry['signature']['exception']}: {entry['signature']['message'][:100]} ({len(entry['seen'])} run(s))" for entry in result] or ["No records."]
        elif args.failures_action == "add":
            result = _add_from(args, repo)
            lines = [f"written: {result['written']}"]
        else:
            result = verify(repo, args.id, args.copy)
            lines = [f"{VERIFIED} {args.id}: {result['verified']['how']}"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"failures: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(lines))
    return code

"""`failures`: was this failure seen before, what caused it, and is its remedy proved? (ROADMAP-3 116.1)

A log's failures are compared by their **signature** (`failure_signature.py`), which is the same on every machine and build, with two sources:

- `docs/failures.d/*.json`, one file per signature: where it was seen (run, build, mods), its cause, its remedy, the regression test, and a state.
- `docs/BUG_CLASSES.md`: a row whose Symptom quotes the message. Those rows name a check by house rule, but not a signature.

`failures match LOG` answers per failure: SAME (the signature is on file), ALIKE (the same exception at the same place with another message, or the same message with
other names in it, or a registry row quotes it: read it, it may have another cause), or NEW. An ALIKE is never called known.

States: SUGGESTED (somebody's idea), VERIFIED (proved by `failures verify`), MANUAL (a person's decision, which no test can prove). `verify` proves a remedy on a copy:
a `code` remedy by its test, which must fail on the commit before it (an assertion, not a missing module) and pass on it and now; a `fixer` by a mod's copy (`--copy`),
where the scan must report the finding before and not after. What does not prove it leaves the state as it was, and a remedy or test changed later needs a new proof.
`match` changes nothing. The records are public, so one that would name a person's folder or machine is not written.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from .failure_signature import FATAL_DIALOG, id_of, of_dialog, place_of, problem_with, says_too_little, signature_of
from .safeio import atomic_write_json

FOLDER, REGISTRY = Path("docs") / "failures.d", Path("docs") / "BUG_CLASSES.md"
SAME, ALIKE, NEW = "SAME", "ALIKE", "NEW"
SUGGESTED, VERIFIED, MANUAL = "SUGGESTED", "VERIFIED", "MANUAL"
CODE, FIXER, BY_HAND = "code", "fixer", "manual"
QUOTED_WORDS = 4  # a shorter quotation in the registry, such as `SecurityException`, says too little to compare by
TEST_SECONDS = 1800
_NAMES = re.compile(r"\[[^\]]*\]|\"[^\"]*\"|'[^']*'|\([^)]*\)")
_TEST = re.compile(r"tests\.[\w.]+")


def failures_in(log: Path, first_line: int = 1) -> tuple[list[dict], list[str]]:
    """(each different failure of a run's log, its dialogs and its error output: {"id", "signature", "said", "count", "fatal"}, the dialogs nobody can judge).
    Raises ValueError for a file that is no log of a game."""
    from .log_triage import LINE_RE, _classify_event, _dialogs, _exception_of, _file_beside, _game_threads, _iter_events_and_milestones, _jvm_crashes_beside, _stderr_events

    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()[first_line - 1:]
    if not any(LINE_RE.match(line) for line in lines):
        raise ValueError(f"{log} has no line of a game's log")
    threads = _game_threads(lines)
    found: dict[str, dict] = {}

    def add(exception: str, message: str, frames: list[str], fatal: bool) -> None:
        signature = signature_of(exception, message, frames)
        row = found.setdefault(id_of(signature), {"id": id_of(signature), "signature": signature, "said": f"{exception}: {message}"[:300], "count": 0, "fatal": False})
        row.update(count=row["count"] + 1, fatal=row["fatal"] or fatal)

    def in_the_log(exception: str, message: str) -> bool:
        """The log has the dialog's failure too, with its stack."""
        dialog = signature_of(exception, message, [])
        if not re.search(r"\w", dialog["message"].replace("null", "")):
            return False
        wanted = {"message": dialog["message"], **({"exception": dialog["exception"]} if exception != FATAL_DIALOG else {})}
        return any(wanted.items() <= part.items() for row in found.values() if row["fatal"] for part in (row["signature"], row["signature"]["cause"] or {}))

    for event in [*_iter_events_and_milestones(lines)[0], *_stderr_events(log)]:
        category = _classify_event(event, (), threads)["category"]
        named = _exception_of(event)
        if category == "KNOWN-NOISE" or named is None and category != "FATAL":
            continue
        exception, message = named or (event.level, event.head_message)
        add(exception, message, event.frames, category == "FATAL")
    windows = _file_beside(log, ".windows.txt")
    fatals, unknown = _dialogs(windows) if windows else ([], [])
    for dialog in fatals:
        exception, message = of_dialog(str(dialog["message"]))
        if not in_the_log(exception, message):
            add(exception, message, [], True)
    for crash in _jvm_crashes_beside(log, None):
        if crash["during_this_log"]:
            add("JVM crash", str(crash["message"]), [], True)
    return list(found.values()), [f"'{dialog['title']}': {dialog['message']}" for dialog in unknown]


def proved_of(entry: dict) -> str:
    """What a proof was made with. A record whose remedy or test was changed afterwards is not proved any more."""
    return hashlib.sha256(json.dumps([entry["remedy"], entry.get("test")], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _problem_of(entry: object, name: str) -> str | None:
    if not isinstance(entry, dict) or entry.get("schema_version") != 1 or entry.get("kind") != "failure":
        return "is no failure record of schema version 1"
    signature, remedy, proof = entry.get("signature"), entry.get("remedy"), entry.get("verified")
    if problem := problem_with(signature):
        return problem
    assert isinstance(signature, dict)
    if not entry.get("id") == id_of(signature) == name:
        return "has an id that is not its signature's or not its file's"
    if entry.get("state") not in (SUGGESTED, VERIFIED, MANUAL) or not isinstance(remedy, dict) or remedy.get("kind") not in (CODE, FIXER, BY_HAND):
        return "has no state or no remedy that is known here"
    if not all(isinstance(value, str) and value for value in (entry.get("cause"), remedy.get("what"))) or not isinstance(entry.get("test"), (str, type(None))) or not isinstance(remedy.get("commit"), (str, type(None))):
        return "does not say in words why it happened and what remedies it"
    if (entry["state"] == MANUAL) != (remedy["kind"] == BY_HAND):
        return f"cannot be {entry['state']} with a {remedy['kind']} remedy"
    if entry["state"] == VERIFIED and (not isinstance(proof, dict) or proof.get("of") != proved_of(entry)):
        return "is VERIFIED without a proof of the remedy and test it names now: `failures verify` it again"
    seen = entry.get("seen")
    return None if isinstance(seen, list) and all(isinstance(one, dict) for one in seen) else "does not say where it was seen"


def _file(repo: Path, entry: dict) -> Path:
    """Write a record. These files are public: what names this machine or its user is refused."""
    text = json.dumps(entry, ensure_ascii=False)
    names = [re.escape(name) for name in {getpass.getuser(), platform.node(), Path.home().name} if len(name) > 2]
    if private := re.search(r"[A-Za-z]:\\\\|/home/|[\\/]Users[\\/]" + "".join(rf"|(?<!\w){name}(?!\w)" for name in names), text, re.IGNORECASE):
        raise ValueError(f"the record would name a person's folder or machine: ...{text[max(0, private.start() - 40):private.end() + 20]}...")
    if problem := _problem_of(entry, entry["id"]):
        raise ValueError(f"the record {problem}")
    path = repo / FOLDER / f"{entry['id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return atomic_write_json(path, entry, indent=2)


def read_index(repo: Path) -> dict[str, dict]:
    """Every record; a damaged one is an error, for its failure would be called NEW."""
    found = {}
    for path in sorted((repo / FOLDER).glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        if problem := _problem_of(entry, path.stem):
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
    if says_too_little(failure["signature"]):
        return {**failure, "answer": NEW, "records": [], "why": ["it has no message and no readable place, so nothing can be said about it"]}
    if failure["id"] in index:
        return {**failure, "answer": SAME, "records": [index[failure["id"]]], "why": None}
    here = failure["signature"]
    alike, why = [], []
    for entry in index.values():
        there = entry["signature"]
        if here["exception"] == there["exception"] and place_of(here) and place_of(here) == place_of(there):
            alike.append(entry)
            why.append(f"{entry['id']}: the same place, another message or cause")
        elif here["exception"] == there["exception"] and here["message"] and _NAMES.sub("<>", here["message"]) == _NAMES.sub("<>", there["message"]):
            alike.append(entry)
            why.append(f"{entry['id']}: the same message " + ("with other names in it" if here["message"] != there["message"] else "from another place or with another cause"))
    quoted = [row for row in rows if row["pattern"].search(failure["said"])]
    why += [f"{row['name']}: the registry quotes this message" for row in quoted]
    return {**failure, "answer": ALIKE if why else NEW, "records": alike, "registry": [{key: row[key] for key in ("name", "cause", "check", "test")} for row in quoted], "why": why}


def match(repo: Path, logs: list[Path], first_line: int = 1) -> list[dict]:
    index, rows, result = read_index(repo), registry(repo), []
    for log in logs:
        failures, unknown = failures_in(log, first_line)
        result.append({"log": str(log), "failures": [judge(failure, index, rows) for failure in sorted(failures, key=lambda failure: not failure["fatal"])], "unknown_dialogs": unknown})
    return result


def lines_of(judged: dict) -> list[str]:
    lines = [f"{judged['answer']:5} {judged['id']} {'FATAL ' if judged['fatal'] else ''}x{judged['count']} {judged['said'][:200]}"]
    for entry in judged["records"]:
        remedy = entry["remedy"]
        lines.append(f"      {entry['id']} {entry['state']}: {entry['cause']} Remedy ({remedy['kind']}): {remedy['what']}" + (f"; test {entry['test']}" if entry.get("test") else ""))
    lines += [f"      {row['name']}: {row['cause']} Check: {row['check']}" for row in judged.get("registry", [])]
    return lines + [f"      {text}" for text in judged["why"] or []]


def add(repo: Path, failure: dict, cause: str, remedy: dict, test: str | None, seen: dict) -> Path:
    """Put a failure on file as a suggestion. One that is on file gets its new run, and what a suggestion still lacked; nothing it says is changed."""
    old = read_index(repo).get(failure["id"])
    if old is None:
        if not cause or not remedy["what"]:
            raise ValueError("a new record needs --cause and --remedy")
        return _file(repo, {"schema_version": 1, "kind": "failure", "id": failure["id"], "signature": failure["signature"], "seen": [seen], "cause": cause, "remedy": remedy, "test": test,
                            "state": MANUAL if remedy["kind"] == BY_HAND else SUGGESTED, "verified": None})
    asked = {"cause": cause or old["cause"], "what": remedy["what"] or old["remedy"]["what"], "kind": remedy["kind"] if remedy["what"] else old["remedy"]["kind"],
             "commit": remedy.get("commit") or old["remedy"].get("commit"), "test": test or old.get("test")}
    held = {"cause": old["cause"], "what": old["remedy"]["what"], "kind": old["remedy"]["kind"], "commit": old["remedy"].get("commit"), "test": old.get("test")}
    if other := [name for name in asked if held[name] and asked[name] != held[name]]:
        raise ValueError(f"{old['id']} has a {' and a '.join(other)} already; change it in the file, as a change somebody reviews")
    if asked != held and old["state"] != SUGGESTED:
        raise ValueError(f"{old['id']} is {old['state']}; only a suggestion is completed")
    whole = {**old["remedy"], **({"commit": asked["commit"]} if asked["commit"] else {})}
    return _file(repo, {**old, "remedy": whole, "test": asked["test"], "seen": [*old["seen"], *([seen] if seen not in old["seen"] else [])]})


def _test_at(repo: Path, commit: str, test: str, tests_of: str, work: Path, name: str) -> tuple[bool | None, str]:
    """(whether the test passes on a clone at `commit` with the tests of `tests_of`, or None when that says nothing: it did not run, or broke down before it could
    compare anything, as a test of a module that was not there yet does; the end of what it said)."""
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
    if done.returncode and not re.search(r"failures=\d", done.stderr):
        return None, said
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
                             + (" (it did not run, or broke down)" if passes is None else "") + f": {said}")
    return f"{test} fails on {commit[:12]}^ and passes on it and on {now[:12]}"


def prove_fixer(entry: dict, mod: Path, work: Path) -> str:
    """Try the fixer on a copy of a mod that has the fault: the scan must report it before and not after, and the fixer must leave nothing of it alone."""
    from .fixers import apply_fix, compute_fix
    from .scan.scanner import scan_mod

    def reported() -> int:
        return sum(found.id == finding for found in scan_mod(copy).findings)

    finding, copy = str(entry["remedy"]["what"]), work / "mod"
    shutil.copytree(mod, copy)
    before = reported()
    if not before:
        raise ValueError(f"the scan does not report {finding} in this mod, so nothing can show that it is gone")
    plan = compute_fix(copy, finding)
    if plan.notes:
        raise ValueError(f"{finding} left something alone: {plan.notes[0]}")
    apply_fix(plan)
    if after := reported():
        raise ValueError(f"the scan still reports {finding} {after} time(s) after it was applied")
    return f"{finding} changed {len(plan.changes)} file(s) in a copy of a mod; the scan reported it {before} time(s) before and not after. Whether the game accepts it only a run shows"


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
    entry = {**entry, "state": VERIFIED, "verified": {"date": date.today().isoformat(), "how": proof, "of": proved_of(entry)}}
    _file(repo, entry)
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
    found = failures_in(args.log)[0]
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
    from .contract_check import Inaccessible
    from .paths import checkout_root

    repo = (args.repo or checkout_root()).resolve()
    code, lines = 0, []
    try:
        result: Any
        if args.failures_action == "match":
            result = match(repo, args.logs)
            judged = [failure for log in result for failure in log["failures"]]
            for log in result:
                lines += [f"{os.path.basename(log['log'])}: {len(log['failures'])} different failure(s)" + ("" if log["failures"] else "; that alone does not say the run went well"), *(line for failure in log["failures"] for line in lines_of(failure)),
                          *(f"NEW   a dialog no rule knows; read it: {text}" for text in log["unknown_dialogs"])]
            code = 0 if all(failure["answer"] == SAME and failure["records"][0]["state"] != SUGGESTED for failure in judged) and not any(log["unknown_dialogs"] for log in result) else 1
        elif args.failures_action == "list":
            result = list(read_index(repo).values())
            lines = [f"{entry['id']} {entry['state']:9} {entry['signature']['exception']}: {entry['signature']['message'][:100]} ({len(entry['seen'])} run(s))" for entry in result] or ["No records."]
        elif args.failures_action == "add":
            result = _add_from(args, repo)
            lines = [f"written: {result['written']}"]
        else:
            result = verify(repo, args.id, args.copy)
            lines = [f"{VERIFIED} {args.id}: {result['verified']['how']}"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, Inaccessible) as exc:
        print(f"failures: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(lines))
    return code

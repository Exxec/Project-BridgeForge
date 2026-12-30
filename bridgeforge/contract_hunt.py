"""`contract-hunt`: which change broke a contract between two projects, and who else reads what it changed (ROADMAP-3 123.3).

`contract-check` says that a pair no longer fits. This takes the last pair of commits that fitted and the pair that does not, and asks each
question by running both ends (108.1's own check) in clones that are thrown away:

1. Does the old pair fit and the new one not? If not, there is nothing to hunt.
2. Which side is enough? BridgeForge moved alone, then the other project alone. This is the smallest case: one side's change, or, when neither
   alone breaks it, the two TOGETHER.
3. Which commit of that side, with the other one held still? `suite-bisect`'s search, over the main line.
4. The pair before that commit and the pair with it are run once more. Only when both answer as before is the commit named; `--replay FILE`
   runs those two pairs of a report again later.

A pair that breaks in another way than the new pair does, or gives no answer (a commit older than the check itself, a skipped test), says nothing
about this fault, and the search goes around it. The report names every consumer of what the guilty project produces, with its tests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from .agent_command import run_to_end
from .contract_check import BROKEN, GENE_CONSUMERS, LIMIT, OK, Inaccessible, project_environment
from .progress import Checkpoint, report
from .safeio import atomic_write_json, atomic_write_text
from .suite_bisect import BUDGET, CHANGED, ENDS, FAILED, FOUND, OTHER_FAILURE, PASSED, UNRESOLVED, BisectError, _discard, line_between, search
from .suite_graph import BRIDGEFORGE, EDGES, _git, _short, affected
from .suite_restore import address_of, clone_at, clone_history

CONTRACTS = {"spw-performance": "performance report", "bridgeforge-gene": "gene contract"}  # as contract-check names them, and as suite-graph does
_NO_READER_RUN = {consumer.repo for consumer in GENE_CONSUMERS if not consumer.tests}  # contract-check never calls these BROKEN, so there is nothing to hunt
OTHER_SIDES = {contract: tuple(sorted({edge.producer if edge.consumer == BRIDGEFORGE else edge.consumer for edge in EDGES if edge.what == what} - _NO_READER_RUN)) for contract, what in CONTRACTS.items()}
ALONE, TOGETHER = "ALONE", "TOGETHER"
NO_ANSWER = "NO_ANSWER"
STARTING = 120  # seconds for all of a check that is not the reader's tests
RUNS = 40
FEWEST_RUNS = 4  # both pairs, and each side moved alone
LAST_GOOD = "contract-last-good.json"
Pair = tuple[str, str]  # commits: BridgeForge's, the other project's
Ask = Callable[[Pair], dict]  # {"outcome", "detail"}

# Run in BridgeForge's checkout at the commit under test, so that its own writer or reader of the contract is what is judged.
_DRIVER = """
import json, os, shutil, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from bridgeforge import contract_check as check
contract, repo, folder, commit, here, work = sys.argv[1:]
def fetch(asked, target):
    if asked != repo:
        raise check.Inaccessible("not asked for")
    shutil.copytree(folder, target)
    return commit
row = next(row for row in check.check(fetch, here, Path(work)) if (row["contract"], row["repo"]) == (contract, repo))
print("ROW " + json.dumps(row))
"""


def signature(detail: str) -> str:
    """What failed, without what differs from commit to commit: the versions, and how far the pinned copy lies behind."""
    return re.sub(r"\b[0-9a-f]{8,64}\b", "#", detail.rpartition("its reader rejects the current contract: ")[2] or detail)


def asker(contract: str, repo: str, ours: Path, theirs: Path, work: Path, quiet: bool = False) -> Ask:
    """Run one pair in clones of its own."""
    asked = 0

    def ask(pair: Pair) -> dict:
        nonlocal asked
        began, asked = time.monotonic(), asked + 1
        folder = Path(tempfile.mkdtemp(prefix="pair-", dir=work))
        try:
            clone_at(ours, pair[0], folder / "bridgeforge")
            clone_at(theirs, pair[1], folder / "other")
            (folder / "work").mkdir()
            atomic_write_text(folder / "ask.py", _DRIVER)
            command = [sys.executable, str(folder / "ask.py"), contract, repo, str(folder / "other"), pair[1], pair[0], str(folder / "work")]
            # Longer than the limit the check gives the reader's tests: that one must end first, and say so.
            code, said = run_to_end(subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command), folder / "bridgeforge", LIMIT + STARTING, env=project_environment())
            told = next((line[4:] for line in said.splitlines() if line.startswith("ROW ")), None)
            why = f"no answer within {LIMIT + STARTING} s" if code is None else (said.strip().splitlines() or ["the check could not be run at this commit"])[-1][:300]
            row = json.loads(told) if told and code == 0 else {"outcome": NO_ANSWER, "detail": why}
        except Inaccessible as error:
            row = {"outcome": NO_ANSWER, "detail": str(error)}
        finally:
            _discard(folder, work)
        if not quiet:
            report(asked, asked, f"BridgeForge {pair[0][:8]}, {_short(repo)} {pair[1][:8]}", str(row["outcome"]), time.monotonic() - began)
        return {"outcome": row["outcome"], "detail": row["detail"]}

    return ask


def resuming(ask: Ask, saved: Checkpoint) -> Ask:
    """`ask`, with the answers of an interrupted or used-up call given again. Only the first time a pair is asked: the second time it is asked to see it once more."""
    asked: set[Pair] = set()

    def resumed(pair: Pair) -> dict:
        first, key = pair not in asked, " ".join(pair)
        asked.add(pair)
        if first and (row := saved.get(key)) is not None:
            return {**row, "kept": True}
        row = ask(pair)
        saved.add(key, row)
        return row

    return resumed


def _judged(row: dict, fault: str | None) -> str:
    if row["outcome"] == OK:
        return PASSED
    if row["outcome"] != BROKEN:
        return NO_ANSWER
    return FAILED if fault in (None, signature(row["detail"])) else OTHER_FAILURE


def hunt(good: Pair, bad: Pair, lines: tuple[Callable[[], list[str]], Callable[[], list[str]]], ask: Ask, runs: int = RUNS) -> dict:
    """`lines`: the main line between the two commits of each side, asked for only when that side is searched."""
    known: dict[Pair, dict] = {}

    def once(pair: Pair) -> dict:
        if pair not in known:
            known[pair] = ask(pair)
        return known[pair]

    def answer(stop: str, why: str | None, how: str | None = None, guilty: list[dict] | None = None) -> dict:
        # Nothing is named unless everything was: a commit whose two pairs were not seen a second time is only suspected.
        named = guilty or [] if stop == FOUND else [{**one, "first_bad": None, "last_good": None, "suspected": one["first_bad"]} for one in guilty or []]
        return {"stop": stop, "why": why, "how": how, "fault": fault, "guilty": named, "unclear": notes, "asked": [{"pair": list(pair), **row} for pair, row in known.items()]}

    broken, fault, notes = once(bad), None, []
    if broken["outcome"] != BROKEN:
        return answer(ENDS, f"the new pair is {broken['outcome']}, not {BROKEN}: {broken['detail']}")
    fault = signature(broken["detail"])
    if once(good)["outcome"] != OK:
        return answer(ENDS, f"the old pair is {once(good)['outcome']}, not {OK}: {once(good)['detail']}")
    mixed = {0: (bad[0], good[1]), 1: (good[0], bad[1])}
    moved = [side for side in (0, 1) if good[side] != bad[side]]
    enough = [side for side in moved if _judged(once(mixed[side]), fault) == FAILED]
    unclear = [side for side in moved if _judged(once(mixed[side]), fault) not in (PASSED, FAILED)]
    notes += [f"with only {'BridgeForge' if side == 0 else 'the other project'} moved there is no clear answer: {once(mixed[side])['detail']}" for side in unclear]
    if unclear and not enough:
        return answer(UNRESOLVED, "; ".join(notes))
    how = ALONE if enough else TOGETHER
    guilty = []
    for side in enough or moved:
        held = (good if enough else bad)[1 - side]
        found = _which(side, held, lines[side](), once, known, fault, runs - sum(not row.get("kept") for row in known.values()))
        guilty.append({"side": side, "held": held, **found})
        if found["stop"] != FOUND:
            return answer(found["stop"], found["why"], how, guilty)
    for one in guilty:
        for commit, wanted in ((one["last_good"], PASSED), (one["first_bad"], FAILED)):
            row = ask(_pair(one["side"], commit, one["held"]))
            if _judged(row, fault) != wanted:
                return answer(CHANGED, f"{commit[:12]} answered {wanted} and then {_judged(row, fault)}: the fault does not come every time", how, guilty)
    return answer(FOUND, None, how, guilty)


def _pair(side: int, commit: str, held: str) -> Pair:
    return (commit, held) if side == 0 else (held, commit)


def _which(side: int, held: str, commits: list[str], once: Ask, known: dict[Pair, dict], fault: str, runs: int) -> dict:
    def test(commit: str, _code: object) -> dict:
        pair = _pair(side, commit, held)
        new = pair not in known
        row = once(pair)
        return {"commit": commit, "outcome": _judged(row, fault), "runs": int(new and not row.get("kept")), "exit": 1, "said": row["detail"]}

    if runs < 1 and len(commits) > 2:
        return {"stop": BUDGET, "why": "every run was used before this side could be searched", "first_bad": None, "last_good": None, "range": []}
    found = search(commits, test, runs=max(runs, 1), cost=1)  # both ends are known by now and cost nothing
    return {key: found[key] for key in ("stop", "why", "first_bad", "last_good", "range")}


def replay(told: dict, ask: Ask) -> list[dict]:
    """The two decisive pairs of each guilty commit, run again: do they still answer as the report says?"""
    rows = []
    for one in told["guilty"]:
        for commit, wanted in ((one["last_good"], PASSED), (one["first_bad"], FAILED)):
            row = ask(_pair(one["side"], commit, one["held"]))
            rows.append({"commit": commit, "wanted": wanted, "answered": _judged(row, told["fault"]), "detail": row["detail"]})
    return rows


def readers_of(contract: str, producer: str) -> list[dict]:
    """Who uses what the guilty project makes: first those of this contract, then what lies behind them."""
    direct = [{"consumer": edge.consumer, "tests": list(edge.tests), "way": [producer, edge.consumer]} for edge in EDGES if edge.what == CONTRACTS[contract] and edge.producer == producer]
    seen = {producer, *(row["consumer"] for row in direct)}
    further = [{"consumer": row["consumer"], "tests": row["tests"], "way": [producer, *row["way"]]} for first in direct for row in affected(str(first["consumer"]))]
    for row in further:
        if row["consumer"] not in seen:
            seen.add(row["consumer"])
            direct.append(row)
    return direct


def remember(rows: list[dict], state: Path, clean: bool) -> list[str]:
    """Keep the commits of each pair that fits, for a later hunt. A checkout with changes is no commit, so nothing is kept from it."""
    path = state / LAST_GOOD
    kept: dict = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema_version": 1, "pairs": {}}
    fits = [row for row in rows if row["outcome"] == OK and row["commit"]] if clean else []
    pairs: dict[str, Any] = {**dict(kept["pairs"]), **{f"{row['contract']} {row['repo']}": {"bridgeforge": row["bridgeforge_commit"], "other": row["commit"], "date": date.today().isoformat()} for row in fits}}
    if fits:
        atomic_write_json(path, {**kept, "pairs": pairs})
    return [f"{row['contract']} {row['repo']}" for row in fits]


def last_good(contract: str, repo: str, state: Path) -> Pair:
    path = state / LAST_GOOD
    found = json.loads(path.read_text(encoding="utf-8"))["pairs"].get(f"{contract} {repo}") if path.is_file() else None
    if not found:
        raise BisectError("no pair that fitted is on record (`contract-check --remember` keeps them); name one with --good")
    return found["bridgeforge"], found["other"]


def render(result: dict) -> str:
    names = ("BridgeForge", _short(result["repo"]))
    lines = [f"{result['stop']}{': ' + result['why'] if result['why'] else ''}", f"the fault: {result['fault'] or 'none seen'}"]
    if result["how"]:
        lines.append("one project's change is enough" if result["how"] == ALONE else "neither project's change breaks it alone; it takes both")
    for one in result["guilty"]:
        if one["first_bad"]:
            lines.append(f"{names[one['side']]} {one['first_bad'][:12]} {result['subjects'].get(one['first_bad'], '')}")
            lines.append(f"  the one before it, {one['last_good'][:12]}, fits; {names[1 - one['side']]} was held at {one['held'][:12]}")
        elif one.get("suspected"):
            lines.append(f"{names[one['side']]}: suspected, not confirmed: {one['suspected'][:12]} {result['subjects'].get(one['suspected'], '')}")
        elif one["range"]:
            lines += [f"{names[one['side']]}: one of {len(one['range'])} commit(s)", *(f"  {row['commit'][:12]} {row['outcome'] or 'not tested':<14}{result['subjects'].get(row['commit'], '')}" for row in one["range"])]
    if result["stop"] == FOUND:
        lines += [f"not looked into: {note}" for note in result["unclear"]]
    if result["readers"]:
        lines += ["who else reads what it makes:", *(f"  {' -> '.join(map(_short, row['way']))}: {', '.join(row['tests'])}" for row in result["readers"])]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("contract-hunt", help="a pair of projects no longer fits: find out which side's change is enough, which commit it is, prove it by running both decisive pairs again, "
                                    "and list who else reads what that project makes; exit 0 only when a commit was named")
    parser.add_argument("contract", choices=sorted(CONTRACTS))
    parser.add_argument("repo", help="the other project, as contract-check names it: " + "; ".join(f"{contract}: {', '.join(repos)}" for contract, repos in OTHER_SIDES.items()))
    parser.add_argument("--good", nargs=2, metavar=("BRIDGEFORGE", "OTHER"), help="commits of a pair that fitted (default: the last one contract-check --remember kept)")
    parser.add_argument("--bad", nargs=2, default=["main", "main"], metavar=("BRIDGEFORGE", "OTHER"), help="the pair that does not fit (default: both main branches)")
    parser.add_argument("--from", dest="sources", action="append", default=[], metavar="PROJECT=FOLDER", help="clone this checkout instead of fetching the project from GitHub; repeatable")
    parser.add_argument("--runs", type=int, default=RUNS, help=f"pairs to run at the most, before the last two are run again (default {RUNS}, at least {FEWEST_RUNS}); the same call again goes on")
    parser.add_argument("--replay", type=Path, metavar="FILE", help="run the decisive pairs of an earlier report again; exit 0 when they answer as it says")
    parser.add_argument("--to", type=Path, metavar="DIR", help="where the report goes (default: bridgeforge-state/contract-hunt)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="no line per pair")


def _sources(given: list[str], repo: str, work: Path) -> tuple[Path, Path]:
    places = dict(text.split("=", 1) for text in given if "=" in text)
    unknown = [text for text in given if "=" not in text or text.split("=", 1)[0] not in (_short(BRIDGEFORGE), _short(repo))]
    if unknown:
        raise BisectError(f"--from: write {_short(BRIDGEFORGE)}=FOLDER or {_short(repo)}=FOLDER, not {unknown[0]}")
    for name in (BRIDGEFORGE, repo):
        place = places.get(_short(name))
        clone_history(str(Path(place).expanduser().resolve()) if place else address_of(name), work / _short(name))
    return work / _short(BRIDGEFORGE), work / _short(repo)


def _commit(source: Path, name: str) -> str:
    # The remote's branch first: a clone of a checkout holds that checkout's own branches as origin/NAME.
    found = next((found for spelled in (f"origin/{name}", name) if not name.startswith("-") and (found := _git(source, "rev-parse", "--verify", "--quiet", f"{spelled}^{{commit}}"))), None)
    if found is None:
        raise BisectError(f"{name} is no commit of {source.name}")
    return found


def _hunt(args: argparse.Namespace, work: Path, state: Path) -> dict:
    if args.repo not in OTHER_SIDES[args.contract]:
        raise BisectError(f"{args.repo} is not a side to hunt on of {args.contract}: {', '.join(OTHER_SIDES[args.contract])}")
    if args.runs < FEWEST_RUNS:
        raise BisectError(f"--runs: at least {FEWEST_RUNS}, to see both pairs and each side moved alone")
    ours, theirs = _sources(args.sources, args.repo, work)
    ask = asker(args.contract, args.repo, ours, theirs, work, args.quiet or args.json)
    good_names = tuple(args.good) if args.good else last_good(args.contract, args.repo, state)
    good, bad = ((_commit(ours, pair[0]), _commit(theirs, pair[1])) for pair in (good_names, args.bad))
    if good == bad:
        raise BisectError("both pairs are the same commits")
    out = args.to or state / "contract-hunt"
    name = f"{args.contract}-{_short(args.repo)}-{hashlib.sha256(json.dumps([good, bad]).encode()).hexdigest()[:10]}"
    asked = {"contract": args.contract, "repo": args.repo, "good": list(good), "bad": list(bad), "python": sys.version}
    with Checkpoint(out / f"{name}.partial.jsonl", asked) as saved:
        found = hunt(good, bad, (lambda: line_between(ours, good[0], bad[0]), lambda: line_between(theirs, good[1], bad[1])), resuming(ask, saved), args.runs)
        result = {"schema_version": 1, "mode": "CONTRACT_HUNT", "contract": args.contract, "repo": args.repo, "good": list(good), "bad": list(bad), **found}
        result = {**result, "subjects": _subjects(found["guilty"], (ours, theirs)), "readers": _readers(args, found["guilty"])}
        written = atomic_write_json(out / f"{name}.json", result)
        if found["stop"] != BUDGET:
            saved.finish()  # only now: until the report is there, the answers are nowhere else
    return {**result, "written": str(written)}


def _subjects(guilty: list[dict], sources: tuple[Path, Path]) -> dict[str, str]:
    commits = {(one["side"], commit) for one in guilty for commit in (one["first_bad"], one.get("suspected"), *(row["commit"] for row in one["range"])) if commit}
    return {commit: _git(sources[side], "log", "-1", "--format=%s", commit) or "" for side, commit in sorted(commits)}


def _readers(args: argparse.Namespace, guilty: list[dict]) -> list[dict]:
    makers = {edge.producer for edge in EDGES if edge.what == CONTRACTS[args.contract]} & {(BRIDGEFORGE, args.repo)[one["side"]] for one in guilty}
    return [row for maker in sorted(makers) for row in readers_of(args.contract, maker)]


def _replay(args: argparse.Namespace, work: Path) -> int:
    told = json.loads(args.replay.read_text(encoding="utf-8"))
    if not isinstance(told, dict) or told.get("mode") != "CONTRACT_HUNT" or told.get("stop") != FOUND or (told["contract"], told["repo"]) != (args.contract, args.repo):
        raise BisectError(f"{args.replay} names no guilty commit for {args.contract} and {args.repo}")
    ours, theirs = _sources(args.sources, args.repo, work)
    rows = replay(told, asker(args.contract, args.repo, ours, theirs, work, quiet=True))
    print(json.dumps(rows, indent=2) if args.json else "\n".join(f"{row['commit'][:12]} {row['answered']}, as reported" if row["answered"] == row["wanted"] else
                                                                 f"{row['commit'][:12]} {row['answered']}, the report says {row['wanted']}: {row['detail']}" for row in rows))
    return 0 if all(row["answered"] == row["wanted"] for row in rows) else 1


def run_cli(args: argparse.Namespace) -> int:
    from .paths import state_dir

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            work = Path(folder).resolve()
            if args.replay:
                return _replay(args, work)
            result = _hunt(args, work, state_dir())
        except (ValueError, KeyError, Inaccessible, OSError, subprocess.SubprocessError) as error:
            print(f"contract-hunt: {error}", file=sys.stderr)
            return 2
    print(json.dumps(result, indent=2) + "\n" if args.json else render(result), end="")
    print(f"written: {result['written']}", file=sys.stderr)
    return 0 if result["stop"] == FOUND else 1


__all__ = ["OTHER_SIDES", "CONTRACTS", "asker", "hunt", "readers_of", "remember", "replay", "signature"]

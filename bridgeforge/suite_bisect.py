"""`suite-bisect`: which commit of one suite project first broke a command (ROADMAP-3 112.1).

Between a commit where the command passed and one where it fails, it tests commits of the main line (first parents, so a merged pull request is one
step), each in a new checkout that is thrown away. The other projects stay at the commits of a `suite-snapshot` record; `{RevenantLib}` in the command
is that project's folder. No existing checkout is opened, except to be cloned with --from.

Both ends are tested first: the good one must pass and the bad one fail. Every commit is tested `--repeat` times, and only an answer that is the same
each time moves the search:

- PASSED, FAILED: every run ended so; a failure is the bad end's own (the same exit code, and --match in the output when it is given);
- FLAKY: the runs differ. BUILD_FAILED: --build did not end with 0. OTHER_FAILURE: it failed in another way. TIMED_OUT: a run was stopped.
  These say nothing about the fault: a neighbour is tested instead.

FOUND names the first bad commit: it fails and the one before it passes. Otherwise the range that is left is reported: UNRESOLVED (all in it are
undecided), BUDGET (--runs is used up; the same command goes on from there) or ENDS (an end did not behave as stated). Like every bisection it assumes that
the fault, once in, stayed in.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from .agent_command import agent_environment, run_to_end
from .contract_check import Inaccessible
from .paths import DATA_ROOT_ENV
from .progress import Checkpoint, report
from .safeio import atomic_write_json, safe_rmtree
from .suite_graph import SUITE, _git, _short

PASSED, FAILED, FLAKY, BUILD_FAILED, OTHER_FAILURE, TIMED_OUT = "PASSED", "FAILED", "FLAKY", "BUILD_FAILED", "OTHER_FAILURE", "TIMED_OUT"
FOUND, UNRESOLVED, BUDGET, ENDS = "FOUND", "UNRESOLVED", "BUDGET", "ENDS"
RUNS, REPEAT, MINUTES = 40, 2, 30.0
KEPT_OUTPUT = 2000  # characters of a run's end
Row = dict  # {"commit", "outcome", "runs": how many were started, "exit": of the last run, "said": the end of its output}
Test = Callable[[str, Any], Row]  # commit, the bad end's exit code once it is known


class BisectError(ValueError):
    """The question cannot be asked: a wrong commit, record or command."""


def _next(low: int, high: int, rows: dict[int, Row]) -> int | None:
    """The untested commit nearest the middle between two decided ones."""
    middle = (low + high) / 2
    return min((n for n in range(low + 1, high) if n not in rows), key=lambda n: (abs(n - middle), n), default=None)


def search(commits: list[str], test: Test, *, runs: int, repeat: int) -> dict:
    """`commits` from the good end to the bad one. {"stop", "why", "first_bad", "range": what is left, "tested": rows in the order they were made}."""
    rows: dict[int, Row] = {}
    low, high, used = 0, len(commits) - 1, 0
    code: int | None = None

    def answer(stop: str, why: str | None = None) -> dict:
        left = [{"commit": commits[n], "outcome": rows[n]["outcome"] if n in rows else None} for n in range(low + 1, high + 1)]
        return {"stop": stop, "why": why, "first_bad": commits[high] if stop == FOUND else None, "last_good": commits[low] if stop != ENDS else None,
                "range": left if stop != ENDS else [], "tested": list(rows.values()), "runs": used}

    for number, wanted in ((high, FAILED), (low, PASSED)):  # the bad end first: its exit code says what this failure is
        if used + repeat > runs:
            return answer(BUDGET, "not even the two ends could be tested")
        rows[number] = test(commits[number], code)
        used += rows[number]["runs"]
        if rows[number]["outcome"] != wanted:
            return answer(ENDS, f"the {'bad' if wanted == FAILED else 'good'} end {commits[number][:12]} is {rows[number]['outcome']}, not {wanted}")
        code = rows[number]["exit"] if wanted == FAILED else code
    while high - low > 1:
        middle = _next(low, high, rows)
        if middle is None:
            return answer(UNRESOLVED, "no commit between the last good and the first bad one gave a clear answer")
        if used + repeat > runs:
            return answer(BUDGET, f"{used} of {runs} runs used")
        rows[middle] = test(commits[middle], code)
        used += rows[middle]["runs"]
        if rows[middle]["outcome"] == PASSED:
            low = middle
        elif rows[middle]["outcome"] == FAILED:
            high = middle
    return answer(FOUND)


def judge(exits: Sequence[tuple[int | str | None, str]], match: re.Pattern | None, code: int | str | None) -> str:
    """One word for the runs of one commit. An exit code of None is a run that was stopped."""
    code = exits[0][0] or None if code is None else code  # the first of the runs that say what the failure is: the others must end the same

    def one(ended: int | str | None, said: str) -> str:
        if ended is None:
            return TIMED_OUT
        if ended == 0:
            return PASSED
        return FAILED if code in (None, ended) and (match is None or match.search(said)) else OTHER_FAILURE

    words = {one(*each) for each in exits}
    return words.pop() if len(words) == 1 else FLAKY


def tester(source: Path, work: Path, command: str, *, build: str | None, match: re.Pattern | None, repeat: int, seconds: float) -> Test:
    """Test one commit in a checkout of its own, which is deleted again."""
    environment = {name: value for name, value in agent_environment().items() if name != DATA_ROOT_ENV}  # old code must not write into this machine's data

    def test(commit: str, code: int | None) -> Row:
        folder = work / commit[:12]
        if _git(source, "worktree", "add", "-q", "--detach", str(folder), commit) is None:
            raise BisectError(f"{commit[:12]} cannot be checked out")
        try:
            if build is not None:
                ended, said = run_to_end(build, folder, seconds, env=environment)
                if ended != 0:
                    return {"commit": commit, "outcome": TIMED_OUT if ended is None else BUILD_FAILED, "runs": 0, "exit": ended, "said": said[-KEPT_OUTPUT:]}
            exits: list[tuple[int | None, str]] = []
            while len(exits) < repeat and (not exits or judge(exits, match, code) != FLAKY):
                exits.append(run_to_end(command, folder, seconds, env=environment))
            return {"commit": commit, "outcome": judge(exits, match, code), "runs": len(exits), "exit": exits[-1][0], "said": exits[-1][1][-KEPT_OUTPUT:]}
        finally:
            safe_rmtree(folder, [work])
            _git(source, "worktree", "prune")

    return test


def line_between(source: Path, good: str, bad: str) -> list[str]:
    """The main line's commits from `good` to `bad`, both included."""
    def commit(name: str) -> str:
        for spelled in (name, f"origin/{name}"):
            if not name.startswith("-") and (found := _git(source, "rev-parse", "--verify", "--quiet", f"{spelled}^{{commit}}")):
                return found
        raise BisectError(f"{name} is no commit of this project")

    first, last = commit(good), commit(bad)
    if first == last:
        raise BisectError("the good and the bad commit are the same")
    main = (_git(source, "rev-list", "--first-parent", last) or "").splitlines()
    if first not in main:
        raise BisectError(f"{first[:12]} is not on the main line that leads to {last[:12]}; give a commit of that line")
    return main[: main.index(first) + 1][::-1]


def filled(command: str, folders: dict[str, Path | None]) -> str:
    """The command with each `{Project}` replaced by that project's folder."""
    for repo in SUITE:
        mark = "{" + _short(repo) + "}"
        if mark in command:
            folder = folders.get(repo)
            if folder is None:
                raise BisectError(f"{mark} needs --with RECORD, a suite-snapshot record that could be fetched")
            command = command.replace(mark, f'"{folder}"')
    return command


def render(result: dict) -> str:
    lines = [f"{result['stop']}{': ' + result['why'] if result['why'] else ''}, {result['runs']} run(s) in this call"]
    if result["first_bad"]:
        lines.append(f"first bad commit: {result['first_bad'][:12]} {result['subjects'].get(result['first_bad'], '')}")
        lines.append(f"the one before it passes: {result['last_good'][:12]} {result['subjects'].get(result['last_good'], '')}")
    elif result["range"]:
        lines.append(f"it came in with one of {len(result['range'])} commit(s) after {result['last_good'][:12]}:")
        lines += [f"  {row['commit'][:12]} {row['outcome'] or 'not tested':<14}{result['subjects'].get(row['commit'], '')}" for row in result["range"]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-bisect", help="find the commit of one suite project that first broke a command, testing its main line in throwaway checkouts while the other projects stay "
                                    "at a snapshot's commits; exit 0 only when one commit was found")
    parser.add_argument("project", choices=[_short(repo) for repo in SUITE])
    parser.add_argument("good", help="a commit where the command passed")
    parser.add_argument("bad", help="a later commit of the same line where it fails")
    parser.add_argument("--run", required=True, metavar="COMMAND", help="the test, run by the shell in the checkout; 0 means passed. {RevenantLib} is that project's folder (with --with)")
    parser.add_argument("--build", metavar="COMMAND", help="run once per commit before the test; a failure here is no answer about the fault")
    parser.add_argument("--match", metavar="REGEX", help="what the output of this failure holds; a run that fails without it counts as another failure")
    parser.add_argument("--with", dest="record", type=Path, metavar="RECORD", help="the suite-snapshot record that fixes the other projects")
    parser.add_argument("--from", dest="source", type=Path, metavar="FOLDER", help="clone this checkout of the project instead of fetching it from GitHub; a branch name then means its own local "
                        "branch, so name the two commits by id")
    parser.add_argument("--repeat", type=int, default=REPEAT, help=f"runs per commit (default {REPEAT})")
    parser.add_argument("--runs", type=int, default=RUNS, help=f"runs this call may start in all (default {RUNS}); the same call again goes on")
    parser.add_argument("--minutes", type=float, default=MINUTES, help=f"stop one run after this long (default {MINUTES:.0f})")
    parser.add_argument("--to", type=Path, metavar="DIR", help="where the result goes (default: bridgeforge-state/suite-bisect)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="no line per tested commit")


def expected_tests(commits: int) -> int:
    """How many of `commits` a search tests when each answer is clear, at the most: both ends, then half of the rest each time."""
    return 2 + (commits - 2).bit_length()


def remembering(test: Test, saved: Checkpoint, total: int, quiet: bool, label: Callable[[str], str] = lambda commit: commit[:12]) -> Test:
    """`test`, with the answers of an interrupted call reused (they cost no run) and each new one kept."""
    done = 0

    def remembered(commit: str, code: int | None) -> Row:
        nonlocal done
        done += 1
        if (row := saved.get(commit)) is not None:
            row, seconds = {**row, "runs": 0}, None
        else:
            began = time.monotonic()
            row = test(commit, code)
            saved.add(commit, row)
            seconds = time.monotonic() - began
        if not quiet:
            report(done, max(done, total), label(commit), row["outcome"], seconds)
        return row

    return remembered


def _bisect(args: argparse.Namespace, work: Path, out: Path) -> dict:
    from .suite_restore import address_of, clone_history, fetch_recorded, read_record

    if args.repeat < 1 or args.runs < 1 or not 0 < args.minutes < float("inf"):
        raise BisectError("--repeat, --runs and --minutes must be above 0")
    try:
        match = re.compile(args.match) if args.match else None
    except re.error as error:
        raise BisectError(f"--match: {error}") from None
    repo = next(name for name in SUITE if _short(name) == args.project)
    folders: dict[str, Path | None] = {}
    record = read_record(args.record) if args.record else None
    if record is not None:
        folders, wrong = fetch_recorded(record, work / "others")
        if wrong:
            raise BisectError("; ".join(f"{_short(name)}: {why}" for name, why in wrong.items()))
        folders[repo] = None  # the one under test has no fixed folder
    command, build = filled(args.run, folders), filled(args.build, folders) if args.build else None
    source = work / "source"
    clone_history(address_of(repo) if args.source is None else str(args.source.expanduser().resolve()), source)
    commits = line_between(source, args.good, args.bad)
    others = {name: row.get("commit") for name, row in record["projects"].items() if name != repo} if record else None
    asked = {"project": repo, "good": commits[0], "bad": commits[-1], "run": args.run, "build": args.build, "match": args.match, "repeat": args.repeat, "minutes": args.minutes, "others": others}
    name = f"{args.project}-{commits[-1][:12]}-{hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()[:8]}"
    test = tester(source, work, command, build=build, match=match, repeat=args.repeat, seconds=args.minutes * 60)
    with Checkpoint(out / f"{name}.partial.jsonl", asked) as saved:
        result = {"schema_version": 1, **asked, **search(commits, remembering(test, saved, expected_tests(len(commits)), args.quiet), runs=args.runs, repeat=args.repeat)}
        result["subjects"] = {commit: _git(source, "log", "-1", "--format=%s", commit) or "" for commit in {*(row["commit"] for row in result["range"]), result["last_good"]} - {None}}
        result["written"] = str(atomic_write_json(out / f"{name}.json", result, indent=2))
        if result["stop"] != BUDGET:
            saved.finish()
    return result


def run_cli(args: argparse.Namespace) -> int:
    from .paths import state_dir
    from .suite_restore import RecordError

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            result = _bisect(args, Path(folder).resolve(), args.to or state_dir() / "suite-bisect")
        except (BisectError, RecordError, Inaccessible, OSError, subprocess.SubprocessError) as error:
            print(f"suite-bisect: {error}", file=sys.stderr)
            return 2
    print(json.dumps(result, indent=2) + "\n" if args.json else render(result), end="")
    print(f"written: {result['written']}", file=sys.stderr)
    return 0 if result["stop"] == FOUND else 1


__all__ = ["BisectError", "expected_tests", "filled", "judge", "line_between", "remembering", "render", "search", "tester"]

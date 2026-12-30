"""Break critical code a little and see whether its tests notice (ROADMAP-3 117.1).

    python tests/run_mutants.py --here [--rounds 24] [--minutes 45] [--jobs N] [--only bridgeforge/safeio.py] [--round N] [--report FILE]

`tests/mutation_targets.json` names the critical modules with the test modules that must guard each. Every place where one small change is possible is a mutant: a
comparison turned or moved by one, `and` for `or`, a `not` taken away, another number, a refusal (`raise`) left out, a result turned round or lost, `True` for `False`. Each has a
fixed week of its own among `--rounds`, taken from its name, so that every one is tried in that many weeks, whatever is added meanwhile. A mutant's name holds its function
and the text of its line, not the line's number: it stays the same when code above it moves, and never comes to mean another place.

The code is broken in throwaway clones, never in this checkout, and each clone is put back to the commit after every mutant, with all that the broken code left or deleted
there. The tests get a home, a data and a temporary folder of their own, and what they start is ended with them. A module whose tests do not pass unbroken, before the round
and once more after it, or run nothing, is not judged. The answers:

- CAUGHT: a test failed. SURVIVED: every test passed, so no test says that this matters: strengthen one, or put the mutant under `equivalent` with the reason.
- TIMED OUT, INVALID (the module or its test no longer loads) and SKIPPED (every test was skipped) prove nothing either way and are counted apart; NOT RUN: no time was left.

A broken guard is really run: `safe_rmtree` without its refusal deletes what a test hands it. Its tests hand it folders of their own, but the proper place for this is a
machine that is thrown away, as in the weekly workflow; here it needs `--here`. Exit 0 when every module could be judged, also with survivors or mutants without an answer
(they are listed, and a warning on GitHub); 1 when one could not, or nothing ran.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import itertools
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TARGETS = Path("tests") / "mutation_targets.json"
CAUGHT, SURVIVED, TIMED_OUT, INVALID, SKIPPED, NOT_RUN = "CAUGHT", "SURVIVED", "TIMED OUT", "INVALID", "SKIPPED", "NOT RUN"
BASELINE_SECONDS = 900.0
LEAST_SECONDS, TIMES_BASELINE = 60.0, 5.0  # a mutant that takes this much longer is stuck
_SWAPS = {ast.Eq: ("==", "!="), ast.NotEq: ("!=", "=="), ast.Lt: ("<", "<="), ast.LtE: ("<=", "<"), ast.Gt: (">", ">="), ast.GtE: (">=", ">"),
          ast.In: ("in", "not in"), ast.NotIn: ("not in", "in"), ast.Is: ("is", "is not"), ast.IsNot: ("is not", "is")}


@dataclass(frozen=True)
class Mutant:
    name: str  # module:function:old -> new:the text of its line:which of them with that name
    module: str
    line: int
    start: int  # bytes in the file
    end: int
    new: str


def _checker():
    """The rules of `mutate_check.py`, which the pull-request skill uses for one change at a time: what counts as run, skipped and not loaded."""
    path = ROOT / ".claude/skills/bridgeforge-pr/scripts/mutate_check.py"
    spec = importlib.util.spec_from_file_location("mutate_check", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Changes(ast.NodeVisitor):
    """Every small change of one module: (function, first byte, last byte, new text, line)."""

    def __init__(self, source: bytes) -> None:
        self.source, self.where, self.found = source, ["<module>"], []
        self.lines = [3 if source.startswith(b"\xef\xbb\xbf") else 0]  # the tree counts from after the mark
        for line in source.splitlines(keepends=True):
            self.lines.append(len(line) + (self.lines[-1] if len(self.lines) > 1 else 0))

    def at(self, line: int | None, column: int | None) -> int:
        assert line is not None and column is not None
        return self.lines[line - 1] + column

    def change(self, start: int, end: int, new: str, line: int) -> None:
        self.found.append((self.where[-1], start, end, new, line))

    def between(self, left: ast.expr, right: ast.expr, old: str, new: str) -> None:
        """Replace an operator, which has no place of its own in the tree."""
        start, end = self.at(left.end_lineno, left.end_col_offset), self.at(right.lineno, right.col_offset)
        pattern = rf"(?<!\w){old}(?!\w)" if old[0].isalpha() else re.escape(old)
        gap = re.sub(rb"#[^\n]*", lambda match: b" " * len(match[0]), self.source[start:end])
        if operator := re.search(pattern.replace(" ", r"[\s\\]+").encode(), gap):
            self.change(start + operator.start(), start + operator.end(), new, left.end_lineno or left.lineno)

    def _named(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.where.append(node.name if self.where[-1] == "<module>" else f"{self.where[-1]}.{node.name}")
        for child in node.body:  # not the decorators and annotations
            self.visit(child)
        self.where.pop()
        if not isinstance(node, ast.ClassDef):
            for default in [*node.args.defaults, *node.args.kw_defaults]:
                if default is not None:
                    self.visit(default)

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _named

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)

    def visit_Compare(self, node: ast.Compare) -> None:
        for left, operator, right in zip([node.left, *node.comparators], node.ops, node.comparators):
            self.between(left, right, *_SWAPS[type(operator)])
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        words = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        for left, right in zip(node.values, node.values[1:]):
            self.between(left, right, *words)
        self.generic_visit(node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
        if isinstance(node.op, ast.Not):
            start = self.at(node.lineno, node.col_offset)
            self.change(start, start + len("not"), "", node.lineno)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, int):
            new = str(not node.value) if isinstance(node.value, bool) else str(node.value + 1)
            self.change(self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset), new, node.lineno)

    def visit_Raise(self, node: ast.Raise) -> None:
        self.change(self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset), "pass", node.lineno)  # its text says nothing about behaviour

    def visit_Return(self, node: ast.Return) -> None:
        value = node.value
        if value is not None and not (isinstance(value, ast.Constant) and (value.value is None or isinstance(value.value, bool))):  # True and False: visit_Constant
            self.change(self.at(value.lineno, value.col_offset), self.at(value.end_lineno, value.end_col_offset), "None", node.lineno)
        self.generic_visit(node)


def mutants_of(module: str, source: bytes) -> list[Mutant]:
    changes = _Changes(source)
    changes.visit(ast.parse(source))
    found, seen, lines = [], {}, source.splitlines()
    for where, start, end, new, line in changes.found:
        broken = source[:start] + new.encode() + source[end:]
        try:
            ast.parse(broken)
        except SyntaxError:  # nothing that could be run
            continue
        what = f"{module}:{where}:{' '.join(source[start:end].decode().split())[:60] or '(nothing)'} -> {new or '(nothing)'}:{' '.join(lines[line - 1].decode().split())}"
        seen[what] = seen.get(what, 0) + 1
        found.append(Mutant(f"{what}:{seen[what]}", module, line, start, end, new))
    return found


def sample(mutants: list[Mutant], rounds: int, round_number: int) -> list[Mutant]:
    """The round's part of all mutants, mixed: each belongs to one round for good, whatever is added or goes, and what the time does not reach is not always the same module."""
    def drawn(mutant: Mutant) -> int:
        return int(hashlib.sha256(mutant.name.encode()).hexdigest(), 16)

    return sorted((mutant for mutant in mutants if drawn(mutant) % rounds == round_number % rounds), key=lambda mutant: drawn(mutant) // rounds)


def committed(repo: Path, module: str) -> bytes:
    """A module as the commit holds it: what the clones have, whatever is changed in the checkout and however it ends its lines."""
    return subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{module}"], capture_output=True, check=True).stdout


def _own_folders(held: Path) -> dict[str, str]:
    """The environment of a test run. A broken `machine_dir()` default must not reach this user's real pause flag, holds and queues."""
    from bridgeforge.contract_check import project_environment

    env = {key: value for key, value in project_environment().items() if not key.upper().startswith(("BRIDGEFORGE_", "XDG_"))}
    home, temporary = held / "home", held / "temp"
    for folder in (home, temporary):
        folder.mkdir()
    return {**env, **dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(temporary)), **dict.fromkeys(("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME"), str(home)), "PYTHONUTF8": "1"}


def answer_of(code: int | None, text: str) -> str:
    """What a test run proves, from its exit code (None: it was stopped) and what unittest said. A test may print such lines itself, so the last ones count."""
    rules = _checker()
    if code is None:
        return TIMED_OUT
    ran, skipped = [*rules._RAN.finditer(text)][-1:], [*rules._SKIPPED.finditer(text)][-1:]
    if rules._NOT_LOADED.search(text) or not ran:
        return INVALID
    if code:
        return CAUGHT if re.search(r"^FAILED \(", text, re.MULTILINE) else INVALID  # also with "Ran 0 tests": a setUpClass that failed
    count = int(ran[0][1])  # more skipped than run: parts of a test, which itself ran
    return SKIPPED if not count or skipped and int(skipped[0][1]) == count else SURVIVED


def run_tests(clone: Path, tests: list[str], limit: float) -> tuple[str, float, str]:
    """(answer, seconds, the end of what the tests said) for the code as it lies in the clone."""
    from bridgeforge.agent_command import _Family, kill_tree

    started = time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held:
        said_file = Path(held) / "said.txt"
        with said_file.open("wb") as said:
            process = subprocess.Popen([sys.executable, "-m", "unittest", "-f", *(f"tests.{name}" for name in tests)], cwd=clone, stdout=subprocess.DEVNULL, stderr=said,
                                       env=_own_folders(Path(held)), start_new_session=os.name != "nt")
            family = _Family(process)
            try:
                code: int | None = process.wait(limit)
            except subprocess.TimeoutExpired:
                code = None
            finally:  # also what a failed test started and never came to stop
                if process.poll() is None:
                    kill_tree(process)
                family.end()
        text = said_file.read_text(encoding="utf-8", errors="replace")
    return answer_of(code, text), time.monotonic() - started, text.strip()[-600:]


class Clones:
    """Throwaway clones at the checkout's commit, each lent to one run at a time and whole again before the next."""

    def __init__(self, repo: Path, work: Path, number: int) -> None:
        from bridgeforge.worktrees import git_of

        self.repo, self.work, self.commit, self.made = repo, work, git_of(repo, "rev-parse", "HEAD").strip(), itertools.count()
        self.free: queue.Queue[Path] = queue.Queue()
        for _ in range(number):
            self.free.put(self.new())

    def new(self) -> Path:
        from bridgeforge.suite_restore import clone_at

        folder = self.work / f"clone{next(self.made)}"
        clone_at(self.repo, self.commit, folder)
        return folder

    def whole(self, clone: Path) -> Path:
        """The clone as the commit has it, or another in its place when something there cannot be put back."""
        from bridgeforge.worktrees import git_of

        try:
            git_of(clone, "reset", "-q", "--hard", self.commit)
            git_of(clone, "clean", "-qffdx")
            return clone
        except (OSError, ValueError, subprocess.TimeoutExpired):  # a file still held open, or a broken .git: this folder is not used again
            return self.new()

    @contextlib.contextmanager
    def one(self) -> Iterator[Path]:
        clone = self.free.get()
        try:
            yield clone
        finally:
            try:
                clone = self.whole(clone)
            finally:
                self.free.put(clone)  # without it the other workers would wait for ever; the error itself ends the round


def judge(repo: Path, targets: dict[str, list[str]], chosen: list[Mutant], jobs: int, minutes: float, quiet: bool = False) -> tuple[list[dict], dict[str, str]]:
    """(a row per mutant, why a module could not be judged)."""
    ends = time.monotonic() + minutes * 60
    modules = sorted({mutant.module for mutant in chosen})
    sources = {module: committed(repo, module) for module in modules}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held, ThreadPoolExecutor(jobs) as pool:
        clones = Clones(repo, Path(held), jobs)

        def unbroken(module: str) -> tuple[str, float, str]:
            with clones.one() as clone:
                return run_tests(clone, targets[module], BASELINE_SECONDS)

        def failing(when: str, answers: dict[str, tuple[str, float, str]]) -> dict[str, str]:
            return {module: f"its tests do not pass unbroken {when} the round ({answer}): {said}" for module, (answer, _seconds, said) in answers.items() if answer != SURVIVED}

        baseline = dict(zip(modules, pool.map(unbroken, modules)))
        unjudged = failing("before", baseline)

        def broken(mutant: Mutant) -> dict:
            row = {**asdict(mutant), "answer": NOT_RUN, "seconds": 0.0, "said": ""}
            if time.monotonic() > ends:
                return row
            source = sources[mutant.module]
            with clones.one() as clone:
                (clone / mutant.module).write_bytes(source[:mutant.start] + mutant.new.encode() + source[mutant.end:])
                answer, seconds, said = run_tests(clone, targets[mutant.module], max(LEAST_SECONDS, TIMES_BASELINE * baseline[mutant.module][1]))
            return {**row, "answer": answer, "seconds": round(seconds, 1), "said": said if answer != SURVIVED else ""}

        rows = []
        work = [mutant for mutant in chosen if mutant.module not in unjudged]
        for number, row in enumerate(pool.map(broken, work), 1):
            rows.append(row)
            if not quiet:
                print(f"[{number}/{len(work)}] {row['answer']}: {row['name']} (line {row['line']}, {row['seconds']} s)", flush=True)
        # A test that fails now and then, or because of what a mutant left on the machine, would have "caught" everything.
        caught = sorted({row["module"] for row in rows if row["answer"] == CAUGHT})
        unjudged |= failing("after", dict(zip(caught, pool.map(unbroken, caught))))
    return rows, unjudged


def _tell_github(survivors: list[dict], unanswered: int, unjudged: dict[str, str], summary: str) -> None:
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as page:
            page.write(f"{summary}\n\n" + "".join(f"- `{row['name']}` (line {row['line']})\n" for row in survivors) + "".join(f"- NOT JUDGED: `{module}`\n" for module in unjudged))
    if (survivors or unanswered) and os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=Mutation tests::{len(survivors)} small change(s) no test noticed, {unanswered} without an answer; the summary names the first")


def main(argv: list[str] | None = None, repo: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--rounds", type=int, default=24, help="in how many rounds every mutant is tried once (default: 24 weeks)")
    parser.add_argument("--minutes", type=float, default=45, help="start no further mutant after this long")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 4))
    parser.add_argument("--only", action="append", metavar="MODULE", help="this critical module alone; may be given more than once")
    parser.add_argument("--round", type=int, help="default: the weeks since 2026 began")
    parser.add_argument("--report", type=Path, metavar="FILE")
    parser.add_argument("--here", action="store_true", help="this machine may run broken code (on GitHub it is not needed)")
    args = parser.parse_args(argv)
    if not args.here and not os.environ.get("GITHUB_ACTIONS"):
        parser.error("broken guards are really run; say --here when this machine may do that")
    held = json.loads((repo / TARGETS).read_text(encoding="utf-8"))
    targets, equivalent = held["targets"], held["equivalent"]
    if unknown := set(args.only or []) - set(targets):
        parser.error(f"not in {TARGETS.as_posix()}: {', '.join(sorted(unknown))}")
    every = [mutant for module in targets if not args.only or module in args.only for mutant in mutants_of(module, committed(repo, module))]
    gone = sorted(set(equivalent) - {mutant.name for mutant in every}) if not args.only else []
    empty = {module: "no place for a small change was found in it" for module in targets if (not args.only or module in args.only) and module not in {mutant.module for mutant in every}}
    number = args.round if args.round is not None else (date.today() - date(2026, 1, 5)).days // 7
    rows, unjudged = judge(repo, targets, sample([mutant for mutant in every if mutant.name not in equivalent], max(1, args.rounds), number), args.jobs, args.minutes)
    unjudged |= empty
    counts = {answer: sum(row["answer"] == answer for row in rows) for answer in (CAUGHT, SURVIVED, TIMED_OUT, INVALID, SKIPPED, NOT_RUN)}
    survivors = [row for row in rows if row["answer"] == SURVIVED]
    summary = f"Round {number}, {len(rows)} of {len(every)} mutants: " + ", ".join(f"{count} {answer.lower()}" for answer, count in counts.items() if count or answer in (CAUGHT, SURVIVED))
    print("\n".join([*(f"NOT JUDGED {module}: {why}" for module, why in unjudged.items()), *(f"{SURVIVED} {row['name']} (line {row['line']})" for row in survivors),
                     *(f"`equivalent` names a mutant that is not there any more: {name}" for name in gone), summary]))
    _tell_github(survivors, len(rows) - counts[CAUGHT] - counts[SURVIVED], unjudged, summary)
    if args.report:
        args.report.write_text(json.dumps({"schema_version": 1, "round": number, "all": len(every), "counts": counts, "unjudged": unjudged, "mutants": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if unjudged or not counts[CAUGHT] + counts[SURVIVED] else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Break critical code a little and see whether its tests notice (ROADMAP-3 117.1).

    python tests/run_mutants.py --here [--count 40] [--minutes 45] [--jobs N] [--only bridgeforge/safeio.py] [--round N] [--report FILE]

`tests/mutation_targets.json` names the critical modules with the test modules that must guard each. Every place where one small change is possible is a mutant: a
comparison turned or moved by one, `and` for `or`, a `not` taken away, another number, a refusal (`raise`) left out, a result turned round or lost. The order of all of
them is fixed by their names, and each round (the week's number, or `--round`) takes the next `--count`, so that in time every one is tried. A mutant's name holds its
function and not its line, so it stays the same when code above it moves.

The code is broken in throwaway clones, never in this checkout. A module whose tests do not pass unbroken, or run nothing, is not judged. The answers:

- CAUGHT: a test failed. SURVIVED: every test passed, so no test says that this matters: strengthen one, or put the mutant under `equivalent` with the reason.
- TIMED OUT, INVALID (the module or its test no longer loads) and SKIPPED (every test was skipped) prove nothing either way and are counted apart; NOT RUN: no time was left.

A broken guard is really run: `safe_rmtree` without its refusal deletes what a test hands it. Its tests hand it folders of their own, but the proper place for this is a
machine that is thrown away, as in the weekly workflow; here it needs `--here`. Exit 0 when every module could be judged, also with survivors (they are listed, and a
warning on GitHub); 1 when one could not, or nothing ran.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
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
    name: str  # module:function:old -> new:which of them in the function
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
        self.lines = [0]
        for line in source.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))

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
        if operator := re.search(pattern.replace(" ", r"\s+").encode(), gap):
            self.change(start + operator.start(), start + operator.end(), new, left.end_lineno or left.lineno)

    def _named(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.where.append(node.name if self.where[-1] == "<module>" else f"{self.where[-1]}.{node.name}")
        for child in node.body:  # not the decorators, defaults and annotations
            self.visit(child)
        self.where.pop()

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
            self.change(self.at(node.lineno, node.col_offset), self.at(node.operand.lineno, node.operand.col_offset), "", node.lineno)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if type(node.value) is int:
            self.change(self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset), str(node.value + 1), node.lineno)

    def visit_Raise(self, node: ast.Raise) -> None:
        self.change(self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset), "pass", node.lineno)  # its text says nothing about behaviour

    def visit_Return(self, node: ast.Return) -> None:
        value = node.value
        if value is not None and not (isinstance(value, ast.Constant) and value.value is None):
            turned = str(not value.value) if isinstance(value, ast.Constant) and isinstance(value.value, bool) else "None"
            self.change(self.at(value.lineno, value.col_offset), self.at(value.end_lineno, value.end_col_offset), turned, node.lineno)
        self.generic_visit(node)


def mutants_of(module: str, source: bytes) -> list[Mutant]:
    changes = _Changes(source)
    changes.visit(ast.parse(source))
    found, seen = [], {}
    for where, start, end, new, line in changes.found:
        broken = source[:start] + new.encode() + source[end:]
        try:
            ast.parse(broken)
        except SyntaxError:  # for example a `not` whose operand stood in brackets of its own
            continue
        what = f"{module}:{where}:{' '.join(source[start:end].decode().split())[:60] or '(nothing)'} -> {new or '(nothing)'}"
        seen[what] = seen.get(what, 0) + 1
        found.append(Mutant(f"{what}:{seen[what]}", module, line, start, end, new))
    return found


def sample(mutants: list[Mutant], count: int, round_number: int) -> list[Mutant]:
    """The round's part of all mutants, in an order that has nothing to do with where they stand."""
    ordered = sorted(mutants, key=lambda mutant: hashlib.sha256(mutant.name.encode()).hexdigest())
    start = round_number * count % max(1, len(ordered))
    return (ordered[start:] + ordered[:start])[:count]


def committed(repo: Path, module: str) -> bytes:
    """A module as the commit holds it: what the clones have, whatever is changed in the checkout and however it ends its lines."""
    return subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{module}"], capture_output=True, check=True).stdout


def _end_all(process: subprocess.Popen) -> None:
    import psutil

    try:
        family = [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)]
    except psutil.NoSuchProcess:
        return
    for one in family:
        try:
            one.kill()
        except psutil.NoSuchProcess:  # it ended by itself
            continue
    process.wait()


def run_tests(clone: Path, tests: list[str], limit: float) -> tuple[str, float, str]:
    """(answer, seconds, the end of what the tests said) for the code as it lies in the clone."""
    from bridgeforge.contract_check import project_environment

    rules, started = _checker(), time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held:
        env = {**project_environment(), "TMP": held, "TEMP": held, "TMPDIR": held, "PYTHONUTF8": "1"}
        said_file = Path(held) / "said.txt"
        with said_file.open("wb") as said:
            process = subprocess.Popen([sys.executable, "-m", "unittest", "-f", *(f"tests.{name}" for name in tests)], cwd=clone, stdout=subprocess.DEVNULL, stderr=said, env=env)
            try:
                code: int | None = process.wait(limit)
            except subprocess.TimeoutExpired:
                _end_all(process)
                code = None
        text = said_file.read_text(encoding="utf-8", errors="replace")
    seconds, end = time.monotonic() - started, text.strip()[-300:]
    if code is None:
        return TIMED_OUT, seconds, end
    if rules._NOT_LOADED.search(text):
        return INVALID, seconds, end
    ran, skipped = rules._RAN.search(text), rules._SKIPPED.search(text)
    if ran is None:
        return INVALID, seconds, end or f"exit code {code}"
    if int(ran[1]) - (int(skipped[1]) if skipped else 0) <= 0:
        return SKIPPED, seconds, end
    return CAUGHT if code else SURVIVED, seconds, end


def clones(repo: Path, work: Path, number: int) -> Iterator[Path]:
    from bridgeforge.suite_restore import clone_at
    from bridgeforge.worktrees import git_of

    commit = git_of(repo, "rev-parse", "HEAD").strip()
    for index in range(number):
        folder = work / f"clone{index}"
        clone_at(repo, commit, folder)
        yield folder


def judge(repo: Path, targets: dict[str, list[str]], chosen: list[Mutant], jobs: int, minutes: float, quiet: bool = False) -> tuple[list[dict], dict[str, str]]:
    """(a row per mutant, why a module could not be judged)."""
    ends = time.monotonic() + minutes * 60
    modules = sorted({mutant.module for mutant in chosen})
    sources = {module: committed(repo, module) for module in modules}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held, ThreadPoolExecutor(jobs) as pool:
        free: queue.Queue[Path] = queue.Queue()
        for folder in clones(repo, Path(held), jobs):
            free.put(folder)

        def unbroken(module: str) -> tuple[str, float, str]:
            clone = free.get()
            try:
                return run_tests(clone, targets[module], BASELINE_SECONDS)
            finally:
                free.put(clone)

        baseline = dict(zip(modules, pool.map(unbroken, modules)))
        unjudged = {module: f"its tests do not pass unbroken ({answer}): {said}" for module, (answer, _seconds, said) in baseline.items() if answer != SURVIVED}

        def broken(mutant: Mutant) -> dict:
            row = {**asdict(mutant), "answer": NOT_RUN, "seconds": 0.0}
            if time.monotonic() > ends:
                return row
            clone = free.get()
            file = clone / mutant.module
            whole, source = file.read_bytes(), sources[mutant.module]
            try:
                file.write_bytes(source[:mutant.start] + mutant.new.encode() + source[mutant.end:])
                row["answer"], seconds, _said = run_tests(clone, targets[mutant.module], max(LEAST_SECONDS, TIMES_BASELINE * baseline[mutant.module][1]))
                row["seconds"] = round(seconds, 1)
            finally:
                file.write_bytes(whole)
                free.put(clone)
            return row

        rows = []
        work = [mutant for mutant in chosen if mutant.module not in unjudged]
        for number, row in enumerate(pool.map(broken, work), 1):
            rows.append(row)
            if not quiet:
                print(f"[{number}/{len(work)}] {row['answer']}: {row['name']} (line {row['line']}, {row['seconds']} s)", flush=True)
    return rows, unjudged


def _tell_github(survivors: list[dict], summary: str) -> None:
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as page:
            page.write(f"{summary}\n\n" + "".join(f"- `{row['name']}` (line {row['line']})\n" for row in survivors))
    if survivors and os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=Mutation tests::{len(survivors)} small change(s) no test noticed; the summary names them")


def main(argv: list[str] | None = None, repo: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--count", type=int, default=40, help="mutants of this round")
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
    number = args.round if args.round is not None else (date.today() - date(2026, 1, 5)).days // 7
    rows, unjudged = judge(repo, targets, sample([mutant for mutant in every if mutant.name not in equivalent], args.count, number), args.jobs, args.minutes)
    counts = {answer: sum(row["answer"] == answer for row in rows) for answer in (CAUGHT, SURVIVED, TIMED_OUT, INVALID, SKIPPED, NOT_RUN)}
    survivors = [row for row in rows if row["answer"] == SURVIVED]
    summary = f"Round {number} of {len(every)} mutants: " + ", ".join(f"{count} {answer.lower()}" for answer, count in counts.items() if count or answer in (CAUGHT, SURVIVED))
    print("\n".join([*(f"NOT JUDGED {module}: {why}" for module, why in unjudged.items()), *(f"{SURVIVED} {row['name']} (line {row['line']})" for row in survivors),
                     *(f"`equivalent` names a mutant that is not there any more: {name}" for name in gone), summary]))
    _tell_github(survivors, summary)
    if args.report:
        args.report.write_text(json.dumps({"schema_version": 1, "round": number, "all": len(every), "counts": counts, "unjudged": unjudged, "mutants": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if unjudged or not counts[CAUGHT] + counts[SURVIVED] else 0


if __name__ == "__main__":
    raise SystemExit(main())

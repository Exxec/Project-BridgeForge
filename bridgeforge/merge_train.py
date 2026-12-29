"""`merge-train PR...`: merge pull requests one after another without hand-resolving the same conflicts (ROADMAP-3 item 80.1).

For each PR in the order given: wait until its checks are registered (polling up to 10 minutes), watch them, merge with
`--merge --delete-branch --match-head-commit` on success, once the run's last job has passed too (FINAL_CHECKS). Before each following PR, rebase its branch (in the worktree given with
`--worktree PR=PATH`) onto origin/main. Conflicts are resolved automatically only in CHANGELOG.md (keep both sides) and in the
generated files (taken from origin/main, then regenerated); any other conflict stops the train with the rebase left in place.
The cross-cutting tests plus the test modules of the touched files run before a force-push with lease.

`gh` and `git` are reached only through a runner, so the tests use a fake and never touch the network.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .safeio import atomic_write_text
from .source_paths import python_sources

CROSS_CUTTING_TESTS = (
    "tests.test_probe_contract",
    "tests.test_safeio_ratchet",
    "tests.test_source_paths",
    "tests.test_checks_index",
    "tests.test_cli_golden",
    "tests.test_test_guard",
)
GENERATED_FILES = ("tests/cli_help_golden.json", "docs/COMMANDS.md", "docs/CHECKS.md", "docs/ROADMAP_BOARD.md")
REGENERATE_STEPS = (("-m", "tests.test_cli_golden", "--write"), ("-m", "bridgeforge", "docs-index"),
                    ("-m", "bridgeforge", "roadmap-board", "--write", "docs/ROADMAP_BOARD.md"))  # as tools/regen-generated.py
# The last job of a CI run; which of the two depends on what the pull request changes. GitHub creates the Coverage job only after the last
# test shard, so for about a second nothing is pending and it is not in the list yet (106.3 area 9).
FINAL_CHECKS = ("Coverage (ubuntu / Python 3.15)", "Documentation tests")
CHANGELOG = "CHANGELOG.md"
CHECKS_TIMEOUT_SECONDS = 600
POLL_SECONDS = 15
MAX_REBASE_STEPS = 100
CONFLICT_MARKER = re.compile(r"^(<{7}( .*)?|={7}|>{7}( .*)?)$")


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class Runner(Protocol):
    def __call__(self, command: list[str], cwd: Path | None = None) -> Result: ...


class TrainStop(Exception):
    """The train cannot go on; the message says why."""


def subprocess_runner(command: list[str], cwd: Path | None = None) -> Result:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return Result(done.returncode, done.stdout, done.stderr)


def _imported_modules(path: Path) -> set[str]:
    """Every dotted module a test file imports, anywhere in it (a test may import inside a test method). `from a.b import c`
    gives both `a.b` and `a.b.c`, since `c` may be a module. Raises SyntaxError, ValueError or OSError for a file that does not parse.
    Read without its byte order mark: ten test modules start with one, did not parse, and so counted as importing nothing (106.3)."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _imports_changed(imported: set[str], dotted: str, leaf: str) -> bool:
    """The test imports the changed module itself, or a root facade of the same name (`bridgeforge.save_doctor` for
    `bridgeforge.save.save_doctor`)."""
    return dotted in imported or (dotted.startswith("bridgeforge.") and f"bridgeforge.{leaf}" in imported)


# A module more test modules import than this is central (scan/scanner.py: 80 of them, 967 tests, 234 s on White_Legion,
# 2026-11-17): its importers would take a push past 2 minutes, so only the tests named after it run and CI runs the rest.
MAX_IMPORTERS = 25


def _tests_naming(path: str, sources: list[Path], texts: dict[Path, str]) -> list[Path]:
    """The test modules whose text holds the file's name. None for a document: `tests/doc_tests.json` is that list, and CI runs it."""
    name = path.rsplit("/", 1)[-1]
    if name.lower().endswith(".md"):
        return []
    if not texts:
        texts.update((s, s.read_text(encoding="utf-8", errors="replace")) for s in sources)
    named = [s for s in sources if name in texts[s]]
    return named + [s for s in sources if path.startswith("probe-mod/") and s.name == "test_probe_mod_build.py" and s not in named]


def select_test_modules(changed: list[str], tests_dir: Path) -> tuple[list[str], list[str]]:
    """(modules, notes): cross-cutting tests, then, sorted, the tests named after a touched module and the tests that import
    one (96.5 C5), in flat or nested test packages. A changed test module runs itself; any other changed file that is no document
    (a tool, a script, probe Java, a JSON file) runs the tests that name it, and the probe's files its build test (106.3 area 9). A note
    names each central module whose importers were left to CI, and each test module that could not be read."""
    tests_dir = Path(tests_dir)
    sources = [s for s in python_sources(tests_dir) if s.name.startswith("test_")]
    module_of = {s: "tests." + s.relative_to(tests_dir).with_suffix("").as_posix().replace("/", ".") for s in sources}
    selected: set[str] = set()
    notes: list[str] = []
    imports: dict[Path, set[str]] = {}
    texts: dict[Path, str] = {}

    def read_imports() -> None:
        for source in sources if not imports else ():
            try:
                imports[source] = _imported_modules(source)
            except (SyntaxError, ValueError, OSError) as exc:
                imports[source] = set()
                notes.append(f"{module_of[source]} could not be read ({type(exc).__name__}): what it imports is not known")

    for path in (name.replace("\\", "/") for name in changed):
        match = re.fullmatch(r"(bridgeforge|tests)/((?:[A-Za-z0-9_]+/)*([A-Za-z0-9_]+))\.py", path)
        if not match:
            using, found = _tests_naming(path, sources, texts), "name"
        elif match.group(1) == "tests" and match.group(3).startswith("test_"):
            selected.add("tests." + match.group(2).replace("/", "."))
            continue
        else:
            dotted, leaf = f"{match.group(1)}." + match.group(2).replace("/", "."), match.group(3)
            if leaf == "__init__":
                dotted, leaf = dotted.rsplit(".", 1)[0], dotted.rsplit(".", 2)[-2]
            selected.update(module_of[s] for s in sources if s.name.startswith(f"test_{leaf}"))
            read_imports()
            using, found, path = [s for s in sources if _imports_changed(imports[s], dotted, leaf)], "import", dotted
        if len(using) > MAX_IMPORTERS:
            notes.append(f"{path}: {len(using)} test modules {found} it; only the tests named after it run, CI runs the rest")
        else:
            selected.update(module_of[s] for s in using)
    modules = [*CROSS_CUTTING_TESTS, *sorted(selected)]
    present = [m for m in modules if (tests_dir / Path(*m.split(".")[1:])).with_suffix(".py").is_file()]
    return list(dict.fromkeys(present)), notes


def test_modules_for(changed: list[str], tests_dir: Path) -> list[str]:
    """The modules of `select_test_modules`, without its notes (merge-train and the pre-push share the rule)."""
    return select_test_modules(changed, tests_dir)[0]


def keep_both_sides(text: str) -> str:
    """Drop conflict marker lines, keeping the content of both sides."""
    return "".join(line for line in text.splitlines(keepends=True) if not CONFLICT_MARKER.match(line.rstrip("\r\n")))


class Train:
    def __init__(self, runner: Runner = subprocess_runner, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, python: str = sys.executable,
                 timeout: float = CHECKS_TIMEOUT_SECONDS, poll: float = POLL_SECONDS, log: Callable[[str], None] = print) -> None:
        self.run, self.sleep, self.clock, self.python = runner, sleep, clock, python
        self.timeout, self.poll, self.log = timeout, poll, log

    # --- gh side -------------------------------------------------------------------------------------------------
    def _wait_head(self, pr: str, sha: str) -> None:
        deadline = self.clock() + self.timeout
        while self.run(["gh", "pr", "view", pr, "--json", "headRefOid", "-q", ".headRefOid"]).stdout.strip() != sha:
            if self.clock() >= deadline:
                raise TrainStop(f"PR {pr}: GitHub did not show the pushed head {sha[:10]} within {self.timeout:.0f}s")
            self.sleep(self.poll)

    def _wait_registered(self, pr: str) -> None:
        deadline = self.clock() + self.timeout
        while True:
            out = self.run(["gh", "pr", "checks", pr, "--json", "name,state"])
            if out.stdout.strip() not in ("", "[]"):
                return
            if self.clock() >= deadline:
                raise TrainStop(f"PR {pr}: no checks registered within {self.timeout:.0f}s")
            self.sleep(self.poll)

    def _final_check_passed(self, pr: str) -> bool:
        try:
            checks = json.loads(self.run(["gh", "pr", "checks", pr, "--json", "name,state"]).stdout or "[]")
        except ValueError:
            return False
        return any(check.get("name") in FINAL_CHECKS and check.get("state") == "SUCCESS" for check in checks)

    def _watch(self, pr: str) -> None:
        """Watch the checks until none is pending and the run's last job is among those that passed (FINAL_CHECKS)."""
        self._wait_registered(pr)
        self.log(f"PR {pr}: watching checks")
        deadline = None
        while True:
            if self.run(["gh", "pr", "checks", pr, "--watch"]).returncode != 0:
                raise TrainStop(f"PR {pr}: checks failed; not merged")
            if self._final_check_passed(pr):
                return
            deadline = deadline or self.clock() + self.timeout
            if self.clock() >= deadline:
                raise TrainStop(f"PR {pr}: neither {' nor '.join(FINAL_CHECKS)} passed within {self.timeout:.0f}s of the other checks; not merged")
            self.sleep(self.poll)

    def merge_when_green(self, pr: str, head_sha: str | None = None) -> None:
        if head_sha:
            self._wait_head(pr, head_sha)
        else:  # read before the checks are watched: GitHub then refuses to merge a commit pushed after them
            head_sha = self.run(["gh", "pr", "view", pr, "--json", "headRefOid", "-q", ".headRefOid"]).stdout.strip()
            if not head_sha:
                raise TrainStop(f"PR {pr}: its head commit could not be read; not merged")
        self._watch(pr)
        merged = self.run(["gh", "pr", "merge", pr, "--merge", "--delete-branch", "--match-head-commit", head_sha])
        if merged.returncode != 0:
            raise TrainStop(f"PR {pr}: merge failed: {merged.stderr.strip() or merged.stdout.strip()}")
        self.log(f"PR {pr}: merged")

    # --- git side ------------------------------------------------------------------------------------------------
    def _git(self, worktree: Path, *args: str) -> Result:
        return self.run(["git", *args], worktree)

    def _git_or_stop(self, worktree: Path, *args: str) -> None:
        done = self._git(worktree, *args)
        if done.returncode != 0:
            raise TrainStop(f"git {' '.join(args)} failed in {worktree}: {done.stderr.strip() or done.stdout.strip()}")

    def _resolve_conflicts(self, worktree: Path) -> bool:
        """Resolve the current conflict if it is only CHANGELOG.md / generated files. Returns True when generated files were touched."""
        names = [n for n in self._git(worktree, "diff", "--name-only", "--diff-filter=U").stdout.split() if n]
        other = [n for n in names if n != CHANGELOG and n not in GENERATED_FILES]
        if not names or other:
            raise TrainStop(f"rebase stopped on a conflict in {', '.join(other) or 'unknown files'}; resolve it in {worktree}")
        regenerate = False
        for name in names:
            if name == CHANGELOG:
                target = Path(worktree) / name
                atomic_write_text(target, keep_both_sides(target.read_text(encoding="utf-8")), newline="")
            else:
                # during a rebase "ours" is the branch being rebased onto, i.e. origin/main; regenerated afterwards
                self._git_or_stop(worktree, "checkout", "--ours", "--", name)
                regenerate = True
            self._git_or_stop(worktree, "add", "--", name)
        return regenerate

    def rebase(self, worktree: Path) -> bool:
        """Rebase the worktree's branch onto origin/main. Returns True when generated files need regenerating."""
        if self._git(worktree, "fetch", "origin").returncode != 0:
            raise TrainStop("git fetch origin failed")
        regenerate = False
        result = self._git(worktree, "rebase", "origin/main")
        for _ in range(MAX_REBASE_STEPS):
            if result.returncode == 0:
                return regenerate
            regenerate = self._resolve_conflicts(worktree) or regenerate
            result = self.run(["git", "-c", "core.editor=true", "rebase", "--continue"], worktree)
        raise TrainStop("rebase did not finish")

    def regenerate(self, worktree: Path) -> None:
        for step in REGENERATE_STEPS:
            if self.run([self.python, *step], worktree).returncode != 0:
                raise TrainStop(f"regeneration failed: python {' '.join(step)}")
        self._git_or_stop(worktree, "add", "--", *GENERATED_FILES)
        if self._git(worktree, "diff", "--cached", "--quiet").returncode != 0:
            self._git_or_stop(worktree, "commit", "-m", "chore: regenerate generated files after rebase")

    def test(self, worktree: Path) -> None:
        changed = self._git(worktree, "diff", "--name-only", "origin/main...HEAD").stdout.split()
        modules = test_modules_for(changed, Path(worktree) / "tests")
        self.log(f"running {len(modules)} test module(s)")
        if self.run([self.python, "-m", "unittest", *modules, "-q"], worktree).returncode != 0:
            raise TrainStop(f"tests failed in {worktree}; not pushed")

    def prepare(self, pr: str, worktree: Path) -> str:
        """Rebase, regenerate, test, force-push with lease. Returns the pushed head sha.

        Generated files are regenerated after every rebase, not only after a conflict: two PRs that each add a command
        rebase cleanly yet leave the CLI golden and COMMANDS.md listing only one side's commands (2026-10-21, #42/#43).
        `regenerate` commits only when the files actually changed."""
        self.rebase(worktree)
        self.regenerate(worktree)
        self.test(worktree)
        if self._git(worktree, "push", "--force-with-lease").returncode != 0:
            raise TrainStop(f"PR {pr}: force-push with lease failed")
        return self._git(worktree, "rev-parse", "HEAD").stdout.strip()

    # --- the whole train -----------------------------------------------------------------------------------------
    def go(self, prs: list[str], worktrees: dict[str, Path]) -> None:
        head_sha: str | None = None
        for index, pr in enumerate(prs):
            # A PR merged by hand while the train ran rebases to no commits; waiting for its head then never ends (#49).
            if self.run(["gh", "pr", "view", pr, "--json", "state", "-q", ".state"]).stdout.strip() == "MERGED":
                self.log(f"PR {pr}: already merged, skipped")
                continue
            # The first PR is rebased too when its worktree is given: main may have moved since it was pushed (#48, 2026-10-21).
            if pr in worktrees:
                head_sha = self.prepare(pr, worktrees[pr])
            elif index > 0:
                self.log(f"PR {pr}: no --worktree given, merging without a rebase")
                head_sha = None
            self.merge_when_green(pr, head_sha)
            head_sha = None


def plan(prs: list[str], worktrees: dict[str, Path]) -> list[str]:
    lines: list[str] = []
    for index, pr in enumerate(prs):
        if pr in worktrees or index > 0:
            if pr in worktrees:
                lines += [f"PR {pr}: in {worktrees[pr]}: git fetch origin; git rebase origin/main",
                          "  conflicts: CHANGELOG.md keep both sides; generated files take origin/main; generated files are regenerated after every rebase; anything else stops",
                          "  run tests: " + ", ".join(CROSS_CUTTING_TESTS) + " + modules of touched bridgeforge/*.py",
                          "  git push --force-with-lease"]
            else:
                lines.append(f"PR {pr}: no --worktree given, no rebase")
        lines.append(f"PR {pr}: wait for checks (up to {CHECKS_TIMEOUT_SECONDS // 60} min to register), gh pr checks --watch, then {' or '.join(FINAL_CHECKS)} passed, gh pr merge --merge --delete-branch --match-head-commit HEAD")
    return lines


def parse_worktrees(values: list[str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for value in values:
        pr, separator, path = value.partition("=")
        if not separator or not pr or not path:
            raise ValueError(f"--worktree wants PR=PATH, got {value!r}")
        found[pr.lstrip("#")] = Path(path)
    return found


def add_parser(subcommands) -> None:
    train = subcommands.add_parser("merge-train", help="merge pull requests in order with gh: wait for checks, merge, rebase the next branch onto origin/main (CHANGELOG.md keeps both sides, generated files regenerate), test, force-push with lease")
    train.add_argument("prs", nargs="+", metavar="PR", help="pull request numbers, in merge order")
    train.add_argument("--worktree", action="append", default=[], metavar="PR=PATH", help="the worktree where that PR's branch is checked out (needed to rebase it)")
    train.add_argument("--dry-run", action="store_true", help="print the plan, run nothing")
    train.add_argument("--python", default=None, help="interpreter for the tests and the regeneration (default: the one running this command)")
    train.add_argument("--timeout-minutes", type=float, default=CHECKS_TIMEOUT_SECONDS / 60, help="how long to wait for checks to register")


def run_cli(args: argparse.Namespace) -> int:
    try:
        worktrees = parse_worktrees(args.worktree)
    except ValueError as error:
        print(f"merge-train: {error}")
        return 2
    prs = [p.lstrip("#") for p in args.prs]
    unknown = sorted(set(worktrees) - set(prs))
    if unknown:
        print(f"merge-train: --worktree names PR(s) not in the train: {', '.join(unknown)}")
        return 2
    if args.dry_run:
        print("\n".join(plan(prs, worktrees)))
        return 0
    try:
        Train(python=args.python or sys.executable, timeout=args.timeout_minutes * 60).go(prs, worktrees)
    except TrainStop as stop:
        print(f"merge-train: stopped: {stop}")
        return 1
    print(f"merge-train: {len(prs)} PR(s) merged")
    return 0

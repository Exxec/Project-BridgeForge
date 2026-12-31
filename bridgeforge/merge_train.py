"""`merge-train PR...`: merge pull requests one after another without hand-resolving the same conflicts (ROADMAP-3 item 80.1).

A pushed branch is never rebased and never force-pushed (123.2): others may stand on it, and a review names a commit that a rebase would
take away. For each PR in the order given, in the worktree given with `--worktree PR=PATH`: take origin/main in with a merge, regenerate
the generated files, run the cross-cutting tests plus the test modules of the touched files, push. Conflicts are resolved automatically
only in CHANGELOG.md (keep both sides) and in the generated files (main's, then regenerated); any other stops the train, the merge left in
place for a person. Then wait until the checks are registered (polling up to 10 minutes), watch them, and merge with
`--merge --delete-branch --match-head-commit` once the run's last job has passed too (FINAL_CHECKS).

`--reviewed PR=SHA` names the commit somebody reviewed, and each PR needs one: a branch with a commit made after its review is not merged.
Only what the train itself adds (main, regenerated files) goes in on top. Afterwards `--sync CHECKOUT` brings a checkout of main forward,
when it is clean and no game is running (a run may be reading from it).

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

from .live.idle_gate import game_running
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
SHA = re.compile(r"[0-9a-f]{7,40}")
OLD_BASE = re.compile(r"^\|{7}(?: [^\n]*)?\r?\n(?:(?!={7}\r?$)[^\n]*\n)*", re.MULTILINE)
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
    """Drop conflict marker lines, keeping the content of both sides. With git's diff3 style the old text both sides replaced stands
    between them (`|||||||` to `=======`); that is neither side's."""
    text = OLD_BASE.sub("", text)
    return "".join(line for line in text.splitlines(keepends=True) if not CONFLICT_MARKER.match(line.rstrip("\r\n")))


class Train:
    def __init__(self, runner: Runner = subprocess_runner, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, python: str = sys.executable,
                 timeout: float = CHECKS_TIMEOUT_SECONDS, poll: float = POLL_SECONDS, log: Callable[[str], None] = print,
                 game_running: Callable[[], bool] = game_running) -> None:
        self.run, self.sleep, self.clock, self.python = runner, sleep, clock, python
        self.timeout, self.poll, self.log, self.game_running = timeout, poll, log, game_running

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

    def _head_of(self, pr: str) -> str:
        head = self.run(["gh", "pr", "view", pr, "--json", "headRefOid", "-q", ".headRefOid"]).stdout.strip()
        if not head:
            raise TrainStop(f"PR {pr}: its head commit could not be read; not merged")
        return head

    def _reviewed_head(self, pr: str, reviewed: str) -> str:
        """The PR's head, which must be the commit that was reviewed."""
        head = self._head_of(pr)
        if not head.startswith(reviewed):
            raise TrainStop(f"PR {pr}: {reviewed[:10]} was reviewed, but its head is {head[:10]}; review what changed, then name the new commit")
        return head

    def merge_when_green(self, pr: str, head_sha: str) -> None:
        """Merge the commit named: GitHub refuses when another was pushed after the checks were watched."""
        self._wait_head(pr, head_sha)
        self._watch(pr)
        merged = self.run(["gh", "pr", "merge", pr, "--merge", "--delete-branch", "--match-head-commit", head_sha])
        if merged.returncode != 0:
            # gh deletes the local branch after the merge, which git refuses while a worktree holds it: the merge itself is done then.
            said = merged.stderr.strip() or merged.stdout.strip()
            if self.run(["gh", "pr", "view", pr, "--json", "state", "-q", ".state"]).stdout.strip() != "MERGED":
                raise TrainStop(f"PR {pr}: merge failed: {said}")
            self.log(f"PR {pr}: merged, but its branch may still be there: {said}")
            return
        self.log(f"PR {pr}: merged")

    # --- git side ------------------------------------------------------------------------------------------------
    def _git(self, worktree: Path, *args: str) -> Result:
        return self.run(["git", *args], worktree)

    def _git_or_stop(self, worktree: Path, *args: str) -> None:
        done = self._git(worktree, *args)
        if done.returncode != 0:
            raise TrainStop(f"git {' '.join(args)} failed in {worktree}: {done.stderr.strip() or done.stdout.strip()}")

    def _resolve_conflicts(self, worktree: Path) -> None:
        """Resolve the current conflict if it is only CHANGELOG.md / generated files."""
        names = [n for n in self._git(worktree, "diff", "--name-only", "--diff-filter=U").stdout.split() if n]
        other = [n for n in names if n != CHANGELOG and n not in GENERATED_FILES]
        if not names or other:
            raise TrainStop(f"taking main in stopped on a conflict in {', '.join(other) or 'unknown files'}; resolve it in {worktree}")
        for name in names:
            if name == CHANGELOG:
                target = Path(worktree) / name
                atomic_write_text(target, keep_both_sides(target.read_text(encoding="utf-8")), newline="")
            else:
                # in a merge "theirs" is what is taken in, i.e. origin/main; regenerated afterwards
                self._git_or_stop(worktree, "checkout", "--theirs", "--", name)
            self._git_or_stop(worktree, "add", "--", name)

    def take_main(self, worktree: Path) -> None:
        """Merge origin/main into the worktree's branch."""
        if self._git(worktree, "merge", "--no-edit", "origin/main").returncode == 0:
            return
        self._resolve_conflicts(worktree)
        self._git_or_stop(worktree, "commit", "--no-edit")

    def _only_main_was_added(self, pr: str, worktree: Path, head: str, now: str) -> None:
        """What is to be pushed must be what git makes of the reviewed commit and main, but for the files the train itself writes. Another session
        may commit or stage something in the worktree while the train works (review, 2026-12-29)."""
        made = self._git(worktree, "merge-tree", "--write-tree", head, "origin/main")  # 1 is a conflict; the tree is written then too
        tree = made.stdout.split()[0] if made.returncode in (0, 1) and made.stdout.strip() else ""
        if not SHA.fullmatch(tree):
            raise TrainStop(f"PR {pr}: git could not say what the reviewed commit and main give together: {made.stderr.strip()}")
        differs = self._git(worktree, "diff", "--name-only", "-z", tree, now)
        if differs.returncode != 0:
            raise TrainStop(f"PR {pr}: what the train made could not be compared with the reviewed commit")
        others = [name for name in differs.stdout.split("\0") if name and name != CHANGELOG and name not in GENERATED_FILES]
        if others:
            raise TrainStop(f"PR {pr}: {worktree} holds changes nobody reviewed: {', '.join(others[:5])}; not pushed")

    def regenerate(self, worktree: Path) -> None:
        for step in REGENERATE_STEPS:
            if self.run([self.python, *step], worktree).returncode != 0:
                raise TrainStop(f"regeneration failed: python {' '.join(step)}")
        self._git_or_stop(worktree, "add", "--", *GENERATED_FILES)
        if self._git(worktree, "diff", "--cached", "--quiet").returncode != 0:
            self._git_or_stop(worktree, "commit", "-m", "chore: regenerate generated files after taking main in", "--", *GENERATED_FILES)

    def test(self, worktree: Path) -> None:
        listed = self._git(worktree, "diff", "--name-only", "origin/main...HEAD")
        if listed.returncode != 0:
            raise TrainStop(f"what changed in {worktree} could not be listed, so its tests are not known: {listed.stderr.strip()}; not pushed")
        changed = listed.stdout.split()
        modules = test_modules_for(changed, Path(worktree) / "tests")
        self.log(f"running {len(modules)} test module(s)")
        if self.run([self.python, "-m", "unittest", *modules, "-q"], worktree).returncode != 0:
            raise TrainStop(f"tests failed in {worktree}; not pushed")

    def _is_the_pr(self, pr: str, worktree: Path, head: str) -> None:
        """The worktree holds exactly the PR's commit: nothing uncommitted and nothing unpushed would go in unseen."""
        self._git_or_stop(worktree, "fetch", "origin")
        status = self._git(worktree, "status", "--porcelain")
        if status.returncode != 0 or status.stdout.strip():
            raise TrainStop(f"PR {pr}: {worktree} has uncommitted changes, or its state cannot be read")
        here = self._git(worktree, "rev-parse", "HEAD").stdout.strip()
        if here != head:
            raise TrainStop(f"PR {pr}: {worktree} is at {here[:10] or 'no commit'}, the PR at {head[:10]}; bring them together first")

    def prepare(self, pr: str, worktree: Path, head: str) -> str:
        """Take main in, regenerate, test, push. Returns the pushed head sha, or `head` when main held nothing new.

        Generated files are regenerated after every merge of main, not only after a conflict: two PRs that each add a command
        merge cleanly yet leave the CLI golden and COMMANDS.md listing only one side's commands (2026-10-21, #42/#43).
        `regenerate` commits only when the files actually changed."""
        self._is_the_pr(pr, worktree, head)
        self.take_main(worktree)
        self.regenerate(worktree)
        now = self._git(worktree, "rev-parse", "HEAD").stdout.strip()
        if now == head:
            return head
        self._only_main_was_added(pr, worktree, head, now)
        self.test(worktree)
        branch = self.run(["gh", "pr", "view", pr, "--json", "headRefName", "-q", ".headRefName"]).stdout.strip()
        if not branch:
            raise TrainStop(f"PR {pr}: the name of its branch could not be read; not pushed")
        self._git_or_stop(worktree, "push", "origin", f"{now}:refs/heads/{branch}")  # that commit, not what the branch has become
        return now

    # --- the whole train -----------------------------------------------------------------------------------------
    def go(self, prs: list[str], worktrees: dict[str, Path], reviewed: dict[str, str]) -> None:
        for pr in prs:
            # A PR merged by hand while the train ran has nothing left to take in; waiting for its head then never ends (#49).
            if self.run(["gh", "pr", "view", pr, "--json", "state", "-q", ".state"]).stdout.strip() == "MERGED":
                self.log(f"PR {pr}: already merged, skipped")
                continue
            if pr not in reviewed:
                raise TrainStop(f"PR {pr}: no reviewed commit named; not merged")
            head = self._reviewed_head(pr, reviewed[pr])
            # The first PR takes main in too when its worktree is given: main may have moved since it was pushed (#48, 2026-10-21).
            if pr in worktrees:
                head = self.prepare(pr, worktrees[pr], head)
            else:
                self.log(f"PR {pr}: no --worktree given, merged as it is")
            self.merge_when_green(pr, head)

    def sync(self, checkout: Path) -> bool:
        """Bring a checkout of main forward. True when it is at origin/main; otherwise it is left alone and the reason said."""
        def left(why: str) -> bool:
            self.log(f"{checkout}: left as it is ({why})")
            return False

        if self.game_running():
            return left("a game is running, and a run may read from it")
        if self._git(checkout, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
            return left("it is not on main")
        status = self._git(checkout, "status", "--porcelain")
        if status.returncode != 0 or status.stdout.strip():
            return left("it has uncommitted changes, or its state cannot be read")
        for step in (("fetch", "origin"), ("merge", "--ff-only", "origin/main")):
            done = self._git(checkout, *step)
            if done.returncode != 0:
                return left(done.stderr.strip() or f"git {step[0]} failed")
        self.log(f"{checkout}: at origin/main")
        return True


def plan(prs: list[str], worktrees: dict[str, Path], reviewed: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for pr in prs:
        lines.append(f"PR {pr}: its head must be the reviewed {reviewed[pr]}" if pr in reviewed else f"PR {pr}: STOPS here, no --reviewed {pr}=SHA given")
        if pr in worktrees:
            lines += [f"  in {worktrees[pr]}, which must be clean and at that commit: git fetch origin; git merge origin/main",
                      "  conflicts: CHANGELOG.md keep both sides; generated files take main's and are regenerated; anything else stops",
                      "  when main held something new: run tests " + ", ".join(CROSS_CUTTING_TESTS) + " + modules of touched files; git push of exactly that commit"]
        else:
            lines.append("  no --worktree given: main is not taken in")
        lines.append(f"  wait for checks (up to {CHECKS_TIMEOUT_SECONDS // 60} min to register), gh pr checks --watch, then {' or '.join(FINAL_CHECKS)} passed, gh pr merge --merge --delete-branch --match-head-commit HEAD")
    return lines


def _pairs(values: list[str], option: str, wanted: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for value in values:
        pr, separator, rest = value.partition("=")
        if not separator or not pr or not rest:
            raise ValueError(f"{option} wants {wanted}, got {value!r}")
        found[pr.lstrip("#")] = rest
    return found


def parse_worktrees(values: list[str]) -> dict[str, Path]:
    return {pr: Path(path) for pr, path in _pairs(values, "--worktree", "PR=PATH").items()}


def parse_reviewed(values: list[str]) -> dict[str, str]:
    found = {pr: sha.lower() for pr, sha in _pairs(values, "--reviewed", "PR=SHA").items()}
    for pr, sha in found.items():
        if not SHA.fullmatch(sha):
            raise ValueError(f"--reviewed {pr}={sha}: a commit is 7 to 40 hexadecimal digits")
    return found


def add_parser(subcommands) -> None:
    train = subcommands.add_parser("merge-train", help="merge pull requests in order with gh: take origin/main into each branch (CHANGELOG.md keeps both sides, generated files regenerate), test, push, wait for checks, merge the reviewed commit; never rebases, never force-pushes")
    train.add_argument("prs", nargs="+", metavar="PR", help="pull request numbers, in merge order")
    train.add_argument("--worktree", action="append", default=[], metavar="PR=PATH", help="the worktree where that PR's branch is checked out (needed to take main in)")
    train.add_argument("--reviewed", action="append", default=[], metavar="PR=SHA", help="the commit of that PR that was reviewed; every PR needs one, and a later commit stops the train")
    train.add_argument("--sync", action="append", type=Path, default=[], metavar="CHECKOUT", help="afterwards bring this checkout of main forward, if it is clean and no game is running; may be repeated")
    train.add_argument("--dry-run", action="store_true", help="print the plan, run nothing")
    train.add_argument("--python", default=None, help="interpreter for the tests and the regeneration (default: the one running this command)")
    train.add_argument("--timeout-minutes", type=float, default=CHECKS_TIMEOUT_SECONDS / 60, help="how long to wait for checks to register")


def run_cli(args: argparse.Namespace) -> int:
    try:
        worktrees, reviewed = parse_worktrees(args.worktree), parse_reviewed(args.reviewed)
    except ValueError as error:
        print(f"merge-train: {error}")
        return 2
    prs = [p.lstrip("#") for p in args.prs]
    unknown = sorted((set(worktrees) | set(reviewed)) - set(prs))
    if unknown:
        print(f"merge-train: --worktree or --reviewed names PR(s) not in the train: {', '.join(unknown)}")
        return 2
    if args.dry_run:
        print("\n".join(plan(prs, worktrees, reviewed)))
        return 0
    unnamed = [pr for pr in prs if pr not in reviewed]
    if unnamed:
        print(f"merge-train: name the reviewed commit of PR {', '.join(unnamed)} with --reviewed PR=SHA; nothing was done")
        return 2
    train = Train(python=args.python or sys.executable, timeout=args.timeout_minutes * 60)
    try:
        train.go(prs, worktrees, reviewed)
    except TrainStop as stop:
        print(f"merge-train: stopped: {stop}")
        return 1
    print(f"merge-train: {len(prs)} PR(s) merged")
    for checkout in args.sync:
        train.sync(checkout)
    return 0

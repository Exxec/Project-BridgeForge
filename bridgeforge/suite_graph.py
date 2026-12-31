"""`suite-graph`: which project uses what of which other project, and whether each link still holds (ROADMAP-3 111.1).

`EDGES` is the record: producer, consumer, the files on both sides, the consumer's tests, and how the consumer is tied to a version of
the producer (its pin). The command clones the projects and checks the record against them:

- a file or test the record names is gone: MISSING;
- the pin holds another version than the producer has now: STALE, or BEHIND for a pinned commit a robot still moves forward;
- a link in the code that the record does not have (an import, a checkout in a workflow, a pin file): UNDECLARED;
- a repository that could not be fetched: INACCESSIBLE, never counted as fine;
- pinned commits that wait for each other: a CYCLE. Projects that use each other's files without such a pin are only noted.

It finds imports, `-m` calls, workflow checkouts, installs from GitHub and pin files, and looks per direction whether any link is recorded: a second kind of use between
the same two projects is not named. A format written again by hand on the other side shows none of these, so such an edge is known only because it is recorded here. With `--affected PROJECT` it lists who is downstream, directly and through others, and
their tests, without a network. With `--changed-since COMMIT` (or `--changed PATH ...`) it follows the changed files instead and says which
links they reach and why each other one is spared (`suite_impact.py`, 111.2); `--run` also runs the reached tests in the clones against this
checkout's code (`suite_impact_run.py`). It changes nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .contract_check import PIN, Inaccessible, clone, commit_of, git_environment
from .suite_health import SUITE

GAME = "Starsector"  # the game itself: no repository, only builds
BRIDGEFORGE, VOIDSMITH, SPW, GO, SALVOR, SPRITEFORGE, REVENANTLIB = SUITE
PACKAGES = {"bridgeforge": BRIDGEFORGE, "starsector_variant_generator": VOIDSMITH, "spw": SPW, "salvor": SALVOR, "spriteforge": SPRITEFORGE}
OK, BEHIND, UNPINNED, STALE, MISSING, UNDECLARED, INACCESSIBLE, CYCLE = (
    "OK", "BEHIND", "UNPINNED", "STALE", "MISSING", "UNDECLARED", "INACCESSIBLE", "CYCLE")
FAULTS = (STALE, MISSING, UNDECLARED, CYCLE)
PIN_MAY_LAG = timedelta(days=9)  # a nightly job moves it; a week of red nights and two days for a late runner

CONTRACT, COMMIT, COPY, BUILD, NO_PIN = "contract", "commit", "copy", "build", "none"


@dataclass(frozen=True)
class Edge:
    what: str
    producer: str
    consumer: str
    produced: tuple[str, ...]  # files or folders of the producer
    used: tuple[str, ...]  # files or folders of the consumer that depend on them
    tests: tuple[str, ...]  # the consumer's tests that notice a break
    pin: str = NO_PIN
    pin_path: str | None = None  # contract, commit: the file holding it; copy: the consumer's copy of `produced[0]`; build: the folder of one file per build
    stand_in: bool = False  # the consumer's tests put something of their own in the producer's place, so their pass says nothing of it


GENE = "docs/contracts/gene"
SPW_TESTS = "tests/test_gene_contract.py"
GO_TESTS = "ssmt-project/src/test/java/com/ssmt/project"
EDGES = (
    Edge("gene contract", BRIDGEFORGE, SPW, (GENE, "bridgeforge/genome/contract.py"), ("spw/gene_manifest.py",), (SPW_TESTS, "tests/test_gene_cost.py"), CONTRACT, PIN),
    Edge("gene contract", BRIDGEFORGE, REVENANTLIB, (GENE, "bridgeforge/genome/contract.py"), ("tools/gene_contract.py",), (SPW_TESTS,), CONTRACT, PIN),
    Edge("gene contract", BRIDGEFORGE, VOIDSMITH, (GENE, "bridgeforge/genome/contract.py"), ("src/starsector_variant_generator/core/gene_manifest.py",),
         ("tests/test_gene_contract.py", "tests/test_gene_variants.py"), CONTRACT, PIN),
    Edge("gene contract", BRIDGEFORGE, SPRITEFORGE, (GENE, "bridgeforge/genome/contract.py"), ("spriteforge/gene_manifest.py", "spriteforge/gene_check.py"),
         (SPW_TESTS, "tests/test_gene_check.py"), CONTRACT, PIN),
    Edge("gene contract", BRIDGEFORGE, GO, (GENE, "bridgeforge/genome/contract.py"), ("ssmt-project/src/main/java/com/ssmt/project/BridgeForgeGeneManifest.java",),
         (f"{GO_TESTS}/BridgeForgeGeneContractTest.java",), CONTRACT, PIN),
    Edge("gene contract", BRIDGEFORGE, SALVOR, (GENE, "bridgeforge/genome/contract.py"), ("salvor/gene_saves.py",), ("tests/test_gene_saves.py",), CONTRACT, PIN),
    Edge("save reader and live runner (Python code)", BRIDGEFORGE, SALVOR, ("bridgeforge/save", "bridgeforge/live", "bridgeforge/scan"), ("salvor/diagnosis.py", "salvor/repair.py"),
         ("tests/test_provider_contract.py", "tests/test_cycles.py", "tests/test_no_descriptor.py"), COMMIT, "bridgeforge.pin"),
    Edge("in-game probe, built with `-m bridgeforge build-probe-mod`", BRIDGEFORGE, SALVOR,
         ("probe-mod", "bridgeforge/__main__.py", "bridgeforge/cli.py", "bridgeforge/cli_commands.py", "bridgeforge/rig/cmd_rig.py", "bridgeforge/probe"),
         ("salvor/rig_probe_build.py",), ("tests/test_rig_probe_build.py",), COMMIT, "bridgeforge.pin", stand_in=True),
    Edge("frame times of a played run", BRIDGEFORGE, SPW, ("bridgeforge/measured_run.py",), ("spw/budget.py",), ("tests/test_budget.py",)),
    Edge("performance report", SPW, BRIDGEFORGE, ("spw/interchange.py",), ("bridgeforge/spw_bridge.py",), ("tests/test_spw_bridge.py", "tests/test_contract_check.py")),
    Edge("translation method", BRIDGEFORGE, GO, ("fixtures/translation-conformance", "bridgeforge/translation.py"),
         ("ssmt-cli/src/main/java/com/ssmt/cli/BridgeForgeTranslationCommand.java",), (f"{GO_TESTS}/BridgeForgeTranslationConformanceTest.java",), COPY, "fixtures/translation-conformance"),
    Edge("run record", BRIDGEFORGE, GO, ("fixtures/runtime-context", "bridgeforge/run_manifest.py"), ("ssmt-cli/src/main/java/com/ssmt/cli/AssuranceCommand.java",),
         (f"{GO_TESTS}/RuntimeContextConformanceTest.java", f"{GO_TESTS}/RunRecordImportTest.java"), COPY, "fixtures/runtime-context"),
    Edge("localization coverage manifest", GO, BRIDGEFORGE, ("fixtures/coverage-manifest", "ssmt-cli/src/main/java/com/ssmt/cli/AssessCommand.java"), ("bridgeforge/localization_coverage.py",), ("tests/test_go_coverage_manifest_contract.py",)),
    Edge("methods the fixers call (jar)", REVENANTLIB, BRIDGEFORGE, ("working/jars/RevenantLib.jar",), ("bridgeforge/revenantlib_contract.py", "bridgeforge/fixers"),
         ("tests/test_revenantlib_contract.py",)),
    Edge("game API", GAME, REVENANTLIB, (), ("working/jars/RevenantLib.jar",), ()),
    Edge("industry fields of the game's classes", GAME, SALVOR, (), ("salvor/industry_fields.py",), (), BUILD, "salvor/data/industry_fields"),
)

CHECKOUT = re.compile(r"(?:^\s*(?:-\s*)?repository:\s*[\"']?|git\+(?:https|ssh)://(?:git@)?github\.com/)Exxec/([\w-]+(?:\.(?!git\b)[\w-]+)*)", re.M | re.I)
_ONE_OF = "|".join(PACKAGES)
IMPORT = re.compile(rf"^\s*(?:from\s+|import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*)({_ONE_OF})\b|[\"']-m[\"']\s*,\s*[\"']({_ONE_OF})\b", re.M)
READ_LIMIT = 2_000_000


def tracked(folder: Path) -> list[str]:
    done = subprocess.run(["git", "ls-files", "-z"], cwd=folder, capture_output=True, stdin=subprocess.DEVNULL, timeout=120, check=True, env=git_environment(os.environ))
    return sorted(name for name in done.stdout.decode("utf-8", "replace").split("\0") if name)


def links_in_code(repo: str, folder: Path) -> dict[str, str]:
    """{other project: the first file that ties `repo` to it}, from imports, workflow checkouts and pin files."""
    found: dict[str, str] = {}

    def note(other: str, where: str) -> None:
        if other != repo:
            found.setdefault(other, where)

    by_name = {name.rpartition("/")[2].lower(): name for name in SUITE}
    for name in tracked(folder):
        path, top = folder / name, name.split("/")[0]
        if top.endswith("-pins") or ("/" not in name and name.endswith(".pin")):
            if owner := PACKAGES.get(top.removesuffix("-pins").removesuffix(".pin")):
                note(owner, name)
            continue
        workflow = (name.startswith(".github/") and name.endswith((".yml", ".yaml"))) or name == "pyproject.toml"
        if not (workflow or name.endswith(".py")) or not path.is_file() or path.stat().st_size > READ_LIMIT:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in (CHECKOUT if workflow else IMPORT).finditer(text):
            if owner := (by_name.get(match[1].lower()) if workflow else PACKAGES.get(match[1] or match[2])):
                note(owner, name)
    return found


def first_other(ours: Path, theirs: Path) -> str | None:
    """The first file of the producer's folder that the copy lacks or holds with other bytes, or that only the copy has."""
    def files(root: Path) -> dict[str, Path]:
        return {path.relative_to(root).as_posix(): path for path in sorted(root.rglob("*")) if path.is_file()}

    if ours.is_file():
        return None if theirs.is_file() and ours.read_bytes().replace(b"\r\n", b"\n") == theirs.read_bytes().replace(b"\r\n", b"\n") else f"{ours.name} differs"
    left, right = files(ours), files(theirs)
    for name in sorted(left.keys() | right.keys()):
        if name not in left or name not in right:
            return f"{name} is only in the {'copy' if name in right else 'original'}"
        if left[name].read_bytes().replace(b"\r\n", b"\n") != right[name].read_bytes().replace(b"\r\n", b"\n"):
            return f"{name} differs"
    return None


def _git(folder: Path, *args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, check=False, env=git_environment(os.environ))
    return done.stdout.strip() if done.returncode == 0 else None


def commit_state(pinned: str, producer: Path, now: datetime | None = None) -> tuple[str, str]:
    """How far a pinned commit lies behind the producer. `producer` needs its history: this checkout has it, a shallow clone does not."""
    if not re.fullmatch(r"[0-9a-f]{40}", pinned):
        return STALE, "the pin holds no commit"
    behind = _git(producer, "rev-list", "--count", f"{pinned}..HEAD")
    if behind is None and _git(producer, "rev-parse", "--is-shallow-repository") == "true":
        return INACCESSIBLE, f"this checkout has no history to find commit {pinned[:8]} in"
    if behind is None or _git(producer, "merge-base", "--is-ancestor", pinned, "HEAD") is None:
        return STALE, f"commit {pinned[:8]} is not in the producer's history here"
    if behind == "0":
        return OK, f"pinned to the current commit {pinned[:8]}"
    # Since the first commit it lacks: after a quiet month the first new commit does not make the pin a month old, and a robot that died shows although no more follow.
    # A merged branch counts from its merge: its own commits can be weeks old, and made a pin of two hours ago stale.
    missed = [datetime.fromisoformat(line) for line in (_git(producer, "log", "--first-parent", "--format=%cI", f"{pinned}..HEAD") or "").split()]
    late = (now or datetime.now(timezone.utc)) - min(missed)
    return (STALE if late > PIN_MAY_LAG else BEHIND), f"pinned to {pinned[:8]}, {behind} commit(s) and {late.days} day(s) behind"


def pin_state(edge: Edge, producer: Path | None, consumer: Path, digest: str, build: str | None) -> tuple[str, str]:
    if edge.pin == NO_PIN or edge.pin_path is None:
        return UNPINNED, "not pinned: it follows the producer's newest version"
    path = consumer / edge.pin_path
    if not path.exists():
        return MISSING, f"no pin at {edge.pin_path}"
    if edge.pin == CONTRACT:
        held = path.read_text(encoding="ascii", errors="replace").strip()
        return (OK, "pins the current contract") if held == digest else (STALE, f"pins contract {held[:12]}, this checkout writes {digest[:12]}")
    if edge.pin == BUILD:
        held = ", ".join(sorted(p.stem for p in path.glob("*.json"))) or "no build"
        if build is None:
            return UNPINNED, f"has {held}; the target build is not known here"
        return (OK, f"has the target build {build}") if (path / f"{build}.json").is_file() else (STALE, f"has {held}, not the target build {build}")
    if producer is None:
        return INACCESSIBLE, "the producer could not be read"
    if edge.pin == COMMIT:
        return commit_state(path.read_text(encoding="ascii", errors="replace").strip(), producer)
    other = first_other(producer / edge.produced[0], path)
    return (STALE, f"its copy is not the original: {other}") if other else (OK, "its copy equals the original")


def judge(edge: Edge, folders: dict[str, Path | None], digest: str, build: str | None) -> dict:
    row = {"what": edge.what, "producer": edge.producer, "consumer": edge.consumer, "pin": edge.pin}
    consumer, producer = folders.get(edge.consumer), folders.get(edge.producer)
    unread = [repo for repo, folder in ((edge.producer, producer), (edge.consumer, consumer)) if folder is None and repo != GAME]
    if consumer is None or unread:
        return {**row, "outcome": INACCESSIBLE, "detail": f"could not read {' and '.join(unread)}"}
    gone = [f"{edge.producer}: {name}" for name in edge.produced if producer is not None and not (producer / name).exists()]
    gone += [f"{edge.consumer}: {name}" for name in (*edge.used, *edge.tests) if not (consumer / name).exists()]
    if gone:
        return {**row, "outcome": MISSING, "detail": "the record names what is not there: " + "; ".join(gone)}
    outcome, detail = pin_state(edge, producer, consumer, digest, build)
    return {**row, "outcome": outcome, "detail": detail}


def cycles(pairs: set[tuple[str, str]]) -> list[list[str]]:
    """The groups of projects that reach each other along (producer, consumer) pairs."""
    names = sorted({name for pair in pairs for name in pair})
    reach = {name: _downstream(name, pairs) for name in names}
    groups = {tuple(other for other in names if other in reach[name] and name in reach[other]) for name in names}
    return [list(group) for group in sorted(groups) if group]


def _downstream(start: str, pairs: set[tuple[str, str]]) -> set[str]:
    """Everything reached from `start`; `start` itself only when a way leads back to it."""
    found: set[str] = set()
    waiting = [start]
    while waiting:
        name = waiting.pop()
        fresh = {consumer for producer, consumer in pairs if producer == name} - found
        found |= fresh
        waiting += sorted(fresh)
    return found


def check(folders: dict[str, Path | None], digest: str, build: str | None, edges: tuple[Edge, ...] = EDGES) -> dict:
    """Judge the record against the projects' folders; None stands for a project that could not be fetched."""
    rows = [judge(edge, folders, digest, build) for edge in edges]
    recorded = {(edge.producer, edge.consumer) for edge in edges}
    for repo, folder in sorted(folders.items()):
        if folder is None:
            rows.append({"what": "links in its code", "producer": None, "consumer": repo, "pin": None, "outcome": INACCESSIBLE, "detail": "could not be read"})
            continue
        for other, where in sorted(links_in_code(repo, folder).items()):
            if (other, repo) not in recorded:
                rows.append({"what": "a link the record does not have", "producer": other, "consumer": repo, "pin": None, "outcome": UNDECLARED, "detail": where})
    for group in cycles({(edge.producer, edge.consumer) for edge in edges if edge.pin == COMMIT}):
        rows.append({"what": "pinned commits", "producer": None, "consumer": None, "pin": COMMIT, "outcome": CYCLE, "detail": "each waits for the other: " + ", ".join(group)})
    linked = {name for edge in edges for name in (edge.producer, edge.consumer)}
    return {"schema_version": 1, "rows": rows, "use_each_other": cycles({(edge.producer, edge.consumer) for edge in edges}),
            "no_links": sorted(name for name, folder in folders.items() if folder is not None and name not in linked)}


def affected(start: str, edges: tuple[Edge, ...] = EDGES) -> list[dict]:
    """Every consumer downstream of `start`, nearest first, with the way it is reached and its tests. A project met again is not followed again."""
    rows, seen, layer = [], {start}, [(start, [start])]
    while layer:
        following: dict[str, list[str]] = {}
        for name, way in layer:
            for edge in edges:
                if edge.producer == name and edge.consumer not in seen:
                    rows.append({"consumer": edge.consumer, "direct": name == start, "way": [*way, edge.consumer], "what": edge.what, "tests": list(edge.tests)})
                    following.setdefault(edge.consumer, [*way, edge.consumer])
        seen |= following.keys()
        layer = sorted(following.items())
    return rows


def exit_code(result: dict) -> int:
    """0: every link holds. 1: one does not. 2: none is known to be broken, but one could not be read."""
    outcomes = {row["outcome"] for row in result["rows"]}
    return 1 if outcomes & set(FAULTS) else 2 if INACCESSIBLE in outcomes else 0


def _short(name: str | None) -> str:
    return (name or "").removeprefix("Exxec/")


def render(result: dict) -> str:
    lines = [f"{row['outcome']:<13}{_short(row['producer'])}{' -> ' if row['producer'] else ''}{_short(row['consumer'])}: {row['what']}: {row['detail']}" for row in result["rows"]]
    lines += [f"note: {', '.join(map(_short, group))} use each other's files" for group in result["use_each_other"]]
    lines += [f"note: {_short(name)} has no link to another project" for name in result["no_links"]]
    return "\n".join(lines) + "\n"


def render_affected(start: str, rows: list[dict]) -> str:
    if not rows:
        return f"No project uses {_short(start)}.\n"
    return "".join(f"{'direct' if row['direct'] else 'indirect':<9}{' -> '.join(map(_short, row['way']))}: {row['what']}: {', '.join(row['tests']) or 'no test'}\n" for row in rows)


def project_name(text: str) -> str:
    for name in (*SUITE, GAME):
        if text.lower() in (name.lower(), _short(name).lower(), _short(name).lower().removeprefix("project-")):
            return name
    raise argparse.ArgumentTypeError(f"not a project of the suite: {text} (one of {', '.join(map(_short, (*SUITE, GAME)))})")


def _target_build() -> str | None:
    """The build the revivals target, from this machine's registry; None where there is none (CI)."""
    from .paths import data_root

    path = data_root() / "bridgeforge-state" / "target.json"
    if not path.is_file():
        return None
    try:
        return str(json.loads(path.read_text(encoding="utf-8"))["build"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"the target build is not known: {path.name}: {error!r}", file=sys.stderr)
        return None


def fetch_all(work: Path, here: Path, fetch: Callable[[str, Path], str] = clone) -> dict[str, Path | None]:
    """The projects' folders: this checkout for BridgeForge, a fresh clone for each other one, None for one that could not be fetched."""
    def one(repo: str) -> Path | None:
        folder = work / _short(repo)
        try:
            fetch(repo, folder)
        except Inaccessible as error:
            print(f"{repo}: {error}", file=sys.stderr)
            return None
        return folder

    others = [repo for repo in SUITE if repo != BRIDGEFORGE]
    with ThreadPoolExecutor(len(others)) as pool:
        return {BRIDGEFORGE: here, **dict(zip(others, pool.map(one, others), strict=True))}


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-graph", help="which of the seven projects uses what of which other one: clones them and names a stale pin, a missing file or test, a link nobody "
                                    "recorded and a cycle of pins; exit 1 for one of these, 2 when a project could not be read")
    parser.add_argument("--affected", type=project_name, metavar="PROJECT", help="only list who is downstream of PROJECT, directly or through others, with their tests (no network)")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--changed-since", metavar="COMMIT", help="which links the files changed in this checkout since COMMIT reach, with the tests to run, and why the others are spared")
    which.add_argument("--changed", nargs="+", metavar="PATH", help="the same for these files of --project")
    parser.add_argument("--project", type=project_name, help="whose files --changed names (default: BridgeForge)")
    parser.add_argument("--run", action="store_true", help="with --changed-since: run the reached Python tests in fresh clones of those projects against this checkout's code; exit 1 when the change breaks one, "
                        "2 when something it reaches could not be run or failed before too")
    parser.add_argument("--build", help="the game build to compare with (default: this machine's target)")
    parser.add_argument("--allow-unchecked", action="store_true", help="exit 0 when the only trouble is a project that could not be read (a CI job without access to the private ones)")
    parser.add_argument("--json", action="store_true")


def _run_changed(args: argparse.Namespace, here: Path) -> int:
    from .regress_changed import RegressChangedError, changed_paths
    from .suite_impact import impact, in_project
    from .suite_impact import render as render_impact
    from .suite_impact_run import code_of, exit_code as ran_exit, render as render_ran, run

    start = args.project or BRIDGEFORGE
    rows: list[dict] | None = None
    try:
        if args.changed is None and args.project:
            raise ValueError("--project goes with --changed; --changed-since reads this checkout")
        changed = changed_paths(here, args.changed_since) if args.changed is None else args.changed
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folders = fetch_all(Path(folder).resolve(), here)
            if args.changed is not None and start != GAME:
                own = folders.get(start)
                changed = in_project(own, changed, tracked(own) if own is not None else [])
            result = impact(start, changed, folders, EDGES)
            if args.run:
                rows = run(result, folders, EDGES, here, lambda: code_of(here, args.changed_since, Path(folder).resolve() / "before"),
                           say=lambda line: print(line, file=sys.stderr, flush=True))
                result["ran"] = rows
    except (RegressChangedError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) + "\n" if args.json else render_impact(result) + (f"\n{render_ran(rows)}" if rows else ""), end="")
    return ran_exit(rows) if rows is not None else 0


def run_cli(args: argparse.Namespace) -> int:
    from .genome.contract import contract_files, contract_sha256
    from .paths import checkout_root

    if args.affected:
        rows = affected(args.affected)
        print(json.dumps({"schema_version": 1, "project": args.affected, "affected": rows}, indent=2) + "\n" if args.json else render_affected(args.affected, rows), end="")
        return 0
    here = checkout_root()
    if args.run and args.changed_since is None:
        print("--run goes with --changed-since: only this checkout holds changed code to run", file=sys.stderr)
        return 2
    if args.changed_since is not None or args.changed is not None:
        return _run_changed(args, here)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        result = check(fetch_all(Path(folder).resolve(), here), contract_sha256(contract_files()), args.build or _target_build())
    result["bridgeforge_commit"] = commit_of(here)
    print(json.dumps(result, indent=2) + "\n" if args.json else render(result), end="")
    code = exit_code(result)
    return 0 if code == 2 and args.allow_unchecked else code

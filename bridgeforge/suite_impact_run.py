"""Run the tests a change reaches in the other projects, against the changed code (ROADMAP-3 111.2, `suite-graph --changed-since COMMIT --run`).

Only a run in which the change takes part says anything, so each link is run the way its consumer is tied to BridgeForge:

- it imports our code (a pinned commit): its recorded tests, and every other one that imports what changed, run with this checkout's code in
  place of the pinned one, uncommitted changes included;
- it pins our gene contract: the current contract is laid over its copy (`contract_check.gene_result`);
- it holds a copy of our files, or a pin, equal to what we have now: SAME, nothing it reads changed;
- anything else, and tests that are not Python, are NOT_RUN with the reason. That is never a pass.

A file with a failing test is run again with the code of COMMIT. Only when each of its failures is there too: FAILED_BEFORE, not this change's doing. The projects are the fresh clones
`suite-graph` made; their code runs without this process's GitHub tokens.
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .agent_command import kill_tree, start_family
from .contract_check import BROKEN, GENE_CONSUMERS, OK, gene_result, import_path, project_environment
from .suite_impact import tests_that_use
from .suite_graph import BRIDGEFORGE, COMMIT, CONTRACT, COPY, Edge, first_other

PASSED, SAME, FAILED, FAILED_BEFORE, NOT_RUN = "PASSED", "SAME", "FAILED", "FAILED_BEFORE", "NOT_RUN"
LIMIT = 900
_NO_TEST_RAN = 5  # unittest's exit code when it ran none, or skipped all; any other is a failure, also after its "OK" (a crash on the way out)
AT_ONCE = max(2, min(12, (os.cpu_count() or 4) // 3))  # each is a Python process that may start Java
_FIRST = (FAILED, FAILED_BEFORE, NOT_RUN)  # what a reader has to act on comes before what passed


@dataclass(frozen=True)
class Ran:
    outcome: str
    detail: str
    failures: frozenset[str] = frozenset()  # unittest's own lines, `FAIL: name (module.Class.name)`


def judge(code: int, said: str) -> Ran:
    """What one `python -m unittest` run says. Nothing run, or everything skipped, is no pass."""
    ran = re.search(r"^Ran (\d+) tests?\b", said, re.MULTILINE)
    count = int(ran[1]) if ran else 0
    failures = [line.strip() for line in said.splitlines() if line.startswith(("FAIL:", "ERROR:", "UNEXPECTED SUCCESS:"))]
    if code and (code != _NO_TEST_RAN or failures or not ran):  # before the skips: a class that cannot be set up counts as no test run
        last = (said.strip().splitlines() or [""])[-1]
        told = failures[0] if failures else f"exit code {code}" + (f" after: {last}" if last else "")
        return Ran(FAILED, told[:300], frozenset(failures))
    skipped = sum(int(number) for number in re.findall(r"^(?:OK|NO TESTS RAN) \(.*?\bskipped=(\d+)", said, re.MULTILINE))
    if count > skipped:
        return Ran(PASSED, f"{count} tests" + (f", {skipped} skipped" if skipped else ""))
    return Ran(NOT_RUN, f"all {skipped} tests were skipped" if skipped else "it holds no test")


def run_test(folder: Path, test: str, code: Path) -> Ran:
    """One test file of the project in `folder`, with `code` as the BridgeForge it imports."""
    place, _, name = test.rpartition("/")
    command = [sys.executable, "-m", "unittest", "discover", "-s", place or ".", "-p", name]
    # A file, not a pipe: what the test started (a java) holds a pipe open, and the limit then never came (as in agent_command.run_to_end).
    with tempfile.TemporaryFile() as said:
        process, family = start_family(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said, env={**project_environment(), **import_path(folder, code)})
        try:
            code_given = process.wait(timeout=LIMIT)
        except subprocess.TimeoutExpired:
            return Ran(NOT_RUN, f"it did not end within {LIMIT} s")
        finally:
            if process.poll() is None:
                kill_tree(process)
            family.end()
        said.seek(0)
        return judge(code_given, said.read().decode("utf-8", errors="replace"))


def code_of(repo: Path, commit: str, folder: Path) -> Path:
    """The tracked files of `commit` in `folder`."""
    done = subprocess.run(["git", "archive", "--format=tar", commit], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=300, check=False)
    if done.returncode:
        raise ValueError(f"the code of {commit} could not be taken out: {done.stderr.decode('utf-8', 'replace').strip()}")
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as packed:
        packed.extractall(folder, filter="data")
    return folder


def _own_tests(repo: str) -> list[str]:
    """The test files `gene_result` runs for this consumer."""
    return [word.replace(".", "/") + ".py" for one in GENE_CONSUMERS if one.repo == repo and one.copy for word in one.tests if word.startswith("tests.")]


def _contract(repo: str, folder: Path) -> Ran:
    from .genome.contract import contract_files, contract_sha256

    consumer = next(one for one in GENE_CONSUMERS if one.repo == repo)
    current = contract_files()
    row = gene_result(consumer, current, contract_sha256(current), folder)
    return Ran({OK: PASSED if consumer.tests and consumer.copy else SAME, BROKEN: FAILED}.get(row["outcome"], NOT_RUN), row["detail"])


def _copy(edge: Edge, folder: Path, here: Path) -> Ran:
    other = first_other(here / edge.produced[0], folder / str(edge.pin_path))
    return Ran(NOT_RUN, f"its copy is not ours now ({other}); it is tested when the copy is renewed there") if other else Ran(SAME, "its copy equals ours, so nothing it reads changed")


def _why_not(row: dict, edge: Edge, folder: Path | None) -> str | None:
    if folder is None:
        return "the project could not be read"
    if row["producer"] != BRIDGEFORGE:
        return f"it takes from {row['producer'].removeprefix('Exxec/')}, whose own files did not change"
    if edge.pin not in (COMMIT, CONTRACT, COPY):
        return "it reads files written by hand on its side, so its tests say nothing of this change (`contract-check` runs both ends)"
    return None if edge.tests else "no test is recorded"


def run(result: dict, folders: dict[str, Path | None], edges: tuple[Edge, ...], here: Path, before: Callable[[], Path], *, say: Callable[[str], None] = lambda _line: None) -> list[dict]:
    """The reached links of `result` with an outcome each; `before` gives the code the change started from."""
    by_name = {(edge.producer, edge.consumer, edge.what): edge for edge in edges}
    rows: list[dict] = []
    wanted: dict[tuple[str, str], Path] = {}
    importing: dict[str, Path] = {}

    def add(row: dict, tests: list[str], folder: Path) -> None:
        for test in tests:
            row["tests"].append({"test": test})
            if test.endswith(".py"):
                wanted[row["consumer"], test] = folder

    for reached in result["reached"]:
        edge, folder = by_name[reached["producer"], reached["consumer"], reached["what"]], folders.get(reached["consumer"])
        row: dict = {"consumer": reached["consumer"], "what": reached["what"], "tests": []}
        rows.append(row)
        if (why := _why_not(reached, edge, folder)) or folder is None:
            row["tests"].append({"test": None, "outcome": NOT_RUN, "detail": why})
            continue
        if edge.pin in (CONTRACT, COPY):
            told = _contract(edge.consumer, folder) if edge.pin == CONTRACT else _copy(edge, folder, here)
            row["tests"].append({"test": None, "outcome": told.outcome, "detail": told.detail})
            if edge.pin == CONTRACT and (own := _own_tests(edge.consumer)):  # the contract now lies over its copy, so its other tests read it too
                add(row, [test for test in edge.tests if test not in own], folder)
            continue
        importing[edge.consumer] = folder
        if edge.stand_in:
            row["tests"].append({"test": None, "outcome": NOT_RUN, "detail": f"{', '.join(edge.tests)} puts its own answer in our command's place, so its pass says nothing of it"})
        else:
            add(row, list(edge.tests), folder)
    for consumer, folder in importing.items():
        more = [test for test in tests_that_use(here, folder, result["changed"]) if (consumer, test) not in wanted]
        if more:
            rows.append({"consumer": consumer, "what": "its other tests that import what changed", "tests": []})
            add(rows[-1], more, folder)
    told_of = _outcomes(wanted, here, before, say)
    for row in rows:
        for test in row["tests"]:
            if "outcome" not in test:
                told = told_of.get((row["consumer"], test["test"]), Ran(NOT_RUN, "not Python: its own CI runs it"))
                test |= {"outcome": told.outcome, "detail": told.detail}
    return rows


def _outcomes(wanted: dict[tuple[str, str], Path], here: Path, before: Callable[[], Path], say: Callable[[str], None]) -> dict[tuple[str, str], Ran]:
    told_of: dict[tuple[str, str], Ran] = {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for key, told in zip(wanted, pool.map(lambda key: run_test(wanted[key], key[1], here), wanted), strict=True):
            told_of[key] = told
            say(f"[{len(told_of)}/{len(wanted)}] {key[0].removeprefix('Exxec/')} {key[1]}: {told.outcome} ({told.detail})")
        failed = [key for key, told in told_of.items() if told.outcome == FAILED]
        if failed:
            old = before()
            for key, then in zip(failed, pool.map(lambda key: run_test(wanted[key], key[1], old), failed), strict=True):
                now = told_of[key]
                if then.outcome != FAILED:
                    continue
                fresh = sorted(now.failures - then.failures) or ([now.detail] if not now.failures and (then.failures or now.detail != then.detail) else [])
                told_of[key] = Ran(FAILED, f"{fresh[0]} (it failed otherwise before the change)", now.failures) if fresh else Ran(FAILED_BEFORE, f"{now.detail}; with the code before the change: {then.detail}")
    return told_of


def exit_code(rows: list[dict]) -> int:
    """1: the change breaks a test. 2: it breaks none that ran, but something it reaches was not run or failed before too. 0: all passed or is the same."""
    outcomes = {test["outcome"] for row in rows for test in row["tests"]}
    return 1 if FAILED in outcomes else 2 if outcomes - {PASSED, SAME} else 0


def render(rows: list[dict]) -> str:
    told = sorted(((test, row) for row in rows for test in row["tests"]), key=lambda pair: _FIRST.index(pair[0]["outcome"]) if pair[0]["outcome"] in _FIRST else len(_FIRST))
    return "".join(f"{test['outcome']:<14}{row['consumer'].removeprefix('Exxec/')}: {row['what']}{': ' + test['test'] if test['test'] else ''}: {test['detail']}\n" for test, row in told)

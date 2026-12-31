"""`contract-check`: run both ends of the contracts between the projects at their current revisions (ROADMAP-3 108.1).

`gene sisters` compares pins. This runs the code: SPW's own exporter writes a performance report that BridgeForge's reader must read
back as the numbers put in, and each consumer of the gene contract judges the contract this checkout writes, whatever it has pinned.
Per pair: both commits and OK, BROKEN (with the first field or test that does not fit), NOT_RUN (this machine cannot run that end) or
INACCESSIBLE (the repository could not be fetched), which never counts as passing.

It clones the projects into a temporary folder and runs their code there, without this process's GitHub tokens. Only for the owner's
own repositories.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .paths import DATA_ROOT_ENV
from .safeio import atomic_write_bytes, safe_rmtree
from .spw_bridge import SpwBridgeError, ingest_spw_report

OK, BROKEN, NOT_RUN, INACCESSIBLE = "OK", "BROKEN", "NOT_RUN", "INACCESSIBLE"
PIN = "bridgeforge-pins/gene-contract.sha256"
LIMIT = 600
SECRETS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


@dataclass(frozen=True)
class GeneConsumer:
    repo: str
    copy: str | None  # its copy of the contract folder; None: it pins the contract without one
    tests: tuple[str, ...]  # what judges the contract, after the Python interpreter; empty: not Python


GENE_CONSUMERS = (
    GeneConsumer("Exxec/SPW", "tests/fixtures/gene-contract", ("-m", "unittest", "tests.test_gene_contract")),
    GeneConsumer("Exxec/RevenantLib", "fixtures/gene-contract", ("-m", "unittest", "tests.test_gene_contract")),
    GeneConsumer("Exxec/Project-VoidSmith", "tests/fixtures/gene-contract", ("-m", "unittest", "tests.test_gene_contract")),
    GeneConsumer("Exxec/SpriteForge", "tests/gene-contract", ("-m", "unittest", "tests.test_gene_contract")),
    GeneConsumer("Exxec/Project-Go", "fixtures/gene-contract", ()),
    GeneConsumer("Exxec/Project-Salvor", None, ()),
)
SPW = "Exxec/SPW"

# What the reader must give back for `EXPORT_INPUT`. A measured 0 and "not measured" are different answers.
EXPECTED_SAMPLES = {"busy_mod": 120, "zero_mod": 0, "quiet_mod": None}
EXPORT_INPUT = {
    "analysis": {"attribution": {"execution_samples_event_read": {"status": "OK"}, "total_samples_attributed": 160,
                                 "samples_by_owner": {"busy_mod": 120, "zero_mod": 0, "AMBIGUOUS": 40}}},
    "inventory": {"mods": [{"id": name, "relative_root": f"mods/{name}", "metadata_sha256": "0" * 64, "enabled": True, "duplicate_id": False}
                           for name in EXPECTED_SAMPLES]}}
EXPORTER = ("import json, sys; sys.path.insert(0, '.'); from pathlib import Path; from spw.interchange import performance_export, write_json; "
            "given = json.load(sys.stdin); write_json(Path(sys.argv[1]), performance_export(given['analysis'], given['inventory'], {}, 'STANDARD'))")

Fetch = Callable[[str, Path], str]


class Inaccessible(Exception):
    """The repository could not be fetched."""


GIT_PLACE = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE",
                       "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE", "GIT_NO_REPLACE_OBJECTS", "GIT_IMPLICIT_WORK_TREE"})


def git_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """Without what ties git to one repository (`git rev-parse --local-env-vars`): git sets it for its hooks, and it beats the folder a command runs in,
    so a clone or a deleted worktree would be the caller's own (112.1)."""
    return {name: value for name, value in environment.items() if name.upper() not in GIT_PLACE}


def project_environment() -> dict[str, str]:
    """For code of another project or another time: no secrets, not our modules, and not this machine's data folder."""
    env = {key: value for key, value in git_environment(os.environ).items() if key.upper() not in {*SECRETS, "PYTHONPATH", DATA_ROOT_ENV}}
    return {**env, "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def import_path(folder: Path | None, *first: Path) -> dict[str, str]:
    """PYTHONPATH for a project's own tests: `first`, then its `src` folder when it keeps its package there (VoidSmith does)."""
    places = [*first, *([folder / "src"] if folder and (folder / "src").is_dir() else [])]
    return {"PYTHONPATH": os.pathsep.join(map(str, places))} if places else {}


def _run(command: list[str], cwd: Path | None = None, given: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, input=given, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LIMIT, check=False,
                          env={**project_environment(), **import_path(cwd)})


def clone(repo: str, folder: Path) -> str:
    """The current main branch of `repo` in `folder`; its commit."""
    try:
        # Not through _run: a private repository may need the token that the project's own code must not see.
        done = subprocess.run(["git", "clone", "-q", "--depth", "1", f"https://github.com/{repo}.git", str(folder)], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=LIMIT, check=False, env={**git_environment(os.environ), "GIT_TERMINAL_PROMPT": "0"})
        if done.returncode:
            raise Inaccessible((done.stderr.strip().splitlines() or ["git clone failed"])[-1])
        return commit_of(folder)
    except (OSError, subprocess.SubprocessError) as error:
        raise Inaccessible(str(error)) from None


def commit_of(folder: Path) -> str:
    done = _run(["git", "rev-parse", "HEAD"], folder)
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    return (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1][:300]


def spw_problem(folder: Path, work: Path) -> str | None:
    """The first field of SPW's report that BridgeForge's reader does not read back as it was put in."""
    report = work / "performance-report.json"
    done = _run([sys.executable, "-c", EXPORTER, str(report)], folder, json.dumps(EXPORT_INPUT))
    if done.returncode or not report.is_file():
        return f"SPW's exporter failed: {_last_line(done)}"
    try:
        read = ingest_spw_report(report)
    except SpwBridgeError as error:
        return str(error).replace(str(report), report.name)
    rows = {row.get("mod_id"): row for row in read["per_mod"]}  # type: ignore[attr-defined]
    for name, samples in EXPECTED_SAMPLES.items():
        if name not in rows:
            return f"mods[].mod_id: {name!r} was exported and not read"
        if "attributed_samples" not in rows[name]:
            return f"schema_version: {read['report_schema_version']!r} is not read as a report of samples"
        if rows[name]["attributed_samples"] != samples or rows[name].get("malformed"):
            return f"mods[{name}].attributed_samples: put in {samples!r}, read {rows[name]['attributed_samples']!r}"
    return None


def _first_difference(old: object, new: object, where: str = "") -> str | None:
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            if key not in new or key not in old:
                return f"{where}/{key} ({'removed' if key in old else 'new'})"
            if found := _first_difference(old[key], new[key], f"{where}/{key}"):
                return found
        return None
    return None if old == new else f"{where or '/'} (was {json.dumps(old)[:80]}, is {json.dumps(new)[:80]})"


def contract_drift(copy: Path, current: dict[str, bytes]) -> str | None:
    """The first place where a consumer's copy differs from the contract this checkout writes. The schema is named before the hashes."""
    for relative in sorted(current, key=lambda name: (name == "CONTRACT.json", not name.endswith("schema.json"), name)):
        path = copy / relative
        if not path.is_file():
            return f"{relative} (new)"
        if (data := path.read_bytes()) != current[relative]:
            try:
                return f"{relative} {_first_difference(json.loads(data), json.loads(current[relative])) or '(only its bytes)'}"
            except ValueError:
                return f"{relative} (its copy is not JSON)"
    return None


def gene_result(consumer: GeneConsumer, current: dict[str, bytes], digest: str, folder: Path) -> dict:
    """Judge the current contract with the consumer's own tests, laid over its pinned copy."""
    pin = folder / PIN
    pinned = pin.read_text(encoding="ascii", errors="replace").strip() if pin.is_file() else None
    drift = contract_drift(folder / consumer.copy, current) if consumer.copy else None
    same = pinned == digest and drift is None
    note = "its pin is the current contract" if same else f"it pins another contract; first difference: {drift or 'the pin only'}"
    if not consumer.tests or not consumer.copy:
        # Its own CI runs the same bytes on every change, so an equal copy needs no second run here.
        return {"outcome": OK if same else NOT_RUN, "detail": f"{note}; {'its own CI judges it' if same else 'its reader is not run here'}",
                "older_pin": pinned is not None and pinned != digest and (not consumer.copy or (folder / consumer.copy).is_dir())}
    target = folder / consumer.copy
    if target.is_dir():
        safe_rmtree(target, [folder])
    for relative, data in current.items():
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(target / relative, data)
    pin.parent.mkdir(exist_ok=True)
    atomic_write_bytes(pin, f"{digest}\n".encode("ascii"))
    try:
        done = _run([sys.executable, *consumer.tests], folder)
    except subprocess.TimeoutExpired:
        return {"outcome": NOT_RUN, "detail": f"{note}; its reader's tests did not end within {LIMIT} s"}
    ran = [line for line in done.stderr.splitlines() if line.startswith("Ran ")]
    count = ran[0].split(" in ")[0].lower() if ran else ""
    skipped = sum(int(number) for number in re.findall(r"^OK \(.*?\bskipped=(\d+)", done.stderr, re.MULTILINE))
    whole_module = done.returncode and _last_line(done).startswith("unittest.case.SkipTest")  # `-m unittest NAME` ends so when the module itself skips
    if whole_module or not done.returncode and skipped and skipped >= sum(int(line.split()[1]) for line in ran):
        return {"outcome": NOT_RUN, "detail": f"{note}; its reader was not tried: every test was skipped ({count or _last_line(done)})"}
    if done.returncode or not ran or ran[0].startswith("Ran 0 "):
        failed = next((line for line in done.stderr.splitlines() if line.startswith(("FAIL:", "ERROR:"))), _last_line(done))
        return {"outcome": BROKEN, "detail": f"{note}; its reader rejects the current contract: {failed}"}
    return {"outcome": OK, "detail": f"{note}; its reader accepts the current one ({count}{f', {skipped} skipped' if skipped else ''})"}


def check(fetch: Fetch, here: str, work: Path) -> list[dict]:
    from .genome.contract import contract_files, contract_sha256

    current = contract_files()
    folders: dict[str, tuple[Path, str] | Inaccessible] = {}
    for repo in dict.fromkeys([SPW, *(consumer.repo for consumer in GENE_CONSUMERS)]):
        folder = work / repo.rpartition("/")[2]
        try:
            folders[repo] = (folder, fetch(repo, folder))
        except Inaccessible as error:
            folders[repo] = error

    def row(contract: str, repo: str, judge: Callable[[Path], dict]) -> dict:
        found = folders[repo]
        base = {"contract": contract, "repo": repo, "bridgeforge_commit": here}
        if isinstance(found, Inaccessible):
            return {**base, "commit": None, "outcome": INACCESSIBLE, "detail": str(found)}
        return {**base, "commit": found[1], **judge(found[0])}

    def judge_spw(folder: Path) -> dict:
        problem = spw_problem(folder, work)
        return {"outcome": BROKEN if problem else OK, "detail": problem or "every number put into SPW's exporter is read back"}

    rows = [row("spw-performance", SPW, judge_spw)]
    for consumer in GENE_CONSUMERS:
        rows.append(row("bridgeforge-gene", consumer.repo, partial(gene_result, consumer, current, contract_sha256(current))))
    return rows


def exit_code(rows: list[dict]) -> int:
    """0: every pair fits. 1: one is broken. 2: none is broken, but one was not checked."""
    outcomes = {row["outcome"] for row in rows}
    return 1 if BROKEN in outcomes else 0 if outcomes == {OK} else 2


def unchecked_beyond(rows: list[dict], allowed: Collection[str]) -> list[str]:
    """The pairs nobody checked that the caller did not name. A project whose reader never runs here (Project Go) and that pins an older
    contract is not one: it can pin the new contract only after the change to it is merged. One whose pin or copy is gone is."""
    return sorted({row["repo"] for row in rows if row["outcome"] in (NOT_RUN, INACCESSIBLE) and row["repo"] not in allowed
                   and not (row["outcome"] == NOT_RUN and row.get("older_pin"))})


def render(rows: list[dict]) -> str:
    return "".join(f"{row['outcome']:<13} {row['contract']}: BridgeForge {row['bridgeforge_commit'][:8]}, {row['repo']} {(row['commit'] or 'not fetched')[:11]}: {row['detail']}\n"
                   for row in rows)


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("contract-check", help="clone the sister projects and run both ends of each contract at their current commits: SPW's exporter against BridgeForge's "
                                    "reader, and the readers of the gene contract against this checkout's contract; exit 1 when a pair is broken, 2 when one could not be checked")
    parser.add_argument("--allow-unchecked", action="append", default=[], metavar="REPO", choices=sorted({SPW, *(consumer.repo for consumer in GENE_CONSUMERS)}),
                        help="exit 0 when the only trouble is that this project could not be checked (a CI job without access to the private ones); repeatable")
    parser.add_argument("--remember", action="store_true", help="keep the commits of each pair that fits in bridgeforge-state, where contract-hunt starts from when one breaks later; not from a checkout with changes")
    parser.add_argument("--json", action="store_true")


def _is_on_the_main_line(checkout: Path) -> bool:
    """Only there does contract-hunt find a commit again: a branch may never be pushed, and its commits are no step of the main line once it is merged."""
    from .worktrees import default_branch

    if (target := default_branch(checkout)) is None:
        return False
    clean, line = _run(["git", "status", "--porcelain"], checkout), _run(["git", "rev-list", "--first-parent", target, "--"], checkout)
    return clean.returncode == line.returncode == 0 and not clean.stdout.strip() and commit_of(checkout) in line.stdout.split()


def run_cli(args: argparse.Namespace) -> int:
    from .paths import checkout_root

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        rows = check(clone, commit_of(checkout_root()), Path(folder).resolve())
    print(json.dumps({"schema_version": 1, "pairs": rows}, indent=2) + "\n" if args.json else render(rows), end="")
    if args.remember:
        from .contract_hunt import remember
        from .paths import state_dir

        try:
            kept = remember(rows, state_dir(), _is_on_the_main_line(checkout_root()))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            print(f"bridgeforge: the pairs that fit could not be kept: {error}", file=sys.stderr)
            return 2
        print(f"kept as fitting: {', '.join(kept)}" if kept else "nothing kept: this checkout has changes or is not at a commit of origin's main line, or no pair fits", file=sys.stderr)
    code = exit_code(rows)
    if code != 2 or not args.allow_unchecked:
        return code
    beyond = unchecked_beyond(rows, args.allow_unchecked)
    if beyond:
        print(f"bridgeforge: not checked, and not named by --allow-unchecked: {', '.join(beyond)}", file=sys.stderr)
    return 2 if beyond else 0

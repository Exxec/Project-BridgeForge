"""`suite-snapshot`: one record of the seven projects as they are now, and whether that set is known to work together (ROADMAP-3 113.1).

It holds every project's commit and dependency files, the runs GitHub made for exactly those commits, the links between them (`suite_graph`),
both ends of each contract run for real (`contract_check`), the game build, Java and Python, the libraries and tools on the rig, and the
newest cost figures (`tests/run_cost.py`).

The label is KNOWN_GOOD only when nothing speaks against it. Every other record is NOT_KNOWN_GOOD with its reasons, each one of
FAILED (it was checked and is wrong), STALE (it was checked for another version) or MISSING (it was not checked, or could not be read).
What is not known is a reason, never left out. A record names this machine's private inputs: it stays in `bridgeforge-state/`, uncommitted.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import contract_check, suite_graph
from .file_hash import sha256_file
from .jsonl_log import read_records
from .merge_plan import PlanError, _gh_json
from .merge_train import Runner, subprocess_runner
from .pr_runs import PAGE, _key, outcome
from .safeio import atomic_write_json
from .suite_graph import BRIDGEFORGE, GO, REVENANTLIB, SUITE, VOIDSMITH, _git, _short

KNOWN_GOOD, NOT_KNOWN_GOOD = "KNOWN_GOOD", "NOT_KNOWN_GOOD"
FAILED, STALE, MISSING = "FAILED", "STALE", "MISSING"
DEPENDENCY_FILES = re.compile(r"(^|/)(uv\.lock|pyproject\.toml|requirements[^/]*\.txt|gradle\.lockfile|libs\.versions\.toml|gradle-wrapper\.properties|build\.gradle(\.kts)?)$")
OUR_JAR = "working/jars/RevenantLib.jar"
TEST_WORKFLOW = {VOIDSMITH: "tests", GO: "build"}  # every other project's is called CI; a pin or release job that passed says nothing about the tests
FULL_RUNS = {BRIDGEFORGE: {"push", "workflow_dispatch"}}  # its CI skips the tests of a pull request that changes only documents (96.5 C3)
COST_COMMANDS = ("done-audit", "finding-stats")

Reason = dict[str, str]


def reason(kind: str, about: str, why: str) -> Reason:
    return {"kind": kind, "about": about, "why": why}


def project(folder: Path) -> dict:
    """A project's commit, whether files were changed on top of it, and the hash of each file that names its dependencies."""
    names = [name for name in suite_graph.tracked(folder) if DEPENDENCY_FILES.search(name) and (folder / name).is_file()]
    changed = _git(folder, "status", "--porcelain")
    return {"commit": _git(folder, "rev-parse", "HEAD"), "changed_files": None if changed is None else len(changed.splitlines()),
            "dependency_files": {name: sha256_file(folder / name) for name in names}}


def runs_of(runner: Runner, repo: str, commit: str) -> dict:
    """The newest run of each workflow and event that GitHub made for this commit itself; `error` when they could not be read."""
    try:
        page = _gh_json(runner, ["gh", "api", f"repos/{repo}/actions/runs?head_sha={commit}&per_page={PAGE}"])
        listed = page.get("workflow_runs") if isinstance(page, dict) else None
        if not isinstance(listed, list) or int(page.get("total_count") or 0) > len(listed):
            return {"error": "GitHub did not give the whole list of runs", "runs": []}
    except (PlanError, OSError, ValueError) as error:
        return {"error": str(error), "runs": []}
    newest = {}
    for run in sorted(listed, key=lambda r: (str(r.get("created_at") or ""), int(r.get("id") or 0))):
        if run.get("head_sha") == commit:
            newest[_key(run)] = run
    return {"runs": [{"workflow": name, "event": event, "outcome": outcome(run), "conclusion": run.get("conclusion"), "url": run.get("html_url")}
                     for (name, event), run in sorted(newest.items())]}


def judge_project(repo: str, row: dict) -> list[Reason]:
    about = _short(repo)
    if not row.get("commit"):
        return [reason(MISSING, about, "the project could not be read")]
    found = []
    if row["changed_files"] is None:
        found.append(reason(MISSING, about, "it could not be told whether its files were changed"))
    elif row["changed_files"]:
        found.append(reason(STALE, about, f"{row['changed_files']} file(s) changed since commit {row['commit'][:8]}: its test results are not theirs"))
    if row["ci"].get("error"):
        return [*found, reason(MISSING, about, f"its test runs could not be read: {row['ci']['error']}")]
    for run in row["ci"]["runs"]:
        if run["outcome"] != "GREEN":
            found.append(reason(FAILED if run["outcome"] == "FAILED" else MISSING, about, f"{run['workflow']} ({run['event']}) is {run['outcome']}: {run['url']}"))
    if not any(run["conclusion"] == "success" and run["workflow"] == TEST_WORKFLOW.get(repo, "CI") and run["event"] in FULL_RUNS.get(repo, {run["event"]}) for run in row["ci"]["runs"]):
        found.append(reason(MISSING, about, f"no test run passed for commit {row['commit'][:8]}"))
    return found


def _lag(row: dict, folders: dict[str, Path | None], edges: tuple[suite_graph.Edge, ...]) -> str | None:
    """Why the commits since a pin matter to the project holding it, or None when nothing that changed reaches it."""
    from .suite_impact import reaches

    edge = next(e for e in edges if (e.what, e.producer, e.consumer) == (row["what"], row["producer"], row["consumer"]))
    producer, consumer = folders[edge.producer], folders[edge.consumer]
    if producer is None or consumer is None or edge.pin_path is None:
        return "a project could not be read"
    pinned = (consumer / edge.pin_path).read_text(encoding="ascii", errors="replace").strip()
    changed = _git(producer, "diff", "--name-only", "--no-renames", pinned, "HEAD")
    if changed is None:
        return "the changes since could not be listed"
    return reaches(edge, changed.splitlines(), producer, consumer)


def judge_links(rows: list[dict], folders: dict[str, Path | None], edges: tuple[suite_graph.Edge, ...] = suite_graph.EDGES) -> list[Reason]:
    kinds = {suite_graph.STALE: STALE, suite_graph.MISSING: FAILED, suite_graph.UNDECLARED: MISSING, suite_graph.CYCLE: FAILED, suite_graph.INACCESSIBLE: MISSING}
    found = []
    for row in rows:
        about = f"{_short(row['producer'])} -> {_short(row['consumer'])}: {row['what']}"
        if row["outcome"] in kinds:
            found.append(reason(kinds[row["outcome"]], about, row["detail"]))
        elif row["outcome"] == suite_graph.BEHIND and (why := _lag(row, folders, edges)):
            found.append(reason(STALE, about, f"{row['detail']}, and what changed since reaches it: {why}"))
    return found


def judge_contracts(rows: list[dict]) -> list[Reason]:
    # NOT_RUN: a consumer whose reader is not run here holds another contract than this one, so nothing has judged the pair.
    kinds = {contract_check.BROKEN: FAILED, contract_check.INACCESSIBLE: MISSING, contract_check.NOT_RUN: MISSING}
    return [reason(kinds[row["outcome"]], f"{row['contract']} in {_short(row['repo'])}", row["detail"]) for row in rows if row["outcome"] in kinds]


def libraries(rig: Path) -> dict[str, dict]:
    """The rig's libraries and tools (mods that call themselves a utility): version, and the hash of each jar."""
    from .corpus.corpus_releases import version_text
    from .mod_files import read_mod_info
    from .run_manifest import _rig_folders

    found = {}
    for mod_id, places in _rig_folders(rig).items():
        for folder in places:
            info = read_mod_info(folder) or {}
            if str(info.get("utility", "")).strip().lower() == "true":
                found[mod_id if len(places) == 1 else f"{mod_id} ({folder.name})"] = (folder, version_text(info.get("version")))

    def jars(folder: Path) -> dict[str, str]:
        return {jar.relative_to(folder).as_posix(): sha256_file(jar) for jar in sorted(folder.rglob("*.jar")) if jar.is_file()}

    with ThreadPoolExecutor(8) as pool:  # most of the time goes into walking the folders
        hashes = pool.map(jars, [folder for folder, _version in found.values()])
        return {name: {"version": version, "jars": held} for (name, (_folder, version)), held in zip(found.items(), hashes, strict=True)}


def game(core: Path | None, rig: Path | None) -> dict:
    """The game build and what runs it: from the target core and the rig's usual launcher."""
    from .rig.default_launcher import launcher_for
    from .run_manifest import runtime_hashes
    from .targets import TargetError, core_build, core_fingerprint

    row: dict = {"build": None, "core_files": {}, "rig_core_files": {}, "runtime": None, "libraries": {}}
    if core is not None:
        try:
            row |= {"build": core_build(core), "core_files": core_fingerprint(core)}
        except (TargetError, OSError) as error:
            row["error"] = str(error)
    if rig is not None and (rig / "mods").is_dir():
        row |= {"runtime": {"launcher": launcher_for(rig), **runtime_hashes(rig, rig / launcher_for(rig))}, "rig_core_files": core_fingerprint(rig / "starsector-core"), "libraries": libraries(rig)}
    return row


def judge_game(row: dict, our_jar: str | None) -> list[Reason]:
    found = []
    if not row["build"]:
        found.append(reason(MISSING, "game", row.get("error") or "no target build is set on this machine"))
    if not row["runtime"]:
        return [*found, reason(MISSING, "rig", "no rig was read: Java, the launcher and the libraries are not known")]
    if not row["runtime"]["java_version"]:
        found.append(reason(MISSING, "rig", "the Java version its launcher starts is not known"))
    if row["build"] and row["rig_core_files"] != row["core_files"]:
        found.append(reason(STALE, "rig", f"its game files are not those of the target build {row['build']}"))
    copies = [name for name in row["libraries"] if name.lower().startswith("revenantlib")]
    if len(copies) > 1:
        found.append(reason(STALE, "RevenantLib", f"the rig holds {len(copies)} copies, and the game may load either: {', '.join(copies)}"))
    held = {digest for name, library in row["libraries"].items() if name.lower().startswith("revenantlib") for digest in library["jars"].values()}
    if not held or not our_jar:
        found.append(reason(MISSING, "RevenantLib", "the jar on the rig and the one in its repository could not be compared"))
    elif our_jar not in held:
        found.append(reason(STALE, "RevenantLib", "the jar on the rig is not the one in its repository"))
    return found


def costs(log: Path, host: str) -> dict:
    """The newest row of each measured command on this machine, from `tests/run_cost.py --log`."""
    read = read_records(log)
    newest = {row["command"]: row for row in read.records if row.get("host") == host and row.get("command") in COST_COMMANDS}
    return {"log": str(log), "unreadable_lines": read.unreadable, "newest": newest}


def judge_costs(row: dict, commit: str | None) -> list[Reason]:
    found = []
    if row["unreadable_lines"]:
        found.append(reason(MISSING, "cost", f"{row['unreadable_lines']} line(s) of {row['log']} cannot be read"))
    for command in COST_COMMANDS:
        newest = row["newest"].get(command)
        if newest is None:
            found.append(reason(MISSING, "cost", f"{command} was never measured on this machine"))
        elif newest.get("commit") != commit:
            found.append(reason(STALE, "cost", f"{command} was measured at commit {str(newest.get('commit'))[:8]}"))
        elif "alerts" not in newest:
            found.append(reason(MISSING, "cost", f"{command}'s newest row does not say how it was judged"))
        elif newest["alerts"]:
            found.append(reason(FAILED, "cost", f"{command}: {'; '.join(map(str, newest['alerts']))}"))
        elif not newest.get("judged"):
            found.append(reason(MISSING, "cost", f"{command} has too few earlier measurements to be judged"))
    return found


def _copy_of(folders: dict[str, Path | None]) -> contract_check.Fetch:
    """The contract check writes into what it judges, so it gets copies of the same clones."""
    def fetch(repo: str, target: Path) -> str:
        source = folders.get(repo)
        if source is None:
            raise contract_check.Inaccessible("the project could not be read")
        shutil.copytree(source, target)
        return contract_check.commit_of(target)

    return fetch


def snapshot(runner: Runner, folders: dict[str, Path | None], work: Path, *, core: Path | None, rig: Path | None, cost_log: Path, now: datetime) -> dict:
    from .genome.contract import contract_files, contract_sha256

    projects: dict[str, dict] = {repo: project(folder) if (folder := folders.get(repo)) is not None else {"commit": None} for repo in SUITE}
    read = [repo for repo in SUITE if projects[repo]["commit"]]
    here = projects[BRIDGEFORGE]["commit"]
    with ThreadPoolExecutor(len(SUITE) + 1) as pool:
        judged = pool.submit(contract_check.check, _copy_of(folders), here or "unknown", work)  # runs two projects' tests
        for repo, runs in zip(read, pool.map(lambda repo: runs_of(runner, repo, str(projects[repo]["commit"])), read), strict=True):
            projects[repo]["ci"] = runs
        played = game(core, rig)
        contract = contract_sha256(contract_files())
        links = suite_graph.check(folders, contract, played["build"])["rows"]
        pairs = judged.result()
    library = folders.get(REVENANTLIB)
    our_jar = sha256_file(library / OUR_JAR) if library is not None and (library / OUR_JAR).is_file() else None
    cost = costs(cost_log, platform.node())
    reasons = [*(found for repo in SUITE for found in judge_project(repo, projects[repo])), *judge_links(links, folders), *judge_contracts(pairs),
               *judge_game(played, our_jar), *judge_costs(cost, here)]
    return {"schema_version": 1, "at": now.isoformat(timespec="seconds"), "label": NOT_KNOWN_GOOD if reasons else KNOWN_GOOD, "reasons": reasons, "projects": projects,
            "host": {"name": platform.node(), "system": platform.platform(), "python": platform.python_version()},
            "contracts": {"gene_contract_sha256": contract, "pairs": pairs}, "links": links, "revenantlib_jar_sha256": our_jar, "game": played, "cost": cost}


def render(record: dict) -> str:
    lines = [f"{record['label']}: {record['at']}"]
    lines += [f"  {_short(repo):<20} {(row['commit'] or 'not read')[:12]}" for repo, row in record["projects"].items()]
    runtime = record["game"]["runtime"] or {}
    lines.append(f"  game {record['game']['build'] or 'unknown'}, Java {runtime.get('java_version') or 'unknown'}, Python {record['host']['python']}, {len(record['game']['libraries'])} libraries on the rig")
    lines += [f"{found['kind']:<8}{found['about']}: {found['why']}" for found in record["reasons"]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-snapshot", help="record the seven projects' commits, test runs, links, contracts, game, Java and libraries as one file, labelled KNOWN_GOOD only when nothing "
                                    "failed, is stale or was not checked; exit 1 otherwise, with every reason; or use an earlier record: verify, compare, restore")
    parser.add_argument("action", nargs="?", choices=("make", "verify", "compare", "restore"), default="make", help="make a record (default); verify RECORD: fetch its commits, make the record "
                        "again and say what differs; compare RECORD RECORD; restore RECORD --to DIR: new clones at its commits, only shown without --apply")
    parser.add_argument("records", nargs="*", type=Path, metavar="RECORD", help="the record file of verify and restore, the two of compare")
    parser.add_argument("--apply", action="store_true", help="with restore: do it")
    parser.add_argument("--rig", type=Path, help="the rig whose Java, launcher and libraries belong to the record (default: the rig on the target build)")
    parser.add_argument("--cost-log", type=Path, help="the history written by tests/run_cost.py --log (default: bridgeforge-state/run-cost.jsonl)")
    parser.add_argument("--to", type=Path, metavar="DIR", help="where the record goes (default: bridgeforge-state/suite-snapshots); with restore: a new or empty folder outside every checkout")
    parser.add_argument("--json", action="store_true", help="print the record instead of the summary")


def _machine(args: argparse.Namespace) -> tuple[Path | None, Path | None]:
    """(the target core, the rig that runs it) on this machine; None for what is not known."""
    from .paths import ops_dir, state_dir
    from .targets import TargetError, target_core

    try:
        core: Path | None = target_core(state_dir())
    except (TargetError, OSError, ValueError, KeyError) as error:
        print(f"suite-snapshot: no target build: {error}", file=sys.stderr)
        core = None
    rig = args.rig
    if rig is None and core is not None:
        wanted = core.resolve()
        rig = next((r for r in sorted(ops_dir().glob("_rig*")) if (r / "mods").is_dir() and (r / "starsector-core").resolve() == wanted), None)
    return core, rig


def _use_record(args: argparse.Namespace) -> int:
    from . import suite_restore as use
    from .paths import checkout_root, state_dir

    wanted = 2 if args.action == "compare" else 1
    if len(args.records) != wanted:
        raise use.RecordError(f"{args.action} needs {wanted} record file(s)")
    record = use.read_record(args.records[0])
    if args.action == "compare":
        other = use.read_record(args.records[1])
    elif args.action == "restore":
        if args.to is None:
            raise use.RecordError("restore needs --to DIR")
        if why := use.refusal(args.to):
            raise use.RecordError(why)
        wrong = use.restore(record, args.to) if args.apply else {name: "no commit recorded" for name in use.without_commit(record)}
        machine = use.machine_rows(record, game(*_machine(args)))
        print(json.dumps({"applied": args.apply, "wrong": wrong, "differs_here": machine}, indent=2) + "\n" if args.json else use.render_restore(record, args.to, wrong, args.apply, machine), end="")
        return 1 if wrong else 0
    else:
        if note := use.note_on_version(record, checkout_root()):
            print(note, file=sys.stderr)
        core, rig = _machine(args)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = Path(folder).resolve()
            (root / "pairs").mkdir()
            folders, wrong = use.fetch_recorded(record, root / "projects")
            for repo, why in wrong.items():
                print(f"{repo}: {why}", file=sys.stderr)
            other = snapshot(subprocess_runner, folders, root / "pairs", core=core, rig=rig, cost_log=args.cost_log or state_dir() / "run-cost.jsonl", now=datetime.now(timezone.utc))
    rows = use.compare(record, other)
    print(json.dumps(rows, indent=2) + "\n" if args.json else use.render_compare(rows, record, other), end="")
    return 1 if rows else 0


def run_cli(args: argparse.Namespace) -> int:
    from .paths import checkout_root, state_dir

    if args.action != "make":
        from .suite_restore import RecordError

        try:
            return _use_record(args)
        except (RecordError, OSError) as error:
            print(f"suite-snapshot {args.action}: {error}", file=sys.stderr)
            return 2
    if args.records or args.apply:
        print("suite-snapshot: RECORD and --apply belong to verify, compare or restore", file=sys.stderr)
        return 2
    core, rig = _machine(args)
    now = datetime.now(timezone.utc)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder).resolve()
        (root / "pairs").mkdir()
        record = snapshot(subprocess_runner, suite_graph.fetch_all(root, checkout_root()), root / "pairs", core=core, rig=rig,
                          cost_log=args.cost_log or state_dir() / "run-cost.jsonl", now=now)
    path = atomic_write_json((args.to or state_dir() / "suite-snapshots") / f"{now:%Y%m%d-%H%M%S}-{record['label']}.json", record, indent=2)
    print(json.dumps(record, indent=2) + "\n" if args.json else render(record), end="")
    print(f"written: {path}", file=sys.stderr)
    return 0 if record["label"] == KNOWN_GOOD else 1

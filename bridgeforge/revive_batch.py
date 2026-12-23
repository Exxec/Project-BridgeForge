"""`bridgeforge revive-batch`: intake to report draft for a batch of mods, with one decision sheet between (ROADMAP-3 95.3).

`start MOD... --sheet SHEET.csv` takes each mod in (`intake`; the name of a workspace already in the queue is used as it is),
revives them all (`revive-queue`: every permitted fix, applied to the working copies) and writes one sheet with every question a
person must answer about these mods (`escalation_sheet`). `finish SHEET.csv` applies the answers, revives the mods again, drafts
the reports, and says of each mod whether it is ready for a live test or what it waits on. When questions remain (skipped rows,
or new ones a fix exposed), it writes a follow-up sheet, which `finish` takes in turn.

- *An unanswered row runs no fixer and records no answer* (`escalation_sheet`'s rules: an untouched suggestion is no answer; only a
  mod already eligible for a standing ruling gets one).
- *`fix` is for this batch only:* it runs the row's fixer on the row's mods, once. `approve-fixer` is the standing approval for the
  whole queue, as in `escalation sheet`.
- *Agent packets are counted, never run:* `escalation run` stays a separate step.
- *Only working copies change,* with the fixers' own backups. The mods named on the command line are only read.
- *Resuming:* `<sheet>.batch.json` records each mod taken in, each row applied and each fix run, so a second call of an interrupted
  `start` or `finish` goes on from there. A finished sheet is not applied twice.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .escalation.escalation_sheet import MODS_SEPARATOR, apply_row, build_sheet, read_sheet, write_sheet
from .progress import report
from .safeio import atomic_write_json

SCHEMA_VERSION = 1
READY, QUESTIONS, AGENT, REPORT, FAILED = "READY_FOR_LIVE_TEST", "QUESTIONS", "AGENT_WORK", "REPORT_BLOCKED", "ERROR"


class BatchError(ValueError):
    pass


def batch_path(sheet: Path) -> Path:
    return Path(f"{sheet}.batch.json")


def _read_batch(sheet: Path) -> dict:
    path = batch_path(sheet)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BatchError(f"no {path}: `finish` takes a sheet that `revive-batch start` or `finish` wrote") from exc
    except (OSError, ValueError) as exc:
        raise BatchError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise BatchError(f"{path} is not a batch record of this version")
    return data


def _new_batch(queue: Path, core: Path, workspaces: dict[str, str]) -> dict:
    return {"schema_version": SCHEMA_VERSION, "queue": str(queue), "vanilla_core": str(core), "workspaces": workspaces,
            "applied_groups": [], "fixed": [], "approve": {}, "finished": False}


def _take_in(source: str, queue: Path, repo_root: Path, *, strip_junk: bool) -> str:
    """The workspace name for one source: a workspace already in the queue, or a new intake of a ZIP or mod folder."""
    from .intake import intake_archive, zip_raw_folder

    if Path(source).name == source and (queue / source / "working" / "mod_info.json").is_file():
        return source
    path = Path(source).expanduser()
    if not path.exists():
        raise BatchError(f"{source}: neither a workspace in {queue} nor a ZIP or folder")
    if path.resolve().parent == queue and (path / "working" / "mod_info.json").is_file():
        return path.name
    archive = zip_raw_folder(path, repo_root) if path.is_dir() else path
    return Path(str(intake_archive(archive, repo_root, strip_junk=strip_junk)["destination"])).name


def _preview(queue: Path, core: Path):
    """`preview(mod, finding)`: what the finding's fixer would change in that mod, or why it cannot run."""
    def text(mod: str, finding: str) -> str:
        try:
            plan = _plan(queue / mod, finding, core)
        except BatchError as exc:
            return f"cannot run: {exc}"
        names = [change.path.relative_to(plan.mod_root).as_posix() for change in plan.changes]
        return f"{len(names)} file(s), {', '.join(names[:3])}{' ...' if len(names) > 3 else ''}"
    return text


def _plan(workspace: Path, finding: str, core: Path):
    from .bytecode.bytecode import BytecodeUnavailable
    from .fixers import compute_fix, FixerError

    try:
        return compute_fix(workspace / "working", finding, {"vanilla_core": core})
    except (FixerError, BytecodeUnavailable, OSError, ValueError) as exc:
        raise BatchError(" ".join(str(exc).split()).replace(MODS_SEPARATOR, ",")) from exc


def _mod_state(queue: Path, record: dict, open_questions: dict[str, int], ready: set[str]) -> dict:
    """One mod's line in the summary."""
    name = record["workspace"]
    state = {"workspace": name, "revive": record.get("status"), "questions": open_questions.get(name, 0), "agent_packets": 0}
    if record.get("status") == "ERROR":
        return {**state, "state": FAILED, "why": record.get("error")}
    try:
        packets = json.loads((queue / name / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8")).get("packets") or []
    except (OSError, ValueError) as exc:
        return {**state, "state": FAILED, "why": f"REVIVE.json cannot be read: {exc}"}
    state["agent_packets"] = sum(p.get("kind") != "owner" for p in packets)
    if name in ready:
        return {**state, "state": READY, "why": None}
    if state["questions"]:
        return {**state, "state": QUESTIONS, "why": f"{state['questions']} question(s) on the sheet"}
    if state["agent_packets"]:
        return {**state, "state": AGENT, "why": "packets for `escalation run`"}
    return {**state, "state": REPORT, "why": f"revive ended {record.get('status')} and the report draft is not READY_FOR_LIVE_TEST (see REVIVE.md)"}


def _revive_and_sheet(batch: dict, sheet: Path, *, label: str, quiet: bool, jobs: int = 1, revive_one=None) -> dict:
    from .probe.probe_group import ready_workspaces
    from .revive_queue import revive_queue

    queue, core, names = Path(batch["queue"]), Path(batch["vanilla_core"]), set(batch["workspaces"].values())
    revived = revive_queue(queue, apply=True, draft_report=True, vanilla_core=core, quiet=quiet, jobs=jobs, only_names=names,
                           label=label, revive_one=revive_one)
    rows = build_sheet(queue, quiet=True, only_mods=names)
    counts: dict[str, int] = {}
    for mod in (m for row in rows for m in row["mods"].split(MODS_SEPARATOR)):
        counts[mod] = counts.get(mod, 0) + 1
    written = None
    if rows:
        written = write_sheet(queue, sheet, quiet=True, only_mods=names, preview=_preview(queue, core))["sheet"]
        atomic_write_json(batch_path(sheet), _new_batch(queue, core, batch["workspaces"]))
    ready = {workspace.name for workspace in ready_workspaces(queue)} & names
    return {"sheet": written, "rows": len(rows), "mods": [_mod_state(queue, record, counts, ready) for record in revived["mods"]]}


def start(sources: list[str], *, repo_root: Path, vanilla_core: Path, sheet: Path, strip_junk: bool = False, jobs: int = 1,
          quiet: bool = False, revive_one=None) -> dict:
    from .intake import operation_root

    queue, sheet, core = operation_root(repo_root, create=True), Path(sheet).expanduser().resolve(), Path(vanilla_core).expanduser().resolve()
    if sheet.exists():
        raise BatchError(f"{sheet} exists; it may hold answers. Name a new sheet, or run `revive-batch finish` on it")
    if not core.is_dir():
        raise BatchError(f"no core at {core}")
    batch = _read_batch(sheet) if batch_path(sheet).is_file() else _new_batch(queue, core, {})
    if (batch["queue"], batch["vanilla_core"]) != (str(queue), str(core)):
        raise BatchError(f"{batch_path(sheet)} is an interrupted start with another queue or core; name a new sheet")
    not_taken_in = []
    for number, source in enumerate(sources, 1):
        started = time.perf_counter()
        try:
            name = batch["workspaces"].get(source) or _take_in(source, queue, Path(repo_root), strip_junk=strip_junk)
        except (OSError, ValueError) as exc:
            not_taken_in.append({"source": source, "error": str(exc)})
            name = None
        if name:
            batch["workspaces"][source] = name
            atomic_write_json(batch_path(sheet), batch)
        if not quiet:
            report(number, len(sources), source, f"workspace {name}" if name else "NOT TAKEN IN", time.perf_counter() - started)
    if not batch["workspaces"]:
        return {"mode": "REVIVE_BATCH_START", "not_taken_in": not_taken_in, "sheet": None, "rows": 0, "mods": []}
    result = _revive_and_sheet(batch, sheet, label=f"start {sheet}", quiet=quiet, jobs=jobs, revive_one=revive_one)
    if result["sheet"] is None:
        batch_path(sheet).unlink()  # nothing to answer: no sheet for `finish` to take
    return {"mode": "REVIVE_BATCH_START", "not_taken_in": not_taken_in, **result}


def _run_fix(row: dict, batch: dict, save) -> list[dict]:
    """Carry out one `fix` answer. An input-tier fixer runs here; an automatic one is named for this batch's revive."""
    from .automation import tier_for
    from .fixers import apply_fix

    problems = []
    for mod in [m for m in row["mods"].split(MODS_SEPARATOR) if m]:
        done = [mod, row["finding"]]
        if tier_for(row["finding"]) == "auto":
            batch["approve"][mod] = sorted({*batch["approve"].get(mod, []), row["finding"]})
        elif done not in batch["fixed"]:
            try:
                apply_fix(_plan(Path(batch["queue"]) / mod, row["finding"], Path(batch["vanilla_core"])))
            except (BatchError, OSError, ValueError, RuntimeError) as exc:
                problems.append({"group": row["group"], "error": f"{mod}: {exc}"})
                continue
            batch["fixed"].append(done)
        save()
    return problems


def next_sheet(sheet: Path) -> Path:
    """`x.csv` -> `x-2.csv` -> `x-3.csv`: the first name no sheet has."""
    stem, number = sheet.stem, 2
    head, _, tail = stem.rpartition("-")
    if head and tail.isdigit():
        stem, number = head, int(tail) + 1
    while (candidate := sheet.with_name(f"{stem}-{number}{sheet.suffix}")).exists():
        number += 1
    return candidate


def finish(sheet: Path, *, quiet: bool = False, revive_one=None) -> dict:
    from .revive import revive

    sheet = Path(sheet).expanduser().resolve()
    batch = _read_batch(sheet)
    if batch["finished"]:
        raise BatchError(f"{sheet} was already finished; answer the follow-up sheet it named, or start a new batch")
    queue = Path(batch["queue"])

    def save() -> None:
        atomic_write_json(batch_path(sheet), batch)

    result: dict = {"applied": [], "skipped": [], "errors": [], "standing_refused": []}
    for row in read_sheet(sheet):
        if row["group"] in batch["applied_groups"]:
            continue
        if strangers := {m for m in row["mods"].split(MODS_SEPARATOR) if m} - set(batch["workspaces"].values()):
            result["errors"].append({"group": row["group"], "error": f"{', '.join(sorted(strangers))} is not in this batch"})
            continue
        outcome = apply_row(row, queue)
        for fix in outcome.pop("fixes"):
            outcome["errors"] += _run_fix(fix, batch, save)
        for key, values in outcome.items():
            result[key] += values
        if not outcome["errors"]:
            batch["applied_groups"].append(row["group"])
            save()
    if result["errors"]:  # a typo is corrected in the sheet and finish run again; nothing already applied is applied twice
        return {"mode": "REVIVE_BATCH_FINISH", "status": "ANSWERS_NEED_CORRECTION", **result, "sheet": str(sheet), "rows": 0, "mods": []}
    base = revive_one or revive

    def with_answers(workspace: Path, **options):
        return base(workspace, approve=batch["approve"].get(workspace.name), **options)

    follow_up = next_sheet(sheet)
    revived = _revive_and_sheet(batch, follow_up, label=f"finish {sheet}", quiet=quiet, revive_one=with_answers)
    batch["finished"] = True
    save()
    return {"mode": "REVIVE_BATCH_FINISH", "status": "DONE", **result, **revived}


def render(result: dict) -> str:
    lines = [f"NOT TAKEN IN  {item['source']}: {item['error']}" for item in result.get("not_taken_in") or []]
    lines += [f"NOT APPLIED  {item['group']}: {item['error']}" for item in result.get("errors") or []]
    if result.get("status") == "ANSWERS_NEED_CORRECTION":
        return "\n".join([*lines, f"Correct these rows in {result['sheet']} and run `revive-batch finish` again; the other rows are kept."])
    lines += [f"{mod['state']}  {mod['workspace']}" + (f": {mod['why']}" if mod["why"] else "")
              + (f" (and {mod['agent_packets']} agent packet(s))" if mod["agent_packets"] and mod["state"] == QUESTIONS else "")
              for mod in result["mods"]]
    if result["sheet"]:
        lines.append(f"{result['rows']} question(s): answer {result['sheet']} (the `can_answer` column names each row's answers), then "
                     f"run `bridgeforge revive-batch finish \"{result['sheet']}\"`.")
    elif result["mods"]:
        lines.append("No question is open.")
    return "\n".join(lines)


def add_parser(subcommands) -> None:
    from .paths import data_root

    command = subcommands.add_parser("revive-batch", help="a batch of mods from intake to report draft, with one decision sheet between "
                                                          "(ROADMAP-3 95.3)")
    sub = command.add_subparsers(dest="batch_command", required=True)
    begin = sub.add_parser("start", help="take each mod in, revive them all (permitted fixes applied to the working copies) and write "
                                         "one sheet with every question a person must answer; an interrupted start resumes")
    begin.add_argument("mods", nargs="+", help="mod ZIPs, raw mod folders (only read), or names of workspaces already in the queue")
    begin.add_argument("--sheet", type=Path, required=True, metavar="SHEET.csv", help="where to write the sheet; must not exist")
    begin.add_argument("--vanilla-core", type=Path, required=True, help="the target build's starsector-core (@target)")
    begin.add_argument("--repo-root", type=Path, default=data_root(), help="the folder holding In operation/ (default: the data root)")
    begin.add_argument("--strip-junk", action="store_true", help="as for `intake`: take a mod in without its junk members when those "
                                                                 "are the only hazards")
    begin.add_argument("--jobs", type=int, default=1, help="mods revived side by side (default 1)")
    end = sub.add_parser("finish", help="apply the sheet's answers, revive the mods again, draft their reports and say what each waits "
                                        "on; writes a follow-up sheet while questions remain. Exit 1: some answers need correcting")
    end.add_argument("sheet", type=Path, metavar="SHEET.csv")
    for parser in (begin, end):
        parser.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
        parser.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    from .revive import ReviveError

    try:
        if args.batch_command == "start":
            result = start(args.mods, repo_root=args.repo_root, vanilla_core=args.vanilla_core, sheet=args.sheet,
                           strip_junk=args.strip_junk, jobs=args.jobs, quiet=args.quiet)
        else:
            result = finish(args.sheet, quiet=args.quiet)
    except (ReviveError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result))
    failed = result.get("not_taken_in") or result.get("errors") or any(mod["state"] == FAILED for mod in result["mods"])
    return 1 if failed else 0

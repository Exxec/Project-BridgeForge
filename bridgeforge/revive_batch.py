"""`bridgeforge revive-batch`: intake to report draft for a batch of mods, with one decision sheet between (ROADMAP-3 95.3).

`start MOD... --sheet SHEET.csv` takes each mod in (`intake`; a workspace already in the queue is used as it is), revives them all
(`revive-queue`: every permitted fix, applied to the working copies) and writes one sheet with every question a person must answer
about them (`revive_batch_sheet`). `finish SHEET.csv` checks all the answers, applies them, revives again, drafts the reports, and
says of each mod whether it is ready for a live test or what it waits on. While questions remain it writes a follow-up sheet.

- *Nothing beyond the answers:* the questions come from the batch record, not from the CSV; one wrong answer stops `finish` before
  anything is applied; answers for a mod that was revived again, closed or live-validated since are refused. An unanswered mod gets
  no fix and no acceptance, except a standing ruling it was already eligible for (`escalation_sheet`'s rules).
- *`fix` is for this batch, once.* A fixer works on a whole mod, so it runs only when every finding of its id there is answered
  `fix` and none was accepted before. It gets the same options as in `revive` (`_fix_options`). `approve-fixer` is the standing
  approval for the whole queue, and is not offered for a MANUAL or UNKNOWN finding, which a standing approval never covers.
- *Agent packets are counted, never run:* `escalation run` stays a separate step.
- *Input mods are only read;* working copies change, with the fixers' own backups. `--strip-junk` writes `<name>-clean.zip` beside
  the ZIP, as `intake` does.
- *Resuming:* `<sheet>.batch.json` records the mods taken in, the answers taken and each one applied. A fix interrupted before its
  record runs again; when it then finds nothing to change that is a note, and the revive after it asks again if anything is left.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .progress import report
from .revive_batch_sheet import (ACCEPT, APPROVE, FIX, SKIP, build_questions, check_answers, packets_digest, question_row, read_answers,
                                 write_questions)
from .safeio import atomic_write_json

SCHEMA_VERSION = 1
READY, QUESTIONS, AGENT, REPORT, FAILED = "READY_FOR_LIVE_TEST", "QUESTIONS", "AGENT_WORK", "REPORT_BLOCKED", "ERROR"
STARTING, ASKED, APPLYING, FINISHED = "starting", "asked", "applying", "finished"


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


def _new_batch(queue: Path, core: Path, workspaces: dict[str, str], phase: str, **more) -> dict:
    return {"schema_version": SCHEMA_VERSION, "queue": str(queue), "vanilla_core": str(core), "workspaces": workspaces, "phase": phase,
            "questions": [], "digests": {}, "answers": {}, "done": [], "follow_up": None, **more}


def _existing_workspace(source: str, queue: Path) -> Path | None:
    """The queue's workspace a source names (as a bare name in any letter case, or by its path), under its own spelling."""
    path = Path(source).expanduser()
    if path.name != source and path.resolve().parent != queue:
        return None
    return next((p for p in queue.iterdir() if p.name.casefold() == path.name.casefold() and (p / "working" / "mod_info.json").is_file()), None)


def _take_in(source: str, queue: Path, repo_root: Path, *, strip_junk: bool) -> str:
    """The workspace name for one source: a workspace already in the queue, or a new intake of a ZIP or mod folder."""
    from .intake import intake_archive, zip_raw_folder
    from .report_status import is_closed

    workspace = _existing_workspace(source, queue)
    if workspace is not None:
        if workspace.name.startswith("_") or is_closed(workspace):
            raise BatchError(f"{workspace.name} is set aside, closed or live-validated; changing it is a versioned step "
                             "(`restore-from-done`, `bump-version`)")
        return workspace.name
    path = Path(source).expanduser()
    if not path.exists():
        raise BatchError(f"{source}: neither a workspace in {queue} nor a ZIP or folder")
    archive = zip_raw_folder(path, repo_root) if path.is_dir() else path
    return Path(str(intake_archive(archive, repo_root, strip_junk=strip_junk)["destination"])).name


def _revive_result(workspace: Path) -> dict:
    data = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _run_fixer(workspace: Path, finding: str, findings: list[dict], core: Path, *, apply: bool) -> tuple[list[str], list[str]]:
    """(the files the fixer changes in this mod, why any part of it cannot run), with the options `revive` itself passes. One set of
    options at a time, applied before the next is computed: two of them may change the same file."""
    from .bytecode.bytecode import BytecodeUnavailable
    from .fixers import apply_fix, compute_fix, FixerError
    from .revive import _fix_options

    working, last = workspace / "working", _revive_result(workspace)
    reference = Path(last["reference_core"]) if last.get("reference_core") else None
    files: set[str] = set()
    reasons = []
    for options in _fix_options(finding, working, str(last.get("target") or ""), core, findings, reference):
        try:
            if options.get("refuse"):
                raise FixerError(options["refuse"])
            plan = compute_fix(working, finding, options)
            if apply:
                apply_fix(plan)
        except (FixerError, BytecodeUnavailable, OSError, ValueError, RuntimeError) as exc:
            reasons.append(" ".join(str(exc).split()).replace(";", ","))
            continue
        files |= {change.path.relative_to(plan.mod_root).as_posix() for change in plan.changes}
        reasons += [f"left alone: {note}" for note in plan.notes]
    return sorted(files), reasons


def _preview(queue: Path, core: Path):
    def text(mod: str, finding: str, findings: list[dict]) -> tuple[bool, str]:
        files, reasons = _run_fixer(queue / mod, finding, findings, core, apply=False)
        said = [f"changes {len(files)} file(s), {', '.join(files[:3])}{' ...' if len(files) > 3 else ''}"] if files else []
        return bool(files), ", but ".join([*said, *(f"cannot run: {reason}" for reason in reasons[:1])])
    return text


def _mod_state(queue: Path, name: str, record: dict | None, questions: int, ready: set[str]) -> dict:
    """One mod's line in the summary. READY needs this revive's own draft: a report from an earlier pass can still say
    READY_FOR_LIVE_TEST after a draft that was blocked."""
    state = {"workspace": name, "revive": (record or {}).get("status"), "questions": questions, "agent_packets": 0}
    if record is None:
        return {**state, "state": FAILED, "why": "not revived: closed or live-validated, or its working copy is gone"}
    if record.get("status") == "ERROR":
        return {**state, "state": FAILED, "why": record.get("error")}
    try:
        last = _revive_result(queue / name)
    except (OSError, ValueError) as exc:
        return {**state, "state": FAILED, "why": f"REVIVE.json cannot be read: {exc}"}
    state["agent_packets"] = sum(p.get("kind") != "owner" for p in last.get("packets") or [])
    draft = last.get("report_draft") or {}
    if name in ready and draft.get("status") in ("WRITTEN", "REFUSED"):  # REFUSED: drafted, but the READY report was there already
        return {**state, "state": READY, "why": None}
    if questions:
        return {**state, "state": QUESTIONS, "why": f"{questions} question(s) on the sheet"}
    if state["agent_packets"]:
        return {**state, "state": AGENT, "why": "packets for `escalation run`"}
    blocking = "; ".join(str(b) for b in (draft.get("blocking") or [])[:2]) or str(draft.get("reason") or "see REVIVE.md")
    return {**state, "state": REPORT, "why": f"revive ended {last.get('status')}, report draft {draft.get('status')}: {blocking}"}


def _revive_and_ask(batch: dict, sheet: Path, *, label: str, quiet: bool, jobs: int = 1, revive_one=None) -> dict:
    """Revive the batch and write its open questions to `sheet`: the CSV first, then the record that makes it answerable."""
    from .probe.probe_group import ready_workspaces
    from .revive_queue import revive_queue

    queue, core, names = Path(batch["queue"]), Path(batch["vanilla_core"]), set(batch["workspaces"].values())
    revived = revive_queue(queue, apply=True, draft_report=True, vanilla_core=core, quiet=quiet, jobs=jobs, only_names=names,
                           label=label, revive_one=revive_one)
    records = {record["workspace"]: record for record in revived["mods"]}
    questions = build_questions(queue, {n for n, r in records.items() if r.get("status") != "ERROR"}, _preview(queue, core))
    if questions:
        write_questions(questions, sheet)
        asked = sorted({mod for q in questions for mod in q["mods"]})
        atomic_write_json(batch_path(sheet), _new_batch(queue, core, batch["workspaces"], ASKED, questions=questions,
                                                        digests={mod: packets_digest(queue / mod) for mod in asked}))
    ready = {workspace.name for workspace in ready_workspaces(queue)} & names
    return {"sheet": str(sheet) if questions else None, "rows": len(questions),
            "mods": [_mod_state(queue, name, records.get(name), sum(name in q["mods"] for q in questions), ready) for name in sorted(names)]}


def start(sources: list[str], *, repo_root: Path, vanilla_core: Path, sheet: Path, strip_junk: bool = False, jobs: int = 1,
          quiet: bool = False, revive_one=None) -> dict:
    from .intake import operation_root

    queue, sheet, core = operation_root(repo_root, create=True), Path(sheet).expanduser().resolve(), Path(vanilla_core).expanduser().resolve()
    if sheet.exists():
        raise BatchError(f"{sheet} exists; it may hold answers. Name a new sheet, or run `revive-batch finish` on it")
    if not core.is_dir():
        raise BatchError(f"no core at {core}")
    batch = _read_batch(sheet) if batch_path(sheet).is_file() else _new_batch(queue, core, {}, STARTING)
    if (batch["phase"], batch["queue"], batch["vanilla_core"]) != (STARTING, str(queue), str(core)) or set(batch["workspaces"]) - set(sources):
        raise BatchError(f"{batch_path(sheet)} is the record of another batch; name a new sheet")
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
    result = _revive_and_ask(batch, sheet, label=f"start {sheet}", quiet=quiet, jobs=jobs, revive_one=revive_one)
    if result["sheet"] is None:
        batch_path(sheet).unlink()  # nothing to answer: no sheet for `finish` to take
    return {"mode": "REVIVE_BATCH_START", "not_taken_in": not_taken_in, **result}


def _rulings_to_make(question: dict, given: dict[str, dict], batch: dict) -> dict[tuple[str, str, str], list[str]]:
    """{(answer, reason, intent): mods} still to record for one question."""
    from .baseline import mod_baseline_keys

    todo: dict[tuple[str, str, str], list[str]] = {}
    for mod, answer in given.items():
        if answer["answer"] not in (ACCEPT, APPROVE) or [question["group"], mod] in batch["done"]:
            continue
        accepted = mod_baseline_keys(Path(batch["queue"]) / mod / "working")
        if answer["answer"] == ACCEPT and set(question["mods"][mod]["keys"]) <= accepted:
            batch["done"].append([question["group"], mod])  # recorded just before an interruption
            continue
        todo.setdefault((answer["answer"], answer["reason"], answer["intent"]), []).append(mod)
    return todo


def _apply_rulings(batch: dict, save) -> tuple[list[dict], list[dict]]:
    """Record the accept and approve-fixer answers, then standing rulings for unanswered mods. Returns (applied, notes)."""
    from .escalation.escalation_queue import rule
    from .escalation.escalation_sheet import _apply_explicit, _apply_standing

    queue, applied, notes = Path(batch["queue"]), [], []
    for question in batch["questions"]:
        given = batch["answers"].get(question["group"], {})
        for (answer, reason, intent), mods in _rulings_to_make(question, given, batch).items():
            entries = _apply_explicit(queue, question_row(question, mods, intent), answer, reason, None, rule)
            applied += [{"finding": question["finding"], "ruling": e["ruling"], "mods": e["mods"] or mods, "standing": None} for e in entries]
            batch["done"] += [[question["group"], mod] for mod in mods]
            save()
        entries, refused = _apply_standing(queue, question_row(question, [m for m in question["mods"] if m not in given]), None, rule)
        applied += [{"finding": question["finding"], "ruling": e["ruling"], "mods": e["mods"], "standing": e.get("derived_from")} for e in entries]
        notes += [{"group": r["group"], "note": f"{r['mod']}: no standing ruling ({'; '.join(r['reasons'])})"} for r in refused]
    return applied, notes


def _apply_fixes(batch: dict, save) -> tuple[list[dict], list[dict]]:
    """Run each answered fixer once per mod. One that no longer runs is a note: the revive after this asks again if work is left."""
    from .escalation.escalation_sheet import _open_decisions

    queue, applied, notes = Path(batch["queue"]), [], []
    fixes = {(mod, q["finding"]): q["group"] for q in batch["questions"]
             for mod, answer in batch["answers"].get(q["group"], {}).items() if answer["answer"] == FIX}
    for (mod, finding), group in sorted(fixes.items()):
        if [finding, mod] in batch["done"]:
            continue
        findings = [f for d in _open_decisions(queue / mod, every_question=True) if d["finding"] == finding for f in d["findings"]]
        files, reasons = _run_fixer(queue / mod, finding, findings, Path(batch["vanilla_core"]), apply=True)
        if files:
            applied.append({"finding": finding, "ruling": FIX, "mods": [mod], "files": files, "standing": None})
        notes += [{"group": group, "note": f"{mod}: {reason}"} for reason in reasons]
        batch["done"].append([finding, mod])
        save()
    return applied, notes


def next_sheet(sheet: Path) -> Path:
    """`x.csv` -> `x-2.csv` -> `x-3.csv`: the first name no sheet has."""
    stem, number = sheet.stem, 2
    head, _, tail = stem.rpartition("-")
    if head and tail.isdigit():
        stem, number = head, int(tail) + 1
    while (candidate := sheet.with_name(f"{stem}-{number}{sheet.suffix}")).exists() or batch_path(candidate).exists():
        number += 1
    return candidate


def _refuse_finished(batch: dict, sheet: Path) -> None:
    if batch["phase"] == STARTING:
        raise BatchError(f"{sheet} was never written: run the same `revive-batch start` again")
    follow_up = Path(batch["follow_up"]) if batch["follow_up"] else None
    written = follow_up is not None and batch_path(follow_up).is_file()  # its record is written last, so the sheet is whole
    if batch["phase"] == FINISHED or written:
        raise BatchError(f"{sheet} was already finished; " + (f"answer {follow_up}" if written else "start a new batch"))


def finish(sheet: Path, *, quiet: bool = False, revive_one=None) -> dict:
    sheet = Path(sheet).expanduser().resolve()
    batch = _read_batch(sheet)
    _refuse_finished(batch, sheet)

    def save() -> None:
        atomic_write_json(batch_path(sheet), batch)

    if batch["phase"] == ASKED:
        answers, problems = check_answers(read_answers(sheet), batch["questions"], Path(batch["queue"]), batch["digests"])
        if problems:
            return {"mode": "REVIVE_BATCH_FINISH", "status": "ANSWERS_NEED_CORRECTION", "errors": problems, "applied": [], "notes": [],
                    "sheet": str(sheet), "rows": 0, "mods": []}
        batch.update({"answers": answers, "phase": APPLYING, "follow_up": str(next_sheet(sheet))})
        save()  # from here the answers are taken: a later edit of the sheet has no effect
    ruled, ruling_notes = _apply_rulings(batch, save)
    fixed, fix_notes = _apply_fixes(batch, save)
    revived = _revive_and_ask(batch, Path(batch["follow_up"]), label=f"finish {sheet}", quiet=quiet, revive_one=revive_one)
    batch["phase"] = FINISHED
    save()
    skipped = sorted({group for group, by_mod in batch["answers"].items() for a in by_mod.values() if a["answer"] == SKIP})
    return {"mode": "REVIVE_BATCH_FINISH", "status": "DONE", "errors": [], "applied": ruled + fixed, "notes": ruling_notes + fix_notes,
            "skipped": skipped, **revived}


def render(result: dict) -> str:
    lines = [f"NOT TAKEN IN  {item['source']}: {item['error']}" for item in result.get("not_taken_in") or []]
    lines += [f"WRONG ANSWER  {item['group']}: {item['error']}" for item in result.get("errors") or []]
    if result.get("status") == "ANSWERS_NEED_CORRECTION":
        return "\n".join([*lines, f"Nothing was applied. Correct {result['sheet']} and run `revive-batch finish` again."])
    lines += [f"{item['ruling'].upper()}  {item['finding']}: {', '.join(item['mods'])}" + (" (standing ruling)" if item["standing"] else "")
              for item in result.get("applied") or []]
    lines += [f"NOTE  {item['group']}: {item['note']}" for item in result.get("notes") or []]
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
                                        "on; writes a follow-up sheet while questions remain. Exit 1: an answer is wrong (nothing is applied) or a mod failed")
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

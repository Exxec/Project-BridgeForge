"""`bridgeforge revive-batch`: intake to report draft for a batch of mods, with one decision sheet between (ROADMAP-3 95.3).

`start MOD... --sheet SHEET.csv` takes each mod in (`intake`; a workspace already in the queue is used as it is), revives them all
(`revive-queue`: every permitted fix, applied to the working copies) and writes one sheet with every question a person must answer
about them (`revive_batch_sheet`). `finish SHEET.csv` checks all the answers, applies them, revives again, drafts the reports, and
says of each mod whether it is ready for a live test or what it waits on. While questions remain it writes a follow-up sheet.

- *An answer does what it says and no more.* `accept` adds exactly the finding keys that were asked about to the mod's baseline, with
  the reason (as `escalation accept` does). `fix` runs the finding's fixer on that mod, once: an input-tier fixer here, an automatic one
  through `revive --approve`, with revive's own gates. No answer, or `skip`, changes nothing. Standing approvals and rulings for the
  whole queue are not made here (`escalation rule`, `escalation sheet`).
- *Checked before anything is applied,* and each answered mod again just before its answers are applied, also after an interruption:
  one that was revived again, edited, closed or live-validated since the sheet was written is left alone.
- *Every open mod of the batch is revived again,* answered or not, so the fixes that need no word can run on it as in `revive`. While
  an automatic fixer is approved for a mod, it also takes findings of its id that first show up in that same revive.
- *Agent packets are counted, never run:* `escalation run` stays a separate step.
- *Input mods are only read;* working copies change, with the fixers' own backups. `--strip-junk` writes `<name>-clean.zip` beside
  the ZIP, as `intake` does.
- *Resuming:* `<sheet>.batch.json` records the mods taken in, the questions, the answers taken and the mods they were applied to. It
  is written before the sheet, so a missing sheet is written again from it. After an interruption the mods are revived anew.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from .escalation.escalation import EscalationError, run_lock
from .progress import report
from .revive_batch_sheet import (ACCEPT, build_questions, check_answers, FIX, mod_problem, mod_state, read_answers, SKIP, write_questions)
from .safeio import atomic_write_json, atomic_write_text

SCHEMA_VERSION = 1
READY, QUESTIONS, AGENT, REPORT, FAILED = "READY_FOR_LIVE_TEST", "QUESTIONS", "AGENT_WORK", "REPORT_BLOCKED", "ERROR"
LEFT = "LEFT_ALONE"
STARTING, ASKED, APPLYING, FINISHED = "starting", "asked", "applying", "finished"


class BatchError(ValueError):
    pass


class _BatchLock(run_lock):
    """One command per sheet at a time."""

    def __init__(self, sheet: Path) -> None:
        self.path = Path(f"{sheet}.lock")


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
            "questions": [], "states": {}, "answers": {}, "begun": None, "applied": [], "refused": {}, "follow_up": None, **more}


def _existing_workspace(source: str, queue: Path) -> Path | None:
    """The queue's workspace a source names (as a bare name in any letter case, or by its path), under its own spelling."""
    path = Path(source).expanduser()
    if path.name != source and path.resolve().parent != queue:
        return None
    return next((p for p in sorted(queue.iterdir()) if p.name.casefold() == path.name.casefold() and (p / "working" / "mod_info.json").is_file()), None)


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
        raise BatchError(f"{source}: neither a workspace in {queue} nor an archive or folder")
    archive = zip_raw_folder(path, repo_root) if path.is_dir() else path
    return Path(str(intake_archive(archive, repo_root, strip_junk=strip_junk)["destination"])).name


def _revive_result(workspace: Path) -> dict:
    data = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _run_fixer(workspace: Path, finding: str, findings: list[dict], core: Path, *, apply: bool) -> tuple[list[str], list[str]]:
    """(the files an input-tier fixer changes in this mod, why any part of it cannot run), with the options `revive` gives a fixer.
    One set of options at a time, applied before the next is computed: two of them may change the same file."""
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
        files |= {Path(os.path.relpath(change.path, plan.mod_root)).as_posix() for change in plan.changes}  # a fixer may move a file out
        reasons += [f"left alone: {note}" for note in plan.notes]
    return sorted(files), reasons


def _mod_line(queue: Path, name: str, record: dict | None, questions: int, ready: set[str]) -> dict:
    """One mod's line in the summary. READY needs this revive's own draft: a report from an earlier pass can still say
    READY_FOR_LIVE_TEST after a draft that was blocked."""
    from .revive_version import STAMP_FINDING, stamp_pending

    state = {"workspace": name, "revive": (record or {}).get("status"), "questions": questions, "agent_packets": 0}
    if record is None:
        return {**state, "state": LEFT, "why": "not revived: closed or live-validated, or its working copy is gone"}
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
    if stamp_pending(last.get("build_stamp")):  # no packet asks about it
        return {**state, "state": REPORT, "why": f"only the gameVersion stamp waits: `revive \"{queue / name}\" --apply --approve {STAMP_FINDING}`"}
    blocking = "; ".join(str(b) for b in (draft.get("blocking") or [])[:2]) or str(draft.get("reason") or "see REVIVE.md")
    return {**state, "state": REPORT, "why": f"revive ended {last.get('status')}, report draft {draft.get('status')}: {blocking}"}


def _revive_and_ask(batch: dict, sheet: Path, *, label: str, quiet: bool, jobs: int = 1, revive_one=None) -> dict:
    """Revive the batch, then write its open questions: the record first, the sheet from it. Always anew: a mod taken from an
    interrupted run's checkpoint could have been edited since."""
    from .probe.probe_group import ready_workspaces
    from .revive_queue import revive_queue

    queue, core = Path(batch["queue"]), Path(batch["vanilla_core"])
    everyone = set(batch["workspaces"].values())
    names = everyone - set(batch["refused"])
    revived = revive_queue(queue, apply=True, draft_report=True, vanilla_core=core, quiet=quiet, jobs=jobs, restart=True,
                           only_names=names, label=label, revive_one=revive_one)
    records = {record["workspace"]: record for record in revived["mods"]}
    questions = build_questions(queue, {n for n, r in records.items() if r.get("status") != "ERROR"},
                                lambda mod, finding, findings: _run_fixer(queue / mod, finding, findings, core, apply=False))
    if questions:
        asked = sorted({mod for q in questions for mod in q["mods"]})
        atomic_write_json(batch_path(sheet), _new_batch(queue, core, batch["workspaces"], ASKED, questions=questions,
                                                        states={mod: mod_state(queue / mod) for mod in asked}))
        write_questions(questions, sheet)
    ready = {workspace.name for workspace in ready_workspaces(queue)} & names
    lines = [_mod_line(queue, name, records.get(name), sum(name in q["mods"] for q in questions), ready) for name in sorted(names)]
    lines += [{"workspace": name, "revive": None, "questions": 0, "agent_packets": 0, "state": LEFT, "why": why}
              for name, why in sorted(batch["refused"].items())]
    return {"sheet": str(sheet) if questions else None, "rows": len(questions), "mods": lines}


def _write_again(batch: dict, sheet: Path) -> None:
    """The sheet of a record whose own writing was interrupted, or that was deleted."""
    if batch["phase"] == ASKED and not sheet.is_file():
        write_questions(batch["questions"], sheet)
        raise BatchError(f"{sheet} was missing and is written again from its record: answer it, then run `revive-batch finish` on it")


def _start_record(sources: list[str], queue: Path, core: Path, sheet: Path) -> dict:
    if sheet.exists():
        raise BatchError(f"{sheet} exists; it may hold answers. Name a new sheet, or run `revive-batch finish` on it")
    if not core.is_dir():
        raise BatchError(f"no core at {core}")
    if not batch_path(sheet).is_file():
        return _new_batch(queue, core, {}, STARTING)
    batch = _read_batch(sheet)
    if (batch["queue"], batch["vanilla_core"]) == (str(queue), str(core)) and set(batch["workspaces"]) <= set(sources):
        _write_again(batch, sheet)
        if batch["phase"] == STARTING:
            return batch
    raise BatchError(f"{batch_path(sheet)} is the record of another batch; name a new sheet")


def start(sources: list[str], *, repo_root: Path, vanilla_core: Path, sheet: Path, strip_junk: bool = False, jobs: int = 1,
          quiet: bool = False, revive_one=None) -> dict:
    from .intake import operation_root

    queue, sheet, core = operation_root(repo_root, create=True), Path(sheet).expanduser().resolve(), Path(vanilla_core).expanduser().resolve()
    with _BatchLock(sheet):
        batch, not_taken_in = _start_record(sources, queue, core, sheet), []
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


def _accept(workspace: Path, question: dict, keys: list[str], reason: str) -> None:
    """Exactly these finding keys go into the mod's baseline, and the reason with them into ESCALATION_REVIEW.md, once."""
    from datetime import date

    from .baseline import accept_findings

    review = workspace / "reports" / "ESCALATION_REVIEW.md"
    old = review.read_text(encoding="utf-8").rstrip() if review.is_file() else "# Escalation review"
    marker = f"<!-- revive-batch {question['group']} -->"
    if marker not in old:
        lines = "\n".join(f"- `{key}`" for key in keys)
        atomic_write_text(review, f"{old}\n\n## {date.today().isoformat()}: {question['finding']} accepted as authored\n{marker}\n\n{reason}\n\n{lines}\n")
    from .escalation.escalation_sheet import _open_decisions

    named = [f for d in _open_decisions(workspace, every_question=True) if d["finding"] == question["finding"] for f in d["findings"]]
    accept_findings(workspace / "working", keys, reason, named)


def _apply_to_mod(batch: dict, mod: str) -> tuple[list[dict], list[dict]]:
    """This mod's `accept` answers and input-tier fixes. Its automatic fixes follow in the revive (`_approvals`)."""
    from .escalation.escalation_sheet import _open_decisions

    workspace, applied, notes, fixed = Path(batch["queue"]) / mod, [], [], set()
    given = [(q, batch["answers"][q["group"]][mod]) for q in batch["questions"] if mod in batch["answers"].get(q["group"], {})]
    for question, answer in given:
        if answer["answer"] == ACCEPT:
            _accept(workspace, question, question["mods"][mod]["keys"], answer["reason"])
            applied.append({"answer": ACCEPT, "finding": question["finding"], "mod": mod, "files": []})
    for question, answer in given:
        finding = question["finding"]
        if answer["answer"] != FIX or question["mods"][mod]["tier"] != "input" or finding in fixed:
            continue
        fixed.add(finding)
        findings = [f for d in _open_decisions(workspace, every_question=True) if d["finding"] == finding for f in d["findings"]]
        files, reasons = _run_fixer(workspace, finding, findings, Path(batch["vanilla_core"]), apply=True)
        if files:
            applied.append({"answer": FIX, "finding": finding, "mod": mod, "files": files})
        notes += [{"group": question["group"], "note": f"{mod}: {reason}"} for reason in reasons]
    return applied, notes


def _apply_answers(batch: dict, save) -> tuple[list[dict], list[dict]]:
    """Mod by mod, each checked again just before it is touched. One interrupted half-way is done again from its first answer:
    accepting twice changes nothing, and a fixer that finds nothing left to change is a note."""
    applied: list[dict] = []
    notes: list[dict] = []
    for mod in sorted({m for by_mod in batch["answers"].values() for m, a in by_mod.items() if a["answer"] != SKIP}):
        if mod in batch["applied"] or mod in batch["refused"]:
            continue
        why = mod_problem(Path(batch["queue"]) / mod, batch["states"].get(mod), begun=batch["begun"] == mod)
        if why:
            batch["refused"][mod] = why
        else:
            batch["begun"] = mod
            save()
            done, said = _apply_to_mod(batch, mod)
            applied, notes = applied + done, notes + said
            batch["applied"].append(mod)
            batch["states"][mod] = mod_state(Path(batch["queue"]) / mod)  # as this batch left it (`_approvals`)
        save()
    return applied, notes


def _approvals(batch: dict, mod: str) -> list[str]:
    """The automatic fixers answered `fix` for this mod, while it still is as the answers left it: same packets, same files."""
    asked = sorted({q["finding"] for q in batch["questions"] if q["mods"].get(mod, {}).get("tier") == "auto"
                    and batch["answers"].get(q["group"], {}).get(mod, {}).get("answer") == FIX})
    if not asked:
        return []
    return asked if mod_state(Path(batch["queue"]) / mod) == batch["states"][mod] else []


def _approved_outcome(queue: Path, approved: dict[str, list[str]]) -> tuple[list[dict], list[dict]]:
    """What revive did with each automatic fixer it was given a yes for: applied with its files, or a note that it was not."""
    applied, notes = [], []
    for mod, findings in sorted(approved.items()):
        try:
            done: dict[str, set[str]] = {}
            for item in _revive_result(queue / mod).get("applied") or []:  # one entry per file or round
                done.setdefault(item["finding"], set()).update(item.get("files") or [])
        except (OSError, ValueError):  # the mod's own line says that its result cannot be read
            continue
        for finding in findings:
            if finding in done:
                applied.append({"answer": FIX, "finding": finding, "mod": mod, "files": sorted(done[finding])})
            else:
                notes.append({"group": finding, "note": f"{mod}: revive did not apply this fix (see REVIVE.md)"})
    return applied, notes


def next_sheet(sheet: Path) -> Path:
    """`x.csv` -> `x.2.csv` -> `x.3.csv`: the first name no sheet has. A dot, since a name may end in a date."""
    stem, number = sheet.stem, 2
    head, _, tail = stem.rpartition(".")
    if head and tail.isdigit():
        stem, number = head, int(tail) + 1
    while (candidate := sheet.with_name(f"{stem}.{number}{sheet.suffix}")).exists() or batch_path(candidate).exists():
        number += 1
    return candidate


def _refuse_finished(batch: dict, sheet: Path) -> None:
    if batch["phase"] == STARTING:
        raise BatchError(f"{sheet} was never written: run the same `revive-batch start` again")
    follow_up = Path(batch["follow_up"]) if batch["follow_up"] else None
    if follow_up is not None and batch_path(follow_up).is_file():
        _write_again(_read_batch(follow_up), follow_up)
        raise BatchError(f"{sheet} was already finished; answer {follow_up}")
    if batch["phase"] == FINISHED:
        raise BatchError(f"{sheet} was already finished; start a new batch")
    _write_again(batch, sheet)


def finish(sheet: Path, *, quiet: bool = False, revive_one=None) -> dict:
    sheet = Path(sheet).expanduser().resolve()
    with _BatchLock(sheet):
        return _finish(sheet, quiet=quiet, revive_one=revive_one)


def _finish(sheet: Path, *, quiet: bool, revive_one) -> dict:
    from .revive import revive

    batch = _read_batch(sheet)
    _refuse_finished(batch, sheet)

    def save() -> None:
        atomic_write_json(batch_path(sheet), batch)

    if batch["phase"] == ASKED:
        answers, problems = check_answers(read_answers(sheet), batch["questions"], Path(batch["queue"]), batch["states"])
        if problems:
            return {"mode": "REVIVE_BATCH_FINISH", "status": "ANSWERS_NEED_CORRECTION", "errors": problems, "applied": [], "notes": [],
                    "sheet": str(sheet), "rows": 0, "mods": []}
        batch.update({"answers": answers, "phase": APPLYING, "follow_up": str(next_sheet(sheet))})
        save()  # from here the answers are taken: a later edit of the sheet has no effect
    applied, notes = _apply_answers(batch, save)
    approved: dict[str, list[str]] = {}

    def with_approvals(workspace: Path, **options) -> dict:
        approved[workspace.name] = _approvals(batch, workspace.name)
        return (revive_one or revive)(workspace, approve=approved[workspace.name], **options)

    revived = _revive_and_ask(batch, Path(batch["follow_up"]), label=f"finish {sheet}", quiet=quiet, revive_one=with_approvals)
    batch["phase"] = FINISHED
    save()
    by_revive, not_done = _approved_outcome(Path(batch["queue"]), approved)
    return {"mode": "REVIVE_BATCH_FINISH", "status": "DONE", "errors": [], "applied": applied + by_revive, "notes": notes + not_done,
            "refused": batch["refused"], **revived}


def render(result: dict) -> str:
    lines = [f"NOT TAKEN IN  {item['source']}: {item['error']}" for item in result.get("not_taken_in") or []]
    lines += [f"WRONG ANSWER  {item['group']}: {item['error']}" for item in result.get("errors") or []]
    if result.get("status") == "ANSWERS_NEED_CORRECTION":
        return "\n".join([*lines, f"Nothing was applied. Correct {result['sheet']} and run `revive-batch finish` again."])
    lines += [f"{item['answer'].upper()}  {item['finding']}: {item['mod']}" + (f" ({', '.join(item['files'])})" if item["files"] else "")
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
    end = sub.add_parser("finish", help="check the sheet's answers, apply them, revive the mods again, draft their reports and say what "
                                        "each waits on; writes a follow-up sheet while questions remain. Exit 1: an answer is wrong "
                                        "(nothing is applied) or a mod failed or was left alone")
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
    except EscalationError as exc:
        print(f"bridgeforge: another revive-batch command is using this sheet ({exc})", file=sys.stderr)
        return 2
    except (ReviveError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result))
    failed = result.get("not_taken_in") or result.get("errors") or result.get("refused") or any(mod["state"] == FAILED for mod in result["mods"])
    return 1 if failed else 0

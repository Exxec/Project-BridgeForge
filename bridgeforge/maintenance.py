"""`maintenance`: the regular checks in one calendar, and what follows a session, a task, a pull request or a merge (ROADMAP-3 127.1, 127.2).

`CALENDAR` is the whole list: every job is one `bridgeforge` command, or a measuring script of the checkout, that looks and repairs nothing. Some keep their own result or fetch from GitHub: `writes` says what. **Nothing runs unless the
owner approved that job** (`maintenance approve ID --words "..."`, their own words), and an approval holds for the command, the rhythm and the way it was given for: when the calendar changes one of
them, it has lapsed. No schedule is set up here either: `run` does what is due when it is called, by day or by night.

- `maintenance` (or `plan`): nothing is run; for each job whether it is approved, when it last ended and is due again, what keeps it from starting now, and a preview of the days ahead with
  the minutes that want a machine for themselves against the free hours;
- `run`: the approved jobs that are due, one after another; `--event NAME --key KEY` the approved ones of that event instead, each once per key, so a repeated event does nothing twice. What
  stands after an `@` in the key tells two times apart and is not given to the job: `123@<commit>`, `126.2@2026-12-30`;
- `report`: the newest result of every job on one page, and every event whose job did not do its work.

How a job ended is read from its exit code and, where the command has no code for it, from its output (`Job.codes`, `Job.found`, `Job.later`): NOTHING FOUND, TO LOOK AT, PARTLY LOOKED (it could not look at
everything), READ IT (the command does not say whether it found something, so its last lines are shown), or NOT DONE: a crash, another code or the time limit. That one is tried again the next day.

A job that wants the machine for itself does not start beside a game, a live queue, a hold, a pause of live testing or a full disk, and no live run that waits (`live wait`, `live run-queue`) starts beside it.
`maintenance pause` and `withdraw` count at once, also for the jobs that a run still has before it. What was passed over is recorded with the reason and stays due. A job that was cut off has a start and no end
in the record: it is named and due again. One runner at a time.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, time as clock_time, timedelta
from pathlib import Path
from typing import Any

from .agent_command import kill_tree, start_family
from .jsonl_log import append_record, read_records
from .machine_ready import low_space
from .paths import checkout_root
from .portfolio import output_lease
from .progress import report as progress_line
from .safeio import append_child_output, atomic_write_json, safe_unlink
from .suite_session import home_of

FOLDER = Path("bridgeforge-state") / "maintenance"
LOG, APPROVED, PAUSE = "log.jsonl", "approved.json", "paused.json"
CLEAN, FOUND, READ_IT, PARTLY, FAILED, SKIPPED, STARTED = "NOTHING FOUND", "TO LOOK AT", "READ IT", "PARTLY LOOKED", "NOT DONE", "PASSED OVER", "STARTED"
ENDED = (CLEAN, FOUND, READ_IT, PARTLY)
EVERY = {"day": 1, "week": 7, "month": 30, "quarter": 91}
EVENTS = ("session-start", "task", "pull-request", "merge", "format-change", "game-version")
SLACK = timedelta(hours=6)  # a job of yesterday 02:10 is due today at 02:00
PATIENCE = 4  # a job is ended after so many times the minutes it should take
USUAL_NIGHT = (clock_time(0), clock_time(6))  # when no free hours are set
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._#/-]*(?:@[A-Za-z0-9._:-]+)?")
CLOCKS_DIFFER = timedelta(days=1)  # a record from further ahead is of a clock that was wrong
CRASHED = 70
# An error nobody caught ends Python with 1, the code of "something was found".
STARTER = f"""import runpy, sys, traceback
try:
    if sys.argv[1].endswith(".py"):
        sys.argv = sys.argv[1:]
        runpy.run_path(sys.argv[0], run_name="__main__")
        sys.exit(0)
    from bridgeforge.cli import main
    sys.exit(main(sys.argv[1:]))
except Exception:
    traceback.print_exc()
    sys.exit({CRASHED})"""


@dataclass(frozen=True)
class Job:
    id: str
    when: str  # one of EVERY or EVENTS
    command: tuple[str, ...]  # `{key}`: the event's key; `{data}`: the data root; `~/`: the user's folder. A first word ending in .py is a script of the checkout
    minutes: int
    why: str
    alone: bool = False  # it wants the machine for itself
    night: bool = False  # only in the free hours of live testing, or USUAL_NIGHT when none are set
    needs: tuple[str, ...] = ()  # programs, or files below the data root or, with `~/`, the user's folder
    writes: str = ""  # what it leaves behind besides its output here
    codes: dict[int, str] = field(default_factory=lambda: {0: CLEAN, 1: FOUND})  # any other code: it could not do its work
    found: str = ""  # in its output although it ended with 0: something was found
    later: str = ""  # in its output: it did not begin and wants to be asked again


SAYS = {0: READ_IT}  # it has no code for "something was found"
FETCHES = "the clones' record of GitHub's branches; no branch and no file of theirs"
DISAGREES = r"(?m)^[1-9]\d* disagreement\(s\)"

# Owner 2026-12-30: "yes to the smaller set". The archives and the projects change so seldom that a weekly or monthly look at them would find the same again: they are
# looked at when the game or a shared format changed. A backup can go bad with nothing changed, so the restore alone keeps a rhythm.
CALENDAR = (
    Job("contracts", "format-change", ("contract-check",), 10, "a project that no longer reads what another writes", alone=True, needs=("git",), writes="copies of the projects in the temp folder, whose own tests it runs there",
        codes={0: CLEAN, 1: FOUND, 2: PARTLY}),
    Job("evidence", "game-version", ("evidence-audit", "--quiet"), 30, "live results that contradict each other or belong to an older build", alone=True, needs=("In operation",), codes={0: READ_IT, 1: FOUND}),
    Job("archives", "game-version", ("done-audit", "--quiet", "--vanilla-core", "@target"), 90, "archived mods that no longer pass today's checks", alone=True, needs=("Done",),
        writes="Done/DONE_AUDIT.json and .md, in place of the last ones", codes={0: READ_IT, 3: READ_IT}),
    Job("cost", "game-version", ("tests/run_cost.py", "--corpus", "~/BridgeForge-cost", "--log", "{data}/bridgeforge-state/run-cost.jsonl", "--note", "new game version"), 10, "long commands that became slower or need more memory",
        alone=True, needs=("~/BridgeForge-cost/COST_CORPUS.txt",), writes="a row for each command in bridgeforge-state/run-cost.jsonl"),
    Job("recovery", "quarter", ("recovery-rehearsal", "--quiet"), 60, "whether the newest snapshot comes back and a cut-off queue goes on", alone=True, night=True, needs=("bridgeforge-state/snapshot.json",),
        writes="which mods were tried, in bridgeforge-state/recovery-rehearsal.json; the restored copies are taken away again", codes={0: CLEAN, 1: FOUND, 3: PARTLY}, later="nothing was rehearsed, ask again later"),
    Job("start", "session-start", ("suite-start",), 2, "where the last session stopped", needs=("git",), codes=SAYS),
    Job("task", "task", ("roadmap-next", "{key}"), 1, "what the item names, and work on it that was begun elsewhere", codes=SAYS),
    Job("reviews", "pull-request", ("suite-review", "status"), 1, "code of this checkout that nobody else has read since it changed", needs=("git",), codes=SAYS),
    Job("after-merge", "merge", ("suite-sync", "--fetch"), 5, "clones that need the merge", needs=("git",), writes=FETCHES, codes=SAYS),
    Job("after-merge-board", "merge", ("roadmap-board", "--gh"), 2, "a Status line that still names the merged pull request", needs=("gh",), codes={0: CLEAN}, found=DISAGREES),
)


class Refused(ValueError):
    """The calendar, an approval or a record cannot be used as asked."""


def _json(path: Path, empty: dict) -> dict:
    if not path.is_file():
        return empty
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"{path} cannot be read: {exc}") from exc
    if not isinstance(held, dict):
        raise Refused(f"{path} holds no record")
    return held


def _usable(row: dict) -> bool:
    try:
        return datetime.fromisoformat(row["at"]).tzinfo is None and isinstance(row["job"], str) and row["result"] in (*ENDED, FAILED, SKIPPED, STARTED)
    except (KeyError, TypeError, ValueError):
        return False  # a damaged row counts as if that run had never been: its job is due again


def _asked(job: Job) -> dict[str, object]:
    """What an approval is given for."""
    return {"command": list(job.command), "when": job.when, "alone": job.alone, "night": job.night}


class Book:
    """What this machine approved, ran and passed over."""

    def __init__(self, root: Path, now: datetime | None = None) -> None:
        self.root, self.folder = root, root / FOLDER
        self.read_orders()
        held = read_records(self.folder / LOG)
        latest = (now or datetime.now()) + CLOCKS_DIFFER
        self.records = [row for row in held.records if _usable(row) and datetime.fromisoformat(row["at"]) <= latest]
        self.unusable = held.unreadable + len(held.records) - len(self.records)

    def read_orders(self) -> None:
        """What the owner allows and whether all of it is paused, as it is this moment."""
        self.approved = _json(self.folder / APPROVED, {})
        self.paused = _json(self.folder / PAUSE, {}).get("reason", "") if (self.folder / PAUSE).is_file() else None

    def add(self, **row: object) -> None:
        append_record(self.folder / LOG, row)
        self.records.append(row)

    def is_approved(self, job: Job) -> bool:
        held = self.approved.get(job.id)
        return isinstance(held, dict) and {name: held.get(name) for name in _asked(job)} == _asked(job)

    def of(self, job: Job, key: str | None = None) -> list[dict]:
        return [row for row in self.records if row.get("job") == job.id and row.get("command") == list(job.command) and (key is None or row.get("key") == key)]

    def last(self, job: Job, results: tuple[str, ...]) -> datetime | None:
        """When it last began a run that ended so."""
        return max((datetime.fromisoformat(row["at"]) for row in self.of(job) if row.get("result") in results), default=None)

    def newest(self, job: Job, key: str | None = None) -> dict | None:
        """Its newest run; one that was passed over is none, also when it was begun and said itself "ask again later"."""
        passed_over: set[str] = set()
        for row in reversed(self.of(job, key)):
            if row["result"] == SKIPPED:
                passed_over.add(row["at"])
            elif row["result"] != STARTED or row["at"] not in passed_over:
                return row
        return None

    def cut_off(self, job: Job) -> str | None:
        """The start of its newest run, when no end was ever written for it."""
        run = self.newest(job)
        return run["at"] if run and run["result"] == STARTED else None

    def not_done(self, job: Job) -> list[dict]:
        """For a job of an event: the newest run of every key whose job did not do its work."""
        keys = dict.fromkeys(row.get("key") for row in self.of(job))
        return [run for key in keys if key and (run := self.newest(job, key)) and run["result"] not in ENDED]


def due_at(book: Book, job: Job, now: datetime) -> datetime:
    """When a periodic job is due: its time after the last run that did its work, and not twice in a day when it could not."""
    ended, failed = book.last(job, ENDED), book.last(job, (FAILED,))
    due = ended + timedelta(days=EVERY[job.when]) - SLACK if ended else now
    return max(due, failed + timedelta(days=1) - SLACK) if failed and (not ended or failed > ended) else due


def hindrance(book: Book, job: Job, now: datetime) -> str | None:
    """Why a job may not start now."""
    if book.paused is not None:
        return f"maintenance is paused: {book.paused}"
    if missing := [need for need in job.needs if not (shutil.which(need) if re.fullmatch(r"[a-z]+", need) else (book.root / Path(need).expanduser()).exists())]:
        return f"not here: {', '.join(missing)}"
    if job.night and not inside_night(now):
        return "it runs at night only: {:%H:%M} to {:%H:%M}".format(*_night())
    if job.alone:
        from .live.idle_gate import HOLD_NAME, game_running, queue_at_work
        from .live.pause import machine_dir, paused

        if paused() is not None:
            return "live testing is paused, so somebody uses this machine"
        if game_running():
            return "a game is running"
        if queue_at_work():
            return "a live run queue is at work"
        if (machine_dir() / HOLD_NAME).exists():
            return "live runs are held, so somebody records or archives"
        return low_space([book.folder])
    return None


def _night() -> tuple[clock_time, clock_time]:
    from .live.idle_gate import read_hours

    return read_hours()[0] or USUAL_NIGHT


def inside_night(now: datetime) -> bool:
    from .live.idle_gate import inside

    return inside(_night(), now.time())


def _free_minutes() -> int:
    start, end = (at.hour * 60 + at.minute for at in _night())
    return (end - start) % (24 * 60)


def plan(book: Book, now: datetime, days: int) -> dict[str, Any]:
    jobs: list[dict[str, Any]] = []
    ahead: list[dict[str, Any]] = [{"day": (now + timedelta(days=day)).date().isoformat(), "jobs": [], "minutes": 0, "alone": 0} for day in range(days)]
    for job in CALENDAR:
        last = book.last(job, ENDED)
        due = due_at(book, job, now) if job.when in EVERY else None
        jobs.append({"id": job.id, "when": job.when, "command": _program(job.command), "minutes": job.minutes, "alone": job.alone, "why": job.why, "writes": job.writes, "approved": book.is_approved(job),
                     "last": last.isoformat() if last else None, "due": max(due, now).isoformat() if due else None, "due_now": bool(due and due <= now), "cut_off": book.cut_off(job), "now": hindrance(book, job, now)})
        while due is not None and book.is_approved(job):
            day = (max(due, now).date() - now.date()).days
            if day >= days:
                break
            ahead[day]["jobs"].append(job.id)
            ahead[day]["minutes"] += job.minutes
            ahead[day]["alone"] += job.minutes if job.alone else 0
            due = max(due, now) + timedelta(days=EVERY[job.when])
    window = _free_minutes()
    for row in ahead:
        row["too_much"] = row["alone"] > window
    return {"schema_version": 1, "mode": "MAINTENANCE_PLAN", "at": now.isoformat(timespec="seconds"), "paused": book.paused, "jobs": jobs, "ahead": ahead, "free_minutes": window}


def chosen(book: Book, now: datetime, only: list[str], event: str | None, key: str | None) -> tuple[list[Job], list[str]]:
    """(the jobs to run now, why others of those meant are not among them)."""
    meant = [job for job in CALENDAR if (job.when == event if event else job.when in EVERY) and (not only or job.id in only)]
    if unknown := set(only) - {job.id for job in meant}:
        raise Refused(f"no such job{f' at {event}' if event else ' in the calendar'}: {', '.join(sorted(unknown))}")
    todo, left = [], []
    for job in meant:
        if not book.is_approved(job):
            left.append(f"{job.id}: not approved by the owner{', or for another command' if job.id in book.approved else ''}")
        elif event and any(row.get("result") in ENDED for row in book.of(job, key)):
            left.append(f"{job.id}: already done for {key}")
        elif not event and (due := due_at(book, job, now)) > now:
            tried = book.newest(job)
            left.append(f"{job.id}: due {due:%Y-%m-%d %H:%M}{', and the last try failed' if tried and tried['result'] == FAILED else ''}")
        else:
            todo.append(job)
    return todo, left


def _words(job: Job, key: str | None) -> list[str]:
    return [word.replace("{key}", (key or "").partition("@")[0]) for word in job.command]


def _spelled(command: list[str], root: Path) -> list[str]:
    """The words with the folders of this machine in them."""
    return [str(Path(word).expanduser()) if word.startswith("~/") else word.replace("{data}", root.as_posix()) for word in command]


def _program(command: tuple[str, ...]) -> str:
    return " ".join((command if command[0].endswith(".py") else ("bridgeforge", *command)))


def _play(command: list[str], root: Path, log: Path, seconds: float) -> int | None:
    """The exit code of a `bridgeforge` command, its output in `log`; None when it was ended for taking too long."""
    env = {**os.environ, "BRIDGEFORGE_DATA_ROOT": str(root), "PYTHONPATH": str(Path(__file__).resolve().parent.parent), "PYTHONIOENCODING": "utf-8"}
    with append_child_output(log) as said:
        process, family = start_family([sys.executable, "-c", STARTER, *_spelled(command, root)], cwd=checkout_root(), env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT)
        try:
            return process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            return None  # `run` records that it was ended and after how long
        finally:
            if process.poll() is None:
                kill_tree(process)
            family.end()


@contextlib.contextmanager
def _machine_taken(job: Job) -> Iterator[None]:
    """While a job has the machine for itself, a live run that waits goes on waiting (`idle_gate.job_at_work`)."""
    if not job.alone:
        yield
        return
    from .live.idle_gate import JOB_FOLDER
    from .live.pause import machine_dir

    with output_lease(machine_dir() / JOB_FOLDER):
        yield


def outcome(job: Job, code: int | None, said: str) -> tuple[str, str]:
    """(how the job ended, why when it did not do its work)."""
    if code is None:
        return FAILED, f"ended after {job.minutes * PATIENCE} minutes, far longer than the {job.minutes} it should take"
    if job.later and job.later in said:
        return SKIPPED, "it did not begin: " + next(line for line in said.splitlines() if job.later in line)[:200]
    if code not in job.codes:
        return FAILED, "it crashed" if code == CRASHED else f"exit code {code}"
    return FOUND if job.found and re.search(job.found, said) else job.codes[code], ""


def run(book: Book, jobs: list[Job], *, key: str | None = None, clock: Callable[[], datetime] = datetime.now, quiet: bool = False) -> list[dict]:
    """Run these jobs one after another; a row for each, also in the record."""
    rows = []
    for number, job in enumerate(jobs, 1):
        at = clock()
        row: dict[str, Any] = {"job": job.id, "command": list(job.command), "at": at.isoformat(timespec="seconds"), **({"key": key} if key else {})}
        book.read_orders()  # a pause or a withdrawal while an earlier job ran
        if why := hindrance(book, job, at) or ("" if book.is_approved(job) else "its approval was taken away"):
            row |= {"result": SKIPPED, "detail": why}
        else:
            log = book.folder / "output" / f"{job.id}-{at:%Y%m%d-%H%M%S}.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            book.add(**row, result=STARTED)
            with _machine_taken(job):
                code = _play(_words(job, key), book.root, log, job.minutes * 60 * PATIENCE)
            result, detail = outcome(job, code, log.read_text(encoding="utf-8", errors="replace"))
            row |= {"result": result, "detail": detail, "seconds": round((clock() - at).total_seconds(), 1), "log": log.relative_to(book.root).as_posix()}
        book.add(**row)
        rows.append(row)
        if not quiet:
            progress_line(number, len(jobs), job.id, " ".join(filter(None, (row["result"], row["detail"]))), row.get("seconds"))
    return rows


def _tail(root: Path, row: dict, lines: int = 12) -> list[str]:
    try:
        said = (root / row["log"]).read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, KeyError):
        return ["its output is not there any more"]
    return [line[:200] for line in said if line.strip()][-lines:]


def render_report(book: Book, now: datetime) -> str:
    lines = [f"# Maintenance on {now:%Y-%m-%d %H:%M}", ""]
    if book.paused is not None:
        lines += [f"**Paused:** {book.paused}", ""]
    if book.unusable:
        lines += [f"{book.unusable} line(s) of the record are damaged or from a day to come, and count as if those runs had never been.", ""]
    waiting = [job.id for job in CALENDAR if not book.is_approved(job)]
    for job in CALENDAR:
        rows = book.of(job)
        if not rows and not book.is_approved(job):
            continue
        last = next((row for row in reversed(rows) if row["result"] not in (SKIPPED, STARTED)), None)
        lines.append(f"- **{job.id}** ({job.why}): " + (f"{last['result']} on {last['at'][:16].replace('T', ' ')}{' for ' + str(last['key']) if last.get('key') else ''}{', ' + last['detail'] if last.get('detail') else ''}" if last else "has not ended yet"))
        if rows and rows[-1]["result"] == SKIPPED:
            lines.append(f"  - passed over on {rows[-1]['at'][:16].replace('T', ' ')}: {rows[-1].get('detail', '')}")
        lines += [f"  - for {run['key']}: {'cut off, or still at it' if run['result'] == STARTED else run['result']} ({run['at'][:16].replace('T', ' ')}); it is done again with the same --key" for run in book.not_done(job)]
        if job.when in EVERY and (cut := book.cut_off(job)):
            lines.append(f"  - the run of {cut[:16].replace('T', ' ')} was cut off, or is still at it")
        if job.when in EVERY and book.is_approved(job) and last and now - datetime.fromisoformat(last["at"]) > timedelta(days=2 * EVERY[job.when]):
            lines.append(f"  - LATE: it should run every {job.when}")
        if last and last["result"] != CLEAN:
            lines += [f"      {line}" for line in _tail(book.root, last)]
    if waiting:
        lines += ["", f"Not approved, so never run: {', '.join(waiting)}."]
    return "\n".join(lines) + "\n"


def render_plan(result: dict[str, Any]) -> str:
    lines = [f"Paused: {result['paused']}"] if result["paused"] is not None else []
    for job in result["jobs"]:
        state = "NOT APPROVED" if not job["approved"] else "DUE" if job["due_now"] else f"due {job['due'][:10]}" if job["due"] else "at the event"
        lines.append(f"{job['id']:18} {job['when']:13} {state:15} {job['minutes']:3} min{' alone' if job['alone'] else '':6} {job['command']}")
        lines += [f"{'':18} {note}" for note in (f"writes {job['writes']}" if job["writes"] else "", (f"last ended {job['last'][:16].replace('T', ' ')}" if job["last"] else ""), (f"cut off on {job['cut_off'][:16].replace('T', ' ')}" if job["cut_off"] else ""), (f"could not start now: {job['now']}" if job["now"] else "")) if note]
    for day in (row for row in result["ahead"] if row["jobs"]):
        lines.append(f"{day['day']}: {', '.join(day['jobs'])} ({day['minutes']} min, {day['alone']} alone)" + (f": more than the {result['free_minutes']} free minutes of a night" if day["too_much"] else ""))
    return "\n".join(lines) + "\n"


def _job(name: str) -> Job:
    found = next((job for job in CALENDAR if job.id == name), None)
    if found is None:
        raise Refused(f"no such job: {name}. There are {', '.join(job.id for job in CALENDAR)}")
    return found


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("maintenance", help="the regular checks in one calendar: without a word show it (nothing is run); run what the owner approved and is due; exit 1: something to look at or to read, 2: something could not be done")
    command.add_argument("--json", action="store_true")
    actions = command.add_subparsers(dest="maintenance_action")
    ahead = actions.add_parser("plan", help="what is approved, due and in the way, and the days ahead; nothing is run")
    ahead.add_argument("--days", type=int, default=14, metavar="N", help="how many days to look ahead (default 14)")
    now = actions.add_parser("run", help="run the approved jobs that are due, one after another")
    now.add_argument("--only", action="append", default=[], metavar="ID", help="only this job, when it is due; repeatable")
    now.add_argument("--event", choices=EVENTS, help="the jobs of this event instead, each once per --key")
    now.add_argument("--key", metavar="KEY", help="what the event is about: a roadmap item, a pull request with its commit (123@abc1234), a merge commit, a session's day, a game build; what stands after @ only tells two times apart")
    now.add_argument("--preview", action="store_true", help="say what would run and what not, and why; run nothing")
    now.add_argument("--quiet", action="store_true", help="no progress lines")
    yes = actions.add_parser("approve", help="on the owner's word only: let this job run")
    yes.add_argument("job", metavar="ID")
    yes.add_argument("--words", required=True, help="the owner's words and their date")
    actions.add_parser("withdraw", help="take a job's approval away").add_argument("job", metavar="ID")
    actions.add_parser("pause", help="run no job until `resume`").add_argument("--reason", required=True)
    actions.add_parser("resume", help="end the pause")
    actions.add_parser("report", help="the newest result of every job")


def _run_action(args: argparse.Namespace, book: Book) -> int:
    if bool(args.event) != bool(args.key):
        raise Refused("--event and --key belong together")
    if args.key and not KEY.fullmatch(args.key):
        raise Refused(f"{args.key!r} is no key: letters, digits and . _ # / - only")
    with output_lease(book.folder):
        book = Book(book.root)  # another runner may have ended just now
        todo, left = chosen(book, datetime.now(), args.only, args.event, args.key)
        if args.preview:
            print("\n".join([*(f"would run {job.id}: bridgeforge {' '.join(_words(job, args.key))}" + (f", but {why}" if (why := hindrance(book, job, datetime.now())) else "") for job in todo), *left]))
            return 0
        rows = run(book, todo, key=args.key, quiet=args.quiet)
    if args.json:
        print(json.dumps({"schema_version": 1, "mode": "MAINTENANCE_RUN", "rows": rows, "left_out": left}, indent=2, ensure_ascii=False))
    else:
        for row in rows:
            print(f"{row['result']:14} {row['job']}{': ' + row['detail'] if row['detail'] else ''}")
            if row["result"] not in (CLEAN, SKIPPED):
                print("\n".join(f"    {line}" for line in _tail(book.root, row)))
        print("\n".join(left), end="\n" if left else "")
    results = {row["result"] for row in rows}
    return 2 if results & {FAILED, SKIPPED} else 1 if results - {CLEAN} else 0


def run_cli(args: argparse.Namespace) -> int:
    try:
        root, action = home_of(checkout_root()), args.maintenance_action or "plan"  # a worktree's own state folder holds no approval
        if action == "resume":  # also from a pause that cannot be read
            safe_unlink(root / FOLDER / PAUSE, [root / FOLDER])
            print("No pause.")
            return 0
        book = Book(root)
        if action == "run":
            return _run_action(args, book)
        if action in ("approve", "withdraw"):
            job = _job(args.job)
            others = {name: held for name, held in book.approved.items() if name != job.id}
            if action == "approve" and not args.words.strip():
                raise Refused("the owner's words are needed")
            given = {job.id: {**_asked(job), "words": args.words.strip(), "on": datetime.now().date().isoformat()}} if action == "approve" else {}
            book.folder.mkdir(parents=True, exist_ok=True)
            atomic_write_json(book.folder / APPROVED, {**others, **given})
            print(f"{job.id}: {'may run `' + _program(job.command) + '`' + (f'; it writes {job.writes}' if job.writes else '') if given else 'does not run any more'}")
        elif action == "pause":
            book.folder.mkdir(parents=True, exist_ok=True)
            atomic_write_json(book.folder / PAUSE, {"reason": args.reason})
            print("Paused: no job runs until `maintenance resume`.")
        elif action == "report":
            print(render_report(book, datetime.now()), end="")
        else:
            days = getattr(args, "days", 14)
            if days < 1:
                raise Refused("--days must be at least 1")
            result = plan(book, datetime.now(), days)
            print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_plan(result), end="")
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    return 0

"""`live run-queue`: one queue for every kind of live run (ROADMAP-3 128.3).

`probe-group live-queue` plays the groups of one plan. Save reloads, duels, exotic battles and diagnoses were chained by a shell
script written for each evening, and each script judged, waited and cleaned up in its own way. Here a run is a command with an id:

    {"rig": "C:/.../In operation/_rig-0985a",
     "runs": [{"id": "GENE-1", "command": ["cmd", "/c", "C:/.../run.cmd"], "minutes": 40},
              {"id": "GENE-1-RELOAD", "command": [...], "after": ["GENE-1"],
               "put_back": ["cmd", "/c", "C:/.../restore.cmd"], "when_passed": ["cmd", "/c", "C:/.../record.cmd"]}]}

- each run waits for the idle gate (`idle_gate.wait`), then plays; its whole output goes to `<out>.<id>.log`;
- exit code 0 is a pass, 40 a run that finished and left something a person must decide (129.6: its dependents play, it is never
  recorded), anything else a failure. `probe-group live` ends with 0 when the game finished, whatever the mods did, so a
  command that judges mods must end with `probe-group report --strict` (or be `live-queue --strict`);
- `pass_says` is a text the run's output must hold to be a pass: Salvor's `rig-launch --auto` ends with 0 for a run that never loaded
  the save and says `AUTO_RUN_INCOMPLETE` (SALVOR-RC10-2-20270101 read as PASSED);
- a failure stops only the runs that name it in `after`;
- `put_back` runs after the command whatever its result, but never under a game that is still open;
- `when_passed` (record, archive) runs only after a pass, only once the rig is put back, and only with `--record`: that option is the
  owner's word for the queue, and a comparison or diagnosis simply names no such command (a `DIAG-` run that names one is refused);
- a pause, a computer in use, a person at the keys during a run (LIVE_INTERRUPTED), a disk that is nearly full (118.1) or a rig that
  could not be put back stops the whole queue. The same command goes on from there, and first does what was still owed. A run that failed is not played again (never
  re-run a failed run blind): give it a new id.

A run that was cut off leaves the rig marked as its own (`run_manifest`), and every later install would be refused: the queue gives the
rig back after such a run, and stops when anybody else owns it. Each step is written down before the next begins (`_Step`), so a queue that died knows what it owes. A command is a list of words,
started without a shell; everything it started ends with it, also at a timeout and when the queue itself dies.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from bridgeforge.agent_command import kill_tree, start_family
from bridgeforge.live import idle_gate
from bridgeforge.live.interruption import VERDICT as INTERRUPTED
from bridgeforge.live.pause import machine_dir
from bridgeforge.machine_ready import low_space
from bridgeforge.probe.strict_exit import NEEDS_PERSON_EXIT
from bridgeforge.progress import Checkpoint, report
from bridgeforge.run_manifest import ManifestError, release_run, rig_owner
from bridgeforge.safeio import append_child_output, atomic_write_json

DEFAULT_MINUTES = 60
MAX_MINUTES = 12 * 60
SMALL_STEP_MINUTES = 60  # an archive with its snapshot took 10 minutes on 2026-12-29
CLOSING_LOOKS, CLOSING_SECONDS = 7, 10  # a game that is on its way out has a minute
KEYS = frozenset({"id", "command", "minutes", "after", "put_back", "when_passed", "pass_says", "note"})
PASSED, FAILED, SKIPPED, STOPPED, NEEDS_PERSON = "PASSED", "FAILED", "SKIPPED", "STOPPED", "NEEDS_PERSON"
_BY_EXIT: dict[int | None, str] = {0: PASSED, NEEDS_PERSON_EXIT: NEEDS_PERSON}
NEVER_RECORDED = "diag-"  # a diagnosis changes what it runs, so its pass says nothing about the mod
NOT_ASKED = "not asked for (--record)"
PAUSED_TEXT = b"live testing is paused"  # how `pause.refusal` begins: the harness did not start the game
LOCK_FOLDER, OWED_FILE = "live-run-queue", "owed.json"
LOCK_TRIES = 10
KNOWN_FILE, KNOWN_KEPT = "queues.json", 30  # where the last queues of this machine wrote, for `morning-report`
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_GATE_STOPS = {idle_gate.PAUSED: "live testing is paused", idle_gate.NOT_IDLE: "the computer was not free in time"}

Execute = Callable[[list[str], Path, float], "int | None"]


class _Step:
    """How far a run got, in its row's `step`."""

    STARTED, PLAYED, PUT_BACK, RECORDING, DONE, AGAIN = "started", "played", "put back", "recording", "done", "to be played again"


def _command_problem(run: dict, key: str, required: bool) -> str | None:
    words = run.get(key)
    if words is None and not required:
        return None
    if isinstance(words, list) and words and all(isinstance(word, str) and word for word in words):
        return None
    return f"{key} must be a list of words"


def _run_problem(run: object, earlier: set[str]) -> str | None:
    if not isinstance(run, dict):
        return "a run must be an object"
    name = run.get("id")
    if not isinstance(name, str) or not _ID.fullmatch(name):
        return f"id {name!r} must be letters, digits, '.', '_' or '-'"
    if name.lower() in {known.lower() for known in earlier}:  # Windows would give both one log
        return f"{name}: the id is used twice"
    unknown = sorted(set(run) - KEYS)
    if unknown:
        return f"{name}: unknown {', '.join(unknown)}"
    for key, required in (("command", True), ("put_back", False), ("when_passed", False)):
        problem = _command_problem(run, key, required)
        if problem:
            return f"{name}: {problem}"
    if "when_passed" in run and name.lower().startswith(NEVER_RECORDED):
        return f"{name}: a diagnosis is never recorded or archived: leave out when_passed"
    says = run.get("pass_says")
    if says is not None and not (isinstance(says, str) and says.strip()):
        return f"{name}: pass_says must be a text"
    minutes = run.get("minutes", DEFAULT_MINUTES)
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 < minutes <= MAX_MINUTES:
        return f"{name}: minutes must be above 0 and at most {MAX_MINUTES}"
    after = run.get("after", [])
    if not isinstance(after, list) or not all(isinstance(other, str) for other in after):
        return f"{name}: after must be a list of ids"
    missing = [other for other in after if other not in earlier]
    return f"{name}: after names no earlier run: {', '.join(missing)}" if missing else None


def read_plan(path: Path) -> tuple[Path, list[dict]]:
    """The plan's rig and runs, checked whole before anything is played. Raises ValueError with the first thing that is wrong."""
    plan = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    runs = plan.get("runs") if isinstance(plan, dict) else None
    if not isinstance(runs, list) or not runs:
        raise ValueError("the plan has no runs")
    rig = plan.get("rig")
    if not isinstance(rig, str) or not (Path(rig) / "mods").is_dir():
        raise ValueError(f"the plan's rig {rig!r} is not a rig folder")
    seen: set[str] = set()
    for run in runs:
        problem = _run_problem(run, seen)
        if problem:
            raise ValueError(problem)
        seen.add(run["id"])
    return Path(rig).resolve(), runs


def execute(command: list[str], log: Path, seconds: float) -> int | None:
    """Run one command with its output added to `log`: its exit code, or None when it had to be stopped. What it started ends too: a
    harness left behind by its .cmd file would go on clicking, or start the game after the rig was put back."""
    with append_child_output(log) as out:
        process, family = start_family(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        try:
            return process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:  # None says so: the caller writes "stopped after N minutes" into the row
            return None
        finally:
            if process.poll() is None:
                kill_tree(process)
            family.end()


@contextmanager
def _only_queue(folder: Path) -> Iterator[None]:
    """One queue at a time on this machine, from its first gate to its last step; the lock goes when the program ends, however it ends."""
    from bridgeforge.portfolio import output_lease

    lease = output_lease(folder)
    for left in range(LOCK_TRIES - 1, -1, -1):  # `queue_at_work` takes the lock for an instant to ask
        try:
            lease.__enter__()
            break
        except ValueError as exc:
            if not left:
                raise ValueError("another run queue is at work on this machine") from exc
            lease = output_lease(folder)
            time.sleep(0.2)
    try:
        yield
    finally:
        lease.__exit__(None, None, None)


@dataclass
class _Queue:
    checkpoint: Checkpoint
    out: Path
    rig: Path
    owed: Path  # exists while a run has begun and the rig is not put back, whichever queue it was
    record: bool
    gate: Callable[[], int]
    runner: Execute
    running: Callable[[], bool]
    sleep: Callable[[float], None]

    def note(self, row: dict, step: str) -> None:
        row["step"] = step
        if step == _Step.STARTED:
            atomic_write_json(self.owed, {"queue": str(self.out), "run": row["id"]})
        self.checkpoint.add(row["id"], dict(row))
        if step in (_Step.PUT_BACK, _Step.AGAIN):
            self.owed.unlink(missing_ok=True)

    def rig_problem(self, cut_off: bool) -> str | None:
        """Who owns the rig, or None. After a run that was cut off nobody is left to give it back, so it is given back here."""
        owner = rig_owner(self.rig)
        if owner is None:
            return None
        if cut_off:
            try:
                release_run(self.rig, str(owner.get("run_id")))
                return None
            except (ManifestError, OSError) as exc:
                return f"the rig still belongs to run {owner.get('run_id')} ({exc})"
        return f"the rig belongs to run {owner.get('run_id')}"

    def log(self, run: dict) -> Path:
        return self.out.with_name(f"{self.out.stem}.{run['id']}.log")

    def game_closed(self) -> bool:
        for look in range(CLOSING_LOOKS):
            if not self.running():
                return True
            if look < CLOSING_LOOKS - 1:
                self.sleep(CLOSING_SECONDS)
        return False

    def small_step(self, row: dict, key: str, run: dict) -> bool:
        try:
            code = self.runner(run[key], self.log(run), SMALL_STEP_MINUTES * 60)
            row[key] = "done" if code == 0 else _outcome(code, SMALL_STEP_MINUTES)
        except OSError as exc:
            row[key] = f"could not start: {exc}"
        return row[key] == "done"

    def play(self, run: dict, row: dict) -> str | None:
        """Play the command into the row; why the queue must stop, or None."""
        self.note(row, _Step.STARTED)
        log, minutes = self.log(run), run.get("minutes", DEFAULT_MINUTES)
        already = log.stat().st_size if log.is_file() else 0  # a run played again adds to its log
        log.touch()
        try:
            code = self.runner(run["command"], log, minutes * 60)
            detail = _outcome(code, minutes)
        except OSError as exc:
            code, detail = None, f"could not start: {exc}"
        stop, said = None, log.read_bytes()[already:]
        if INTERRUPTED.encode() in said:
            stop = f"{INTERRUPTED}: a person used the computer during {run['id']}"
            idle_gate.set_marker(idle_gate.SKIP_NAME, False)
        elif code != 0 and PAUSED_TEXT in said:  # it was refused, which says nothing about the mod
            stop = f"live testing was paused during {run['id']}"
        result = _BY_EXIT.get(code, FAILED)
        if result == PASSED and run.get("pass_says", "").encode() not in said:
            result, detail = FAILED, f"{detail}, but it never said {run['pass_says']!r}"
        row.update(result=STOPPED if stop else result, detail="; ".join(filter(None, [row.pop("before", ""), detail])))
        row["cut_off"] = code is None
        self.note(row, _Step.PLAYED)
        return stop

    def put_back(self, run: dict, row: dict) -> str | None:
        if not self.game_closed():
            row["put_back"] = "not tried: a game or Java still runs"  # the files of an open game are never changed
            self.note(row, _Step.PLAYED)
            return f"a game or Java still runs after {run['id']}"
        problem = self.rig_problem(bool(row.get("cut_off")))
        if problem:
            row["put_back"] = f"not tried: {problem}"
            self.note(row, _Step.PLAYED)
            return problem
        if "put_back" in run and not self.small_step(row, "put_back", run):
            self.note(row, _Step.PLAYED)
            return f"the rig was not put back after {run['id']}: {row['put_back']}"
        if "put_back" not in run:
            row.pop("put_back", None)  # an earlier try found the game still open or the rig taken
        self.note(row, _Step.AGAIN if row["result"] == STOPPED else _Step.PUT_BACK)
        return None

    def finish(self, run: dict, row: dict) -> None:
        if row["result"] == PASSED and "when_passed" in run:
            if self.record:
                self.note(row, _Step.RECORDING)
                self.small_step(row, "when_passed", run)
            else:
                row["when_passed"] = NOT_ASKED
        self.note(row, _Step.DONE)

    def closed_gate(self) -> str | None:
        answer = self.gate()
        return None if answer == idle_gate.READY else _GATE_STOPS.get(answer, f"the gate answered {answer}")

    def carry_on(self, run: dict, row: dict | None) -> tuple[dict | None, str | None]:
        """Everything the run still needs: (its row, or None when nothing was begun; why the queue must stop, or None)."""
        if row and row["step"] == _Step.RECORDING:
            row["when_passed"] = "not known: the queue ended during it"  # an archive may be half done: a person looks
            self.note(row, _Step.DONE)
            return row, None
        if row and row["step"] == _Step.STARTED:
            row.update(result=STOPPED, detail="the queue ended during this run", cut_off=True)
        closed = self.closed_gate()
        if closed:
            return row, closed
        if row and row["step"] in (_Step.STARTED, _Step.PLAYED):
            stop = self.put_back(run, row)
            if not stop and row["step"] == _Step.AGAIN:
                stop = self.closed_gate()  # putting back can take long, and somebody may have sat down since
            if stop:
                return row, stop
        if row is None or row["step"] == _Step.AGAIN:
            problem = self.rig_problem(False) or self.no_room()
            if problem:
                return row, problem
            before = f"played again ({row['detail']})" if row else ""
            row = {"id": run["id"], "command": _fingerprint(run), "log": str(self.log(run)), "before": before}
            stop = self.play(run, row)
            stop = self.put_back(run, row) or stop
            if stop:
                return row, stop
        if self.record and row["result"] == PASSED and "when_passed" in run and (full := self.no_room()):
            return row, full  # the record waits: a queue started again goes on with it
        self.finish(run, row)
        return row, None

    def no_room(self) -> str | None:
        return low_space([self.out, self.rig, Path(tempfile.gettempdir())])


def _fingerprint(run: dict) -> str:
    return hashlib.sha256(json.dumps(run, sort_keys=True).encode("utf-8")).hexdigest()


def _outcome(code: int | None, minutes: float) -> str:
    return f"stopped after {minutes:g} minutes" if code is None else f"exit code {code}"


def needs_a_look(row: dict, record: bool) -> bool:
    fine = ("done",) if record else ("done", NOT_ASKED)  # a pass from before --record was given is not recorded later: the rig has changed since
    return row["result"] != PASSED or row.get("put_back", "done") != "done" or row.get("when_passed", "done") not in fine


def checkpoint_of(out: Path) -> Path:
    return out.with_name(f"{out.stem}.partial.jsonl")


def remembered_queues(folder: Path) -> list[Path]:
    """The result files of this machine's last queues, newest first."""
    try:
        known = json.loads((folder / KNOWN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []  # no queue yet, or a file cut short: the next queue writes it anew, and `morning-report --queue-result` names one by hand
    return [Path(name) for name in known if isinstance(name, str)] if isinstance(known, list) else []


def _remember(folder: Path, out: Path) -> None:
    others = [str(path) for path in remembered_queues(folder) if path != out]
    atomic_write_json(folder / KNOWN_FILE, [str(out), *others][:KNOWN_KEPT])


def _refuse_owed(owed: Path, out: Path) -> None:
    """The rig waits for another queue's put-back: nothing may be played on it before that queue went on."""
    if owed.is_file():
        found = json.loads(owed.read_text(encoding="utf-8"))
        if found.get("queue") != str(out):
            raise ValueError(f"the rig was not put back after {found.get('run')}: run the queue that writes {found.get('queue')} again first, "
                             f"or put the rig back by hand and delete {owed}")


def _refuse_changed(runs: list[dict], saved: dict[str, dict]) -> None:
    changed = [run["id"] for run in runs if run["id"] in saved and saved[run["id"]].get("command") != _fingerprint(run)]
    lost = sorted(name for name, row in saved.items() if name not in {run["id"] for run in runs} and row["step"] != _Step.DONE)
    if changed:
        raise ValueError(f"changed since the queue played it: {', '.join(changed)}; give a changed run a new id")
    if lost:
        raise ValueError(f"no longer in the plan, but not finished: {', '.join(lost)}")


def run_queue(plan: Path, out: Path, *, record: bool = False, quiet: bool = False, gate: Callable[[], int] | None = None, runner: Execute = execute,
              running: Callable[[], bool] = idle_gate.game_running, sleep: Callable[[float], None] = time.sleep,
              state: Path | None = None) -> dict:
    """Play the plan's runs in order and write the summary to `out`. A finished queue is not played again under the same `out`."""
    (rig, runs), out = read_plan(plan), Path(out).resolve()
    folder = (state if state is not None else machine_dir()) / LOCK_FOLDER
    unfinished = checkpoint_of(out)
    if out.exists() and not unfinished.exists():
        raise ValueError(f"{out} is the result of a finished queue; write to another file")
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: dict[str, dict] = {}
    stopped = None
    with _only_queue(folder), Checkpoint(unfinished, {"command": "live run-queue"}) as checkpoint:
        _refuse_owed(folder / OWED_FILE, out)
        _refuse_changed(runs, checkpoint.done)
        _remember(folder, out)
        queue = _Queue(checkpoint, out, rig, folder / OWED_FILE, record, gate or (lambda: idle_gate.wait(12, 300, queued=lambda: False)), runner, running, sleep)
        for number, run in enumerate(runs, 1):
            row, started = checkpoint.get(run["id"]), None
            if row is None or row["step"] != _Step.DONE:
                started = time.monotonic()
                failed = [other for other in run.get("after", []) if rows[other]["result"] not in (PASSED, NEEDS_PERSON)]
                if failed:
                    row = {"id": run["id"], "command": _fingerprint(run), "result": SKIPPED, "detail": f"needs {', '.join(failed)}"}
                    queue.note(row, _Step.DONE)
                else:
                    row, stopped = queue.carry_on(run, dict(row) if row else None)
            if row is not None:
                rows[run["id"]] = row
                if not quiet:
                    report(number, len(runs), run["id"], f"{row['result']} {row['detail']}", None if started is None else time.monotonic() - started)
            if stopped:
                break
        result = {"mode": "LIVE_RUN_QUEUE", "record": record, "runs": list(rows.values()), "stopped": stopped,
                  "not_played": [run["id"] for run in runs if run["id"] not in rows], "attention": [row for row in rows.values() if needs_a_look(row, record)]}
        atomic_write_json(out, result, indent=2)
        if not stopped:
            checkpoint.finish()
    return result

"""`live run-queue`: one queue for every kind of live run (ROADMAP-3 128.3).

`probe-group live-queue` plays the groups of one plan. Save reloads, duels, exotic battles and diagnoses were chained by a shell
script written for each evening, and each script judged, waited and cleaned up in its own way. Here a run is a command with an id:

    {"runs": [{"id": "GENE-1", "command": ["cmd", "/c", "C:/.../run.cmd"], "minutes": 40},
              {"id": "GENE-1-RELOAD", "command": [...], "after": ["GENE-1"],
               "put_back": ["cmd", "/c", "C:/.../restore.cmd"], "when_passed": ["cmd", "/c", "C:/.../record.cmd"]}]}

- each run waits for the idle gate (`idle_gate.wait`), then plays; its whole output goes to `<out>.<id>.log`;
- exit code 0 is a pass, anything else a failure. `probe-group live` ends with 0 when the game finished, whatever the mods did, so a
  command that judges mods must end with `probe-group report --strict` (or be `live-queue --strict`);
- a failure stops only the runs that name it in `after`;
- `put_back` runs after the command whatever its result, but never under a game that is still open;
- `when_passed` (record, archive) runs only after a pass, only once the rig is put back, and only with `--record`: that option is the
  owner's word for the queue, and a comparison or diagnosis simply names no such command;
- a pause, a computer in use, a person at the keys during a run (LIVE_INTERRUPTED) or a rig that could not be put back stops the
  whole queue. The same command goes on from there, and first does what was still owed. A run that failed is not played again (never
  re-run a failed run blind): give it a new id.

Each step is written down before the next begins (`_Step`), so a queue that died knows what it owes. A command is a list of words,
started without a shell; everything it started ends with it, also at a timeout and when the queue itself dies.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from bridgeforge.agent_command import _Family, kill_tree
from bridgeforge.live import idle_gate
from bridgeforge.live.interruption import VERDICT as INTERRUPTED
from bridgeforge.live.pause import machine_dir, refusal
from bridgeforge.progress import Checkpoint, report
from bridgeforge.safeio import atomic_write_json

DEFAULT_MINUTES = 60
MAX_MINUTES = 12 * 60
SMALL_STEP_MINUTES = 60  # an archive with its snapshot took 10 minutes on 2026-12-29
CLOSING_LOOKS, CLOSING_SECONDS = 7, 10  # a game that is on its way out has a minute
KEYS = frozenset({"id", "command", "minutes", "after", "put_back", "when_passed", "note"})
PASSED, FAILED, SKIPPED, STOPPED = "PASSED", "FAILED", "SKIPPED", "STOPPED"
NOT_ASKED = "not asked for (--record)"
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
    minutes = run.get("minutes", DEFAULT_MINUTES)
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 < minutes <= MAX_MINUTES:
        return f"{name}: minutes must be above 0 and at most {MAX_MINUTES}"
    after = run.get("after", [])
    if not isinstance(after, list) or not all(isinstance(other, str) for other in after):
        return f"{name}: after must be a list of ids"
    missing = [other for other in after if other not in earlier]
    return f"{name}: after names no earlier run: {', '.join(missing)}" if missing else None


def read_plan(path: Path) -> list[dict]:
    """The plan's runs, checked whole before anything is played. Raises ValueError with the first thing that is wrong."""
    plan = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    runs = plan.get("runs") if isinstance(plan, dict) else None
    if not isinstance(runs, list) or not runs:
        raise ValueError("the plan has no runs")
    seen: set[str] = set()
    for run in runs:
        problem = _run_problem(run, seen)
        if problem:
            raise ValueError(problem)
        seen.add(run["id"])
    return runs


def execute(command: list[str], log: Path, seconds: float) -> int | None:
    """Run one command with its output added to `log`: its exit code, or None when it had to be stopped. What it started ends too: a
    harness left behind by its .cmd file would go on clicking, or start the game after the rig was put back."""
    with log.open("ab") as out:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        family = _Family(process)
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

    lease = output_lease(folder / "live-run-queue")
    try:
        lease.__enter__()
    except ValueError as exc:
        raise ValueError("another run queue is at work on this machine") from exc
    try:
        yield
    finally:
        lease.__exit__(None, None, None)


@dataclass
class _Queue:
    checkpoint: Checkpoint
    out: Path
    record: bool
    gate: Callable[[], int]
    runner: Execute
    running: Callable[[], bool]
    paused: Callable[[], str | None]
    sleep: Callable[[float], None]

    def note(self, row: dict, step: str) -> None:
        row["step"] = step
        self.checkpoint.add(row["id"], dict(row))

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
        stop = None
        if INTERRUPTED.encode() in log.read_bytes()[already:]:
            stop = f"{INTERRUPTED}: a person used the computer during {run['id']}"
            idle_gate.set_marker(idle_gate.SKIP_NAME, False)
        elif code != 0 and self.paused():  # the harness refuses to start a game then, which says nothing about the mod
            stop = f"live testing was paused during {run['id']}"
        row.update(result=STOPPED if stop else PASSED if code == 0 else FAILED, detail="; ".join(filter(None, [row.pop("before", ""), detail])))
        self.note(row, _Step.PLAYED)
        return stop

    def put_back(self, run: dict, row: dict) -> str | None:
        if not self.game_closed():
            row["put_back"] = "not tried: a game or Java still runs"  # the files of an open game are never changed
            self.note(row, _Step.PLAYED)
            return f"a game or Java still runs after {run['id']}"
        if "put_back" in run and not self.small_step(row, "put_back", run):
            self.note(row, _Step.PLAYED)
            return f"the rig was not put back after {run['id']}: {row['put_back']}"
        if "put_back" not in run:
            row.pop("put_back", None)  # an earlier look found the game still open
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

    def carry_on(self, run: dict, row: dict | None) -> tuple[dict | None, str | None]:
        """Everything the run still needs: (its row, or None when nothing was begun; why the queue must stop, or None)."""
        if row and row["step"] == _Step.RECORDING:
            row["when_passed"] = "not known: the queue ended during it"  # an archive may be half done: a person looks
            self.note(row, _Step.DONE)
            return row, None
        if row and row["step"] == _Step.STARTED:
            row.update(result=STOPPED, detail="the queue ended during this run")
        answer = self.gate()
        if answer != idle_gate.READY:
            return row, _GATE_STOPS.get(answer, f"the gate answered {answer}")
        if row and row["step"] in (_Step.STARTED, _Step.PLAYED):
            stop = self.put_back(run, row)
            if stop:
                return row, stop
        if row is None or row["step"] == _Step.AGAIN:
            before = f"played again ({row['detail']})" if row else ""
            row = {"id": run["id"], "command": _fingerprint(run), "log": str(self.log(run)), "before": before}
            stop = self.play(run, row)
            stop = self.put_back(run, row) or stop
            if stop:
                return row, stop
        self.finish(run, row)
        return row, None


def _fingerprint(run: dict) -> str:
    return hashlib.sha256(json.dumps(run, sort_keys=True).encode("utf-8")).hexdigest()


def _outcome(code: int | None, minutes: float) -> str:
    return f"stopped after {minutes:g} minutes" if code is None else f"exit code {code}"


def _needs_a_look(row: dict) -> bool:
    return row["result"] != PASSED or row.get("put_back", "done") != "done" or row.get("when_passed", "done") not in ("done", NOT_ASKED)


def _refuse_changed(runs: list[dict], saved: dict[str, dict]) -> None:
    changed = [run["id"] for run in runs if run["id"] in saved and saved[run["id"]].get("command") != _fingerprint(run)]
    lost = sorted(name for name, row in saved.items() if name not in {run["id"] for run in runs} and row["step"] != _Step.DONE)
    if changed:
        raise ValueError(f"changed since the queue played it: {', '.join(changed)}; give a changed run a new id")
    if lost:
        raise ValueError(f"no longer in the plan, but not finished: {', '.join(lost)}")


def run_queue(plan: Path, out: Path, *, record: bool = False, quiet: bool = False, gate: Callable[[], int] | None = None, runner: Execute = execute,
              running: Callable[[], bool] = idle_gate.game_running, paused: Callable[[], str | None] = refusal,
              sleep: Callable[[float], None] = time.sleep, state: Path | None = None) -> dict:
    """Play the plan's runs in order and write the summary to `out`. A finished queue is not played again under the same `out`."""
    runs, out = read_plan(plan), Path(out).resolve()
    unfinished = out.with_name(f"{out.stem}.partial.jsonl")
    if out.exists() and not unfinished.exists():
        raise ValueError(f"{out} is the result of a finished queue; write to another file")
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: dict[str, dict] = {}
    stopped = None
    with _only_queue(state if state is not None else machine_dir()), Checkpoint(unfinished, {"command": "live run-queue"}) as checkpoint:
        _refuse_changed(runs, checkpoint.done)
        queue = _Queue(checkpoint, out, record, gate or (lambda: idle_gate.wait(12, 300)), runner, running, paused, sleep)
        for number, run in enumerate(runs, 1):
            row, started = checkpoint.get(run["id"]), None
            if row is None or row["step"] != _Step.DONE:
                started = time.monotonic()
                failed = [other for other in run.get("after", []) if rows[other]["result"] != PASSED]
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
                  "not_played": [run["id"] for run in runs if run["id"] not in rows], "attention": [row for row in rows.values() if _needs_a_look(row)]}
        atomic_write_json(out, result, indent=2)
        if not stopped:
            checkpoint.finish()
    return result

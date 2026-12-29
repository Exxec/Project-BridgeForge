"""`live run-queue`: one queue for every kind of live run (ROADMAP-3 128.3).

`probe-group live-queue` plays the groups of one plan. Save reloads, duels, exotic battles and diagnoses were chained by a shell
script written for each evening, and each script judged, waited and cleaned up in its own way. Here a run is a command with an id:

    {"runs": [{"id": "GENE-1", "command": ["cmd", "/c", "C:/.../run.cmd"], "minutes": 40},
              {"id": "GENE-1-RELOAD", "command": [...], "after": ["GENE-1"],
               "put_back": ["cmd", "/c", "C:/.../restore.cmd"], "when_passed": ["cmd", "/c", "C:/.../record.cmd"]}]}

- each run waits for the idle gate (`idle_gate.wait`), then plays; its whole output goes to `<out>.<id>.log`;
- exit code 0 is a pass, anything else a failure. A failure stops only the runs that name it in `after`;
- `put_back` runs after the command whatever its result, but never under a game that is still open;
- `when_passed` (record, archive) runs only after a pass, only once the rig is put back, and only with `--record`: that option is the
  owner's word for the queue, and a comparison or diagnosis simply names no such command;
- a pause, a computer in use, a person at the keys during a run (LIVE_INTERRUPTED) or a rig that could not be put back stops the
  whole queue. The same command goes on from there; a run that failed is not played again (never re-run a failed run blind).

A command is a list of words and is started without a shell.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from bridgeforge.live import idle_gate
from bridgeforge.live.interruption import VERDICT as INTERRUPTED
from bridgeforge.progress import Checkpoint, report
from bridgeforge.safeio import atomic_write_json

DEFAULT_MINUTES = 60
MAX_MINUTES = 12 * 60
SMALL_STEP_MINUTES = 60  # an archive with its snapshot took 10 minutes on 2026-12-29
KEYS = frozenset({"id", "command", "minutes", "after", "put_back", "when_passed", "note"})
PASSED, FAILED, SKIPPED, STOPPED = "PASSED", "FAILED", "SKIPPED", "STOPPED"
NOT_ASKED = "not asked for (--record)"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_GATE_STOPS = {idle_gate.PAUSED: "live testing is paused", idle_gate.NOT_IDLE: "the computer was not free in time"}

Execute = Callable[[list[str], Path, float], "int | None"]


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
    """Run one command with its output added to `log`: its exit code, or None when it had to be stopped."""
    with log.open("ab") as out:
        try:
            return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=seconds, check=False).returncode
        except subprocess.TimeoutExpired:
            return None


def _outcome(code: int | None, minutes: float) -> str:
    return f"stopped after {minutes:g} minutes" if code is None else f"exit code {code}"


def _small_step(row: dict, key: str, run: dict, log: Path, runner: Execute) -> bool:
    """Run `put_back` or `when_passed` into the row; False when it did not succeed."""
    try:
        code = runner(run[key], log, SMALL_STEP_MINUTES * 60)
        row[key] = "done" if code == 0 else _outcome(code, SMALL_STEP_MINUTES)
    except OSError as exc:
        row[key] = f"could not start: {exc}"
    return row[key] == "done"


def _play(run: dict, log: Path, record: bool, runner: Execute, running: Callable[[], bool]) -> tuple[dict, str | None]:
    """(the run's row, why the whole queue must stop or None)."""
    row: dict = {"id": run["id"], "log": str(log)}
    minutes = run.get("minutes", DEFAULT_MINUTES)
    log.write_bytes(b"")
    try:
        code = runner(run["command"], log, minutes * 60)
        row["detail"] = _outcome(code, minutes)
    except OSError as exc:
        code, row["detail"] = None, f"could not start: {exc}"
    interrupted = INTERRUPTED.encode() in log.read_bytes()
    row["result"] = STOPPED if interrupted else PASSED if code == 0 else FAILED
    stop = f"{INTERRUPTED}: a person used the computer during {run['id']}" if interrupted else None
    if running():
        # The files of an open game are never changed, and the next run could not start either
        row["put_back"] = "not tried: a game or Java still runs"
        return row, stop or f"a game or Java still runs after {run['id']}"
    if "put_back" in run and not _small_step(row, "put_back", run, log, runner):
        return row, stop or f"the rig was not put back after {run['id']}: {row['put_back']}"
    if row["result"] == PASSED and "when_passed" in run:
        if record:
            _small_step(row, "when_passed", run, log, runner)
        else:
            row["when_passed"] = NOT_ASKED
    return row, stop


def _needs_a_look(row: dict) -> bool:
    return row["result"] != PASSED or row.get("put_back", "done") != "done" or row.get("when_passed", "done") not in ("done", NOT_ASKED)


def run_queue(plan: Path, out: Path, *, record: bool = False, quiet: bool = False, gate: Callable[[], int] | None = None,
              runner: Execute = execute, running: Callable[[], bool] = idle_gate.game_running) -> dict:
    """Play the plan's runs in order and write the summary to `out`."""
    runs, out = read_plan(plan), Path(out).resolve()
    gate = gate or (lambda: idle_gate.wait(12, 300))
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: dict[str, dict] = {}
    stopped = None
    with Checkpoint(out.with_name(f"{out.stem}.partial.jsonl"), {"command": "live run-queue", "record": record, "runs": runs}) as checkpoint:
        for number, run in enumerate(runs, 1):
            name, started = run["id"], None
            row = checkpoint.get(name)
            if row is None:
                started = time.monotonic()
                failed = [other for other in run.get("after", []) if rows[other]["result"] != PASSED]
                if failed:
                    row = {"id": name, "result": SKIPPED, "detail": f"needs {', '.join(failed)}"}
                else:
                    answer = gate()
                    if answer != idle_gate.READY:
                        stopped = _GATE_STOPS.get(answer, f"the gate answered {answer}")
                        break
                    row, stopped = _play(run, out.with_name(f"{out.stem}.{name}.log"), record, runner, running)
                if row["result"] != STOPPED:  # an interrupted run says nothing about the mod: it is played again
                    checkpoint.add(name, row)
            rows[name] = row
            if not quiet:
                report(number, len(runs), name, f"{row['result']} {row.get('detail', '')}".strip(), None if started is None else time.monotonic() - started)
            if stopped:
                break
        result = {"mode": "LIVE_RUN_QUEUE", "record": record, "runs": list(rows.values()), "stopped": stopped,
                  "not_played": [run["id"] for run in runs if run["id"] not in rows],
                  "attention": [row for row in rows.values() if _needs_a_look(row)]}
        atomic_write_json(out, result, indent=2)
        if not stopped:
            checkpoint.finish()
    return result

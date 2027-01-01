"""`live run-queue --dry-run`: what the queue would do tonight, without starting, waiting for or writing anything (ROADMAP-3 110.7).

A queue left alone for a night stops at the first thing nobody looked at: a script that was moved, an id the rig has played before, a rig another
queue still owes a put-back. All of that can be seen beforehand. Per run it says PLAY, GOES ON (begun earlier), DONE or SKIP (needs a run that
failed), what is wrong with it, and whether it ends inside the free hours if every run takes the longest time the plan allows it.
It looks at files only: whether a mod would pass, and what the scripts do, it cannot know.
"""
from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from bridgeforge.jsonl_log import read_records
from bridgeforge.live import idle_gate, run_queue as queue
from bridgeforge.live.pause import machine_dir, paused
from bridgeforge.machine_ready import low_space
from bridgeforge.run_manifest import rig_owner

PLAY, GOES_ON, DONE, SKIP = "PLAY", "GOES ON", "DONE", "SKIP"


def minutes_left(window: idle_gate.Window | None, now: datetime) -> float | None:
    """The minutes until the free hours end; before they begin, how long they are. None without free hours."""
    if window is None:
        return None
    begin, end = (datetime.combine(now.date(), moment) for moment in window)
    length = (end - begin) % timedelta(days=1)
    left = (end - now.replace(tzinfo=None)) % timedelta(days=1)
    return (left if idle_gate.inside(window, now.time()) else length).total_seconds() / 60


def _missing_files(run: dict) -> list[str]:
    found = []
    for key in ("command", "put_back", "when_passed"):
        words = run.get(key) or []
        if words and shutil.which(words[0]) is None:
            found.append(f"{key}: there is no program {words[0]}")
        found += [f"{key}: {word} does not exist" for word in words[1:] if Path(word).is_absolute() and not Path(word).exists()]
    return found


def _saved(out: Path) -> dict[str, dict]:
    """The rows of a queue that was begun. Read here, because opening its checkpoint would write to it."""
    return {entry["key"]: entry["value"] for entry in read_records(queue.checkpoint_of(out)).records if "key" in entry and "value" in entry}


def _gives_back(row: dict) -> bool:
    """The queue takes the rig back itself after a run that was cut off, and only then (`_Queue.carry_on`)."""
    return row["step"] == queue._Step.STARTED or (row["step"] == queue._Step.PLAYED and bool(row.get("cut_off")))


def _stops(plan: Path, out: Path, rig: Path, runs: list[dict], saved: dict[str, dict], state: Path) -> list[str]:
    """What would keep the queue from starting at all."""
    found = []
    if out.exists() and not queue.checkpoint_of(out).exists():
        found.append(f"{out} is the result of a finished queue; write to another file")
    for check in (lambda: queue._refuse_owed(state / queue.LOCK_FOLDER / queue.OWED_FILE, out), lambda: queue._refuse_changed(runs, saved)):
        try:
            check()
        except (OSError, ValueError) as exc:
            found.append(str(exc))
    if (held := paused(state=state)) is not None:
        found.append(f"live testing is paused: {held.get('reason')}")
    if idle_gate.queue_at_work(state):
        found.append("another run queue is at work on this machine")
    if (owner := rig_owner(rig)) is not None and not any(_gives_back(row) for row in saved.values()):
        found.append(f"the rig belongs to run {owner.get('run_id')}")
    if full := low_space([out.parent if out.parent.is_dir() else plan.parent, rig, Path(tempfile.gettempdir())]):
        found.append(full)
    return found


def preview(plan: Path, out: Path, *, record: bool = False, now: Callable[[], datetime] = datetime.now, state: Path | None = None) -> dict:
    """The queue's runs in order with what would happen to each. Raises ValueError for a plan `run_queue` would refuse."""
    plan, out, state = Path(plan).resolve(), Path(out).resolve(), state if state is not None else machine_dir()
    rig, runs = queue.read_plan(plan)
    saved = _saved(out)
    window, unread = idle_gate.read_hours(state=state)
    left, spent = minutes_left(window, now()), 0.0
    rows: list[dict] = []
    for run in runs:
        known = saved.get(run["id"])
        lost = [other["id"] for other in rows if other["id"] in run.get("after", []) and (other["would"] == SKIP or other["result"] in (queue.FAILED, queue.SKIPPED))]
        done = known is not None and known["step"] == queue._Step.DONE
        would = DONE if done else SKIP if lost else GOES_ON if known else PLAY
        row = {"id": run["id"], "would": would, "result": known.get("result") if known and done else None, "needs": lost, "minutes": 0.0, "in_free_hours": None, "problems": []}
        if would in (PLAY, GOES_ON):
            row["minutes"] = float(run.get("minutes", queue.DEFAULT_MINUTES))
            spent += row["minutes"]
            row["in_free_hours"] = None if left is None else spent <= left
            row["problems"] = _missing_files(run)
            if would == PLAY and (rig / "logs" / f"{run['id']}.stdout.log").exists():
                row["problems"].append("this rig has a log of that id already: give the run a new one")
        row["recorded"] = would in (PLAY, GOES_ON) and record and "when_passed" in run
        rows.append(row)
    return {"mode": "LIVE_RUN_QUEUE_PREVIEW", "rig": str(rig), "runs": rows, "stops": [*_stops(plan, out, rig, runs, saved, state), *([unread] if unread else [])],
            "minutes_at_most": spent, "free_minutes": left}


def exit_code(result: dict) -> int:
    return 1 if result["stops"] or any(row["problems"] for row in result["runs"]) else 0


def render(result: dict) -> str:
    lines = [f"would not start: {text}" for text in result["stops"]]
    for row in result["runs"]:
        about = f", at most {row['minutes']:g} min" if row["minutes"] else f" ({row['result']})" if row["result"] else f" (needs {', '.join(row['needs'])})" if row["needs"] else ""
        late = "; may end after the free hours" if row["in_free_hours"] is False else ""
        lines.append(f"{row['would']:8} {row['id']}{about}{late}{'; recorded when it passes' if row['recorded'] else ''}")
        lines += [f"         PROBLEM {text}" for text in row["problems"]]
    count = sum(row["would"] in (PLAY, GOES_ON) for row in result["runs"])
    free = "no free hours are set" if result["free_minutes"] is None else f"the free hours have {result['free_minutes']:g} min"
    return "\n".join([*lines, f"{count} run(s) to play, at most {result['minutes_at_most']:g} min; {free}. Nothing was started."]) + "\n"

"""`morning-report`: one page about the last hours on this machine (ROADMAP-3 129.7).

What ran in the rig, what passed, what was archived, and what needs a person. Nothing is judged anew: a run's end is read from the files
the harness left in `<rig>/logs`, its verdict from the run record (`live-ledger`), a queue's from its own result file, the projects' checks
from `suite-health`. What cannot be read is said to be unreadable, never left out: a page that is silent about a crash is worse than none.

`<TESTID>.completed.json` is written for every end, a stuck game's too; only a harness that was killed leaves none. So FINISHED asks more: the
log holds everything the run was meant to reach (`expected_milestones`), no fatal error and no dialog nobody could read, and the staged files
did not change. A run by hand that never went there is named as well. The mods' verdict is the record's, and a run without one says so.
"""
from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bridgeforge import paths
from bridgeforge.jsonl_log import read_records
from bridgeforge.live import idle_gate
from bridgeforge.live.interruption import judge_run
from bridgeforge.live.live_ledger import read_runs
from bridgeforge.live.pause import machine_dir
from bridgeforge.live.run_queue import KNOWN_FILE, LOCK_FOLDER, OWED_FILE, checkpoint_of, needs_a_look, remembered_queues
from bridgeforge.log_triage import triage_log, unknown_dialog_lines
from bridgeforge.roadmap_status import DEFAULT_ACTIVE
from bridgeforge.run_manifest import COMPLETED_SUFFIX, MANIFEST_SUFFIX, milestones_of, rig_owner
from bridgeforge.safeio import atomic_write_text

DEFAULT_HOURS = 14
LOG = ".stdout.log"
SLACK = 120.0  # seconds a game that closes may still write after the harness wrote the end
QUIET_GAME = 900.0  # a game that wrote nothing for so long is not the one being played
FINISHED, NOT_WHOLE, FATAL, CUT_OFF, INTERRUPTED = "FINISHED", "NOT WHOLE", "FATAL", "CUT OFF", "INTERRUPTED"
PLAYING, UNREADABLE = "PLAYING", "UNREADABLE"
_QUIET = (FINISHED, PLAYING)
NOT_ASKED = "not asked"


def _json_object(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} holds no object")
    return data


def _files(logs: Path, name: str) -> dict[str, float]:
    """When each file of a run was last written."""
    return {ending: path.stat().st_mtime for ending in (MANIFEST_SUFFIX, COMPLETED_SUFFIX, LOG, ".windows.txt") if (path := logs / f"{name}{ending}").is_file()}


def _not_whole(rig: Path, name: str, manifest: dict, log: Path) -> list[str]:
    """Why a run that ended was not a whole one."""
    seen = milestones_of(log, None)
    missing = [str(step) for step in manifest.get("expected_milestones") or [] if not seen.get(str(step))]
    said = [f"not seen in its log: {', '.join(missing)}"] if missing else []
    return said + [str(change) for change in _json_object(rig / "logs" / f"{name}{COMPLETED_SUFFIX}").get("drift") or []]


def _end_of_run(rig: Path, name: str, files: dict[str, float], playing: bool) -> tuple[str, str]:
    """(how the run ended, why it is said). A fatal error comes first: a crash also cuts a run off."""
    log = rig / "logs" / f"{name}{LOG}"
    triage: dict[str, Any] = triage_log(log) if log.is_file() else {"fatal": [], "unknown_dialogs": []}
    fatal, manifest = triage["fatal"], _json_object(rig / "logs" / f"{name}{MANIFEST_SUFFIX}")
    if fatal:
        return FATAL, f"{len(fatal)} fatal; the first: {fatal[0].get('message') or fatal[0].get('matched_rule') or 'see the log'}"
    if playing:
        return PLAYING, ""
    person = judge_run(log)
    if person:
        return INTERRUPTED, f"a person used the computer: {person['foreign']} inputs, the first at {person['first']}"
    if files.get(COMPLETED_SUFFIX, 0.0) + SLACK < max(files.get(LOG, 0.0), files[MANIFEST_SUFFIX]):  # none, or the one of an earlier try under this id
        return CUT_OFF, "the harness was stopped before the run's end"
    if not log.is_file():
        return UNREADABLE, "the run has no log"
    why = [*_not_whole(rig, name, manifest, log), *unknown_dialog_lines(triage)]
    return (NOT_WHOLE, "; ".join(why)) if why else (FINISHED, "")


def read_rig(rig: Path, since: float, verdicts: dict[str, list[str]], running: Callable[[], bool], now: float) -> list[dict]:
    """The runs that wrote something after `since`, oldest first. A run played again keeps its first manifest."""
    rows = []
    owner = (rig_owner(rig) or {}).get("run_id")
    open_game = owner is not None and running()  # any Java program: so the run must also have written something lately
    for path in sorted((rig / "logs").glob(f"*{MANIFEST_SUFFIX}")):
        name = path.name[: -len(MANIFEST_SUFFIX)]
        files = _files(rig / "logs", name)
        last = max(files.values(), default=0.0)
        if last < since:
            continue
        row: dict[str, Any] = {"run": name, "last": last, "verdict": verdicts.get(name, [])}
        try:
            row["end"], row["why"] = _end_of_run(rig, name, files, open_game and owner == name and now - last < QUIET_GAME)
        except (OSError, ValueError, TypeError) as error:
            row["end"], row["why"] = UNREADABLE, str(error)
        rows.append(row)
    return sorted(rows, key=lambda row: (row["last"], row["run"]))


def _broken_records(queue: Path, since: float) -> list[str]:
    """`live-ledger` leaves a record it cannot read out; here that would hide a failure."""
    broken = []
    for path in sorted((queue / "_live").glob("*.json")):
        if path.stat().st_mtime < since:
            continue
        try:
            _json_object(path)
        except (OSError, ValueError) as error:
            broken.append(f"the record {path.name} cannot be read: {error}")
    return broken


def _failed_elsewhere(queue: Path, since: float, shown: set[str]) -> list[str]:
    """What was recorded after `since` and did not pass, of runs this page does not list: their files are older, or in another rig."""
    return [f"{row['test_id']}: {row['mod']} {row['verdict']} (recorded; the run itself is not in this page)" for row in read_runs(queue)
            if row["verdict"] != "PASS" and str(row["test_id"]) not in shown and _epoch(row["at"]) >= since]


def _epoch(stamp: object) -> float:
    """A record's time; one that cannot be read counts as new, so its failure is told."""
    try:
        return datetime.fromisoformat(str(stamp)).timestamp()
    except ValueError:
        return float("inf")


def _verdicts(queue: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in read_runs(queue):
        found.setdefault(str(row["test_id"]), []).append(f"{row['mod']} {row['verdict']}")
    return found


def _row_lines(rows: list[dict]) -> list[str]:
    return [f"{row['id']}: {row['result']} {row.get('detail', '')}".rstrip() + "".join(f"; {key}: {row[key]}" for key in ("put_back", "when_passed") if row.get(key, "done") != "done")
            for row in rows]


def _read_queue(out: Path, at_work: bool) -> dict:
    unfinished = checkpoint_of(out)
    if out.is_file() and not at_work and (not unfinished.is_file() or out.stat().st_mtime >= unfinished.stat().st_mtime):
        result = _json_object(out)
        look = _row_lines(result["attention"])
        if result.get("stopped"):
            look.append(f"the queue stopped: {result['stopped']}; not played: {', '.join(result.get('not_played') or []) or 'none'}")
        return {"runs": [f"{row['id']} {row['result']}" for row in result["runs"]], "look": look, "state": "stopped" if result.get("stopped") else "finished"}
    lines = read_records(unfinished).records  # the first is the header; a line a dying queue did not finish is left out
    rows = {str(line["key"]): {"id": line["key"], **line["value"]} for line in lines if isinstance(line.get("value"), dict) and "key" in line}
    runs = [f"{name} {row.get('result') or row.get('step')}" for name, row in rows.items()]
    look = _row_lines([row for row in rows.values() if row.get("result") and needs_a_look(row, False)])
    if at_work:
        return {"runs": runs, "look": look, "state": "at work"}
    return {"runs": runs, "look": [*look, "the queue ended without a result: run the same command again to go on"], "state": "cut off"}


def read_queues(state: Path, named: list[Path], since: float, at_work: Callable[[], bool]) -> list[dict]:
    """The run queues that wrote something after `since`: those this machine remembers and those named by hand. The queue at work is the
    one remembered last."""
    rows, folder, busy = [], state / LOCK_FOLDER, at_work()
    by_hand, known = [Path(path).resolve() for path in named], remembered_queues(folder)
    if (folder / KNOWN_FILE).is_file() and not known:
        rows.append({"queue": str(folder / KNOWN_FILE), "runs": [], "look": ["the list of queues cannot be read: name one with --queue-result"], "state": "unreadable"})
    for out in dict.fromkeys([*by_hand, *known]):
        mine = busy and out == (known[0] if known else None)
        times = [path.stat().st_mtime for path in (out, checkpoint_of(out)) if path.is_file()]
        if times and max(times) < since and not mine:
            continue
        try:
            read = _read_queue(out, mine) if times else {"runs": [], "look": ["its result is gone"], "state": "unreadable"}
        except (OSError, ValueError, KeyError, TypeError) as error:
            read = {"runs": [], "look": [f"unreadable: {error!r}"], "state": "unreadable"}
        rows.append({"queue": str(out), **read})
    if (folder / OWED_FILE).is_file() and not busy:
        rows.append({"queue": str(folder / OWED_FILE), "runs": [], "look": ["the rig still waits to be put back after a run"], "state": "owed"})
    return rows


def read_archived(done: Path, since: float) -> list[str]:
    """The mods archived after `since`, by the first line of their note."""
    rows = []
    for note in sorted(done.glob("*/ARCHIVE_NOTE.md")):
        if note.parent.name.startswith("_") or note.stat().st_mtime < since:
            continue
        title = note.read_text(encoding="utf-8", errors="replace").partition("\n")[0]
        rows.append(title.lstrip("# ").removesuffix(": archive note") or note.parent.name)
    return sorted(rows)


def build(rig: Path, queue: Path, done: Path, state: Path, since: float, *, named: list[Path] | None = None, health: Callable[[], dict] | None = None, machine: Callable[[], list[str]] | None = None,
          now: float | None = None, running: Callable[[], bool] = idle_gate.game_running, at_work: Callable[[], bool] = idle_gate.queue_at_work) -> dict:
    missing = [str(folder) for folder in (rig / "logs", queue / "_live", done) if not folder.is_dir()]
    runs = read_rig(rig, since, _verdicts(queue), running, time.time() if now is None else now)
    queues = read_queues(state, named or [], since, at_work)
    checks = health() if health else None
    look = [f"{folder} is not there: nothing of it is in this page" for folder in missing]
    look += _broken_records(queue, since)
    look += [f"{row['run']}: {row['end']}: {row['why']}" for row in runs if row["end"] not in _QUIET]
    look += [f"{row['run']}: {verdict}" for row in runs for verdict in row["verdict"] if not verdict.endswith(" PASS")]
    look += _failed_elsewhere(queue, since, {row["run"] for row in runs})
    look += [f"{Path(row['queue']).name}: {text}" for row in queues for text in row["look"]]
    look += machine() if machine else []
    owner: list[str] = []
    if checks:
        look += [f"{repo['repo']}: {repo['state']}" + (f" ({repo['why']})" if repo.get("why") else "") for repo in checks["repos"] if repo["state"] != "HEALTHY"]
        look += [f"roadmap: {text}" for text in [*checks["roadmap"]["disagree"], *filter(None, [checks["roadmap"].get("error")])]]
        look += filter(None, [checks.get("target_problem")])
        owner = checks["roadmap"]["needs_owner"]
    return {"schema_version": 1, "since": since, "runs": runs, "queues": queues, "archived": read_archived(done, since), "look": look, "needs_owner": owner,
            "checks": _health_line(checks) if checks else NOT_ASKED}


def _health_line(checks: dict) -> str:
    healthy = sum(repo["state"] == "HEALTHY" for repo in checks["repos"])
    return f"{healthy} of {len(checks['repos'])} healthy"


def _clock(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def _section(title: str, lines: list[str], none: str) -> list[str]:
    return [f"## {title}", "", *([f"- {line}" for line in lines] or [none]), ""]


def render(report: dict) -> str:
    runs = [f"{_clock(row['last'])} {row['run']}: {row['end']}" + (f" ({row['why']})" if row["why"] else "") + f"; {', '.join(row['verdict']) or 'not recorded'}"
            for row in report["runs"]]
    queues = [f"{Path(row['queue']).name}, {row['state']}: {', '.join(row['runs']) or 'no runs'}" for row in report["queues"]]
    lines = [f"# Since {_clock(report['since'])}", ""]
    lines += _section("Needs a look", report["look"], "Nothing.")
    lines += _section("Waits for the owner's answer", report["needs_owner"], "Nothing." if report["checks"] != NOT_ASKED else "Not asked (--offline).")
    lines += _section("Live runs", runs, "None.") + (_section("Run queues", queues, "None.") if queues else [])
    lines += _section("Archived", report["archived"], "None.")
    return "\n".join([*lines, f"Checks of the projects on GitHub: {report['checks']}."]) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("morning-report", help="read-only: one page about the last hours: live runs and how each ended, run queues, archived mods, the projects' checks, and what needs a person")
    parser.add_argument("--hours", type=float, default=DEFAULT_HOURS, help=f"how far to look back (default {DEFAULT_HOURS})")
    parser.add_argument("--rig", type=Path, help="default: `In operation/_rig-0985a`")
    parser.add_argument("--queue", type=Path, help="default: `In operation`")
    parser.add_argument("--done", type=Path, help="default: `Done`")
    parser.add_argument("--queue-result", type=Path, action="append", default=[], metavar="FILE", help="also a `live run-queue --write` file this machine does not remember; repeatable")
    parser.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    parser.add_argument("--offline", action="store_true", help="do not ask GitHub about the projects")
    parser.add_argument("--write", type=Path, metavar="FILE", help="also write the page to FILE")
    parser.add_argument("--json", action="store_true")


def _ask_github(roadmap: Path) -> dict:
    from datetime import timezone

    from bridgeforge.merge_train import subprocess_runner
    from bridgeforge.suite_health import SUITE, current_target, health
    from bridgeforge.targets import TargetError

    problem, target = None, None
    try:
        target = current_target()
    except TargetError as error:
        problem = str(error)
    return {**health(subprocess_runner, SUITE, roadmap, datetime.now(timezone.utc), target), "target_problem": problem}


def _left_behind(data: Path) -> list[str]:
    """What `machine-ready` finds, under "Needs a look"."""
    from bridgeforge.machine_ready import look

    found = look(paths.checkout_root(), data, machine_dir())
    unread = found.pop("unread")
    found.pop("now")  # the page says itself what runs
    return [*(f"{part}: {text}" for part, texts in found.items() for text in texts), *unread]


def run_cli(args: argparse.Namespace) -> int:
    if not args.hours > 0:
        print("--hours must be above 0")
        return 2
    queue = args.queue or paths.ops_dir()
    report = build(args.rig or queue / "_rig-0985a", queue, args.done or paths.done_dir(), machine_dir(), time.time() - args.hours * 3600,
                   named=args.queue_result, health=None if args.offline else lambda: _ask_github(args.roadmap), machine=lambda: _left_behind(queue.parent))
    page = render(report)
    if args.write:
        atomic_write_text(args.write, page)
    print(json.dumps(report, indent=2) if args.json else page, end="")
    return 1 if report["look"] or report["needs_owner"] else 0

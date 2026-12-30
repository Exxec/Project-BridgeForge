"""`recovery-rehearsal`: once a month, do what lost data or a killed night would ask for, and say how long it took (ROADMAP-3 118.2).

Three parts, each PASS, FAIL or NOT CHECKED:

- **snapshot**: every source of the newest `state-snapshot` must hold as many files as were recorded. Then Claude's memory folder, some archives of `Done/` and some working copies are
  restored into a new folder (`snapshot_restore`, every hash compared), and a workspace is made from each restored archive as `restore-from-done` would, which must hold the archive's very
  bytes. It takes those that never came back so far, or longest ago (`bridgeforge-state/recovery-rehearsal.json` remembers). An archive or working copy the snapshot lacks although it is
  older is a FAIL; a newer one, a folder that could not be opened then, or no memory folder is NOT CHECKED. It warns when the snapshot is on the data's own drive.
  Restoring everything (776,000 files on 2026-12-29) is `snapshot-restore-check SNAPSHOT --to FOLDER`.
- **queue**: a real `live run-queue` of small programs is killed in the middle of its second run, with everything it started, and the same command goes on. No finished run may start
  again, none may be missing, and the rig must be put back before the run that was cut off is played again. No game is started, and no mark or lock of this machine's real queues is touched.
- **drift**: what the locked dependencies would become today (`uv lock --upgrade --dry-run`, nothing is written), and how old the three measured lists of the tests are.

While a game or a live queue is at work it starts nothing (exit 3). It ends with what no program here can put back. Exit 1 with a FAIL, else 3 with anything NOT CHECKED, else 0; drift alone never fails.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psutil

from .agent_command import kill_tree, start_family
from .machine_ready import low_space
from .paths import checkout_root, data_root
from .progress import report
from .safeio import append_child_output, atomic_write_json, atomic_write_text, safe_rmtree
from .snapshot_restore import RestoreRefused, _completeness, _recorded_gone, _walk_snapshot, read_identity, restore_check
from .state_snapshot import CONFIG_RELATIVE, snapshot_sources

PASS, FAIL, NOT_CHECKED = "PASS", "FAIL", "NOT CHECKED"
MEMORY = "claude-memory"
MODS = 10  # of each kind: with 160 archives and 380 working copies all have been tried in about three years, the archives in half that
TRIED = Path("bridgeforge-state") / "recovery-rehearsal.json"
STAMP = "%Y%m%d-%H%M%S"
LISTS = {"doc_tests.json": "python tests/run_doc_readers.py --write", "module_timings.json": "tools/module-timings.py", "slow_tests.json": "a timed run of the suite"}
LIST_AGE_DAYS = 45  # measured once a month, and two weeks for a month that was missed
MANUAL = ("the game: install it and check with `target show` which build it is",
          "the game's licence key: the owner types it into the launcher; nothing here ever reads or keeps it",
          "the rig: `rig-create`, then its library mods, Fast Rendering and Prepatcher from their own pages",
          "the repositories: clone them, then `git config core.hooksPath tools/githooks` and the merge driver in each",
          "the sign-ins of `gh` and `claude`, and what is in ~/.claude beside the memory: rules, skills, settings",
          "what `state-snapshot` does not take: the workspaces' `original/` folders and everything beside `working/`, workspaces beginning with `_`, AGENTS.md and the untracked tools/*.ps1",
          "`bridgeforge-state/` itself: its files are counted here, never restored",
          "a live run of one restored mod: hashes do not show that a rig still plays it")
RUNS = ("FIRST", "CUT", "LAST")
EXPECTED = ["FIRST", "CUT", "BACK", "CUT", "BACK", "LAST"]  # what a queue cut off in CUT starts in all: it owes the rig first, then plays that run again
_UPDATE = re.compile(r"^(?:Update|Add|Remove) .+$", re.M)


def _part(name: str, state: str, seconds: float, lines: list[str], **more: object) -> dict[str, Any]:
    return {"part": name, "state": state, "seconds": round(seconds, 1), "lines": lines, **more}


def pick(names: list[str], count: int, tried: dict[str, str]) -> list[str]:
    """The `count` of `names` that were never rehearsed, or longest ago."""
    return sorted(names, key=lambda name: (tried.get(name, ""), name))[:count]


def read_tried(root: Path) -> dict[str, str]:
    """{part: the day it last came back whole}. Without a readable record every part counts as never tried."""
    try:
        parts = json.loads((root / TRIED).read_text(encoding="utf-8"))["parts"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}  # the record only orders the work: everything is tried anew
    return {name: day for name, day in parts.items() if isinstance(day, str)} if isinstance(parts, dict) else {}


def _restored_mods(target: Path, mods: list[str]) -> list[str]:
    """Problems of the workspaces made from the restored archives."""
    from .live.live_trust import shipped_hash
    from .workspace_tools import restore_from_done

    problems = []
    for mod in mods:
        if (target / "Done" / mod / "mod_info.json").is_file():  # a plain mod folder kept in Done/, not made by `archive`: it is the mod itself
            continue
        try:
            made = restore_from_done(target / "Done" / mod, target / "In operation again")
            shipped = target / "Done" / mod / made["shipped_folder"]
            if shipped_hash(Path(made["workspace"]) / "working") != shipped_hash(shipped):
                problems.append(f"Done/{mod}: the workspace made from it does not hold the archive's bytes")
        except (ValueError, OSError) as exc:
            problems.append(f"Done/{mod}: no workspace can be made from it: {exc}")
    return problems


@dataclass
class _Held:
    """What a snapshot holds, by names only; nothing is read or hashed for it."""

    archives: list[str]
    workings: list[str]
    empty: list[str]
    problems: list[str]
    unlisted: list[str]


def _look(identity: dict, name: str, current: Path) -> _Held:
    """Every file of the snapshot by name: how many each source has against how many were recorded, and which archives are more than a deleted rest."""
    gone = _recorded_gone(identity, name) or {}
    labels: list[str] = identity["source_labels"]
    files: dict[str, dict] = {}
    for label in labels:
        folder = current / label  # an empty source leaves no folder; one that should be there is found by its count
        names = (path.relative_to(folder).as_posix() for path in _walk_snapshot(current, label)) if folder.is_dir() else ()
        files[label] = {file: {} for file in names if file not in gone.get(label, ())}
    known = _completeness(identity, name, files, gone, False)
    problems = [*known["problems"], *([known["note"]] if known["status"] == "NOT_RECORDED" else [])]
    workings = [label for label in labels if label.startswith("In operation/")]
    archives = {file.split("/", 1)[0] for file in files.get("Done", {}) if "/" in file}
    return _Held(sorted(folder for folder in archives if not folder.startswith("_")), [label for label in workings if files[label]],
                 [label for label in workings if not files[label]], problems, [folder for folder in known["unlisted"] if isinstance(folder, str)])


def _named(names: list[str], most: int = 10) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _not_held(root: Path, held: _Held, taken: datetime) -> tuple[list[str], list[str]]:
    """(what is here and not in the snapshot though it was there before it, what is newer than the snapshot)."""
    done = root / "Done"
    here = {f"Done/{folder.name}": folder for folder in sorted(done.iterdir()) if folder.is_dir() and not folder.name.startswith("_") and any(folder.iterdir())} if done.is_dir() else {}
    here.update({label: folder for label, folder in snapshot_sources(root, Path.home()).items() if label.startswith("In operation/")})
    kept = {*(f"Done/{name}" for name in held.archives), *held.workings, *held.empty}
    seen = {label: folder.stat() for label, folder in here.items()}  # a copied folder keeps its old time of change, not of its making
    newer = {label for label, stat_ in seen.items() if datetime.fromtimestamp(max(stat_.st_mtime, stat_.st_ctime)) > taken}
    return sorted(set(here) - kept - newer), sorted(newer)


def rehearse_snapshot(snapshot: Path, target: Path, root: Path, *, mods: int = MODS, now: datetime, quiet: bool = False) -> dict[str, Any]:
    began = time.monotonic()
    tried = read_tried(root)
    try:
        identity, name = read_identity(snapshot)
        taken = datetime.strptime(str(identity["stamp"]), STAMP)
        held = _look(identity, name, snapshot / "current")
        archives = pick([f"Done/{mod}" for mod in held.archives], mods, tried)
        workings = pick(held.workings, mods, tried)
        memory = [MEMORY] if MEMORY in identity["source_labels"] else []
        if not archives:
            return _part("snapshot", FAIL, time.monotonic() - began, [f"{snapshot} holds no archive of Done/", *held.problems])
        parts = [*memory, *archives, *workings]
        restoring = time.monotonic()
        result = restore_check(snapshot, target, source_root=root if root.is_dir() else None, parts=parts, quiet=quiet)
        seconds = time.monotonic() - restoring
        lost, newer = _not_held(root, held, taken)
    except (RestoreRefused, OSError, ValueError) as exc:
        return _part("snapshot", FAIL, time.monotonic() - began, [str(exc)])
    problems = [*held.problems, *result["hashes"]["problems"], *result["completeness"]["problems"], *result["status_check"]["problems"],
                *_restored_mods(target, [part.removeprefix("Done/") for part in archives]), *([f"NOT IN THE SNAPSHOT though older than it: {_named(lost)}"] if lost else [])]
    files, whole = result["hashes"]["files"], sum((identity.get("files") or {}).values())
    unsure = [*([f"newer than the snapshot, so not in it as they are now: {_named(newer)} (`state-snapshot` takes them)"] if newer else []),
              *([] if memory else ["the snapshot holds no memory folder of Claude"]), *([] if workings else ["the snapshot holds no working copy"]),
              *([f"folders that could not be opened when it was taken, so what is in them is not kept: {_named(held.unlisted)}"] if held.unlisted else []),
              *([] if (root / "Done").is_dir() else ["there is no Done/ here, so what the snapshot may lack cannot be told"])]
    lines = [f"snapshot {identity['stamp']}, {(now - taken).days} day(s) old: {files} file(s) of {len(parts)} part(s) restored and compared in {seconds:.0f} s: {_named(parts, 30)}",
             f"by name, all of its {whole} files were looked for; a changed one is noticed only in what is restored"]
    if whole and files:
        lines.append(f"a rough guess from these: all of them would take {seconds / files * whole / 3600:.1f} hours")
    if root.is_dir() and snapshot.stat().st_dev == root.stat().st_dev:
        lines.append(f"WARNING: the snapshot is on the same drive as the data ({snapshot}): it helps against a wrong deletion, not against a lost drive")
    if held.empty:
        lines.append(f"empty in the snapshot, nothing to restore: {_named(held.empty)}")
    if not problems and (root / TRIED.parent).is_dir():
        tried = {**tried, **dict.fromkeys([*archives, *workings], now.date().isoformat())}
        atomic_write_json(root / TRIED, {"schema_version": 1, "parts": tried})
    of = [f"Done/{mod}" for mod in held.archives], held.workings
    lines.append("came back whole at least once so far: " + ", ".join(f"{sum(part in tried for part in kind)} of {len(kind)} {what}" for kind, what in zip(of, ("archives", "working copies"), strict=True)))
    return _part("snapshot", FAIL if problems else NOT_CHECKED if unsure else PASS, time.monotonic() - began, problems + unsure + lines, missing=lost, newer=newer)


# The queue under test runs in a process of its own: it is killed as a power cut would.
_QUEUE = """
import sys
from pathlib import Path
from bridgeforge.live import idle_gate, run_queue as at_work
from bridgeforge.live.run_queue import run_queue
at_work.low_space = lambda places: None  # asked before; how full the disk is, is not what is rehearsed
run_queue(Path(sys.argv[1]), Path(sys.argv[2]), quiet=True, gate=lambda: idle_gate.READY, running=lambda: False)
"""
_RUN = """
import os, sys, time
from pathlib import Path
folder, word = Path(sys.argv[1]), sys.argv[2]
log = os.open(folder / "started.txt", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
os.write(log, (word + "\\n").encode())
os.close(log)
if word == "CUT" and not (folder / "go-on").exists():
    time.sleep(120)
"""


def _below(pid: int) -> list[psutil.Process]:
    try:
        return psutil.Process(pid).children(recursive=True)
    except psutil.Error:
        return []  # it has just ended by itself


def _play(command: list[str], env: dict[str, str], log: Path, seconds: float, until: Callable[[], bool] = lambda: False) -> bool:
    """Start the queue and end it with all it started: when `until` says so, or after `seconds`. True when it ended by itself."""
    end = time.monotonic() + seconds
    with append_child_output(log) as said:
        queue, family = start_family(command, env=env, cwd=log.parent, stdout=said, stderr=said)
        try:
            while queue.poll() is None and time.monotonic() < end and not until():
                time.sleep(0.1)
            return queue.poll() is not None
        finally:
            if queue.poll() is None:
                below = _below(queue.pid)
                kill_tree(queue)
                for process in below:  # on Linux a run has a process group of its own, which outlives the queue's
                    with contextlib.suppress(psutil.Error):  # it has ended already
                        process.kill()
            family.end()


def _started(folder: Path) -> list[str]:
    log = folder / "started.txt"
    return log.read_text(encoding="utf-8").split() if log.is_file() else []


def judge_queue(before: list[str], after: list[str], result: dict[str, Any]) -> list[str]:
    """What is wrong with a queue cut off in its second run and carried on; `before` and `after`: what had started by then, in order."""
    problems = []
    if before != EXPECTED[:2]:
        problems.append(f"it was cut off at another place than planned: {' '.join(before) or 'nothing had started'}")
    if after != EXPECTED:
        problems.append(f"started: {' '.join(after)}; expected: {' '.join(EXPECTED)} (BACK puts the rig back)")
    ends = {row["id"]: row["result"] for row in result.get("runs", [])}
    problems += [f"no record of {run}" if run not in ends else f"{run} ended {ends[run]}" for run in RUNS if ends.get(run) != "PASSED"]
    if result.get("stopped") or result.get("not_played"):
        problems.append(f"the queue did not come to its end: {result.get('stopped') or ', '.join(result['not_played'])}")
    return problems


def rehearse_queue(folder: Path, *, patience: float = 60) -> dict[str, Any]:
    began = time.monotonic()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "rig" / "mods").mkdir(parents=True)
    script = folder / "run.py"
    atomic_write_text(script, _RUN)
    step: Callable[[str], list[str]] = lambda word: [sys.executable, str(script), str(folder), word]  # noqa: E731
    runs = [{"id": word, "command": step(word), "minutes": 3, **({"put_back": step("BACK")} if word == "CUT" else {})} for word in RUNS]
    plan, out = folder / "plan.json", folder / "queue.json"
    atomic_write_json(plan, {"rig": str(folder / "rig"), "runs": runs})
    state = str(folder / "state")
    env = {**os.environ, "LOCALAPPDATA": state, "XDG_STATE_HOME": state, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    command = [sys.executable, "-c", _QUEUE, str(plan), str(out)]
    _play(command, env, folder / "queue.log", patience, until=lambda: "CUT" in _started(folder))
    before = _started(folder)
    (folder / "go-on").touch()
    again = time.monotonic()
    if not _play(command, env, folder / "queue.log", patience * 2):
        return _part("queue", FAIL, time.monotonic() - began, [f"the queue that went on did not end in {patience * 2:.0f} s"])
    try:
        result = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _part("queue", FAIL, time.monotonic() - began, [f"the queue that went on left no result: {exc}"])
    problems = judge_queue(before, _started(folder), result)
    return _part("queue", FAIL if problems else PASS, time.monotonic() - began,
                 problems or [f"cut off in its second run of three; it went on in {time.monotonic() - again:.0f} s, put the rig back first and played nothing twice but that run"])


def rehearse_drift(checkout: Path, today: date) -> dict[str, Any]:
    began = time.monotonic()
    if not (checkout / "uv.lock").is_file():
        return _part("drift", NOT_CHECKED, 0.0, ["no checkout of BridgeForge here: a package has no locked dependencies to look at"])
    lines, state = [], PASS
    try:
        done = subprocess.run(["uv", "lock", "--upgrade", "--dry-run", "--python", sys.executable], timeout=300, cwd=checkout, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        said = f"{done.stdout}\n{done.stderr}"
        changes = _UPDATE.findall(said)
        if done.returncode:
            state = NOT_CHECKED
            lines.append(f"the dependencies could not be looked at: {next((line for line in said.splitlines() if line.startswith('error')), said.strip()[-300:] or 'uv said nothing')}")
        else:
            lines.append(f"{len(changes)} locked dependencies have moved on: {'; '.join(changes[:12])}" if changes else "the locked dependencies are the newest")
    except (OSError, subprocess.TimeoutExpired) as exc:
        state = NOT_CHECKED
        lines.append(f"the dependencies could not be looked at: {exc}")
    for name, renew in LISTS.items():
        try:
            age = (today - date.fromisoformat(json.loads((checkout / "tests" / name).read_text(encoding="utf-8"))["measured_on"])).days
            lines.append(f"tests/{name} was measured {age} day(s) ago" + (f": time for {renew}" if age > LIST_AGE_DAYS else ""))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            state = NOT_CHECKED
            lines.append(f"tests/{name} does not say when it was measured: {exc!r}")
    return _part("drift", state, time.monotonic() - began, lines)


def snapshot_folder(root: Path) -> Path | None:
    """Where this machine's snapshots go (`bridgeforge-state/snapshot.json`), or None without that file. A damaged one is a ValueError."""
    config = root / CONFIG_RELATIVE
    if not config.is_file():
        return None
    try:
        return Path(json.loads(config.read_text(encoding="utf-8"))["to"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{config} does not say where the snapshots are: {exc!r}") from exc


def _take_away(folder: Path) -> str | None:
    """Delete the rehearsal's own folder; why it is still there, when it is. A restored read-only file is made writable first: Windows deletes none."""
    try:
        for here, _dirs, names in os.walk(folder):
            for path in (Path(here) / name for name in names):
                if not path.is_symlink() and not os.access(path, os.W_OK):
                    path.chmod(stat.S_IWRITE | stat.S_IREAD)
        safe_rmtree(folder, [folder.parent])
    except OSError as exc:
        return f"{folder} could not be taken away, delete it by hand: {exc}"
    return None


def busy() -> str | None:
    """Why no rehearsal may start now: it copies whole mods on the drive a live run plays from."""
    from .live.idle_gate import game_running, queue_at_work

    return "a game is running" if game_running() else "a live run queue is at work" if queue_at_work() else None


def rehearse(root: Path, checkout: Path, snapshot: Path | None, *, mods: int = MODS, now: datetime | None = None, quiet: bool = False, work: Path | None = None) -> dict[str, Any]:
    """All three parts in a folder of their own, which is taken away again; `work`: where that folder is made (the snapshot's drive may have more room)."""
    now = now or datetime.now()
    today = now.date()
    folder = Path(tempfile.mkdtemp(prefix="bf-recovery-", dir=work)).resolve()
    rows: list[dict[str, Any]] = []
    left = None
    try:
        for number, name in enumerate(("snapshot", "queue", "drift"), 1):
            if name != "drift" and (full := low_space([folder])):
                row = _part(name, NOT_CHECKED, 0.0, [full])
            elif name == "snapshot":
                row = (rehearse_snapshot(snapshot, folder / "restored", root, mods=mods, now=now, quiet=quiet) if snapshot
                       else _part(name, NOT_CHECKED, 0.0, [f"no snapshot is kept on this machine ({CONFIG_RELATIVE.as_posix()}): name one with --snapshot"]))
            else:
                row = rehearse_queue(folder / "queue") if name == "queue" else rehearse_drift(checkout, today)
            rows.append(row)
            if not quiet:
                report(number, 3, name, row["state"], row["seconds"])
    finally:
        left = _take_away(folder)
    return {"schema_version": 1, "mode": "RECOVERY_REHEARSAL", "date": today.isoformat(), "root": str(root), "snapshot": str(snapshot) if snapshot else None, "parts": rows, "left_behind": left, "by_hand": list(MANUAL)}


def exit_code(result: dict[str, Any]) -> int:
    states = {row["state"] for row in result["parts"]}
    return 1 if FAIL in states else 3 if NOT_CHECKED in states or result["left_behind"] else 0


def render(result: dict[str, Any]) -> str:
    lines = [f"Recovery rehearsal of {result['date']}"]
    for row in result["parts"]:
        lines += [f"\n{row['part']}: {row['state']} ({row['seconds']:.0f} s)", *(f"  {line}" for line in row["lines"][:20])]
        if len(row["lines"]) > 20:
            lines.append(f"  and {len(row['lines']) - 20} more")
    if result["left_behind"]:
        lines.append(f"\n{result['left_behind']}")
    return "\n".join([*lines, "\nStill by hand after a loss:", *(f"  - {step}" for step in result["by_hand"])]) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("recovery-rehearsal", help="monthly: restore parts of the newest snapshot into a throwaway folder, cut off and resume a small run queue, and name dependency drift; exit 1: something could not be recovered, 3: something was not checked")
    command.add_argument("--snapshot", type=Path, help="the state-snapshot folder (default: the one bridgeforge-state/snapshot.json names)")
    command.add_argument("--mods", type=int, default=MODS, metavar="N", help=f"how many archives and how many working copies to restore, those longest not tried first (default {MODS})")
    command.add_argument("--work", type=Path, metavar="DIR", help="make the throwaway folder in DIR (default: the temp folder)")
    command.add_argument("--write", type=Path, metavar="FILE", help="keep the result as JSON")
    command.add_argument("--quiet", action="store_true", help="no progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    root = data_root()
    if args.mods < 1:
        print("bridgeforge: --mods must be at least 1.", file=sys.stderr)
        return 2
    if why := busy():
        print(f"bridgeforge: {why}: nothing was rehearsed, ask again later", file=sys.stderr)
        return 3
    try:
        result = rehearse(root, checkout_root(), args.snapshot or snapshot_folder(root), mods=args.mods, quiet=args.quiet, work=args.work)
        if args.write:
            atomic_write_json(args.write, result)
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    return exit_code(result)

"""`recovery-rehearsal`: once a month, do what a lost disk or a killed night would ask for, and say how long it took (ROADMAP-3 118.2).

Three parts, each PASS, FAIL or NOT CHECKED:

- **snapshot**: Claude's memory folder, some archives of `Done/` and some working copies are restored from the newest `state-snapshot` into a new folder
  (`snapshot_restore`, every hash compared), and a workspace is made from each restored archive as `restore-from-done` would, which must hold the archive's very bytes.
  Each month takes other mods. Restoring everything (776,000 files on 2026-12-29) is `snapshot-restore-check SNAPSHOT --to FOLDER`; this one says how long that would take at the pace it saw.
  It names the archives the snapshot does not hold yet: those would be gone.
- **queue**: a real `live run-queue` of small programs is killed in the middle of its second run, with everything it started, and the same command goes on. No finished run may start
  again, none may be missing, and the rig must be put back before the run that was cut off is played again. No game is started, and no mark or lock of this machine's real queues is touched.
- **drift**: what the locked dependencies would become today (`uv lock --upgrade --dry-run`, nothing is written), and how old the measured lists of the tests are.

It ends with what no program here can put back. Exit 1 with a FAIL, else 3 with anything NOT CHECKED, else 0; drift alone never fails.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from .agent_command import kill_tree, start_family
from .paths import checkout_root, data_root
from .progress import report
from .safeio import atomic_write_json, safe_rmtree
from .snapshot_restore import RestoreRefused, read_identity, restore_check
from .state_snapshot import CONFIG_RELATIVE

PASS, FAIL, NOT_CHECKED = "PASS", "FAIL", "NOT CHECKED"
MEMORY = "claude-memory"
MODS = 3
LIST_AGE_DAYS = 45  # measured once a month, and two weeks for a month that was missed
MANUAL = ("the game: install it and check with `target show` which build it is",
          "the game's licence key: the owner types it into the launcher; nothing here ever reads or keeps it",
          "the rig: `rig-create`, then its library mods, Fast Rendering and Prepatcher from their own pages",
          "the repositories: clone them, then `git config core.hooksPath tools/githooks` and the merge driver in each",
          "the sign-ins of `gh` and `claude`",
          "a live run of one restored mod: hashes do not show that a rig still plays it")
RUNS = ("FIRST", "CUT", "LAST")
EXPECTED = ["FIRST", "CUT", "BACK", "CUT", "BACK", "LAST"]  # what a queue cut off in CUT starts in all: it owes the rig first, then plays that run again
_UPDATE = re.compile(r"^(?:Update|Add|Remove) .+$", re.M)


def _part(name: str, state: str, seconds: float, lines: list[str], **more: object) -> dict[str, Any]:
    return {"part": name, "state": state, "seconds": round(seconds, 1), "lines": lines, **more}


def pick(names: list[str], count: int, month: int) -> list[str]:
    """`count` of `names`, others each month, all of them in turn."""
    if len(names) <= count:
        return names
    return [names[(month * count + index) % len(names)] for index in range(count)]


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


def rehearse_snapshot(snapshot: Path, target: Path, root: Path, *, mods: int = MODS, month: int, quiet: bool = False) -> dict[str, Any]:
    began = time.monotonic()
    try:
        identity, _name = read_identity(snapshot)
        current = snapshot / "current"
        archives = sorted(folder.name for folder in (current / "Done").iterdir() if folder.is_dir() and not folder.name.startswith("_")) if (current / "Done").is_dir() else []
        here = {folder.name for folder in (root / "Done").iterdir() if folder.is_dir() and not folder.name.startswith("_")} if (root / "Done").is_dir() else set()
        gone = {Path(name).parts[0] for name in (identity.get("gone") or {}).get("Done", []) if len(Path(name).parts) > 1} - here
        chosen = pick([name for name in archives if name not in gone], mods, month)
        workings = pick([label for label in identity["source_labels"] if label.startswith("In operation/")], mods, month)
        parts = [*([MEMORY] if MEMORY in identity["source_labels"] else []), *(f"Done/{name}" for name in chosen), *workings]
        if not chosen:
            return _part("snapshot", FAIL, time.monotonic() - began, [f"{snapshot} holds no archive of Done/"])
        result = restore_check(snapshot, target, source_root=root if root.is_dir() else None, parts=parts, quiet=quiet)
    except (RestoreRefused, OSError) as exc:
        return _part("snapshot", FAIL, time.monotonic() - began, [str(exc)])
    seconds = time.monotonic() - began
    problems = [*result["hashes"]["problems"], *result["completeness"]["problems"], *result["status_check"]["problems"], *_restored_mods(target, chosen)]
    files, whole = result["hashes"]["files"], sum((identity.get("files") or {}).values())
    lines = [f"snapshot {identity['stamp']}: {files} file(s) of {len(parts)} part(s) restored and compared in {seconds:.0f} s: {', '.join(parts)}"]
    if whole and files:
        lines.append(f"at this pace all {whole} files would take about {seconds / files * whole / 3600:.1f} hours")
    if missing := sorted(here - set(archives)):
        lines.append(f"NOT IN THE SNAPSHOT, so lost with this disk: {', '.join(missing[:10])}{f' and {len(missing) - 10} more' if len(missing) > 10 else ''} (`state-snapshot` takes them)")
    return _part("snapshot", FAIL if problems else PASS, time.monotonic() - began, lines + problems, missing_archives=missing)


# The queue under test runs in a process of its own: it is killed as a power cut would.
_QUEUE = """
import sys
from pathlib import Path
from bridgeforge.live import idle_gate
from bridgeforge.live.run_queue import run_queue
run_queue(Path(sys.argv[1]), Path(sys.argv[2]), quiet=True, gate=lambda: idle_gate.READY, running=lambda: False)
"""
_RUN = """
import sys, time
from pathlib import Path
folder, word = Path(sys.argv[1]), sys.argv[2]
with open(folder / "started.txt", "a", encoding="utf-8") as log:
    log.write(word + "\\n")
if word == "CUT" and not (folder / "go-on").exists():
    time.sleep(120)
"""


def _play(command: list[str], env: dict[str, str], log: Path, seconds: float, until: Callable[[], bool] = lambda: False) -> bool:
    """Start the queue and end it with all it started: when `until` says so, or after `seconds`. True when it ended by itself."""
    end = time.monotonic() + seconds
    with open(log, "ab") as said:
        queue, family = start_family(command, env=env, stdout=said, stderr=said)
        try:
            while queue.poll() is None and time.monotonic() < end and not until():
                time.sleep(0.1)
            return queue.poll() is not None
        finally:
            if queue.poll() is None:
                kill_tree(queue)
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
    script.write_text(_RUN, encoding="utf-8")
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
            lines.append(f"the dependencies could not be looked at: {(said.strip().splitlines() or ['uv said nothing'])[0]}")
        else:
            lines.append(f"{len(changes)} locked dependencies have moved on: {'; '.join(changes[:12])}" if changes else "the locked dependencies are the newest")
    except (OSError, subprocess.TimeoutExpired) as exc:
        state = NOT_CHECKED
        lines.append(f"the dependencies could not be looked at: {exc}")
    try:
        measured = date.fromisoformat(json.loads((checkout / "tests" / "doc_tests.json").read_text(encoding="utf-8"))["measured_on"])
        age = (today - measured).days
        lines.append(f"the tests that read documents were last looked for {age} day(s) ago" + (": run `python tests/run_doc_readers.py --write`" if age > LIST_AGE_DAYS else ""))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        state = NOT_CHECKED
        lines.append(f"tests/doc_tests.json does not say when it was measured: {exc!r}")
    return _part("drift", state, time.monotonic() - began, lines)


def snapshot_folder(root: Path) -> Path | None:
    """Where this machine's snapshots go (`bridgeforge-state/snapshot.json`)."""
    try:
        return Path(json.loads((root / CONFIG_RELATIVE).read_text(encoding="utf-8"))["to"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rehearse(root: Path, checkout: Path, snapshot: Path | None, *, mods: int = MODS, today: date | None = None, quiet: bool = False, work: Path | None = None) -> dict[str, Any]:
    """All three parts in a folder of their own, which is taken away again; `work`: where that folder is made (the snapshot's drive may have more room)."""
    today = today or date.today()
    folder = Path(tempfile.mkdtemp(prefix="bf-recovery-", dir=work)).resolve()
    rows = []
    try:
        for number, name in enumerate(("snapshot", "queue", "drift"), 1):
            if name == "snapshot":
                row = (rehearse_snapshot(snapshot, folder / "restored", root, mods=mods, month=today.year * 12 + today.month, quiet=quiet) if snapshot
                       else _part(name, NOT_CHECKED, 0.0, [f"no snapshot is kept on this machine ({CONFIG_RELATIVE.as_posix()}): name one with --snapshot"]))
            else:
                row = rehearse_queue(folder / "queue") if name == "queue" else rehearse_drift(checkout, today)
            rows.append(row)
            if not quiet:
                report(number, 3, name, row["state"], row["seconds"])
    finally:
        safe_rmtree(folder, [folder.parent])
    return {"schema_version": 1, "mode": "RECOVERY_REHEARSAL", "date": today.isoformat(), "root": str(root), "snapshot": str(snapshot) if snapshot else None, "parts": rows, "by_hand": list(MANUAL)}


def exit_code(result: dict[str, Any]) -> int:
    states = {row["state"] for row in result["parts"]}
    return 1 if FAIL in states else 3 if NOT_CHECKED in states else 0


def render(result: dict[str, Any]) -> str:
    lines = [f"Recovery rehearsal of {result['date']}"]
    for row in result["parts"]:
        lines += [f"\n{row['part']}: {row['state']} ({row['seconds']:.0f} s)", *(f"  {line}" for line in row["lines"][:20])]
        if len(row["lines"]) > 20:
            lines.append(f"  and {len(row['lines']) - 20} more")
    return "\n".join([*lines, "\nStill by hand after a loss:", *(f"  - {step}" for step in result["by_hand"])]) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("recovery-rehearsal", help="monthly: restore parts of the newest snapshot into a throwaway folder, cut off and resume a small run queue, and name dependency drift; exit 1: something could not be recovered, 3: something was not checked")
    command.add_argument("--snapshot", type=Path, help="the state-snapshot folder (default: the one bridgeforge-state/snapshot.json names)")
    command.add_argument("--mods", type=int, default=MODS, metavar="N", help=f"archives and working copies to restore, others each month (default {MODS})")
    command.add_argument("--work", type=Path, metavar="DIR", help="make the throwaway folder in DIR (default: the temp folder)")
    command.add_argument("--write", type=Path, metavar="FILE", help="keep the result as JSON")
    command.add_argument("--quiet", action="store_true", help="no progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    root = data_root()
    if args.mods < 1:
        print("bridgeforge: --mods must be at least 1.", file=sys.stderr)
        return 2
    try:
        result = rehearse(root, checkout_root(), args.snapshot or snapshot_folder(root), mods=args.mods, quiet=args.quiet, work=args.work)
        if args.write:
            atomic_write_json(args.write, result)
    except OSError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    return exit_code(result)

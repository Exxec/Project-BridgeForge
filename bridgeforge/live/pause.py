"""Live testing paused, enforced in code (ROADMAP-3 98.16).

The owner paused live testing at about 20:05 on 2026-11-26, but an idle gate already running in the background kept polling
Test1 and launched RC9NC-LIVE4 at 22:03, once the desktop went idle. A pause that lives only in a session's notes cannot stop
a loop that is already running. So `bridgeforge live pause` writes a flag on the machine, and every place that starts a game
refuses while it is set: `live_run.running_game` (the live, save-reload and duel runs, and the gene boots, which run as
`probe-group live`), `boot_test.run_boot_test` (smoke runs and java-matrix) and `runtime-smoke --execute`. `live resume`
removes it. `live-queue` stops at a refused group, and java-matrix keeps a refused variant out of its ledger.

The flag belongs to the machine that runs the game (Test1): pause there. It sits in the user's local application data
(`%LOCALAPPDATA%\\BridgeForge` on Windows), not in a checkout or data root: the first version kept it in `state_dir()`, so a
worktree or a run with another `BRIDGEFORGE_DATA_ROOT` read a different flag and started the game (review, 2026-11-27). A flag
that cannot be read still counts as paused.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from bridgeforge.safeio import atomic_write_json

PAUSE_FILE_NAME = "live-paused.json"
# The test suite points this at a temporary path (tests/support.py), so a paused machine's real flag cannot fail the tests
# that start a fake game.
PAUSE_FILE_ENV = "BRIDGEFORGE_LIVE_PAUSE_FILE"


def machine_dir() -> Path:
    """The user's BridgeForge folder outside every checkout: %LOCALAPPDATA%\\BridgeForge, else $XDG_STATE_HOME/bridgeforge or
    ~/.local/state/bridgeforge. The game, the desktop tasks and SSH all run as the same user, so they all read one flag."""
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "BridgeForge"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local" / "state") / "bridgeforge"


def pause_file(state: Path | None = None) -> Path:
    if state is not None:
        return Path(state) / PAUSE_FILE_NAME
    override = os.environ.get(PAUSE_FILE_ENV, "").strip()
    return Path(override) if override else machine_dir() / PAUSE_FILE_NAME


def pause(reason: str, *, state: Path | None = None, now: datetime | None = None) -> dict:
    """Set the flag; a second pause replaces the reason."""
    record = {"paused_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "reason": reason.strip() or "(no reason given)"}
    path = pause_file(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, record, indent=2)
    return record


def resume(*, state: Path | None = None) -> bool:
    """Clear the flag; whether one was set."""
    path = pause_file(state)
    if not path.exists():
        return False
    path.unlink()
    return True


def paused(*, state: Path | None = None) -> dict | None:
    """The pause record, or None when live testing is not paused. An unreadable flag still pauses."""
    path = pause_file(state)
    try:
        path.stat()  # not exists(): that reads a denied or failing check as "no flag" (review)
    except FileNotFoundError:
        return None
    except OSError:
        return {"paused_at": None, "reason": f"{path.name} cannot be checked"}
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"paused_at": None, "reason": f"{path.name} exists but cannot be read"}
    return record if isinstance(record, dict) else {"paused_at": None, "reason": f"{path.name} holds no record"}


def refusal(*, state: Path | None = None) -> str | None:
    """The refusal text for a game start while paused, else None."""
    record = paused(state=state)
    if record is None:
        return None
    since = f" since {record.get('paused_at')}" if record.get("paused_at") else ""
    return (f"live testing is paused{since}: {record.get('reason')}. Nothing was started; "
            "`bridgeforge live resume` lifts it, on the owner's word.")


def add_parser(subcommands) -> None:
    live = subcommands.add_parser("live", help="pause or resume live testing on this machine: while paused, no live, save-reload, "
                                               "duel, smoke, gene boot or java-matrix run starts (ROADMAP-3 98.16)")
    actions = live.add_subparsers(dest="live_action", required=True)
    stop = actions.add_parser("pause", help="set the pause flag in the user's local application data (every checkout reads it)")
    stop.add_argument("--reason", default="", help="why, in the owner's words")
    actions.add_parser("resume", help="clear the pause flag")
    actions.add_parser("status", help="say whether live testing is paused")
    hours = actions.add_parser("free-hours", help="the hours in which a run needs a minute without input, not ten (local time; ROADMAP-3 129.3)")
    hours.add_argument("hours", nargs="?", metavar="HH:MM-HH:MM|off", help="set them, or take them away; without it: show them")
    hold = actions.add_parser("hold", help="keep every waiting run waiting, for example while something is archived; `hold off` ends it")
    hold.add_argument("state", nargs="?", choices=("on", "off"), default="on")
    actions.add_parser("go-now", help="15 seconds without input are enough until somebody touches the computer (on the owner's word)")
    wait = actions.add_parser("wait", help="wait until nobody uses this computer: exit 0 when a run may start, 3 when not in time, 4 when paused")
    wait.add_argument("--checks", type=int, default=12, metavar="N", help="how many times --every it waits at most (default 12)")
    wait.add_argument("--every", type=float, default=300, metavar="SECONDS", help="at most this long between two looks (default 300)")
    queue = actions.add_parser("run-queue", help="play live runs of any kind one after another, each behind the idle gate: exit 0 when all passed (ROADMAP-3 128.3)")
    queue.add_argument("plan", type=Path, help="JSON: {\"rig\": folder, \"runs\": [{\"id\", \"command\": [words], \"minutes\", \"after\": [ids], \"put_back\": [words], \"when_passed\": [words]}]}")
    queue.add_argument("--write", type=Path, required=True, metavar="FILE", help="the summary; each run's output goes beside it as <FILE>.<id>.log")
    queue.add_argument("--record", action="store_true", help="also run `when_passed` (record, archive) after a pass; only on the owner's word")
    queue.add_argument("--checks", type=int, default=12, metavar="N", help="looks at the computer before each run (default 12)")
    queue.add_argument("--every", type=float, default=300, metavar="SECONDS", help="at most this long between two looks (default 300)")
    queue.add_argument("--quiet", action="store_true", help="no progress lines")
    queue.add_argument("--dry-run", action="store_true", help="start nothing: say what each run would do, which files are missing, what would stop the queue, and what fits into the free hours; exit 1 when "
                       "something is wrong (ROADMAP-3 110.7)")


def _free_hours(hours: str | None) -> int:
    from bridgeforge.live.idle_gate import read_hours, write_hours

    if hours is not None:
        try:
            write_hours(None if hours.lower() == "off" else hours)
        except ValueError as exc:
            print(f"bridgeforge: {exc}", file=sys.stderr)
            return 2
    window, problem = read_hours()
    print(problem or (f"Free hours: {window[0]:%H:%M} to {window[1]:%H:%M}, local time" if window else "No free hours: a run always waits ten minutes."))
    return 1 if problem else 0


def _run_queue(args: argparse.Namespace) -> int:
    from bridgeforge.live.idle_gate import wait
    from bridgeforge.live.run_queue import run_queue

    def say(line: str) -> None:
        if not args.quiet:
            print(line, file=sys.stderr, flush=True)

    try:
        if args.dry_run:
            from bridgeforge.live.queue_preview import exit_code, preview, render

            seen = preview(args.plan, args.write, record=args.record)
            print(render(seen), end="")
            return exit_code(seen)
        result = run_queue(args.plan, args.write, record=args.record, quiet=args.quiet, gate=lambda: wait(args.checks, args.every, say=say, queued=lambda: False))
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {args.plan}: {exc}", file=sys.stderr)
        return 2
    for row in result["runs"]:
        steps = "".join(f"; {key.replace('_', ' ')}: {row[key]}" for key in ("put_back", "when_passed") if key in row)
        print(f"{row['result']:12} {row['id']}: {row['detail']}{steps}")
    if result["stopped"]:
        print(f"Stopped: {result['stopped']}. Not played: {', '.join(result['not_played']) or 'nothing'}. The same command goes on from here.")
    return 1 if result["stopped"] or result["attention"] else 0


def run_cli(args: argparse.Namespace) -> int:
    if args.live_action == "pause":
        record = pause(args.reason)
        print(f"Live testing paused at {record['paused_at']}: {record['reason']}")
    elif args.live_action == "resume":
        print("Live testing resumed." if resume() else "Live testing was not paused.")
    elif args.live_action == "free-hours":
        return _free_hours(args.hours)
    elif args.live_action == "run-queue":
        return _run_queue(args)
    elif args.live_action in ("hold", "go-now"):
        from bridgeforge.live.idle_gate import HOLD_NAME, SKIP_NAME, set_marker
        holds = args.live_action == "hold"
        set_marker(HOLD_NAME if holds else SKIP_NAME, not holds or args.state == "on")
        print(("Waiting runs are held." if args.state == "on" else "No longer held.") if holds else "Runs may start after 15 quiet seconds.")
    elif args.live_action == "wait":
        from bridgeforge.live.idle_gate import wait
        return wait(args.checks, args.every, say=lambda line: print(line, flush=True))
    else:
        held = paused()
        # `is not None`: a flag holding `{}` still pauses (refusal() refuses it), so status must say so too (review)
        print(f"PAUSED since {held.get('paused_at')}: {held.get('reason')}" if held is not None else "not paused")
    return 0


def refuse_start(rig: Path | str) -> Path:
    """The rig's resolved path; GameRefused when live testing is paused, this is no rig, or its game is open. Asked before anything is
    written into the rig, also by a run that installs a test mod first (106.3)."""
    from bridgeforge.boot_test import _is_link, _running_java_under
    from bridgeforge.launch import GameRefused

    paused = refusal()  # before anything is written or started (98.16)
    if paused:
        raise GameRefused(paused)
    rig = Path(rig).expanduser().resolve()
    if not _is_link(rig / "starsector-core"):
        raise GameRefused(f"{rig / 'starsector-core'} is not a junction/symlink; refusing to run in a shared install")
    if _running_java_under(rig):
        raise GameRefused("java is already running under the rig; close it first")
    return rig

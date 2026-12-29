"""`probe-group followup --run`: play the battles 109.1 planned, one after another, until each open item was seen or a limit is reached (ROADMAP-3 109.2).

The rig must still hold what the first run started with: the same staged files, enabled mods, launcher and probe config. Only the battle part of
the config changes for an attempt, and the config is put back at the end, whatever happens. Each attempt is a live run of its own, `<TESTID>-F1`,
`-F2` and so on, with its own manifest, log and config copy, and none is ever written over. After each one the binding is checked again and its
log judged; an item seen in any attempt stays seen.

It stops at the first of these:

- SEEN: nothing a battle could show is left;
- CRASH: the log or a dialog holds a Fatal, or the game's Java crashed: that is a finding, not a reason to try again;
- RUN_FAILED: the run ended in another way (stuck, or a person used the machine), to be looked at before another start;
- UNBOUND: the workspace or the rig changed, so the log would be about other files;
- REPEATED: every planned battle was already played by an earlier call (one that was is skipped);
- TIME, ATTEMPTS: the budget is used up.

What is still open goes to a person: `<rig>/logs/<TESTID>.followup.json` holds every attempt, the items left with the reason, and the logs to read.
Nothing here records or archives a run.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from bridgeforge.safeio import atomic_write_bytes, atomic_write_json

from .battle_followup import ATTEMPTS, BATTLE_KEYS, DONE, followup, not_the_run, plan
from .fix_coverage import FixCoverageError

SEEN, CRASH, RUN_FAILED, UNBOUND, REPEATED, TIME, ATTEMPTS_USED = "SEEN", "CRASH", "RUN_FAILED", "UNBOUND", "REPEATED", "TIME", "ATTEMPTS"
MINUTES = 45.0
Launch = Callable[[str], Any]  # test id -> a LiveResult


def report_path(rig: Path, test_id: str) -> Path:
    return Path(rig) / "logs" / f"{test_id}.followup.json"


def _earlier(rig: Path, test_id: str) -> list[dict]:
    """The attempts an earlier call kept. A report that cannot be read stops the command: writing a new one would lose them."""
    path = report_path(rig, test_id)
    if not path.is_file():
        return []
    try:
        attempts = json.loads(path.read_text(encoding="utf-8"))["attempts"]
        return [dict(row) for row in attempts if isinstance(row["fingerprint"], str) and isinstance(row["seen"], list)]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FixCoverageError(f"{path} cannot be read ({exc}); move it aside to start again") from exc


def _crashed(result: Any, log: Path) -> str | None:
    """Why this run counts as a crash, or None."""
    from bridgeforge.log_triage import triage_log

    if getattr(result, "jvm_crash", None):
        return "the game's Java crashed"
    if not log.is_file():
        return None
    fatal: Any = triage_log(log)["fatal"]
    return f"{len(fatal)} Fatal line(s), the first: {str(fatal[0].get('message') or '')[:200]}" if fatal else None


def _free_id(rig: Path, test_id: str, number: int) -> tuple[str, int]:
    """The next attempt's id: one no file in the rig's logs carries yet."""
    while any((Path(rig) / "logs").glob(f"{test_id}-F{number}.*")):
        number += 1
    return f"{test_id}-F{number}", number


def _judge(workspace: Path, rig: Path, attempt_id: str, config: dict) -> tuple[list[list[str]], str | None]:
    """The items this attempt showed, and why its log cannot be used (then none)."""
    from bridgeforge import run_manifest

    manifest = run_manifest.read_manifest(rig, attempt_id)
    if changed := not_the_run(workspace, manifest):
        return [], changed
    if drift := run_manifest.staged_drift(rig, manifest):
        return [], "; ".join(drift[:3])
    text = (Path(rig) / "logs" / f"{attempt_id}.stdout.log").read_text(encoding="utf-8", errors="replace")
    return [[target["kind"], target["id"]] for target in plan(workspace, text, config, attempts=1)["targets"] if target["state"] == DONE], None


def _play(workspace: Path, rig: Path, attempt_id: str, battle: dict, config: dict, launch: Launch) -> dict:
    """One attempt: write its config, play it, judge it. The row it leaves names its own stop reason, or none."""
    from bridgeforge.run_manifest import CONFIG_RELATIVE

    config = {**config, **{key: battle[key] for key in BATTLE_KEYS}}
    atomic_write_bytes(Path(rig) / CONFIG_RELATIVE, json.dumps(config, ensure_ascii=False).encode("utf-8"))
    row = {"test_id": attempt_id, "seed": battle["seed"], "fingerprint": battle["fingerprint"], "seen": [], "stop": None, "why": None}
    result = launch(attempt_id)
    row["verdict"] = result.verdict
    log = Path(rig) / "logs" / f"{attempt_id}.stdout.log"
    if crash := _crashed(result, log):
        return {**row, "stop": CRASH, "why": crash}
    if result.verdict != "LIVE_DONE":
        return {**row, "stop": RUN_FAILED, "why": f"{result.verdict} at {result.stage}: {result.detail}"}
    seen, unbound = _judge(workspace, rig, attempt_id, config)
    return {**row, "seen": seen, "stop": UNBOUND if unbound else None, "why": unbound}


def _left(first: dict, attempts: list[dict]) -> list[dict]:
    seen = {tuple(item) for row in attempts for item in row["seen"]}
    return [target for target in first["targets"] if target["needs"] and (target["kind"], target["id"]) not in seen]


def _checked_config(rig: Path, test_id: str) -> tuple[bytes, dict]:
    """The rig's probe config, once the rig is known to hold what the first run started with."""
    from bridgeforge import run_manifest

    if drift := run_manifest.staged_drift(rig, run_manifest.read_manifest(rig, test_id)):
        raise FixCoverageError(f"the rig no longer holds what {test_id} ran with ({'; '.join(drift[:3])}); install that group again first")
    original = (Path(rig) / run_manifest.CONFIG_RELATIVE).read_bytes()
    return original, json.loads(original.decode("utf-8"))


def retry(workspace: Path, rig: Path, test_id: str, launch: Launch, *, seed: int = 1, attempts: int = ATTEMPTS, minutes: float = MINUTES,
          clock: Callable[[], float] = time.monotonic, said: Callable[[str], None] = lambda _line: None) -> dict:
    """Play the plan's battles within the limits; the report, which is also kept beside the logs."""
    from bridgeforge.run_manifest import CONFIG_RELATIVE

    workspace, rig = Path(workspace).expanduser().resolve(), Path(rig).expanduser().resolve()
    if not 0 < minutes < float("inf"):
        raise FixCoverageError("the time budget must be a number of minutes above 0")
    first = followup(workspace, rig, test_id, seed=seed, attempts=attempts)
    played = _earlier(rig, test_id)
    # An earlier call's evidence counts only while the workspace is the one it was about: `followup` just checked that for the first run.
    open_now = _left(first, played)
    stop, why, started, number = (SEEN if not open_now else None), None, clock(), 1
    if stop is None:
        original, config = _checked_config(rig, test_id)
        try:
            new = [battle for battle in first["attempts"] if battle["fingerprint"] not in {row["fingerprint"] for row in played}]
            if not new:
                stop, why = REPEATED, "these battles were already played; more --attempts plan longer ones, another --seed other company where the mod has enough ships"
            for battle in new:
                if (used := (clock() - started) / 60) >= minutes:
                    stop, why = TIME, f"{used:.0f} of {minutes:.0f} minutes used"
                    break
                attempt_id, number = _free_id(rig, test_id, number)
                said(f"{attempt_id}: seed {battle['seed']}, {battle['combat_seconds']:.0f} s, for {', '.join(t['id'] for t in open_now[:4])}")
                played = [*played, _play(workspace, rig, attempt_id, battle, config, launch)]
                open_now = _left(first, played)
                _keep(rig, first, played, open_now, None, None)  # an interrupted call keeps what it played
                stop, why = (played[-1]["stop"], played[-1]["why"]) if played[-1]["stop"] else (SEEN, None) if not open_now else (None, None)
                if stop:
                    break
        finally:
            atomic_write_bytes(rig / CONFIG_RELATIVE, original)
    return _keep(rig, first, played, open_now, stop or ATTEMPTS_USED, why)


def _keep(rig: Path, first: dict, played: list[dict], left: list[dict], stop: str | None, why: str | None) -> dict:
    """Write the report. `person` is the review packet: what is still open, and what no battle could show."""
    logs = [f"{row['test_id']}.stdout.log" for row in played]
    person = [{"item": f"{target['kind']} {target['id']}", "why": f"still not seen ({', '.join(target['needs'])}) after {len(played)} battle(s)"} for target in left]
    report = {"schema_version": 1, "mode": "BATTLE_RETRY", "workspace": first["workspace"], "test_id": first["test_id"], "log_sha256": first["log_sha256"],
              "stop": stop, "why": why, "attempts": played, "left": left, "person": [*person, *first["human"]], "logs": logs}
    atomic_write_json(report_path(rig, first["test_id"]), report)
    return report


def report_lines(report: dict) -> list[str]:
    lines = [f"{report['workspace']} after {report['test_id']}: {report['stop']}{': ' + report['why'] if report['why'] else ''}"]
    for row in report["attempts"]:
        lines.append(f"  {row['test_id']}: {row['verdict']}, seed {row['seed']}, seen {', '.join(ident for _kind, ident in row['seen']) or 'nothing'}{'; ' + row['stop'] if row['stop'] else ''}")
    return [*lines, *(f"  person {row['item']}: {row['why']}" for row in report["person"])]


__all__ = ["report_lines", "report_path", "retry"]

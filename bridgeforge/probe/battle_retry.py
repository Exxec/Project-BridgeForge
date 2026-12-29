"""`probe-group followup --run`: play the battles 109.1 planned, one after another, until each open item was seen or a limit is reached (ROADMAP-3 109.2).

The rig must still hold what the first run started with: the same files, enabled mods, game core, launcher and probe config, and the files must be the
working copy's. Only the battle part of the config changes for an attempt, and the config is put back after each one. An attempt is a live run of its own,
`<TESTID>-F1`, `-F2` and so on, with its own manifest, log and config copy, and none is ever written over. Its log counts only when it is about the same
files as the first run; an item seen in any attempt stays seen.

It stops at the first of these:

- SEEN: nothing a battle could show is left;
- CRASH: the log or a dialog holds a Fatal, or the game's Java crashed: that is a finding. It stays the answer until these files change;
- RUN_FAILED: the run ended in another way (stuck, or a person used the machine), to be looked at before another start; its battle may be played again;
- UNBOUND: the workspace or the rig changed, so the log is about other files;
- REPEATED: every planned battle was already played and judged by an earlier call (one that was is skipped);
- TIME, ATTEMPTS: the budget is used up.

What is still open goes to a person, and so does a change whose user was seen in use although the log cannot show the change itself (an inner class, a
class a weapon names). `<rig>/logs/<TESTID>.<workspace>.followup.json` holds every attempt, those items with the reason, and the logs to read.
Nothing here records or archives a run.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from bridgeforge.live.rig_config import give_back_config, lend_config
from bridgeforge.safeio import atomic_write_json

from .battle_followup import ATTEMPTS, BATTLE_KEYS, DONE, followup, not_staged, not_the_run, plan
from .fix_coverage import FixCoverageError, _mod_id

SEEN, CRASH, RUN_FAILED, UNBOUND, REPEATED, TIME, ATTEMPTS_USED = "SEEN", "CRASH", "RUN_FAILED", "UNBOUND", "REPEATED", "TIME", "ATTEMPTS"
MINUTES = 45.0
NOT_FINISHED = "NOT_FINISHED"  # the verdict of a row whose battle nobody judged: written before the start, replaced after the end
ROW = {"test_id": str, "fingerprint": str, "seen": list, "shown": list, "verdict": str}
Launch = Callable[[str, str | None], Any]  # test id, launcher -> a LiveResult


def report_path(rig: Path, test_id: str, workspace: str) -> Path:
    return Path(rig) / "logs" / f"{test_id}.{workspace}.followup.json"


def _earlier(rig: Path, first: dict) -> list[dict]:
    """The attempts an earlier call kept. A report that cannot be read, or is about another log, stops the command: writing a new one would lose it."""
    path = report_path(rig, first["test_id"], first["workspace"])
    if not path.is_file():
        return []
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        attempts = report["attempts"]
        if any(not isinstance(row[key], kind) for row in attempts for key, kind in ROW.items()):
            raise ValueError("an attempt in it is not one of this command's")
        if (report["workspace"], report["log_sha256"]) != (first["workspace"], first["log_sha256"]):
            raise ValueError("it is about another run")
        return [_settled(rig, row) for row in attempts]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FixCoverageError(f"{path} cannot be used ({exc}); move it aside to start again") from exc


def _settled(rig: Path, row: dict) -> dict:
    """A row whose battle ended in an error of this command, with the crash its log may still show."""
    if row["verdict"] != NOT_FINISHED or not (crash := _crashed(Path(rig) / "logs" / f"{row['test_id']}.stdout.log")):
        return row
    return {**row, "stop": CRASH, "why": crash}


def _crashed(log: Path, result: Any = None) -> str | None:
    """Why this run counts as a crash, or None."""
    from bridgeforge.log_triage import triage_log

    if getattr(result, "jvm_crash", None):
        return "the game's Java crashed"
    if not log.is_file():
        return None
    fatal: Any = triage_log(log)["fatal"]
    return f"{len(fatal)} Fatal line(s), the first: {str(fatal[0].get('message') or '')[:200]}" if fatal else None


def _ready(rig: Path) -> None:
    """Refuse before anything is written while the rig is not free: the probe reads its config again when a mission starts, so another run would
    fight this one's battle. The launch asks the same questions, but later."""
    from bridgeforge import run_manifest
    from bridgeforge.boot_test import _running_java_under
    from bridgeforge.live.pause import refusal

    if paused := refusal():
        raise FixCoverageError(paused)
    run_manifest.refuse_if_owned(rig, "a follow-up battle")
    if _running_java_under(rig):
        raise FixCoverageError("java is already running under the rig; close it first")


def _free_id(rig: Path, test_id: str, number: int) -> tuple[str, int]:
    """The next attempt's id: one no file in the rig's logs carries yet."""
    while any((Path(rig) / "logs").glob(f"{test_id}-F{number}.*")):
        number += 1
    return f"{test_id}-F{number}", number


def _other_files(workspace: Path, rig: Path, manifest: dict, first: dict) -> str | None:
    """Why this run was not about the first run's files, or None."""
    from bridgeforge import run_manifest

    mod_id = _mod_id(Path(workspace) / "working")
    if changed := not_the_run(workspace, manifest) or not_staged(workspace, rig, manifest):
        return changed
    if manifest["targets"][mod_id]["candidate_sha256"] != first["targets"][mod_id]["candidate_sha256"]:
        return "the working copy is not the one of the first run"
    if manifest.get("rig_core") != first.get("rig_core") or manifest["runtime"].get("launcher_files") != first["runtime"].get("launcher_files"):
        return "the game core or the launcher is not the first run's"
    return "; ".join(run_manifest.staged_drift(rig, manifest)[:3]) or None


def _started(attempt_id: str, battle: dict) -> dict:
    return {"test_id": attempt_id, "seed": battle["seed"], "fingerprint": battle["fingerprint"], "seen": [], "shown": [], "verdict": NOT_FINISHED,
            "stop": RUN_FAILED, "why": "the battle was started and nothing judged it; look at its log"}


def _play(workspace: Path, rig: Path, attempt_id: str, battle: dict, config: bytes, first: dict, launch: Launch) -> dict:
    """One attempt: put its battle in the config, play it, judge it, put the config back. The row it leaves names its own stop reason, or none."""
    from bridgeforge.run_manifest import read_manifest, run_inputs

    own = {**json.loads(config.decode("utf-8")), **{key: battle[key] for key in BATTLE_KEYS}}
    row, log, battle_config = _started(attempt_id, battle), Path(rig) / "logs" / f"{attempt_id}.stdout.log", json.dumps(own, ensure_ascii=False).encode("utf-8")
    try:
        lend_config(rig, battle_config)
        result = launch(attempt_id, next(iter(first["runtime"].get("launcher_files") or {}), None))
        row |= {"verdict": result.verdict, "stop": None, "why": None}
        if crash := _crashed(log, result):
            return {**row, "stop": CRASH, "why": crash}
        if result.verdict != "LIVE_DONE":
            return {**row, "stop": RUN_FAILED, "why": f"{result.verdict} at {result.stage}: {result.detail}"}
        if other := _other_files(workspace, rig, read_manifest(rig, attempt_id), first):
            return {**row, "stop": UNBOUND, "why": other}
        if run_inputs(rig, attempt_id)["config"] != battle_config:
            return {**row, "stop": UNBOUND, "why": "it was played with another probe config than this battle's"}
        found = plan(workspace, log.read_text(encoding="utf-8", errors="replace"), own, attempts=1)
        return {**row, "seen": [[target["kind"], target["id"]] for target in found["targets"] if target["state"] == DONE], "shown": [item["item"] for item in found["items"] if item["shown"]]}
    finally:
        give_back_config(rig)


def _left(first: dict, attempts: list[dict]) -> list[dict]:
    seen = {tuple(item) for row in attempts for item in row["seen"]}
    return [target for target in first["targets"] if target["needs"] and (target["kind"], target["id"]) not in seen]


def _only_its_user(first: dict, attempts: list[dict], left: list[dict]) -> list[dict]:
    """The changes no log showed although all that runs them was seen: a person has to say whether they worked."""
    open_now = {(target["kind"], target["id"]) for target in left}
    shown = {name for row in attempts for name in row["shown"]}
    seen = {(target["kind"], target["id"]) for target in first["targets"] if target["state"] == DONE} | {tuple(pair) for row in attempts for pair in row["seen"]}

    def why(item: dict) -> str:
        if all(tuple(pair) in seen for pair in item["reach"]):
            return "what runs it was seen in use, but no log shows this change itself"
        return "no battle can show all that runs it"

    return [{"item": item["item"], "why": f"{why(item)}: {item['why']}"} for item in first["items"]
            if item["reach"] and not item["shown"] and item["item"] not in shown and not any(tuple(pair) in open_now for pair in item["reach"])]


def _own_config(rig: Path, test_id: str, manifest: dict) -> bytes:
    """The rig's probe config, once the rig is known to hold what the first run started with. A killed call's battle is taken out first."""
    from bridgeforge import run_manifest

    give_back_config(rig)
    if drift := run_manifest.staged_drift(rig, manifest):
        raise FixCoverageError(f"the rig no longer holds what {test_id} ran with ({'; '.join(drift[:3])}); install that group again first")
    if str((Path(rig) / "starsector-core").resolve()) != manifest.get("rig_core"):
        raise FixCoverageError(f"the rig's game core is not the one {test_id} ran on; play the usual run on it first")
    return (Path(rig) / run_manifest.CONFIG_RELATIVE).read_bytes()


def _answer(played: list[dict], left: list[dict]) -> tuple[str | None, str | None]:
    """What the attempts so far settle: a crash of these files first, then that nothing is left."""
    crash = next((row for row in played if row["stop"] == CRASH), None)
    if crash:
        return CRASH, f"{crash['test_id']}: {crash['why']}"
    return (SEEN, None) if not left else (None, None)


def retry(workspace: Path, rig: Path, test_id: str, launch: Launch, *, seed: int = 1, attempts: int = ATTEMPTS, minutes: float = MINUTES,
          clock: Callable[[], float] = time.monotonic, said: Callable[[str], None] = lambda _line: None) -> dict:
    """Play the plan's battles within the limits; the report, which is also kept beside the logs."""
    from bridgeforge import run_manifest

    workspace, rig = Path(workspace).expanduser().resolve(), Path(rig).expanduser().resolve()
    if not 0 < minutes < float("inf"):
        raise FixCoverageError("the time budget must be a number of minutes above 0")
    first = followup(workspace, rig, test_id, seed=seed, attempts=attempts)  # refuses a run of other files than the workspace's
    if crash := _crashed(rig / "logs" / f"{test_id}.stdout.log"):
        raise FixCoverageError(f"{test_id} itself crashed ({crash}); that comes first")
    manifest = run_manifest.read_manifest(rig, test_id)
    played, started, number = _earlier(rig, first), clock(), 1
    left = _left(first, played)
    stop, why = _answer(played, left)
    if stop:
        return _keep(rig, first, played, left, stop, why)
    judged = {row["fingerprint"] for row in played if row["stop"] is None}
    battles = [battle for battle in first["attempts"] if battle["fingerprint"] not in judged]
    if not battles:
        return _keep(rig, first, played, left, REPEATED, "these battles were already played; more --attempts plan longer ones, another --seed other company where the mod has enough ships")
    _ready(rig)
    config = _own_config(rig, test_id, manifest)
    for battle in battles:
        if (used := (clock() - started) / 60) >= minutes:
            return _keep(rig, first, played, left, TIME, f"{used:.0f} of {minutes:.0f} minutes used")
        _ready(rig)
        attempt_id, number = _free_id(rig, test_id, number)
        said(f"{attempt_id}: seed {battle['seed']}, {battle['combat_seconds']:.0f} s, for {', '.join(target['id'] for target in left[:4])}")
        _keep(rig, first, [*played, _started(attempt_id, battle)], left, None, None)  # before the start: an error or a kill must not hide a crash
        row = _play(workspace, rig, attempt_id, battle, config, manifest, launch)
        played = [*played, row]
        left = _left(first, played)
        stop, why = _answer(played, left)
        report = _keep(rig, first, played, left, stop or row["stop"], why if stop else row["why"])  # after each one: an interrupted call keeps what it played
        if report["stop"]:
            return report
    return _keep(rig, first, played, left, ATTEMPTS_USED, None)


def _keep(rig: Path, first: dict, played: list[dict], left: list[dict], stop: str | None, why: str | None) -> dict:
    """Write the report. `person` is the review packet: what is still open, what only its user showed, and what no battle could show."""
    judged = sum(row["stop"] is None for row in played)
    person = [{"item": f"{target['kind']} {target['id']}", "why": f"still not seen ({', '.join(target['needs'])}) after {judged} battle(s)"} for target in left]
    named = {row["item"] for row in first["human"]}
    person += [*first["human"], *(row for row in _only_its_user(first, played, left) if row["item"] not in named)]
    report = {"schema_version": 1, "mode": "BATTLE_RETRY", "workspace": first["workspace"], "test_id": first["test_id"], "log_sha256": first["log_sha256"],
              "stop": stop, "why": why, "attempts": played, "left": left, "person": person, "logs": [f"{row['test_id']}.stdout.log" for row in played]}
    atomic_write_json(report_path(rig, first["test_id"], first["workspace"]), report)
    return report


def report_lines(report: dict) -> list[str]:
    lines = [f"{report['workspace']} after {report['test_id']}: {report['stop']}{': ' + report['why'] if report['why'] else ''}"]
    for row in report["attempts"]:
        lines.append(f"  {row['test_id']}: {row['verdict']}, seed {row['seed']}, seen {', '.join(ident for _kind, ident in row['seen']) or 'nothing'}{'; ' + row['stop'] if row['stop'] else ''}")
    return [*lines, *(f"  person {row['item']}: {row['why']}" for row in report["person"])]


__all__ = ["report_lines", "report_path", "retry"]

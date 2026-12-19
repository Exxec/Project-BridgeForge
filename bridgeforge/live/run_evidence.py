"""The evidence a live run carries after its game is stopped (split out of live_run.py for ROADMAP-3 100.10 and 100.12).

`with_evidence` adds Prepatcher's account of the launch (98.18), who had the desktop (98.13), the launch's JVM crash (100.12,
`jvm_crash`) and, for a run the harness drove, whether a person used the machine during it (100.10, `interruption`): input the
harness did not send makes the verdict LIVE_INTERRUPTED. live_run re-exports it; the live and save-reload runs use it.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # live_run imports this module, so LiveResult is only named for the type checker
    from bridgeforge.live.live_run import LiveResult

NOTHING_STARTED = ("refused", "LAUNCH_NO_PROCESS")  # stages at which no game process ran: nothing to summarise


def with_evidence(result: LiveResult, rig: Path, since, launcher: Path | None = None, judge_input: bool = True) -> LiveResult:
    """`result` with Prepatcher's summary of the launch that began at `since` (98.18) and who had the desktop (98.13). A run that
    started no game gets neither, and a summary that fails is UNREADABLE: the evidence never costs the run its result (review,
    2026-11-27).

    100.10: with `judge_input` (every run the harness drives; not --interactive, where the operator's input is the run), input the
    harness did not send makes the verdict LIVE_INTERRUPTED, whatever it was, with the old verdict kept in the detail.
    100.12: a JVM crash of this launch (jvm_crash.find) is kept, and a run that did not pass names it in its detail."""
    from .input_recorder import summary as desktop_summary
    from .prepatcher_log import safe_summary

    if result.stage in NOTHING_STARTED:
        return result
    result.prepatcher = safe_summary(rig, since, launcher)
    if result.log:
        crashed(result, rig, since)
        result.desktop = desktop_summary(Path(f"{result.log}.input.csv"))
        if judge_input:
            interrupted(result)
    return result


def crashed(result: LiveResult, rig: Path, since) -> bool:
    """Keep this launch's JVM crash in `result` and, for a run that did not pass, name its problematic frame and top Java frame
    in the detail (100.12). A lookup that fails leaves the result as it was."""
    from .jvm_crash import describe, find

    test_id = Path(result.log or "").name.split(".stdout.log")[0]
    try:
        found = find(rig, test_id, since) if test_id else None
    except Exception:  # evidence only (as with_evidence's summaries)
        return False
    if found is None:
        return False
    result.jvm_crash = found
    if result.verdict != "LIVE_DONE":
        result.detail = "; ".join(part for part in (result.detail, describe(found)) if part)
    return True


def interrupted(result: LiveResult) -> bool:
    """Make `result` LIVE_INTERRUPTED when its input record holds enough input the harness did not send (100.10). A judge that
    fails leaves the verdict as it was: the evidence never costs the run its result."""
    from . import interruption

    if not result.log or result.verdict == interruption.VERDICT:
        return False
    try:
        found = interruption.judge(Path(f"{result.log}.input.csv"), result.actions)
    except Exception:  # evidence only (as with_evidence's summaries)
        return False
    if found is None:
        return False
    result.interruption = found
    result.detail = interruption.detail(found, result.verdict, result.stage, result.detail)
    result.verdict = interruption.VERDICT
    return True

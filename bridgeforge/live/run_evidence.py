"""The evidence a live run carries after its game is stopped (split out of live_run.py for ROADMAP-3 100.10).

`with_evidence` adds Prepatcher's account of the launch (98.18), who had the desktop (98.13) and, for a run the harness drove, whether a person used the machine during it (100.10, `interruption`): input the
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
    harness did not send makes the verdict LIVE_INTERRUPTED, whatever it was, with the old verdict kept in the detail."""
    from .input_recorder import summary as desktop_summary
    from .prepatcher_log import safe_summary

    if result.stage in NOTHING_STARTED:
        return result
    result.prepatcher = safe_summary(rig, since, launcher)
    if result.log:
        result.desktop = desktop_summary(Path(f"{result.log}.input.csv"))
        if judge_input:
            interrupted(result)
    return result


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

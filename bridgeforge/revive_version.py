"""Revive's game-version helpers: the version a mod was made for, its reference core, and the target build stamp.

Split from revive.py (at its line cap) for ROADMAP-3 item 100.11."""
from __future__ import annotations

import re
from pathlib import Path

from .mod_files import read_mod_info

STAMP_FINDING = "mod-info-game-version-inexact"


def _declared_game_version(workspace: Path) -> str | None:
    """mod_info gameVersion as the author shipped it: original/ first (working/ may already be bumped), then working/. A pack's
    member is found by the working copy's id: the first folder in original/ may be another mod, made for another build (106.3)."""
    from .live.live_trust import comparison_root

    own = comparison_root(workspace)  # None when no member of a pack has the id: a sibling's version says nothing about this mod
    for folder in [*([own] if own else []), workspace / "working"]:
        if isinstance(version := (read_mod_info(folder) or {}).get("gameVersion"), str):
            return version
    return None


def _resolve_reference_core(workspace: Path, vanilla_core: Path) -> Path | None:
    """The installed core the mod was made for, from its declared gameVersion, among the installs beside the target core
    (CLAUDE.md: reference installs sit beside RC8 under Fractal Softworks/). ROADMAP-3 item 92.17."""
    from .game_version import reference_core_for

    install_root = Path(vanilla_core).resolve().parent.parent
    return reference_core_for(_declared_game_version(workspace), [install_root], exclude=Path(vanilla_core))


def _working_game_version(working: Path) -> str | None:
    value = (read_mod_info(working) or {}).get("gameVersion")
    return value if isinstance(value, str) else None


def _rc_number(version: str) -> int:
    """'0.98.5a-RC9' -> 9; a version without a release candidate -> 0."""
    match = re.search(r"-RC(\d+)$", version.strip(), flags=re.I)
    return int(match.group(1)) if match else 0


_EXACT_TARGET = re.compile(r"\d+(?:\.\d+)*a?(?:-RC\d+)?", re.I)  # 0.98x and 0.98.5a-RCx are wildcards too


def wildcard_target_refusal(finding_id: str, target: str | None) -> str | None:
    """Why revive must not run the gameVersion fixer with this target, or None (ROADMAP-3 item 100.14).

    `revive --target 0.98.x` wrote the literal "0.98.x" into mod_info gameVersion: the check raises the finding against
    another series (it normalises the wildcard to 0.98a for its own comparison only) and revive handed the fixer the raw
    target. A wildcard names no build, so the declared version stays as the author wrote it and the finding stays open."""
    return wildcard_target(target) if finding_id == STAMP_FINDING else None


def wildcard_target(target: str | None) -> str | None:
    """Why this target must not be written as a mod's gameVersion, or None for an exact build."""
    if not target or _EXACT_TARGET.fullmatch(target.strip()):
        return None
    return (f"target '{target}' is a wildcard or no version at all, not a game version: gameVersion is left as declared. Rerun with an exact "
            "build (--target 0.98.5a-RC10, `plan --target-starsector 0.98.5a-RC10`, or --vanilla-core @target so revive reads it from the core) to write it.")


def stamp_pending(build_stamp: dict | None) -> bool:
    """A stamp not written leaves the revival short of its target label: revive is not UNATTENDED_DONE (review of 100.11)."""
    return build_stamp is not None and bool(build_stamp) and build_stamp["state"] != "APPLIED"


def stamp_target_build(working: Path, target: str, *, approved: set[str], apply: bool) -> tuple[dict | None, dict | None]:
    """Write the target's exact build over another release candidate of the same base version (ROADMAP-3 item 100.11).

    `mod-info-game-version-inexact` passes 0.98.5a-RC9 on 0.98.5a-RC10 (the launcher matches on the base version, RC8-64),
    so its fixer never ran and Wide Horizons 1.5.1e stayed RC9 after `revive --apply` against the RC10 core (2026-12-17).
    The same fixer, under the same approval, now writes the target build as the revival's label, as `retarget` does.
    Only for an exact build (`0.98.5a-RC10`, never the generic `0.98.x`) and only when working/ says another version with
    the same base; a different base is the finding's own path. Returns (applied entry or None, report or None)."""
    from bridgeforge.scan.scan_common import GAME_VERSION_RC_PATTERN

    from .fixers import FixerError, apply_fix, compute_fix
    from .game_version import base_version

    declared = _working_game_version(working)
    if not target or not GAME_VERSION_RC_PATTERN.match(target) or not declared or declared == target:
        return None, None
    if base_version(declared) != base_version(target) or _rc_number(declared) > _rc_number(target):
        return None, None  # another base is the finding's own path; a newer RC than the target is never lowered
    report = {"from": declared, "to": target}
    try:
        plan = compute_fix(working, STAMP_FINDING, {"target_game_version": target})
    except FixerError as exc:
        return None, {**report, "state": "FIXER_REFUSED", "reason": str(exc)}
    if STAMP_FINDING not in approved:
        return None, {**report, "state": "AWAITING_APPROVAL"}
    if not apply:
        return None, {**report, "state": "READY_NOT_APPLIED"}
    apply_fix(plan)
    return {"finding": STAMP_FINDING, "files": ["mod_info.json"], "why": "approved (target build stamp, 100.11)"}, {**report, "state": "APPLIED"}


def _reference_comparison(working: Path, vanilla_core: Path | None, reference_core: Path | None) -> dict | None:
    """Over-budget variants on the core the mod was made for vs the target: the difference is what the new build's costs
    pushed over (the only trims the 2026-09-27 ruling allows). It settled the six-mod batch (42 authored, 0 regressions) but
    took a hand-written script (ROADMAP-3 item 92.23, 2026-11-16)."""
    if vanilla_core is None or reference_core is None:
        return None
    from .models import ScanResult, TargetProfile
    from bridgeforge.scan.scanner import _scan_variant_validity

    over = {}
    for label, core in (("reference", Path(reference_core)), ("target", Path(vanilla_core))):
        found = ScanResult(input_path=working, target=TargetProfile())
        _scan_variant_validity(working, found, core)
        over[label] = {f.file for f in found.findings if f.id == "variant-op-over-budget"}
    return {"variant-op-over-budget": {"reference": len(over["reference"]), "target": len(over["target"]),
                                       "regressions": sorted(over["target"] - over["reference"])}}

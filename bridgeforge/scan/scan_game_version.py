"""The mod_info.json gameVersion check and the version helpers it shares (split from scan_libraries.py, 99.3)."""
from __future__ import annotations

import re

from ..models import ScanResult
from .scan_common import GAME_VERSION_RC_PATTERN


def _base_game_version(version: str) -> str:
    """'0.98a-RC8' -> '0.98a'. Another RC of the same base version is no mismatch at all; another base of the same major
    (0.98a on 0.98.5a) draws only a launcher warning (RC8-64)."""
    return re.sub(r"-RC\d+$", "", version.strip(), flags=re.I).lower()


def _game_major(version: str) -> str:
    """The launcher's major version, split as RC9's `ModManager$VersionInfo.setFromString` does (on `.`, `a-RC` and `a`;
    the first two parts, RC8-64): '0.98.5a-RC9' -> '0.98', '0.97a-RC11' -> '0.97', '0.9.1a' -> '0.9'."""
    parts = re.split(r"\.|a-RC|a", version.strip(), flags=re.I)
    return ".".join(parts[:2])


def _version_series(version: str) -> str:
    """'0.98a-RC8' -> '0.98', '0.9.1a' -> '0.9.1', '0.98.x' -> '0.98'."""
    base = _base_game_version(version)
    return re.sub(r"(?:\.x|[a-z]+)$", "", base)


def _scan_mod_info_game_version(result: ScanResult) -> None:
    target_version = result.target.starsector
    declared = result.declared_starsector
    if not target_version or not declared or declared == target_version:
        return
    # A generic target ('0.98.x', the default) used to skip this check entirely, so the 2026-09-14 batch
    # of 0.53a-0.9.1a mods never heard that the launcher would untick every one of them.
    if not GAME_VERSION_RC_PATTERN.match(target_version):
        if not re.fullmatch(r"\d+(?:\.\d+)*\.x", target_version.strip()) or _version_series(declared) == _version_series(target_version):
            return
        target_version = f"{_version_series(target_version)}a"
    # The launcher matches on the BASE version: mods declaring 0.98a-RC5 / 0.98a-RC7 loaded and ran
    # all week in an RC8 rig (LazyLib, LunaLib, Console Commands, MagicLib), so an older RC is fine.
    if _base_game_version(declared) == _base_game_version(target_version):
        return
    # RC8-64 (live, 2026-12-07): only a different MAJOR is refused by the launcher; a same-major mismatch is a warning.
    evidence = [f"declared:{declared}", f"target:{target_version}"]
    if _game_major(declared) != _game_major(target_version):
        result.add(
            id="mod-info-game-version-inexact",
            category="metadata",
            severity="high",
            classification="REVIEW",
            confidence="DETERMINISTIC",
            explanation=f"mod_info.json gameVersion ('{declared}') targets a different major game version than the configured target ({target_version}). The launcher shows 'this mod requires a different version of the game', will not tick the mod and drops it from the enabled list (RC8-64); only a direct start loads it.",
            file="mod_info.json",
            evidence=[*evidence, "major:differs"],
        )
        return
    result.add(
        id="mod-info-game-version-inexact",
        category="metadata",
        severity="low",
        classification="REVIEW",
        confidence="DETERMINISTIC",
        explanation=f"mod_info.json gameVersion ('{declared}') names another version of the same major game version as the configured target ({target_version}). The launcher only warns that the mod 'might run with this one' and keeps it enabled (RC8-64); writing the target version is a label for the revival.",
        file="mod_info.json",
        evidence=[*evidence, "major:same"],
    )

"""Which launcher a live command starts when none is named (ROADMAP-3 93.42; owner 2026-11-17: Fast Rendering and Prepatcher
"with each live test")."""
from __future__ import annotations

from pathlib import Path

DIRECT_BAT = "run-j25-direct.bat"
FRPP_BAT = "run-j25-frpp.bat"  # Fast Rendering + Prepatcher, written by `rig-create-test --fast-rendering`
PREPATCHER_ID = "starsector_prepatcher"


def launcher_for(rig: Path, named: str | None = None) -> str:
    """`named` when given; else the rig's Fast Rendering + Prepatcher launcher when the rig has one and enables Prepatcher (its
    agent lives in that mod's folder); else the plain Java 25 one."""
    from bridgeforge.log_triage import _enabled_mod_ids

    if named:
        return named
    rig = Path(rig)
    both = (rig / FRPP_BAT).is_file() and PREPATCHER_ID in (_enabled_mod_ids(rig / "mods") or set())
    return FRPP_BAT if both else DIRECT_BAT


def enable_for(rig: Path, named: str | None, requested: list[str] | None = None) -> list[str]:
    """What an unattended pass (`live-queue`, `regress`) enables besides each group: `requested`, and Prepatcher when the pass
    will start the Fast Rendering + Prepatcher launcher, or no launcher is named and the rig has both. An install enables
    only what it is told, so without this the default launcher would never be chosen there (review of 93.42)."""
    from bridgeforge.probe.probe_group import also_enable_ids, rig_mod_ids

    rig, wanted = Path(rig), list(requested or [])
    if named not in (None, FRPP_BAT) or not (rig / FRPP_BAT).is_file() or PREPATCHER_ID in also_enable_ids(wanted):
        return wanted
    return [*wanted, PREPATCHER_ID] if PREPATCHER_ID in rig_mod_ids(rig / "mods") else wanted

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

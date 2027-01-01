"""The fleet members a mod's missions name, for the probe to look up (moved out of probe_config, ROADMAP-3 106.3)."""
from __future__ import annotations

from pathlib import Path

from bridgeforge.scan.scan_mission_classes import listed_missions, mission_of
from bridgeforge.scan.scan_mission_variants import mission_members


def _startable(mod_root: Path, vanilla_core: Path | None) -> set[str] | None:
    """The missions a player can start; None when the mod has no list of its own (any mission may then be one of the game's). The game's list
    counts too: a mod may replace one of the game's missions."""
    listed = listed_missions(mod_root)
    return None if listed is None else listed | ((listed_missions(Path(vanilla_core)) or set()) if vanilla_core is not None else set())


def mission_fleet_refs(mod_root: Path, vanilla_core: Path | None = None) -> dict[str, list[str]]:
    """Every fleet member the mod's missions name, by kind (ROADMAP 46c): the probe resolves each. Ironclads'
    missions named 21 variants no Ironclads version ever shipped (2026-10-04), which content_variants (the variants the
    mod defines) cannot see. A mission nobody can start is left out: what it names is never loaded.

    So is a member named only behind a test for a mod, and a member of a mission that is only in a jar and asks which mods are enabled: it may
    name another mod's ships behind that test, which the class file does not tell. The scanner's `mission-variant-not-defined` says so, the
    probe would fail it."""
    found: dict[str, set[str]] = {"SHIP": set(), "FIGHTER_WING": set()}
    startable = _startable(mod_root, vanilla_core)
    for member in mission_members(mod_root):
        if member.guarded or (member.from_jar and member.tests_mods) or (startable is not None and mission_of(member.file) not in startable):
            continue
        found[member.type].add(member.name)
    return {"ship": sorted(found["SHIP"]), "wing": sorted(found["FIGHTER_WING"])}

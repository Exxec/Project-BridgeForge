"""The fleet members a mod's missions name, for the probe to look up (moved out of probe_config, ROADMAP-3 106.3)."""
from __future__ import annotations

from pathlib import Path

from bridgeforge.scan.scan_common import MISSION_FLEET_REFERENCE_PATTERN
from bridgeforge.scan.scan_dependencies import always_enabled_ids
from bridgeforge.scan.scan_javatext import _blank_java_comments, _blank_mod_guarded_blocks
from bridgeforge.scan.scan_mission_classes import compiled_mission_members, listed_missions, mission_of


def mission_fleet_refs(mod_root: Path) -> dict[str, list[str]]:
    """Every fleet member the mod's missions name, by kind (ROADMAP 46c): the probe resolves each. Ironclads'
    missions named 21 variants no Ironclads version ever shipped (2026-10-04), which content_variants (the variants the
    mod defines) cannot see."""
    ships: set[str] = set()
    wings: set[str] = set()
    enabled = always_enabled_ids(mod_root)
    sources = sorted((mod_root / "data" / "missions").glob("*/MissionDefinition.java")) if (mod_root / "data" / "missions").is_dir() else []
    for source in sources:
        try:
            text = _blank_mod_guarded_blocks(_blank_java_comments(source.read_text(encoding="utf-8", errors="replace")), enabled)
        except OSError:
            continue
        for fleet_id, member_type in MISSION_FLEET_REFERENCE_PATTERN.findall(text):
            (wings if member_type == "FIGHTER_WING" else ships).add(fleet_id)
    # A mission that is only in a jar. One that asks which mods are enabled may name another mod's ships behind that test, which
    # the class file does not tell: the scanner's `mission-variant-not-defined` says so, the probe would fail it.
    listed = listed_missions(mod_root)
    for file, name, tests_mods in compiled_mission_members(mod_root):
        if not tests_mods and (listed is None or mission_of(file) in listed):
            (wings if name.endswith("_wing") else ships).add(name)
    return {"ship": sorted(ships), "wing": sorted(wings)}

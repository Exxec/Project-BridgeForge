"""93.30: the loadouts only a mod's own code puts into the game, for extra battles of the probe.

The probe fights every hull once, with one variant. A hidden faction's fleet built by code (Navarchy of Tania's Blood Trail:
`createEmptyFleet`, then `addFleetMember("tania_blood_stork_main_Death_Special")`) uses other variants of those hulls, which no faction and
no battle of the probe ever showed. Over 358 archived mods this finds 65 such variants in 13 (2026-12-25).

A variant counts when a class or loose script that builds fleet members names it as a string constant. A name put together at run time is
not seen, and neither is one a class reads from a data file.
"""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.probe.probe_sections import variant_index

# What a class that puts ships of its own choosing into the game calls or sets.
BUILDERS = ("addFleetMember", "createEmptyFleet", "createFleetMember", "flagshipVariantId", "spawnShipOrWing")
_QUOTED = re.compile(r'"([^"\\\r\n]+)"')


def _class_strings(mod_root: Path) -> set[str]:
    """The string constants of the classes that build fleet members, in the jars mod_info.json loads. A jar or class that cannot be read is
    the scanner's finding; the plan goes on with the others."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.scan.scanner import _loaded_mod_jars
    from bridgeforge.translation_formats import _class_string_constants

    found: set[str] = set()
    for _, _, data in iter_class_files_in_jars(_loaded_mod_jars(mod_root)):
        if any(name.encode("ascii") in data for name in BUILDERS):
            found |= set(_class_string_constants(data).values())
    return found


def code_loadouts(mod_root: Path, fleet: dict[str, str]) -> dict[str, str]:
    """{variant id: hull id} of the mod's own variants its fleet-building code names and the plan does not deploy. `fleet` is the plan,
    {hull: variant}; a variant of a hull outside it (a fighter, a module) has no fleet slot to fill."""
    root = Path(mod_root)
    named = _class_strings(root)
    for source in sorted((root / "data").rglob("*.java")) if (root / "data").is_dir() else []:
        text = source.read_text(encoding="utf-8", errors="replace")
        if any(name in text for name in BUILDERS):
            named |= set(_QUOTED.findall(text))
    hull_of, _ = variant_index(root)
    planned = set(fleet.values())
    return {variant: hull_of[variant] for variant in sorted(named) if variant in hull_of and hull_of[variant] in fleet and variant not in planned}


__all__ = ["BUILDERS", "code_loadouts"]

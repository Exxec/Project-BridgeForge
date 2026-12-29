"""93.30: the loadouts a mod's own code names for its fleets and the probe's plan does not deploy, for extra battles.

The probe fights every hull once, with one variant. A hidden faction's fleet built by code (Navarchy of Tania's Blood Trail:
`createEmptyFleet`, then `addFleetMember("tania_blood_stork_main_Death_Special")`) uses other variants, some of them of vanilla's hulls, and
no battle of the probe ever showed those. Many are in a faction's or the ship roles' lists too; what counts here is that none has fought.

A variant counts when a class or loose script that builds fleets names it as a string constant. Not seen: a name put together at run time,
one read from a data file, and one named in a class that leaves the building to another.
"""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.probe.probe_sections import variant_index
from bridgeforge.scan.scan_spec_files import spec_files

# What a class that puts ships of its own choosing into the game calls or sets; the last two are MagicLib's fleet builder.
BUILDERS = ("addFleetMember", "createEmptyFleet", "createFleetMember", "flagshipVariantId", "spawnShipOrWing", "setFlagshipVariant", "setSupportFleet")
_QUOTED = re.compile(r'"((?:[^"\\\r\n]|\\.)*)"')


def _class_strings(mod_root: Path) -> set[str]:
    """The string constants of the classes that build fleets, in the jars mod_info.json loads. A jar or class that cannot be read is the
    scanner's finding; the plan goes on with the others."""
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.scan.scanner import _loaded_mod_jars
    from bridgeforge.translation_formats import _class_string_constants

    if (read_mod_info(mod_root) or {}).get("jars") == []:  # said to have none: a jar lying there is not loaded
        return set()
    found: set[str] = set()
    for _, _, data in iter_class_files_in_jars(_loaded_mod_jars(mod_root)):
        if any(name.encode("ascii") in data for name in BUILDERS):
            try:
                found |= set(_class_string_constants(data).values())
            except (KeyError, IndexError, ValueError):  # an odd constant pool costs this class's names only (review)
                continue
    return found


def _script_strings(mod_root: Path) -> set[str]:
    """The quoted strings of loose scripts that build fleets, comments left out."""
    from bridgeforge.scan.scanner import _blank_java_comments

    found: set[str] = set()
    data = mod_root / "data"
    for source in sorted(data.rglob("*.java")) if data.is_dir() else []:
        text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        if any(name in text for name in BUILDERS):
            found |= set(_QUOTED.findall(text))
    return found


def _own_hulls(mod_root: Path) -> set[str]:
    """Every hull id the mod's data defines, fighters, modules and skins too."""
    from bridgeforge.probe.probe_config import _csv_ids
    from bridgeforge.scan.scanner import _load_lenient_json_file

    hulls = mod_root / "data" / "hulls"
    skins = [_load_lenient_json_file(path) for path in spec_files(mod_root, ".skin")]
    return _csv_ids(hulls / "ship_data.csv") | {str(skin.get("skinHullId")) for skin in skins if isinstance(skin, dict)}


def code_loadouts(mod_root: Path, fleet: dict[str, str]) -> dict[str, str]:
    """{variant id: hull id} of the mod's own variants its fleet-building code names and the plan does not deploy. `fleet` is the plan,
    {hull: variant}. A variant of one of the mod's hulls outside the plan is a fighter's, a module's or a wreck's and gets no fleet slot; one of
    a hull the mod does not define is on a vanilla ship and fights, unless a wing or another variant's `modules` lists it."""
    from bridgeforge.game_csv import game_rows

    root = Path(mod_root)
    hull_of, modules_of = variant_index(root)
    named = (_class_strings(root) | _script_strings(root)) & set(hull_of) - set(fleet.values())
    if not named:
        return {}
    own = _own_hulls(root)
    parts = {module for modules in modules_of.values() for module in modules}
    parts |= {str(row.get("variant") or "").strip() for row in game_rows(root / "data" / "hulls" / "wing_data.csv") or []}
    return {v: hull_of[v] for v in sorted(named) if hull_of[v] in fleet or (hull_of[v] not in own and v not in parts)}


__all__ = ["BUILDERS", "code_loadouts"]

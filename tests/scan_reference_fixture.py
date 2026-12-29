"""A made-up game and a mod that scans clean, for the reference checks of ROADMAP-3 106.3 (tests/test_scan_references_*.py)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from bridgeforge.models import Finding
from bridgeforge.scan.scanner import scan_mod
from tests.support import write_text as _write

HULLS = "name,id,system id,shield type,defense id,hints,tags\n"
WINGS = "id,variant,role,role desc\n"
MODS = "name,id,script,sprite\n"
WEAPONS = "name,id\n"
FACTION = {"id": "tmf", "logo": "graphics/flag.png", "displayName": "T", "displayNameWithArticle": "the T", "names": {},
           "portraits": {"standard_male": ["graphics/face.png"]},
           "knownShips": {"hulls": ["tm_boat"]}, "knownWeapons": {"weapons": ["tm_gun"]}, "knownFighters": {"fighters": ["tm_ftr_wing"]}}
CLASS = "data.scripts.GameMod"  # a loose script of the made-up game


def hull(ident: str, **more: object) -> str:
    return json.dumps({"hullId": ident, "style": "MIDLINE", "spriteName": "graphics/boat.png", **more})


def variant(ident: str, hull_id: str, **more: object) -> str:
    return json.dumps({"variantId": ident, "hullId": hull_id, **more})


CORE = {
    "data/config/hull_styles.json": '{"MIDLINE":{"cover":"graphics/boat.png","shieldRaiseSet":"shield"}}',
    "data/config/engine_styles.json": '{"MIDLINE":{}}', "data/config/sounds.json": '{"shield":{}}',
    "data/hulls/ship_data.csv": HULLS + "Wolf,wolf,flare,,,,\n", "data/hulls/wolf.ship": hull("wolf"), "data/hulls/wing_data.csv": WINGS + "talon_wing,talon_std,FIGHTER,x\n",
    "data/shipsystems/flare.system": '{"id":"flare"}', "data/shipsystems/phasecloak.system": '{"id":"phasecloak","phaseHighlight":"_glow1","phaseDiffuse":"_glow2"}',
    "data/variants/fighters/talon_std.variant": variant("talon_std", "wolf"), "data/hullmods/hull_mods.csv": MODS + f"Armor,armor,{CLASS},graphics/mod.png\n",
    "data/weapons/weapon_data.csv": WEAPONS + "Pulse,pulse\n", "data/world/factions/factions.csv": "faction\ndata/world/factions/pirates.faction\n",
    "data/world/factions/pirates.faction": '{"id":"pirates"}', "data/world/factions/default_ship_roles.json": '{"combatSmall":{"talon_std":1}}',
    "data/scripts/GameMod.java": "package data.scripts;\npublic class GameMod {}\n",
    "graphics/boat.png": "x", "graphics/flag.png": "x", "graphics/face.png": "x", "graphics/mod.png": "x",
}
MOD = {
    "data/hulls/ship_data.csv": HULLS + "Boat,tm_boat,flare,,,,\n", "data/hulls/tm_boat.ship": hull("tm_boat"),
    "data/hulls/wing_data.csv": WINGS + "tm_ftr_wing,tm_boat_std,FIGHTER,x\n", "data/variants/tm_boat_std.variant": variant("tm_boat_std", "tm_boat"),
    "data/hullmods/hull_mods.csv": MODS + f"Mod,tm_mod,{CLASS},graphics/mod.png\n", "data/world/factions/tmf.faction": json.dumps(FACTION),
    "data/world/factions/factions.csv": "faction\ndata/world/factions/tmf.faction\n",
}


def write_all(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        _write(folder / name, text)
    return folder


def make_core(folder: Path) -> Path:
    write_all(folder, CORE)
    with zipfile.ZipFile(folder / "starfarer.api.jar", "w") as jar:
        jar.writestr("com/fs/starfarer/api/Global.class", b"")
    return folder


def info(ident: str, *dependencies: str) -> str:
    return json.dumps({"id": ident, "name": ident.upper(), "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": d} for d in dependencies]})


def findings(root: Path, ids: tuple[str, ...], files: dict[str, str] | None = None, *, library: dict[str, str] | None = None, visible: bool = True) -> list[Finding]:
    """The findings with these ids for the clean mod with `files` over it. `library`: the files of a mod `lib` it depends on, which the
    scan is given unless `visible` is false."""
    core = root / "core" if (root / "core").is_dir() else make_core(root / "core")
    case = root / f"case{len(list(root.iterdir()))}"
    mod = write_all(case / "tm", {"mod_info.json": info("tm", *(["lib"] if library is not None else [])), **MOD, **(files or {})})
    if library is not None:
        write_all(case / "mods" / "Lib", {"mod_info.json": info("lib"), **library})
    providers = [case / "mods"] if library is not None and visible else None
    return [found for found in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if found.id in ids]


def facts(found: list[Finding]) -> list[tuple]:
    return [(f.id, f.severity, f.file, f.evidence) for f in found]

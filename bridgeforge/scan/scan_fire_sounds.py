"""A weapon that names a fire sound no sounds.json defines (ROADMAP-3 104.48, RC8-87)."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_json import _load_lenient_json_file
from .scan_references import _dependency_roots
from .scan_spec_files import spec_files

FIRE_SOUNDS = ("fireSoundOne", "fireSoundTwo")
# Which of them each kind of weapon uses with no null check (javap of RC10's three weapon classes, 2026-12-26). A gun's own shot is
# checked, so only its charge-up sound counts; a missile launcher never reads fireSoundOne.
FATAL_SOUNDS = {"beam": FIRE_SOUNDS, "projectile": ("fireSoundOne",), "missile": ("fireSoundTwo",)}
SOUNDS = Path("data", "config", "sounds.json")
WEAPONS = Path("data", "weapons")


def _sound_ids(source: Path) -> set[str] | None:
    """Every id a sounds.json defines, those inside a category ("music") included. None when the file does not parse."""
    path = source / SOUNDS
    if not path.is_file():
        return set()
    data = _load_lenient_json_file(path)
    if not isinstance(data, dict):
        return None
    return set(data).union(*(value for value in data.values() if isinstance(value, dict)))


def _spec(path: Path) -> dict:
    data = _load_lenient_json_file(path) if path.is_file() else None
    return data if isinstance(data, dict) else {}


def _scan_fire_sounds(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """The game takes a weapon's fire sounds from its spec store when the weapon is made: null for an id nothing defines, an empty
    sound when the weapon names none."""
    weapons = root / WEAPONS
    if vanilla_core is None or not weapons.is_dir():
        return
    defined = [_sound_ids(source) for source in (root, vanilla_core, *_dependency_roots(root, provider_roots))]
    readable = [ids for ids in defined if ids is not None]
    if len(readable) < len(defined):
        return  # a sounds.json that cannot be read is another check's finding; what it defines is unknown
    known: set[str] = set().union(*readable)
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    for path in spec_files(root, ".wpn"):
        spec = {**_spec(vanilla_core / path.relative_to(root)), **_spec(path)}
        kind = str(spec.get("specClass", "")).lower()
        missing = [(key, spec[key]) for key in FATAL_SOUNDS.get(kind, ()) if isinstance(spec.get(key), str) and spec[key] not in known]
        if not missing:
            continue
        result.add(
            id="weapon-fire-sound-undefined", category="weapons", severity="critical", classification="REVIEW", confidence="MEDIUM" if declares else "HIGH",
            explanation=f"This {kind} weapon names a fire sound that no sounds.json of the mod, the game or a visible dependency defines, and "
                        "the game stops with a NullPointerException when the weapon uses it (RC8-87; Antediluvians and Gekelonians, "
                        "RC10P-20261226-G8 and G12). The game's own lasers use laser_intro and laser_loop, its needlers needler_spinup. "
                        "Leaving the key out is safe too." + (" A declared dependency may define it; confirm." if declares else ""),
            file=_relative(root, path), evidence=[f"{key}:{name}" for key, name in missing])


def _scan_weapon_without_id(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """The game lays files of one path over each other, so a mod may ship a few keys for another mod's weapon. Without that mod the
    file stands alone and has no id: Dakkaholics' copy of Iron Shell's eis_dualrailgun.wpn (ROADMAP-3 104.41 c, RC10M-20261226-G9)."""
    weapons = root / WEAPONS
    if vanilla_core is None or not weapons.is_dir():
        return
    below = [vanilla_core, *_dependency_roots(root, provider_roots)]
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    for path in spec_files(root, ".wpn"):
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict) or "id" in data or any("id" in _spec(source / path.relative_to(root)) for source in below):
            continue  # a file that does not parse is another check's finding
        result.add(
            id="weapon-spec-without-id", category="weapons", severity="critical", classification="REVIEW", confidence="MEDIUM" if declares else "HIGH",
            explanation="This weapon file has no id, and neither the game nor a visible dependency has a file at its path to lay it over. The game "
                        "stops at start-up with 'JSONObject[\"id\"] not found' (Dakkaholics, RC10M-20261226-G9). It restyles another mod's weapon: "
                        "declare that mod, or leave the file out." + (" A declared dependency may have the file; confirm." if declares else ""),
            file=_relative(root, path), evidence=[f"weapon-file:{path.stem}"])

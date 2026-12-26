"""A beam weapon that names a fire sound no sounds.json defines (ROADMAP-3 104.48, RC8-87)."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_json import _load_lenient_json_file
from .scan_references import _dependency_roots

FINDING = "beam-fire-sound-undefined"
FIRE_SOUNDS = ("fireSoundOne", "fireSoundTwo")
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


def _scan_beam_sounds(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """The game takes both fire sounds of a beam from its spec store when the beam is made, and uses them with no null check
    when it fires; a beam that names none gets an empty sound instead (javap of RC10's beam class, 2026-12-26)."""
    weapons = root / WEAPONS
    if vanilla_core is None or not weapons.is_dir():
        return
    defined = [_sound_ids(source) for source in (root, vanilla_core, *_dependency_roots(root, provider_roots))]
    readable = [ids for ids in defined if ids is not None]
    if len(readable) < len(defined):
        return  # a sounds.json that cannot be read is another check's finding; what it defines is unknown
    known: set[str] = set().union(*readable)
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    for path in sorted(weapons.rglob("*.wpn")):
        spec = {**_spec(vanilla_core / path.relative_to(root)), **_spec(path)}
        if str(spec.get("specClass", "")).lower() != "beam":
            continue
        missing = [(key, spec[key]) for key in FIRE_SOUNDS if isinstance(spec.get(key), str) and spec[key] not in known]
        if not missing:
            continue
        result.add(
            id=FINDING, category="weapons", severity="critical", classification="REVIEW", confidence="MEDIUM" if declares else "HIGH",
            explanation="This beam names a fire sound that no sounds.json of the mod, the game or a visible dependency defines. The game "
                        "stops with a NullPointerException in createBeam when the beam fires (RC8-87; Antediluvians, RC10P-20261226-G8). "
                        "RC10 has no beam_light_*, beam_medium_* or beam_heavy_burst_* sounds: its own lasers use laser_intro and laser_loop. "
                        "Leaving the key out is safe too." + (" A declared dependency may define it; confirm." if declares else ""),
            file=_relative(root, path), evidence=[f"{key}:{name}" for key, name in missing])

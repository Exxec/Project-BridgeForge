"""What the game needs of a hull beyond its own file: its hull style and that style's files and sounds, its engine styles, and the
images it derives for a phase hull (RC8_BEHAVIOUR RC8-49, RC8-51, RC8-52, RC8-53).

The gap functions were written for gene carriers (94.G2 slices 19 to 22, genome/carrier_load.py and genome/combat_needs.py, which
import them from here) and are read by the scan since ROADMAP-3 106.3 (E8). Each takes the mod and `others`, the folders of its
declared dependencies and the game, whose files the game merges with the mod's.

The engine-slot rule comes from javap of RC7's `ShipHullSpecLoader`, 2026-11-23:
- A slot's `style` is read as the engine enum.
- A value outside the enum is taken as the `styleId` of a CUSTOM style.
- A CUSTOM slot names its style by `styleId`, or carries an inline `styleSpec`, which needs nothing.
- An enum name takes the core's `engine_styles.json` entry of that name when there is one.
- A `styleId` nothing defines leaves the slot without a style. The hull loads, and the ship is Fatal when it is built for
  combat.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from ..models import ScanResult
from .scan_dependencies import _dependency_roots
from .scan_faction_files import dependencies_seen
from .scan_json import _listed, _load_lenient_json_file
from .scan_spec_files import spec_files

HULL_STYLES = "data/config/hull_styles.json"
ENGINE_STYLES = "data/config/engine_styles.json"
SOUNDS = "data/config/sounds.json"
_FILE_SUFFIXES = (".png", ".jpg", ".jpeg", ".ogg", ".wav")
# RC7 `com.fs.starfarer.loading.specs.E$o` (javap 2026-11-23).
ENGINE_ENUM = frozenset({"LOW_TECH", "MIDLINE", "HIGH_TECH", "COBRA_BOMBER", "ATTACK_SWARM", "THREAT", "ONSLAUGHT_MKI",
                         "MISSILE_LOW_TECH", "MISSILE_MIDLINE", "MISSILE_HIGH_TECH", "LOW_TECH_FIGHTER", "TORPEDO",
                         "TORPEDO_ATROPOS", "ROCKET_LOW_TECH", "OMEGA", "DWELLER", "CUSTOM"})


def _json_object(path: Path) -> dict:
    data = _load_lenient_json_file(path) if path.is_file() else None
    return data if isinstance(data, dict) else {}


def _styles(root: Path | None, gaps: list[dict] | None = None, label: str = "") -> dict:
    """{style id: its definition} of a folder's `data/config/hull_styles.json` (empty when there is none). An unreadable file
    is a gap of its own when `gaps` is given, so it is not taken for undefined styles."""
    if root is None or not (Path(root) / HULL_STYLES).is_file():
        return {}
    data = _load_lenient_json_file(Path(root) / HULL_STYLES)
    if isinstance(data, dict):
        return data
    if gaps is not None:
        gaps.append({"finding": "hull-styles-unreadable", "file": HULL_STYLES, "where": label})
    return {}


def files_named(definition: object) -> list[str]:
    """The image and sound files a style definition names, as paths relative to a mod or the core (a leading `/` dropped)."""
    found: set[str] = set()

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and value.strip().lower().endswith(_FILE_SUFFIXES):
            found.add(value.strip().replace("\\", "/").lstrip("/"))

    walk(definition)
    return sorted(found)


def engine_style_ids(spec: object) -> list[str]:
    """The engine style ids a `.ship`'s engine slots, or a `.skin`'s `engineSlotChanges`, name (RC8-52). A skin's `style` is the id
    itself, `CUSTOM` and the enum's names too: that reader knows no enum and no `styleId` (javap of RC10, 2026-12-31)."""
    if not isinstance(spec, dict):
        return []
    slots = _listed(spec, "engineSlots")
    changes = spec.get("engineSlotChanges")
    changed = [slot.get("style") for slot in changes.values() if isinstance(slot, dict)] if isinstance(changes, dict) else []
    found = {style for style in changed if isinstance(style, str) and style}
    for slot in slots:
        style = slot.get("style") if isinstance(slot, dict) else None
        if not isinstance(style, str) or not style:
            continue
        if style == "CUSTOM":
            ident = slot.get("styleId")
            found |= {ident} if isinstance(ident, str) and ident else set()
        elif style not in ENGINE_ENUM:
            found.add(style)
    return sorted(found)


def style_sound_ids(style: object) -> list[str]:
    """The sound ids a hull style's `*Set` keys name (`engineLoopSet`, `shieldRaiseSet`, ...)."""
    return sorted({v for k, v in style.items() if k.endswith("Set") and isinstance(v, str) and v}) if isinstance(style, dict) else []


def _held(relative: str, roots: list[Path]) -> bool:
    if ".." in relative.split("/"):
        return False  # never looked up outside its folder
    return any((root / relative).is_file() for root in roots)


def own_hull_files(root: Path) -> list[Path]:
    """The .ship and .skin files the game reads."""
    return sorted([*spec_files(root, ".ship"), *spec_files(root, ".skin")])


def hull_style_gaps(root: Path, others: list[Path]) -> list[dict]:
    """`hull-style-undefined`, `hull-style-file-missing`, and the files of the two kinds that cannot be read."""
    gaps: list[dict] = []
    own = _styles(root, gaps, "carrier")
    known = set(own).union(*(_styles(other) for other in others))
    for path in own_hull_files(root):
        data = _load_lenient_json_file(path)
        relative = path.relative_to(root).as_posix()
        if not isinstance(data, dict):
            gaps.append({"finding": "hull-file-unreadable", "file": relative})
            continue
        style = data.get("style")
        if isinstance(style, str) and style.strip() and style not in known:
            gaps.append({"finding": "hull-style-undefined", "file": relative, "style": style})
    for name in sorted(own):
        for relative in files_named(own[name]):
            if not _held(relative, [root, *others]):
                gaps.append({"finding": "hull-style-file-missing", "file": HULL_STYLES, "style": name, "path": relative})
    return gaps


def phase_sprite_gaps(root: Path, others: list[Path], other_indexes: list | None = None) -> list[dict]:
    """Each image the game derives for one of the mod's hulls from a phase system (`<sprite>_glow1.png`; RC8-51) that neither the
    mod, a declared dependency nor the core holds (`hull-phase-sprite-missing`). A hull the check cannot judge fails
    closed (`hull-phase-unresolved`): a skin whose base hull none of them defines, or a phase hull whose ship system none of
    them defines (review of slice 21: a dependency the proof was not given hid both)."""
    from ..phase_sprites import hull_facts, is_phase, light_index, phase_sprite_paths, phase_systems

    indexes = [light_index(root), *([light_index(other) for other in others] if other_indexes is None else other_indexes)]
    systems = phase_systems(indexes)
    roots = [root, *others]
    defined = {ident for index in indexes for ident in index.system}
    gaps = []
    for ident, spec in sorted({**indexes[0].ship, **indexes[0].skin}.items()):
        file = spec.relative_to(root).as_posix()
        facts = hull_facts(ident, indexes)
        if facts is None or (is_phase(facts) and facts["system"] and facts["system"] not in defined):
            why = "its base hull is defined nowhere" if facts is None else f"its ship system {facts['system']} is defined nowhere"
            gaps.append({"finding": "hull-phase-unresolved", "file": file, "hull": ident,
                         "reason": f"{why}, so its phase sprites cannot be checked"})
            continue
        for relative, reason in phase_sprite_paths(ident, indexes, systems):
            if not _held(relative, roots):
                gaps.append({"finding": "hull-phase-sprite-missing", "file": file, "hull": ident, "path": relative, "reason": reason})
    return [*gaps, *_gaps_in_other_hulls(roots, indexes, systems)]


def _gaps_in_other_hulls(roots: list[Path], indexes: list, systems: dict[str, tuple[str, str]]) -> list[dict]:
    """The images a phase system of this mod's own asks of the game's and the dependencies' hulls: the game makes them for every
    phase hull with a PHASE shield, whoever defines it (javap of RC10 `SpecStore`, 2026-12-31)."""
    from ..phase_sprites import phase_sprite_paths

    own = indexes[0]
    theirs = sorted({ident for index in indexes[1:] for ident in (*index.ship, *index.skin)} - {*own.ship, *own.skin})
    gaps = []
    for system in sorted(set(systems) & set(own.system)):
        file = own.system[system].relative_to(roots[0]).as_posix()
        for ident in theirs:
            gaps += [{"finding": "hull-phase-sprite-missing", "file": file, "hull": ident, "path": relative, "reason": reason}
                     for relative, reason in phase_sprite_paths(ident, indexes, {system: systems[system]}) if not _held(relative, roots)]
    return gaps


def combat_style_gaps(root: Path, others: list[Path]) -> list[dict]:
    """`engine-style-undefined` and `hull-style-sound-undefined` (RC8-52, RC8-53)."""
    roots = [Path(root), *others]
    engines = {k for folder in roots for k in _json_object(folder / ENGINE_STYLES)}
    sounds = {k for folder in roots for k in _json_object(folder / SOUNDS)}
    styles: dict = {}
    for folder in roots:
        styles.update({k: v for k, v in _styles(folder).items() if k not in styles})
    gaps: list[dict] = []
    used: dict[str, str] = {}
    for path in own_hull_files(root):
        spec = _json_object(path)
        relative = path.relative_to(root).as_posix()
        for ident in engine_style_ids(spec):
            if ident not in engines:
                gaps.append({"finding": "engine-style-undefined", "file": relative, "style": ident})
        if isinstance(spec.get("style"), str):
            used.setdefault(spec["style"], relative)
    for name in sorted(used):
        for ident in style_sound_ids(styles.get(name)):
            if ident not in sounds:  # against the styles file, not a hull: the subtraction compares gaps whole (review)
                gaps.append({"finding": "hull-style-sound-undefined", "file": HULL_STYLES, "style": name, "sound": ident})
    return gaps


@lru_cache(maxsize=4)
def _core_index(core: str, _stamp: int) -> SimpleNamespace:
    """The game's hulls and systems, read once per process: a queue scan asks for them for every mod."""
    from ..phase_sprites import light_index

    return light_index(Path(core))


# Gap name: (finding id, what the game does, severity, the gap's keys that go into the evidence). All plain strings: the index
# of checks (`checks_index._string_tables`) reads the ids and their texts from here.
HULL_NEED_REPORTS = {
    "style": ("hull-style-undefined",
              "This hull names a hull style that no hull_styles.json defines. The game stops with a Fatal while it loads ('... getHullStyle() is null'; "
              "RC8-49, seen in two gene carriers, 2026-11-22). Name a style the game has, or add the mod's own.", "critical", "style"),
    "style file": ("hull-style-file-missing",
                   "A hull style of this mod names a file that neither the mod nor the game has. The game stops with a Fatal while it loads ('Image with "
                   "filename [..] not found or failed to load'; RC8-49, seen for a weapon cover image).", "critical", "style path"),
    "phase sprite": ("hull-phase-sprite-missing",
                     "The game makes this file's name from the phase hull's sprite and its phase system, and the file is not there. It stops with a Fatal "
                     "while it loads (RC8-51, P4B-CAR-20261123). Add the image, or copy the hull's own sprite under that name.", "critical", "hull path"),
    "engine style": ("engine-style-undefined",
                     "An engine slot of this hull names an engine style that no engine_styles.json defines. The hull loads, and the game stops with a "
                     "Fatal when the ship is built for combat (RC8-52, DIAG-P3-S21-20261123).", "high", "style"),
    "style sound": ("hull-style-sound-undefined",
                    "A hull style this mod's hulls use names a sound that no sounds.json defines. The game stops with a Fatal when a ship of that style is "
                    "built for combat (RC8-53, DIAG-P4-S21-20261123).", "high", "style sound"),
}
UNSEEN_DEPENDENCY = " A declared dependency that this scan was not given may have it; scan with --providers to know."


def _unread(roots: list[Path]) -> set[str]:
    """The findings a styles or sounds file that does not parse would make false: what it defines is not known."""
    needs = {HULL_STYLES: {"hull-style-undefined", "hull-style-sound-undefined"}, ENGINE_STYLES: {"engine-style-undefined"}, SOUNDS: {"hull-style-sound-undefined"}}
    return {ident for file, idents in needs.items() for folder in roots
            if (folder / file).is_file() and not isinstance(_load_lenient_json_file(folder / file), dict) for ident in idents}


def scan_hull_needs(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """The gaps above for the mod's own hulls. A file that does not parse, and a hull whose base or system is defined nowhere, are
    other checks' findings."""
    if vanilla_core is None or not (own_hull_files(root) or spec_files(root, ".system") or (root / HULL_STYLES).is_file()) or not (Path(vanilla_core) / HULL_STYLES).is_file():
        return
    from ..phase_sprites import light_index

    dependencies = _dependency_roots(root, provider_roots)
    others = [*dependencies, Path(vanilla_core)]
    table = Path(vanilla_core) / "data" / "hulls" / "ship_data.csv"
    indexes = [*(light_index(folder) for folder in dependencies), _core_index(str(vanilla_core), table.stat().st_mtime_ns if table.is_file() else 0)]
    seen = dependencies_seen(root, dependencies)
    unread = _unread([root, *others])
    gaps = [*hull_style_gaps(root, others), *phase_sprite_gaps(root, others, indexes), *combat_style_gaps(root, others)]
    for _gap, (ident, explanation, severity, keys) in HULL_NEED_REPORTS.items():
        found: dict[str, dict[str, None]] = {}
        for gap in gaps:
            if gap["finding"] == ident and ident not in unread:
                found.setdefault(gap["file"], {}).update(dict.fromkeys(f"{key}:{gap[key]}" for key in keys.split()))
        if not seen:
            explanation += UNSEEN_DEPENDENCY
        for file, evidence in found.items():
            result.add(id=ident, category="hulls", severity=severity if seen else "medium", classification="REVIEW" if seen else "UNKNOWN",
                       confidence="HIGH" if seen else "LOW", explanation=explanation, file=file, evidence=list(evidence))

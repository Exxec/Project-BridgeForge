"""What one spec names in another, and the images tables and factions name (ROADMAP-3 106.3, E10): a wing's or a station module's
loadout, a hull's ship system, a hull mod's sprite, a skin's sprite, a faction's flag, crest and portraits.

What the game does with a missing one is read from its code (RC8-95, RC8-96), not seen in a run, so nothing here is reported as proven."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..game_csv import game_rows
from ..models import ScanResult
from .scan_common import _relative
from .scan_dependencies import _dependency_roots
from .scan_faction_files import dependencies_seen, faction_files, listed_faction_paths
from .scan_hull_needs import UNSEEN_DEPENDENCY
from .scan_json import _load_lenient_json_file, _wing_ids_set
from .scan_once import once_per_scan
from .scan_ships import _ship_file_index, _skin_index
from .scan_spec_files import spec_files

_VARIANT_ID = re.compile(r'^[^#\n]*?variantId"?\s*:\s*(?:"([^"\n]+)"|\'([^\'\n]+)\'|([^"\',\s}]+))', re.MULTILINE)  # not on a commented-out line
PORTRAIT_LISTS = ("player_male", "player_female", "standard_male", "standard_female")
Link = tuple[str, str, Path, str]  # finding id, name, file, where in it


def _named_id(path: Path) -> str:
    """The file's `variantId` by a quick look, so that only the wanted ones of the game's thousands are parsed."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # unreadable: it names no variant, and `_json` reports nothing for it either
        return ""
    found = _VARIANT_ID.search(text)
    if found:
        return found[1] or found[2] or found[3]
    ident = _json(path).get("variantId")
    return ident if isinstance(ident, str) else ""


def _json(path: Path) -> dict:
    data = _load_lenient_json_file(path) if path.is_file() else None
    return data if isinstance(data, dict) else {}


@once_per_scan
def variant_files(folder: Path) -> dict[str, str]:
    """{loadout id: its file's name} of one mod or the game. A loadout is its `variantId`, not its file name (104.41)."""
    return {_named_id(path) or path.stem: path.stem for path in spec_files(folder, ".variant")}


def role_names_that_load(folders: Iterable[Path]) -> set[str]:
    """The names a fleet role may hold: those of a loadout and, for one ending in `_wing`, of a wing as well. The game looks such a name up
    as both and stops at start-up when either is missing (RC8-93)."""
    sources = list(folders)
    wings = set().union(*(_wing_ids_set(source / "data" / "hulls" / "wing_data.csv") for source in sources))
    return {name for source in sources for name in variant_files(source) if name in wings or not name.endswith("_wing")}


@once_per_scan
def _system_ids(folder: Path) -> list[str]:
    systems = [(_json(path).get("id"), path.stem) for path in spec_files(folder, ".system")]
    return [ident if isinstance(ident, str) and ident else stem for ident, stem in systems]


def _wing_links(root: Path) -> Iterator[Link]:
    table = root / "data" / "hulls" / "wing_data.csv"
    for row in game_rows(table) or [] if table.is_file() else []:
        variant = (row.get("variant") or "").strip()
        if variant and (row.get("id") or "").strip():
            yield "wing-variant-missing", variant, table, f"wing:{row['id'].strip()}"


def _module_links(root: Path) -> Iterator[Link]:
    for path in spec_files(root, ".variant"):
        modules = _json(path).get("modules")
        for block in modules if isinstance(modules, list) else [modules]:
            for slot, variant in block.items() if isinstance(block, dict) else ():
                if isinstance(variant, str) and variant.strip():
                    yield "module-variant-missing", variant, path, f"slot:{slot}"


def _system_links(root: Path, hulls: set[str]) -> Iterator[Link]:
    table = root / "data" / "hulls" / "ship_data.csv"
    for row in game_rows(table) or [] if table.is_file() else []:
        hull = (row.get("id") or "").strip()
        if hull not in hulls:  # the game leaves out a row without a .ship file
            continue
        # The ship's constructor also makes a system of `travel drive`, and of `defense id` when the shield is a PHASE one (javap of
        # RC10 `Ship`, 2026-12-31).
        phase = (row.get("shield type") or "").strip().upper() == "PHASE"
        for column in ("system id", "travel drive", *(["defense id"] if phase else [])):
            if system := (row.get(column) or "").strip():
                yield "hull-system-missing", system, table, f"hull:{hull}" + ("" if column == "system id" else f" ({column})")
    for path in spec_files(root, ".skin"):
        skin = _json(path)
        named = skin.get("systemId")
        if isinstance(named, str) and named.strip():
            yield "hull-system-missing", named.strip(), path, f"skin:{skin.get('skinHullId') or path.stem}"


SPEC_LINK_REPORTS = {
    "wing": ("wing-variant-missing",
             "A wing's `variant` names a loadout that nothing defines. The game asks for every wing's loadout when it builds the codex before the main "
             "menu, and throws 'Ship hull variant [..] not found!' (RC8-95; read from the game's code, not seen in a run)."),
    "module": ("module-variant-missing",
               "A station module slot names a loadout that nothing defines. The game asks for it when it shows or builds the station, and throws 'Ship "
               "hull variant [..] not found!' (RC8-95; read from the game's code, not seen in a run)."),
    "system": ("hull-system-missing",
               "A hull names a ship system, phase cloak or travel drive that no .system file defines. The hull loads, and the game throws 'System with id [..] not found' when the "
               "ship is built for combat (RC8-95; read from the game's code, not seen in a run)."),
}


def scan_spec_links(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    if vanilla_core is None:
        return
    dependencies = _dependency_roots(root, provider_roots)
    folders = [root, *dependencies]
    seen = dependencies_seen(root, dependencies)
    _scan_links(root, result, Path(vanilla_core), folders, seen)
    _scan_images(root, result, Path(vanilla_core), folders, seen)


def _scan_links(root: Path, result: ScanResult, core: Path, folders: list[Path], seen: bool) -> None:
    hulls = set(_ship_file_index(root, core)) | set(_skin_index(root, core))
    links = [*_wing_links(root), *_module_links(root), *_system_links(root, hulls)]
    if not links:
        return
    core_variants, core_systems = variant_files(core), _system_ids(core)
    for folder in folders[1:]:
        hulls |= set(_ship_file_index(folder, None)) | set(_skin_index(folder, None))
    # The game registers an empty loadout `<hull>_Hull` for every hull and skin (RC8-48).
    variants = set(core_variants).union({f"{hull}_Hull" for hull in hulls}, *(variant_files(folder) for folder in folders))
    systems = set(core_systems).union(*(_system_ids(folder) for folder in folders))
    missing: dict[tuple[str, str, Path], list[str]] = {}
    for ident, name, path, where in links:
        known, vanilla = (systems, core_systems) if ident == "hull-system-missing" else (variants, core_variants)
        if vanilla and name not in known:  # a core without any was not read
            missing.setdefault((ident, name, path), []).append(where)
    for _link, (ident, explanation) in SPEC_LINK_REPORTS.items():
        if not seen:
            explanation += UNSEEN_DEPENDENCY
        for (found, name, path), places in missing.items():
            if found == ident:
                result.add(id=ident, category="hulls", severity="high" if seen else "medium", classification="REVIEW" if seen else "UNKNOWN",
                           confidence="MEDIUM" if seen else "LOW", explanation=explanation, file=_relative(root, path),
                           evidence=[f"{'system' if ident == 'hull-system-missing' else 'variant'}:{name}", *first_items(places, 10)])


def _named_images(value: object) -> Iterable[str]:
    return [value] if isinstance(value, str) and value.strip() else []


def _faction_images(root: Path, folders: list[Path]) -> Iterator[tuple[Path, str, str]]:
    """The images of the factions the game reads: each is loaded while it starts."""
    listed = listed_faction_paths(folders)
    for path in faction_files(root, listed):
        if path.relative_to(root).as_posix().lower() not in listed:
            continue
        spec = _json(path)
        flags = spec.get("flags")
        for place, block in [("", spec), *((f"flags[{index}].", flag) for index, flag in enumerate(flags if isinstance(flags, list) else []) if isinstance(flag, dict))]:
            yield from ((path, f"{place}{key}", image) for key in ("logo", "crest") for image in _named_images(block.get(key)))
        portraits = spec.get("portraits")
        for key in PORTRAIT_LISTS:
            images = portraits.get(key) if isinstance(portraits, dict) else None
            yield from ((path, f"portraits.{key}", image) for name in (images if isinstance(images, list) else []) for image in _named_images(name))


def _scan_images(root: Path, result: ScanResult, core: Path, folders: list[Path], seen: bool) -> None:
    table = root / "data" / "hullmods" / "hull_mods.csv"
    sprites = [(table, "sprite", image) for row in (game_rows(table) or [] if table.is_file() else []) for image in _named_images(row.get("sprite"))]
    for path, field, image in dict.fromkeys([*sprites, *_faction_images(root, [*folders, core])]):
        relative = image.strip().replace("\\", "/").lstrip("/")
        if any((folder / relative).is_file() for folder in [*folders, core]):
            continue
        result.add(
            id="startup-asset-missing", category="assets", severity="high" if seen else "medium", classification="REVIEW" if seen else "UNKNOWN",
            confidence="MEDIUM" if seen else "LOW",
            explanation=f"'{field}' names '{image}', which neither this mod nor the game has. The game puts this image among those it loads while it "
                        "starts, where a missing one is a Fatal (RC8-96; seen for hull images, read from the game's code for this field)."
                        + ("" if seen else UNSEEN_DEPENDENCY),
            file=_relative(root, path), evidence=[f"field:{field}", f"path:{image}"])

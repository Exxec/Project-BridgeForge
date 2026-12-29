"""The data ids a mod or the core declares, and where a save keeps such ids (106.3 S1, S17). Used by `save_content_compat` and
`save_doctor`. The places are those of real 0.98.5a saves; the shortened names are the game's own attribute aliases (see
`save_aliases`)."""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.game_csv import game_ids
from bridgeforge.scan.scanner import _load_lenient_json_file

from .save_reader import Element

_CATEGORY_FILES = {  # category: folder under data/, file suffix, the key that declares the id
    "hull": ("hulls", ".ship", "hullId"),
    "variant": ("variants", ".variant", "variantId"),
    "weapon": ("weapons", ".wpn", "id"),
}
_CATEGORY_CSVS = {
    "wing": ("hulls", "wing_data.csv"),  # not variant file stems: those flagged every knownFighters entry (PRB-2, 2026-09-13)
    "hullmod": ("hullmods", "hull_mods.csv"),
    "commodity": ("campaign", "commodities.csv"),
    "industry": ("campaign", "industries.csv"),
    "market_condition": ("campaign", "market_conditions.csv"),
    "special_item": ("campaign", "special_items.csv"),
}


def _declared_and_stems(directory: Path, suffix: str, key: str) -> set[str]:
    """The id each file declares, and its file name without the suffix: a save made by code may use either."""
    declared = re.compile(rf'"?\b{key}\b"?\s*:\s*"([^"]+)"')
    ids: set[str] = set()
    for path in sorted(directory.rglob(f"*{suffix}")) if directory.is_dir() else ():
        if not path.is_file():
            continue
        ids.add(path.stem)
        try:
            found = declared.search(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue  # the file name still counts
        ids |= {found.group(1)} if found else set()
    return ids


def _json_ids(directory: Path, pattern: str, key: str) -> set[str]:
    """`key` of every matching file under `directory`, subfolders included: factions.csv may list a path one folder down
    (Roider Union 2.3.1: data/world/factions/roider_mining/roider_dust.faction)."""
    ids: set[str] = set()
    for path in sorted(directory.rglob(pattern)) if directory.is_dir() else ():
        try:
            data = _load_lenient_json_file(path)
        except (ValueError, OSError):
            # A file nobody can parse declares no id; the scanner reports it as its own finding.
            continue
        if isinstance(data, dict) and isinstance(data.get(key), str) and data[key].strip():
            ids.add(data[key].strip())
    return ids


def faction_file_ids(directory: Path) -> set[str]:
    return _json_ids(directory, "*.faction", "id")


def collect_mod_id_universe(mod_dir: Path) -> dict[str, set[str]]:
    """A mod's declared ids, grouped by category. See `save_content_compat`'s docstring for the file layout."""
    from .save_class_index import mod_root

    data = mod_root(Path(mod_dir).expanduser().resolve()) / "data"
    universe = {category: _declared_and_stems(data / folder, suffix, key) for category, (folder, suffix, key) in _CATEGORY_FILES.items()}
    universe["hull"] |= _json_ids(data / "hulls", "*.skin", "skinHullId")
    universe |= {category: game_ids(data / folder / name) for category, (folder, name) in _CATEGORY_CSVS.items()}
    universe["faction"] = faction_file_ids(data / "world" / "factions")
    return universe


# Tables and spec files whose ids a save can hold too: abilities, submarkets, skills, ship systems, entities, planets, terrain.
_OTHER_CSV_FOLDERS = ("campaign", "characters", "shipsystems", "world")
_OTHER_JSON = ("config/custom_entities.json", "config/planets.json", "campaign/*.json")


def other_data_ids(mod_dir: Path) -> set[str]:
    """Every id of the mod's remaining campaign data (removal safety only: these ids have no category of their own)."""
    data = Path(mod_dir) / "data"
    ids: set[str] = set()
    for folder in _OTHER_CSV_FOLDERS:
        for path in sorted((data / folder).rglob("*.csv")) if (data / folder).is_dir() else ():
            if path.name != "rules.csv":  # rule ids are not saved
                ids |= game_ids(path)
    for pattern in _OTHER_JSON:
        for path in sorted(data.glob(pattern)):
            loaded = _load_lenient_json_file(path)
            ids |= {str(key) for key in loaded} if isinstance(loaded, dict) else set()
    return ids


def all_ids(universe: dict[str, set[str]]) -> set[str]:
    return set().union(*universe.values())


# Where a save keeps ids that must exist when it loads: lists of ids, named by the element around their `<st>` entries.
_ID_LISTS = frozenset({
    "knownShips", "knownFighters", "knownWeapons", "knownHullMods", "knownIndustries", "shipsWhenImporting",
    "priorityShips", "priorityFighters", "priorityWeapons", "priorityHullMods",
    "hullMods", "sMods", "permaMods", "wings", "variant", "hullSpec",  # the field names; the game writes the next line's aliases
    "hM", "pM", "suM", "wng", "cond", "suppressedConditions",
})
# Elements and attributes: (element, attribute), and attributes that hold an id on every element.
_ID_ATTRIBUTES = frozenset({
    ("FMmbr", "sid"), ("MCon", "i"), ("COMkt", "c"), ("special", "i"), ("d", "i"), ("d", "d"),
})
_ID_ATTRIBUTE_NAMES = frozenset({"hId", "fid", "fId", "nSf", "nFF"})
_ID_LEAVES = frozenset({"factionId", "factionIdOne", "factionIdTwo"})
# Faction relations are stored as "<factionA>_<factionB>" keys (e.g. exigency_hegemony), which look like mod-prefixed ids but
# are not data ids at all (PRB-2: 50+ false "missing" entries).
_SKIP_LISTS = {"relations"}
# XStream's own attributes hold object numbers and class names; sN, n and dN hold a ship's, entity's or variant's display name.
_NO_ID_ATTRIBUTES = frozenset({"z", "ref", "cl", "class", "defined-in", "enum-type", "resolves-to", "sN", "n", "dN"})


def element_values(element: Element):
    """Yield (value, must_exist, a string entry of a list) for every attribute and leaf text of `element` that can hold an id.
    `must_exist`: the value stands where the game looks an id up, so one that nothing declares is missing."""
    path = element.path
    if not _SKIP_LISTS.isdisjoint(path):
        return
    for name, value in element.attrs.items():
        if name in _NO_ID_ATTRIBUTES:
            continue
        known = name in _ID_ATTRIBUTE_NAMES or (element.tag, name) in _ID_ATTRIBUTES
        yield value, known or name == "id" and path[-2:-1] == ("industries",), False
    if element.text:
        entry = element.tag == "st"
        known = element.tag in _ID_LEAVES or element.tag == "d" and path[-2:-1] == ("CIStack",)
        yield element.text, known or entry and not _ID_LISTS.isdisjoint(path), entry

"""The data ids a mod or the core declares, and where a save keeps such ids (106.3 S1, S17). Used by `save_content_compat` and
`save_doctor`. The places are those of real 0.98.5a saves; the shortened names are the game's own attribute aliases (see
`save_aliases`)."""
from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from bridgeforge.game_csv import game_ids, loader_rows
from bridgeforge.scan.scan_json import _csv_header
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


# Tables beside those of _CATEGORY_CSVS that must have an `id` column (every one has it in the 0.98.5a core; others, such as
# factions.csv and drop_groups.csv, have none).
_ID_TABLES = frozenset({"abilities.csv", "submarkets.csv", "ship_systems.csv", "aptitude_data.csv", "skill_data.csv"})


def _table_ids(path: Path, unread: list[str], must_have_ids: bool = True) -> set[str]:
    """`game_ids`; a table that is there but gives no id because it cannot be read, or has no `id` column, is named in `unread`."""
    ids = game_ids(path)
    if ids or not path.is_file():
        return ids
    header = _csv_header(path)
    if header is None and path.stat().st_size or must_have_ids and header and "id" not in header:
        unread.append(f"{path.name} gives no ids: it cannot be read as a table with an id column")
    return ids


def _declared_and_stems(directory: Path, suffix: str, key: str, unread: list[str]) -> set[str]:
    """The id each file declares. Its file name without the suffix counts too for a variant, which a save made by code may name by either,
    and for a file that declares none."""
    declared = re.compile(rf'^(?!\s*#).*?"?\b{key}\b"?\s*:\s*"([^"]+)"', re.MULTILINE)  # a line that starts with # is a comment
    ids: set[str] = set()
    for path in sorted(directory.rglob(f"*{suffix}")) if directory.is_dir() else ():
        if not path.is_file():
            continue
        try:
            found = declared.search(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError as exc:
            unread.append(f"{path.name} cannot be read ({type(exc).__name__}): only its file name counts")
            ids.add(path.stem)
            continue
        ids |= ({found.group(1).strip()} if found else set()) | (set() if found and suffix != ".variant" else {path.stem})
    return ids


def _json_ids(directory: Path, pattern: str, key: str, unread: list[str]) -> set[str]:
    """`key` of every matching file under `directory`, subfolders included: factions.csv may list a path one folder down
    (Roider Union 2.3.1: data/world/factions/roider_mining/roider_dust.faction)."""
    ids: set[str] = set()
    for path in sorted(directory.rglob(pattern)) if directory.is_dir() else ():
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict):
            unread.append(f"{path.name} cannot be read, so its {key} is not known")
        elif isinstance(data.get(key), str) and data[key].strip():
            ids.add(data[key].strip())
    return ids


def faction_file_ids(directory: Path) -> set[str]:
    return _json_ids(directory, "*.faction", "id", [])


def _strings(value: object) -> Iterator[str]:
    """Every text in a JSON value, the keys of its objects included."""
    if isinstance(value, str):
        yield value.strip()
    elif isinstance(value, dict):
        yield from value
        for inner in value.values():
            yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)


_SPEC_TABLES = {  # kind: spec files, the key of their id, the table that must have a row for them
    "hull": ("*.ship", "hullId", "data/hulls/ship_data.csv"),
    "weapon": ("*.wpn", "id", "data/weapons/weapon_data.csv"),
}
_FACTIONS = "data/world/factions/factions.csv"


def _rows_of(path: Path) -> list[dict[str, str]]:
    """A table's rows as the game's own parser reads them (header cells trimmed, a space before a quote); none when it is absent."""
    try:
        return loader_rows(path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return []  # no such table in this folder: most mods have only some of them


def own_faction_names(data: Path) -> set[str]:
    """Every name the mod's own .faction files hold: an id of them that nothing declares was never there, so no update took it away."""
    files = sorted((data / "world" / "factions").rglob("*.faction"))
    return {name for path in files for name in _strings(_load_lenient_json_file(path))}


class LoadedContent:
    """The ids the game has after loading the core (first) and the save's mods together. A `.ship` or `.wpn` without a row in
    ship_data.csv or weapon_data.csv is dropped (RC8-123), a faction exists when a factions.csv lists its file, and a table a mod's
    `replace` list names counts only as far as that mod has it (RC8-78)."""

    def __init__(self, folders: list[Path]) -> None:
        from bridgeforge.conversion_checks import replace_list

        self.folders = [Path(folder) for folder in folders]
        self.replaced = {name: folder for folder in self.folders[1:] for name in replace_list(folder)}

    def _tables(self, name: str) -> list[Path]:
        owner = self.replaced.get(name)
        return [folder / name for folder in ([owner] if owner is not None else self.folders)]

    def _rows(self, name: str) -> set[str]:
        return {value for path in self._tables(name) for row in _rows_of(path) if (value := row.get("id", "").strip())}

    def ids(self) -> dict[str, set[str]]:
        found = {"hullmod": self._rows("data/hullmods/hull_mods.csv"), "wing": self._rows("data/hulls/wing_data.csv")}
        for kind, (pattern, key, table) in _SPEC_TABLES.items():
            specs = set().union(*(_json_ids(folder / "data", pattern, key, []) for folder in self.folders))
            found[kind] = specs & self._rows(table)
        found["hull"] |= set().union(*(_json_ids(folder / "data", "*.skin", "skinHullId", []) for folder in self.folders))
        return found

    def factions(self) -> dict[str, dict[str, set[str]]]:
        """Each faction's id -> the names its loaded files hold under each of their keys (`priorityShips`: hull ids and tags). A mod's file
        for a faction of another one need not repeat the id."""
        listed = {row.get("faction", "").strip().replace("\\", "/").lstrip("/") for path in self._tables(_FACTIONS) for row in _rows_of(path)}
        found: dict[str, dict[str, set[str]]] = {}
        for name in sorted(listed - {""}):
            files = [data for folder in self.folders if (folder / name).is_file() and isinstance(data := _load_lenient_json_file(folder / name), dict)]
            named: dict[str, set[str]] = {}
            for key, value in (pair for data in files for pair in data.items()):
                named.setdefault(key, set()).update(_strings(value))
            for data in files:
                if isinstance(data.get("id"), str):
                    found[data["id"].strip()] = named
        return found


def collect_mod_id_universe(mod_dir: Path, unread: list[str] | None = None) -> dict[str, set[str]]:
    """A mod's declared ids, grouped by category. See `save_content_compat`'s docstring for the file layout. What could not be read
    is added to `unread`: the ids in it are missing from the answer."""
    from .save_class_index import mod_root

    data = mod_root(Path(mod_dir).expanduser().resolve()) / "data"
    unread = [] if unread is None else unread
    universe = {category: _declared_and_stems(data / folder, suffix, key, unread) for category, (folder, suffix, key) in _CATEGORY_FILES.items()}
    universe["hull"] |= _json_ids(data / "hulls", "*.skin", "skinHullId", unread)
    universe |= {category: _table_ids(data / folder / name, unread) for category, (folder, name) in _CATEGORY_CSVS.items()}
    universe["faction"] = _json_ids(data / "world" / "factions", "*.faction", "id", unread)
    return universe


# Tables and spec files whose ids a save can hold too: abilities, submarkets, skills, ship systems, entities, planets, terrain.
_OTHER_CSV_FOLDERS = ("campaign", "characters", "shipsystems", "world")
_OTHER_JSON = ("config/custom_entities.json", "config/planets.json", "campaign/*.json")


def other_data_ids(mod_dir: Path, unread: list[str] | None = None) -> set[str]:
    """Every id of the mod's remaining campaign data (abilities, submarkets, skills, planets, terrain, entities): they have no
    category of their own. `unread` as in `collect_mod_id_universe`."""
    data = Path(mod_dir) / "data"
    unread = [] if unread is None else unread
    own_tables = {name for _folder, name in _CATEGORY_CSVS.values()}
    ids: set[str] = set()
    for folder in _OTHER_CSV_FOLDERS:
        for path in sorted((data / folder).rglob("*.csv")) if (data / folder).is_dir() else ():
            if path.name in own_tables:
                ids |= game_ids(path)  # collect_mod_id_universe says when it cannot be read
            elif path.name != "rules.csv":  # rule ids are not saved
                ids |= _table_ids(path, unread, path.name in _ID_TABLES)
    for pattern in _OTHER_JSON:
        for path in sorted(data.glob(pattern)):
            loaded = _load_lenient_json_file(path)
            if isinstance(loaded, dict):
                ids |= {str(key) for key in loaded}
            else:
                unread.append(f"{path.name} cannot be read, so its ids are not known")
    return ids


def all_ids(universe: dict[str, set[str]]) -> set[str]:
    return set().union(*universe.values())


# Where a save keeps an id. NO_PLACE: any other text, which can hold an id by chance. LISTED: the places of the first checks (faction
# lists, cargo, hull mods, markets). HELD: the places found by comparing the game's 1,211 attribute aliases (javap of 0.98.5a-RC10
# CampaignGameManager and CoreLifecyclePluginImpl) with every declared id in three real saves (InnonDeneb, AknaNivose and
# NolanElektra, 2026-12-29): every value there was declared by the core or an enabled mod, slot names ("WS 003") and generated
# `<hull>_Hull` names aside. What the game does when one of these is undeclared was not tried.
# Not a place, though ids stand there: `s=` of a stat change (`fMs`, `fBs`), which is free text ("core_base", "ind_population_1").
NO_PLACE, LISTED, HELD = 0, 1, 2
Place = int

_ID_LISTS = frozenset({
    "knownShips", "knownFighters", "knownWeapons", "knownHullMods", "knownIndustries", "shipsWhenImporting",
    "priorityShips", "priorityFighters", "priorityWeapons", "priorityHullMods",
    "hullMods", "sMods", "permaMods", "wings", "variant", "hullSpec",  # the field names; the game writes the next line's aliases
    "hM", "pM", "suM", "wng", "cond", "suppressedConditions",
})
# Elements and attributes: (element, attribute), and attributes that hold an id on every element.
_ID_ATTRIBUTES = {
    **dict.fromkeys((("FMmbr", "sid"), ("MCon", "i"), ("COMkt", "c"), ("special", "i"), ("d", "i"), ("d", "d")), LISTED),
    **dict.fromkeys((("CampaignTerrain", "type"), ("Submarket", "s"), ("x", "f"), ("c", "i"), ("SLvl", "sid"), ("CQD", "c"),
                     ("CargoManifestSpecialData", "c")), HELD),
}
_ID_ATTRIBUTE_NAMES = {**dict.fromkeys(("hId", "fid", "fId", "nSf", "nFF"), LISTED), **dict.fromkeys(("vId", "hVId", "tid", "dC"), HELD)}
_ID_LEAVES = {**dict.fromkeys(("factionId", "factionIdOne", "factionIdTwo"), LISTED),
              **dict.fromkeys(("originalVariant", "abilityId", "aiCoreId"), HELD)}
_LEAVES_UNDER = {  # (element around it, element)
    ("CIStack", "d"): LISTED, ("Plnt", "type"): HELD, ("f", "type"): HELD, ("t", "type"): HELD, ("Faction", "id"): HELD, ("ow", "id"): HELD,
}
_HELD_LISTS = frozenset({"abilities", "commanderSkills", "surveyed", "illegal", "overriddenHulls"})  # `<name><st>`
_HELD_MAPS = frozenset({"wpn", "sM", "abilities", "abilityAI", "comp", "repData", "factions", "hullFrequency"})  # `<name><e><st>`
# Faction relations are stored as "<factionA>_<factionB>" keys (e.g. exigency_hegemony), which look like mod-prefixed ids but
# are not data ids at all (PRB-2: 50+ false "missing" entries).
_SKIP_LISTS = {"relations"}
# XStream's own attributes hold object numbers and class names; sN, n and dN hold a ship's, entity's or variant's display name.
_NO_ID_ATTRIBUTES = frozenset({"z", "ref", "cl", "class", "defined-in", "enum-type", "resolves-to", "sN", "n", "dN"})


def may_be_no_id(element: Element, value: str) -> bool:
    """Whether `value` stands in a LISTED place that holds other things than declared ids too: a fleet member's `sid` names a variant
    the game made up (`286a_0`, `lasher_93e8`), and `d` is a duration or a whole JSON text (real saves, 2027-01-01)."""
    return value in ((element.attrs.get("sid"),) if element.tag == "FMmbr" else (element.attrs.get("d"),) if element.tag == "d" else ())


def is_plain_word(value: str) -> bool:
    """`station`, `military`: an id that other text can equal by chance, so only an id place shows that it is one."""
    return value.isalpha() and value.islower()


def _leaf_place(element: Element) -> Place:
    path = element.path
    if element.tag == "st":
        if not _ID_LISTS.isdisjoint(path):
            return LISTED
        return HELD if path[-2] in _HELD_LISTS or path[-2] == "e" and path[-3] in _HELD_MAPS else NO_PLACE
    if path[-3:] == ("Submarket", "f", "id"):
        return HELD
    return _ID_LEAVES.get(element.tag) or _LEAVES_UNDER.get((path[-2], path[-1]), NO_PLACE)


def element_values(element: Element) -> Iterator[tuple[str, Place, bool]]:
    """Yield (value, place, a string entry of a list) for every attribute and leaf text of `element` that can hold an id. With a
    `place` other than NO_PLACE the value is an id, so one that nothing declares is a dropped one."""
    path = element.path
    if not _SKIP_LISTS.isdisjoint(path):
        return
    for name, value in element.attrs.items():
        if name in _NO_ID_ATTRIBUTES:
            continue
        place = _ID_ATTRIBUTE_NAMES.get(name) or _ID_ATTRIBUTES.get((element.tag, name), NO_PLACE)
        yield value, LISTED if name == "id" and path[-2:-1] == ("industries",) else place, False
    if element.text:
        yield element.text, _leaf_place(element) if len(path) > 2 else NO_PLACE, element.tag == "st"

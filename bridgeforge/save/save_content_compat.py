from __future__ import annotations

from pathlib import Path
from typing import Callable

from .save_compat import _mod_id, _resolve_save_path, check_save_compat, unknown_owners
from .save_class_index import mod_root
from .save_ids import LISTED, NO_PLACE, Place, all_ids, collect_mod_id_universe, element_values, is_plain_word, may_be_no_id, other_data_ids, own_faction_names
from .save_reader import Element, SaveReadError, iter_elements, parse_descriptor

"""Save/build **data id** compatibility check (roadmap P3b-E) and removal safety (P3b-I).

`save_compat` resolves *class* references. This module extends the same idea to the plain
**string data ids** a save stores directly -- hull, variant, wing, weapon, hullmod, faction,
commodity, industry, market-condition and special-item ids -- which `save_compat` correctly
reports `UNKNOWN` for (confirmed on the SEEKER save: its footprint there is text content, not
live class references; see `docs/REVIVAL_ASSURANCE_PLAN.md` P3b-B).

## Where these ids live in a real save (verified)

`save_ids` lists the places (the shapes of a real 0.98.5a save, 2026-12-29): market conditions `<MCon i=>`, industries' `id=`,
commodities `<COMkt c=>`, cargo `<CIStack><d>`, special items `<d i=>`, hull mods in `<hM>`/`<pM>`, wings in `<wng>`, factions in
`fid=`, `nSf=` and `<factionId>`, hulls in `hId=`. An id of the mod counts as present wherever it stands, also in a place this
list does not know. Two shapes confirmed first, both from `save_TrangThisbe_*/campaign.xml` (a SEEKER save):
  - **Generic string-list entries**: `<st>ART_organicHull</st>`, `<st>threat_hullmod</st>`,
    `<st>dweller_hullmod</st>` -- XStream's tag for a `String` inside a `List`/array, used for
    hull ids, hullmod ids, and (per Starsector's own source layout) any other plain string id
    list a plugin stores.
  - **Fleet member attributes**: `<FMmbr ... sid="vanguard_Outdated" sN="CGR Bene Elohim" ...>`
    -- `sid` is the ship's *variant* id (confirmed against real `FMmbr` elements holding vanilla
    variant ids like `mudskipper_Standard`, `shepherd_Frontier`).

## Where a mod's own id universe comes from (verified against SEEKER, Exigency, and vanilla-core)

Each category is read from a fixed, confirmed file layout under `<mod_dir>/data/`:
  - hull ids: filename stems of `hulls/*.ship` and `.ship`'s own `"hullId"` (variants and weapons
    likewise), plus the declared
    `skinHullId` of `hulls/**/*.skin` files. A skin creates a real hull id even though it has no
    matching `.ship` file (Flu-X uses these in its knownShips and market fleet members).
  - variant and wing ids: filename stems of `variants/*.variant` (wings are stored as variant
    files too; this module does not try to tell a wing variant from a ship variant, since both
    share one id namespace in `FMmbr`-style references).
  - weapon ids: filename stems of `weapons/*.wpn`.
  - hullmod ids: the `id` column of `hullmods/hull_mods.csv`.
  - faction ids: the `id` field of each `world/factions/*.faction` file (lenient JSON, e.g.
    `id:"hegemony"` with an unquoted key -- confirmed readable by `scanner._load_lenient_json_file`).
  - commodity/industry/market-condition/special-item ids: the `id` column of
    `campaign/commodities.csv`, `campaign/industries.csv`, `campaign/market_conditions.csv`,
    `campaign/special_items.csv` respectively (all confirmed present with an `id` column in the
    real vanilla core install).
A directory or file that doesn't exist for a given mod (e.g. a mod with no factions) contributes
an empty set for that category rather than an error.

## Attribution discipline

Same principle as `save_compat`: a save token is only ever claimed as "this mod's" when it
exactly matches one of the mod's own collected ids, and is not an id the core declares too: a
mod that replaces a vanilla file leaves nothing of its own in a save. For a token that matches *neither* the mod's
nor (when `vanilla_core` is given) vanilla's id universe, this module falls back to a **prefix
heuristic** -- every distinct `foo_` prefix (up to and including the first `_`) seen among the
mod's own ids -- to catch an id the build has since **removed entirely** (so it has no surviving
id to match; a prefix the core's ids share is no evidence), the data-id analogue of `save_compat`'s surviving-package rule for removed classes.
A prefix is a guess at the owner, so such an id is `missing` only when nobody else can own it: a mods folder is given (`mods_dir`), every
mod the save ever had is in it and could be read, and neither the core nor another mod has the prefix. Otherwise it is listed under
`unattributed_prefix_matches`, with `id_place` true (`open_ids` names those), and the status is REVIEW.
A token matching no prefix either is reported only where nothing but an id can stand (`undeclared_ids`); most `<st>` strings are not
data ids, and enumerating every unattributable string would be too noisy to be useful.
"""

NO_IDS = "the mod declares no data id"
EFFECT = ("that a dropped id stops the load was seen for hulls in a faction's lists only (RC8-43); for the other places what the game does "
          "is not known")
NOT_COVERED = ("not looked at: fields of the mod's classes, persistent data and memory keys that do not carry the mod's id, and what other "
               "mods do without it")
NO_CORE = "no core was given, so ids the mod shares with the game were counted as the mod's"


def _categorize(token: str, universe: dict[str, set[str]]) -> str:
    return next((category for category, ids in universe.items() if token in ids), "unknown")


def _prefixes(ids: set[str]) -> set[str]:
    return {id_.split("_", 1)[0] + "_" for id_ in ids if "_" in id_}


class _ContentScan:
    """The ids of one mod in one save, fed element by element."""

    def __init__(self, universe: dict[str, set[str]], other: set[str], elsewhere: set[str], owner_known: bool, authored: set[str]) -> None:
        self.universe, self.elsewhere, self.owner_known = universe, elsewhere, owner_known
        self.own = all_ids(universe) - elsewhere
        self.other = other - elsewhere - self.own
        self.hulls = universe["hull"] - elsewhere
        self.prefixes = _prefixes(self.own | self.other)
        self.other_prefixes = _prefixes(elsewhere)
        self.shared_prefixes = self.prefixes & self.other_prefixes
        self.plain_words: set[str] = set()
        self.effect_unknown = True  # until an id is missing from a place of the first checks
        self.present: dict[str, dict] = {}
        self.missing: dict[str, dict] = {}
        self.unattributed: dict[str, dict] = {}
        self.undeclared: dict[str, dict] = {}
        self.authored = authored
        self.others: set[str] = set()  # ids nobody declares with the prefix of the game or another mod

    def feed(self, element: Element) -> None:
        for value, place, entry in element_values(element):
            if value in self.own or place and value in self.other:
                self._feed_own(value, place, entry, element)
            elif value in self.elsewhere or not (place or entry):
                continue
            elif "_" in value and self._feed_unknown(value, place, element):
                continue
            elif not value or place != LISTED or not self.owner_known or may_be_no_id(element, value):
                continue
            elif value.split("_", 1)[0] + "_" in self.other_prefixes:
                self.others.add(value)
            else:
                self._add(self.undeclared, value, element)

    def _feed_own(self, value: str, place: Place, entry: bool, element: Element) -> None:
        if not place and is_plain_word(value):
            if value not in ("true", "false"):
                self.plain_words.add(value)
        elif place or entry or not value.isdigit():
            self._add(self.present, value, element, category="other" if value in self.other else _categorize(value, self.universe))

    def _feed_unknown(self, value: str, place: Place, element: Element) -> bool:
        """Whether the name was settled: as generated, as the mod's, or as one with its prefix."""
        # Starsector can save a market ship under its generated <hull>_Hull variant id, and a damaged one under its generated
        # <hull>_default_D hull id (a sound Nomads save, 2026-12-29). Neither has a file, but the base hull is present and the game
        # rebuilds it.
        hull = value.removesuffix("_Hull").removesuffix("_default_D")
        prefix = value.split("_", 1)[0] + "_"
        if hull in self.hulls:
            self._add(self.present, value, element, category="generated_variant" if value.endswith("_Hull") else "generated_hull")
        elif hull != value and hull in self.elsewhere:
            return True
        elif prefix not in self.prefixes or not place and prefix in self.shared_prefixes:
            return False
        elif place and self.owner_known and prefix not in self.shared_prefixes:
            self._add(self.missing, value, element)
            self.effect_unknown &= place != LISTED or value in self.authored
        else:
            self._add(self.unattributed, value, element, id_place=False)
            self.unattributed[value]["id_place"] |= place != NO_PLACE
        return True

    def status(self) -> str:
        if self.missing and not self.effect_unknown:
            return "WILL_FAIL"
        if self.missing or self.undeclared or any(row["id_place"] for row in self.unattributed.values()):
            return "REVIEW"
        return "LOADS" if self.present else "UNKNOWN"

    @staticmethod
    def _add(found: dict[str, dict], value: str, element: Element, **more: object) -> None:
        entry = found.setdefault(value, {**more, "occurrences": 0, "sample_path": "/" + "/".join(element.path)})
        entry["occurrences"] += 1


def _ids_elsewhere(save: Path, mod_id: str | None, vanilla_core: Path | None, mods_dir: Path | None) -> tuple[set[str], list[str], list[str]]:
    """(ids the core and the save's other mods declare, notes, why another mod may own an id with this mod's prefix)."""
    ids: set[str] = set()
    notes: list[str] = []
    doubts = unknown_owners(save, mods_dir, mod_id)
    if vanilla_core is None:
        notes.append(NO_CORE)
        doubts.append("no core was given")
    else:
        ids |= all_ids(collect_mod_id_universe(vanilla_core)) | other_data_ids(vanilla_core)
        if not ids:
            notes.append(f"no data id was found in the core {vanilla_core}, so ids the mod shares with the game were counted as the mod's")
    if mods_dir is not None:
        from .save_compat import enabled_mod_folders

        for other, folder in enabled_mod_folders(save, mods_dir, notes).items():
            if other == mod_id:
                continue
            unread: list[str] = []
            root = mod_root(folder)
            ids |= all_ids(collect_mod_id_universe(root, unread)) | other_data_ids(root, unread)
            doubts += [f"{other}: {text}" for text in unread]
    return ids, notes, doubts


def _scan(save: Path, mod_dir: Path, vanilla_core: Path | None, mods_dir: Path | None, also: Callable[[Element], None] | None = None) -> dict:
    """check_save_content; `also` sees every element of the same pass."""
    campaign_xml = _resolve_save_path(Path(save))
    mod_dir = Path(mod_dir).expanduser().resolve()
    mod_id = _mod_id(mod_dir)
    unread: list[str] = []
    universe, other = collect_mod_id_universe(mod_dir, unread), other_data_ids(mod_root(mod_dir), unread)
    elsewhere, notes, doubts = _ids_elsewhere(campaign_xml, mod_id, vanilla_core, mods_dir)
    scan = _ContentScan(universe, other, elsewhere, owner_known=not (doubts or unread), authored=own_faction_names(mod_root(mod_dir) / "data"))
    for element in iter_elements(campaign_xml):
        scan.feed(element)
        if also is not None:
            also(element)
    if not all_ids(universe) | other:
        notes.append(NO_IDS)
    if scan.others:
        notes.append(f"{len(scan.others)} id(s) nobody declares have the prefix of the game or of another mod, so they are theirs to check: " + ", ".join(sorted(scan.others)[:8]))
    named = sorted(scan.authored & set(scan.missing))
    if named:
        notes.append("the mod's own faction files name these, so the game had them from the first start of the campaign: " + ", ".join(named[:8]))
    status = scan.status()
    if status in ("WILL_FAIL", "REVIEW"):
        notes += [EFFECT, *doubts]
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_CONTENT_COMPAT",
        "save": str(campaign_xml),
        "mod_dir": str(mod_dir),
        "mod_id": mod_id,
        "status": status,
        "ids_indexed": len(all_ids(universe)),
        "present": {"count": len(scan.present), "ids": _rows(scan.present)},
        "missing": _rows(scan.missing),
        # Mod-prefixed names that may be another mod's (`id_place`: the name stands where an id stands), or stand outside the id
        # places (runtime-created market ids, memory keys...): reported for review, never a load failure on their own.
        "unattributed_prefix_matches": _rows(scan.unattributed),
        "open_ids": [row["id"] for row in _rows(scan.unattributed) if row["id_place"]],
        # Ids nobody declares, without the prefix of this or any other mod, in a place that holds only ids (`save_ids.LISTED`); listed
        # only when every mod of the save and the core were read.
        "undeclared_ids": [row["id"] for row in _rows(scan.undeclared)],
        "plain_words": sorted(scan.plain_words),
        "unread": unread,
        "notes": [*notes, *unread],
    }


def _rows(found: dict[str, dict]) -> list[dict]:
    return [{"id": token, **entry} for token, entry in sorted(found.items())]


def check_save_content(save: Path, mod_dir: Path, *, vanilla_core: Path | None = None, mods_dir: Path | None = None) -> dict:
    """Check whether a save's referenced data ids for `mod_dir`'s mod are present in its data.

    Returns `status`, `present` (ids matched to the mod, by category), `missing` (ids of the mod that stand where an id stands but are
    absent from its data) and `unattributed_prefix_matches` (names with the mod's prefix that may be another mod's):
    - WILL_FAIL: an id is missing from one of the places checked first (`save_ids.LISTED`);
    - REVIEW: an id is missing from another place, or one that may be the mod's is declared by nobody (`undeclared_ids` when it does
      not even have the mod's prefix);
    - LOADS: ids of the mod are there and all are declared; UNKNOWN: none is there.
    `mods_dir`, the mods folder the save is loaded with, tells the mod's ids from other mods'; nothing is `missing` without it.
    """
    return _scan(save, mod_dir, vanilla_core, mods_dir)


_PERSISTENT = frozenset({"persistentData", "pDat"})  # the sector's and a location's map of data mods keep


class _Traces:
    """What else of a mod a save can hold: memory keys, ids of its other data, paths of its graphics."""

    def __init__(self, mod_dir: Path, mod_id: str | None, vanilla_core: Path | None) -> None:
        self.root = mod_root(mod_dir)
        self.core = vanilla_core
        self.needle = f"${mod_id}" if mod_id else None
        self.mod_id = mod_id
        self.other = other_data_ids(self.root) - (other_data_ids(vanilla_core) if vanilla_core is not None else set())
        self.plain_words: set[str] = set()
        self.memory: list[dict] = []
        self.ids: dict[str, str] = {}
        self.files: dict[str, bool] = {}

    def feed(self, element: Element) -> None:
        for name, value in (*element.attrs.items(), (element.tag, element.text or "")):
            if self.needle and self.needle in value:
                self.memory.append({"field": name, "value": value, "path": "/" + "/".join(element.path)})
            elif self.mod_id and value.startswith(self.mod_id) and not _PERSISTENT.isdisjoint(element.path):
                self.memory.append({"field": name, "value": value, "path": "/" + "/".join(element.path)})
            if value.startswith("graphics/") and value not in self.files:
                self.files[value] = self._is_own_file(value)
        for value, place, _entry in element_values(element):
            if value in self.other and not place and is_plain_word(value):
                self.plain_words.add(value)
            elif value in self.other and not value.isdigit():
                self.ids.setdefault(value, "/" + "/".join(element.path))

    def _is_own_file(self, name: str) -> bool:
        if ".." in name or ":" in name:
            return False
        return (self.root / name).is_file() and not (self.core is not None and (Path(self.core) / name).is_file())


def _dependants(save: Path, mod_id: str | None, mods_dir: Path | None) -> tuple[list[str], list[str]]:
    """(the save's enabled mods that need this one, by its own descriptor or, with `mods_dir`, by their mod_info.json now; what could
    not be told)."""
    from bridgeforge.mod_files import read_mod_info

    from .save_compat import enabled_mod_folders

    try:
        enabled = parse_descriptor(save)["enabled_mods"]
    except SaveReadError as exc:
        return [], [f"the save's mod list could not be read, so the mods that need this one are not known ({exc})"]
    needed = {str(mod.get("id")): (str(mod.get("name") or mod.get("id")), set(mod["dependencies"])) for mod in enabled}  # type: ignore[attr-defined]
    for other, folder in enabled_mod_folders(save, mods_dir, []).items() if mods_dir is not None else ():
        listed = (read_mod_info(folder) or {}).get("dependencies")
        needed[other][1].update(str(row.get("id")) for row in (listed if isinstance(listed, list) else []) if isinstance(row, dict))
    return sorted(name for other, (name, needs) in needed.items() if mod_id in needs and other != mod_id), []


def _removal_reasons(compat: dict, content: dict, traces: _Traces, dependants: list[str]) -> list[str]:
    files = sorted(name for name, own in traces.files.items() if own)
    others = sorted(set(traces.ids) - {row["id"] for row in content["present"]["ids"]})
    found = (
        (len(dependants), "enabled mod(s) of the save need this one: " + ", ".join(dependants)),
        (compat["referenced"]["count"], "referenced class(es) still present in the save"),
        (len(compat["missing"]), "class reference(s) the save needs are already missing from this build"),
        (content["present"]["count"], "content id(s) still referenced (hulls/variants/weapons/hullmods/factions/...)"),
        (len(content["missing"]), "content id(s) the save needs are already missing from this build"),
        (len(others), "other data id(s) still referenced: " + ", ".join(others[:5])),
        (len(files), "graphics file(s) of the mod still named: " + ", ".join(files[:3])),
        (len(traces.memory), "memory or persistent data key(s) carrying the mod's id"),
    )
    return [f"{count} {text}" for count, text in found if count]


def removal_safety(save: Path, mod_dir: Path, *, vanilla_core: Path | None = None, mods_dir: Path | None = None) -> dict:
    """Everything a save still depends on for one mod: the mods that need it, classes, content ids, memory keys, other data ids and
    graphics files.

    **Internal-only tooling.** Whether a "can I remove this mod mid-campaign?" answer should ever
    be exposed to players is an open question noted in
    `docs/P3B_SAVE_TOOLING_RECOMMENDATIONS.md` (#3) -- this function is for BridgeForge's own use
    (understanding what a mod really leaves in a campaign) until the owner decides otherwise.

    `UNSAFE` when any of these is found, with `reasons` listing exactly what still depends on the mod. `SAFE_TO_REMOVE` when all
    were looked for and none was found. `UNKNOWN`, with `unchecked` saying why, when nothing of the mod could be looked for (no class,
    no id and no mod id), a part of it could not be read, or the save's mod list is absent. `not_covered`
    says what the answer never covers. A mod or jar that cannot be read at all raises SaveCompatError.
    """
    campaign_xml = _resolve_save_path(Path(save))
    mod_dir = Path(mod_dir).expanduser().resolve()
    compat = check_save_compat(campaign_xml, mod_dir, vanilla_core=vanilla_core, mods_dir=mods_dir)
    mod_id = compat["mod_id"]
    traces = _Traces(mod_dir, mod_id, vanilla_core)
    content = _scan(campaign_xml, mod_dir, vanilla_core, mods_dir, also=traces.feed)
    dependants, unchecked = _dependants(campaign_xml, mod_id, mods_dir)

    unchecked += [*compat["index_notes"], *content["unread"]]
    if not (compat["classes_indexed"] or content["ids_indexed"] or traces.other or mod_id):
        unchecked.append(f"nothing of a mod was found in {mod_dir}: no class, no data id, no mod id")
    elif mod_id is None:
        unchecked.append("the mod has no readable id, so its memory keys were not looked for")
    words = sorted({*content["plain_words"], *traces.plain_words} - {row["id"] for row in content["present"]["ids"]} - set(traces.ids))
    if words:
        unchecked.append("ids of the mod that are ordinary words stand in the save where any text can stand: " + ", ".join(words[:5]))
    reasons = _removal_reasons(compat, content, traces, dependants)
    notes = [note for note in content["notes"] if note not in (NO_IDS, EFFECT, *content["unread"])]
    prefixed = [row["id"] for row in content["unattributed_prefix_matches"]]
    prefixed += [row["reference"] for row in compat["limitations"] if row["package_of_this_mod"]]
    if prefixed:
        notes.append(f"{len(prefixed)} name(s) start like the mod's ids or classes but are not in it, so removing it does not change them: " + ", ".join(prefixed[:5]))
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_REMOVAL_SAFETY",
        "internal_only": True,
        "save": str(campaign_xml),
        "mod_dir": str(mod_dir),
        "mod_id": mod_id,
        "class_compat": compat,
        "content_compat": content,
        "memory_keys": traces.memory,
        "other_ids": [{"id": id_, "sample_path": path} for id_, path in sorted(traces.ids.items())],
        "graphics": sorted(name for name, own in traces.files.items() if own),
        "reasons": reasons,
        "dependants": dependants,
        "unchecked": unchecked,
        "not_covered": NOT_COVERED,
        "notes": notes,
        "status": "UNSAFE" if reasons else "UNKNOWN" if unchecked else "SAFE_TO_REMOVE",
    }

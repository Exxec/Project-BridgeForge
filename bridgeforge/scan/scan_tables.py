"""Table faults the game stops for at start-up, and spec files that name something no table or file defines (ROADMAP-3 106.3).

Every table below goes through one merge, `LoadingUtils` (RC8-97): it throws for a key repeated in one file and for a row that
does not reach a key column, and its parser throws for a quote left open. A row whose keys are all empty is dropped first."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from ..game_csv import LoaderTable, loader_table
from ..models import ScanResult
from .scan_common import _relative
from .scan_fire_sounds import _spec
from .scan_json import _csv_rows_by_id, _load_lenient_json_file
from .scan_references import _dependency_roots
from .scan_ships import _ship_file_index
from .scan_special_items import _JAVA_DOUBLE

_RULES = "data/campaign/rules.csv"
_PROCGEN = "data/campaign/procgen/"
# The key columns each loader passes (0.98.5a-RC10 SpecStore and the three spreadsheet loaders, javap 2026-12-28).
_KEYS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys((
        "data/weapons/weapon_data.csv", "data/hulls/ship_data.csv", "data/hulls/wing_data.csv", "data/hullmods/hull_mods.csv",
        "data/shipsystems/ship_systems.csv", "data/campaign/submarkets.csv", "data/campaign/market_conditions.csv",
        "data/campaign/abilities.csv", "data/campaign/industries.csv", "data/campaign/commodities.csv",
        "data/campaign/special_items.csv", "data/characters/skills/skill_data.csv", "data/characters/skills/aptitude_data.csv",
        "data/characters/personalities.csv", _PROCGEN + "star_gen_data.csv", _PROCGEN + "age_gen_data.csv",
        _PROCGEN + "objective_gen_data.csv", _PROCGEN + "location_gen_data.csv", _PROCGEN + "planet_gen_data.csv",
        _PROCGEN + "condition_gen_data.csv", _PROCGEN + "salvage_entity_gen_data.csv"), ("id",)),
    "data/strings/descriptions.csv": ("id", "type"),
    "data/world/factions/factions.csv": ("faction",),
    "data/world/generators.csv": ("className",),
    "data/missions/mission_list.csv": ("mission",),
    "data/campaign/person_missions.csv": ("mission id",),
    "data/campaign/bar_events.csv": ("bar event id",),
    _PROCGEN + "name_gen_data.csv": ("name", "tags"),
    _PROCGEN + "drop_groups.csv": ("commodity", "group"),
}
_SHIP_DATA = "data/hulls/ship_data.csv"
# Read with getInt or getDouble and no default (same classes). special_items.csv has its own check (RC8-84).
_REQUIRED_NUMBERS = {
    "data/hullmods/hull_mods.csv": ("cost_frigate", "cost_dest", "cost_cruiser", "cost_capital"),
    "data/hulls/wing_data.csv": ("refit", "num"),
    _SHIP_DATA: ("mass",),
    "data/campaign/commodities.csv": ("order", "stack size"),
}
_NAMED = 20
_FROM_CODE = " This was read from the game's code (RC8-97), not seen in a run."


def _capped(evidence: list[str]) -> list[str]:
    return evidence[:_NAMED] + ([f"... {len(evidence) - _NAMED} more"] if len(evidence) > _NAMED else [])


def _table(path: Path) -> LoaderTable | None:
    try:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
    except OSError:
        return None  # no such table; an unreadable file is the inventory's finding
    return loader_table(text, rules=path.name == "rules.csv")


def _scan_table_rows(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    # rules.csv and person_names.csv have their own checks for a repeated row, with fixers; only their quotes are looked at here.
    for relative in (*_KEYS, _RULES, "data/characters/person_names.csv"):
        path = root / relative
        table = _table(path)
        if table is None:
            continue
        if table.open_quote is not None:
            result.add(
                id="csv-quote-left-open", category="assets", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                explanation="This table has an odd number of quote marks, and the game's reader stops at start-up with 'Mismatched "
                            "quotes in the string'. An inch mark such as 6\" counts. The line below has the last quote; the stray one "
                            "is there or above it. Write a quote mark in the text as two (\"\")." + _FROM_CODE,
                file=_relative(root, path), evidence=[f"last-quote-line:{table.open_quote}"])
            continue  # from the stray quote on, rows and cells are not what the author wrote
        if relative in _KEYS:
            _scan_keys(root, result, path, table, _KEYS[relative])
            _scan_numbers(root, result, vanilla_core, path, table, _REQUIRED_NUMBERS.get(relative, ()))


def _scan_keys(root: Path, result: ScanResult, path: Path, table: LoaderTable, keys: tuple[str, ...]) -> None:
    short = [f"line:{row.line}" for row in table.rows if any(key not in row.cells for key in keys)]
    absent = [f"column-missing:{key}" for key in keys if key not in table.columns]
    if short:
        result.add(
            id="csv-row-without-key", category="assets", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
            explanation=f"A row ends before this table's key column ({', '.join(keys)}), so the game stops at start-up with 'JSONObject[...] "
                        "not found'. A heading or a note needs a # as the first character of its line; a line of spaces must be empty."
                        + _FROM_CODE,
            file=_relative(root, path), evidence=absent or _capped(short))
    counts = Counter(tuple(row.cells[key] for key in keys) for row in table.rows if all(key in row.cells for key in keys))
    repeats = [f"key:{' | '.join(key)}" for key, count in counts.items() if count > 1 and any(key)]
    if repeats:
        result.add(
            id="csv-duplicate-key", category="assets", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
            explanation="Two rows of this table have the same key, and the game stops at start-up with a Fatal 'Duplicate key' dialog. "
                        "Keep the row the mod means. Seen in runs for person_names.csv and rules.csv (GRP10B-20261005, "
                        "GRP10J-20261005); this table goes through the same code (RC8-97).",
            file=_relative(root, path), evidence=_capped(repeats))


def _scan_numbers(root: Path, result: ScanResult, vanilla_core: Path | None, path: Path, table: LoaderTable, columns: tuple[str, ...]) -> None:
    rows = [row.cells for row in table.rows if row.cells.get("id")] if columns else []
    if rows and path == root / _SHIP_DATA:
        hulls = _ship_file_index(root, vanilla_core)  # the game passes over the row of a hull that has no .ship
        rows = [row for row in rows if row["id"] in hulls]
    if not rows:
        return
    evidence = [f"column-missing:{column}" for column in columns if column not in table.columns]
    evidence += [f"{row['id'].strip() or '(spaces)'} {column}={row.get(column, '').strip() or 'blank'}" for row in rows
                 for column in columns if column in table.columns and not _JAVA_DOUBLE.fullmatch(row.get(column, ""))]
    if evidence:
        result.add(
            id="csv-required-number-missing", category="assets", severity="high", classification="REVIEW", confidence="HIGH",
            explanation="The game reads this column as a number and has no default for it, so a blank or a word stops it at start-up "
                        "('... is not a number'). Write the number the author meant." + _FROM_CODE,
            file=_relative(root, path), evidence=_capped(evidence))


def _specs(source: Path, folder: str, suffix: str) -> dict[str, dict]:
    """{file name: contents} of a folder's spec files. The game does not look in subfolders for these (C.o00000 lists one)."""
    found = {path.name: _load_lenient_json_file(path) for path in sorted((source / folder).glob(f"*{suffix}"))}
    return {name: data for name, data in found.items() if isinstance(data, dict)}


def _scan_spec_links(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """A ship system without a row in ship_systems.csv, and a gun or missile whose projectile no .proj file defines."""
    if vanilla_core is None:
        return
    below = [vanilla_core, *_dependency_roots(root, provider_roots)]
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    unsure = " A declared dependency may define it; confirm." if declares else ""
    _scan_system_rows(root, result, below, unsure)
    _scan_projectiles(root, result, below, unsure)


def _own_specs(root: Path, below: list[Path], folder: str, suffix: str) -> dict[str, dict]:
    """The mod's spec files, each laid over the files of the same path below it, as the game merges them."""
    own = _specs(root, folder, suffix)
    return {name: {key: value for layer in (*(_spec(source / folder / name) for source in below), data) for key, value in layer.items()}
            for name, data in own.items()}


def _scan_system_rows(root: Path, result: ScanResult, below: list[Path], unsure: str) -> None:
    own = _own_specs(root, below, "data/shipsystems", ".system")
    if not own:
        return
    rows = {ident for source in (root, *below) for ident in _csv_rows_by_id(source / "data/shipsystems/ship_systems.csv")}
    for name, spec in own.items():
        ident = spec.get("id")
        if not isinstance(ident, str) or ident.strip() in rows:
            continue
        result.add(
            id="ship-system-without-row", category="content", severity="high", classification="REVIEW", confidence="MEDIUM" if unsure else "HIGH",
            explanation="This ship system has no row in ship_systems.csv (a row that starts with # does not count), and the game stops at "
                        "start-up with 'Fatal: ship_systems.csv is missing systems'. Add the row, or leave the file out if nothing uses it."
                        + _FROM_CODE + unsure,
            file=f"data/shipsystems/{name}", evidence=[f"system:{ident}"])


def _scan_projectiles(root: Path, result: ScanResult, below: list[Path], unsure: str) -> None:
    places = ("data/weapons", "data/shipsystems/wpn")
    own = {f"{folder}/{name}": spec for folder in places for name, spec in _own_specs(root, below, folder, ".wpn").items()}
    guns = {file: spec for file, spec in own.items() if spec.get("specClass") in ("projectile", "pulse")
            and isinstance(spec.get("id"), str)}
    if not guns:
        return
    sources = (root, *below)
    # The game reads .proj files from these two folders only.
    projectiles = {spec.get("id") for folder in ("data/weapons/proj", "data/shipsystems/proj") for specs in
                   (_own_specs(root, below, folder, ".proj"), *(_specs(source, folder, ".proj") for source in below)) for spec in specs.values()}
    rows = {ident for source in sources for ident in _csv_rows_by_id(source / "data/weapons/weapon_data.csv")}
    for file, spec in guns.items():
        name = spec.get("projectileSpecId")
        if (isinstance(name, str) and name in projectiles) or spec["id"].strip() not in rows:
            continue  # without a row the game drops the weapon before it looks at the projectile
        result.add(
            id="weapon-projectile-undefined", category="weapons", severity="high", classification="REVIEW", confidence="MEDIUM" if unsure else "HIGH",
            explanation="This weapon fires a projectile that no .proj file in data/weapons/proj or data/shipsystems/proj defines, and the game "
                        "stops at start-up with 'Projectile spec for weapon [...] is null - most likely not found'."
                        + ("" if name else " This one has no projectileSpecId at all, which the game asks for by name.") + _FROM_CODE + unsure,
            file=file, evidence=[f"weapon:{spec['id']}", f"projectile:{name or '(no projectileSpecId)'}"])

"""Mod Atlas phase 1: facts from a mod's data files (CSV, factions, settings.json, rules.csv, missions).

A fact is one row: (kind, id, action, file, line, evidence, confidence). Data files are SAFE facts: the game
reads them as they stand. `overrides` (same id as vanilla) is decided later, once vanilla is indexed.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import NamedTuple

from bridgeforge.game_csv import loader_table
from bridgeforge.scan.scan_spec_files import spec_files
from bridgeforge.scan.scanner import _load_lenient_json_file


class Fact(NamedTuple):
    kind: str
    id: str
    action: str
    file: str
    line: int
    evidence: str
    confidence: str


# Data kinds whose ids can collide between mods (everything the DUP-DEFINE rule and `overrides` look at).
CSV_KINDS = {
    "data/hulls/ship_data.csv": "hull",
    "data/weapons/weapon_data.csv": "weapon",
    "data/hulls/wing_data.csv": "wing",
    "data/hullmods/hull_mods.csv": "hullmod",
    "data/hulls/hull_mods.csv": "hullmod",
    "data/shipsystems/ship_systems.csv": "system",
    "data/campaign/commodities.csv": "commodity",
    "data/campaign/industries.csv": "industry",
    "data/campaign/market_conditions.csv": "condition",
    "data/campaign/special_items.csv": "special_item",
    "data/campaign/submarkets.csv": "submarket",
    "data/campaign/abilities.csv": "ability",
    "data/characters/skills/skill_data.csv": "skill",
}
DATA_KINDS = frozenset(CSV_KINDS.values()) | {"faction", "mission", "variant", "rule"}
SETTINGS_PATH = "data/config/settings.json"
RULES_PATH = "data/campaign/rules.csv"
VALUE_SUMMARY_LIMIT = 120
UNREADABLE = "unreadable"
DATA_FILE_KIND = "data-file"
JSON_REFUSED = "cannot be read as the game's JSON"
# The fact kinds a file gives, by its path or suffix, so that a reader can tell which questions an unreadable one leaves open.
SETTINGS_KINDS = ("setting", "setting-list", "setting-path", "terrain")


def _sig(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8", "replace")).hexdigest()[:10]


def unreadable_fact(rel: str, kinds: tuple[str, ...], why: str, line: int = 0) -> Fact:
    """A data file, or part of one, the atlas could not read: whatever it defines of these kinds is not known. Without it an
    empty answer read as "defines nothing" (106.3)."""
    return Fact(DATA_FILE_KIND, rel, UNREADABLE, rel, line, f"kinds={','.join(kinds)} | {why}", "UNKNOWN")


def _read_csv(path: Path, rel: str, kind: str) -> tuple[list[tuple[int, list[str], dict[str, str]]], list[Fact]]:
    """((line, cells, row by lower-cased header) per row the game keeps, the unreadable facts), read as its own parser does: a row
    starting with `#` is dropped (RC8-47), a quote toggles anywhere in a cell (RC8-39), and a byte that is not UTF-8 becomes
    U+FFFD and the file is read on (RC8-63): one CP-1252 accent used to empty the whole table here."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return [], [unreadable_fact(rel, (kind,), f"{type(exc).__name__}: {exc.strerror or exc}")]
    table = loader_table(text, rules=kind == "rule")
    rows = [(row.line, list(row.cells.values()), {name.strip().lower(): cell.strip() for name, cell in row.cells.items()})
            for row in table.rows if any(cell.strip() for cell in row.cells.values())]
    if table.open_quote is None:
        return rows, []
    return rows, [unreadable_fact(rel, (kind,), "a quote opened on this line is never closed: no row from it on is read, and the "
                                                "game refuses the file (RC8-97)", table.open_quote)]


def _read_json(path: Path, rel: str, kinds: tuple[str, ...]) -> tuple[object | None, list[Fact]]:
    data = _load_lenient_json_file(path) if path.is_file() else None
    return data, [unreadable_fact(rel, kinds, JSON_REFUSED)] if data is None and path.is_file() else []


def _csv_facts(root: Path, rel: str, kind: str) -> list[Fact]:
    path = root / rel
    if not path.is_file():
        return []
    rows, unread = _read_csv(path, rel, kind)
    own_ids = {fields.get("id", "") for _, _, fields in rows}
    facts, seen = unread, set()
    for line, row, fields in rows:
        ident = fields.get("id", "")
        if not ident or ident.startswith("#") or ident in seen:  # as `game_csv.game_ids`: a label, not an id
            continue
        seen.add(ident)
        facts.append(Fact(kind, ident, "defines", rel, line, f"row sig={_sig(*row)}", "SAFE"))
        if kind == "industry":
            for column in ("upgrade", "downgrade"):
                target = fields.get(column, "")
                if target and target != ident and target not in own_ids:
                    facts.append(Fact(kind, target, "replaces", rel, line,
                                      f"{ident} lists {column}={target}: the chain points past it", "REVIEW"))
    return facts


def _rules_facts(root: Path) -> list[Fact]:
    path = root / RULES_PATH
    rows, facts = _read_csv(path, RULES_PATH, "rule") if path.is_file() else ([], [])
    for line, _row, fields in rows:
        trigger, conditions = fields.get("trigger", ""), fields.get("conditions", "")
        if not trigger:
            continue
        payload = _sig(fields.get("script", ""), fields.get("text", ""), fields.get("options", ""))
        ident = fields.get("id", "") or f"{trigger}#{line}"
        facts.append(Fact("rule", ident, "defines", RULES_PATH, line,
                          f"trigger={trigger} | conditions={conditions} | sig={payload}", "SAFE"))
    return facts


def _summary(value: object) -> str:
    if isinstance(value, dict):
        return f"dict:{len(value)} keys"
    if isinstance(value, list):
        return f"list:{len(value)} items"
    return json.dumps(value, ensure_ascii=False)[:VALUE_SUMMARY_LIMIT]


def _settings_facts(root: Path) -> list[Fact]:
    path = root / SETTINGS_PATH
    data, unread = _read_json(path, SETTINGS_PATH, SETTINGS_KINDS)
    if not isinstance(data, dict):
        return unread
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    facts = []
    for key, value in data.items():
        match = re.search(r'"' + re.escape(str(key)) + r'"\s*:', text)
        line = text.count("\n", 0, match.start()) + 1 if match else 0
        facts.append(Fact("setting", str(key), "sets", SETTINGS_PATH, line, _summary(value), "SAFE"))
        if isinstance(value, list):  # RC8 lists add to vanilla's (CLAUDE.md), so each element is an append, never an override
            facts += [Fact("setting-list", str(key), "appends", SETTINGS_PATH, line, json.dumps(item, ensure_ascii=False)[:VALUE_SUMMARY_LIMIT], "SAFE")
                      for item in value]
    graphics = data.get("graphics")
    terrain = graphics.get("terrain") if isinstance(graphics, dict) else None
    if isinstance(terrain, dict):  # settings.json graphics.terrain: the terrain sprite ids a terrain plugin draws with
        facts += [Fact("terrain", str(key), "defines", SETTINGS_PATH, 0, f"graphics.terrain sprite {_summary(value)}", "SAFE") for key, value in terrain.items()]
    from .atlas_registrations import setting_path_facts  # late: that module builds on this one

    return facts + setting_path_facts(data, text)


def _file_id_facts(root: Path, suffix: str, kind: str, id_key: str) -> list[Fact]:
    """One fact per file of this kind in the folders the game lists (RC8-100): the id inside the file, else the file stem. The game
    goes by the id inside: vanilla's hoplon_wing flies `hoplon_Escort`, which only khopesh_Bomber.variant declares (RC8-104)."""
    facts = []
    for path in spec_files(root, suffix):
        rel = path.relative_to(root).as_posix()
        data, unread = _read_json(path, rel, (kind,))
        ident = data.get(id_key) if isinstance(data, dict) else None
        facts += [Fact(kind, ident if isinstance(ident, str) and ident else path.stem, "defines", rel, 1, f"*{suffix} file",
                       "UNKNOWN" if unread else "SAFE"), *unread]
    return facts


def _planet_facts(root: Path) -> list[Fact]:
    data, unread = _read_json(root / "data" / "config" / "planets.json", "data/config/planets.json", ("planet-type",))
    return unread + [Fact("planet-type", str(key), "defines", "data/config/planets.json", 1, "planets.json key", "SAFE")
                     for key, value in (data.items() if isinstance(data, dict) else []) if isinstance(value, dict)]


def _faction_facts(root: Path) -> list[Fact]:
    folder = root / "data" / "world" / "factions"
    facts = []
    for path in sorted(folder.glob("*.faction")) if folder.is_dir() else []:
        rel = path.relative_to(root).as_posix()
        data, unread = _read_json(path, rel, ("faction",))
        facts += unread
        ident = data.get("id") if isinstance(data, dict) else None
        if isinstance(ident, str) and ident:
            facts.append(Fact("faction", ident, "defines", rel, 1, "faction file", "SAFE"))
        else:
            facts.append(Fact("faction", path.stem, "patches", rel, 1, "no id: merges into the faction named by the file",
                              "UNKNOWN" if unread else "SAFE"))
    return facts


def _folder_facts(root: Path) -> list[Fact]:
    facts = []
    missions = root / "data" / "missions"
    for path in sorted(missions.iterdir()) if missions.is_dir() else []:
        if path.is_dir():
            facts.append(Fact("mission", path.name, "defines", path.relative_to(root).as_posix(), 0, "mission folder", "SAFE"))
    return facts + _file_id_facts(root, ".variant", "variant", "variantId") + _file_id_facts(root, ".skin", "hull", "skinHullId")


def extract_data_facts(root: Path) -> list[Fact]:
    facts: list[Fact] = []
    for rel, kind in CSV_KINDS.items():
        facts.extend(_csv_facts(root, rel, kind))
    facts.extend(_rules_facts(root))
    facts.extend(_settings_facts(root))
    facts.extend(_faction_facts(root))
    facts.extend(_folder_facts(root))
    facts.extend(_file_id_facts(root, ".ship", "hull-file", "hullId"))
    facts.extend(_file_id_facts(root, ".wpn", "weapon-file", "id"))
    # Not in DATA_KINDS, as the other `-file` kinds: no `overrides`, no ATLAS-DUP-DEFINE.
    facts.extend(_file_id_facts(root, ".proj", "projectile-file", "id"))
    facts.extend(_planet_facts(root))
    from .atlas_registrations import custom_start_facts, marker, read_marker, spec_marker

    return facts + custom_start_facts(root) + [marker(), spec_marker(), read_marker()]

"""Ship variants a battle scenario brings along: may the game load them, and do they fit the hull? (ROADMAP-3 110.1)

A variant the game cannot read ends the start with a Fatal dialog, an hour into a night's queue. So each one is judged before: the fields a
`.variant` needs (RC8-114), a slot the hull has for every weapon, and no more vents or capacitors than its size takes.
"""
from __future__ import annotations

import re
from pathlib import Path

from .scan.scan_json import _load_lenient_json_file
from .scan.scan_spec_files import spec_files

HULL_MOD_LISTS = ("hullMods", "permaMods", "sMods", "sModdedBuiltIns", "suppressedMods")
MOST_FLUX_UNITS = {"FIGHTER": 5, "FRIGATE": 10, "DESTROYER": 20, "CRUISER": 30, "CAPITAL_SHIP": 50}  # RC8-114
_FILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,150}")


def shape_problems(variants: object) -> list[str]:
    """What the game's reader would throw on. The id becomes a file name in the rig; modules would name further variants."""
    if not isinstance(variants, list):
        return ["variants must be a list"]
    problems = []
    for number, variant in enumerate(variants, 1):
        if not isinstance(variant, dict) or not isinstance(variant.get("variantId"), str) or not _FILE_NAME.fullmatch(variant["variantId"]):
            problems.append(f"variant {number}: it needs a plain variantId of letters, digits, _ and -")
            continue
        problems += [f"variant {variant['variantId']}: {why}" for why in _faults(variant)]
    if not problems and len({variant["variantId"].casefold() for variant in variants}) != len(variants):
        problems.append("two variants have the same variantId")
    return problems


def _faults(variant: dict) -> list[str]:
    faults = [f"{key} must be a text" for key in ("displayName", "hullId") if not isinstance(variant.get(key), str)]
    faults += ["hullId is empty"] if variant.get("hullId") == "" else []  # an empty displayName is fine: 12 of the game's own have one
    faults += [f"{key} must be a whole number from 0" for key in ("fluxVents", "fluxCapacitors") if type(variant.get(key)) is not int or variant[key] < 0]
    faults += [f"{key} must be a list of ids" for key in ("wings", *HULL_MOD_LISTS) if not _ids(variant.get(key, []))]
    if variant.get("modules"):
        faults.append("modules are not supported")
    groups = variant.get("weaponGroups")
    if not isinstance(groups, list) or not all(isinstance(group, dict) and isinstance(group.get("weapons"), dict) and _ids(list(group["weapons"].values())) for group in groups):
        return [*faults, "weaponGroups must be a list of groups, each with its weapons by slot"]
    if any(group.get("mode") not in ("LINKED", "ALTERNATING") for group in groups):
        faults.append("a weapon group's mode is LINKED or ALTERNATING")
    slots = [slot for group in groups for slot in group["weapons"]]
    return faults + (["a slot is in two weapon groups"] if len(set(slots)) != len(slots) else [])


def _ids(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


class Hulls:
    """Size and slots of every hull in some folders, the game's first and the mods' after it: a later one replaces an earlier."""

    def __init__(self, roots: list[Path]) -> None:
        self._ships: dict[str, dict] = {}
        self._skins: dict[str, dict] = {}
        for root in roots:
            for suffix, key, index in ((".ship", "hullId", self._ships), (".skin", "skinHullId", self._skins)):
                for path in spec_files(root, suffix):
                    data = _load_lenient_json_file(path)
                    if isinstance(data, dict) and isinstance(data.get(key), str):
                        index[data[key]] = data

    def of(self, hull: str) -> tuple[str, set[str]] | None:
        """(size, slot ids), or None for a hull no file describes. A skin has its base hull's, less the slots it takes away."""
        gone: set[str] = set()
        seen: set[str] = set()
        while hull in self._skins and hull not in self._ships and hull not in seen:
            seen.add(hull)
            gone |= {str(slot) for slot in self._skins[hull].get("removeWeaponSlots") or []}
            hull = str(self._skins[hull].get("baseHullId"))
        ship = self._ships.get(hull)
        if ship is None:
            return None
        return str(ship.get("hullSize")).upper(), {str(slot["id"]) for slot in ship.get("weaponSlots") or [] if isinstance(slot, dict) and "id" in slot} - gone


def fit_problems(variants: list[dict], roots: list[Path]) -> list[str]:
    hulls = Hulls(roots) if variants else None
    problems = []
    for variant in variants:
        hull = hulls.of(variant["hullId"]) if hulls else None
        if hull is None:
            problems.append(f"no hull {variant['hullId']}")
            continue
        size, slots = hull
        missing = sorted({slot for group in variant["weaponGroups"] for slot in group["weapons"]} - slots)
        problems += [f"variant {variant['variantId']}: hull {variant['hullId']} has no slot {slot}" for slot in missing]
        most = MOST_FLUX_UNITS.get(size)
        if most is None:
            problems.append(f"hull {variant['hullId']}: size {size} is not one the game has")
        else:
            problems += [f"variant {variant['variantId']}: {variant[key]} {key}, a {size} takes {most}" for key in ("fluxVents", "fluxCapacitors") if variant[key] > most]
    return problems

"""`battle-scenario`: play fleet battles a file describes (ROADMAP-3 128.2).

Every new battle used to be a build of compiled Java. A scenario file names the fleets, the settings the first ship of one side carries
in turn, and how many rounds:

    {"schema_version": 1, "kind": "battle-scenario", "subject": "Missile Haywire", "why": "is any mark worth a slot?",
     "mods": ["lw_lazylib", "MagicLib", "exoticatechnologies", "exo_battle_adapter"],
     "fleets": [{"name": "MIXED", "ships": ["eagle_Balanced", "falcon_CS", "wolf_CS"]}],
     "settings": [{"values": {"mark": "NONE"}},
                  {"values": {"mark": "Lance"}, "adapter": "exotest.MarkAdapter", "adapter_value": "MissileHaywireLance"},
                  {"values": {"mark": "ITU"}, "hullmods": ["targetingunit"]}],
     "rounds": 2}

Each fleet fights its own mirror image. A setting's `ship`, a variant id, takes the first ship's place on the tested side only, so the other
side stays the same for every setting; `variants` holds ship variants no mod has, as their files would read (`variant_battles.py` writes
such a scenario from VoidSmith's fits). The first setting is the one the others are compared with. `check` refuses what the test mod
(`probe-mod/battle-mod`) cannot stage: an unknown key, a ship variant, hull mod or adapter class no listed mod has, a mod the rig lacks
or whose dependency is not listed. `play` installs the mod with the checked scenario, enables the listed mods and nothing else, plays,
and puts the rig's mod list back. `summary` compares the settings. The log's BALANCE lines are what `balance-record` reads.
Nothing here is ever recorded as a mod's validation, and no number of any mod is changed.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import statistics
from pathlib import Path
from typing import Any

from .game_csv import game_ids
from .linkage import _class_names
from .mod_files import jar_files, read_mod_info
from .paths import checkout_root
from .rig_guard import RigRefused, enabled_mods, place_test_mod, writable_rig
from .run_manifest import RIG_STATE_FILE, read_staging_state
from .safeio import atomic_write_json, atomic_write_text, safe_rmtree

MOD_ID, FOLDER, LABEL = "bf_battle", "bf-battle", "battle"
SOURCE = checkout_root() / "probe-mod" / "battle-mod" / MOD_ID
CONFIG = Path("data/config/bf_battle.json")
BEFORE = "enabled_mods.json.pre-battles.bak"  # there while the rig's own list is not back
SCHEMA_VERSION, MAX_BATTLES = 1, 400
DEFAULTS = {"first_round": 0, "rounds": 1, "battle_seconds": 300, "real_minutes": 60, "speed": 2}
_LIMITS = {"first_round": (0, 10_000), "rounds": (1, 100), "battle_seconds": (30, 1200), "real_minutes": (1, 600), "speed": (0.25, 4)}
_KEYS = {"schema_version", "kind", "subject", "why", "mods", "fleets", "settings", "variants", "benchmark", *DEFAULTS}
_HULL_MOD_LISTS = ("hullMods", "permaMods", "sMods")
_SETTING_KEYS = {"values", "hullmods", "adapter", "adapter_value", "ship"}
_WORD = re.compile(r"[A-Za-z0-9_.+-]+")  # a BALANCE line is split at blanks and `=`
_FILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,150}")
_POINTS = re.compile(r"\bBF-BATTLE\|POINTS\|ours=(\S+) theirs=(\S+)")
_BALANCE = re.compile(r"\bBF-BATTLE\|BALANCE\|(.+)$")
_FAIL = re.compile(r"\bBF-BATTLE\|FAIL\|(.+)$")
_PAIR = re.compile(r"(\w+)=(\S+)")
_FILES = (("variants", ".variant", "variantId", ""), ("hulls", ".ship", "hullId", "_Hull"), ("hulls", ".skin", "skinHullId", "_Hull"))  # a .variant names its hull too
RESULTS = frozenset("kept whole round side decided seconds left enemy_left ships enemy_ships missile_damage enemy_missile_damage other_damage enemy_other_damage went_home "
                    "enemy_went_home tested_died longest_step fleet".split())
ENOUGH = 6  # battles of a setting before a difference is called one


class ScenarioError(ValueError):
    pass


def _words(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(word, str) and word for word in value)


def _shape_problems(data: dict) -> list[str]:
    """What is wrong with the file by itself, before any mod is looked at."""
    problems = [f"unknown key {key}" for key in sorted(set(data) - _KEYS)]
    if data.get("schema_version") != SCHEMA_VERSION or data.get("kind") != "battle-scenario":
        problems.append(f"not a battle-scenario of version {SCHEMA_VERSION}")
    problems += [f"{key} must be said in words" for key in ("subject", "why") if not isinstance(data.get(key), str) or not data[key].strip()]
    if not _words(data.get("mods")):
        problems.append("mods must be a list of mod ids")
    for key, (low, high) in _LIMITS.items():
        value = data.get(key, DEFAULTS[key])
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high or (key in ("first_round", "rounds") and not isinstance(value, int)):
            problems.append(f"{key} must be from {low:g} to {high:g}")
    fleets = data.get("fleets")
    if not isinstance(fleets, list) or not fleets or not all(isinstance(f, dict) and set(f) == {"name", "ships"} and isinstance(f["name"], str) and _WORD.fullmatch(f["name"])
                                                             and _words(f["ships"]) and f["ships"] for f in fleets):
        problems.append("each fleet needs a name of one word and its ships (variant ids)")
    elif len({f["name"] for f in fleets}) != len(fleets):
        problems.append("two fleets have the same name")
    return problems + _variant_shape_problems(data.get("variants", [])) + _setting_problems(data.get("settings"))


def _variant_shape_problems(variants: object) -> list[str]:
    """An id becomes a file name in the rig, and modules would name further variants."""
    if not isinstance(variants, list) or not all(isinstance(v, dict) and isinstance(v.get("variantId"), str) and _FILE_NAME.fullmatch(v["variantId"]) and isinstance(v.get("hullId"), str)
                                                 and isinstance(v.get("weaponGroups", []), list) and all(isinstance(g, dict) and isinstance(g.get("weapons"), dict) for g in v.get("weaponGroups", []))
                                                 and all(isinstance(v.get(key, []), list) for key in ("wings", *_HULL_MOD_LISTS)) and not v.get("modules") for v in variants):
        return ["variants must hold ship variants as in their files, each with a plain variantId and a hullId, and no modules"]
    return ["two variants have the same variantId"] if len({v["variantId"].casefold() for v in variants}) != len(variants) else []


def _setting_problems(settings: object) -> list[str]:
    if not isinstance(settings, list) or len(settings) < 2:
        return ["there must be at least two settings: the first is what the others are compared with"]
    problems = []
    for number, setting in enumerate(settings, 1):
        values = setting.get("values") if isinstance(setting, dict) else None
        if not isinstance(values, dict) or not values or not all(isinstance(v, str) and _WORD.fullmatch(v) and re.fullmatch(r"\w+", k) and k not in RESULTS for k, v in values.items()):
            problems.append(f"setting {number}: values must name it in single words, and not as one of the measured numbers")
            continue
        problems += [f"setting {number}: unknown key {key}" for key in sorted(set(setting) - _SETTING_KEYS)]
        if "ship" in setting and (not isinstance(setting["ship"], str) or not setting["ship"]):
            problems.append(f"setting {number}: ship must be a variant id")
        if not _words(setting.get("hullmods", [])):
            problems.append(f"setting {number}: hullmods must be a list of ids")
        if ("adapter" in setting) != ("adapter_value" in setting) or not all(isinstance(setting.get(key, ""), str) for key in ("adapter", "adapter_value")):
            problems.append(f"setting {number}: adapter and adapter_value belong together")
    named = [json.dumps(s.get("values"), sort_keys=True) for s in settings if isinstance(s, dict)]
    if not problems and len(set(named)) != len(named):
        problems.append("two settings have the same values")
    if not problems and len({frozenset(s["values"]) for s in settings}) != 1:
        problems.append("every setting must give a value for the same names")
    return problems


def mod_folders(mods: Path) -> dict[str, tuple[Path, dict]]:
    found: dict[str, tuple[Path, dict]] = {}
    for folder in sorted(path for path in mods.iterdir() if path.is_dir()):
        info = read_mod_info(folder)
        if info and isinstance(info.get("id"), str):
            found.setdefault(info["id"], (folder, info))
    return found


def _missing_variants(wanted: set[str], roots: list[Path]) -> set[str]:
    """The id inside the file counts, not the file's name; most have both the same, so those files are read first and the others only for
    what is left. The game makes `<hull>_Hull`, the empty ship, by itself."""
    missing = set(wanted)
    for folder, suffix, key, end in _FILES:
        own_id = re.compile(rf'"{key}"\s*:\s*"([^"]+)"')
        files = [path for root in roots for path in sorted((root / "data" / folder).rglob(f"*{suffix}"))]
        for path in sorted(files, key=lambda path: path.stem + end not in wanted):  # noqa: B023 - sorted at once
            if not missing:
                return missing
            found = own_id.search(path.read_text(encoding="utf-8", errors="replace"))
            if found:
                missing.discard(found[1] + end)
    return missing


def _has_class(folders: list[tuple[Path, dict]], name: str) -> bool:
    return any(name.replace(".", "/") in _class_names(jar) for folder, info in folders for jar in jar_files(folder, info))


def _staging_problems(data: dict, rig: Path) -> list[str]:
    """What the rig cannot put on the field."""
    known = mod_folders(rig / "mods")
    problems = [f"mod {mod} is not in the rig" for mod in data["mods"] if mod not in known]
    folders = [known[mod] for mod in data["mods"] if mod in known]
    for _folder, info in folders:
        for needed in info.get("dependencies") or []:
            if isinstance(needed, dict) and needed.get("id") not in data["mods"]:
                problems.append(f"mod {info['id']} needs {needed.get('id')}: list it too")
    roots = [rig / "starsector-core", *(folder for folder, _info in folders)]
    own = data.get("variants", [])
    brought = {variant["variantId"] for variant in own}
    ships = {ship for fleet in data["fleets"] for ship in fleet["ships"]} | {setting["ship"] for setting in data["settings"] if "ship" in setting}
    problems += [f"no variant {name}" for name in sorted(_missing_variants(ships - brought, roots))]
    problems += [f"variant {name} is in a mod already" for name in sorted(brought - _missing_variants(brought, roots))]
    problems += [f"no hull {name.removesuffix('_Hull')}" for name in sorted(_missing_variants({f"{variant['hullId']}_Hull" for variant in own}, roots))]
    # A variant that names a weapon the game lacks is a Fatal dialog, a missing hull mod is dropped without a word
    for what, table_name, wanted in (("hull mod", "hullmods/hull_mods.csv", {name for setting in data["settings"] for name in setting.get("hullmods", [])} | {name for v in own for key in _HULL_MOD_LISTS for name in v.get(key, [])}),
                                     ("weapon", "weapons/weapon_data.csv", {name for v in own for group in v.get("weaponGroups", []) for name in group["weapons"].values()}),
                                     ("wing", "hulls/wing_data.csv", {name for v in own for name in v.get("wings", [])})):
        if wanted:
            have = {ident for root in roots if (table := root / "data" / table_name).is_file() for ident in game_ids(table)}
            problems += [f"no {what} {name}" for name in sorted(wanted - have)]
    problems += [f"no class {name} in the listed mods' jars" for name in sorted({s["adapter"] for s in data["settings"] if "adapter" in s}) if not _has_class(folders, name)]
    return problems


def read_scenario(path: Path, rig: Path | None) -> dict:
    """The scenario with every default written out, or ScenarioError with all that is wrong. Without a rig only the file is judged."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise ScenarioError(f"{path}: cannot read it: {error}") from error
    problems = _shape_problems(data) if isinstance(data, dict) else ["not an object"]
    if not problems and rig is not None:
        problems = _staging_problems(data, Path(rig))
    if not problems and battles(full := {**DEFAULTS, **data, "settings": [{"hullmods": [], **s} for s in data["settings"]]}) > MAX_BATTLES:
        problems = [f"{battles(full)} battles; at most {MAX_BATTLES} in one run"]
    if problems:
        raise ScenarioError(f"{path}: " + "; ".join(problems))
    return full


def battles(scenario: dict) -> int:
    return len(scenario["fleets"]) * len(scenario["settings"]) * scenario["rounds"]


def install(rig: Path, scenario: dict, source: Path = SOURCE) -> Path:
    """The test mod with this scenario, and the listed mods and nothing else enabled. The rig's own list is kept until `put_back`, and so are the
    revival candidates staged in it: a run whose manifest names one that is not enabled is refused, and these battles are about none."""
    root = writable_rig(rig, "installing the battle mod")
    kept, listed = root / "mods" / BEFORE, root / "mods" / "enabled_mods.json"
    if kept.exists():
        raise RigRefused(f"{kept} is there: earlier battles were not put back; run `bridgeforge battle-scenario put-back` first")
    state = read_staging_state(root)
    atomic_write_text(kept, json.dumps({"enabledMods": enabled_mods(root), "candidates": state.get("candidates")}))
    try:
        if state.get("candidates"):
            atomic_write_json(root / RIG_STATE_FILE, {**state, "candidates": {}})
        brought = {Path("data/variants") / f"{variant['variantId']}.variant": json.dumps(variant, indent=1) for variant in scenario.get("variants", [])}
        target = place_test_mod(root, source, FOLDER, MOD_ID, {CONFIG: json.dumps(scenario, indent=1), **brought})
        icon = root / "starsector-core" / "data" / "missions" / "ambush" / "icon.jpg"  # copied in the rig only: no game file is committed
        if icon.is_file():
            shutil.copyfile(icon, target / "data" / "missions" / "bfbattle" / "icon.jpg")
        atomic_write_text(listed, json.dumps({"enabledMods": [*scenario["mods"], MOD_ID]}))
    except (OSError, ValueError):
        put_back(root)
        raise
    return target


def put_back(rig: Path) -> bool:
    """The rig's own mod list again and no battle mod; False when nothing had been changed. A list that is not the battles' own was staged since:
    it stays, and so do its candidates. The battle mod's folder goes last: a game that is still closing may hold a file of it."""
    root = writable_rig(rig, "putting the mod list back")
    kept, target = root / "mods" / BEFORE, root / "mods" / FOLDER
    lent = kept.is_file()
    if lent:
        before, now, state = json.loads(kept.read_text(encoding="utf-8")), enabled_mods(root), read_staging_state(root)
        ours = MOD_ID in now
        if before.get("candidates") and not state.get("candidates") and (ours or now == before["enabledMods"]):
            atomic_write_json(root / RIG_STATE_FILE, {**state, "candidates": before["candidates"]})
        if ours:
            atomic_write_text(root / "mods" / "enabled_mods.json", json.dumps({"enabledMods": before["enabledMods"]}))
        kept.unlink()  # after both are back: until then another try starts from it
    if target.exists():
        safe_rmtree(target, [root / "mods"])
    return lent


def play(rig: Path, scenario: dict, test_id: str, *, bat: str, direct=None) -> dict:
    """Play it and put the rig back, whatever happens: {"problem", "battles", "failures", "log"}."""
    from .duel_run import DuelMod, run_duel

    try:
        install(rig, scenario)
    except RigRefused:
        raise  # nothing was changed, and what lies there may be another run's
    except BaseException:  # also Ctrl+C in the middle of it
        put_back(rig)
        raise
    try:
        ran = run_duel(rig, test_id, bat_name=bat, combat_timeout=scenario["real_minutes"] * 60 + scenario["battle_seconds"] + 120,
                       mod=DuelMod(MOD_ID, (LABEL,), lambda _rig: None), direct=direct)
    finally:
        put_back(rig)
    text = Path(ran["log"]).read_text(encoding="utf-8", errors="replace")
    return {"problem": ran["problem"], "planned": battles(scenario), "battles": read_battles(text), "log": ran["log"], "desktop": ran["desktop"],
            "failures": [found[1] for line in text.splitlines() if (found := _FAIL.search(line))]}


def read_battles(text: str) -> list[dict]:
    """{"values", "fleet", "lead"} of each BALANCE line; lead is what our side kept minus what the other kept, from -1 to 1. `points` are
    the deployment points of both sides, None in a log from before they were written."""
    rows = []
    points = None
    for line in text.splitlines():
        if said := _POINTS.search(line):
            points = (float(said[1]), float(said[2]))
        found = _BALANCE.search(line)
        numbers: dict[str, str] = {}
        for key, value in _PAIR.findall(found[1]) if found else ():
            numbers.setdefault(key, value)  # what an adapter adds stands behind what was measured, and must not replace it
        if {"left", "enemy_left", "fleet"} <= set(numbers):
            own = [key for key in numbers if key not in RESULTS]
            rows.append({"values": {key: numbers[key] for key in own}, "fleet": numbers["fleet"], "lead": float(numbers["left"]) - float(numbers["enemy_left"]), "points": points})
            points = None
    return rows


def compare(rows: list[dict], first: dict | None, names: set[str]) -> list[dict]:
    """Each setting against the first one, per fleet and over all of them. `differs` is None with too few battles: two standard errors
    of a handful of battles say nothing. `names` are the scenario's own value names; an adapter's extra numbers are no setting."""
    def name(row: dict) -> str:
        return " ".join(f"{key}={row['values'][key]}" for key in sorted(names) if key in row["values"])

    base = name({"values": first}) if first else name(rows[0]) if rows else ""
    result = []
    for fleet in [*dict.fromkeys(row["fleet"] for row in rows), None]:
        leads: dict[str, list[float]] = {}
        points: dict[str, list[tuple[float, float]]] = {}
        for row in rows:
            if fleet in (None, row["fleet"]):
                leads.setdefault(name(row), []).append(row["lead"])
                points.setdefault(name(row), []).extend([row["points"]] if row.get("points") else [])
        against = leads.get(base, [])
        for setting, values in leads.items():
            line: dict[str, Any] = {"fleet": fleet or "all", "setting": setting, "battles": len(values), "won": sum(value > 0 for value in values), "lead": round(statistics.mean(values), 3), "gain": None, "error": None, "differs": None,
                                    "points": [round(statistics.mean(side), 1) for side in zip(*points[setting], strict=True)] or None}
            if setting != base and against:
                line["gain"] = round(statistics.mean(values) - statistics.mean(against), 3)
                if min(len(values), len(against)) >= ENOUGH:
                    line["error"] = round(math.sqrt(sum(statistics.variance(v) / len(v) for v in (values, against))), 3)
                    line["differs"] = abs(line["gain"]) > 2 * line["error"]
            result.append(line)
    return result


def _unequal(points: list[float] | None) -> str:
    """A dearer ship should win: that is said beside the result, not taken out of it."""
    return f"  [{points[0]:g} deployment points against {points[1]:g}]" if points and points[0] != points[1] else ""


def compare_lines(table: list[dict]) -> list[str]:
    said = {True: "beyond chance", False: "within chance", None: ""}
    wide = max([32, *(len(row["setting"]) for row in table)])
    lines = [f"{'fleet':12} {'setting':{wide}} {'n':>3} {'won':>4} {'lead':>7} {'gain':>7} {'+-':>6}"]
    lines += [f"{row['fleet']:12} {row['setting']:{wide}} {row['battles']:3} {row['won']:4} {row['lead']:+7.2f} {'' if row['gain'] is None else format(row['gain'], '+.2f'):>7} "
              f"{'' if row['error'] is None else format(row['error'], '.2f'):>6} {said[row['differs']]}{_unequal(row.get('points'))}".rstrip() for row in table]
    asked = sum(row["differs"] is not None for row in table)
    if asked >= 10:
        lines.append(f"{asked} comparisons: about {asked / 20:.0f} of them would read `beyond chance` with nothing behind it.")
    return lines

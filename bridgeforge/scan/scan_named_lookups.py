"""Things the mod's code asks the game for by a literal name that nothing defines (ROADMAP-3 104.39, 104.41 b).

- A place, `getEntityByName("Corvus I")`. The game compares names exactly and returns null for one it does not have (javap of RC10
  `BaseLocation`, 2026-12-28). Gekelonians' station then orbited null: a Fatal at New Game (RC10M-20261226-G3).
- A texture, `getSpriteName("misc", "rings1")` or a ring band's category and key. For a key its category lacks, both throw "Texture
  [rings1] from category [misc] not found" (javap of RC10 `StarfarerSettings`; Scion Collective, RC10M-20261226-G7). For a category
  nothing has they return null instead. The two-argument `getSprite` never throws, so it is not read here.

A lookup whose every place also asks `isModEnabled` may run only with another mod, so it is reported with less confidence.

Read in loose sources and, through the operand stack (`literal_sinks.sink_of`), in jars.
"""
from __future__ import annotations

import re
import struct
from collections.abc import Iterable, Iterator
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from .scan_classfile import _iter_jar_class_files, iter_class_files_in_jars
from .scan_common import _relative
from .scan_dependencies import always_enabled_ids
from .scan_javatext import _blank_java_comments, _blank_mod_guarded_blocks, _extract_call_arguments_text, _split_call_arguments
from .scan_json import _load_lenient_json_file
from .scan_references import _dependency_roots

# What the game now calls the first Corvus's planets: the variables of RC10's own Corvus.java still count them (corvusIIIA is Garnir).
RENAMED_PLACES = {"Corvus I": "Asharu", "Corvus II": "Jangala", "Corvus III": "Barad", "Corvus IIIA": "Garnir", "Corvus IIIB": "Warion",
                  "Corvus IV": "Somnus", "Corvus V": "Mors"}
_PLACE_LOOKUP = re.compile(r'getEntityByName\s*\(\s*"[^"]*"\s*\)')  # asking for a name does not give it
PLAYER_FLEET = "Fleet"  # getEntityByName("Fleet") is the player's fleet
_CALLS = {"getEntityByName": 1, "getSpriteName": 2, "addRingBand": 2}  # method -> how many literals in a row name the thing
_CALL = re.compile(r"\b(" + "|".join(_CALLS) + r")\s*\(")
_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')
_STRINGS = re.compile(r"""'(?:[^'\\\n]|\\[^'\n]+|\\')'|"((?:[^"\\]|\\.)*)\"""")  # a '"' character opens no string
_GUARD = "isModEnabled"
_LAST_START = 3  # addRingBand's long form ends in a terrain id and the ring's own name ("ring", "Karic Ring"), arguments 9 and 10
_NOT_LOADED = {"disabled_files", "src-decompiled"}
_NAMING_FILES = {".json", ".csv", ".faction"}
Use = tuple[str, tuple[str, ...]]


def _source_uses(text: str) -> Iterator[Use]:
    for call in _CALL.finditer(text):
        arguments = [_LITERAL.fullmatch(a) for a in _split_call_arguments(_extract_call_arguments_text(text, call.end() - 1) or "")]
        size = _CALLS[call.group(1)]
        for start in range(min(len(arguments) - size, _LAST_START) + 1):
            window = [found.group(1) for found in arguments[start:start + size] if found]
            if len(window) == size:
                yield call.group(1), tuple(window)
                break


def _class_uses(data: bytes) -> tuple[list[Use], set[str]]:
    """The class's literal lookups, and every string it uses for something else than a place's name."""
    from ..atlas.atlas_classfile import ClassFormatError, instructions, iter_method_code, jump_targets
    from ..genome.literal_sinks import sink_of

    uses: list[Use] = []
    others: set[str] = set()
    try:
        for _owner, _method, code, pool, _params in iter_method_code(data):
            steps, targets = instructions(code), jump_targets(code)
            loads = {i: pool.string(arg) for i, (_pc, op, arg) in enumerate(steps) if op in (0x12, 0x13)}
            for i, value in loads.items():
                if value is None:
                    continue
                method, _, position = sink_of(steps, i, targets, pool).rpartition(".")[2].partition("#")
                if method == "getEntityByName":
                    uses.append((method, (value,)))
                    continue
                others.add(value)
                key = loads.get(i + 1)
                if key is None or steps[i + 1][0] in targets or _CALLS.get(method) != 2 or not position.isdigit() or int(position) > _LAST_START:
                    continue
                if sink_of(steps, i + 1, targets, pool).endswith(f".{method}#{int(position) + 1}"):
                    uses.append((method, (value, key)))
    except (ClassFormatError, ValueError, IndexError, KeyError, struct.error):  # not a class we can read: it says nothing here
        return [], set()
    return uses, others


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # unreadable: it names nothing
        return ""


def _uses(root: Path) -> tuple[dict[Use, set[str]], set[str], set[str]]:
    """{(method, literals): where}, the strings the mod's code holds for other purposes, a name it gives among them, and the places
    that also ask whether another mod is enabled."""
    where: dict[Use, set[str]] = {}
    others: set[str] = set()
    guarded: set[str] = set()
    enabled = always_enabled_ids(root)
    for source in sorted(root.rglob("*.java")):
        if _NOT_LOADED & set(source.relative_to(root).parts):
            continue
        text = _blank_java_comments(_read(source))
        others |= set(_STRINGS.findall(_PLACE_LOOKUP.sub("", text)))
        if _GUARD in text:
            guarded.add(_relative(root, source))
        if _CALL.search(text):
            for use in _source_uses(_blank_mod_guarded_blocks(text, enabled)):
                where.setdefault(use, set()).add(_relative(root, source))
    for jar, member, data in _iter_jar_class_files(root):
        found, strings = _class_uses(data)
        others |= strings
        place = f"{_relative(root, jar)}!{member}"
        if found and _GUARD.encode() in data:
            guarded.add(place)
        for use in found:
            where.setdefault(use, set()).add(place)
    return where, others, guarded


def _names_in_files(source: Path, names: set[str]) -> set[str]:
    """Those of `names` that a data file or a world script of `source` holds as a whole string or CSV cell."""
    data = source / "data"
    files = [path for path in sorted(data.rglob("*")) if path.suffix in _NAMING_FILES] if data.is_dir() else []
    scripts = sorted((data / "scripts" / "world").rglob("*.java"))
    found: set[str] = set()
    for path in [*files, *scripts]:
        text = _PLACE_LOOKUP.sub("", _blank_java_comments(_read(path))) if path.suffix == ".java" else _read(path)
        found |= {name for name in names - found if name in text and re.search(rf'(?:^|[",]){re.escape(name)}(?:[",]|$)', text, re.MULTILINE)}
        if found == names:
            break
    return found


def _names_in_api(core: Path, names: set[str]) -> set[str]:
    """Those of `names` that a class of the game's API jar holds as a constant: Limbo.class names Hades, the abyss themes their mirrors."""
    entries = {name: b"\x01" + len(raw).to_bytes(2, "big") + raw for name in names if len(raw := name.encode("utf-8", "replace")) < 0x10000}
    found: set[str] = set()
    for _jar, _member, data in iter_class_files_in_jars([core / "starfarer.api.jar"]):
        found |= {name for name, entry in entries.items() if entry in data}
    return found


def _textures(source: Path) -> dict[str, set[str]] | None:
    """{category: its keys} of a settings.json, or None when the file does not parse."""
    path = source / "data" / "config" / "settings.json"
    if not path.is_file():
        return {}
    data = _load_lenient_json_file(path)
    graphics = data.get("graphics", {}) if isinstance(data, dict) else None
    return {name: set(keys) for name, keys in graphics.items() if isinstance(keys, dict)} if isinstance(graphics, dict) else None


def _missing_places(names: set[str], others: set[str], root: Path, core: Path, dependencies: list[Path]) -> set[str]:
    missing = names - others - {PLAYER_FLEET}
    for source in [root, core, *dependencies]:
        if missing:
            missing -= _names_in_files(source, missing)
    return missing - _names_in_api(core, missing) if missing else missing


def _missing_textures(pairs: set[tuple[str, ...]], own: list[Path], dependencies: list[Path]) -> dict[tuple[str, ...], bool]:
    """{(category, key) nothing defines: whether the category exists, so that asking for it throws}."""
    tables = [_textures(source) for source in own]
    if any(table is None for table in tables):
        return {}  # another check reports the unreadable settings.json; what it defines is unknown
    tables += [_textures(source) for source in dependencies]  # an unreadable one of these defines nothing here; `hint` says to confirm
    defined: dict[str, set[str]] = {}
    for table in tables:
        for category, keys in (table or {}).items():
            defined.setdefault(category, set()).update(keys)
    return {(category, key): category in defined for category, key in pairs if key not in defined.get(category, ())}


def _scan_named_lookups(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    if vanilla_core is None:
        return
    where, others, guarded = _uses(root)
    if not where:
        return
    dependencies = _dependency_roots(root, provider_roots)
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    hint = " A declared dependency may define it; confirm." if declares else ""
    def unsure(files: Iterable[str]) -> bool:
        return guarded.issuperset(files)

    maybe = " Every place that asks also tests whether another mod is enabled, so it may run only with that mod; confirm."
    places = {literals[0] for method, literals in where if method == "getEntityByName"}
    for name in sorted(_missing_places(places, others, root, vanilla_core, dependencies) if places else ()):
        renamed = RENAMED_PLACES.get(name)
        files = sorted(where[("getEntityByName", (name,))])
        result.add(
            id="place-name-undefined", category="campaign", severity="high" if renamed else "medium", classification="REVIEW",
            confidence="HIGH" if renamed and not unsure(files) else "MEDIUM",
            explanation=f"Code asks for a place named '{name}', which neither the mod nor the game names anything. getEntityByName then returns null, and "
                        "using it stops the game (Gekelonians' station orbited null: a Fatal at New Game, RC10M-20261226-G3)."
                        + (f" The game now calls it '{renamed}'." if renamed else " A name put together in code is not seen here.") + (maybe if unsure(files) else "") + hint,
            file=files[0].partition("!")[0], evidence=[f"name:{name}", *first_items([f"used-in:{file}" for file in files], 5)])
    pairs = {literals for method, literals in where if _CALLS[method] == 2}
    for (category, key), throws in sorted(_missing_textures(pairs, [root, vanilla_core], dependencies).items() if pairs else ()):
        files = sorted({file for (method, literals), found in where.items() if literals == (category, key) for file in found})
        result.add(
            id="texture-name-undefined", category="assets", severity="high" if throws else "low", classification="REVIEW",
            confidence="MEDIUM" if declares or unsure(files) else "HIGH",
            explanation=f"Code asks for the texture '{key}' of category '{category}', which is in no settings.json of the mod or the game. "
                        + (f"The game stops with \"Texture [{key}] from category [{category}] not found\" when that code runs (Scion Collective at New Game, "
                           "RC10M-20261226-G7)." if throws else "No settings.json has that category either, so the code gets null and nothing is drawn.")
                        + (" The game's rings are now rings_dust0, rings_ice0, rings_asteroids0 and rings_special0." if key.startswith("rings") else "")
                        + (maybe if unsure(files) else "") + hint,
            file=files[0].partition("!")[0], evidence=[f"texture:{category}/{key}", *first_items([f"used-in:{file}" for file in files], 5)])

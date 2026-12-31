"""The class name the game asks for when it loads a loose script, and what happens when the file declares another package.

RC8-108: the game takes a loose script's name from its place (every file of data/scripts/plugins and data/scripts/world at start-up,
data/missions/<id> for a mission), from the data file that names it, or, for a rules.csv command, from the packages of
`ruleCommandPackages`. Janino then opens the file at that name's path below the mod's own folder and refuses it when it declares another
class ("does not declare a class with the same name"). So a file in the wrong folder is a Fatal only when something asks for it by its
place; under any other name it is never found, and never compiled. A name can also be put together in code, which no text shows: a
misplaced file that nothing seems to ask for is unknown, never a pass.
"""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.game_csv import loader_rows
from bridgeforge.scan.scan_javatext import _blank_java_comments
from bridgeforge.scan.scan_json_load import blank_comments as _blank_json_comments

_STARTUP_FOLDERS = (("data", "scripts", "plugins"), ("data", "scripts", "world"))
_MISSION_LIST = Path("data") / "missions" / "mission_list.csv"
# Files the game reads names from. Prose (.txt, .md) is left out: a readme that mentions a class loads nothing.
_NAMING_SUFFIXES = {".csv", ".json", ".ship", ".skin", ".wpn", ".proj", ".system", ".variant", ".faction", ".skill", ".java"}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # an unreadable script is still given to Janino, which reports it; an absent table names nothing
        return ""


def place_name(source: Path, root: Path) -> str:
    return ".".join(source.relative_to(root).with_suffix("").parts)


def declared_name(source: Path) -> str:
    """The class name the file's own `package` line gives it."""
    match = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", _blank_java_comments(_read(source)))
    return f"{match.group(1)}.{source.stem}" if match else source.stem


def is_misplaced(source: Path, root: Path) -> bool:
    """True when the file's place gives another class name than its `package` line. A package that is only the end of the path is one:
    `data/` is no folder the game looks in for `com.fs...` (RC8-108). Letter case is not compared: on Windows the game opens the file
    under either spelling (Another-Random-SWP's ARSWP_tester mission, 2026-12-29)."""
    return place_name(source, root).lower() != declared_name(source).lower()


def _missions(root: Path) -> set[str]:
    return {name.lower() for row in loader_rows(_read(root / _MISSION_LIST).removeprefix("\ufeff")) if (name := (row.get("mission") or "").strip())}


def _by_folder(source: Path, root: Path, missions: set[str]) -> bool:
    """The game loads the file without anyone naming it. Windows opens the folder under any spelling."""
    folder = tuple(part.lower() for part in source.relative_to(root).parent.parts)
    return folder in _STARTUP_FOLDERS or (source.stem.lower() == "missiondefinition" and folder[:2] == ("data", "missions") and folder[-1] in missions)


def _live_text(path: Path) -> str:
    """The text the game takes names from: a CSV row that starts with '#' is gone (RC8-47), and so is what follows a '#' outside quotes
    in its JSON (RC8-74; Musashi-Manufactorum keeps an old script name behind one)."""
    text, kind = _read(path), path.suffix.lower()
    if kind == ".java":
        return _blank_java_comments(text)
    if kind == ".csv":
        return "\n".join(cell for row in loader_rows(text) for cell in row.values())
    return _blank_json_comments(text)


def _rule_command_names(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None) -> set[str]:
    """`<package>.<command>` for every rules.csv command and every package the game looks it up in: no text holds that name."""
    from bridgeforge.scan.scan_references import _rule_command_packages
    from bridgeforge.scan.scan_rule_commands import _rule_commands

    commands = _rule_commands(root / "data" / "campaign" / "rules.csv")
    packages = _rule_command_packages(root, vanilla_core, provider_roots) if commands else set()
    return {f"{package}.{command}" for package in packages for command in commands}


def _named_in_jars(root: Path, names: set[str]) -> set[str]:
    """The names a class of the mod's jars holds as a word of its texts. `data.scripts.FooBar` does not ask for `data.scripts.Foo`; in
    the raw bytes the length before a text can look like a letter, so the texts themselves are compared (106.3)."""
    from bridgeforge.bytecode.jar_audit import ClassFileError, parse_constant_pool
    from bridgeforge.scan.scan_classfile import game_loaded_jars, iter_class_files_in_jars

    found: set[str] = set()
    for _jar, _member, data in iter_class_files_in_jars(game_loaded_jars(root)):
        maybe = {name for name in names - found if name.encode() in data}
        if not maybe:
            continue
        try:
            texts = [entry[1] for entry in parse_constant_pool(data) if entry and isinstance(entry[1], str)]
        except ClassFileError:  # unreadable: it may ask for them
            found |= maybe
            continue
        found |= {name for name in maybe if any(_word(name).search(text) for text in texts)}
    return found


def _word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w.]){re.escape(name)}(?![\w.])")


def asked_by_place(root: Path, sources: list[Path], vanilla_core: Path | None = None, provider_roots: list[Path] | None = None) -> set[Path]:
    """The scripts among `sources` that the game, a data file, a rules.csv command, another script or the mod's jar asks for by the
    name of their place. One that is not here may still be asked for by a name put together in code."""
    names = {source: place_name(source, root) for source in sources}
    missions, commands = _missions(root), _rule_command_names(root, vanilla_core, provider_roots)
    asked = {source for source, name in names.items() if name in commands or _by_folder(source, root, missions)}
    left = {source: name for source, name in names.items() if source not in asked}
    if not left:
        return asked
    files = [root / "mod_info.json", *(path for path in sorted((root / "data").rglob("*")) if path.suffix.lower() in _NAMING_SUFFIXES)]
    for path in files:
        text = _live_text(path)
        asked |= {source for source, name in left.items() if source != path and _word(name).search(text)}
    in_jars = _named_in_jars(root, set(left.values()))
    return asked | {source for source, name in left.items() if name in in_jars}

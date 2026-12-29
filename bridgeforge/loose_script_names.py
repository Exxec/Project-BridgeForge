"""The class name the game asks for when it loads a loose script, and what happens when the file declares another package.

RC8-108: the game takes a loose script's name from its place (every file of data/scripts/plugins and data/scripts/world at start-up,
data/missions/<id> for a mission) or from the data file that names it. Janino then opens the file at that name's path and refuses it
when it declares another class ("does not declare a class with the same name"). So a file in the wrong folder is a Fatal only when
something asks for it by its place; under any other name it is never found, and never compiled.
"""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.game_csv import loader_rows

_STARTUP_FOLDERS = (("data", "scripts", "plugins"), ("data", "scripts", "world"))
_MISSION_LIST = Path("data") / "missions" / "mission_list.csv"
# Files the game reads names from. Prose (.txt, .md) is left out: a readme that mentions a class loads nothing.
_NAMING_SUFFIXES = {".csv", ".json", ".ship", ".skin", ".wpn", ".proj", ".system", ".variant", ".faction", ".skill", ".java"}


def blank_comments(text: str) -> str:
    """A cheap (not string-literal-aware) comment blanker, so a comment mentioning e.g. "->" doesn't count."""
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # an unreadable script is still given to Janino, which reports it; an absent table names nothing
        return ""


def declared_package(source: Path) -> str:
    match = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", blank_comments(_read(source)))
    return match.group(1) if match else ""


def place_name(source: Path, root: Path) -> str:
    return ".".join(source.relative_to(root).with_suffix("").parts)


def is_misplaced(source: Path, package: str) -> bool:
    """True when the folder does not end in the declared package. Letter case is not compared: on Windows the game opens the file
    under either spelling (Another-Random-SWP's ARSWP_tester mission, 2026-12-29)."""
    parts = [part.lower() for part in package.split(".") if part]
    return not parts or [part.lower() for part in source.parent.parts[-len(parts):]] != parts


def _missions(root: Path) -> set[str]:
    return {name.lower() for row in loader_rows(_read(root / _MISSION_LIST).removeprefix("\ufeff")) if (name := (row.get("mission") or "").strip())}


def _live_text(path: Path) -> str:
    text = _read(path)
    # The game's JSON and CSV reader drops what follows a '#' (Musashi-Manufactorum keeps an old script name behind one).
    return blank_comments(text) if path.suffix.lower() == ".java" else re.sub(r"#[^\n]*", "", text)


def _named_in_jars(root: Path, names: set[str]) -> set[str]:
    from bridgeforge.scan.scan_classfile import game_loaded_jars, iter_class_files_in_jars

    found: set[str] = set()
    for _jar, _member, data in iter_class_files_in_jars(game_loaded_jars(root)):
        found |= {name for name in names if name.encode() in data}
    return found


def asked_by_place(root: Path, sources: list[Path]) -> set[Path]:
    """The scripts among `sources` that the game, a data file, another script or the mod's jar asks for by the name of their place."""
    names = {source: place_name(source, root) for source in sources}
    missions = _missions(root)
    asked = {source for source in sources if source.relative_to(root).parent.parts in _STARTUP_FOLDERS
             or (source.stem == "MissionDefinition" and source.parent.name.lower() in missions
                 and source.relative_to(root).parts[:2] == ("data", "missions"))}
    left = {source: name for source, name in names.items() if source not in asked}
    if not left:
        return asked
    files = [root / "mod_info.json", *(path for path in sorted((root / "data").rglob("*")) if path.suffix.lower() in _NAMING_SUFFIXES)]
    for path in files:
        text = _live_text(path)
        asked |= {source for source, name in left.items() if source != path and re.search(rf"(?<![\w.]){re.escape(name)}(?![\w.])", text)}
    in_jars = _named_in_jars(root, set(left.values()))
    return asked | {source for source, name in left.items() if name in in_jars}

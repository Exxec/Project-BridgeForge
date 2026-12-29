"""Fleet members a mission names when its MissionDefinition is only in a jar (ROADMAP-3 106.3): read from the string each
`addToFleet` call is given, since there is no source to read."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from ..game_csv import game_rows
from ..zipsafe import read_class
from .scan_classfile import _loaded_mod_jars, _parse_class_file
from .scan_common import _relative
from .scan_once import once_per_scan

_MISSION_CLASS = re.compile(r"data/missions/([^/]+)/MissionDefinition\.class")
_ADD_TO_FLEET = "com/fs/starfarer/api/mission/MissionDefinitionAPI.addToFleet#1"


def listed_missions(root: Path) -> set[str] | None:
    """The missions of the mod's mission_list.csv, the only ones a player can start; None when it has no list."""
    rows = game_rows(root / "data" / "missions" / "mission_list.csv") if (root / "data" / "missions" / "mission_list.csv").is_file() else None
    return None if rows is None else {(row.get("mission") or "").strip() for row in rows}


def mission_of(file: str) -> str:
    """The mission folder a source or jar entry belongs to."""
    return file.split("data/missions/", 1)[-1].split("/", 1)[0]


@once_per_scan
def compiled_mission_members(root: Path) -> list[tuple[str, str, bool]]:
    """[(jar!class, member id, the class asks which mods are enabled)] of the missions without a source in the mod. Only those classes
    are read. A name the call gets from a variable or a random picker is not found."""
    from ..genome.literal_sinks import class_literal_sinks

    found: list[tuple[str, str, bool]] = []
    for jar in _loaded_mod_jars(root):
        try:
            with zipfile.ZipFile(jar) as archive:
                for item in archive.infolist():
                    mission = _MISSION_CLASS.fullmatch(item.filename)
                    if mission is None or any((root / base / "data" / "missions" / mission[1] / "MissionDefinition.java").is_file() for base in ("", "src")):
                        continue
                    data = read_class(archive, item)
                    info = _parse_class_file(data) if data else None
                    if data is None or info is None:
                        continue
                    names = sorted(name for name, sinks in class_literal_sinks(data, info.string_constants or []).items() if _ADD_TO_FLEET in sinks)
                    found += [(f"{_relative(root, jar)}!{item.filename}", name, "isModEnabled" in (info.utf8_values or ())) for name in names]
        except (OSError, zipfile.BadZipFile):
            continue  # a jar that cannot be read is another check's finding
    return found

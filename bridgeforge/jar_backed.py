"""Agent packets on a source that is compiled into a jar say so (ROADMAP-3 93.16).

The game runs the jar, not the source beside it, and `src-to-jar` refuses a rebuilt class that lost a member. Bultach's agents (2026-11-17)
were not told: they removed a `readResolve` and moved two fields the finding does not list.
"""
from __future__ import annotations

import re
from pathlib import Path

_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_FIELD = "field:"


def class_entry(source: Path) -> str:
    """The class a source's main type compiles to, without `.class`: its package and its file name."""
    package = _PACKAGE.search(source.read_text(encoding="utf-8-sig", errors="replace"))
    return (package.group(1).replace(".", "/") + "/" if package else "") + source.stem


def jars_of_sources(working: Path, files: list[str]) -> dict[str, list[str]]:
    """{source: [each jar that holds its class]} for the `.java` among `files`, relative to `working`, in mod_info.json's order. Only
    declared jars count: the game loads no other. A source no jar holds is the game's to compile, and is left out."""
    from .linkage import _class_names
    from .mod_files import read_mod_info
    from .target_impact import _declared_jars

    jars = _declared_jars(Path(working), read_mod_info(Path(working)) or {})
    found = {}
    for name in files:
        if jars and name.endswith(".java") and (Path(working) / name).is_file():
            entry = class_entry(Path(working) / name)
            holding = [jar.relative_to(working).as_posix() for jar in jars if entry in _class_names(jar)]
            if holding:
                found[name] = holding
    return found


def movable_fields(packet: dict) -> list[str]:
    """The fields the packet's `hullmod-instance-state` findings list: `src-to-jar` lets a rebuilt class lose these and no others."""
    return sorted({item.removeprefix(_FIELD) for finding in packet["findings"] if finding["id"] == "hullmod-instance-state"
                   for item in finding.get("evidence") or [] if str(item).startswith(_FIELD)})


def packet_lines(packet: dict) -> list[str]:
    backed = packet.get("jar_sources") or {}
    if not backed:
        return []
    fields = movable_fields(packet)
    moved = f"The fix may move these fields and no others: {', '.join(f'`{name}`' for name in fields)}." if fields else "This fix moves or removes no field."
    return ["", "## This source is compiled into a jar", "",
            *[f"- `{source}` is compiled into {' and '.join(f'`{jar}`' for jar in jars)}. The game runs the jar; `bridgeforge src-to-jar` rebuilds it from "
              "your edit." for source, jars in backed.items()],
            "", f"The rebuild is refused when a class loses a member. {moved} Keep every other field, every method and every nested class, "
            "also those nothing seems to call: `readResolve`, `writeReplace` and other serialization members are called by the game when it "
            "loads a save. Use nothing that is not in the imports or the game's API: no new library."]

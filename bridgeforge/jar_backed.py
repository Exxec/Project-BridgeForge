"""Agent packets on a source that is compiled into a jar say so (ROADMAP-3 93.16).

The game runs the jar, not the source beside it, and `src-to-jar` refuses a rebuilt class that lost a member. Bultach's agents (2026-11-17)
were not told: they removed a `readResolve` and moved two fields the finding does not list.
"""
from __future__ import annotations

import re
from pathlib import Path

_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_FIELD = "field:"


def jars_of_sources(working: Path, files: list[str]) -> dict[str, str]:
    """{source: jar} for each `.java` among `files` whose class one of the mod's loaded jars holds, both relative to `working`. A source
    under `data/` that no jar holds is the game's to compile, and is left out."""
    from .scan.scan_classfile import _loaded_mod_jars, iter_class_files_in_jars

    named = {}
    for name in files:
        path = Path(working) / name
        if name.endswith(".java") and path.is_file():
            package = _PACKAGE.search(path.read_text(encoding="utf-8-sig", errors="replace"))
            named[(package.group(1).replace(".", "/") + "/" if package else "") + path.stem + ".class"] = name
    if not named:
        return {}
    found: dict[str, str] = {}
    for jar, entry, _data in iter_class_files_in_jars(_loaded_mod_jars(Path(working))):
        if entry in named:
            found.setdefault(named[entry], Path(jar).relative_to(working).as_posix())
    return dict(sorted(found.items()))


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
            *[f"- `{source}` is compiled into `{jar}`. The game runs the jar; `bridgeforge src-to-jar` rebuilds it from your edit." for source, jar in backed.items()],
            "", f"The rebuild is refused when a class loses a member. {moved} Keep every other field, every method and every nested class, "
            "also those nothing seems to call: `readResolve`, `writeReplace` and other serialization members are called by the game when it "
            "loads a save. Use nothing that is not in the imports or the game's API: no new library."]

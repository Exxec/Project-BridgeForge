"""File-level drops for `dropped-features` (ROADMAP 77.19 extension): files under `data/` the older tree had and `working/` lacks.

Not counted as drops: a path that exists in the vanilla core and is not a table (the mod overrode or added to the game's file: `lost_overlays`
names those; without a core nothing is left out, and that is said) and a `.java` source whose class ships in one of the jars the game loads
(the source moved into the jar). A table (`descriptions.csv`) only adds rows to the game's, so its loss is one, as content parity has it.
"""
from __future__ import annotations

import filecmp
import fnmatch
import os
import re
import zipfile
from pathlib import Path

from bridgeforge.scan.scan_classfile import _loaded_mod_jars

DATA = "data"
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
# Shortcuts, artwork sources, office and IDE files: no loader of the game reads one. `shippable-work-file` also lists .tmp, .diff, .patch and
# the like, but a mod could read one of those by name, so a lost one is still reported.
NEVER_LOADED_GLOBS = ("*.lnk", "*.url", "*.psd", "*.xcf", "*.kra", "*.sai", "*.sai2", "*.blend", "*.blend1", "*.docx", "*.iml")
_JUNK_GLOBS = (*NEVER_LOADED_GLOBS, "*.old", "*~", "*.bak", "*.bak.*", "*.pre-bf-*", "*.log", "*.rar", "*.zip", "*.7z", "desktop.ini", "thumbs.db")
_JUNK_MARKERS = ("копия", "副本", " - copy", "copy of ", "(copy)")


def is_junk_file(path: str) -> bool:
    """True for editor/OS/archive leftovers (backups, logs, shortcuts, archives, `- Copy` files) that are never a mod feature."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return any(fnmatch.fnmatchcase(name, glob) for glob in _JUNK_GLOBS) or any(marker in name for marker in _JUNK_MARKERS)


def _data_files(tree: Path) -> list[str]:
    base = Path(tree) / DATA
    found: list[str] = []
    for current, _dirs, files in os.walk(base):
        for name in files:
            found.append((Path(current) / name).relative_to(tree).as_posix())
    return sorted(found)


def shipped_classes(working: Path) -> set[str]:
    """Slash-separated class paths (`pkg/Name.class`) inside the jars the game loads: one mod_info.json does not name counts for nothing
    (RC8-99). In a mod that names none, every jar outside build folders, as in the scanner's checks."""
    classes: set[str] = set()
    for path in _loaded_mod_jars(Path(working)):
        try:
            with zipfile.ZipFile(path) as jar:
                classes.update(n for n in jar.namelist() if n.endswith(".class"))
        except (OSError, zipfile.BadZipFile):
            continue
    return classes


def _java_class_path(source: Path) -> str:
    try:
        text = source.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""
    found = _PACKAGE.search(text)
    package = found.group(1).replace(".", "/") + "/" if found else ""
    return f"{package}{source.stem}.class"


def _class_name(old: Path, relative: str) -> str:
    """Dotted class name of a `.java` source (package line + stem) or a loose `.class` (its folder path), else ''."""
    if relative.lower().endswith(".java"):
        path = _java_class_path(Path(old) / relative)
        return path[:-6].replace("/", ".") if path else ""
    if relative.lower().endswith(".class"):
        return relative[:-6].replace("/", ".")
    return ""


def split_dropped_files(old: Path, working: Path, vanilla_core: Path | None = None,
                        dropped_classes: frozenset[str] | set[str] = frozenset()) -> tuple[list[str], list[str]]:
    """`(files, junk)`: sorted `data/...` paths `old` has and `working` lacks, minus vanilla-core paths, sources shipped as classes
    and sources/`.class` files whose class is already in `dropped_classes` (the `classes` category lists them). Junk is split off."""
    present = {path.casefold() for path in _data_files(working)}
    jars: set[str] | None = None
    dropped: list[str] = []
    junk: list[str] = []
    for relative in _data_files(old):
        if relative.casefold() in present:
            continue
        if vanilla_core is not None and not relative.lower().endswith(".csv") and (Path(vanilla_core) / relative).is_file():
            continue
        if is_junk_file(relative):
            junk.append(relative)
            continue
        if relative.lower().endswith(".java"):
            jars = shipped_classes(working) if jars is None else jars
            if jars and _java_class_path(Path(old) / relative) in jars:
                continue
        if dropped_classes and _class_name(old, relative) in dropped_classes:
            continue
        dropped.append(relative)
    return dropped, junk


def lost_overlays(old: Path, working: Path, vanilla_core: Path | None) -> list[str]:
    """The files of `old` that `working` lacks and the game has too, tables aside: a sounds.json or a faction file that added to the game's or
    replaced it. A byte-for-byte copy of the game's file did neither. The game still has its own, so it may have gone on purpose; it is said."""
    if vanilla_core is None:
        return []
    present = {path.casefold() for path in _data_files(working)}
    return [relative for relative in _data_files(old)
            if relative.casefold() not in present and not relative.lower().endswith(".csv") and not is_junk_file(relative)
            and (Path(vanilla_core) / relative).is_file() and not filecmp.cmp(Path(old) / relative, Path(vanilla_core) / relative, shallow=False)]


def dropped_files(old: Path, working: Path, vanilla_core: Path | None = None,
                  dropped_classes: frozenset[str] | set[str] = frozenset()) -> list[str]:
    return split_dropped_files(old, working, vanilla_core, dropped_classes)[0]

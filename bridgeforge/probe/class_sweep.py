"""The classes the probe loads in the running game (ROADMAP 46a), and those left out of it (ROADMAP-3 104.61 a)."""
from __future__ import annotations

import zipfile
from pathlib import Path

from bridgeforge.scan.scan_classfile import _iter_jar_class_files, _parse_class_file


def class_sweep(mod_root: Path) -> tuple[list[str], list[str]]:
    """(top-level class names in the jars mod_info.json loads, entries no code can ask for). The game's sandbox keeps the probe from
    listing jars itself, so the list comes from here.

    An entry is left out when its class has another name than its path: build output packed into the jar a second time. Nothing can
    name such a class, and loading it throws "wrong name" (Terraformers' jars: 151 of the 153 failures in RC10X-20261226-R2G9)."""
    from bridgeforge.scan.scanner import _loaded_mod_jars

    names: set[str] = set()
    for jar in _loaded_mod_jars(mod_root):
        try:
            with zipfile.ZipFile(jar) as archive:
                names |= {n[:-6] for n in archive.namelist() if n.endswith(".class") and "$" not in n}
        except (OSError, zipfile.BadZipFile):  # an unreadable jar is the scan's finding
            continue
    placed: set[str] = set()
    misplaced: set[str] = set()
    for _jar, member, data in _iter_jar_class_files(mod_root):
        path = member.removesuffix(".class")
        info = _parse_class_file(data) if path in names else None
        if info is not None and info.this_class:
            (placed if info.this_class == path else misplaced).add(path)
    misplaced -= placed  # another jar may hold the class in its right place
    return sorted(n.replace("/", ".") for n in names - misplaced), sorted(misplaced)

"""The classes the probe loads in the running game (ROADMAP 46a), and those left out of it (ROADMAP-3 104.61 a)."""
from __future__ import annotations

from pathlib import Path

from bridgeforge.scan.scan_classfile import _iter_jar_class_files, _parse_class_file


def class_sweep(mod_root: Path) -> tuple[list[str], list[str]]:
    """(top-level class names in the jars mod_info.json loads, second copies left out). The game's sandbox keeps the probe from
    listing jars itself, so the list comes from here.

    An entry is left out when its class has another name than its path and the class is swept under its own: build output packed a
    second time. Nothing can name such a copy, and loading it throws "wrong name" (Terraformers' jars: 151 of the 153 failures in
    RC10X-20261226-R2G9). Without a copy in the right place the class is really lost, so the entry stays and fails."""
    from bridgeforge.linkage import _class_names
    from bridgeforge.scan.scanner import _loaded_mod_jars

    paths = {name for jar in _loaded_mod_jars(mod_root) for name in _class_names(jar) if "$" not in name}
    own_name: dict[str, set[str]] = {}
    for _jar, member, data in _iter_jar_class_files(mod_root):
        path = member.removesuffix(".class")
        info = _parse_class_file(data) if path in paths else None
        if info is not None and info.this_class:
            own_name.setdefault(path, set()).add(info.this_class)
    placed = {path for path, names in own_name.items() if path in names}
    copies = {path for path, names in own_name.items() if path not in names and names <= placed}
    return sorted(path.replace("/", ".") for path in paths - copies), sorted(copies)

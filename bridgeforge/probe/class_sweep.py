"""The classes the probe loads in the running game (ROADMAP 46a)."""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path


def class_sweep(mod_root: Path) -> list[str]:
    """Top-level class names in the jars mod_info.json loads (ROADMAP 46a): the probe loads each and resolves its
    members, which surfaces a missing class at the main menu instead of in play. The game's sandbox keeps the probe
    from listing jars itself, so the list comes from here."""
    from bridgeforge.scan.scanner import _loaded_mod_jars

    names: set[str] = set()
    for jar in _loaded_mod_jars(mod_root):
        try:
            with zipfile.ZipFile(jar) as archive:
                names |= {n[:-6].replace("/", ".") for n in archive.namelist() if n.endswith(".class") and "$" not in n}
        except (OSError, zipfile.BadZipFile) as exc:
            print(f"class-sweep: {jar} cannot be read, so none of its classes is checked: {exc}", file=sys.stderr)
    return sorted(names)

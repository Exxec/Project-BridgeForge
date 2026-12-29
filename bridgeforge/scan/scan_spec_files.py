"""Which spec files the game reads, by their folder (ROADMAP-3 106.3, second review of area 3).

RC10 lists each folder without going down: `data/hulls` for .ship, `data/shipsystems` for .system, `data/weapons` and
`data/shipsystems/wpn` for .wpn, and `data/weapons/proj` and `data/shipsystems/proj` for .proj. For skins and loadouts it also lists
the folders directly inside, save those whose name starts with a dot (RC8-100). A file anywhere else is a spare."""
from __future__ import annotations

from pathlib import Path

SPEC_FOLDERS = {
    ".ship": ("data/hulls",), ".skin": ("data/hulls/skins",), ".variant": ("data/variants",), ".system": ("data/shipsystems",),
    ".wpn": ("data/weapons", "data/shipsystems/wpn"), ".proj": ("data/weapons/proj", "data/shipsystems/proj")}
ONE_LEVEL_DOWN = (".skin", ".variant")


def specs_in(folder: Path, suffix: str) -> list[Path]:
    """The files of this kind the game reads when it lists `folder`, in a fixed order."""
    if not folder.is_dir():
        return []
    found = [path for path in sorted(folder.glob(f"*{suffix}")) if path.is_file()]
    if suffix in ONE_LEVEL_DOWN:
        found += [path for path in sorted(folder.glob(f"*/*{suffix}")) if path.is_file() and not path.parent.name.startswith(".")]
    return sorted(found)


def spec_files(root: Path, suffix: str) -> list[Path]:
    """The files of this kind the game reads from one mod, or from its own folder."""
    return [path for folder in SPEC_FOLDERS[suffix] for path in specs_in(Path(root) / folder, suffix)]

"""Which .faction files the game reads: those a factions.csv names, the mod's own, the game's or a dependency's (ROADMAP-3 106.3, E9)."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ..game_csv import game_rows
from .scan_once import once_per_scan

FACTIONS = Path("data", "world", "factions")


def listed_faction_paths(folders: Iterable[Path]) -> set[str]:
    """The root-relative paths, in lower case, that the folders' factions.csv files name. A mod's file at a path the game or a
    dependency lists is laid over theirs, so it is read although the mod's own table does not name it."""
    paths: set[str] = set()
    for folder in folders:
        listing = Path(folder) / FACTIONS / "factions.csv"
        if not listing.is_file():
            continue
        cells = [(row.get("faction") or "").strip().replace("\\", "/") for row in game_rows(listing) or []]
        paths |= {cell.lower() for cell in cells if cell}
    return paths


def _loaded_faction_paths(root: Path, vanilla_core: Path | None, dependencies: Iterable[Path] = ()) -> set[str] | None:
    """`listed_faction_paths` of the mod, the game and the visible dependencies. None when the game is unknown, meaning
    "treat every faction as loaded"."""
    return None if vanilla_core is None else listed_faction_paths([root, Path(vanilla_core), *dependencies])


def faction_files(root: Path, listed: set[str] | None) -> list[Path]:
    """The .faction files in the factions folder, and those in its subfolders that a factions.csv names: a table may name any path,
    while an unnamed file further down is a backup or a spare."""
    folder = root / FACTIONS
    if not folder.is_dir():
        return []
    return [path for path in sorted(folder.rglob("*.faction"))
            if path.parent == folder or (listed is not None and path.relative_to(root).as_posix().lower() in listed)]


@once_per_scan
def _mod_ids(folder: Path) -> set[str]:
    """The folder's own mod id, as a set."""
    from ..mod_files import read_mod_info

    ident = (read_mod_info(folder) or {}).get("id")
    return {str(ident)} if ident else set()


def dependencies_seen(root: Path, dependencies: list[Path]) -> bool:
    """Every dependency the mod declares, and every one those declare, is among the given folders, so what none of them has is
    nowhere."""
    from bridgeforge.bytecode.java_toolchain import declared_dependencies

    declared = {ident for folder in (root, *dependencies) for ident in declared_dependencies(folder) or []}
    return declared <= {ident for folder in (root, *dependencies) for ident in _mod_ids(folder)}

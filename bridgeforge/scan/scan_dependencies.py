"""The folders that provide a mod's declared dependencies, asked once per scan."""
from __future__ import annotations

from pathlib import Path

from .scan_once import once_per_scan


def always_enabled_ids(root: Path) -> frozenset[str]:
    """The mod's own id and those of the mods it requires: the game does not start it without them, so a check for one guards nothing."""
    from ..mod_files import read_mod_info

    info = read_mod_info(root) or {}
    required = info.get("dependencies")
    entries = [info, *(required if isinstance(required, list) else [])]
    return frozenset(entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str))


def _dependency_roots(root: Path, provider_roots: list[Path] | None) -> list[Path]:
    """Every folder, in any provider root, that provides one of the mod's declared dependencies, or one of theirs: the game loads them
    all together. All copies count
    (ROADMAP 34.25, 2026-10-04): the queue's revived Scy Nation lacked ids the modpack's newer copy defines, and
    keeping one copy per id hid them; 16 addons' content and 6 mods' art were in installed providers."""
    if not provider_roots:
        return []
    return _roots_of_dependencies(Path(root), tuple(Path(r) for r in provider_roots))


@once_per_scan
def _roots_of_dependencies(root: Path, provider_roots: tuple[Path, ...]) -> list[Path]:
    from bridgeforge.bytecode.java_toolchain import declared_dependencies
    from ..mod_files import read_mod_info
    from ..substitutes import provider_index

    waiting = set(declared_dependencies(root) or [])
    if not waiting:
        return []
    own = (read_mod_info(root) or {}).get("id")
    providers = provider_index(list(provider_roots), exclude=root, contents=False)
    wanted: set[str] = set()
    found: list[Path] = []
    while waiting:  # the direct ones first, then a level at a time
        wanted |= waiting
        level = [Path(p.path) for p in providers if p.mod_id in waiting]
        found += level
        waiting = {ident for folder in level for ident in declared_dependencies(folder) or []} - wanted - {own}
    return found

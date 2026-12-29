"""The folders that provide a mod's declared dependencies, asked once per scan."""
from __future__ import annotations

from pathlib import Path

from .scan_once import once_per_scan


def _dependency_roots(root: Path, provider_roots: list[Path] | None) -> list[Path]:
    """Every folder, in any provider root, that provides one of the mod's declared dependencies. All copies count
    (ROADMAP 34.25, 2026-10-04): the queue's revived Scy Nation lacked ids the modpack's newer copy defines, and
    keeping one copy per id hid them; 16 addons' content and 6 mods' art were in installed providers."""
    if not provider_roots:
        return []
    return _roots_of_dependencies(Path(root), tuple(Path(r) for r in provider_roots))


@once_per_scan
def _roots_of_dependencies(root: Path, provider_roots: tuple[Path, ...]) -> list[Path]:
    from bridgeforge.bytecode.java_toolchain import declared_dependencies
    from ..substitutes import provider_index

    deps = set(declared_dependencies(root) or [])
    return [Path(p.path) for p in provider_index(list(provider_roots), exclude=root, contents=False) if p.mod_id in deps] if deps else []

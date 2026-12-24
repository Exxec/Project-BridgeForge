"""The libraries a test rig lacks, copied from a mods folder by id (ROADMAP-3 93.5).

BoxUtil (2026-11-17) and Particle Engine (100.8) were each found missing by hand: `probe-group install` enabled what the rig had
and said nothing about the rest. `missing_libraries` only reads, so a refusal leaves the rig as it was; `copy_libraries` copies.
"""
from __future__ import annotations

import os
from pathlib import Path

from bridgeforge.rig.rig_create import RigCreateError, _copy_library, _declared, _refuse_links, resolve_libraries
from bridgeforge.safeio import safe_rmtree

COPYING_DIR = "_libraries-copying"  # beside mods/: a half-copied library must never look like an installed one


def missing_libraries(mods_dir: Path, wanted: list[str], provided: dict[str, str], libs_from: Path | None) -> list[dict]:
    """One entry per library to copy, dependencies of dependencies included. `provided` ({mod id: rig folder}) is what this
    install puts into the rig itself. Raises RigCreateError when a library is missing and `libs_from` cannot give it."""
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.probe.probe_group import dependency_closure, rig_mod_ids
    from bridgeforge.rig.rig_doctor import core_build

    installed = rig_mod_ids(mods_dir)
    have = {*installed, *provided}

    def lacking(ids: list[str]) -> list[str]:
        return [mod_id for mod_id in dict.fromkeys(dependency_closure(mods_dir, ids, installed)[1]) if mod_id not in have]

    missing = lacking(wanted)
    if not missing:
        return []
    if libs_from is None:
        raise RigCreateError(f"the rig lacks {', '.join(missing)}, which these mods need; give --libs-from MODS_FOLDER to copy from")
    libs_from = Path(libs_from).expanduser().resolve()
    if not libs_from.is_dir():
        raise RigCreateError(f"--libs-from {libs_from} is not a folder")
    build = core_build(mods_dir.parent / "starsector-core") or ""
    found: list[dict] = []
    while missing:
        batch = resolve_libraries(libs_from, missing, build, have=have)
        found += batch
        have |= {entry["id"] for entry in batch}
        # A copied library may need one the rig already has, whose own dependency the rig lacks.
        missing = lacking([dep for entry in batch for dep in _declared(read_mod_info(Path(entry["source"])) or {})])
    folders = {name.casefold() for name in provided.values()}
    for entry in found:
        _refuse_links(Path(entry["source"]), "library")
        if (mods_dir / entry["folder"]).exists() or entry["folder"].casefold() in folders:
            raise RigCreateError(f"{entry['id']} would be copied to {entry['folder']}, a folder that holds another mod in the rig")
    return found


def copy_libraries(libraries: list[dict], mods_dir: Path) -> None:
    """Copy each planned library, checked by hash, and move it into mods/ only when it is whole."""
    rig = mods_dir.parent
    copying = rig / COPYING_DIR
    if copying.exists():
        safe_rmtree(copying, [rig])
    if not libraries:
        return
    copying.mkdir(parents=True)
    try:
        for entry in libraries:
            _copy_library(Path(entry["source"]), copying / entry["folder"])
        for entry in libraries:
            os.replace(copying / entry["folder"], mods_dir / entry["folder"])
    finally:
        safe_rmtree(copying, [rig])


def library_lines(libraries: list[dict]) -> list[str]:
    """What a person reads after the copy: the version taken, the folders passed over, and a gameVersion that predates the build."""
    lines = []
    for entry in libraries:
        others = f"; not {', '.join(entry['not_chosen'])}" if entry["not_chosen"] else ""
        lines.append(f"  library {entry['id']} {entry['version']} copied from {entry['source']}{others}")
        if entry["game_version_note"]:
            lines.append(f"  WARN {entry['id']}: {entry['game_version_note']}")
    return lines

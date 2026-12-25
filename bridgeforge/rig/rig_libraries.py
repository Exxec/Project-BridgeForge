"""The libraries a test rig lacks, copied from a mods folder by id (ROADMAP-3 93.5).

BoxUtil (2026-11-17) and Particle Engine (100.8) were each found missing by hand: `probe-group install` enabled what the rig had
and said nothing about the rest. `missing_libraries` only reads, so a refusal leaves the rig as it was; `copy_libraries` copies.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

from bridgeforge.rig.rig_create import RigCreateError, _copy_library, _declared, _library_index, _refuse_links, other_major, resolve_libraries, version_rank
from bridgeforge.safeio import safe_rmtree

LUNALIB_ID = "lunalib"
COPYING_DIR = "_libraries-copying"  # beside mods/: a half-copied library must never look like an installed one


def missing_libraries(mods_dir: Path, wanted: list[str], provided: dict[str, str], libs_from: Path | None,
                      lunalib: bool | None = None) -> list[dict]:
    """One entry per library to copy, dependencies of dependencies included. `provided` ({mod id: rig folder}) is what this
    install puts into the rig itself: the caller names those mods' dependencies in `wanted`, because the rig may hold an older copy
    with others. `lunalib` True adds LunaLib when GraphicsLib is needed, None only when its jar uses it (RC8-25), False never.
    Raises RigCreateError when a library is missing and `libs_from` cannot give one this build's launcher enables."""
    from bridgeforge.probe.probe_group import SPEEDUP_MOD_ID, dependency_closure, rig_mod_ids
    from bridgeforge.rig.rig_doctor import core_build

    in_rig = rig_mod_ids(mods_dir)
    installed = {mod_id: folder for mod_id, folder in in_rig.items() if mod_id not in provided}
    have = {*installed, *provided}
    # The install enables SpeedUp whenever the rig has it.
    wanted = [*wanted, *([SPEEDUP_MOD_ID] if SPEEDUP_MOD_ID in installed else [])]
    present, gone = dependency_closure(mods_dir, wanted, installed)
    missing = [mod_id for mod_id in gone if mod_id not in have]
    if missing and libs_from is None:
        raise RigCreateError(f"the rig lacks {', '.join(missing)}, which these mods need; give --libs-from MODS_FOLDER to copy from")
    if libs_from is None:
        return []
    libs_from = Path(libs_from).expanduser().resolve()
    if not libs_from.is_dir():
        raise RigCreateError(f"--libs-from {libs_from} is not a folder")
    build = core_build(mods_dir.parent / "starsector-core") or ""
    found = _resolve(libs_from, missing, build, mods_dir, installed, have)
    if _wants_lunalib(lunalib, {**{i: mods_dir / installed[i] for i in present}, **{e["id"]: Path(e["source"]) for e in found}}, have, found, libs_from):
        found += _resolve(libs_from, [LUNALIB_ID], build, mods_dir, installed, {*have, *(e["id"] for e in found)})
    _check_found(found, build, mods_dir, provided)
    return found


def group_libraries(group: dict, providers: list[dict], queue: Path, mods_dir: Path, also_enable: list[str], libs_from: Path | None,
                    lunalib: bool | None, install_probe: bool) -> list[dict]:
    """The libraries the group's members, their staged providers and `--also-enable` need that the rig lacks (93.5)."""
    from bridgeforge.probe.probe_group import PROBE_FOLDER, PROBE_MOD_ID, ProbeGroupError, _mod_info, also_enable_ids, expand_also_enable, rig_mod_ids

    from bridgeforge.live.live_variants import member_working

    folders = [member_working(m, queue) for m in group["members"]]
    folders += [Path(p["source"]) if p.get("source") else queue / p["workspace"] / "working" for p in providers]
    wanted = [dep for folder in folders for dep in _declared(_mod_info(folder))]  # as they are now, not as the plan saw them
    provided = {m["mod_id"]: m["workspace"] for m in [*group["members"], *providers]}
    if install_probe:
        provided[PROBE_MOD_ID] = PROBE_FOLDER
    if libs_from is None:
        expand_also_enable(also_enable, {**rig_mod_ids(mods_dir), **provided})  # names every absent id, before the rig changes
    try:
        return missing_libraries(mods_dir, [*wanted, *also_enable_ids(also_enable)], provided, libs_from, lunalib=lunalib)
    except ValueError as exc:
        raise ProbeGroupError(str(exc)) from exc


def newest_copies(folders: list[Path]) -> list[Path]:
    """The copy built for 0.98 with the highest version (MagicLib 1.5.6 and 1.6.1 side by side, 93.5); more than one is a tie."""
    from bridgeforge.probe.probe_group import _mod_info

    usable = [(version_rank(info.get("version")), folder) for folder in folders
              if str((info := _mod_info(folder)).get("gameVersion") or "").startswith("0.98")]
    newest = max((version for version, _ in usable), default=None)
    return [folder for version, folder in usable if version == newest]


def _resolve(libs_from: Path, missing: list[str], build: str, mods_dir: Path, installed: dict[str, str], have: set[str]) -> list[dict]:
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.probe.probe_group import dependency_closure

    found: list[dict] = []
    while missing:
        batch = resolve_libraries(libs_from, missing, build, have=have)
        found += batch
        have = {*have, *(entry["id"] for entry in batch)}
        # A copied library may need one the rig already has, whose own dependency the rig lacks.
        declared = [dep for entry in batch for dep in _declared(read_mod_info(Path(entry["source"])) or {})]
        missing = [mod_id for mod_id in dependency_closure(mods_dir, declared, installed)[1] if mod_id not in have]
    return found


def _wants_lunalib(asked: bool | None, folders: dict[str, Path], have: set[str], found: list[dict], libs_from: Path) -> bool:
    """Whether to bring LunaLib along with GraphicsLib. Only when the folder has it: without it the install's advice says so."""
    from bridgeforge.probe.probe_group import GRAPHICSLIB_ID, graphicslib_needs_lunalib

    if asked is False or GRAPHICSLIB_ID not in folders or LUNALIB_ID in {*have, *(entry["id"] for entry in found)}:
        return False
    return LUNALIB_ID in _library_index(libs_from) and (asked is True or graphicslib_needs_lunalib(folders[GRAPHICSLIB_ID]))


def _check_found(found: list[dict], build: str, mods_dir: Path, provided: dict[str, str]) -> None:
    folders = {name.casefold() for name in provided.values()}
    for entry in found:
        if other_major(entry["game_version"], build):
            raise RigCreateError(f"{entry['id']}: {entry['game_version_note']}")
        _refuse_links(Path(entry["source"]), "library")
        if (mods_dir / entry["folder"]).exists() or entry["folder"].casefold() in folders:
            raise RigCreateError(f"{entry['id']} would be copied to {entry['folder']}, a folder that holds another mod in the rig")


def copy_libraries(libraries: list[dict], mods_dir: Path) -> None:
    """Copy each planned library, checked by hash, and move it into mods/ only when it is whole."""
    if not libraries:
        return
    rig = mods_dir.parent
    copying = rig / COPYING_DIR
    _remove_copying(copying, rig)  # left by an interrupted run
    copying.mkdir(parents=True)
    try:
        for entry in libraries:
            _copy_library(Path(entry["source"]), copying / entry["folder"])
        for entry in libraries:
            os.replace(copying / entry["folder"], mods_dir / entry["folder"])
    except BaseException as exc:
        try:
            _remove_copying(copying, rig)
        except OSError as left:
            exc.add_note(f"{copying} could not be removed: {left}")  # the copy's own failure is the one to report
        raise
    _remove_copying(copying, rig)


def _remove_copying(copying: Path, rig: Path) -> None:
    """Delete the folder, read-only files (a library's `.git` objects) included: Windows refuses to delete those."""
    for current, _dirs, files in os.walk(copying):
        for name in files:
            path = Path(current) / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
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

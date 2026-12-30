from __future__ import annotations

import fnmatch
import hashlib
import os
import posixpath
import re
import shutil
from pathlib import Path
from typing import Any

INCLUDED_DIRS = ("data", "jars", "graphics", "sounds")  # always included; any other top-level folder is too (below)
# Top-level folders that never ship. Everything else is copied: the game loads resources by path from the mod
# root, and Flux Reticle keeps its sprites in `sun_fr/graphics/` (settings.json points there). The old fixed
# INCLUDED_DIRS list left that folder out, so the rig copy crashed at startup with "Error loading
# [sun_fr/graphics/half.png]" (GRP-3, 2026-09-27), and release/archive would have shipped it broken.
EXCLUDED_TOP_DIRS = ("scratch", "out", "build", "disabled_files", "bin", "gradle", "meta-inf", "production", "test")  # tool and build folders
# Every root file ships: mods load arbitrary names from the root (Transfer All Items reads
# "transfer_all_items_settings.json.default"; the old *.json-style allowlist dropped it, GRP-7 Fatal 2026-09-27).
INCLUDED_ROOT_FILE_GLOBS = ("*",)
# BridgeForge's own reports/ sits at the top of working/ and never ships. Only there: IndEvo 5.1.d keeps ten icons in
# graphics/icons/reports/ (settings.json names graphics/icons/reports/rep.png); dropping "reports" at every depth left them
# out and the rig copy stopped with a Fatal at start-up (RC10RV-G23-0985a-20261219; ROADMAP-3 104.9).
TOP_LEVEL_ONLY_DIR_GLOBS = ("reports",)
# OS and VCS litter never ships: the game ignores it and it only bloats or confuses a release.
LITTER_DIR_GLOBS = ("__MACOSX", ".git", ".svn", ".idea", ".vscode")
# Source folders stay out at every depth: the 2026-12-19 queue survey found nested src* only as source or build folders
# (jars/src, production/.../src, src/src, data/shipsystems/scripts/ai/src holding stray .java). Shipping a nested one would
# put loose .java where the game's script loader may meet it; a resource inside one is named by dropped_resources instead.
EXCLUDE_DIR_NAME_GLOBS = ("src*", *LITTER_DIR_GLOBS)
EXCLUDE_FILE_NAME_GLOBS = ("*.bak", "*.iml", "*.pre-*", "*orig-backup*", "src.zip", "Thumbs.db", "desktop.ini", ".DS_Store")
# Source code and build files: what a source folder is expected to hold, so leaving them out is not a lost resource.
NON_RESOURCE_SUFFIXES = frozenset({".java", ".kt", ".kts", ".class", ".groovy", ".scala", ".gradle", ".xml", ".properties",
                                   ".mf", ".md"})


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def _is_excluded(relative_posix_path: str) -> bool:
    """True for a path (relative to the mod root) the shipped copy leaves out."""
    parts = relative_posix_path.split("/")
    folders = parts[:-1]
    if folders and _matches(folders[0], TOP_LEVEL_ONLY_DIR_GLOBS):
        return True
    if any(_matches(part, EXCLUDE_DIR_NAME_GLOBS) for part in folders):
        return True
    return _matches(parts[-1], EXCLUDE_FILE_NAME_GLOBS)


from .mod_files import find_mod_root as _find_mod_root  # noqa: E402  the old name; ModRootError is a ValueError (96.5 A4)


def _shipped_top_dirs(root: Path) -> list[str]:
    """The top-level folders the shipped copy walks, under their on-disk names."""
    # Folder names are matched case-insensitively and walked under their on-disk spelling: on Windows root/"data"
    # also opens a "Data" folder, which the extra list then walked a second time, so Faction Relationships
    # Uniquified's rules.csv was listed (and zipped) as both Data/ and data/ (2026-10-04).
    on_disk = {child.name.lower(): child.name for child in sorted(root.iterdir()) if child.is_dir()}
    included_lower = {name.lower() for name in INCLUDED_DIRS}
    included = [on_disk.get(name.lower(), name) for name in INCLUDED_DIRS]
    extra = sorted(child.name for child in root.iterdir() if child.is_dir() and child.name.lower() not in included_lower
                   and not child.name.startswith(".") and child.name.lower() not in EXCLUDED_TOP_DIRS
                   and not _matches(child.name, (*TOP_LEVEL_ONLY_DIR_GLOBS, *EXCLUDE_DIR_NAME_GLOBS)))
    return [name for name in (*included, *extra) if (root / name).is_dir()]


def _collect(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for name in _shipped_top_dirs(root):
        for item in sorted((root / name).rglob("*")):
            if not item.is_file():
                continue
            # Judged only by its path from the mod root: judging it again without its top folder too (as before 104.9)
            # read graphics/reports/ as a top-level reports/ folder.
            relative = item.relative_to(root).as_posix()
            if not _is_excluded(relative):
                files[relative] = item
    for item in sorted(root.iterdir()):
        if not item.is_file() or not any(fnmatch.fnmatch(item.name.lower(), pattern) for pattern in INCLUDED_ROOT_FILE_GLOBS):
            continue
        if not _is_excluded(item.name):
            files[item.name] = item
    mod_info = root / "mod_info.json"
    if mod_info.is_file():
        files["mod_info.json"] = mod_info
        # Jars mod_info.json declares are runtime payload wherever they live. SEEKER loads
        # "jar/SEEKER.jar" (singular), which the fixed INCLUDED_DIRS never saw: drift reported PASS,
        # --sync never copied a patched jar, and a release would have shipped without its code
        # (live bug BF-DRIFT-01, 2026-09-13).
        spelled = {relative.casefold(): relative for relative in files}
        for relative in _declared_jars(mod_info):
            item = root / relative
            if not item.is_file() or _is_excluded(relative):
                continue
            # "Jars/X.jar" for jars/X.jar on disk is one file on Windows and was listed, and zipped, twice (106.3 B15).
            twin = spelled.get(relative.casefold())
            if twin is None or not os.path.samefile(files[twin], item):
                files[relative] = item
                spelled.setdefault(relative.casefold(), relative)  # a jar outside the walked folders, declared in two spellings
    return files


def dropped_resources(root: Path, collected: dict[str, Path] | None = None) -> list[str]:
    """Files under the shipped top-level folders that the shipped copy leaves out, other than source code, build files,
    backups and OS/VCS litter (ROADMAP-3 104.9).

    The copy checks compare two copies made by the same filter, so they never see a file the filter wrongly drops. This
    walks the folders unfiltered instead; anything listed is a resource the game may load by path and the copy lacks."""
    shipped = _collect(root) if collected is None else collected
    dropped = []
    for name in _shipped_top_dirs(root):
        for item in sorted((root / name).rglob("*")):
            relative = item.relative_to(root).as_posix()
            if not item.is_file() or relative in shipped or item.suffix.lower() in NON_RESOURCE_SUFFIXES:
                continue
            parts = relative.split("/")
            if _matches(parts[-1], EXCLUDE_FILE_NAME_GLOBS) or any(_matches(part, LITTER_DIR_GLOBS) for part in parts[:-1]):
                continue
            dropped.append(relative)
    return sorted(dropped)


_JARS_ARRAY = re.compile(r'"jars"\s*:\s*\[([^\]]*)\]', re.DOTALL)


def _declared_jars(mod_info: Path) -> list[str]:
    """Relative jar paths from mod_info.json's "jars" array, as the game reads it: a commented-out line above the real one was
    taken instead (106.3 B15). Text the lenient reader refuses is searched for the array, its `#` lines left out."""
    from .mod_files import read_mod_info

    info = read_mod_info(mod_info.parent)
    if info is not None:
        jars = info.get("jars")
        entries = [entry for entry in jars if isinstance(entry, str)] if isinstance(jars, list) else []
    else:
        try:
            text = mod_info.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return []
        match = _JARS_ARRAY.search("\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#")))
        entries = re.findall(r'"([^"]+)"', match.group(1)) if match else []
    return [path for entry in entries if entry.strip() and (path := posixpath.normpath(entry.replace("\\", "/").lstrip("./"))).split("/")[0] != ".."]


def compare_copies(working_copy: Path, deployed_copy: Path) -> dict[str, Any]:
    """Hash-compare a mod working copy against its deployed/test-rig copy; never modifies either side."""
    working_root = _find_mod_root(working_copy)
    deployed_root = _find_mod_root(deployed_copy)
    working_files = _collect(working_root)
    deployed_files = _collect(deployed_root)
    working_names = set(working_files)
    deployed_names = set(deployed_files)

    missing_in_deployed = sorted(working_names - deployed_names)
    extra_in_deployed = sorted(deployed_names - working_names)
    different: list[dict[str, str]] = []
    for name in sorted(working_names & deployed_names):
        working_path, deployed_path = working_files[name], deployed_files[name]
        working_hash = hashlib.sha256(working_path.read_bytes()).hexdigest()
        deployed_hash = hashlib.sha256(deployed_path.read_bytes()).hexdigest()
        if working_hash == deployed_hash:
            continue
        working_mtime, deployed_mtime = working_path.stat().st_mtime, deployed_path.stat().st_mtime
        if working_mtime > deployed_mtime:
            newer_side = "working"
        elif deployed_mtime > working_mtime:
            newer_side = "deployed"
        else:
            newer_side = "equal"
        different.append({"path": name, "newer_side": newer_side})

    drift_count = len(missing_in_deployed) + len(extra_in_deployed) + len(different)
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_COPY_DRIFT",
        "working_root": str(working_root),
        "deployed_root": str(deployed_root),
        "missing_in_deployed": missing_in_deployed,
        "different": different,
        "extra_in_deployed": extra_in_deployed,
        "drift_count": drift_count,
        "status": "PASS" if drift_count == 0 else "DRIFT",
        # Not drift (both copies lack them alike) but a gap in the shipped copy itself; 104.9.
        "dropped_resources": dropped_resources(working_root, working_files),
    }


def sync_copies(working_copy: Path, deployed_copy: Path, prune: bool = False, today: str | None = None) -> dict[str, Any]:
    """Make a rig copy match its working copy: copy missing and different files working -> deployed.

    Never copies deployed -> working. With `prune`, files only the deployed copy has are moved (not
    deleted) to `<rig>/pruned/<date>/<mod>/`. Refuses unless the deployed copy sits in `<rig>/mods/` of a
    rig whose starsector-core is a junction/symlink, so the real install is never written to.
    """
    from datetime import date

    from bridgeforge.probe.probe_config import _is_link

    deployed_path = Path(deployed_copy).expanduser()
    if not deployed_path.exists():
        # First copy (ROADMAP P15 item 20.7): prepare-test refused a rig folder that did not exist yet.
        rig = deployed_path.resolve().parent.parent
        if deployed_path.resolve().parent.name.lower() != "mods" or not _is_link(rig / "starsector-core"):
            raise ValueError(f"{deployed_path} does not exist and is not in <rig>/mods/ of a linked rig; nothing was created.")
        deployed_path.mkdir()
        (deployed_path / "mod_info.json").write_bytes((_find_mod_root(Path(working_copy)) / "mod_info.json").read_bytes())
    before = compare_copies(working_copy, deployed_copy)
    working_root, deployed_root = Path(before["working_root"]), Path(before["deployed_root"])
    rig = deployed_root.parent.parent
    if deployed_root.parent.name.lower() != "mods" or not _is_link(rig / "starsector-core"):
        raise ValueError(f"{deployed_root} is not in <rig>/mods/ of a rig whose starsector-core is a junction/symlink; "
                         "copy-drift --sync only writes into a test rig.")
    copied: list[str] = []
    for relative in [*before["missing_in_deployed"], *[item["path"] for item in before["different"]]]:
        destination = deployed_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(working_root / relative, destination)
        copied.append(relative)
    moved: list[str] = []
    pruned_to = rig / "pruned" / (today or date.today().isoformat()) / deployed_root.name
    if prune:
        for relative in before["extra_in_deployed"]:
            destination = pruned_to / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(deployed_root / relative), str(destination))
            moved.append(relative)
    after = compare_copies(working_copy, deployed_copy)
    return {"schema_version": 1, "mode": "COPY_DRIFT_SYNC", "working_root": str(working_root), "deployed_root": str(deployed_root),
            "copied": copied, "pruned": moved, "pruned_to": str(pruned_to) if moved else None,
            "extra_kept": [] if prune else before["extra_in_deployed"], "drift_after": after["drift_count"], "status": after["status"]}

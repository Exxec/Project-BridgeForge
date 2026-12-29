"""The questions asked before a run tool writes into a rig (ROADMAP-3 106.3, review D2).

`prepare-test --sync`, the raid mod and the capacity mod wrote into any folder with a `starsector-core`, a real install included.
`copy_drift.sync_copies` had the link check; the three tools now share this one, asked before their first write.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .safeio import atomic_write_text, safe_rmtree


class RigRefused(ValueError):
    """The folder is not a rig this tool may write into."""


def writable_rig(rig: Path | str, action: str) -> Path:
    """The rig's resolved path, or a refusal: its `starsector-core` is a junction/symlink, its `mods` is its own folder, and no run
    owns it. A `mods` that links into another install would carry every write there."""
    from .boot_test import _is_link
    from .run_manifest import refuse_if_owned

    root = Path(rig).expanduser().resolve()
    core = root / "starsector-core"
    if not core.exists():
        raise RigRefused(f"{root} is not a rig (it has no starsector-core); {action} refused, nothing was written")
    if not _is_link(core):
        raise RigRefused(f"{core} is not a junction/symlink, so this may be a real install; {action} refused, nothing was written")
    if (root / "mods").resolve() != root / "mods":
        raise RigRefused(f"{root / 'mods'} is a link to {(root / 'mods').resolve()}; {action} refused, nothing was written")
    refuse_if_owned(root, action)
    return root


def rig_of_mod_folder(folder: Path | str) -> Path:
    """The rig whose `mods` holds `folder`, judged by where the folder stands, not by where a junction there points."""
    placed = Path(os.path.abspath(Path(folder).expanduser()))
    if placed.parent.name.lower() != "mods":
        raise RigRefused(f"{placed} is not in the mods folder of a rig")
    return placed.parent.parent.resolve()


def enabled_mods(rig: Path) -> list[str]:
    """The ids `mods/enabled_mods.json` lists; none without the file. A file that cannot be read is refused, never taken for empty:
    writing it back would switch every mod off."""
    path = rig / "mods" / "enabled_mods.json"
    if not path.is_file():
        return []
    try:
        listed = json.loads(path.read_text(encoding="utf-8-sig")).get("enabledMods", [])
    except (OSError, ValueError, AttributeError) as exc:
        raise RigRefused(f"cannot read {path} ({type(exc).__name__}: {exc}); nothing was written") from exc
    if not isinstance(listed, list):
        raise RigRefused(f"{path}: enabledMods is not a list; nothing was written")
    return [mod for mod in listed if isinstance(mod, str)]


def place_test_mod(rig: Path, source: Path, folder: str, mod_id: str, files: dict[Path, str] | None = None) -> Path:
    """Copy a BridgeForge test mod into `<rig>/mods/<folder>`, write `files` into the copy and enable it beside what is enabled.
    The caller has asked `writable_rig` first."""
    if not (Path(source) / "mod_info.json").is_file():
        raise RigRefused(f"{source} holds no mod_info.json, so there is no {mod_id} to install; nothing was written")
    enabled = enabled_mods(rig)
    target = rig / "mods" / folder
    if target.exists():
        safe_rmtree(target, [rig / "mods"])
    shutil.copytree(source, target)
    for relative, text in (files or {}).items():
        atomic_write_text(target / relative, text)
    atomic_write_text(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": enabled if mod_id in enabled else [*enabled, mod_id]}))
    return target

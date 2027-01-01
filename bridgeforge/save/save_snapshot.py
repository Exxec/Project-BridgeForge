from __future__ import annotations

import json
import os
import re
import shutil
import stat
import time
from pathlib import Path
from typing import Any

from ..safeio import UnsafePathError, _replace, atomic_write_json, safe_rmtree
from ..boot_test import _is_link, _running_java_under
from bridgeforge.file_hash import file_hashes as _hash_tree  # 96.5 A10

"""Roadmap P3b-D: `save-snapshot {tag,list,restore}`.

Snapshots are plain file copies of a rig's own `<runtime_dir>/saves/<save_name>/` folder, taken and
restored entirely inside the rig -- never edited, never touched while the game might be writing to
them (both `_refuse_non_rig` and `_refuse_running` guard every entry point below, the same pattern
`boot_test`/`probe_config`/`compat_sets` already use). `saves/common` (the probe's own config/marker
files, never a save) is refused as a save name in both directions.
"""

SNAPSHOTS_DIR_NAME = "save_snapshots"
MANIFEST_FILE = "manifest.json"
COMMON_SAVE_NAME = "common"

# No leading dot: such a folder is one this module is still writing. No dot at the end: Windows drops it, so `t1.` is `t1`.
_TAG_RE = re.compile(r"^[A-Za-z0-9_\-](?:[A-Za-z0-9_.\-]*[A-Za-z0-9_\-])?$")
_MOD_SPEC_BLOCK_RE = re.compile(r"<spec\b[^>]*>(?P<body>.*?)</spec>", re.DOTALL)
_MOD_NAME_RE = re.compile(r"<name>(?P<name>[^<]*)</name>")
_MOD_ID_RE = re.compile(r"<id>(?P<id>[^<]*)</id>")
# Matches build_tag.py's own "[LABEL rN]" name suffix convention (any label, not just "BF"), so a
# snapshot manifest records whatever build-tag label a mod in the save actually carries.
_BUILD_TAG_SUFFIX_RE = re.compile(r"\[(?P<label>[A-Za-z0-9]+)\s+r(?P<build>\d+)\]\s*$")


class SaveSnapshotError(ValueError):
    """Raised when a save snapshot cannot be tagged, listed, or restored."""


def _refuse_non_rig(runtime_dir: Path) -> None:
    core_path = runtime_dir / "starsector-core"
    if not _is_link(core_path):
        raise SaveSnapshotError(
            f"{core_path} is not a junction/symlink. save-snapshot refuses to touch a non-isolated "
            "runtime's saves folder."
        )
    if _is_link(_saves_dir(runtime_dir)):  # rig-create makes a real folder; a link may lead to a player's own saves
        raise SaveSnapshotError(f"{_saves_dir(runtime_dir)} is a link to another folder. save-snapshot only reads and writes a rig's own saves.")


def _refuse_running(runtime_dir: Path) -> None:
    running = _running_java_under(runtime_dir)
    if running:
        pids = ", ".join(str(item.get("pid")) for item in running)
        raise SaveSnapshotError(
            f"java.exe already running under {runtime_dir} (pid {pids}). Stop it before a snapshot "
            "operation reads/writes saves/, which the running game may itself be writing to."
        )


def _saves_dir(runtime_dir: Path) -> Path:
    return runtime_dir / "saves"


def _snapshots_root(runtime_dir: Path) -> Path:
    return runtime_dir / SNAPSHOTS_DIR_NAME


def _clear_read_only(folder: Path) -> None:
    """Makes the files of a folder that is to be deleted deletable. Links are left alone: what they lead to is not the folder's."""
    for current, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not _is_link(Path(current) / name)]
        for path in (Path(current) / name for name in (*dirs, *files)):
            if not _is_link(path) and not path.stat().st_mode & stat.S_IWRITE:
                path.chmod(path.stat().st_mode | stat.S_IWRITE)


def _discard(path: Path, root: Path) -> bool:
    """Deletes a folder this module made or moved aside; False when it could not (something holds it open)."""
    try:
        if path.is_dir() and not _is_link(path):
            _clear_read_only(path)
        safe_rmtree(path, [root])
    except (OSError, UnsafePathError):
        # The answer is the report: a restore then says where the old save was left.
        return False
    return True


def _verified_copy(source: Path, dest: Path, hashes: dict[str, str]) -> None:
    """Copies a save folder and compares the copy with `hashes`, the source's: a copy cut short must not pass for the save."""
    shutil.copytree(source, dest)
    if _hash_tree(dest) != hashes:
        raise SaveSnapshotError(f"the copy of {source} is not the same as its source; nothing was changed")


def _extract_bf_build_tags(descriptor_path: Path) -> dict[str, str]:
    """Best-effort {mod_id: mod_name} for every mod in a save's descriptor.xml whose <name> carries
    a build_tag.py-style "[LABEL rN]" suffix. Never raises: a missing/malformed descriptor.xml (or a
    mod entry missing either field) just contributes nothing, since this is manifest metadata, not
    something a snapshot should ever refuse over.
    """
    tags: dict[str, str] = {}
    try:
        text = descriptor_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return tags
    for block in _MOD_SPEC_BLOCK_RE.finditer(text):
        body = block.group("body")
        name_match = _MOD_NAME_RE.search(body)
        id_match = _MOD_ID_RE.search(body)
        if not name_match or not id_match:
            continue
        name = name_match.group("name")
        if _BUILD_TAG_SUFFIX_RE.search(name):
            tags[id_match.group("id")] = name
    return tags


def _validate_tag(tag: str) -> None:
    if not tag or not _TAG_RE.match(tag):
        raise SaveSnapshotError(f"Invalid snapshot tag {tag!r}; use only letters, digits, '_', '-', '.'.")


def _validate_save_name(name: str, *, what: str) -> None:
    """A plain folder name. Windows compares names without regard to case and drops dots and spaces at the end, so `Common` and
    `common.` are `saves/common`; a colon names a stream of another folder."""
    plain = (name or "").rstrip(". ")
    if not plain or plain != name or plain.casefold() == COMMON_SAVE_NAME or any(char in name for char in '/\\:*?"<>|'):
        raise SaveSnapshotError(f"Refusing to use {name!r} as a {what} (not a real save name).")


def snapshot_tag(runtime_dir: Path, save_name: str, tag: str) -> dict[str, Any]:
    """Copy <runtime_dir>/saves/<save_name>/ into <runtime_dir>/save_snapshots/<tag>/<save_name>/.

    Writes a manifest.json alongside the copy: tag, source save, any BF-style build tags found in the
    copied descriptor.xml, a created timestamp, and a sha256 per file of the source, which the copy is compared with. The
    snapshot is built beside its place and appears there only when complete. Refuses unless
    runtime_dir/starsector-core is a junction/symlink, refuses if a rig java.exe is already running
    (it may be mid-write to the very save being copied), and refuses save_name == "common" (the
    probe's own config folder, never a save) or an already-used tag.
    """
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    _refuse_non_rig(runtime_dir)
    _refuse_running(runtime_dir)
    _validate_tag(tag)
    _validate_save_name(save_name, what="save name")

    source = _saves_dir(runtime_dir) / save_name
    if not source.is_dir() or not (source / "descriptor.xml").is_file():
        raise SaveSnapshotError(f"{source} is not an existing save directory (no descriptor.xml).")

    snapshot_root = _snapshots_root(runtime_dir) / tag
    dest = snapshot_root / save_name
    if snapshot_root.exists():
        raise SaveSnapshotError(f"{snapshot_root} already exists; choose a different tag.")

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "tag": tag,
        "source_save": save_name,
        "bf_build_tags": _extract_bf_build_tags(source / "descriptor.xml"),
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hashes": _hash_tree(source),
    }
    building = snapshot_root.with_name(f".{tag}.partial-{os.getpid()}")
    try:
        building.mkdir(parents=True)
        _verified_copy(source, building / save_name, manifest["hashes"])  # type: ignore[arg-type]
        atomic_write_json(building / MANIFEST_FILE, manifest, sort_keys=True)
        _replace(str(building), snapshot_root)
    except (OSError, SaveSnapshotError) as exc:
        _discard(building, _snapshots_root(runtime_dir))
        raise SaveSnapshotError(f"snapshot {tag!r} was not made: {exc}") from exc
    manifest_path = snapshot_root / MANIFEST_FILE

    return {
        "schema_version": 1,
        "mode": "SAVE_SNAPSHOT_TAG",
        "runtime_dir": str(runtime_dir),
        "tag": tag,
        "source_save": save_name,
        "snapshot_dir": str(dest),
        "manifest_path": str(manifest_path),
        "manifest": manifest,
    }


def snapshot_list(runtime_dir: Path) -> list[dict[str, Any]]:
    """List every snapshot tag under <runtime_dir>/save_snapshots/, each with its parsed manifest."""
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    root = _snapshots_root(runtime_dir)
    if not root.is_dir():
        return []
    results: list[dict[str, Any]] = []
    for child in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        manifest_path = child / MANIFEST_FILE
        manifest: dict[str, Any] | None = None
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                manifest = None
        results.append({"tag": child.name, "path": str(child), "manifest": manifest})
    return results


def _checked_hashes(manifest: dict, manifest_path: Path, save_dir: Path) -> dict[str, str]:
    """The manifest's hashes, after comparing the snapshot with them."""
    hashes = manifest.get("hashes")
    if not isinstance(hashes, dict) or not hashes:
        raise SaveSnapshotError(f"{manifest_path} has no file hashes, so the snapshot cannot be checked; nothing was restored.")
    found = _hash_tree(save_dir)
    if found != hashes:
        changed = sorted(name for name in {*hashes, *found} if hashes.get(name) != found.get(name))
        raise SaveSnapshotError(f"{save_dir} is not what was tagged ({', '.join(changed[:5])}); nothing was restored.")
    return hashes


def _put_back(aside: Path, dest: Path, why: BaseException) -> None:
    """After a swap that failed or was interrupted: the old save returns to its place, unless the new one got there."""
    if dest.exists() or not aside.exists():
        return
    try:
        _replace(str(aside), dest)
    except (OSError, KeyboardInterrupt) as exc:
        raise SaveSnapshotError(f"the swap failed ({why!r}) and the save could not be put back: it is whole at {aside}; move it back by hand") from exc


def _swap_in(copy: Path, dest: Path) -> str | None:
    """Puts the finished `copy` at `dest`. A save already there is moved aside first and put back when the swap fails or is
    interrupted; it is deleted only afterwards. Returns the path of what is left of the old save when it could not be deleted."""
    if not dest.exists():
        _replace(str(copy), dest)
        return None
    aside = dest.with_name(f".{dest.name}.replaced-{os.getpid()}")
    try:
        _replace(str(dest), aside)
        _replace(str(copy), dest)
    except BaseException as exc:
        _put_back(aside, dest, exc)
        raise
    try:
        return None if _discard(aside, dest.parent) else str(aside)
    except KeyboardInterrupt:
        # The restore is done; the answer names what was not yet deleted.
        return str(aside)


def snapshot_restore(
    runtime_dir: Path,
    tag: str,
    *,
    as_name: str | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Copy a tagged snapshot's save folder back into <runtime_dir>/saves/<as_name or source_save>/.

    Never overwrites an existing save unless replace=True, and never touches saves/common (refused as
    both a snapshot source and a restore destination name). The snapshot is checked against its manifest's hashes, copied beside the
    save, and only then swapped with it: a restore that fails leaves the save as it was. Refuses unless
    runtime_dir/starsector-core is a junction/symlink, and refuses if a rig java.exe is already
    running.
    """
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    _refuse_non_rig(runtime_dir)
    _refuse_running(runtime_dir)
    _validate_tag(tag)

    snapshot_root = _snapshots_root(runtime_dir) / tag
    manifest_path = snapshot_root / MANIFEST_FILE
    if not manifest_path.is_file():
        raise SaveSnapshotError(f"No snapshot manifest at {manifest_path}; unknown tag {tag!r}.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SaveSnapshotError(f"{manifest_path} could not be read: {exc}") from exc

    source_save = manifest.get("source_save") if isinstance(manifest, dict) else None
    if not isinstance(source_save, str) or not source_save:
        raise SaveSnapshotError(f"{manifest_path} has no usable 'source_save'.")

    snapshot_save_dir = snapshot_root / source_save
    if not snapshot_save_dir.is_dir():
        raise SaveSnapshotError(f"{snapshot_save_dir} (the snapshot's copied save) is missing.")

    dest_name = as_name or source_save
    _validate_save_name(dest_name, what="restore destination name")
    dest = _saves_dir(runtime_dir) / dest_name

    if dest.exists() and not replace:
        raise SaveSnapshotError(f"{dest} already exists; pass replace=True (--replace) to overwrite it.")

    hashes = _checked_hashes(manifest, manifest_path, snapshot_save_dir)
    copy = dest.with_name(f".{dest_name}.restoring-{os.getpid()}")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _verified_copy(snapshot_save_dir, copy, hashes)
        left = _swap_in(copy, dest)
    except (OSError, SaveSnapshotError) as exc:
        _discard(copy, dest.parent)
        raise SaveSnapshotError(f"snapshot {tag!r} was not restored; no save was deleted: {exc}") from exc
    except KeyboardInterrupt:
        _discard(copy, dest.parent)
        raise

    return {
        "schema_version": 1,
        "mode": "SAVE_SNAPSHOT_RESTORE",
        "runtime_dir": str(runtime_dir),
        "tag": tag,
        "source_save": source_save,
        "restored_to": str(dest),
        "replaced": replace,
        "old_save_left_at": left,
    }

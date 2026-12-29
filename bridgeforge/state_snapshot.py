"""`state-snapshot`: an append-only copy of the state that cannot be rebuilt (ROADMAP 70 H4).

Copies `Done/`, `bridgeforge-state/`, every `In operation/<workspace>/working` and the Claude memory folder to a destination, to guard
against a wrong delete or an overwrite (it is not a disk-failure backup unless the destination is another disk). It never deletes: a
changed file's previous copy moves to `versions/<stamp>/` before the new one lands. A file gone from its source stays in `current/`, and
`snapshot-<stamp>.json` names it under `gone` (a whole source under `gone_sources`), so a restore can leave it out (106.3 B8). The same
record counts each source's files (`files`), so a restore sees one that is missing, and names the folders it was not let into (`unlisted`).
A run from another folder than the last one's, or without the Done/, bridgeforge-state/ or In operation/ the snapshot holds, is refused: every source would read as deleted. Per-source progress lines and a resumable
checkpoint follow the long-running-command rule; `--quiet` turns the lines off.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .file_hash import tree_state
from .move_machine import claude_memory_dir
from .paths import data_root
from .progress import Checkpoint, report
from .safeio import _is_link, atomic_write_json

# Read by snapshot_restore (ROADMAP 75 R8); bump when current/ or the identity file changes shape. `gone` (106.3) is an addition: a
# snapshot without it reads as before, and the restore then says that deletions were not recorded.
SNAPSHOT_FORMAT = 1
TOP_LABELS = ("Done", "bridgeforge-state", "claude-memory")  # the labels `snapshot_sources` gives besides In operation/<workspace>/working
MTIME_SLACK_SECONDS = 2.0  # FAT/exFAT destinations store mtimes to two seconds


def snapshot_sources(root: Path, claude_home: Path) -> dict[str, Path]:
    """{label: folder}: the labels become folders under `current/`."""
    sources: dict[str, Path] = {}
    for name in ("Done", "bridgeforge-state"):
        if (root / name).is_dir():
            sources[name] = root / name
    queue = root / "In operation"
    if queue.is_dir():
        for workspace in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working").is_dir()):
            sources[f"In operation/{workspace.name}/working"] = workspace / "working"
    memory = claude_memory_dir(root, claude_home)
    if memory.is_dir():
        sources["claude-memory"] = memory
    return sources


def _unchanged(source: Path, target: Path) -> bool:
    try:
        a, b = source.stat(), target.stat()
    except OSError:
        return False
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= MTIME_SLACK_SECONDS


def _copy_into(source: Path, target: Path, version_root: Path, label: str, relative: Path, stats: dict) -> None:
    blocked = next((p for p in target.parents if p.is_file()), None) if not target.parent.is_dir() else None
    if blocked is not None:  # a file of an earlier run that is a folder now: it is kept as an older version
        kept = version_root / blocked.relative_to(version_root.parent.parent / "current")
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(blocked), str(kept))
        stats["versioned"] += 1
    if target.exists():
        if _unchanged(source, target):
            stats["skipped"] += 1
            return
        kept = version_root / label / relative
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(kept))
        stats["versioned"] += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".bfpartial")
    shutil.copy2(source, partial)
    if partial.stat().st_size != source.stat().st_size:
        partial.unlink()
        raise OSError(f"{source}: copy has a different size")
    os.replace(partial, target)
    stats["copied"] += 1
    stats["bytes"] += source.stat().st_size


def _copy_source(label: str, folder: Path, current: Path, version_root: Path) -> dict:
    """`unlisted`: the folders Windows did not let us into. They are not errors, which would make every snapshot unfit for a restore: eight
    locked temporary folders lie in the owner's bridgeforge-state (2026-12-29). The record and the restore name them (106.3 C3)."""
    stats = {"copied": 0, "versioned": 0, "skipped": 0, "bytes": 0}
    errors: list[str] = []
    unlisted: list[str] = []
    found = [Path(here) / name for here, _dirs, names in os.walk(folder, onerror=lambda exc: unlisted.append(_relative(exc.filename, folder)))
             for name in names if not name.endswith(".bfpartial")]
    for path in sorted(found):
        if not path.is_file():
            continue
        relative = path.relative_to(folder)
        try:
            _copy_into(path, current / label / relative, version_root, label, relative, stats)
        except OSError as exc:
            errors.append(f"{relative}: {exc}")
    gone, unknown = _gone(folder, current / label)
    return {**stats, "gone": gone, "unlisted": sorted(unlisted), "errors": [*errors, *unknown]}


def _relative(path: object, folder: Path) -> str:
    return Path(os.path.relpath(str(path), folder)).as_posix()


def _gone(folder: Path, copied: Path) -> tuple[list[str], list[str]]:
    """(files of the snapshot's `copied` folder that the source no longer has, files it cannot be told for). Only a source path that is
    not there counts: one that cannot be read (a locked folder, a link to a drive that is away) is an error, never a deletion, since a
    restore leaves the first out."""
    gone: list[str] = []
    errors: list[str] = []
    for here, _dirs, names in os.walk(copied):
        offline: Path | None = None
        looked = False
        for name in names:
            relative = (Path(here) / name).relative_to(copied)
            if name.endswith(".bfpartial"):
                continue
            try:
                (folder / relative).lstat()
            except (FileNotFoundError, NotADirectoryError):
                if not looked:  # once for each folder
                    offline, looked = _offline_link((folder / relative).parent), True
                if offline is None:
                    gone.append(relative.as_posix())
                elif (text := f"{offline.relative_to(folder) if offline.is_relative_to(folder) else offline}: {OFFLINE}") not in errors:
                    errors.append(text)
            except OSError as exc:
                errors.append(f"{relative}: cannot tell whether it was deleted ({exc})")
    return sorted(gone), errors


OFFLINE = "a link whose target is not there now, so what lies behind it cannot be told from deleted files"


def _offline_link(path: Path) -> Path | None:
    """The link at or above `path` whose target does not exist (a junction to a drive that is away), or None."""
    return next((p for p in (path, *path.parents) if _is_link(p) and not p.exists()), None)


def held_labels(current: Path) -> list[str]:
    """The source labels a snapshot's `current/` holds files for, whichever run copied them."""
    queue = current / "In operation"
    workspaces = sorted(p.name for p in queue.iterdir() if (p / "working").is_dir()) if queue.is_dir() else []
    return [*(label for label in TOP_LABELS if (current / label).is_dir()), *(f"In operation/{name}/working" for name in workspaces)]


def _gone_sources(root: Path, claude_home: Path, sources: dict[str, Path], current: Path) -> tuple[list[str], list[str]]:
    """(labels `current/` holds whose whole folder is gone from the source, those it cannot be told for). A workspace deleted, or moved
    away after its archive, was named nowhere: no run walked it any more."""
    gone, errors = [], []
    read = {os.path.normcase(label) for label in sources}
    for label in held_labels(current):
        if os.path.normcase(label) in read:
            continue
        path = claude_memory_dir(root, claude_home) if label == "claude-memory" else root / label
        try:
            path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            offline = _offline_link(path)
            if offline is None:
                gone.append(label)
            else:
                errors.append(f"{label}: {offline} is {OFFLINE}")
        except OSError as exc:
            errors.append(f"{label}: cannot tell whether it was deleted ({exc})")
        else:
            errors.append(f"{label}: {path} is there but could not be read as a source folder")
    return gone, errors


def _last_root(destination: Path) -> str | None:
    """The root the newest readable record of this destination names; None for a first run."""
    for record in sorted(destination.glob("snapshot-*.json"), reverse=True):
        try:
            named = json.loads(record.read_text(encoding="utf-8")).get("root")
        except (OSError, ValueError, AttributeError):  # a damaged record names no root; the one before it does
            continue
        if isinstance(named, str) and named:
            return named
    return None


def _refuse_another_root(root: Path, destination: Path, sources: dict[str, Path]) -> None:
    """A run from the wrong folder (a worktree with a small bridgeforge-state/) records everything else as deleted, and the next restore
    leaves it all out (106.3 C2)."""
    last = _last_root(destination)
    how = "Give the right --root, another --to, or --new-root when this is meant"
    if last is not None and os.path.normcase(Path(last).resolve()) != os.path.normcase(root):
        raise ValueError(f"{destination} holds snapshots of {last}, not of {root}. {how}")
    current = destination / "current"
    if "Done" not in sources and (current / "Done").is_dir():
        raise ValueError(f"{root} has no Done/ folder, and the snapshot in {destination} holds one: it would read as deleted. {how}")
    for name in ("bridgeforge-state", "In operation"):
        if (current / name).is_dir() and not (root / name).exists() and _offline_link(root / name) is None:  # an offline link is an error later
            raise ValueError(f"{root} has no {name}/ folder, and the snapshot in {destination} holds one: it would read as deleted. {how}")
    if _all_gone(root / "Done", current / "Done"):
        raise ValueError(f"{root / 'Done'} has none of the files that the snapshot in {destination} holds of it: all would read as deleted. {how}")


def _all_gone(folder: Path, copied: Path) -> bool:
    """Whether `copied` holds files and `folder` has not one of them. It ends at the first that is there, so a sound source costs little."""
    any_file = False
    for here, _dirs, names in os.walk(copied):
        for name in names:
            if name.endswith(".bfpartial"):
                continue
            any_file = True
            try:
                (folder / (Path(here) / name).relative_to(copied)).lstat()
            except (FileNotFoundError, NotADirectoryError):  # gone; the next file may be there
                continue
            except OSError:  # there, or not to be told: `_gone` makes it an error, never a deletion
                return False
            return False
    return any_file


def take_snapshot(root: Path, destination: Path, claude_home: Path, quiet: bool = False, stamp: str | None = None, new_root: bool = False) -> dict:
    root, destination = Path(root).resolve(), Path(destination).resolve()
    if not root.is_dir():
        raise ValueError(f"--root {root} is not a folder; every source would read as deleted")
    sources = snapshot_sources(root, Path(claude_home))
    for label, folder in sources.items():
        resolved = folder.resolve()
        if destination == resolved or resolved in destination.parents or destination in resolved.parents:
            raise ValueError(f"destination {destination} overlaps the source {label} ({resolved}); choose a folder outside every source")
    if not new_root:
        _refuse_another_root(root, destination, sources)
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    current, version_root = destination / "current", destination / "versions" / stamp
    destination.mkdir(parents=True, exist_ok=True)
    totals = {"copied": 0, "versioned": 0, "skipped": 0, "bytes": 0}
    errors: list[str] = []
    per_source: dict[str, dict] = {}
    gone: dict[str, list[str]] = {}
    unlisted: list[str] = []
    with Checkpoint(destination / "snapshot.partial.jsonl", {"command": "state-snapshot", "root": str(root), "sources": sorted(sources)}) as checkpoint:
        for number, (label, folder) in enumerate(sources.items(), 1):
            saved = checkpoint.get(label)
            state = tree_state(folder)
            if saved is not None and (saved.get("errors") or saved.get("state") != state or "unlisted" not in saved):
                # Errors: written before H4 kept them out; walk it again, or the old error replays forever (96.15). Another state: the
                # source changed since that run, which had failed on another source; its new archive was skipped (106.3 B7).
                saved = None
            started = time.monotonic()
            stats = saved if saved is not None else _copy_source(label, folder, current, version_root)
            if saved is None and not stats["errors"]:
                checkpoint.add(label, {**stats, "state": state})  # a source with errors is retried on the next run
            per_source[label] = stats
            for key in ("copied", "versioned", "skipped", "bytes"):
                totals[key] += stats[key]
            errors.extend(f"{label}/{error}" for error in stats["errors"])
            unlisted.extend(f"{label}/{folder_name}" for folder_name in stats["unlisted"])
            if stats["gone"]:
                gone[label] = stats["gone"]
            if not quiet:
                detail = f"{stats['copied']} copied, {stats['versioned']} kept as older version, {stats['skipped']} unchanged"
                report(number, len(sources), label, detail + (f", {len(stats['errors'])} ERROR(S)" if stats["errors"] else ""),
                       None if saved is not None else time.monotonic() - started)
    gone_sources, unknown = _gone_sources(root, Path(claude_home), sources, current)
    errors.extend(unknown)
    if not errors:
        Checkpoint(destination / "snapshot.partial.jsonl", {}).finish()
    result = {"stamp": stamp, "root": str(root), "destination": str(destination), "sources": per_source, "gone": gone, "gone_sources": gone_sources,
              "files": {label: stats["copied"] + stats["skipped"] for label, stats in per_source.items()}, "unlisted": unlisted, **totals, "errors": errors}
    atomic_write_json(destination / f"snapshot-{stamp}.json", {k: v for k, v in result.items() if k != "sources"} | {"source_labels": sorted(per_source), "snapshot_format": SNAPSHOT_FORMAT, "tool_version": __version__})
    return result


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("state-snapshot", help="append-only copy of Done/, bridgeforge-state/, every In operation/*/working and the Claude memory folder to --to; changed files keep their older version, nothing is deleted")
    command.add_argument("--to", type=Path, required=True, help="destination folder, outside every source")
    command.add_argument("--root", type=Path, default=data_root(), help="the folder holding Done/, bridgeforge-state/ and In operation/ (default: BridgeForge's data folder)")
    command.add_argument("--new-root", action="store_true", help="go on although the last snapshot in --to was of another folder, or a folder of this one is gone or its Done/ is empty and the snapshot holds them")
    command.add_argument("--claude-home", type=Path, help="Claude config folder holding projects/ (default: ~/.claude)")
    command.add_argument("--quiet", action="store_true", help="no per-source progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        result = take_snapshot(args.root, args.to, args.claude_home or Path.home() / ".claude", quiet=args.quiet, new_root=args.new_root)
    except ValueError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({k: v for k, v in result.items() if k != "sources"}, indent=2))
    else:
        print(f"Snapshot {result['stamp']} in {result['destination']}: {result['copied']} copied ({result['bytes'] / 1e6:.1f} MB), "
              f"{result['versioned']} older version(s) kept, {result['skipped']} unchanged, "
              f"{sum(map(len, result['gone'].values()))} file(s) and {len(result['gone_sources'])} whole source folder(s) no longer at the source "
              f"(kept, and left out of a restore), {len(result['errors'])} error(s).")
        if result["unlisted"]:
            print(f"  NOT COPIED: {_unlisted_text(result['unlisted'])}")
        for error in result["errors"][:20]:
            print(f"  ERROR {error}", file=sys.stderr)
    return 1 if result["errors"] else 0


def _unlisted_text(unlisted: list[str]) -> str:
    return f"{len(unlisted)} folder(s) could not be opened, so what they hold is not in the snapshot: " + ", ".join(unlisted[:10])


CONFIG_RELATIVE = Path("bridgeforge-state") / "snapshot.json"


def snapshot_after_archive(done_dir: Path, claude_home: Path | None = None) -> str | None:
    """Owner rule 2026-10-12: snapshot after a major new revision, not on a weekly clock. Called after an archive lands in `done_dir`.

    Opt-in per repository: `<root>/bridgeforge-state/snapshot.json` holds {"to": "<destination folder>"}; with no such file this does nothing
    (so tests and other checkouts never copy anything). A failure is reported in the returned text and never raised: the archive is done."""
    root = Path(done_dir).resolve().parent
    config = root / CONFIG_RELATIVE
    if not config.is_file():
        return None
    try:
        destination = json.loads(config.read_text(encoding="utf-8"))["to"]
        result = take_snapshot(root, Path(destination), claude_home or Path.home() / ".claude", quiet=True)
    except (OSError, ValueError, KeyError) as exc:
        return f"snapshot after archive FAILED: {exc}"
    note = f"snapshot {result['stamp']}: {result['copied']} copied, {result['versioned']} older version(s) kept, {len(result['errors'])} error(s)"
    return note + (f"; NOT COPIED: {_unlisted_text(result['unlisted'])}" if result["unlisted"] else "")

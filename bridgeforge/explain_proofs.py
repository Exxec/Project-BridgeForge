"""Proofs `audit-explain --auto` uses beyond the file contents themselves (ROADMAP item 60b), and the copy ledger (60c).

Each proof reads a record BridgeForge already leaves on disk and checks it against the files; none of them trusts the record
alone, and nothing here edits a mod:

- `descriptions_applied`: a descriptions.csv written by `descriptions apply` (the author's file kept once in
  scratch/descriptions.csv.pre-bf-crafted, the credits file beside it, the rows only added).
- `kept_elsewhere`: a file the original shipped is gone from working/ and a byte-identical copy sits under one of the
  scratch folders the fixers move files to (`work-files`, `translator-workspace`, `removed-src`).
- the copy ledger (`reports/COPIES.json`): files copied into working/ from another mod (`vendor-copy`, the sibling-pack fixer).
  A shipped file is proven when it is absent from the original, its SHA-256 is the recorded one, and the recorded source still
  holds the same bytes (or is gone, which the explanation then says).
- `patched_jar`: a jar a patch record names by its path in the mod, held against the hashes every install writes to
  `reports/jar_installs.jsonl` (106.3 C4), or, for a record from before them, against the old jar the patch kept.
- `prepare_for_audit`: the two archive steps that only copy: extract a zip original into scratch/original-extracted/ and copy
  scratch/translation/*.json to reports/translation/. Neither overwrites anything.
"""
from __future__ import annotations

import json
import zipfile
import zlib
from datetime import date
from pathlib import Path, PureWindowsPath
from bridgeforge.zipsafe import entry_sha256, is_signature_file, read_limited
from bridgeforge.file_hash import sha256_file as sha256  # 96.5 A10
from bridgeforge.jsonl_log import append_record, read_records
from bridgeforge.safeio import atomic_write_json

CREDITS_FILE = "BRIDGEFORGE_CREDITS.txt"
DESCRIPTIONS_RELATIVE = "data/strings/descriptions.csv"
DESCRIPTIONS_BACKUP = "descriptions.csv.pre-bf-crafted"
MOVED_FOLDERS = ("work-files", "translator-workspace", "removed-src", "removed-shadow")
COPIES_FILE = "COPIES.json"
JAR_INSTALLS = "jar_installs.jsonl"



# ---- descriptions apply -----------------------------------------------------------------------------------------

def descriptions_applied(workspace: Path, relative: str, before: Path, after: Path) -> bool:
    """True when `after` is the descriptions.csv `descriptions apply` wrote: the saved author file is what the original
    holds (or the original has none and the saved file is header-only), credits exist, and `after` only gained rows."""
    from bridgeforge.live.live_trust import _only_rows_added, _text

    if relative != DESCRIPTIONS_RELATIVE or not after.is_file():
        return False
    workspace = Path(workspace)
    backup = workspace / "scratch" / DESCRIPTIONS_BACKUP
    if not backup.is_file() or not (workspace / "working" / CREDITS_FILE).is_file():
        return False
    if before.is_file():
        if sha256(before) != sha256(backup):
            return False
    elif len([line for line in _text(backup).splitlines() if line.strip()]) > 1:
        return False  # the original had no file but the saved one holds rows: not the header-only start apply writes
    return _only_rows_added(backup, after)


# ---- files moved out of the shipped copy ------------------------------------------------------------------------

def kept_elsewhere(workspace: Path, relative: str, original: Path) -> str | None:
    """The scratch folder that holds a byte-identical copy of an original file now missing from working/, else None."""
    scratch = Path(workspace) / "scratch"
    try:
        wanted = sha256(original)
    except OSError:
        return None
    for folder in MOVED_FOLDERS:
        base = scratch / folder
        if not base.is_dir():
            continue
        direct = base / relative
        candidates = [direct] if direct.is_file() else [p for p in sorted(base.rglob(Path(relative).name)) if p.is_file()]
        for candidate in candidates:
            try:
                if sha256(candidate) == wanted:
                    return folder
            except OSError:
                continue
    return None


# ---- the copy ledger --------------------------------------------------------------------------------------------

def _ledger_path(workspace: Path) -> Path:
    return Path(workspace) / "reports" / COPIES_FILE


def _read_ledger(workspace: Path) -> dict:
    try:
        data = json.loads(_ledger_path(workspace).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    files, rows = data.get("files"), data.get("rows")
    return {"schema_version": 1, "files": files if isinstance(files, dict) else {}, "rows": rows if isinstance(rows, list) else []}


class LedgerError(ValueError):
    """COPIES.json is there and cannot be read whole, so adding to it would lose its earlier entries."""


def writable_ledger(workspace: Path) -> dict:
    """The ledger to add to. A damaged one is refused: it read as empty, and the next copy wrote that back over it (106.3 C13)."""
    path = _ledger_path(workspace)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LedgerError(f"{path} cannot be read, so nothing was added to it; mend it first: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("files", {}), dict) or not isinstance(data.get("rows", []), list):
            raise LedgerError(f"{path} is not a copy ledger, so nothing was added to it; mend it first")
    return _read_ledger(workspace)


def _write_ledger(workspace: Path, ledger: dict) -> Path:
    path = _ledger_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    return atomic_write_json(path, ledger)


def read_copies(workspace: Path) -> dict[str, dict]:
    return _read_ledger(workspace)["files"]


def record_copies(workspace: Path, entries: dict[str, dict], by: str, today: str | None = None) -> Path:
    """Add {relative path: {"source": path, "sha256": digest}} to reports/COPIES.json; `by` names the tool."""
    ledger = writable_ledger(workspace)
    for relative, entry in entries.items():
        ledger["files"][relative.replace("\\", "/")] = {"source": str(entry["source"]), "sha256": entry["sha256"], "by": by,
                                                       "date": today or date.today().isoformat()}
    return _write_ledger(workspace, ledger)


def record_copied_rows(workspace: Path, file: str, rows: list[dict], by: str, today: str | None = None) -> Path:
    """Add copied CSV rows, each {"id", "type", "source", "cells": [...]}, to reports/COPIES.json."""
    ledger = writable_ledger(workspace)
    for row in rows:
        ledger["rows"].append({"file": file, "id": row["id"], "type": row.get("type", ""), "source": str(row["source"]),
                               "cells": list(row["cells"]), "by": by, "date": today or date.today().isoformat()})
    return _write_ledger(workspace, ledger)


def _row_cells(row: list[str]) -> list[str]:
    trimmed = [cell.strip() for cell in row]
    while trimmed and not trimmed[-1]:
        trimmed.pop()
    return trimmed


def copied_rows_proof(workspace: Path, relative: str, before: Path, after: Path) -> str | None:
    """The reason a CSV is the original plus recorded copied rows, else None: same header, every original row kept, and
    every new row is one the ledger recorded with exactly those cells."""
    from bridgeforge.live.live_trust import _text

    recorded = [_row_cells(r["cells"]) for r in _read_ledger(workspace)["rows"] if r.get("file") == relative]
    if not recorded or not after.is_file():
        return None
    import csv
    import io

    try:
        old = list(csv.reader(io.StringIO(_text(before)))) if before.is_file() else []
        new = list(csv.reader(io.StringIO(_text(after))))
    except csv.Error:
        return None
    if not new or (old and _row_cells(old[0]) != _row_cells(new[0])):
        return None
    remaining = [_row_cells(r) for r in new[1:] if any(c.strip() for c in r)]
    for row in old[1:]:
        if any(c.strip() for c in row):
            if _row_cells(row) not in remaining:
                return None
            remaining.remove(_row_cells(row))
    if not remaining or any(row not in recorded for row in remaining):
        return None
    return f"{len(remaining)} CSV row(s) copied from sibling mods of the same pack; each is recorded in reports/{COPIES_FILE}"


def workspace_of_working(target: Path) -> Path | None:
    """The workspace when `target` is a workspace's working/ folder (or the workspace itself), else None."""
    target = Path(target).resolve()
    if target.name == "working" and (target.parent / "reports").exists() | (target.parent / "original").exists():
        return target.parent
    if (target / "working" / "mod_info.json").is_file():
        return target
    return None


def copy_proof(workspace: Path, relative: str, after: Path) -> str | None:
    """The reason a shipped file is a recorded copy, else None. The file must be what was copied and the source (when still
    there) must still hold the same bytes."""
    entry = read_copies(workspace).get(relative)
    if not entry or not after.is_file() or sha256(after) != entry.get("sha256"):
        return None
    source = Path(str(entry.get("source", "")))
    if source.is_file() and sha256(source) != entry["sha256"]:
        return None
    where = f"still byte-identical at {source}" if source.is_file() else f"the source {source} is no longer on disk"
    return f"copied byte for byte from another mod by {entry.get('by')} on {entry.get('date')} ({where}); recorded in reports/{COPIES_FILE}"


# ---- jar patch records ------------------------------------------------------------------------------------------

def record_install(workspace: Path, jar_path: Path, by: str, today: str | None = None) -> None:
    """One line in reports/jar_installs.jsonl for a jar a BridgeForge command just wrote into working/: what it holds now."""
    working = Path(workspace).resolve() / "working"
    jar_path = Path(jar_path).resolve()
    if jar_path.is_relative_to(working):
        append_record(Path(workspace) / "reports" / JAR_INSTALLS, {"jar": jar_path.relative_to(working).as_posix(), "sha256": sha256(jar_path), "by": by,
                                                                    "date": today or date.today().isoformat()})


def _names_jar(named: object, relative: str, elsewhere: bool = False) -> bool:
    """Whether a record's `jar` is `relative`, a path in the mod. The file name alone does not do: jars/M.jar is not jars/libs/M.jar. `elsewhere`:
    also an absolute path outside working/ that ends in it."""
    if not isinstance(named, str) or not named.lower().endswith(".jar"):
        return False
    path, wanted = named.replace("\\", "/").removeprefix("./").casefold(), relative.casefold()
    if "/working/" in path:
        path = path.rpartition("/working/")[2]
    return path == wanted or (elsewhere and PureWindowsPath(named).is_absolute() and path.endswith(f"/{wanted}"))


def _entries(jar: Path) -> dict[str, str]:
    with zipfile.ZipFile(jar) as archive:
        return {info.filename: entry_sha256(archive, info) for info in archive.infolist() if not info.is_dir() and not is_signature_file(info.filename)}


def _against_kept_jar(folder: Path, data: dict, after: Path) -> str | None:
    """How a jar fits a record without a hash: a text saying what was found, or None when it holds none of the classes the record put
    in, so the record speaks of another jar."""
    classes = {str(row["class"]) for row in data.get("classes") or [] if isinstance(row, dict) and row.get("class")}
    named = {name if name.endswith(".class") else name.replace(".", "/") + ".class" for name in classes}
    kept = folder / Path(str(data.get("backup_jar") or "none").replace("\\", "/")).name
    try:
        now = _entries(after)
        if named and not named & now.keys():
            return None
        if not kept.is_file():
            return f"{NOT_PROVEN}: the record holds no hash, and the jar from before the patch is not kept"
        old = _entries(kept)
    except (OSError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
        return f"{NOT_PROVEN}: the record holds no hash, and the jars could not be compared ({type(exc).__name__})"
    others = sorted(name for name in old.keys() | now.keys() if old.get(name) != now.get(name) and name not in named)
    if others:
        return f"{NOT_PROVEN}: {len(others)} file(s) in it changed since that the record does not name: {', '.join(others[:3])}"
    return "only the classes it names differ from the kept jar"


NOT_PROVEN = "NOT PROVEN BY CONTENT"


def patched_jar(workspace: Path, relative: str, after: Path, *, auto: bool = False) -> tuple[str, str] | None:
    """(record folder, what was compared) when a patch record explains the jar at `relative`, else None. An older record holds no hash:
    then the text says so, and the jar is explained as before, unless it cannot be the one the record speaks of (106.3 C4). `auto`
    also takes the other JSON records of a patch folder and those of an anchor fix, which say or imply that they were installed."""
    scratch = Path(workspace) / "scratch"
    if not after.is_file() or not scratch.is_dir():
        return None
    records = sorted(scratch.glob("jar-patch-*/*.json")) + sorted(scratch.glob("*anchor-fix*/*.json")) if auto else sorted(scratch.glob("jar-patch-*/PATCH-*.json"))
    found = []
    for record in records:
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        installed = isinstance(data, dict) and (data.get("installed") or "anchor" in record.parent.name if auto else data.get("installed") is not False)
        if installed and _names_jar(data.get("jar"), relative, auto):
            found.append((record.parent, data))
    if not found:
        return None
    installs = [row for row in read_records(Path(workspace) / "reports" / JAR_INSTALLS).records if _names_jar(row.get("jar"), relative)]
    if installs:
        digest = sha256(after)
        same = next((row for row in reversed(installs) if row.get("sha256") == digest), None)
        return (found[-1][0].name, f"its bytes are those {same.get('by')} installed on {same.get('date')}") if same else None
    folder, data = found[-1]
    text = _against_kept_jar(folder, data, after)
    return (folder.name, text) if text else None


# ---- archive preparation ----------------------------------------------------------------------------------------

def _safe_extract(archive: zipfile.ZipFile, destination: Path) -> int:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    count = 0
    for info in archive.infolist():
        target = (destination / info.filename).resolve()
        if root != target and root not in target.parents:
            continue  # zip-slip: never write outside the destination
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(read_limited(archive, info))
        count += 1
    return count


def _extract_original(zips: list[Path], extracted: Path) -> list[str]:
    """Extract the zips that hold a mod beside `extracted`, and give the folder that name only when all of them are complete: half an
    extraction was taken as the author's original by every later run (106.3 B17)."""
    from .intake import _rename_with_retry
    from .safeio import safe_rmtree

    done: list[str] = []
    partial = extracted.with_name(extracted.name + ".partial")
    safe_rmtree(partial, [extracted.parent])
    for archive_path in zips:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                if not any(Path(n).name == "mod_info.json" for n in archive.namelist()):
                    continue
                try:
                    count = _safe_extract(archive, partial / archive_path.stem)
                except (OSError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as exc:
                    safe_rmtree(partial, [extracted.parent])
                    return [f"{archive_path.name} could not be extracted whole, so original/ stays uncompared: {exc}"]
        except (OSError, zipfile.BadZipFile):
            continue  # not a zip
        done.append(f"extracted {archive_path.name} ({count} files) into scratch/original-extracted/{archive_path.stem}/")
    if done:
        _rename_with_retry(partial, extracted)
    return done


def prepare_for_audit(workspace: Path) -> list[str]:
    """Do the copy-only archive steps once and say what was done. original/ is never touched."""
    workspace = Path(workspace)
    done: list[str] = []
    original = workspace / "original"
    extracted = workspace / "scratch" / "original-extracted"
    if original.is_dir() and not extracted.exists() and not any(original.rglob("mod_info.json")):
        done += _extract_original(sorted(p for p in original.rglob("*.zip") if p.is_file()), extracted)
    source = workspace / "scratch" / "translation"
    target = workspace / "reports" / "translation"
    if source.is_dir():
        for item in sorted(source.glob("*.json")):
            destination = target / item.name
            if not destination.exists():
                target.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(item.read_bytes())
                done.append(f"copied scratch/translation/{item.name} to reports/translation/")
    # `translate-batch` keeps the same records in the work folder it was given (Eridani Combine: scratch/translate-work/,
    # 2026-11-16, so its nine translated files went unproven; ROADMAP-3 96.6). Its export.json says TRANSLATION_EXPORT.
    for export in sorted((workspace / "scratch").glob("*/export.json")):
        folder = export.parent
        if folder == source or not _is_translation_export(export):
            continue
        for item in (export, folder / "translations.json"):
            destination = target / f"{folder.name}-{item.name}"
            if item.is_file() and not destination.exists():
                target.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(item.read_bytes())
                done.append(f"copied scratch/{folder.name}/{item.name} to reports/translation/{destination.name}")
    return done


def _is_translation_export(path: Path) -> bool:
    """A `translate-export` / `translate-batch` export document (schema 1: {"mode": "TRANSLATION_EXPORT", "entries": [...]})."""
    try:
        if path.stat().st_size > 64 * 1024 * 1024:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("mode") == "TRANSLATION_EXPORT"

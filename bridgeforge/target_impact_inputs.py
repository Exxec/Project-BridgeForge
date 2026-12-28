"""What a `target-impact` checkpoint record was computed from (ROADMAP-3 107.1).

The checkpoint used to accept a record by its label alone, under a header naming only paths. A dependency, a core or the mod itself
replaced at the same path before the resume kept the old verdict: a mod that breaks was reported CLEAN. Each record now carries
the digest of the mod and of the jars that supply its dependencies, and the header carries the cores and the checks themselves.
The digests come from the scan registry's functions, so the two agree on what a changed input is.
"""
from __future__ import annotations

from pathlib import Path

from .file_hash import sha256_file
from .scan.scan_registry import _core_digest, _excluded, _tree_digest, _walk_files, scanner_identity

# 4: records are kept as {"inputs", "record"}. Older checkpoints name no inputs, so nothing in them can be checked.
CHECKPOINT_VERSION = 4
# Their pictures and sounds are identified by name and size, as the scan registry does for a core: no check here opens them.
_BY_SIZE = ("graphics", "sounds")


def _skipped(relative: str) -> bool:
    """The registry's exclusions, except that the source checks also read a `.java` file in an excluded folder."""
    return _excluded(relative) and not relative.endswith(".java")


def mod_inputs(folder: Path, provider_jars: list[Path]) -> str | None:
    """The digest of what `mod_impact` reads for one mod, or None when a file cannot be read: such a record is never reused."""
    folder = Path(folder)
    incomplete: list[str] = []
    entries: list[tuple[str, str]] = []
    try:
        for relative, path in _walk_files(folder, incomplete):
            if not _skipped(relative):
                by_size = relative.split("/")[0] in _BY_SIZE and not relative.endswith(".java")
                entries.append((relative, f"size:{path.stat().st_size}" if by_size else sha256_file(path)))
        entries += [(f"provider {jar}", sha256_file(jar)) for jar in provider_jars]
    except OSError:
        return None
    return None if incomplete else _tree_digest(entries)


def core_inputs(core: Path) -> str:
    """The digest of a core: its jars, `data/` and picture names, plus the API sources beside it that renames are read from.
    An unreadable core file raises OSError: no verdict on such a core could be trusted."""
    from .api_sources import source_zip_beside

    incomplete: list[str] = []
    digest = _core_digest(Path(core), incomplete)
    if incomplete:
        raise OSError("core unreadable: " + "; ".join(incomplete[:3]))
    sources = source_zip_beside(Path(core))
    return _tree_digest([("core", digest), ("api sources", sha256_file(sources) if sources else "none")])


def checkpoint_header(old_core: Path, new_core: Path, roots: list[str]) -> dict:
    return {"checkpoint": CHECKPOINT_VERSION, "old_core": str(old_core), "new_core": str(new_core),
            "old_core_inputs": core_inputs(old_core), "new_core_inputs": core_inputs(new_core), "checks": scanner_identity(),
            "roots": roots}


def reusable(saved: dict | None, folder: Path, provider_jars: list[Path]) -> dict | None:
    """The saved record when it was computed from the inputs as they are now, else None."""
    if not isinstance(saved, dict) or not isinstance(saved.get("record"), dict) or not saved.get("inputs"):
        return None
    return saved["record"] if saved["inputs"] == mod_inputs(folder, provider_jars) else None

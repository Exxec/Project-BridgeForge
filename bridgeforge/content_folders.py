"""The content folders of a mod, and which of them an old tree lacks (ROADMAP-3 106.3).

A port's old tree may hold only the files the port replaced (docs/PORT_SOURCE_FORMAT.md): Templars' `scratch/port-0.9.9e-code/before` has no
`data/hulls` and no `data/variants`. Taken for the whole past, it makes a kept ship "added" (research) and a lost ship no loss
(dropped-features). For the folders it lacks, another original of the same mod is the past."""
from __future__ import annotations

from pathlib import Path


def content_folder(file: str) -> str:
    """The content folder of a file below a mod: `data/hulls`, `jars`; "" for a file beside them. Lower case."""
    parts = file.lower().split("/")
    depth = 2 if parts[0] == "data" else 1
    return "/".join(parts[:depth]) if len(parts) > depth else ""


def content_folders(root: Path) -> set[str]:
    """The folders of a mod that hold files, two deep below `data/`: `jars`, `data/hulls`. Lower case."""
    tops = [p for p in sorted(root.iterdir()) if p.is_dir() and p.name.lower() not in ("data", "reports", ".git")]
    data = root / "data"
    folders = tops + ([p for p in sorted(data.iterdir()) if p.is_dir()] if data.is_dir() else [])
    return {p.relative_to(root).as_posix().lower() for p in folders if any(f.is_file() for f in p.rglob("*"))}


def folder_gaps(base: Path, others: list[Path]) -> dict[Path, frozenset[str]]:
    """{another original of the mod: the content folders it has and `base` lacks}; an original without such a folder is left out."""
    if not others:
        return {}
    held = content_folders(base)
    lacking = {other: frozenset(content_folders(other) - held) for other in others}
    return {other: folders for other, folders in lacking.items() if folders}

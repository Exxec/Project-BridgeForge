"""The content files of a mod, and which of them an old tree lacks (ROADMAP-3 106.3).

A port's old tree may hold only the files the port replaced (docs/PORT_SOURCE_FORMAT.md): Templars' `scratch/port-0.9.9e-code/before` has no
`data/hulls` and no `data/variants`, and of `data/config` only some files. Taken for the whole past, it makes a kept ship "added" (research)
and a lost ship no loss (dropped-features). For each file it lacks, another original of the same mod is the past."""
from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple


class Gap(NamedTuple):
    files: frozenset[str]  # what the other original has and the old tree lacks, below the mod, lower case
    names: tuple[str, ...]  # the same for a reader: a folder the old tree has nothing of, else the file, or the folder with a count


def content_folder(file: str) -> str:
    """The content folder of a file below a mod: `data/hulls`, `jars`; `data` for a file directly in it, "" for one beside them. Lower case."""
    parts = file.lower().split("/")
    return "/".join(parts[:min(2 if parts[0] == "data" else 1, len(parts) - 1)])


def content_files(root: Path) -> set[str]:
    """The files of a mod that carry content, lower case: all below its folders, and a jar beside them. Not its readme, reports or git folder."""
    found: set[str] = set()
    for current, dirs, files in os.walk(root):
        here = Path(current)
        if here == root:
            dirs[:] = [name for name in dirs if name.lower() not in ("reports", ".git")]
            files = [name for name in files if name.lower().endswith(".jar")]
        found.update((here / name).relative_to(root).as_posix().lower() for name in files)
    return found


def _names(missing: set[str], held: set[str]) -> tuple[str, ...]:
    kept = {content_folder(file) for file in held}
    by_folder: dict[str, list[str]] = {}
    for file in sorted(missing):
        by_folder.setdefault(content_folder(file), []).append(file)
    return tuple(files[0] if len(files) == 1 and (folder in kept or folder in ("", "data")) else
                 f"{folder or 'beside data'} ({len(files)} files)" if folder in kept or folder in ("", "data") else folder
                 for folder, files in sorted(by_folder.items()))


def file_gaps(base: Path, others: list[Path], original: Path) -> dict[Path, Gap]:
    """{another original of the mod: what it has and `base` lacks}; one without such a file is left out. A mod's own folder in `original/` is a
    whole version: what another version there has besides is not its past."""
    if not others or is_whole(base, original):
        return {}
    held = content_files(base)
    lacking = {other: content_files(other) - held for other in others}
    return {other: Gap(frozenset(files), _names(files, held)) for other, files in lacking.items() if files}


def is_whole(tree: Path, original: Path) -> bool:
    """Whether an old tree is known to be a whole version of the mod: a folder with its mod_info.json in `original/`. A `mod_info.json` in
    `scratch/` proves nothing: the port may have replaced that file too."""
    tree, original = tree.resolve(), original.resolve()
    return (tree / "mod_info.json").is_file() and (tree == original or original in tree.parents)

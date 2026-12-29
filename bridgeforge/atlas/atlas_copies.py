"""Which copy of a mod the atlas answers from (ROADMAP-3 106.3, review of area 6).

The atlas never deletes a row on its own, and it used to answer from every row it held: a mod whose folder was deleted still
counted as one that defines an id, and a mod put back from 1.10 to 1.9 was answered from 1.10 for good. A build now marks the
rows it can show are gone (`gone_mods`) and `atlas.latest_mods` leaves them out; the row and its facts stay, and a build that
finds the mod again takes the mark away. A row is gone only when its folder lies under a root this build walked, the walk did
not reach the mod, and the folder does not hold that version any more. A folder that could not be read is never gone.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path

ARCHIVES = "Done"  # holds the latest archive of each mod; what it replaced lies in Done/_replaced-<date>/ and Done/_previous/


def norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


def under(path: str, folder: str) -> bool:
    """Whether the normalised `path` is `folder` or lies in it."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def replaced_archive(path: Path) -> bool:
    """Whether `path` lies in one of Done/'s own `_` folders: archives that a newer one took the place of."""
    parts = Path(path).parts
    return any(parts[i] == ARCHIVES and parts[i + 1].startswith("_") for i in range(len(parts) - 1))


def mark_gone(conn: sqlite3.Connection, covered: Iterable[Path], seen: set[tuple[str, str]], unreadable: Iterable[Path],
              holds: Callable[[Path, str, str], bool]) -> list[str]:
    """Mark the rows this build showed to be gone; `id version (folder)` of each newly marked one. `holds(folder, id, version)`
    says whether a folder still holds that mod."""
    roots = [norm(root) for root in covered if Path(root).is_dir()]  # a root that is not there now (a drive) shows nothing
    unread = [norm(folder) for folder in unreadable]
    known = {(row["id"], row["version"]) for row in conn.execute("SELECT id, version FROM gone_mods")}
    marked = []
    for row in conn.execute("SELECT id, version, path FROM mods").fetchall():
        key, here = (row["id"], row["version"]), norm(row["path"])
        if key in seen or key in known or not any(under(here, root) for root in roots) or any(under(here, folder) for folder in unread):
            continue
        if not replaced_archive(Path(row["path"])) and holds(Path(row["path"]), *key):
            continue
        marked.append((*key, date.today().isoformat(), row["path"]))
    with conn:
        conn.executemany("DELETE FROM gone_mods WHERE id = ? AND version = ?", sorted(seen & known))
        conn.executemany("INSERT INTO gone_mods VALUES (?, ?, ?)", [row[:3] for row in marked])
    return [f"{mod} {version} ({path})" for mod, version, _since, path in marked]


def difference(kept: list[Path], other: list[Path], kept_root: Path, other_root: Path) -> str | None:
    """The first file in which two copies of one version differ, or None. Sizes first; bytes only when size and time leave it open."""
    left = {path.relative_to(kept_root).as_posix(): path for path in kept}
    right = {path.relative_to(other_root).as_posix(): path for path in other}
    odd = sorted(left.keys() ^ right.keys())
    if odd:
        return f"{odd[0]} is in one of them only"
    stats = {rel: (left[rel].stat(), right[rel].stat()) for rel in sorted(left)}
    for rel, (a, b) in stats.items():
        if a.st_size != b.st_size:
            return rel
    for rel, (a, b) in stats.items():
        if a.st_mtime_ns != b.st_mtime_ns and left[rel].read_bytes() != right[rel].read_bytes():
            return rel
    return None

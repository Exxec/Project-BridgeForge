"""94.G5 slice 4 (2026-12-22): the shadowed-file check. The files a banked gene carries against the file another mod or
vanilla ships at the same path; read-only, as `genome/collisions.py` is.

- *The gene's files:* its `file` members (sprites, `.ship`, `.wpn`, `.proj`, `.variant`, `.system`, `.faction`) and the donor's
  files a carrier copies with it (`needs.donor`: engine sprites, weapon covers, sounds; the manifest has no digest for those, so
  `same_content` is None). Left to the checks that own them: a loose `.java` (the class check, by binary name), Nexerelin's customStarts.json (each start's id),
  Rows and keys inside a shared file, the donor's too, are the registration check's (`genome/entry_collisions.py`).
- *The lookup:* the path is looked for in each mod's folder as the atlas recorded it, not in the atlas: the atlas holds no
  list of files, and the folder is what an insertion would meet. So it needs no rebuild, and it reads today's folder even
  when the atlas is older.
- *Scope:* as the class check: the other mods in scope, and vanilla always.
- *A hit is "defines"* whether or not the contents match; `same_content` says which, by the digest the bank uses (a text
  file's line ends and trailing spaces do not count). Which file the game reads, or whether it merges the two, is not claimed.
- *Never clean when a folder cannot answer:* a recorded folder that no longer holds that mod (gone, emptied, moved, another
  id) leaves every row listed but not counted as checked. So does, for its own row, a path a mod's folder refuses to answer
  for: only "no such file" means none (review 2026-12-22: `Path.is_file()` also says False for access denied). No vanilla, or a
  donor without a mod id, leaves every row not checked, as does a path that is no plain one inside a mod folder.
- *Limits:* a mod swapped for another version since the atlas build is read as it is now. On a case-sensitive file system a
  path that differs only in letter case is not found; the game's own reads on Windows ignore case, as this does there.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path, PureWindowsPath

FILE_KIND = "file"
NO_VANILLA = "the atlas holds no vanilla core, so a file at vanilla's path cannot be found; rebuild it with the core"
BAD_PATH = "it is not a plain path inside a mod folder"
NOT_IN_A_NAME = frozenset('<>:"|?*') | {chr(code) for code in range(32)}  # Windows refuses these; `x.png:s` is a stream
UNREAD = "content not read"


def gene_files(members: list[dict], donor_needs: list[str] | None = None) -> dict[str, set[str]]:
    """{path: the digests the gene's records carry for it} for every file this check owns; none for a donor's file."""
    from bridgeforge.genome.gene import CUSTOM_STARTS_FILE
    from bridgeforge.genome.proof import member_file

    found: dict[str, set[str]] = {path: set() for path in donor_needs or [] if member_file(path) == path}
    for member in members:
        path = str(member.get("path") or "")
        if member.get("what") != "file" or path.endswith(".java") or path == CUSTOM_STARTS_FILE:
            continue
        found.setdefault(path, set()).add(str(member.get("sha256") or ""))
    return found


def is_plain(path: str) -> bool:
    """A relative path that stays in its folder. Read as Windows reads it, which also splits on `\\` and knows drives."""
    pure = PureWindowsPath(path)
    return bool(pure.parts) and not pure.drive and not pure.root and ".." not in pure.parts and not NOT_IN_A_NAME & set(path)


def _shipped(root: Path, path: str) -> dict | None:
    """The host's file at `path` as a report row, or None when it ships none. Raises OSError when the folder will not say."""
    from bridgeforge.genome.gene import GeneError, _file_member

    try:
        if not stat.S_ISREG(os.stat(root / path).st_mode):
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None  # the only two answers that mean "no such file"
    try:
        evidence, confidence = f"sha256={_file_member(root, path)['sha256']}", "SAFE"
    except (GeneError, OSError) as exc:
        evidence, confidence = f"{UNREAD}: {type(exc).__name__}", "UNKNOWN"
    return {"kind": FILE_KIND, "action": "ships", "file": path, "line": 0, "evidence": evidence, "confidence": confidence}


def _hit(mod: str, row: dict, digests: set[str]) -> dict:
    same = None if row["evidence"].startswith(UNREAD) or not digests else row["evidence"].removeprefix("sha256=") in digests
    return {"mod": mod, "relation": "defines", "same_content": same, "rows": [row]}


def _holds(mod: str, root: Path) -> bool:
    """Whether the recorded folder still holds that mod."""
    from bridgeforge.atlas.atlas import _is_vanilla, mod_identity, VANILLA_ID

    try:
        if mod == VANILLA_ID:
            return _is_vanilla(root)
        identity = mod_identity(root)
    except (OSError, ValueError):  # it cannot be told, so the caller counts it as no answer
        return False
    return identity is not None and identity[0] == mod


def _look(roots: dict[str, Path], path: str, digests: set[str]) -> tuple[list[dict], list[str]]:
    """(the hits, the mods whose folder would not say whether it holds the file)."""
    hits, silent = [], []
    for mod, root in sorted(roots.items()):
        try:
            row = _shipped(root, path)
        except OSError:
            silent.append(mod)
            continue
        if row:
            hits.append(_hit(mod, row, digests))
    return hits, silent


class Hosts:
    """The folders the file and registration checks look in: every mod in scope and vanilla. `reason` says why no row can be
    checked, or is None; `partial` why one is listed but not checked."""

    def __init__(self, scope: list[dict], vanilla: dict | None, *, donor_without_id: bool) -> None:
        from bridgeforge.genome.class_collisions import NO_DONOR_ID

        self.reason = NO_DONOR_ID if donor_without_id else NO_VANILLA if vanilla is None else None
        hosts = [m for m in scope if vanilla is None or m["id"] != vanilla["id"]] + ([vanilla] if vanilla else [])
        self.roots = {m["id"]: Path(m["path"]) for m in hosts}
        self._gone = sorted(mod for mod, root in self.roots.items() if not _holds(mod, root))

    def partial(self, silent: list[str], what: str) -> str | None:
        from bridgeforge.genome.collisions import _named

        moved = _named(self._gone, "are no longer in the folder the atlas recorded") + "; rebuild the atlas" if self._gone else None
        return "; ".join(why for why in (moved, _named(silent, what) if silent else None) if why) or None


def file_rows(files: dict[str, set[str]], hosts: Hosts) -> list[dict]:
    """One row per file."""
    rows = []
    for path, digests in sorted(files.items()):
        row: dict = {"id": f"{FILE_KIND}:{path}", "collisions": [], "cross_kind": []}
        why = hosts.reason or (None if is_plain(path) else BAD_PATH)
        if why:
            rows.append({**row, "checked": False, "reason": why})
            continue
        row["collisions"], silent = _look(hosts.roots, path.replace("\\", "/"), digests)
        partial = hosts.partial(silent, "would not say whether they ship it (access denied or a read error)")
        rows.append({**row, "checked": partial is None, "reason": partial})
    return rows

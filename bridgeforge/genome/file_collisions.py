"""94.G5 slice 4 (2026-12-22): the shadowed-file check. The files a banked gene carries against the file another mod or
vanilla ships at the same path; read-only, as `genome/collisions.py` is.

- *The gene's files:* its `file` members (sprites, `.ship`, `.wpn`, `.proj`, `.variant`, `.system`, `.faction`). Left to the
  checks that own them: a loose `.java` (the class check, by binary name), Nexerelin's customStarts.json (each start's id),
  and rows or keys inside a shared file, which are not `file` members.
- *The lookup:* the path is looked for in each mod's folder as the atlas recorded it, not in the atlas: the atlas holds no
  list of files, and the folder is what an insertion would meet. So it needs no rebuild, and it reads today's folder even
  when the atlas is older.
- *Scope:* as the class check: the other mods in scope, and vanilla always.
- *A hit is "defines"* whether or not the contents match; `same_content` says which, by the digest the bank uses (a text
  file's line ends and trailing spaces do not count). Which file the game reads, or whether it merges the two, is not claimed.
- *Never clean when a folder cannot answer:* a mod whose recorded folder is gone leaves every row listed but not counted as
  checked. No vanilla, or a donor without a mod id, leaves every row not checked. So does a path that leaves the mod folder.
"""
from __future__ import annotations

from pathlib import Path, PureWindowsPath

FILE_KIND = "file"
NO_VANILLA = "the atlas holds no vanilla core, so a file at vanilla's path cannot be found; rebuild it with the core"
BAD_PATH = "it is not a plain path inside a mod folder"
UNREAD = "content not read"


def gene_files(members: list[dict]) -> dict[str, set[str]]:
    """{path: the digests the gene's records carry for it} for every file this check owns."""
    from bridgeforge.genome.gene import CUSTOM_STARTS_FILE

    found: dict[str, set[str]] = {}
    for member in members:
        path = str(member.get("path") or "")
        if member.get("what") != "file" or path.lower().endswith(".java") or path == CUSTOM_STARTS_FILE:
            continue
        found.setdefault(path, set()).add(str(member.get("sha256") or ""))
    return found


def _is_plain(path: str) -> bool:
    """A relative path that stays in its folder. Read as Windows reads it, which also splits on `\\` and knows drives."""
    pure = PureWindowsPath(path)
    return bool(pure.parts) and not pure.drive and not pure.root and ".." not in pure.parts


def _shipped(root: Path, path: str) -> dict | None:
    """The host's file at `path` as a report row, or None when it ships none."""
    from bridgeforge.genome.gene import GeneError, _file_member

    if not (root / path).is_file():
        return None
    try:
        evidence, confidence = f"sha256={_file_member(root, path)['sha256']}", "SAFE"
    except (GeneError, OSError) as exc:
        evidence, confidence = f"{UNREAD}: {type(exc).__name__}", "UNKNOWN"
    return {"kind": FILE_KIND, "action": "ships", "file": path, "line": 0, "evidence": evidence, "confidence": confidence}


def _hit(mod: str, row: dict, digests: set[str]) -> dict:
    same = None if row["evidence"].startswith(UNREAD) else row["evidence"].removeprefix("sha256=") in digests
    return {"mod": mod, "relation": "defines", "same_content": same, "rows": [row]}


def file_rows(files: dict[str, set[str]], *, scope: list[dict], vanilla: dict | None, donor_without_id: bool) -> list[dict]:
    """One row per file. `scope` is the mods `collisions` checks (id and recorded path); `vanilla` is added to it."""
    from bridgeforge.genome.class_collisions import NO_DONOR_ID
    from bridgeforge.genome.collisions import _named

    reason = NO_DONOR_ID if donor_without_id else NO_VANILLA if vanilla is None else None
    hosts = [m for m in scope if vanilla is None or m["id"] != vanilla["id"]] + ([vanilla] if vanilla else [])
    roots = {m["id"]: Path(m["path"]) for m in hosts}
    gone = sorted(mod for mod, root in roots.items() if not root.is_dir()) if files else []
    partial = _named(gone, "are no longer in the folder the atlas recorded") + "; rebuild the atlas" if gone else None
    rows = []
    for path, digests in sorted(files.items()):
        row: dict = {"id": f"{FILE_KIND}:{path}", "collisions": [], "cross_kind": []}
        why = reason or (None if _is_plain(path) else BAD_PATH)
        if why:
            rows.append({**row, "checked": False, "reason": why})
            continue
        shipped = {mod: found for mod, root in sorted(roots.items()) if (found := _shipped(root, path))}
        row["collisions"] = [_hit(mod, found, digests) for mod, found in shipped.items()]
        rows.append({**row, "checked": partial is None, "reason": partial})
    return rows

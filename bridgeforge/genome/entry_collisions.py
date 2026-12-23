"""94.G5 slice 5 (2026-12-22): the duplicate-registration check. The table rows and JSON keys a banked gene puts into shared
files, against the same row or key in another mod's or vanilla's copy of that file; read-only, as `genome/collisions.py` is.

- *The gene's entries:* a `csv-row` member the id join does not cover (`descriptions.csv`, `factions.csv`: the atlas indexes no
  ids from them, or the row's key is none of the gene's ids), a `json-entry` member outside settings.json, and the donor's keys
  a carrier copies with the gene (`needs.donor`: hull styles, engine styles, sounds, ship roles).
- *Left out:* a ship role's own settings (`fallback`, `includeDefault`; `faction.ROLE_NOT_VARIANTS`). Nearly every faction mod
  repeats them (472 of 585 `fallback` blocks in the indexed mods equal vanilla's, 2026-12-22), and they register nothing.
- *The lookup:* as the shadowed-file check, in each host's own folder as it is today (`file_collisions.Hosts`). A row is found
  by the table's key column (`gene.TABLE_KEYS`, else `id`) among the rows the game keeps, a JSON entry by its pointer.
- *Scope:* the other mods in scope, and vanilla always.
- *A hit is "defines"* whether or not the contents match. `same_content` compares a row's cells with the banked digest; a donor's
  key has none, so it is None. What the game does with two of them is not claimed. A `descriptions.csv` row is matched by id
  alone, so another type's row of the same id is a hit too.
- *Never clean when a host cannot answer:* its copy of the file denies access, cannot be parsed, is over the size limit, or has
  no key column: the rows that file decides are listed but not counted as checked. The rest is `Hosts`' rule.
"""
from __future__ import annotations

import os
import stat
from functools import lru_cache
from pathlib import Path

ENTRY_KIND = "entry"


class Unanswered(Exception):
    """This host's copy of the file cannot say whether it holds an entry."""


def gene_entries(members: list[dict], donor_needs: list[str], ids: list[str]) -> dict[str, set[str]]:
    """{entry path (`table.csv [key]` or `file.json#/pointer`): the digests the gene's records carry for it}."""
    from bridgeforge.atlas.atlas_data import CSV_KINDS
    from bridgeforge.genome.closure import SETTINGS_FILE
    from bridgeforge.genome.faction import ROLE_NOT_VARIANTS
    from bridgeforge.genome.faction_fleet import ROLES_FILE

    names = {ident.partition(":")[2] for ident in ids}
    found: dict[str, set[str]] = {
        path: set() for path in donor_needs
        if "#/" in path and not (path.startswith(f"{ROLES_FILE}#/") and path.rsplit("/", 1)[-1] in ROLE_NOT_VARIANTS)}
    for member in members:
        path, what = str(member.get("path") or ""), member.get("what")
        table, _, key = path.partition(" [")
        joined_by_id = table in CSV_KINDS and key.removesuffix("]") in names
        settings_key = path.partition("#")[0] == SETTINGS_FILE  # gene_ids joins these
        if (what == "csv-row" and not joined_by_id) or (what == "json-entry" and not settings_key):
            found.setdefault(path, set()).add(str(member.get("sha256") or ""))
    return found


def _split(entry: str) -> tuple[str, str]:
    """(the shared file, the row key or the JSON pointer)."""
    if "#/" in entry:
        file, _, ptr = entry.partition("#")
        return file, ptr
    table, _, key = entry.partition(" [")
    return table, key.removesuffix("]")


@lru_cache(maxsize=8192)
def _contents(path: str, _size: int, _mtime: int) -> object:
    """A CSV's row keys (frozenset) or a JSON file's object. Cached by size and time: one run reads each host's file once."""
    from bridgeforge.game_csv import game_rows
    from bridgeforge.genome.gene import MAX_TEXT_BYTES, TABLE_KEYS
    from bridgeforge.scan.scan_json import _parse_json

    if _size > MAX_TEXT_BYTES:
        raise Unanswered("over the size limit")
    if path.lower().endswith(".csv"):
        rows = game_rows(Path(path))
        column = next((key for table, key in TABLE_KEYS.items() if Path(path).as_posix().endswith(table)), "id")
        if rows is None or (rows and column not in rows[0]):
            raise Unanswered(f"no readable rows, or no `{column}` column")
        return frozenset((row.get(column) or "").strip() for row in rows)
    try:
        data, _ = _parse_json(Path(path).read_text(encoding="utf-8-sig", errors="replace"))
    except (ValueError, RecursionError) as exc:
        raise Unanswered(f"not readable JSON ({type(exc).__name__})") from exc
    if not isinstance(data, dict):
        raise Unanswered("not a JSON object")
    return data


def _held(root: Path, entry: str) -> bool:
    """Whether the host's copy of the file holds the entry. Raises Unanswered or OSError when that cannot be told."""
    from bridgeforge.genome.proof import pointer_tokens

    file, key = _split(entry)
    try:
        info = os.stat(root / file)
    except (FileNotFoundError, NotADirectoryError):
        return False  # this host has no such table
    if not stat.S_ISREG(info.st_mode):
        return False
    contents = _contents(str(root / file), info.st_size, info.st_mtime_ns)
    if isinstance(contents, frozenset):
        return key in contents
    for token in pointer_tokens(key):
        if not isinstance(contents, dict) or token not in contents:
            return False
        contents = contents[token]
    return True


def _same_content(root: Path, entry: str, digests: set[str]) -> bool | None:
    from bridgeforge.genome.gene import _row_member, GeneError

    if not digests or "#/" in entry:
        return None
    try:
        return _row_member(root, entry)["sha256"] in digests
    except (GeneError, OSError):  # the row is there; only its cells could not be compared
        return None


def _look(roots: dict[str, Path], entry: str, digests: set[str]) -> tuple[list[dict], list[str]]:
    """(the hits, the mods whose copy of the file would not say)."""
    hits, silent = [], []
    file, key = _split(entry)
    for mod, root in sorted(roots.items()):
        try:
            held = _held(root, entry)
        except (Unanswered, OSError):
            silent.append(mod)
            continue
        if held:
            row = {"kind": ENTRY_KIND, "action": "defines", "file": file, "line": 0, "evidence": key, "confidence": "SAFE"}
            hits.append({"mod": mod, "relation": "defines", "same_content": _same_content(root, entry, digests), "rows": [row]})
    return hits, silent


def entry_rows(entries: dict[str, set[str]], hosts) -> list[dict]:
    """One row per entry, against `hosts` (`file_collisions.Hosts`)."""
    from bridgeforge.genome.file_collisions import BAD_PATH, is_plain

    rows = []
    for entry, digests in sorted(entries.items()):
        row = {"id": f"{ENTRY_KIND}:{entry}", "cross_kind": []}
        why = hosts.reason or (None if is_plain(_split(entry)[0]) else BAD_PATH)
        if why:
            rows.append({**row, "checked": False, "reason": why, "collisions": []})
            continue
        hits, silent = _look(hosts.roots, entry, digests)
        partial = hosts.partial(silent, f"have a {_split(entry)[0]} that cannot be read")
        rows.append({**row, "checked": partial is None, "reason": partial, "collisions": hits})
    return rows

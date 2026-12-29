"""What the atlas could not read, for every answer that would otherwise say "nothing found" (ROADMAP-3 106.3, review of area 6).

An unreadable table, JSON file, jar or class leaves an `unreadable` fact (`atlas_data.unreadable_fact`, `atlas_jar`), and a jar
the linkage reader refuses an `unreadable` row in the census area `link`. Before, all of them were empty answers: a mod with a
broken jar had "no static conflicts found". `not_read` lists them; `may_define` answers the narrower question another
command asks: which of these mods may define an id of this kind without the atlas knowing.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from .atlas_registrations import INDEX_MARKER_KIND, READ_MARKER_ID

CODE_KINDS = ("class", "code")
OLD_INDEX = "indexed before the atlas kept what it could not read; rebuild it"
UNFINISHED = "the last build did not finish, so ids in code may be missing: run `bridgeforge atlas build`"
SHOWN_FILES = 3
SHOWN_MODS = 8


def _kinds(fact_kind: str, evidence: str) -> tuple[tuple[str, ...], str]:
    """(the kinds left open, why) of one `unreadable` fact."""
    head, bar, why = evidence.partition(" | ")
    if bar and head.startswith("kinds="):
        return tuple(head.removeprefix("kinds=").split(",")), why
    return CODE_KINDS if fact_kind == "jar" else (), evidence


def not_read(conn: sqlite3.Connection, mods: Iterable[dict]) -> dict[str, list[dict]]:
    """{mod id: [{file, kinds, why}]} for the mods of which the atlas could not read everything. `kinds` empty: anything."""
    wanted = {(mod["id"], mod["version"]) for mod in mods}
    found: dict[str, dict[str, dict]] = {}

    def note(row: sqlite3.Row, file: str, kinds: tuple[str, ...], why: str) -> None:
        if (row["mod"], row["version"]) in wanted:
            found.setdefault(row["mod"], {}).setdefault(file, {"file": file, "kinds": list(kinds), "why": why})

    for row in conn.execute("SELECT mod, version, kind, file, evidence FROM facts WHERE action = 'unreadable' ORDER BY file"):  # as written: `facts_unreadable`
        note(row, row["file"], *_kinds(row["kind"], row["evidence"]))
    for row in conn.execute("SELECT mod, version, symbol, example FROM census WHERE area = 'link' AND kind = 'unreadable' ORDER BY symbol"):
        note(row, row["symbol"], ("code",), row["example"])  # a jar that did not open at all has a fact of its own above
    marked = {tuple(row) for row in conn.execute("SELECT mod, version FROM facts WHERE kind = ? AND id = ?", (INDEX_MARKER_KIND, READ_MARKER_ID))}
    for mod, _version in wanted - marked:
        found.setdefault(mod, {})[""] = {"file": "", "kinds": [], "why": OLD_INDEX}
    if unfinished(conn):
        for mod, _version in wanted:
            found.setdefault(mod, {})[UNFINISHED] = {"file": "", "kinds": [], "why": UNFINISHED}
    return {mod: list(files.values()) for mod, files in sorted(found.items())}


def unfinished(conn: sqlite3.Connection) -> str | None:
    """When the build started that has not finished, or None. Its mods are re-read, but what they read is not resolved to ids."""
    row = conn.execute("SELECT since FROM unfinished").fetchone()
    return row[0] if row else None


def open_for(unread: dict[str, list[dict]], kinds: Iterable[str]) -> dict[str, list[dict]]:
    """Of `not_read`'s answer, the files that may hold one of these atlas fact kinds, by mod."""
    asked = set(kinds)
    found = {mod: [item for item in files if not item["kinds"] or asked & set(item["kinds"])] for mod, files in unread.items()}
    return {mod: files for mod, files in found.items() if files}


def may_define(conn: sqlite3.Connection, mods: Iterable[dict], kinds: Iterable[str]) -> list[str]:
    """The mods that may define, or in code use, an id of one of these atlas fact kinds without the atlas knowing: a file that
    holds that kind could not be read. For these mods an empty answer means "not checked"."""
    return list(open_for(not_read(conn, mods), kinds))


def code_not_read(conn: sqlite3.Connection, mods: Iterable[dict]) -> dict[str, list[dict]]:
    """`not_read`, the jars and classes only: what a count of code references misses."""
    return open_for(not_read(conn, mods), CODE_KINDS)


def file_list(files: list[dict]) -> str:
    named = [f"{item['file']} ({item['why'][:120]})" if item["file"] else item["why"] for item in files[:SHOWN_FILES]]
    return "; ".join(named) + (f"; and {len(files) - SHOWN_FILES} more" if len(files) > SHOWN_FILES else "")


def lines(unread: dict[str, list[dict]], what: str) -> list[str]:
    """Report lines: `what` says what the reader must not conclude."""
    halted = [f"  NOTE: {UNFINISHED}"] if any(item["why"] == UNFINISHED for files in unread.values() for item in files) else []
    unread = {mod: kept for mod, files in unread.items() if (kept := [item for item in files if item["why"] != UNFINISHED])}
    if not unread:
        return halted
    out = [*halted, f"  NOT READ WHOLE, {what}: {len(unread)} mod(s)",
           *(f"    {mod}: {file_list(files)}" for mod, files in list(unread.items())[:SHOWN_MODS])]
    return out + ([f"    ... and {len(unread) - SHOWN_MODS} more (--json)"] if len(unread) > SHOWN_MODS else [])

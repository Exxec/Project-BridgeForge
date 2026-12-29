"""The ids behind the game's id constants: `Factions.DIKTAT` is `sindrian_diktat` (ROADMAP-3 106.3, review of area 6).

A loose script names an id through a constant of the game's `ids` package. The atlas guessed the id from the constant's name in lower
case, which is wrong for eight of nine constant classes somewhere: SUBMARKET_OPEN is `open_market`, KOL `knights_of_ludd`, REMNANTS
`remnant` (javap of 0.98.5a-RC10's starfarer.api.jar, 2026-12-29). So the values are read from the core's own class files when vanilla
is indexed, and every build puts them into the mods' facts, whichever core was indexed first. A constant this core does not have keeps
the guess, and its evidence says that it is one.
"""
from __future__ import annotations

import re
import sqlite3
import zipfile
from pathlib import Path

from ..zipsafe import ENTRY_ERRORS, read_class
from .atlas_classfile import ClassFormatError, parse_class
from .atlas_code import CONSTANT_CLASSES
from .atlas_data import UNREADABLE, Fact
from .atlas_registrations import VANILLA_API_JAR

CONSTANT_KIND = "constant"
IDS_PACKAGE = "com/fs/starfarer/api/impl/campaign/ids"
_VIA = re.compile(r"method=(\w+) via (\w+\.\w+)")


def vanilla_constant_facts(root: Path) -> list[Fact]:
    """One `constant` fact per String constant of the classes the call reader knows (`CONSTANT_CLASSES`)."""
    jar, facts = root / VANILLA_API_JAR, []
    if not jar.is_file():
        return []
    try:
        with zipfile.ZipFile(jar) as archive:
            for simple in CONSTANT_CLASSES:
                entry = f"{IDS_PACKAGE}/{simple}.class"
                try:
                    data = read_class(archive, entry)
                except KeyError:  # this core has no such class
                    continue
                if data is not None:
                    facts += [Fact(CONSTANT_KIND, f"{simple}.{name}", "defines", f"{VANILLA_API_JAR}!{entry}", 0, f"value={value}", "SAFE")
                              for name, value in parse_class(data).constants.items()]
    except (*ENTRY_ERRORS, ValueError, ClassFormatError) as exc:
        facts.append(Fact("class-file", VANILLA_API_JAR, UNREADABLE, VANILLA_API_JAR, 0,
                          f"kinds={CONSTANT_KIND} | the id constants could not be read ({type(exc).__name__})", "UNKNOWN"))
    return facts


def resolve_game_constants(conn: sqlite3.Connection) -> int:
    """Set the id of every fact read `via` a game constant to the indexed core's value; the facts written. Recomputed on each build,
    since a mod that did not change is not read again when the core changes."""
    values = {row["id"]: row["evidence"].removeprefix("value=") for row in conn.execute("SELECT id, evidence FROM facts WHERE kind = ?", (CONSTANT_KIND,))}
    changes = []
    for row in conn.execute("SELECT rowid AS rid, id, evidence FROM facts WHERE evidence LIKE 'method=% via %'"):
        match = _VIA.match(row["evidence"])
        if not match:
            continue
        method, constant = match.groups()
        ident = values.get(constant)
        evidence = f"method={method} via {constant} " + (f"= \"{ident}\" (the core's constant)" if ident is not None else "(id lower-cased from the constant name)")
        ident = constant.partition(".")[2].lower() if ident is None else ident
        if (ident, evidence) != (row["id"], row["evidence"]):
            changes.append((ident, evidence, row["rid"]))
    with conn:
        conn.executemany("UPDATE facts SET id = ?, evidence = ? WHERE rowid = ?", changes)
    return len(changes)

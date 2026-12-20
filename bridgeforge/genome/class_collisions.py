"""94.G5 slice 3 (2026-12-20, item 103's order): the class check. A banked gene's jar classes and loose scripts against the
classes another mod or vanilla defines, by binary name, from the atlas's `class defines` facts; read-only, as
`genome/collisions.py` is.

- *The gene's names:* a `jar-class` member's binary name is its entry path (`jars/x.jar!a/b/C$D.class` -> `a.b.C$D`), the
  name the JVM looks it up by. A loose `.java` member gives its `package` line and file stem and every other top-level class
  it declares, read from the banked blob with comments blanked, as the atlas names a host's
  (`atlas_class_names.source_class_names`).
- *The join:* every name is grouped under its top-level class (`a.b.C`), one row per top-level name listing the members in
  it, and looked up under that name and its own (a `$` class the atlas holds as top-level: its outer class is not in its jar).
  The atlas holds no fact for a nested class; a host defining `a.b.C` holds the namespace `a.b.C$D` lives in, so a
  gene carrying only `C$D` collides with it as well. 571 of the bank's 1729 jar-class members are nested (2026-12-20).
- *Scope:* the other mods `collisions` checks (every mod but the donor's, or `--host`), and vanilla always: a gene class
  with vanilla's name collides whichever host it goes into.
- *A hit is "defines"* whether or not the bytes match (`same_bytes` says which, for a jar class against a host's jar
  class). What the game does with two copies of one class is not proven here.
- *Never clean when the atlas cannot answer:* every class row is not checked when a mod in scope, or vanilla, was indexed
  before slice 3 (no `registrations-2` marker), when the atlas holds no vanilla core, or when a donor has no mod id (its own
  classes would then read as collisions, and excluding nothing is no answer). A row is listed but not counted as checked
  when a mod in scope has a jar the atlas could not open (it may define any class). A loose member whose blob is missing
  or whose name cannot be read is not checked.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

CLASS_KIND = "class"
VANILLA = "vanilla"
NO_VANILLA = "the atlas holds no vanilla core, so a class with vanilla's name cannot be found; rebuild it with the core"
NO_DONOR_ID = "a donor has no mod id, so the gene's own classes cannot be told apart from a host's"
NO_BLOB = "its banked blob is missing or unreadable (`gene bank verify`)"
NO_ENTRY = "its path names no plain class entry (`jar!a/b/C.class`)"


def _blob(bank_root: Path, sha: object) -> bytes | None:
    if not isinstance(sha, str) or len(sha) < 3 or not sha.isalnum():
        return None
    try:
        return (bank_root / "blobs" / sha[:2] / sha).read_bytes()
    except OSError:
        return None


def gene_classes(bank_root: Path, members: list[dict]) -> tuple[dict[str, list[dict]], list[tuple[str, str]]]:
    """({top-level binary name: [{"member", "binary", "sha1"}]}, [(member path, why its name cannot be read)]). `sha1` is the
    atlas's digest of a jar class's bytes (`atlas_code._digest`), or None. A loose script gives every top-level class it
    declares."""
    from bridgeforge.atlas.atlas_class_names import entry_class_name, source_class_names, top_level
    from bridgeforge.atlas.atlas_code import _digest
    from bridgeforge.scan.scanner import _blank_java_comments

    found: dict[str, list[dict]] = {}
    unread: list[tuple[str, str]] = []
    for member in members:
        if not isinstance(member, dict):
            continue
        what, path = member.get("what"), str(member.get("path") or "")
        if what == "jar-class":
            binary = entry_class_name(path.partition("!")[2]) if "!" in path else None
            data = _blob(bank_root, member.get("sha256"))
            binaries, digest = [binary] if binary else [], _digest(data) if data is not None else None
            why = NO_ENTRY
        elif what == "file" and path.endswith(".java"):
            data = _blob(bank_root, member.get("sha256"))
            stem = path.rsplit("/", 1)[-1].removesuffix(".java")
            binaries = source_class_names(_blank_java_comments(data.decode("utf-8-sig", "replace")), stem) \
                if data is not None else []
            digest, why = None, NO_BLOB
        else:
            continue
        if not binaries:
            unread.append((path, why))
        for binary in binaries:
            found.setdefault(top_level(binary), []).append({"member": path, "binary": binary, "sha1": digest})
    return found, sorted(set(unread))


def _defined(conn: sqlite3.Connection, name: str, latest: dict[str, str]) -> dict[str, list[dict]]:
    rows = conn.execute("SELECT mod, version, kind, action, file, line, evidence, confidence FROM facts "
                        "WHERE kind = ? AND action = 'defines' AND id = ? ORDER BY mod, file", (CLASS_KIND, name))
    by_mod: dict[str, list[dict]] = {}
    for r in rows:
        if latest.get(r["mod"]) == r["version"]:
            by_mod.setdefault(r["mod"], []).append({k: r[k] for k in ("kind", "action", "file", "line", "evidence", "confidence")})
    return by_mod


def _same_bytes(members: list[dict], rows: list[dict]) -> bool | None:
    """Whether one of the gene's jar classes in this row and one of the host's copies carry the same bytes; None when either
    side has no digest (a loose script, a vanilla or unread host class)."""
    mine = {m["sha1"] for m in members if m["sha1"]}
    theirs = {r["evidence"].removeprefix("jar sha=") for r in rows if r["evidence"].startswith("jar sha=")}
    return bool(mine & theirs) if mine and theirs else None


def _jar_blind(conn: sqlite3.Connection, keys: set[tuple[str, str]]) -> list[str]:
    rows = conn.execute("SELECT DISTINCT mod, version FROM facts WHERE kind = 'jar' AND action = 'unreadable'")
    return sorted({r["mod"] for r in rows if (r["mod"], r["version"]) in keys})


def _unanswerable(unmarked: list[str], *, has_vanilla: bool, donor_without_id: bool) -> str | None:
    """Why no class row can be checked, or None."""
    from bridgeforge.genome.collisions import _named

    if donor_without_id:
        return NO_DONOR_ID
    if not has_vanilla:
        return NO_VANILLA
    if unmarked:
        return _named(unmarked, "were indexed before class names were (94.G5 slice 3)") + "; rebuild the atlas"
    return None


def _hits(conn: sqlite3.Connection, name: str, members: list[dict], latest: dict[str, str]) -> dict[str, list[dict]]:
    """{mod: its class facts} for the row's top-level name and every `$` name in it: the atlas indexes a `$` class whose
    outer class is not in its jar as a top-level class of its own (`atlas_class_names.is_nested`)."""
    found: dict[str, list[dict]] = {}
    for lookup in sorted({name} | {m["binary"] for m in members}):
        for mod, rows in _defined(conn, lookup, latest).items():
            found.setdefault(mod, []).extend(rows)
    return found


def class_rows(conn: sqlite3.Connection, classes: dict[str, list[dict]], unread: list[tuple[str, str]], *, scope: list[dict],
               allowed, donor_without_id: bool) -> list[dict]:
    """One row per top-level class name. `scope` is the mods `collisions` checks; vanilla is added. `allowed(mod)` says
    whether a mod's facts count (the host filter, or not a donor)."""
    from bridgeforge.atlas.atlas import latest_mods
    from bridgeforge.genome.collisions import _named, _unmarked  # late: collisions imports this module

    latest = {m["id"]: m["version"] for m in latest_mods(conn)}
    full = scope + ([{"id": VANILLA, "version": latest[VANILLA]}] if VANILLA in latest and
                    all(m["id"] != VANILLA for m in scope) else [])
    reason = _unanswerable(_unmarked(conn, full), has_vanilla=VANILLA in latest, donor_without_id=donor_without_id)
    blind = _jar_blind(conn, {(m["id"], m["version"]) for m in full})
    partial = _named(blind, "have a jar the atlas could not open, so may define any class") if blind else None
    rows = [{"id": f"{CLASS_KIND}-member:{path}", "checked": False, "reason": why, "collisions": [], "cross_kind": []}
            for path, why in unread]
    for name, members in sorted(classes.items()):
        row = {"id": f"{CLASS_KIND}:{name}", "members": sorted(m["member"] for m in members), "collisions": [], "cross_kind": []}
        if reason:
            rows.append({**row, "checked": False, "reason": reason})
            continue
        hits = {mod: found for mod, found in _hits(conn, name, members, latest).items() if mod == VANILLA or allowed(mod)}
        row["collisions"] = [{"mod": mod, "relation": "defines", "same_bytes": _same_bytes(members, found), "rows": found}
                             for mod, found in sorted(hits.items())]
        rows.append({**row, "checked": partial is None, "reason": partial})
    return rows

"""Which indexed mods use what a new game version changed (ROADMAP-3 95.8): `atlas version-impact OLD_CORE NEW_CORE`.

`target-impact` reads every mod's jars again for each new build. The atlas reads them once: the census area `link` holds each jar's
references into the game's jars with their descriptors (`linkage.parse_class`, what `target-impact` links with), and the game types its
concrete classes extend or implement. The question is then a lookup: each distinct reference is resolved in both cores.

- BREAKS: a reference the old core resolves and the new one does not. The same test as `target-impact`'s linkage.
- CHECK: a lead, not a verdict. A game type gained an abstract method and the mod has a class of that type, which may have the method
  already; or a loose script names a member that is gone under any signature (a script's types are not known).

Not seen here, so a mod that is not listed is not shown to be fine: a call on an object in a loose script, a class of a type that
comes from another mod, changed data files, a call that links but means something else, behaviour. `target-impact` checks more of these.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..linkage import ClassInfo, _resolve, _same_name, core_index, jar_classes

AREA = "link"
# The packages of the jars in `linkage.CORE_JARS`: a reference anywhere else is the JDK's or another mod's.
CORE_PACKAGES = ("com/fs/", "org/json/", "org/lwjgl/", "org/apache/log4j/", "com/thoughtworks/xstream/", "org/codehaus/")
_ABSTRACT = 0x0200 | 0x0400  # interface or abstract class


# ---------------------------------------------------------------- index

def _game_supertypes(name: str, own: dict[str, ClassInfo]) -> set[str]:
    """The game types a mod class reaches through its own mod's classes."""
    found, stack, seen = set(), [name], set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        if current in own:
            stack += [c for c in (own[current].super_name, *own[current].interfaces) if c]
        elif current.startswith("com/fs/"):
            found.add(current)
    return found


def links_from_jars(root: Path, jars: list[Path], tally) -> None:
    own: dict[str, ClassInfo] = {}
    where: dict[str, str] = {}
    for jar in jars:
        for name, info in jar_classes(jar).items():
            if name not in own:
                own[name], where[name] = info, f"{jar.relative_to(root).as_posix()}!{name}.class"
    for name, info in own.items():
        for kind, owner, member, descriptor in info.refs:
            if owner.startswith(CORE_PACKAGES) and owner not in own:
                tally.add(AREA, kind, f"{owner} {member} {descriptor}", where[name])
        for supertype in {c for c in (info.super_name, *info.interfaces) if c and c.startswith("com/fs/") and c not in own}:
            tally.add(AREA, "supertype", supertype, where[name])
        if not info.access & _ABSTRACT:
            for supertype in _game_supertypes(name, own):
                tally.add(AREA, "implements", supertype, where[name])


# ---------------------------------------------------------------- lookup

def _links(core: dict[str, ClassInfo], kind: str, owner: str, name: str, descriptor: str) -> bool:
    """As `linkage.unresolved_references` judges it: a hierarchy that leaves the core is not a break."""
    return owner in core and _resolve(core, owner, kind, name, descriptor) is not False


def _required(core: dict[str, ClassInfo], supertype: str) -> set[str]:
    """`owner.name(desc)` of every abstract method a class of `supertype` must have, those the game's own ancestry has left out."""
    required: dict[tuple[str, str], str] = {}
    implemented: set[tuple[str, str]] = set()
    stack, seen = [supertype], set()
    while stack:
        current = stack.pop()
        if current in seen or current not in core or current == "java/lang/Object":
            continue
        seen.add(current)
        node = core[current]
        for method in node.abstract_methods:
            required.setdefault(method, current)
        implemented |= node.methods - node.abstract_methods
        stack += [c for c in (node.super_name, *node.interfaces) if c]
    return {f"{owner}.{name}{descriptor}" for (name, descriptor), owner in required.items() if (name, descriptor) not in implemented}


def _judge(old: dict[str, ClassInfo], new: dict[str, ClassInfo], kind: str, symbol: str) -> list[tuple[str, str]]:
    """[(BREAKS or CHECK, what changed)] for one `link` row."""
    if kind == "supertype":
        return [("BREAKS", f"class {symbol} is gone")] if symbol in old and symbol not in new else []
    if kind == "implements":
        if symbol not in old or symbol not in new:
            return []
        return [("CHECK", f"implement {method}") for method in sorted(_required(new, symbol) - _required(old, symbol))]
    owner, _, rest = symbol.partition(" ")
    name, _, descriptor = rest.partition(" ")
    if not _links(old, kind, owner, name, descriptor) or _links(new, kind, owner, name, descriptor):
        return []
    if owner not in new:
        return [("BREAKS", f"class {owner} is gone")]
    return [("BREAKS", f"{owner}.{name}{descriptor if kind == 'method' else ''}")]


def _gone_by_name(old: dict[str, ClassInfo], new: dict[str, ClassInfo], kind: str, symbol: str) -> str | None:
    """A loose script's `com.fs.x.Y.member`, or a class it imports, that the old core has under some signature and the new has not."""
    internal = symbol.replace(".", "/")
    if kind == "class":
        return f"class {internal} is gone" if internal in old and internal not in new else None
    owner, _, name = internal.rpartition("/")
    if owner not in old or not _same_name(old, owner, kind, name):
        return None
    if owner not in new:
        return f"class {owner} is gone"
    return None if _same_name(new, owner, kind, name) else f"{owner}.{name}"


def version_impact(conn: sqlite3.Connection, old_core: Path, new_core: Path) -> dict:
    from .atlas import ORIGINAL_SUFFIX, VANILLA_ID, AtlasError, latest_mods

    cores = []
    for core in (Path(old_core).expanduser().resolve(), Path(new_core).expanduser().resolve()):
        if not (core / "starfarer.api.jar").is_file():
            raise AtlasError(f"{core} is not a starsector-core folder (no starfarer.api.jar)")
        cores.append((core, core_index(str(core))))
    (old_path, old), (new_path, new) = cores
    if conn.execute("SELECT 1 FROM census WHERE area = ? LIMIT 1", (AREA,)).fetchone() is None:
        raise AtlasError("this atlas was built before it kept what mods link to (95.8): run `bridgeforge atlas build` first")
    mods = {(m["id"], m["version"]): m for m in latest_mods(conn) if m["id"] != VANILLA_ID and not m["version"].endswith(ORIGINAL_SUFFIX)}
    changes: dict[tuple[str, str], dict[tuple[str, str], dict]] = {}

    def note(level: str, what: str, row: sqlite3.Row) -> None:
        users = changes.setdefault((level, what), {})
        user = users.setdefault((row["mod"], row["version"]), {"mod": row["mod"], "version": row["version"], "classes": 0, "example": row["example"]})
        user["classes"] = max(user["classes"], row["count"])

    verdicts: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in conn.execute("SELECT mod, version, kind, symbol, count, example FROM census WHERE area = ?", (AREA,)):
        if (row["mod"], row["version"]) not in mods:
            continue
        key = (row["kind"], row["symbol"])
        if key not in verdicts:
            verdicts[key] = _judge(old, new, *key)
        for level, what in verdicts[key]:
            note(level, what, row)
    names: dict[tuple[str, str], str | None] = {}
    for row in conn.execute("SELECT mod, version, kind, symbol, count, example FROM census WHERE area = 'api'"):
        if (row["mod"], row["version"]) not in mods:
            continue
        key = (row["kind"], row["symbol"])
        if key not in names:
            names[key] = _gone_by_name(old, new, *key)
        gone = names[key]
        # A jar's use of it is the BREAKS above, with the signature; what is left is a loose script's.
        if gone and "!" not in row["example"]:
            note("CHECK", f"loose script: {gone}", row)
    return _result(changes, mods, old_path, new_path)


def _result(changes: dict, mods: dict, old_core: Path, new_core: Path) -> dict:
    members = [{"level": level, "change": what.replace("/", "."), "mods": sorted(users.values(), key=lambda u: (-u["classes"], u["mod"]))}
               for (level, what), users in changes.items()]
    members.sort(key=lambda m: (m["level"] != "BREAKS", -len(m["mods"]), m["change"]))
    hit: dict[tuple[str, str], dict[str, int]] = {}
    for member in members:
        for user in member["mods"]:
            counts = hit.setdefault((user["mod"], user["version"]), {"BREAKS": 0, "CHECK": 0})
            counts[member["level"]] += 1
    listed = [{"mod": key[0], "version": key[1], "name": mods[key]["name"], "path": mods[key]["path"], **counts}
              for key, counts in sorted(hit.items(), key=lambda item: (-item[1]["BREAKS"], -item[1]["CHECK"], item[0]))]
    return {"label": "STATIC", "old_core": str(old_core), "new_core": str(new_core), "indexed": len(mods), "members": members, "mods": listed,
            "note": "A lookup in the atlas as last built. A mod not listed is not shown to be fine: `target-impact` checks the data files, "
                    "sources and meanings too, and only a live test shows behaviour."}


def version_impact_text(data: dict, limit: int) -> str:
    breaks = sum(1 for m in data["mods"] if m["BREAKS"])
    lines = [f"{data['old_core']} -> {data['new_core']} (STATIC lookup)",
             f"{data['indexed']} mod(s) indexed: {breaks} use something that is gone, {len(data['mods']) - breaks} more to check"]
    for member in data["members"][:limit]:
        users = ", ".join(user["mod"] for user in member["mods"][:6]) + (f" and {len(member['mods']) - 6} more" if len(member["mods"]) > 6 else "")
        lines.append(f"  {member['level']} {member['change'][:160]}: {len(member['mods'])} mod(s): {users}")
    if len(data["members"]) > limit:
        lines.append(f"  ... and {len(data['members']) - limit} more change(s) (--limit, or --json for all)")
    for mod in data["mods"][:limit]:
        lines.append(f"  {mod['mod']} {mod['version']}: {mod['BREAKS']} break(s), {mod['CHECK']} to check  {mod['path']}")
    if len(data["mods"]) > limit:
        lines.append(f"  ... and {len(data['mods']) - limit} more mod(s)")
    return "\n".join([*lines, data["note"]])


def add_parser(sub):
    command = sub.add_parser("version-impact", help="which indexed mods use a class or member a new game version removed or changed, or have a class of a "
                                                    "type that gained an abstract method (STATIC lookup, seconds; `target-impact` checks the mods themselves)")
    command.add_argument("old_core", type=Path, help="starsector-core the mods run on")
    command.add_argument("new_core", type=Path, help="starsector-core of the other version")
    command.add_argument("--limit", type=int, default=40, help="changes and mods shown (default 40)")
    return command

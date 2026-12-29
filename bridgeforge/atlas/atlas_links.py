"""Which indexed mods use what a new game version changed (ROADMAP-3 95.8): `atlas version-impact OLD_CORE NEW_CORE`.

`target-impact` reads every mod's jars again for each new build. The atlas reads them once: the census area `link` holds each jar's
references into the game's jars with their descriptors (`linkage.parse_class`, what `target-impact` links with), and the game types its
concrete classes extend or implement. The question is then a lookup: each distinct reference is resolved in both cores.

- BREAKS: a reference the new core does not resolve, where the old one did or failed otherwise. `target-impact`'s linkage test.
  A member called on the mod's own class (`removed()` in a class extending a game class: javac names the mod's class as the owner) is
  kept with the game types that class reaches, and judged as `linkage` judges it (106.3).
- CHECK: a lead, not a verdict. The game types a mod's class extends leave it an abstract method to write that they did not before
  (the class may have it), or the mod names a class or member that is gone under any signature (a loose script, or a type test).
- NOT JUDGED: a mod with a jar that could not be read whole, or indexed before the atlas kept links.

Not seen here, so a mod that is not listed is not shown to be fine: in a loose script, a call on an object, a wildcard import and a
fully qualified name; a class of a type that comes from another mod; changed data files; a call that links but means something else;
behaviour. A class the game lost and another mod supplies is reported all the same.
"""
from __future__ import annotations

import sqlite3
import zlib
from collections import ChainMap
from pathlib import Path

from ..linkage import OBJECT_METHODS, ClassInfo, _inherited_problem, _resolve, _same_name, _with_members_of, core_index, jar_read_error, parse_class
from ..parallel import positive_int
from ..scan.scan_classfile import iter_class_files_in_jars
from .atlas_jar import is_resource_fork

AREA = "link"
# The packages of the classes in `linkage.CORE_JARS` (all four cores on Test1, 2026-12-24): a reference anywhere else is the JDK's or
# another mod's.
CORE_PACKAGES = ("com/fs/", "org/json/", "org/lwjgl/", "org/apache/log4j/", "com/thoughtworks/xstream/", "org/codehaus/", "sound/",
                 "net/java/", "com/jcraft/", "com/sun/", "com/luciad/", "de/unkrig/", "zzz/")
CORE_JARS_READ_WHOLE = ("starfarer.api.jar", "starfarer_obf.jar")  # a damaged one would make every mod look fine
_ABSTRACT = 0x0200 | 0x0400  # interface or abstract class


# ---------------------------------------------------------------- index

def _read(jar: Path) -> tuple[dict[str, ClassInfo], str | None]:
    """(the classes of `jar` that read, why it could not be read whole). One bad entry or jar ends neither the mod nor the build."""
    unreadable: list[str] = []
    found: dict[str, ClassInfo] = {}
    try:
        for _jar, entry, data in iter_class_files_in_jars([jar], unreadable, skipped_entries=unreadable):
            info = parse_class(data)
            if info and info.name:
                found[info.name] = info
            elif not is_resource_fork(entry):
                unreadable.append(f"{entry}: not a class file that can be read")  # it used to be left out without a word
    # What the walker lets through: an entry name that is not UTF-8, an encrypted directory (`linkage.jar_read_error`)
    except (ValueError, RuntimeError, NotImplementedError, zlib.error, EOFError) as exc:
        unreadable.append(f"{type(exc).__name__}: {exc}")
    return found, unreadable[0] if unreadable else None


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
        elif current.startswith(CORE_PACKAGES):
            found.add(current)
    return found


def _inherited_from(owner: str, ref: tuple[str, str], own: dict[str, ClassInfo], fields: bool) -> list[str] | None:
    """The types outside the mod that may give its class `owner` the member `ref`, the superclass's first; None when the mod's own
    classes have it, or the class also descends from a library or JDK class, which may."""
    found, stack, seen = [], [(owner, False)], set()
    while stack:
        current, as_interface = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        info = own.get(current)
        if info is None or current.startswith(CORE_PACKAGES):  # a class the core defines is the core's, whatever the mod bundles
            if not (current.startswith(CORE_PACKAGES) or current == "java/lang/Object" or (as_interface and current.startswith("java/"))):
                return None
            found += [current] if current != "java/lang/Object" else []
            continue
        if ref in (info.fields if fields else info.methods):
            return None
        stack += [(c, True) for c in reversed(info.interfaces)] + ([(info.super_name, False)] if info.super_name else [])
    return found if any(c.startswith("com/fs/") for c in found) else None


def _inherited_rows(info: ClassInfo, declared: dict[str, ClassInfo], where: str, tally) -> None:
    """The members a class calls on its mod's own classes and gets from the game: an `inherited-` link row, and in the area `api` a use
    of the game class it comes from (the superclass, or each interface when no game class is extended)."""
    used = set()
    for kind, owner, member, descriptor in info.refs:
        if owner not in declared or owner.startswith(CORE_PACKAGES) or member == "<init>" or (member, descriptor) in OBJECT_METHODS:
            continue
        reached = _inherited_from(owner, (member, descriptor), declared, kind == "field")
        if not reached:
            continue
        tally.add(AREA, f"inherited-{kind}", f"{','.join(reached)} {member} {descriptor}", where)
        game = [c for c in reached if c.startswith("com/fs/")]
        extends = game[:1] if game[0] == reached[0] and not _only_interfaces(owner, declared) else game
        used |= {(kind, f"{c.replace('/', '.')}.{member}") for c in extends}
    direct = {(kind, f"{owner.replace('/', '.')}.{member}") for kind, owner, member, _desc in info.refs}
    for kind, symbol in sorted(used - direct):
        tally.add("api", kind, symbol, where)


def _only_interfaces(owner: str, declared: dict[str, ClassInfo]) -> bool:
    """Whether the mod's class line ends at java.lang.Object, so that a game member can only come from an interface."""
    current: str | None = owner
    seen: set[str] = set()
    while current in declared and current not in seen:
        seen.add(current)
        current = declared[current].super_name
    return current in (None, "java/lang/Object")


def links_from_jars(root: Path, tally) -> None:
    """A mod's `link` rows. The jars in mod_info.json's order, as the game and `target-impact` take them: the first copy of a class wins."""
    from ..mod_files import jar_files, read_mod_info

    tally.add(AREA, "indexed", "links", "")  # so a mod without jars differs from one indexed before 95.8
    own: dict[str, ClassInfo] = {}
    declared: dict[str, ClassInfo] = {}  # with the members of every jar's copy, as `linkage.unresolved_references` takes them
    where: dict[str, str] = {}
    for jar in jar_files(root, read_mod_info(root) or {}):
        relative = jar.relative_to(root).as_posix()
        classes, error = _read(jar)
        if error:
            tally.add(AREA, "unreadable", relative, error[:300])
        for name, info in classes.items():
            declared[name] = _with_members_of(declared[name], info) if name in declared else info
            if name not in own:
                own[name], where[name] = info, f"{relative}!{name}.class"
    for name, info in own.items():
        for kind, owner, member, descriptor in info.refs:
            if owner.startswith(CORE_PACKAGES) and owner not in own:
                tally.add(AREA, kind, f"{owner} {member} {descriptor}", where[name])
        _inherited_rows(info, declared, where[name], tally)
        for supertype in {c for c in (info.super_name, *info.interfaces) if c and c.startswith("com/fs/") and c not in own}:
            tally.add(AREA, "supertype", supertype, where[name])
        supertypes = _game_supertypes(name, own)
        if supertypes and not info.access & _ABSTRACT:  # together: one may implement what another asks for
            tally.add(AREA, "implements", " ".join(sorted(supertypes)), where[name])


# ---------------------------------------------------------------- lookup

def _problem(core: dict[str, ClassInfo], kind: str, owner: str, name: str, descriptor: str) -> str | None:
    """What `linkage.unresolved_references` says of one reference: "class" (the owner is missing), "member" or None."""
    if owner not in core:
        return "class" if owner.startswith("com/fs/") else None
    return "member" if _resolve(core, owner, kind, name, descriptor) is False else None


def _inherited_break(core: dict[str, ClassInfo], kind: str, supertypes: list[str], name: str, descriptor: str) -> str | None:
    """The game class whose descendant no longer inherits this member, or None: `linkage`'s own judgement of a mod class that has
    exactly these supertypes and no such member."""
    standing_in = ClassInfo("mod/Class", None, supertypes)
    problem = _inherited_problem(ChainMap(core, {"mod/Class": standing_in}), core, (kind, "mod/Class", name, descriptor))
    return problem["inherited_from"] if problem else None


def _required(core: dict[str, ClassInfo], supertypes: list[str]) -> set[str]:
    """`owner.name(desc)` of every abstract method these game types, with their ancestry, leave a class of all of them to write."""
    required: dict[tuple[str, str], str] = {}
    implemented: set[tuple[str, str]] = set()
    stack, seen = list(supertypes), set()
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
        supertypes = symbol.split(" ")
        return [("CHECK", f"implement {method}") for method in sorted(_required(new, supertypes) - _required(old, supertypes))]
    owner, _, rest = symbol.partition(" ")
    name, _, descriptor = rest.partition(" ")
    if kind.startswith("inherited-"):
        kind = kind.removeprefix("inherited-")
        game = _inherited_break(new, kind, owner.split(","), name, descriptor)
        if game is None or _inherited_break(old, kind, owner.split(","), name, descriptor):
            return []
        return [("BREAKS", f"{game}.{name}{descriptor if kind == 'method' else ''}")]
    if kind not in ("method", "field"):
        return []
    problem = _problem(new, kind, owner, name, descriptor)
    if problem is None or problem == _problem(old, kind, owner, name, descriptor):
        return []
    if problem == "class":
        return [("BREAKS", f"class {owner} is gone")]
    return [("BREAKS", f"{owner}.{name}{descriptor if kind == 'method' else ''}")]


def _class_named(core: dict[str, ClassInfo], dotted: str) -> str | None:
    """The class a dotted name stands for: `com.fs.x.Outer.Inner` is `com/fs/x/Outer$Inner`."""
    parts = dotted.split(".")
    names = ("/".join(parts[:cut]) + "".join(f"${inner}" for inner in parts[cut:]) for cut in range(len(parts), 0, -1))
    return next((name for name in names if name in core), None)


def _gone_by_name(old: dict[str, ClassInfo], new: dict[str, ClassInfo], kind: str, symbol: str) -> str | None:
    """A class, or `com.fs.x.Y.member`, that the old core has under some signature and the new has not."""
    owner_name, _, name = (symbol, "", "") if kind == "class" else symbol.rpartition(".")
    owner = _class_named(old, owner_name)
    if owner is None or (name and not _same_name(old, owner, kind, name)):
        return None
    if owner not in new:
        return f"class {owner} is gone"
    return f"{owner}.{name}" if name and not _same_name(new, owner, kind, name) else None


def _cores(old_core: Path, new_core: Path) -> list[tuple[Path, dict[str, ClassInfo]]]:
    from .atlas import AtlasError

    cores = []
    for core in (Path(old_core).expanduser().resolve(), Path(new_core).expanduser().resolve()):
        if not (core / "starfarer.api.jar").is_file():
            raise AtlasError(f"{core} is not a starsector-core folder (no starfarer.api.jar)")
        for name in CORE_JARS_READ_WHOLE:
            error = jar_read_error(core / name) if (core / name).is_file() else None
            if error:
                raise AtlasError(f"{core / name} cannot be read whole, so nothing can be judged against it: {error}")
        cores.append((core, core_index(str(core))))
    return cores


def version_impact(conn: sqlite3.Connection, old_core: Path, new_core: Path) -> dict:
    from .atlas import ORIGINAL_SUFFIX, VANILLA_ID, AtlasError, latest_mods

    (old_path, old), (new_path, new) = _cores(old_core, new_core)
    latest = [m for m in latest_mods(conn) if m["id"] != VANILLA_ID]
    mods = {(m["id"], m["version"]): m for m in latest if not m["version"].endswith(ORIGINAL_SUFFIX)}
    changes: dict[tuple[str, str], dict[tuple[str, str], dict]] = {}
    breaks: dict[tuple[str, str], set[str]] = {}

    def note(level: str, what: str, row: sqlite3.Row) -> None:
        users = changes.setdefault((level, what), {})
        user = users.setdefault((row["mod"], row["version"]), {"mod": row["mod"], "version": row["version"], "classes": 0, "example": row["example"]})
        user["classes"] = max(user["classes"], row["count"])

    indexed: set[tuple[str, str]] = set()
    unread: dict[tuple[str, str], str] = {}
    verdicts: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in conn.execute("SELECT mod, version, kind, symbol, count, example FROM census WHERE area = ?", (AREA,)):
        mod, key = (row["mod"], row["version"]), (row["kind"], row["symbol"])
        if mod not in mods:
            continue
        if row["kind"] == "indexed":
            indexed.add(mod)
        elif row["kind"] == "unreadable":
            unread[mod] = f"{row['symbol']} could not be read whole: {row['example']}"
        if key not in verdicts:
            verdicts[key] = _judge(old, new, *key)
        for level, what in verdicts[key]:
            note(level, what, row)
            if level == "BREAKS":
                breaks.setdefault(mod, set()).add(what.partition("(")[0])
    if not indexed:
        raise AtlasError("this atlas was built before it kept what mods link to (95.8): run `bridgeforge atlas build` first")
    names: dict[tuple[str, str], str | None] = {}
    for row in conn.execute("SELECT mod, version, kind, symbol, count, example FROM census WHERE area = 'api'"):
        mod, key = (row["mod"], row["version"]), (row["kind"], row["symbol"])
        if mod not in mods:
            continue
        if key not in names:
            names[key] = _gone_by_name(old, new, *key)
        gone = names[key]
        if gone and gone not in breaks.get(mod, ()):  # else said already, with its signature
            note("CHECK", f"named: {gone}", row)
    not_judged = [(mod, unread[mod]) for mod in sorted(unread)]
    not_judged += [(mod, "indexed before the atlas kept what mods link to (95.8); `atlas build` with this mod present adds it") for mod in sorted(set(mods) - indexed)]
    only_original = [(m["id"], m["version"]) for m in latest if m["version"].endswith(ORIGINAL_SUFFIX)]
    not_judged += [(mod, "only its original is indexed") for mod in only_original]
    return _result(changes, mods, old_path, new_path, not_judged)


def _result(changes: dict, mods: dict, old_core: Path, new_core: Path, not_judged: list[tuple[tuple[str, str], str]]) -> dict:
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
            "not_judged": [{"mod": mod, "version": version, "why": why} for (mod, version), why in not_judged],
            "note": "A lookup in the atlas as last built. A mod not listed is not shown to be fine: `target-impact` checks the data files, "
                    "sources and meanings too, and only a live test shows behaviour."}


def version_impact_text(data: dict, limit: int) -> str:
    breaks = sum(1 for m in data["mods"] if m["BREAKS"])
    lines = [f"{data['old_core']} -> {data['new_core']} (STATIC lookup)",
             f"{data['indexed']} mod(s) indexed: {breaks} use something that is gone, {len(data['mods']) - breaks} more to check"]
    if data["not_judged"]:
        lines.append(f"NOT JUDGED, or only in part: {len(data['not_judged'])} mod(s)")
        lines += [f"  {mod['mod']} {mod['version']}: {mod['why']}" for mod in data["not_judged"][:limit]]
        if len(data["not_judged"]) > limit:
            lines.append(f"  ... and {len(data['not_judged']) - limit} more")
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
    command.add_argument("--limit", type=positive_int, default=40, help="changes and mods shown (default 40)")
    return command

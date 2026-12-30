"""Bytecode linkage against RC8: does each call a mod's jar makes into a game class still resolve? (2026-09-30)

Too Much Information's jar calls `TooltipMakerAPI.beginTable(...)V`; in RC8 it returns `UIPanelAPI`, so the shipped
class throws NoSuchMethodError the first time the tooltip draws, and no check saw it (found through `jar-packets`).
This is the method in the 2026-09-08 linkage measurement, as a check:

- Read every Methodref/InterfaceMethodref/Fieldref in the mod's classes (the constant pool; no javap needed).
- Keep references whose owner is a class of the game's core jars (`com/fs/...` and the other jars in starsector-core),
  and that the mod's own jars do not define (mods squat in game packages).
- Resolve name + descriptor through the owner's superclasses and interfaces within the core. A hierarchy that leaves
  the core (java.lang.Object and other JDK types) is not judged: unknown, never reported.
- Report what does not resolve, with a same-name member of another descriptor as the likely successor. A change of
  return type alone is fixed by recompiling the class against RC8 (`patch-jar-class`).
- A call to an inherited game member on `this` names the mod's own class as its owner (javac writes `gone()` in a class
  extending BaseHullMod as `Mine.gone()V`). It is walked through the mod's classes into the core, and reported when that
  hierarchy ends there without the member (`inherited_from` names the game class; review 106.3 area 3, 2026-12-28).
- Check that a member which resolves still fits how the class uses it: static or not, final or not, open to the mod, class or
  interface (`linkage_fit`; review 106.3 area 7, 2026-12-29).
- A class the core defines is the core's: the mod's own copy of it never loads (RC8-107), so it neither supplies a member
  nor has its own references judged. Nor has a nested class only the copy holds (`HistorianBackstory$1` in Salvage Everything's
  bundled API), unless a class that can load uses it (`_never_used`).
- Check each mod class's own superclass and interfaces too: a game-package supertype the core lacks is a
  NoClassDefFoundError when the class loads, and the class may name none of its members. Station Augments' shield-AI
  wrapper implements the obfuscated `combat/ai/F`, which 0.98.5a-RC9 renamed to `G`. No reference reached the checks,
  so target-impact called the jar fine apart from three calls (ROADMAP-3 98.7, 2026-11-25).
"""
from __future__ import annotations

import struct
import zipfile
import zlib
from collections import ChainMap
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from .linkage_fit import Fit

MAX_LINKAGE_ENTRIES = 1_000_000  # no jar is left out for its size here (Salvage Everything bundles 3000 API classes)
CORE_JARS = ("starfarer.api.jar", "starfarer_obf.jar", "fs.common_obf.jar", "fs.sound_obf.jar", "json.jar", "log4j-1.2.9.jar",
             "lwjgl.jar", "lwjgl_util.jar", "xstream-1.4.10.jar", "janino.jar", "commons-compiler.jar", "commons-compiler-jdk.jar",
             "jinput.jar", "jogg-0.0.7.jar", "jorbis-0.0.15.jar", "txw2-2.3.0.jar", "txw2-3.0.2.jar", "webp-imageio-0.1.6.jar")  # RC8 and 0.98.5a ship txw2-3.0.2 (2026-11-15)


OBJECT_METHODS = (("<init>", "()V"), ("getClass", "()Ljava/lang/Class;"), ("hashCode", "()I"), ("equals", "(Ljava/lang/Object;)Z"),
                  ("clone", "()Ljava/lang/Object;"), ("toString", "()Ljava/lang/String;"), ("notify", "()V"), ("notifyAll", "()V"),
                  ("wait", "()V"), ("wait", "(J)V"), ("wait", "(JI)V"), ("finalize", "()V"))


@dataclass
class ClassInfo:
    name: str
    super_name: str | None
    interfaces: list[str]
    methods: set[tuple[str, str]] = field(default_factory=set)
    fields: set[tuple[str, str]] = field(default_factory=set)
    refs: set[tuple[str, str, str, str]] = field(default_factory=set)  # (kind, owner, name, descriptor)
    access: int = 0
    abstract_methods: set[tuple[str, str]] = field(default_factory=set)
    static_methods: set[tuple[str, str]] = field(default_factory=set)  # the bytecode relink's opcode gate (100.23)
    # (kind, name, descriptor) of ACC_PRIVATE fields and methods: another mod's class reading one is an IllegalAccessError
    # (RetroLib 1.1.1's private RetrofitsKeeper.CONVERTORS read by Roider Union 2.3.2, G30 2026-12-19; 95.11).
    private_members: set[tuple[str, str, str]] = field(default_factory=set)
    package_members: set[tuple[str, str, str]] = field(default_factory=set)  # no access flag: open to its own package only
    protected_members: set[tuple[str, str, str]] = field(default_factory=set)
    static_fields: set[tuple[str, str]] = field(default_factory=set)
    final_members: set[tuple[str, str, str]] = field(default_factory=set)
    # How the class uses its references, kept only when asked for (`parse_class(data, uses=True)`), for `linkage_fit`:
    pool: dict[tuple[str, str, str, str], list[tuple[int, int]]] = field(default_factory=dict)  # reference -> (pool tag, index)
    pool_classes: dict[str, list[int]] = field(default_factory=dict)  # class name -> its pool indexes
    handles: list[tuple[int, int]] = field(default_factory=list)  # (kind, pool index) of each method handle
    data: bytes | None = field(default=None, repr=False)

    def add_member(self, kind: str, name: str, descriptor: str, flags: int) -> None:
        (self.fields if kind == "field" else self.methods).add((name, descriptor))
        if flags & 0x0400 and kind == "method":  # ACC_ABSTRACT
            self.abstract_methods.add((name, descriptor))
        if flags & 0x0008:  # ACC_STATIC
            (self.static_fields if kind == "field" else self.static_methods).add((name, descriptor))
        if flags & 0x0010:  # ACC_FINAL
            self.final_members.add((kind, name, descriptor))
        if flags & 0x0002:  # ACC_PRIVATE
            self.private_members.add((kind, name, descriptor))
        elif flags & 0x0004:  # ACC_PROTECTED
            self.protected_members.add((kind, name, descriptor))
        elif not flags & 0x0001:  # no ACC_PUBLIC either: the package's
            self.package_members.add((kind, name, descriptor))


def parse_class(data: bytes, uses: bool = False) -> ClassInfo | None:
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        return None
    try:
        count = struct.unpack_from(">H", data, 8)[0]
        pos, index = 10, 1
        utf8: dict[int, str] = {}
        classes: dict[int, int] = {}
        nat: dict[int, tuple[int, int]] = {}
        refs: list[tuple[int, int, int, int]] = []
        handles: list[tuple[int, int]] = []
        while index < count:
            tag = data[pos]
            pos += 1
            if tag == 1:
                length = struct.unpack_from(">H", data, pos)[0]
                utf8[index] = data[pos + 2:pos + 2 + length].decode("utf-8", errors="replace")
                pos += 2 + length
            elif tag == 7:
                classes[index] = struct.unpack_from(">H", data, pos)[0]
                pos += 2
            elif tag in (9, 10, 11):
                owner, name_type = struct.unpack_from(">HH", data, pos)
                refs.append((tag, owner, name_type, index))
                pos += 4
            elif tag == 12:
                nat[index] = struct.unpack_from(">HH", data, pos)
                pos += 4
            elif tag in (3, 4, 17, 18):
                pos += 4
            elif tag in (5, 6):
                pos += 8
                index += 1
            elif tag in (8, 16, 19, 20):
                pos += 2
            elif tag == 15:
                handles.append(struct.unpack_from(">BH", data, pos))
                pos += 3
            else:
                return None
            index += 1

        def class_name(i: int) -> str:
            return utf8.get(classes.get(i, -1), "")

        access = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        this_index, super_index, interfaces_count = struct.unpack_from(">HHH", data, pos)
        pos += 6
        interfaces = [class_name(struct.unpack_from(">H", data, pos + 2 * k)[0]) for k in range(interfaces_count)]
        pos += 2 * interfaces_count
        info = ClassInfo(class_name(this_index), class_name(super_index) or None, interfaces, access=access)
        for member_kind in ("field", "method"):
            member_count = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            for _ in range(member_count):
                flags, name_index, descriptor_index, attr_count = struct.unpack_from(">HHHH", data, pos)
                pos += 8
                for _ in range(attr_count):
                    pos += 6 + struct.unpack_from(">I", data, pos + 2)[0]
                info.add_member(member_kind, utf8.get(name_index, ""), utf8.get(descriptor_index, ""), flags)
        for tag, owner, name_type, at in refs:
            name_index, descriptor_index = nat.get(name_type, (-1, -1))
            owner_name = class_name(owner)
            if owner_name.startswith("["):
                continue  # array clone() and the like
            ref = ("field" if tag == 9 else "method", owner_name, utf8.get(name_index, ""), utf8.get(descriptor_index, ""))
            info.refs.add(ref)
            if uses:
                info.pool.setdefault(ref, []).append((tag, at))
        if uses:
            info.handles, info.data = handles, data
            for at in classes:
                info.pool_classes.setdefault(class_name(at), []).append(at)
        return info
    except (struct.error, IndexError):
        return None


def jar_classes(jar: Path, uses: bool = False) -> dict[str, ClassInfo]:
    """The classes of `jar` by internal name. An entry that cannot be read is left out and the rest of the jar is still read:
    a bad CRC in A.class used to hide every broken call after it (106.3). `jar_read_error` says whether anything was left out."""
    from .scan.scan_classfile import iter_class_files_in_jars

    found: dict[str, ClassInfo] = {}
    for _jar, member, data in iter_class_files_in_jars([jar], max_entries=MAX_LINKAGE_ENTRIES):
        if member.startswith("META-INF/"):
            continue  # a multi-release jar's copy for a newer Java version must not replace the normal class
        info = parse_class(data, uses)
        if info and info.name:
            found[info.name] = info
    return found


def jar_read_error(jar: Path) -> str | None:
    """Why `jar` cannot be read whole, or None when every class entry reads (ROADMAP-3 104.5). `jar_classes` returns what
    it managed to read, an empty or partial set, for a truncated, corrupt or locked jar; a caller that reports on a jar asks
    this first, so it can say "could not read" instead of "nothing found". Walks with the canonical
    `iter_class_files_in_jars` (bounded reads), which already keeps whole jars and single entries apart; either one is an
    error here, an oversize class too, since `jar_classes` leaves it out of the set."""
    from .scan.scan_classfile import iter_class_files_in_jars

    unreadable: list[str] = []
    skipped: list[str] = []
    try:
        for _ in iter_class_files_in_jars([jar], unreadable, skipped_entries=skipped):
            pass
    # An undecodable entry name (UnicodeDecodeError) or an encrypted central directory escape the walker (review 2026-12-20).
    except (ValueError, RuntimeError, NotImplementedError, zlib.error, EOFError) as exc:
        return f"{type(exc).__name__}: {exc}"
    problems = unreadable + skipped
    if not problems:
        return None
    return problems[0] + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else "")


def _class_names(jar: Path) -> frozenset[str]:
    # A revive scans each mod several times and each scan reads every other rig mod's jars: cache by file state
    # (the first queue run spent minutes on one mod, 2026-09-30).
    try:
        stat = jar.stat()
    except OSError:
        return frozenset()
    return _class_names_cached(str(jar.resolve()), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=512)
def _class_names_cached(path: str, _mtime: int, _size: int) -> frozenset[str]:
    # Entry names are enough for a provider (a class sits at its package path); no class file is parsed.
    try:
        with zipfile.ZipFile(path) as archive:
            return frozenset(name[:-6] for name in archive.namelist() if name.endswith(".class"))
    except (OSError, zipfile.BadZipFile):
        return frozenset()


@lru_cache(maxsize=4)
def core_index(vanilla_core: str) -> dict[str, ClassInfo]:
    root = Path(vanilla_core)
    index: dict[str, ClassInfo] = {}
    for name in CORE_JARS:
        if (root / name).is_file():
            for class_name, info in jar_classes(root / name).items():
                info.refs = set()  # only members matter for the core
                index.setdefault(class_name, info)
    if index:
        # Every hierarchy ends here (an interface's class file names Object as its superclass); without it no call
        # on a game interface could be judged.
        index["java/lang/Object"] = ClassInfo("java/lang/Object", None, [], methods=set(OBJECT_METHODS))
    return index


def _resolve(core: Mapping[str, ClassInfo], owner: str, kind: str, name: str, descriptor: str) -> bool | None:
    """True if found, False if it is not there, None if the hierarchy leaves the core for a class that could declare it. A JDK
    class cannot declare a member that names a game type (`_jdk_may_supply`): every game enum extends java/lang/Enum, and a removed
    constant was never reported (106.3 area 7).

    A constructor is not inherited: it resolves on the owner alone. Walking up to Object.<init>()V called every removed
    no-argument constructor resolved (0.98.5a-RC3's ShipAIConfig(), Polaris Prime, 2026-11-15)."""
    if kind == "method" and name == "<init>":
        info = core.get(owner)
        return None if info is None else (name, descriptor) in info.methods
    seen, stack, left_core = set(), [owner], False
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        info = core.get(current)
        if info is None:
            left_core = left_core or not current.startswith("java/") or _jdk_may_supply(current, name, descriptor)
            continue
        if (name, descriptor) in (info.fields if kind == "field" else info.methods):
            return True
        stack += [c for c in (info.super_name, *info.interfaces) if c]
    return None if left_core else False


# Every method name of the JDK interfaces mod classes add most (javap of JDK 25, 2026-12-28).
_JDK_INTERFACE_METHODS: dict[str, frozenset[str]] = {
    "java/io/Serializable": frozenset(), "java/lang/Cloneable": frozenset(), "java/util/EventListener": frozenset(),
    "java/lang/Runnable": frozenset({"run"}), "java/util/concurrent/Callable": frozenset({"call"}),
    "java/lang/Comparable": frozenset({"compareTo"}),
    "java/util/Comparator": frozenset({"compare", "equals", "reversed", "thenComparing", "thenComparingInt", "thenComparingLong",
                                       "thenComparingDouble"}),
    "java/util/Iterator": frozenset({"hasNext", "next", "remove", "forEachRemaining"}),
    "java/lang/Iterable": frozenset({"iterator", "forEach", "spliterator"}),
}


def _jdk_may_supply(interface: str, name: str, descriptor: str) -> bool:
    """Could this JDK class or interface declare the member? Not when the descriptor names a game type, nor when its names are known."""
    if "Lcom/fs/" in descriptor:
        return False
    known = _JDK_INTERFACE_METHODS.get(interface)
    return known is None or name in known


def _inherited_problem(world: Mapping[str, ClassInfo], core: dict[str, ClassInfo], ref: tuple[str, str, str, str]) -> dict | None:
    """The problem of a reference whose owner is the mod's own class, or None: the member exists, or its hierarchy leaves the
    mod and the core (a library or JDK superclass), or never reaches the core. A constructor is not inherited."""
    kind, owner, name, descriptor = ref
    if name == "<init>":
        return None
    seen: set[str] = set()
    stack, game, jdk = [owner], [], []
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        info = world.get(current)
        if info is None:
            if not current.startswith("java/"):
                return None
            jdk.append(current)
            continue
        if (name, descriptor) in (info.fields if kind == "field" else info.methods):
            return None
        if current in core and current != "java/lang/Object":
            game.append(current)
        # The superclass is walked first, so the game class named is the one the mod's class extends.
        stack += [*reversed(info.interfaces), *([info.super_name] if info.super_name else [])]
    if not game or any(_jdk_may_supply(interface, name, descriptor) for interface in jdk):
        return None
    candidates = list(dict.fromkeys(c for ancestor in game for c in _same_name(core, ancestor, kind, name)))
    return {**_member_problem(ref, candidates), "inherited_from": game[0]}


def _member_problem(ref: tuple[str, str, str, str], candidates: list[str]) -> dict:
    kind, owner, name, descriptor = ref
    returns_only = kind == "method" and any(c.split(")")[0] == descriptor.split(")")[0] for c in candidates)
    return {"kind": kind, "owner": owner, "name": name, "descriptor": descriptor, "candidates": candidates[:4],
            "return_type_only": returns_only}


def _same_name(core: Mapping[str, ClassInfo], owner: str, kind: str, name: str) -> list[str]:
    seen, stack, found = set(), [owner], []
    while stack:
        current = stack.pop()
        if current in seen or current not in core:
            continue
        seen.add(current)
        info = core[current]
        found += sorted(d for n, d in (info.fields if kind == "field" else info.methods) if n == name)
        if name == "<init>":
            break  # the owner's own constructors only
        stack += [c for c in (info.super_name, *info.interfaces) if c]
    return found


def reference_text(problem: dict, descriptor: bool = True) -> str:
    """One unresolved reference as text: `owner.name(desc)`, a missing class's member without the descriptor, or the
    supertype's class name (callers say whether it is missing or, in a version comparison, newly found). A member the mod's
    own class inherits also names the game class it came from."""
    owner = problem["owner"].replace("/", ".")
    misfit = f" [{problem['misfit']}]" if problem.get("misfit") else ""
    if problem["kind"] == "supertype" or not problem["name"]:
        return owner + misfit
    with_descriptor = descriptor and problem["kind"] != "class"
    return f"{owner}.{problem['name']}{problem['descriptor'] if with_descriptor else ''}" + (
        f" inherited from {problem['inherited_from'].replace('/', '.')}" if problem.get("inherited_from") else "") + misfit


def _with_members_of(info: ClassInfo, copy: ClassInfo) -> ClassInfo:
    """The class with the members of another jar's copy added. The game loads one copy, but a class built beside the other one
    is a leftover of that jar: United Aurora Federation's second jar keeps `$Companion` classes whose owners the first jar holds
    rewritten, and nothing calls them (2026-12-28)."""
    return replace(info, methods=info.methods | copy.methods, fields=info.fields | copy.fields)


def _misfit(fit: Fit, ref: tuple[str, str, str, str]) -> list[dict]:
    """[the problem] of a reference whose member is there but cannot be used so. Its own descriptor is the candidate when compiling
    the class again may settle it, so `relink` tries that and judges the result."""
    found = fit.problem(ref)
    if found is None:
        return []
    why, recompile = found
    return [{**_member_problem(ref, [ref[3]] if recompile else []), "return_type_only": False, "misfit": why}]


def _class_misfits(fit: Fit) -> list[dict]:
    return [{"kind": kind, "owner": owner, "name": name, "descriptor": descriptor, "candidates": [], "return_type_only": False, "misfit": why}
            for (kind, owner, name, descriptor), why in fit.class_problems()]


def _never_used(mod_classes: Mapping[str, ClassInfo], core: Mapping[str, ClassInfo]) -> set[str]:
    """Nested classes of a copied game class that the game's own version does not have, and that no class that can load calls or extends.
    The game loads its own outer class, which does not know them, so their code never runs: 29 false problems in Salvage Everything,
    which bundles an older API (review of 106.3 area 7, 2026-12-29)."""
    left = {name for name in mod_classes if "$" in name and name.split("$", 1)[0] in core}
    todo = [name for name in mod_classes if name not in left] if left else []
    while todo:
        info = mod_classes[todo.pop()]
        reached = {owner for _kind, owner, _name, _descriptor in info.refs} | {info.super_name, *info.interfaces}
        todo += [name for name in reached & left if name]
        left -= reached
    return left


def unresolved_references(mod_jars: list[Path], vanilla_core: Path, extra_jars: list[Path] | None = None) -> dict[str, list[dict]]:
    """{jar-relative class entry: [unresolved reference, ...]} for the mod's jars against the core. Kinds: `field`,
    `method`, `class` (the owner is missing) and `supertype` (a game-package superclass or interface is missing). One with
    `misfit` is there, but cannot be used as the class uses it."""
    core = core_index(str(Path(vanilla_core).resolve()))
    if not core:
        return {}
    mod_classes: dict[str, tuple[Path, ClassInfo]] = {}
    declared: dict[str, ClassInfo] = {}  # what a reference to the class may find
    for jar in mod_jars:
        for class_name, info in jar_classes(jar, uses=True).items():
            if class_name in core:
                continue  # the game loads its own (RC8-107): this copy supplies nothing and its code never runs
            mod_classes.setdefault(class_name, (jar, info))
            declared[class_name] = _with_members_of(declared[class_name], info) if class_name in declared else info
    provided = set(mod_classes)
    for jar in extra_jars or []:
        # Another mod's copy of a class the core defines provides nothing: the game puts its own jars on the launch classpath
        # (vmparams `-classpath ...starfarer.api.jar;starfarer_obf.jar...`) and the copy loads, if at all, only with that mod
        # enabled. Salvage Everything bundles 3000 API classes; as a queue neighbour it hid Vayra's Sector's
        # reportSuccess()V break from every scan (ROADMAP-3 item 96.11, 2026-12-19).
        provided |= _class_names(jar) - core.keys()
    world = ChainMap(core, declared)  # a class the core defines is the core's
    result: dict[str, list[dict]] = {}
    unused = _never_used({name: info for name, (_jar, info) in mod_classes.items()}, core)
    for class_name, (jar, info) in sorted(mod_classes.items()):
        if class_name in unused:
            continue
        problems, inherited, misfits = [], [], []
        fit = Fit(world, core, info)
        for ref in sorted(info.refs):
            kind, owner, name, descriptor = ref
            if owner in mod_classes:
                problem = _inherited_problem(world, core, ref)
                inherited += [problem] if problem else []
                misfits += [] if problem else _misfit(fit, ref)
                continue
            if owner in provided or not (owner in core or owner.startswith("com/fs/")):
                continue
            if owner not in core:
                problems.append({"kind": "class", "owner": owner, "name": name, "descriptor": descriptor, "candidates": []})
                continue
            if _resolve(core, owner, kind, name, descriptor) is False:
                problems.append(_member_problem(ref, _same_name(core, owner, kind, name)))
            else:
                misfits += _misfit(fit, ref)
        # After the references, so a finding's first evidence line (part of an accepted finding's key) stays what it was.
        problems += inherited
        # A missing superclass is already a `class` problem through the constructor's super() call; name each owner once.
        missing_classes = {p["owner"] for p in problems if p["kind"] == "class"}
        problems += [{"kind": "supertype", "owner": supertype, "name": "", "descriptor": "", "candidates": []}
                     for supertype in (info.super_name, *info.interfaces)
                     if supertype and supertype.startswith("com/fs/") and supertype not in provided and supertype not in core
                     and supertype not in missing_classes]
        problems += misfits + _class_misfits(fit)  # last, for the same reason
        if problems:
            result[f"{jar.name}!{class_name}.class"] = problems
    return result


def missing_interface_methods(mod_jars: list[Path], vanilla_core: Path, extra_jars: list[Path] | None = None) -> dict[str, list[str]]:
    """{jar!class: [missing "owner.name(desc)"]}: a concrete mod class whose game supertypes declare an abstract method
    that nothing in its hierarchy implements, an AbstractMethodError when the game calls it. Found 2026-10-01 only by
    compiling: Polaris Prime and Unofficial New Game Plus implement CustomDialogDelegate.createCustomDialog(panel) (RC8
    added a callback parameter), Wotani the old OnHitEffectPlugin.onHit. A hierarchy that reaches a class outside the
    core and the mod's own jars (a library, a JDK superclass) is not judged. A JDK interface cannot implement a method that
    names a game type, so `implements OnHitEffectPlugin, Serializable` is judged (review 106.3 area 3, 2026-12-28). A game-package supertype the core lacks is not judged here
    either: `unresolved_references` reports it as a `supertype` problem, because the class cannot even load (98.7)."""
    core = core_index(str(Path(vanilla_core).resolve()))
    if not core:
        return {}
    mod: dict[str, tuple[Path, ClassInfo]] = {}
    for jar in mod_jars:
        for name, info in jar_classes(jar).items():
            if name not in core:  # the game loads its own class, never the mod's copy (RC8-107)
                mod.setdefault(name, (jar, info))
    others: set[str] = set()
    for jar in extra_jars or []:
        others |= _class_names(jar)

    def lookup(name: str) -> ClassInfo | None:
        return core.get(name) or (mod[name][1] if name in mod else None)

    result: dict[str, list[str]] = {}
    unused = _never_used({name: info for name, (_jar, info) in mod.items()}, core)
    for name, (jar, info) in sorted(mod.items()):
        if name in unused:
            continue
        if info.access & (0x0200 | 0x0400):  # interface or abstract class: not instantiated itself
            continue
        implemented: set[tuple[str, str]] = set()
        required: dict[tuple[str, str], str] = {}
        seen: set[str] = set()
        jdk: list[str] = []
        stack, unknown, touches_core = [(name, False)], False, False
        while stack:
            current, as_interface = stack.pop()
            if current in seen or current == "java/lang/Object":
                continue
            seen.add(current)
            node = lookup(current)
            if node is None and as_interface and current.startswith("java/"):
                jdk.append(current)
                continue
            if node is None:
                unknown = True  # a library supertype or a JDK superclass: could implement anything
                break
            if current in core:
                touches_core = True
                for method in node.abstract_methods:
                    required.setdefault(method, current)
            implemented |= node.methods - node.abstract_methods
            stack += [(c, True) for c in node.interfaces] + ([(node.super_name, False)] if node.super_name else [])
        if unknown or not touches_core:
            continue
        missing = sorted(f"{owner}.{m[0]}{m[1]}" for m, owner in required.items()
                         if m not in implemented and not any(_jdk_may_supply(interface, *m) for interface in jdk))
        if missing:
            result[f"{jar.name}!{name}.class"] = missing
    return result

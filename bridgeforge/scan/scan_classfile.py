"""Class-file parsing and jar class iteration used by the jar-level scan checks."""
from __future__ import annotations

import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import NamedTuple
from ..analysis_reuse import parsed_facts
from ..zipsafe import ENTRY_ERRORS, MAX_CLASS_BYTES, read_limited
from .scan_common import MAX_JAR_ENTRIES


def mod_jar_class_names(root: Path) -> set[str]:
    """Every fully-qualified class name compiled into one of this mod's own jars that the game loads (`game_loaded_jars`).

    Factored out of `_scan_loose_script_janino_risk` (ROADMAP P14 items 14/25/26) so "is this loose
    script actually jar-shadowed" has exactly one real implementation - real jar-class-file parsing
    via `iter_class_files_in_jars`/`_parse_class_file` - reachable outside a full scan. E12 found a
    `Path.is_file()` path-existence check trusted as proof of jar-shadowing at least once (Rebal's
    50 `.java` files, none of which were actually jar-shadowed); this is the function any future
    "is this shadowed" claim should call instead of reimplementing the check.
    """
    return set(_findable_classes(game_loaded_jars(root)))


def _findable_classes(jars: list[Path]) -> Iterator[str]:
    """The classes Java finds in these jars: one written with a backslash, or not at the place its own name says (`bin/data/X.class`), it
    never does, so it stands for no loose script (106.3)."""
    for _jar, member, data in iter_class_files_in_jars(jars, java_names=True):
        info = _parse_class_file(data)
        if info is not None and info.this_class and member == f"{info.this_class}.class":
            yield info.this_class.replace("/", ".")


def loose_script_jar_shadowed_class(root: Path, source: Path) -> str | None:
    """The fully-qualified class name `source` shares with one of this mod's own jars, or None.

    `source` may be absolute or relative to `root`. Only the mod's OWN jars are checked (matching
    `loose-script-shadowed-by-jar`'s existing scope) - a dependency's jar shadowing a mod's own
    override is the separate, still-open item 12/25 gap, not this one.
    """
    try:
        relative = source.relative_to(root) if source.is_absolute() else source
    except ValueError:
        return None
    class_name = ".".join(relative.with_suffix("").parts)
    jar_classes = mod_jar_class_names(root)
    return class_name if class_name in jar_classes else None


def _dependency_jar_class_names(root: Path, provider_roots: list[Path] | None = None) -> dict[str, str]:
    """{fully-qualified class name: provider mod name} for every class in a declared dependency's
    own jars that the game loads, those its mod_info.json lists (a class in its `old/backup.jar` shadows nothing;
    106.3), from ROADMAP P14 item 12. Only declared dependencies are checked - an undeclared mod
    happening to share a class name is a coincidence, not a real shadowing risk this check should
    claim (and `undeclared-library-dependency`/`source-import-unresolved` are its own checks).

    Deliberately requires an EXPLICIT `provider_roots` - no default fallback to
    `java_toolchain.DEFAULT_PROVIDER_ROOTS` here. That default (this repo's own `In operation`
    folder) is fine for an explicit, single-purpose command like `compile-check`/`fix`, but this
    function is called from `_scan_loose_script_janino_risk`, which runs on *every* `scan_mod` call
    unconditionally - a silent fallback here made every scan of a mod with declared dependencies
    walk this repo's real, ~325-mod `In operation` folder regardless of what was actually being
    scanned, turning a 75-second test suite into an 8-minute one before this was caught. Pass
    `scan --providers`/`corpus_recheck`'s own default, etc. explicitly to opt in, same as
    `compile-check` already requires.
    """
    from ..substitutes import provider_index

    if not provider_roots:
        return {}
    from bridgeforge.bytecode.java_toolchain import declared_dependencies

    deps = declared_dependencies(root)
    if not deps:
        return {}
    roots = [Path(entry) for entry in provider_roots]
    providers = provider_index(roots, exclude=root, contents=False)  # ids and paths only (96.5 P2)
    by_id = {provider.mod_id: provider for provider in providers}
    classes: dict[str, str] = {}
    for dep_id in deps:
        provider = by_id.get(dep_id)
        if provider is None:
            continue
        for name in _findable_classes(game_loaded_jars(Path(provider.path))):
            classes.setdefault(name, provider.name)
    return classes


def _class_pool_u2(data: bytes, pos: int) -> tuple[int, int]:
    return int.from_bytes(data[pos:pos + 2], "big"), pos + 2


def _class_pool_u4(data: bytes, pos: int) -> tuple[int, int]:
    return int.from_bytes(data[pos:pos + 4], "big"), pos + 4


def _skip_attributes(data: bytes, pos: int, count: int) -> int:
    for _ in range(count):
        pos += 2  # attribute_name_index
        length, pos = _class_pool_u4(data, pos)
        pos += length
    return pos


class _ClassFileInfo:
    """Parsed facts about one .class file, resolved from its constant pool."""

    __slots__ = ("this_class", "referenced_classes", "methods", "super_class", "interfaces", "fields", "string_constants", "utf8_values", "transient_fields", "synthetic_methods", "boolean_members")

    def __init__(
        self,
        this_class: str,
        referenced_classes: set[str],
        methods: list[tuple[str, str, bool]],
        super_class: str = "",
        interfaces: list[str] | None = None,
        fields: list[tuple[str, str, bool, bool]] | None = None,
        string_constants: set[str] | None = None,
        utf8_values: frozenset[str] = frozenset(),
    ) -> None:
        self.this_class = this_class
        self.referenced_classes = referenced_classes
        self.methods = methods
        self.super_class = super_class
        self.interfaces = interfaces or []
        # (name, descriptor, is_static, is_final) per declared field
        self.fields = fields or []
        self.transient_fields: frozenset[str] = frozenset()
        # (name, descriptor) of each method the compiler wrote, which no source holds (bridges; 104.29)
        self.synthetic_methods: frozenset[tuple[str, str]] = frozenset()
        # names of the boolean fields and methods it reads or calls, its own and others'
        self.boolean_members: frozenset[str] = frozenset()
        # Java string literals (CONSTANT_String), and every Utf8 entry (member names referenced, etc.)
        self.string_constants = string_constants or set()
        self.utf8_values = utf8_values


def _parse_class_file(data: bytes) -> _ClassFileInfo | None:
    return parsed_facts("class-file/v3", data, lambda: _parse_class_file_uncached(data))


def _parse_class_file_uncached(data: bytes) -> _ClassFileInfo | None:
    """Parse a .class file's constant pool and method table.

    Returns the internal (slash-separated) class names referenced via CONSTANT_Class
    entries and (name, descriptor, is_public) for each declared method. This is a
    proper constant-pool walk (not a substring search) so that, for example,
    "java/io/FileSystemNotFoundException" is never confused with "java/io/File".
    Returns None for anything that is not a well-formed, currently-understood class
    file; callers must treat that as "unknown", not "no forbidden references".
    """
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        return None
    try:
        pos = 8  # magic(4) + minor_version(2) + major_version(2)
        constant_pool_count, pos = _class_pool_u2(data, pos)
        utf8: dict[int, str] = {}
        class_name_index: dict[int, int] = {}
        string_indexes: list[int] = []
        members: list[tuple[int, int]] = []
        index = 1
        while index < constant_pool_count:
            tag = data[pos]
            pos += 1
            if tag == 1:  # Utf8
                length, pos = _class_pool_u2(data, pos)
                raw = data[pos:pos + length]
                pos += length
                utf8[index] = raw.decode("utf-8", errors="replace")
            elif tag == 7:  # Class
                name_index, pos = _class_pool_u2(data, pos)
                class_name_index[index] = name_index
            elif tag == 12:  # NameAndType
                member_name, pos = _class_pool_u2(data, pos)
                member_type, pos = _class_pool_u2(data, pos)
                members.append((member_name, member_type))
            elif tag in (9, 10, 11, 17, 18):  # Fieldref/Methodref/IfaceMethodref/Dynamic/InvokeDynamic
                pos += 4
            elif tag == 8:  # String
                string_index, pos = _class_pool_u2(data, pos)
                string_indexes.append(string_index)
            elif tag in (3, 4):  # Integer/Float
                pos += 4
            elif tag in (5, 6):  # Long/Double (occupies two constant-pool entries)
                pos += 8
                index += 1
            elif tag == 15:  # MethodHandle
                pos += 3
            elif tag == 16:  # MethodType
                pos += 2
            elif tag in (19, 20):  # Module/Package
                pos += 2
            else:
                return None  # unrecognized constant-pool tag; do not guess
            index += 1
        referenced_classes = {utf8[name_index] for name_index in class_name_index.values() if name_index in utf8}
        pos += 2  # access_flags
        this_class_index, pos = _class_pool_u2(data, pos)
        this_class = utf8.get(class_name_index.get(this_class_index, -1), "")
        super_index, pos = _class_pool_u2(data, pos)
        super_class = utf8.get(class_name_index.get(super_index, -1), "")
        interfaces_count, pos = _class_pool_u2(data, pos)
        interfaces: list[str] = []
        for _ in range(interfaces_count):
            interface_index, pos = _class_pool_u2(data, pos)
            interfaces.append(utf8.get(class_name_index.get(interface_index, -1), ""))
        fields_count, pos = _class_pool_u2(data, pos)
        fields: list[tuple[str, str, bool, bool]] = []
        transient: set[str] = set()
        for _ in range(fields_count):
            field_flags, pos = _class_pool_u2(data, pos)
            field_name_index, pos = _class_pool_u2(data, pos)
            field_descriptor_index, pos = _class_pool_u2(data, pos)
            attr_count, pos = _class_pool_u2(data, pos)
            pos = _skip_attributes(data, pos, attr_count)
            fields.append((utf8.get(field_name_index, ""), utf8.get(field_descriptor_index, ""), bool(field_flags & 0x0008), bool(field_flags & 0x0010)))
            if field_flags & 0x0080:  # ACC_TRANSIENT
                transient.add(utf8.get(field_name_index, ""))
        methods_count, pos = _class_pool_u2(data, pos)
        methods: list[tuple[str, str, bool]] = []
        synthetic: set[tuple[str, str]] = set()
        for _ in range(methods_count):
            access_flags, pos = _class_pool_u2(data, pos)
            name_index, pos = _class_pool_u2(data, pos)
            descriptor_index, pos = _class_pool_u2(data, pos)
            attr_count, pos = _class_pool_u2(data, pos)
            pos = _skip_attributes(data, pos, attr_count)
            methods.append((utf8.get(name_index, ""), utf8.get(descriptor_index, ""), bool(access_flags & 0x0001)))
            if access_flags & 0x1000:  # ACC_SYNTHETIC
                synthetic.add(methods[-1][:2])
        string_constants = {utf8[string_index] for string_index in string_indexes if string_index in utf8}
        parsed = _ClassFileInfo(this_class, referenced_classes, methods, super_class, interfaces, fields, string_constants, frozenset(utf8.values()))
        parsed.transient_fields = frozenset(transient)
        parsed.synthetic_methods = frozenset(synthetic)
        parsed.boolean_members = frozenset(utf8[name] for name, kind in members if name in utf8 and utf8.get(kind, "").rpartition(")")[2] == "Z")
        return parsed
    except (IndexError, KeyError, UnicodeDecodeError):
        return None


# Bytes each opcode's operands take (JVM spec, chapter 6); -1: variable (tableswitch/lookupswitch/wide).
_OPERAND_BYTES = [0] * 256


for _op in (0x10, 0x12, 0x15, 0x16, 0x17, 0x18, 0x19, 0x36, 0x37, 0x38, 0x39, 0x3A, 0xA9, 0xBC):
    _OPERAND_BYTES[_op] = 1


for _op in (0x11, 0x13, 0x14, 0x84, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xBB, 0xBD, 0xC0, 0xC1, 0xC6, 0xC7) + tuple(range(0x99, 0xA9)):
    _OPERAND_BYTES[_op] = 2


for _op in (0xC5,):
    _OPERAND_BYTES[_op] = 3


for _op in (0xB9, 0xBA, 0xC8, 0xC9):
    _OPERAND_BYTES[_op] = 4


for _op in (0xAA, 0xAB, 0xC4):
    _OPERAND_BYTES[_op] = -1


class FieldUses(NamedTuple):
    """What a class's methods other than <init> do with instance fields, each field as (owner class, name)."""
    written: set[tuple[str, str]]
    used_in: dict[tuple[str, str], set[str]]  # the names of the methods that read or write it
    read_in: dict[tuple[str, str], set[str]]
    called: set[tuple[str, str]]  # (owner, name) of every method the class calls, its constructors included


def _instance_field_uses(data: bytes) -> FieldUses | None:
    """`FieldUses` of one class file.

    A hull mod field written only in its constructor is set once per object (configuration such as
    RogueSynth's flavourText/rarity), not per-ship state; only writes elsewhere can leak between ships.
    None when the class file cannot be walked (the caller then keeps the declaration-only rule).
    """
    import struct

    try:
        pos = 8
        count = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        utf8, classes, name_types, fieldrefs, methodrefs = {}, {}, {}, {}, []
        index = 1
        while index < count:
            tag = data[pos]
            pos += 1
            if tag == 1:
                length = struct.unpack_from(">H", data, pos)[0]
                utf8[index] = data[pos + 2:pos + 2 + length].decode("utf-8", errors="replace")
                pos += 2 + length
            elif tag in (3, 4):
                pos += 4
            elif tag in (5, 6):
                pos += 8
                index += 1
            elif tag in (7, 8, 16, 19, 20):
                if tag == 7:
                    classes[index] = struct.unpack_from(">H", data, pos)[0]
                pos += 2
            elif tag in (9, 10, 11, 12, 17, 18):
                a, b = struct.unpack_from(">HH", data, pos)
                if tag == 9:
                    fieldrefs[index] = (a, b)
                elif tag in (10, 11):
                    methodrefs.append((a, b))
                elif tag == 12:
                    name_types[index] = (a, b)
                pos += 4
            elif tag == 15:
                pos += 3
            else:
                return None
            index += 1
        pos += 6  # access_flags, this_class, super_class
        pos += 2 + 2 * struct.unpack_from(">H", data, pos)[0]

        def skip_attributes(p: int) -> int:
            n = struct.unpack_from(">H", data, p)[0]
            p += 2
            for _ in range(n):
                p += 6 + struct.unpack_from(">I", data, p + 2)[0]
            return p

        n_fields = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        for _ in range(n_fields):
            pos = skip_attributes(pos + 6)
        n_methods = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        written: set[tuple[str, str]] = set()
        methods: dict[tuple[str, str], set[str]] = {}
        read: dict[tuple[str, str], set[str]] = {}
        for _ in range(n_methods):
            name = utf8.get(struct.unpack_from(">H", data, pos + 2)[0], "")
            pos += 6
            n_attrs = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            for _ in range(n_attrs):
                attr_name = utf8.get(struct.unpack_from(">H", data, pos)[0], "")
                attr_len = struct.unpack_from(">I", data, pos + 2)[0]
                body = pos + 6
                if attr_name == "Code" and name != "<init>":
                    code_len = struct.unpack_from(">I", data, body + 4)[0]
                    start = body + 8
                    i = 0
                    while i < code_len:
                        op = data[start + i]
                        if op in (0xB4, 0xB5):  # getfield, putfield
                            ref = fieldrefs.get(struct.unpack_from(">H", data, start + i + 1)[0])
                            if ref and ref[1] in name_types:
                                field = (utf8.get(classes.get(ref[0], -1), ""), utf8.get(name_types[ref[1]][0], ""))
                                methods.setdefault(field, set()).add(name)
                                if op == 0xB5:
                                    written.add(field)
                                else:
                                    read.setdefault(field, set()).add(name)
                        size = _OPERAND_BYTES[op]
                        if size >= 0:
                            i += 1 + size
                        elif op == 0xC4:  # wide
                            i += 6 if data[start + i + 1] == 0x84 else 4
                        else:
                            pad = (4 - ((i + 1) % 4)) % 4
                            j = i + 1 + pad
                            if op == 0xAA:
                                low, high = struct.unpack_from(">ii", data, start + j + 4)
                                i = j + 12 + 4 * (high - low + 1)
                            else:
                                pairs = struct.unpack_from(">i", data, start + j + 4)[0]
                                i = j + 8 + 8 * pairs
                pos = body + attr_len
        called = {(utf8.get(classes.get(owner, -1), ""), utf8.get(name_types[member][0], "")) for owner, member in methodrefs if member in name_types}
        return FieldUses(written, methods, read, called)
    except (IndexError, struct.error):
        return None


NON_MOD_JAR_DIRS = {"build", "out", "tmp", "target"}


def declared_mod_jars(root: Path) -> list[Path] | None:
    """The jars of the mod at `root` that the game loads: those mod_info.json's "jars" array names and that exist, so none
    without that array (javap of RC10 `ModManager.loadModSpec`: `optJSONArray("jars")` and nothing else, 2026-12-28; RC8-99).
    None when mod_info.json cannot be read: then nothing is known."""
    from ..mod_files import jar_files, read_mod_info

    info = read_mod_info(root)
    if info is None:
        return None
    return sorted(set(jar_files(root, info)))


def game_loaded_jars(root: Path) -> list[Path]:
    """`declared_mod_jars`, or every jar of the folder when mod_info.json cannot be read. For the question what the game can
    find in a jar (a class that shadows a loose script, a class the mod provides)."""
    declared = declared_mod_jars(root)
    return _loaded_mod_jars(root) if declared is None else declared


def _loaded_mod_jars(root: Path) -> list[Path]:
    """The jars the checks read: the ones the game loads, else (none is listed) every jar outside build-output dirs, so a mod
    whose jar is not listed still gets the findings about it. What the game loads is `game_loaded_jars` (106.3).

    Bytecode checks must not read compile-classpath caches (e.g. build/cp/ holding vanilla's own jar), unloaded
    legacy jars, or backups; those produced thousands of false findings on real revival working copies.
    """
    declared = declared_mod_jars(root)
    if declared:
        return declared
    return sorted(
        jar for jar in root.rglob("*.jar")
        if not NON_MOD_JAR_DIRS.intersection(part.lower() for part in jar.relative_to(root).parts[:-1])
    )


def _iter_jar_class_files(root: Path):
    """Yield (jar_path, member_name, class_bytes) for readable .class members of the jars the checks read (`_loaded_mod_jars`)."""
    yield from iter_class_files_in_jars(_loaded_mod_jars(root))


def _java_name(name: str) -> str:
    """An entry's name as Java reads it: always UTF-8, where Python takes an entry without the UTF-8 flag for cp437 (106.3)."""
    try:
        return name.encode("cp437").decode("utf-8")
    except UnicodeError:
        return name


def iter_class_files_in_jars(jars, unreadable: list[str] | None = None, max_entries: int = MAX_JAR_ENTRIES, *,
                             skipped_entries: list[str] | None = None, java_names: bool = False):
    """Yield (jar_path, member_name, class_bytes) for readable .class members of the given jars.

    The one jar-walking loop behind `mod_jar_class_names` and `verify-shadow` (ROADMAP P14 item 26).
    A jar that cannot be opened or exceeds MAX_JAR_ENTRIES is skipped; pass `unreadable` to learn
    which, so a "not shadowed" answer can say what it did not look inside. A single class entry that
    cannot be read (over MAX_CLASS_BYTES, a bad CRC, a compression Python lacks such as Deflate64, an
    encrypted entry) is skipped and the rest of its jar is still read; pass `skipped_entries` to learn
    which (ROADMAP-3 93.33; the last two raised past this loop until the 94.G3 slice 2a review). Whole jars
    and single entries are kept apart, because `verify-shadow` counts the jars it checked from `unreadable`.
    `java_names`: leave out an entry written with a backslash, which Java never finds (106.3).
    """
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as archive:
                entries = archive.infolist()
                if len(entries) > max_entries:
                    if unreadable is not None:
                        unreadable.append(f"{jar}: more than {max_entries} entries")
                    continue
                for item in entries:
                    if not item.filename.endswith(".class") or java_names and "\\" in item.orig_filename:
                        continue
                    name = item.filename if item.flag_bits & 0x800 or item.filename.isascii() else _java_name(item.filename)
                    member = PurePosixPath(name.replace("\\", "/"))
                    if member.is_absolute() or ".." in member.parts:
                        continue
                    try:
                        data = read_limited(archive, item, MAX_CLASS_BYTES)
                    except ENTRY_ERRORS as exc:
                        if skipped_entries is not None:
                            skipped_entries.append(f"{jar}!{item.filename}: {exc}")
                        continue
                    yield jar, name.replace("\\", "/"), data
        # ValueError: a name flagged UTF-8 that is not makes ZipFile() raise UnicodeDecodeError (94.G5 slice 3 review)
        except (OSError, zipfile.BadZipFile, ValueError) as exc:
            if unreadable is not None:
                unreadable.append(f"{jar}: {exc}")
            continue

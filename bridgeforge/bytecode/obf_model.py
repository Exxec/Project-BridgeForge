"""Name-blind models of the game's obfuscated classes, for `obf-relink` (ROADMAP-3 item 100.2, 2026-12-17).

0.98.5a-RC10 re-obfuscated the game's internals: 1354 classes of starfarer_obf.jar were renamed, and members were renamed
inside classes that kept their names (`SpecStore.super(Class, String)` became `o00000`). A mod that calls an internal can only
be relinked by recognising the same class and member under its new name. This module reads each class once into a model that
keeps what a renaming cannot change: access flags, the shape of every descriptor, string constants, calls to
classes outside the obfuscated jars (JDK, API) and the opcode sequence of each method. Names of obfuscated classes are kept
apart (`obf_refs`, in order), so `obf_match` can substitute the classes it has matched and refine.

Reads the constant pool with `atlas_classfile._read_pool` (no second parser) and jars with
`scan_classfile.iter_class_files_in_jars` (bounded reads through `zipsafe`).
"""
from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..atlas.atlas_classfile import ClassFormatError, _instruction_length, _read_pool
from ..linkage import _class_names
from ..scan.scan_classfile import iter_class_files_in_jars

OBF_JARS = ("starfarer_obf.jar", "fs.common_obf.jar", "fs.sound_obf.jar")
MAX_CORE_ENTRIES = 100_000  # RC10's starfarer_obf.jar has about 3,000 classes
_CLASS_IN_DESCRIPTOR = re.compile(r"L([^;<>]+);")
_LDC = (0x12, 0x13, 0x14)
_MEMBER_OPS = range(0xb2, 0xba)  # getstatic .. invokeinterface
_TYPE_OPS = (0xbb, 0xbd, 0xc0, 0xc1, 0xc5)  # new, anewarray, checkcast, instanceof, multianewarray
_NUMBERS = frozenset({3, 4, 5, 6})  # Integer, Float, Long, Double constants
HOLE = "#"  # an obfuscated class not (yet) matched


@dataclass(frozen=True)
class MemberModel:
    access: int
    name: str
    descriptor: str
    shape: str  # hash of the code with obfuscated names taken out ("" for a field or a method without code)
    obf_refs: tuple[str, ...]  # the obfuscated class names the code names, in order
    size: int  # instructions
    fixed_refs: frozenset[str]  # calls and field accesses on classes outside the obfuscated jars, and constants


@dataclass(frozen=True)
class ClassModel:
    name: str
    access: int
    super_name: str
    interfaces: tuple[str, ...]
    fields: tuple[MemberModel, ...]
    methods: tuple[MemberModel, ...]
    strings: frozenset[str]


def descriptor_classes(descriptor: str) -> list[str]:
    return _CLASS_IN_DESCRIPTOR.findall(descriptor)


def map_descriptor(descriptor: str, rename) -> str:
    """`descriptor` with each class name replaced by `rename(name)`."""
    return _CLASS_IN_DESCRIPTOR.sub(lambda m: f"L{rename(m.group(1))};", descriptor)


def _element(name: str) -> str:
    """`[[Lx/Y;` -> `x/Y`; a class name stays itself."""
    stripped = name.lstrip("[")
    return stripped[1:-1] if stripped != name and stripped.startswith("L") else stripped


class _CodeReader:
    """Tokens of one Code attribute: obfuscated names leave a hole and are listed apart in order."""

    def __init__(self, pool, obf: frozenset[str]) -> None:
        self.pool, self.obf = pool, obf
        self.tokens: list[str] = []
        self.refs: list[str] = []
        self.fixed: set[str] = set()

    def _type(self, name: str) -> str:
        element = _element(name)
        if element in self.obf:
            self.refs.append(element)
            return name.replace(element, HOLE)
        return name

    def _descriptor(self, descriptor: str) -> str:
        return map_descriptor(descriptor, self._type)

    def constant(self, index: int) -> str:
        entry = self.pool.entries.get(index)
        if entry is None:
            return "?"
        tag, a, _b = entry
        if tag == 8:
            self.fixed.add("s:" + self.pool.text(a))
            return "s:" + self.pool.text(a)
        if tag == 7:
            return "c:" + self._type(self.pool.text(a))
        return f"n{tag}" if tag in _NUMBERS else f"k{tag}"  # the value is not compared

    def member(self, op: int, index: int) -> str:
        entry = self.pool.entries.get(index)
        if entry is None or entry[0] not in (9, 10, 11):
            return f"{op}:?"
        owner, name, descriptor = self.pool.member(index)
        if _element(owner) in self.obf:
            return f"{op}:{self._type(owner)}.{self._descriptor(descriptor)}"
        text = f"{op}:{owner}.{name}{self._descriptor(descriptor)}"
        self.fixed.add(text)
        return text

    def read(self, code: bytes) -> None:
        pc = 0
        while pc < len(code):
            op = code[pc]
            if op in _LDC:
                index = code[pc + 1] if op == 0x12 else struct.unpack_from(">H", code, pc + 1)[0]
                self.tokens.append(f"{op}:{self.constant(index)}")
            elif op in _MEMBER_OPS:
                self.tokens.append(self.member(op, struct.unpack_from(">H", code, pc + 1)[0]))
            elif op in _TYPE_OPS:
                self.tokens.append(f"{op}:{self._type(self.pool.class_name(struct.unpack_from('>H', code, pc + 1)[0]))}")
            elif op == 0xba:  # invokedynamic: the name and descriptor of its call site
                entry = self.pool.entries.get(struct.unpack_from(">H", code, pc + 1)[0])
                nat = self.pool.entries.get(entry[2]) if entry else None
                self.tokens.append(f"{op}:{self.pool.text(nat[1])}{self._descriptor(self.pool.text(nat[2]))}" if nat else f"{op}:?")
            elif op in (0x10, 0x11):  # bipush, sipush
                self.tokens.append(f"{op}:{code[pc + 1:pc + 1 + (op - 0x0f)].hex()}")
            else:
                self.tokens.append(str(op))
            pc += _instruction_length(code, pc)


def parse_model(data: bytes, obf: frozenset[str]) -> ClassModel:
    """A name-blind model of one class file. Raises ClassFormatError on a malformed class."""
    try:
        return _parse_model(data, obf)
    except (struct.error, IndexError, KeyError) as exc:
        raise ClassFormatError(str(exc)) from exc


def _parse_model(data: bytes, obf: frozenset[str]) -> ClassModel:
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ClassFormatError("not a class file")
    pool, pos = _read_pool(data)
    access, this_index, super_index, interface_count = struct.unpack_from(">HHHH", data, pos)
    pos += 8
    interfaces = tuple(pool.class_name(struct.unpack_from(">H", data, pos + 2 * k)[0]) for k in range(interface_count))
    pos += 2 * interface_count
    tables: list[list[MemberModel]] = [[], []]
    for table in tables:
        count = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        for _ in range(count):
            flags, name_index, descriptor_index, attributes = struct.unpack_from(">HHHH", data, pos)
            pos += 8
            reader = None
            for _ in range(attributes):
                attribute, length = pool.text(struct.unpack_from(">H", data, pos)[0]), struct.unpack_from(">I", data, pos + 2)[0]
                if table is tables[1] and attribute == "Code":
                    code_length = struct.unpack_from(">I", data, pos + 10)[0]
                    reader = _CodeReader(pool, obf)
                    reader.read(data[pos + 14:pos + 14 + code_length])
                pos += 6 + length
            shape = hashlib.sha1("\n".join(reader.tokens).encode("utf-8", "replace")).hexdigest()[:16] if reader else ""
            table.append(MemberModel(flags, pool.text(name_index), pool.text(descriptor_index), shape,
                                     tuple(reader.refs) if reader else (), len(reader.tokens) if reader else 0,
                                     frozenset(reader.fixed) if reader else frozenset()))
    strings = frozenset(pool.text(a) for tag, a, _b in pool.entries.values() if tag == 8)
    return ClassModel(pool.class_name(this_index), access, pool.class_name(super_index), interfaces, tuple(tables[0]),
                      tuple(tables[1]), strings)


def _obf_names(core: Path) -> dict[str, str]:
    """{class name: jar} for every class entry of the core's obfuscated jars (entry names, no class is parsed)."""
    names: dict[str, str] = {}
    for jar in OBF_JARS:
        for name in sorted(_class_names(core / jar)) if (core / jar).is_file() else ():
            names.setdefault(name, jar)
    return names


@lru_cache(maxsize=2)
def _load_core_cached(core: str, _stamp: tuple) -> tuple[dict[str, ClassModel], frozenset[str], tuple[str, ...]]:
    root = Path(core)
    owners = _obf_names(root)
    obf = frozenset(owners)
    models: dict[str, ClassModel] = {}
    skipped: list[str] = []
    jars = [root / jar for jar in OBF_JARS if (root / jar).is_file()]
    for jar, entry, data in iter_class_files_in_jars(jars, skipped, max_entries=MAX_CORE_ENTRIES, skipped_entries=skipped):
        if owners.get(entry[:-6]) != jar.name:
            continue
        try:
            model = parse_model(data, obf)
        except ClassFormatError:
            model = None
        if model is None or model.name != entry[:-6]:
            skipped.append(entry)
            continue
        models[model.name] = model
    return models, obf, tuple(skipped)


def load_core(core: Path) -> tuple[dict[str, ClassModel], frozenset[str], tuple[str, ...]]:
    """(models by class name, the obfuscated class names, entries that could not be read) for one core's obfuscated jars.
    Cached per process by the jars' size and time stamps: a relink of several mods reads each core once."""
    root = Path(core).expanduser().resolve()
    stamp = tuple((jar, (root / jar).stat().st_size, (root / jar).stat().st_mtime_ns) for jar in OBF_JARS if (root / jar).is_file())
    if not stamp:
        raise FileNotFoundError(f"{root} holds none of {', '.join(OBF_JARS)}: not a starsector-core folder")
    return _load_core_cached(str(root), stamp)

"""Constant-pool rewrite of one class file for `obf-relink` (ROADMAP-3 item 100.2, 2026-12-17).

Only symbolic names change; no instruction, offset or attribute length does, so the code, the stack maps and the line
tables stay byte for byte. What is rewritten:

- Class entries naming a renamed class (and array descriptors of one);
- each Fieldref/Methodref/InterfaceMethodref the plan renames, through a NameAndType of its own when the old one is shared
  with a reference that keeps its name;
- every other NameAndType and MethodType descriptor naming a renamed class;
- the name and descriptor of the class's own fields and methods (a method overriding a renamed game method takes the new
  name), and the Signature, LocalVariableTable and LocalVariableTypeTable attributes.

New text goes into Utf8 entries appended to the pool (or an existing entry with that text); no Utf8 is edited while
anything still reads it. A Utf8 left unread afterwards is given its new text, so the old names leave the class, but only
when every attribute of the class is one whose Utf8 uses this module knows (`_KNOWN_ATTRIBUTES`). String constants are never
changed: a reflective lookup by an old name is reported by the planner, not rewritten.
"""
from __future__ import annotations

import re
import struct
from typing import Any
from dataclasses import dataclass, field

from ..atlas.atlas_classfile import ClassFormatError, _read_pool

_INDEXED = frozenset({7, 8, 9, 10, 11, 12, 16, 17, 18, 19, 20})  # entries whose payload is one or two pool indices
# A class name inside a descriptor or a generic signature; names the plan does not know stay as they are.
_SIGNATURE_CLASS = re.compile(r"L([^;<>.\[]+)(?=[;<.])")
_NO_UTF8 = frozenset({"LineNumberTable", "StackMapTable", "Exceptions", "EnclosingMethod", "ConstantValue", "Deprecated",
                      "Synthetic", "BootstrapMethods", "NestHost", "NestMembers", "PermittedSubclasses",
                      "SourceDebugExtension"})
_KNOWN_ATTRIBUTES = _NO_UTF8 | {"Code", "Signature", "SourceFile", "LocalVariableTable", "LocalVariableTypeTable",
                                "InnerClasses", "MethodParameters", "RuntimeVisibleAnnotations",
                                "RuntimeInvisibleAnnotations", "RuntimeVisibleParameterAnnotations",
                                "RuntimeInvisibleParameterAnnotations", "AnnotationDefault"}
MAX_POOL = 65535


@dataclass
class Plan:
    """What to rename in one class. `classes`: old internal name -> new. `refs`: (kind, owner, name, descriptor) as the
    class names them -> new member name (the owner and descriptor follow `classes`). `declared`: (name, descriptor) of
    one of the class's own methods -> new name (an override of a renamed game method)."""
    classes: dict[str, str]
    refs: dict[tuple[str, str, str, str], str] = field(default_factory=dict)
    declared: dict[tuple[str, str], str] = field(default_factory=dict)
    # (name, descriptor) of an invokedynamic call site -> new name: a lambda whose functional interface is a renamed
    # internal names the interface's method, which LambdaMetafactory looks up by that name.
    dynamic: dict[tuple[str, str], str] = field(default_factory=dict)

    def class_name(self, name: str) -> str:
        if name.startswith("["):
            return self.descriptor(name)
        return self.classes.get(name, name)

    def descriptor(self, text: str) -> str:
        return _SIGNATURE_CLASS.sub(lambda m: "L" + self.classes.get(m.group(1), m.group(1)), text)


class _Pool:
    """A mutable copy of a class's constant pool, read by `atlas_classfile._read_pool` (raw bytes kept, so it re-encodes
    exactly). Utf8 text is decoded with surrogateescape: Java's modified UTF-8 round-trips byte for byte."""

    def __init__(self, data: bytes) -> None:
        pool, self.end = _read_pool(data)
        self.entries: list[Any] = [None]  # [tag, a, b], [1, text] or [tag, raw]; the slot after a Long/Double is None
        for index in range(1, pool.count):
            if index in pool.utf8:
                self.entries.append([1, pool.raw[index].decode("utf-8", "surrogateescape")])
            elif index not in pool.entries:
                self.entries.append(None)
            elif pool.entries[index][0] in (17, 18):  # the reader keeps no indices for (Invoke)Dynamic: read them here
                self.entries.append([pool.entries[index][0], *struct.unpack(">HH", pool.raw[index])])
            elif pool.entries[index][0] in _INDEXED:
                self.entries.append(list(pool.entries[index]))
            else:
                self.entries.append([pool.entries[index][0], pool.raw[index]])
        self._by_text = {e[1]: i for i, e in enumerate(self.entries) if e and e[0] == 1}

    def text(self, index: int) -> str:
        entry = self.entries[index]
        if not entry or entry[0] != 1:
            raise ClassFormatError(f"pool entry {index} is not Utf8")
        return entry[1]

    def utf8(self, text: str) -> int:
        if text not in self._by_text:
            self.entries.append([1, text])
            self._by_text[text] = len(self.entries) - 1
        return self._by_text[text]

    def add(self, entry: list) -> int:
        self.entries.append(entry)
        return len(self.entries) - 1

    def encode(self) -> bytes:
        if len(self.entries) > MAX_POOL:
            raise ClassFormatError("the rewritten constant pool would exceed 65535 entries")
        out = bytearray(struct.pack(">H", len(self.entries)))
        for entry in self.entries:
            if entry is None:
                continue
            tag = entry[0]
            if tag == 1:
                raw = entry[1].encode("utf-8", "surrogateescape")
                out += struct.pack(">BH", 1, len(raw)) + raw
            elif tag in (7, 8, 16, 19, 20):
                out += struct.pack(">BH", tag, entry[1])
            elif tag in (9, 10, 11, 12, 17, 18):
                out += struct.pack(">BHH", tag, entry[1], entry[2])
            else:
                out += bytes([tag]) + entry[1]
        return bytes(out)


class _Body:
    """The class after the pool: walks members and attributes, collecting where each Utf8 index is read."""

    def __init__(self, data: bytes, start: int, pool: _Pool) -> None:
        self.data, self.pool = bytearray(data[start:]), pool
        self.slots: list[tuple[int, str]] = []  # (offset of a u2 Utf8 index, role) that this module may repoint
        self.kept: set[int] = set()  # Utf8 indices read where this module never rewrites (strings, annotations, names)
        self.unknown_attribute = False
        self.nat_reads: set[int] = set()  # NameAndType entries an EnclosingMethod attribute names
        self.bootstraps: list[tuple[int, tuple[int, ...]]] = []  # (method handle index, argument indices) per bootstrap method
        self.members: list[tuple[str, int, int]] = []  # (kind, offset of name index, offset of descriptor index)

    def u2(self, pos: int) -> int:
        return struct.unpack_from(">H", self.data, pos)[0]

    def walk(self) -> None:
        pos = 6
        pos += 2 + 2 * self.u2(pos)
        for kind in ("field", "method"):
            count, pos = self.u2(pos), pos + 2
            for _ in range(count):
                self.members.append((kind, pos + 2, pos + 4))
                pos = self._attributes(pos + 6)
        self._attributes(pos)

    def _attributes(self, pos: int) -> int:
        count, pos = self.u2(pos), pos + 2
        for _ in range(count):
            name_index, length = self.u2(pos), struct.unpack_from(">I", self.data, pos + 2)[0]
            self.kept.add(name_index)
            self._attribute(self.pool.text(name_index), pos + 6, length)
            pos += 6 + length
        return pos

    def _attribute(self, name: str, body: int, length: int) -> None:
        if name == "Signature":
            self.slots.append((body, "signature"))
        elif name == "EnclosingMethod":
            self.nat_reads.add(self.u2(body + 2))
        elif name == "BootstrapMethods":
            pos = body + 2
            for _ in range(self.u2(body)):
                count = self.u2(pos + 2)
                self.bootstraps.append((self.u2(pos), tuple(self.u2(pos + 4 + 2 * k) for k in range(count))))
                pos += 4 + 2 * count
        elif name == "SourceFile":
            self.kept.add(self.u2(body))
        elif name == "Code":
            code_length = struct.unpack_from(">I", self.data, body + 4)[0]
            pos = body + 8 + code_length
            pos += 2 + 8 * self.u2(pos)
            self._attributes(pos)
        elif name in ("LocalVariableTable", "LocalVariableTypeTable"):
            for k in range(self.u2(body)):
                entry = body + 2 + 10 * k
                self.kept.add(self.u2(entry + 4))
                self.slots.append((entry + 6, "descriptor" if name == "LocalVariableTable" else "signature"))
        elif name == "InnerClasses":
            for k in range(self.u2(body)):
                self.kept.add(self.u2(body + 2 + 8 * k + 4))
        elif name == "MethodParameters":
            for k in range(self.data[body]):
                self.kept.add(self.u2(body + 1 + 4 * k))
        elif name in ("RuntimeVisibleAnnotations", "RuntimeInvisibleAnnotations"):
            self._annotations(body + 2, self.u2(body))
        elif name in ("RuntimeVisibleParameterAnnotations", "RuntimeInvisibleParameterAnnotations"):
            pos = body + 1
            for _ in range(self.data[body]):
                pos = self._annotations(pos + 2, self.u2(pos))
        elif name == "AnnotationDefault":
            self._element_value(body)
        elif name not in _NO_UTF8:
            self.unknown_attribute = True

    def _annotations(self, pos: int, count: int) -> int:
        for _ in range(count):
            self.kept.add(self.u2(pos))
            pairs, pos = self.u2(pos + 2), pos + 4
            for _ in range(pairs):
                self.kept.add(self.u2(pos))
                pos = self._element_value(pos + 2)
        return pos

    def _element_value(self, pos: int) -> int:
        tag = chr(self.data[pos])
        if tag == "e":
            self.kept.update((self.u2(pos + 1), self.u2(pos + 3)))
            return pos + 5
        if tag == "@":
            return self._annotations(pos + 1, 1)
        if tag == "[":
            count, pos = self.u2(pos + 1), pos + 3
            for _ in range(count):
                pos = self._element_value(pos)
            return pos
        self.kept.add(self.u2(pos + 1))  # a constant (its Utf8 for 's' and 'c') or a pool constant
        return pos + 3


class _Rewrite:
    """One pass over a parsed class. Every name is mapped exactly once, from its original text: re-obfuscation renames in
    chains (X -> Y while Y -> Z), so mapping an already mapped name again would be wrong."""

    def __init__(self, pool: _Pool, body: _Body, plan: Plan) -> None:
        self.pool, self.body, self.plan = pool, body, plan
        self.original = len(pool.entries)
        self.replaced: dict[int, set[str]] = {}  # original Utf8 index -> the texts that took its place somewhere

    def repoint(self, index: int, text: str) -> int:
        if self.pool.text(index) == text:
            return index
        self.replaced.setdefault(index, set()).add(text)
        return self.pool.utf8(text)

    def refs(self) -> None:
        pool, plan = self.pool, self.plan
        for entry in pool.entries[:self.original]:
            if not entry or entry[0] not in (9, 10, 11):
                continue
            owner = pool.text(pool.entries[entry[1]][1])
            nat = pool.entries[entry[2]]
            name, descriptor = pool.text(nat[1]), pool.text(nat[2])
            new_name = plan.refs.get(("field" if entry[0] == 9 else "method", owner, name, descriptor), name)
            if new_name != name:
                entry[2] = pool.add([12, self.repoint(nat[1], new_name), self.repoint(nat[2], plan.descriptor(descriptor))])
        for entry in pool.entries[:self.original]:
            if entry and entry[0] in (17, 18):
                nat = pool.entries[entry[2]]
                name, descriptor = pool.text(nat[1]), pool.text(nat[2])
                new_name = plan.dynamic.get((name, descriptor), name)
                if new_name != name:
                    entry[2] = pool.add([12, self.repoint(nat[1], new_name), self.repoint(nat[2], plan.descriptor(descriptor))])
        for entry in pool.entries[:self.original]:
            if entry and entry[0] == 12:
                entry[2] = self.repoint(entry[2], plan.descriptor(pool.text(entry[2])))
            elif entry and entry[0] == 7:
                entry[1] = self.repoint(entry[1], plan.class_name(pool.text(entry[1])))
            elif entry and entry[0] == 16:
                entry[1] = self.repoint(entry[1], plan.descriptor(pool.text(entry[1])))

    def members(self) -> None:
        body, pool, plan = self.body, self.pool, self.plan
        for kind, name_at, descriptor_at in body.members:
            name, descriptor = pool.text(body.u2(name_at)), pool.text(body.u2(descriptor_at))
            new_name = plan.declared.get((name, descriptor), name) if kind == "method" else name
            struct.pack_into(">H", body.data, name_at, self.repoint(body.u2(name_at), new_name))
            struct.pack_into(">H", body.data, descriptor_at, self.repoint(body.u2(descriptor_at), plan.descriptor(descriptor)))
        for at, _role in body.slots:
            struct.pack_into(">H", body.data, at, self.repoint(body.u2(at), plan.descriptor(pool.text(body.u2(at)))))

    def drop_unread(self) -> None:
        """Give each original Utf8 nothing reads any more its one replacement text, so the old name leaves the class."""
        if self.body.unknown_attribute:
            return
        read = set(self.body.kept)
        nats = set(self.body.nat_reads) | {e[2] for e in self.pool.entries if e and e[0] in (9, 10, 11, 17, 18)}
        for index, entry in enumerate(self.pool.entries):
            if entry and entry[0] in (7, 8, 16, 19, 20):
                read.add(entry[1])
            elif entry and entry[0] == 12 and index in nats:  # a NameAndType no reference uses any more reads nothing
                read.update(entry[1:3])
        for _kind, name_at, descriptor_at in self.body.members:
            read.update((self.body.u2(name_at), self.body.u2(descriptor_at)))
        read.update(self.body.u2(at) for at, _ in self.body.slots)
        for index, texts in self.replaced.items():
            if index not in read and len(texts) == 1:
                self.pool.entries[index][1] = next(iter(texts))


def rewrite_class_bytes(data: bytes, plan: Plan) -> bytes:
    """The class with the plan's renames; `data` itself is never changed. Raises ClassFormatError on a class it cannot read."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ClassFormatError("not a class file")
    try:
        pool = _Pool(data)
        body = _Body(data, pool.end, pool)
        body.walk()
        rewrite = _Rewrite(pool, body, plan)
        rewrite.refs()
        rewrite.members()
        rewrite.drop_unread()
        return data[:8] + pool.encode() + bytes(body.data)
    except (struct.error, IndexError, KeyError, TypeError) as exc:
        raise ClassFormatError(str(exc)) from exc


@dataclass(frozen=True)
class ClassUse:
    """What one mod class names, as `describe` reads it: the input of the relink plan."""
    name: str
    access: int
    super_name: str
    interfaces: tuple[str, ...]
    methods: tuple[tuple[int, str, str], ...]  # (access, name, descriptor) of its own methods
    fields: tuple[tuple[int, str, str], ...]  # ... and of its own fields
    refs: frozenset[tuple[str, str, str, str]]  # (kind, owner, name, descriptor)
    classes: frozenset[str]  # every class name in a Class entry, descriptor or signature (array elements unwrapped)
    strings: frozenset[str]
    # per invokedynamic site: (bootstrap owner, bootstrap name, site name, site descriptor, MethodType arguments)
    dynamic: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = ()


def describe(data: bytes) -> ClassUse:
    """Read one class for planning. Raises ClassFormatError on a class it cannot read."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ClassFormatError("not a class file")
    try:
        pool = _Pool(data)
        body = _Body(data, pool.end, pool)
        body.walk()
        texts: list[str] = []
        names: set[str] = set()
        refs: set[tuple[str, str, str, str]] = set()
        for entry in pool.entries:
            if entry and entry[0] == 7:
                name = pool.text(entry[1])
                (texts.append(name) if name.startswith("[") else names.add(name))
            elif entry and entry[0] in (9, 10, 11):
                nat = pool.entries[entry[2]]
                refs.add(("field" if entry[0] == 9 else "method", pool.text(pool.entries[entry[1]][1]), pool.text(nat[1]), pool.text(nat[2])))
            elif entry and entry[0] == 12:
                texts.append(pool.text(entry[2]))
            elif entry and entry[0] == 16:
                texts.append(pool.text(entry[1]))
        own: dict[str, list[tuple[int, str, str]]] = {"field": [], "method": []}
        for kind, name_at, descriptor_at in body.members:
            texts.append(pool.text(body.u2(descriptor_at)))
            own[kind].append((body.u2(name_at - 2), pool.text(body.u2(name_at)), pool.text(body.u2(descriptor_at))))
        texts += [pool.text(body.u2(at)) for at, _ in body.slots]
        for text in texts:
            names.update(_SIGNATURE_CLASS.findall(text))
        access, this_index, super_index, count = struct.unpack_from(">HHHH", body.data, 0)
        interfaces = tuple(pool.text(pool.entries[body.u2(8 + 2 * k)][1]) for k in range(count))
        strings = frozenset(pool.text(e[1]) for e in pool.entries if e and e[0] == 8)
        dynamic = []
        for entry in pool.entries:
            if entry and entry[0] in (17, 18) and entry[1] < len(body.bootstraps):
                handle, arguments = body.bootstraps[entry[1]]
                ref = pool.entries[struct.unpack(">H", pool.entries[handle][1][1:3])[0]]
                bsm_nat = pool.entries[ref[2]]
                nat = pool.entries[entry[2]]
                types = tuple(pool.text(pool.entries[a][1]) for a in arguments if pool.entries[a] and pool.entries[a][0] == 16)
                dynamic.append((pool.text(pool.entries[ref[1]][1]), pool.text(bsm_nat[1]), pool.text(nat[1]), pool.text(nat[2]), types))
        return ClassUse(pool.text(pool.entries[this_index][1]), access,
                        pool.text(pool.entries[super_index][1]) if super_index else "", interfaces, tuple(own["method"]),
                        tuple(own["field"]), frozenset(refs), frozenset(names), strings,
                        tuple(dynamic))
    except (struct.error, IndexError, KeyError, TypeError) as exc:
        raise ClassFormatError(str(exc)) from exc

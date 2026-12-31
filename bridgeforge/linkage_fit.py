"""Does a reference that resolves still fit the member it finds? (review 106.3 area 7, 2026-12-29)

`linkage` compares names and descriptors. Two API methods are instance methods in 0.98a-RC8 and static in 0.98.5a-RC10 (javap:
`FleetEncounterContext.getDeployCost(FleetMemberAPI)`, `PirateBaseManager.getStandardTimeFactor()`): a jar compiled on RC8 finds
them and still fails with IncompatibleClassChangeError. RC8-107 lists what the JVM refuses, each run on JDK 25 with `-noverify`:

- a static member used on an object, or an instance member used without one (also through a method handle, `x::name`);
- a private member, a package-private one (a mod's class never shares the game's class loader, so never its package), and a
  protected one used by a class that is not its subclass;
- a method called through an interface that is now a class, or the other way round;
- a write to a field that is final, a `new` of a class that is abstract or an interface, any use of a class open only to its own
  package;
- a superclass that is final or an interface, an interface that is a class, and an override of a final method: the mod's class does
  not load at all.

Not reported: an object method that hides one the game made static (no error: the game just never calls it), and a package-private
class named only in a `catch`. The class's code is read only for a reference whose three instruction bytes occur in the class at all.
"""
from __future__ import annotations

import struct
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .linkage import ClassInfo

Ref = tuple[str, str, str, str]  # (kind, owner, name, descriptor)
ACC_PUBLIC, ACC_FINAL, ACC_INTERFACE, ACC_ABSTRACT, ACC_ENUM = 0x0001, 0x0010, 0x0200, 0x0400, 0x4000
METHODREF, INTERFACE_METHODREF = 10, 11
_STATIC_OPS = {"method": (0xB8,), "field": (0xB2, 0xB3)}  # invokestatic; getstatic, putstatic
_OBJECT_OPS = {"method": (0xB6, 0xB7, 0xB9), "field": (0xB4, 0xB5)}  # invokevirtual, special, interface; getfield, putfield
_WRITE_OPS = (0xB3, 0xB5)
_NEW = 0xBB
_LDC = 0x12  # its pool index is one byte, not two
_CLASS_OPS = (_NEW, 0xBD, 0xC0, 0xC1, 0x13, _LDC, 0xC5)  # new, anewarray, checkcast, instanceof, a class literal (ldc_w, ldc), multianewarray
_PACKAGE_CLASS = "a class open only to its own package in the game"
# A method handle's kind (JVMS 4.4.8) as the instruction it stands for.
_HANDLE_OPS = {1: 0xB4, 2: 0xB2, 3: 0xB5, 4: 0xB3, 5: 0xB6, 6: 0xB8, 7: 0xB7, 8: 0xB7, 9: 0xB9}


def class_closed(before: int, after: int) -> bool:
    """Whether a class's new access flags break a use the old ones allowed: no longer public, now final or abstract, or a class that
    became an interface or the reverse. An enum's final and abstract follow its constants' bodies and no mod extends one."""
    if not before & ACC_PUBLIC:
        return False
    gained = after & ~before
    plain = not after & (ACC_INTERFACE | ACC_ENUM)
    return not after & ACC_PUBLIC or bool((before ^ after) & ACC_INTERFACE) or (plain and bool(gained & (ACC_FINAL | ACC_ABSTRACT)))


def _members(info: ClassInfo, kind: str) -> set[tuple[str, str]]:
    return info.fields if kind == "field" else info.methods


def declaring(world: Mapping[str, ClassInfo], ref: Ref) -> tuple[str, ClassInfo] | None:
    """The class the JVM takes the member from: the superclasses first, then the interfaces (an interface's field comes before
    the superclass's, which no game class relies on). None when it is not there, or a class on the way up is not known."""
    kind, owner, name, descriptor = ref
    current: str | None = owner
    interfaces: list[str] = []
    seen: set[str] = set()
    while current and current not in seen:
        seen.add(current)
        info = world.get(current)
        if info is None:
            return None
        if (name, descriptor) in _members(info, kind):
            return current, info
        if name == "<init>":
            return None  # not inherited
        interfaces += info.interfaces
        current = info.super_name
    while interfaces:
        interface = interfaces.pop(0)
        info = world.get(interface)
        if interface in seen or info is None:
            continue
        seen.add(interface)
        if (name, descriptor) in _members(info, kind):
            return interface, info
        interfaces += info.interfaces
    return None


def _is_subclass(world: Mapping[str, ClassInfo], info: ClassInfo, wanted: str) -> bool | None:
    """Whether the class extends `wanted`; None when its line of superclasses leaves what is known."""
    current, seen = info.super_name, {info.name}
    while current and current not in seen:
        if current == wanted:
            return True
        seen.add(current)
        above = world.get(current)
        if above is None:
            return None
        current = above.super_name
    return False


def _used_opcodes(info: ClassInfo) -> dict[int, set[int]] | None:
    """{pool index: the opcodes that use it} over the class's code and its method handles; None when the code cannot be read."""
    from .atlas.atlas_classfile import ClassFormatError, instructions, iter_method_code

    used: dict[int, set[int]] = {}
    for kind, index in info.handles:
        if kind in _HANDLE_OPS:
            used.setdefault(index, set()).add(_HANDLE_OPS[kind])
    try:
        for _owner, _name, code, _pool, _slots in iter_method_code(info.data or b""):
            for pc, op, operand in instructions(code):
                if operand is not None and 0xB2 <= op <= 0xB9:
                    used.setdefault(operand, set()).add(op)
                elif op == _LDC and operand is not None:
                    used.setdefault(operand, set()).add(op)
                elif op in _CLASS_OPS:
                    used.setdefault(struct.unpack_from(">H", code, pc + 1)[0], set()).add(op)
    except (ClassFormatError, IndexError, ValueError, struct.error):  # None tells the caller that nothing is known of this code
        return None
    return used


class Fit:
    """The references of one mod class against the members they find. The class's code is read at most once."""

    def __init__(self, world: Mapping[str, ClassInfo], core: Mapping[str, ClassInfo], info: ClassInfo) -> None:
        self.world, self.core, self.info = world, core, info
        self._opcodes: dict[int, set[int]] | None = None
        self._read = False

    def _uses(self, ref: Ref, ops: tuple[int, ...]) -> bool:
        return self._used([index for _tag, index in self.info.pool.get(ref, [])], ops)

    def _used(self, indexes: list[int], ops: tuple[int, ...]) -> bool:
        handled = {index for _kind, index in self.info.handles}
        data = self.info.data or b""
        if not any(index in handled or (bytes((op, index)) if op == _LDC else bytes((op, index >> 8, index & 0xFF))) in data
                   for index in indexes for op in ops if op != _LDC or index < 256):
            return False
        if not self._read:
            self._opcodes, self._read = _used_opcodes(self.info), True
        return any(self._opcodes.get(index, set()) & set(ops) for index in indexes) if self._opcodes is not None else False

    def _access(self, ref: Ref, owner: str, declared: ClassInfo) -> str | None:
        member = (ref[0], ref[2], ref[3])
        if member in declared.private_members:
            return "private in the game"
        if member in declared.package_members:
            return "open only to its own package in the game"
        if member in declared.protected_members and _is_subclass(self.world, self.info, owner) is False:
            return "protected in the game, and this class does not extend it"
        return None

    def problem(self, ref: Ref) -> tuple[str, bool] | None:
        """(why the member the reference finds in the game cannot be used so, whether compiling the class again may settle it)."""
        if self._closed_class(ref[1]):
            return _PACKAGE_CLASS, False
        found = declaring(self.world, ref)
        if found is None or found[0] not in self.core:
            return None
        kind, owner = ref[0], self.world[ref[1]]
        if kind == "method" and ref[1] in self.core:
            interface = bool(owner.access & ACC_INTERFACE)
            if any(tag == (METHODREF if interface else INTERFACE_METHODREF) for tag, _index in self.info.pool.get(ref, [])):
                return ("called on a class, an interface in the game" if interface
                        else "called on an interface, a class in the game"), True
        closed = self._access(ref, *found)
        if closed:
            return closed, False
        if ref[2] == "<init>":
            return None
        static = (ref[2], ref[3]) in (found[1].static_methods if kind == "method" else found[1].static_fields)
        if self._uses(ref, (_OBJECT_OPS if static else _STATIC_OPS)[kind]):
            return ("static in the game, used on an object" if static else "not static in the game, used without an object"), True
        if kind == "field" and (kind, ref[2], ref[3]) in found[1].final_members and self._uses(ref, _WRITE_OPS):
            return "final in the game, written here", False
        return None

    def _closed_class(self, name: str) -> bool:
        return name in self.core and name != "java/lang/Object" and not self.core[name].access & ACC_PUBLIC

    def class_problems(self) -> list[tuple[Ref, str]]:
        """[((kind, owner, name, descriptor), why)] of what the class itself does with game classes that are there: `supertype` for one it
        extends or implements, `class` for one its code names, `method` for a final one it overrides."""
        found: list[tuple[Ref, str]] = []
        for name, extended in ((self.info.super_name, True), *((i, False) for i in self.info.interfaces)):
            why = self._supertype_problem(name, extended) if name else None
            if name and why:
                found.append((("supertype", name, "", ""), why))
        classes: dict[str, list[int]] = {}
        for name, indexes in self.info.pool_classes.items():  # `Shut[].class` and `new Shut[2][3]` name [Lapi/Shut; and fail as Shut does
            element = name.lstrip("[")
            classes.setdefault(element[1:-1] if element != name and element.endswith(";") else name, []).extend(indexes)
        for name, indexes in sorted(classes.items()):
            if self._closed_class(name) and self._used(indexes, _CLASS_OPS):
                found.append((("class", name, "", ""), _PACKAGE_CLASS))
            elif name in self.core and self.core[name].access & (ACC_ABSTRACT | ACC_INTERFACE) and self._used(indexes, (_NEW,)):
                found.append((("class", name, "", ""), "abstract in the game, created with new here"))
        return found + [(ref, "final in the game, overridden here") for ref in self._final_overrides()]

    def _supertype_problem(self, name: str, extended: bool) -> str | None:
        if name not in self.core or name == "java/lang/Object":
            return None
        access = self.core[name].access
        if extended and access & ACC_INTERFACE:
            return "an interface in the game, extended as a class here"
        if not extended and not access & ACC_INTERFACE:
            return "a class in the game, implemented as an interface here"
        if extended and access & ACC_FINAL:
            return "final in the game, extended here"
        return _PACKAGE_CLASS if self._closed_class(name) else None

    def _final_overrides(self) -> list[Ref]:
        info = self.info
        own = {m for m in info.methods - info.static_methods if ("method", *m) not in info.private_members and m[0] != "<init>"}
        current, seen, found = info.super_name, {info.name}, []
        while current and current not in seen and current in self.world:
            seen.add(current)
            above = self.world[current]
            if current in self.core:
                found += [("method", current, *m) for m in sorted(own - above.static_methods) if ("method", *m) in above.final_members
                          and ("method", *m) not in above.private_members | above.package_members]
            current = above.super_name
        return found

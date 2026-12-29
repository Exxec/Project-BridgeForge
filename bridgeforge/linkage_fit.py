"""Does a reference that resolves still fit the member it finds? (review 106.3 area 7, 2026-12-29)

`linkage` compares names and descriptors. Two API methods are instance methods in 0.98a-RC8 and static in 0.98.5a-RC10 (javap:
`FleetEncounterContext.getDeployCost(FleetMemberAPI)`, `PirateBaseManager.getStandardTimeFactor()`): a jar compiled on RC8 finds
them and still fails with IncompatibleClassChangeError. RC8-107 lists what the JVM refuses, each run on JDK 25 with `-noverify`:

- a static member used on an object, or an instance member used without one (also through a method handle, `x::name`);
- a private member, a package-private one (a mod's class never shares the game's class loader, so never its package), and a
  protected one used by a class that is not its subclass;
- a method called through an interface that is now a class, or the other way round.

The class's code is read only for a reference whose three instruction bytes occur in the class at all.
"""
from __future__ import annotations

import struct
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .linkage import ClassInfo

Ref = tuple[str, str, str, str]  # (kind, owner, name, descriptor)
ACC_INTERFACE = 0x0200
METHODREF, INTERFACE_METHODREF = 10, 11
_STATIC_OPS = {"method": (0xB8,), "field": (0xB2, 0xB3)}  # invokestatic; getstatic, putstatic
_OBJECT_OPS = {"method": (0xB6, 0xB7, 0xB9), "field": (0xB4, 0xB5)}  # invokevirtual, special, interface; getfield, putfield
# A method handle's kind (JVMS 4.4.8) as the instruction it stands for.
_HANDLE_OPS = {1: 0xB4, 2: 0xB2, 3: 0xB5, 4: 0xB3, 5: 0xB6, 6: 0xB8, 7: 0xB7, 8: 0xB7, 9: 0xB9}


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
            for _pc, op, operand in instructions(code):
                if operand is not None and 0xB2 <= op <= 0xB9:
                    used.setdefault(operand, set()).add(op)
    except (ClassFormatError, IndexError, ValueError, struct.error):
        return None
    return used


class Fit:
    """The references of one mod class against the members they find. The class's code is read at most once."""

    def __init__(self, world: Mapping[str, ClassInfo], core: Mapping[str, ClassInfo], info: ClassInfo) -> None:
        self.world, self.core, self.info = world, core, info
        self._opcodes: dict[int, set[int]] | None = None
        self._read = False

    def _uses(self, ref: Ref, ops: tuple[int, ...]) -> bool:
        indexes = [index for _tag, index in self.info.pool.get(ref, [])]
        handled = {index for _kind, index in self.info.handles}
        data = self.info.data or b""
        if not any(index in handled or bytes((op, index >> 8, index & 0xFF)) in data for index in indexes for op in ops):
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
        found = declaring(self.world, ref)
        if found is None or found[0] not in self.core or found[0] == "java/lang/Object":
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
        return None

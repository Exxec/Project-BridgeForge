"""Which keys of settings.json a gene's code reads (split from genome/closure.py, 106.3).

A key passed to a SettingsAPI getter as a literal or a constant is read from the code. A constant may stand in another class of the gene
(`Ids.KEY`). A call whose key cannot be read (`"dmg_" + "mult"`, a parameter, a class the gene does not hold) is said: until 106.3 such a
key was left out with no word, and the carrier ran without the setting."""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

from bridgeforge.genome.game_texts import settings_receiver, settings_variables
from bridgeforge.scan.scan_javatext import _blank_java_comments, _call_argument_count

GETTERS = ("getFloat", "getInt", "getInteger", "getBoolean", "getString", "getColor", "getJSONObject", "getJSONArray",
           "getLong", "getDouble", "getSprite")
ARRAY_GETTERS = ("getFloatFromArray", "getIntFromArray")  # (key, index)
_NOT_A_KEY = "getSprite"  # its one String may be a picture's path: one built at run time is no sign of a setting
_CALL = re.compile(r"\.\s*(" + "|".join((*ARRAY_GETTERS, *GETTERS)) + r")\s*(?=\()")
_ARGUMENT = re.compile(r"\(\s*(?:\"([^\"\\]+)\"|([A-Za-z_][\w.]*))\s*([,)])")
_CONSTANT = re.compile(r"\b(?:static\s+final|final\s+static)\s+String\s+([A-Za-z_]\w*)\s*=\s*\"([^\"\\]+)\"\s*;")
_TYPE_OR_BRACE = re.compile(r"[{}]|(?<![\w.])(?:class|interface|enum|record)\s+([A-Za-z_]\w*)([^{};]*)")
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
_IMPORT = re.compile(r"^\s*import\s+(static\s+)?([\w.]+?)(\.\*)?\s*;", re.M)
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")
_NOT_A_TYPE = frozenset({"return", "throw", "new", "else", "case", "in", "instanceof"})


@dataclass
class _Type:
    """One class: its name in full, its String constants and the types it extends or implements."""

    name: str
    constants: dict[str, str] = field(default_factory=dict)
    parents: list[str] = field(default_factory=list)


def _types_in(text: str) -> list[_Type]:
    """The classes a source declares, each with the constants that stand in it and in no class inside it."""
    code, blanked = _blank_java_comments(text), _blank_java_comments(text, strings=True)
    package = _PACKAGE.search(blanked)
    found: list[_Type] = []
    spans: list[tuple[int, int, _Type]] = []
    opened: list[tuple[int, _Type | None]] = []
    waiting: _Type | None = None
    for match in _TYPE_OR_BRACE.finditer(blanked):
        if match.group(1):
            around = next((held for _at, held in reversed(opened) if held), None)
            before = around.name if around else package.group(1) if package else ""
            heritage = _TYPE_ARGUMENTS.sub("", _TYPE_ARGUMENTS.sub("", match.group(2)))
            clauses = re.split(r"\b(?:extends|implements)\b", heritage)[1:]
            waiting = _Type(f"{before}.{match.group(1)}".lstrip("."), parents=[name.strip() for clause in clauses for name in clause.split(",") if name.strip()])
            found.append(waiting)
        elif match.group() == "{":
            opened.append((match.start(), waiting))
            waiting = None
        elif opened:
            start, closed = opened.pop()
            if closed:
                spans.append((start, match.start(), closed))  # an inner class closes before the one around it
    for match in _CONSTANT.finditer(code):
        holder = next((held for start, end, held in spans if start < match.start() < end), None)
        if holder:
            holder.constants[match.group(1)] = match.group(2)
    return found


class Constants:
    """The String constants of a gene's classes, as one of its sources names them. A wrong key is worse than none: the gene would carry
    another setting, and say nothing. So a name two classes could mean is not resolved."""

    def __init__(self, sources: tuple[str, ...] | list[str] = (), classes: dict[str, dict[str, str]] | None = None) -> None:
        self.types = [_Type(re.sub(r"[/$]", ".", name), dict(held)) for name, held in (classes or {}).items()]
        self.types += [held for text in sources for held in _types_in(text)]

    def within(self, text: str) -> _Here:
        return _Here(self.types, text)


class _Here:
    def __init__(self, types: list[_Type], text: str) -> None:
        blanked = _blank_java_comments(text, strings=True)
        self._own = _types_in(text)
        mine = {held.name for held in self._own}
        self._others = [held for held in types if held.name not in mine]
        package = _PACKAGE.search(blanked)
        self._package = package.group(1) if package else ""
        self._imports = [(bool(static), name, bool(every)) for static, name, every in _IMPORT.findall(blanked)]
        # Where a name is declared as a field, a parameter or a local; a constant's own declaration is one of them.
        self._declared: dict[str, int] = {}
        for kind, name in re.findall(r"([\w$>\]]+)\s+([A-Za-z_]\w*)\s*(?=[=;,:)])", blanked):
            if kind not in _NOT_A_TYPE:
                self._declared[name] = self._declared.get(name, 0) + 1
        self.own = {name for held in self._own for name in held.constants}

    def get(self, dotted: str) -> str | None:
        """The value of `KEY`, `this.KEY` or `Ids.KEY`; None when the gene does not tell it, or more than one could be meant."""
        *before, name = dotted.split(".")
        if before and before != ["this"]:
            holders = self._named(".".join(before))
            return self._only(holders, name)
        holders = [held for held in self._own if name in held.constants]
        if len(holders) > 1 or not before and self._declared.get(name, 0) > len(holders):
            return None  # a parameter or a local of that name hides it
        return holders[0].constants[name] if holders else self._only(self._inherited(name), name)

    @staticmethod
    def _only(holders: list[_Type], name: str) -> str | None:
        found = {held.constants[name] for held in holders if name in held.constants}
        return next(iter(found)) if len(found) == 1 else None

    def _named(self, name: str) -> list[_Type]:
        """The one class this source means by `name`, or none."""
        def ends(held: _Type, wanted: str) -> bool:
            return held.name == wanted or held.name.endswith("." + wanted)

        mine = [held for held in self._own if ends(held, name)]
        if mine:
            return mine if len(mine) == 1 else []
        first = name.split(".", 1)[0]
        for static, imported, every in self._imports:
            if not static and not every and imported.rsplit(".", 1)[-1] == first:
                return [held for held in self._others if held.name == imported + name[len(first):]]
        near = [held for held in self._others if held.name == f"{self._package}.{name}".lstrip(".")]
        found = near or [held for held in self._others if ends(held, name)]
        return found if len(found) == 1 else []

    def _inherited(self, name: str) -> list[_Type]:
        """The classes a bare `name` may come from: what the source's classes extend or implement, and its static imports."""
        found: list[_Type] = []
        for static, imported, every in self._imports:
            if static and (every or imported.endswith("." + name)):
                owner = imported if every else imported.rpartition(".")[0]
                found += [held for held in self._others if held.name == owner]
        waiting = [parent for held in self._own for parent in held.parents]
        seen: set[str] = set()
        while waiting:
            parent = waiting.pop()
            if parent not in seen:
                seen.add(parent)
                for held in self._named(parent):
                    found.append(held)
                    waiting += held.parents
        return found


def keys_read_by_source(text: str, constants: Constants | None = None) -> tuple[set[str], bool]:
    """({the keys a loose script passes to a getter}, whether it asks the game's settings for others that cannot be read here)."""
    code, blanked = _blank_java_comments(text), _blank_java_comments(text, strings=True)
    here, variables = (constants or Constants([text])).within(text), settings_variables(code)
    keys, computed = set(), False
    for call in _CALL.finditer(code):
        in_array = call.group(1) in ARRAY_GETTERS
        ours = settings_receiver(code, call.start(), variables) is True
        if ours is False and in_array:
            continue
        argument = _ARGUMENT.match(code, call.end())
        if argument and argument.group(3) == ("," if in_array else ")"):
            literal, name = argument.group(1), argument.group(2)
            key = literal or (here.get(name) if ours or name.rsplit(".", 1)[-1] in here.own else None)
            if key:
                keys.add(key)
                continue
        elif not in_array and _call_argument_count(blanked, call.end()) != 1:
            continue  # getString(category, id) reads the string tables
        computed = computed or (ours and call.group(1) != _NOT_A_KEY)
    return keys, computed


def keys_read_by_class(data: bytes) -> tuple[set[str], bool]:
    """As `keys_read_by_source`, for a compiled class: a constant, directly or through a local. `getString(category, id)` reads the
    string tables, not settings.json, and is not a key (P3, 2026-11-20: Eridani's `getString("scripts", id)` read as a missing settings
    key `scripts`). Code that cannot be read counts as reading others."""
    from bridgeforge.atlas.atlas_classfile import ClassFormatError, iter_method_code, last_argument_constants

    def getter(owner: str, name: str, descriptor: str) -> bool:
        return owner.endswith("SettingsAPI") and ((name in GETTERS and descriptor.startswith("(Ljava/lang/String;)")) or name in ARRAY_GETTERS)

    try:
        methods = iter_method_code(data)
    except ClassFormatError:
        return set(), True
    keys: set[str] = set()
    computed = False
    for _owner, _method, code, pool, params in methods:
        try:
            for _class, name, _descriptor, constant in last_argument_constants(code, pool, getter, params):
                if constant and name in GETTERS:
                    keys.add(constant)
                elif name != _NOT_A_KEY:
                    computed = True
        except (ClassFormatError, struct.error, IndexError, KeyError):
            computed = True  # the other methods still name their keys
    return keys, computed


def class_constants(data: bytes) -> dict[str, str]:
    from bridgeforge.atlas.atlas_classfile import ClassFormatError, parse_class

    try:
        return dict(parse_class(data).constants)
    except (ClassFormatError, struct.error, IndexError, KeyError):  # `keys_read_by_class` says that the class cannot be read
        return {}


__all__ = ["ARRAY_GETTERS", "GETTERS", "Constants", "class_constants", "keys_read_by_class", "keys_read_by_source"]

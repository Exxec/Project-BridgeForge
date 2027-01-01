"""The supertypes a mod's own classes have, through the mod's other classes (review 106.3 area 3, 2026-12-28).

A check for "is this a hull mod" that reads only the direct superclass misses `X extends Base`, `Base extends BaseHullMod`, both
in the mod. Sources are followed by simple name; when two of the mod's sources share a name, only what both descend from counts.
A class of the game or a library is named, not walked."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .scan_classfile import NON_MOD_JAR_DIRS, _ClassFileInfo
from .scan_javatext import _blank_java_comments
from .scan_once import once_per_scan

_TYPE_HEADER = re.compile(r"\b(class|interface|enum)\s+(\w+)([^{;]*)\{")
_PACKAGE = re.compile(r"^[ \t]*package\s+([\w.]+)\s*;", re.M)
_BRACE = re.compile(r"[{}]")
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")


@dataclass(frozen=True)
class SourceType:
    name: str
    package: str
    kind: str
    abstract: bool
    supertypes: tuple[str, ...]  # simple names: the superclass, then the interfaces
    interfaces: tuple[str, ...]  # those after `implements`
    body: int  # the offset after its `{`
    text: str  # its file, comments and strings blanked


def _simple_names(text: str) -> tuple[str, ...]:
    return tuple(name.strip().rpartition(".")[2] for name in text.split(",") if name.strip())


def own_members(one: SourceType) -> str:
    """The text directly in the type's own body: its fields and method headers, not a method's body nor a nested type's."""
    depth, kept = 1, []
    for char in one.text[one.body:]:
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth == 0:
            break
        kept.append(char if depth == 1 else " ")
    return "".join(kept)


def unseen_superclass(one: SourceType, types: Mapping[str, list[SourceType]]) -> str | None:
    """The first class up the `extends` chain whose source the mod does not hold, or None when the chain ends in the mod."""
    seen: set[str] = set()
    while one.name not in seen and len(one.supertypes) > len(one.interfaces):
        seen.add(one.name)
        parent = one.supertypes[0]
        if parent not in types:
            return parent
        one = types[parent][0]
    return None


def types_in(text: str) -> list[SourceType]:
    """Every named type one source declares, in order; `text` may still have its comments."""
    blank = _blank_java_comments(text, strings=True)
    package = _PACKAGE.search(blank)
    found = []
    for match in _TYPE_HEADER.finditer(blank):
        header = match.group(3)
        while (plain := _TYPE_ARGUMENTS.sub("", header)) != header:
            header = plain
        extends, _, implements = header.partition("implements")
        interfaces = _simple_names(implements)
        modifiers = re.split(r"[;{}]", blank[max(0, match.start() - 200):match.start()])[-1]
        found.append(SourceType(match.group(2), package.group(1) if package else "", match.group(1), re.search(r"\babstract\b", modifiers) is not None,
                                _simple_names(extends.partition("extends")[2]) + interfaces, interfaces, match.end(), blank))
    return found


def binary_names(types: list[SourceType]) -> list[str]:
    """The full name of each type of one source that has a package, as the JVM writes it: `data.scripts.Outer$Inner`."""
    names: list[str] = []
    around: list[tuple[str, int]] = []  # (name, where its body ends)
    for one in types:
        around = [(name, end) for name, end in around if one.body < end]
        name = f"{around[-1][0]}${one.name}" if around else f"{one.package}.{one.name}"
        around.append((name, _body_end(one)))
        names += [name] if one.package else []
    return names


def _body_end(one: SourceType) -> int:
    depth = 1
    for match in _BRACE.finditer(one.text, one.body):
        depth += 1 if match.group() == "{" else -1
        if depth == 0:
            return match.start()
    return len(one.text)


@once_per_scan
def source_types(root: Path) -> dict[str, list[SourceType]]:
    """{simple name: its declarations} over the mod's sources, build output and parked files left out."""
    found: dict[str, list[SourceType]] = {}
    for source in sorted(root.rglob("*.java")):
        if any(part in NON_MOD_JAR_DIRS or part == "disabled_files" for part in source.relative_to(root).parts):
            continue
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # `unreadable-source` reports it
        for declared in types_in(text):
            found.setdefault(declared.name, []).append(declared)
    return found


def source_supertypes(declared: SourceType, types: Mapping[str, list[SourceType]], _seen: frozenset[str] = frozenset()) -> set[str]:
    """The simple name of every supertype reached from one declaration."""
    found: set[str] = set(declared.supertypes)
    for name in declared.supertypes:
        if name in _seen or name == declared.name:
            continue
        reached = [source_supertypes(other, types, _seen | {declared.name, name}) for other in types.get(name, [])]
        found |= set.intersection(*reached) if reached else set()
    return found


def jar_supertypes(info: _ClassFileInfo, classes: Mapping[str, _ClassFileInfo]) -> set[str]:
    """The internal name of every supertype reached from a class through `classes`, the mod's own by internal name."""
    found: set[str] = set()
    stack = [info]
    while stack:
        current = stack.pop()
        for name in (current.super_class, *current.interfaces):
            if name and name not in found:
                found.add(name)
                stack += [classes[name]] if name in classes else []
    return found

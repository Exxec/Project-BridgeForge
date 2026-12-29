"""Which of a mod's own classes a script or a compiled class uses (ROADMAP-3 106.3, second review of area 5).

vendor-plan's closure and the gene's class check ask the same question here. A loose script names a class through an import
(plain, wildcard or static), by its package, by its full name in the code, or as a nested class of any of these; the closure
followed only plain imports and the package, so a class reached another way was left out without a word. A compiled class names
every class it uses in its constant pool, and the types of its fields and methods in their descriptors.
"""
from __future__ import annotations

import re
from collections.abc import Collection

from bridgeforge.scan.scan_javatext import _blank_java_comments

# Possessive repeats: a blanked string leaves a long run of spaces, which must not be tried again from each position.
_QUALIFIED = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$]*+(?:\s*+\.\s*+[A-Za-z_$][\w$]*+)+")
_WILDCARD = re.compile(r"\bimport\s++((?:\w++\s*+\.\s*+)++)\*")
_IMPORT_ONE = re.compile(r"\bimport\s++((?:\w++\s*+\.\s*+)++)(\w++)\s*+;")
_WORD = re.compile(r"\w+")
_DESCRIPTOR_TYPE = re.compile(r"L([^;<>()\[]+);")


class ClassNames:
    """The dotted names of a mod's classes (a nested one is `a.B$C`), and those of each package by simple name."""

    def __init__(self, names: Collection[str]) -> None:
        self.names = frozenset(names)
        self.by_package: dict[str, dict[str, str]] = {}
        for name in sorted(self.names):
            package, _, simple = name.rpartition(".")
            self.by_package.setdefault(package, {})[simple] = name

    def resolve(self, dotted: str) -> list[str]:
        """The classes `dotted` names: the class itself, or the class before a member (`a.B.RATE`), with the nested classes
        on the way (`a.B.C` is `a.B$C`)."""
        parts = dotted.split(".")
        for end in range(len(parts), 1, -1):
            name = ".".join(parts[:end])
            if name in self.names:
                found = [name]
                for part in parts[end:]:
                    if f"{found[-1]}${part}" not in self.names:
                        break
                    found.append(f"{found[-1]}${part}")
                return found
        return []


def used_by_source(name: str, text: str, classes: ClassNames) -> list[str]:
    """The classes of `classes` that the source of class `name` uses. Comments and the text of strings are not code: Eridani's
    hull mods test hasHullMod for a hull mod's id, which equals a class name in data.hullmods (94.G2 slice 13)."""
    code = _blank_java_comments(text, strings=True)
    words = set(_WORD.findall(code))
    package = name.rpartition(".")[0]
    near = classes.by_package.get(package, {})
    found = [near[simple] for simple in near if simple in words]
    for match in _QUALIFIED.finditer(code):
        found += classes.resolve(re.sub(r"\s+", "", match.group()))
    # A plain import and a class of the same package win over a wildcard import (Java's own order).
    known = {simple for _package, simple in _IMPORT_ONE.findall(code)} | set(near)
    for match in _WILDCARD.finditer(code):
        beside = classes.by_package.get(re.sub(r"\s+", "", match.group(1)).rstrip("."), {})
        found += [beside[simple] for simple in beside if simple in words and simple not in known]
    return [used for used in dict.fromkeys(found) if used != name]


def used_by_class(name: str, info, classes: ClassNames) -> list[str]:
    """The classes of `classes` that the compiled class `name` uses (`info`: scan_classfile's `_ClassFileInfo`). An array of a
    class is named `[La/B;`, and a type that only a field or method declares is no class entry, so descriptors are read too."""
    descriptors = [desc for _name, desc, *_rest in [*info.methods, *(info.fields or [])]]
    named = {ref for ref in info.referenced_classes if not ref.startswith("[")}
    for text in [*descriptors, *(ref for ref in info.referenced_classes if ref.startswith("["))]:
        named.update(_DESCRIPTOR_TYPE.findall(text))
    dotted = sorted(ref.replace("/", ".") for ref in named)
    return [ref for ref in dotted if ref != name and ref in classes.names]


__all__ = ["ClassNames", "used_by_class", "used_by_source"]

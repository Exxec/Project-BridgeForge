"""What a library offers a mod, and what another version of it takes away (ROADMAP-3 128.4).

`Library` answers for each class what a mod's class finds on it, its inherited members included: a method that moved up to a parent
is still there, one that was lost with a parent is gone, though no class's own member list says so. Each `Change` names the class it
touches and which kind of user it breaks; the cases were run on a JVM in the review of 2026-12-29.
"""
from __future__ import annotations

import zipfile
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from .api_diff import render_field, render_method
from .linkage_fit import ACC_ABSTRACT, ACC_FINAL, ACC_INTERFACE, ACC_PUBLIC, class_closed
from .rebuild_jar import _classes_from_jar, _parse_class

OBJECT = "java/lang/Object"
_PRIVATE, _PROTECTED, _STATIC, _SYNTHETIC = 0x0002, 0x0004, 0x0008, 0x1000
Key = tuple[str, str]  # (name, descriptor)

# Whom a change breaks: who names the class at all, who uses the member, who must implement the method, who already defines it.
CLASS, MEMBER, DUTY, FINAL = "class", "member", "duty", "final"


class LibraryUnreadable(ValueError):
    """The library's jar, or a class in it, cannot be read: nothing can be said about its users."""


@dataclass(frozen=True)
class Change:
    owner: str  # the class a user names, by internal name
    kind: str
    key: Key | None
    what: str


def dotted(name: str) -> str:
    return name.replace("/", ".")


def member_text(owner: str, key: Key) -> str:
    """`bf.legacyfleets.LegacyFleets.createFleet(String, String)`; a constructor as `lib.Tools.new Tools(int)`."""
    name, descriptor = key
    if not descriptor.startswith("("):
        return f"{dotted(owner)}.{render_field(name, descriptor).split(' ', 1)[-1]}"
    rendered = render_method(owner, name, descriptor)
    return f"{dotted(owner)}.new {rendered}" if name == "<init>" else f"{dotted(owner)}.{rendered.split(' ', 1)[-1]}"


def _rank(flags: int) -> int:
    """How open a member is to a mod: private, its own package only, its heirs, everybody."""
    return 3 if flags & ACC_PUBLIC else 2 if flags & _PROTECTED else 0 if flags & _PRIVATE else 1


class Library:
    """The classes of one jar by internal name."""

    def __init__(self, classes: dict[str, Any]) -> None:
        self.classes = classes
        self._members: dict[str, dict[Key, tuple[str, int]]] = {}

    @classmethod
    def read(cls, jar: Path) -> Library:
        try:
            parsed = {name.removesuffix(".class"): _parse_class(data) for name, data in _classes_from_jar(Path(jar).read_bytes()).items()
                      if not name.startswith("META-INF/")}
        except zipfile.BadZipFile as exc:
            raise LibraryUnreadable(f"{jar}: {exc}") from exc
        broken = sorted(name for name, info in parsed.items() if info is None)
        if broken or not parsed:
            raise LibraryUnreadable(f"{jar}: {', '.join(broken[:5]) or 'no classes'} cannot be read, so its users cannot be listed.")
        return cls({info.class_name: info for info in parsed.values() if info is not None})

    def __contains__(self, name: object) -> bool:
        return name in self.classes

    def parents(self, name: str) -> list[str]:
        info = self.classes[name]
        return [parent for parent in (info.super_class, *info.interfaces) if parent and parent != OBJECT]

    def ancestors(self, name: str) -> list[str]:
        """The class itself and everything above it, nearest first, classes outside the library included."""
        found: list[str] = []
        waiting = [name]
        while waiting:
            current = waiting.pop(0)
            if current not in found:
                found.append(current)
                waiting += self.parents(current) if current in self.classes else []
        return found

    def _interface_rank(self, name: str) -> int:
        """0 for a class; for interfaces, the lower the more specific: one that extends another has more above it."""
        return len(self.classes) + 1 - len(self.ancestors(name)) if self.classes[name].access_flags & ACC_INTERFACE else 0

    def members(self, name: str) -> dict[Key, tuple[str, int]]:
        """{member: (the class that declares it, its access flags)} of all a user of the class finds in the library. A class's own
        method comes before an interface's, and an interface's before that of one it extends, whose method it may fill in. Private
        members are left out, with what they hide: the search ends at one, and it is closed (106.3). So are a parent's constructors."""
        if name not in self._members:
            found: dict[Key, tuple[str, int]] = {}
            hidden: set[Key] = set()
            for ancestor in sorted((a for a in self.ancestors(name) if a in self.classes), key=self._interface_rank):
                info = self.classes[ancestor]
                for key, member in [*info.methods.items(), *info.fields.items()]:
                    if member.access_flags & _PRIVATE and key not in found:
                        hidden.add(key)
                    if key in hidden or member.access_flags & _PRIVATE or key[0] == "<clinit>" or (key[0] == "<init>" and ancestor != name):
                        continue
                    if key not in found:
                        found[key] = (ancestor, member.access_flags)
            self._members[name] = found
        return self._members[name]

    def duties(self, name: str) -> set[Key]:
        """The methods a class that extends or implements this one has to define itself."""
        return {key for key, (_owner, flags) in self.members(name).items() if key[1].startswith("(") and flags & ACC_ABSTRACT}

    def complete(self, name: str) -> bool:
        """Whether everything above the class is in the library, so that a member not found here is nowhere."""
        return all(ancestor in self.classes for ancestor in self.ancestors(name))

    @cached_property
    def visible(self) -> list[str]:
        """The classes a mod's source can name: no anonymous ones, no switch tables."""
        return sorted(name for name, info in self.classes.items() if not info.access_flags & _SYNTHETIC
                      and not any(part[:1].isdigit() for part in name.rsplit("/", 1)[-1].split("$")[1:]))


def _member_changes(name: str, old: Library, new: Library) -> list[Change]:
    rows: list[Change] = []
    before, after = old.members(name), new.members(name)
    for key, (owner, was) in sorted(before.items()):
        text = member_text(owner, key)
        if key not in after:
            outside = [dotted(parent) for parent in new.ancestors(name) if parent not in new]
            rows.append(Change(name, MEMBER, key, f"{text} is gone" + (f", unless {' or '.join(outside)}, outside the library, has it" if outside else "")))
            continue
        now = after[key][1]
        if (was ^ now) & _STATIC:
            rows.append(Change(name, MEMBER, key, f"{text} is {'now' if now & _STATIC else 'no longer'} static"))
        if _rank(now) < _rank(was):
            rows.append(Change(name, MEMBER, key, f"{text} is less open than it was"))
        if not key[1].startswith("(") and now & ~was & ACC_FINAL:
            rows.append(Change(name, MEMBER, key, f"{text} is now final"))
    for key, (owner, now) in sorted(after.items()):
        if key[1].startswith("(") and now & ACC_FINAL and not now & _STATIC and not (key in before and before[key][1] & ACC_FINAL):
            rows.append(Change(name, FINAL, key, f"{member_text(owner, key)} is final and cannot be overridden"))
    return rows + [Change(name, DUTY, key, f"{member_text(after[key][0], key)} must be implemented") for key in sorted(new.duties(name) - old.duties(name))]


def changes_between(old: Library, new: Library) -> list[Change]:
    """Every change that can break a user, for each class it touches."""
    rows: list[Change] = []
    for name in sorted(old.classes):
        if name not in new:
            rows.append(Change(name, CLASS, None, f"{dotted(name)} is gone"))
            continue
        rows += [Change(name, CLASS, None, f"{dotted(name)} is no longer a {dotted(lost)}") for lost in old.ancestors(name) if lost not in new.ancestors(name)]
        if class_closed(old.classes[name].access_flags, new.classes[name].access_flags):
            rows.append(Change(name, CLASS, None, f"{dotted(name)} is closed: no longer public, now final or abstract, or an interface that was a class or the reverse"))
        rows += _member_changes(name, old, new)
    return rows

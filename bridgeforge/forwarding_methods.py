"""Forwarding classes short of a game interface's new methods (2026-11-15, 0.98.5a-RC3).

DroneLib's `dl_DroneAPI implements ShipAPI` (in RevenantLib and DroneLib) wraps a drone and forwards nearly every call to
it (`return drone.getFluxTracker();`, 313 times). 0.98.5a added six `ShipAPI` methods; every new game version that grows
`ShipAPI` means typing the forwards by hand, and a forgotten one is an AbstractMethodError when the game calls it on a drone.

Check `forwarding-class-method-missing` (needs the target core): a loose source class that implements a game interface and
forwards to one field of that interface's type (at least FORWARDS_MIN calls on it) lacks a method the interface requires on
the target. Methods are compared by name and parameter count, so an overload with other types counts as present (no false
alarm, possibly a miss). The fixer appends one forwarding method per missing method, before the class's own closing brace,
with fully qualified types: `public java.util.List getCommands2() { return drone.getCommands2(); }`.

A class with a base class inherits what the base has, so the base is followed: into the core, or to its source in the mod. Where that
ends at a class nobody can read, the finding says so, and the fixer leaves the class to a person: it would override what the base does (106.3).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .cut_list import first_items

FORWARDS_MIN = 5
_CLASS = re.compile(r"\bclass\s+(\w+)[^{]*?\bimplements\s+([\w.,\s<>]+?)\s*\{")
_ANY_CLASS = re.compile(r"\bclass\s+(\w+)[^{;]*\{")
_EXTENDS = re.compile(r"\bextends\s+([\w.]+)")
_MAX_BASES = 8  # deeper than any mod's hierarchy; a class that extends itself in broken source ends here
Methods = set[tuple[str, int]]  # (name, number of parameters)
FindSource = Callable[[str], "str | None"]  # a class's simple name -> its source text
_PACKAGE = re.compile(r"(?m)^\s*package\s+([\w.]+)\s*;")
_IMPORT = re.compile(r"(?m)^\s*import\s+([\w.]+)(\.\*)?\s*;")
# A type without free spaces or commas (generics are their own group, one level of nesting): a type class that also matched
# spaces and commas backtracked for minutes on Angry Periphery's long world-generation lines (2026-11-15). Declarations
# are matched from the start of a line.
_TYPE = r"[\w.$?]+(?:\s*<[^<>(){};]*(?:<[^<>(){};]*>[^<>(){};]*)*>)?(?:\s*\[\s*\])*"
# Modifiers, then a generic method's own type parameters (`public <T> List<T> getListeners(Class<T> c)`, dl_DroneAPI).
_MODIFIERS = r"(?:(?:public|protected|private|static|final|synchronized|abstract|native|default)\s+)*(?:<[^<>(){};]*(?:<[^<>(){};]*>[^<>(){};]*)*>\s*)?"
_METHOD = re.compile(rf"(?m)^[ \t]*(?:@[\w.]+(?:\([^()]*\))?\s*)*{_MODIFIERS}{_TYPE}\s+(\w+)\s*\(([^)]*)\)\s*(?:throws[^{{;]*)?\{{")
_FIELD = r"\b{type}\s+(\w+)\s*[;=]"
_BASE = {"B": "byte", "C": "char", "D": "double", "F": "float", "I": "int", "J": "long", "S": "short", "Z": "boolean", "V": "void"}


def _types(descriptor: str) -> tuple[list[str], str]:
    """Java source types (fully qualified) of a descriptor's parameters and return."""
    def one(pos: int) -> tuple[str, int]:
        dims = 0
        while descriptor[pos] == "[":
            dims, pos = dims + 1, pos + 1
        if descriptor[pos] == "L":
            end = descriptor.index(";", pos)
            return descriptor[pos + 1:end].replace("/", ".").replace("$", ".") + "[]" * dims, end + 1
        return _BASE[descriptor[pos]] + "[]" * dims, pos + 1

    params, pos = [], 1
    while descriptor[pos] != ")":
        kind, pos = one(pos)
        params.append(kind)
    return params, one(pos + 1)[0]


def _param_count(text: str) -> int:
    depth, count = 0, 1 if text.strip() else 0
    for char in text:
        depth += char == "<"
        depth -= char == ">"
        count += char == "," and depth == 0
    return count


def _resolve(simple: str, text: str, core: dict) -> str | None:
    """The core class (internal name) a simple or qualified interface name in this source means."""
    if "." in simple:
        name = simple.replace(".", "/")
        return name if name in core else None
    for match in _IMPORT.finditer(text):
        target, star = match.group(1), match.group(2)
        candidate = f"{target}.{simple}" if star else (target if target.rsplit(".", 1)[-1] == simple else None)
        if candidate and candidate.replace(".", "/") in core:
            return candidate.replace(".", "/")
    package = _PACKAGE.search(text)
    candidate = f"{package.group(1)}.{simple}".replace(".", "/") if package else simple
    return candidate if candidate in core else None


def _required(interface: str, core: dict) -> list[tuple[str, str]]:
    found, seen, stack = set(), set(), [interface]
    while stack:
        current = stack.pop()
        if current in seen or current not in core:
            continue
        seen.add(current)
        found |= core[current].abstract_methods
        stack += list(core[current].interfaces)
    return sorted(found)


def _closing_brace(blank: str, start: int) -> int | None:
    """The offset of the `}` that closes the class whose `{` stands at `start`; None in a source whose braces do not match."""
    depth = 0
    for brace in re.finditer(r"[{}]", blank[start:]):
        depth += 1 if brace.group() == "{" else -1
        if depth == 0:
            return start + brace.start()
    return None


def _own_level(body: str) -> str:
    """A class body with everything inside its inner braces blanked, offsets kept: what is left is the class's own members. A nested
    class's `isAlive()` is not the outer one's, and it hid that the outer one lacks it (106.3)."""
    out, depth = [], 0
    for char in body:
        depth -= char == "}"
        out.append(char if depth <= 0 or char in "\r\n" else " ")
        depth += char == "{"
    return "".join(out)


def _declared(body: str) -> Methods:
    """The methods the class with this (blanked) body declares itself."""
    return {(m.group(1), _param_count(m.group(2))) for m in _METHOD.finditer(_own_level(body))}


def _core_methods(name: str, core: dict) -> Methods | None:
    """What a core class and its base classes implement; None when the hierarchy leaves the core."""
    found: Methods = set()
    current: str | None = name
    while current is not None:
        info = core.get(current)
        if info is None:
            return None
        found |= {(method, len(_types(descriptor)[0])) for method, descriptor in info.methods - info.abstract_methods}
        current = info.super_name
    return found


def _inherited(header: str, text: str, core: dict, find_source: FindSource | None, depth: int = 0) -> tuple[Methods, str | None]:
    """(the methods a class with this header inherits as far as they can be read, the base class that cannot be read)."""
    from .scan.scan_javatext import _blank_java_comments

    extends = _EXTENDS.search(re.sub(r"<[^{}]*?>", "", header))
    if extends is None:
        return set(), None
    base = extends.group(1)
    known = _resolve(base, text, core)
    if known is not None:
        methods = _core_methods(known, core)
        return (set(), base) if methods is None else (methods, None)
    simple = base.rsplit(".", 1)[-1]
    source = find_source(simple) if find_source is not None and depth < _MAX_BASES else None
    blank = _blank_java_comments(source, strings=True) if source else ""
    found = next((m for m in _ANY_CLASS.finditer(blank) if m.group(1) == simple), None)
    end = _closing_brace(blank, found.end() - 1) if found else None
    if source is None or found is None or end is None:
        return set(), base
    above, unread = _inherited(found.group(), source, core, find_source, depth + 1)
    return _declared(blank[found.end():end]) | above, unread


def missing_forwards(text: str, core: dict, find_source: FindSource | None = None) -> list[dict]:
    """[{class, interface, delegate, missing: [(name, descriptor)], insert_at, start, extends, unread_base}] for each forwarding class in one
    source. `insert_at` is None when the class's end cannot be told; `find_source` gives the source of a base class by its simple name."""
    from .scan.scan_javatext import _blank_java_comments

    whole = _blank_java_comments(text, strings=True)
    results = []
    for match in _CLASS.finditer(whole):
        end = _closing_brace(whole, match.end() - 1)
        blank = whole[match.end():end]
        inherited, unread = _inherited(match.group(), text, core, find_source)
        declared = _declared(blank) | inherited
        for simple in (s.strip().split("<", 1)[0] for s in match.group(2).split(",")):
            interface = _resolve(simple, text, core)
            if interface is None:
                continue
            fields = re.findall(_FIELD.format(type=re.escape(simple)), _own_level(blank))
            counts = {f: len(re.findall(rf"\b{re.escape(f)}\s*\.\s*\w+\s*\(", blank)) for f in dict.fromkeys(fields)}  # of two called as often the first declared: a set gave another one in another run
            delegate = max(counts, key=counts.__getitem__) if counts else None
            if delegate is None or counts[delegate] < FORWARDS_MIN:
                continue
            missing = [(n, d) for n, d in _required(interface, core) if (n, len(_types(d)[0])) not in declared]
            if missing:
                results.append({"class": match.group(1), "interface": interface.replace("/", "."), "delegate": delegate,
                                "missing": missing, "insert_at": end, "start": match.start(),
                                "extends": _EXTENDS.search(re.sub(r"<[^{}]*?>", "", match.group())) is not None, "unread_base": unread})
    return results


def forwarding_source(name: str, descriptor: str, delegate: str, indent: str = "    ") -> str:
    params, returns = _types(descriptor)
    args = ", ".join(f"{kind} a{i}" for i, kind in enumerate(params))
    call = f"{delegate}.{name}({', '.join(f'a{i}' for i in range(len(params)))})"
    body = f"{call};" if returns == "void" else f"return {call};"
    return f"{indent}public {returns} {name}({args}) {{ {body} }}"


_OBJECT = {("equals", 1), ("hashCode", 0), ("toString", 0), ("clone", 0), ("finalize", 0)}
_OVERRIDE = re.compile(rf"@Override\s*(?={_MODIFIERS}{_TYPE}\s+(\w+)\s*\(([^)]*)\))")


def _drop_stale_overrides(text: str, interface: str, core: dict, start: int, end: int) -> tuple[str, int]:
    """Remove `@Override` from methods no supertype has any more (dl_DroneAPI's `isBeingIgnored()`, gone in 0.98.5a, which
    javac rejects with @Override). Only for a class whose supertypes are the core interface alone: anything else could
    supply the method. Only between `start` and `end`, the class itself: another class of the file has other supertypes."""
    from .scan.scan_javatext import _blank_java_comments

    match = _CLASS.search(text, start)
    if match is None or "extends" in text[match.start():match.end()] or "," in match.group(2):
        return text, 0
    known, seen, stack = set(_OBJECT), set(), [interface]
    while stack:
        current = stack.pop()
        if current in seen or current not in core:
            continue
        seen.add(current)
        known |= {(name, len(_types(desc)[0])) for name, desc in core[current].methods}
        stack += list(core[current].interfaces)
    out, last, dropped = [], 0, 0
    body = text.index("{", match.start()) + 1
    own = _own_level(_blank_java_comments(text, strings=True)[body:end])
    for m in _OVERRIDE.finditer(text, start, end):
        if (m.group(1), _param_count(m.group(2))) in known or m.start() < body or own[m.start() - body] != "@":
            continue  # a method of a supertype, or one of a nested class, which has supertypes of its own
        out.append(text[last:m.start()])
        last, dropped = m.end(), dropped + 1
    out.append(text[last:])
    return "".join(out), dropped


def completable(text: str, core: dict) -> dict | None:
    """The one forwarding class of a source `add_forwards` can complete. None: no class lacks a forward, several do in one file, a base class may do
    some of it, or the class's end cannot be found: left for a person."""
    found = missing_forwards(text, core)
    return found[0] if len(found) == 1 and not found[0]["extends"] and found[0]["insert_at"] is not None else None


def add_forwards(text: str, core: dict, target: str) -> tuple[str, int]:
    """Text with every missing forward appended to its class, before that class's own closing brace."""
    item = completable(text, core)
    if item is None:
        return text, 0
    text, _ = _drop_stale_overrides(text, item["interface"].replace(".", "/"), core, item["start"], item["insert_at"])
    item = missing_forwards(text, core)[0]
    newline = "\r\n" if "\r\n" in text else "\n"
    block = newline.join([f"    // Forwarded like the methods above; added by BridgeForge for {target}."] +
                         [forwarding_source(n, d, item["delegate"]) for n, d in item["missing"]])
    at = item["insert_at"]
    head = text[:at].rstrip(" \t")
    return head + (newline if not head.endswith(("\n", "\r")) else "") + block + newline + text[at:], len(item["missing"])


def _sources(root: Path) -> list[Path]:
    return [path for path in sorted(root.rglob("*.java")) if "disabled_files" not in path.relative_to(root).parts]


def any_completable(root: Path, core: dict) -> bool:
    """Whether the fixer can complete a class of this mod (`target-impact`'s next step)."""
    texts = (path.read_text(encoding="utf-8", errors="replace") for path in _sources(root))
    return any("implements" in text and completable(text, core) is not None for text in texts)


def scan_forwarding(root: Path, result, vanilla_core: Path | None) -> None:
    """forwarding-class-method-missing (see module docstring)."""
    if vanilla_core is None:
        return
    from .linkage import core_index
    from .scan.scan_common import _relative

    core = core_index(str(Path(vanilla_core).resolve()))
    if not core:
        return
    sources = _sources(root)

    def find_source(simple: str) -> str | None:
        """The one source of the mod with that file name; of two, nobody can say which is meant."""
        named = [path for path in sources if path.stem == simple]
        return named[0].read_text(encoding="utf-8", errors="replace") if len(named) == 1 else None

    for source in sources:
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "implements" not in text:
            continue
        for item in missing_forwards(text, core, find_source):
            unread = item["unread_base"]
            repair = (f"Its base class {unread} could not be read and may have some of them; add what is missing by hand." if unread else
                      "It has a base class, so the fixer leaves it to you." if item["extends"] else "The fixer appends forwards to the same field.")
            result.add(
                id="forwarding-class-method-missing",
                category="api",
                severity="high",
                classification="REVIEW",
                confidence="LOW" if unread else "HIGH",
                explanation=(f"{item['class']} implements {item['interface']} by forwarding to `{item['delegate']}` but lacks "
                             f"{len(item['missing'])} method(s) the target requires (an AbstractMethodError when the game calls "
                             f"one; javac refuses the class). {repair}"),
                file=_relative(root, source),
                evidence=first_items([f"{n}{d}" for n, d in item["missing"]], 12),
            )

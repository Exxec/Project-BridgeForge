"""Which of a mod's classes use a library with no sign of a guard (split out of scan_libraries.py, 106.3)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .scan_classfile import _iter_jar_class_files, _parse_class_file
from .scan_javatext import _blank_java_comments
from .scan_library_guards import CERTAIN, GUARDED, UNCLEAR, calls_outside_guard, library_calls_outside_guard, library_names
from .scan_supertypes import source_types, types_in


# Names a mod probes for with loadClass/Class.forName to detect a library at runtime (the library is then optional).
# Exigency 0.8.01a probes "data.scripts.world.ExerelinGen", Nexerelin's class outside its own package (2026-09-28).
LIBRARY_PROBE_MARKERS = {
    "Nexerelin": ("exerelin", "ExerelinGen"),
    "Console Commands": ("lazywizard.console",),
    "LunaLib": ("lunalib",),
    "MagicLib": ("magiclib", "data.scripts.util.Magic", "org.magiclib"),
    "GraphicsLib": ("dark.shaders", "org.dark."),
    "LazyLib": ("lazywizard.lazylib",),
}


_PRESENCE_PROBE = re.compile(r'\b(?:loadClass|forName)\s*\(\s*"([^"]+)"')


_CATCHES = re.compile(r"catch\s*\(\s*(?:final\s+)?(?:\w+\s*\|\s*)*(?:NoClassDefFoundError|LinkageError|Throwable|Error)\b")


def _shows_a_guard(text: str, library: str, dependency_id: str) -> bool:
    """The source, its comments blanked, asks for this library somewhere or catches that it is missing: see `_unguarded_library_users`."""
    return _asks_for(text, library, dependency_id) or _CATCHES.search(text) is not None


def _asks_for(text: str, library: str, dependency_id: str) -> bool:
    markers = LIBRARY_PROBE_MARKERS.get(library, ())
    return bool(re.search(r'\bisModEnabled\s*\(\s*"' + re.escape(dependency_id) + r'"\s*\)', text, re.IGNORECASE)
                or any(any(m.lower() in name.lower() for m in markers) for name in _PRESENCE_PROBE.findall(text))
                or re.search(rf"\bif\s*\([^;{{}}]*(?:{library_names(library, dependency_id)})", text, re.IGNORECASE))


def _unguarded_library_users(root: Path, source_hits: list[str], library: str, dependency_id: str, every_hit_guarded: bool = False) -> tuple[list[str], list[str]]:
    """(source files that plainly use it unguarded, mod plugins whose guard this could not follow). Source files that use a library with no sign of a guard: no isModEnabled(<id>), no loadClass/forName probe, no catch of
    NoClassDefFoundError/LinkageError/Throwable, and no `if (...)` condition naming the library or its id (a flag the plugin
    set from its own probe). A probe elsewhere in the mod does not protect such a file: Free Stars Union's AicModPlugin probes
    ShaderLib in a try/catch, yet aic_temporalstats built a StandardLight in combat and stopped the game with
    NoClassDefFoundError (GRP3A-20261006). `every_hit_guarded`: the caller found a check in, or a good reason for, every file, so only a mod
    plugin's calls outside its own check count."""
    markers = LIBRARY_PROBE_MARKERS.get(library, ())
    unguarded: list[str] = []
    unclear: list[str] = []
    for relative in source_hits:
        try:
            text = _blank_java_comments((root / relative).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue  # `unreadable-source` reports it
        if not _shows_a_guard(text, library, dependency_id):
            unguarded += [] if every_hit_guarded else [relative]
        elif _MOD_PLUGIN_CLASS.search(text) and not _probe_returns_early(text, markers):
            # A probe in the mod plugin does not cover a call outside any guarding block: onApplicationLoad runs at every start.
            # Only the mod plugin: a helper class's call is usually guarded by its caller, which this textual check cannot see
            # (a sweep of 300 workspaces found 3 such false hits in shader and ship system classes, 2026-10-11).
            answer = library_calls_outside_guard(text, library, dependency_id, markers)
            unguarded += [relative] if answer == CERTAIN else []
            unclear += [relative] if answer == UNCLEAR else []
    return unguarded, unclear


_MOD_PLUGIN_CLASS = re.compile(r"\bextends\s+BaseModPlugin\b")


def _probe_returns_early(text: str, markers: tuple[str, ...]) -> bool:
    """`try { loadClass("<library class>") } catch (...) { return; }`: everything after the probe runs only with the library
    (Upgraded Rotary Weapons' URW_modPlugin, 2026-10-11)."""
    for match in re.finditer(r'(?:loadClass|forName)\s*\(\s*"([^"]+)"[^{}]*\}\s*catch\s*\([^)]*\)\s*\{\s*return\s*;', text):
        if any(m.lower() in match.group(1).lower() for m in markers):
            return True
    return False


_MISSING_CLASS_CATCHES = {"java/lang/NoClassDefFoundError", "java/lang/LinkageError", "java/lang/Throwable", "java/lang/Error"}


@dataclass
class _JarClass:
    """One top-level class of the mod's jars, its nested classes folded in."""
    uses_library: bool = False
    guarded: bool = False
    names: set[str] = field(default_factory=set)  # the top-level classes it refers to
    parents: set[str] = field(default_factory=set)  # its superclass and interfaces
    past_its_guard: set[str] = field(default_factory=set)  # those of `names` it also uses where its check does not stand (sources only)


def _jar_classes_by_use(root: Path, library: str, dependency_id: str, prefixes: tuple[str, ...]) -> dict[str, _JarClass]:
    markers = [m.lower() for m in LIBRARY_PROBE_MARKERS.get(library, ())]
    # A flag of the mod's own, read where the library is used: D-Mod Services' `DMSUtil.LUNALIB_ENABLED`, CJY's Toy Box's `hasShaderLib`.
    flag = re.compile(rf"\w*(?:{library_names(library, dependency_id)})\w*", re.IGNORECASE)
    found: dict[str, _JarClass] = {}
    for _jar, _member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        if info is None or not info.this_class:
            continue
        entry = found.setdefault(info.this_class.split("$", 1)[0], _JarClass())
        strings = [value.strip().lower() for value in info.string_constants]
        entry.uses_library |= any(ref.startswith(prefixes) for ref in info.referenced_classes)
        entry.guarded |= ("isModEnabled" in info.utf8_values and dependency_id.lower() in strings
                          or bool({"loadClass", "forName"} & info.utf8_values) and any("." in s and m in s for s in strings for m in markers)
                          or any(flag.fullmatch(name) for name in info.boolean_members)
                          or bool(_MISSING_CLASS_CATCHES & info.referenced_classes))
        entry.names |= {ref.split("$", 1)[0] for ref in info.referenced_classes}
        if "$" not in info.this_class:
            entry.parents = {parent for parent in (info.super_class, *info.interfaces) if parent}
    return found


def _is_library_type(name: str, classes: dict[str, _JarClass], prefixes: tuple[str, ...]) -> bool:
    """The class extends or implements a type of the library, itself or through the mod's own classes."""
    seen: set[str] = set()
    stack = [name]
    while stack:
        current = stack.pop()
        if current.startswith(prefixes):
            return True
        if current not in seen and current in classes:
            seen.add(current)
            stack += classes[current].parents
    return False


def _started_by_the_game(root: Path, classes: dict[str, _JarClass]) -> set[str]:
    """The jar classes the mod's data names for the game itself (its mod plugin, a table's script), and its rule commands, which
    rules.csv calls by the class's last name."""
    from .scan_class_references import game_class_references

    rules = root / "data" / "campaign" / "rules.csv"
    words = set(re.findall(r"\w+", rules.read_text(encoding="utf-8", errors="replace"))) if rules.is_file() else set()
    named = {reference[2].replace(".", "/") for reference in game_class_references(root)}
    return {name for name in classes if name in named or "/rulecmd/" in name and name.rsplit("/", 1)[-1] in words}


def jar_users_without_source(root: Path, library: str, dependency_id: str, prefixes: tuple[str, ...], optional: set[str]) -> list[str]:
    """Jar classes with no source in the mod that use the library and may run without it (review 106.3 area 3, 2026-12-28).

    The mod's sources cannot speak for such a class. It is named when neither it nor the classes that lead to it show a guard:
    one that only guarded classes refer to is reached only behind their checks. `optional`: classes only the library loads. So is a
    class of one of the library's own types that no class and no data the game reads names: the library's config names it (United
    Aurora Federation's bombardments and Magellan's ExileSector, 2026-12-28)."""
    classes = _jar_classes_by_use(root, library, dependency_id, prefixes)
    if any(name.startswith(prefixes) for name in classes):
        return []  # the jar brings the library's classes along
    exposed = _reached_without_a_guard(classes, _started_by_the_game(root, classes), prefixes)
    with_source = {f"{one.package}.{one.name}" if one.package else one.name for ones in source_types(root).values() for one in ones}
    dotted = {name.replace("/", ".") for name in exposed if classes[name].uses_library}
    return sorted(dotted - with_source - optional)


def _reached_without_a_guard(classes: dict[str, _JarClass], by_game: set[str], prefixes: tuple[str, ...]) -> set[str]:
    """Reached with no guard on the way: a class the game is told of or that nothing refers to, then what it refers to. A plugin whose
    own helper refers back to it (a static field) is named by a class and still started by the game. What no start leads to at all (two
    classes that only name each other) counts too: how it runs is not known."""
    named = {ref for name, entry in classes.items() for ref in entry.names - {name}}
    exposed: set[str] = set()
    of_library = {name for name in classes if name not in by_game and name not in named and _is_library_type(name, classes, prefixes)}
    starts = [name for name in classes if name in by_game or name not in named and name not in of_library]
    accounted: set[str] = set()
    stack = [*starts, *of_library]
    while stack:
        name = stack.pop()
        if name not in accounted:
            accounted.add(name)
            stack += [ref for ref in classes[name].names if ref in classes]
    stack, seen = [*starts, *(classes.keys() - accounted)], set[str]()
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        if not classes[name].guarded:
            exposed.add(name)
        stack += [ref for ref in (classes[name].past_its_guard if classes[name].guarded else classes[name].names) if ref in classes]
    return exposed


_IMPORT = re.compile(r"^\s*import\s+([\w.]+)\.(\w+)\s*;", re.M)


def sources_reached_unchecked(root: Path, source_hits: list[str], library: str, dependency_id: str, prefixes: tuple[str, ...], optional: set[str]) -> list[str]:
    """The source files that use the library, show no check for it and may run without it (106.3, 2027-01-01).

    One check somewhere in a mod said "guarded" for all of it, and the owner's rule for safely checked libraries then accepted a file
    that no check protects. A file with no check of its own is still fine when only files that have one lead to it (CJY's Toy Box: the
    callers ask `Plugin.hasShaderLib`, the wrapper does not), and when only the library loads it (`optional`, a type of the library)."""
    texts: dict[str, str] = {}
    for source in sorted(root.rglob("*.java")):
        if "disabled_files" not in source.relative_to(root).parts:
            try:
                texts[source.relative_to(root).as_posix()] = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue  # `unreadable-source` reports it
    files = _class_of_each_file(texts)
    by_simple_name: dict[str, set[str]] = {}
    for name in files:
        by_simple_name.setdefault(_plain(name).rpartition("/")[2], set()).add(name)
    markers = LIBRARY_PROBE_MARKERS.get(library, ())
    classes: dict[str, _JarClass] = {}
    for name, relative in files.items():
        text = texts[relative]
        imported = {simple: f"{package}.{simple}".replace(".", "/") for package, simple in _IMPORT.findall(text)}
        words = set(re.findall(r"\w+", _IMPORT.sub("", _blank_java_comments(text, strings=True))))  # an import or a string runs nothing
        # A catch is a guard only around the calls themselves: `try { foo(); } catch (Throwable t) { }` says nothing of the next line.
        guarded = _asks_for(text, library, dependency_id) or (
            _CATCHES.search(text) is not None and library_calls_outside_guard(text, library, dependency_id, markers) == GUARDED)
        classes[name] = _JarClass(relative in source_hits, guarded, {other for word in words & by_simple_name.keys() for other in by_simple_name[word]} - {name},
                                  {imported.get(parent, parent) for one in types_in(text)[:1] for parent in one.supertypes})
    for name, entry in classes.items():
        users = {_plain(other).rpartition("/")[2] for other in entry.names if not classes[other].guarded} if entry.guarded else set()
        if users:
            past = calls_outside_guard(texts[files[name]], library, dependency_id, markers, sorted(users))
            entry.past_its_guard = {other for other in entry.names if _plain(other).rpartition("/")[2] in past}
    told = _started_by_the_game(root, {_plain(name): entry for name, entry in classes.items()})
    by_game = {name for name, relative in files.items() if _plain(name) in told or _MOD_PLUGIN_CLASS.search(texts[relative])}
    exposed = _reached_without_a_guard(classes, by_game, prefixes)
    return sorted(files[name] for name in exposed if classes[name].uses_library and _plain(name).replace("/", ".") not in optional)


def _class_of_each_file(texts: dict[str, str]) -> dict[str, str]:
    """{the full name of a file's class, as the JVM writes it: the file}. A second file of the same class gets `~` and its path: a loose
    script and the source of a jar are both there, and either may be the one that uses the library."""
    files: dict[str, str] = {}
    for relative, text in texts.items():
        package = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.MULTILINE)
        name = f"{package.group(1).replace('.', '/')}/{Path(relative).stem}" if package else Path(relative).stem
        files[name if name not in files else f"{name}~{relative}"] = relative
    return files


def _plain(name: str) -> str:
    return name.partition("~")[0]

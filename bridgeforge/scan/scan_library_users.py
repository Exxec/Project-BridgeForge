"""Which of a mod's classes use a library with no sign of a guard (split out of scan_libraries.py, 106.3)."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from .scan_classfile import _iter_jar_class_files, _parse_class_file
from .scan_javatext import _blank_java_comments
from .scan_guard_flow import CALLED_ON_A_SCRIPT, CERTAIN, PRESENCE, UNCLEAR, _closing
from .scan_library_guards import (
    calls_outside_guard, false_flags, guards_what_it_uses, library_calls_outside_guard, library_names, library_packages, loads_only_with_library,
    plain_use_of_library, presence_asked, with_probed_names)
from .scan_supertypes import source_types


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


def probe_markers(library: str) -> tuple[str, ...]:
    """What the name of a class holds that a mod probes for the library with. AshLib, CMUtils and BoxUtil have their packages only."""
    return (*LIBRARY_PROBE_MARKERS.get(library, ()), *library_packages(library))


_PRESENCE_PROBE = re.compile(r'\b(?:loadClass|forName)\s*\(\s*"([^"]+)"')


_CATCHES = re.compile(r"catch\s*\(\s*(?:final\s+)?(?:[\w.]+\s*\|\s*)*(?:java\.lang\.)?(?:NoClassDefFoundError|LinkageError|Throwable|Error)\b")


def shows_a_guard(text: str, library: str, dependency_id: str) -> bool:
    """The source, its comments blanked, asks for this library somewhere or catches that it is missing: see `_unguarded_library_users`."""
    return _asks_for(text, library, dependency_id) or _CATCHES.search(text) is not None


def _asks_for(text: str, library: str, dependency_id: str, other_flags: Iterable[str] = ()) -> bool:
    """`other_flags`: names that hold the library's and say nothing of its presence, here or in the class that has them."""
    markers = probe_markers(library)
    asked = presence_asked(text, _blank_java_comments(text, strings=True), dependency_id)
    own = _classes_written(text, library)
    nothing = {*other_flags, *false_flags(text, library, dependency_id, markers)}
    only_installed = "getAvailableModsCopy" in text and "getEnabledModsCopy" not in text  # the installed mods, enabled or not (RC8-124)
    return bool(PRESENCE in asked or not only_installed and any(f'"{dependency_id}"' in condition for condition in _conditions(text)) or re.search(r'\bisModEnabled\s*\(\s*"' + re.escape(dependency_id) + r'"\s*\)', text, re.IGNORECASE)
                or any(any(m.lower() in name.lower() for m in markers) for name in _PRESENCE_PROBE.findall(text))
                or any(_speaks_of(condition, own, library, dependency_id, nothing) for condition in _conditions(asked)))


_LONGEST_CONDITION = 4000  # characters: braces that do not balance are no condition


def _conditions(text: str) -> Iterator[str]:
    """What stands in the parentheses of every `if`: until 106.3 the statement after it counted too, so `if (ready) ShaderLib.init();`
    was a check for ShaderLib."""
    blank = _blank_java_comments(text, strings=True)
    for match in re.finditer(r"\bif\s*\(", blank):
        yield text[match.end():match.end() - 1 + _closing(blank[match.end() - 1:match.end() + _LONGEST_CONDITION], 0, "()")]


def _classes_written(text: str, library: str) -> re.Pattern:
    """A member of one of the library's own classes, however the source names it: imported, in full, or by an import of its package."""
    packages = library_packages(library)
    simple = {name for package, name in _IMPORT.findall(text) if f"{package}.{name}".startswith(packages)}
    whole = any(f"{package}.".startswith(packages) for package in re.findall(r"^\s*import\s+([\w.]+)\.\*\s*;", text, re.M))
    names = [*(re.escape(package) + r"[\w.]*" for package in packages), *(rf"{re.escape(name)}\s*\." for name in sorted(simple)),
             *([r"[A-Z]\w*\s*\."] if whole else [])]
    return re.compile(rf"(?<![\w.\"])(?:{'|'.join(names)})") if names else re.compile(r"(?!)")


def _speaks_of(condition: str, own: re.Pattern, library: str, dependency_id: str, nothing: set[str]) -> bool:
    """The condition holds a flag named after the library, and none of `nothing`. A call on the library's `own` class asks nothing."""
    names = re.compile(rf"\w*(?:{library_names(library, dependency_id)})\w*", re.IGNORECASE)
    return any(name not in nothing for name in names.findall(own.sub("", condition)))


def _unguarded_library_users(root: Path, source_hits: list[str], library: str, dependency_id: str, every_hit_guarded: bool = False,
                             reached: Reached | None = None) -> tuple[list[str], list[str]]:
    """(source files that plainly use it unguarded, mod plugins whose guard this could not follow). Source files that use a library with no sign of a guard: no isModEnabled(<id>), no loadClass/forName probe, no catch of
    NoClassDefFoundError/LinkageError/Throwable, and no `if (...)` condition naming the library or its id (a flag the plugin
    set from its own probe). A probe elsewhere in the mod does not protect such a file: Free Stars Union's AicModPlugin probes
    ShaderLib in a try/catch, yet aic_temporalstats built a StandardLight in combat and stopped the game with
    NoClassDefFoundError (GRP3A-20261006). `every_hit_guarded`: the caller found a check in, or a good reason for, every file, so only a mod
    plugin's calls outside its own check count.

    `reached` (`sources_reached`): a file with no check of its own is unguarded where code without a check leads to it from the game, and
    unclear where that cannot be told. Without it a wrapper that only guarded code calls made the library required (106.3)."""
    markers = probe_markers(library)
    unguarded: list[str] = []
    unclear: list[str] = []
    certain, perhaps, flags = reached if reached is not None else Reached(set(), set(), set())
    own = source_types(root).keys()
    for relative in source_hits:
        try:
            text = with_probed_names(_blank_java_comments((root / relative).read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue  # `unreadable-source` reports it
        if relative in certain:
            unguarded.append(relative)
        elif not _MOD_PLUGIN_CLASS.search(text):
            unclear += [relative] if relative in perhaps else []
        else:
            # A probe in the mod plugin does not cover a call outside any guarding block: onApplicationLoad runs at every start.
            # Only the mod plugin: a helper class's call is usually guarded by its caller, which this textual check cannot see
            # (a sweep of 300 workspaces found 3 such false hits in shader and ship system classes, 2026-10-11).
            # Its own words need not name the library: `if (Helper.glows()) ShaderLib.init();` may be a check, and is no certain use (106.3).
            answer = library_calls_outside_guard(text, library, dependency_id, markers, own, flags)
            unguarded += [relative] if answer == CERTAIN else []
            unclear += [relative] if answer == UNCLEAR else []
    return unguarded, unclear


_MOD_PLUGIN_CLASS = re.compile(r"\bextends\s+(?:[\w.]+\.)?BaseModPlugin\b")


_MISSING_CLASS_CATCHES = {"java/lang/NoClassDefFoundError", "java/lang/LinkageError", "java/lang/Throwable", "java/lang/Error"}


@dataclass
class _JarClass:
    """One top-level class of the mod's jars, its nested classes folded in."""
    uses_library: bool = False
    guarded: bool = False
    names: set[str] = field(default_factory=set)  # the top-level classes it refers to
    parents: set[str] = field(default_factory=set)  # its superclass and interfaces
    past_its_guard: dict[str, str] = field(default_factory=dict)  # {one of `names` it also uses where its check does not stand: how sure that is}
    asks: bool = False  # it has the library's id, or the name of one of its classes, as a string


def _jar_classes_by_use(root: Path, library: str, dependency_id: str, prefixes: tuple[str, ...]) -> dict[str, _JarClass]:
    markers = [m.lower() for m in probe_markers(library)]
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
        entry.asks |= dependency_id.lower() in strings or any("." in s and m in s for s in strings for m in markers)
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


def jar_shows_a_check(root: Path, library: str, dependency_id: str, prefixes: tuple[str, ...]) -> bool:
    """A jar class asks for the library, or catches that it is missing where it uses it. Where the check stands, nothing here can tell."""
    classes = _jar_classes_by_use(root, library, dependency_id, prefixes)
    return any(entry.asks or entry.guarded and entry.uses_library for entry in classes.values())


def jar_users_without_source(root: Path, library: str, dependency_id: str, prefixes: tuple[str, ...], optional: set[str]) -> list[str]:
    """Jar classes with no source in the mod that use the library and may run without it (review 106.3 area 3, 2026-12-28).

    The mod's sources cannot speak for such a class. It is named when neither it nor the classes that lead to it show a guard:
    one that only guarded classes refer to is reached only behind their checks. `optional`: classes only the library loads. So is a
    class of one of the library's own types that no class and no data the game reads names: the library's config names it (United
    Aurora Federation's bombardments and Magellan's ExileSector, 2026-12-28)."""
    classes = _jar_classes_by_use(root, library, dependency_id, prefixes)
    if any(name.startswith(prefixes) for name in classes):
        return []  # the jar brings the library's classes along
    exposed, _reached = _reached_without_a_guard(classes, _started_by_the_game(root, classes), prefixes)
    with_source = {f"{one.package}.{one.name}" if one.package else one.name for ones in source_types(root).values() for one in ones}
    dotted = {name.replace("/", ".") for name in exposed if classes[name].uses_library}
    return sorted(dotted - with_source - optional)


def _reached_without_a_guard(classes: dict[str, _JarClass], by_game: set[str], prefixes: tuple[str, ...]) -> tuple[set[str], set[str]]:
    """(Without a guard of its own, all) of what is reached with no guard on the way: a class the game is told of or that nothing refers to, then what it refers to. A plugin whose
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
        # A class cannot load before the one it extends, whatever it asks later.
        stack += [ref for ref in ({*classes[name].past_its_guard, *classes[name].parents} if classes[name].guarded else classes[name].names) if ref in classes]
    return exposed, seen


_IMPORT = re.compile(r"(?:^|(?<=;))\s*import\s+([\w.]+)\.(\w+)\s*;", re.M)


class Reached(NamedTuple):
    """How the game gets to a mod's sources that use a library."""
    certain: set[str]  # a class the game starts leads there through no class with a check
    perhaps: set[str]  # nothing seen on the way, or in the file, is a check that stands before the use
    false_flags: set[str]  # named after the library, and set from something else


def sources_reached(root: Path, source_hits: list[str], library: str, dependency_id: str, prefixes: tuple[str, ...], optional: set[str]) -> Reached:
    """The source files that use the library, show no check for it and may run without it (106.3, 2027-01-01).

    One check somewhere in a mod said "guarded" for all of it, and the owner's rule for safely checked libraries then accepted a file
    that no check protects. A file with no check of its own is still fine when only files that have one lead to it (CJY's Toy Box: the
    callers ask `Plugin.hasShaderLib`, the wrapper does not), and when only the library loads it (`optional`, a type of the library)."""
    texts: dict[str, str] = {}
    for source in sorted(root.rglob("*.java")):
        if "disabled_files" not in source.relative_to(root).parts:
            try:
                texts[source.relative_to(root).as_posix()] = with_probed_names(_blank_java_comments(source.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue  # `unreadable-source` reports it
    files = _class_of_each_file(texts)
    by_simple_name: dict[str, set[str]] = {}
    for name in files:
        by_simple_name.setdefault(_plain(name).rpartition("/")[2], set()).add(name)
    markers = probe_markers(library)
    flags = {name for text in texts.values() for name in false_flags(text, library, dependency_id, markers)}
    classes: dict[str, _JarClass] = {}
    doubtful: set[str] = set()  # the classes that ask for the library, and use it where no check is seen to stand
    knows: set[str] = set()  # the classes that could tell another one whether the library is there
    for name, relative in files.items():
        text = texts[relative]
        words = set(re.findall(r"\w+", _IMPORT.sub("", _blank_java_comments(text, strings=True))))  # an import or a string runs nothing
        uses, asks = relative in source_hits, _asks_for(text, library, dependency_id, flags)
        behind = uses and (asks or _CATCHES.search(text) is not None) and guards_what_it_uses(text, library, dependency_id, markers, flags)
        # A catch is a guard only around the calls themselves: `try { foo(); } catch (Throwable t) { }` says nothing of the next line. Nor
        # can any check in a class stand before the library type it extends.
        guarded = (asks or _CATCHES.search(text) is not None and (not uses or behind)) and not (
            uses and loads_only_with_library(text, library, dependency_id, markers))
        doubtful |= {name} if uses and guarded and not behind else set()
        knows |= {name} if asks or names_the_library(text, library, dependency_id) else set()
        classes[name] = _JarClass(uses, guarded, {other for word in words & by_simple_name.keys() for other in by_simple_name[word]} - {name},
                                  {key for parent in _parents(text) for key in by_simple_name.get(parent.rpartition("/")[2], {parent})} - {name})
    past = {name: _past_its_guard(texts[files[name]], entry, {_plain(other).rpartition("/")[2] for other in entry.names}, library, dependency_id, flags)
            for name, entry in classes.items() if entry.guarded}
    # A class that asks may still use the library, or a class that does, where it does not ask: such a one is followed too (fourth review).
    open_ones = {name for name, entry in classes.items() if not entry.guarded} | doubtful
    while more := {name for name, ways in past.items() if name not in open_ones and ways.keys() & open_ones and any(classes[other].uses_library or other in past for other in ways.keys() & open_ones)}:
        open_ones |= more
    for name, ways in past.items():
        classes[name].past_its_guard = {other: sure for other, sure in ways.items() if other in open_ones}
    told = _started_by_the_game(root, {_plain(name): entry for name, entry in classes.items()})
    by_game = {name for name, relative in files.items() if _plain(name) in told or _MOD_PLUGIN_CLASS.search(texts[relative])}
    exposed, reached = _reached_without_a_guard(classes, by_game, prefixes)
    _spread(knows, classes)
    in_jars = {name.rpartition("/")[2] for name, entry in _jar_classes_by_use(root, library, dependency_id, prefixes).items() if entry.asks or entry.guarded}
    certain, started = set[str](), dict[str, frozenset[str]]()
    stack = [(name, CALLED_ON_A_SCRIPT) for name in sorted(by_game) if not classes[name].guarded]
    while stack:
        name, methods = stack.pop()
        if name in started and methods <= started[name]:
            continue
        started[name] = methods = methods | started.get(name, frozenset())
        entry, text = classes[name], texts[files[name]]
        onward = {ref for ref in entry.names if ref in classes and not classes[ref].guarded}
        # `if (Helper.glows()) Lights.add();` may be a check where the mod's Helper knows of the library (106.3).
        may_ask = name in knows or bool(entry.names & knows) or any(re.search(rf"\b{re.escape(other)}\b", text) for other in in_jars - {_plain(name).rpartition("/")[2]})
        if entry.uses_library and plain_use_of_library(text, library, dependency_id, markers, methods, not may_ask):
            certain.add(name)
        if may_ask:
            sure = _past_its_guard(text, entry, {_plain(ref).rpartition("/")[2] for ref in onward}, library, dependency_id, flags, methods)
            onward = {ref for ref in onward if sure.get(ref) == CERTAIN or ref in entry.parents}
        stack += [(ref, _called_on(_plain(ref).rpartition("/")[2], text, ref in entry.parents)) for ref in onward]

    def using(names: set[str]) -> set[str]:
        return {files[name] for name in names if classes[name].uses_library and _plain(name).replace("/", ".") not in optional}

    return Reached(using(certain), using(exposed | doubtful & reached), flags)


def _called_on(simple: str, text: str, parent: bool) -> frozenset[str]:
    """The methods `text` calls on its parent or on another class, as far as the names say: one it makes an object of may be handed to the
    game, or called through a variable. `U.clamp(1f)` says nothing of what the utility's other methods do (third review, 2027-01-01)."""
    if parent or re.search(rf"\bnew\s+{re.escape(simple)}\b", text):
        return CALLED_ON_A_SCRIPT | set(re.findall(r"(\w+)\s*\(", text))
    return frozenset(re.findall(rf"(?<![\w.]){re.escape(simple)}\s*\.\s*(\w+)\s*\(", text))


def names_the_library(text: str, library: str, dependency_id: str) -> bool:
    """A string holds its id, or a name of one of its classes or packages, or the beginning of one: a helper may be asked with it."""
    begins = tuple(package.rstrip(".") for package in library_packages(library))
    said = re.findall(r'"([^"\\\n]+)"', text)
    return any(word.lower() == dependency_id.lower() or any(marker.lower() in word.lower() for marker in probe_markers(library))
               or "." in word and any(begin.startswith(word.rstrip(".")) for begin in begins) for word in said)


def _past_its_guard(text: str, entry: _JarClass, users: set[str], library: str, dependency_id: str, flags: set[str],
                    started: frozenset[str] = frozenset()) -> dict[str, str]:
    """{one of the classes `entry` refers to, of the simple names `users`, that it uses outside any check: how sure that is}."""
    past = calls_outside_guard(text, library, dependency_id, probe_markers(library), sorted(users), flags, started) if users else {}
    return {other: past[simple] for other in entry.names if (simple := _plain(other).rpartition("/")[2]) in past}


def _spread(knows: set[str], classes: dict[str, _JarClass]) -> None:
    """Add to `knows` every class that refers to one in it, and so on: `Helper.glows()` may hand on what another class found out."""
    refers: dict[str, set[str]] = {}
    for name, entry in classes.items():
        for other in entry.names:
            refers.setdefault(other, set()).add(name)
    stack = [*knows]
    while stack:
        found = refers.get(stack.pop(), set()) - knows
        knows |= found
        stack += found


_FIRST_HEADER = re.compile(r"\b(?:class|interface|enum)\s+\w+([^{;]*)\{")


def _parents(text: str) -> set[str]:
    """What the source's own class extends and implements, as the JVM writes it where the source says the package."""
    imported = {simple: f"{package}.{simple}" for package, simple in _IMPORT.findall(text)}
    header = _FIRST_HEADER.search(_blank_java_comments(text, strings=True))
    written = re.findall(r"(?<![\w.])[\w.]+", re.sub(r"<[^{}]*?>", "", header.group(1))) if header else []
    return {imported.get(name, name).replace(".", "/") for name in written if name not in ("extends", "implements")}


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

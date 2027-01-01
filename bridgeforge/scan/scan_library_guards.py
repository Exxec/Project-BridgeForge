"""Whether a mod plugin calls a library also without the library: the blocks, conditions and early exits around each call (106.3).

Textual, one file at a time, so it gives three answers. Only a call in plain sight, in a method the game itself calls, is CERTAIN and
may reach the automatic fixer. A call this cannot follow is UNCLEAR: the second review (2026-12-31) found fourteen ordinary ways of
writing a guard that a yes-or-no answer took for none, and the fixer then made the library required."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from .scan_common import BUNDLED_LIBRARY_PACKAGE_PREFIXES
from .scan_guard_flow import (
    CERTAIN, GUARDED, PRESENCE, UNCLEAR, _CLASS_HEADER, _declares, _Flow, _in_the_files_class, _own_names, _place, _swallowed)
from .scan_javatext import _blank_java_comments


_PROBE = re.compile(r'\b(?:loadClass|forName)\s*\(\s*"([^"]+)"')
_IMPORT_LINE = re.compile(r"(?:^|(?<=;))\s*import\s+([\w.]+)\.(\w+)\s*;", re.M)
_OTHER_IMPORT = re.compile(r"(?:^|(?<=;))\s*import\s+(static\s+)?([\w.]+)\.(\w+|\*)\s*;", re.M)
_IN_FULL = re.compile(r"(?<![\w.])([a-z_]\w*(?:\.[a-z_]\w*)*)\.([A-Z]\w*)")
_BARE_TYPE = re.compile(r"(?<![\w.])([A-Z]\w*)\s*\.|\bnew\s+([A-Z]\w*)\b")
_JAVA_LANG = frozenset("Global Boolean Byte Character Class Double Enum Error Exception Float Integer Long Math Number Object Runtime RuntimeException Short String StringBuilder System Thread".split())
_CONSTANT = re.compile(r'\bString\s+(\w+)\s*=\s*("[^"\\\n]*")\s*;')
_PROBED_NAME = re.compile(r"(\b(?:loadClass|forName)\s*\(\s*)(?:\w+\s*\.\s*)?(\w+)(?=\s*[,)])")
_IMPORT_LINES = re.compile(r"(?:^|(?<=;))\s*(?:import|package)\b[^;\n]*;", re.M)
_EQUALS_ID = r'\bequals(?:IgnoreCase)?\s*\(\s*{own}\s*\)|{own}\s*\.\s*equals(?:IgnoreCase)?\s*\([^()]*(?:\(\s*\))?\s*\)'
_OTHER_MOD = "otherModIsOn"  # as long as isModEnabled, so that no offset moves


# Nexerelin was Exerelin: GMDA's and the Templars' `isExerelin` (2027-01-01). Only as a flag: `ExerelinSetupData` is a class of its own.
_OLDER_FLAGS = {"Nexerelin": (r"(?:is|has|have|use|with)_?Exerelin",)}


def library_names(library: str, dependency_id: str) -> str:
    """The pattern of a name that speaks of the library: one holding its mod id or its own name (`hasGraphicsLib`)."""
    return "|".join(sorted({re.escape(dependency_id), re.escape(library.replace(" ", "")), *_OLDER_FLAGS.get(library, ())}))


def library_packages(library: str) -> tuple[str, ...]:
    """How the full name of one of the library's classes begins, as a source writes it. Kotlin, which LazyLib carries, is never written so."""
    return tuple(prefix.replace("/", ".") for prefix in BUNDLED_LIBRARY_PACKAGE_PREFIXES.get(library, ()) if not prefix.startswith("kotlin"))


def with_probed_names(text: str) -> str:
    """The source with `loadClass(NAME)` written as `loadClass("...")` where the source itself says what NAME is, and says one thing only."""
    said: dict[str, set[str]] = {}
    for name, value in _CONSTANT.findall(text):
        said.setdefault(name, set()).add(value)
    constants = {name: value for name, (value, *others) in said.items() if not others}
    return _PROBED_NAME.sub(lambda m: m.group(1) + constants[m.group(2)] if m.group(2) in constants else m.group(), text) if constants else text


def presence_asked(text: str, code: str, dependency_id: str) -> str:
    """`code` with the other ways to ask for a mod written as `isModEnabled()`, every offset kept: `getModSpec("<id>") != null`, and
    `spec.getId().equals("<id>")` in a loop over the enabled mods (106.3). `getModSpec` looks among the enabled mods only, and
    `getAvailableModsCopy` holds every installed one (RC8-124), so a loop over those asks nothing."""
    own = rf'"{re.escape(dependency_id)}"'
    enabled = ["getEnabledModsCopy", *re.findall(r"\b(\w+)\s*=[^;=]*\bgetEnabledModsCopy\s*\(", text)]
    over_enabled = re.compile(rf"\b(?:{'|'.join(enabled)})\b")
    for match in re.finditer(rf'\bgetModSpec\s*\(\s*{own}\s*\)|' + _EQUALS_ID.replace("{own}", own), text):
        loop = re.match(r"[^{;]*", text[text.rfind("for", 0, match.start()):match.start()]) if "getModSpec" not in match.group() else None
        if len(match.group()) >= len(PRESENCE) and (loop is None or over_enabled.search(loop.group())):
            code = code[:match.start()] + PRESENCE.ljust(len(match.group())) + code[match.end():]
    return code


def _names_library(name: str, markers: tuple[str, ...]) -> bool:
    return any(marker.lower() in name.lower() for marker in markers)


class _Source(_Flow):
    """One source: what it says of the library's presence, and which places run without it."""

    def __init__(self, text: str, library: str, dependency_id: str, markers: tuple[str, ...], users: tuple[str, ...] = (), own: Iterable[str] = (),
                 false_flags: Iterable[str] = ()) -> None:
        code = _blank_java_comments(text, strings=True)
        super().__init__(text, code, false_flags)
        self.markers, self.packages = markers, library_packages(library)
        self.of_library = sorted({m.group(2) for m in _IMPORT_LINE.finditer(text) if f"{m.group(1)}.{m.group(2)}".startswith(self.packages)})
        self.of_library += sorted({m.group() for m in _IN_FULL.finditer(_IMPORT_LINES.sub(lambda m: " " * len(m.group()), code)) if m.group().startswith(self.packages)})
        self.inherits = self._learn_heirs(code)
        self.types = [*self.of_library, *users]  # `users`: the mod's own classes that stand for it
        self._learn_loose_imports(text, code, own)
        names = library_names(library, dependency_id)
        for call in re.finditer(r"\bisModEnabled\s*\(([^()]*)\)", text):
            if not re.search(names, call.group(1), re.IGNORECASE):  # another mod's presence says nothing of this one
                code = code[:call.start()] + _OTHER_MOD + code[call.start() + len(_OTHER_MOD):]
        self.code = code = presence_asked(text, code, dependency_id)
        imported = "".join(rf"(?!{re.escape(name)}\b)" for name in self.types)  # the library's own class is no flag
        self._presence = re.compile(rf"(?<![\w.])(?:\w+(?:\([^()]*\))?\.)*{imported}(\w*(?:{names})\w*)(?:\([^()]*\))?(?![\w.(])", re.IGNORECASE)
        self._itself = re.compile(rf"(?:\w+\.)*(?:{names})", re.IGNORECASE)
        self._learn()

    def _probes(self, opening: int, closing: int) -> Iterator[int]:
        return (m.end() for m in _PROBE.finditer(self.text, opening, closing) if _names_library(m.group(1), self.markers))

    def _learn_heirs(self, code: str) -> bool:
        """Whether the file's own class extends or implements a type of the library: no check inside it can run before it loads. A nested
        class that does stands for the library itself."""
        if not self.of_library:
            return False
        names = re.compile(rf"(?<![\w.])(?:{_any_of(self.of_library)})\b")
        heirs = [(at, name) for at, (name, header) in enumerate(_CLASS_HEADER.findall(code))
                 if names.search(re.sub(r"^.*?\b(?=extends\b|implements\b)", "", header, flags=re.S)) and re.search(r"\b(?:extends|implements)\b", header)]
        self.of_library += [name for at, name in heirs if at]
        return any(at == 0 for at, _name in heirs)

    def _learn_loose_imports(self, text: str, code: str, own: Iterable[str]) -> None:
        """What `import static pkg.ShaderLib.init;` and `import pkg.*;` bring: bare calls, and names that only may be the library's."""
        loose = [m for m in _OTHER_IMPORT.finditer(text) if m.group(1) and f"{m.group(2)}.".startswith(self.packages)]
        self.methods = sorted({m.group(3) for m in loose if m.group(3) != "*"})
        self.every_static = any(m.group(3) == "*" for m in loose)
        known = {m.group(2) for m in _IMPORT_LINE.finditer(text)} | _JAVA_LANG | set(re.findall(r"\b(?:class|interface|enum)\s+(\w+)", code)) | set(own)
        # MagicLib's old classes share a package with other mods' own: only the names that begin as the library's do.
        whole = [m.group(2) for m in _OTHER_IMPORT.finditer(text) if not m.group(1) and m.group(3) == "*"]
        bare = {name for m in _BARE_TYPE.finditer(code) for name in m.groups() if name} - known if whole else set[str]()
        self.perhaps = sorted(name for name in bare if any(f"{package}.{name}".startswith(self.packages) for package in whole))


def calls_outside_guard(text: str, library: str, dependency_id: str, markers: tuple[str, ...], users: list[str], false_flags: Iterable[str] = (),
                        started: frozenset[str] = frozenset()) -> dict[str, str]:
    """{one of `users`, classes of the mod that use the library: CERTAIN where the source in `text` uses it with nothing in the way,
    UNCLEAR where something is that could be a check}, without those it uses only behind a check. Whoever calls the source's methods."""
    source = _Source(text, library, dependency_id, markers, tuple(users), false_flags=false_flags)
    return {name: answer for name in users if (answer := _answer(source, _usage(re.escape(name)), started)) != GUARDED}


def plain_use_of_library(text: str, library: str, dependency_id: str, markers: tuple[str, ...], started: frozenset[str], any_way: bool) -> bool:
    """The class in `text` needs the library as soon as it loads, or uses it, once one of the methods `started` runs, with nothing in the
    way that could be a check. `any_way`: no class it knows asks for the library, so nothing in the way is one."""
    source = _Source(text, library, dependency_id, markers)
    return source.inherits or CERTAIN in _answers(source, started, any_way)


def guards_what_it_uses(text: str, library: str, dependency_id: str, markers: tuple[str, ...], false_flags: Iterable[str] = ()) -> bool:
    """Every use of the library in `text` stands behind a check, and there is one to be seen, or the source only asks: it has the name of one
    of the library's classes in a string and nowhere in its code."""
    source = _Source(text, library, dependency_id, markers, false_flags=false_flags)
    seen = source.every_static or source.perhaps or any(usage.search(source.code) for usage in _usages(source))
    if not seen and not any(re.search(rf"\b{re.escape(name)}\b", _IMPORT_LINES.sub("", source.code)) for name in source.of_library):
        return True
    return bool(seen) and library_calls_outside_guard(text, library, dependency_id, markers, false_flags=false_flags) == GUARDED


def loads_only_with_library(text: str, library: str, dependency_id: str, markers: tuple[str, ...]) -> bool:
    return _Source(text, library, dependency_id, markers).inherits


def library_calls_outside_guard(text: str, library: str, dependency_id: str, markers: tuple[str, ...], own: Iterable[str] = (), false_flags: Iterable[str] = ()) -> str:
    """Whether the mod plugin in `text` (no comments) uses a class it imports from the library (`ShaderLib.init()`, `new StandardLight(...)`)
    also without it. Neutrino's NCModPlugin probed ShaderLib in a static block yet called ShaderLib.init() unguarded in
    onApplicationLoad, which stopped the game at startup without GraphicsLib (SMOKE-neu-20261011). A call in a helper method counts
    where the helper is called (Better Colonies asks first and then calls its helper, 2026-12-31). `own`: the mod's own classes, which no import of a whole
    package of the library brings."""
    source = _Source(text, library, dependency_id, markers, own=own, false_flags=false_flags)
    sure = _answers(source)
    if source.inherits or CERTAIN in sure:
        return CERTAIN
    # `import pkg.*;` does not say which names are the library's: such a use in plain sight is read by a person, never by the fixer.
    unsure = source.every_static or source.perhaps and _answer(source, _usage(_any_of(source.perhaps))) != GUARDED
    return UNCLEAR if unsure or UNCLEAR in sure else GUARDED


def false_flags(text: str, library: str, dependency_id: str, markers: tuple[str, ...]) -> set[str]:
    """The names in `text` that hold the library's name and say nothing of its presence: a setting of the mod's own
    (`useGraphicsLib = getBoolean(...)`), a constant, `shaderLibReady` set after the first use (third review, 2027-01-01)."""
    return _Source(text, library, dependency_id, markers).false_flags


def stops_without_library(text: str, library: str, dependency_id: str, markers: tuple[str, ...]) -> bool | None:
    """Whether the mod plugin in `text` throws when the library is missing, so that the game does not start: None where nothing in it throws
    for that reason, False where the throw is caught again or no start leads to it."""
    source = _Source(text, library, dependency_id, markers)
    source.exposed(re.compile(r"(?!)"))
    waiting, followed = list(source.stops.values()), set[str]()
    while waiting:
        use = waiting.pop()
        if _swallowed(source.code, use):
            continue
        method, by_game, _plain = _place(source.code, use)
        if by_game:
            return True
        if method is not None and method not in followed:
            followed.add(method)
            waiting += source.exposed(re.compile(rf"(?<![\w.])(?:this\.)?{re.escape(method)}\s*\("))
    return False if source.stops else None


def _any_of(names: list[str]) -> str:
    return "|".join(re.escape(name) for name in names)


def _usage(names: str) -> re.Pattern:
    """Where running code needs one of the classes: a member, a new one, a cast, `instanceof`. A field's or a parameter's type does not."""
    return re.compile(rf"(?<![\w.])(?:{names})\s*(?:\.|::)|\bnew\s+(?:{names})\b|\(\s*(?:{names})\s*(?:\[\s*\]\s*)*\)\s*[\w(\"!~]|\binstanceof\s+(?:{names})\b")


def _usages(source: _Source) -> list[re.Pattern]:
    """The library's own classes, and what `import static` brings: a method where it is called, a constant wherever it stands."""
    constants = [name for name in source.methods if name.isupper()]
    called = [name for name in source.methods if not name.isupper()]
    return ([_usage(_any_of(source.of_library))] if source.of_library else []) + (
        [re.compile(rf"(?<![\w.])(?:{_any_of(called)})\s*\(")] if called else []) + (
        [re.compile(rf"(?<![\w.])(?:{_any_of(constants)})\b")] if constants else [])


def _answers(source: _Source, started: frozenset[str] | None = None, any_way: bool = False) -> list[str]:
    return [_answer(source, usage, started, any_way) for usage in _usages(source)]


def _answer(source: _Source, usage: re.Pattern, started: frozenset[str] | None = None, any_way: bool = False) -> str:
    """`started`: the methods known to be called on the file's class, for one that is no mod plugin; its fields and constructors run too."""
    waiting = [(use, True) for use in source.exposed(usage)]
    answer = GUARDED
    followed: set[tuple[str, bool]] = set()
    while waiting:
        use, sure = waiting.pop()
        method, by_game, plain = _place(source.code, use)
        plain = plain or any_way
        if by_game or started is not None and _in_the_files_class(use) and (method is None or method in started or method in _own_names(source.code)):
            if sure and plain:
                return CERTAIN
            answer = UNCLEAR
        elif method is None:
            answer = UNCLEAR
        elif (method, sure and plain) not in followed:
            followed.add((method, sure and plain))
            owners = "|".join({"this", *re.findall(r"\bclass\s+(\w+)", source.code)})
            call = re.compile(rf"(?<![\w.])(?:(?:{owners})\.)?{re.escape(method)}\s*\(")
            waiting += [(one, sure and plain) for one in source.exposed(call)]
            if not any(not _declares(source.code, match.end() - 1) for match in call.finditer(source.code)):
                answer = UNCLEAR  # called from another file
    return answer


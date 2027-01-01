"""Whether a mod plugin calls a library also without the library: the blocks, conditions and early exits around each call (106.3).

Textual, one file at a time, so it gives three answers. Only a call in plain sight, in a method the game itself calls, is CERTAIN and
may reach the automatic fixer. A call this cannot follow is UNCLEAR: the second review (2026-12-31) found fourteen ordinary ways of
writing a guard that a yes-or-no answer took for none, and the fixer then made the library required."""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .scan_javatext import _blank_java_comments, _needs_other_mod

CERTAIN, UNCLEAR, GUARDED = "certain", "unclear", ""
WITH, WITHOUT, NEITHER = 1, -1, 0  # what a condition says: true only with the library, false only with it, or neither

_CATCHES_MISSING_CLASS = re.compile(r"\b(?:NoClassDefFoundError|LinkageError|Throwable|Error)\b")
_PROBE = re.compile(r'\b(?:loadClass|forName)\s*\(\s*"([^"]+)"')
_IMPORT_LINE = re.compile(r"^\s*import\s+([\w.]+)\.(\w+)\s*;", re.M)
_CATCH = re.compile(r"\s*catch\s*\(([^)]*)\)\s*\{")
_LABEL = re.compile(r"\s*(?:case\b[^:;{}]*|default\s*):(?!:)")
_ELSE = re.compile(r"\s*else\b")
_ASKS = re.compile(r"\s*(if|while|for|switch)\s*(?=\()")
_LEAVES = re.compile(r"\s*(?:return|throw|continue|break)\b")
_OPERATOR = re.compile(r"&&|\|\||\?(?!\s*(?:>|extends\b|super\b|,))|(?<!:):(?!:)|,|->|(?<![=!<>+\-*/%&|^])=(?!=)")
_ASSIGNED = re.compile(r"(?<![\w.])(?:\w+\.)?(\w+)\s*=(?!=)\s*([^;{}]*);")
_RETURNED = re.compile(r"\breturn\b([^;{}]*);")
_SAID = re.compile(r"(?<![\w.])(?:\w+\.)?\w+\s*=(?!=)|\breturn\b")  # where either of the two begins
_BOOLEAN_METHOD = re.compile(r"\bboolean\s+(\w+)\s*\([^)]*\)[^{;]*\{")
_NULL = (re.compile(r"([\w.]+(?:\([^()]*\))?)\s*([!=])=\s*null\b"), re.compile(r"\bnull\s*([!=])=\s*([\w.]+(?:\([^()]*\))?)"))
_OTHER_MOD = "otherModIsOn"  # as long as isModEnabled, so that no offset moves

_TYPE = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)|\bnew\b[^;]*\)\s*$")
_METHOD = re.compile(r"\b(\w+)\s*\([^()]*\)\s*(?:throws\b[^{]*)?$")
_PLUGIN = re.compile(r"\bclass\s+\w+[^{]*\bextends\s+(?:[\w.]+\.)?BaseModPlugin\b")
# The methods of BaseModPlugin (javap of RC10, 2026-12-31).
_CALLED_BY_THE_GAME = frozenset((
    "afterGameSave", "beforeGameSave", "onGameSaveFailed", "onApplicationLoad", "onEnabled", "onGameLoad", "onNewGame", "onNewGameAfterEconomyLoad",
    "pickShipAI", "pickWeaponAutofireAI", "pickDroneAI", "pickMissileAI", "onNewGameAfterTimePass", "configureXStream", "onNewGameAfterProcGen",
    "onDevModeF8Reload", "onAboutToStartGeneratingCodex", "onAboutToLinkCodexEntries", "onCodexDataGenerated"))
_RUNS_ONCE = re.compile(r"\s*(?:static|try\b.*|finally|do|synchronized\b.*|.*(?:=|\])\s*)?\s*", re.S)  # a block that always runs when it is reached
_CHOICE = re.compile(r"\b(?:if|else|while|for|case|default|switch|catch|new)\b[^;]*\{|\b(?:if|else|while|for|case|default|switch)\b|&&|\|\||\?|->")
_MAY_LEAVE = re.compile(r"\b(?:return|throw)\b")


# Nexerelin was Exerelin: GMDA's and the Templars' `isExerelin` (2027-01-01). Only as a flag: `ExerelinSetupData` is a class of its own.
_OLDER_FLAGS = {"Nexerelin": (r"(?:is|has|have|use|with)_?Exerelin",)}


def library_names(library: str, dependency_id: str) -> str:
    """The pattern of a name that speaks of the library: one holding its mod id or its own name (`hasGraphicsLib`)."""
    return "|".join(sorted({re.escape(dependency_id), re.escape(library.replace(" ", "")), *_OLDER_FLAGS.get(library, ())}))


def _names_library(name: str, markers: tuple[str, ...]) -> bool:
    return any(marker.lower() in name.lower() for marker in markers)


def _closing(text: str, opening: int, pair: str) -> int:
    depth = 0
    for index in range(opening, len(text)):
        depth += {pair[0]: 1, pair[1]: -1}.get(text[index], 0)
        if depth == 0:
            return index
    return len(text)


@dataclass
class _Block:
    start: int
    header: str
    outer: _Block | None
    guarded: bool = False
    meaning: int = NEITHER  # what its own plain `if` said
    last_if: int = NEITHER  # what the `if` just before said, for the `else` after it
    leaves: bool = False  # its last statement so far leaves it
    depth: int = 0  # the parentheses open in it
    asked: list[str] = field(default_factory=list)  # its conditions, in order
    at_start: bool = field(init=False)

    def __post_init__(self) -> None:
        self.at_start = self.guarded

    def chain(self) -> list[_Block]:
        """The blocks around it from the outermost type on, itself last."""
        return [*(self.outer.chain() if self.outer and self.outer.outer else []), self]


@dataclass(frozen=True)
class _Use:
    at: int
    statement: int  # where its statement begins
    block: _Block


class _Source:
    """One source: what it says of the library's presence, and which places run without it."""

    def __init__(self, text: str, library: str, dependency_id: str, markers: tuple[str, ...], users: tuple[str, ...] = ()) -> None:
        self.text, self.markers = text, markers  # without comments
        code = _blank_java_comments(text, strings=True)
        self.types = sorted({m.group(2) for m in _IMPORT_LINE.finditer(text) if _names_library(m.group(1) + ".", markers)})
        self.types += users  # the mod's own classes that stand for it
        names = library_names(library, dependency_id)
        for call in re.finditer(r"\bisModEnabled\s*\(([^()]*)\)", text):
            if not re.search(names, call.group(1), re.IGNORECASE):  # another mod's presence says nothing of this one
                code = code[:call.start()] + _OTHER_MOD + code[call.start() + len(_OTHER_MOD):]
        self.code = code
        imported = "".join(rf"(?!{re.escape(name)}\b)" for name in self.types)  # the library's own class is no flag
        self._presence = re.compile(rf"(?<![\w.])(?:\w+(?:\([^()]*\))?\.)*{imported}(\w*(?:{names})\w*)(?:\([^()]*\))?(?![\w.(])", re.IGNORECASE)
        self.values: dict[str, set[bool]] = {}  # {variable or method: its values that need the library}
        self._learned: re.Pattern | None = None
        self._learn()

    def _learn(self) -> None:
        said: dict[str, list[tuple[str, int]]] = {}
        for match in _ASSIGNED.finditer(self.code):
            said.setdefault(match.group(1), []).append((match.group(2).strip(), match.start()))
        for method in _BOOLEAN_METHOD.finditer(self.code):
            for match in _RETURNED.finditer(self.code, method.end(), _closing(self.code, method.end() - 1, "{}")):
                said.setdefault(method.group(1), []).append((match.group(1).strip(), match.start()))
        for _round in range(6):  # a flag copied from a flag
            exposed = {use.at for use in self.exposed(_SAID)}
            values = {name: needs for name, answers in said.items()
                      if (needs := {value for value in (True, False) if self._always_needs(answers, value, exposed)})}
            if values == self.values:
                return
            self.values = values
            self._learned = re.compile(rf"(?<![\w.])(?:\w+\.)?({'|'.join(values)})\b(?:\(\s*\))?") if values else None

    def _always_needs(self, answers: list[tuple[str, int]], value: bool, exposed: set[int]) -> bool:
        asked = [(text, at) for text, at in answers if text != ("false" if value else "true")]
        return bool(asked) and all(at not in exposed or self.needs(text, value) for text, at in asked)

    def needs(self, condition: str, value: bool) -> bool:
        """`condition` can be `value` only with the library."""
        if self._learned is not None:  # `shaders()`, `this.on` and `MyPlugin.on` are `shaders` and `on`
            condition = self._learned.sub(r"\1", condition)
        elif "isModEnabled" not in condition and not self._presence.search(condition):
            return False
        condition = _NULL[0].sub(lambda m: ("!" if m.group(2) == "=" else "") + m.group(1), condition)
        condition = _NULL[1].sub(lambda m: ("!" if m.group(1) == "=" else "") + m.group(2), condition)
        condition = self._presence.sub(lambda m: m.group() if m.group(1) in self.values else "isModEnabled()", condition)
        return _needs_other_mod(condition, value, self.values)

    def exposed(self, usage: re.Pattern) -> list[_Use]:
        """The matches of `usage` that also run without the library."""
        found: list[_Use] = []
        block, boundary = _Block(0, "", None), 0
        for match in re.finditer(r"[{}();]", self.code):
            char, index = match.group(), match.start()
            if char in "()":
                block.depth += 1 if char == "(" else -1
                continue
            if char == ";" and block.depth > 0:  # for (;;)
                continue
            if char == "{":
                block = self._opened(boundary, index, block, usage, found)
            elif char == ";":
                self._statement(boundary, index, block, usage, found)
            else:
                self._read(boundary, index, block, usage, found)  # the end of `{ ShaderLib.a() }`
                block = self._closed(block)
            boundary = index + 1
        return found

    def _read(self, start: int, end: int, block: _Block, usage: re.Pattern, found: list[_Use]) -> tuple[bool, int, list[str], int]:
        """(whether what follows its conditions is guarded, what its last `if` says, its conditions, where the rest begins)."""
        at, asked, meaning = start, [], NEITHER
        while label := _LABEL.match(self.code, at, end):
            block.guarded, at = block.at_start, label.end()  # another way in
        guarded = block.guarded
        if other := _ELSE.match(self.code, at, end):
            guarded, at = guarded or block.last_if == WITHOUT, other.end()
            asked.append("else")
        while ask := _ASKS.match(self.code, at, end):
            closing = min(_closing(self.code, ask.end(), "()"), end)
            self._look(ask.end() + 1, closing, start, block, guarded, usage, found)
            condition = self.code[ask.end() + 1:closing]
            asked.append(ask.group(1))
            if ask.group(1) in ("if", "while"):
                only_with = self.needs(condition, True)
                guarded = guarded or only_with
                meaning = WITH if only_with else WITHOUT if self.needs(condition, False) else NEITHER
            at = min(closing + 1, end)
        self._look(at, end, start, block, guarded, usage, found)
        return guarded, meaning, asked, at

    def _look(self, start: int, end: int, statement: int, block: _Block, guarded: bool, usage: re.Pattern, found: list[_Use]) -> None:
        if not guarded and not re.match(r"\s*import\b", self.code[start:end]):
            found += [_Use(use.start(), statement, block) for use in usage.finditer(self.code, start, end) if not self._asked_first(self.code[start:use.start()])]

    def _statement(self, start: int, end: int, block: _Block, usage: re.Pattern, found: list[_Use]) -> None:
        _guarded, meaning, asked, rest = self._read(start, end, block, usage, found)
        leaves = _LEAVES.match(self.code, rest, end) is not None
        self._after_if(block, meaning, asked, leaves)
        block.leaves = leaves and not asked

    def _after_if(self, block: _Block, meaning: int, asked: list[str], leaves: bool) -> None:
        """`if (!hasLibrary) return;`: the rest of the block has it. After `if (!hasLibrary) ... else if (x) ...`, so has every `else`."""
        if asked == ["if"] and meaning == WITHOUT and leaves:
            block.guarded = True
        block.last_if = WITHOUT if asked[:1] == ["else"] and block.last_if == WITHOUT else meaning

    def _opened(self, start: int, index: int, outer: _Block, usage: re.Pattern, found: list[_Use]) -> _Block:
        header = self.code[start:index]
        if _method_name(header, outer):
            return _Block(index + 1, header, outer, outer.guarded)
        guarded, meaning, asked, _rest = self._read(start, index, outer, usage, found)
        guarded = guarded or re.match(r"\s*try\b", header) is not None and self._try_guards(index)
        return _Block(index + 1, header, outer, guarded, meaning, asked=asked)

    def _closed(self, block: _Block) -> _Block:
        if block.outer is None:
            return block
        block.outer.leaves = False
        self._after_if(block.outer, block.meaning, block.asked, block.leaves)
        return block.outer

    def _try_guards(self, opening: int) -> bool:
        """A `try` block that survives a missing library: a catch takes the error, or the block itself asks for the library's class first,
        so a missing one leaves it before the call."""
        closing = _closing(self.code, opening, "{}")
        if any(_names_library(name, self.markers) for name in _PROBE.findall(self.text[opening:closing])):
            return True
        while (caught := _CATCH.match(self.code, closing + 1)) is not None:
            if _CATCHES_MISSING_CLASS.search(caught.group(1)):
                return True
            closing = _closing(self.code, caught.end() - 1, "{}")
        return False

    def _asked_first(self, before: str) -> bool:
        """The same expression asks for the library and only then goes on: `has && Lib.x()`, `!has || Lib.x()`, `has ? Lib.x()`,
        `!has ? null : Lib.x()` (P9 Colony Group)."""
        return any(self._level_asks(level) for level in _levels(before))

    def _level_asks(self, level: str) -> bool:
        chosen: list[tuple[str, bool]] = []
        start, depth, last = 0, 0, 0
        for match in re.finditer(r"[()]|" + _OPERATOR.pattern, level):
            operator = match.group()
            depth += {"(": 1, ")": -1}.get(operator, 0)
            if depth or operator in ("(", ")", "&&", "||"):
                continue
            if operator == "?":
                chosen.append((level[start:match.start()], True))
            elif operator == ":":
                waiting = [place for place, (_condition, value) in enumerate(chosen) if value]
                if waiting:
                    chosen = [*chosen[:waiting[-1]], (chosen[waiting[-1]][0], False)]
            else:
                chosen = []
            start = last = match.end()
        *skipped, tail = _split_top(level[last:], "||")
        *held, _own = _split_top(tail, "&&")
        return (any(self.needs(_expression(condition), value) for condition, value in chosen)
                or any(self.needs(_expression(part), False) for part in skipped) or any(self.needs(_expression(part), True) for part in held))


def _expression(text: str) -> str:
    return re.sub(r"^\s*return\b", "", text)


def _split_top(text: str, operator: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for index, char in enumerate(text):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0 and text.startswith(operator, index):
            parts.append(text[start:index])
            start = index + len(operator)
    return [*parts, text[start:]]


def _levels(before: str) -> Iterator[str]:
    """What stands left of a place, one piece for each parenthesis still open around it, the innermost first."""
    depth, end = 0, len(before)
    for index in range(len(before) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(before[index], 0)
        if depth < 0:
            yield before[index + 1:end]
            depth, end = 0, index
    yield before[:end]


def _method_name(header: str, outer: _Block) -> str | None:
    """The method, constructor or `None` a block in a type's body is."""
    if outer.outer is None or not _TYPE.search(outer.header) or _TYPE.search(header):
        return None
    method = _METHOD.search(header)
    return method.group(1) if method and "=" not in header[:method.start()].rpartition(")")[2] else None


def calls_outside_guard(text: str, library: str, dependency_id: str, markers: tuple[str, ...], users: list[str]) -> set[str]:
    """Which of `users`, classes of the mod that use the library, the source in `text` also uses where no check of its own stands."""
    source = _Source(text, library, dependency_id, markers, tuple(users))
    return {name for name in users if _answer(source, re.escape(name)) != GUARDED}


def library_calls_outside_guard(text: str, library: str, dependency_id: str, markers: tuple[str, ...]) -> str:
    """Whether the mod plugin in `text` (no comments) uses a class it imports from the library (`ShaderLib.init()`, `new StandardLight(...)`)
    also without it. Neutrino's NCModPlugin probed ShaderLib in a static block yet called ShaderLib.init() unguarded in
    onApplicationLoad, which stopped the game at startup without GraphicsLib (SMOKE-neu-20261011). A call in a helper method counts
    where the helper is called (Better Colonies asks first and then calls its helper, 2026-12-31)."""
    source = _Source(text, library, dependency_id, markers)
    if not source.types:
        return GUARDED
    return _answer(source, "|".join(re.escape(name) for name in source.types))


def _answer(source: _Source, names: str) -> str:
    waiting = [(use, True) for use in source.exposed(re.compile(rf"(?<![\w.])(?:{names})\s*\.|\bnew\s+(?:{names})\b"))]
    answer = GUARDED
    followed: set[tuple[str, bool]] = set()
    while waiting:
        use, sure = waiting.pop()
        method, started_by_game, plain = _place(source.code, use)
        if started_by_game:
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


def _declares(code: str, parenthesis: int) -> bool:
    return re.match(r"\s*(?:throws\b[^{;]*)?\{", code[_closing(code, parenthesis, "()") + 1:]) is not None


def _place(code: str, use: _Use) -> tuple[str | None, bool, bool]:
    """(the method around a use, whether the game itself runs that code, whether nothing stands between its start and the use)."""
    chain = use.block.chain()
    plugin = _PLUGIN.search(chain[0].header) is not None
    at = 1
    while at < len(chain) and re.search(r"\b(?:class|enum|record)\s+\w", chain[at].header):
        at += 1
    inside = chain[at:]
    method = _method_name(inside[0].header, chain[at - 1]) if inside else None
    by_game = plugin and at == 1 and (method is None or method in _CALLED_BY_THE_GAME)
    start = inside[0].start if inside else use.statement
    plain = (all(_RUNS_ONCE.fullmatch(block.header) and not _CHOICE.search(block.header) for block in inside[1 if method else 0:])
             and not _CHOICE.search(code[use.statement:use.at]) and not _MAY_LEAVE.search(code[start:use.statement]))
    return method, by_game, plain

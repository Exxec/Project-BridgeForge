"""Which places of one Java source run only where something was checked first: the blocks, conditions and early exits around each (106.3).

Textual. What counts as the check is written as `isModEnabled()` by the caller: a library that is enabled
(scan_library_guards.py), a system or an entity that was found (scan_null_checks.py). "The library" below is either."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from .scan_javatext import _needs_other_mod

CERTAIN, UNCLEAR, GUARDED = "certain", "unclear", ""
WITH, WITHOUT, NEITHER = 1, -1, 0  # what a condition says: true only with the library, false only with it, or neither
_CATCHES_MISSING_CLASS = re.compile(r"\b(?:NoClassDefFoundError|LinkageError|Throwable|Error)\b")
_CATCH = re.compile(r"\s*catch\s*\(([^)]*)\)\s*\{")
_LABEL = re.compile(r"\s*(?:case\b[^:;{}]*|default\s*):(?!:)")
_ELSE = re.compile(r"\s*else\b")
_ASKS = re.compile(r"\s*(if|while|for|switch)\s*(?=\()")
_LEAVES = re.compile(r"\s*(?:return|(throw)|continue|break)\b|\s*((?:System|Runtime)\b[^;]*\.\s*(?:exit|halt)\s*\()")
_STOPS = re.compile(r"\bthrow\b|\bSystem\s*\.\s*exit\s*\(")
_TAKES_ANY = re.compile(r"\b(?:Exception|RuntimeException|Throwable)\b")
_LEAVES_LAST = re.compile(r"\b(?:return|throw|continue|break)\b[^;{}]*;\s*$")
_OPERATOR = re.compile(r"&&|\|\||\?(?!\s*(?:>|extends\b|super\b|,))|(?<!:):(?!:)|,|->|(?<![=!<>+\-*/%&|^])=(?!=)")
_ASSIGNED = re.compile(r"(?<![\w.])(?:(\w+)\.)?(\w+)\s*[|^]?=(?!=)\s*([^;{}]*);")  # `on |= setting;` makes it true as well
_NEXT_NAME = re.compile(r"\s*(\w+)\s*(?:=(?!=)(.*))?", re.S)  # the second in `boolean debug = false, hasShaders = true;`
_RETURNED = re.compile(r"\breturn\b([^;{}]*);")
_SAID = re.compile(r"(?<![\w.])(?:\w+\.)?\w+\s*[|^]?=(?!=)|\breturn\b")  # where either of the two begins
_CLASS_HEADER = re.compile(r"\b(?:class|interface|enum)\s+(\w+)([^{;]*)\{")
_BOOLEAN_METHOD = re.compile(r"\b[Bb]oolean\s+(\w+)\s*\([^)]*\)[^{;]*\{")
_GIVEN = re.compile(r"\b[Bb]oolean\s+(\w+)\s*(?=[,):])")  # a parameter, the variable of a `for`
_HANDED_ON = re.compile(r"\(([\w\s,.]*)\)\s*->|(?<![\w.])(\w+)\s*->")  # the parameters of a lambda
_NO_BODY = re.compile(r"\b[Bb]oolean\s+(\w+)\s*\([^)]*\)\s*;")  # what an interface asks for: nothing here says what it answers
_NULL = (re.compile(r"([\w.]+(?:\([^()]*\)[\w.]*)*)\s*([!=])=\s*null\b"), re.compile(r"\bnull\s*([!=])=\s*([\w.]+(?:\([^()]*\)[\w.]*)*)"))
PRESENCE = "isModEnabled()"
_TYPE = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)|\bnew\b[^;]*\)\s*$")
_METHOD = re.compile(r"\b(\w+)\s*\([^()]*\)\s*(?:throws\b[^{]*)?$")
_PLUGIN = re.compile(r"\bclass\s+\w+[^{]*\bextends\s+(?:[\w.]+\.)?BaseModPlugin\b")
# The methods of BaseModPlugin (javap of RC10, 2026-12-31).
_CALLED_BY_THE_GAME = frozenset((
    "afterGameSave", "beforeGameSave", "onGameSaveFailed", "onApplicationLoad", "onEnabled", "onGameLoad", "onNewGame", "onNewGameAfterEconomyLoad",
    "pickShipAI", "pickWeaponAutofireAI", "pickDroneAI", "pickMissileAI", "onNewGameAfterTimePass", "configureXStream", "onNewGameAfterProcGen",
    "onDevModeF8Reload", "onAboutToStartGeneratingCodex", "onAboutToLinkCodexEntries", "onCodexDataGenerated"))
# What the game calls on a class it was told of: effect, ship system, hull mod, AI, rule command and every-frame scripts (javap of RC10).
CALLED_ON_A_SCRIPT = _CALLED_BY_THE_GAME | frozenset((
    "advance", "advanceInCombat", "advanceInCampaign", "apply", "unapply", "applyEffectsAfterShipCreation", "applyEffectsBeforeShipCreation",
    "applyEffectsAfterShipAddedToCombatEngine", "applyEffectsToFighterSpawnedByShip", "execute", "init", "onFire", "onHit", "onExplosion", "render",
    "renderInUICoords", "renderInWorldCoords", "processInputPreCoreControls", "defineFleets", "defineMission", "generate", "run"))
_RUNS_ONCE = re.compile(r"\s*(?:static|try\b.*|finally|do|synchronized\b.*|.*(?:=|\])\s*)?\s*", re.S)  # a block that always runs when it is reached
_CHOICE = re.compile(r"\b(?:if|else|while|for|case|default|switch|catch|new)\b[^;]*\{|\b(?:if|else|while|for|case|default|switch)\b|&&|\|\||\?|->")
_MAY_LEAVE = re.compile(r"\b(?:return|throw)\b")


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
    caught: int | None = None  # from this place on a missing library leaves the `try` around it, and the mod goes on
    meaning: int = NEITHER  # what its own plain `if` said
    last_if: int = NEITHER  # what the `if` just before said, for the `else` after it
    leaves: str = ""  # how its last statement so far leaves it: `throw` where the whole mod stops, `made` where it makes what was missing
    depth: int = 0  # the parentheses open in it
    asked: list[str] = field(default_factory=list)  # its conditions, in order
    at_start: bool = field(init=False)

    def __post_init__(self) -> None:
        self.at_start = self.guarded

    def chain(self) -> list[_Block]:
        """The blocks around it from the outermost type on, itself last."""
        blocks: list[_Block] = []
        block: _Block | None = self
        while block is not None and (block.outer or not blocks):
            blocks.insert(0, block)
            block = block.outer
        return blocks


@dataclass(frozen=True)
class _Use:
    at: int
    statement: int  # where its statement begins
    block: _Block


class _Flow:
    """One source: what it says of the library's presence, and which places run without it."""

    def __init__(self, text: str, code: str, false_flags: Iterable[str] = ()) -> None:
        self.text, self.code = text, code  # without comments; `code` without strings too, each offset the same
        self._presence = re.compile(r"(?!)")  # the name of a flag that asks
        self._itself = re.compile(r"(?!)")  # a variable that is called what the library is called
        self.values: dict[str, set[bool]] = {}  # {variable or method: its values that need the library}
        self.false_flags: set[str] = set(false_flags)  # named after the library, and set from something else
        self.stops: dict[int, _Use] = {}  # where the mod throws because the library is missing
        self._cleared: set[str] = set()  # set to false where a probe for the library failed
        self._after: set[int] = set()  # the ends of a `try` that only a mod with the library gets past
        self._learned: re.Pattern | None = None

    def _probes(self, _opening: int, _closing_brace: int) -> Iterator[int]:
        """Where a call in this stretch that fails without the library ends."""
        return iter(())

    def _learn(self) -> None:
        said = self._said()
        for method in _BOOLEAN_METHOD.finditer(self.code):
            for match in _RETURNED.finditer(self.code, method.end(), _closing(self.code, method.end() - 1, "{}")):
                said.setdefault(method.group(1), []).append((match.group(1).strip(), match.start()))
        # A parameter of the same name holds whatever the caller gives it.
        given = {*_GIVEN.findall(self.code), *(words[-1] for match in _HANDED_ON.finditer(self.code) for part in (match.group(1) or match.group(2) or "").split(",") if (words := part.split()))}
        for _round in range(6):  # a flag copied from a flag
            exposed = {use.at for use in self.exposed(_SAID)}
            values = {name: needs for name, answers in said.items() if name not in given
                      if (needs := {value for value in (True, False) if self._always_needs(answers, value, exposed)})}
            values |= {name: {True} for name in self._cleared if name not in values and all(text in ("true", "false") for text, _at in said.get(name, ()))}
            if values == self.values:
                break
            self.values = values
            self._learned = self._learned_names(values)

        unknown = {*_GIVEN.findall(self.code), *_NO_BODY.findall(self.code)}
        # One that is only ever false here is set by another file, or what it holds back never runs.
        only_false = {name for name, answers in said.items() if all(text == "false" for text, _at in answers)} - unknown
        self.false_flags |= {name for key in {*said, *unknown} - self.values.keys() - only_false if self._presence.fullmatch(name := key.rpartition("__")[2])}

    def _said(self) -> dict[str, list[tuple[str, int]]]:
        """{variable: what it is given, and where}. `this.on` and `MyPlugin.on` are `on` in MyPlugin; `cfg.on` is `cfg__on`, a flag of its own."""
        said: dict[str, list[tuple[str, int]]] = {}
        own = {"this", "super", *_own_types(self.code)}
        for match in _ASSIGNED.finditer(self.code):
            first, *more = _split_top(match.group(3), ",")
            name = match.group(2) if match.group(1) is None or match.group(1) in own else f"{match.group(1)}__{match.group(2)}"
            said.setdefault(name, []).append((first.strip(), match.start()))
            at = match.start(3) + len(first) + 1
            for part in more:
                if (other := _NEXT_NAME.fullmatch(part)) and other.group(2) is not None:
                    said.setdefault(other.group(1), []).append((other.group(2).strip(), at + other.start(1)))
                at += len(part) + 1
        return said

    def _learned_names(self, values: Iterable[str]) -> re.Pattern | None:
        """Where a source reads one of the flags: group 1 the name, group 2 that of another object's. `ship.isActive()` is not our `isActive()`."""
        plain = "|".join(name for name in values if "__" not in name) or "(?!)"
        other = "|".join(name.replace("__", r"\.", 1) for name in values if "__" in name) or "(?!)"
        owners = "|".join(("this", "super", *_own_types(self.code)))
        return re.compile(rf"(?<![\w.])(?:(?:(?:{owners})\.)?({plain})|({other}))\b(?:\(\s*\))?") if values else None

    def _always_needs(self, answers: list[tuple[str, int]], value: bool, exposed: set[int]) -> bool:
        asked = [(text, at) for text, at in answers if text != ("false" if value else "true")]
        return bool(asked) and all(at not in exposed or self.needs(text, value) for text, at in asked)

    def needs(self, condition: str, value: bool) -> bool:
        """`condition` can be `value` only with the library."""
        if self._learned is not None:  # `shaders()`, `this.on` and `MyPlugin.on` are `shaders` and `on`
            condition = self._learned.sub(lambda m: m.group(1) or m.group(2).replace(".", "__"), condition)
        elif "isModEnabled" not in condition and not self._presence.search(condition):
            return False
        condition = _NULL[0].sub(lambda m: self._there(m.group(1), m.group(2) == "="), condition)
        condition = _NULL[1].sub(lambda m: self._there(m.group(2), m.group(1) == "="), condition)
        condition = self._presence.sub(lambda m: m.group() if m.group() in self.values or m.group(1) in self.false_flags else PRESENCE, condition)
        try:
            return _needs_other_mod(condition, value, self.values)
        except RecursionError:  # nobody writes a condition that deep: it says nothing
            return False

    def _there(self, what: str, missing: bool) -> str:
        """A comparison with null, as a check where `what` is there only with the library. A ship or a faction named after it is not."""
        return ("!" if missing else "") + what if what.endswith(PRESENCE) or what in self.values or self._itself.fullmatch(what) else "someThing"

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
                block = self._closed(block, index)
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
            meaning = -block.last_if
            asked.append("else")
        while ask := _ASKS.match(self.code, at, end):
            closing, meaning = min(_closing(self.code, ask.end(), "()"), end), NEITHER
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
            found += [_Use(use.start(), statement, block) for use in usage.finditer(self.code, start, end)
                      if not self._survives(block, statement, use.start()) and not self._asked_first(self.code[start:use.start()])]

    def _survives(self, block: _Block, statement: int, at: int) -> bool:
        """Inside a `try` that outlives a missing library. What is only handed over there, a lambda, runs later and outside it."""
        return block.caught is not None and at > block.caught and "->" not in self.code[statement:at]

    def _statement(self, start: int, end: int, block: _Block, usage: re.Pattern, found: list[_Use]) -> None:
        _guarded, meaning, asked, rest = self._read(start, end, block, usage, found)
        leaves = self._left(rest, end)
        if leaves == "throw" and meaning == WITHOUT:
            self.stops[start] = _Use(start, start, block)
        self._after_if(block, meaning, asked, leaves)
        if block.leaves != "made":
            block.leaves = "" if asked else leaves

    def _left(self, start: int, end: int) -> str:
        """How a statement leaves the block it stands in."""
        left = _LEAVES.match(self.code, start, end)
        return "" if left is None else "throw" if left.group(1) or left.group(2) else "leaves"

    def _after_if(self, block: _Block, meaning: int, asked: list[str], leaves: str) -> None:
        """`if (!hasLibrary) return;` and `if (hasLibrary) ... else return;`: the rest of the block has it. After `if (!hasLibrary) ... else if (x) ...`, so has every `else`."""
        if asked in (["if"], ["else"]) and meaning == WITHOUT and leaves:
            block.guarded = True
        block.last_if = WITHOUT if asked[:1] == ["else"] and block.last_if == WITHOUT else meaning

    def _opened(self, start: int, index: int, outer: _Block, usage: re.Pattern, found: list[_Use]) -> _Block:
        header = self.code[start:index]
        if _method_name(header, outer):
            return _Block(index + 1, header, outer, outer.guarded)  # it runs later: a `try` around its class does not reach it
        guarded, meaning, asked, _rest = self._read(start, index, outer, usage, found)
        if header.rstrip().endswith("->"):  # so does a lambda
            return _Block(index + 1, header, outer, guarded)
        caught = self._caught_from(index, start, outer) if re.match(r"\s*try\b", header) else None
        return _Block(index + 1, header, outer, guarded, outer.caught if outer.caught is not None else caught, meaning, asked=asked)

    def _closed(self, block: _Block, index: int) -> _Block:
        if block.outer is None:
            return block
        if block.outer.leaves != "made":
            block.outer.leaves = ""
        if block.leaves == "throw" and block.meaning == WITHOUT:
            self.stops[block.start] = _Use(block.start, block.start, block.outer)
        self._after_if(block.outer, block.meaning, block.asked, block.leaves)
        if index in self._after:
            block.outer.guarded = True
        return block.outer

    def _caught_from(self, opening: int, statement: int, block: _Block) -> int | None:
        """From where on a `try` block outlives a missing library: all of it where a catch takes the error, or behind the place where the
        block itself asks for the library's class, since a missing one leaves it there. A catch that throws on lets nobody go on."""
        closing = end = _closing(self.code, opening, "{}")
        probe = next((end_of for end_of in self._probes(opening, closing) if self.code.count("{", opening, end_of) - self.code.count("}", opening, end_of) == 1), None)
        catches = []
        while (caught := _CATCH.match(self.code, end + 1)) is not None:
            end = _closing(self.code, caught.end() - 1, "{}")
            catches.append((caught.group(1), self.code[caught.end():end]))
        taken = [body for types, body in catches if _CATCHES_MISSING_CLASS.search(types)]
        if any(_STOPS.search(body) for body in (taken or ([body for _types, body in catches] if probe is not None else []))):
            self.stops[opening] = _Use(opening, statement, block)
            return None
        if probe is not None:
            self._cleared |= {name for _types, body in catches for name in re.findall(r"(?<![\w.])(?:\w+\.)?(\w+)\s*=\s*false\s*;", body)}
            if catches and all(_LEAVES_LAST.search(body) for _types, body in catches):
                self._after.add(end)
        return opening if taken else probe if catches else None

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


def _swallowed(code: str, use: _Use) -> bool:
    """A `try` around the place takes whatever is thrown there and goes on."""
    for block in use.block.chain():
        if re.match(r"\s*try\b", block.header):
            caught = _CATCH.match(code, (closing := _closing(code, block.start - 1, "{}")) + 1)
            while caught is not None:
                closing = _closing(code, caught.end() - 1, "{}")
                if _TAKES_ANY.search(caught.group(1)) and not _STOPS.search(code[caught.end():closing]):
                    return True
                caught = _CATCH.match(code, closing + 1)
    return False


def _own_types(code: str) -> list[str]:
    return sorted({match.group(1) for match in _CLASS_HEADER.finditer(code)})


def _own_names(code: str) -> list[str]:
    return [header.group(1)] if (header := _CLASS_HEADER.search(code)) else []


def _in_the_files_class(use: _Use) -> bool:
    return not any(re.search(r"\b(?:class|enum|record)\s+\w|\bnew\b", block.header) for block in use.block.chain()[1:])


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
    tries = [block.start for block in inside if re.match(r"\s*try\b", block.header)]
    plain = (not any("(" in code[at:use.statement] for at in tries)  # an earlier call may ask and throw
             and all(_RUNS_ONCE.fullmatch(block.header) and not _CHOICE.search(block.header) for block in inside[1 if method else 0:])
             and not _CHOICE.search(code[use.statement:use.at]) and not _MAY_LEAVE.search(code[start:use.statement]))
    return method, by_game, plain

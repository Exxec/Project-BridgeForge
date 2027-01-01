"""Whether a library call in one source runs only with the library: the blocks, conditions and early exits around it (106.3).

Textual, one file at a time: a guard in a caller is not seen."""
from __future__ import annotations

import re

_CATCHES_MISSING_CLASS = re.compile(r"\b(?:NoClassDefFoundError|LinkageError|Throwable|Error)\b")
_PROBE = re.compile(r'\b(?:loadClass|forName)\s*\(\s*"([^"]+)"')
_IMPORT_LINE = re.compile(r"^\s*import\s+([\w.]+)\.(\w+)\s*;", re.M)
_CATCH = re.compile(r"\s*catch\s*\(([^)]*)\)\s*\{")
_EXIT = re.compile(r"\b(?:return|throw|continue|break)\b[^;{}]*;\s*$")
WITH, WITHOUT, NEITHER = 1, -1, 0  # what a condition says: it holds only with the library, only without it, or says nothing


def _closing(text: str, opening: int, pair: str) -> int:
    depth = 0
    for index in range(opening, len(text)):
        depth += {pair[0]: 1, pair[1]: -1}.get(text[index], 0)
        if depth == 0:
            return index
    return len(text)


def library_flags(text: str, library: str, dependency_id: str, markers: tuple[str, ...]) -> re.Pattern:
    """What names the library's presence in a condition: a name holding the library's or its mod id (`hasGraphicsLib`,
    `isModEnabled("shaderLib")`), and any variable or method this file sets from its own check, whatever it is called."""
    check = r'isModEnabled\s*\(\s*"' + re.escape(dependency_id) + r'"'
    own = set(re.findall(r"\b(\w+)\s*=[^;=]*" + check, text, re.IGNORECASE))
    for match in _PROBE.finditer(text):
        if _names_library(match.group(1), markers):
            own |= set(re.findall(r"\b(\w+)\s*=\s*true\s*;", text[match.end():_end_of_block(text, match.end())]))
    for match in re.finditer(r"\bboolean\s+(\w+)\s*\([^)]*\)[^{;]*\{", text):
        body = text[match.end():_closing(text, match.end() - 1, "{}")]
        if re.search(check, body, re.IGNORECASE) or any(_names_library(name, markers) for name in _PROBE.findall(body)):
            own.add(match.group(1))
    copies = re.findall(r"\b(\w+)\s*=\s*(\w+)\s*;", text)  # `isExerelin = foundExerelin;`
    while more := {name for name, source in copies if source in own} - own:
        own |= more
    names = sorted({re.escape(dependency_id), re.escape(library.replace(" ", ""))})
    whole = "".join(rf"|\b{re.escape(name)}\b" for name in sorted(own))
    return re.compile(rf"(?:{'|'.join(names)}){whole}", re.IGNORECASE)


def _names_library(name: str, markers: tuple[str, ...]) -> bool:
    return any(marker.lower() in name.lower() for marker in markers)


def _end_of_block(text: str, start: int) -> int:
    """The `}` that closes the block `start` stands in."""
    depth = 0
    for index in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth < 0:
            return index
    return len(text)


def _meaning(condition: str, flag: re.Pattern) -> int:
    """WITH: true only with the library. WITHOUT: whenever the library is absent it is true, so what follows an exit has it."""
    named = [part for part in re.split(r"&&|\|\|", condition) if flag.search(part)]
    if not named:
        return NEITHER
    absent = [re.match(r"[\s(]*!(?!=)", part) is not None or re.search(r"==\s*(?:false|null)\b", part) is not None for part in named]
    if not any(absent):
        return NEITHER if "||" in condition and "&&" not in condition else WITH
    return NEITHER if "&&" in condition and "||" not in condition else WITHOUT


def _leading_if(statement: str) -> tuple[str, str] | None:
    """(condition, what follows it) when the statement or block header starts with `if (...)` or `else if (...)`."""
    start = re.match(r"\s*(?:else\s+)?if\s*(?=\()", statement)
    if start is None:
        return None
    end = _closing(statement, start.end(), "()")
    return statement[start.end() + 1:end], statement[end + 1:]


def _try_guards(text: str, opening: int, markers: tuple[str, ...]) -> bool:
    """A `try` block that survives a missing library: a catch takes the error, or the block itself asks for the library first, so a
    missing one leaves it before the call."""
    closing = _closing(text, opening, "{}")
    if any(_names_library(name, markers) for name in _PROBE.findall(text[opening:closing])):
        return True
    while (caught := _CATCH.match(text, closing + 1)) is not None:
        if _CATCHES_MISSING_CLASS.search(caught.group(1)):
            return True
        closing = _closing(text, caught.end() - 1, "{}")
    return False


class _Block:
    def __init__(self, guarded: bool, meaning: int, start: int) -> None:
        self.guarded, self.meaning, self.start = guarded, meaning, start
        self.last_if = NEITHER  # what the `if` just before said, for the `else` after it


def library_call_outside_guard(text: str, markers: tuple[str, ...], flag: re.Pattern) -> bool:
    """A direct use of a class the file imports from the library (`ShaderLib.init()`, `new StandardLight(...)`) that also runs
    without the library. Neutrino's NCModPlugin probed ShaderLib in a static block yet called ShaderLib.init() unguarded in
    onApplicationLoad, which stopped the game at startup without GraphicsLib (SMOKE-neu-20261011). `text` has no comments."""
    simple = sorted({m.group(2) for m in _IMPORT_LINE.finditer(text) if _names_library(m.group(1) + ".", markers)})
    if not simple:
        return False
    names = "|".join(re.escape(name) for name in simple)
    usage = re.compile(r"(?<![\w.])(?:" + names + r")\s*\.|\bnew\s+(?:" + names + r")\b")
    stack = [_Block(False, NEITHER, 0)]
    boundary = 0
    for index, char in enumerate(text):
        if char not in "{};":
            continue
        piece, block = text[boundary:index], stack[-1]
        boundary = index + 1
        if char == "{":
            if _exposed_use(piece, block, usage, flag):
                return True
            stack.append(_opened(text, index, piece, block, markers, flag))
        elif char == "}":
            if len(stack) > 1:
                stack.pop()
                _closed(stack[-1], block, text[block.start:index])
        elif _statement_exposed(piece, block, usage, flag):
            return True
    return False


def _opened(text: str, index: int, header: str, outer: _Block, markers: tuple[str, ...], flag: re.Pattern) -> _Block:
    condition = _leading_if(header)
    meaning = _meaning(condition[0], flag) if condition else NEITHER
    guarded = outer.guarded or meaning == WITH
    if re.match(r"\s*else\b", header):
        guarded = guarded or outer.last_if == WITHOUT
    elif re.search(r"\btry\b", header):
        guarded = guarded or _try_guards(text, index, markers)
    return _Block(guarded, meaning, index + 1)


def _closed(outer: _Block, block: _Block, body: str) -> None:
    outer.last_if = block.meaning
    if block.meaning == WITHOUT and _EXIT.search(body):
        outer.guarded = True  # `if (!hasLibrary) { return; }`: the rest of the block has it


def _exposed_use(text: str, block: _Block, usage: re.Pattern, flag: re.Pattern) -> bool:
    return (not block.guarded and not text.lstrip().startswith("import")
            and any(not _asked_first(text[:use.start()], flag) for use in usage.finditer(text)))


def _asked_first(before: str, flag: re.Pattern) -> bool:
    """The same expression asks for the library and only then goes on to the call: `has && Lib.x()`, `!has || Lib.x()`, `has ? Lib.x()`
    (P9 Colony Group)."""
    for found in flag.finditer(before):
        operator = re.search(r"&&|\|\||\?", before[found.end():])
        term = re.split(r"&&|\|\||[=?:;{}]", before[:found.start()])[-1]
        if operator and (operator.group() == "||") == (re.search(r"!(?!=)", term) is not None):
            return True
    return False


def _statement_exposed(statement: str, block: _Block, usage: re.Pattern, flag: re.Pattern) -> bool:
    condition = _leading_if(statement)
    meaning = _meaning(condition[0], flag) if condition else NEITHER
    otherwise = re.match(r"\s*else\b", statement) is not None and block.last_if == WITHOUT
    # What follows the condition runs only when it holds; the condition itself runs first.
    asked, rest = (statement[:len(statement) - len(condition[1])], condition[1]) if condition else ("", statement)
    exposed = not otherwise and (_exposed_use(asked, block, usage, flag) or meaning != WITH and _exposed_use(rest, block, usage, flag))
    block.last_if = meaning
    if condition and meaning == WITHOUT and _EXIT.search(condition[1] + ";"):
        block.guarded = True
    return exposed

"""Text helpers for scanning Java source: comment blanking, method bodies, call arguments, brace bodies."""
from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Collection
from functools import lru_cache


def _method_body(text: str, name: str) -> str:
    """Body of the first method called `name` (brace-matched on comment-blanked text), or ''."""
    match = re.search(rf"\b{re.escape(name)}\s*\([^)]*\)\s*(?:throws[^{{]*)?\{{", text)
    if not match:
        return ""
    depth, index = 1, match.end()
    while index < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        index += 1
    return text[match.end(): index - 1]


def _method_body_with_helpers(text: str, name: str) -> str:
    """A method's body plus the bodies of same-class methods it calls (one level), e.g. onNewGame -> initExigency."""
    body = _method_body(text, name)
    extra = []
    for called in sorted(set(re.findall(r"\b([a-z_$][\w$]*)\s*\(", body))):
        if called not in {"if", "for", "while", "switch", "return", "new", "catch", name}:
            extra.append(_method_body(text, called))
    return body + "\n" + "\n".join(extra)


_METHOD_SIGNATURE_PATTERN = re.compile(
    r"(?:public|private|protected|static)[^;{}]*?\b[\w$]+\s*\([^()]*\)\s*(?:throws\s+[\w.,\s]+)?\s*\{"
)


def _extract_call_arguments_text(text: str, open_paren_index: int) -> str | None:
    """Return the text between a call's matching parens, respecting nesting and quoted strings."""
    depth = 0
    in_string: str | None = None
    index = open_paren_index
    length = len(text)
    while index < length:
        character = text[index]
        if in_string:
            if character == "\\" and index + 1 < length:
                index += 2
                continue
            if character == in_string:
                in_string = None
            index += 1
            continue
        if character in "\"'":
            in_string = character
            index += 1
            continue
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren_index + 1:index]
        index += 1
    return None


def _split_call_arguments(args_text: str) -> list[str]:
    """Split a call's argument text on top-level commas only (quote/paren/bracket-aware)."""
    args: list[str] = []
    current: list[str] = []
    depth = 0
    in_string: str | None = None
    index = 0
    length = len(args_text)
    while index < length:
        character = args_text[index]
        if in_string:
            current.append(character)
            if character == "\\" and index + 1 < length:
                current.append(args_text[index + 1])
                index += 2
                continue
            if character == in_string:
                in_string = None
            index += 1
            continue
        if character in "\"'":
            in_string = character
            current.append(character)
            index += 1
            continue
        if character in "([{":
            depth += 1
            current.append(character)
            index += 1
            continue
        if character in ")]}":
            depth -= 1
            current.append(character)
            index += 1
            continue
        if character == "," and depth == 0:
            args.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(character)
        index += 1
    if current or args:
        args.append("".join(current).strip())
    return args


# As above, and a method with no modifier (`void generate(SectorAPI sector) {`). Apart, because the guard fixer edits only what
# the pattern above recognises.
_ANY_METHOD_SIGNATURE_PATTERN = re.compile(
    _METHOD_SIGNATURE_PATTERN.pattern
    + r"|(?<![\w.$])(?:void|boolean|byte|char|short|int|long|float|double|[A-Z]\w*(?:<[^;{}()]{0,200}>)?)(?:\[\])*\s+[\w$]+\s*\([^()]*\)"
      r"\s*(?:throws\s+[\w.,\s]+)?\{")


def _enclosing_method_span(text: str, position: int, signature: re.Pattern = _METHOD_SIGNATURE_PATTERN) -> tuple[int, int]:
    """Return the (start, end) offsets of the innermost method body enclosing `position`.

    Uses a simple signature regex plus brace counting; falls back to the whole file when no
    enclosing method is recognized (still safe: guard detection then just looks file-wide).
    """
    enclosing = [(start, end) for start, body, end in _method_spans(text, signature) if body <= position < end]
    return max(enclosing) if enclosing else (0, len(text))


@lru_cache(maxsize=8)
def _method_spans(text: str, signature: re.Pattern) -> tuple[tuple[int, int, int], ...]:
    """(signature start, body start, body end) of each recognised method whose braces close; kept because a generator class
    asks once per lookup it holds."""
    spans = []
    for match in signature.finditer(text):
        depth, body = 0, match.end() - 1
        for index in range(body, len(text)):
            depth += {"{": 1, "}": -1}.get(text[index], 0)
            if depth == 0:
                spans.append((match.start(), body, index + 1))
                break
    return tuple(spans)


# ROADMAP-3 96.5 P4: some 40 source checks each blank every .java file again (a Sunrider scan: 4,523 calls for 86 files,
# about 5 s of 25). Results are kept per (strings, text) for the process, least recently used first out, within a budget of
# characters (each entry counts its text and its result). The values are str, so a cached result cannot be changed by a caller.
BLANK_CACHE_MAX_CHARS = 64 * 1024 * 1024
_blank_cache: OrderedDict[tuple[bool, str], str] = OrderedDict()
_blank_cache_size = 0
_blank_lock = threading.Lock()


def clear_blank_cache() -> None:
    global _blank_cache_size
    with _blank_lock:
        _blank_cache.clear()
        _blank_cache_size = 0


def _blank_cache_chars() -> int:
    return _blank_cache_size


def _blank_java_comments(text: str, strings: bool = False) -> str:
    """`_blank_java_comments_uncached`, computed once per text and mode in this process."""
    global _blank_cache_size
    key = (strings, text)
    with _blank_lock:
        found = _blank_cache.get(key)
        if found is not None:
            _blank_cache.move_to_end(key)
            return found
    result = _blank_java_comments_uncached(text, strings)
    cost = 2 * len(text)
    if cost > BLANK_CACHE_MAX_CHARS:
        return result
    with _blank_lock:
        if key not in _blank_cache:
            while _blank_cache and _blank_cache_size + cost > BLANK_CACHE_MAX_CHARS:
                (_old_strings, old_text), _old = _blank_cache.popitem(last=False)
                _blank_cache_size -= 2 * len(old_text)
            _blank_cache[key] = result
            _blank_cache_size += cost
    return result


# Java 15's text block opens with three quotes and the end of the line; an escape inside may hold a quote.
_TEXT_BLOCK = re.compile(r'"""[ \t\f]*\r?\n((?:[^"\\]|\\.|"(?!""))*)"""', re.S)


def _blank_java_comments_uncached(text: str, strings: bool = False) -> str:
    """Blank out // and /* */ comment text with spaces, keeping newlines so offsets and line numbers hold.

    String and char literals are skipped, so "http://..." survives. Without this, source checks flagged
    commented-out code (a disabled setCircularOrbit block in Legacy of Arkgneisis's procgen generator).
    With strings=True the literals' contents are blanked too (quotes kept): declaration matchers need it,
    since Xenoargh's AI Overhaul logs "couldn't find the class for a System" and archaeology read a class
    named `for` out of it (2026-09-14). A text block (three quotes to three quotes) is one literal: `//` in it is text.
    """
    out = list(text)
    index, length = 0, len(text)
    while index < length:
        char = text[index]
        block = _TEXT_BLOCK.match(text, index) if char == '"' else None
        if block:
            if strings:
                out[block.start(1):block.end(1)] = re.sub(r"[^\n]", " ", block.group(1))
            index = block.end()
            continue
        if char in "\"'":
            index += 1
            while index < length and text[index] != char and text[index] != "\n":
                step = 2 if text[index] == "\\" else 1
                if strings:
                    for position in range(index, min(index + step, length)):
                        if out[position] != "\n":
                            out[position] = " "
                index += step
            index += 1
            continue
        if text.startswith("//", index):
            while index < length and text[index] != "\n":
                out[index] = " "
                index += 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = length if end < 0 else end + 2
            for position in range(index, end):
                if out[position] != "\n":
                    out[position] = " "
            index = end
            continue
        index += 1
    return "".join(out)


def _brace_body(text: str, open_brace: int) -> str:
    depth = 0
    for index in range(open_brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace:index + 1]
    return text[open_brace:]


def _call_argument_count(text: str, index: int) -> int:
    """Top-level arguments of the call whose argument list starts at or after `index` (the first '(' from
    there); string literals are expected blanked or quote-free. 0 when the list does not close."""
    open_index = text.find("(", index)
    if open_index < 0:
        return 0
    depth, count, seen = 0, 1, False
    for i in range(open_index, len(text)):
        char = text[i]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return count if seen else 0
        elif char == "," and depth == 1:
            count += 1
        elif depth >= 1 and not char.isspace():
            seen = True
    return 0


_MOD_GUARD_VARIABLE = re.compile(r"\bboolean\s+(\w+)\s*=([^;]*\bisModEnabled\s*\([^;]*);")
_ENABLED_ID = re.compile(r'\bisModEnabled\s*\(\s*"([^"]*)"')
_ASSIGNMENT = re.compile(r"(?<![\w.])(?:(boolean)\s+|this\.)?(\w+)\s*=(?!=)([^;{}]*)")
_IF_BLOCK = re.compile(r"\bif\s*\(([^{};]*)\)\s*\{")
_ENABLED_CALL = re.compile(r"[\w.()\s]*\bisModEnabled\s*\((?:[^()]|\([^()]*\))*\)")
_BOOLEAN_COMPARISON = re.compile(r"(.*?)([!=])=\s*(true|false)", re.S)
_REVERSED_COMPARISON = re.compile(r"(true|false)\s*([!=])=(.*)", re.S)
_BOOLEAN_CHOICE = re.compile(r"(.*?)\?\s*(true|false)\s*:\s*(true|false)", re.S)


def _split_operator(condition: str, operator: str) -> list[str]:
    """The operands of `||` or `&&` outside parentheses."""
    parts, depth, start, index = [], 0, 0, 0
    while index < len(condition):
        depth += {"(": 1, ")": -1}.get(condition[index], 0)
        if depth == 0 and condition.startswith(operator, index):
            parts.append(condition[start:index])
            index += len(operator)
            start = index
            continue
        index += 1
    return [*parts, condition[start:]]


def _needs_other_mod(condition: str, value: bool, variables: dict[str, set[bool]]) -> bool:
    """True when `condition` can be `value` only with another mod enabled. `variables`: {name: the values of it that need one}."""
    condition = condition.strip()
    if choice := _BOOLEAN_CHOICE.fullmatch(condition):  # `x ? true : false` is x, `x ? false : true` its opposite
        asked = value == (choice.group(2) == "true")
        return choice.group(2) != choice.group(3) and _needs_other_mod(choice.group(1), asked, variables)
    for operator, all_needed in (("||", value), ("&&", not value)):
        terms = _split_operator(condition, operator)
        if len(terms) > 1:
            answers = [_needs_other_mod(term, value, variables) for term in terms]
            return all(answers) if all_needed else any(answers)
    if comparison := _BOOLEAN_COMPARISON.fullmatch(condition):
        same = (comparison.group(2) == "=") == (comparison.group(3) == "true")
        return _needs_other_mod(comparison.group(1), value == same, variables)
    if comparison := _REVERSED_COMPARISON.fullmatch(condition):
        same = (comparison.group(2) == "=") == (comparison.group(1) == "true")
        return _needs_other_mod(comparison.group(3), value == same, variables)
    if condition.startswith("!"):
        return _needs_other_mod(condition[1:], not value, variables)
    if condition.startswith("(") and condition.endswith(")") and _closes_at_end(condition):
        return _needs_other_mod(condition[1:-1], value, variables)
    name = condition.removeprefix("this.")
    return value in variables.get(name, set()) or (value and _ENABLED_CALL.fullmatch(condition) is not None)


def _closes_at_end(text: str) -> bool:
    depth = 0
    for index, char in enumerate(text):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0:
            return index == len(text) - 1
    return False


def _guard_variables(text: str) -> dict[str, set[bool]]:
    """{boolean variable: its values that need another mod}, by what every declaration of that name agrees on."""
    found: dict[str, set[bool]] = {}
    for name, value in _MOD_GUARD_VARIABLE.findall(text):
        needs = {wanted for wanted in (True, False) if _needs_other_mod(value, wanted, {})}
        found[name] = found[name] & needs if name in found else needs
    return found


def _still_as_declared(variables: dict[str, set[bool]], before: str) -> dict[str, set[bool]]:
    """`variables` without what an assignment in `before` undid: `swp = true;` after the declaration. `swp = false;` only narrows it."""
    kept = {name: set(needs) for name, needs in variables.items()}
    for match in _ASSIGNMENT.finditer(before):
        name, value = match.group(2), match.group(3).strip()
        if name in kept and not match.group(1):
            kept[name] -= {wanted for wanted in (True, False) if value != ("false" if wanted else "true")}
    return kept


def _without_checks_for(code: str, text: str, enabled: Collection[str]) -> str:
    """`code` with each `isModEnabled` that asks for one of these mods renamed: it is always true. Ids are read from `text`, whose
    strings are still there."""
    for match in _ENABLED_ID.finditer(text):
        if match.group(1) in enabled:
            code = code[:match.start()] + "alwaysIsTrue" + code[match.start() + len("isModEnabled"):]
    return code


def _blank_mod_guarded_blocks(text: str, enabled: Collection[str] = ()) -> str:
    """`text` with the body of every `if (...) { }` that runs only with another mod enabled replaced by spaces (newlines kept).

    A mission that names `swp_gryphon_xiv_eli` inside `if (swp) { }`, `swp` being `boolean swp = ...isModEnabled("swp")`, never
    reaches the game without that mod, so its variants are not this mod's missing references (Vayra's Ship Pack and Kadur Remnant,
    REG-20261012). A block that also runs without the mod is kept: `!Global...isModEnabled("x")`, `... == false`, and
    `a || isModEnabled("x")` (review 106.3 area 3, 2026-12-28); an `else` branch is left as it is. So is a check for a mod of
    `enabled` (the mod itself, what it requires), which always holds. Call on comment-blanked text."""
    code = _without_checks_for(_blank_java_comments(text, strings=True), text, enabled)  # an operator or a brace inside a string is text
    variables = _guard_variables(code)
    blanked = list(text)
    for match in _IF_BLOCK.finditer(code):
        if not _needs_other_mod(match.group(1), True, _still_as_declared(variables, code[:match.start()])):
            continue
        end = match.end() - 1 + len(_brace_body(code, match.end() - 1)) - 1
        for index in range(match.end(), end):
            if blanked[index] != "\n":
                blanked[index] = " "
    return "".join(blanked)

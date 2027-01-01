"""Whether a source checks that a looked-up system or entity is there before it uses it (split out of scan_campaign.py, 106.3).

The question is the one scan_guard_flow.py answers for libraries: which uses run only behind the check. A comparison of the lookup, or of
the variable it went into, with null is written as that module's check, and the uses of this one lookup are what is asked about. The third
review (2027-01-01) found fourteen ordinary forms that a reading by position took for a check, and four it did not see."""
from __future__ import annotations

import re
from functools import lru_cache

from .scan_guard_flow import _ELSE, PRESENCE, WITHOUT, _Block, _Flow
from .scan_javatext import _ANY_METHOD_SIGNATURE_PATTERN, _blank_java_comments, _enclosing_method_span, _method_spans

_USED = "usedHere"  # and the number of the lookup it is a use of
_BOOLEAN_HEADER = re.compile(r"[^{;}]*\b[Bb]oolean\s+\w+\s*\(")
_ENDS = re.compile(r"\s*;")
_Change = tuple[int, int, str]  # from where, up to where, what to write there
_FROM_IT = r"([A-Za-z_$][\w$]*)\s*=\s*own\s*(?:==\s*null\s*\?\s*null\s*:[^;?]*|!=\s*null\s*\?[^;?:]*:\s*null\s*);"
_MADE_ELSEWHERE = r"(?<![\w.])(?:this\s*\.\s*)?(?:create|spawn|generate|build|make|init)\w*\s*\("


class _Lookup(_Flow):
    """A source in which the missing thing may also be made: `if (t == null) t = make();` has it afterwards."""

    def __init__(self, code: str, made: re.Pattern) -> None:
        super().__init__(code, code)
        self._made = made
        self._learn()

    def _left(self, start: int, end: int) -> str:
        return "made" if self._made.search(self.code, start, end) else super()._left(start, end)

    def _after_if(self, block: _Block, meaning: int, asked: list[str], leaves: str) -> None:
        super()._after_if(block, meaning, asked, leaves)
        if asked == ["while"] and meaning == WITHOUT:  # `while (t == null) t = next();` ends when it is there
            block.guarded = True


def lookup_null_guarded(text: str, method: str, name: str, position: int | None = None) -> bool:
    """True when <method>("<name>") is compared with null, inline or through the variable it's assigned to.
    Used for getStarSystem and getEntityById: Fantastic Furniture checks getEntityById("gilead") != null before
    using it, and an agent could not clear a finding that had nothing to fix (pilot 4, 2026-09-29).

    With `position` (the lookup asked about) every use of what that lookup gives must stand behind a check in the same method, or behind a
    boolean method of the class that makes it (review 106.3 area 3, 2026-12-28). A field's check counts anywhere in the file."""
    call = re.escape(method) + r'\s*\(\s*"' + re.escape(name) + r'"\s*\)'
    if position is None:
        return _compared_somewhere(text, call)
    return _answers(text, _enclosing_method_span(text, position, _ANY_METHOD_SIGNATURE_PATTERN), method, name).get(position, False)


@lru_cache(maxsize=64)  # one answer for all lookups of a name in a method: a generator asks hundreds of times
def _answers(text: str, span: tuple[int, int], method: str, name: str) -> dict[int, bool]:
    """{each place in the method at `span` where a lookup of the name stands: whether every use of it is checked}."""
    start, end = span
    token = "_N".ljust(len(name) + 2, "_")  # the name, as an identifier of the same length: no offset moves
    lookup = re.compile(rf"(?:\w+(?:\([^()]*\))?\s*\.\s*)*{re.escape(method)}\s*\(\s*{token}(?!\w)\s*\)")
    body = _named(text[start:end], name, token)
    asked: dict[str | None, list[re.Match]] = {}
    for match in lookup.finditer(body):
        asked.setdefault(_stored_in(body, match), []).append(match)
    checks = _checks(body, lookup)
    others = [_written(other := _named(text[first:last], name, token), _checks(other, lookup)) for first, _opening, last in _method_spans(text, _ANY_METHOD_SIGNATURE_PATTERN)
              if (first, last) != (start, end) and _BOOLEAN_HEADER.match(text, first) and f'"{name}"' in text[first:last]]
    found: dict[int, bool] = {}
    for stored, matches in asked.items():
        if stored is not None and not _declared(body, stored, matches[0].end()):  # a field
            checked = [_comparison(stored).search(text) is not None] * len(matches)
        else:
            own = _written(body, [*checks, *_uses(body, stored, matches)])
            code = own if span == (0, len(text)) else "class Lookup {\n" + "\n".join((*others, own)) + "\n}"
            checked = _checked(code, stored, token, len(matches)) if PRESENCE in code else [False] * len(matches)
        found |= {start + at: answer for match, answer in zip(matches, checked, strict=True) for at in range(match.start(), match.end())}
    return found


def _checked(code: str, stored: str | None, token: str, lookups: int) -> list[bool]:
    # A variable is filled by giving it something; `if (t == null) initLogging();` leaves it as it was.
    made = re.compile(rf"(?<![\w.]){re.escape(stored)}\s*=(?!=)" if stored else rf"{_MADE_ELSEWHERE}|\b(?:add|create|spawn)\w*\s*\([^;]*\b{token}(?!\w)")
    code = _to_the_point(code, made)
    exposed = {code[use.at:use.at + 20] for use in _Lookup(code, made).exposed(re.compile(rf"\b{_USED}\d+_"))}
    return [not any(use.startswith(f"{_USED}{number}_") for use in exposed) for number in range(lookups)]


_STATEMENT = re.compile(r"[^;{}]*;")
_STEERS = re.compile(r"\b(?:return|throw|continue|break|exit|halt|else|do|while|for|case|default|boolean|Boolean)\b|->|=\s*(?:true|false)\s*;|isModEnabled|" + _USED)
_GIVES = re.compile(r"(?<![\w.])(?:\w+\.)?(\w+)\s*[|^]?=(?!=)")


def _to_the_point(code: str, made: re.Pattern) -> str:
    """`code` without the plain statements that say nothing of the lookup: a generator of two hundred lookups was read two hundred times
    from end to end (28 s, fourth review, 2027-01-01). One that leaves, loops, sets a flag or hands one on is kept."""
    statements = [match.span() for match in _STATEMENT.finditer(code)]
    says = re.compile(f"{_STEERS.pattern}|{made.pattern}")
    told = {name for start, end in statements if says.search(code, start, end) for name in _GIVES.findall(code, start, end)}
    while True:
        of_told = re.compile(rf"\b(?:{'|'.join(map(re.escape, sorted(told))) or '(?!)'})\b")
        kept = [(start, end) for start, end in statements
                if says.search(code, start, end) or _GIVES.search(code, start, end) and of_told.search(code, start, end)]
        if (more := told | {name for start, end in kept for name in _GIVES.findall(code, start, end)}) == told:
            break
        told = more
    pieces, at, keep = [], 0, set(kept)
    for start, end in statements:
        if (start, end) not in keep and code.count("(", start, end) == code.count(")", start, end) and not _ELSE.match(code, end):
            pieces.append(code[at:start])
            at = end
    return "".join((*pieces, code[at:]))


def _compared_somewhere(text: str, call: str) -> bool:
    return (re.search(call + r"\s*[!=]=\s*null|null\s*[!=]=\s*[^;]*" + call, text) is not None
            or any(_comparison(name).search(text) for name in re.findall(r"\b([A-Za-z_$][\w$]*)\s*=\s*[^;=]*" + call, text)))


def _comparison(what: str) -> re.Pattern:
    return re.compile(rf"(?<![\w.])(?:this\s*\.\s*)?{re.escape(what)}\s*[!=]=\s*null\b|\bnull\s*[!=]=\s*{re.escape(what)}\b")


@lru_cache(maxsize=256)  # a method is asked about once for every name in it
def _blanked(text: str) -> str:
    return _blank_java_comments(text, strings=True)


def _named(text: str, name: str, token: str) -> str:
    """`text` without comments and strings, the lookup's own name written as `token`, which is as long."""
    blank, said, at = _blanked(text), f'"{name}"', 0
    pieces = []
    while (found := text.find(said, at)) >= 0:
        pieces += [blank[at:found], token if blank[found] == '"' else blank[found:found + len(said)]]
        at = found + len(said)
    return "".join((*pieces, blank[at:]))


def _stored_in(body: str, lookup: re.Match) -> str | None:
    """The variable a statement puts the lookup itself into: `t = getEntityById(...)`, with a cast or not."""
    begins = max(body.rfind(mark, 0, lookup.start()) for mark in ";{}") + 1
    before = re.search(r"(?<![\w.])(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)\s*=\s*(?:\(\s*[\w.]+\s*\)\s*)?$", body[begins:lookup.start()])
    return before.group(1) if before and _ENDS.match(body, lookup.end()) else None


def _declared(body: str, variable: str, end: int) -> bool:
    before = re.finditer(rf"([\w$>\]]+)\s+{re.escape(variable)}\s*[=;,:)]", body[:end + 1])
    return any(match.group(1) not in {"return", "else", "throw", "new", "case", "do"} for match in before)


_COMPARED = r"(?P<left>\bnull\s*(?P<a>[!=])=\s*)?(?P<not>\bObjects\s*\.\s*(?P<which>nonNull|isNull)\s*\(\s*)?%s(?(not)\s*\)|(?(left)|\s*(?P<b>[!=])=\s*null\b))"


def _checks(body: str, lookup: re.Pattern) -> list[_Change]:
    """Each comparison of a lookup, or of the variable it went into, with null, and the check to write for it."""
    found: list[_Change] = []

    def add(what: str, start: int, end: int) -> None:
        for match in re.compile(_COMPARED % what).finditer(body, start, end):
            there = (match.group("a") or match.group("b")) == "!" if match.group("not") is None else match.group("which") == "nonNull"
            found.append((match.start(), match.end(), PRESENCE if there else "!" + PRESENCE))

    add(f"(?:{lookup.pattern})", 0, len(body))
    for match in lookup.finditer(body):
        if (variable := _stored_in(body, match)) is not None:
            own = _own(variable)
            last = _until_set_again(body, own, match.end())
            for name, begins, ends in _names_of_it(body, variable, match.end(), last):
                add(_own(name), begins, ends)
                # Something of a class is there; what is not may still be something else.
                found.extend((one.start(), one.end(), PRESENCE) for one in re.compile(_own(name) + r"\s+instanceof\s+[\w.]+").finditer(body, begins, ends))
            # `star = system == null ? null : system.getStar();`: a star that is there says that the system is.
            for made in re.compile(_FROM_IT.replace("own", own)).finditer(body, match.end(), last):
                add(_own(made.group(1)), made.end(), _until_set_again(body, _own(made.group(1)), made.end()))
    return found


def _uses(body: str, stored: str | None, asked: list[re.Match]) -> list[_Change]:
    """Each use of what the lookups `asked` about give, and its number to write there."""
    if stored is None:
        return [(match.start(), match.end(), f"{_USED}{number}_") for number, match in enumerate(asked)]
    return [(use.start(), use.start(1), f"{_USED}{number}_") for number, match in enumerate(asked)
            for name, begins, ends in _names_of_it(body, stored, match.end(), _until_set_again(body, _own(stored), match.end()))
            for use in re.compile(_MEMBER.replace("own", _own(name))).finditer(body, begins, ends)]


_MEMBER = r"(?:own|(?<!\w)\(\s*(?:\(\s*[\w.]+(?:<[^()]*>)?\s*\)\s*)?own\s*\))\s*(\.|::)"  # `t.a()`, `((PlanetAPI) t).a()`, `t::a`


def _names_of_it(body: str, variable: str, start: int, end: int) -> list[tuple[str, int, int]]:
    """The variable, and each other one that is given it, cast or not, and nothing else: (name, from where, up to where)."""
    copies = re.compile(r"(?<![\w.])([A-Za-z_$][\w$]*)\s*=\s*(?:\(\s*[\w.]+\s*\)\s*)?" + _own(variable) + r"\s*;").finditer(body, start, end)
    return [(variable, start, end), *((copy.group(1), copy.end(), _until_set_again(body, _own(copy.group(1)), copy.end())) for copy in copies
                                      if copy.group(1) != variable and len(re.findall(_own(copy.group(1)) + r"\s*=(?!=)", body)) == 1)]


def _own(variable: str) -> str:
    return rf"(?<![\w.]){re.escape(variable)}\b"


def _written(body: str, changes: list[_Change]) -> str:
    pieces, at = [], 0
    for start, end, written in sorted(changes, key=lambda change: (change[0], -change[1])):  # a comparison before the lookup it begins with
        if start >= at:
            pieces += [body[at:start], written]
            at = end
    return "".join((*pieces, body[at:]))


def _until_set_again(body: str, own: str, start: int) -> int:
    """Where the variable is given something else. In `t = t == null ? other() : t` that is the end of the statement, which still asks; after
    `if (t == null) t = other();` the variable holds the same thing where it was there."""
    for match in re.compile(own + r"\s*=(?!=)").finditer(body, start):
        statement = max(body.rfind(mark, start, match.start()) for mark in ";{}") + 1
        end = max(body.find(";", match.end()), match.end())
        asks = re.compile(own + r"\s*[!=]=\s*null|null\s*[!=]=\s*" + own)
        if asks.search(body, match.end(), end):
            return end
        if not asks.search(body, statement, match.start()) and not _in_branch_without(body, own, start, match.start()):
            return match.start()
    return len(body)


def _in_branch_without(body: str, own: str, start: int, position: int) -> bool:
    """The innermost block around `position` is what `if (t == null)` or `while (t == null)` does."""
    depth = 0
    for index in range(position - 1, start, -1):
        depth += {"}": 1, "{": -1}.get(body[index], 0)
        if depth < 0:
            header = body[max(body.rfind(mark, start, index) for mark in ";{}") + 1:index]
            return re.search(own + r"\s*==\s*null|null\s*==\s*" + own, header) is not None
    return False

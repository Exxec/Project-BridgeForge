"""The words a launcher passes to java: a batch file's lines with its own plain variables put in, and java @argfiles.

Split from env_check (ROADMAP-3 106.3): options held in `SET OPTS=...` or JDK_JAVA_OPTIONS were read as "no agent, no findings".
What this cannot know (a variable from the environment, or set in a branch) stays in the text as `%NAME%`; the caller says so.
"""
from __future__ import annotations

import re

RIG_VARS = ("%~dp0", "%RT%")  # the launcher's own folder; they stay in the text, env_check resolves them against it
_ARGFILE_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "f": "\f"}
_BLANKS = " \t\n\r\f"
_VARIABLE = re.compile(r"%([^%~*\d\s][^%:]*)%")
_OPAQUE = re.compile(r"(?:%[^%]+%|![^!]+!)+")
_SCRIPT_ARGUMENT = re.compile(r"%(?:\*|\d)")
_PLAIN_SET = re.compile(r'\s*@?SET\s+(?:"(?P<quoted>[^=%"/][^=%"]*)=(?P<inner>[^"]*)"\s*|(?P<name>[^=%"/\s][^=%"]*)=(?P<value>[^&|<>]*))', re.IGNORECASE)
_ANY_SET = re.compile(r'\bSET\s+(?:/[AP]\s+)?"?([^=%"\s]+)\s*=', re.IGNORECASE)
_COMMENT = re.compile(r"\s*@?(?:REM\b|::)", re.IGNORECASE)
_LABEL = re.compile(r"\s*:[^:]")
_BRANCHES = re.compile(r"\s*@?(?:IF\b.*|.*[&|(]\s*)?(?:GOTO|CALL|FOR|ENDLOCAL)\b|.*\(\s*$", re.IGNORECASE)


def tokens(line: str) -> list[str]:
    """A batch line's words. A quote opens or closes quoting anywhere in a word and is dropped, so `-Dx="a b"` is one word."""
    words: list[str] = []
    word: str | None = None
    quoted = False
    for char in line:
        if char == '"':
            quoted, word = not quoted, word or ""
        elif char.isspace() and not quoted:
            words, word = words + [word] if word is not None else words, None
        else:
            word = (word or "") + char
    return words + [word] if word is not None else words


def argfile_words(text: str) -> list[str]:
    """The words of a java @argfile, as the JVM reads them: `"` and `'` both quote until the line ends, a backslash escapes inside
    quotes only and joins the next line there (its leading blanks dropped), and an unquoted `#` starts a comment, dropping the word it
    stands in (compared with JDK 25, 2026-12-29)."""
    words: list[str] = []
    word: str | None = None
    quote = ""
    at = 0
    while at < len(text):
        char = text[at]
        at += 1
        if quote and char == "\\" and text[at:at + 1] in ("\n", "\r"):
            while text[at:at + 1] and text[at] in _BLANKS:
                at += 1
        elif quote and char == "\\":
            word = (word or "") + _ARGFILE_ESCAPES.get(text[at:at + 1], text[at:at + 1])
            at += 1
        elif char == quote:
            quote = ""
        elif quote and char not in "\r\n":
            word = (word or "") + char
        elif char in _BLANKS:
            words, word, quote = words + [word] if word is not None else words, None, ""
        elif char in "\"'":
            quote, word = char, word or ""
        elif char == "#":
            word = None
            while at < len(text) and text[at] not in "\r\n":
                at += 1
        else:
            word = (word or "") + char
    return words + [word] if word is not None else words


def join_continuations(text: str) -> list[str]:
    out, pending = [], ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith("^"):
            pending += line[:-1] + " "
            continue
        out.append(pending + line)
        pending = ""
    if pending:
        out.append(pending)
    return out


def expanded_lines(text: str) -> list[tuple[str, dict[str, str]]]:
    """Each batch line with the values of the variables plain `SET` lines above it gave, and those variables (upper-case names).

    Only an unconditional `SET NAME=value` line counts. After the first label, GOTO, CALL, FOR, ENDLOCAL or open bracket, which lines
    run is not known, so every variable set in the file is unknown again. An unknown variable's `%NAME%` stays, and so do RIG_VARS."""
    known: dict[str, str] = {}
    straight = True
    out: list[tuple[str, dict[str, str]]] = []
    for raw in join_continuations(text):
        if _COMMENT.match(raw):
            out.append((raw, known))
            continue
        line = re.sub(r"%RT%", "%RT%", re.sub(r"%~dp0", "%~dp0", raw, flags=re.IGNORECASE), flags=re.IGNORECASE)
        if _LABEL.match(line):
            straight, known = False, {}
        values = known
        line = _VARIABLE.sub(lambda found: values.get(found[1].upper(), found[0]), line)
        out.append((line, known))
        plain = _PLAIN_SET.fullmatch(line)
        if _BRANCHES.match(line):
            straight, known = False, {}
        named = {name.upper() for name in _ANY_SET.findall(line)}
        known = {name: value for name, value in known.items() if name not in named}
        if plain and straight:
            name, value = (plain["quoted"], plain["inner"]) if plain["quoted"] else (plain["name"], plain["value"])
            if (name.upper(), value.strip()) != ("RT", "%~dp0"):
                known = {**known, name.upper(): value}
    return out


def set_somewhere(text: str, name: str) -> bool:
    """A line of the batch file, in a branch or not, sets `name`."""
    return any(name in (found.upper() for found in _ANY_SET.findall(line)) for line in join_continuations(text) if not _COMMENT.match(line))


def is_opaque(token: str) -> bool:
    """A word that is a variable whose value is not known: it may hold any number of options, agents and the main class among them."""
    return bool(_OPAQUE.fullmatch(token)) and token not in RIG_VARS


def is_script_argument(token: str) -> bool:
    """`%*` or `%1`: what the launcher itself was started with, nothing when it is double-clicked."""
    return bool(_SCRIPT_ARGUMENT.fullmatch(token))

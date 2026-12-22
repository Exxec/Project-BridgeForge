"""JSON comments that stop RC10 from loading a file (ROADMAP-3 item 104.18).

The game runs its own comment pass before org.json sees a file: `LoadingUtils`, the (name, text) method that builds the
JSONObject. Per character a `"` flips an in-string flag (escapes and `'` strings are not tracked), a line break clears it, and
a `#` with the flag off drops the rest of the line. Nothing strips `//` or `/*`, and org.json itself skips only whitespace.
The cases in `tests/test_scan_json_load.py` were run through RC10's own class on 2026-12-22 (RC8-74); mod_info.json is read by
the same method (`launcher.ModManager`, javap the same day). `scan_json._parse_json` still reads such a file as its author
meant it, so the other checks keep seeing its content; this module says the game does not. A caller that reads with
universal newlines hides a lone CR, which the game deletes."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult

SLASH_COMMENT = "slash-comment"
HASH_IN_STRING = "hash-in-string"
_VALUE_START = frozenset("{[,:;=(")  # after one of these, or at a line start, the next non-space character opens a value
_VALUE_END = frozenset(",:]}/\\\"[{;=#")  # what ends an unquoted value (JSONTokener.nextValue)
_STRUCTURE = frozenset("{}[](),:;=")


def game_comment_start(line: str) -> int | None:
    """Where the game's comment pass starts dropping `line`, or None."""
    inside = False
    for index, char in enumerate(line):
        if char == '"':
            inside = not inside
        elif char == "#" and not inside:
            return index
    return None


def blank_comments(text: str) -> str:
    """`text` with every `#` comment blanked by spaces, so offsets stay the same."""
    lines = []
    for line in text.splitlines(keepends=True):
        start = game_comment_start(line)
        body = line.rstrip("\r\n")
        lines.append(line if start is None else body[:start] + " " * (len(body) - start) + line[len(body):])
    return "".join(lines)


class _Reader:
    """org.json's view of the text the comment pass leaves: strings, unquoted values, and the depth that says when the root
    has closed. A quote or `(` opens something only as a value's first character; inside an unquoted value both are text."""

    def __init__(self) -> None:
        self.depth = 0
        self.root_closed = False

    def line_problem(self, line: str) -> str | None:
        """The comment problem on this line, or None. Text after the root closes is never read, so it has none."""
        cut = game_comment_start(line)
        seen = line if cut is None else line[:cut]
        quote: str | None = None
        escaped = unquoted = False
        value_start = True  # a line break ends an unquoted value
        for index, char in enumerate(seen):
            if quote is not None:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                continue
            if char == "#":  # an odd number of `"` before it hid the author's comment from the game
                return HASH_IN_STRING
            if seen.startswith(("//", "/*"), index):
                return SLASH_COMMENT
            if char.isspace() or (unquoted and char not in _VALUE_END) or (char == ">" and seen[index - 1:index] == "="):
                continue
            if value_start and char in "\"'":
                quote, value_start = char, False
                continue
            unquoted = value_start and char not in _STRUCTURE
            value_start = char in _VALUE_START
            if not unquoted and self._closes_root(char):
                self.root_closed = True
                return None
        return HASH_IN_STRING if quote is not None and cut is not None else None

    def _closes_root(self, char: str) -> bool:
        if char in "{[(":
            self.depth += 1
        elif char in "}])":
            self.depth -= 1
            return self.depth <= 0
        return False


def comment_load_problems(text: str) -> dict[str, list[int]]:
    """The 1-based lines whose comments or `#` make the game reject the file, by problem kind."""
    problems: dict[str, list[int]] = {}
    if "#" not in text and "/" not in text:
        return problems
    reader = _Reader()
    for number, line in enumerate(text.replace("\r", "").split("\n"), 1):  # the game deletes every CR when it reads a file
        kind = reader.line_problem(line)
        if kind:
            problems.setdefault(kind, []).append(number)
        if reader.root_closed:
            break
    return problems


def emit_comment_load_findings(result: ScanResult, category: str, file: str, text: str) -> None:
    """High for mod_info.json and files under `data/`; low elsewhere, where only a mod's own code could load the file."""
    problems = comment_load_problems(text)
    loaded = Path(file).as_posix() == "mod_info.json" or Path(file).as_posix().startswith("data/")
    severity = "high" if loaded else "low"
    if SLASH_COMMENT in problems:
        result.add(id="json-slash-comment", category=category, severity=severity, classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="The file has // or /* outside a string. The game strips only # comments, so org.json rejects "
                               "the file when the game loads it (run through RC10's own loader, RC8-74). Write the comment with # instead.",
                   file=file, evidence=[f"line:{number}" for number in problems[SLASH_COMMENT]])
    if HASH_IN_STRING in problems:
        result.add(id="json-hash-in-string", category=category, severity=severity, classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="The game misreads a # here. Its comment pass counts every double quote, escaped ones too, and does "
                               "not know single-quoted strings, so it cuts a string at the # or keeps a real comment; org.json "
                               "then rejects the file (run through RC10's own loader, RC8-74). Remove the #, or use a "
                               "double-quoted string without escaped quotes before it.",
                   file=file, evidence=[f"line:{number}" for number in problems[HASH_IN_STRING]])

"""CSV rows as the game's loader keeps them (docs/RC8_BEHAVIOUR.md RC8-47, ROADMAP-3 94.G2 slice 16).

The loader's parser (0.98.5a-RC7 `com.fs.starfarer.loading.void.o00000(String)`, RC8 `com.fs.starfarer.loading.G`; javap
2026-11-22) raises a flag when the first character of a row is `#` and never adds that row to the JSONArray. The test is
on the raw text, before quotes are read: a row starting `#Atropos,atropos` is gone whatever its id, while vanilla's
`"#Light Mortar (High Delay, Fighter)",lightmortar_fighter` and a row starting ` #` are kept.
"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple


def lines(text: str) -> list[str]:
    """The text's lines as the csv module counts them: split at \\n, \\r or \\r\\n, endings kept (newline='')."""
    return io.StringIO(text, newline="").readlines()


def records(text: str) -> Iterator[tuple[list[str], int, int, bool]]:
    """(cells, first line, end line, commented) per CSV record, the header first; lines index `lines(text)`. A blank line
    is a record of no cells. `commented` is the game's rule: the record's first line starts with '#'."""
    physical = lines(text)
    reader = csv.reader(io.StringIO(text, newline=""))
    start = 0
    for cells in reader:
        yield cells, start, reader.line_num, start < len(physical) and physical[start].startswith("#")
        start = reader.line_num


def game_rows(path: Path) -> list[dict[str, str]] | None:
    """The data rows the game keeps, exactly as `csv.DictReader` gives them, or None when the file cannot be read or parsed.

    Read like scan_json._read_csv_rows_lenient (utf-8-sig, errors='replace', newline=''), so the cells, and the row hashes and
    gene identities made from them, are unchanged; only the rows the game drops are left out."""
    try:
        with Path(path).open("r", encoding="utf-8-sig", newline="", errors="replace") as handle:
            text = handle.read()
        # DictReader takes the first record as the header, even a blank one, and then skips blank records; pair its rows with
        # the records the same way (review 2026-11-22: a leading blank line misaligned them).
        flags = [commented for cells, _first, _end, commented in list(records(text))[1:] if cells]
        rows = list(csv.DictReader(io.StringIO(text, newline="")))
    except (OSError, csv.Error):
        return None
    return [row for row, commented in zip(rows, flags, strict=True) if not commented]


def game_ids(path: Path) -> set[str]:
    """The `id` of every row the game keeps: a line starting with `#` is dropped, whichever column holds the id (RC8-47). Empty
    when the file is absent or cannot be read."""
    ids = ((row.get("id") or "").strip() for row in game_rows(path) or ())
    return {value for value in ids if value and not value.startswith("#")}


def id_rows(path: Path) -> list[dict[str, str]] | None:
    """`game_rows` of a table whose rows have an `id`; None when it says nothing about ids: it is absent, cannot be read (a UTF-16 file, a cell
    over the csv module's limit) or has no `id` column. `game_ids` calls such a table empty, and an empty table is said to lack every id (106.3)."""
    rows = game_rows(path)
    if rows is None:
        return None
    header = next(records(Path(path).read_text(encoding="utf-8-sig", errors="replace")), None)
    return rows if header is not None and "id" in header[0] else None


def _header(line: str) -> list[str]:
    """The header cells: split at every comma, trimmed, one quote taken off each end."""
    cells = (cell.strip(_JAVA_TRIM) for cell in line.split(","))
    return [cell.removeprefix('"').removesuffix('"').replace('""', '"') for cell in cells]


_JAVA_TRIM = "".join(map(chr, range(0x21)))  # what String.trim takes off


_CURLY_QUOTES = re.compile("[\u201c\u201d]+")
_TOKENS = re.compile(r'""|["\n,]')
# The same marks in a file's own text, before every \r is taken out and, in rules.csv, a run of curly quotes became one mark.
_RAW_TOKENS = re.compile(r'"\r*"|["\n,]')
_RAW_RULES_TOKENS = re.compile("(?:\"|[\u201c\u201d]++)\r*(?:\"|[\u201c\u201d]++)|[\"\n,]|[\u201c\u201d]++")
_QUOTE, _PAIR = "quote", "pair"
_KIND = {",": "end", "\n": "end", '"': _QUOTE, '""': _PAIR}


def _kind(mark: str) -> str:
    """The other pairs have a straight quote or a \\r in them; a run of curly quotes alone is one mark."""
    return _PAIR if '"' in mark or "\r" in mark else _QUOTE


class LoaderRow(NamedTuple):
    cells: dict[str, str]
    line: int  # the file line the row starts on


class LoaderTable(NamedTuple):
    columns: list[str]
    rows: list[LoaderRow]
    open_quote: int | None  # the line of the last quote, when it is still open at the end of the file: the game throws


class LoaderRecord(NamedTuple):
    cells: list[tuple[str, int, int]]  # value, and where the cell starts and ends in the text
    line: int
    kept: bool  # False for what the game leaves out: a blank record, one starting with '#', one whose quote is never closed
    open_quote: int | None = None  # the line of that quote, on the record at the end of the file


def loader_table(text: str, *, rules: bool = False) -> LoaderTable:
    """The table exactly as the game's parser builds it, where `game_rows` gives Python's reading of the same rows.

    Ported from `com.fs.starfarer.loading.void.super(String)` (0.98.5a-RC10, javap 2026-12-26). It differs from the csv module:
    a quote opens or closes quoting anywhere in a cell, `""` is one quote inside or outside quotes, header cells are trimmed,
    and a short row has no key for the cells it does not reach. LoadingUtils takes every \\r out first. Curly quotes become
    straight ones for rules.csv only (`rules`): its loader alone sets the flag for that (RC8-97, javap 2026-12-28)."""
    text = _as_parsed(text, rules)
    columns, rows, open_quote = _columns(text), [], None
    for record in _records_of(text, _TOKENS):
        open_quote = record.open_quote
        if record.kept:
            rows.append(LoaderRow({column: cell[0] for column, cell in zip(columns, record.cells, strict=False)}, record.line))
    return LoaderTable(columns, rows, open_quote)


def loader_records(text: str, *, rules: bool = False) -> tuple[list[str], list[LoaderRecord]]:
    """(columns, every record below the header) by the rules of `loader_table`, with the place of each cell in `text`
    as the file has it. A value keeps a \\r inside the cell and the curly quotes of rules.csv, which the game takes out."""
    return _columns(_as_parsed(text, rules)), list(_records_of(text, _RAW_RULES_TOKENS if rules else _RAW_TOKENS))


def _as_parsed(text: str, rules: bool) -> str:
    return (_CURLY_QUOTES.sub('"', text) if rules else text).replace("\r", "")


def _columns(text: str) -> list[str]:
    head, newline, _rest = text.partition("\n")
    return _header(head) if newline else []


def _records_of(text: str, tokens: re.Pattern[str]) -> Iterator[LoaderRecord]:
    """The records below the header line. A file of one line has none."""
    if "\n" not in text:
        return
    body = text + "\n"
    cells: list[tuple[str, int, int]] = []
    pieces: list[str] = []
    start = cell_start = at = text.index("\n") + 1
    quoted, line, start_line, quote_line = False, 2, 2, 2
    for token in tokens.finditer(body, start):
        stop = token.start()
        piece, at, mark = body[at:stop], token.end(), token.group()
        kind = _KIND.get(mark) or _kind(mark)
        if kind == "end" and not quoted:
            if mark == "\n" and piece.endswith("\r"):  # the rest of the line break
                stop -= len(piece) - len(piece.rstrip("\r"))
                piece = piece.rstrip("\r")
            cells.append(("".join([*pieces, piece]) if pieces else piece, cell_start, stop))
            pieces, cell_start = [], at
            if mark == "\n" and start < len(text):
                yield LoaderRecord(cells, start_line, stop > start and body[start] != "#" and not (body[start] == "\r" and body[start:stop].lstrip("\r")[:1] == "#"))
                cells, start, start_line = [], at, line + 1
        elif kind == _QUOTE:
            pieces.append(piece + mark.replace('"', ""))
            quoted, quote_line = not quoted, line
        else:
            pieces.append(piece + (mark if kind == "end" else mark.replace('"', "").replace("\r", "") or '"'))  # one quote mark; curly ones stay
        if mark == "\n":
            line += 1
    if quoted:  # the newline added above is not the file's
        yield LoaderRecord([*cells, ("".join(pieces)[:-1], cell_start, len(text))], start_line, False, quote_line)


def text_of(value: str) -> str:
    """The cell's text, blank when it is one quote mark alone. The game reads `""` as that mark, and so does `loader_table`; a
    spreadsheet writes it for an empty cell, so whoever looks for text, or copies it, wants none (106.3)."""
    return "" if value.strip() == '"' else value


def loader_rows(text: str) -> list[dict[str, str]]:
    """The rows of `loader_table`. A row whose quote is left open is left out, with everything after it."""
    return [row.cells for row in loader_table(text).rows]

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


class LoaderRow(NamedTuple):
    cells: dict[str, str]
    line: int  # the file line the row starts on


class LoaderTable(NamedTuple):
    columns: list[str]
    rows: list[LoaderRow]
    open_quote: int | None  # the line of the last quote, when it is still open at the end of the file: the game throws


def loader_table(text: str, *, rules: bool = False) -> LoaderTable:
    """The table exactly as the game's parser builds it, where `game_rows` gives Python's reading of the same rows.

    Ported from `com.fs.starfarer.loading.void.super(String)` (0.98.5a-RC10, javap 2026-12-26). It differs from the csv module:
    a quote opens or closes quoting anywhere in a cell, `""` is one quote inside or outside quotes, header cells are trimmed,
    and a short row has no key for the cells it does not reach. LoadingUtils takes every \\r out first. Curly quotes become
    straight ones for rules.csv only (`rules`): its loader alone sets the flag for that (RC8-97, javap 2026-12-28)."""
    text = _CURLY_QUOTES.sub('"', text) if rules else text
    head, newline, body = text.replace("\r", "").partition("\n")
    if not newline:
        return LoaderTable([], [], None)
    columns, body = _header(head), body + "\n"
    rows: list[LoaderRow] = []
    cells: list[str] = []
    cell: list[str] = []
    quoted, start, at, line, start_line, quote_line = False, 0, 0, 2, 2, 2
    for token in _TOKENS.finditer(body):
        cell.append(body[at:token.start()])
        at, mark = token.end(), token.group()
        if mark == '""':
            cell.append('"')
        elif mark == '"':
            quoted, quote_line = not quoted, line
        elif quoted:
            cell.append(mark)
        else:
            cells, cell = [*cells, "".join(cell)], []
            if mark == "\n":
                if token.start() > start and body[start] != "#":
                    rows.append(LoaderRow(dict(zip(columns, cells, strict=False)), start_line))
                cells, start, start_line = [], at, line + 1
        line += mark == "\n"
    return LoaderTable(columns, rows, quote_line if quoted else None)


def loader_rows(text: str) -> list[dict[str, str]]:
    """The rows of `loader_table`. A row whose quote is left open is left out, with everything after it."""
    return [row.cells for row in loader_table(text).rows]

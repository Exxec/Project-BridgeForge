"""CSV rows as the game's loader keeps them (docs/RC8_BEHAVIOUR.md RC8-47, ROADMAP-3 94.G2 slice 16).

The loader's parser (0.98.5a-RC7 `com.fs.starfarer.loading.void.o00000(String)`, RC8 `com.fs.starfarer.loading.G`; javap
2026-11-22) raises a flag when the first character of a row is `#` and never adds that row to the JSONArray. The test is
on the raw text, before quotes are read: a row starting `#Atropos,atropos` is gone whatever its id, while vanilla's
`"#Light Mortar (High Delay, Fighter)",lightmortar_fighter` and a row starting ` #` are kept.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from pathlib import Path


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


def _header(line: str) -> list[str]:
    """The header cells: split at every comma, trimmed, one quote taken off each end."""
    cells = (cell.strip(_JAVA_TRIM) for cell in line.split(","))
    return [cell.removeprefix('"').removesuffix('"').replace('""', '"') for cell in cells]


_JAVA_TRIM = "".join(map(chr, range(0x21)))  # what String.trim takes off


def loader_rows(text: str) -> list[dict[str, str]]:
    """The rows exactly as the game's parser builds them, where `game_rows` gives Python's reading of the same rows.

    Ported from `com.fs.starfarer.loading.void.super(String)` (0.98.5a-RC10, javap 2026-12-26). It differs from the csv module:
    a quote opens or closes quoting anywhere in a cell, `""` is one quote inside or outside quotes, header cells are trimmed,
    and a short row has no key for the cells it does not reach. SpecStore turns curly quotes into straight ones before it.
    A quote left open is an exception in the game; here the row it is in is left out."""
    text = text.replace("“", '"').replace("”", '"').replace("\r\n", "\n")
    head, newline, body = text.partition("\n")
    if not newline or not body:
        return []
    columns, body = _header(head), body + "\n"
    rows: list[dict[str, str]] = []
    cells: list[str] = []
    cell: list[str] = []
    quoted, start, at = False, 0, 0
    while at < len(body):
        char = body[at]
        if char == '"' and body[at + 1:at + 2] == '"':
            cell.append(char)
            at += 1
        elif char == '"':
            quoted = not quoted
        elif char in ",\n" and not quoted:
            cells, cell = [*cells, "".join(cell)], []
            if char == "\n":
                if at > start and body[start] != "#":
                    rows.append(dict(zip(columns, cells, strict=False)))
                cells, start = [], at + 1
        else:
            cell.append(char)
        at += 1
    return rows

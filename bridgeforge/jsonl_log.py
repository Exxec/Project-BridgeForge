"""Append-only record files (rulings, ledgers, live runs): one way to read them and one way to add a line.

Two faults made records disappear without a word (ROADMAP-3 106.3 C5): `str.splitlines()` also splits at U+0085,
U+2028 and U+2029, which a record written with `ensure_ascii=False` may hold, and a record added after a line cut short
by an interrupted write joined that line, so both were lost.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple


class Records(NamedTuple):
    records: list[dict]
    unreadable: int  # lines that are not one JSON object; the caller decides whether that is worth a word


def read_records(path: Path | str) -> Records:
    """Every record of the file in order. A missing file holds none; a file that cannot be opened raises OSError."""
    path = Path(path)
    if not path.is_file():
        return Records([], 0)
    records, unreadable = [], 0
    for line in path.read_bytes().removeprefix(b"\xef\xbb\xbf").split(b"\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:  # counted below
            record = None
        if isinstance(record, dict):
            records.append(record)
        else:
            unreadable += 1
    return Records(records, unreadable)


def append_record(path: Path | str, record: dict) -> None:
    """Add one record on a line of its own, also after a line that was cut short."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"
    with path.open("a+b") as handle:
        if handle.tell():
            handle.seek(-1, 2)
            if handle.read(1) != b"\n":
                line = b"\n" + line
        handle.write(line)  # append mode: always at the end, wherever the last read left the position

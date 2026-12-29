"""Hand-written CSV reads per module may only shrink (ROADMAP-3 106.4, kind K7: data read differently from how the game reads it).

The whole-repository review found the same fault in the atlas, the scanner, the genome code and the fixers: Python's csv module
keeps a row the game drops (`#` first, RC8-47) and reads some quotes another way (RC8-39). A question about what the game sees
goes through `bridgeforge/game_csv.py`. A read may still need the plain module, to rewrite a file line by line for example: raise
the module's number then, by hand, and say why in the commit. `python -m tests.test_csv_reader_ratchet --write` lowers numbers only.
"""
from __future__ import annotations

import ast
import functools
import json
import sys
import unittest
from pathlib import Path

from bridgeforge.source_paths import python_sources

PACKAGE = Path(__file__).resolve().parent.parent / "bridgeforge"
BASELINE = Path(__file__).resolve().parent / "csv_reader_baseline.json"
READERS = {"reader", "DictReader"}
EXEMPT = {"game_csv.py"}  # the reader that follows the game's rules


def csv_reads(source: str) -> int:
    """Calls of csv.reader and csv.DictReader, whatever name the module was imported under, and of the two imported by name."""
    tree = ast.parse(source)
    modules, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if alias.name == "csv"}
        elif isinstance(node, ast.ImportFrom) and node.module == "csv":
            names |= {alias.asname or alias.name for alias in node.names if alias.name in READERS}
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return sum(isinstance(func, ast.Name) and func.id in names
               or isinstance(func, ast.Attribute) and func.attr in READERS and isinstance(func.value, ast.Name) and func.value.id in modules
               for func in calls)


@functools.cache
def counts() -> dict[str, int]:
    found = {path.relative_to(PACKAGE).as_posix(): csv_reads(path.read_text(encoding="utf-8")) for path in python_sources(PACKAGE)}
    return {name: number for name, number in sorted(found.items()) if number and name not in EXEMPT}


class CsvReaderRatchetTests(unittest.TestCase):
    def test_every_way_of_calling_the_module_counts(self) -> None:
        for source, number in (("import csv\ncsv.reader(h)", 1), ("import csv as _csv\nlist(_csv.DictReader(h))", 1),
                               ("from csv import DictReader as D\nD(h)", 1), ("import csv\ncsv.writer(h)", 0), ("other.reader(h)", 0)):
            with self.subTest(source):
                self.assertEqual(csv_reads(source), number)

    def test_no_module_reads_more_tables_by_hand(self) -> None:
        allowed, now = json.loads(BASELINE.read_text(encoding="utf-8")), counts()
        more = {name: f"{allowed.get(name, 0)} -> {number}" for name, number in now.items() if number > allowed.get(name, 0)}
        self.assertEqual(more, {}, "read the table through bridgeforge/game_csv.py, which drops the rows the game drops")

    def test_the_numbers_follow_when_a_read_goes(self) -> None:
        allowed, now = json.loads(BASELINE.read_text(encoding="utf-8")), counts()
        fewer = {name: f"{number} -> {now.get(name, 0)}" for name, number in allowed.items() if now.get(name, 0) < number}
        self.assertEqual(fewer, {}, "run python -m tests.test_csv_reader_ratchet --write")


if __name__ == "__main__":
    if "--write" in sys.argv:
        old, new = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else {}, counts()
        kept = {name: min(number, old.get(name, 0)) if old else number for name, number in new.items()}
        BASELINE.write_text(json.dumps({name: number for name, number in kept.items() if number}, indent=2) + "\n", encoding="utf-8", newline="\n")
    else:
        unittest.main()

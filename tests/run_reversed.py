"""Run every test case in reverse discovery order, to expose order dependence (ROADMAP 70 H2.5; used by the weekly workflow).

`--part K/N` runs the K-th of N stretches of that order: on 2026-12-30 the whole suite had outgrown one job of 20 minutes. Each stretch keeps its neighbours, so a test
that spoils the next one is still found; one that spoils a test of another stretch is not."""
from __future__ import annotations

import argparse
import sys
import unittest
from collections.abc import Iterator
from pathlib import Path


def flatten(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def stretch(cases: list, part: str) -> list:
    """The K-th of N pieces of `cases`, one after another; together they are all of them."""
    number, _, of = part.partition("/")
    if not (number.isdecimal() and of.isdecimal() and 1 <= int(number) <= int(of)):
        raise argparse.ArgumentTypeError(f"{part!r} is not K/N with K from 1 to N")
    at = [len(cases) * cut // int(of) for cut in (int(number) - 1, int(number))]
    return cases[at[0]:at[1]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--part", default="1/1", metavar="K/N", help="the K-th of N stretches of the reversed order (default: all of it)")
    part = parser.parse_args(argv).part
    try:
        stretch([], part)
    except argparse.ArgumentTypeError as exc:
        parser.error(str(exc))
    # Discover as CI does (`unittest discover -s tests`): tests/ is not a package, so top_level_dir="." refused it
    # ("Start directory is not importable"; every weekly run until 2026-10-26). The repo root stays importable for the
    # tests' own `from tests.support import ...`.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    loaded = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=1, buffer=True).run(unittest.TestSuite(stretch(list(flatten(loaded))[::-1], part)))
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    sys.exit(main())

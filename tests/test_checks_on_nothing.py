"""A check that was given nothing to look at must not say that all is well (ROADMAP-3 106.4, kind K4: a check passes without having looked).

The whole-repository review found this kind more often than any other, each time in another command. Here every command whose name says that it
judges something is run on an empty folder: it must not end with 0. A new command of such a name is covered without being added anywhere. One that
does not look at the folder it is given stands in EXEMPT with the reason.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from bridgeforge.cli import build_parser, main
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir

JUDGES = re.compile(r"(?:^|[- ])(?:accept|audit|check|collisions|compat|coverage|doctor|drift|gate|gates|impact|lint|parity|preflight|proof|qualify|scan|users|verify)(?:$|[- ])")
EXEMPT = {
    "duplication-audit": "it reads this package's own source, not a folder it is given",
    "docs-index": "it reads this package's own source",
    "contract-check": "it reads this package and its sister projects on GitHub",
    "doctor": "it looks at this machine's Python and Java",
    "rig-doctor": "it asks the machine (registry, Java, launcher) as well as the rig; tests/test_rig_doctor.py has the missing rig",
    "scan": "a scan ends with 0 whatever it finds; the missing mod_info.json is one of its findings (test below)",
}


def leaves(parser: argparse.ArgumentParser, words: tuple[str, ...] = ()) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    groups = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    if not groups:
        yield " ".join(words), parser
    for group in groups:
        for name, below in group.choices.items():
            yield from leaves(below, (*words, name))


def words_for(name: str, parser: argparse.ArgumentParser, empty: Path) -> list[str]:
    """The command with the empty folder for every argument it asks for, or an allowed word where only some are."""
    given = name.split()
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction) or not (action.required or (action.nargs in ("?", "*") and action.type is Path and not action.option_strings)):
            continue
        value = sorted(map(str, action.choices))[0] if action.choices else "1" if action.type is int else str(empty) if action.type is Path else "x"
        given += [*action.option_strings[:1], *[value] * (action.nargs if isinstance(action.nargs, int) else 1)]
    return given


def answer(name: str, parser: argparse.ArgumentParser, root: Path) -> tuple[object, str]:
    """How the command ends on an empty folder, with an empty data folder and nothing in the current one."""
    empty = root / "empty"
    empty.mkdir(exist_ok=True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            return main(words_for(name, parser, empty)), out.getvalue()
        except SystemExit as exc:
            return exc.code, out.getvalue()


class ChecksOnNothingTests(unittest.TestCase):
    def test_no_check_is_content_with_an_empty_folder(self) -> None:
        content, crashed, looked = {}, {}, 0
        with resolved_temp_dir() as root, contextlib.chdir(root), mock.patch.dict(os.environ, {"BRIDGEFORGE_DATA_ROOT": str(root / "data")}):
            (root / "data").mkdir()
            for name, parser in leaves(build_parser()):
                if not JUDGES.search(name) or name in EXEMPT:
                    continue
                looked += 1
                try:
                    code, said = answer(name, parser, root)
                except Exception as exc:  # noqa: BLE001  any crash is the finding here
                    crashed[name] = f"{type(exc).__name__}: {exc}"
                    continue
                if not code:
                    content[name] = said.strip()[:200]
        self.assertGreater(looked, 40)
        self.assertEqual(content, {}, "it was given nothing to look at and ended with 0: say so and end with 2, or name it in EXEMPT with the reason")
        self.assertEqual(crashed, {}, "an empty folder ends in a traceback: say what is missing and end with 2")

    def test_a_scan_of_nothing_names_the_missing_mod_info(self) -> None:
        with resolved_temp_dir() as root:
            (root / "empty").mkdir()
            found = {finding.id for finding in scan_mod(root / "empty").findings}
        self.assertIn("missing-mod-info", found)

    def test_the_exempt_ones_are_commands(self) -> None:
        self.assertEqual(sorted(set(EXEMPT) - {name for name, _parser in leaves(build_parser())}), [])


if __name__ == "__main__":
    unittest.main()

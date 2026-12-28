"""ROADMAP-3 106.1: the review's list of places finds each kind of fault where it was found before."""
from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.support import resolved_temp_dir
from tests.support import write_text as _write

_PATH = Path(__file__).resolve().parents[1] / "tools" / "review-suspects.py"
_SPEC = importlib.util.spec_from_file_location("review_suspects", _PATH)
review = importlib.util.module_from_spec(_SPEC)
sys.modules["review_suspects"] = review  # dataclasses look their module up there
_SPEC.loader.exec_module(review)

LOG_CHECK = """
import csv, subprocess
KNOWN_HARMLESS = {"a"}

def ships(log):
    names = log.read_text().splitlines()
    if not names:
        return "no ship was logged"
    return names

def fights(hints):
    return "MODULE" in hints

def rows(path):
    if not path.is_file():
        return []
    return list(csv.DictReader(path.open()))

def start(command):
    return subprocess.Popen(command)

def label(path):
    return path.read_text() if path.is_file() else None

def size(path):
    try:
        found = path.stat().st_size
    except OSError:
        found = 0
    return found

def named(hint, text):
    return hint in text

def version(log_text):
    return "-RC" in log_text

def member(name, names):
    return name in names

def quiet(row):
    return row in KNOWN_HARMLESS

def regress(rig, prepatcher=False):
    return rig

def first():
    return regress(1, prepatcher=True)
"""
TESTS = """
class FakeGame:
    pass

class T:
    def test_nothing(self):
        self.assertEqual(find(), [])
    def test_something(self):
        self.assertEqual(find(), [])
        self.assertEqual(find(2), ["x"])
"""


class SuspectTests(unittest.TestCase):
    def _found(self, root: Path) -> set[tuple[str, str]]:
        _write(root / "bridgeforge" / "live" / "log.py", LOG_CHECK)
        _write(root / "bridgeforge" / "other.py", "\ufeffdef second():\n    return regress(2)\n")
        _write(root / "tests" / "test_x.py", TESTS)
        _write(root / "probe-mod" / "src" / "P.java", 'if (tag.contains("SHIP")) {\n}\n')
        _write(root / "tools" / "githooks" / "pre-push", 'grep x log || true\n')
        for top in (".claude", ".github"):
            _write(root / top / "notes.md", "text")
        found, unread = review.suspects(root)
        self.assertEqual(unread, [])
        return {(s.kind, s.where) for s in found}

    def test_each_kind_is_listed_where_it_occurs(self) -> None:
        with resolved_temp_dir() as root:
            found = self._found(root)
        self.assertEqual(found, {("K1", "ships"), ("K2", "fights"), ("K2", ""), ("K2", "named"), ("K2", "version"), ("K3", "start"), ("K4", "rows"), ("K4", "label"), ("K4", "size"), ("K4", ""), ("K5", "(module)"), ("K6", "second"),
                                 ("K7", "rows"), ("K8", "quiet"), ("K9", "T.test_nothing")})

    def test_the_table_counts_every_place_once(self) -> None:
        with resolved_temp_dir() as root:
            self._found(root)
            found, _ = review.suspects(root)
        self.assertIn("| live | 1 | 3 | 1 | 3 | 0 | 0 | 1 | 1 | 0 | 10 |", review.table(found))
        self.assertIn(f"| {len(found)} |", review.table(found).splitlines()[-1])

    def test_a_file_that_cannot_be_read_is_named_and_fails_the_run(self) -> None:
        with resolved_temp_dir() as root:
            self._found(root)
            _write(root / "bridgeforge" / "broken.py", "def (:\n")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                self.assertEqual(review.main(["--root", str(root), "--area", "live"]), 1)
        self.assertIn("bridgeforge/broken.py", err.getvalue())

    def test_a_folder_that_is_not_the_repository_fails_the_run(self) -> None:
        with resolved_temp_dir() as root, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(review.main(["--root", str(root)]), 1)
        self.assertIn("bridgeforge/: not a folder of", err.getvalue())

    def test_what_was_not_searched_is_said(self) -> None:
        with resolved_temp_dir() as root:
            self._found(root)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(review.main(["--root", str(root)]), 0)
        self.assertIn("Not searched (read these by hand): 2 .md", out.getvalue())

    def test_an_unknown_area_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            self._found(root)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                review.main(["--root", str(root), "--area", "lvie"])


if __name__ == "__main__":
    unittest.main()

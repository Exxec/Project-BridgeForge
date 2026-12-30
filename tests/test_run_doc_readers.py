"""`tests/run_doc_readers.py`: a new reader of a document is run on a documents-only pull request, and one that stopped reading is named (ROADMAP-3 114.2)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from tests import run_doc_readers as rd
from tests.support import resolved_temp_dir, write_text as _write

HEAD = "import pathlib, subprocess, sys, unittest\nROOT = pathlib.Path(__file__).resolve().parents[1]\nclass T(unittest.TestCase):\n    def test_it(self):\n        "


class DocReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        _write(self.root / "docs/A.md", "a")
        _write(self.root / "tests/note.md", "input, not documentation")
        _write(self.root / "tests/__init__.py", "")
        shutil.copytree(rd.ROOT / "tools", self.root / "tools", ignore=lambda _folder, names: [name for name in names if name != "ci-scope.py"])
        self.write_list({"test_old": ["docs/A.md"]})
        self.module("test_old", "(ROOT / 'docs/A.md').read_text()")

    def write_list(self, reads: dict, **more: object) -> None:
        _write(self.root / rd.LIST, json.dumps({"measured_on": "2026-01-01", "method": "x", "reads": reads, "modules": sorted(reads), **more}))

    def module(self, name: str, body: str) -> None:
        _write(self.root / f"tests/{name}.py", HEAD + body + "\n")

    def run_it(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rd.main(["--jobs", "4", *words], root=self.root)
        return code, out.getvalue()

    def picked(self) -> list[str]:
        """What CI runs on a pull request of documents."""
        return subprocess.run([sys.executable, str(self.root / "tools/ci-scope.py"), "--doc-tests"], capture_output=True, text=True, check=True).stdout.split()

    def test_a_new_reader_is_named_and_then_run_for_a_document(self) -> None:
        self.assertEqual(self.run_it(), (0, "[1/1] test_old: docs/A.md\n"))
        self.module("test_new", "subprocess.run([sys.executable, '-c', 'import sys; open(sys.argv[1]).read()', str(ROOT / 'docs/A.md')], check=True)")
        self.module("test_other", "(ROOT / 'tests/note.md').read_text(); (ROOT / 'docs/made.md').write_text('x')")
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("NEW: test_new", said)
        self.assertNotIn("test_other", said)
        self.assertEqual(self.picked(), ["tests.test_old"])
        self.run_it("--write")
        self.assertEqual(self.picked(), ["tests.test_new", "tests.test_old"])
        self.assertEqual(self.run_it()[0], 0)

    def test_one_that_reads_no_document_any_more_is_flagged(self) -> None:
        self.write_list({"test_old": ["docs/A.md"], "test_away": ["docs/A.md"]})
        self.module("test_old", "pass")
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("GONE: test_old", said)
        self.assertIn("GONE: test_away", said)
        self.assertNotIn("test_away", self.run_it("--only", "test_old")[1])  # it was not looked for

    def test_a_module_that_fails_is_not_judged_and_nothing_is_written(self) -> None:
        self.module("test_old", "self.fail('before it reads')")
        self.module("test_new", "(ROOT / 'docs/A.md').read_text()")
        before = (self.root / rd.LIST).read_text(encoding="utf-8")
        code, said = self.run_it("--write")
        self.assertEqual(code, 2)
        self.assertIn("NOT RUN TO ITS END: test_old", said)
        self.assertNotIn("GONE", said)
        self.assertEqual((self.root / rd.LIST).read_text(encoding="utf-8"), before)

    def test_a_module_that_only_opens_a_document_needs_a_written_reason(self) -> None:
        self.module("test_opens", "(ROOT / 'docs/A.md').read_text()")
        self.write_list({"test_old": ["docs/A.md"]}, not_by_content={"test_opens": {"docs/A.md": "uses nothing of it"}, "test_old2": {"docs/A.md": "x"}})
        code, said = self.run_it()
        self.assertEqual(code, 0)
        self.assertIn("without need: test_old2: docs/A.md", said)
        _write(self.root / "docs/B.md", "b")
        self.module("test_opens", "(ROOT / 'docs/A.md').read_text(); (ROOT / 'docs/B.md').read_text()")
        code, said = self.run_it()  # the reason was given for A alone
        self.assertEqual((code, "NEW: test_opens" in said), (1, True))

    def test_a_module_that_skipped_its_reading_test_stays_in_the_list(self) -> None:
        self.module("test_old", "self.skipTest('no such thing here')")
        code, said = self.run_it("--write")
        self.assertEqual(code, 0)
        self.assertIn("test_old skipped tests here", said)
        self.assertEqual(self.picked(), ["tests.test_old"])

    def test_copies_other_spellings_and_a_plus_are_reads(self) -> None:
        self.write_list({})
        ways = {"copy": "import shutil; shutil.copy2(ROOT / 'docs/A.md', ROOT / 'x.txt')", "tree": "import shutil; shutil.copytree(ROOT / 'docs', ROOT / 'other')", "plus": "open(ROOT / 'docs/A.md', 'a+').read()"}
        if os.name == "nt":
            ways |= {"long": "open('\\\\\\\\?\\\\' + str(ROOT / 'docs/A.md')).read()", "case": "open(str(ROOT / 'DOCS/a.MD')).read()"}
        (self.root / "tests/test_old.py").unlink()
        for name, body in ways.items():
            self.module(f"test_{name}", body)
        self.module("test_writes", "open(ROOT / 'docs/A.md', 'a').close()")
        self.assertEqual(self.run_it("--write", "--jobs", "1")[0], 1)  # one by one: Windows copies no file that another program has open to write
        self.assertEqual(json.loads((self.root / rd.LIST).read_text(encoding="utf-8"))["reads"], {f"test_{name}": ["docs/A.md"] for name in sorted(ways)})

    def test_what_ci_runs_must_be_what_the_list_says(self) -> None:
        self.write_list({"test_old": ["docs/A.md"]}, modules=[])
        self.assertEqual(self.run_it("--write")[0], 1)
        self.assertEqual(self.picked(), ["tests.test_old"])

    def test_the_folders_that_are_no_documentation_are_the_ones_of_the_scope_job(self) -> None:
        text = (rd.ROOT / "tools/ci-scope.py").read_text(encoding="utf-8")
        self.assertIn("CODE_FOLDERS = " + str(rd.CODE_FOLDERS).replace("'", '"'), text)
        self.assertEqual(Path(rd.LIST).name, "doc_tests.json")


if __name__ == "__main__":
    unittest.main()

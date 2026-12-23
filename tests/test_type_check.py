"""ROADMAP-3 105.4: no file gains type errors, and a mypy that did not finish never reads as clean."""
from __future__ import annotations

import contextlib
import io
import json
import re
import runpy
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401  installs the registry guard when this module runs alone (96.5 C4)
from bridgeforge.source_paths import python_sources
from tests.support import resolved_temp_dir

ROOT = Path(__file__).resolve().parents[1]
TOOL = runpy.run_path(str(ROOT / "tools" / "type-check.py"))
ONE = 'bridgeforge\\a.py:3: error: Bad  [arg-type]\nbridgeforge\\a.py:3: note: see\nFound 1 error in 1 file (checked 9 source files)\n'
TWO = ONE.replace("Found", "bridgeforge/a.py:9: error: Worse  [index]\nFound").replace("1 error ", "2 errors ")
CLEAN = "Success: no issues found in 9 source files\n"


class TypeCheckTests(unittest.TestCase):
    def _main(self, output: str, allowed: dict[str, int], *args: str) -> tuple[int, dict[str, int]]:
        with resolved_temp_dir() as root:
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({"schema_version": 1, "files": allowed}), encoding="utf-8")
            with mock.patch.dict(TOOL["main"].__globals__, {"BASELINE": baseline, "run_mypy": lambda: output}), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = TOOL["main"](list(args))
            return code, json.loads(baseline.read_text(encoding="utf-8"))["files"]

    def test_the_known_errors_pass_and_one_more_fails(self) -> None:
        self.assertEqual(self._main(ONE, {"bridgeforge/a.py": 1})[0], 0)
        self.assertEqual(self._main(TWO, {"bridgeforge/a.py": 1})[0], 1)

    def test_a_file_the_baseline_does_not_list_must_be_clean(self) -> None:
        self.assertEqual(self._main(ONE, {})[0], 1)
        self.assertEqual(self._main(CLEAN, {})[0], 0)

    def test_fixed_errors_must_be_recorded(self) -> None:
        self.assertEqual(self._main(CLEAN, {"bridgeforge/a.py": 1})[0], 1)
        self.assertEqual(self._main(CLEAN, {"bridgeforge/a.py": 1}, "--write"), (0, {}))

    def test_write_never_raises_the_baseline(self) -> None:
        allowed = {"bridgeforge/a.py": 1, "bridgeforge/b.py": 4}
        self.assertEqual(self._main(TWO, allowed, "--write"), (1, allowed))

    def test_a_run_that_did_not_finish_fails(self) -> None:
        for output in ("", "mypy: error: unrecognized arguments\nexit code 2", "bridgeforge/a.py:3: error: Bad  [arg-type]\n"):
            with self.subTest(output=output):
                self.assertEqual(self._main(output, {})[0], 2)

    def test_an_error_line_that_cannot_be_read_fails(self) -> None:
        self.assertEqual(self._main("bridgeforge: error: Odd shape\n" + ONE.replace("1 error ", "2 errors "), {"bridgeforge/a.py": 1})[0], 2)
        self.assertEqual(self._main(ONE.replace("a.py", "a.pyi"), {})[0], 1)

    def test_no_module_turns_the_check_off_for_itself(self) -> None:
        # `# mypy: ...` anywhere, or `# type: ignore` before the first statement, silences the whole file.
        off = re.compile(r"^\s*#\s*mypy\s*:|\A(?:\s*#[^\n]*\n)*\s*#\s*type:\s*ignore", re.MULTILINE)
        self.assertRegex("#!/x\n# type: ignore\nimport a\n", off)
        self.assertRegex("import a\n# mypy: ignore-errors\n", off)
        self.assertNotRegex("import a  # type: ignore\n", off)
        self.assertEqual([path.name for path in python_sources(ROOT / "bridgeforge") if off.search(path.read_text(encoding="utf-8"))], [])

    def test_the_baseline_names_files_that_exist(self) -> None:
        files = json.loads((ROOT / "tests" / "type_check_baseline.json").read_text(encoding="utf-8"))["files"]
        self.assertEqual([name for name in files if not (ROOT / name).is_file()], [])

    def test_the_counts_do_not_depend_on_the_machine(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]
        self.assertEqual((config["python_version"], config["platform"]), ("3.15", "win32"))
        self.assertTrue(config["check_untyped_defs"])
        self.assertNotIn("ignore_missing_imports", config)  # it would hide a broken import of our own
        self.assertRegex(TOOL["MYPY"], r"^mypy==\d")


if __name__ == "__main__":
    unittest.main()

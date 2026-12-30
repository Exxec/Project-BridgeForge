"""`tools/package_smoke.py`: a package that lacks a file, or leaves one behind, does not pass (ROADMAP-3 115.1). The real build runs weekly in CI."""
from __future__ import annotations

import json
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tests.support import resolved_temp_dir, write_text as _write
from tools import package_smoke as ps


class PackageSmokeTests(unittest.TestCase):
    def test_a_file_of_the_commit_that_is_not_in_the_wheel_is_named(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "bridgeforge/a.py", "")
            _write(root / "bridgeforge/rules/one.json", "{}")
            names = list(ps.hashes_of(root))
            self.assertEqual(names, ["bridgeforge/a.py", "bridgeforge/rules/one.json"])
            with zipfile.ZipFile(root / "x.whl", "w") as packed:
                packed.writestr("bridgeforge/a.py", "")
            self.assertEqual(ps.missing_from(root / "x.whl", names), ["bridgeforge/rules/one.json"])

    def test_no_setting_of_this_checkout_reaches_a_step_and_a_failure_keeps_its_log(self) -> None:
        code = "import os, sys; print(sorted(set(os.environ) & {'PYTHONPATH', 'BRIDGEFORGE_DATA_ROOT'})); sys.exit(int(sys.argv[1]))"
        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"PYTHONPATH": "here", "BRIDGEFORGE_DATA_ROOT": "there"}):
            self.assertEqual(ps.run([sys.executable, "-c", code, "0"], root, root / "one.log").strip(), "[]")
            with self.assertRaisesRegex(ps.SmokeError, "two: exit code 3"):
                ps.run([sys.executable, "-c", code, "3"], root, root / "two.log")
            self.assertIn("exit code 3", (root / "two.log").read_text(encoding="utf-8"))

    def test_a_mods_text_goes_out_and_comes_back_through_this_checkouts_own_command(self) -> None:
        with resolved_temp_dir() as root:
            for name, text in ps.MOD.items():
                _write(root / "mod" / name, text)
            command = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(Path(ps.__file__).parents[1])!r}); from bridgeforge.cli import main; sys.exit(main())"]
            ps.put_back(root, command, lambda step: root / f"{step}.log")
            with mock.patch.object(ps, "run"), self.assertRaisesRegex(ps.SmokeError, "did not come back"):
                _write(root / "translated/data/hulls/ship_data.csv", "name,id\n旗舰,smoke_ship\n")
                ps.put_back(root, command, lambda step: root / f"{step}.log")

    def test_the_installed_copy_must_come_from_the_environment_and_match_the_commit(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "env/bridgeforge/__init__.py", "")
            _write(root / "env/bridgeforge/part.py", "")
            _write(root / "digests.json", json.dumps(ps.hashes_of(root / "env")))

            def ask(home: str) -> str:
                return ps.run([sys.executable, "-c", ps.INSIDE, str(root / home), str(root / "digests.json")], root / "env", root / "modules.log")

            with mock.patch.dict(os.environ, {"PYTHONOPTIMIZE": "1"}):
                self.assertEqual(ask("env").strip(), "1 modules")
                with self.assertRaisesRegex(ps.SmokeError, "comes from"):
                    ask("elsewhere")
                _write(root / "env/bridgeforge/part.py", "x = 1")
                with self.assertRaisesRegex(ps.SmokeError, "missing or different.*part.py"):
                    ask("env")
                (root / "env/bridgeforge/part.py").unlink()
                with self.assertRaisesRegex(ps.SmokeError, "missing or different.*part.py"):
                    ask("env")

    def test_any_file_or_folder_that_was_not_there_before_is_left_over(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "lib/own.py", "")
            before = ps.files_of(root)
            _write(root / "lib/bridgeforge/__pycache__/a.pyc", "")
            ps.refuse_leftovers(before, root)
            for left in ("lib/tests/support.py", "lib/rules.json"):
                _write(root / left, "")
                with self.assertRaisesRegex(ps.SmokeError, left):
                    ps.refuse_leftovers(before, root)
                (root / left).unlink()
            with self.assertRaisesRegex(ps.SmokeError, "lib/tests"):
                ps.refuse_leftovers(before, root)

    def _smoke(self, root: Path, held: list[str], use=None) -> dict:
        """`smoke` with the build and the installation replaced: only what it judges itself is left."""
        def run(command: list[str], _folder: Path, _log: Path) -> str:
            if command[1] == "archive":
                import tarfile

                _write(root / "made/bridgeforge/a.py", "")
                _write(root / "made/bridgeforge/b.json", "{}")
                with tarfile.open(command[4], "w") as packed:
                    packed.add(root / "made/bridgeforge", "bridgeforge")
            if command[1] == "build":
                (root / "work/dist").mkdir()
                (root / "work/dist/b.tar.gz").write_bytes(b"")
                with zipfile.ZipFile(root / "work/dist/b.whl", "w") as packed:
                    for name in held:
                        packed.writestr(name, "")
            return "1234\n"

        with mock.patch.object(ps, "run", side_effect=run), mock.patch.object(ps, "use", side_effect=use or (lambda *_: ["install"])):
            return ps.smoke(root, "HEAD", root / "work")

    def test_both_packages_must_pass_and_the_report_names_the_digest(self) -> None:
        both = ["bridgeforge/a.py", "bridgeforge/b.json"]
        with resolved_temp_dir() as root:
            report = self._smoke(root, both)
            self.assertTrue(report["passed"])
            self.assertEqual([len(row["sha256"]) for row in report["packages"]], [64, 64])
            self.assertEqual(json.loads((root / "work/report.json").read_text(encoding="utf-8")), report)
        with resolved_temp_dir() as root:
            report = self._smoke(root, both[:1])
            self.assertFalse(report["passed"])
            self.assertIn("bridgeforge/b.json", next(row for row in report["packages"] if row["name"] == "b.whl")["problem"])
        with resolved_temp_dir() as root:
            self.assertFalse(self._smoke(root, both, use=ps.SmokeError("left after the uninstall"))["passed"])


if __name__ == "__main__":
    unittest.main()

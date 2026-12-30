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
                return ps.run([sys.executable, "-c", ps.INSIDE, str(root / home), str(root / "digests.json"), "bridgeforge", "PySide6"], root / "env", root / "modules.log")

            with mock.patch.dict(os.environ, {"PYTHONOPTIMIZE": "1"}):
                self.assertEqual(ask("env").strip(), "1 modules")
                with self.assertRaisesRegex(ps.SmokeError, "comes from"):
                    ask("elsewhere")
                for text, known in (("import PySide6.QtCore", True), ("import another_thing", False)):
                    _write(root / "env/bridgeforge/part.py", text)
                    _write(root / "digests.json", json.dumps(ps.hashes_of(root / "env")))
                    if known:
                        self.assertEqual(ask("env").strip(), "0 modules; not imported: bridgeforge.part (needs PySide6)")
                    else:
                        with self.assertRaisesRegex(ps.SmokeError, "another_thing"):
                            ask("env")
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
                _write(root / "made/pyproject.toml", '[project]\nname = "bridgeforge"\n')
                with tarfile.open(command[4], "w") as packed:
                    packed.add(root / "made/bridgeforge", "bridgeforge")
                    packed.add(root / "made/pyproject.toml", "pyproject.toml")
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


class OtherProjectTests(unittest.TestCase):
    def test_a_project_is_known_by_its_own_name_and_another_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            for text, name in (('[project]\nname = "voidsmith"\n', "voidsmith"), ('[project]\nname = "other"\n', None), ("", None)):
                _write(root / "pyproject.toml", text)
                if name:
                    self.assertEqual(ps.project_of(root), name)
                else:
                    with self.assertRaisesRegex(ps.SmokeError, "is not one of bridgeforge, salvor"):
                        ps.project_of(root)

    def test_a_package_below_src_is_named_as_it_is_installed_and_only_the_named_file_is_left_out(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("src/pack/a.py", "src/pack/picture.webp", "src/pack/table.json", "src/pack/mod/x.json", "src/other/b.py"):
                _write(root / name, "")
            self.assertEqual(list(ps.hashes_of(root / "src", "pack", ("pack/picture.webp", "pack/mod/"))), ["pack/a.py", "pack/table.json"])

    def test_a_tool_that_ends_well_but_did_nothing_does_not_pass(self) -> None:
        said = {"fingerprint": '{"original": {"markets": {"comparable": true, "count": 0}}}'}
        for name, project in ps.PROJECTS.items():
            with self.subTest(name), resolved_temp_dir() as root:
                with mock.patch.object(ps, "run", side_effect=lambda command, *_: said.get(command[1], "") if len(command) > 1 else ""):
                    with self.assertRaises(ps.SmokeError):
                        project.use(root, ["tool"], ["python"], lambda step, at=root: at / f"{step}.log", root)

    def test_salvor_is_installed_together_with_this_checkouts_bridgeforge(self) -> None:
        packed: list[tuple] = []

        def pack(repo: Path, commit: str, work: Path) -> tuple[Path, Path, str]:
            packed.append((repo, commit))
            name = "salvor" if len(packed) == 1 else "bridgeforge"
            _write(work / f"src/{name}/a.py", "")
            _write(work / "src/pyproject.toml", f'[project]\nname = "{name}"\n')
            _write(work / f"dist/{name}.tar.gz", "")
            with zipfile.ZipFile(work / f"dist/{name}.whl", "w") as held:
                held.writestr(f"{name}/a.py", "")
            return work / "src", work / "dist", f"commit of {name}"

        with resolved_temp_dir() as root, mock.patch.object(ps, "pack", side_effect=pack), mock.patch.object(ps, "use", return_value=[]) as use:
            report = ps.smoke(root / "salvor", "abc", root / "work")
        self.assertEqual(packed, [(root / "salvor", "abc"), (ps.HERE, "HEAD")])
        self.assertEqual((report["project"], report["commit"], report["bridgeforge_commit"]), ("salvor", "commit of salvor", "commit of bridgeforge"))
        self.assertEqual([[path.name for path in call.args[4]] for call in use.call_args_list], [["bridgeforge.whl"]] * 2)


if __name__ == "__main__":
    unittest.main()

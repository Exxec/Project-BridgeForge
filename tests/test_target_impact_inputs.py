"""ROADMAP-3 107.1: a target-impact checkpoint record is used again only while the files it was computed from are the same."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import target_impact as impact_module
from bridgeforge.api_sources import SOURCE_ZIP
from bridgeforge.target_impact import mod_impact, target_impact
from bridgeforge.target_impact_inputs import checkpoint_header, mod_inputs
from tests.support import javac_path, resolved_temp_dir
from tests.test_jar_linkage import _compile, _jar
from tests.test_target_impact import _PKG, NEW_CORE, OLD_CORE, _mod

# A game class the new core dropped. The first library build carries it, so a mod calling it works; the second build does not.
_GONE = {_PKG + "Gone.java": "package com.fs.starfarer.api.combat; public class Gone { public static int count() { return 1; } }"}
APP = {"mod/App.java": "package mod; public class App { int n() { return com.fs.starfarer.api.combat.Gone.count(); } }"}
OTHER = {"lib/Other.java": "package lib; public class Other { }"}


class _Stop(Exception):
    """Stands for the person or the machine that ended the first run."""


class ResumeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _fixture(self, root: Path) -> None:
        self.old, self.new, self.queue = root / "old", root / "new", root / "queue"
        self.checkpoint = root / "out" / "TARGET_IMPACT.partial.jsonl"
        self.old_classes = _compile(self.javac, root / "oldbuild", {**OLD_CORE, **_GONE})
        _jar(self.old_classes, self.old / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "newbuild", NEW_CORE), self.new / "starfarer.api.jar")
        ready = _compile(self.javac, root / "ready", {**OTHER, **_GONE})
        self.lacking = _compile(self.javac, root / "lacking", OTHER)
        app = _compile(self.javac, root / "appbuild", APP, classpath=self.old_classes)
        _mod(self.queue, "alone", {"id": "alone"}, None)
        _mod(self.queue, "app", {"id": "app", "dependencies": [{"id": "lib"}]}, app)
        _mod(self.queue, "lib", {"id": "lib"}, ready)

    def _run(self, *, stop_after: int | None = None) -> tuple[dict | None, list[str]]:
        """(result or None when interrupted, names of the mods that were checked and not taken from the checkpoint)."""
        checked: list[str] = []

        def counted(folder: Path, *args) -> dict:
            checked.append(folder.name)
            return mod_impact(folder, *args)

        def progress(done: int, *_rest) -> None:
            if done == stop_after:
                raise _Stop

        with mock.patch.object(impact_module, "mod_impact", counted):
            try:
                return target_impact([self.queue], self.old, self.new, checkpoint=self.checkpoint, progress=progress), checked
            except _Stop:
                return None, checked

    @staticmethod
    def _verdict(result: dict, mod: str) -> str:
        return next(r["verdict"] for r in result["records"] if r["mod"] == f"queue/{mod}")

    def test_a_dependency_replaced_at_the_same_path_is_checked_again(self) -> None:
        with resolved_temp_dir() as root:
            self._fixture(root)
            interrupted, first = self._run(stop_after=2)
            self.assertIsNone(interrupted)
            self.assertEqual(first, ["alone", "app"])
            saved = [json.loads(line) for line in self.checkpoint.read_text(encoding="utf-8").splitlines()[1:]]
            self.assertEqual({s["key"]: s["value"]["record"]["verdict"] for s in saved}["queue/app"], "CLEAN")
            _jar(self.lacking, self.queue / "lib" / "jars" / "lib.jar")
            resumed, second = self._run()
            clean = target_impact([self.queue], self.old, self.new)
        self.assertEqual(self._verdict(resumed, "app"), "BREAKS")
        self.assertEqual(resumed["records"], clean["records"])
        self.assertEqual(second, ["app", "lib"])  # `alone` has not changed, so its record is used again

    def test_an_unchanged_resume_checks_only_what_was_left(self) -> None:
        with resolved_temp_dir() as root:
            self._fixture(root)
            self._run(stop_after=2)
            result, checked = self._run()
            clean = target_impact([self.queue], self.old, self.new)
        self.assertEqual(checked, ["lib"])
        self.assertEqual(result["records"], clean["records"])

    def test_a_changed_mod_is_checked_again_and_its_new_record_is_the_one_kept(self) -> None:
        with resolved_temp_dir() as root:
            self._fixture(root)
            self._run(stop_after=2)
            source = self.queue / "alone" / "data" / "Brain.java"
            source.parent.mkdir()
            source.write_text("class Brain { Object c(ShipAPI s) { return s.isBeingIgnored(); } }\n", encoding="utf-8")
            _, second = self._run(stop_after=2)
            result, third = self._run()
        self.assertEqual(second[0], "alone")
        self.assertEqual(third, ["lib"])
        self.assertEqual(self._verdict(result, "alone"), "BREAKS")

    def test_a_core_replaced_at_the_same_path_starts_over(self) -> None:
        with resolved_temp_dir() as root:
            self._fixture(root)
            self._run(stop_after=2)
            _jar(self.old_classes, self.new / "starfarer.api.jar")
            _, checked = self._run()
        self.assertEqual(checked, ["alone", "app", "lib"])

    def test_a_changed_check_starts_over(self) -> None:
        with resolved_temp_dir() as root:
            self._fixture(root)
            self._run(stop_after=2)
            with mock.patch("bridgeforge.target_impact_inputs.scanner_identity", return_value="another"):
                _, checked = self._run()
        self.assertEqual(checked, ["alone", "app", "lib"])


class InputTests(unittest.TestCase):
    def test_what_the_checks_read_changes_the_digest_and_a_report_does_not(self) -> None:
        with resolved_temp_dir() as root:
            folder = _mod(root, "m", {"id": "m"}, None)
            before = mod_inputs(folder, [])
            (folder / "reports").mkdir()
            (folder / "reports" / "scan.json").write_text("{}", encoding="utf-8")
            self.assertEqual(mod_inputs(folder, []), before)
            (folder / "reports" / "Old.java").write_text("class Old {}", encoding="utf-8")
            self.assertNotEqual(mod_inputs(folder, []), before)

    def test_a_declared_jar_counts_in_any_folder(self) -> None:
        with resolved_temp_dir() as root:
            for place in ("reports", "graphics", "jars"):
                folder = _mod(root, place, {"id": "m", "jars": [f"{place}/a.jar"]}, None)
                jar = folder / place / "a.jar"
                jar.parent.mkdir(exist_ok=True)
                jar.write_bytes(b"one")
                before = mod_inputs(folder, [])
                jar.write_bytes(b"two")  # the same size
                with self.subTest(place=place):
                    self.assertNotEqual(mod_inputs(folder, []), before)

    def test_the_build_of_the_authors_original_counts(self) -> None:
        with resolved_temp_dir() as root:
            folder = _mod(root / "ws", "working", {"id": "m"}, None)
            info = root / "ws" / "original" / "Mod" / "mod_info.json"
            info.parent.mkdir(parents=True)
            info.write_text(json.dumps({"id": "m", "gameVersion": "0.9a"}), encoding="utf-8")
            before = mod_inputs(folder, [])
            info.write_text(json.dumps({"id": "m", "gameVersion": "0.98a"}), encoding="utf-8")
            self.assertNotEqual(mod_inputs(folder, []), before)

    def test_an_unreadable_input_is_never_reused(self) -> None:
        with resolved_temp_dir() as root:
            folder = _mod(root, "m", {"id": "m"}, None)
            self.assertIsNone(mod_inputs(folder, [root / "gone.jar"]))

    def test_the_api_sources_beside_a_core_are_part_of_it(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("old", "new"):
                (root / name).mkdir()
            before = checkpoint_header(root / "old", root / "new", [])
            (root / "new" / SOURCE_ZIP).write_bytes(b"other")
            after = checkpoint_header(root / "old", root / "new", [])
        self.assertEqual(before["old_core_inputs"], after["old_core_inputs"])
        self.assertNotEqual(before["new_core_inputs"], after["new_core_inputs"])


if __name__ == "__main__":
    unittest.main()

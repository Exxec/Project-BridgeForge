"""hullmod-instance-state: the class in the jar is what runs, not a loose or source copy of it (ROADMAP-3 104.35)."""
from __future__ import annotations

import subprocess
import unittest
import zipfile
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir, write_text

BASE = "package com.fs.starfarer.api.combat; public class BaseHullMod {}\n"
SHARED = ("package data.hullmods; import com.fs.starfarer.api.combat.BaseHullMod;\n"
          "public class Neck extends BaseHullMod {\n    private float timer = 0f;\n"
          "    public void advance(float amount) {\n        timer += amount;\n    }\n}\n")
FIXED = "package data.hullmods; public class Neck extends com.fs.starfarer.api.combat.BaseHullMod { public void advance(float amount) {} }\n"


class JarDecidesTests(unittest.TestCase):
    def _files(self, jar_text: str | None) -> list[str]:
        """The files the check names for a mod whose loose script is SHARED and whose jar holds `jar_text` compiled."""
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        with resolved_temp_dir() as directory:
            root = Path(directory)
            mod = root / "mod"
            write_text(mod / "mod_info.json", '{"id":"kt","jars":["jars/kt.jar"]}')
            write_text(mod / "data/hullmods/Neck.java", SHARED)
            if jar_text is not None:
                write_text(root / "src/BaseHullMod.java", BASE)
                write_text(root / "src/Neck.java", jar_text)
                subprocess.run([javac, "-encoding", "UTF-8", "-d", str(root / "out"), str(root / "src/BaseHullMod.java"), str(root / "src/Neck.java")], check=True)
                (mod / "jars").mkdir()
                with zipfile.ZipFile(mod / "jars/kt.jar", "w") as archive:
                    archive.write(root / "out/data/hullmods/Neck.class", "data/hullmods/Neck.class")
            return sorted(str(f.file) for f in scan_mod(mod).findings if f.id == "hullmod-instance-state")

    def test_a_loose_script_no_jar_replaces_is_reported(self) -> None:
        self.assertEqual(self._files(None), ["data/hullmods/Neck.java"])

    def test_a_loose_script_whose_jar_class_is_fixed_is_not(self) -> None:
        self.assertEqual(self._files(FIXED), [])

    def test_a_script_the_jar_has_wrong_too_keeps_its_source_finding(self) -> None:
        self.assertIn("data/hullmods/Neck.java", self._files(SHARED))


if __name__ == "__main__":
    unittest.main()

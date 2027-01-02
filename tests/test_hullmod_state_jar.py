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
    def _files(self, jar_text: str | None, source: str = SHARED, loose: str = "") -> list[str]:
        """The files the check names for a mod whose loose script is `source` and whose jar holds `jar_text` compiled."""
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        with resolved_temp_dir() as directory:
            root = Path(directory)
            mod = root / "mod"
            write_text(mod / "mod_info.json", '{"id":"kt","jars":["jars/kt.jar"]}')
            write_text(mod / "data/hullmods/Neck.java", source)
            if loose:
                write_text(mod / "data/scripts/E.java", loose)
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

    def test_an_array_the_jar_shares_too_is_reported_though_the_jar_check_cannot_see_it(self) -> None:
        # Review of PR 405: Kingdom of Terra's KT_Biter fills `skull[0]` per ship; the field itself is never assigned again.
        source = SHARED.replace("float timer = 0f", "float[] seen = new float[1]").replace("timer +=", "seen[0] +=")
        self.assertEqual(self._files(source, source), ["data/hullmods/Neck.java"])
        self.assertEqual(self._files(FIXED, source), [])

    def test_a_plain_value_the_jar_only_sets_once_is_not_shared_state(self) -> None:
        once = SHARED.replace("        timer += amount;\n", "        amount += timer;\n")
        self.assertEqual(self._files(once), [])

    def test_a_field_that_is_only_ever_written_is_not_shared_state(self) -> None:
        # 104.74: FSF's Kotlin hull mods keep `var id` and `var lastTime`; only their generated getters read them, and nothing calls those.
        accessors = "    public float getTimer() { return timer; }\n    public void setTimer(float t) { timer = t; }\n"
        written = SHARED.replace("timer += amount;", "timer = amount;").replace("private float timer = 0f;\n", "private float timer = 0f;\n" + accessors)
        jar = "jars/kt.jar!data/hullmods/Neck.class"
        self.assertNotIn(jar, self._files(written))
        for why, text in {"its own getter is called": written.replace("timer = amount;", "timer = amount; float now = getTimer();"),
                          "another method reads it": written.replace("timer = amount;", "timer = timer + amount;")}.items():
            with self.subTest(why):
                self.assertIn(jar, self._files(text))
        game = written.replace("timer", "nameColor").replace("getTimer", "getNameColor").replace("setTimer", "setNameColor")
        for why, text in {"the game asks for it": game,
                          "an interface offers it": written.replace("Neck extends BaseHullMod", "Neck extends BaseHullMod implements java.util.function.Supplier<Float>").replace(
                              "    public void advance", "    public Float get() { return 1f; }\n    public void advance"),
                          "an inner class reads it in a method of that name": written.replace(
                              "return timer; }", "return 1f; }").replace("    public void advance", "    class V { float getTimer() { return timer; } }\n    public void advance")}.items():
            with self.subTest(why):
                self.assertIn(jar, self._files(text))
        for why, script in {"a loose script calls the getter": "class E { float f(Neck n) { return n.getTimer(); } }",
                            "a loose script extends the class": "class E extends data.hullmods.Neck { }"}.items():
            with self.subTest(why):
                self.assertIn(jar, self._files(written, loose=script))


if __name__ == "__main__":
    unittest.main()

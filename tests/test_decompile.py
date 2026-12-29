"""decompile-jar (ROADMAP 44): a jar's classes as an editable source tree."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from bridgeforge.decompile import KOTLIN_NEXT, count_sources, decompile_jar
from bridgeforge.bytecode.java_toolchain import find_jdk
from tests.support import local_data_root


class DecompileJarTests(unittest.TestCase):
    def test_a_jar_becomes_a_source_tree(self) -> None:
        jdk, tools = find_jdk() or find_jdk(repo_root=local_data_root()), local_data_root() / "In operation" / "_tools"
        vineflower = max(tools.glob("vineflower*.jar"), default=None)
        if jdk is None or vineflower is None:
            self.skipTest(f"needs a JDK and {tools}/vineflower*.jar")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src" / "data").mkdir(parents=True)
            (root / "src" / "data" / "Mod.java").write_text("package data;\npublic class Mod { public int go() { return 3; } }\n", encoding="utf-8")
            subprocess.run([str(jdk.javac), "-encoding", "UTF-8", "-d", str(root / "classes"), str(root / "src" / "data" / "Mod.java")], check=True)
            with zipfile.ZipFile(root / "m.jar", "w") as z:
                z.write(root / "classes" / "data" / "Mod.class", "data/Mod.class")
            result = decompile_jar(root / "m.jar", root / "out", vineflower, jdk.home)
            text = (root / "out" / "data" / "Mod.java").read_text(encoding="utf-8")
        self.assertEqual((result["exit_code"], result["sources"]), (0, 1))
        self.assertIn("return 3;", text)
        with self.assertRaises(ValueError):
            decompile_jar(Path(directory) / "missing.jar", Path(directory) / "x")
        self.assertEqual(result["kotlin_sources"], 0)
        self.assertIn("rebuild-jar", result["next"])

    def test_kotlin_sources_are_counted_apart_from_java(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a" / "b").mkdir(parents=True)
            for name in ("One.java", "Two.kt", "Three.kt", "x.kotlin_module"):
                (root / "a" / "b" / name).write_text("", encoding="utf-8")
            self.assertEqual(count_sources(root), (1, 2))
        self.assertIn("cannot compile", KOTLIN_NEXT)


if __name__ == "__main__":
    unittest.main()

"""What the game's script class loader refuses (RC8-98; ROADMAP-3 106.3)."""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from bridgeforge.rebuild_jar import _parse_class
from bridgeforge.scan.scan_sandbox import game_refuses, sandbox_forbidden, source_forbidden
from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_rc8_bytecode_checks import build_class_file, write_jar

SANDBOX = "script-sandbox-forbidden-api"
UNUSED = "sandbox-forbidden-in-unused-library"
INFO = '{"id":"m","name":"M","version":"1","gameVersion":"0.98a","jars":["jars/m.jar"]}'


def _found(root: Path, finding: str = SANDBOX) -> list:
    return [f for f in scan_mod(root).findings if f.id == finding]


def _jar_mod(root: Path, classes: dict[str, bytes]) -> Path:
    _write(root / "mod_info.json", INFO)
    write_jar(root / "jars" / "m.jar", {f"{name}.class": data for name, data in classes.items()})
    return root


def _compile(folder: Path, name: str, source: str) -> bytes:
    _write(folder / f"{name}.java", source)
    subprocess.run([javac_path(), "-encoding", "UTF-8", "-proc:none", "--release", "17", "-d", str(folder / "out"), str(folder / f"{name}.java")],
                   check=True, capture_output=True)
    return (folder / "out" / f"{name}.class").read_bytes()


class GameRuleTests(unittest.TestCase):
    def test_the_names_the_game_refuses(self) -> None:
        for name in ("java.io.File", "java.io.StringWriter", "java.io.ByteArrayOutputStream", "java.io.FileNotFoundException",
                     "java.io.UnsupportedEncodingException", "java.io.ObjectInput", "java.io.Externalizable", "java.io.FileWriter",
                     "java.nio.file.Files", "java.nio.file.FileSystem", "java.lang.reflect.Field", "java.lang.reflect.Array",
                     "javax.script.ScriptEngineManager", "java.util.prefs.Preferences", "sun.reflect.misc.MethodUtil"):
            with self.subTest(name):
                self.assertTrue(game_refuses(name))
                self.assertTrue(game_refuses(name.replace(".", "/")))

    def test_the_names_the_game_allows(self) -> None:
        for name in ("java.io.FileReader", "java.io.BufferedReader", "java.io.PrintWriter", "java.io.Serializable", "java.io.IOException",
                     "java.nio.file.Path", "java.nio.file.Paths", "java.nio.ByteBuffer", "java.lang.reflect.InvocationTargetException",
                     "java.lang.reflect.Type", "java.lang.Class", "java.util.List", "java.lang.invoke.MethodHandles"):
            with self.subTest(name):
                self.assertFalse(game_refuses(name))

    def test_an_array_counts_as_its_element_class(self) -> None:
        self.assertEqual(sandbox_forbidden(["[[Ljava/io/File;", "[I", "[Ljava/lang/String;"]), ["java/io/File"])

    def test_a_class_named_only_in_a_throws_clause_is_not_refused(self) -> None:
        if javac_path() is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            idle = _compile(root, "Idle", "public class Idle { void f() throws java.io.FileNotFoundException {} }")
            thrown = _compile(root, "Thrown", "public class Thrown { void f() throws java.io.FileNotFoundException { throw new java.io.FileNotFoundException(); } }")
            caught = _compile(root, "Caught", 'public class Caught { void f() { try { "a".getBytes("UTF-8"); } catch (java.io.UnsupportedEncodingException e) { } } }')
            cast = _compile(root, "Cast", "public class Cast { Object f(Object o) throws java.io.FileNotFoundException { return (java.io.FileNotFoundException) o; } }")
        self.assertEqual(_parse_class(idle).sandbox_refused, [])
        self.assertEqual(_parse_class(thrown).sandbox_refused, ["java/io/FileNotFoundException"])
        self.assertEqual(_parse_class(caught).sandbox_refused, ["java/io/UnsupportedEncodingException"])
        self.assertEqual(_parse_class(cast).sandbox_refused, ["java/io/FileNotFoundException"])


class SourceRuleTests(unittest.TestCase):
    def test_a_wildcard_import_is_resolved(self) -> None:
        self.assertEqual(source_forbidden("import java.lang.reflect.*;\nclass A { Field f; Type t; }"), ["java.lang.reflect.Field"])
        self.assertEqual(source_forbidden("import java.io.*;\nclass A { void f() { new File(\"x\"); } }"), ["java.io.File"])
        self.assertEqual(source_forbidden("import java.io.*;\nclass A { void f(BufferedReader r) throws IOException {} }"), [])

    def test_a_class_of_the_mod_wins_over_a_wildcard_import(self) -> None:
        self.assertEqual(source_forbidden("import java.lang.reflect.*;\nimport my.pack.Field;\nclass A { Field f; }"), [])
        self.assertEqual(source_forbidden("import java.lang.reflect.*;\nclass A { Field f; }", frozenset({"Field"})), [])
        self.assertEqual(source_forbidden("import java.lang.reflect.*;\nclass A { int x = other.Field; }"), [])

    def test_text_in_a_string_counts_only_when_the_script_loader_is_asked(self) -> None:
        self.assertEqual(source_forbidden('class A { Object f = Class.forName("java.lang.reflect.Field"); }'), ["java.lang.reflect.Field"])
        self.assertEqual(source_forbidden('class A { Object f = Class.forName("java.lang.reflect.Field", false, Class.class.getClassLoader()); }'), [])
        self.assertEqual(source_forbidden('class A { String s = "java.io.File is refused"; }'), [])


class SandboxScanTests(unittest.TestCase):
    def test_a_jar_class_using_string_writer_is_reported_and_one_using_file_reader_is_not(self) -> None:
        with resolved_temp_dir() as root:
            mod = _jar_mod(root, {"m/Bad": build_class_file("m/Bad", extra_class_refs=("java/io/StringWriter", "java/io/PrintWriter")),
                                  "m/Good": build_class_file("m/Good", extra_class_refs=("java/io/FileReader", "java/nio/file/Paths"))})
            found = _found(mod)
        self.assertEqual([f.evidence for f in found], [["class:m.Bad", "forbidden:java.io.StringWriter"]])

    def test_scripts_outside_data_scripts_and_jar_sources_are_read(self) -> None:
        source = "import java.io.File;\npublic class H { File f; }"
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id":"m"}')
            for name in ("data/hullmods/H.java", "data/missions/one/H.java", "jars/src/H.java", "disabled_files/data/H.java", "data/disabled_files/H.java"):
                _write(root / name, source)
            found = _found(root)
        self.assertEqual(sorted(f.file for f in found), ["data/hullmods/H.java", "data/missions/one/H.java", "jars/src/H.java"])

    def test_a_script_a_loaded_jar_holds_is_judged_by_the_jar(self) -> None:
        with resolved_temp_dir() as root:
            mod = _jar_mod(root, {"data/hullmods/H": build_class_file("data/hullmods/H"), "m/S": build_class_file("m/S")})
            _write(mod / "data" / "hullmods" / "H.java", "import java.io.File;\nclass H { File f; }")
            _write(mod / "jars" / "src" / "m" / "S.java", "import java.io.File;\nclass S { File f; }")
            self.assertEqual(_found(mod), [])

    def _joml(self, *mod_refs: str) -> dict[str, bytes]:
        return {"org/joml/Vector3f": build_class_file("org/joml/Vector3f", extra_class_refs=("java/io/ObjectInput",)),
                "org/joml/Helper": build_class_file("org/joml/Helper", extra_class_refs=("org/joml/Vector3f",)),
                "module-info": build_class_file("module-info", extra_class_refs=("org/joml/Vector3f",)),
                "m/Plugin": build_class_file("m/Plugin", extra_class_refs=mod_refs)}

    def test_a_bundled_library_no_mod_code_reaches_is_not_critical(self) -> None:
        with resolved_temp_dir() as root:
            mod = _jar_mod(root, self._joml())
            self.assertEqual(_found(mod), [])
            unused = _found(mod, UNUSED)
        self.assertEqual([(f.severity, f.evidence) for f in unused], [("info", ["library:JOML", "class-count:1", "org.joml.Vector3f"])])

    def test_a_library_class_reached_through_the_library_or_a_source_stays_critical(self) -> None:
        with resolved_temp_dir() as root:
            mod = _jar_mod(root, self._joml("org/joml/Helper"))
            self.assertEqual([f.evidence[0] for f in _found(mod)], ["class:org.joml.Vector3f"])
        for line in ("import org.joml.Vector3f;", "import org.joml.*;"):
            with resolved_temp_dir() as root:
                mod = _jar_mod(root, self._joml())
                _write(mod / "data" / "scripts" / "A.java", f"{line}\nclass A {{ }}")
                self.assertEqual([f.evidence[0] for f in _found(mod)], ["class:org.joml.Vector3f"], line)

    def test_a_mods_own_unreferenced_class_is_never_excused(self) -> None:
        with resolved_temp_dir() as root:
            mod = _jar_mod(root, {"m/Alone": build_class_file("m/Alone", extra_class_refs=("java/lang/reflect/Field",))})
            self.assertEqual(len(_found(mod)), 1)


if __name__ == "__main__":
    unittest.main()

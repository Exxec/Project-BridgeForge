"""`research diff`: what differs besides method bodies, which mod of a pack is compared, and "no changes" only when all was read (ROADMAP-3 106.3, area 6 B3 to B5)."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from bridgeforge.research.research_decompile import decompile_jar_classes
from bridgeforge.research.research_diff import build_diff, render_markdown, stdout_summary
from bridgeforge.research.research_methods import MethodMap, resolve_methods
from bridgeforge.research.research_sides import DiffError, own_id, read_side
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_research_diff import make_jar
from tests.test_research_inputs import TOOLCHAIN

GUN = """package a;

public class Gun {
    private float range = %sF;
    private int n;

    public Gun() {
        this.n = 3;
    }

    public void fire() {
    }
}
"""
GUN_INDEX = {"a/Gun": [{"name": "<init>", "descriptor": "()V", "lines": [2, 5], "body_digest": "?"}, {"name": "fire", "descriptor": "()V", "lines": [9], "body_digest": "f"}]}
GUN_PAIRS = [[2, 4], [5, 8], [9, 12]]


def same_index(jar: Path):
    """Two jars whose method bodies are all equal."""
    return {"a/C": [{"name": "go", "descriptor": "()V", "lines": [], "body_digest": "g"}]}, ""


def compiled(jar: Path, sources: dict[str, str]) -> Path:
    folder = jar.parent / f"{jar.stem}-src"
    for name, text in sources.items():
        _write(folder / name, text)
    javac = javac_path()
    assert javac is not None
    done = subprocess.run([javac, "-encoding", "UTF-8", "--release", "17", "-proc:none", "-d", str(folder / "out"), *(str(folder / name) for name in sources)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    with zipfile.ZipFile(jar, "w") as archive:
        for path in sorted((folder / "out").rglob("*.class")):
            archive.write(path, path.relative_to(folder / "out").as_posix())
    return jar


def mod(folder: Path, ident: str, script: str = "") -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": ident}))
    if script:
        _write(folder / "data" / "scripts" / "S.java", script)
    return folder


class GunRunner:
    """Stands in for Vineflower: the class's text by the marker in its bytes."""

    def __init__(self) -> None:
        self.runs = 0

    def __call__(self, toolchain, source: Path, output: Path) -> tuple[int, str]:
        self.runs += 1
        for path in source.rglob("*.class"):
            name = path.relative_to(source).as_posix().removesuffix(".class")
            _write(output / f"{name}.java", f"// {toolchain.vineflower_version}\n" if name != "a/Gun" else GUN % ("800.0" if b"new" in path.read_bytes() else "500.0"))
            _write(output / f"{name}.lines.json", json.dumps({"pairs": GUN_PAIRS}))
        return 0, ""


def gun_jar(path: Path, marker: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a/Gun.class", marker)
        archive.writestr("a/Other.class", marker)
    return path


class InitialiserTests(unittest.TestCase):
    def test_a_changed_field_value_is_shown_with_the_constructor_it_belongs_to(self) -> None:
        def index(jar: Path):
            return {"a/Gun": [{**m, "body_digest": m["body_digest"].replace("?", jar.stem)} for m in GUN_INDEX["a/Gun"]]}, ""

        with resolved_temp_dir() as root, mock.patch("bridgeforge.research.research_diff.find_toolchain", return_value=(TOOLCHAIN, "")):
            result = build_diff(gun_jar(root / "old.jar", "old"), gun_jar(root / "new.jar", "new"), indexer=index, runner=GunRunner())
        row = result["methods"][0]
        self.assertEqual((row["id"], row["status"]), ("a/Gun#<init> ()V", "DIFFED"))
        self.assertIn("-    private float range = 500.0F;", row["diff"])
        self.assertIn("+    private float range = 800.0F;", row["diff"])

    def test_only_initialisers_take_lines_from_outside_their_body(self) -> None:
        rows = resolve_methods("a/Gun", [{"name": n, "descriptor": "()V", "lines": [2, 5]} for n in ("<init>", "fire")], [(2, 4), (5, 8)], [(6, 8)])
        found = MethodMap("a/Gun", tuple(rows))
        self.assertEqual((found.outside_lines("a/Gun#<init> ()V"), found.outside_lines("a/Gun#fire ()V")), ([4], []))


    def test_a_static_initialiser_leaves_out_the_lines_between_its_own(self) -> None:
        def index(jar: Path):
            return {"a/Gun": [{"name": "<clinit>", "descriptor": "()V", "lines": [2, 9], "body_digest": jar.stem}]}, ""

        def runner(toolchain, source: Path, output: Path) -> tuple[int, str]:
            new = b"new" in (source / "a" / "Gun.class").read_bytes()
            _write(output / "a" / "Gun.java", f"class Gun {{\n  static int A = {2 if new else 1};\n  static final int INLINED = {8 if new else 7};\n  static int B = 3;\n}}\n")
            _write(output / "a" / "Gun.lines.json", json.dumps({"pairs": [[2, 2], [9, 4]]}))
            return 0, ""

        with resolved_temp_dir() as root, mock.patch("bridgeforge.research.research_diff.find_toolchain", return_value=(TOOLCHAIN, "")):
            diff = build_diff(gun_jar(root / "old.jar", "old"), gun_jar(root / "new.jar", "new"), indexer=index, runner=runner)["methods"][0]["diff"]
        self.assertIn("+  static int A = 2;", diff)
        self.assertFalse(any("INLINED" in line for line in diff))


class CacheTests(unittest.TestCase):
    def test_a_class_of_another_vineflower_is_made_again_and_one_without_a_map_is_linked_again(self) -> None:
        newer = replace(TOOLCHAIN, vineflower_version="9")
        with resolved_temp_dir() as root:
            jar, cache, runner = gun_jar(root / "m.jar", "old"), root / "cache", GunRunner()

            def run(names: list[str], tool, index=(None, "helper missing")) -> dict:
                return decompile_jar_classes(jar, "s", names, cache, tool, runner, lambda _jar: index)

            run(["a/Gun", "a/Other"], TOOLCHAIN)
            run(["a/Gun"], newer)
            other = run(["a/Other"], newer)["a/Other"]
            text = other["path"].read_text(encoding="utf-8")
            runs = runner.runs
            linked = run(["a/Gun"], newer, (GUN_INDEX, ""))["a/Gun"]
        self.assertEqual((other["status"], text), ("DECOMPILED", "// 9\n"))
        self.assertEqual((linked["status"], linked["map"].index, runner.runs), ("CACHED", "ok", runs))
        self.assertEqual(linked["map"].lines_for("a/Gun#<init> ()V"), (7, 9))

    def test_text_of_an_earlier_vineflower_does_not_pass_for_a_failed_new_run(self) -> None:
        with resolved_temp_dir() as root:
            jar, cache = gun_jar(root / "m.jar", "old"), root / "cache"
            decompile_jar_classes(jar, "s", ["a/Gun"], cache, TOOLCHAIN, GunRunner(), lambda _jar: (GUN_INDEX, ""))
            failed = decompile_jar_classes(jar, "s", ["a/Gun"], cache, replace(TOOLCHAIN, vineflower_version="9"), lambda *_: (1, "no memory"), lambda _jar: (GUN_INDEX, ""))["a/Gun"]
        self.assertEqual((failed["status"], failed["path"]), ("FAILED", None))
        self.assertIn("no memory", failed["log"])

    def test_a_damaged_class_is_a_failed_one_not_a_traceback(self) -> None:
        with resolved_temp_dir() as root:
            jar = root / "m.jar"
            with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("a/Gun.class", b"x" * 400)
            data = bytearray(jar.read_bytes())
            data[30 + len("a/Gun.class"):32 + len("a/Gun.class")] = b"\xff\xff"
            jar.write_bytes(data)
            info = decompile_jar_classes(jar, "s", ["a/Gun"], root / "cache", TOOLCHAIN, GunRunner(), same_index)["a/Gun"]
        self.assertEqual(info["status"], "FAILED")
        self.assertIn("cannot be read", info["log"])


class OtherChangeTests(unittest.TestCase):
    def test_a_removed_interface_a_field_an_access_and_a_constant_are_changes(self) -> None:
        if javac_path() is None:
            self.skipTest("no JDK")
        old = "public class C implements Runnable { public static final float RANGE = 500f; public int f; public void run(){} public void go(){} }"
        new = "public class C { public static final float RANGE = 900f; public void run(){} void go(){} }"
        with resolved_temp_dir() as root:
            before, after = (compiled(root / f"{name}.jar", {"a/C.java": "package a; " + text}) for name, text in (("old", old), ("new", new)))
            result = build_diff(before, after, indexer=same_index)
            again = build_diff(before, before, indexer=same_index)
        members = result["members"]["a/C"]
        self.assertEqual((result["status"], result["unread"]), ("OTHER_CHANGES", []))
        self.assertIn("implements java/lang/Runnable", members["class"])
        self.assertEqual((members["f:I"], members["go:()V"]), ("removed", "was `public`, is `package-private`"))
        self.assertIn("500.0f", members["RANGE:F"])
        self.assertIn("RANGE:F", render_markdown(result))
        self.assertIn("1 class(es) with a changed header", stdout_summary(result, []))
        self.assertEqual((again["status"], again["members"]), ("NO_METHOD_CHANGES", {}))

    @unittest.skipUnless(javac_path(), "JDK is unavailable")
    def test_a_method_listed_for_its_body_is_repeated_for_a_changed_access_only(self) -> None:
        def index(jar: Path):
            return {"C": [{"name": name, "descriptor": "()I", "lines": [], "body_digest": jar.stem} for name in ("go", "stay")]}, ""

        with resolved_temp_dir() as root, mock.patch("bridgeforge.research.research_diff.find_toolchain", return_value=(None, "none")):
            old = compiled(root / "old.jar", {"C.java": "public class C { public int go(){ return 1; } public int stay(){ return 1; } }"})
            new = compiled(root / "new.jar", {"C.java": "public class C { int go(){ return 2; } public int stay(){ return 2; } }"})
            result = build_diff(old, new, indexer=index)
        self.assertEqual((result["bytecode"]["methods_changed"], result["members"]), (2, {"C": {"go:()I": "was `public`, is `package-private`"}}))

    def test_a_damaged_jar_is_named_and_not_blamed_on_the_helper(self) -> None:
        with resolved_temp_dir() as root:
            broken, whole = root / "broken.jar", root / "whole.jar"
            for jar, data in ((broken, b"not a class"), (whole, b"\xca\xfe\xba\xbe rest")):
                with zipfile.ZipFile(jar, "w") as archive:
                    archive.writestr("a/C.class", data)
            with self.assertRaisesRegex(DiffError, r"broken\.jar holds 1 class\(es\) that cannot be read \(a/C\.class: not a class file\)"):
                build_diff(broken, whole, indexer=lambda _jar: (None, "exit 1"))
            with self.assertRaisesRegex(DiffError, r"helper gave nothing for whole\.jar \(no java\)"):
                build_diff(whole, whole, indexer=lambda _jar: (None, "no java"))

    def test_loose_scripts_are_compared_and_line_endings_are_not_a_change(self) -> None:
        with resolved_temp_dir() as root:
            old, new, crlf = mod(root / "old", "m", "class S { int a = 1; }\n"), mod(root / "new", "m", "class S { int a = 2; }\n"), mod(root / "crlf", "m")
            _write(new / "data" / "scripts" / "T.java", "class T {}")
            (crlf / "data" / "scripts").mkdir(parents=True)
            (crlf / "data" / "scripts" / "S.java").write_bytes(b"class S { int a = 1; }\r\n")
            result, same = build_diff(old, new, indexer=same_index), build_diff(old, crlf, indexer=same_index)
            filtered = build_diff(old, new, classes="data.scripts.T", indexer=same_index)
        self.assertEqual((result["status"], result["scripts"]["changed"], result["scripts"]["added"]), ("OTHER_CHANGES", ["data/scripts/S.java"], ["data/scripts/T.java"]))
        self.assertIn("Loose scripts changed: `data/scripts/S.java`", render_markdown(result))
        self.assertEqual(same["status"], "NO_METHOD_CHANGES")
        self.assertEqual((filtered["scripts"]["changed"], filtered["scripts"]["added"]), ([], ["data/scripts/T.java"]))

    def test_a_class_that_cannot_be_compared_is_named_and_not_called_unchanged(self) -> None:
        with resolved_temp_dir() as root:
            for side in ("old", "new"):
                with zipfile.ZipFile(root / f"{side}.jar", "w") as archive:
                    archive.writestr("a/C.class", f"no class file {side}")
            result = build_diff(root / "old.jar", root / "new.jar", indexer=same_index)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertIn("a/C", result["unread"][0] + " a/C" * ("no javap" in result["unread"][0]))
        self.assertIn("nothing is said about it", render_markdown(result))
        self.assertIn("NOT COMPARED: 1 item(s)", stdout_summary(result, []))


class PackTests(unittest.TestCase):
    def test_the_mod_with_the_other_sides_id_is_compared(self) -> None:
        with resolved_temp_dir() as root:
            pack, working = root / "original", mod(root / "working", "bbb", "class S {}")
            for name in ("aaa", "bbb"):
                make_jar(mod(pack / "P" / name, name) / "jars" / f"{name}.jar", "old")
            side = read_side(pack, own_id(working))
            with self.assertRaises(DiffError) as refused:
                read_side(pack, "zzz")
        self.assertEqual([jar.name for jar in side.jars], ["bbb.jar"])
        self.assertIn("P/bbb", side.note)
        self.assertIn("name the mod's own folder", str(refused.exception))


if __name__ == "__main__":
    unittest.main()

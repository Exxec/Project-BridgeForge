"""ROADMAP-3 106.3, area 4 (2026-12-29): the bytecode tools could put old or damaged code into a mod's jar and call it proved."""
from __future__ import annotations

import io
import json
import os
import subprocess
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge import boot_test, cli, obf_relink
from bridgeforge.bytecode import java_matrix
from bridgeforge.bytecode.bytecode import BytecodeUnavailable, inspect_bytecode
from bridgeforge.bytecode.bytecode_diff import changed_methods, diff_bytecode
from bridgeforge.bytecode.bytecode_rules import apply_bytecode_jar
from bridgeforge.bytecode.class_code import Rewrites, differences, layout_free_javap
from bridgeforge.bytecode.jar_audit import audit_jar
from bridgeforge.bytecode.jar_batch import (
    _jar_named,
    _source_for,
    patch_jar_sources,
    port_interfaces,
    port_interfaces_queue,
    relink_queue,
    relink_workspace,
)
from bridgeforge.bytecode.jar_patch import install_jar_classes, patch_jar_classes, prepare_jar_packets
from bridgeforge.bytecode.java_toolchain import find_jdk
from bridgeforge.bytecode.obf_plan import build_plan
from bridgeforge.bytecode.src_to_jar import confirm_built, prove_authoritative, src_to_jar
from bridgeforge.escalation.escalation import EscalationError, _patch_into_jars
from bridgeforge.progress import Checkpoint
from bridgeforge.rebuild_jar import _package_jar, rebuild_jar
from bridgeforge.translation_apply import _apply_jar
from bridgeforge.translation_formats import _class_string_constants
from tests.support import javac_path, project_jdk_major, resolved_temp_dir
from tests.support import write_text as _write

API = "com/fs/starfarer/api/"
TIP = "package com.fs.starfarer.api; public interface T { %s add(String s); int num(); }"
SRC = 'package p; import com.fs.starfarer.api.T; public class A { public static float K = 1f; public static float L = 2f; float f(T t) { t.add("%s"); return %s; } }'
INFO = {"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a"}
CORE_VERSION = "Starsector 0.98.5a-RC%d"


_COMPILED: dict[tuple, dict[str, bytes]] = {}


def _content(path: Path) -> tuple:
    """What a classpath entry holds, whatever its folder or its entries' dates."""
    if path.is_dir():
        return tuple((p.relative_to(path).as_posix(), p.read_bytes()) for p in sorted(path.rglob("*")) if p.is_file())
    return tuple(sorted(_entries(path).items())) if path.is_file() else (str(path),)


def _compile(files: dict[str, str], out: Path, *classpath: Path, release: str = "17", encoding: str = "UTF-8") -> dict[str, bytes]:
    """The classes of made-up sources, {entry: bytes}. The same sources on the same classpath are compiled once per run: every test's two
    stub cores are the same, and compiling them again took most of this module's eleven minutes (2026-12-29)."""
    key = (tuple(files.items()), tuple(_content(path) for path in classpath), release, encoding)
    if key in _COMPILED:
        for name, data in _COMPILED[key].items():
            target = out / "classes" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return dict(_COMPILED[key])
    sources = []
    for name, text in files.items():
        path = out / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode(encoding))
        sources.append(str(path))
    (out / "classes").mkdir()
    run = subprocess.run([str(javac_path()), "-encoding", encoding, "-nowarn", "-Xlint:-options", "--release", release, "-proc:none", "-cp",
                          os.pathsep.join(map(str, classpath)) or ".", "-d", str(out / "classes"), *sources], capture_output=True, text=True, check=False)
    if run.returncode:
        raise AssertionError(run.stderr)
    _COMPILED[key] = {p.relative_to(out / "classes").as_posix(): p.read_bytes() for p in sorted((out / "classes").rglob("*.class"))}
    return dict(_COMPILED[key])


def _jar(path: Path, entries: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def _entries(jar: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(jar) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class _Bench:
    """A temp folder with an old and a new core made of stubs, and one workspace."""

    def __init__(self, root: Path, *jars: str) -> None:
        self.root, self.count = root, 0
        self.ws = root / "q" / "Mod"
        self.jar = self.ws / "working" / "jars" / "m.jar"
        for folder in ("working", "original/M"):
            _write(self.ws / folder / "mod_info.json", json.dumps({**INFO, "jars": list(jars or ("jars/m.jar",))}))
        self.cores({API + "T.java": TIP % "void"}, {API + "T.java": TIP % "String"})

    def cores(self, old: dict[str, str], new: dict[str, str]) -> None:
        self.old, self.new = (_jar(self.root / name / "starsector-core" / "starfarer.api.jar", self.build(files)).parent
                              for name, files in (("old", old), ("new", new)))

    def build(self, files: dict[str, str], *classpath: Path, **options: str) -> dict[str, bytes]:
        self.count += 1
        return _compile(files, self.root / f"build{self.count}", *classpath, **options)

    def ship(self, files: dict[str, str], jar: Path | None = None, **options: str) -> dict[str, bytes]:
        """Put the classes of these sources, built against the old core, into the working jar."""
        classes = self.build(files, self.old / "starfarer.api.jar", **options)
        _jar(jar or self.jar, classes)
        return classes

    def source(self, name: str, text: str, folder: str = "working") -> Path:
        path = self.ws / folder / "src" / name
        _write(path, text)
        return path

    def holds(self, text: str, entry: str = "p/A.class") -> bool:
        return text.encode() in _entries(self.jar)[entry]


@unittest.skipUnless(javac_path(), "needs a JDK")
class _WithBench(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = resolved_temp_dir()
        self.root = self.temp.__enter__()
        self.addCleanup(self.temp.__exit__, None, None, None)
        jdk = find_jdk(prefer_major=project_jdk_major())
        assert jdk is not None
        self.jdk = jdk
        self.bench = _Bench(self.root)


class SameCodeTests(_WithBench):
    """The shared comparison itself (G1)."""

    def _why(self, old: dict[str, bytes], new: dict[str, bytes], rewrites: Rewrites | None = None) -> dict[str, str]:
        return differences(self.jdk.javap, {name: (old[name], new[name]) for name in old}, rewrites or Rewrites())

    def test_code_that_differs_is_named_with_its_first_difference(self) -> None:
        body = ("package p; public class C { static void a() {} static void b() {} static final int K = %s; "
                "Runnable r() { return C::%s; } String s(int i) { return \"%s\" + i; } int n(int i) { switch (i) { case %s: return 1; default: return %s; } } }")
        good = self.bench.build({"p/C.java": body % (1, "a", "x", 4, 2)})
        for change, member in (((2, "a", "x", 4, 2), "K:I"), ((1, "b", "x", 4, 2), "r:()"), ((1, "a", "y", 4, 2), "s:(I)"),
                               ((1, "a", "x", 5, 2), "n:(I)"), ((1, "a", "x", 4, 3), "n:(I)")):
            with self.subTest(change):
                self.assertTrue(self._why(good, self.bench.build({"p/C.java": body % change}))["p/C.class"].startswith(member))

    def test_the_same_source_built_by_another_release_is_the_same_code(self) -> None:
        source = {"p/C.java": "package p; public class C { enum E { X, Y } int z = 3; Object o = new Object() { public String toString() { return \"o\" + z; } }; "
                              "Runnable r(int k, String s) { return () -> System.out.println(k + s + z); } int n(E e) { return e.ordinal(); } "
                              "class In { int q() { return z + hashCode(); } } In i() { return this.new In(); } }"}
        self.assertEqual(self._why(self.bench.build(source, release="17"), self.bench.build(source, release="21")), {})

    def test_the_class_header_is_compared(self) -> None:
        shape = "package p; public %s C %s { public void run() {} }"
        plain = self.bench.build({"p/C.java": shape % ("class", "")})
        for word, tail in (("class", "implements Runnable"), ("class", "extends Thread"), ("final class", ""), ("abstract class", "")):
            with self.subTest(word + tail):
                other = self.bench.build({"p/C.java": shape % (word, tail)})
                self.assertTrue(self._why(plain, other)["p/C.class"].startswith("class: the jar has"))
        runs = self.bench.build({"p/C.java": shape % ("class", "implements Runnable")})
        thread = self.bench.build({"p/C.java": shape % ("class", "extends Thread")})
        named = {"superclass": {"java/lang/Thread": "java/lang/Object"}}
        self.assertIn("p/C.class", self._why(runs, thread, Rewrites(**named)))
        self.assertEqual(self._why(runs, thread, Rewrites(**named, inherited=frozenset({"java/lang/Runnable"}))), {})
        flags = bytearray(plain["p/C.class"])
        at = flags.index(b"\x00\x21", flags.index(b"SourceFile"))
        flags[at + 1] = 0x01  # without ACC_SUPER, which some compilers leave out
        self.assertEqual(self._why(plain, {"p/C.class": bytes(flags)}), {})

    def test_what_differs_only_inside_a_lambda_is_a_difference(self) -> None:
        body = ("package p; public class C { void f() { Runnable a = () -> System.out.println(%s); Runnable b = () -> System.exit(%s); a.run(); b.run(); } "
                "void g() { Runnable a = () -> %s; Runnable b = () -> %s; a.run(); b.run(); } }")
        good = self.bench.build({"p/C.java": body % ('"x"', 1, "System.gc()", "System.exit(2)")})
        for change in (('"y"', 1, "System.gc()", "System.exit(2)"), ('"x"', 3, "System.gc()", "System.exit(2)"), ('"x"', 1, "System.exit(2)", "System.gc()")):
            with self.subTest(change):
                self.assertIn("p/C.class", self._why(good, self.bench.build({"p/C.java": body % change})))

    def test_text_that_javap_or_a_line_split_hides_is_compared(self) -> None:
        body = 'package p; public class C { String s() { return "%s"; } }'
        for old, new in (("a\u20281", "a\u20282"), ("a\u00851", "a\u00852"), ("\\ud800", "\\ud801"), ("a", "a ")):
            with self.subTest(ascii(old)):
                first, second = (self.bench.build({"p/C.java": body % text}) for text in (old, new))
                self.assertIn("p/C.class", self._why(first, second))

    def test_texts_joined_one_after_the_other_are_one(self) -> None:
        body = "package p; public class C { String s(String x, boolean c) { return %s; } }"

        def built(text: str) -> dict[str, bytes]:
            return self.bench.build({"p/C.java": body % text}, release="8")

        # Written out as calls: this javac joins the texts of `x + "a " + "b"` itself, older ones did not.
        split = built('new StringBuilder().append(x).append("a ").append("b").append("c").toString()')
        self.assertEqual(self._why(split, built('new StringBuilder().append(x).append("a bc").toString()')), {})
        self.assertIn("p/C.class", self._why(split, built('new StringBuilder().append(x).append("ab c").toString()')))
        either = built('new StringBuilder().append(x).append(c ? "a" : "b").append("c").toString()')
        self.assertIn("p/C.class", self._why(either, built('new StringBuilder().append(x).append(c ? "a" : "bc").toString()')))

    def test_a_case_label_is_read_whatever_javap_ends_its_line_with(self) -> None:
        listing = "  int f(int);\n    Code:\n       0: {ldc}       #{n}\n       {a}: tableswitch   { // 1\r\r\n              1: {b}\r\r\n        default: {b}\n    }\n       {b}: return"
        texts = [listing.replace("{ldc}", ldc).replace("{n}", n).replace("{a}", a).replace("{b}", b) for ldc, n, a, b in (("ldc", "2", "2", "24"), ("ldc_w", "300", "3", "28"))]
        self.assertEqual(*map(layout_free_javap, texts))
        self.assertIn("1: L2", layout_free_javap(texts[0]))

    def test_only_the_named_rewrites_are_ignored(self) -> None:
        source = {"p/A.java": SRC % ("a", "1f")}
        old = self.bench.build(source, self.bench.old / "starfarer.api.jar")
        new = self.bench.build(source, self.bench.new / "starfarer.api.jar")
        self.assertIn("p/A.class", self._why(old, new))
        self.assertEqual(self._why(old, new, Rewrites(relinked=True)), {})


    def test_an_overload_with_other_parameters_is_ignored_only_where_named(self) -> None:
        # Void-Tec: addCustom(CustomPanelAPI, float) became addCustom(UIComponentAPI, float), and the source compiles onto it.
        api = {name: _jar(self.root / f"{name}.jar", self.bench.build({API + "T.java": f"package com.fs.starfarer.api; public interface T {{ void add({kind} s); int num(); }}"}))
               for name, kind in (("text", "String"), ("any", "Object"))}
        old, new = (self.bench.build({"p/A.java": SRC % ("a", "1f")}, api[name]) for name in ("text", "any"))
        other = self.bench.build({"p/A.java": SRC % ("b", "1f")}, api["any"])
        self.assertIn("p/A.class", self._why(old, new, Rewrites(relinked=True)))
        named = Rewrites(relinked=True, overloads=frozenset({API + "T.add:(Ljava/lang/String;)V"}))
        self.assertEqual(self._why(old, new, named), {})
        self.assertIn("p/A.class", self._why(old, other, named))
        # A call whose own overload still exists may not go to another one.
        kept = Rewrites(relinked=True, overloads=frozenset({API + "T.add:(I)V"}))
        self.assertIn("p/A.class", self._why(old, new, kept))


class DebugBuildTests(_WithBench):
    def test_a_class_built_with_its_variables_named_is_compared_with_one_built_so(self) -> None:
        text = "package p; public class A { int f() { final float unused = 310f; int n = %s; return n; } }"
        source = self.bench.source("p/A.java", text % 1)
        subprocess.run([str(javac_path()), "-encoding", "UTF-8", "-g", "--release", "17", "-d", str(self.root / "g"), str(source)], check=True)
        _jar(self.bench.jar, {"p/A.class": (self.root / "g/p/A.class").read_bytes()})
        self.bench.source("p/A.java", text % 1, "original/M")
        self.assertEqual(prove_authoritative(self.bench.ws, "jars/m.jar", ["p/A.java"], reference_core=self.bench.old), [])
        self.assertEqual(patch_jar_classes(self.bench.ws, "jars/m.jar", [source], vanilla_core=self.bench.new, same_code=Rewrites())["status"], "PASS")
        self.bench.source("p/A.java", text % 2, "original/M")
        self.assertTrue(prove_authoritative(self.bench.ws, "jars/m.jar", ["p/A.java"], reference_core=self.bench.old))


class RelinkTests(_WithBench):
    """G1, G2 and G4 in `relink`."""

    def _relink(self) -> dict:
        return relink_workspace(self.bench.ws, self.bench.new, apply=True)

    def test_a_source_of_another_version_is_refused_and_named(self) -> None:
        self.bench.ship({"p/A.java": SRC % ("new text", "5f*K")})
        self.bench.source("p/A.java", SRC % ("old text", "-3f+L"))
        result = self._relink()
        self.assertFalse(self.bench.holds("old text"))  # the bytecode route relinks the jar's own class instead
        self.assertTrue(self.bench.holds("new text"))
        why = result["jars"][0]["why"][0]
        self.assertEqual(result["jars"][0]["state"], "NOT_PATCHED")
        for part in ("p/A.class", "First difference", "new text", "patch-jar-class"):
            self.assertIn(part, why)

    def test_the_source_the_jar_was_built_from_still_goes_in(self) -> None:
        self.bench.ship({"p/A.java": SRC % ("new text", "5f*K")})
        self.bench.source("p/A.java", SRC % ("new text", "5f*K"))
        self.assertEqual(self._relink()["jars"][0]["state"], "RELINKED")
        self.assertTrue(self.bench.holds("(Ljava/lang/String;)Ljava/lang/String;"))

    def test_one_old_source_does_not_hold_back_the_others(self) -> None:
        other = (SRC % ("b", "1f")).replace("class A", "class B")
        self.bench.ship({"p/A.java": SRC % ("new text", "5f*K"), "p/B.java": other})
        self.bench.source("p/A.java", SRC % ("old text", "5f*K"))
        self.bench.source("p/B.java", other)
        rows = self._relink()["jars"]
        self.assertEqual({row["state"]: row["classes"] for row in rows}, {"RELINKED": 1, "NOT_PATCHED": 1})
        self.assertTrue(self.bench.holds("new text"))

    def test_an_earlier_runs_scratch_copy_is_not_used(self) -> None:
        self.bench.ship({"p/A.java": SRC % ("new text", "5f*K")})
        self.bench.source("p/A.java", SRC % ("new text", "5f*K"))
        for folder in ("relink", "relink/jars_m"):
            _write(self.bench.ws / "scratch" / folder / "p/A.java", SRC % ("stale text", "1f"))
        self.assertEqual(self._relink()["jars"][0]["state"], "RELINKED")
        self.assertFalse(self.bench.holds("stale text"))

    def test_the_decompiled_tree_follows_the_jars_content(self) -> None:
        # A stand-in for the decompiler: it writes whatever source the jar was built from.
        _write(self.root / "q" / "_tools" / "vineflower-1.jar", "x")
        _write(self.bench.ws / "scratch/jar-packets/_decompiled/m/p/A.java", SRC % ("untranslated", "5f*K"))
        self.bench.ship({"p/A.java": SRC % ("translated", "5f*K")})
        real, runs = subprocess.run, []

        def run(command, *args, **kwargs):
            if "-jar" not in command or "vineflower" not in str(command[2]):
                return real(command, *args, **kwargs)
            runs.append(command)
            text = "translated" if self.bench.holds("translated") else "other"
            _write(Path(command[-1]) / "p/A.java", SRC % (text, "5f*K"))
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch("bridgeforge.bytecode.jar_patch.subprocess.run", run):
            self.assertEqual(self._relink()["jars"][0]["state"], "RELINKED")
            self.assertTrue(self.bench.holds("translated"))
            self.assertFalse(self.bench.holds("untranslated"))
            made = len(runs)
            self.bench.ship({"p/A.java": SRC % ("other", "5f*K")})
            self._relink()
            self.assertTrue(self.bench.holds("other"))
        self.assertGreater(len(runs), made)

    def test_a_cp1252_source_keeps_its_letters(self) -> None:
        text = SRC % ("Caf\u00e9 \u2013 x", "5f*K")
        self.bench.ship({"p/A.java": text}, encoding="cp1252")
        self.bench.source("p/A.java", "").write_bytes(text.encode("cp1252"))
        self.assertEqual(self._relink()["jars"][0]["state"], "RELINKED")
        self.assertTrue(self.bench.holds("Caf\u00e9 \u2013 x"))
        self.assertFalse(self.bench.holds("\ufffd"))

    def test_a_queue_checkpoint_of_another_core_is_not_resumed(self) -> None:
        self.bench.ship({"p/A.java": SRC % ("a", "1f")})
        self.bench.source("p/A.java", SRC % ("a", "1f"))
        queue = self.root / "q"
        stale = {"workspace": "Mod", "jars": [], "missing_source": [], "state": "CLEAN"}
        with Checkpoint(queue / "RELINK.partial.jsonl", {"mode": "RELINK", "apply": False, "queue": str(queue)}) as checkpoint:
            checkpoint.add("Mod", stale)
        self.assertNotIn("CLEAN", relink_queue(queue, self.bench.new, quiet=True)["counts"])
        with mock.patch("bridgeforge.bytecode.jar_batch.relink_workspace", side_effect=[stale, KeyboardInterrupt, {**stale, "state": "DRY_RUN"}, stale]):
            _write(self.root / "q" / "Other" / "working" / "mod_info.json", json.dumps({**INFO, "jars": ["jars/m.jar"]}))
            with self.assertRaises(KeyboardInterrupt):
                relink_queue(queue, self.bench.old, quiet=True)
            self.assertEqual(relink_queue(queue, self.bench.new, quiet=True)["counts"], {"DRY_RUN": 1, "CLEAN": 1})

    def test_a_mod_changed_since_the_stop_is_done_again(self) -> None:
        self.bench.ship({"p/A.java": "package p; public class A {}"})
        _write(self.root / "q" / "Other" / "working" / "mod_info.json", json.dumps({**INFO, "jars": ["jars/m.jar"]}))
        for queue, work, state in ((relink_queue, "relink_workspace", "state"), (port_interfaces_queue, "port_interfaces", "state")):
            with self.subTest(work):
                rows = [{"workspace": "Mod", "jars": [], "classes": 0, state: text} for text in ("OLD", "NEW", "OTHER")]
                with mock.patch(f"bridgeforge.bytecode.jar_batch.{work}", side_effect=[rows[0], KeyboardInterrupt, rows[1], rows[2]]):
                    with self.assertRaises(KeyboardInterrupt):
                        queue(self.root / "q", self.bench.new, quiet=True)
                    self.bench.ship({"p/A.java": f"package p; public class A {{ int {work}; }}"})
                    self.assertEqual([row["state"] for row in queue(self.root / "q", self.bench.new, quiet=True)["workspaces"]], ["NEW", "OTHER"])

    def test_the_same_queue_and_core_are_resumed(self) -> None:
        _write(self.root / "q" / "Other" / "working" / "mod_info.json", json.dumps({**INFO, "jars": ["jars/m.jar"]}))
        rows = [{"workspace": name, "jars": [], "missing_source": [], "state": "CLEAN"} for name in ("Mod", "Other")]
        with mock.patch("bridgeforge.bytecode.jar_batch.relink_workspace", side_effect=[rows[0], KeyboardInterrupt, rows[1]]) as run:
            with self.assertRaises(KeyboardInterrupt):
                relink_queue(self.root / "q", self.bench.new, quiet=True)
            self.assertEqual(relink_queue(self.root / "q", self.bench.new, quiet=True)["counts"], {"CLEAN": 2})
            self.assertEqual(run.call_count, 3)


class JarSourceTests(_WithBench):
    """G1 and G6 in `patch-jar-sources` and `jar-packets`, and `_source_for`."""

    UTIL = 'package %s; public class U { public static String f() { return "%s"; } public static int g() { return %s; } }'

    def test_two_edited_files_of_one_name_are_each_proved(self) -> None:
        self.bench.ship({"a/U.java": self.UTIL % ("a", "jarA", 1), "b/U.java": self.UTIL % ("b", "src", 1)})
        for package, after in (("a", 2), ("b", 3)):
            current = self.bench.source(f"{package}/U.java", self.UTIL % (package, "src", after))
            _write(current.with_name("U.java.pre-bf-x.bak"), self.UTIL % (package, "src", 1))
        before = _entries(self.bench.jar)
        rows = {row["state"]: [Path(name).as_posix() for name in row["files"]] for row in patch_jar_sources(self.bench.ws, self.bench.new, apply=True)["jars"]}
        self.assertEqual(rows, {"SOURCE_NOT_FAITHFUL": ["src/a/U.java"], "PATCHED": ["src/b/U.java"]})
        after = _entries(self.bench.jar)
        self.assertEqual(after["a/U.class"], before["a/U.class"])
        self.assertNotEqual(after["b/U.class"], before["b/U.class"])

    def test_a_packet_whose_source_has_another_string_is_not_faithful(self) -> None:
        self.bench.ship({"b/U.java": self.UTIL % ("b", "shipped", 1)})
        packet = {"id": "P1", "kind": "agent", "finding": "x", "allowed_files": ["jars/m.jar!b/U.class"]}
        with mock.patch("bridgeforge.escalation.escalation.list_packets", return_value=[packet]), \
                mock.patch("bridgeforge.escalation.escalation.jar_only", return_value=True):
            states = []
            for text in ("older", "shipped"):
                self.bench.source("b/U.java", self.UTIL % ("b", text, 1))
                states.append(prepare_jar_packets(self.bench.ws, vanilla_core=self.bench.new)["packets"][0])
        self.assertEqual([row["state"] for row in states], ["SOURCE_DIFFERS", "FAITHFUL"])
        self.assertIn("shipped", states[0]["differences"]["why"][0])
        self.assertIn("edit_differs", states[1])  # the first run's copy is of the older source

    def test_a_folder_ending_like_the_package_is_not_the_package(self) -> None:
        working = self.bench.ws / "working"
        _write(working / "data/xscripts/A.java", "package xscripts;")
        self.assertEqual(_source_for(self.bench.ws, working, "jars/m.jar", "scripts/A", None), (None, False))
        _write(working / "data/scripts/A.java", "package scripts;")
        self.assertEqual(_source_for(self.bench.ws, working, "jars/m.jar", "scripts/A", None), (working / "data/scripts/A.java", False))


    def test_a_class_only_the_rigs_copy_of_the_mod_has_is_not_compiled_against(self) -> None:
        both = {"p/A.java": "package p; public class A { int f() { return B.n(); } }", "p/B.java": "package p; public class B { static int n() { return 1; } }"}
        classes = self.bench.ship(both)
        _jar(self.bench.jar, {"p/A.class": classes["p/A.class"]})  # B is gone from the mod, and the rig's copy still has it
        source = self.bench.source("p/A.java", both["p/A.java"])
        copy = self.root / "q" / "_rig" / "mods" / "Copy"
        _jar(copy / "jars/m.jar", {"p/B.class": classes["p/B.class"]})
        for ident, compiles in ((INFO["id"], False), ("library", True)):
            _write(copy / "mod_info.json", json.dumps({**INFO, "id": ident, "jars": ["jars/m.jar"]}))
            result = patch_jar_classes(self.bench.ws, "jars/m.jar", [source], vanilla_core=self.bench.new)
            self.assertEqual(result["compile"]["success"], compiles)

    def test_two_jars_of_one_name_are_told_apart_by_the_class(self) -> None:
        first = _jar(self.root / "a/m.jar", {"p/A.class": b"x"})
        second = _jar(self.root / "b/m.jar", {"p/B.class": b"x"})
        self.assertEqual(_jar_named([first, second], "m.jar", "p/B.class"), second)
        with self.assertRaisesRegex(ValueError, "2 of the mod's jars are called m.jar"):
            _jar_named([first, first], "m.jar", "p/A.class")


class SrcToJarTests(_WithBench):
    """G3, G5 and the blind method reference."""

    TWO = "package p; public class A { int x() { return %s; } } class H { static int v() { return %s; } }"
    NAMED = 'package p; public class A { int x() { return %s; } String n() { return "%s"; } }'

    def _author(self, jar: str, source: str, edited: str) -> None:
        self.bench.ship({"p/A.java": jar}, self.bench.ws / "original/M/jars/m.jar")
        _jar(self.bench.jar, _entries(self.bench.ws / "original/M/jars/m.jar"))
        self.bench.source("p/A.java", source, "original/M")
        self.bench.source("p/A.java", edited)

    def _build(self, **options) -> dict:
        return src_to_jar(self.bench.ws, "jars/m.jar", vanilla_core=self.bench.new, reference_core=self.bench.old, apply=True, **options)

    def test_the_second_class_of_a_file_is_proved_too(self) -> None:
        self._author(self.TWO % (1, 99), self.TWO % (1, 7), self.TWO % (2, 7))
        before = self.bench.jar.read_bytes()
        result = self._build()
        self.assertEqual(result["status"], "REFUSED")
        self.assertIn("p/H.class", result["refusals"][0])
        self.assertEqual(self.bench.jar.read_bytes(), before)

    def test_a_file_with_two_faithful_classes_is_built(self) -> None:
        self._author(self.TWO % (1, 7), self.TWO % (1, 7), self.TWO % (2, 8))
        self.assertEqual((self._build()["status"], self._build()["status"]), ("PASS", "PASS"))

    def test_a_translation_made_in_the_jar_alone_stops_the_build(self) -> None:
        self._author(self.NAMED % (1, "Zhongwen"), self.NAMED % (1, "Zhongwen"), self.NAMED % (2, "Zhongwen"))
        self.bench.ship({"p/A.java": self.NAMED % (1, "English")})
        result = self._build()
        self.assertFalse(result.get("installed"))
        self.assertIn("n:()Ljava/lang/String;", result["refusals"][0])
        self.assertIn("--allow-overwrite p/A", result["refusals"][0])
        self.assertTrue(self.bench.holds("English"))
        self.bench.source("p/A.java", self.NAMED % (2, "English"))  # the same change in the source
        self.assertEqual(self._build()["status"], "PASS")

    def test_a_named_class_is_overwritten(self) -> None:
        self._author(self.NAMED % (1, "Zhongwen"), self.NAMED % (1, "Zhongwen"), self.NAMED % (2, "Zhongwen"))
        self.bench.ship({"p/A.java": self.NAMED % (1, "English")})
        self.assertEqual(self._build(allow_overwrite=["p.A"])["status"], "PASS")
        self.assertTrue(self.bench.holds("Zhongwen"))

    def test_a_jar_that_was_only_relinked_is_built(self) -> None:
        self._author(SRC % ("a", "1f"), SRC % ("a", "1f"), SRC % ("a", "2f"))
        relinked = self.bench.build({"p/A.java": SRC % ("a", "1f")}, self.bench.new / "starfarer.api.jar")
        _jar(self.bench.jar, relinked)
        self.assertEqual(self._build()["status"], "PASS")

    def test_what_a_build_calls_differently_is_in_the_result(self) -> None:
        self._author(SRC % ("a", "1f"), SRC % ("a", "1f"), SRC % ("a", "t.num()"))
        self.assertTrue(any("num" in call for call in self._build()["calls_changed"]["p/A.class"]))

    def test_an_edit_of_the_class_header_is_not_confirmed_as_built(self) -> None:
        for old, new in (("class A", "class A implements Runnable"), ("final class A", "class A")):
            with self.subTest(new):
                text = "package p; public %s { public void run() {} }"
                self._author(text % old, text % old, text % new)
                _write(self.bench.ws / "working/src/p/A.java.pre-bf-x.bak", text % old)
                result = confirm_built(self.bench.ws, "jars/m.jar", vanilla_core=self.bench.new, apply=True)
                self.assertEqual((result["status"], result["confirmed"]), ("DIFFERENT", []))
                self.assertIn("class: the jar has", result["different"]["src/p/A.java"][0])

    def test_the_proof_may_use_the_javac_beside_the_target_core(self) -> None:
        self._author(self.NAMED % (1, "a"), self.NAMED % (1, "a"), self.NAMED % (2, "a"))
        with mock.patch("bridgeforge.bytecode.src_to_jar.comparison_jdks", return_value=[self.jdk]) as asked:
            self.assertEqual(self._build()["status"], "PASS")
        self.assertEqual([call.args[0] for call in asked.call_args_list], [self.bench.new])

    def test_a_refusal_names_the_whole_command_its_option_belongs_to(self) -> None:
        self._author(self.NAMED % (1, "Zhongwen"), self.NAMED % (1, "Zhongwen"), self.NAMED % (2, "Zhongwen"))
        self.bench.ship({"p/A.java": self.NAMED % (1, "English")})
        self.assertIn(f'bridgeforge src-to-jar "{self.bench.ws}" --jar "jars/m.jar" --vanilla-core', self._build()["refusals"][-1])

    def test_another_method_reference_is_not_a_reproduction(self) -> None:
        text = "package p; public class A { static void a() {} static void b() {} Runnable r() { return A::%s; } }"
        self._author(text % "a", text % "b", text % "b")
        self.assertIn("A.b", prove_authoritative(self.bench.ws, "jars/m.jar", ["p/A.java"], reference_core=self.bench.old)[0])
        self.bench.source("p/A.java", text % "a", "original/M")
        self.assertEqual(prove_authoritative(self.bench.ws, "jars/m.jar", ["p/A.java"], reference_core=self.bench.old), [])


class AccessTests(_WithBench):
    """G7 in `patch-jar-class`, G8 in `rebuild-jar`, and signed jars."""

    BODY = "package p; public class A { %s int x() { return 1; } %s int y = 3; private int z() { return y; } }"

    def _patch(self, text: str, **options) -> dict:
        source = self.root / "edit" / "A.java"
        _write(source, text)
        return patch_jar_classes(self.bench.ws, "jars/m.jar", [source], vanilla_core=self.bench.new, **options)

    def test_less_access_or_a_static_change_is_refused_unless_named(self) -> None:
        self.bench.ship({"p/A.java": self.BODY % ("public", "public")})
        lost = self._patch(self.BODY % ("", "private"))
        self.assertEqual(lost["status"], "REFUSED")
        self.assertIn("x()I: public -> package-private", " ".join(lost["refusals"]))
        self.assertIn("y:I: public -> private", " ".join(lost["refusals"]))
        self.assertEqual(self._patch(self.BODY % ("", "private"), allow_changed=["x", "y"])["status"], "PASS")
        static = self._patch(self.BODY % ("public static", "public"))
        self.assertIn("static", static["refusals"][0])

    def test_a_class_or_member_made_final_or_abstract_is_refused_unless_named(self) -> None:
        text = "package p; public %s class A { public %s int x() { return 1; } public %s int y = 3; }"
        self.bench.ship({"p/A.java": text % ("", "", "")})
        for words, name, shown in ((("abstract", "", ""), "p/A", "p/A: class -> abstract class"), (("final", "", ""), "p/A", "p/A: class -> final class"),
                                   (("", "final", ""), "x", "x()I: public -> public final"), (("", "", "final"), "y", "y:I: public -> public final")):
            with self.subTest(shown):
                self.assertIn(shown, " ".join(self._patch(text % words)["refusals"]))
                self.assertEqual(self._patch(text % words, allow_changed=[name])["status"], "PASS")

    def test_what_loses_final_passes_and_is_said(self) -> None:
        text = "package p; public %s class A { public %s int x() { return 1; } }"
        self.bench.ship({"p/A.java": text % ("final", "final")})
        result = self._patch(text % ("", ""))
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["classes"][0]["members"], {"methods_modified": ["x()I: public final -> public"], "class_modified": ["final class -> class"]})

    def test_an_escalation_patch_names_the_command_that_takes_the_option(self) -> None:
        self.bench.ship({"p/A.java": self.BODY % ("public", "public")})
        _write(self.root / "attempt/src/p/A.java", self.BODY % ("", "public"))
        with self.assertRaisesRegex(EscalationError, 'bridgeforge patch-jar-class ".*" --jar "jars/m.jar"'):
            _patch_into_jars(self.bench.ws, {"vanilla_core": str(self.bench.new)}, self.root / "attempt", ["src/p/A.java"], None)

    def test_more_access_passes_and_is_said(self) -> None:
        self.bench.ship({"p/A.java": self.BODY % ("protected", "public")})
        result = self._patch(self.BODY % ("public", "public"))
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["classes"][0]["members"], {"methods_modified": ["x()I: protected -> public"]})

    def _rebuild(self, parent: str, **options) -> dict:
        files = {"p/A.java": "package p; public class A extends %s { public int x() { return %s; } }"}
        bases = {f"p/B{n}.java": f"package p; public class B{n} {{ public int q() {{ return {n}; }} }}" for n in (1, 2)}
        self.bench.ship({"p/A.java": files["p/A.java"] % ("B1", 1), **bases}, self.bench.ws / "original/M/jars/m.jar")
        _jar(self.bench.jar, _entries(self.bench.ws / "original/M/jars/m.jar"))
        for name, text in {"p/A.java": files["p/A.java"] % (parent, 5), **bases}.items():
            self.bench.source(name, text)
        return rebuild_jar(self.bench.ws, "working/src", "jars/m.jar", vanilla_core=self.bench.new, **options)

    def test_a_rebuild_under_another_superclass_is_not_a_pass(self) -> None:
        result = self._rebuild("B2", install=True)
        self.assertEqual((result["status"], result["installed"]), ("REVIEW", False))
        self.assertEqual(result["comparison"]["header_changes"], {"p/A.class": ["extends p/B1 -> p/B2"]})

    def test_a_named_superclass_passes_and_changed_code_is_listed(self) -> None:
        result = self._rebuild("B2", allow_changed=["p.B2"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(list(result["comparison"]["code_differs"]), ["p/A.class"])

    def test_a_patched_jar_loses_its_signature(self) -> None:
        classes = self.bench.ship({"p/A.java": self.BODY % ("public", "public")})
        _jar(self.bench.jar, {"META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\r\n\r\nName: p/A.class\r\nSHA-256-Digest: x\r\n\r\n",
                              "META-INF/A.SF": b"x", "META-INF/A.RSA": b"x", **classes})
        install_jar_classes(self.bench.ws, self.bench.jar, classes)
        self.assertEqual(set(_entries(self.bench.jar)), {"META-INF/MANIFEST.MF", "p/A.class"})

    def test_every_other_writer_of_a_jar_drops_the_signature_too(self) -> None:
        text = 'package p; public class A { public String s() { return "Zhongwen"; } }'
        classes = self.bench.build({"p/A.java": text})
        signed = _jar(self.root / "signed.jar", {"META-INF/A.SF": b"x", "META-INF/B.EC": b"x", **classes})
        rebuilt = self.root / "rebuilt.jar"
        _package_jar(signed, self.root / f"build{self.bench.count}" / "classes", rebuilt)
        self.assertEqual(set(_entries(rebuilt)), {"p/A.class"})
        index = next(number for number, value in _class_string_constants(classes["p/A.class"]).items() if value == "Zhongwen")
        entry = {"id": "1", "source": "Zhongwen", "translation": "English", "context": {"class": "p/A", "cp_index": index}}
        problems: list[str] = []
        data, taken = _apply_jar(signed, {"1": entry}, problems)
        signed.write_bytes(data)
        self.assertEqual((taken, problems), ([entry], []))
        self.assertEqual(set(_entries(signed)), {"p/A.class"})


class PortTests(_WithBench):
    """`port-interfaces`: the known ports go in, and nothing else with them (G1, G4)."""

    PANEL = "package com.fs.starfarer.api.campaign; public interface CustomUIPanelPlugin { void render(float a); %s }"
    BASE = ("package com.fs.starfarer.api.campaign; public class BaseCustomUIPanelPlugin implements CustomUIPanelPlugin "
            "{ public void render(float a) {} public void buttonPressed(Object o) {} }")
    HIT = "package com.fs.starfarer.api.combat; public interface OnHitEffectPlugin { void onHit(%s); }"
    HIT_OLD = "DamagingProjectileAPI p, CombatEntityAPI t, org.lwjgl.util.vector.Vector2f v, boolean s, CombatEngineAPI e"
    HIT_NEW = HIT_OLD.replace("boolean s, ", "boolean s, com.fs.starfarer.api.combat.listeners.ApplyDamageResultAPI r, ")

    def setUp(self) -> None:
        super().setUp()
        ui, combat = API + "campaign/", API + "combat/"
        rest = {combat + f"{name}.java": f"package com.fs.starfarer.api.combat; public interface {name} {{ int n(); }}"
                for name in ("DamagingProjectileAPI", "CombatEntityAPI", "CombatEngineAPI")}
        rest["org/lwjgl/util/vector/Vector2f.java"] = "package org.lwjgl.util.vector; public class Vector2f {}"
        self.bench.root = self.root / "ports"
        self.bench.cores({ui + "CustomUIPanelPlugin.java": self.PANEL % "", combat + "OnHitEffectPlugin.java": self.HIT % self.HIT_OLD, **rest},
                         {ui + "CustomUIPanelPlugin.java": self.PANEL % "void buttonPressed(Object o);", ui + "BaseCustomUIPanelPlugin.java": self.BASE,
                          combat + "OnHitEffectPlugin.java": self.HIT % self.HIT_NEW,
                          combat + "listeners/ApplyDamageResultAPI.java": "package com.fs.starfarer.api.combat.listeners; public interface ApplyDamageResultAPI {}", **rest})

    PANEL_MOD = "package p; import com.fs.starfarer.api.campaign.CustomUIPanelPlugin;\npublic class A implements CustomUIPanelPlugin { public void render(float a) { System.out.println(\"%s\"); } }\n"
    HIT_MOD = ("package p; import com.fs.starfarer.api.combat.*; import org.lwjgl.util.vector.Vector2f;\npublic class A implements OnHitEffectPlugin {\n"
               "    public void onHit(DamagingProjectileAPI projectile, CombatEntityAPI target, Vector2f point, boolean shieldHit, CombatEngineAPI engine) {\n"
               "        int n = %s; if (shieldHit) { n += engine.n(); } System.out.println(n);\n    }\n}\n")

    def _port(self, jar: str, source: str) -> dict:
        self.bench.ship({"p/A.java": jar})
        self.bench.source("p/A.java", source)
        return port_interfaces(self.bench.ws, self.bench.new, apply=True)

    def test_a_missing_method_from_the_base_class_and_a_new_parameter_go_in(self) -> None:
        anonymous = ("package p; import com.fs.starfarer.api.campaign.CustomUIPanelPlugin;\npublic class A { Object o() { return new CustomUIPanelPlugin() {"
                     " public void render(float a) { System.out.println(\"%s\"); } }; } }\n")
        for text, value in ((self.PANEL_MOD, "a"), (self.HIT_MOD, "1"), (anonymous, "a")):
            with self.subTest(text[:60]):
                result = self._port(text % value, text % value)
                self.assertEqual([row["state"] for row in result["jars"]], ["PORTED"], result)
                self.assertFalse(result["left"])

    def test_a_port_does_not_bring_another_versions_code(self) -> None:
        for text, shipped, older in ((self.PANEL_MOD, "new", "old"), (self.HIT_MOD, "1", "2")):
            with self.subTest(shipped):
                result = self._port(text % shipped, text % older)
                self.assertEqual([row["state"] for row in result["jars"]], ["NOT_PATCHED"])
                self.assertIn("First difference", result["jars"][0]["why"][0])

    def test_a_cp1252_source_is_ported_and_the_queue_says_what_is_left(self) -> None:
        text = self.PANEL_MOD % "Caf\u00e9"
        self.bench.ship({"p/A.java": text}, encoding="cp1252")
        self.bench.source("p/A.java", "").write_bytes(text.encode("cp1252"))
        row = port_interfaces_queue(self.root / "q", self.bench.new, apply=True, quiet=True)["workspaces"][0]
        self.assertEqual(([j["state"] for j in row["jars"]], row["left"]), (["PORTED"], {}))
        self.assertTrue(self.bench.holds("Caf\u00e9"))


class HelperTests(_WithBench):
    """G11 and G12: the helper program's digest, and a rule that leaves a method reference behind."""

    def setUp(self) -> None:
        super().setUp()
        try:  # asked once, so that a fault of the helper fails a test below and only its absence skips them
            self._inspect({"p/A.java": "package p; public class A {}"})
        except BytecodeUnavailable as exc:
            self.skipTest(str(exc))

    def _inspect(self, files: dict[str, str]) -> tuple[Path, dict]:
        entry, data = next(iter(self.bench.build(files).items()))
        path = self.root / f"c{self.bench.count}" / Path(entry).name
        path.parent.mkdir()
        path.write_bytes(data)
        return path, inspect_bytecode([path])["classes"][0]

    def test_a_case_label_a_default_and_a_try_range_are_part_of_the_code(self) -> None:
        switch = "package p; public class A { static int f(int i) { int r = 0; switch (i) { case %s: r = 10; break; case %s: r = 20; break; case 3: r = 30; } return r; } }"
        caught = "package p; public class A { static int f(int i) { int r = 0; %s try { %s r += 2; } catch (RuntimeException e) { r = 5; } return r; } }"
        for before, after in ((switch % (1, 2), switch % (2, 1)), (caught % ("r += 1;", ""), caught % ("", "r += 1;"))):
            first, second = self._inspect({"p/A.java": before})[1], self._inspect({"p/A.java": after})[1]
            self.assertEqual(changed_methods(first, second)["changed"], [{"name": "f", "descriptor": "(I)I"}])
            self.assertEqual(changed_methods(first, first)["changed"], [])

    def test_a_changed_string_or_number_is_a_changed_class(self) -> None:
        text = 'package p; public class A { static String f() { return "%s"; } static float g() { return %s; } }'
        before, after = (self._inspect({"p/A.java": text % values})[0] for values in (("a", "5.5f"), ("b", "6.5f")))
        changed = diff_bytecode([before], [after])["changed_classes"]
        self.assertEqual([entry["changed_methods"] for entry in changed], [[{"name": "f", "descriptor": "()Ljava/lang/String;"}, {"name": "g", "descriptor": "()F"}]])
        self.assertEqual(diff_bytecode([before], [before])["changed_classes"], [])

    def test_a_jar_with_a_capital_extension_is_a_jar(self) -> None:
        jar = _jar(self.root / "X.JAR", self.bench.build({"p/A.java": "package p; public class A {}"}))
        self.assertEqual(len(inspect_bytecode([jar])["classes"]), 1)

    def test_a_rule_that_leaves_a_method_reference_on_the_old_class_is_refused(self) -> None:
        proof = {key: "x" for key in ("provenance", "before_fixture", "after_fixture", "semantic_diff_validation", "idempotence", "conflict_review", "save_risk_assessment")}
        rule = {"id": "R", "action": "remap-method-reference", "classification": "REVIEW", "description": "d", "owner": "g/O", "replacement_owner": "g/N",
                "expected_matches": 1, "name": "r", "descriptor": "()V", "opcode": 184, "replacement_name": "r", "replacement_descriptor": "()V", "evidence": proof}
        _write(self.root / "r.json", json.dumps({"schema_version": 1, "kind": "bridgeforge-bytecode-rules", "rules": [rule]}))
        for body, refused in (("g.O.r(); Runnable x = g.O::r; x.run();", True), ("g.O.r();", False)):
            jar = _jar(self.root / f"{refused}.jar", {"META-INF/A.SF": b"x"} | self.bench.build({
                "g/O.java": "package g; public class O { public static void r() {} }", "g/N.java": "package g; public class N { public static void r() {} }",
                "p/A.java": f"package p; public class A {{ void a() {{ {body} }} }}"}))
            out = self.root / f"{refused}-out.jar"
            if refused:
                with self.assertRaisesRegex(ValueError, "still names g/O.r"):
                    apply_bytecode_jar(jar, out, self.root / "r.json", {"R"})
            else:
                apply_bytecode_jar(jar, out, self.root / "r.json", {"R"})
            self.assertEqual(out.is_file(), not refused)
        self.assertNotIn("META-INF/A.SF", _entries(out))


class AuditTests(_WithBench):
    """The small ones: jar-audit and obf-relink."""

    def test_a_class_that_cannot_be_read_or_a_lost_file_is_no_pass(self) -> None:
        classes = self.bench.build({"p/A.java": "package p; public class A {}"})
        original = _jar(self.root / "o.jar", {"META-INF/MANIFEST.MF": b"x", "data/strings.json": b"{}", **classes})
        garbage = audit_jar(_jar(self.root / "g.jar", {"p/A.class": b"garbage", "data/strings.json": b"{}"}), original)
        self.assertEqual((garbage["status"], [e["class"] for e in garbage["parse_errors"]], garbage["missing_files"]), ("REVIEW", ["p/A.class"], []))
        lost = audit_jar(_jar(self.root / "l.jar", classes), original)
        self.assertEqual((lost["status"], lost["missing_files"]), ("REVIEW", ["data/strings.json"]))
        self.assertEqual(audit_jar(original, original)["status"], "PASS")
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["jar-audit", str(self.root / "g.jar"), "--original", str(original)])
        self.assertIn("unreadable class: p/A.class", out.getvalue())

    def test_obf_relink_says_what_it_did_not_read_and_which_class_the_game_owns(self) -> None:
        def core(folder: str, name: str) -> Path:
            text = f'package com.fs.g; public class {name} {{ public String foo(int i) {{ return "zz" + i; }} }}'
            return _jar(self.root / folder / "starfarer_obf.jar", self.bench.build({f"com/fs/g/{name}.java": text}, release="8"))

        old, new = core("oldobf", "Aa"), core("newobf", "Bb")
        mod = self.root / "M"
        _write(mod / "mod_info.json", json.dumps({"id": "m", "jars": ["jars/m.jar"]}))
        classes = self.bench.build({"p/A.java": "package p; public class A { String f(com.fs.g.Aa a) { return a.foo(1); } }"}, old, release="8")
        jar = _jar(mod / "jars/m.jar", {**classes, "p/Z.class": b"\xca\xfe\xba\xbe junk"})
        library = _jar(self.root / "library.jar", _entries(old))
        for providers in ([], [library]):
            self.assertEqual(build_plan([jar], old.parent, new.parent, providers)["jars"][0]["status"], "READY")
        self.assertIn("p/Z", obf_relink.render(obf_relink.run(mod, old.parent, new.parent)))


class MatrixTests(unittest.TestCase):
    """G10: `java-matrix --skip-known`."""

    VARIANT = {"id": "j25-fr", "major": 25, "launcher": "fr", "java_version": "25", "bat": "x.bat"}

    def _statuses(self, rig: Path, ledger: Path) -> list[str]:
        passed = {"status": "PASS", "reason": None, "log": None, "elapsed_seconds": 1.0, "triage": None}
        with mock.patch.object(boot_test, "run_boot_test", return_value=passed), redirect_stderr(io.StringIO()):
            return java_matrix.run_java_matrix(rig, ["m"], [self.VARIANT], repeats=1, ledger=ledger, skip_known=True)["matrix"][0]["statuses"]

    def test_a_pass_is_reused_only_for_the_same_core_and_the_same_mod(self) -> None:
        with resolved_temp_dir() as root:
            rig, ledger, mod = root / "rig", root / "ledger.json", root / "rig/mods/Mod"
            (rig / "starsector-core").mkdir(parents=True)
            _write(rig / "x.bat", "")
            _write(mod / "mod_info.json", json.dumps(INFO))
            _write(mod / "data/a.csv", "a")
            _jar(rig / "starsector-core/starfarer_obf.jar", {"V.class": (CORE_VERSION % 9).encode()})
            _write(ledger, json.dumps({"j25-fr|25|m": {"pass_rate": 1.0, "date": "2026-10-12"}, "odd": 3}))
            self.assertNotEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])  # an old entry says nothing of either
            self.assertEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])
            _write(mod / "data/a.csv", "b")
            self.assertNotEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])
            _jar(rig / "starsector-core/starfarer_obf.jar", {"V.class": (CORE_VERSION % 10).encode(), "W.class": b"longer"})
            self.assertNotEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])
            self.assertEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])
            (mod / "mod_info.json").unlink()  # the mod is not there: nothing is known
            self.assertNotEqual(self._statuses(rig, ledger), ["KNOWN_PASS"])

    def test_a_loaders_update_ends_a_pass(self) -> None:
        with resolved_temp_dir() as root:
            rig, core, install = root / "rig", root / "rig/starsector-core", root / "rig"
            _write(rig / "x.bat", '"j\\bin\\java.exe" -javaagent:PatchLibAgent.jar "@%RT%fr.filtered-j25-fr.vmparams"')
            _write(rig / "fr.filtered-j25-fr.vmparams", "-javaagent:..\\mods\\Prep\\agent.jar=x\n-classpath fr.jar;..\\mikohime\\m.jar")
            jars = [core / "PatchLibAgent.jar", core / "fr.jar", install / "mods/Prep/agent.jar", install / "mikohime/m.jar"]
            for jar in jars:
                _jar(jar, {"a": b"1"})
            _write(install / "prefs.xml", "the key")
            seen = {java_matrix.launch_state(rig, self.VARIANT)}
            _write(install / "prefs.xml", "another")
            self.assertEqual({java_matrix.launch_state(rig, self.VARIANT)}, seen)
            for number, jar in enumerate(jars, 2):
                _jar(jar, {"a": b"2"})
                seen.add(java_matrix.launch_state(rig, self.VARIANT))
                self.assertEqual(len(seen), number, jar)
            for number, name in enumerate(("x.bat", "fr.filtered-j25-fr.vmparams"), 6):
                _write(rig / name, (rig / name).read_text(encoding="utf-8") + " -Xmx4g")
                seen.add(java_matrix.launch_state(rig, self.VARIANT))
                self.assertEqual(len(seen), number, name)
            self.assertNotEqual(java_matrix._mods_key(self.VARIANT, ["m"], "s", "a"), java_matrix._mods_key(self.VARIANT, ["m"], "s", "b"))

    def test_a_damaged_ledger_is_an_empty_one(self) -> None:
        with resolved_temp_dir() as root:
            for text in ("[1]", "{", '{"a": 1}'):
                _write(root / "l.json", text)
                self.assertIsInstance(java_matrix.run_state(root, ["m"]), type(None))
                self.assertTrue(self._statuses(root, root / "l.json"))


if __name__ == "__main__":
    unittest.main()

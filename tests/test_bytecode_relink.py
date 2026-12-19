"""Bytecode relink (ROADMAP-3 100.23): a jar call whose game method changed only its return type, from void to a value, is
relinked without source (new descriptor, then pop), and the class runs on the new core with the JVM verifier on."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.linkage import ClassInfo
from tests.support import javac_path, resolved_temp_dir
from tests.test_jar_linkage import _compile, _jar

_UI = "com/fs/starfarer/api/ui/"
OLD = {_UI + "Tip.java": "package com.fs.starfarer.api.ui; public interface Tip { void table(float w); void big(); }",
       _UI + "Util.java": "package com.fs.starfarer.api.ui; public class Util { public static void note(int x) {} }"}
NEW = {_UI + "Tip.java": "package com.fs.starfarer.api.ui; public interface Tip { Object table(float w); long big(); }",
       _UI + "Util.java": "package com.fs.starfarer.api.ui; public class Util { public static String note(int x) { return \"n\" + x; } }"}
# The calls sit in a loop with a branch inside a try: frames at the loop head, the branch target and the handler. A value
# left on the stack there is a VerifyError.
MOD = {"mod/Info.java": (
    "package mod; import com.fs.starfarer.api.ui.*;\n"
    "public class Info { public static int calls;\n"
    "  static void draw(Tip t) { for (int i = 0; i < 3; i++) { try { if (i % 2 == 0) t.table(i); else t.big(); Util.note(i); }"
    " catch (RuntimeException e) { calls = -100; } } }\n"
    "  public static void main(String[] x) {\n"
    "    Tip t = (Tip) java.lang.reflect.Proxy.newProxyInstance(Info.class.getClassLoader(), new Class[]{Tip.class},\n"
    "        (p, m, a) -> { calls++; return m.getReturnType() == long.class ? (Object) 7L : \"v\"; });\n"
    "    draw(t); System.out.println(calls); } }"),
    "mod/Other.java": "package mod; public class Other { public static int seven() { return 7; } }"}
INFO = "mod/Info.class"


def _entry_hashes(jar: Path) -> dict[str, str]:
    with zipfile.ZipFile(jar) as archive:
        return {i.filename: hashlib.sha256(archive.read(i)).hexdigest() for i in archive.infolist()}


class BytecodeRelinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")
        self.java = Path(self.javac).with_name("java.exe" if Path(self.javac).suffix else "java")
        self.sep = ";" if Path(self.javac).suffix else ":"

    def _build(self, root: Path, mod: dict[str, str] = MOD, new: dict[str, str] = NEW) -> tuple[Path, Path, Path]:
        """(workspace, new core, new API classes)"""
        old_classes = _compile(self.javac, root / "oldbuild", OLD)
        new_classes = _compile(self.javac, root / "newbuild", new)
        _jar(new_classes, root / "core" / "starfarer.api.jar")
        working = root / "In operation" / "Mod" / "working"
        _jar(_compile(self.javac, root / "modbuild", mod, classpath=old_classes), working / "jars" / "m.jar")
        (working / "mod_info.json").write_text(json.dumps({"id": "m", "name": "m", "version": "1", "jars": ["jars/m.jar"]}), encoding="utf-8")
        return working.parent, root / "core", new_classes

    def _run(self, jar: Path, api: Path) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.java), "-Xverify:all", "-cp", f"{jar}{self.sep}{api}", "mod.Info"],
                              capture_output=True, text=True, check=False)

    def _javap(self, jar: Path) -> str:
        javap = Path(self.javac).with_name("javap.exe" if Path(self.javac).suffix else "javap")
        return subprocess.run([str(javap), "-c", "-cp", str(jar), "mod.Info"], capture_output=True, text=True, check=False).stdout

    def test_no_source_dry_run_then_apply_relinks_pops_and_verifies(self) -> None:
        from bridgeforge.bytecode.jar_batch import relink_workspace
        from bridgeforge.linkage import unresolved_references

        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, api = self._build(root)
            jar = ws / "working" / "jars" / "m.jar"
            before = _entry_hashes(jar)
            broken = self._run(jar, api)
            dry = relink_workspace(ws, core)
            unchanged = _entry_hashes(jar) == before
            done = relink_workspace(ws, core, apply=True)
            after = _entry_hashes(jar)
            left = unresolved_references([jar], core)
            run = self._run(jar, api)
            code = self._javap(jar)
        self.assertIn("NoSuchMethodError", broken.stderr)
        self.assertEqual(dry["state"], "WOULD_RELINK")
        self.assertEqual(dry["missing_source"], [])
        self.assertTrue(unchanged)
        self.assertEqual(done["state"], "RELINKED")
        row = done["jars"][0]
        self.assertEqual((row["route"], row["classification"], row["state"]), ("bytecode", "REVIEW", "RELINKED"))
        self.assertEqual(len(row["relinks"]), 3)
        self.assertEqual({k for k in before if before[k] != after[k]}, {INFO})  # every other entry byte-identical
        self.assertEqual(set(after), set(before))
        self.assertEqual(left, {})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "3")
        lines = [line.split(":", 1)[-1].strip() for line in code.splitlines()]
        follows = {lines[i].split("//")[-1].strip(): lines[i + 1].split()[0] for i, line in enumerate(lines) if "invoke" in line and i + 1 < len(lines)}
        self.assertEqual(follows["InterfaceMethod com/fs/starfarer/api/ui/Tip.table:(F)Ljava/lang/Object;"], "pop")
        self.assertEqual(follows["InterfaceMethod com/fs/starfarer/api/ui/Tip.big:()J"], "pop2")
        self.assertEqual(follows["Method com/fs/starfarer/api/ui/Util.note:(I)Ljava/lang/String;"], "pop")

    def test_source_that_does_not_compile_falls_back_to_the_bytecode(self) -> None:
        from bridgeforge.bytecode.jar_batch import relink_workspace

        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, api = self._build(root)
            source = ws / "working" / "src" / "mod" / "Info.java"
            source.parent.mkdir(parents=True)
            source.write_text("package mod; public class Info { int const = 1; }", encoding="utf-8")  # Kotlin's `const`
            done = relink_workspace(ws, core, apply=True)
            run = self._run(ws / "working" / "jars" / "m.jar", api)
        source_row, bytecode_row = done["jars"]
        self.assertEqual((source_row["state"], source_row.get("superseded_by")), ("NOT_PATCHED", "bytecode"))
        self.assertEqual(bytecode_row["state"], "RELINKED")
        self.assertEqual(done["state"], "RELINKED")
        self.assertEqual(run.stdout.strip(), "3", run.stderr)

    def test_a_jar_fixed_partly_from_source_and_partly_in_bytecode_ends_relinked(self) -> None:
        """Review of 100.23: the source row was judged before the bytecode route ran, saw the other class still unresolved,
        and left the workspace PARTIAL after a dry run that said WOULD_RELINK."""
        from bridgeforge.bytecode.jar_batch import relink_workspace

        mod = {**MOD, "mod/Plain.java": "package mod; public class Plain { static void go(com.fs.starfarer.api.ui.Tip t) { t.table(2f); } }"}
        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, api = self._build(root, mod)
            source = ws / "working" / "src" / "mod" / "Plain.java"
            source.parent.mkdir(parents=True)
            source.write_text(mod["mod/Plain.java"], encoding="utf-8")
            dry = relink_workspace(ws, core)
            done = relink_workspace(ws, core, apply=True)
            run = self._run(ws / "working" / "jars" / "m.jar", api)
        self.assertEqual(dry["state"], "WOULD_RELINK")
        self.assertEqual([(r.get("route"), r["state"]) for r in done["jars"]], [(None, "RELINKED"), ("bytecode", "RELINKED")])
        self.assertEqual(done["state"], "RELINKED")
        self.assertEqual(run.stdout.strip(), "3", run.stderr)

    def test_a_helper_that_cannot_run_fails_loudly(self) -> None:
        """104.6: a helper that cannot build or run is never a class with nothing to do."""
        from bridgeforge.bytecode.bytecode import BytecodeUnavailable
        from bridgeforge.bytecode.jar_batch import relink_workspace

        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, _api = self._build(root)
            jar = ws / "working" / "jars" / "m.jar"
            before = jar.read_bytes()
            with mock.patch("bridgeforge.bytecode.bytecode._rewrite_helper", side_effect=BytecodeUnavailable("access denied")), \
                    self.assertRaises(BytecodeUnavailable):
                relink_workspace(ws, core, apply=True)
            self.assertEqual(jar.read_bytes(), before)

    def test_a_method_handle_to_the_old_method_refuses_the_class(self) -> None:
        from bridgeforge.bytecode.jar_batch import relink_workspace

        mod = {"mod/Info.java": ("package mod; import com.fs.starfarer.api.ui.*;\n"
                                 "public class Info { static void draw(Tip t) { t.big(); Runnable r = t::big; r.run(); } }")}
        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, _api = self._build(root, mod)
            jar = ws / "working" / "jars" / "m.jar"
            before = jar.read_bytes()
            done = relink_workspace(ws, core, apply=True)
            unchanged = jar.read_bytes() == before
        row = done["jars"][0]
        self.assertEqual(row["state"], "NOT_PATCHED")
        self.assertIn("old reference survives", row["refused"][0]["why"])
        self.assertEqual(done["state"], "PARTIAL")
        self.assertTrue(unchanged)

    def test_a_static_method_that_became_an_instance_method_is_refused(self) -> None:
        from bridgeforge.bytecode.jar_batch import relink_workspace

        new = {**NEW, _UI + "Util.java": "package com.fs.starfarer.api.ui; public class Util { public String note(int x) { return null; } }"}
        mod = {"mod/Info.java": "package mod; public class Info { static void go() { com.fs.starfarer.api.ui.Util.note(1); } }"}
        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BF_DECOMPILER": ""}):
            ws, core, _api = self._build(root, mod, new)
            done = relink_workspace(ws, core, apply=True)
        self.assertEqual(done["jars"][0]["state"], "NOT_PATCHED")
        self.assertIn("kind", done["jars"][0]["refused"][0]["why"])


def _core(**methods: list[str]) -> dict[str, ClassInfo]:
    owner = ClassInfo("com/fs/T", "java/lang/Object", [], methods={(n.split("(", 1)[0], "(" + n.split("(", 1)[1]) for n in methods["T"]})
    return {"com/fs/T": owner, "java/lang/Object": ClassInfo("java/lang/Object", None, [], methods=set())}


def _ref(name: str, descriptor: str, kind: str = "method") -> dict:
    return {"kind": kind, "owner": "com/fs/T", "name": name, "descriptor": descriptor}


class RelinkPlanTests(unittest.TestCase):
    def test_void_to_a_value_with_one_candidate_is_planned(self) -> None:
        from bridgeforge.bytecode.bytecode_relink import relink_plan

        plan, why = relink_plan([_ref("add", "(F)V")], _core(T=["add(F)Lcom/fs/P;", "add(I)V"]))
        self.assertIsNone(why)
        self.assertEqual(plan, [("com/fs/T", "add", "(F)V", "(F)Lcom/fs/P;")])

    def test_anything_else_is_refused(self) -> None:
        from bridgeforge.bytecode.bytecode_relink import relink_plan

        cases = {
            "the old return is not void": ([_ref("add", "(F)Ljava/lang/Object;")], ["add(F)Lcom/fs/P;"]),
            "0 methods": ([_ref("add", "(F)V")], ["add(I)Lcom/fs/P;"]),  # the parameters changed
            "2 methods": ([_ref("add", "(F)V")], ["add(F)Lcom/fs/P;", "add(F)I"]),
            "not a method call": ([_ref("<init>", "()V")], ["<init>(Z)V"]),
            "not a method call ": ([_ref("x", "I", kind="field")], ["add(F)V"]),
        }
        for reason, (refs, methods) in cases.items():
            with self.subTest(reason=reason):
                plan, why = relink_plan(refs, _core(T=methods))
                self.assertEqual(plan, [])
                self.assertIn(reason.strip(), why)

    def test_one_refused_reference_refuses_the_whole_class(self) -> None:
        from bridgeforge.bytecode.bytecode_relink import relink_plan

        plan, why = relink_plan([_ref("add", "(F)V"), _ref("gone", "()V")], _core(T=["add(F)Lcom/fs/P;"]))
        self.assertEqual(plan, [])
        self.assertIn("gone", why)


class HelperShapeTests(unittest.TestCase):
    def test_the_python_wrapper_refuses_a_parameter_change_or_a_non_void_return(self) -> None:
        from bridgeforge.bytecode.bytecode import relink_return_type

        with resolved_temp_dir() as root:
            source = root / "A.class"
            source.write_bytes(b"\xca\xfe\xba\xbe")
            for old, new in (("(F)V", "(I)Ljava/lang/Object;"), ("(F)I", "(F)J"), ("(F)V", "(F)V")):
                with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                    relink_return_type(source, root / "B.class", "o/O", "m", old, new, 1)


if __name__ == "__main__":
    unittest.main()

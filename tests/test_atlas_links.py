"""ROADMAP-3 95.8: which indexed mods a new game version touches, looked up in the atlas, agrees with `target-impact`'s linkage."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
import zipfile
from pathlib import Path

from bridgeforge.atlas import atlas
from bridgeforge.atlas.atlas_links import version_impact
from bridgeforge.cli import main
from bridgeforge.target_impact import target_impact
from tests.support import javac_path, resolved_temp_dir
from tests.test_target_impact import _PKG, _compile, _jar, _mod

OLD = {
    _PKG + "ShipAPI.java": "package com.fs.starfarer.api.combat; public interface ShipAPI { boolean isIgnored(); }",
    _PKG + "Config.java": "package com.fs.starfarer.api.combat; public class Config { public Config() {} public int size; }",
    _PKG + "Tip.java": "package com.fs.starfarer.api.combat; public interface Tip { void table(); void same(); }",
    _PKG + "SubTip.java": "package com.fs.starfarer.api.combat; public interface SubTip extends Tip { }",
    _PKG + "Plugin.java": "package com.fs.starfarer.api.combat; public interface Plugin { void run(); }",
    _PKG + "BasePlugin.java": "package com.fs.starfarer.api.combat; public class BasePlugin implements Plugin { public void run() {} }",
    _PKG + "Gone.java": "package com.fs.starfarer.api.combat; public class Gone { public static void go() {} }",
    _PKG + "Util.java": "package com.fs.starfarer.api.combat; public class Util { public static void old() {} public static void kept() {} }",
}
NEW = {
    **{k: v for k, v in OLD.items() if not k.endswith("Gone.java")},
    _PKG + "Config.java": "package com.fs.starfarer.api.combat; public class Config { public Config(int n) {} public long size; }",
    _PKG + "Tip.java": "package com.fs.starfarer.api.combat; public interface Tip { Object table(); void same(); }",
    _PKG + "Plugin.java": "package com.fs.starfarer.api.combat; public interface Plugin { void run(); int cost(); }",
    _PKG + "BasePlugin.java": "package com.fs.starfarer.api.combat; public class BasePlugin implements Plugin { public void run() {} public int cost() { return 1; } }",
    _PKG + "Util.java": "package com.fs.starfarer.api.combat; public class Util { public static void kept() {} public static void kept(int n) {} }",
}
IMPORT = "import com.fs.starfarer.api.combat.*;\n"
MODS = {
    "breaker": {"b/B.java": f"package b; {IMPORT}public class B {{ int m(SubTip t) {{ t.table(); Gone.go(); return new Config().size; }} }}"},
    "fine": {"f/F.java": f"package f; {IMPORT}public class F extends BasePlugin {{ void m(Tip t) {{ t.same(); Util.kept(); }} }}"},
    "plugs": {"p/Base.java": f"package p; {IMPORT}public abstract class Base implements Plugin {{ }}",
              "p/P.java": "package p; public class P extends Base { public void run() {} }"},
    "heir": {"h/H.java": f"package h; {IMPORT}public class H extends Gone {{ }}"},
}


class VersionImpactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _built(self, root: Path) -> tuple[Path, Path, Path, Path]:
        old_classes = _compile(self.javac, root / "oldbuild", OLD)
        old, new = root / "old" / "starsector-core", root / "new" / "starsector-core"
        _jar(old_classes, old / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "newbuild", NEW), new / "starfarer.api.jar")
        for name, sources in MODS.items():
            _mod(root / "mods", name, {"id": name}, _compile(self.javac, root / "build" / name, sources, classpath=old_classes))
        script = _mod(root / "mods", "script", {"id": "script"}, None)
        (script / "data/scripts").mkdir(parents=True)
        (script / "data/scripts/S.java").write_text(
            "package data.scripts;\nimport com.fs.starfarer.api.combat.Util;\nclass S { void m() { Util.old(); Util.kept(); } }\n", encoding="utf-8")
        db = root / "atlas.sqlite"
        atlas.build_atlas([root / "mods"], db, quiet=True)
        return old, new, root / "mods", db

    def test_the_lookup_agrees_with_target_impact(self) -> None:
        with resolved_temp_dir() as root:
            old, new, mods, db = self._built(root)
            exact = target_impact([mods], old, new)
            shutil.rmtree(mods)  # a lookup: the mods themselves are not read again
            with contextlib.closing(atlas.connect(db)) as conn:
                found = version_impact(conn, old, new)
                back = version_impact(conn, new, new)
        self.assertEqual({m["mod"] for m in found["mods"] if m["BREAKS"]},
                         {r["mod"].split("/")[1] for r in exact["records"] if r["linkage"]})
        changes = {m["change"].removeprefix(_PKG.replace("/", ".")): [u["mod"] for u in m["mods"]] for m in found["members"] if m["level"] == "BREAKS"}
        api = _PKG.replace("/", ".")
        self.assertEqual(changes, {f"{api}SubTip.table()V".removeprefix(api): ["breaker"], f"class {api}Gone is gone": ["breaker", "heir"],
                                   "Config.<init>()V": ["breaker"], "Config.size": ["breaker"]})
        checks = {m["change"]: [u["mod"] for u in m["mods"]] for m in found["members"] if m["level"] == "CHECK"}
        self.assertEqual(checks, {f"implement {api}Plugin.cost()I": ["plugs"], f"named: {api}Util.old": ["script"]})
        self.assertEqual((found["indexed"], back["members"], back["mods"], found["not_judged"]), (5, [], [], []))

    def test_the_command_prints_and_an_older_atlas_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _mods, db = self._built(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db)]), 0)
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db), "--json", "--limit", "1"]), 0)
            text, data = out.getvalue().split("\n{", 1)
            self.assertIn("5 mod(s) indexed: 2 use something that is gone, 2 more to check", text)
            self.assertEqual(len(json.loads("{" + data)["mods"]), 4)  # --json is never cut
            with contextlib.closing(atlas.connect(db)) as conn, conn:
                conn.execute("DELETE FROM census WHERE area = 'link' AND mod = 'breaker'")  # a rebuild cut short
            with contextlib.redirect_stdout(io.StringIO()) as half:
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db)]), 0)
            self.assertIn("NOT JUDGED, or only in part: 1 mod(s)\n  breaker 1: indexed before the atlas kept", half.getvalue())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["atlas", "version-impact", str(old), str(new), "--db", str(db), "--limit", "0"])
            with contextlib.closing(atlas.connect(db)) as conn, conn:
                conn.execute("DELETE FROM census WHERE area = 'link'")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db)]), 2)
            self.assertIn("atlas build", err.getvalue())

    def _lookup(self, root: Path, old: dict[str, str], new: dict[str, str], mods: dict[str, dict[str, str]], prepare=None) -> tuple[dict, dict]:
        """(the lookup, target-impact's records by mod) for cores and mods given as sources."""
        cores, built = [], []
        for name, sources in (("old", old), ("new", new)):
            built.append(_compile(self.javac, root / f"{name}build", sources))
            _jar(built[-1], root / name / "starsector-core" / "starfarer.api.jar")
            cores.append(root / name / "starsector-core")
        for name, sources in mods.items():
            _mod(root / "mods", name, {"id": name}, _compile(self.javac, root / "build" / name, sources, classpath=built[0]))
        if prepare:
            prepare(root / "mods")
        atlas.build_atlas([root / "mods"], root / "atlas.sqlite", quiet=True)
        with contextlib.closing(atlas.connect(root / "atlas.sqlite")) as conn:
            found = version_impact(conn, *cores)
        return found, {rec["mod"].split("/")[1]: rec for rec in target_impact([root / "mods"], *cores)["records"]}

    def test_a_jar_that_cannot_be_read_whole_is_named_and_the_build_goes_on(self) -> None:
        source = {"b/B.java": MODS["breaker"]["b/B.java"], "b/C.java": "package b; public class C { }"}

        def spoil(mods: Path) -> None:
            for name in ("method", "encrypted", "badname", "deflate"):
                path = mods / name / "jars" / f"{name}.jar"
                data = bytearray(path.read_bytes())
                with zipfile.ZipFile(path) as jar:
                    item = next(i for i in jar.infolist() if i.filename == "b/C.class")
                local, central = item.header_offset, data.rfind(b"b/C.class") - 46
                if name == "method":
                    data[local + 8] = data[central + 10] = 9
                elif name == "encrypted":
                    data[local + 6] |= 1
                    data[central + 8] |= 1
                elif name == "badname":
                    data[central + 9] |= 8  # says UTF-8
                    data[central + 46] = 0xFF
                else:
                    start = local + 30 + len(item.filename) + int.from_bytes(data[local + 28:local + 30], "little")
                    data[start:start + 4] = b"\xff\xff\xff\xff"
                path.write_bytes(data)
            (mods / "cut/jars/cut.jar").write_bytes((mods / "cut/jars/cut.jar").read_bytes()[:-30])

        names = ("method", "encrypted", "badname", "deflate", "cut")
        with resolved_temp_dir() as root:
            found, exact = self._lookup(root, OLD, NEW, {name: source for name in (*names, "whole")}, spoil)
        self.assertEqual({m["mod"] for m in found["not_judged"]}, set(names))
        self.assertEqual({name for name, record in exact.items() if record["verdict"] == "UNREADABLE"}, set(names))
        breaks = {m["mod"] for m in found["mods"] if m["BREAKS"]}
        self.assertLessEqual({"whole", "method", "encrypted", "deflate"}, breaks)  # what did read is still judged

    def test_the_first_declared_copy_of_a_class_counts(self) -> None:
        def second_jar(mods: Path) -> None:
            folder = mods / "twice"
            (folder / "jars/twice.jar").rename(folder / "jars/z.jar")
            _jar(_compile(self.javac, mods.parent / "other", {"a/A.java": "package a; public class A { }"}), folder / "jars/a.jar")
            info = json.loads((folder / "mod_info.json").read_text(encoding="utf-8"))
            (folder / "mod_info.json").write_text(json.dumps({**info, "jars": ["jars/z.jar", "jars/a.jar"]}), encoding="utf-8")

        with resolved_temp_dir() as root:
            found, exact = self._lookup(root, OLD, NEW, {"twice": {"a/A.java": f"package a; {IMPORT}public class A {{ void m() {{ Gone.go(); }} }}"}}, second_jar)
        self.assertEqual(([m["mod"] for m in found["mods"]], exact["twice"]["verdict"]), (["twice"], "BREAKS"))

    def test_a_break_of_another_kind_and_a_lost_inherited_method_are_seen(self) -> None:
        old = {**OLD, _PKG + "Half.java": "package com.fs.starfarer.api.combat; public class Half { public void there() {} public void lost() {} }"}
        new = {k: v for k, v in old.items() if not k.endswith("Half.java")}
        new[_PKG + "BasePlugin.java"] = "package com.fs.starfarer.api.combat; public class BasePlugin { }"
        mods = {"half": {"h/H.java": f"package h; {IMPORT}public class H {{ void m(Half h) {{ h.lost(); }} }}"},
                "heir": {"i/I.java": f"package i; {IMPORT}public class I extends BasePlugin implements Plugin {{ }}"}}
        with resolved_temp_dir() as root:
            # The mod was built against a core that had lost(); the old core here has the class without it.
            before = {**old, _PKG + "Half.java": "package com.fs.starfarer.api.combat; public class Half { public void there() {} }"}
            half = _compile(self.javac, root / "prebuilt", mods["half"], classpath=_compile(self.javac, root / "earlier", old))

            def swap(folder: Path) -> None:
                _jar(half, folder / "half/jars/half.jar")

            found, exact = self._lookup(root, before, new, {"half": {"h/H.java": "package h; public class H { }"}, "heir": mods["heir"]}, swap)
        self.assertEqual((exact["half"]["verdict"], exact["heir"]["verdict"]), ("BREAKS", "BREAKS"))
        listed = {m["mod"]: (m["BREAKS"], m["CHECK"]) for m in found["mods"]}
        self.assertEqual(listed["half"][0], 1)
        self.assertEqual(listed["heir"], (0, 1))

    def test_a_member_called_through_the_mods_own_class_is_judged_as_target_impact_judges_it(self) -> None:
        """106.3 (A3): `size` and `go` are named in the bytecode as members of the mod's class, so the lookup never saw the API's."""
        old = {**OLD, _PKG + "Base.java": "package com.fs.starfarer.api.combat; public class Base { public int size; public void lost() {} public void kept() {} }"}
        new = {**old, _PKG + "Base.java": "package com.fs.starfarer.api.combat; public class Base { public void kept() {} }"}
        own = "package %s; " + IMPORT + "public class %s extends Base { void m() { %s; } %s }"
        mods = {"method": {"a/A.java": own % ("a", "A", "lost()", "")}, "field": {"b/B.java": own % ("b", "B", "size = 1", "")},
                "kept": {"c/C.java": own % ("c", "C", "kept()", "")},
                "itself": {"d/D.java": own % ("d", "D", "lost()", "public void lost() {}")},
                "deep": {"e/E.java": own % ("e", "E", "", ""), "e/F.java": "package e; public class F extends E { void n() { lost(); } }"}}
        with resolved_temp_dir() as root:
            found, exact = self._lookup(root, old, new, mods)
        broken = {"method", "field", "deep"}
        self.assertEqual({m["mod"] for m in found["mods"] if m["BREAKS"]}, broken)
        self.assertEqual({name for name, record in exact.items() if record["verdict"] == "BREAKS"}, broken)
        api = _PKG.replace("/", ".")
        self.assertEqual({m["change"]: sorted(u["mod"] for u in m["mods"]) for m in found["members"]},
                         {f"{api}Base.lost()V": ["deep", "method"], f"{api}Base.size": ["field"]})

    def test_an_inherited_member_the_old_game_lacked_too_is_no_break_of_the_new_one(self) -> None:
        base = "package com.fs.starfarer.api.combat; public class Base { %s }"
        earlier = {**OLD, _PKG + "Base.java": base % "public void lost() {}"}
        old = {**OLD, _PKG + "Base.java": base % "public void other() {}"}
        source = {"a/A.java": f"package a; {IMPORT}public class A extends Base {{ void m() {{ lost(); }} }}"}
        with resolved_temp_dir() as root:
            built = _compile(self.javac, root / "prebuilt", source, classpath=_compile(self.javac, root / "earlier", earlier))

            def swap(mods: Path) -> None:
                _jar(built, mods / "m/jars/m.jar")

            found, _exact = self._lookup(root, old, {**old, _PKG + "Base.java": base % ""}, {"m": {"a/A.java": "package a; public class A { }"}}, swap)
        self.assertEqual([m["change"] for m in found["members"]], [])

    def test_a_class_that_is_no_class_file_leaves_its_mod_not_judged(self) -> None:
        def cut(mods: Path) -> None:
            with zipfile.ZipFile(mods / "cut/jars/cut.jar", "w") as jar:
                jar.writestr("a/A.class", b"\xca\xfe\xba\xbe cut short")

        fine = {"a/A.java": "package a; public class A { }"}
        with resolved_temp_dir() as root:
            found, _exact = self._lookup(root, OLD, NEW, {"cut": fine, "whole": fine}, cut)
        self.assertEqual([m["mod"] for m in found["not_judged"]], ["cut"])

    def test_nested_names_in_a_script_and_a_type_test_in_a_jar_are_leads(self) -> None:
        old = {**OLD, _PKG + "Outer.java": "package com.fs.starfarer.api.combat; public class Outer { public static class In { public static void go() {} } }"}

        def script(mods: Path) -> None:
            path = mods / "tests/data/scripts/N.java"
            path.parent.mkdir(parents=True)
            path.write_text("package data.scripts;\nimport com.fs.starfarer.api.combat.Outer.In;\nclass N { void m() { In.go(); } }\n", encoding="utf-8")

        with resolved_temp_dir() as root:
            found, _ = self._lookup(root, old, NEW, {"tests": {"t/T.java": f"package t; {IMPORT}public class T {{ boolean m(Object o) {{ return o instanceof Gone; }} }}"}}, script)
        api = _PKG.replace("/", ".")
        self.assertEqual({m["change"] for m in found["members"]}, {f"named: class {api}Outer$In is gone", f"named: class {api}Gone is gone"})

    def test_a_damaged_core_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _mods, db = self._built(root)
            jar = old / "starfarer.api.jar"
            jar.write_bytes(jar.read_bytes()[:-40])
            with contextlib.closing(atlas.connect(db)) as conn, self.assertRaisesRegex(atlas.AtlasError, "cannot be read whole"):
                version_impact(conn, old, new)


if __name__ == "__main__":
    unittest.main()

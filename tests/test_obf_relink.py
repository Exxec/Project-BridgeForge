"""`obf-relink` (ROADMAP-3 item 100.2): name-blind matching of renamed game internals and the constant-pool relink.

Two tiny "cores" are compiled with javac: the new one renames a class and its members but keeps their code. A mod compiled
against the old core must be relinked to the new names, run on the new core with the same output, and refused when the
match is ambiguous (two identical classes) or partial (a member the mod uses has no counterpart).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from bridgeforge.bytecode.java_toolchain import find_jdk
from bridgeforge.bytecode.obf_plan import build_plan
from bridgeforge.bytecode.obf_rewrite import Plan, _Pool, describe, rewrite_class_bytes
from bridgeforge.obf_relink import ObfRelinkError, run
from bridgeforge.target_impact import mod_impact
from bridgeforge.zipsafe import read_class
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

PKG = "com/fs/starfarer/x"
OLD_CORE = {
    "OldA": """package com.fs.starfarer.x;
public class OldA {
    public int count;
    public OldA() { count = 7; }
    public int alphaOld(int x) { return x + count; }
    public String betaOld() { return "beta-" + count; }
    public static int gammaOld() { return 42; }
    public static int callI(OldI f) { return f.applyOld(5); }
    public static int callA(OldA a) { return a.alphaOld(1); }
    public static String callP(OldP p) { return p.firstOld() + " " + p.secondOld(); }
}""",
    "OldI": "package com.fs.starfarer.x;\npublic interface OldI { int applyOld(int x); }",
    "OldP": "package com.fs.starfarer.x;\npublic interface OldP { boolean firstOld(); boolean secondOld(); }",
    "OldPImpl": """package com.fs.starfarer.x;
public class OldPImpl implements OldP {
    public boolean firstOld() { return System.nanoTime() > 0; }
    public boolean secondOld() { return System.currentTimeMillis() < 0; }
}""",
    "Twin1": "package com.fs.starfarer.x;\npublic class Twin1 { public int value() { return 1; } }",
    "Twin2": "package com.fs.starfarer.x;\npublic class Twin2 { public int value() { return 1; } }",
    "Keep": """package com.fs.starfarer.x;
public class Keep {
    public int one() { return 1; }
    public int two() { return 2; }
    public String tag() { return "keep-tag"; }
}""",
}
NEW_CORE = {
    "NewQ": """package com.fs.starfarer.x;
public class NewQ {
    public int countNew;
    public NewQ() { countNew = 7; }
    public int zetaNew(int x) { return x + countNew; }
    public String yotaNew() { return "beta-" + countNew; }
    public static int xiNew() { return 42; }
    public static int callI(NewJ f) { return f.qq(5); }
    public static int callA(NewQ a) { return a.zetaNew(1); }
    public static String callP(NewR p) { return p.firstNew() + " " + p.secondNew(); }
}""",
    "NewJ": "package com.fs.starfarer.x;\npublic interface NewJ { int qq(int x); }",
    "NewR": "package com.fs.starfarer.x;\npublic interface NewR { boolean firstNew(); boolean secondNew(); }",
    "NewRImpl": """package com.fs.starfarer.x;
public class NewRImpl implements NewR {
    public boolean firstNew() { return System.nanoTime() > 0; }
    public boolean secondNew() { return System.currentTimeMillis() < 0; }
}""",
    "TwinA": "package com.fs.starfarer.x;\npublic class TwinA { public int other() { return 1; } }",
    "TwinB": "package com.fs.starfarer.x;\npublic class TwinB { public int other() { return 1; } }",
    "Keep": """package com.fs.starfarer.x;
public class Keep {
    public int uno() { return 1; }
    public long three() { return 3L; }
    public String tagNew() { return "keep-tag"; }
}""",
}
MOD = {
    "M": """package mod;
import com.fs.starfarer.x.OldA;
public class M {
    public static void main(String[] args) {
        OldA a = new OldA();
        OldA s = new Sub();
        System.out.println(a.alphaOld(1) + " " + a.betaOld() + " " + OldA.gammaOld() + " " + a.count + " " + s.alphaOld(1)
                           + " " + new Other().alphaOld(1));
    }
}""",
    "Sub": "package mod;\npublic class Sub extends com.fs.starfarer.x.OldA { public int alphaOld(int x) { return 100 + x; } }",
    "Other": "package mod;\npublic class Other { public int alphaOld(int x) { return -x; } }",
}
# Review of PR 291: an override two mod classes down, a lambda on a renamed interface, an interface matched by position only.
CHAIN = {
    "A": "package mod;\npublic class A extends com.fs.starfarer.x.OldA { public int alphaOld(int x) { return 100 + x; } }",
    "B": "package mod;\npublic class B extends A { public int alphaOld(int x) { return 200 + x; } }",
    "M": """package mod;
public class M { public static void main(String[] a) {
  System.out.println(com.fs.starfarer.x.OldA.callA(new A()) + " " + com.fs.starfarer.x.OldA.callA(new B())); } }""",
}
LAMBDA = {"M": """package mod;
public class M { public static void main(String[] a) { System.out.println(com.fs.starfarer.x.OldA.callI(x -> x + 1)); } }"""}
POSITION = {"M": """package mod;
public class M { public static void main(String[] a) {
  System.out.println(com.fs.starfarer.x.OldA.callP(new com.fs.starfarer.x.OldP() {
    public boolean firstOld() { return true; } public boolean secondOld() { return false; } })); } }"""}
AMBIGUOUS = {"Amb": "package amb;\npublic class Amb { public int run() { return new com.fs.starfarer.x.Twin1().value(); } }"}
PARTIAL = {"Part": "package part;\npublic class Part { public int run() { return new com.fs.starfarer.x.Keep().two(); } }"}


class ObfRelinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.jdk = find_jdk()
        if cls.jdk is None or not cls.jdk.jar.is_file() or not cls.jdk.java.is_file():
            raise unittest.SkipTest("needs a JDK with javac, java and jar")
        cls._built = Path(tempfile.mkdtemp(prefix="bf-obf-relink-")).resolve()  # compiled once, copied per test
        cls._build(cls._built)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._built, ignore_errors=True)

    @classmethod
    def _compile(cls, root: Path, sources: dict[str, str], package: str, out: Path, classpath: Path | None = None) -> list[Path]:
        paths = []
        for name, text in sources.items():
            path = root / "src" / out.name / package / f"{name}.java"
            _write(path, text)
            paths.append(path)
        command = [str(cls.jdk.javac), "-proc:none", "-encoding", "UTF-8", "--release", "17", "-d", str(out)]
        if classpath is not None:
            command += ["-cp", str(classpath)]
        subprocess.run(command + [str(p) for p in paths], check=True, capture_output=True)
        return paths

    @classmethod
    def _jar(cls, classes: Path, jar: Path) -> Path:
        jar.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(cls.jdk.jar), "cf", str(jar), "-C", str(classes), "."], check=True, capture_output=True)
        return jar

    @classmethod
    def _build(cls, root: Path) -> None:
        for label, sources in (("old", OLD_CORE), ("new", NEW_CORE)):
            classes = root / f"{label}-classes"
            cls._compile(root, sources, PKG, classes)
            cls._jar(classes, root / f"{label}-core" / "starfarer_obf.jar")
        working = root / "ws" / "working"
        jars = []
        for name, sources, package in (("mod", MOD, "mod"), ("amb", AMBIGUOUS, "amb"), ("part", PARTIAL, "part")):
            classes = root / f"{name}-classes"
            cls._compile(root, sources, package, classes, root / "old-classes")
            jars.append(cls._jar(classes, working / "jars" / f"{name}.jar"))
        _write(working / "mod_info.json", json.dumps({"id": "t", "name": "t", "version": "1", "jars": [f"jars/{j.name}" for j in jars]}))
        for case, sources in (("chain", CHAIN), ("lambda", LAMBDA), ("position", POSITION)):
            classes = root / f"{case}-classes"
            cls._compile(root, sources, "mod", classes, root / "old-classes")
            working = root / f"ws-{case}" / "working"
            cls._jar(classes, working / "jars" / "mod.jar")
            names = ["jars/mod.jar"]
            if case == "lambda":  # a second jar written without directory entries, as some build tools do; `jar uf` adds them
                with zipfile.ZipFile(working / "jars" / "copy.jar", "w") as archive:
                    for path in sorted(classes.rglob("*.class")):
                        archive.write(path, path.relative_to(classes).as_posix())
                names.append("jars/copy.jar")
            _write(working / "mod_info.json", json.dumps({"id": case, "name": case, "version": "1", "jars": names}))

    def _setup(self, root: Path, workspace: str = "ws") -> dict[str, Path]:
        for name in ("old-core", "new-core"):
            shutil.copytree(self._built / name, root / name)
        shutil.copytree(self._built / workspace, root / "ws")
        return {"old": root / "old-core", "new": root / "new-core", "ws": root / "ws", "working": root / "ws" / "working"}

    def _relinked_output(self, workspace: str) -> tuple[str, str, dict]:
        """(output on the old core before, output on the new core after the relink, the result) for one workspace."""
        with resolved_temp_dir() as root:
            paths = self._setup(root, workspace)
            jar = paths["working"] / "jars" / "mod.jar"
            before = self._run_main(paths["old"], jar)
            result = run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            return before, self._run_main(paths["new"], jar), result

    def test_an_override_two_mod_classes_down_is_renamed_too(self) -> None:
        before, after, result = self._relinked_output("ws-chain")
        self.assertEqual(before, "101 201")
        self.assertEqual(after, before)
        self.assertEqual(sorted((o["class"], o["new_name"]) for o in result["overrides"]), [("mod/A", "zetaNew"), ("mod/B", "zetaNew")])

    def test_a_lambda_on_a_renamed_interface_names_the_new_method(self) -> None:
        before, after, result = self._relinked_output("ws-lambda")
        self.assertEqual(before, "6")
        self.assertEqual(after, before)  # was AbstractMethodError: the site still named applyOld
        self.assertEqual([(d["name"], d["new_name"], d["status"]) for d in result["dynamic"]][:1], [("applyOld", "qq", "REVIEW")])

    def test_a_jar_without_directory_entries_is_installed(self) -> None:
        _before, _after, result = self._relinked_output("ws-lambda")
        self.assertEqual([(r["jar"], r.get("installed"), r.get("errors")) for r in result["jars"]],
                         [("mod.jar", True, None), ("copy.jar", True, None)])

    def test_position_only_evidence_is_labelled_and_checked_against_game_implementations(self) -> None:
        before, after, result = self._relinked_output("ws-position")
        with resolved_temp_dir() as root:
            paths = self._setup(root, "ws-position")
            run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            report = (paths["ws"] / "reports" / "OBF_RELINK.md").read_text(encoding="utf-8")
        self.assertEqual((before, after), ("true false", "true false"))
        overrides = {o["name"]: o for o in result["overrides"]}
        self.assertEqual({n: o["new_name"] for n, o in overrides.items()}, {"firstOld": "firstNew", "secondOld": "secondNew"})
        self.assertTrue(all(o["how"].startswith("position only (no code to compare); game implementations agree 1, disagree 0")
                            for o in overrides.values()), overrides)
        self.assertIn("## Position-only evidence", report)
        self.assertTrue(report.startswith("# obf-relink: ws\n"))

    def test_a_jar_that_fails_still_leaves_a_report_naming_the_jars_changed(self) -> None:
        from unittest import mock

        import bridgeforge.obf_relink as module

        real = module.relink_jar

        def second_fails(plan, row, *args, **kwargs):
            if row["jar"] == "copy.jar":
                raise OSError("disk went away")
            return real(plan, row, *args, **kwargs)

        with resolved_temp_dir() as root:
            paths = self._setup(root, "ws-lambda")
            with mock.patch.object(module, "relink_jar", side_effect=second_fails):
                result = run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            saved = json.loads((paths["ws"] / "reports" / "OBF_RELINK.json").read_text(encoding="utf-8"))
            report = (paths["ws"] / "reports" / "OBF_RELINK.md").read_text(encoding="utf-8")
        self.assertEqual(saved["changed_jars"], ["mod.jar"])
        self.assertEqual(result["changed_jars"], ["mod.jar"])
        self.assertIn("Jars changed: mod.jar.", report)
        self.assertIn("disk went away", report)

    def _run_main(self, core: Path, jar: Path) -> str:
        classpath = f"{core / 'starfarer_obf.jar'}{__import__('os').pathsep}{jar}"
        done = subprocess.run([str(self.jdk.java), "-cp", classpath, "mod.M"], capture_output=True, text=True, check=False)
        return done.stdout.strip() or done.stderr.strip()

    def test_unique_rename_is_mapped_rewritten_and_runs_on_the_new_core(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            mod_jar = paths["working"] / "jars" / "mod.jar"
            before_old = self._run_main(paths["old"], mod_jar)
            before_new = self._run_main(paths["new"], mod_jar)
            result = run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            after_new = self._run_main(paths["new"], mod_jar)
            backups = list((paths["ws"] / "scratch").rglob("mod.jar.before"))
            report = (paths["ws"] / "reports" / "OBF_RELINK.json").is_file()
        rows = {row["jar"]: row for row in result["jars"]}
        self.assertEqual(before_old, "8 beta-7 42 7 101 -1")
        self.assertIn("NoClassDefFoundError", before_new)
        self.assertEqual(after_new, before_old)
        self.assertTrue(rows["mod.jar"]["installed"], rows["mod.jar"])
        self.assertEqual(len(backups), 1)
        self.assertTrue(report)
        mapped = result["classes"][f"{PKG}/OldA"]
        self.assertEqual((mapped["new"], mapped["evidence"]["method"]), (f"{PKG}/NewQ", "exact"))
        renames = {(p["name"], p["new_name"]) for p in result["members"] if p["owner"] == f"{PKG}/OldA"}
        self.assertTrue({("alphaOld", "zetaNew"), ("betaOld", "yotaNew"), ("gammaOld", "xiNew"), ("count", "countNew")} <= renames)
        override = [o for o in result["overrides"] if o["class"] == "mod/Sub"]
        self.assertEqual([(o["name"], o["new_name"]) for o in override], [("alphaOld", "zetaNew")])
        self.assertEqual(result["confidence"], "REVIEW")

    def test_the_rewritten_constant_pool_names_the_new_members_and_not_the_old(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            mod_jar = paths["working"] / "jars" / "mod.jar"
            run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            with zipfile.ZipFile(mod_jar) as archive:
                data = read_class(archive, "mod/M.class")
        use = describe(data)
        texts = {e[1] for e in _Pool(data).entries if e and e[0] == 1}
        self.assertIn(("method", f"{PKG}/NewQ", "zetaNew", "(I)I"), use.refs)
        self.assertIn(("method", "mod/Other", "alphaOld", "(I)I"), use.refs)  # shared NameAndType, other owner: kept
        self.assertNotIn(("method", f"{PKG}/OldA", "alphaOld", "(I)I"), use.refs)
        self.assertTrue({f"{PKG}/NewQ", "yotaNew", "xiNew", "countNew"} <= texts)
        self.assertFalse({f"{PKG}/OldA", "betaOld", "gammaOld", "count"} & texts)

    def test_an_ambiguous_class_is_refused_and_its_jar_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            jar = paths["working"] / "jars" / "amb.jar"
            before = jar.read_bytes()
            result = run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            unchanged = jar.read_bytes() == before
        row = next(r for r in result["jars"] if r["jar"] == "amb.jar")
        self.assertEqual(row["status"], "REFUSED")
        self.assertTrue(unchanged)
        self.assertIsNone(result["classes"][f"{PKG}/Twin1"]["new"])
        self.assertTrue(any(p["class"] == f"{PKG}/Twin1" and p["level"] == "UNKNOWN" for p in result["problems"]))

    def test_a_partially_resolved_class_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            plan = build_plan([paths["working"] / "jars" / "part.jar"], paths["old"], paths["new"])
        self.assertEqual(plan["jars"][0]["status"], "REFUSED")
        self.assertEqual(plan["classes"][f"{PKG}/Keep"]["new"], f"{PKG}/Keep")
        unknown = [p for p in plan["members"] if p["name"] == "two"]
        self.assertEqual([p["status"] for p in unknown], ["UNKNOWN"])
        self.assertTrue(any("two" in p["problem"] for p in plan["problems"]))

    def test_an_empty_plan_rewrites_every_class_byte_for_byte(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            blobs = []
            for jar in sorted((paths["working"] / "jars").glob("*.jar")) + [paths["old"] / "starfarer_obf.jar"]:
                with zipfile.ZipFile(jar) as archive:
                    blobs += [read_class(archive, n) for n in archive.namelist() if n.endswith(".class")]
        self.assertGreater(len(blobs), 8)
        for data in blobs:
            self.assertEqual(rewrite_class_bytes(data, Plan({})), data)

    def test_chained_renames_are_applied_once(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            with zipfile.ZipFile(paths["working"] / "jars" / "mod.jar") as archive:
                data = read_class(archive, "mod/M.class")
        plan = Plan({f"{PKG}/OldA": "mod/Other", "mod/Other": "mod/Third"})
        refs = describe(rewrite_class_bytes(data, plan)).refs
        self.assertIn(("method", "mod/Other", "alphaOld", "(I)I"), refs)  # OldA -> Other, not on to Third
        self.assertIn(("method", "mod/Third", "alphaOld", "(I)I"), refs)  # the original Other -> Third

    def test_apply_needs_a_workspace_outside_done(self) -> None:
        from unittest import mock

        with resolved_temp_dir() as root:
            paths = self._setup(root)
            with self.assertRaises(ObfRelinkError):
                run(paths["working"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)
            with mock.patch("bridgeforge.obf_relink.done_dir", return_value=root), self.assertRaises(ObfRelinkError):
                run(paths["ws"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)

    def test_only_member_left_needs_one_member_left_on_each_side(self) -> None:
        from bridgeforge.bytecode.obf_match import Matching, member_map
        from bridgeforge.bytecode.obf_model import ClassModel, MemberModel

        def method(name: str, shape: str) -> MemberModel:
            return MemberModel(1, name, "()V", shape, (), 3, frozenset())

        old = ClassModel("p/K", 1, "java/lang/Object", (), (), (method("b", "s1"), method("d", "s2")), frozenset())
        new = ClassModel("p/K", 1, "java/lang/Object", (), (), (method("e", "s3"),), frozenset())
        matching = Matching({"p/K": old}, {"p/K": new}, frozenset({"p/K"}), frozenset({"p/K"}))
        matching.add("p/K", "p/K", {"method": "test"})
        mapped = member_map(matching, "p/K")
        self.assertEqual((mapped[("method", "b", "()V")]["name"], mapped[("method", "d", "()V")]["name"]), (None, None))

    def test_target_impact_names_obf_relink_instead_of_a_hand_port(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            info = json.loads((paths["working"] / "mod_info.json").read_text(encoding="utf-8"))
            _write(paths["working"] / "mod_info.json", json.dumps({**info, "jars": ["jars/mod.jar"]}))
            record = mod_impact(paths["working"], paths["old"], paths["new"], [])
        self.assertEqual(record["verdict"], "BREAKS")
        self.assertTrue(any(step.startswith("obf-relink ") and "--apply" in step for step in record["next"]), record["next"])
        self.assertFalse(any(step.startswith("hand port") for step in record["next"]), record["next"])


if __name__ == "__main__":
    unittest.main()

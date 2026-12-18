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
        command = [str(cls.jdk.javac), "-proc:none", "--release", "17", "-d", str(out)]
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

    def _setup(self, root: Path) -> dict[str, Path]:
        for name in ("old-core", "new-core", "ws"):
            shutil.copytree(self._built / name, root / name)
        return {"old": root / "old-core", "new": root / "new-core", "ws": root / "ws", "working": root / "ws" / "working"}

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

    def test_apply_needs_a_workspace(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            with self.assertRaises(ObfRelinkError):
                run(paths["working"], paths["old"], paths["new"], apply=True, jdk=self.jdk.home)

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

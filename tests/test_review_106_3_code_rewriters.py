"""Item 106.3, area 1: faults the whole-repository review found in the Java, jar and translation writers (rows A4, A5, A10, A13,
A15 in docs/WHOLE_REPO_REVIEW_LOG.md). The table and file writers are in test_review_106_3_rewriters.py."""
from __future__ import annotations

import os
import subprocess
import unittest
import zipfile
from pathlib import Path

from bridgeforge.bytecode.jar_patch import patch_jar_classes
from bridgeforge.fixers import apply_fix, compute_fix
from bridgeforge.scan.scan_classfile import _parse_class_file
from bridgeforge.scan.scan_json_load import comment_load_problems
from bridgeforge.signature_rewrites import rewrite
from bridgeforge.scan.scanner import _blank_java_comments
from bridgeforge.translation import apply_translation, check_translation, export_translation
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write

INFO = '{"id":"demo","name":"Demo","version":"1.0","gameVersion":"0.98a-RC8"%s}'
SETTINGS = "data/config/settings.json"


def _compile(test: unittest.TestCase, root: Path, sources: dict[str, str]) -> Path:
    javac = javac_path()
    if javac is None:
        test.skipTest("no javac")
    out = root / "classes"
    out.mkdir(parents=True)
    for name, text in sources.items():
        _write(root / "java" / name, text)
    done = subprocess.run([javac, "-proc:none", "-encoding", "UTF-8", "--release", "17", "-d", str(out), *[str(root / "java" / n) for n in sources]],
                          capture_output=True, check=False)
    test.assertEqual(done.returncode, 0, done.stderr)
    return out


def _jar(path: Path, classes: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as jar:
        for entry in sorted(classes.rglob("*.class")):
            jar.write(entry, entry.relative_to(classes).as_posix())


class TranslatedJsonTests(unittest.TestCase):
    """A4."""

    def _run(self, text: str, glossary: dict[str, str]) -> tuple[str, dict]:
        with resolved_temp_dir() as root:
            _write(root / "mod/mod_info.json", INFO % "")
            _write(root / "mod" / SETTINGS, text)
            document = export_translation(root / "mod")
            document["glossary"] = glossary
            result = apply_translation(root / "mod", document, root / "out")
            return (root / "out" / SETTINGS).read_bytes().decode("utf-8"), result

    def test_two_keys_translated_alike_do_not_repeat_a_key(self) -> None:
        text, result = self._run('{"designTypeColors":{"黑石":[1,2,3,4],"黑石船坞":[5,6,7,8]},"other":{"黑石":1}}',
                                 {"黑石": "Blackrock", "黑石船坞": "Blackrock"})
        self.assertEqual(text, '{"designTypeColors":{"Blackrock":[1,2,3,4],"黑石船坞":[5,6,7,8]},"other":{"Blackrock":1}}')
        self.assertIn("already exists in the same object", result["problems"][0])
        self.assertNotEqual(result["status"], "OK")

    def test_a_quoted_hash_the_game_would_cut_at_is_left_unchanged(self) -> None:
        text, result = self._run('{\n"a":"头号粉丝",\n"b":"好",\n"c":"编号" # note\n}\n',
                                 {"头号粉丝": 'The "#1" fan', "好": 'A "good" one', "编号": "No. #1"})
        self.assertEqual(text, '{\n"a":"头号粉丝",\n"b":"A \\"good\\" one",\n"c":"No. #1" # note\n}\n')
        self.assertEqual(comment_load_problems(text), {})
        self.assertIn(f"{SETTINGS}: line 2: the game would read a '#'", result["problems"][0])


class TranslatedClassTests(unittest.TestCase):
    """A5: a string literal shares its constant with a field, method or class of the same name."""
    OWNER = ('package mod; public class Owner { public static int 红队 = 7; public static int 蓝队() { return 5; }\n'
             'public static String text() { return "红队" + a("蓝队") + a("绿队"); } static String a(String s) { return s; } }\n')
    USER = "package mod; public class User { public static void main(String[] x) { System.out.println(Owner.红队 + Owner.蓝队()); } }\n"
    SIDE = 'package mod; public enum Side { 红队, 蓝队; public static String text() { return "绿队"; } }\n'
    WORDS = {"红队": "Red Team", "蓝队": "Blue Team", "绿队": "Green Team"}

    def _translated(self, root: Path) -> dict:
        _jar(root / "mod/jars/mod.jar", _compile(self, root, {"Owner.java": self.OWNER, "User.java": self.USER, "Side.java": self.SIDE}))
        _write(root / "mod/mod_info.json", INFO % ',"jars":["jars/mod.jar"]')
        document = export_translation(root / "mod")
        document["glossary"] = self.WORDS
        return apply_translation(root / "mod", document, root / "out")

    def test_members_keep_their_names_and_the_jar_still_links(self) -> None:
        with resolved_temp_dir() as root:
            result = self._translated(root)
            jar = root / "out/jars/mod.jar"
            with zipfile.ZipFile(jar) as archive:
                owner = _parse_class_file(archive.read("mod/Owner.class"))
            assert owner is not None
            self.assertEqual([name for name, *_ in owner.fields], ["红队"])
            self.assertIn("蓝队", [name for name, *_ in owner.methods])
            self.assertLessEqual({"Blue Team", "Green Team"}, owner.string_constants)
            self.assertFalse({"红队", "蓝队", "绿队"} & owner.string_constants)
            java = Path(str(javac_path())).with_name("java.exe" if os.name == "nt" else "java")
            ran = subprocess.run([str(java), "-Xverify:all", "-cp", str(jar), "mod.User"], capture_output=True, text=True, check=False)
            self.assertEqual((ran.returncode, ran.stdout.strip()), (0, "12"), ran.stderr)
            self.assertFalse([p for p in result["problems"] if "Owner" in p])

    def test_an_enum_constants_name_is_reported_and_kept(self) -> None:
        with resolved_temp_dir() as root:
            result = self._translated(root)
            with zipfile.ZipFile(root / "out/jars/mod.jar") as archive:
                side = _parse_class_file(archive.read("mod/Side.class"))
        assert side is not None
        self.assertEqual({s for s in side.string_constants if not s.isascii() or s == "Green Team"}, {"红队", "蓝队", "Green Team"})
        self.assertEqual(len([p for p in result["problems"] if "mod/Side" in p and "enum constant" in p]), 2)
        self.assertEqual(result["status"], "PARTIAL")

    def test_a_jar_source_keeps_its_line_ends(self) -> None:
        # A15: the mirrored source went through text mode, which wrote CRLF on Windows.
        with resolved_temp_dir() as root:
            for name, end in (("lf", "\n"), ("crlf", "\r\n")):
                with self.subTest(name):
                    base = root / name
                    source = f'package mod;{end}public class Text {{ String a = "绿队"; }}{end}'
                    _jar(base / "mod/jars/mod.jar", _compile(self, base, {"Text.java": source}))
                    _write(base / "mod/mod_info.json", INFO % ',"jars":["jars/mod.jar"]')
                    _write(base / "mod/src/mod/Text.java", source)
                    document = export_translation(base / "mod")
                    document["glossary"] = self.WORDS
                    apply_translation(base / "mod", document, base / "out")
                    self.assertEqual((base / "out/src/mod/Text.java").read_bytes().decode(), source.replace("绿队", "Green Team"))
                    self.assertEqual(check_translation(base / "out")["leftover_count"], 0)


class RemovedOverloadTests(unittest.TestCase):
    """A10."""
    BASE = ("package mod; public class Tool { public int foo(String a) { return 1; } public int foo(int a) { return 2; }\n"
            "  public int bar = 1; private int own(String a) { return 3; }\n"
            "  private Tool(String s) { } public Tool() { } static class In { Tool t = new Tool(\"x\"); } }\n")

    def _patch(self, edited: str, **options) -> dict:
        with resolved_temp_dir() as root:
            ws = root / "In operation" / "Mod"
            _jar(ws / "working/jars/mod.jar", _compile(self, root, {"Tool.java": self.BASE}))
            _write(ws / "working/mod_info.json", INFO % ',"jars":["jars/mod.jar"]')
            _write(root / "edit/Tool.java", edited)
            before = (ws / "working/jars/mod.jar").read_bytes()
            result = patch_jar_classes(ws, "jars/mod.jar", [root / "edit/Tool.java"], install=True, **options)
            result["unchanged"] = (ws / "working/jars/mod.jar").read_bytes() == before
            return result

    def test_a_removed_overload_and_a_retyped_field_refuse(self) -> None:
        result = self._patch(self.BASE.replace("foo(int a)", "foo(long a)").replace("public int bar", "public long bar"))
        self.assertEqual(result["status"], "REFUSED")
        self.assertIn("removed bar:I, foo(I)I", result["refusals"][0])
        self.assertTrue(result["unchanged"])

    def test_naming_it_allows_it(self) -> None:
        edited = self.BASE.replace("foo(int a)", "foo(long a)")
        for name in ("foo", "foo(I)I"):
            with self.subTest(name):
                self.assertTrue(self._patch(edited, allow_removed=[name])["installed"])

    def test_a_private_members_new_descriptor_passes(self) -> None:
        self.assertTrue(self._patch(self.BASE.replace("own(String a)", "own(int a)"))["installed"])


def _java_fix(finding: str, body: str, evidence: list[str]) -> str:
    with resolved_temp_dir() as root:
        _write(root / "mod_info.json", INFO % "")
        _write(root / "data/hullmods/Demo.java", body)
        findings = [{"id": finding, "file": "data/hullmods/Demo.java", "evidence": evidence}]
        apply_fix(compute_fix(root, finding, {"scan_findings": findings}))
        return (root / "data/hullmods/Demo.java").read_text(encoding="utf-8")


class JavaEditTests(unittest.TestCase):
    """A13."""

    def _balanced(self, text: str) -> None:
        blank = _blank_java_comments(text, strings=True)
        self.assertEqual(blank.count("{"), blank.count("}"), text)

    def test_a_one_line_placeholder_keeps_its_closing_brace(self) -> None:
        head = "    public float getActiveOverride(ShipAPI ship) {"
        body = ("class Demo {\n" + head + ' throw new UnsupportedOperationException("x"); }\n'
                "    public int getUsesOverride(ShipAPI ship) {\n        throw new UnsupportedOperationException(\"x\"); // generated }\n    }\n}\n")
        text = _java_fix("runtime-placeholder-unsupported-operation", body, [])
        self._balanced(text)
        self.assertIn(head + " return -1f; /* BridgeForge", text)
        self.assertIn("return -1;  // BridgeForge", text)
        self.assertNotIn("generated", text)

    def test_new_methods_go_in_the_class_that_needs_them(self) -> None:
        body = ("class Demo implements HullModEffect {\n    int a;\n}\n"
                "class Other {\n    // isSModEffectAPenalty() is not here\n}\n// closes Demo }\n")
        text = _java_fix("target-interface-method-missing", body, [])
        self._balanced(text)
        first, other = text.split("class Other")
        self.assertIn("showInRefitScreenModPickerFor", first)
        self.assertIn("public boolean isSModEffectAPenalty()", first)
        self.assertEqual(other, " {\n    // isSModEffectAPenalty() is not here\n}\n// closes Demo }\n")

    def test_the_captain_helper_goes_in_each_class_that_calls_it(self) -> None:
        call = '    void go(CombatFleetManagerAPI m) { m.spawnShipOrWing("ship", null, 0f); }\n'
        body = f"class Demo {{\n{call}}}\nclass Two {{\n{call}}}\nclass Three {{ }}\n// end }}\n"
        text = _java_fix("spawned-ship-captain-personality-risk", body, ["call:spawnShipOrWing", "line:2", "line:5"])
        self._balanced(text)
        self.assertEqual([part.count("bfSpawnCaptain() {") for part in text.split("\nclass ")], [1, 1, 0])

    def test_the_first_death_helper_goes_in_the_class_that_calls_it(self) -> None:
        body = ("class Demo {\n    void go(ShipAPI s) {\n        if (s.isHulk()) {\n            engine.spawnProjectile(s, w, id, a, 1f, v);\n        }\n    }\n}\n"
                "class Other { }\n")
        text = _java_fix("hulk-death-effect-repeats", body, [])
        self._balanced(text)
        self.assertIn("bfFirstDeath(com.fs", text.split("class Other")[0])

    def test_a_brace_in_a_comment_does_not_end_a_panel(self) -> None:
        body = ("class Demo {\n    Object p = new CustomUIPanelPlugin() {\n        // a stray } here\n        public void render(float a) { }\n    };\n}\n")
        text = _java_fix("missing-custom-ui-button-pressed-callback", body, [])
        self._balanced(text)
        self.assertLess(text.index("render("), text.index("buttonPressed("))

    def test_a_removed_call_inside_another_leaves_the_outer_one_whole(self) -> None:
        body = ('class Demo {\n    void go(StarSystemAPI system) {\n'
                '        system.addOrbitalStation(system.addPlanet(star, "Planet", "arid", 45, 300, 50, 60), 45, 300, 50, "Name", "faction");\n    }\n}\n')
        text = _java_fix("removed-api-call", body, [])
        self.assertIn('bf.legacyworld.LegacyWorld.addOrbitalStation(system, bf.legacyworld.LegacyWorld.addPlanet(system, star, "Planet", '
                      '"arid", 45, 300, 50, 60), 45, 300, 50, "Name", "faction");', text)

    def test_add_market_is_rewritten_on_an_economy_only(self) -> None:
        rewritten = {"Global.getSector().getEconomy()": "", "((EconomyAPI) thing)": "", "econ": "EconomyAPI econ = x;", "inherited": "",
                     "ECON": "static final EconomyAPI ECON = x;", "eco()": "EconomyAPI eco() { return x; }"}
        kept = {"myRegistry": "Registry myRegistry = new Registry();", "Registry": "", "this": "", "getRegistry()": "", "r": "for (Registry r : all) { }"}
        for receivers, changes in ((rewritten, 1), (kept, 0)):
            for receiver, declaration in receivers.items():
                with self.subTest(receiver):
                    source = f"class Demo {{ {declaration} void go() {{ {receiver}.addMarket(m); }} }}"
                    text, count = rewrite(source, _blank_java_comments(source, strings=True))
                    self.assertEqual(count, changes)
                    self.assertEqual(text, source.replace("addMarket(m)", "addMarket(m, true)") if changes else source)


if __name__ == "__main__":
    unittest.main()

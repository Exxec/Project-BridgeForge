"""ROADMAP-3 106.3, second review of area 3 (2026-12-28), the jar and Java half: what the first fixes let through or got wrong."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import target_impact
from bridgeforge.bytecode.jar_audit import audit_jar
from bridgeforge.bytecode.jar_patch import patch_jar_classes
from bridgeforge.bytecode.java_toolchain import assemble_classpath
from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.linkage import jar_classes
from bridgeforge.mod_files import jar_entries, jar_files
from bridgeforge.models import Finding
from bridgeforge.rebuild_jar import _comparison_status, compare_jars
from bridgeforge.scan import scan_registry
from bridgeforge.scan.scan_javatext import _blank_mod_guarded_blocks
from bridgeforge.scan.scan_libraries import _local_class_names
from bridgeforge.scan.scan_library_users import jar_users_without_source
from bridgeforge.scan.scan_sandbox import source_forbidden
from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir, stub_core
from tests.support import write_text as _write
from tests.test_rc8_bytecode_checks import build_class_file, write_jar

CONTRACT = "target-interface-method-missing"
PANEL = "missing-custom-ui-button-pressed-callback"
NEW_HIT = "public void onHit(Object p, ApplyDamageResultAPI r, CombatEngineAPI e) {}"
OLD_HIT = "public void onHit(Object p, CombatEngineAPI e) {}"
LAZY = ("org/lazywizard/lazylib/",)


def _mod(root: Path, files: dict[str, str] | None = None, **info: object) -> Path:
    _write(root / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a", **info}))
    for name, text in (files or {}).items():
        _write(root / name, text)
    return root


def _found(root: Path, ident: str) -> list[Finding]:
    return [f for f in scan_mod(root).findings if f.id == ident]


class ContractTests(unittest.TestCase):
    """Faults 1 and 9."""

    def _files(self, **sources: str) -> dict[str, list[str]]:
        with resolved_temp_dir() as root:
            _mod(root, {f"data/scripts/{name}.java": text for name, text in sources.items()})
            return {f.file.rsplit("/", 1)[-1]: f.evidence[2:] for f in _found(root, CONTRACT)}

    def test_an_abstract_class_is_excused_only_when_its_subclasses_have_the_method(self) -> None:
        for body in (OLD_HIT, ""):
            base = f"abstract class Base implements OnHitEffectPlugin {{ {body} }}"
            with self.subTest(body):
                self.assertEqual(self._files(Base=base, Sub="class Sub extends Base {}"), {"Base.java": ["subclass:Sub"]})
                self.assertEqual(self._files(Base=base, Sub=f"class Sub extends Base {{ {NEW_HIT} }}"), {})
                middle = f"abstract class Mid extends Base {{ {NEW_HIT} }}"
                self.assertEqual(self._files(Base=base, Mid=middle, Sub="class Sub extends Mid {}"), {})
        self.assertEqual(self._files(Base=f"abstract class Base implements OnHitEffectPlugin {{ {OLD_HIT} }}"), {"Base.java": []})
        self.assertEqual(self._files(Base="abstract class Base implements OnHitEffectPlugin { }"), {})

    def test_every_finding_of_an_abstract_system_script_comes_back(self) -> None:
        base = "abstract class Base implements ShipSystemStatsScript { }"
        self.assertEqual(self._files(Base=base, Sub="class Sub extends Base {}"), {"Base.java": ["subclass:Sub"]})
        self.assertEqual(self._files(Base=base), {})

    def test_an_abstract_class_does_not_excuse_a_concrete_one_beside_it(self) -> None:
        both = "abstract class A implements OnHitEffectPlugin { }\nclass B implements OnHitEffectPlugin { " + OLD_HIT + " }"
        self.assertEqual(self._files(Both=both), {"Both.java": []})

    def test_only_the_parents_own_body_supplies_a_method(self) -> None:
        child = f"class Fx extends Parent implements OnHitEffectPlugin {{ {OLD_HIT} }}"
        nested = f"class Parent {{ static class In {{ {NEW_HIT} }} void f() {{ new OnHitEffectPlugin() {{ {NEW_HIT} }}; }} }}"
        self.assertEqual(self._files(Fx=child, Parent=nested), {"Fx.java": []})
        self.assertEqual(self._files(Fx=child, Parent=f"class Parent {{ {NEW_HIT} }}"), {})


class PanelTests(unittest.TestCase):
    """Fault 2: an empty buttonPressed added to a class that inherits one stops its buttons."""

    CHILD = "public class Panel extends %s implements EveryFrameScript, CustomUIPanelPlugin { }"
    HANDLER = "public void buttonPressed(Object id) { run(); }"

    def test_an_inherited_handler_is_left_alone(self) -> None:
        own = {"data/scripts/Panel.java": self.CHILD % "PanelBase"}
        good = ({**own, "data/scripts/PanelBase.java": f"class PanelBase {{ {self.HANDLER} }}"},
                {"data/scripts/Panel.java": self.CHILD % "BaseCustomUIPanelPlugin"},
                {"data/scripts/Panel.java": "abstract class Panel implements CustomUIPanelPlugin { }"})
        for files in good:
            with self.subTest(files), resolved_temp_dir() as root:
                self.assertEqual(_found(_mod(root, files), PANEL), [])
                with self.assertRaises(FixerError):
                    compute_fix(root, PANEL)

    def test_a_parent_without_the_handler_is_fixed_and_one_not_seen_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, {"data/scripts/Panel.java": self.CHILD % "PanelBase", "data/scripts/PanelBase.java": "class PanelBase { }"})
            apply_fix(compute_fix(root, PANEL))
            self.assertIn("buttonPressed(Object buttonId)", (root / "data/scripts/Panel.java").read_text(encoding="utf-8"))
        with resolved_temp_dir() as root:
            _mod(root, {"data/scripts/Panel.java": self.CHILD % "lib.LibPanel"})
            self.assertEqual([f.evidence[1:] for f in _found(root, PANEL)], [["superclass-not-seen:LibPanel"]])
            with self.assertRaisesRegex(FixerError, "LibPanel"):
                compute_fix(root, PANEL)

    def test_the_fixer_reads_no_block_out_of_a_comment(self) -> None:
        text = '// class Old implements CustomUIPanelPlugin { }\nclass Panel implements CustomUIPanelPlugin {\n}\n'
        with resolved_temp_dir() as root:
            _mod(root, {"data/scripts/Panel.java": text})
            apply_fix(compute_fix(root, PANEL))
            after = (root / "data/scripts/Panel.java").read_text(encoding="utf-8")
        self.assertTrue(after.startswith(text.splitlines()[0] + "\n"))
        self.assertEqual(after.count("void buttonPressed"), 1)


class SandboxSourceTests(unittest.TestCase):
    """Faults 3 and 11."""

    FIELD = '"java.lang.reflect.Field"'

    def test_a_class_name_in_a_string_is_asked_of_the_script_loader(self) -> None:
        for code in (f"getScriptClassLoader().loadClass({self.FIELD});", f"Class.forName({self.FIELD}, true, Global.getSettings().getScriptClassLoader());",
                     f"static final String N = {self.FIELD}; Object o = Class.forName(N);", 'Class.forName("[Ljava.lang.reflect.Field;");',
                     f"ClassLoader l = other(); Class.forName({self.FIELD}, false, l);",
                     f"String N = {self.FIELD}; Class.forName(N, false, null); Class.forName(N);"):
            with self.subTest(code):
                self.assertEqual(source_forbidden(f"class A {{ {code} }}"), ["java.lang.reflect.Field"])

    def test_the_bootstrap_loader_may_be_asked(self) -> None:
        for code in (f"Class.forName({self.FIELD}, false, Class.class.getClassLoader());", f"Class.forName({self.FIELD}, false, null);",
                     f"ClassLoader b = Class.class.getClassLoader(); Class.forName({self.FIELD}, false, b);",
                     f"static final String N = {self.FIELD}; Object o = Class.forName(N, false, Class.class.getClassLoader());",
                     'log("java.lang.reflect"); log("java.io"); log("uses java.io.File");'):
            with self.subTest(code):
                self.assertEqual(source_forbidden(f"class A {{ {code} }}"), [])

    def test_a_field_or_an_enum_constant_is_no_class_of_a_wildcard_import(self) -> None:
        for code in ("static final int File = 3; int x = File + 1;", "private Object Bits; void f() { use(Bits); }",
                     "enum Kind { Console, Writer(2) { int f() { return 1; } }; int File; }", "void f() { switch (k) { case Console: break; } }"):
            with self.subTest(code):
                self.assertEqual(source_forbidden(f"import java.io.*;\nclass A {{ {code} }}"), [])
        for code in ("File File = null;", "File f;", "List<File> all;", "Object o = new File(p);", "File[] all;", "Object o = (File) p;",
                     "boolean b = o instanceof File;", "String s = File.separator;"):
            with self.subTest(code):
                self.assertEqual(source_forbidden(f"import java.io.*;\nclass A {{ {code} }}"), ["java.io.File"])


class GuardTests(unittest.TestCase):
    def test_more_ways_to_ask_for_another_mod(self) -> None:
        for condition, blanked in ({"isModEnabled(Ids.swp())": True, "swp": True, "off": False, 'true == isModEnabled("swp")': True,
                                    'false == isModEnabled("swp")': False, 'false != isModEnabled("swp")': True}).items():
            with self.subTest(condition):
                text = (f'boolean swp = isModEnabled("swp") ? true : false; boolean off = isModEnabled("swp") ? false : true;\nif ({condition}) {{ KEEP(); }}')
                self.assertEqual("KEEP" not in _blank_mod_guarded_blocks(text), blanked)


class AlreadyRefusedTests(unittest.TestCase):
    """Fault 4: a class that shipped with a refused name is no fault of the rebuild."""

    @staticmethod
    def _jar(*refs: str) -> bytes:
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("m/A.class", build_class_file("m/A", extra_class_refs=refs))
        return data.getvalue()

    def test_a_rebuilt_jar_is_judged_by_the_names_it_adds(self) -> None:
        old = self._jar("java/io/StringWriter")
        same = compare_jars(old, self._jar("java/io/StringWriter"))
        self.assertEqual((_comparison_status(same), same["class_changes"][0]["forbidden_sandbox_references_kept"]), ("PASS", ["java.io.StringWriter"]))
        more = compare_jars(old, self._jar("java/io/StringWriter", "java/io/File"))
        self.assertEqual((_comparison_status(more), more["forbidden_sandbox_references"]), ("REVIEW", [{"class": "m/A.class", "symbols": ["java.io.File"]}]))

    def test_patch_jar_class(self) -> None:
        import subprocess
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        body = "package m; public class A { String s = \"%s\"; Object o = new java.io.StringWriter(); %s }"
        with resolved_temp_dir() as root:
            working = _mod(root / "ws" / "working", jars=["/jars/m.jar"])
            _write(root / "old" / "A.java", body % ("one", ""))
            subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "--release", "17", "-d", str(root / "out"), str(root / "old" / "A.java")], check=True, capture_output=True)
            write_jar(working / "jars" / "m.jar", {"m/A.class": (root / "out" / "m" / "A.class").read_bytes()})
            results = []
            for more in ("", "Object f = new java.io.File(s);", "static class In { void f() throws java.io.FileNotFoundException {} }"):
                _write(root / "A.java", body % ("two", more))
                results.append(patch_jar_classes(root / "ws", "jars/m.jar", [root / "A.java"], provider_roots=[]))
        self.assertEqual([r["status"] for r in results], ["PASS", "REFUSED", "PASS"], results)
        self.assertEqual(results[0]["classes"][0]["forbidden_sandbox_references_kept"], ["java.io.StringWriter"])
        self.assertIn("java.io.File", results[1]["refusals"][0])
        self.assertNotIn("StringWriter", results[1]["refusals"][0])


class JarListTests(unittest.TestCase):
    """Fault 6: the game puts a slash between the mod folder and the entry."""

    def test_a_leading_slash_names_a_jar_of_the_mod(self) -> None:
        info = {"jars": ["/jars/m.jar", "\\jars\\m.jar", 5, "C:/Windows/x.jar"]}
        self.assertEqual(jar_entries(info)[0], "jars/m.jar")
        self.assertEqual([jar_entries(None), jar_entries({"jars": 5})], [[], []])
        with resolved_temp_dir() as root:
            write_jar(root / "jars" / "m.jar", {"data/scripts/P.class": build_class_file("data/scripts/P")})
            self.assertEqual(jar_files(root, info)[0], root / "jars" / "m.jar")
            _mod(root, {"data/scripts/P.java": "package data.scripts;\npublic class P { Runnable r = () -> { }; }"}, jars=["/jars/m.jar"])
            ids = {f.id for f in scan_mod(root).findings}
        self.assertIn("loose-script-shadowed-by-jar", ids)
        self.assertFalse(ids & {"jar-not-listed", "mod-info-jar-missing", "loose-script-janino-risk"})

    def test_no_module_joins_an_entry_by_itself(self) -> None:
        package = Path(target_impact.__file__).parent
        joined = [path.name for path in package.rglob("*.py") if path.name != "mod_files.py" and "for j in info.get(\"jars\")" in path.read_text(encoding="utf-8")]
        self.assertEqual(joined, [])


class JarAuditTests(unittest.TestCase):
    def test_the_release_gate_uses_the_games_rule(self) -> None:
        with resolved_temp_dir() as root:
            for ref, status in (("java/io/StringWriter", "MANUAL"), ("java/lang/reflect/Field", "MANUAL"), ("java/nio/file/Files", "MANUAL"),
                                ("java/nio/file/Paths", "PASS"), ("java/lang/reflect/InvocationTargetException", "PASS")):
                write_jar(root / "m.jar", {"m/A.class": build_class_file("m/A", extra_class_refs=(ref,))})
                with self.subTest(ref):
                    self.assertEqual(audit_jar(root / "m.jar", root / "m.jar")["status"], status)


class LibraryUserTests(unittest.TestCase):
    """Fault 7."""

    USES = ("org/lazywizard/lazylib/MathUtils",)

    def _users(self, root: Path, classes: dict[str, tuple[str, ...]], data: dict[str, str] | None = None, **info: object) -> list[str]:
        _mod(root, data, jars=["jars/m.jar"], **info)
        write_jar(root / "jars" / "m.jar", {f"{name}.class": build_class_file(name, extra_class_refs=refs) for name, refs in classes.items()})
        return jar_users_without_source(root, "LazyLib", "lw_lazylib", LAZY, set())

    def test_a_plugin_its_own_helper_names_is_still_started_by_the_game(self) -> None:
        classes = {"m/Plug": (*self.USES, "m/Help"), "m/Help": ("m/Plug",)}
        cases = (({"modPlugin": "m.Plug"}, None, ["m.Plug"]), ({}, {"data/hullmods/hull_mods.csv": "name,id,script\nA,a,m.Plug\n"}, ["m.Plug"]),
                 ({}, None, ["m.Plug"]))  # nothing says how it runs, so nobody knows that it does not (2027-01-01)
        for info, data, expected in cases:
            with self.subTest(info=info, data=data), resolved_temp_dir() as root:
                self.assertEqual(self._users(root, classes, data, **info), expected)

    def test_a_rule_command_is_started_by_rules_csv(self) -> None:
        classes = {"m/rulecmd/Cmd": (*self.USES, "m/Help"), "m/Help": ("m/rulecmd/Cmd",)}
        with resolved_temp_dir() as root:
            self.assertEqual(self._users(root, classes, {"data/campaign/rules.csv": "id,trigger,conditions,script\na,t,,Cmd x\n"}), ["m.rulecmd.Cmd"])

    def test_a_jar_that_brings_the_library_needs_none(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._users(root, {"m/Plug": self.USES, "org/lazywizard/lazylib/MathUtils": ()}, modPlugin="m.Plug"), [])

    def test_the_mods_own_classes_are_those_of_its_loaded_jars(self) -> None:
        with resolved_temp_dir() as root:
            self._users(root, {"m/Plug": ()})
            write_jar(root / "old" / "o.jar", {"m/Old.class": build_class_file("m/Old")})
            self.assertEqual(_local_class_names(root), {"m.Plug"})
            _mod(root, jars=[])
            self.assertEqual(_local_class_names(root), set())


class LibraryModTests(unittest.TestCase):
    def test_a_utility_mods_library_may_be_loaded_by_another_mod(self) -> None:
        for utility, severity in (("true", "medium"), (None, "info")):
            with self.subTest(utility), resolved_temp_dir() as root:
                _mod(root, jars=["jars/k.jar"], **({"utility": utility} if utility else {}))
                write_jar(root / "jars" / "k.jar", {"kotlin/io/F.class": build_class_file("kotlin/io/F", extra_class_refs=("java/io/File",))})
                found = _found(root, "sandbox-forbidden-in-unused-library")
                self.assertEqual([f.severity for f in found], [severity])
                self.assertIn("this mod never loads them", found[0].explanation)
                self.assertEqual("Another mod" in found[0].explanation, utility is not None)


class RegistryTests(unittest.TestCase):
    def test_naming_the_reference_installs_makes_a_stored_scan_stale(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.paths.state_dir", return_value=root / "state"):
            working, context = _mod(root / "ws" / "working"), {"vanilla_core": stub_core(root / "game" / "starsector-core")}
            before = scan_registry.fingerprint(working, context)
            (root / "old" / "Starsector62" / "starsector-core").mkdir(parents=True)
            _write(root / "state" / "reference-installs.json", json.dumps({"folder": str(root / "old")}))
            after = scan_registry.fingerprint(working, context)
            _write(root / "state" / "reference-installs.json", "[]")
            broken = scan_registry.fingerprint(working, context)
        self.assertEqual(scan_registry._differing(before["parts"], after["parts"]), ["references"])
        self.assertTrue(any("reference" in text for text in broken["incomplete"]))


class KeptBehaviourTests(unittest.TestCase):
    """Parts of the first fixes no test noticed when they were taken out."""

    def test_a_multi_release_copy_does_not_replace_the_class(self) -> None:
        with resolved_temp_dir() as root:
            write_jar(root / "m.jar", {"m/A.class": build_class_file("m/A"), "META-INF/versions/9/m/A.class": build_class_file("m/A", extra_class_refs=("x/New",)),
                                       "META-INF/versions/9/m/B.class": build_class_file("m/B")})
            self.assertEqual(list(jar_classes(root / "m.jar")), ["m/A"])

    def test_obf_relink_is_asked_for_a_member_inherited_from_a_game_internal(self) -> None:
        problem = {"owner": "m/Mine", "inherited_from": "com/fs/starfarer/ui/A"}
        with mock.patch.object(target_impact, "_obf_plan_ready", return_value=True):
            self.assertTrue(target_impact._obf_relink_ready(Path("m"), Path("old"), Path("new"), problem))
            self.assertFalse(target_impact._obf_relink_ready(Path("m"), Path("old"), Path("new"), {"owner": "m/Mine"}))

    def test_a_dependencys_unlisted_jar_is_not_on_the_games_classpath(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root / "m", dependencies=[{"id": "lib"}])
            _write(root / "mods" / "Lib" / "mod_info.json", '{"id":"lib","jars":[]}')
            write_jar(root / "mods" / "Lib" / "jars" / "l.jar", {"l/A.class": build_class_file("l/A")})
            paths = [[Path(p).name for p in assemble_classpath(mod, None, [root / "mods"], loaded_only=only).entries()] for only in (True, False)]
        self.assertEqual(paths, [[], ["l.jar"]])


if __name__ == "__main__":
    unittest.main()

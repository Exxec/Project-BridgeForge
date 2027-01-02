"""Repairs of the third scanner review (106.3, 2027-01-01): when a library is optional, and when it is really needed."""
from __future__ import annotations

import unittest

from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.scan.scan_library_guards import library_packages
from bridgeforge.scan.scanner import scan_mod
from bridgeforge.standing_acceptance import accepts
from tests.support import resolved_temp_dir, write_text as _write

P, L = "src/data/scripts/P.java", "src/data/scripts/L.java"
MANAGER = "Global.getSettings().getModManager()"
SHADER_LIB = "org.dark.shaders.util.ShaderLib"
ASKS = f'if ({MANAGER}.isModEnabled("shaderLib"))'
PROBE = (f'private static boolean gl; static {{ try {{ Global.getSettings().getScriptClassLoader().loadClass("{SHADER_LIB}"); gl = true; }}'
         " catch (ClassNotFoundException e) { gl = false; } }")
LIGHT = ("package data.scripts;\nimport org.dark.shaders.light.StandardLight;\n"
         "public class L { public static void add() { StandardLight l = new StandardLight(); } }\n")


def _plugin(body: str, members: str = "", imported: str = f"import {SHADER_LIB};", base: str = "BaseModPlugin") -> str:
    return (f"package data.scripts;\nimport com.fs.starfarer.api.*;\n{imported}\n"
            f"public class P extends {base} {{\n{members}\n public void onApplicationLoad() {{\n{body}\n }}\n}}\n")


def _verdict(files: dict[str, str]) -> tuple[str, str]:
    """(the finding, which kind of it) for GraphicsLib in a mod of these files."""
    with resolved_temp_dir() as root:
        _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
        for name, text in files.items():
            _write(root / name, text)
        found = [f for f in scan_mod(root).findings if "library:GraphicsLib" in (f.evidence or [])]
    if [f.id for f in found] == ["optional-library-integration"]:
        return "optional", ""
    (finding,) = found
    lines = [line.partition(":")[0] for line in finding.evidence if line != "guard:present"]
    if "probe-present-but-unguarded-use" in lines:
        return finding.id, "unguarded"
    if "unchecked-use" in lines or "guard-not-followed" in lines:
        return finding.id, "a person reads it"
    return finding.id, "guarded" if "guard:present" in finding.evidence else "no check"


UNDECLARED = "undeclared-library-dependency"
U, B = "src/data/scripts/U.java", "src/data/scripts/Base.java"
WEAPON = {"data/weapons/w.wpn": '{"id": "w", "everyFrameEffect": "data.scripts.L"}'}
STANDARD_LIGHT = "import org.dark.shaders.light.StandardLight;"
HAS = f'{MANAGER}.getModSpec("shaderLib") != null'


def _class(name: str, body: str, imported: str = STANDARD_LIGHT, head: str = "") -> str:
    return f"package data.scripts;\nimport com.fs.starfarer.api.*;\n{imported}\npublic class {name} {head} {{ {body} }}\n"


def _helper(answer: str) -> str:
    """Another class that knows, under a name that says nothing."""
    return _class("U", f"public static boolean glows() {{ {answer} }}", "")


PROBES = (f'try {{ Global.getSettings().getScriptClassLoader().loadClass("{SHADER_LIB}"); return true; }}'
          " catch (ClassNotFoundException e) { return false; }")


def _judged(files: dict[str, str]) -> tuple[bool, bool]:
    """(the owner's rule for safely checked libraries accepts it, the fixer declares the library)."""
    with resolved_temp_dir() as root:
        _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
        for name, text in files.items():
            _write(root / name, text)
        found = [f for f in scan_mod(root).findings if f.id == UNDECLARED]
        try:
            declares = bool(compute_fix(root, UNDECLARED).changes)
        except FixerError:
            declares = False
    return any(accepts(f) for f in found), declares


class WhatIsDecidedWithoutAPersonTests(unittest.TestCase):
    """The two ways a wrong answer does harm: an unchecked use accepted by rule, and a checked library made required."""

    def test_no_use_without_a_check_is_accepted(self) -> None:
        quoted = _plugin('log("shaderLib");', "", "")
        elsewhere = _plugin("", f"static boolean x() {{ return {HAS}; }}", "")
        unrelated = "void q() { try { foo(); } catch (Throwable t) {} }"
        cases = {
            "a loop over the installed mods": {P: _plugin(f'for (ModSpecAPI m : {MANAGER}.getAvailableModsCopy()) {{ if (m.getId().equals("shaderLib")) ShaderLib.init(); }}')},
            "the same in another class": {**WEAPON, P: quoted, L: _class("L", f'void advance() {{ for (ModSpecAPI m : {MANAGER}.getAvailableModsCopy()) if (m.getId().equals("shaderLib")) new StandardLight(); }}')},
            "an id of something else": {P: _plugin('if (faction.getId().equals("shaderLib")) ShaderLib.init();')},
            "its own class, by an import of the package": {**WEAPON, P: quoted, L: _class("L", "void advance() { if (ShaderLib.ready()) ShaderLib.init(); }", "import org.dark.shaders.util.*;")},
            "its own class, in full": {**WEAPON, P: quoted, L: _class("L", f"void advance() {{ if ({SHADER_LIB}.ready()) {SHADER_LIB}.init(); }}", "")},
            "a library type behind no check": {P: _plugin("new L();", f"static boolean x() {{ return {HAS}; }}", ""), L: _class("L", unrelated, head="extends StandardLight")},
            "an unrelated catch": {**WEAPON, P: elsewhere, L: _class("L", "void advance() { try { foo(); } catch (Throwable t) {} new StandardLight(); }")},
            "a checked class on an unchecked base": {**WEAPON, P: _plugin("", f"static boolean hasShaderLib = {HAS};", ""), B: _class("Base", "void advance() { new StandardLight(); }"),
                                                     L: _class("L", "void q() { if (P.hasShaderLib) log(); }", "", "extends Base")},
            "a cast": {P: _plugin(f"boolean on = {HAS}; add((StandardLight) o);", "", STANDARD_LIGHT)},
            "instanceof": {P: _plugin(f"boolean on = {HAS}; boolean x = o instanceof StandardLight;", "", STANDARD_LIGHT)},
            "a constant": {P: _plugin(f"boolean on = {HAS}; int x = DO;", "", f"import static {SHADER_LIB}.DO;")},
            "a nested heir": {P: _plugin(f"boolean on = {HAS}; new Mine();", "class Mine extends StandardLight { }", STANDARD_LIGHT)},
        }
        for name, files in cases.items():
            with self.subTest(name):
                self.assertFalse(_judged(files)[0])

    def test_no_use_that_may_be_checked_makes_the_library_required(self) -> None:
        cases = {f"{how}, {knows}": {U: _helper(answer), **files} for knows, answer in (("a probe", PROBES), ("getModSpec", f"return {HAS};")) for how, files in {
            "an if": {P: _plugin("if (U.glows()) ShaderLib.init();")},
            "a field": {P: _plugin("if (on) ShaderLib.init();", "static boolean on = U.glows();")},
            "an early return": {P: _plugin("if (!U.glows()) return; ShaderLib.init();")},
            "its own method": {P: _plugin("if (ready) light();", "boolean ready = U.glows(); void light() { ShaderLib.init(); }")},
            "a wrapper": {P: _plugin("if (U.glows()) L.add();", "", ""), L: LIGHT},
            "a weapon": {**WEAPON, L: _class("L", "void advance() { if (U.glows()) new StandardLight(); }")},
        }.items()}
        cases["an answer handed on twice"] = {**WEAPON, U: _class("U", "static boolean glows() { return V.on(); }", ""), "src/data/scripts/V.java": _class("V", f"static boolean on() {{ return {HAS}; }}", ""),
                                              L: _class("L", "void advance() { if (U.glows()) new StandardLight(); }")}
        cases["a check by id somewhere"] = {**WEAPON, P: _plugin(f'boolean on = {MANAGER}.isModEnabled("shaderLib");', "", ""), L: _class("L", "void advance() { new StandardLight(); }")}
        for name, files in cases.items():
            with self.subTest(name):
                self.assertEqual(_judged(files), (False, False))

    def test_what_needs_the_library_to_load_is_surely_unguarded(self) -> None:
        on = f"boolean on = {HAS};"
        cases = {
            "the plugin itself": {P: _plugin(on, "", STANDARD_LIGHT, "BaseModPlugin implements StandardLight")},
            "a plugin that asks as well": {P: _plugin(f"{ASKS} new StandardLight();", "", STANDARD_LIGHT, "BaseModPlugin implements StandardLight")},
            "a base": {**WEAPON, P: _plugin("", f"static {on}", ""), L: _class("L", "void q() { log(P.on); }", "", "extends Base"), B: _class("Base", "void advance() { new StandardLight(); }")},
            "a nested heir": {P: _plugin(f"{on} new Mine();", "class Mine extends StandardLight { }", STANDARD_LIGHT)},
            "a class the game starts": {**WEAPON, P: _plugin("", f"static {on}", ""), L: _class("L", "void q() { if (P.on) log(); }", head="extends StandardLight")},
            "a cast": {P: _plugin(f"{on} add((StandardLight) o);", "", STANDARD_LIGHT)},
            "instanceof": {P: _plugin(f"{on} boolean x = o instanceof StandardLight;", "", STANDARD_LIGHT)},
            "a constant": {P: _plugin(f"{on} int x = DO;", "", f"import static {SHADER_LIB}.DO;")},
        }
        self.assertEqual({name: _verdict(files)[1] for name, files in cases.items()}, dict.fromkeys(cases, "unguarded"))

    def test_a_use_in_plain_sight_is_sure_though_the_class_knows_of_the_library(self) -> None:
        knows = {**WEAPON, P: _plugin("", f"static boolean on = {HAS};", "")}
        bodies = {"a method": "void advance() { log(P.on); new StandardLight(); }", "a field": "StandardLight l = new StandardLight(); boolean x = P.on;"}
        self.assertEqual({name: _verdict({**knows, L: _class("L", body)})[1] for name, body in bodies.items()}, dict.fromkeys(bodies, "unguarded"))
        calls = {**knows, L: _class("L", "void advance() { log(P.on); Light.add(); }", ""), "src/data/scripts/Light.java": LIGHT.replace("class L ", "class Light ")}
        self.assertEqual(_verdict(calls)[1], "unguarded")

    def test_a_class_that_catches_the_missing_library_leads_nowhere(self) -> None:
        catches = _class("Q", "static void go() { try { new StandardLight(); } catch (Throwable t) {} }")
        self.assertEqual(_verdict({**WEAPON, L: _class("L", "void advance() { Q.go(); }", ""), "src/data/scripts/Q.java": catches})[1], "guarded")

    def test_a_check_inside_an_heir_comes_too_late(self) -> None:
        heir = _class("L", f"void q() {{ if ({HAS}) log(); }}", head="extends StandardLight")
        self.assertEqual(_verdict({P: _plugin("new L();", "", ""), L: heir})[1], "unguarded")
        caught = _class("L", "void q() { try { foo(); } catch (Throwable t) {} } StandardLight kept;")
        self.assertEqual(_verdict({P: _plugin(f"log({HAS}); new L();", "", ""), L: caught})[1], "a person reads it")  # no code of it runs the library

    def test_a_probe_for_a_library_known_by_its_packages_only_is_one(self) -> None:
        body = 'try { Global.getSettings().getScriptClassLoader().loadClass("ashlib.data.AshUi"); AshUi.x(); } catch (ClassNotFoundException e) {}'
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
            _write(root / P, _plugin(body, "", "import ashlib.data.AshUi;"))
            self.assertEqual([f.id for f in scan_mod(root).findings if "library:AshLib" in (f.evidence or [])], ["optional-library-integration"])

    def test_a_helper_that_knows_nothing_of_it_is_no_check(self) -> None:
        files = {**WEAPON, P: _plugin("", PROBE, ""), U: _helper("return true;"), L: _class("L", "void advance() { if (U.glows()) new StandardLight(); }")}
        self.assertEqual(_judged(files), (False, True))

    def test_every_use_behind_a_check_is_accepted(self) -> None:
        loop = 'for (ModSpecAPI m : mods) { if (!"shaderLib".equals(m.getId())) continue; ShaderLib.init(); }'
        for body in (f"if ({HAS}) ShaderLib.init();", f'if (null == {MANAGER}.getModSpec("shaderLib")) return; ShaderLib.init();',
                     f'ModSpecAPI s = {MANAGER}.getModSpec("shaderLib"); if (s != null) ShaderLib.init();',
                     f"List<ModSpecAPI> mods = {MANAGER}.getEnabledModsCopy(); {loop}"):
            with self.subTest(body):
                self.assertEqual(_judged({P: _plugin(body)}), (True, False))


class WhatIsTheLibrarysTests(unittest.TestCase):
    def test_a_library_known_by_its_packages_only_is_judged_too(self) -> None:
        for library, asks, imported, use in (("AshLib", "ashlib", "ashlib.data.AshUi", "AshUi.x();"), ("MagicLib", "MagicLib", "data.scripts.util.MagicRender", "MagicRender.x();"),
                                             ("CMUtils", "cmutils", "cmu.CMUtils", "CMUtils.x();")):
            with self.subTest(library), resolved_temp_dir() as root:
                _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
                _write(root / P, _plugin(f'boolean on = {MANAGER}.isModEnabled("{asks}"); {use}', "", f"import {imported};"))
                evidence = [f.evidence for f in scan_mod(root).findings if f.id == UNDECLARED]
                self.assertIn(f"probe-present-but-unguarded-use:{P}", evidence[0])

    def test_a_package_of_the_mods_own_with_the_librarys_word_in_it_is_not_the_library(self) -> None:
        hook = (f'package data.scripts.exerelin;\nimport exerelin.campaign.SectorManager;\npublic class NexHook {{ public static void init() {{'
                f' if ({MANAGER}.isModEnabled("nexerelin")) SectorManager.x(); }} }}\n')
        plugin = _plugin(f'boolean on = {MANAGER}.isModEnabled("nexerelin"); data.scripts.exerelin.NexHook.init(); if (on) SectorManager.y();', "",
                         "import exerelin.campaign.SectorManager;")
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
            _write(root / P, plugin)
            _write(root / "src/data/scripts/exerelin/NexHook.java", hook)
            self.assertEqual([f.id for f in scan_mod(root).findings if "library:Nexerelin" in (f.evidence or [])], ["optional-library-integration"])

    def test_the_mods_own_class_is_not_what_an_import_of_a_package_brings(self) -> None:
        files = {P: _plugin(f"{ASKS} ShaderLib.init(); Helper.go();", "", "import org.dark.shaders.util.*;"), "src/data/scripts/Helper.java": _class("Helper", "static void go() { }", "")}
        self.assertEqual(_verdict(files), ("optional", ""))

    def test_a_class_of_the_game_is_not_what_an_import_of_a_package_brings(self) -> None:
        self.assertEqual(_verdict({P: _plugin(f"Misc.x(); {ASKS} ShaderLib.init();", "")}), ("optional", ""))

    def test_kotlin_is_no_sign_of_a_probe_for_lazylib(self) -> None:
        self.assertEqual(library_packages("LazyLib"), ("org.lazywizard.lazylib.",))

    def test_a_name_with_two_values_says_nothing(self) -> None:
        body = "try { Global.getSettings().getScriptClassLoader().loadClass(NAME); ShaderLib.init(); } catch (ClassNotFoundException e) { }"
        two = f'static final String NAME = "com.other.X"; static class Z {{ static final String NAME = "{SHADER_LIB}"; }}'
        self.assertNotEqual(_verdict({P: _plugin(body, two)})[0], "optional")


class WhoLeadsToTheLibraryTests(unittest.TestCase):
    def test_a_wrapper_only_checked_code_calls_leaves_the_library_optional(self) -> None:
        checked = _verdict({P: _plugin("if (gl) L.add();", PROBE, ""), L: LIGHT})
        unchecked = _verdict({P: _plugin("L.add();", "", ""), "src/data/scripts/Q.java": _plugin("if (gl) q();", PROBE, "").replace("class P extends BaseModPlugin", "class Q"), L: LIGHT})
        self.assertEqual((checked, unchecked), (("optional", ""), (UNDECLARED, "unguarded")))

    def test_a_wrapper_the_game_starts_itself_is_unguarded(self) -> None:
        files = {P: _plugin("", PROBE, ""), L: LIGHT.replace("class L", "class L implements EveryFrameWeaponEffectPlugin").replace("static void add", "void advance"),
                 "data/weapons/w.wpn": '{"id": "w", "everyFrameEffect": "data.scripts.L"}'}
        self.assertEqual(_verdict(files), (UNDECLARED, "unguarded"))

    def test_a_wrapper_nobody_is_seen_to_call_goes_to_a_person(self) -> None:
        self.assertEqual(_verdict({P: _plugin("", PROBE, ""), L: LIGHT}), (UNDECLARED, "a person reads it"))


class OtherChecksTests(unittest.TestCase):
    def test_a_check_of_another_form_is_seen(self) -> None:
        loop = f'for (ModSpecAPI m : {MANAGER}.getEnabledModsCopy()) {{ if (m.getId().equals("shaderLib")) {{ ShaderLib.init(); }} }}'
        cases = {
            "catch of the missing class": "try { ShaderLib.init(); } catch (NoClassDefFoundError e) {}",
            "catch of everything": "try { ShaderLib.init(); } catch (Throwable e) {}",
            "getModSpec": f'if ({MANAGER}.getModSpec("shaderLib") != null) ShaderLib.init();',
            "a loop over the enabled mods": loop,
        }
        self.assertEqual({name: _verdict({P: _plugin(body)}) for name, body in cases.items()}, dict.fromkeys(cases, (UNDECLARED, "guarded")))

    def test_a_probe_of_a_named_constant_is_a_probe(self) -> None:
        body = "try { Global.getSettings().getScriptClassLoader().loadClass(NAME); ShaderLib.init(); } catch (ClassNotFoundException e) {}"
        self.assertEqual(_verdict({P: _plugin(body, f'static final String NAME = "{SHADER_LIB}";')}), ("optional", ""))

    def test_an_if_about_something_else_is_no_check(self) -> None:
        effect = ("package data.scripts;\nimport org.dark.shaders.light.StandardLight;\n"
                  "public class L implements EveryFrameWeaponEffectPlugin { public void advance(boolean ready) { %s } }\n")
        named = {P: _plugin("", PROBE, ""), "data/weapons/w.wpn": '{"id": "w", "everyFrameEffect": "data.scripts.L"}'}
        plain = _verdict({**named, L: effect % "if (ready) startShaderLib(new StandardLight());"})
        own_class = _verdict({**named, L: effect.replace("light.StandardLight", "util.ShaderLib") % "if (ShaderLib.ready()) ShaderLib.init();"})
        flag = _verdict({**named, L: effect % "if (P.hasShaderLib) new StandardLight();"})
        self.assertEqual((plain, own_class), ((UNDECLARED, "unguarded"),) * 2)
        self.assertEqual(flag, ("optional", ""))

    def test_a_mod_that_stops_without_the_library_requires_it_after_a_log_line_too(self) -> None:
        for body in (f'if (!{MANAGER}.isModEnabled("shaderLib")) {{ log.warn("{{;"); throw new RuntimeException("need"); }} ShaderLib.init();',
                     f'if (!{MANAGER}.isModEnabled("shaderLib")) {{ log.warn("x"); throw new RuntimeException("need"); }} ShaderLib.init();',
                     f'boolean has = {MANAGER}.isModEnabled("shaderLib"); if (!has) {{ log.warn("x"); throw new RuntimeException("need"); }} ShaderLib.init();'):
            with self.subTest(body), resolved_temp_dir() as root:
                _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
                _write(root / P, _plugin(body))
                evidence = [f.evidence for f in scan_mod(root).findings if f.id == UNDECLARED]
                self.assertIn("required:throws-without", evidence[0])


class HowTheLibraryIsNamedTests(unittest.TestCase):
    ON = f'boolean on = {MANAGER}.isModEnabled("shaderLib"); '

    def test_an_unchecked_call_is_seen_however_the_class_is_named(self) -> None:
        cases = {
            "in full": _plugin(f"{self.ON}{SHADER_LIB}.init();", "", ""),
            "static import": _plugin(f"{self.ON}init();", "", f"import static {SHADER_LIB}.init;"),
            "a plugin base in full": _plugin("ShaderLib.init();", PROBE, base="com.fs.starfarer.api.BaseModPlugin"),
        }
        self.assertEqual({name: _verdict({P: text}) for name, text in cases.items()}, dict.fromkeys(cases, (UNDECLARED, "unguarded")))

    def test_an_import_of_a_whole_package_goes_to_a_person(self) -> None:
        cases = {"types": ("ShaderLib.init();", "import org.dark.shaders.util.*;"), "statics": ("init();", f"import static {SHADER_LIB}.*;")}
        seen = {name: _verdict({P: _plugin(self.ON + body, "", imported)}) for name, (body, imported) in cases.items()}
        self.assertEqual(seen, dict.fromkeys(cases, (UNDECLARED, "a person reads it")))

    def test_checked_calls_of_every_naming_stay_optional(self) -> None:
        cases = {
            "in full": _plugin(f"{ASKS} {SHADER_LIB}.init();", "", ""),
            "static import": _plugin(f"{ASKS} init();", "", f"import static {SHADER_LIB}.init;"),
            "whole package": _plugin(f"{ASKS} ShaderLib.init();", "", "import org.dark.shaders.util.*;"),
        }
        self.assertEqual({name: _verdict({P: text}) for name, text in cases.items()}, dict.fromkeys(cases, ("optional", "")))


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, review area 3 (2026-12-28): code checks that looked too narrowly, one good case beside each fault."""
from __future__ import annotations

import json
import re
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.models import Finding
from bridgeforge.probe.probe_missions import mission_fleet_refs
from bridgeforge.scan.scan_javatext import _blank_java_comments, _blank_mod_guarded_blocks
from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_jar_linkage import _compile

_COMBAT = "com.fs.starfarer.api.combat"
_ENABLED = 'Global.getSettings().getModManager().isModEnabled("nex")'


def _scan(root: Path, files: dict[str, str], jar: Path | None = None, core: dict[str, str] | None = None, **info: object) -> list[Finding]:
    """The findings of a mod made of `files`, with the classes under `jar` in jars/m.jar and a core of data files."""
    mod = root / "mod"
    _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "m", "version": "1", "gameVersion": "0.98.5a", "jars": ["jars/m.jar"] if jar else [], **info}))
    for name, text in files.items():
        _write(mod / name, text)
    for name, text in (core or {}).items():
        _write(root / "core" / name, text)
    if jar:
        (mod / "jars").mkdir(exist_ok=True)
        with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as archive:
            for path in jar.rglob("*.class"):
                if not path.relative_to(jar).as_posix().startswith(("com/fs/", "org/")):
                    archive.write(path, path.relative_to(jar).as_posix())
    return scan_mod(mod, vanilla_core=root / "core" if core else None).findings


def _of(findings: list[Finding], finding_id: str) -> list[Finding]:
    return [f for f in findings if f.id == finding_id]


class GuardedBlockTests(unittest.TestCase):
    """D7: only a block that needs the other mod is blanked."""

    def test_a_block_is_blanked_only_when_it_needs_the_other_mod(self) -> None:
        needs = (_ENABLED, f"{_ENABLED} == true", f"{_ENABLED} != false", f"a && {_ENABLED}", f"({_ENABLED})", "has", "this.has", "!without",
                 f"!(!{_ENABLED} || a)", f"{_ENABLED} || has", f"{_ENABLED} && (a || b)")
        runs_without = (f"!{_ENABLED}", f"{_ENABLED} == false", f"a || {_ENABLED}", f"!({_ENABLED} && a)", "!has", "has == false", "without",
                        "both", f"other({_ENABLED})", "(a) && (b)")
        for condition in needs + runs_without:
            with self.subTest(condition):
                text = (f"boolean has = {_ENABLED}; boolean without = !{_ENABLED};\nvoid a() {{ boolean both = {_ENABLED}; }}\n"
                        f"void b() {{ boolean both = !{_ENABLED}; if ({condition}) {{ x(\"KEEP {{\"); }} after(); }}")
                blanked = _blank_mod_guarded_blocks(text)
                self.assertEqual("KEEP" not in blanked, condition in needs)
                self.assertIn("after();", blanked)
                self.assertEqual(len(blanked), len(text))

    def test_the_probe_checks_variants_a_mission_uses_without_the_other_mod(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data" / "missions" / "m1" / "MissionDefinition.java",
                   f'if (!{_ENABLED}) {{ api.addToFleet(FleetSide.PLAYER, "own_ship", FleetMemberType.SHIP, true); }}\n'
                   f'if ({_ENABLED}) {{ api.addToFleet(FleetSide.PLAYER, "nex_ship", FleetMemberType.SHIP, true); }}')
            self.assertEqual(mission_fleet_refs(root)["ship"], ["own_ship"])

    def test_the_probe_checks_a_mission_that_is_only_in_a_jar(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        api = "package com.fs.starfarer.api.mission; public interface MissionDefinitionAPI { void addToFleet(String side, String member); boolean isModEnabled(String id); }"
        mission = ("package data.missions.%s; public class MissionDefinition { void go(com.fs.starfarer.api.mission.MissionDefinitionAPI api) {"
                   " api.addToFleet(null, \"%s\"); %s } }")
        with resolved_temp_dir() as root:
            built = _compile(javac, root / "build", {"com/fs/starfarer/api/mission/MissionDefinitionAPI.java": api, **{
                f"data/missions/{name}/MissionDefinition.java": mission % (name, member, more) for name, member, more in (
                    ("one", "one_ship", 'api.addToFleet(null, "one_wing");'), ("asks", "nex_ship", 'if (api.isModEnabled("nex")) return;'), ("off", "off_ship", ""))}})
            _scan(root, {"data/missions/mission_list.csv": "mission\none\nasks\n#off\n"}, jar=built)
            refs = mission_fleet_refs(root / "mod")
            self.assertEqual(refs, {"ship": ["one_ship"], "wing": ["one_wing"]})
            found = _of(_scan(root, {}, jar=built, core={"data/variants/x.variant": "{}"}), "mission-variant-not-defined")
        self.assertEqual({f.evidence[0]: (f.severity, "mission-not-listed" in f.evidence) for f in found},
                         {"SHIP:one_ship": ("high", False), "FIGHTER_WING:one_wing": ("high", False), "SHIP:nex_ship": ("high", False),
                          "SHIP:off_ship": ("low", True)})


class JavaTextTests(unittest.TestCase):
    def test_a_text_block_is_one_literal(self) -> None:
        text = 'String s = """\n  // kept "q" {\n  """; // gone\nint a;'
        self.assertIn('// kept "q" {', _blank_java_comments(text))
        self.assertNotIn("gone", _blank_java_comments(text))
        self.assertEqual(_blank_java_comments(text, strings=True).split(), ["String", "s", "=", '"""', '""";', "int", "a;"])
        self.assertEqual(_blank_java_comments('a = ""; // gone').strip(), 'a = "";')

    def test_an_arrow_in_a_string_is_not_a_lambda(self) -> None:
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {"data/scripts/A.java": 'class A { String s = "(a) -> b"; }', "data/scripts/B.java": "class B { Runnable r = () -> go(); }"}),
                        "loose-script-janino-risk")
        self.assertEqual([f.file for f in found], ["data/scripts/B.java"])


class LookupGuardTests(unittest.TestCase):
    """D15: a null check counts for the variable it is on."""

    def _states(self, body: str) -> list[str]:
        with resolved_temp_dir() as root:
            return [f.classification for f in _of(_scan(root, {"data/scripts/A.java": "class A {" + body + "}"}), "hard-coded-campaign-system-reference")]

    def test_a_check_in_another_method_does_not_guard(self) -> None:
        use = 'StarSystemAPI system = s.getStarSystem("Corvus"); '
        for modifier in ("public ", ""):
            with self.subTest(modifier):
                self.assertEqual(self._states(modifier + "void a(SectorAPI s) {" + use + "system.x(); } " + modifier
                                              + "void b(StarSystemAPI system) { if (system == null) return; }"), ["REVIEW"])
                self.assertEqual(self._states(modifier + "void a(SectorAPI s) {" + use + "if (system == null) return; system.x(); }"), ["SAFE"])

    def test_a_fields_check_counts_anywhere_and_an_inline_check_where_it_is_asked(self) -> None:
        self.assertEqual(self._states('StarSystemAPI system; public void a() { system = s.getStarSystem("Corvus"); } public void b() { if (system != null) go(); }'), ["SAFE"])
        self.assertEqual(self._states('public boolean has() { return s.getStarSystem("Corvus") != null; } public void b() { if (has()) s.getStarSystem("Corvus").x(); }'), ["SAFE", "SAFE"])

    def test_one_methods_checked_lookup_does_not_clear_anothers(self) -> None:
        self.assertEqual(self._states('public void a() { StarSystemAPI y = s.getStarSystem("Corvus"); if (y != null) y.x(); } '
                                      'public void b() { s.getStarSystem("Corvus").x(); }'), ["SAFE", "REVIEW"])

    def test_a_commented_out_creation_defines_nothing(self) -> None:
        for made, expected in (("s.createStarSystem(\"Own\");", "SAFE"), ("// s.createStarSystem(\"Own\");\n", "REVIEW")):
            with self.subTest(made):
                self.assertEqual(self._states("public void a() { " + made + ' s.getStarSystem("Own").x(); }'), [expected])


class InterfaceContractTests(unittest.TestCase):
    """D11: every interface in the list, and only methods that are there."""

    HEAD = f"import {_COMBAT}.*;\n"
    OLD_HIT = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, CombatEngineAPI e) {}"
    NEW_HIT = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, ApplyDamageResultAPI r, CombatEngineAPI e) {}"

    def _files(self, sources: dict[str, str], finding_id: str = "target-interface-method-missing") -> list[str]:
        with resolved_temp_dir() as root:
            return [str(f.file) for f in _of(_scan(root, {f"data/scripts/{n}.java": self.HEAD + t for n, t in sources.items()}), finding_id)]

    def test_a_second_interface_and_a_commented_method(self) -> None:
        self.assertEqual(self._files({"A": f"class A implements EveryFrameWeaponEffectPlugin, OnHitEffectPlugin {{ {self.OLD_HIT} }}",
                                      "B": f"class B implements OnHitEffectPlugin {{ {self.OLD_HIT} // {self.NEW_HIT}\n }}",
                                      "C": f"class C implements EveryFrameWeaponEffectPlugin, OnHitEffectPlugin {{ {self.NEW_HIT} }}",
                                      "D": f"// class D implements OnHitEffectPlugin\nclass D {{ {self.OLD_HIT} }}"}),
                         ["data/scripts/A.java", "data/scripts/B.java"])

    def test_an_abstract_class_or_a_parent_with_the_method_is_quiet(self) -> None:
        self.assertEqual(self._files({"A": "abstract class A implements Other, OnHitEffectPlugin { }", "P": f"class P {{ {self.NEW_HIT} }}",
                                      "Q": "class Q extends P implements Other, OnHitEffectPlugin { }", "R": "class R extends Gone implements Other, OnHitEffectPlugin { }"}),
                         ["data/scripts/R.java"])

    def test_the_dialog_and_panel_interfaces_too(self) -> None:
        self.assertEqual(self._files({"A": "class A implements Other, CustomDialogDelegate { public void createCustomDialog(CustomPanelAPI panel) {} }"},
                                     "legacy-custom-dialog-delegate-signature"), ["data/scripts/A.java"])
        self.assertEqual(self._files({"A": "class A implements Other, CustomUIPanelPlugin { // void buttonPressed(Object o) {}\n }",
                                      "B": "class B implements Other, CustomUIPanelPlugin { public void buttonPressed(Object o) {} }"},
                                     "missing-custom-ui-button-pressed-callback"), ["data/scripts/A.java"])


GAME = {f"{_COMBAT.replace('.', '/')}/BaseHullMod.java": f"package {_COMBAT}; public class BaseHullMod {{ public void advanceInCombat(ShipAPI s, float a) {{}} }}",
        f"{_COMBAT.replace('.', '/')}/ShipAPI.java": f"package {_COMBAT}; public interface ShipAPI {{}}",
        f"{_COMBAT.replace('.', '/')}/EveryFrameWeaponEffectPlugin.java": f"package {_COMBAT}; public interface EveryFrameWeaponEffectPlugin {{}}"}
SHARED = {
    "data/Base.java": f"package data; import {_COMBAT}.*; public abstract class Base extends BaseHullMod {{}}",
    "data/Timed.java": f"package data; import {_COMBAT}.*; public class Timed extends Base {{ private float timer; public void advanceInCombat(ShipAPI s, float a) {{ timer += a; }} }}",
    "data/Fx.java": f"package data; import {_COMBAT}.*; public abstract class Fx implements EveryFrameWeaponEffectPlugin {{}}",
    "data/Glow.java": f"package data; import {_COMBAT}.*; public class Glow extends Fx {{ static ShipAPI ship, other; static ShipAPI own(ShipAPI a, int b) {{ return a; }} }}",
    "data/Free.java": f"package data; import {_COMBAT}.*; public class Free extends Thread {{ static ShipAPI ship; private float timer; public void run() {{ timer += 1; }} }}",
}


class SharedStateTests(unittest.TestCase):
    """D14: state shared between ships, under the mod's own base classes."""

    def _check(self, findings: list[Finding], where: str) -> None:
        self.assertEqual([(f.file, f.evidence) for f in _of(findings, "hullmod-instance-state")], [(where.format("Timed"), ["field:timer"])])
        self.assertEqual([(f.file, f.evidence) for f in _of(findings, "weapon-effect-static-combat-state")],
                         [(where.format("Glow"), ["static:other:ShipAPI", "static:ship:ShipAPI"])])

    def test_loose_scripts(self) -> None:
        with resolved_temp_dir() as root:
            self._check(_scan(root, SHARED), "data/{}.java")

    def test_jar_classes(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            self._check(_scan(root, {}, jar=_compile(javac, root / "build", {**GAME, **SHARED})), "jars/m.jar!data/{}.class")

    def test_a_fleet_dereference_under_an_own_base_class(self) -> None:
        body = "{ public void advanceInCampaign(FleetMemberAPI member, float a) { member.getFleetData().getFleet().getCargo(); } }"
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {"data/Base.java": SHARED["data/Base.java"], "data/A.java": f"package data; class A extends Base {body}",
                                     "data/B.java": f"package data; class B extends Unknown {body}"}), "hullmod-fleet-dereference-unguarded")
        self.assertEqual([f.file for f in found], ["data/A.java"])

    def test_two_sources_of_one_name_count_only_for_what_both_are(self) -> None:
        with resolved_temp_dir() as root:
            found = _scan(root, {**{k: v for k, v in SHARED.items() if k == "data/Timed.java"}, "data/Base.java": SHARED["data/Base.java"],
                                 "data/other/Base.java": "package data.other; class Base {}"})
        self.assertEqual(_of(found, "hullmod-instance-state"), [])


class MarketConditionTests(unittest.TestCase):
    """D16: the call the id reaches decides, not another call in the class."""

    MARKET = {"com/fs/starfarer/api/campaign/econ/MarketAPI.java": "package com.fs.starfarer.api.campaign.econ; public interface MarketAPI {\n"
              "  String addCondition(String c); void addIndustry(String c); boolean hasIndustry(String c); }"}
    SOURCES = {name: f"package data; import com.fs.starfarer.api.campaign.econ.MarketAPI; public class {name} {{ void g(MarketAPI m) {{ {body} }} }}" for name, body in {
        "Partly": 'm.addIndustry("spaceport"); m.addCondition("military_base");', "Port": 'm.addCondition("spaceport"); m.addCondition("ice");',
        "Asks": 'if (!m.hasIndustry("spaceport")) m.addCondition("ice");', "Ported": 'm.addIndustry("spaceport"); if (m.hasIndustry("military_base")) m.addCondition("ice");'}.items()}
    EXPECTED = {"Partly": "military_base", "Port": "spaceport"}

    def test_loose_scripts_and_jar_classes(self) -> None:
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {f"data/{n}.java": t for n, t in self.SOURCES.items()}), "legacy-market-condition")
        self.assertEqual([f.evidence for f in found], [[f"data/{n}.java: {i}" for n, i in self.EXPECTED.items()]])
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            jar = _compile(javac, root / "build", {**self.MARKET, **{f"data/{n}.java": t for n, t in self.SOURCES.items()}})
            found = _of(_scan(root, {}, jar=jar), "legacy-market-condition")
        self.assertEqual([f.evidence for f in found], [[f"jars/m.jar!data/{n}.class: {i}" for n, i in self.EXPECTED.items()]])


class CommentedRowTests(unittest.TestCase):
    """D17: RC8-47, a row whose raw text starts with `#` is not there."""

    def test_a_commented_row_is_lost_and_a_quoted_one_is_not(self) -> None:
        rel = "data/hullmods/hull_mods.csv"
        core = {rel: 'name,id\nHeavy Armor,heavyarmor\nLight,light\n#Old,oldmod\n"#Odd",odd\n'}
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {rel: 'name,id\n#Heavy Armor,heavyarmor\nLight,light\n"#Odd",odd\n'}, core=core, replace=[rel]), "replace-drops-rc8-entries")
        self.assertEqual([f.evidence for f in found], [[f"replace:{rel}", "lost:1", "id:heavyarmor"]])

    def test_a_commented_industry_row_overrides_nothing(self) -> None:
        rel = "data/campaign/industries.csv"
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {rel: "name,id,plugin\n#Pop,population,my.Pop\nPort,spaceport,my.Port\n"},
                              core={rel: "name,id,plugin\nPop,population,g.Pop\nPort,spaceport,g.Port\n"}), "industry-plugin-override")
        self.assertEqual([f.evidence[0] for f in found], ["industry:spaceport"])


class LibraryUserTests(unittest.TestCase):
    """D10: a jar class that ships without source is judged by its bytecode."""

    STUBS = {"org/lazywizard/lazylib/MathUtils.java": "package org.lazywizard.lazylib; public class MathUtils { public static void go() {} }",
             "com/fs/starfarer/api/Mods.java": "package com.fs.starfarer.api; public class Mods { public static boolean isModEnabled(String id) { return false; } }"}
    GUARDED = ("package data; import com.fs.starfarer.api.Mods; import org.lazywizard.lazylib.MathUtils;\n"
               'public class Safe { void a() { if (Mods.isModEnabled("lw_lazylib")) { MathUtils.go(); Helper.go(); } } }')
    HELPER = "package data; public class Helper { static void go() { org.lazywizard.lazylib.MathUtils.go(); } }"
    PLUGIN = "package data; public class Plugin { public void onApplicationLoad() { org.lazywizard.lazylib.MathUtils.go(); } }"

    def _judge(self, plugin: str | None, data: dict[str, str] | None = None) -> list[Finding]:
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            jar = _compile(javac, root / "build", {**self.STUBS, "data/Safe.java": self.GUARDED, "data/Helper.java": self.HELPER,
                                                   **({"data/Plugin.java": plugin} if plugin else {})})
            found = _scan(root, {"jars/src/data/Safe.java": self.GUARDED, **(data or {})}, jar=jar)
        return [f for f in found if f.id in {"optional-library-integration", "undeclared-library-dependency"}]

    def test_an_unguarded_class_without_source_takes_the_safe_verdict_away(self) -> None:
        found = self._judge(self.PLUGIN)
        self.assertEqual([f.id for f in found], ["undeclared-library-dependency"])
        self.assertIn("jar-class-without-source:data.Plugin", found[0].evidence)
        self.assertNotIn("jar-class-without-source:data.Helper", found[0].evidence)  # only the guarded class leads to it
        self.assertIn("guard:present", found[0].evidence)  # so `fix` leaves the decision to a person

    def test_a_jar_class_without_source_is_named_beside_sources_a_caller_checks_for(self) -> None:
        sources = {"jars/src/data/Safe.java": self.GUARDED, "jars/src/data/Helper.java": self.HELPER}
        self.assertIn("unchecked-use:data.Plugin", self._judge(self.PLUGIN, sources)[0].evidence)
        self.assertNotIn("unchecked-use", str(self._judge(None, sources)[0].evidence))

    def test_a_flag_of_the_mods_own_named_after_the_library_is_a_guard(self) -> None:
        # D-Mod Services asks `DMSUtil.LUNALIB_ENABLED` where it calls LunaLib (2027-01-01).
        flag, use = " class Flags { static boolean %s; }", self.PLUGIN.replace("{ org.", "{ if (Flags.%s) org.")
        for name, finding in (("LAZYLIB_ENABLED", "optional-library-integration"), ("SOMETHING", "undeclared-library-dependency")):
            with self.subTest(name):
                self.assertEqual([f.id for f in self._judge(use % name + flag % name)], [finding])
        named = self.PLUGIN.replace("{ org.", "{ if (Flags.SOMETHING) drawWithLazyLib(); } void drawWithLazyLib() { org.")  # a name, but no answer
        self.assertEqual([f.id for f in self._judge(named + flag % "SOMETHING")], ["undeclared-library-dependency"])

    def test_a_class_of_the_librarys_own_type_is_the_librarys_unless_the_game_is_told_of_it(self) -> None:
        plugin = "package data.scripts.rulecmd; public class Plugin extends Base { } class Base extends org.lazywizard.lazylib.MathUtils { }"
        named = {"nothing": {}, "a table": {"data/hullmods/hull_mods.csv": "name,id,script\nA,a,data.scripts.rulecmd.Plugin\n"},
                 "a rule": {"data/campaign/rules.csv": "id,trigger,conditions,script\na,t,,Plugin x\n"}}
        for how, data in named.items():
            with self.subTest(how):
                self.assertEqual([f.id for f in self._judge(plugin, data)], ["undeclared-library-dependency" if data else "optional-library-integration"])

    def test_guarded_classes_and_what_only_they_reach_stay_optional(self) -> None:
        self.assertEqual([f.id for f in self._judge(None)], ["optional-library-integration"])


class SmallFaultTests(unittest.TestCase):
    def test_a_static_import_is_seen_without_a_jdk(self) -> None:
        from bridgeforge.bytecode.java_ast import AstUnavailable
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id": "m", "name": "m", "version": "1", "gameVersion": "0.98.5a"}')
            _write(root / "data" / "A.java", "import static org.lazywizard.lazylib.MathUtils.clamp;\nclass A {}")
            with mock.patch("bridgeforge.scan.scan_sources.analyze_sources", side_effect=AstUnavailable("no JDK")):
                self.assertEqual(scan_mod(root).imports, ["org.lazywizard.lazylib.MathUtils.clamp"])

    def test_the_corvus_mode_finding_says_which_scripts_the_game_compiles(self) -> None:
        text = "import exerelin.campaign.SectorManager;\nclass A { boolean b = SectorManager.getCorvusMode(); }"
        with resolved_temp_dir() as root:
            found = _of(_scan(root, {"data/scripts/A.java": text}), "nexerelin-corvus-mode-import")
        self.assertEqual(len(found), 1)
        self.assertNotRegex(found[0].explanation, re.compile("every loose script"))
        self.assertIn("RC8-67", found[0].explanation)


if __name__ == "__main__":
    unittest.main()

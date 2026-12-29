"""rc8-signature-changed (ROADMAP 41; Ironclads, javap 2026-10-04): old-form calls with an exact RC8 equivalent."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.support import javac_path, stub_core
from bridgeforge.fixers import apply_fix, compute_fix
from bridgeforge.scan.scanner import scan_mod

OLD = ('class G {\n  void g() {\n'
       '    Global.getSector().getEconomy().addMarket(market);\n'
       '    Misc.addNebulaFromPNG("a.png", 0, 0, hyper, "terrain", "deep", 4, 4, Terrain.HYPERSPACE);\n'
       '    system.addTerrain("nebula", new TileParams("  x, y  ", 6, 6, "terrain", "nebula", 4, 4));\n'
       '    this.market.addCondition("event, bounty", true, this);\n'
       '    m.addCondition("x"); m.addCondition("y", data); econ.addMarket(m, true); // addMarket(m)\n'
       '  }\n}\n')


class SignatureRewriteTests(unittest.TestCase):
    def test_check_flags_each_old_form_and_the_fixer_writes_rc8s(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            path = mod / "data" / "scripts" / "G.java"
            path.write_text(OLD, encoding="utf-8")
            calls = sorted(f.evidence[1] for f in scan_mod(mod).findings if f.id == "rc8-signature-changed")
            apply_fix(compute_fix(mod, "rc8-signature-changed"))
            text = path.read_text(encoding="utf-8")
            after = [f for f in scan_mod(mod).findings if f.id == "rc8-signature-changed"]
        self.assertEqual(calls, ["call:TileParams", "call:addCondition", "call:addMarket", "call:addNebulaFromPNG"])
        self.assertIn("addMarket(market, true);", text)
        self.assertIn("Terrain.HYPERSPACE, null);", text)
        self.assertIn('"nebula", 4, 4, null));', text)  # a comma inside the tile string is not an argument
        self.assertIn('addCondition("event, bounty", this);', text)  # comma in the id string kept
        self.assertIn('m.addCondition("y", data); econ.addMarket(m, true); // addMarket(m)', text)  # RC8 forms kept
        self.assertEqual(after, [])

    def test_a_rewritten_nebula_call_into_a_star_system_passes_a_null_age(self) -> None:
        # 104.10: RC10's 10-argument form calls system.setAge(age) for a StarSystemAPI location. Null is the age RC10's
        # StarSystem constructor gives every system and getAge() falls back from (javap of RC10 StarSystem, 2026-12-19; the
        # evidence is at signature_rewrites._NEBULA_AGE). StarAge.AVERAGE would invent an age, and would need an import.
        from bridgeforge.signature_rewrites import NOTES, rewrite

        source = 'void g(StarSystemAPI system) { Misc.addNebulaFromPNG("a.png", 0, 0, system, "terrain", "neb", 4, 4, Terrain.NEBULA); }'
        text, count = rewrite(source, source)
        self.assertEqual((text, count), (source.replace("Terrain.NEBULA)", "Terrain.NEBULA, null)"), 1))
        self.assertIn("passed as null", NOTES["addNebulaFromPNG"])

    def test_rc8s_own_nine_argument_nebula_overload_is_not_flagged(self) -> None:
        # Templars 0.9.9e (2026-10-13): addNebulaFromPNG(..., 4, 4, StarAge.YOUNG); RC8 has this overload (javap of Misc).
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "scripts" / "G.java").write_text(
                'class G { void g() { Misc.addNebulaFromPNG("a.png", 0, 0, system, "terrain", "neb", 4, 4, StarAge.YOUNG); } }\n', encoding="utf-8")
            found = [f for f in scan_mod(mod).findings if f.id == "rc8-signature-changed"]
        self.assertEqual(found, [])

    def test_a_staraged_typed_variable_is_rc8s_own_overload_and_is_left_alone(self) -> None:
        # 104.8: Tyrador TSC_Anomaly.java:98 declares `StarAge TSC_constellation_Age` and passes it ninth; the old text guard
        # let it through and `, null` did not compile ("StarAge cannot be converted to String"). RC10 still has the
        # 9-argument (String,float,float,LocationAPI,String,String,int,int,StarAge) form (javap of RC10 Misc, 2026-12-19).
        source = ('class T { void t(StarSystemAPI system, String terrainId) {\n'
                  '        StarAge TSC_constellation_Age = StarAge.ANY;\n'
                  '        if (x) {\n            TSC_constellation_Age = StarAge.YOUNG;\n        }\n'
                  '        SectorEntityToken nebula = Misc.addNebulaFromPNG("data/campaign/terrain/neb.png",\n'
                  '         0, 0, system, "terrain", "nebula_amber",\n'
                  '         4, 4, TSC_constellation_Age // number of cells in texture  \n'
                  '        );\n'
                  '        Misc.addNebulaFromPNG("a.png", 0, 0, system, "terrain", "neb", 4, 4, "nebula");\n'
                  '        Misc.addNebulaFromPNG("a.png", 0, 0, system, "terrain", "neb", 4, 4, terrainId);\n'
                  '        Misc.addNebulaFromPNG("a.png", 0, 0, system, "terrain", "neb", 4, 4, unknownAge);\n'
                  '} }\n')
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            path = mod / "data" / "scripts" / "T.java"
            path.write_text(source, encoding="utf-8")
            lines = sorted(int(f.evidence[0].split(":")[1]) for f in scan_mod(mod).findings if f.id == "rc8-signature-changed")
            apply_fix(compute_fix(mod, "rc8-signature-changed"))
            text = path.read_text(encoding="utf-8")
        self.assertEqual(lines, [10, 11])  # the String literal and the String-declared variable; not the StarAge, not the unknown
        self.assertIn("4, 4, TSC_constellation_Age // number of cells in texture  \n        );", text)
        self.assertIn('4, 4, "nebula", null);', text)
        self.assertIn("4, 4, terrainId, null);", text)
        self.assertIn("4, 4, unknownAge);", text)


TARGET_OLD = ('class D {\n  void d(ShipAPI ship, PersonAPI person) {\n'
              '    ShipAIConfig config = new ShipAIConfig();\n'
              '    com.fs.starfarer.api.combat.ShipAIConfig other = new com.fs.starfarer.api.combat.ShipAIConfig( );\n'
              '    boolean ignored = ship.isBeingIgnored();\n'
              '    float pay = Misc.getOfficerSalary(person);\n'
              '    float merc = Misc.getOfficerSalary(person, true);\n'
              '    float kept = Misc.getOfficerSalary(person, true, false, false); // new ShipAIConfig()\n'
              '    String face = OfficerManagerEvent.pickPortraitPreferNonDuplicate(faction, gender);\n'
              '  }\n}\n')

_API = "com/fs/starfarer/api/"
_PERSON = "Lcom/fs/starfarer/api/characters/PersonAPI;"
_PORTRAIT = f"(L{_API}campaign/FactionAPI;L{_API}characters/FullName$Gender;)Ljava/lang/String;"
_OFFICERS = _API + "impl/campaign/events/OfficerManagerEvent"


def _core(new_api: bool) -> dict:
    """A core index for `linkage.core_index`: RC8's members (javap 2025-04-18 jars) or 0.98.5a-RC3's (javap 2026-11-15)."""
    from bridgeforge.linkage import ClassInfo

    if new_api:
        ai = {("<init>", f"({'L' + _API}combat/ShipAPI;)V")}
        ship = {("isBeingIgnored", "(Z)Z")}
        misc = {("getOfficerSalary", f"({_PERSON}Z)F"), ("getOfficerSalary", f"({_PERSON}ZZZ)F")}
        officers = {("pickPortraitPreferNonDuplicate", _PORTRAIT.replace(";)", ";Ljava/util/Random;)"))}
    else:
        ai = {("<init>", "()V")}
        ship = {("isBeingIgnored", "()Z")}
        misc = {("getOfficerSalary", f"({_PERSON})F"), ("getOfficerSalary", f"({_PERSON}Z)F")}
        officers = {("pickPortraitPreferNonDuplicate", _PORTRAIT)}
    return {_OFFICERS: ClassInfo(_OFFICERS, "java/lang/Object", [], methods=officers),
_API + "combat/ShipAIConfig": ClassInfo(_API + "combat/ShipAIConfig", "java/lang/Object", [], methods=ai),
            _API + "combat/ShipAPI": ClassInfo(_API + "combat/ShipAPI", "java/lang/Object", [], methods=ship),
            _API + "util/Misc": ClassInfo(_API + "util/Misc", "java/lang/Object", [], methods=misc)}


class TargetGatedRewriteTests(unittest.TestCase):
    """0.98.5a-RC3 (2026-11-15): calls whose old form the newer target dropped. Gated on the target's own API jar,
    because the new forms do not compile on RC8."""

    def _run(self, new_api: bool | None) -> tuple[list[str], str, list]:
        from unittest import mock

        with tempfile.TemporaryDirectory() as directory:
            mod, core = Path(directory) / "mod", Path(directory) / "core"
            (mod / "data" / "scripts").mkdir(parents=True)
            stub_core(core)
            (mod / "mod_info.json").write_text('{"id": "fx", "gameVersion": "0.98a-RC8"}', encoding="utf-8")
            path = mod / "data" / "scripts" / "D.java"
            path.write_text(TARGET_OLD, encoding="utf-8")
            vanilla = None if new_api is None else core
            with mock.patch("bridgeforge.linkage.core_index", return_value=_core(bool(new_api))):
                calls = sorted(f.evidence[1] for f in scan_mod(mod, vanilla_core=vanilla).findings if f.id == "rc8-signature-changed")
                if calls:
                    apply_fix(compute_fix(mod, "rc8-signature-changed", {"vanilla_core": vanilla}))
                after = [f for f in scan_mod(mod, vanilla_core=vanilla).findings if f.id == "rc8-signature-changed"]
            return calls, path.read_text(encoding="utf-8"), after

    def test_newer_target_flags_and_rewrites_each_dropped_form(self) -> None:
        calls, text, after = self._run(new_api=True)
        self.assertEqual(calls, ["call:ShipAIConfig", "call:ShipAIConfig", "call:getOfficerSalary", "call:getOfficerSalary",
                                 "call:isBeingIgnored", "call:pickPortraitPreferNonDuplicate"])
        self.assertIn("face = OfficerManagerEvent.pickPortraitPreferNonDuplicate(faction, gender, null);", text)  # item 91
        self.assertIn("config = new ShipAIConfig(null);", text)
        self.assertIn("other = new com.fs.starfarer.api.combat.ShipAIConfig(null);", text)
        self.assertIn("ignored = ship.isBeingIgnored(false);", text)
        self.assertIn("pay = Misc.getOfficerSalary(person, Misc.isMercenary(person), false, false);", text)
        self.assertIn("merc = Misc.getOfficerSalary(person, true, false, false);", text)
        self.assertIn("kept = Misc.getOfficerSalary(person, true, false, false); // new ShipAIConfig()", text)
        self.assertEqual(after, [])

    def test_rc8_target_leaves_the_old_forms_alone(self) -> None:
        calls, text, _ = self._run(new_api=False)
        self.assertEqual(calls, [])
        self.assertEqual(text, TARGET_OLD)

    def test_no_target_core_means_no_gated_rule(self) -> None:
        calls, text, _ = self._run(new_api=None)
        self.assertEqual(calls, [])
        self.assertEqual(text, TARGET_OLD)

    def test_a_core_with_both_ship_ai_config_constructors_keeps_that_gate_closed(self) -> None:
        """ROADMAP-3 93.25: 0.98.5a-RC7 restored the public ShipAIConfig() beside ShipAIConfig(ShipAPI) (`api-diff` RC3 -> RC7,
        2026-11-17), so `new ShipAIConfig()` is left alone there, while a call RC7 still lacks is rewritten."""
        from unittest import mock

        from bridgeforge.linkage import ClassInfo
        from bridgeforge.signature_rewrites import suspects

        core = _core(True)
        name = _API + "combat/ShipAIConfig"
        core[name] = ClassInfo(name, "java/lang/Object", [], methods={("<init>", "()V"), ("<init>", f"(L{_API}combat/ShipAPI;)V")})
        text = "class E { Object a() { return new ShipAIConfig(); } boolean b(ShipAPI s) { return s.isBeingIgnored(); } }"
        with mock.patch("bridgeforge.linkage.core_index", return_value=core):
            rules = [rule for _line, rule, _start, _end in suspects(text, Path("core"))]
        self.assertEqual(rules, ["isBeingIgnored"])

    def test_a_computed_officer_argument_is_not_duplicated(self) -> None:
        from unittest import mock

        from bridgeforge.signature_rewrites import suspects

        text = "class E { float f() { return Misc.getOfficerSalary(fleet.getCommander()); } }"
        with mock.patch("bridgeforge.linkage.core_index", return_value=_core(True)):
            self.assertEqual(suspects(text, Path("core")), [])


if __name__ == "__main__":
    unittest.main()


class ReplaceDropsRc8EntriesTests(unittest.TestCase):
    def test_a_replaced_csv_missing_rc8_rows_is_flagged(self) -> None:
        # Ironclads (2026-10-05) replaced hull_mods.csv with a 0.7 copy lacking 92 of RC8's hull mods.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            core, mod = root / "core", root / "mod"
            (core / "data" / "hullmods").mkdir(parents=True)
            (core / "data" / "hullmods" / "hull_mods.csv").write_text("name,id\nA,automated\nB,heavyarmor\n", encoding="utf-8")
            (mod / "data" / "hullmods").mkdir(parents=True)
            (mod / "data" / "hullmods" / "hull_mods.csv").write_text("name,id\nB,heavyarmor\nC,fx_own\n", encoding="utf-8")
            (mod / "mod_info.json").write_text('{"id": "fx", "replace": ["data/hullmods/hull_mods.csv"]}', encoding="utf-8")
            found = [f.evidence for f in scan_mod(mod, vanilla_core=core).findings if f.id == "replace-drops-rc8-entries"]
        self.assertEqual(found, [["replace:data/hullmods/hull_mods.csv", "lost:1", "id:automated"]])


class RetiredVanillaClassTests(unittest.TestCase):
    def test_a_class_only_an_older_vanilla_shipped_is_flagged(self) -> None:
        # Ironclads' jar bundled 0.7.2's SystemBountyEvent, which RC8 no longer ships (2026-10-05).
        import zipfile

        from bridgeforge.scan import scanner

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            core = base / "Starsector" / "starsector-core"
            old = base / "Starsector7.2" / "starsector-core"
            core.mkdir(parents=True)
            old.mkdir(parents=True)
            api = "com/fs/starfarer/api/impl/campaign/"
            with zipfile.ZipFile(core / "starfarer.api.jar", "w") as z:
                z.writestr(api + "CoreScript.class", b"")
            with zipfile.ZipFile(old / "starfarer.api.jar", "w") as z:
                z.writestr(api + "CoreScript.class", b"")
                z.writestr(api + "events/SystemBountyEvent.class", b"")
            mod = base / "mod"
            (mod / "jars").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as z:
                z.writestr(api + "events/SystemBountyEvent.class", b"")
                z.writestr(api + "CoreScript.class", b"")  # still in RC8: another check's business
                z.writestr(api + "rulecmd/payFee.class", b"")  # a mod's own class in vanilla's package
            scanner._OLD_VANILLA_CLASSES.clear()
            found = [f.evidence for f in scan_mod(mod, vanilla_core=core).findings if f.id == "retired-vanilla-class-copy"]
            scanner._OLD_VANILLA_CLASSES.clear()
        self.assertEqual(found, [["class:com.fs.starfarer.api.impl.campaign.events.SystemBountyEvent"]])


class InheritedInterfaceMethodTests(unittest.TestCase):
    def test_extending_rc8s_base_class_supplies_the_method(self) -> None:
        # Grytpype & Moriarty (2026-10-05): "extends BaseHullMod implements HullModEffect" was flagged.
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "hullmods").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "hullmods" / "A.java").write_text(
                "package data.hullmods;\npublic class A extends BaseHullMod implements HullModEffect { }\n", encoding="utf-8")
            (mod / "data" / "hullmods" / "B.java").write_text(
                "package data.hullmods;\npublic class B implements HullModEffect { }\n", encoding="utf-8")
            files = sorted({f.file for f in scan_mod(mod).findings if f.id == "target-interface-method-missing"})
        self.assertEqual(files, ["data/hullmods/B.java"])


class EntityLookupCaseTests(unittest.TestCase):
    def test_a_lookup_differing_only_in_case_from_its_creation_is_safe(self) -> None:
        # Aivon Republic (2026-10-05): addPlanet("Atempause", ...) then getEntityById("atempause"); RC8-20.
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "scripts" / "Gen.java").write_text(
                'class Gen { void g(StarSystemAPI system, PlanetAPI star) {\n'
                '  PlanetAPI a = system.addPlanet("Atempause", star, "Atempause", "terran", 30, 90, 3500, 180f);\n'
                '  station.setCircularOrbit(system.getEntityById("atempause"), 45, 200, 15);\n} }\n', encoding="utf-8")
            found = [f.classification for f in scan_mod(mod).findings if f.id == "hard-coded-campaign-entity-reference"]
        self.assertEqual(found, ["SAFE"])


class VariantSubfolderTests(unittest.TestCase):
    def test_a_mission_variant_in_a_subfolder_resolves(self) -> None:
        # Sanguinary Autonomist Defectors (2026-10-05): data/variants/mothership/*.variant.
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "variants" / "mothership").mkdir(parents=True)
            (mod / "data" / "missions" / "m").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "variants" / "mothership" / "fx_big_Standard.variant").write_text(
                '{"variantId": "fx_big_Standard", "hullId": "fx_big"}', encoding="utf-8")
            (mod / "data" / "missions" / "m" / "MissionDefinition.java").write_text(
                'class M { void d(MissionDefinitionAPI api) { api.addToFleet(FleetSide.PLAYER, "fx_big_Standard", FleetMemberType.SHIP, true); } }',
                encoding="utf-8")
            found = [f for f in scan_mod(mod).findings if f.id == "mission-local-fleet-reference-missing"]
        self.assertEqual(found, [])


class NeverCalledGeneratorTests(unittest.TestCase):
    def test_a_generator_nothing_references_is_safe(self) -> None:
        # Galaxy Tigers' test/Testo (2026-10-05): a system generator no class calls cannot duplicate a system.
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts" / "world").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "scripts" / "world" / "Testo.java").write_text(
                'package data.scripts.world;\npublic class Testo { public void generate(SectorAPI sector) {\n'
                '  StarSystemAPI system = sector.createStarSystem("Test");\n} }\n', encoding="utf-8")
            found = [(f.classification, f.evidence) for f in scan_mod(mod).findings if f.id == "system-generation-unguarded"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "SAFE")
        self.assertIn("never called", found[0][1][0])


class GenerationGuardPatternTests(unittest.TestCase):
    # ROADMAP 51 (2026-10-05): SLPC's persistent-data flag and Artefact's qualified generator call.
    def _scan(self, plugin: str) -> list:
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "scripts" / "world").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            (mod / "data" / "scripts" / "world" / "Gen.java").write_text(
                'package data.scripts.world;\npublic class Gen { public void generate(SectorAPI sector) {\n'
                '  StarSystemAPI system = sector.createStarSystem("Uclora");\n} }\n', encoding="utf-8")
            (mod / "data" / "scripts" / "Plugin.java").write_text(plugin, encoding="utf-8")
            return [(f.classification, f.evidence[0]) for f in scan_mod(mod).findings if f.id == "system-generation-unguarded"]

    def test_a_persistent_data_flag_in_onGameLoad_guards_generation(self) -> None:
        found = self._scan('public class Plugin extends BaseModPlugin { public void onGameLoad(boolean n) {\n'
                           '  if (!Global.getSector().getPersistentData().containsKey("mark")) {\n'
                           '    Global.getSector().getPersistentData().put("mark", true); new Gen().generate(Global.getSector()); } } }\n')
        self.assertEqual(found, [])

    def test_a_qualified_generator_call_is_traced(self) -> None:
        found = self._scan('public class Plugin extends BaseModPlugin { public void onNewGame() {\n'
                           '  new data.scripts.world.Gen().generate(Global.getSector()); } }\n')
        self.assertEqual(found, [("SAFE", "data/scripts/world/Gen.java:3: Uclora (called from onNewGame)")])


class BundledSourceStaleTests(unittest.TestCase):
    def test_source_whose_class_header_or_presence_differs_from_the_jar(self) -> None:
        # ROADMAP 47 (2026-10-05): Grytpype's src said "implements HullModEffect", the jar's class extends BaseHullMod.
        import subprocess

        javac = javac_path()
        jdk = Path(r"C:\Users\exxec\Documents\Project BridgeForge\In operation\_rig\jdk-25.0.4.1+1\bin")
        if (jdk / "javac.exe").is_file():
            javac = str(jdk / "javac.exe")
        if not javac:
            self.skipTest("no javac")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = root / "build" / "data"
            build.mkdir(parents=True)
            (build / "Base.java").write_text("package data;\npublic class Base { }\n", encoding="utf-8")
            (build / "Mod.java").write_text("package data;\npublic class Mod extends Base { public void go() {} }\n", encoding="utf-8")
            subprocess.run([javac, "-encoding", "UTF-8", "-d", str(root / "classes"), str(build / "Base.java"), str(build / "Mod.java")], check=True)
            mod = root / "mod"
            (mod / "jars").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as z:
                for name in ("Base", "Mod"):
                    z.write(root / "classes" / "data" / f"{name}.class", f"data/{name}.class")
            (mod / "src" / "data").mkdir(parents=True)
            (mod / "src" / "data" / "Mod.java").write_text("package data;\npublic class Mod { public void go() {} }\n", encoding="utf-8")
            (mod / "src" / "data" / "Ghost.java").write_text("package data;\npublic class Ghost { }\n", encoding="utf-8")
            found = [f.evidence for f in scan_mod(mod).findings if f.id == "bundled-source-stale"]
        self.assertEqual(found[0][:2], ["differ:1", "source-only:1"])
        self.assertIn("extends Object in source, Base in jar", found[0][2])

    def _stale(self, sources: dict[str, str], shipped: dict[str, str]) -> list[list[str]]:
        """The finding's evidence for a mod whose jar is compiled from `sources` and whose src/ holds `shipped`."""
        import subprocess

        javac = javac_path()
        if not javac:
            self.skipTest("no javac")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder, files in (("build", sources), ("mod/src/data", shipped)):
                (root / folder).mkdir(parents=True)
                for name, text in files.items():
                    (root / folder / f"{name}.java").write_text(text, encoding="utf-8")
            subprocess.run([javac, "-encoding", "UTF-8", "-d", str(root / "classes"), *map(str, sorted((root / "build").glob("*.java")))], check=True)
            (root / "mod" / "jars").mkdir()
            (root / "mod" / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            with zipfile.ZipFile(root / "mod" / "jars" / "m.jar", "w") as z:
                for compiled in sorted((root / "classes" / "data").glob("*.class")):
                    z.write(compiled, f"data/{compiled.name}")
            return [f.evidence for f in scan_mod(root / "mod").findings if f.id == "bundled-source-stale"]

    def test_a_bridge_method_the_compiler_adds_is_not_a_difference(self) -> None:
        # 104.29 (2026-12-25): javac writes a bridge in a public class for each public method it inherits from a
        # package-private one, so a freshly built jar was called stale against its own source.
        sources = {"Base": "package data;\nabstract class Base { public void pay() {} }\n",
                   "Mod": "package data;\npublic class Mod extends Base { public void go() {} }\n"}
        self.assertEqual(self._stale(sources, sources), [])

    def test_a_real_method_only_the_jar_has_is_still_reported(self) -> None:
        built = {"Base": "package data;\nabstract class Base { public void pay() {} }\n",
                 "Mod": "package data;\npublic class Mod extends Base { public void go() {} public void extra() {} }\n"}
        shipped = {**built, "Mod": "package data;\npublic class Mod extends Base { public void go() {} }\n"}
        self.assertIn("methods only in jar: extra", self._stale(built, shipped)[0][2])

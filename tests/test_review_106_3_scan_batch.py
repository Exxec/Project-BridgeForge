"""The scanner files reviewed on 2026-12-31 (ROADMAP-3 106.3): one test for each fault found."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.probe.probe_missions import mission_fleet_refs
from bridgeforge.scan import scan_content, scan_jars, scan_sandbox
from bridgeforge.scan.scan_library_guards import library_calls_outside_guard
from bridgeforge.scan.scan_library_users import LIBRARY_PROBE_MARKERS
from bridgeforge.scan.scanner import scan_mod
from tests.scan_reference_fixture import HULLS, MOD, MODS, facts, findings, hull, info, make_core, variant, write_all
from tests.support import javac_path, resolved_temp_dir, write_text as _write
from tests.test_scan_sandbox import _compile

MARKERS = LIBRARY_PROBE_MARKERS["GraphicsLib"]
PROBE = ('try { Global.getSettings().getScriptClassLoader().loadClass("org.dark.shaders.util.ShaderLib"); %s = true; }\n'
         "catch (ClassNotFoundException ex) { %s = false; }\n")
CALL = "ShaderLib.init();"
MISSING_CLASS = "data-class-reference-missing"
STUB_CLASS = b"\xca\xfe\xba\xbe\x00\x00\x00\x34\x00\x01"
CONTRACT = "target-interface-method-missing"
OLD_HIT = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, CombatEngineAPI e) {}"
NEW_HIT = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, ApplyDamageResultAPI r, CombatEngineAPI e) {}"


def _plugin(body: str, more: str = "", flag: str = "hasGraphicsLib") -> str:
    return ("package p;\nimport org.dark.shaders.util.ShaderLib;\npublic class MyPlugin extends BaseModPlugin {\n"
            f"static boolean {flag} = false;\n{more}\npublic void onApplicationLoad() {{\n{body}\n}}\n}}\n")


def _exposed(body: str, more: str = "") -> bool:
    text = _plugin(body, more)
    return bool(library_calls_outside_guard(text, "GraphicsLib", "shaderLib", MARKERS))


class LibraryGuardTests(unittest.TestCase):
    def test_every_way_a_mod_keeps_a_call_for_when_the_library_is_there(self) -> None:
        enabled = 'Global.getSettings().getModManager().isModEnabled("shaderLib")'
        for body in (f"if (hasGraphicsLib) {CALL}", f"if (hasGraphicsLib) {{ {CALL} }}", f"if (x != null && hasGraphicsLib) {{ {CALL} }}",
                     f"if (!hasGraphicsLib) return;\n{CALL}", f"if (!hasGraphicsLib) {{ log(); return; }}\n{CALL}",
                     f"if (x || !hasGraphicsLib) return;\n{CALL}", f"if (hasGraphicsLib == false) return;\n{CALL}",
                     f"if (!hasGraphicsLib) {{ log(); }} else {{ {CALL} }}", f"if (!hasGraphicsLib) log(); else {CALL}",
                     f"if (x) {{ log(); }} else if (hasGraphicsLib) {{ {CALL} }}", f"if ({enabled}) {{ {CALL} }}", f"if (!{enabled}) return;\n{CALL}",
                     f"boolean shiny = {enabled};\nif (shiny) {{ {CALL} }}", PROBE % ("seen", "seen") + f"if (seen) {CALL}",
                     f"try {{ {CALL} }} catch (NoClassDefFoundError e) {{ }}", f"try {{ {CALL} }} catch (RuntimeException e) {{ }} catch (Throwable e) {{ }}",
                     f'try {{ Class.forName("org.dark.shaders.util.ShaderLib"); {CALL} }} catch (Exception e) {{ }}'):
            with self.subTest(body):
                self.assertFalse(_exposed(body))
        self.assertFalse(_exposed(PROBE % ("found", "found") + f"first = found; second = first;\nif (second && ShaderLib.ready()) {{ {CALL} }}"))
        method = f"boolean shaders() {{ return {enabled}; }}"
        self.assertFalse(_exposed(f"if (shaders()) {{ {CALL} }}", method))
        probing = 'boolean shaders() { try { Class.forName("org.dark.shaders.util.ShaderLib"); return true; } catch (Exception e) { return false; } }'
        self.assertFalse(_exposed(f"if (shaders()) {{ {CALL} }}", probing))

    def test_one_expression_that_asks_first(self) -> None:
        for body, exposed in (("if (!hasGraphicsLib || ShaderLib.ready()) go();", False), ("if (hasGraphicsLib && ShaderLib.ready()) go();", False),
                              ("x = hasGraphicsLib ? ShaderLib.a() : null;", False), ("if (hasGraphicsLib || ShaderLib.ready()) go();", True),
                              ("if (!hasGraphicsLib && ShaderLib.ready()) go();", True), ("if (ShaderLib.ready() && hasGraphicsLib) go();", True),
                              ("if (ShaderLib.ready()) { go(); }", True), ("if (hasGraphicsLib && ShaderLib.ready()) { go(); }", False)):
            with self.subTest(body):
                self.assertEqual(_exposed(body), exposed)

    def test_what_only_looks_like_a_guard(self) -> None:
        for body in (CALL, f"try {{ {CALL} }} catch (RuntimeException e) {{ }}", f"synchronized (this) {{ {CALL} }}",
                     f"if (!hasGraphicsLib) {{ {CALL} }}", f"if (!hasGraphicsLib) {CALL}", f"if (hasGraphicsLib) {{ log(); }}\n{CALL}",
                     f"if (hasGraphicsLib) {{ log(); }} else {{ {CALL} }}", f"if (!hasGraphicsLib) log();\n{CALL}",
                     f"if (x || hasGraphicsLib) {{ {CALL} }}", f"if (x && !hasGraphicsLib) return;\n{CALL}",
                     f"{{ if (!hasGraphicsLib) return; }}\n{CALL}", f"if (x) {{ {CALL} }}", "ShaderLib.init(" + "x);"):
            with self.subTest(body):
                self.assertTrue(_exposed(body))


class ClassReferenceTests(unittest.TestCase):
    def _missing(self, root: Path, files: dict[str, str]) -> list[tuple]:
        return [(f.severity, f.evidence) for f in findings(root, (MISSING_CLASS,), files)]

    def test_a_beam_effect_and_an_explosion_effect_are_classes_too(self) -> None:
        with resolved_temp_dir() as root:
            for file, text, field in (("data/weapons/tm_gun.wpn", '{"id":"tm_gun","beamEffect":"org.me.No"}', "beamEffect"),
                                      ("data/weapons/proj/tm.proj", '{"id":"tm","behaviorSpec":{"onExplosionEffect":"org.me.No"}}', "onExplosionEffect")):
                with self.subTest(field):
                    self.assertEqual(self._missing(root, {file: text}), [("critical", [f"field:{field}", "class:org.me.No"])])

    def test_every_class_of_a_loose_script_the_game_finds_by_name(self) -> None:
        script = {"data/hullmods/Foo.java": "package data.hullmods;\nclass Helper { }\npublic class Foo { public static class Bar { class Deep { } } class Next { } }\n"}
        with resolved_temp_dir() as root:
            for name, missing in (("Foo", False), ("Foo$Bar", False), ("Foo$Bar$Deep", False), ("Foo$Next", False), ("Foo$Gone", True), ("Helper", True)):  # each in Foo.java
                with self.subTest(name):
                    row = {"data/hullmods/hull_mods.csv": MODS + f"Mod,tm_mod,data.hullmods.{name},\n"}
                    self.assertEqual(bool(self._missing(root, {**script, **row})), missing)

    def test_windows_opens_a_loose_script_whatever_the_case_of_its_name(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._missing(root, {"data/hullmods/foo.java": "package data.hullmods;\npublic class Foo { }\n",
                                                  "data/hullmods/hull_mods.csv": MODS + "Mod,tm_mod,data.hullmods.Foo,\n"}), [])

    def test_a_second_class_of_a_librarys_or_a_rule_commands_file_is_not_found(self) -> None:
        both = "package %s;\nclass Helper {}\npublic class Foo {}\n"
        rules = "id,trigger,conditions,script,text,options,notes\nr1,X,,%s,,,\n"
        with resolved_temp_dir() as root:
            for name, count in (("Foo", 0), ("Helper", 1)):
                with self.subTest(name):
                    row = {"data/hullmods/hull_mods.csv": MODS + f"Mod,tm_mod,data.hullmods.{name},\n"}
                    self.assertEqual(len(findings(root, (MISSING_CLASS,), row, library={"data/hullmods/Foo.java": both % "data.hullmods"})), count)
                    command = {"data/config/settings.json": '{"ruleCommandPackages":["data.scripts.rulecmd"]}', "data/campaign/rules.csv": rules % name,
                               "data/scripts/rulecmd/Foo.java": both % "data.scripts.rulecmd"}
                    self.assertEqual(len(findings(root, ("rule-command-not-provided",), command)), count)

    def test_a_class_two_files_declare_is_the_one_in_the_file_of_its_name(self) -> None:
        source = "package data.hullmods;\npublic class %s {}\n"
        row = {"data/hullmods/hull_mods.csv": MODS + "Mod,tm_mod,data.hullmods.Buff,\n"}
        with resolved_temp_dir() as root:
            for other in ("Able", "Small"):  # read before and after Buff.java
                self.assertEqual(self._missing(root, {**row, "data/hullmods/Buff.java": source % "Buff", f"data/hullmods/{other}.java": source % "Buff"}), [])

    def test_a_second_weapon_file_with_the_same_id_is_never_used(self) -> None:
        weapon = '{"id":"tm_gun","specClass":"beam","fireSoundOne":"nope","beamEffect":"org.me.No"}'
        ids = (MISSING_CLASS, "weapon-fire-sound-undefined")
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ids, {"data/weapons/a.wpn": '{"id":"tm_gun"}', "data/weapons/b.wpn": weapon}), [])
            self.assertEqual(len(findings(root, ids, {"data/weapons/a.wpn": weapon, "data/weapons/b.wpn": '{"id":"tm_gun"}'})), 2)


def _backslash(jar: Path) -> None:
    jar.write_bytes(jar.read_bytes().replace(b"m/H.class", b"m\\H.class"))


class JarTests(unittest.TestCase):
    def _scan(self, root: Path, name: str, damage=None) -> list:
        _write(root / name / "mod_info.json", '{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10","jars":["m.jar"]}')
        _write(root / name / "data" / "hullmods" / "hull_mods.csv", MODS + "Mod,tm_mod,m.H,\n")
        jar = root / name / "m.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("m/H.class", STUB_CLASS)
        if damage:
            damage(jar)
        return [(f.id, f.classification, f.evidence) for f in scan_mod(root / name).findings if f.id in (MISSING_CLASS, "jar-entry-backslash", "jar-scan-limit", "unreadable-jar")]

    def test_a_jar_over_the_limits_still_names_its_classes(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(scan_jars, "MAX_JAR_ENTRIES", 0):
            self.assertEqual([ident for ident, _how, _evidence in self._scan(root, "big")], ["jar-scan-limit"])

    def test_a_jar_that_cannot_be_opened_proves_no_class_missing(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._scan(root, "broken", lambda jar: jar.write_bytes(b"not a zip")),
                             [("unreadable-jar", "REVIEW", []), (MISSING_CLASS, "UNKNOWN", ["field:script", "class:m.H", "jar-not-opened:m.jar"])])
            self.assertEqual(self._scan(root, "whole"), [])

    def test_a_backslash_in_an_entry_name_hides_the_class_from_java(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual([(ident, evidence) for ident, _how, evidence in self._scan(root, "windows", _backslash)],
                             [("jar-entry-backslash", ["m\\H.class"]), (MISSING_CLASS, ["field:script", "class:m.H"])])
            with mock.patch.object(scan_jars, "MAX_JAR_ENTRIES", 0):
                self.assertEqual([ident for ident, _how, _evidence in self._scan(root, "over", _backslash)], ["jar-scan-limit", MISSING_CLASS])

    def test_a_broken_jar_the_game_does_not_load_excuses_nothing(self) -> None:
        def spare(jar: Path) -> None:
            jar.write_bytes(b"not a zip")
            (jar.parent / "mod_info.json").write_text('{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10","jars":[]}', encoding="utf-8")

        with resolved_temp_dir() as root:
            self.assertEqual([how for ident, how, _evidence in self._scan(root, "spare", spare) if ident == MISSING_CLASS], ["MANUAL"])

    def test_a_librarys_jar_is_read_as_java_reads_it(self) -> None:
        def broken(jar: Path) -> None:
            jar.write_bytes(b"not a zip")

        row = {"data/hullmods/hull_mods.csv": MODS + "Mod,tm_mod,m.H,\n"}
        library = {"mod_info.json": '{"id":"lib","name":"L","version":"1","gameVersion":"0.98.5a-RC10","jars":["l.jar"]}'}
        for name, damage, expected in (("whole", None, []), ("windows", _backslash, [("MANUAL", ["field:script", "class:m.H"])]),
                                       ("broken", broken, [("UNKNOWN", ["field:script", "class:m.H", "jar-not-opened:Lib/l.jar"])])):
            with self.subTest(name), resolved_temp_dir() as root:
                mod = write_all(root / "tm", {**MOD, **row, "mod_info.json": info("tm", "lib")})
                jar = write_all(root / "mods" / "Lib", library) / "l.jar"
                with zipfile.ZipFile(jar, "w") as archive:
                    archive.writestr("m/H.class", STUB_CLASS)
                if damage:
                    damage(jar)
                found = scan_mod(mod, vanilla_core=make_core(root / "core"), provider_roots=[root / "mods"]).findings
                self.assertEqual([(f.classification, f.evidence) for f in found if f.id == MISSING_CLASS], expected)


class HullTests(unittest.TestCase):
    def test_a_phase_system_of_the_mod_asks_images_of_the_games_hulls(self) -> None:
        system = {"data/shipsystems/mine.system": '{"id":"mine","phaseHighlight":"_hl","phaseDiffuse":"_glow2"}'}
        need = "hull-phase-sprite-missing"
        ghost = {"data/hulls/ship_data.csv": HULLS + "Ghost,ghost,,PHASE,phasecloak,,\n", "data/hulls/ghost.ship": hull("ghost", spriteName="graphics/ghost.png"),
                 **{f"graphics/ghost{end}.png": "x" for end in ("", "_glow1", "_glow2")}}
        with resolved_temp_dir() as root:
            self.assertEqual(facts(findings(root, (need,), system, library=ghost)),
                             [(need, "critical", "data/shipsystems/mine.system", ["hull:ghost", "path:graphics/ghost_hl.png"])])
            self.assertEqual(findings(root, (need,), {**system, "graphics/ghost_hl.png": "x"}, library=ghost), [])
            self.assertEqual(findings(root, (need,), library=ghost), [])

    def test_a_mod_of_ship_systems_alone_is_asked_too(self) -> None:
        ghost = {"data/hulls/ship_data.csv": HULLS + "Ghost,ghost,,PHASE,phasecloak,,\n", "data/hulls/ghost.ship": hull("ghost", spriteName="graphics/ghost.png"),
                 **{f"graphics/ghost{end}.png": "x" for end in ("", "_glow1", "_glow2")}}
        with resolved_temp_dir() as root:
            mod = write_all(root / "tm", {"mod_info.json": info("tm", "lib"), "data/shipsystems/mine.system": '{"id":"mine","phaseHighlight":"_hl","phaseDiffuse":"_glow2"}'})
            write_all(root / "mods" / "Lib", {"mod_info.json": info("lib"), **ghost})
            found = scan_mod(mod, vanilla_core=make_core(root / "core"), provider_roots=[root / "mods"]).findings
            self.assertEqual([f.evidence[0] for f in found if f.id == "hull-phase-sprite-missing"], ["hull:ghost"])

    def test_weapon_slots_of_the_wrong_type_under_a_partial_hull(self) -> None:
        with resolved_temp_dir() as root:
            write_all(make_core(root / "core"), {"data/hulls/big.ship": hull("big", weaponSlots=5)})
            self.assertEqual(findings(root, ("content-reference-unresolved",), {"data/hulls/big.ship": '{"weaponSlots":[{"id":"WS 1"}]}'}), [])

    def test_a_missing_cloak_or_travel_drive(self) -> None:
        head = "name,id,system id,shield type,defense id,travel drive\n"
        with resolved_temp_dir() as root:
            for cells, places in (("flare,PHASE,nope,", ["hull:tm_boat (defense id)"]), ("flare,FRONT,nope,", None), ("flare,,,nope", ["hull:tm_boat (travel drive)"]),
                                  ("nope,,,", ["hull:tm_boat"]), ("flare,PHASE,phasecloak,flare", None)):
                with self.subTest(cells):
                    found = findings(root, ("hull-system-missing",), {"data/hulls/ship_data.csv": head + f"Boat,tm_boat,{cells}\n"})
                    self.assertEqual([f.evidence for f in found], [["system:nope", *places]] if places else [])

    def test_a_loadout_named_in_single_quotes(self) -> None:
        text = variant("tm_boat_std", "tm_boat").replace('"tm_boat_std"', "'tm_boat_std'")
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ("wing-variant-missing",), {"data/variants/tm_boat_std.variant": text}), [])


class SpecTests(unittest.TestCase):
    def test_a_wing_role_as_the_game_reads_it(self) -> None:
        ids = ("fighter-wing-role-missing", "fighter-wing-role-invalid")
        head = "id,variant,role,role desc\n"
        with resolved_temp_dir() as root:
            for role, expected in (("fighter", [ids[1]]), ("FIGHTER", []), ("NOPE", [ids[1]]), ("", [ids[0]])):
                with self.subTest(role):
                    found = findings(root, ids, {"data/hulls/wing_data.csv": head + f"tm_ftr_wing,tm_boat_std,{role},d\n"})
                    self.assertEqual([f.id for f in found], expected)
                    self.assertEqual(["in capitals" in f.explanation for f in found], [role == "fighter"] if found else [])
            wings = root / "byte" / "data" / "hulls" / "wing_data.csv"
            _write(root / "byte" / "mod_info.json", '{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10"}')
            wings.parent.mkdir(parents=True)
            wings.write_bytes(head.encode() + b"w1,foo,,d\x92s\n")
            self.assertEqual([f.id for f in scan_mod(root / "byte").findings if f.id in ids], [ids[0]])
            table = root / "byte" / "data" / "weapons" / "weapon_data.csv"
            table.parent.mkdir()
            table.write_bytes(b"name,id\nGun\x92,tm_gun\n")
            self.assertEqual(scan_content._registered_csv_ids(table), {"tm_gun"})

    def test_a_spare_file_the_game_never_opens_is_not_judged(self) -> None:
        ids = ("content-reference-unresolved", "json-duplicate-key", "json-missing-comma")
        bad = {"ref": variant("x", "gone", hullMods=["nope"]), "twice": '{"hullId":"a","hullId":"b"}', "comma": '{"hullMods":["a"\n"b"],\n"hullId":"x"}'}
        with resolved_temp_dir() as root:
            spares = {"data/variants/a/b/ref.variant": bad["ref"], "data/hulls/backup/twice.ship": bad["twice"], "data/hulls/backup/comma.ship": bad["comma"]}
            self.assertEqual(facts(findings(root, ids, spares)), [])
            read = {"data/variants/a/ref.variant": bad["ref"], "data/hulls/twice.ship": bad["twice"], "data/hulls/comma.ship": bad["comma"]}
            self.assertEqual({f.id for f in findings(root, ids, read)}, set(ids))

    def test_a_hull_mod_a_skin_takes_away_need_not_exist(self) -> None:
        skin = '{"skinHullId":"tm_skin","baseHullId":"tm_boat","%s":["gone_mod"]}'
        with resolved_temp_dir() as root:
            for key, count in (("removeBuiltInMods", 0), ("builtInMods", 1)):
                self.assertEqual(len(findings(root, ("content-reference-unresolved",), {"data/hulls/skins/s.skin": skin % key})), count)

    def test_a_value_of_the_wrong_type_does_not_end_the_scan(self) -> None:
        with resolved_temp_dir() as root:
            for value in (5, "heavyarmor", {"a": 1}):  # each ended the scan or was read letter by letter
                files = {"data/variants/tm_boat_std.variant": variant("tm_boat_std", "tm_boat", hullMods=value, wings=value, weaponGroups=value, permaMods=value),
                         "data/hulls/tm_boat.ship": hull("tm_boat", builtInMods=value, weaponSlots=value, engineSlots=value),
                         "data/hulls/skins/s.skin": json.dumps({"skinHullId": "s", "baseHullId": "tm_boat", "addHints": value, "removeHints": value, "builtInMods": value})}
                self.assertEqual(findings(root, ("content-reference-unresolved",), files), [])

    def test_a_weapon_only_ship_systems_use(self) -> None:
        folder = "data/shipsystems/wpn/"
        with resolved_temp_dir() as root:
            found = findings(root, ("weapon-fire-sound-undefined", "weapon-spec-without-id"),
                             {folder + "z.wpn": '{"id":"z","specClass":"beam","fireSoundOne":"nope"}', folder + "noid.wpn": '{"specClass":"beam"}'})
            self.assertEqual({f.file for f in found}, {folder + "z.wpn", folder + "noid.wpn"})

    def test_a_picture_of_a_dependency_written_with_a_leading_slash(self) -> None:
        skin = '{"skinHullId":"tm_skin","baseHullId":"tm_boat","spriteName":"%sgraphics/d.png"}'
        with resolved_temp_dir() as root:
            for slash in ("", "/"):
                self.assertEqual(findings(root, ("startup-asset-missing", "asset-reference-missing"), {"data/hulls/skins/s.skin": skin % slash},
                                          library={"graphics/d.png": "x"}), [])


class GuardTests(unittest.TestCase):
    def test_a_check_for_a_mod_that_is_always_there_guards_nothing(self) -> None:
        asks = '.getModManager().isModEnabled("%s")'
        cases = {f"if (Global{asks % 'tm'}) {{ X }}": True, f"if (Global{asks % 'lib'}) {{ X }}": True, f"if (Global{asks % 'swp'}) {{ X }}": False,
                 f"boolean swp = Global{asks % 'swp'}; if (swp) {{ X }}": False, f"boolean swp = Global{asks % 'swp'}; swp = true; if (swp) {{ X }}": True,
                 f"boolean  swp = Global{asks % 'swp'}; if (swp) {{ X }}": False, f"boolean\tswp = Global{asks % 'swp'}; if (swp) {{ X }}": False,
                 f"boolean swp = Global{asks % 'swp'}; if (x) swp = false; if (swp) {{ X }}": False,
                 f"boolean swp = Global{asks % 'swp'}; if (swp) {{ X }} swp = true;": False,
                 f"boolean no = !Global{asks % 'swp'}; if (!no) {{ X }}": False, f"boolean no = !Global{asks % 'swp'}; no = false; if (!no) {{ X }}": True}
        with resolved_temp_dir() as root:
            for body, reported in cases.items():
                with self.subTest(body):
                    mission = ("package data.missions.m;\npublic class MissionDefinition implements MissionDefinitionPlugin { public void defineMission(MissionDefinitionAPI api) {\n"
                               + body.replace("X", 'api.addToFleet(FleetSide.PLAYER, "nope_x", FleetMemberType.SHIP, true);') + "\n} }\n")
                    files = {"data/missions/m/MissionDefinition.java": mission, "data/missions/mission_list.csv": "mission\nm\n"}
                    self.assertEqual(len(findings(root, ("mission-variant-not-defined",), files, library={"data/x.txt": ""})), int(reported))
                    mod = sorted(root.glob("case*"), key=lambda path: int(path.name[4:]))[-1] / "tm"
                    self.assertEqual("nope_x" in mission_fleet_refs(mod)["ship"], reported)


class ContractTests(unittest.TestCase):
    def _found(self, root: Path, body: str, finding: str = CONTRACT) -> list[list[str]]:
        return [f.evidence for f in findings(root, (finding,), {"data/scripts/A.java": f"package data.scripts;\n{body}\n"})]

    def test_each_class_of_a_file_answers_for_itself(self) -> None:
        good, bad = (f"class {name} implements OnHitEffectPlugin {{ {body} }}" for name, body in (("B", NEW_HIT), ("A", OLD_HIT)))
        anonymous = "class C { Object o = new OnHitEffectPlugin() { %s }; }"
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(root, good), [])
            self.assertEqual(len(self._found(root, f"{bad}\n{good}")), 1)
            self.assertEqual(self._found(root, f"{good}\n{anonymous % NEW_HIT}"), [])
            for body in (anonymous % OLD_HIT, f"{good}\n{anonymous % OLD_HIT}"):
                self.assertEqual([evidence[-1] for evidence in self._found(root, body)], ["anonymous:1"])

    def test_an_enum_whose_constants_have_the_method(self) -> None:
        with resolved_temp_dir() as root:
            for body, count in ((NEW_HIT, 0), (OLD_HIT, 1)):
                self.assertEqual(len(self._found(root, f"enum E implements OnHitEffectPlugin {{ ONE {{ {body} }}; }}")), count)

    def test_the_old_dialog_method_however_its_type_is_written(self) -> None:
        with resolved_temp_dir() as root:
            for argument in ("CustomPanelAPI panel", "final CustomPanelAPI panel", "com.fs.starfarer.api.ui.CustomPanelAPI panel"):
                with self.subTest(argument):
                    body = f"class A implements CustomDialogDelegate {{ public void createCustomDialog({argument}) {{}} }}"
                    self.assertEqual(len(self._found(root, body, "legacy-custom-dialog-delegate-signature")), 1)


class SandboxTests(unittest.TestCase):
    def test_a_lambda_whose_type_alone_names_a_refused_class(self) -> None:
        if javac_path() is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            lambdas = _compile(root, "L", "public class L { java.util.function.Predicate<java.io.File> q = (java.io.File f) -> true; }")
            captured = _compile(root, "K", "public class K { Runnable r(java.io.File f) { return () -> f.hashCode(); } }")
        self.assertEqual(scan_sandbox.sandbox_forbidden([], lambdas), ["java/io/File"])
        self.assertEqual(scan_sandbox.sandbox_forbidden([], captured), ["java/io/File"])
        self.assertEqual(scan_sandbox.sandbox_forbidden(["java/io/File"], b"damaged"), ["java/io/File"])

    def test_the_jar_answers_for_a_source_under_src(self) -> None:
        if javac_path() is None:
            self.skipTest("no JDK found")
        source = "public class T { void f() throws java.io.FileNotFoundException {} }"
        with resolved_temp_dir() as root:
            _write(root / "mod" / "mod_info.json", '{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10","jars":["m.jar"]}')
            _write(root / "mod" / "src" / "T.java", source)
            self.assertEqual(len([f for f in scan_mod(root / "mod").findings if f.id == "script-sandbox-forbidden-api"]), 1)
            with zipfile.ZipFile(root / "mod" / "m.jar", "w") as jar:
                jar.writestr("T.class", _compile(root, "T", source))
            self.assertEqual([f for f in scan_mod(root / "mod").findings if f.id == "script-sandbox-forbidden-api"], [])

    def test_a_class_or_source_that_cannot_be_read_does_not_make_a_library_unused(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10","jars":["m.jar"]}')
            _write(root / "data" / "scripts" / "A.java", "class A {}")
            with mock.patch.object(scan_sandbox, "_iter_jar_class_files", return_value=[(root / "m.jar", "a.class", b""), (root / "m.jar", "b.class", b"xx org/joml/Vec yy")]), \
                    mock.patch.object(scan_sandbox, "_parse_class_file", side_effect=[mock.Mock(this_class="org/joml/Vec", utf8_values=[]), None]), \
                    mock.patch.object(Path, "read_text", side_effect=OSError("locked")):
                self.assertEqual(scan_sandbox._unreached_library_classes(root), set())


if __name__ == "__main__":
    unittest.main()

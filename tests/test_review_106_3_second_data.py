"""ROADMAP-3 106.3, second review of area 3 (2026-12-28), the data-file half: one test for each fault it found."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.probe.code_loadouts import code_loadouts
from bridgeforge.probe.probe_config import _blueprint_templates, _hull_inventory, _wing_or_module_hulls
from bridgeforge.scan.scan_ships import carrier_bays_without_evidence
from bridgeforge.scan.scan_spec_files import spec_files
from bridgeforge.scan.scanner import scan_mod
from tests.scan_reference_fixture import CLASS, FACTION, HULLS, MOD, WINGS, facts, findings, hull, info, make_core, variant, write_all
from tests.support import resolved_temp_dir

MISSION = 'class A { void a() { api.addToFleet(FleetSide.PLAYER, "%s", FleetMemberType.SHIP, "N", true); } }'
MISSION_FILE = "data/missions/one/MissionDefinition.java"


class FolderTests(unittest.TestCase):
    """RC8-100: which folders the game lists."""

    def test_the_folders_the_game_lists_and_no_others(self) -> None:
        files = {".ship": ("data/hulls/a.ship", "data/hulls/old/b.ship"), ".system": ("data/shipsystems/a.system", "data/shipsystems/old/b.system"),
                 ".wpn": ("data/weapons/a.wpn", "data/shipsystems/wpn/b.wpn", "data/weapons/old/c.wpn"),
                 ".proj": ("data/weapons/proj/a.proj", "data/shipsystems/proj/b.proj", "data/weapons/c.proj"),
                 ".skin": ("data/hulls/skins/a.skin", "data/hulls/skins/x/b.skin", "data/hulls/c.skin", "data/hulls/skins/x/y/d.skin"),
                 ".variant": ("data/variants/a.variant", "data/variants/x/b.variant", "data/variants/x/y/c.variant", "data/variants/.x/d.variant")}
        with resolved_temp_dir() as root:
            write_all(root, {name: "{}" for names in files.values() for name in names})
            read = {suffix: [path.relative_to(root).as_posix() for path in spec_files(root, suffix)] for suffix in files}
        self.assertEqual({suffix: sorted(names) for suffix, names in read.items()},
                         {".ship": ["data/hulls/a.ship"], ".system": ["data/shipsystems/a.system"], ".wpn": ["data/shipsystems/wpn/b.wpn", "data/weapons/a.wpn"],
                          ".proj": ["data/shipsystems/proj/b.proj", "data/weapons/proj/a.proj"], ".skin": ["data/hulls/skins/a.skin", "data/hulls/skins/x/b.skin"],
                          ".variant": ["data/variants/a.variant", "data/variants/x/b.variant"]})

    def test_a_mission_ship_whose_hull_the_game_does_not_read(self) -> None:
        ids = ("mission-local-variant-hull-missing", "mission-local-fleet-reference-missing")
        files = {"data/hulls/old/tm_far.ship": hull("tm_far"), "data/variants/tm_far_std.variant": variant("tm_far_std", "tm_far")}
        with resolved_temp_dir() as root:
            for member, expected in (("tm_far_std", ids[0]), ("tm_far_Hull", ids[1])):
                with self.subTest(member):
                    self.assertEqual([f.id for f in findings(root, ids, {**files, MISSION_FILE: MISSION % member})], [expected])

    def test_a_spare_hull_needs_nothing_and_a_spare_system_gives_nothing(self) -> None:
        ids = ("hull-style-undefined", "hull-system-missing", "module-variant-missing")
        spare = {"data/hulls/old/x.ship": hull("x", style="GONE"),
                 "data/hulls/x.skin": json.dumps({"skinHullId": "xs", "baseHullId": "tm_boat", "style": "GONE", "systemId": "gone"})}
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ids, spare), [])
            system = {"data/hulls/ship_data.csv": HULLS + "Boat,tm_boat,far,,,,\n", "data/shipsystems/old/far.system": '{"id":"far"}'}
            self.assertEqual([f.id for f in findings(root, ids, system)], ["hull-system-missing"])
            deep = {"data/variants/tm_boat_std.variant": variant("tm_boat_std", "tm_boat", modules={"S": "tm_deep"}),
                    "data/variants/a/b/tm_deep.variant": variant("tm_deep", "tm_boat")}
            self.assertEqual([f.id for f in findings(root, ids, deep)], ["module-variant-missing"])

    def test_the_probe_plans_no_hull_the_game_does_not_read(self) -> None:
        with resolved_temp_dir() as root:
            write_all(root, {"data/hulls/ship_data.csv": "name,id,hints\nA,a,\nB,b,\nOver,wolf,\n", "data/hulls/a.ship": hull("a"), "data/hulls/old/b.ship": hull("b"),
                             "data/hulls/old/a.ship": hull("a", hullSize="FIGHTER")})
            self.assertEqual(_hull_inventory(root), ["a", "wolf"])  # wolf: a row over the game's own hull


class DependencyChainTests(unittest.TestCase):
    IDS = ("hull-style-undefined", "wing-variant-missing", "startup-asset-missing")

    def _found(self, root: Path, *shown: str) -> dict[str, tuple[str, str]]:
        files = {**MOD, "mod_info.json": info("tm", "lib"), "data/hulls/tm_boat.ship": hull("tm_boat", style="TWO"),
                 "data/hulls/wing_data.csv": WINGS + "tm_ftr_wing,two_std,FIGHTER,x\n",
                 "data/world/factions/tmf.faction": json.dumps({**FACTION, "logo": "graphics/two.png"})}
        two = {"mod_info.json": info("two", "tm"), "data/config/hull_styles.json": '{"TWO":{}}', "data/variants/two_std.variant": variant("two_std", "wolf"), "graphics/two.png": "x"}
        case = root / "-".join(("case", *shown))
        write_all(case / "tm", files)
        for name, content in (("lib", {"mod_info.json": info("lib", "two")}), ("two", two)):
            if name in shown:
                write_all(case / "mods" / name, content)
        result = scan_mod(case / "tm", vanilla_core=root / "core", provider_roots=[case / "mods"])
        return {f.id: (f.severity, f.classification) for f in result.findings if f.id in self.IDS}

    def test_what_a_dependency_of_a_dependency_brings_is_there(self) -> None:
        with resolved_temp_dir() as root:
            make_core(root / "core")
            self.assertEqual(self._found(root, "lib", "two"), {})
            self.assertEqual(self._found(root, "lib"), dict.fromkeys(self.IDS, ("medium", "UNKNOWN")))  # nobody showed it the second mod


class FactionTableTests(unittest.TestCase):
    def test_the_faction_column_is_read_by_its_name(self) -> None:
        files = {"data/world/factions/factions.csv": "name,faction\nT,data/world/factions/tmf.faction\n",
                 "data/world/factions/tmf.faction": json.dumps({**FACTION, "shipRoles": {"combatSmall": {"nope_Std": 1}}})}
        with resolved_temp_dir() as root:
            self.assertEqual([f.id for f in findings(root, ("ship-role-variant-missing",), files)], ["ship-role-variant-missing"])

    def test_a_dependencys_wing_without_the_ending_is_no_role_name(self) -> None:
        files = {"data/world/factions/tmf.faction": json.dumps({**FACTION, "shipRoles": {"combatSmall": {"lib_ftr": 1}}})}
        library = {"data/hulls/wing_data.csv": WINGS + "lib_ftr,talon_std,FIGHTER,x\n"}
        ids = ("ship-role-variant-missing", "shiproles-wing-id")
        with resolved_temp_dir() as root:
            self.assertEqual([f.id for f in findings(root, ids, files, library=library)], ["ship-role-variant-missing"])
            own = {**files, "data/hulls/wing_data.csv": WINGS + "lib_ftr,talon_std,FIGHTER,x\n"}
            self.assertEqual([f.id for f in findings(root, ids, own)], ["shiproles-wing-id"])  # said once


class StartUpClassTests(unittest.TestCase):
    IDS = ("data-class-reference-missing", "configured-source-class-missing-from-jar")

    def test_generators_and_the_ai_of_abilities(self) -> None:
        cases = {"data/world/generators.csv": "className\n%s\n#org.me.Old\n", "data/campaign/abilities.csv": f"name,id,plugin,ai\nA,tm_a,{CLASS},%s\nB,tm_b,{CLASS},\n"}
        with resolved_temp_dir() as root:
            for file, text in cases.items():
                with self.subTest(file):
                    self.assertEqual([(f.severity, f.evidence[1]) for f in findings(root, self.IDS, {file: text % "org.me.No"})], [("critical", "class:org.me.No")])
                    self.assertEqual(findings(root, self.IDS, {file: text % CLASS}), [])

    def test_a_source_in_another_folder_than_its_package_is_not_found_by_name(self) -> None:
        files = {"data/world/generators.csv": "className\ndata.hullmods.Eff\n", "data/other/Eff.java": "package data.hullmods;\npublic class Eff {}\n"}
        with resolved_temp_dir() as root:
            self.assertEqual([f.severity for f in findings(root, self.IDS[:1], files)], ["critical"])

    def test_a_librarys_source_copy_under_src_says_nothing_of_an_unseen_library(self) -> None:
        name = "org.lazywizard.lazylib.Eff"
        files = {"data/world/generators.csv": f"className\n{name}\n", f"src/{name.replace('.', '/')}.java": "package org.lazywizard.lazylib;\npublic class Eff {}\n"}
        with resolved_temp_dir() as root:
            self.assertEqual([(f.severity, f.classification) for f in findings(root, self.IDS[:1], files, library={}, visible=False)], [("low", "UNKNOWN")])


class SmallTests(unittest.TestCase):
    def test_a_file_that_is_not_utf8_does_not_stop_the_comma_fix_of_the_others(self) -> None:
        broken = '{"a": [\n"x"\n"%s"\n]}'
        with resolved_temp_dir() as root:
            write_all(root, {"mod_info.json": info("tm"), "data/config/good.json": broken % "y"})
            (root / "data/config/bad.json").write_bytes((broken % "Caf\u00e9").encode("cp1252"))
            plan = compute_fix(root, "json-missing-comma")
            self.assertEqual([change.path.name for change in plan.changes], ["good.json"])
            (root / "data/config/good.json").unlink()
            with self.assertRaisesRegex(FixerError, "bad.json"):
                compute_fix(root, "json-missing-comma")

    def test_a_variant_that_is_not_utf8_is_known_by_its_id(self) -> None:
        text = variant("tm_other", "tm_boat", note="Caf\u00e9")
        with resolved_temp_dir() as root:
            make_core(root / "core")
            mod = write_all(root / "tm", {"mod_info.json": info("tm"), **MOD, MISSION_FILE: MISSION % "tm_other"})
            (mod / "data/variants/named_else.variant").write_bytes(json.dumps(json.loads(text), ensure_ascii=False).encode("cp1252"))
            slot = {**json.loads(variant("tm_third", "tm_boat", note="Caf\u00e9")), "weaponGroups": [{"weapons": {"WS": "tm_other"}}]}
            (mod / "data/variants/third.variant").write_bytes(json.dumps(slot, ensure_ascii=False).encode("cp1252"))
            found = {f.id for f in scan_mod(mod, vanilla_core=root / "core").findings}
        self.assertNotIn("mission-local-fleet-reference-missing", found)
        self.assertIn("variant-id-in-weapon-slot", found)

    def test_a_gun_that_names_no_projectile_at_all(self) -> None:
        files = {"data/weapons/weapon_data.csv": "name,id\nGun,tm_gun\n", "data/weapons/tm_gun.wpn": '{"id":"tm_gun","specClass":"projectile"}'}
        with resolved_temp_dir() as root:
            self.assertEqual([(f.id, f.evidence[1]) for f in findings(root, ("weapon-projectile-undefined",), files)],
                             [("weapon-projectile-undefined", "projectile:(no projectileSpecId)")])

    def test_a_style_file_is_checked_in_a_mod_without_hulls(self) -> None:
        with resolved_temp_dir() as root:
            make_core(root / "core")
            write_all(root / "tm", {"mod_info.json": info("tm"), "data/config/hull_styles.json": '{"NEW":{"cover":"graphics/gone.png"}}'})
            found = [f for f in scan_mod(root / "tm", vanilla_core=root / "core").findings if f.id == "hull-style-file-missing"]
        self.assertEqual([fact[2:] for fact in facts(found)], [("data/config/hull_styles.json", ["style:NEW", "path:graphics/gone.png"])])


class SwitchedOffRowTests(unittest.TestCase):
    """RC8-47: a row whose text starts with `#` is not there, for these readers too."""

    def test_each_reader_passes_over_it(self) -> None:
        with resolved_temp_dir() as root:
            write_all(root, {
                "mod_info.json": info("tm"), "data/hulls/ship_data.csv": "name,id,hints,hangar\n#Old,old,SHIP_WITH_MODULES,3\nNew,new,SHIP_WITH_MODULES,3\n",
                "data/hulls/old.ship": hull("old"), "data/hulls/new.ship": hull("new"),
                "data/hulls/wing_data.csv": "name,id,variant\n#Old,old_wing,old_std\nNew,new_wing,new_std\n",
                "data/variants/old_std.variant": variant("old_std", "wolf"), "data/variants/new_std.variant": variant("new_std", "lasher"),
                "data/campaign/special_items.csv": "name,id,tags,plugin params\n#Old,old_bp,single_bp,\nNew,new_bp,single_bp,\n",
                "data/scripts/Gen.java": 'package data.scripts;\nclass Gen { void a() { x.createFleetMember(FleetMemberType.SHIP, "old_std"); x.createFleetMember(FleetMemberType.SHIP, "new_std"); } }'})
            self.assertEqual(carrier_bays_without_evidence(root, None), ["new"])
            self.assertEqual(_blueprint_templates(root / "data/campaign/special_items.csv"), {"new_bp"})
            self.assertEqual(_wing_or_module_hulls(root), {"lasher"})
            self.assertEqual(code_loadouts(root, {}), {"old_std": "wolf"})
            captains = [f for f in scan_mod(root).findings if f.id == "module-captain-personality-risk"]
        self.assertEqual(len(captains), 1)
        self.assertIn("new", " ".join(captains[0].evidence))


if __name__ == "__main__":
    unittest.main()

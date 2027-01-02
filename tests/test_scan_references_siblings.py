"""ROADMAP-3 106.3, E7, E9, E11 and the small ones: wings in ship roles, factions laid over a dependency's, bare hulls and skins,
empty known-lists, `#` rows, factions and variants in subfolders, and missions that are only in a jar."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from pathlib import Path

from bridgeforge.provider_renamed_ids import ids_in_csv
from bridgeforge.scan.scan_factions import _csv_tags, _mod_items
from bridgeforge.scan.scanner import scan_mod
from tests.scan_reference_fixture import FACTION, HULLS, MOD, WINGS, facts, findings, info, make_core, variant, write_all
from tests.support import javac_path, resolved_temp_dir, write_text as _write

ROLES = "data/world/factions/default_ship_roles.json"
OURS = "data/world/factions/tmf.faction"
MISSION = ("mission-local-fleet-reference-missing", "mission-variant-not-defined")
STUBS = {
    "com/fs/starfarer/api/fleet/FleetMemberType.java": "package com.fs.starfarer.api.fleet;\npublic enum FleetMemberType { SHIP, FIGHTER_WING }\n",
    "com/fs/starfarer/api/mission/FleetSide.java": "package com.fs.starfarer.api.mission;\npublic enum FleetSide { PLAYER, ENEMY }\n",
    "com/fs/starfarer/api/mission/MissionDefinitionAPI.java":
        "package com.fs.starfarer.api.mission;\npublic interface MissionDefinitionAPI { void addToFleet(FleetSide side, String id, "
        "com.fs.starfarer.api.fleet.FleetMemberType type, boolean flagship); void addBriefingItem(String text); }\n",
}


def _mission(*members: str) -> str:
    calls = "".join(f'  api.addToFleet(FleetSide.PLAYER, "{name}", FleetMemberType.{"FIGHTER_WING" if name.endswith("_wing") else "SHIP"}, false);\n' for name in members)
    return ("package data.missions.tmx;\nimport com.fs.starfarer.api.fleet.FleetMemberType;\nimport com.fs.starfarer.api.mission.*;\n"
            f'public class MissionDefinition {{ public void defineMission(MissionDefinitionAPI api) {{\n  api.addBriefingItem("tm_text");\n{calls} }} }}\n')


class RoleWingTests(unittest.TestCase):
    def test_a_role_name_is_a_wing_by_its_ending_alone(self) -> None:
        wings = {"data/hulls/wing_data.csv": WINGS + "tm_ftr_wing,tm_boat_std,FIGHTER,x\ntm_ftr,tm_boat_std,FIGHTER,x\n"}
        with resolved_temp_dir() as root:
            found = findings(root, ("ship-role-variant-missing",), {**wings, ROLES: '{"combatSmall":{"nope_wing":1,"tm_ftr_wing":1,"tm_ftr":1,"talon_wing":1,"tm_boat_std":1}}'})
            self.assertEqual(facts(found), [("ship-role-variant-missing", "critical", ROLES, ["wing:nope_wing", f"role:{ROLES}:combatSmall"]),
                                            *(("ship-role-variant-missing", "critical", ROLES, [f"{kind}:{name}", f"role:{ROLES}:combatSmall"])
                                              for kind, name in (("wing", "talon_wing"), ("variant", "tm_ftr"), ("wing", "tm_ftr_wing")))])
            self.assertIn("not seen in a run", found[0].explanation)
            self.assertIn("which there is none of", found[1].explanation)  # a wing that exists stops the game too (DIAG-ROLEWING, RC8-93)
            self.assertIn("only when it ends in `_wing`", found[2].explanation)

    def test_a_wing_with_a_loadout_of_its_own_name_passes_both_checks(self) -> None:
        from bridgeforge.fixers import FixerError, compute_fix
        files = {"data/hulls/wing_data.csv": WINGS + "tm_same_wing,tm_same_wing,FIGHTER,x\ntm_same,tm_boat_std,FIGHTER,x\n",
                 "data/variants/tm_same_wing.variant": variant("tm_same_wing", "tm_boat"), "data/variants/tm_same.variant": variant("tm_same", "tm_boat"),
                 ROLES: '{"combatSmall":{"tm_same_wing":1,"tm_same":1}}',
                 OURS: json.dumps({**FACTION, "shipRoles": {"combatSmall": {"tm_same_wing": 1, "tm_same": 1}}})}
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ("ship-role-variant-missing", "shiproles-wing-id"), files), [])
            with self.assertRaisesRegex(FixerError, "No .faction file"):
                compute_fix(next(root.glob("case*/tm")), "shiproles-wing-id")

    def test_a_loadout_named_like_a_wing_that_does_not_exist_is_still_fatal(self) -> None:
        # The game asks for the wing first. A scan without the game's files has only shiproles-wing-id to say so.
        from bridgeforge.fixers import FixerError, compute_fix
        ghost = {"data/variants/ghost_wing.variant": variant("ghost_wing", "tm_boat"), ROLES: '{"combatSmall":{"ghost_wing":1}}'}
        own = {**ghost, OURS: json.dumps({**FACTION, "shipRoles": {"combatSmall": {"ghost_wing": 1}}})}
        with resolved_temp_dir() as root:
            self.assertEqual([f.evidence[0] for f in findings(root, ("ship-role-variant-missing",), ghost)], ["wing:ghost_wing"])
            mod = write_all(root / "own" / "tm", {**MOD, "mod_info.json": info("tm"), **own})
            self.assertEqual([f.id for f in scan_mod(mod).findings if f.id == "shiproles-wing-id"], ["shiproles-wing-id"])
            with self.assertRaisesRegex(FixerError, "ghost_wing"):
                compute_fix(mod, "shiproles-wing-id")

    def test_a_dependencys_loadout_of_that_name_counts(self) -> None:
        own = {OURS: json.dumps({**FACTION, "shipRoles": {"combatSmall": {"lib_wing": 1}}})}
        library = {"data/hulls/wing_data.csv": WINGS + "lib_wing,lib_wing,FIGHTER,x\n", "data/variants/lib_wing.variant": variant("lib_wing", "wolf")}
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ("ship-role-variant-missing", "shiproles-wing-id"), own, library=library), [])

    def test_a_factions_own_roles(self) -> None:
        faction = {**FACTION, "shipRoles": {"combatSmall": {"nope_wing": 1, "tm_ftr_wing": 1}}}
        with resolved_temp_dir() as root:
            self.assertEqual([f.evidence[0] for f in findings(root, ("ship-role-variant-missing",), {OURS: json.dumps(faction)})], ["wing:nope_wing"])


class LaidOverFactionTests(unittest.TestCase):
    PATH = "data/world/factions/lib.faction"
    IDS = ("json-duplicate-key", "faction-commander-skill-unregistered")
    TWICE = '{"id":"libf","knownShips":{"hulls":["a"]},"knownShips":{"hulls":["b"]},"factionDoctrine":{"commanderSkills":["gone_skill"]}}'

    def _core(self, root: Path) -> None:
        skills = "data/characters/skills/"
        write_all(make_core(root / "core"), {f"{skills}skill_data.csv": "name,id,tags\nKept,kept,\n#Gone,#gone_skill,\n", f"{skills}gone_skill.skill": "{}"})

    def test_a_file_the_dependency_lists_is_checked(self) -> None:
        library = {"data/world/factions/factions.csv": f"faction\n{self.PATH}\n", self.PATH: '{"id":"libf"}'}
        with resolved_temp_dir() as root:
            self._core(root)
            found = findings(root, self.IDS, {self.PATH: self.TWICE}, library=library)
            self.assertEqual({(f.id, f.file, f.confidence) for f in found}, {(ident, self.PATH, "DETERMINISTIC") for ident in self.IDS})

    def test_an_unseen_dependency_may_list_it_and_a_seen_one_that_does_not_settles_it(self) -> None:
        with resolved_temp_dir() as root:
            self._core(root)
            unseen = findings(root, self.IDS, {self.PATH: self.TWICE}, library={}, visible=False)
            self.assertEqual({(f.id, f.confidence) for f in unseen}, {(ident, "LOW") for ident in self.IDS})
            self.assertEqual(findings(root, self.IDS, {self.PATH: self.TWICE}, library={}), [])
            self.assertEqual(findings(root, self.IDS, {self.PATH: self.TWICE}), [])

    def test_a_listed_faction_in_a_subfolder_is_checked_and_a_spare_one_is_not(self) -> None:
        deep, bare = "data/world/factions/more/deep.faction", '{"id":"deep","shipRoles":{"interceptor":{}}}'
        ids = ("faction-known-lists-missing", "shiproles-obsolete-fighter-role")
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, ids, {deep: bare}), [])
            listed = {deep: bare, "data/world/factions/factions.csv": f"faction\n{OURS}\n{deep}\n"}
            self.assertEqual({(f.id, f.file) for f in findings(root, ids, listed)}, {(ident, deep) for ident in ids})


class DependencyHullTests(unittest.TestCase):
    def test_a_dependencys_hull_is_known_by_its_id_and_so_are_its_skins(self) -> None:
        library = {"data/hulls/file_name.ship": '{"hullId":"lib_hull"}', "data/hulls/skins/s.skin": '{"skinHullId":"lib_skin","baseHullId":"lib_hull"}'}
        with resolved_temp_dir() as root:
            for hull_id, count in (("lib_hull", 0), ("lib_skin", 0), ("lib_none", 1)):
                with self.subTest(hull=hull_id):
                    files = {"data/variants/x.variant": variant("x", hull_id)}
                    self.assertEqual(len(findings(root, ("content-reference-unresolved",), files, library=library)), count)


class MissionMemberTests(unittest.TestCase):
    BASE = {"data/missions/mission_list.csv": "mission\ntmx\n", "data/missions/tmx/descriptor.json": "{}", "data/missions/tmx/mission_text.txt": "x"}
    SKIN = {"data/hulls/skins/tm_boat_x.skin": '{"skinHullId":"tm_boat_x","baseHullId":"tm_boat"}'}

    def test_the_bare_loadout_of_a_hull_or_a_skin_is_a_member(self) -> None:
        source = {**self.BASE, **self.SKIN, "data/missions/tmx/MissionDefinition.java": _mission("tm_boat_Hull", "tm_boat_x_Hull", "tm_none_Hull")}
        with resolved_temp_dir() as root:
            self.assertEqual([f.evidence[0] for f in findings(root, MISSION, source)], ["SHIP:tm_none_Hull"])

    def test_a_missions_variant_in_a_subfolder_is_looked_into(self) -> None:
        files = {**self.BASE, "data/missions/tmx/MissionDefinition.java": _mission("tm_deep"), "data/variants/more/file.variant": variant("tm_deep", "tm_gone")}
        with resolved_temp_dir() as root:
            self.assertEqual([(f.file, f.evidence[:2]) for f in findings(root, ("mission-local-variant-hull-missing",), files)],
                             [("data/variants/more/file.variant", ["variant:tm_deep", "hull:tm_gone"])])

    @unittest.skipUnless(javac_path(), "no javac")
    def test_a_mission_that_is_only_in_a_jar_is_read(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = make_core(root / "core"), write_all(root / "tm", {"mod_info.json": info("tm"), **MOD, **self.BASE})
            sources = write_all(root / "build", {**STUBS, "data/missions/tmx/MissionDefinition.java": _mission("tm_boat_std", "tm_gone", "other_gone", "tm_no_wing")})
            subprocess.run([str(javac_path()), "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), *(str(p) for p in sources.rglob("*.java"))], check=True, capture_output=True)
            name = "data/missions/tmx/MissionDefinition.class"
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "tm.jar", "w") as jar:
                jar.write(root / "out" / name, name)
            _write(mod / "mod_info.json", json.dumps({**json.loads(info("tm")), "jars": ["jars/tm.jar"]}))

            def found() -> set[tuple]:
                return {(f.id, f.file, f.evidence[0]) for f in scan_mod(mod, vanilla_core=core).findings if f.id in MISSION}

            where = f"jars/tm.jar!{name}"
            self.assertEqual(found(), {(MISSION[0], where, "SHIP:tm_gone"), (MISSION[0], where, "FIGHTER_WING:tm_no_wing"), (MISSION[1], where, "SHIP:other_gone")})
            _write(mod / "data" / "missions" / "tmx" / "MissionDefinition.java", _mission("tm_boat_std"))
            self.assertEqual(found(), set())  # the source beside it is read instead


class SmallTests(unittest.TestCase):
    def test_a_known_list_that_names_nothing_is_said_more_mildly_than_a_missing_one(self) -> None:
        ids = ("faction-known-lists-missing",)
        with resolved_temp_dir() as root:
            for lists, expected in (({"knownFighters": {"tags": []}}, ("medium", "MEDIUM", ["empty:knownFighters"])),
                                    ({"knownFighters": {"tags": []}, "knownShips": None}, ("high", "HIGH", ["missing:knownShips", "empty:knownFighters"]))):
                with self.subTest(lists=lists):
                    faction = {**FACTION, "shipRoles": {"combatSmall": {"tm_boat_std": 1}}, **lists}
                    found = findings(root, ids, {OURS: json.dumps(faction)})
                    self.assertEqual([(f.severity, f.confidence, f.evidence[:len(expected[2])]) for f in found], [expected])

    def test_a_row_the_game_drops_gives_no_id_and_no_tag(self) -> None:
        with resolved_temp_dir() as root:
            table = root / "data" / "hulls" / "ship_data.csv"
            _write(table, HULLS + '#Old,old,,,,,"old_bp"\nBoat,tm_boat,,,,,"tm_bp, x"\n')
            self.assertEqual((ids_in_csv(table), _csv_tags(table), _mod_items(root, "knownShips")), ({"tm_boat"}, {"tm_bp", "x"}, ({"tm_boat"}, {"tm_bp", "x"})))

    def test_a_variant_in_a_subfolder_that_holds_a_variant_in_a_weapon_slot(self) -> None:
        deep = {"data/variants/more/tm_x.variant": variant("tm_x", "tm_boat", weaponGroups=[{"weapons": {"WS 1": "tm_boat_std"}}])}
        with resolved_temp_dir() as root:
            self.assertEqual([f.file for f in findings(root, ("variant-id-in-weapon-slot",), deep)], list(deep))


if __name__ == "__main__":
    unittest.main()

"""faction-ships-without-role (ROADMAP-3 104.49, RC8-88): Batavia, RC10P-20261226-G9."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir, stub_core
from tests.support import write_text as _write

FINDING = "faction-ships-without-role"
OWN = {"id": "bat", "knownShips": {"hulls": ["java"]}, "fleetCompositions": {"patrol": {"ships": {"java_std": [1, 2]}}}}


class FactionRoleTests(unittest.TestCase):
    def _case(self, root: Path, faction: dict, roles: dict | None = None) -> tuple[Path, Path]:
        core, mod = root / "core", root / "mod"
        _write(core / "data" / "world" / "factions" / "pirates.faction", '{"id":"pirates"}')
        _write(core / "data" / "world" / "factions" / "factions.csv", "faction\ndata/world/factions/pirates.faction\n")
        self._roles(core, {"combatSmall": {"wolf_std": 10, "fallback": {"combatMedium": 0.5}}, "freighterSmall": {"java_std": 10}})
        self._ship(core, "wolf")
        _write(core / "data" / "hulls" / "ship_data.csv", "name,id,tags\nWolf,wolf,\"base_bp, common\"\n")
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": "lib"}]}))
        _write(mod / "data" / "world" / "factions" / "x.faction", json.dumps(faction))
        self._ship(mod, "java")
        if roles is not None:
            self._roles(mod, roles)
        return mod, core

    def _roles(self, source: Path, roles: dict) -> None:
        _write(source / "data" / "world" / "factions" / "default_ship_roles.json", json.dumps(roles))

    def _ship(self, source: Path, hull: str) -> None:
        _write(source / "data" / "variants" / f"{hull}_std.variant", json.dumps({"variantId": f"{hull}_std", "hullId": hull}))

    def _found(self, mod: Path, core: Path | None, providers: list[Path] | None = None) -> list[tuple]:
        return [(f.severity, f.classification, f.file, f.evidence)
                for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == FINDING]

    def test_known_ships_in_no_combat_role_are_reported(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(*self._case(root, OWN)),
                             [("medium", "REVIEW", "data/world/factions/x.faction", ["faction:bat", "known-hulls:1"])])

    def test_a_faction_without_a_fleet_list_is_only_a_note(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual([hit[:2] for hit in self._found(*self._case(root, {**OWN, "fleetCompositions": {}}))], [("low", "SAFE")])

    def test_a_role_in_the_mod_or_the_faction_is_enough(self) -> None:
        for faction, roles in ((OWN, {"combatLarge": {"java_std": 10}}), ({**OWN, "shipRoles": {"escortSmall": {"java_std": 10}}}, None)):
            with self.subTest(roles=roles), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, faction, roles)), [])

    def test_known_game_ships_are_enough_by_name_or_by_tag(self) -> None:
        for known in ({"hulls": ["java", "wolf"]}, {"tags": ["base_bp"]}):
            with self.subTest(known=known), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, {**OWN, "knownShips": known})), [])

    def test_a_declared_dependency_supplies_the_role(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, OWN)
            lib = root / "mods" / "Lib"
            _write(lib / "mod_info.json", json.dumps({"id": "lib", "name": "Lib", "version": "1", "gameVersion": "0.98.5a-RC10"}))
            self._roles(lib, {"combatMedium": {"java_std": 5}})
            self.assertEqual((len(self._found(mod, core)), self._found(mod, core, [root / "mods"])), (1, []))

    def test_a_game_faction_a_faction_with_no_known_ships_and_no_core_report_nothing(self) -> None:
        for faction in ({**OWN, "id": "pirates"}, {"id": "bat", "fleetCompositions": OWN["fleetCompositions"]}):
            with self.subTest(faction=faction["id"]), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, faction)), [])
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(self._case(root, OWN)[0], None), [])

    def test_a_role_names_the_variants_id_not_its_file(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, OWN, {"combatLarge": {"java_line": 10}})
            path = mod / "data" / "variants" / "java_std.variant"
            _write(path, json.dumps({"variantId": "java_line", "hullId": "java"}))
            by_id = self._found(mod, core)
            self._roles(mod, {"combatLarge": {"java_std": 10}})
            self.assertEqual((by_id, len(self._found(mod, core))), ([], 1))


class RoleVariantTests(unittest.TestCase):
    """ship-role-variant-missing (104.41 a): Thule Legacy and AI War list kite_Interceptor (RC10M-20261226-G8)."""

    def _found(self, root: Path, faction: dict, roles: dict, providers: list[Path] | None = None) -> list[tuple]:
        core, mod = root / "core", root / "mod"
        info = {"name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}
        _write(core / "data" / "variants" / "kite_Interceptor.variant", '{\n#"variantId":"old",\n"variantId":"kite_hegemony_Interceptor","hullId":"kite"}')
        _write(core / "data" / "hulls" / "wing_data.csv", "id,variant\ntalon_wing,talon_x\nodd,odd_x\n")
        _write(mod / "mod_info.json", json.dumps({"id": "m", **info, **({"dependencies": [{"id": "lib"}]} if providers else {})}))
        _write(root / "mods" / "Lib" / "mod_info.json", json.dumps({"id": "lib", **info}))
        _write(root / "mods" / "Lib" / "data" / "variants" / "sub" / "lib_a.variant", '{"variantId":"lib_a","hullId":"lib"}')
        _write(mod / "data" / "world" / "factions" / "x.faction", json.dumps({"id": "x", "shipRoles": faction}))
        _write(mod / "data" / "world" / "factions" / "unlisted.faction", json.dumps({"id": "x", "shipRoles": {"combatSmall": {"old": 1}}}))
        _write(mod / "data" / "world" / "factions" / "factions.csv", "faction\ndata/world/factions/x.faction\n")
        _write(mod / "data" / "variants" / "wolf_Point Defense.variant", '{"variantId": "own_Point Defense", "hullId": "wolf"}')
        _write(mod / "data" / "world" / "factions" / "default_ship_roles.json", json.dumps(roles))
        found = [f for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == "ship-role-variant-missing"]
        self.explanations, self.confidence = [f.explanation for f in found], [f.confidence for f in found]
        return [(f.severity, f.file, f.evidence) for f in found]

    def test_a_loadout_only_its_file_is_named_after_is_missing_and_the_new_id_is_given(self) -> None:
        with resolved_temp_dir() as root:
            found = self._found(root, {"interceptor": {"kite_Interceptor": 5}}, {})
        self.assertEqual(found, [("critical", "data/world/factions/x.faction", ["variant:kite_Interceptor", "role:data/world/factions/x.faction:interceptor"])])
        self.assertIn("'kite_hegemony_Interceptor'", self.explanations[0])

    def test_both_files_are_read_and_role_settings_and_wings_are_not_loadouts(self) -> None:
        with resolved_temp_dir() as root:
            found = self._found(root, {"doctrine": {"x": 1}, "combatSmall": {"includeDefault": True, "talon_wing": 1, "odd": 1, "own_Point Defense": 1, "kite_hegemony_Interceptor": 1}},
                                {"combatSmall": {"gone": 1, "fallback": {"combatMedium": 1}, "fallback2": {"combatMedium": 1}}})
        self.assertEqual([evidence for _s, _f, evidence in found], [["variant:gone", "role:data/world/factions/default_ship_roles.json:combatSmall"]])

    def test_a_dependencys_loadout_counts(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(root, {"combatSmall": {"lib_a": 1}}, {}, [root / "mods"]), [])

    def test_a_bare_hull_loadout_is_only_a_medium_claim(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(len(self._found(root, {"combatSmall": {"gone": 1, "wolf_Hull": 1}}, {})), 2)
        self.assertEqual(self.confidence, ["HIGH", "MEDIUM"])
        self.assertIn("not proven", self.explanations[1])

    def test_a_hash_inside_a_string_does_not_hide_the_id(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod" / "data" / "variants" / "file.variant", '{"displayName":"No #1","variantId":"own_first","hullId":"wolf"}')
            self.assertEqual([e[0] for _s, _f, e in self._found(root, {"combatSmall": {"own_first": 1, "file": 1}}, {})], ["variant:file"])



class OldDoctrineTests(unittest.TestCase):
    """faction-doctrine-not-read (104.62): The Nomads' values stood in a block the game does not read."""

    def _found(self, faction: dict, listed: bool = True, below: dict | None = None, core: bool = True) -> list[tuple]:
        with resolved_temp_dir() as root:
            mod, game = root / "mod", root / "core"
            stub_core(game)
            _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}))
            _write(mod / "data" / "world" / "factions" / "x.faction", json.dumps({"id": "x", **faction}))
            _write(mod / "data" / "world" / "factions" / "factions.csv", "faction\n" + ("data/world/factions/x.faction\n" if listed else ""))
            if below:
                _write(game / "data" / "world" / "factions" / "x.faction", json.dumps(below))
            return [(f.severity, f.classification, f.evidence) for f in scan_mod(mod, vanilla_core=game if core else None).findings if f.id == "faction-doctrine-not-read"]

    def test_an_old_block_is_reported_and_todays_keys_in_it_weigh_more(self) -> None:
        self.assertEqual(self._found({"doctrine": {"warships": 3, "small": 1}}), [("medium", "REVIEW", ["faction:x", "key:warships"])])
        self.assertEqual(self._found({"doctrine": {"small": 8, "capital": 1}}), [("low", "SAFE", ["faction:x"])])

    def test_a_present_block_an_unlisted_file_and_no_core_report_nothing(self) -> None:
        old = {"doctrine": {"warships": 3}}
        for case in (self._found({**old, "factionDoctrine": {"warships": 3}}), self._found(old, below={"factionDoctrine": {}}), self._found(old, listed=False),
                     self._found(old, core=False), self._found({"doctrine": []}), self._found({})):
            self.assertEqual(case, [])


if __name__ == "__main__":
    unittest.main()

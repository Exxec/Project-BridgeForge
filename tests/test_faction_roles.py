"""faction-ships-without-role (ROADMAP-3 104.49, RC8-88): Batavia, RC10P-20261226-G9."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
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


if __name__ == "__main__":
    unittest.main()

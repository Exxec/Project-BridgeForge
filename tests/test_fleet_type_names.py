"""P15 item 20.15: fleets created with a type their faction has no display name for (Zorg18, 2026-09-27)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from bridgeforge.models import TargetProfile
from bridgeforge.scan.scanner import scan_mod
from tests.support import write_text as _write


class FleetTypeNameTests(unittest.TestCase):
    def _scan(self, root: Path, faction: dict) -> list:
        mod, core = root / "mod", root / "core"
        _write(mod / "mod_info.json", '{"id": "zorg"}')
        _write(mod / "src" / "data" / "scripts" / "Spawner.java",
               'class S { void f() { FleetFactoryV3.createEmptyFleet("zorg", "Zeta AI raid", null);\n'
               '  FleetFactoryV3.createEmptyFleet("zorg", "patrolSmall", null); } }')
        _write(mod / "data" / "world" / "factions" / "zorg.faction", json.dumps(faction))
        _write(core / "data" / "world" / "factions" / "default_fleet_type_names.json", '{"patrolSmall": "Patrol"}')
        return [f for f in scan_mod(mod, TargetProfile(), core).findings if f.id == "fleet-type-name-missing"]

    def test_an_unnamed_type_is_reported_and_a_vanilla_default_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            hits = self._scan(Path(directory), {"id": "zorg"})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].evidence[:2], ["type:Zeta AI raid", "faction:zorg"])
        self.assertEqual(hits[0].file, "data/world/factions/zorg.faction")

    def test_a_named_type_is_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            hits = self._scan(Path(directory), {"id": "zorg", "fleetTypeNames": {"Zeta AI raid": "Zeta AI Raid"}})
        self.assertEqual(hits, [])


    def test_fixer_adds_title_cased_names_and_keeps_the_file_readable(self) -> None:
        from bridgeforge.fixers import apply_fix, compute_fix
        from bridgeforge.scan.scanner import _load_lenient_json_file

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._scan(root, {"id": "zorg", "color": [1, 2, 3, 255]})
            apply_fix(compute_fix(root / "mod", "fleet-type-name-missing", {"vanilla_core": root / "core"}))
            faction = _load_lenient_json_file(root / "mod" / "data" / "world" / "factions" / "zorg.faction")
            remaining = [f for f in scan_mod(root / "mod", TargetProfile(), root / "core").findings if f.id == "fleet-type-name-missing"]
        self.assertEqual(faction["fleetTypeNames"], {"Zeta AI raid": "Zeta AI Raid"})
        self.assertEqual(faction["color"], [1, 2, 3, 255])
        self.assertEqual(remaining, [])

    def test_fixer_names_a_vanilla_factions_type_in_the_mods_own_defaults_file(self) -> None:
        # The Mayorate (2026-09-27): createEmptyFleet("luddic_path", "pathFleet", ...) with no faction file of its own.
        from bridgeforge.fixers import apply_fix, compute_fix
        from bridgeforge.scan.scanner import _load_lenient_json_file

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod, core = root / "mod", root / "core"
            _write(mod / "mod_info.json", '{"id": "mayorate"}')
            _write(mod / "src" / "Raids.java", 'class R { void f() { FleetFactoryV3.createEmptyFleet("luddic_path", "pathFleet", null); } }')
            _write(core / "data" / "world" / "factions" / "default_fleet_type_names.json", '{"patrolSmall": "Patrol"}')
            _write(core / "data" / "world" / "factions" / "luddic_path.faction", '{"id": "luddic_path"}')
            apply_fix(compute_fix(mod, "fleet-type-name-missing", {"vanilla_core": core}))
            defaults = _load_lenient_json_file(mod / "data" / "world" / "factions" / "default_fleet_type_names.json")
            remaining = [f for f in scan_mod(mod, TargetProfile(), core).findings if f.id == "fleet-type-name-missing"]
        self.assertEqual(defaults, {"pathFleet": "Path Fleet"})
        self.assertEqual(remaining, [])

    def test_fixer_writes_strict_json_with_no_trailing_comma(self) -> None:
        # 104.8: The Mayorate and FSF (RC10 sweep 2026-12-19): the new default_fleet_type_names.json ended its last entry
        # with a comma. The game reads it, but non-strict-json-trailing-comma then flagged BridgeForge's own file.
        from bridgeforge.fixers import apply_fix, compute_fix

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod, core = root / "mod", root / "core"
            _write(mod / "mod_info.json", '{"id": "mayorate"}')
            _write(mod / "src" / "Raids.java", 'class R { void f() { FleetFactoryV3.createEmptyFleet("luddic_path", "pathFleet", null);\n'
                   '  FleetFactoryV3.createEmptyFleet("luddic_path", "pathRaid", null);\n'
                   '  FleetFactoryV3.createEmptyFleet("zorg", "Zeta AI raid", null);\n'
                   '  FleetFactoryV3.createEmptyFleet("empty", "Empty raid", null); } }')
            _write(mod / "data" / "world" / "factions" / "zorg.faction", '{"id": "zorg", "fleetTypeNames": { // none yet\n}}')
            _write(mod / "data" / "world" / "factions" / "empty.faction", "{}")
            _write(core / "data" / "world" / "factions" / "default_fleet_type_names.json", '{"patrolSmall": "Patrol"}')
            _write(core / "data" / "world" / "factions" / "luddic_path.faction", '{"id": "luddic_path"}')
            apply_fix(compute_fix(mod, "fleet-type-name-missing", {"vanilla_core": core}))
            factions = mod / "data" / "world" / "factions"
            defaults = json.loads((factions / "default_fleet_type_names.json").read_text(encoding="utf-8"))
            empty = json.loads((factions / "empty.faction").read_text(encoding="utf-8"))
            zorg = (factions / "zorg.faction").read_text(encoding="utf-8")
            ids = [f.id for f in scan_mod(mod, TargetProfile(), core).findings]
        self.assertEqual(defaults, {"pathFleet": "Path Fleet", "pathRaid": "Path Raid"})
        self.assertEqual(empty, {"fleetTypeNames": {"Empty raid": "Empty Raid"}})
        self.assertEqual(json.loads(zorg.replace("// none yet", "")), {"id": "zorg", "fleetTypeNames": {"Zeta AI raid": "Zeta AI Raid"}})
        self.assertNotIn("non-strict-json-trailing-comma", ids)
        self.assertNotIn("fleet-type-name-missing", ids)

    def test_fixer_keeps_the_comma_before_existing_members(self) -> None:
        from bridgeforge.fixers import apply_fix, compute_fix

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._scan(root, {"id": "zorg", "fleetTypeNames": {"patrolBig": "Big Patrol"}})
            apply_fix(compute_fix(root / "mod", "fleet-type-name-missing", {"vanilla_core": root / "core"}))
            faction = json.loads((root / "mod" / "data" / "world" / "factions" / "zorg.faction").read_text(encoding="utf-8"))
        self.assertEqual(faction["fleetTypeNames"], {"Zeta AI raid": "Zeta AI Raid", "patrolBig": "Big Patrol"})

if __name__ == "__main__":
    unittest.main()

"""drone-system-variant-missing (ROADMAP-3 104.21): Hiigaran Descendants, RC10LV-G34-0985a-20261222."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

FINDING = "drone-system-variant-missing"


class DroneVariantTests(unittest.TestCase):
    def _case(self, root: Path, drone: str, hull_system: str = "launch") -> tuple[Path, Path, Path]:
        core, mod = root / "core", root / "mod"
        _write(core / "data" / "variants" / "drones" / "drone_pd.variant", '{"variantId":"drone_pd","hullId":"drone_pd"}')
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": "lib"}]}))
        _write(mod / "data" / "variants" / "fighters" / "a.variant", '{"variantId":"tarii_interceptor","hullId":"tarii"}')
        _write(mod / "data" / "hulls" / "wing_data.csv", "id,variant\ntarii_wing,tarii_interceptor\nbroken_wing,gone\n")
        _write(mod / "data" / "hulls" / "ship_data.csv", f"name,id,system id\nStation,station,{hull_system}\n")
        system = mod / "data" / "shipsystems" / "launch.system"
        _write(system, '{\n\t"id":"launch", # "droneVariant":"tarii_wing"\n\t"type":"DRONE_LAUNCHER",\n\t"droneVariant":"' + drone
               + '", # the wing\n\t"targetPriority":[MISSILE, FIGHTER],\n}\n')
        return mod, core, system

    def _found(self, mod: Path, core: Path | None, providers: list[Path] | None = None) -> list:
        return [f for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == FINDING]

    def test_a_wing_id_is_high_on_a_ships_system_and_names_the_wings_variant(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, "tarii_wing")
            found, without_core = self._found(mod, core), self._found(mod, None)
        self.assertEqual([(f.severity, f.classification, f.confidence, f.evidence) for f in found],
                         [("high", "REVIEW", "DETERMINISTIC", ["droneVariant:tarii_wing", "wing-variant:tarii_interceptor"])])
        self.assertEqual(without_core, [])

    def test_a_system_no_ship_carries_is_low_and_a_skins_system_is_high(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, "tarii_wing", hull_system="")
            unused = self._found(mod, core)
            _write(mod / "data" / "hulls" / "skins" / "s.skin", '{"baseHullId":"x","skinHullId":"y","systemId":"launch"}')
            on_skin = self._found(mod, core)
        self.assertEqual(([f.severity for f in unused], [f.severity for f in on_skin]), (["low"], ["high"]))

    def test_variants_of_the_mod_the_core_and_a_dependency_are_not_flagged(self) -> None:
        for drone in ("tarii_interceptor", "drone_pd"):
            with self.subTest(drone=drone), resolved_temp_dir() as root:
                mod, core, _ = self._case(root, drone)
                self.assertEqual(self._found(mod, core), [])
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, "lib_drone")
            _write(root / "mods" / "Lib" / "mod_info.json", '{"id":"lib","name":"L","version":"1"}')
            _write(root / "mods" / "Lib" / "data" / "variants" / "l.variant", '{"variantId":"lib_drone","hullId":"h"}')
            self.assertEqual((len(self._found(mod, core)), self._found(mod, core, [root / "mods"])), (1, []))

    def _severity(self, mod: Path, core: Path, providers: list[Path] | None = None) -> list[str]:
        return [f.severity for f in self._found(mod, core, providers)]

    def test_a_vanilla_or_dependency_hull_and_a_phase_ships_defense_carry_the_system_too(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, "tarii_wing", hull_system="")
            _write(root / "mods" / "Lib" / "mod_info.json", '{"id":"lib","name":"L","version":"1"}')
            _write(root / "mods" / "Lib" / "data" / "hulls" / "ship_data.csv", "name,id,system id\nL,l,launch\n")
            by_dependency = self._severity(mod, core, [root / "mods"])
            _write(core / "data" / "hulls" / "ship_data.csv", "name,id,system id\nSmall Station,station_small,launch\n")
            by_core = self._severity(mod, core)
            _write(core / "data" / "hulls" / "ship_data.csv", "name,id,system id,shield type,defense id\nP,p,,PHASE,launch\n")
            by_phase = self._severity(mod, core)
            _write(core / "data" / "hulls" / "ship_data.csv", "name,id,system id,shield type,defense id\nP,p,,FRONT,launch\n#Q,q,launch,,\n")
            not_phase_or_commented_out = self._severity(mod, core)
        self.assertEqual((by_dependency, by_core, by_phase, not_phase_or_commented_out), (["high"], ["high"], ["high"], ["low"]))

    def test_a_generated_hull_variant_and_another_system_type_are_not_flagged(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, system = self._case(root, "station_Hull")
            generated = self._found(mod, core)
            system.write_text(system.read_text(encoding="utf-8").replace("station_Hull", "gone").replace("DRONE_LAUNCHER", "STAT_MOD"), encoding="utf-8")
            other_type = self._found(mod, core)
        self.assertEqual((generated, other_type), ([], []))

    def test_no_variant_a_trailing_space_and_a_stray_byte_are_flagged_and_a_vanilla_files_own_value_counts(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, system = self._case(root, "drone_pd ")
            trailing = [f.evidence for f in self._found(mod, core)]
            system.write_bytes(system.read_bytes().replace(b"# the wing", b"# the wing\x92s"))
            stray = len(self._found(mod, core))
            _write(system, '{"id":"launch","type":"DRONE_LAUNCHER"}')
            none = [f.evidence for f in self._found(mod, core)]
            _write(core / "data" / "shipsystems" / "launch.system", '{"id":"launch","type":"DRONE_LAUNCHER","droneVariant":"drone_pd"}')
            merged = self._found(mod, core)
        self.assertEqual((trailing, stray, none, merged), ([["droneVariant:drone_pd "]], 1, [["droneVariant:(none)"]], []))

    def test_the_fixer_changes_only_the_value_and_leaves_comments(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, system = self._case(root, "tarii_wing")
            before = system.read_bytes()
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core}))
            after, left = system.read_bytes(), self._found(mod, core)
        self.assertEqual(after, before.replace(b'\t"droneVariant":"tarii_wing"', b'\t"droneVariant":"tarii_interceptor"'))
        self.assertEqual(left, [])

    def test_the_fixer_refuses_what_is_no_wing_a_wing_without_a_variant_and_a_missing_core(self) -> None:
        for drone, options in (("nothing", True), ("broken_wing", True), ("tarii_wing", False)):
            with self.subTest(drone=drone), resolved_temp_dir() as root:
                mod, core, _ = self._case(root, drone)
                with self.assertRaises(FixerError):
                    compute_fix(mod, FINDING, {"vanilla_core": core} if options else {})


if __name__ == "__main__":
    unittest.main()

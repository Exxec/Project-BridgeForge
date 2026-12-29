"""ship-modules-never-built (ROADMAP-3 93.70, RC8-82): Epta's Proelefsi, RC10MS3-20261225-G10."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

FINDING = "ship-modules-never-built"


class UnbuiltModuleTests(unittest.TestCase):
    def _case(self, root: Path, hints: str = "", hull: str = "ship", modules: object = None) -> tuple[Path, Path]:
        core, mod = root / "core", root / "mod"
        _write(core / "data" / "hulls" / "ship_data.csv", 'name,id,hints\nFort,fort,"STATION, UNBOARDABLE"\nOx,ox,CIVILIAN\n')
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": "lib"}]}))
        _write(mod / "data" / "hulls" / "ship_data.csv", f'name,id,hints\nShip,ship,"{hints}"\nPart,part,\n#Old,ship,STATION\n')
        self._variant(mod, "part_std", "part", [])
        self._variant(mod, "ship_std", hull, [{"WS 1": "part_std"}, {"WS 2": "part_std"}] if modules is None else modules)
        return mod, core

    def _variant(self, mod: Path, name: str, hull: str, modules: object) -> None:
        _write(mod / "data" / "variants" / "x" / f"{name}.variant", json.dumps({"variantId": name, "hullId": hull, "modules": modules}))

    def _skin(self, mod: Path, name: str, base: str, **keys: list[str]) -> None:
        _write(mod / "data" / "hulls" / "skins" / f"{name}.skin", json.dumps({"skinHullId": name, "baseHullId": base, **keys}))

    def _found(self, mod: Path, core: Path | None, providers: list[Path] | None = None) -> list[tuple]:
        return [(f.severity, f.classification, f.file, f.evidence)
                for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == FINDING]

    def test_a_hull_without_either_hint_is_reported_with_its_modules(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "UNBOARDABLE, NO_AUTO_ESCORT")
            expected = [("medium", "REVIEW", "data/variants/x/ship_std.variant", ["hull:ship", "modules:2", "variant:ship_std"])]
            self.assertEqual((self._found(mod, core), self._found(mod, None)), (expected, expected))

    def test_either_hint_builds_the_modules(self) -> None:
        for hints in ("STATION", "UNBOARDABLE, SHIP_WITH_MODULES"):
            with self.subTest(hints=hints), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, hints)), [])

    def test_an_empty_module_list_is_not_reported_and_one_object_is_read(self) -> None:
        for modules, count in (([], 0), ({}, 0), ([{}], 0), ([{"WS 1": " "}], 0), ({"WS 1": "part_std"}, 1)):
            with self.subTest(modules=modules), resolved_temp_dir() as root:
                self.assertEqual(len(self._found(*self._case(root, modules=modules))), count)

    def test_one_finding_per_hull_names_every_variant_and_the_largest_count(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root)
            self._variant(mod, "ship_alt", "ship", [{"WS 1": "part_std"}])
            self.assertEqual([f[3] for f in self._found(mod, core)], [["hull:ship", "modules:2", "variant:ship_alt", "variant:ship_std"]])

    def test_a_skin_adds_and_removes_its_bases_hints(self) -> None:
        cases = [("ship", {"addHints": ["SHIP_WITH_MODULES"]}, 0), ("fort", {}, 0), ("fort", {"removeHints": ["STATION"]}, 1),
                 ("fort", {"removeHints": ["STATION"], "addHints": ["STATION"]}, 0), ("ox", {}, 1)]
        for base, keys, count in cases:
            with self.subTest(base=base, keys=keys), resolved_temp_dir() as root:
                mod, core = self._case(root, hull="skin2")
                self._skin(mod, "skin1", base, **keys)
                self._skin(mod, "skin2", "skin1")
                self.assertEqual(len(self._found(mod, core)), count)

    def test_a_skin_with_the_id_of_a_ship_file_is_not_loaded(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "SHIP_WITH_MODULES")
            self._skin(mod, "ship", "ox")
            skin_only = len(self._found(mod, core))
            _write(mod / "data" / "hulls" / "any_name.ship", '{"hullId":"ship"}')
            self.assertEqual((skin_only, len(self._found(mod, core))), (1, 0))

    def test_an_unknown_hull_and_a_skin_cycle_are_silent(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, hull="elsewhere")
            unknown = self._found(mod, core)
            self._skin(mod, "elsewhere", "loop")
            self._skin(mod, "loop", "elsewhere")
            self.assertEqual((unknown, self._found(mod, core)), ([], []))

    def test_a_dependencys_hull_is_judged_only_when_the_dependency_is_given(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, hull="lib_ship")
            _write(root / "mods" / "Lib" / "mod_info.json", '{"id":"lib","name":"L","version":"1"}')
            _write(root / "mods" / "Lib" / "data" / "hulls" / "ship_data.csv", "name,id,hints\nL,lib_ship,\n")
            self.assertEqual((len(self._found(mod, core)), len(self._found(mod, core, [root / "mods"]))), (0, 1))

    def test_a_variant_that_is_itself_a_module_is_low_whatever_its_hints(self) -> None:
        expected = [("low", "REVIEW", "data/variants/x/part_std.variant", ["hull:part", "modules:1", "nested:yes", "variant:part_std"])]
        for part_hints in ("", "STATION"):
            with self.subTest(part_hints=part_hints), resolved_temp_dir() as root:
                mod, core = self._case(root, "STATION")
                _write(mod / "data" / "hulls" / "ship_data.csv", f"name,id,hints\nShip,ship,STATION\nPart,part,{part_hints}\n")
                self._variant(mod, "part_std", "part", [{"WS 1": "gun_std"}])
                self.assertEqual(self._found(mod, core), expected)

    def test_a_ship_of_its_own_on_a_module_hull_keeps_its_own_finding(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            self._variant(mod, "part_std", "part", [{"WS 1": "gun_std"}])
            self._variant(mod, "part_alone", "part", [{"WS 1": "gun_std"}])
            self.assertEqual(sorted((f[0], f[3][-1]) for f in self._found(mod, core)), [("low", "variant:part_std"), ("medium", "variant:part_alone")])

    def test_a_vanilla_parent_makes_the_mods_variant_nested(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            _write(core / "data" / "variants" / "fort_std.variant", '{"variantId":"fort_std","hullId":"fort","modules":[{"W":"part_alone"}]}')
            self._variant(mod, "part_alone", "part", [{"WS 1": "gun_std"}])
            self.assertEqual([f[0] for f in self._found(mod, core)], ["low"])

    def test_the_mods_row_replaces_vanillas_and_a_vanilla_variant_on_it_is_judged(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            _write(core / "data" / "variants" / "fort_std.variant", '{"variantId":"fort_std","hullId":"fort","modules":[{"W":"gun"}]}')
            _write(core / "data" / "variants" / "ox_std.variant", '{"variantId":"ox_std","hullId":"ox","modules":[{"W":"gun"}]}')
            untouched = self._found(mod, core)
            _write(mod / "data" / "hulls" / "ship_data.csv", "name,id,hints\nShip,ship,STATION\nFort,fort,\n")
            self.assertEqual((untouched, self._found(mod, core)),
                             ([], [("medium", "REVIEW", "data/hulls", ["hull:fort", "modules:1", "variant:fort_std"])]))

    def test_a_partial_file_is_laid_over_vanillas_of_the_same_path(self) -> None:
        for partial, count in (({"removeHints": ["STATION"]}, 1), ({"removeHints": ["STATION"], "addHints": ["SHIP_WITH_MODULES"]}, 0), ({}, 0)):
            with self.subTest(partial=partial), resolved_temp_dir() as root:
                mod, core = self._case(root, "STATION")
                self._skin(core, "fort_x", "fort", removeHints=["CIVILIAN"])
                _write(mod / "data" / "hulls" / "skins" / "fort_x.skin", json.dumps(partial))
                self._variant(core, "fx", "fort_x", [])
                _write(mod / "data" / "variants" / "x" / "fx.variant", '{"modules":[{"WS 1":"part_std"}]}')
                self.assertEqual(len(self._found(mod, core)), count)

    def test_a_merged_skin_keeps_vanillas_hints_and_adds_the_mods(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            self._skin(core, "ox_x", "ox", addHints=["SHIP_WITH_MODULES"])
            _write(core / "data" / "variants" / "ox_std.variant", '{"variantId":"ox_std","hullId":"ox_x","modules":[{"W":"gun"}]}')
            _write(mod / "data" / "hulls" / "skins" / "ox_x.skin", '{"addHints":["CIVILIAN"]}')
            appended = self._found(mod, core)
            self._skin(mod, "ox_x", "ox", removeHints=["CIVILIAN"])
            _write(core / "data" / "hulls" / "skins" / "ox_x.skin", '{"skinHullId":"ox_x","baseHullId":"ox"}')
            self.assertEqual((appended, [f[3][0] for f in self._found(mod, core)]), ([], ["hull:ox_x"]))

    def test_the_skin_nearest_the_ship_has_the_last_word(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, hull="outer")
            self._skin(mod, "inner", "ship", addHints=["STATION"])
            self._skin(mod, "outer", "inner", removeHints=["STATION"])
            self.assertEqual(len(self._found(mod, core)), 1)

    def test_a_module_is_known_by_its_variant_id_not_its_file_name(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            _write(mod / "data" / "variants" / "other_name.variant", '{"variantId":"part_std","hullId":"part","modules":[{"W":"gun"}]}')
            self.assertEqual([f[0] for f in self._found(mod, core)], ["low"])

    def test_the_largest_count_wins_whatever_the_order_and_five_variants_are_named(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root)
            for n in range(6):
                self._variant(mod, f"a{n}", "ship", [{f"WS {k}": "part_std" for k in range(4 if n == 0 else 1)}])
            self.assertEqual([f[3] for f in self._found(mod, core)], [["hull:ship", "modules:4", *(f"variant:a{n}" for n in range(5)), "... 2 more"]])

    def test_malformed_ids_and_a_long_skin_chain_do_not_stop_the_scan(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "STATION")
            for n, spec in enumerate(({"variantId": ["a"]}, {"variantId": {"a": 1}}, {"hullId": ["part"]}, {"hullId": None}, {"modules": [1, {"W": 2}, {"W": " "}]})):
                _write(mod / "data" / "variants" / f"bad{n}.variant", json.dumps({"variantId": f"b{n}", "hullId": "ship", "modules": [{"W": "part_std"}], **spec}))
            self._skin(mod, "odd", "ship", addHints=[1, "STATION"])
            _write(mod / "data" / "hulls" / "skins" / "list.skin", '{"skinHullId":["x"],"baseHullId":["y"]}')
            for n in range(1200):
                self._skin(mod, f"s{n}", f"s{n + 1}" if n < 1199 else "ox")
            self._variant(mod, "long", "s0", [{"W": "part_std"}])
            self.assertEqual([f[3][0] for f in self._found(mod, core)], ["hull:s0"])


if __name__ == "__main__":
    unittest.main()

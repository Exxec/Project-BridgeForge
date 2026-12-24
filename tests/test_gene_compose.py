"""94.G7: one mod from genes of two mods, the departures a design names, and what the probe must then see."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.genome.boot import stage
from bridgeforge.genome.compose import RECORD, ROLES, CompositionError, compose
from bridgeforge.genome.evidence import check
from bridgeforge.probe.probe_expectations import gene_checks
from bridgeforge.scan.scan_json import _parse_json
from tests.bound_runs import make_rig
from tests.support import resolved_temp_dir
from tests.test_vendor_plan import _write

SHIP = '{\n  "hullId": "fx_ship", # the donor\'s comment\n  "style": "MIDLINE",\n  "builtInMods": ["heavyarmor"],\n}\n'


def _core(root: Path) -> Path:
    core = root / "core"
    _write(core / "data/hullmods/hull_mods.csv", "name,id\nArmor,heavyarmor\n")
    _write(core / "data/hulls/ship_data.csv", "name,id\nLasher,lasher\n")
    _write(core / "data/hulls/lasher.ship", {"hullId": "lasher"})
    _write(core / "data/weapons/weapon_data.csv", "name,id\nLaser,taclaser\n")
    _write(core / "data/config/hull_styles.json", {"MIDLINE": {}})
    _write(core / "data/world/factions/independent.faction", {"id": "independent"})
    _write(core / ROLES, {"combatMedium": {"lasher_Standard": 10}})
    return core


def _ships(root: Path) -> None:
    mod = root / "ships" / "working"
    _write(mod / "mod_info.json", {"id": "ships", "name": "Ships", "author": "Ann", "version": "1", "gameVersion": "0.98.5a-RC10"})
    _write(mod / "data/hulls/ship_data.csv", b'name,id,designation\r\nFx,fx_ship,"two\r\nlines"\r\nOther,fx_other,x\r\n')
    _write(mod / "data/hulls/fx_ship.ship", SHIP)
    _write(mod / "data/weapons/weapon_data.csv", "name,id\nGun,fx_gun\n")
    _write(mod / "data/weapons/fx_gun.wpn", {"id": "fx_gun"})
    _write(mod / "data/variants/fx_ship_Std.variant", {"variantId": "fx_ship_Std", "hullId": "fx_ship", "weaponGroups": [{"weapons": {"WS1": "fx_gun"}}]})
    _write(mod / "data/hullmods/hull_mods.csv", "name,id,script\nExtra,fx_extra,data.hullmods.Extra\n")
    _write(mod / "data/hullmods/Extra.java", "package data.hullmods;\npublic class Extra {}\n")


def _tanks(root: Path, *, ident: str = "fx_tanks") -> None:
    mod = root / "tanks" / "working"
    _write(mod / "mod_info.json", {"id": "tanks", "name": "Tanks", "author": "Bob", "version": "2", "gameVersion": "0.98.5a-RC10"})
    _write(mod / "data/hullmods/hull_mods.csv", f"id,name,script\n{ident},Tanks,data.hullmods.Tanks\n")
    _write(mod / "data/hullmods/Tanks.java", 'package data.hullmods;\npublic class Tanks { String a = "food"; }\n')


def _design(root: Path, **changes: object) -> Path:
    design = {"schema": "bridgeforge-composition", "schema_version": 1, "id": "fx_mod", "name": "Fx", "version": "0.1.0",
              "requested_by": "owner 2026-12-23: \"yes\"",
              "genes": [{"mod": "ships", "anchor": "variant:fx_ship_Std"}, {"mod": "tanks", "anchor": "hullmod:fx_tanks"}],
              "departures": [{"kind": "built-in-hull-mod", "hull": "fx_ship", "hullmod": "fx_tanks", "variant": "fx_ship_Std", "why": "asked"},
                             {"kind": "faction-fields", "faction": "independent", "hulls": ["fx_ship"], "weapons": ["fx_gun"],
                              "roles": {"combatMedium": {"fx_ship_Std": 5}}, "why": "asked"}], **changes}
    path = root / "design.json"
    _write(path, json.dumps(design))
    return path


class ComposeTests(unittest.TestCase):
    def _compose(self, root: Path, **changes: object) -> dict:
        _ships(root)
        if not (root / "tanks").exists():
            _tanks(root)
        return compose(_design(root, **changes), root / "out", _core(root), quiet=True)

    def _refused(self, root: Path, reason: str, **changes: object) -> None:
        with self.assertRaisesRegex(CompositionError, reason):
            self._compose(root, **changes)
        self.assertFalse((root / "out").exists())  # nothing is left

    def test_two_mods_genes_and_the_design_make_one_mod(self) -> None:
        with resolved_temp_dir() as root:
            result = self._compose(root)
            mod = Path(result["mod"])
            self.assertEqual((result["verdict"], result["failures"], result["unresolved_in_carrier"]), ("PASS", [], []))
            self.assertEqual(result["departed_files"], ["data/hulls/fx_ship.ship", ROLES, "data/world/factions/independent.faction"])
            ship = (mod / "data/hulls/fx_ship.ship").read_text(encoding="utf-8")
            self.assertEqual(_parse_json(ship)[0]["builtInMods"], ["fx_tanks", "heavyarmor"])
            self.assertIn("# the donor's comment", ship)
            table = (mod / "data/hullmods/hull_mods.csv").read_text(encoding="utf-8")
            self.assertIn("fx_tanks", table)
            self.assertNotIn("fx_extra", table)  # only what the genes hold
            self.assertIn(b'"two\r\nlines"', (mod / "data/hulls/ship_data.csv").read_bytes())  # a row is the donor's, line ends too
            self.assertEqual(json.loads((mod / "data/world/factions/independent.faction").read_text(encoding="utf-8")),
                             {"knownShips": {"hulls": ["fx_ship"]}, "knownWeapons": {"weapons": ["fx_gun"]}})
            credits = (mod / "BRIDGEFORGE_CREDITS.txt").read_text(encoding="utf-8")
            self.assertTrue("Ann" in credits and "Bob" in credits)
            self.assertIn("do not share", json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))["description"])
            gene = json.loads((root / "out" / "gene.json").read_text(encoding="utf-8"))
            proof = json.loads((root / "out" / "set-isolation-proof.json").read_text(encoding="utf-8"))
            self.assertEqual(check(proof, gene, root=mod), [])

    def test_the_boot_gets_what_the_design_promises(self) -> None:
        with resolved_temp_dir() as root:
            self._compose(root)
            staged = stage(root / "out", "carrier", root / "queue", make_rig(root))
            checks = {c["ref"]: c for c in gene_checks(Path(staged["workspace"]) / "working")}
            self.assertEqual(set(checks), {"hullmod:fx_tanks", "fields:independent", "hull:fx_ship"})
            self.assertEqual(checks["hullmod:fx_tanks"]["variant"], "fx_ship_Std")
            self.assertEqual((checks["fields:independent"]["hulls"], checks["fields:independent"]["weapons"]), (["fx_ship"], ["fx_gun"]))
            self.assertEqual(checks["hull:fx_ship"]["weapons"], ["fx_gun"])

    def test_clashes_are_refused_never_renamed(self) -> None:
        with resolved_temp_dir() as root:  # both donors have a class of one name at one path
            self._other(root)
            self._refused(root, "two donors have a different data/hullmods/Extra.java",
                          genes=[{"mod": "ships", "anchor": "hullmod:fx_extra"}, {"mod": "other", "anchor": "hullmod:fx_o"}], departures=[])
        with resolved_temp_dir() as root:  # an id the game has
            _tanks(root, ident="heavyarmor")
            self._refused(root, "heavyarmor", genes=[{"mod": "tanks", "anchor": "hullmod:heavyarmor"}], departures=[])

    @staticmethod
    def _other(root: Path) -> None:
        mod = root / "other" / "working"
        _write(mod / "mod_info.json", {"id": "other", "name": "Other", "version": "1", "gameVersion": "0.98.5a-RC10"})
        _write(mod / "data/hullmods/hull_mods.csv", "name,id,script\nO,fx_o,data.hullmods.Extra\n")
        _write(mod / "data/hullmods/Extra.java", "package data.hullmods;\npublic class Extra { int another; }\n")

    def test_a_departure_may_only_use_what_the_genes_bring(self) -> None:
        build_in = {"kind": "built-in-hull-mod", "hull": "fx_ship", "hullmod": "fx_tanks", "variant": "fx_ship_Std", "why": "x"}
        field = {"kind": "faction-fields", "faction": "independent", "hulls": ["fx_ship"], "roles": {"combatMedium": {"fx_ship_Std": 5}}, "why": "x"}
        for departure, reason in (({**build_in, "hull": "fx_other"}, "hull:fx_other, which no gene"), ({**field, "weapons": ["nope"]}, "weapon:nope"),
                                  ({**field, "faction": "nobody"}, "no data/world/factions/nobody.faction"),
                                  ({**field, "roles": {"nope": {"fx_ship_Std": 1}}}, "no ship role nope"), ({**build_in, "why": ""}, "needs .*why"),
                                  ({"kind": "buff"}, "kind is one of")):
            with self.subTest(reason=reason), resolved_temp_dir() as root:
                self._refused(root, reason, departures=[departure])

    def test_a_design_says_who_asked_and_goes_into_a_new_folder(self) -> None:
        with resolved_temp_dir() as root:
            self._refused(root, "requested_by", requested_by=" ")
            (root / "out").mkdir()
            with self.assertRaisesRegex(CompositionError, "new folder"):
                compose(_design(root), root / "out", root / "core", quiet=True)

    def test_the_record_names_every_gene_and_the_licence(self) -> None:
        with resolved_temp_dir() as root:
            self._compose(root)
            record = json.loads((root / "out" / RECORD).read_text(encoding="utf-8"))
        self.assertIn(("hullmod:fx_tanks", "tanks", "Bob"), [(g["anchor"], g["mod_id"], g["author"]) for g in record["genes"]])
        self.assertIn(record["licence"], ("LOCAL_ONLY", "RELEASABLE"))
        self.assertEqual(len(record["design"]["departures"]), 2)


if __name__ == "__main__":
    unittest.main()

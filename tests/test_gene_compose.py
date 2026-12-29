"""94.G7: one mod from genes of two mods, the departures a design names, and what the probe must then see."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.genome.boot import BootError, stage
from bridgeforge.genome.compose import RECORD, ROLES, CompositionError, compose
from bridgeforge.genome.compose_checks import bad_paths, inside_problems, prove, vanilla_clashes
from bridgeforge.genome.evidence import check, header
from bridgeforge.genome.insertion import InsertionError, check_carrier_boot
from bridgeforge.genome.proof import ProofError, build_carrier, subtract
from bridgeforge.licence_ledger import explicit_entry, licence_allows, release_gate
from bridgeforge.probe.probe_expectations import gene_checks
from bridgeforge.scan.scan_json import _parse_json
from tests.bound_runs import make_rig
from tests.support import resolved_temp_dir
from tests.test_vendor_plan import _write

SHIP = '{\n  "hullId": "fx_ship", # the donor\'s comment\n  "style": "MIDLINE",\n  "builtInMods": ["heavyarmor"],\n}\n'


def _core(root: Path) -> Path:
    core = root / "game" / "starsector-core"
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
    design = {"schema": "bridgeforge-composition", "schema_version": 1, "id": "bf_comp_fx", "name": "Fx", "version": "0.1.0",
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
            self.assertIn("core_sha256", proof["made_against"])  # which game it was judged against (106.3)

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

    def _tanks_with(self, root: Path, files: dict[str, object], info: dict | None = None) -> None:
        _tanks(root)
        for path, content in files.items():
            _write(root / "tanks" / "working" / path, content)
        if info:
            _write(root / "tanks/working/mod_info.json", {"id": "tanks", "name": "Tanks", "version": "2", "gameVersion": "0.98.5a-RC10", **info})

    def test_rows_and_declared_ids_the_game_has_are_refused(self) -> None:
        with resolved_temp_dir() as root:  # a row that would replace the game's food for the whole campaign
            self._tanks_with(root, {"data/campaign/commodities.csv": "name,id\nMine,food\n"})
            _write(_core(root) / "data/campaign/commodities.csv", "name,id\nFood,food\n")
            self._refused(root, "vanilla already has commodity:food")
        for where in ("core", "tanks"):  # a projectile has no anchor, so only its file names it
            with resolved_temp_dir() as root:
                _ships(root)
                shot = {"id": "fx_shot", "x": 1}
                _write(root / "ships/working/data/weapons/fx_gun.wpn", {"id": "fx_gun", "projectileSpecId": "fx_shot"})
                _write(root / "ships/working/data/weapons/proj/a.proj", shot)
                if where == "core":
                    _tanks(root)
                    _write(_core(root) / "data/weapons/proj/b.proj", shot)
                else:
                    self._tanks_with(root, {"data/weapons/weapon_data.csv": "name,id\nTwo,fx_two\n", "data/weapons/proj/b.proj": {**shot, "x": 2},
                                            "data/weapons/fx_two.wpn": {"id": "fx_two", "projectileSpecId": "fx_shot"}})
                genes = [{"mod": "ships", "anchor": "variant:fx_ship_Std"}, {"mod": "tanks", "anchor": "weapon:fx_two" if where == "tanks" else "hullmod:fx_tanks"}]
                with self.assertRaisesRegex(CompositionError, "fx_shot"):
                    compose(_design(root, genes=genes, departures=[]), root / "out", _core(root), quiet=True)

    def test_a_shot_the_game_keeps_with_its_ship_systems_is_a_clash(self) -> None:
        with resolved_temp_dir() as root:  # vanilla's flare_standard is in data/shipsystems/proj (RC8-100, 106.3)
            _ships(root)
            _tanks(root)
            _write(root / "ships/working/data/weapons/fx_gun.wpn", {"id": "fx_gun", "projectileSpecId": "flare_standard"})
            _write(root / "ships/working/data/weapons/proj/mine.proj", {"id": "flare_standard"})
            _write(_core(root) / "data/shipsystems/proj/flare_standard.proj", {"id": "flare_standard"})
            self.assertEqual(vanilla_clashes([], root / "game/starsector-core", root / "ships/working"), ["the .proj id flare_standard"])
            with self.assertRaisesRegex(CompositionError, "flare_standard"):
                compose(_design(root, departures=[]), root / "out", root / "game/starsector-core", quiet=True)

    def test_a_file_that_cannot_be_read_is_a_refusal_that_names_it(self) -> None:
        with resolved_temp_dir() as root:  # the gene is described leniently, its rows are copied strictly
            self._tanks_with(root, {"data/hullmods/hull_mods.csv": b"id,name,script\nfx_tanks,Tanks,data.hullmods.Tanks\nx,\x93old\x94,\n"})
            self._refused(root, r"tanks.working.data.hullmods.hull_mods\.csv is not UTF-8")
        with resolved_temp_dir() as root:
            self._refused(root, "the design's mod nowhere: ", genes=[{"mod": "nowhere", "anchor": "hullmod:fx_tanks"}], departures=[])

    def test_an_unforeseen_read_error_says_what_was_being_done_and_leaves_nothing(self) -> None:
        for error in (ValueError("odd"), zipfile.BadZipFile("odd")):
            with resolved_temp_dir() as root, mock.patch("bridgeforge.genome.proof.build_carrier", side_effect=error):
                self._refused(root, "copying the genes of .*: odd")
            with resolved_temp_dir() as root, mock.patch("bridgeforge.genome.compose.prove", side_effect=error):
                self._refused(root, "composing bf_comp_fx: odd")

    def test_a_class_twice_is_refused_loose_or_in_a_jar(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "m/data/hullmods/Tanks.java", "package data.hullmods;\npublic class Tanks {}\n")
            with zipfile.ZipFile(root / "m/x.jar", "w") as jar:
                jar.writestr("data/hullmods/Tanks.class", b"x")
            self.assertEqual(len(inside_problems(root / "m")), 1)

    def test_a_donors_finding_excuses_only_its_own_lines(self) -> None:
        def scan(root: Path, *_: object) -> SimpleNamespace:
            evidence = {"mod": ["count:2", "Extra.java", "Tanks.java"], "donor": ["count:1", "Extra.java"]}[root.name]
            return SimpleNamespace(findings=[SimpleNamespace(id="loose-script-shadowed-by-jar", file=None, evidence=evidence, explanation="")])

        with resolved_temp_dir() as root, mock.patch("bridgeforge.scan.scanner.scan_mod", scan):
            _write(root / "mod/mod_info.json", {"id": "m"})
            proof, inherited, _undecided = prove(root / "mod", [], _core(root), [], [root / "donor"])
            self.assertEqual(([r["reference"] for r in proof["failures"]], [r["reference"] for r in inherited]), (["Tanks.java"], ["Extra.java"]))

    def test_a_path_out_of_the_mod_is_refused(self) -> None:
        gene = {"members": [{"what": "file", "path": "../../up.png"}, {"what": "csv-row", "path": "a/../../t.csv [x]"}], "needs": {"donor": ["C:/x.png"]}}
        self.assertEqual(len(bad_paths([gene])), 3)
        with resolved_temp_dir() as root:
            _ships(root)
            _write(root / "ships/up.png", "x")
            carrier = {**gene, "identity": "0" * 64, "anchors": ["hull:x"], "kind": "set", "needs": {"mods": [], "donor": []}}
            with self.assertRaises(ProofError):
                build_carrier(root / "ships/working", carrier, root / "dest")
            with self.assertRaises(ProofError):  # it deleted there
                subtract(root / "ships/working", carrier, root / "dest")
            self.assertFalse((root / "dest").exists())

    def test_the_output_is_never_inside_a_mod_or_the_game(self) -> None:
        with resolved_temp_dir() as root:
            _ships(root)
            _tanks(root)
            core = _core(root)
            for out in ("ships/working/new", "game/starsector-core/data/new", "game/new"):
                with self.assertRaisesRegex(CompositionError, "inside a mod or the game"):
                    compose(_design(root), root / out, core, quiet=True)
                self.assertFalse((root / out).exists())

    def test_a_gene_the_probe_cannot_check_is_said(self) -> None:
        with resolved_temp_dir() as root:
            result = self._compose(root, genes=[{"mod": "ships", "anchor": "variant:fx_ship_Std"}, {"mod": "tanks", "anchor": "hullmod:fx_tanks"},
                                                {"mod": "ships", "anchor": "hullmod:fx_extra"}, {"mod": "ships", "anchor": "weapon:fx_gun"}])
            self.assertIn("hullmod:fx_extra", [c["ref"] for c in result["expression_checks"]])
            self.assertEqual(result["expression_unchecked"], ["weapon:fx_gun"])
            self.assertEqual(len(result["genes"]), len(list((root / "out/closure").glob("*.json"))))

    def test_departures_of_the_wrong_shape_or_ship_are_refused(self) -> None:
        fields = {"kind": "faction-fields", "faction": "independent", "hulls": ["fx_ship"], "why": "asked"}
        for weight in ("abc", 0, -5, None, [1], True):
            with resolved_temp_dir() as root:
                self._refused(root, "roles is", departures=[{**fields, "roles": {"combatMedium": {"fx_ship_Std": weight}}}])
        with resolved_temp_dir() as root:
            self._refused(root, "no faction with the id INDEPENDENT", departures=[{**fields, "faction": "INDEPENDENT", "roles": {"combatMedium": {"fx_ship_Std": 5}}}])
        with resolved_temp_dir() as root:
            _ships(root)
            _write(root / "ships/working/data/hulls/fx_other.ship", {"hullId": "fx_other", "style": "MIDLINE"})
            _write(root / "ships/working/data/variants/fx_other_Std.variant", {"variantId": "fx_other_Std", "hullId": "fx_other", "weaponGroups": []})
            self._refused(root, "fx_other_Std is not a variant of fx_ship",
                          genes=[{"mod": "ships", "anchor": a} for a in ("variant:fx_ship_Std", "variant:fx_other_Std")] + [{"mod": "tanks", "anchor": "hullmod:fx_tanks"}],
                          departures=[{"kind": "built-in-hull-mod", "hull": "fx_ship", "hullmod": "fx_tanks", "variant": "fx_other_Std", "why": "asked"}])

    def test_a_missing_library_fails_and_the_rig_must_have_it(self) -> None:
        with resolved_temp_dir() as root:
            self._tanks_with(root, {}, {"dependencies": [{"id": "nolib"}]})
            result = self._compose(root)
            self.assertEqual((result["verdict"], result["dependencies_not_found"], result["needs_mods"]), ("FAIL", ["nolib"], ["nolib"]))
            _write(root / "libs/nolib/mod_info.json", {"id": "nolib", "name": "Lib", "version": "1", "gameVersion": "0.98.5a-RC10"})
            compose(root / "design.json", root / "again", root / "game" / "starsector-core", provider_roots=[root / "libs"], quiet=True)
            with self.assertRaisesRegex(BootError, "nolib"):
                stage(root / "again", "carrier", root / "queue", make_rig(root))

    def test_a_composition_is_one_build_local_only_and_no_proof_of_its_gene(self) -> None:
        with resolved_temp_dir() as root:
            first = self._compose(root)
            again = compose(root / "design.json", root / "again", root / "game" / "starsector-core", quiet=True)
            self.assertEqual(first["tree"], again["tree"])
            _write(root / "policy.json", {"mods": {"Fx": {"local_only": False, "reason": "another mod of that name"}}})
            for policy in (None, root / "policy.json"):
                self.assertFalse(licence_allows("bf_comp_fx", "Fx", "distribute", policy_path=policy)["allowed"])
                self.assertTrue(release_gate("bf_comp_fx", "Fx", policy)["local_only"])
            self.assertIsNone(explicit_entry("bf_comp_fx", "Fy", root / "policy.json"))  # no decision was written
            gene = json.loads((root / "out/gene.json").read_text(encoding="utf-8"))
            _write(root / "out/run.log", "x")
            made = {**header("gene-boot", gene, root=root / "out", inputs=[("boot-log", "run.log")], verdict="PASS"), "boot_half": "carrier"}
            _write(root / "out/boot.json", made)
            with self.assertRaisesRegex(InsertionError, "it booted a composition"):
                check_carrier_boot(root / "out/boot.json", gene, "0.98.5a-RC10")
            _write(root / "out/work/carrier/data/hulls/fx_ship.ship", SHIP)
            with self.assertRaisesRegex(BootError, "changed since it was composed"):
                stage(root / "out", "carrier", root / "queue", make_rig(root))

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
                                  ({**field, "faction": "nobody"}, "no faction with the id nobody"),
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

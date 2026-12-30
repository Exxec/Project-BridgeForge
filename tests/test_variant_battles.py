"""`battle-scenario from-variants`: VoidSmith's fits against a fixed benchmark (ROADMAP-3 110.1)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import unittest
from pathlib import Path

from bridgeforge import battle_scenario as bs
from bridgeforge import battle_variants as bv
from bridgeforge import variant_battles as vb
from bridgeforge.cli import main
from tests.support import link_dir, resolved_temp_dir, write_text as _write

SHIPS = sorted({ship for fleets in vb.read_benchmark("vanilla-1")["sizes"].values() for fleet in fleets for ship in fleet["ships"]})


def fit(name: str, gun: str = "gun", hull: str = "graft", **more: object) -> dict:
    return {"variantId": name, "displayName": name, "hullId": hull, "fluxVents": 1, "fluxCapacitors": 0, "hullMods": ["mod_a"], "wings": ["wing_a"],
            "weaponGroups": [{"mode": "LINKED", "weapons": {"WS 1": gun}}], **more}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class VariantBattleTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = resolved_temp_dir()
        self.root = temp.__enter__()
        self.addCleanup(temp.__exit__, None, None, None)
        core, self.rig = self.root / "core", self.root / "rig"
        for ship in SHIPS:
            _write(core / "data" / "variants" / f"{ship}.variant", json.dumps({"variantId": ship, "hullId": ship.split("_")[0]}))
        _write(core / "data" / "hulls" / "small.ship", '{"hullId": "small", "hullSize": "FRIGATE", "weaponSlots": [{"id": "WS 1"}]}')
        host = self.rig / "mods" / "Host"
        _write(host / "mod_info.json", '{"id": "host", "dependencies": [{"id": "lib"}]}')
        _write(self.rig / "mods" / "Lib" / "mod_info.json", '{"id": "lib", "dependencies": [{"id": "base"}]}')
        _write(self.rig / "mods" / "Base" / "mod_info.json", '{"id": "base"}')
        _write(host / "data" / "hulls" / "graft.ship", '{"hullId": "graft", "hullSize": "DESTROYER", "weaponSlots": [{"id": "WS 1"}, {"id": "WS 2"}],} # as the game allows')
        _write(host / "data" / "hulls" / "skins" / "graft_red.skin", '{"skinHullId": "graft_red", "baseHullId": "graft", "removeWeaponSlots": ["WS 2"]}')
        _write(host / "data" / "weapons" / "weapon_data.csv", "name,id\nGun,gun\nGun 2,gun2\n")
        _write(host / "data" / "hullmods" / "hull_mods.csv", "name,id\nA,mod_a\n")
        _write(host / "data" / "hulls" / "wing_data.csv", "id,variant\nwing_a,x\n")
        _write(self.rig / "mods" / "enabled_mods.json", '{"enabledMods": []}')
        link_dir(core, self.rig / "starsector-core")

    def report(self, name: str, *fits: tuple[float, dict], legality: str = "LEGAL") -> Path:
        rows = []
        for score, variant in fits:
            path = self.root / name / "data" / "variants" / f"{variant['variantId']}.variant"
            _write(path, json.dumps(variant))
            rows.append({"variant": variant["variantId"], "hull": variant["hullId"], "legality": legality, "predicted_score": score,
                         "profile": "TANK", "refined": {"score_before": 5.0}, "file": path.relative_to(self.root / name).as_posix(), "sha256": digest(path)})
        report = self.root / name / "legal-variants.json"
        _write(report, json.dumps({"host": {"mod_id": "host"}, "rows": [{"faction": "f", "variants": rows}],
                                       "inputs": [{"role": "gene", "path": "g", "sha256": "x"}, {"role": "host", "path": "data/hulls/graft.ship", "sha256": digest(self.rig / "mods" / "Host" / "data" / "hulls" / "graft.ship")}]}))
        return report

    def test_the_best_fits_meet_the_same_opponents_as_the_benchmarks_own_ship(self) -> None:
        report = self.report("a", (50.0, fit("low")), (80.0, fit("high", "gun2")), (70.0, fit("twin", "gun2")), (10.0, fit("last", "gun", fluxVents=9)))
        made = vb.build([report], self.rig, top=2, rounds=2)
        self.assertEqual([("BENCHMARK", None), ("high", "high"), ("low", "low")], [(setting["values"]["fit"], setting.get("ship")) for setting in made["settings"]])  # twin is high again
        self.assertEqual("report 1, place 2: predicted 50.0 (before refining 5.0), TANK, for f", made["settings"][2]["note"])
        self.assertEqual((["base", "lib", "host"], "vanilla-1"), (made["mods"], made["benchmark"]))
        self.assertEqual(vb.read_benchmark("vanilla-1")["sizes"]["DESTROYER"], made["fleets"])
        path = self.root / "s.json"
        vb.write(made, path)
        full = bs.read_scenario(path, self.rig)
        placed = bs.install(self.rig, full)
        self.assertEqual({"high", "low"}, {json.loads(file.read_text(encoding="utf-8"))["variantId"] for file in (placed / "data" / "variants").glob("*.variant")})
        bs.put_back(self.rig)

    def test_two_generations_stand_side_by_side_and_a_fit_in_both_is_played_once(self) -> None:
        before, after = self.report("a", (50.0, fit("old")), (40.0, fit("same1", "gun2"))), self.report("b", (90.0, fit("new", fluxVents=5)), (40.0, fit("same2", "gun2")))
        made = vb.build([before, after], self.rig, top=2, rounds=1)
        self.assertEqual(["old", "same1", "new"], [v["variantId"] for v in made["variants"]])
        self.assertRegex(made["settings"][2]["note"], "^report 1, place 2: .*; also report 2, place 2: ")

    def test_a_skin_has_its_base_hulls_size_and_sizes_are_not_mixed(self) -> None:
        hulls = bv.Hulls([self.rig / "mods" / "Host"])
        self.assertEqual([("DESTROYER", {"WS 1", "WS 2"}), ("DESTROYER", {"WS 1"}), None], [hulls.of(name) for name in ("graft", "graft_red", "nobody")])
        report = self.report("a", (50.0, fit("one")), (40.0, fit("two", hull="small")))
        with self.assertRaisesRegex(vb.ScenarioError, "one size; name one with --hull: graft DESTROYER, small FRIGATE"):
            vb.build([report], self.rig)
        self.assertEqual("lasher_Standard", vb.build([report], self.rig, hull="small")["fleets"][0]["ships"][0])
        with self.assertRaisesRegex(vb.ScenarioError, "no file describes hull nobody"):
            vb.build([self.report("b", (1.0, fit("x", hull="nobody")))], self.rig)
        _write(self.rig / "mods" / "Host" / "data" / "hulls" / "drone.ship", '{"hullId": "drone", "hullSize": "FIGHTER", "weaponSlots": [{"id": "WS 1"}]}')
        with self.assertRaisesRegex(vb.ScenarioError, "vanilla-1 has no fleets for a FIGHTER"):
            vb.build([self.report("c", (1.0, fit("y", hull="drone")))], self.rig)

    def test_what_cannot_be_trusted_is_refused(self) -> None:
        good = self.report("a", (50.0, fit("one")))
        other = self.report("b", (50.0, fit("two")))
        _write(other, other.read_text(encoding="utf-8").replace('"host": {"mod_id": "host"}', '"host": {"mod_id": "lib"}'))
        edited = self.report("c", (50.0, fit("three")))
        _write(edited.parent / "data" / "variants" / "three.variant", json.dumps(fit("three", "gun2")))
        outside = self.report("d", (50.0, fit("four")))
        _write(outside, outside.read_text(encoding="utf-8").replace("data/variants/four", "../a/data/variants/one"))
        _write(self.root / "e.json", "{}")
        renamed = self.report("g", (50.0, fit("six")))
        _write(renamed, renamed.read_text(encoding="utf-8").replace('"variant": "six"', '"variant": "seven"'))
        unreadable = self.report("h", (50.0, fit("eight", hullMods=[["a"]])))
        for reports, options, why in (([good, other], {}, "different mods"), ([edited], {}, "changed since"), ([outside], {}, "leads out of its folder"), ([self.root / "e.json"], {}, "not a readable"),
                                      ([self.report("f", (1.0, fit("five")), legality="ILLEGAL")], {}, "no legal variant"), ([good], {"hull": "nobody"}, "no legal variant of nobody"), ([good], {"top": 0}, "--top"), ([good], {"rounds": 0}, "--rounds"),
                                      ([renamed], {}, "is variant six of graft, the report says seven"), ([unreadable], {}, "hullMods must be a list of ids"), ([good], {"rounds": 50}, "about 12 hours"),
                                      ([good], {"rounds": 100}, "battles; at most 400"), ([good], {"benchmark": "../x"}, "no benchmark"), ([good], {"benchmark": "mine"}, "there are: vanilla-1")):
            with self.subTest(why), self.assertRaisesRegex(vb.ScenarioError, why):
                vb.build(reports, self.rig, **options)
        ship = self.rig / "mods" / "Host" / "data" / "hulls" / "graft.ship"
        kept = ship.read_text(encoding="utf-8")
        _write(ship, kept + " ")
        with self.assertRaisesRegex(vb.ScenarioError, "not the one the fits were made for: data/hulls/graft.ship differ"):
            vb.build([good], self.rig)
        _write(ship, kept)
        (self.rig / "mods" / "Base" / "mod_info.json").unlink()
        with self.assertRaisesRegex(vb.ScenarioError, "base is not in the rig; lib needs it"):
            vb.build([good], self.rig)

    def test_a_brought_variant_the_rig_cannot_show_is_named(self) -> None:
        made = vb.build([self.report("a", (50.0, fit("one")))], self.rig)
        bad = fit("wolf_CS", "no_gun", hull="no_hull", hullMods=["no_mod"], wings=["no_wing"])
        path = self.root / "s.json"
        _write(path, json.dumps({**made, "variants": [*made["variants"], bad]}))
        with self.assertRaises(bs.ScenarioError) as raised:
            bs.read_scenario(path, self.rig)
        for why in ("wolf_CS is in a mod already", "no hull no_hull", "no weapon no_gun", "no hull mod no_mod", "no wing no_wing"):
            self.assertIn(why, str(raised.exception))
        unfit = [fit("vents", fluxVents=21), fit("slot", weaponGroups=[{"mode": "LINKED", "weapons": {"WS 9": "gun"}}]), fit("skin", hull="graft_red", weaponGroups=[{"mode": "LINKED", "weapons": {"WS 2": "gun"}}])]
        _write(path, json.dumps({**made, "variants": [*made["variants"], *unfit]}))
        with self.assertRaises(bs.ScenarioError) as raised:
            bs.read_scenario(path, self.rig)
        for why in ("vents: 21 fluxVents, a DESTROYER takes 20", "slot: hull graft has no slot WS 9", "skin: hull graft_red has no slot WS 2"):
            self.assertIn(why, str(raised.exception))
        groups = [{"mode": "LINKED", "weapons": {"WS 1": "gun"}}]
        for variants, why in (("x", "must be a list"), (["x"], "variant 1: it needs a plain"), ([fit("../up")], "plain variantId"), ([fit("a"), fit("A")], "same variantId"), ([fit("a", modules={"M": "b"})], "modules are not supported"),
                              ([fit("a", fluxVents="x")], "fluxVents must be a whole number"), ([fit("a", fluxCapacitors=None)], "fluxCapacitors must be"), ([fit("a", displayName=None)], "displayName must be"),
                              ([fit("a", weaponGroups=None)], "weaponGroups must be"), ([fit("a", weaponGroups=[{"mode": "AUTOFIRE", "weapons": {}}])], "LINKED or ALTERNATING"), ([fit("a", weaponGroups=groups * 2)], "in two weapon groups"),
                              ([fit("a", sMods=[1])], "sMods must be a list of ids"), ([fit("a", wings="w")], "wings must be a list")):
            _write(path, json.dumps({**made, "variants": variants}))
            with self.subTest(why), self.assertRaisesRegex(bs.ScenarioError, why):
                bs.read_scenario(path, None)
        _write(path, json.dumps({**made, "variants": []}))
        with self.assertRaisesRegex(bs.ScenarioError, "no variant one"):
            bs.read_scenario(path, self.rig)
        _write(path, json.dumps({**made, "settings": [made["settings"][0], {"values": {"fit": "x"}, "ship": 1}]}))
        with self.assertRaisesRegex(bs.ScenarioError, "setting 2: ship must be"):
            bs.read_scenario(path, None)

    def test_the_command_writes_a_scenario_once_and_leaves_no_bad_one(self) -> None:
        def said(*words: object) -> tuple[int, str]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(["battle-scenario", "from-variants", *map(str, words)])
            return code, out.getvalue()

        report, to = self.report("a", (50.0, fit("one"))), self.root / "s.json"
        code, text = said(report, "--rig", self.rig, "--to", to, "--rounds", 2)
        self.assertEqual(0, code)
        self.assertIn("1 fit(s) and the benchmark's own ship, 12 battles, at most 30 minutes. Nothing was played.", text)
        self.assertEqual(2, said(report, "--rig", self.rig, "--to", to)[0])
        bad = self.root / "bad.json"
        code, text = said(self.report("b", (50.0, fit("two", "no_gun"))), "--rig", self.rig, "--to", bad)
        self.assertEqual((2, False), (code, bad.exists()))
        self.assertIn("no weapon no_gun", text)
        log = self.root / "T.stdout.log"
        _write(log, "x - BF-BATTLE|BALANCE|fit=one fleet=ALONE left=0.5 enemy_left=0.1")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, main(["battle-scenario", "summary", str(to), str(log)]))
        self.assertTrue(out.getvalue().rstrip().endswith("fit=one: report 1, place 1: predicted 50.0 (before refining 5.0), TANK, for f"), out.getvalue())

    def test_unequal_deployment_points_are_said_beside_the_result(self) -> None:
        log = "\n".join(f"x - BF-BATTLE|POINTS|ours={ours} theirs=10.0\nx - BF-BATTLE|BALANCE|fit={name} fleet=ALONE left=0.5 enemy_left=0.1" for name, ours in (("BENCHMARK", 10.0), ("one", 14.0)))
        rows = bs.read_battles(log + "\nx - BF-BATTLE|BALANCE|fit=one fleet=ALONE left=0.5 enemy_left=0.1")
        self.assertEqual([(10.0, 10.0), (14.0, 10.0), None], [row["points"] for row in rows])
        lines = bs.compare_lines(bs.compare(rows, {"fit": "BENCHMARK"}, {"fit"}))
        self.assertTrue(lines[2].endswith("[14 deployment points against 10]"), lines)
        self.assertNotIn("points", lines[1])


class BenchmarkTests(unittest.TestCase):
    def test_a_benchmark_never_changes_under_its_name(self) -> None:
        """Results of two months are compared by the benchmark's name. To change a fleet, add a file with the next number and its hash here."""
        known = {"vanilla-1": "081f5263b0382ff6"}
        found = {path.stem: hashlib.sha256(json.dumps(json.loads(path.read_text(encoding="utf-8"))["sizes"], sort_keys=True).encode()).hexdigest()[:16] for path in vb.BENCHMARKS.glob("*.json")}
        self.assertEqual(known, found)
        for name in found:
            benchmark = vb.read_benchmark(name)
            self.assertEqual(name, benchmark["name"])
            self.assertEqual({"FRIGATE", "DESTROYER", "CRUISER", "CAPITAL_SHIP"}, set(benchmark["sizes"]))
            for fleets in benchmark["sizes"].values():
                self.assertEqual(1, len({fleet["ships"][0] for fleet in fleets}))  # the first ship is the one a fit replaces

    def test_the_mod_puts_the_ship_only_on_the_tested_side(self) -> None:
        source = (bs.SOURCE / "data" / "scripts" / "bfbattle" / "BfBattlePlugin.java").read_text(encoding="utf-8")
        self.assertRegex(source, re.escape('ours && i == 0 && setting().has("ship") ? setting().getString("ship") : ships.getString(i)'))
        self.assertLess(source.index("BF-BATTLE|POINTS|ours="), source.index('"BF-BATTLE|BALANCE|"'))


if __name__ == "__main__":
    unittest.main()

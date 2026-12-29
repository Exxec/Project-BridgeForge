"""94.G7: a gene edited on purpose, judged from two runs, and a recipe used for a second mod."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.genome.boot import BOOT_KIND
from bridgeforge.genome.compose import CompositionError, compose
from bridgeforge.genome.edit import EditError, _defines, cargo_changes, expectation_problem, verify
from bridgeforge.genome.evidence import check, header
from bridgeforge.genome.recipe import RecipeError, fill, parse_values
from bridgeforge.run_manifest import _tree_hash
from tests.support import resolved_temp_dir
from tests.test_gene_compose import _core as _plain_core
from tests.test_gene_compose import _design, _ships, _tanks
from tests.test_vendor_plan import _write

BUILT_IN = {"kind": "built-in-hull-mod", "hull": "fx_ship", "hullmod": "fx_tanks", "variant": "fx_ship_Std", "why": "asked"}
EDIT = {"kind": "edit", "file": "data/hullmods/Tanks.java", "find": '"food"; }', "replace": '"food"; int half = 1; }', "by": "agent", "why": "asked",
        "expect": {"ref": "hullmod:fx_tanks", "cargo": {"food": {"was": -25, "becomes": -12.5}}}}
LINE = "1 [Thread-2] INFO  probe  - BF-PROBE|0.3.9|gene-expression|{status}|hullmod:fx_tanks|on a fx_ship_Std; cargo at the start, after a day without it, after a day with it: food=100.0->{still}->{after}\n"


def _core(root: Path) -> Path:
    core = _plain_core(root)
    _write(core / "data/campaign/commodities.csv", "name,id\nFood,food\nMetals,metals\n")
    return core


BUILD = "0.98.5a-RC10"


def _run(folder: Path, test_id: str, after: float, *, still: float = 100.0, status: str = "OK", verdict: str = "PASS", more: str = "",
         build: str = BUILD, manifest: dict | None = None, evidence: dict | None = None) -> None:
    """A boot run's evidence, as `gene boot evaluate` writes it."""
    gene, record = (json.loads((folder / name).read_text(encoding="utf-8")) for name in ("gene.json", "composition.json"))
    log, held = f"boot/{test_id}/{test_id}.stdout.log", f"boot/{test_id}/{test_id}.manifest.json"
    _write(folder / log, f"1 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector {build} launcher\n"
           + LINE.format(status=status, still=still, after=after).rstrip("\n") + f"{more}\n")
    mod = folder / "work/carrier"
    staged = _tree_hash(mod)
    _write(folder / held, {"rig_core": "core", "runtime": {"java_version": "25", "probe_config_sha256": test_id},
                           "enabled": [{"id": record["design"]["id"], "staged_sha256": staged}, {"id": "bridgeforge_probe", "staged_sha256": "p"}], **(manifest or {})})
    made = header(BOOT_KIND, gene, root=folder, inputs=[("boot-log", log), ("boot-manifest", held)], verdict=verdict)
    _write(folder / f"boot-carrier-{test_id}.json", {
        **made, "test_id": test_id, "boot_half": "carrier", "mod_id": record["design"]["id"], "composition": record["design"]["id"], "staged_sha256": staged,
        "expression": {"verdict": "OBSERVED", "problems": []}, "gene_checks": record["expression_checks"], **(evidence or {})})


class EditTests(unittest.TestCase):
    def _pair(self, root: Path, *, after: float = 87.5, before: float = 75.0, edit: dict | None = None, **changes: object) -> tuple[Path, Path]:
        _ships(root)
        _tanks(root)
        core = _core(root)
        compose(_design(root, departures=[BUILT_IN]), root / "plain", core, quiet=True)
        compose(_design(root, departures=[BUILT_IN, edit or EDIT], **changes), root / "edited", core, quiet=True)
        _run(root / "plain", "RUN-A", before)
        _run(root / "edited", "RUN-B", after)
        return root / "plain", root / "edited"

    def _verify(self, pair: tuple[Path, Path]) -> dict:
        return verify(pair[0], "RUN-A", pair[1], "RUN-B")

    def test_an_edit_that_did_what_it_said_passes_and_only_its_file_changed(self) -> None:
        with resolved_temp_dir() as root:
            pair = self._pair(root)
            record = json.loads((pair[1] / "composition.json").read_text(encoding="utf-8"))
            self.assertEqual(record["departed_files"], ["data/hullmods/Tanks.java", "data/hulls/fx_ship.ship"])
            result = self._verify(pair)
            self.assertEqual((result["verdict"], result["problems"]), ("PASS", []))
            self.assertEqual([(r["side"], r["measured"]) for r in result["measured"]], [("was", -25.0), ("becomes", -12.5)])
            gene = json.loads((pair[1] / "gene.json").read_text(encoding="utf-8"))
            self.assertEqual(check(json.loads((pair[1] / "gene-edit-RUN-B.json").read_text(encoding="utf-8")), gene, root=pair[1]), [])

    def test_a_wrong_amount_on_either_side_fails(self) -> None:
        for after, before in ((75.0, 75.0), (87.5, 87.5), (90.0, 75.0)):
            with resolved_temp_dir() as root:
                self.assertEqual(self._verify(self._pair(root, after=after, before=before))["verdict"], "FAIL", (after, before))

    def test_a_run_that_shows_nothing_fails(self) -> None:
        for how in ({"status": "INFO"}, {"status": "FAIL"}, {"still": 87.5}):
            with resolved_temp_dir() as root:
                pair = self._pair(root)
                _run(pair[1], "RUN-B", 87.5, **how)  # type: ignore[arg-type]
                self.assertEqual(self._verify(pair)["verdict"], "FAIL", how)

    def test_a_promise_changed_after_the_run_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            pair = self._pair(root, after=80.0)
            path = pair[1] / "composition.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(record["expression_checks"][0]["expect"], EDIT["expect"]["cargo"])  # type: ignore[index]
            record["design"]["departures"][1]["expect"]["cargo"]["food"]["becomes"] = -20
            _write(path, record)
            with self.assertRaisesRegex(EditError, "not what the run was staged with"):
                self._verify(pair)
            record["expression_checks"][0]["expect"]["food"]["becomes"] = -20
            _write(path, record)
            with self.assertRaisesRegex(EditError, "staged with other checks"):
                self._verify(pair)

    def test_a_run_of_another_build_or_with_a_failed_check_is_refused(self) -> None:
        for evidence, reason in (({"staged_sha256": "0" * 64}, "did not boot"), ({"composition": "bf_comp_other"}, "did not boot"),
                                 ({"expression": {"verdict": "FAILED", "problems": []}}, "did not show all"),
                                 ({"expression": {"verdict": "OBSERVED", "problems": ["hull:x: not staged"]}}, "did not show all")):
            with resolved_temp_dir() as root:
                pair = self._pair(root)
                _run(pair[1], "RUN-B", 87.5, evidence=evidence)
                with self.assertRaisesRegex(EditError, reason):
                    self._verify(pair)

    def test_other_conditions_or_an_unnamed_effect_fail(self) -> None:
        probe = [{"id": "bf_comp_fx", "staged_sha256": "x"}, {"id": "bridgeforge_probe", "staged_sha256": "other"}]
        for changes, reason in (({"build": "0.98.5a-RC9"}, "game build"), ({"manifest": {"rig_core": "elsewhere"}}, "core"),
                                ({"manifest": {"enabled": probe}}, "other mods"), ({"manifest": {"runtime": {"java_version": "28"}}}, "Java"),
                                ({"more": " lobster=100.0->100.0->900.0"}, "lobster, which the edit does not mention")):
            with resolved_temp_dir() as root:
                pair = self._pair(root)
                _run(pair[1], "RUN-B", 87.5, **changes)  # type: ignore[arg-type]
                result = self._verify(pair)
                self.assertEqual(result["verdict"], "FAIL")
                self.assertIn(reason, " ".join(result["problems"]))

    def test_another_difference_fails(self) -> None:
        with resolved_temp_dir() as root:
            pair = self._pair(root)
            more = [*json.loads((root / "design.json").read_text(encoding="utf-8"))["departures"],
                    {"kind": "faction-fields", "faction": "independent", "hulls": ["fx_ship"], "roles": {"combatMedium": {"fx_ship_Std": 5}}, "why": "more"}]
            compose(_design(root, departures=more), root / "third", root / "game" / "starsector-core", quiet=True)
            _run(root / "third", "RUN-B", 87.5)
            result = self._verify((pair[0], root / "third"))
            self.assertEqual(result["verdict"], "FAIL")
            self.assertIn("the designs differ in another departure", result["problems"])

    def test_a_changed_mod_log_or_failed_run_is_not_compared(self) -> None:
        with resolved_temp_dir() as root:
            pair = self._pair(root)
            _run(pair[1], "RUN-B", 87.5, verdict="FAIL")
            with self.assertRaisesRegex(EditError, "both must be PASS"):
                self._verify(pair)
            _run(pair[1], "RUN-B", 87.5)
            _write(pair[1] / "boot/RUN-B/RUN-B.stdout.log", LINE.format(status="OK", still=100.0, after=1.0))
            with self.assertRaisesRegex(EditError, "changed since the evidence was made"):
                self._verify(pair)
            _run(pair[1], "RUN-B", 87.5)
            _write(pair[0] / "work/carrier/extra.txt", "x")
            with self.assertRaisesRegex(EditError, "changed since it was composed"):
                self._verify(pair)

    def test_an_edit_that_cannot_be_made_or_verified_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            _ships(root)
            _tanks(root)
            core = _core(root)
            bad = [({"find": "a"}, "times, not once"), ({"file": "data/hullmods/Extra.java"}, "no gene of the design holds"),
                   ({"file": "../design.json"}, "no gene of the design holds"), ({"replace": EDIT["find"]}, "with itself"),
                   ({"expect": {"ref": "hullmod:fx_tanks", "cargo": {"food": {"was": -25, "becomes": -25}}}}, "cannot be verified"),
                   ({"expect": {"ref": "hullmod:other", "cargo": EDIT["expect"]["cargo"]}}, "no gene of the design provides"),  # type: ignore[index]
                   ({"expect": {"ref": "hullmod:fx_tanks", "cargo": {"metals": {"was": -1, "becomes": -2}}}}, "name each"),
                   ({"find": "class Tanks", "replace": "class Vats"}, "defines"),
                   ({"file": "data/hullmods/hull_mods.csv", "find": "fx_tanks,", "replace": "heavyarmor,"}, "defines"),
                   ({"file": "data/hullmods/hull_mods.csv", "find": "Tanks,data", "replace": "Tanks,data.hullmods.Tanks\nheavyarmor,x,data"}, "defines"),
                   # The game drops a row whose line starts with `#` (RC8-47), so the hull would be gone (106.3).
                   ({"file": "data/hulls/ship_data.csv", "find": "Fx,fx_ship", "replace": "#Fx,fx_ship"}, "defines"),
                   ({"file": "data/weapons/fx_gun.wpn", "find": "fx_gun", "replace": "taclaser"}, "defines")]
            for change, reason in bad:
                with self.assertRaisesRegex(CompositionError, reason):
                    compose(_design(root, departures=[BUILT_IN, {**EDIT, **change}]), root / "out", core, quiet=True)
                self.assertFalse((root / "out").exists())

    def test_an_edit_of_a_cell_leaves_what_the_table_defines(self) -> None:
        table = "data/hulls/ship_data.csv"
        text = "name,id,hp\nFx,fx_ship,10\n#Old,fx_old,1\n"
        self.assertEqual(_defines(table, text), _defines(table, text.replace("10", "#20")))
        self.assertNotEqual(_defines(table, text), _defines(table, text.replace("#Old", "Old")))  # back into the game

    def test_expectations_and_amounts(self) -> None:
        self.assertIsNotNone(expectation_problem({"ref": "hullmod:x", "cargo": {"food": {"was": True, "becomes": 2}}}))
        self.assertIsNotNone(expectation_problem({"ref": "hull:x", "cargo": {"food": {"was": 1, "becomes": 2}}}))
        line = "x: food=100.0->100.0->75.0 lobster=100.0->90.0->95.0 ore=100.0->100.0->50.0 (another hull mod under test watches it too)"
        self.assertEqual(cargo_changes(line), {"food": -25.0})


class RecipeTests(unittest.TestCase):
    RECIPE = {"schema": "bridgeforge-composition-recipe", "schema_version": 1, "name": "ship with a hull mod", "parameters": {"ship": "a hull", "weapons": "its weapons"},
              "design": {"schema": "bridgeforge-composition", "schema_version": 1, "id": "bf_comp_{ship}", "name": "Fx", "version": "0.1.0", "requested_by": "owner",
                         "genes": [{"mod": "ships", "anchor": "variant:{ship}_Std"}, {"mod": "tanks", "anchor": "hullmod:fx_tanks"}],
                         "departures": [{**BUILT_IN, "hull": "{ship}", "variant": "{ship}_Std"},
                                        {"kind": "faction-fields", "faction": "independent", "hulls": ["{ship}"], "weapons": ["{weapons}"],
                                         "roles": {"combatMedium": {"{ship}_Std": 5}}, "why": "asked"}]}}

    def test_one_recipe_makes_two_mods_and_the_records_say_so(self) -> None:
        with resolved_temp_dir() as root:
            _ships(root)
            _tanks(root)
            ships, core = root / "ships" / "working", _core(root)
            _write(ships / "data/hulls/fx_other.ship", {"hullId": "fx_other", "style": "MIDLINE"})
            _write(ships / "data/variants/fx_other_Std.variant", {"variantId": "fx_other_Std", "hullId": "fx_other", "weaponGroups": []})
            _write(root / "r.json", self.RECIPE)
            made = [compose(root / "r.json", root / ship, core, quiet=True, values={"ship": ship, "weapons": weapons})
                    for ship, weapons in (("fx_ship", "fx_gun"), ("fx_other", ""))]
            self.assertEqual([m["verdict"] for m in made], ["PASS", "PASS"])
            recipes = [m["design"]["recipe"] for m in made]
            self.assertEqual(recipes[0]["sha256"], recipes[1]["sha256"])
            self.assertEqual(recipes[1]["values"], {"ship": "fx_other", "weapons": ""})
            self.assertEqual(made[1]["design"]["departures"][1]["weapons"], [])
            self.assertEqual(json.loads((Path(made[1]["mod"]) / "data/hulls/fx_other.ship").read_text(encoding="utf-8"))["builtInMods"], ["fx_tanks"])

    def test_values_and_blanks_must_match(self) -> None:
        for values in ({"ship": "x"}, {"ship": "x", "weapons": "", "more": "y"}):
            with self.assertRaisesRegex(RecipeError, "each of the recipe's parameters"):
                fill(self.RECIPE, values)
        with self.assertRaisesRegex(RecipeError, "blanks differ: unused"):
            fill({**self.RECIPE, "parameters": {"ship": "", "weapons": "", "unused": ""}}, {})
        for pairs in (["ship"], ["=x"], ["a=1", "a=2"]):
            with self.assertRaises(RecipeError):
                parse_values(pairs)
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(CompositionError, "nothing to --set"):
                compose(_design(root), root / "out", root, values={"ship": "x"})
            with self.assertRaisesRegex(CompositionError, "may not say it is from a recipe"):
                compose(_design(root, recipe={"name": "x"}), root / "out", root)


if __name__ == "__main__":
    unittest.main()

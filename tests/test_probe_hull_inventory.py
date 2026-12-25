"""Live bug PRB-FIGHTER-01: fighter hulls with blank ship_data hints were deployed as ships."""

import json
import tempfile
import unittest
from pathlib import Path

from bridgeforge.dossier_sections import _hull_inventory as dossier_inventory
from bridgeforge.probe.probe_config import _hull_inventory, build_probe_config


def _mod(root: Path) -> Path:
    hulls = root / "data" / "hulls"
    hulls.mkdir(parents=True)
    (root / "mod_info.json").write_text(json.dumps({"id": "fixture"}), encoding="utf-8")
    (hulls / "ship_data.csv").write_text(
        "name,id,designation,system id,hints\n"
        "Cruiser,fx_cruiser,,,\n"
        "Bomber,fx_bomber,,,\n"          # blank hints: only the .ship says it's a fighter (Exigency's case)
        "Old Wing,fx_hinted,,,FIGHTER\n"
        "Pod,fx_module,,,MODULE\n",
        encoding="utf-8",
    )
    for hull_id, size in (("fx_cruiser", "CRUISER"), ("fx_bomber", "FIGHTER"), ("fx_hinted", "FIGHTER"), ("fx_module", "DEFAULT")):
        # File name deliberately differs from the hullId for one hull: lookups go by the declared hullId.
        name = "renamed_bomber.ship" if hull_id == "fx_bomber" else f"{hull_id}.ship"
        (hulls / name).write_text(json.dumps({"hullId": hull_id, "hullSize": size}), encoding="utf-8")
    return root


class ProbeHullInventoryTests(unittest.TestCase):
    def test_fighters_are_excluded_by_hull_size_even_with_blank_hints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(_hull_inventory(_mod(Path(directory))), ["fx_cruiser"])

    def test_a_ship_that_carries_modules_fights_and_its_module_does_not(self) -> None:
        # 93.11: "MODULE" was looked for as text, so the hint SHIP_WITH_MODULES kept every parent ship out of every live battle
        # (SEEKER's five; 115 hulls of 23 live-validated mods), and PLAY_FIGHTER_OVERLOAD_SOUNDS would have too.
        with tempfile.TemporaryDirectory() as directory:
            root = _mod(Path(directory))
            csv_path = root / "data" / "hulls" / "ship_data.csv"
            csv_path.write_text(csv_path.read_text(encoding="utf-8")
                                + 'Titan,fx_parent,,,"UNBOARDABLE, HIDE_IN_CODEX, SHIP_WITH_MODULES"\n'
                                + "Loud,fx_loud,,,PLAY_FIGHTER_OVERLOAD_SOUNDS\n" + "#Old Titan,fx_cut,,,SHIP_WITH_MODULES\n" + "Arm,fx_arm,,,\n", encoding="utf-8")
            variants = root / "data" / "variants"
            variants.mkdir()
            (variants / "p.variant").write_text(json.dumps({"variantId": "fx_parent_1", "hullId": "fx_parent", "modules": [{"WS1": "fx_arm_1"}]}),
                                                encoding="utf-8")
            (variants / "a_damaged.variant").write_text(json.dumps({"variantId": "fx_parent_dmg", "hullId": "fx_parent"}), encoding="utf-8")
            (variants / "a.variant").write_text(json.dumps({"variantId": "fx_arm_1", "hullId": "fx_arm"}), encoding="utf-8")
            self.assertEqual(_hull_inventory(root), ["fx_arm", "fx_cruiser", "fx_loud", "fx_parent"])
            config = build_probe_config(root)
            counts = dossier_inventory(root)
        self.assertEqual((counts["ship_with_modules_count"], counts["module_hint_count"], counts["fighter_hint_count"]), (1, 1, 1))
        self.assertEqual(config["variants"]["fx_parent"], "fx_parent_1")
        self.assertEqual(config["hulls_sections"], ["fx_arm"])  # it fights with its parent, in no slot of its own
        self.assertNotIn("fx_arm", config["variants"])

    def test_wreck_pieces_are_excluded_by_designation(self) -> None:
        # PRB-DEBRIS-01: SEEKER's "Debris" hulks were deployed as ships and crowded real hulls out.
        with tempfile.TemporaryDirectory() as directory:
            root = _mod(Path(directory))
            csv_path = root / "data" / "hulls" / "ship_data.csv"
            csv_path.write_text(csv_path.read_text(encoding="utf-8") + "Ubique debris,fx_cruiser_hulkA,Debris,,\n", encoding="utf-8")
            (root / "data" / "hulls" / "fx_cruiser_hulkA.ship").write_text(json.dumps({"hullId": "fx_cruiser_hulkA", "hullSize": "CRUISER"}), encoding="utf-8")
            self.assertEqual(_hull_inventory(root), ["fx_cruiser"])


if __name__ == "__main__":
    unittest.main()

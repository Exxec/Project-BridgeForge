"""94.G6: which probe checks a gene gets, how they reach the probe, and how the probe's lines are judged."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from bridgeforge.genome.boot import evaluate, stage
from bridgeforge.genome.expression import CHECK, FAILED, NOT_OBSERVED, OBSERVED, checks, judge
from bridgeforge.probe.probe_config import build_probe_config
from bridgeforge.probe.probe_expectations import EXPECTATIONS_FILE, entity_checks, gene_checks
from bridgeforge.probe.probe_group import merge_configs
from tests.bound_runs import CONTENT_IDS, MENU, PROBE, make_rig
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_gene_boot import CARRIER, _config, _json, boot_run, make_proof
from tests.test_probe_group import _workspace

PROBE_SOURCE = Path(__file__).resolve().parent.parent / "probe-mod" / "src" / "com" / "bridgeforge" / "probe"
TANKS = "hullmod:fx_tanks"


def line(status: str, ref: str, detail: str = "seen") -> str:
    return PROBE + f"BF-PROBE|0.3.7|{CHECK}|{status}|{ref}|{detail}"


def plugin_gene(**changes: object) -> dict:
    return {"anchors": ["combat-plugin:fx_Spawner"], "provides": ["combat-plugin:fx_Spawner", "hull:fx_rock", "hullmod:fx_part"],
            "registrations": [{"locus": "data/config/settings.json#/plugins/fx_Spawner", "statement": "data.scripts.FxSpawner"}],
            "conditions": [{"kind": "checks-for", "subject": "hullmod:fx_trigger"}, {"kind": "guarded-by", "subject": "hullmod:fx_no"}],
            **changes}


class CheckTests(unittest.TestCase):
    def test_a_star_system_and_an_industry_are_checked_wherever_they_are_provided(self) -> None:
        gene = {"anchors": ["star-system:Fx"], "provides": ["industry:fx_yard", "star-system:Fx", "hull:fx_ship"]}
        self.assertEqual(checks(gene), ([{"ref": "industry:fx_yard"}, {"ref": "star-system:Fx"}], []))

    def test_a_hull_mod_watches_the_cargo_its_gene_names_but_not_what_every_fleet_uses(self) -> None:
        gene = {"anchors": [TANKS], "provides": [TANKS, "hullmod:fx_part"],
                "needs": {"vanilla": ["commodity:lobster", "commodity:food", "commodity:supplies", "file x.png"]}}
        self.assertEqual(checks(gene), ([{"ref": TANKS, "cargo": ["food", "lobster"]}], []))  # fx_part is only a part

    def test_a_combat_plugin_gets_its_class_triggers_and_hulls(self) -> None:
        self.assertEqual(checks(plugin_gene()), ([{"ref": "combat-plugin:fx_Spawner", "class": "data.scripts.FxSpawner",
                                                   "triggers": ["fx_trigger"], "hulls": ["fx_rock"]}], []))

    def test_an_anchor_the_probe_cannot_check_is_listed_never_dropped(self) -> None:
        for gene, ref in ((plugin_gene(conditions=[]), "combat-plugin:fx_Spawner"), (plugin_gene(registrations=[]), "combat-plugin:fx_Spawner"),
                          (plugin_gene(provides=["combat-plugin:fx_Spawner"]), "combat-plugin:fx_Spawner"),
                          ({"anchors": ["weapon:fx_gun"], "provides": ["weapon:fx_gun"]}, "weapon:fx_gun")):
            with self.subTest(gene=gene):
                self.assertEqual(checks(gene), ([], [ref]))


class JudgeTests(unittest.TestCase):
    def _judge(self, refs: list[str], *lines: str, unchecked: tuple[str, ...] = (), staged: list[dict] | None = None) -> dict:
        with resolved_temp_dir() as root:
            log = root / "x.log"
            _write(log, "\n".join(lines))
            rows = [{"ref": ref} for ref in refs]
            return judge(log, rows, list(unchecked), rows if staged is None else staged)

    def test_ok_is_observed_and_info_is_not(self) -> None:
        self.assertEqual(self._judge([TANKS], line("OK", TANKS))["verdict"], OBSERVED)
        looked = self._judge([TANKS], line("INFO", TANKS, "food=100.0->100.0"))
        self.assertEqual((looked["verdict"], looked["checks"][TANKS]["lines"]), (NOT_OBSERVED, ["INFO: food=100.0->100.0"]))

    def test_a_fail_line_outweighs_an_ok_line(self) -> None:
        self.assertEqual(self._judge([TANKS], line("FAIL", TANKS), line("OK", TANKS))["verdict"], FAILED)

    def test_every_check_must_be_observed(self) -> None:
        both = self._judge([TANKS, "star-system:Fx"], line("OK", TANKS))
        self.assertEqual((both["verdict"], both["checks"]["star-system:Fx"]["status"]), (NOT_OBSERVED, NOT_OBSERVED))
        self.assertEqual(self._judge([])["verdict"], NOT_OBSERVED)  # nothing checked is not a pass

    def test_an_unchecked_anchor_keeps_the_gene_from_being_observed(self) -> None:
        result = self._judge([TANKS], line("OK", TANKS), unchecked=("weapon:fx_gun",))
        self.assertEqual((result["verdict"], result["checks"][TANKS]["status"]), (NOT_OBSERVED, OBSERVED))

    def test_a_check_the_run_was_not_staged_with_was_not_made(self) -> None:
        for staged in ([], [{"ref": TANKS, "cargo": ["food"]}]):  # an older run, or an older and looser check
            with self.subTest(staged=staged):
                result = self._judge([TANKS], line("OK", TANKS), staged=staged)
                self.assertEqual((result["verdict"], result["checks"][TANKS]["status"]), (NOT_OBSERVED, NOT_OBSERVED))
                self.assertIn("stage and boot", result["problems"][0])

    def test_the_probes_own_trouble_is_reported(self) -> None:
        result = self._judge([TANKS], line("FAIL", CHECK, "java.lang.IllegalStateException: x"))
        self.assertEqual((result["verdict"], result["problems"]), (NOT_OBSERVED, [f"{CHECK}: java.lang.IllegalStateException: x"]))

    def test_another_check_or_another_ref_shows_nothing(self) -> None:
        other = PROBE + f"BF-PROBE|0.3.7|entity-state|OK|{TANKS}|x"
        self.assertEqual(self._judge([TANKS], other, line("OK", "hullmod:fx_tanks2"))["verdict"], NOT_OBSERVED)


class FlowTests(unittest.TestCase):
    def _proof(self, root: Path) -> Path:
        proof = make_proof(root)
        gene = json.loads((proof / "gene.json").read_text(encoding="utf-8"))
        gene["anchors"], gene["needs"]["vanilla"] = [TANKS], ["commodity:food"]
        _json(proof / "gene.json", gene)
        return proof

    def test_stage_gives_a_carrier_its_checks_and_a_subtraction_none(self) -> None:
        with resolved_temp_dir() as root:
            proof, rig = self._proof(root), make_rig(root)
            carrier = Path(stage(proof, "carrier", root / "queue", rig)["workspace"])
            self.assertEqual(gene_checks(carrier / "working"), [{"ref": TANKS, "cargo": ["food"]}])
            self.assertFalse((carrier / "working" / EXPECTATIONS_FILE).exists())  # beside the copy, never in it
            subtraction = Path(stage(proof, "subtraction", root / "queue", rig)["workspace"])
            self.assertFalse((subtraction / EXPECTATIONS_FILE).exists())

    def test_the_checks_reach_the_probe_config_of_a_group_once(self) -> None:
        with resolved_temp_dir() as root:
            working = _workspace(root / "q", "A", "mod_a", "hull_a")
            other = _workspace(root / "q", "B", "mod_b", "hull_b")
            row = {"ref": TANKS, "cargo": ["food"]}
            for mod in (working, other):
                _write((mod.parent if mod.name == "working" else mod) / EXPECTATIONS_FILE, json.dumps({"gene_checks": [row]}))
            self.assertEqual(entity_checks(working), [])  # the file may hold gene checks alone
            configs = [build_probe_config(working), build_probe_config(other)]
            self.assertEqual(configs[0]["gene_checks"], [row])
            self.assertEqual(merge_configs(configs)["gene_checks"], [row])

    def test_a_malformed_check_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            for bad in ({"ref": TANKS}, [{"cargo": []}], [{"ref": "fx_tanks"}], ["x"]):
                with self.subTest(bad=bad):
                    _write(root / "m" / EXPECTATIONS_FILE, json.dumps({"gene_checks": bad}))
                    with self.assertRaisesRegex(ValueError, "kind:id"):
                        gene_checks(root / "m" / "working")

    def _evaluate(self, root: Path, *lines: str) -> dict:
        proof = self._proof(root)
        rig, _ = boot_run(root, proof, "carrier", "EXP-1", [MENU, CONTENT_IDS, *lines], config={**_config(CARRIER, ["fx_ship"]), "gene_checks": [{"ref": TANKS, "cargo": ["food"]}]})
        return evaluate(proof, "carrier", rig, "EXP-1")

    def test_evaluate_records_what_was_seen_in_play(self) -> None:
        with resolved_temp_dir() as root:
            result = self._evaluate(root, line("OK", TANKS, "cargo: food=100.0->98.0"))
            self.assertEqual((result["verdict"], result["expression"]["verdict"], result["provided"][TANKS]), ("PASS", OBSERVED, OBSERVED))
            written = json.loads(Path(result["written"]).read_text(encoding="utf-8"))
            self.assertEqual(written["expression"]["checks"][TANKS]["lines"], ["OK: cargo: food=100.0->98.0"])

    def test_a_gene_that_does_not_work_still_boots(self) -> None:
        for lines, verdict in (([line("FAIL", TANKS)], FAILED), ([], NOT_OBSERVED)):
            with self.subTest(verdict=verdict), resolved_temp_dir() as root:
                result = self._evaluate(root, *lines)
                self.assertEqual((result["verdict"], result["expression"]["verdict"], result["provided"][TANKS]),
                                 ("PASS", verdict, NOT_OBSERVED))


class ProbeSourceTests(unittest.TestCase):
    def test_the_probe_reads_every_kind_and_key_python_writes(self) -> None:
        text = "".join((PROBE_SOURCE / f"{name}.java").read_text(encoding="utf-8")
                       for name in ("GeneChecks", "GeneExpressionProbe", "GeneCombatCheck", "GeneHullCheck"))
        self.assertEqual(set(re.findall(r'ofKind\("([\w-]+)"\)', text)), {"star-system", "industry", "hullmod", "combat-plugin", "fields", "hull"})
        for key in ("ref", "cargo", "class", "triggers", "hulls", "variant", "weapons", "wings"):
            self.assertIn(f'"{key}"', text)
        self.assertIn(f'CHECK = "{CHECK}"', text)


if __name__ == "__main__":
    unittest.main()

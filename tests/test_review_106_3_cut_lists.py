"""ROADMAP-3 106.3, second review of area 5: a check that shows only the first items of a list says how many it left out."""
from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

import bridgeforge
from bridgeforge.baseline import AcceptedKeys, details_by_key, finding_baseline_key, merged_details, new_details
from bridgeforge.checks_index import gather
from bridgeforge.cut_list import SILENT_UNTIL_MARKED, first_items, is_cut_line
from bridgeforge.genome.proof import prove
from bridgeforge.models import Finding
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_review_106_3_gene_proofs import _core, _json, _mod

SHOWN = 10
# Slices that are no list cut in silence: a text shortened, and a list that ends with its own `...`.
OTHER_SLICES = {("scan_compile.py", "message[:400]"), ("scan_text.py", "','.join(header)[:200]"), ("scan_sources.py", "hits[:12]"),
                ("scan_sources.py", "sorted(files)[:6]")}


def _hull(mod: Path, name: str, system: str) -> None:
    _write(mod / "data" / "hulls" / f"{name}.ship", json.dumps({"hullId": name, "spriteName": "", "weaponSlots": []}))
    table = mod / "data" / "hulls" / "ship_data.csv"
    before = table.read_text(encoding="utf-8") if table.is_file() else "name,id,system id\n"
    _write(table, f"{before}{name},{name},{system}\n")


def _finding(ident: str, *evidence: str) -> Finding:
    return Finding(id=ident, category="c", severity="medium", classification="REVIEW", confidence="high", explanation="x", file="f", evidence=list(evidence))


def _accepted(finding: Finding, *, before_the_change: bool = False) -> AcceptedKeys:
    """What a baseline holds after accepting the finding; `before_the_change`: as it was written until 2026-12-29."""
    details = details_by_key([finding])
    if before_the_change:
        details = {key: {name: value for name, value in held.items() if name != "marks_cut"} for key, held in details.items()}
    return AcceptedKeys({finding_baseline_key(finding)}, details)


class HelperTests(unittest.TestCase):
    def test_a_short_list_stays_as_it_is_and_a_longer_one_ends_with_the_rest(self) -> None:
        self.assertEqual((first_items(["a", "b"], 2), first_items(["a", "b", "c"], 2)), (["a", "b"], ["a", "b", "... 1 more"]))
        self.assertTrue(is_cut_line("... 1 more"))
        self.assertFalse(is_cut_line("system:a...b"))

    def test_no_check_cuts_its_evidence_in_silence(self) -> None:
        found = set()
        for path in sorted((Path(bridgeforge.__file__).parent / "scan").glob("scan_*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                named = (isinstance(node, ast.keyword) and node.arg == "evidence") or (
                    isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "evidence" for target in node.targets))
                for part in ast.walk(node.value) if named else ():
                    if isinstance(part, ast.Subscript) and isinstance(part.slice, ast.Slice) and part.slice.lower is None and part.slice.upper is not None:
                        limit = part.slice.upper
                        if (isinstance(limit, ast.Constant)) or (isinstance(limit, ast.Name) and limit.id.isupper()):
                            found.add((path.name, ast.unparse(part)))
        self.assertEqual(found - OTHER_SLICES, set())

    def test_the_checks_that_were_silent_exist(self) -> None:
        self.assertEqual(SILENT_UNTIL_MARKED - set(gather().checks), frozenset())


class CarrierTests(unittest.TestCase):
    def test_a_hull_the_donors_scan_left_out_is_no_fault_of_the_carrier(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(core / "data" / "shipsystems" / "van.system", json.dumps({"id": "van_sys"}))
            for number in range(SHOWN + 2):
                _hull(mod, f"sh{number:02}", "lib_sys")
            evidence = next(f.evidence for f in scan_mod(mod, vanilla_core=core).findings if f.id == "hull-system-missing")
            self.assertEqual((len(evidence), evidence[-1]), (SHOWN + 2, "... 2 more"))
            prove(mod, "hull:sh11", root / "out", vanilla_core=core)
            result = _json(root / "out" / "isolation-proof.json")
            self.assertEqual((result["verdict"], result["failures"]), ("PASS", []), result)
            self.assertIn("hull-system-missing", {row["finding"] for row in result["undecided"]})


class AcceptedTests(unittest.TestCase):
    ROWS = [f"system:s{number}" for number in range(12)]

    def _pair(self, ident: str) -> tuple[Finding, Finding]:
        return _finding(ident, *self.ROWS[:SHOWN]), _finding(ident, *first_items(self.ROWS, SHOWN))

    def test_an_acceptance_from_before_does_not_reopen_for_the_line_alone(self) -> None:
        old, now = self._pair("hull-system-missing")
        self.assertEqual(new_details(now, _accepted(old, before_the_change=True)), [])
        self.assertEqual(new_details(_finding("hull-system-missing", "system:s0", "system:new", "... 2 more"), _accepted(old, before_the_change=True)), ["system:new"])

    def test_a_list_that_grew_past_the_shown_ones_later_is_new(self) -> None:
        old, now = self._pair("hull-system-missing")
        self.assertEqual(new_details(now, _accepted(old)), ["... 2 more"])
        self.assertEqual(new_details(_finding("hull-system-missing", *self.ROWS[:SHOWN], "... 5 more"), _accepted(now)), ["... 5 more (2 when accepted)"])

    def test_a_check_that_always_showed_the_line_is_not_excused(self) -> None:
        old, now = self._pair("content-reference-unresolved")
        self.assertEqual(new_details(now, _accepted(old, before_the_change=True)), ["... 2 more"])

    def test_two_acceptances_of_one_key_know_the_line_only_when_both_do(self) -> None:
        old, now = (next(iter(_accepted(finding, before_the_change=before).details.values())) for finding, before in zip(self._pair("x"), (True, False)))
        self.assertNotIn("marks_cut", merged_details(old, now))
        self.assertTrue(merged_details(now, now)["marks_cut"])


if __name__ == "__main__":
    unittest.main()

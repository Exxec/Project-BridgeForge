"""special-item-number-missing: a blank `order` or `stack size` is a Fatal at start-up (ROADMAP-3 104.30)."""
from __future__ import annotations

import unittest
from pathlib import Path

from bridgeforge.models import ScanResult, TargetProfile
from bridgeforge.scan.scan_special_items import _scan_special_item_numbers
from tests.support import resolved_temp_dir, write_text

HEADER = "name,id,tags,rarity,base price,stack size,cargo space,desc,order\n"


def _evidence(text: str) -> list[str]:
    with resolved_temp_dir() as directory:
        root = Path(directory)
        write_text(root / "data/campaign/special_items.csv", text)
        result = _result(root)
        _scan_special_item_numbers(root, result)
    return [line for finding in result.findings if finding.id == "special-item-number-missing" for line in finding.evidence]


def _result(root: Path) -> ScanResult:
    return ScanResult(input_path=root, target=TargetProfile())


class SpecialItemNumberTests(unittest.TestCase):
    def test_a_blank_order_is_reported(self) -> None:
        # DIAG-SSX1-20261225: JSONObject["order"] is not a number, before the main menu.
        self.assertEqual(_evidence(HEADER + "Coupling,ssx,exotica,,20000,1000,1,text,\n"), ["item:ssx order=blank"])

    def test_text_and_a_blank_stack_size_are_reported(self) -> None:
        self.assertEqual(_evidence(HEADER + "A,a,,,1,,1,text,last\n"), ["item:a order=last", "item:a stack size=blank"])

    def test_a_missing_column_is_reported(self) -> None:
        self.assertEqual(_evidence("name,id,stack size\nA,a,10\n"), ["item:a order=blank"])

    def test_numbers_java_reads_are_not_reported(self) -> None:
        self.assertEqual(_evidence(HEADER + "A,a,,,1, 10 ,1,text,3.5\nB,b,,,1,1f,1,text,-2\n"), [])

    def test_blanks_the_loader_allows_are_not_reported(self) -> None:
        self.assertEqual(_evidence(HEADER + "A,a,,,,10,,text,1\n"), [])

    def test_rows_the_game_drops_or_that_have_no_id_are_not_reported(self) -> None:
        self.assertEqual(_evidence(HEADER + "#A,a,,,1,,1,text,\n,,,,,,,,\n"), [])

    def test_a_mod_without_the_file_has_no_finding(self) -> None:
        with resolved_temp_dir() as directory:
            result = _result(Path(directory))
            _scan_special_item_numbers(Path(directory), result)
        self.assertEqual(result.findings, [])


if __name__ == "__main__":
    unittest.main()

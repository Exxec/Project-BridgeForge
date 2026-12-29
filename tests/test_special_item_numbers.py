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

    def test_a_header_cell_with_spaces_is_the_same_column(self) -> None:
        # The game trims header cells; csv.DictReader does not (review 2026-12-26).
        self.assertEqual(_evidence("name, id ,stack size, order\nA,a,1,2\n"), [])
        self.assertEqual(_evidence("name, id ,stack size, order\nA,a,1,\n"), ["item:a order=blank"])

    def test_a_quote_inside_a_cell_quotes_as_the_game_does(self) -> None:
        header = "name,id,stack size,base price,desc,order\n"
        self.assertEqual(_evidence(header + 'A,a,1,5, "text, more",3\nB,b,1,5,The "big, bad" one,3\n'), [])
        # Curly quotes are letters here: the game makes them straight for rules.csv only (RC8-97).
        self.assertEqual(_evidence(header + 'A,a,1,5,"He said “hi, you” there",3\n'), [])

    def test_a_price_that_is_text_is_reported(self) -> None:
        self.assertEqual(_evidence(HEADER + 'A,a,,,"20,000",1,1,text,1\n'), ["item:a base price=20,000"])

    def test_an_id_of_spaces_is_still_a_row(self) -> None:
        self.assertEqual(_evidence(HEADER + "A, ,,,1,1,1,text,\n"), ["item:(spaces) order=blank"])

    def test_text_python_calls_a_number_and_java_does_not(self) -> None:
        for order in ("nan", "inf", "1_0", "\u0663", "1\u00a0"):
            self.assertEqual(len(_evidence(HEADER + f"A,a,,,1,1,1,text,{order}\n")), 1, order)
        for order in ("NaN", "1e3", "0x1p3", "+.5D"):
            self.assertEqual(_evidence(HEADER + f"A,a,,,1,1,1,text,{order}\n"), [], order)

    def test_a_mod_without_the_file_has_no_finding(self) -> None:
        with resolved_temp_dir() as directory:
            result = _result(Path(directory))
            _scan_special_item_numbers(Path(directory), result)
        self.assertEqual(result.findings, [])


if __name__ == "__main__":
    unittest.main()

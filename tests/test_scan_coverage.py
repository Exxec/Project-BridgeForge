"""scan-coverage (ROADMAP-3 79.1): what a scan really opened, and what nobody looked at."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import cli
from bridgeforge.scan import scan_coverage as sc
from bridgeforge.scan import scanner
from tests.support import resolved_temp_dir


def _mod(root: Path) -> Path:
    files = {
        "mod_info.json": '{"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a"}',
        "data/hulls/a.ship": '{"hullId": "a"}',
        "data/scripts/A.java": "package data.scripts; public class A {}",
        "data/config/custom.lore": "nobody reads this",
        "graphics/a.png": "png",
        "docs/notes.odt": "words",
        "data/hulls/a.ship.pre-bf-fix-x.bak.2": "old",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


class ScanCoverageTests(unittest.TestCase):
    def test_unread_files_are_listed_by_kind_and_reads_name_their_check(self) -> None:
        with resolved_temp_dir() as base:
            report = sc.scan_coverage(_mod(base / "m"))
        unread = {(row["kind"], row["type"]): row["paths"] for row in report["unread"]}
        self.assertEqual(unread, {("game", ".lore"): ["data/config/custom.lore"], ("other", ".odt"): ["docs/notes.odt"],
                                  ("other", ".2"): ["data/hulls/a.ship.pre-bf-fix-x.bak.2"],
                                  ("media", ".png"): ["graphics/a.png"]})
        self.assertEqual((report["files"], report["read"]), (7, 3))
        self.assertIn("data/hulls/a.ship", report["checks"]["_scan_assets"]["paths"])
        self.assertIn("data/scripts/A.java", report["checks"]["_scan_sources"]["paths"])
        self.assertNotIn("other", report["checks"])  # every open was traced to a check
        idle = report["checks_that_read_nothing"]
        self.assertIn("_scan_rules_csv_curly_quotes", idle)  # the mod has no rules.csv
        self.assertIn("_scan_rule_command_not_provided", idle)  # imported inside _scan_mod
        self.assertFalse({"scan_rule_commands", "_scan_compile_check", "_scan_assets"} & set(idle))
        self.assertEqual([row["kind"] for row in report["unread"]], ["game", "other", "other", "media"])

    def test_a_check_that_stops_reading_a_file_shows_as_a_gap(self) -> None:
        with resolved_temp_dir() as base:
            mod = _mod(base / "m")
            (mod / "data" / "campaign").mkdir()
            (mod / "data" / "campaign" / "rules.zzz").write_text("x", encoding="utf-8")

            def reads_it(root: Path, _result: object) -> None:
                (root / "data" / "campaign" / "rules.zzz").read_text(encoding="utf-8")

            before = sc.scan_coverage(mod)
            with mock.patch.object(scanner, "_scan_csv_slash_quote", reads_it):
                after = sc.scan_coverage(mod)
        self.assertIn("data/campaign/rules.zzz", [p for row in before["unread"] for p in row["paths"]])
        self.assertNotIn("data/campaign/rules.zzz", [p for row in after["unread"] for p in row["paths"]])
        self.assertEqual(after["checks"]["reads_it"]["paths"], ["data/campaign/rules.zzz"])

    def test_nothing_is_recorded_outside_the_block_and_an_error_ends_it(self) -> None:
        with resolved_temp_dir() as base:
            mod = _mod(base / "m")
            with sc._recording(mod) as recorder:
                (mod / "mod_info.json").read_text(encoding="utf-8")
            seen = dict(recorder.opened)
            (mod / "data" / "hulls" / "a.ship").read_text(encoding="utf-8")
            self.assertEqual((len(seen), len(recorder.opened)), (1, 1))
            with self.assertRaises(RuntimeError), sc._recording(mod):
                raise RuntimeError("scan failed")
            self.assertIsNone(sc._active)

    def test_the_scan_finds_the_same_with_and_without_the_recorder(self) -> None:
        with resolved_temp_dir() as base:
            mod = _mod(base / "m")
            self.assertEqual(sc.scan_coverage(mod)["findings"], len(scanner.scan_mod(mod).findings))

    def test_the_command_prints_the_gaps_first_and_refuses_a_missing_folder(self) -> None:
        with resolved_temp_dir() as base:
            mod, out, err = _mod(base / "m"), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["scan-coverage", str(mod), "--checks"]), 0)
            text = out.getvalue()
            self.assertIn("Read 3 of 7 file(s)", text)
            self.assertLess(text.index("data/config/custom.lore"), text.index("docs/notes.odt"))
            self.assertIn("No --vanilla-core", text)
            self.assertIn("_scan_sources: ", text)
            with contextlib.redirect_stdout(io.StringIO()) as raw:
                self.assertEqual(cli.main(["scan-coverage", str(mod), "--json"]), 0)
            self.assertEqual(json.loads(raw.getvalue())["mode"], "SCAN_COVERAGE")
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["scan-coverage", str(base / "none")]), 2)
            self.assertIn("does not exist", err.getvalue())


if __name__ == "__main__":
    unittest.main()

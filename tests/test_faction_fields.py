"""faction-required-field-missing (ROADMAP-3 104.38): Antediluvians and Cobalt Arms, RC10M-20261226-G1 and G2."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir, write_text as _write

FINDING = "faction-required-field-missing"
FULL = {"id": "f", "logo": "a.png", "displayName": "F", "displayNameWithArticle": "the F", "names": {"modern": 1}, "portraits": {}}
FOLDER = Path("data") / "world" / "factions"


class FactionFieldTests(unittest.TestCase):
    def _found(self, root: Path, faction: dict, listed: str = "data/world/factions/f.faction", vanilla: dict | None = None) -> list:
        core, mod = root / "core", root / "mod"
        _write(core / FOLDER / "factions.csv", "faction\n" + ("data/world/factions/f.faction\n" if vanilla else ""))
        if vanilla:
            _write(core / FOLDER / "f.faction", json.dumps(vanilla))
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}))
        _write(mod / FOLDER / "factions.csv", f"faction\n{listed}\n")
        _write(mod / FOLDER / "f.faction", json.dumps(faction))
        return [f for f in scan_mod(mod, vanilla_core=core).findings if f.id == FINDING]

    def test_a_faction_without_a_logo_and_article_name_is_critical_and_names_both(self) -> None:
        old = {k: v for k, v in FULL.items() if k not in ("logo", "displayNameWithArticle")}
        with resolved_temp_dir() as root:
            found = self._found(root, old)
        self.assertEqual([(f.severity, f.classification, f.evidence) for f in found],
                         [("critical", "MANUAL", ["missing:logo", "missing:displayNameWithArticle"])])

    def test_a_complete_faction_is_quiet_without_colour_or_crest(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(root, FULL), [])

    def test_a_file_merged_with_the_games_own_or_not_listed_is_quiet(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(root / "merged", {"id": "f"}, vanilla=FULL), [])
            self.assertEqual(self._found(root / "unlisted", {"id": "f"}, listed="data/world/factions/other.faction"), [])


if __name__ == "__main__":
    unittest.main()

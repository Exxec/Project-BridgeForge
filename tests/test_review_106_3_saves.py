"""The save checks reviewed on 2026-12-31 (ROADMAP-3 106.3): one test for each fault repaired."""
from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import cli
from bridgeforge.save import save_removal_plan
from bridgeforge.save.save_compat import check_save_compat
from bridgeforge.save.save_content_compat import check_save_content, removal_safety
from bridgeforge.save.save_inspect import audit_scripts, inspect_save
from bridgeforge.save.save_reader import SaveTruncatedError, root_is_closed
from bridgeforge.save.save_snapshot import SaveSnapshotError, snapshot_restore, snapshot_tag
from tests.support import link_dir, resolved_temp_dir, write_text as _write

DESCRIPTOR = "<SaveGameData><characterName>A</characterName><gameVersion>0.98.5a-RC10</gameVersion></SaveGameData>"
WHOLE = '<CampaignEngine z="0">\n<list>\n<mm.P z="1"></mm.P>\n<st>mm_ship</st>\n</list>\n</CampaignEngine>\n'


def _save(folder: Path, campaign: str) -> Path:
    _write(folder / "descriptor.xml", DESCRIPTOR)
    _write(folder / "campaign.xml", campaign)
    return folder


class CutOffTests(unittest.TestCase):
    def test_no_check_judges_a_plain_save_that_was_cut_off(self) -> None:
        with resolved_temp_dir() as root:
            mod = root / "mod"
            _write(mod / "mod_info.json", '{"id":"mm","name":"M","version":"1","gameVersion":"0.98.5a-RC10"}')
            whole, cut = _save(root / "whole", WHOLE), _save(root / "cut", WHOLE[:WHOLE.index("<mm.P")])
            for check in (check_save_compat, check_save_content, removal_safety, audit_scripts, lambda save, mod: inspect_save(save, mod_dir=mod)):
                with self.subTest(getattr(check, "__name__", "")):
                    check(whole, mod)
                    with self.assertRaises(SaveTruncatedError):
                        check(cut, mod)
            (root / "mods").mkdir()
            with self.assertRaises(SaveTruncatedError):
                save_removal_plan.plan_removal(cut, root / "mods")

    def test_where_a_campaign_ends(self) -> None:
        for text, closed in (("<A></A>\n", True), ("<A/>", True), ('<?xml version="1.0"?>\n<A z="1">x</A>', True), ("<A z='1'/>", True),
                             ("<A><B/>", False), ("<A><B></B>", False), ("<A", False), ("", False)):
            with self.subTest(text):
                self.assertEqual(root_is_closed(text.encode(), text.encode()), closed)

    def test_the_doctors_exit_code_is_the_same_with_json(self) -> None:
        with resolved_temp_dir() as root:
            (root / "mods").mkdir()
            for name, text, code in (("whole", WHOLE.replace("mm.P", "A"), 0), ("cut", "<CampaignEngine>\n<list>\n", 1)):
                save = _save(root / name, text)
                for more in ([], ["--json"]):
                    with self.subTest(name, more=more), contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(["save-doctor", str(save), "--mods", str(root / "mods"), *more]), code)


class PlanTests(unittest.TestCase):
    def test_a_plan_says_what_it_leaves_out(self) -> None:
        rows = [{"state": "DROPPABLE", "class": "a.B", "parent": "l", "line": line, "ref_examples": []} for line in range(25)]
        doctor = {"save": "s", "verdict": "WILL_LIKELY_FAIL", "problems": [], "skipped": ["m: note"]}
        with resolved_temp_dir() as root, mock.patch.object(save_removal_plan, "diagnose", return_value=doctor), \
                mock.patch.object(save_removal_plan, "_rows", return_value=rows), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["save-removal-plan", str(_save(root, WHOLE)), "--mods", str(root)]), 0)
        self.assertIn("and 5 more", out.getvalue())
        self.assertIn("not checked: m: note", out.getvalue())


class SnapshotTests(unittest.TestCase):
    def test_a_linked_saves_folder_is_refused_and_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            player = _save(root / "player" / "saves" / "save_A", WHOLE)
            (root / "core").mkdir()
            (root / "rig").mkdir()
            link_dir(root / "core", root / "rig" / "starsector-core")
            link_dir(player.parent, root / "rig" / "saves")
            for act in (lambda: snapshot_tag(root / "rig", "save_A", "t1"), lambda: snapshot_restore(root / "rig", "t1", replace=True)):
                with self.assertRaisesRegex(SaveSnapshotError, "is a link"):
                    act()
            self.assertEqual((player / "campaign.xml").read_text(encoding="utf-8"), WHOLE)


if __name__ == "__main__":
    unittest.main()

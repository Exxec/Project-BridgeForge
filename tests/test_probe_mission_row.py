"""ROADMAP-3 104.22: a run whose rig copy differs only by the installer's probe mission row is bound; any other difference is not."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.probe.probe_group import _add_probe_mission_to_replacing_members
from bridgeforge.probe.probe_mission_row import MISSION_LIST
from bridgeforge.run_manifest import evaluate_run, prepare_run, read_manifest, release_run
from tests.bound_runs import BASIC_LOG, make_rig, stage
from tests.support import resolved_temp_dir
from tests.test_probe_group import _workspace

SHIPPED = b"mission\r\nconv_one\r\n"


def _evidence(root: Path, *, replaces: bool = True, edit=None, install_row: bool = True) -> dict:
    """The evaluated run of one conversion; `edit(rig copy)` runs after the installer's row and before the launch."""
    working = _workspace(root / "q", "Conv", "conv", "hull_a")
    (working / MISSION_LIST).parent.mkdir(parents=True)
    (working / MISSION_LIST).write_bytes(SHIPPED)
    info = {"id": "conv", **({"replace": [MISSION_LIST]} if replaces else {})}
    (working / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
    rig = make_rig(root, {"bridgeforge-probe": []})
    probe_list = rig / "mods" / "bridgeforge-probe" / MISSION_LIST
    probe_list.parent.mkdir(parents=True)
    probe_list.write_text("mission,\nbfprobe_combat,\n", encoding="utf-8")
    stage(rig, {"conv": root / "q" / "Conv"}, ["bridgeforge-probe"])
    staged = rig / "mods" / "Conv"
    if install_row:
        _add_probe_mission_to_replacing_members(rig, {"conv": staged})
    if edit:
        edit(staged)
    prepare_run(rig, "R-ROW", "campaign", targets=["conv"], expected=["main_menu", "campaign_load"])
    log = rig / "logs" / "R-ROW.stdout.log"
    log.write_text("\n".join(BASIC_LOG) + "\n", encoding="utf-8")
    release_run(rig, "R-ROW")
    return evaluate_run(rig, read_manifest(rig, "R-ROW"), log)


class ProbeMissionRowEvidenceTests(unittest.TestCase):
    def test_the_installers_row_alone_keeps_the_run_bound_and_is_named(self) -> None:
        with resolved_temp_dir() as root:
            evidence = _evidence(root)
        self.assertEqual((evidence["status"], evidence["members"]["conv"]["problems"]), ("ACCEPTABLE", []))
        self.assertIn(MISSION_LIST, evidence["members"]["conv"]["staged_additions"][0])

    def test_an_unedited_copy_names_no_addition(self) -> None:
        with resolved_temp_dir() as root:
            evidence = _evidence(root, install_row=False)
        self.assertEqual(evidence["status"], "ACCEPTABLE")
        self.assertNotIn("staged_additions", evidence["members"]["conv"])

    def _refused(self, **kwargs) -> None:
        with resolved_temp_dir() as root:
            evidence = _evidence(root, **kwargs)
        self.assertEqual(evidence["status"], "REFUSED")
        self.assertEqual(evidence["members"]["conv"]["problems"], ["staged files differ from the candidate working copy"])

    def test_another_changed_file_is_still_refused(self) -> None:
        self._refused(edit=lambda mod: (mod / "data" / "hulls" / "ship_data.csv").write_text("id,hints\nother,\n", encoding="utf-8"))

    def test_an_extra_or_missing_file_is_still_refused(self) -> None:
        self._refused(edit=lambda mod: (mod / "data" / "extra.csv").write_text("id\n", encoding="utf-8"))
        self._refused(edit=lambda mod: (mod / "data" / "hulls" / "ship_data.csv").unlink())

    def test_any_other_change_to_the_mission_list_is_still_refused(self) -> None:
        for content in (SHIPPED + b"bfprobe_combat,\r\nanother\r\n", b"mission\r\nbfprobe_combat,\r\n", SHIPPED + b"another\r\n"):
            with self.subTest(content):
                self._refused(edit=lambda mod, content=content: (mod / MISSION_LIST).write_bytes(content))

    def test_a_mod_that_does_not_replace_the_list_gets_no_exception(self) -> None:
        self._refused(replaces=False, edit=lambda mod: (mod / MISSION_LIST).write_bytes(SHIPPED + b"bfprobe_combat,\r\n"))


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 104.22: a run whose rig copy differs only by the installer's probe mission row is bound; any other difference is not."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from bridgeforge.probe.probe_group import _add_probe_mission_to_replacing_members
from bridgeforge.probe.probe_mission_row import MISSION_LIST
from bridgeforge.run_manifest import evaluate_run, prepare_run, read_manifest, release_run
from tests.bound_runs import BASIC_LOG, make_rig, stage
from tests.support import resolved_temp_dir
from tests.test_probe_group import _workspace

PROBE = "bridgeforge_probe"
SHIPPED = b"mission\r\nconv_one\r\n"


def _evidence(root: Path, *, replaces: bool = True, edit=None, install_row: bool = True, probe_enabled: bool = True, after=None,
              folder: str = "missions") -> dict:
    """The evaluated run of one conversion; `edit(rig copy)` runs after the installer's row and before the launch, `after(root)`
    after the run."""
    shipped_list = f"data/{folder}/mission_list.csv"
    working = _workspace(root / "q", "Conv", "conv", "hull_a")
    (working / shipped_list).parent.mkdir(parents=True)
    (working / shipped_list).write_bytes(SHIPPED)
    info = {"id": "conv", **({"replace": [MISSION_LIST]} if replaces else {})}
    (working / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
    rig = make_rig(root, {"bridgeforge-probe": []})
    (rig / "mods" / "bridgeforge-probe" / "mod_info.json").write_text(json.dumps({"id": PROBE}), encoding="utf-8")
    probe_list = rig / "mods" / "bridgeforge-probe" / MISSION_LIST
    probe_list.parent.mkdir(parents=True)
    probe_list.write_text("mission,\nbfprobe_combat,\n", encoding="utf-8")
    stage(rig, {"conv": root / "q" / "Conv"}, [PROBE] if probe_enabled else [])
    staged = rig / "mods" / "Conv"
    if install_row:
        _add_probe_mission_to_replacing_members(rig, {"conv": staged})
    if edit:
        edit(staged)
    prepare_run(rig, "R-ROW", "campaign", targets=["conv"], expected=["main_menu", "campaign_load"])
    log = rig / "logs" / "R-ROW.stdout.log"
    log.write_text("\n".join(BASIC_LOG) + "\n", encoding="utf-8")
    release_run(rig, "R-ROW")
    if after:
        after(root)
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

    def test_without_the_probe_enabled_the_row_is_refused(self) -> None:
        self._refused(probe_enabled=False)

    def test_a_replacing_mod_that_ships_no_list_is_refused_not_an_error(self) -> None:
        self._refused(folder="other", edit=lambda mod: (mod / "data" / "extra.csv").write_text("id\n", encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "the installer finds another spelling only on a case-insensitive disk")
    def test_the_lists_folder_may_be_spelled_in_another_case(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(_evidence(root, folder="Missions")["status"], "ACCEPTABLE")

    def test_an_edit_after_the_run_is_refused_with_its_own_reason(self) -> None:
        cases = {"working copy": (lambda root: (root / "q" / "Conv" / "working" / MISSION_LIST).write_bytes(b"mission\r\n"), "the working copy changed after"),
                 "rig copy": (lambda root: (root / "rig" / "mods" / "Conv" / MISSION_LIST).write_bytes(SHIPPED), "staged files of conv changed"),
                 "probe list": (lambda root: (root / "rig" / "mods" / "bridgeforge-probe" / MISSION_LIST).write_text("mission,\nother,\n", encoding="utf-8"),
                                "staged files of bridgeforge_probe changed")}
        for label, (after, reason) in cases.items():
            with self.subTest(label), resolved_temp_dir() as root:
                evidence = _evidence(root, after=after)
                self.assertEqual(evidence["status"], "REFUSED")
                self.assertIn(reason, " ".join(evidence["problems"] + evidence["members"]["conv"]["problems"]))
                if label == "working copy":
                    self.assertEqual(len(evidence["members"]["conv"]["problems"]), 1)

    def test_the_run_record_keeps_the_addition(self) -> None:
        from bridgeforge.live.live_trust import write_run_record

        with resolved_temp_dir() as root:
            evidence = _evidence(root)
            record = write_run_record(root / "q", "R-ROW", [root / "q" / "Conv"], triage={}, verdicts={"conv": "PASS"}, evidence=evidence)
            line = json.loads((root / "q" / "Conv" / "reports" / "live_runs.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(record["members"][0]["provenance"], "BOUND")
        self.assertIn(MISSION_LIST, record["members"][0]["staged_additions"][0])
        self.assertEqual(line["staged_additions"], record["members"][0]["staged_additions"])

    def test_a_mod_that_does_not_replace_the_list_gets_no_exception(self) -> None:
        self._refused(replaces=False, edit=lambda mod: (mod / MISSION_LIST).write_bytes(SHIPPED + b"bfprobe_combat,\r\n"))


if __name__ == "__main__":
    unittest.main()

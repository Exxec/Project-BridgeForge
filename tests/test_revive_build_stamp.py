"""ROADMAP-3 item 100.11: revive stamps the target's exact build into gameVersion when only the release candidate differs.

Wide Horizons 1.5.1e (2026-12-17) declared "0.98.5a-RC9"; `revive --vanilla-core <RC10 core> --apply` resolved the target
0.98.5a-RC10 but left RC9: `mod-info-game-version-inexact` passes another RC of the same base version, so its fixer never ran.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.escalation.escalation import list_packets
from bridgeforge.revive import render, revive
from tests.support import resolved_temp_dir
from tests.test_revive_target_92 import _core, _mod

FINDING = "mod-info-game-version-inexact"


def _declared(workspace: Path) -> str:
    return json.loads((workspace / "working" / "mod_info.json").read_text(encoding="utf-8"))["gameVersion"]


class ReviveBuildStampTests(unittest.TestCase):
    def test_an_older_rc_of_the_target_base_is_stamped_with_the_target_build(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC9")
            result = revive(workspace, vanilla_core=core, apply=True, approve=[FINDING])
            declared = _declared(workspace)
            backup = (workspace / "working" / f"mod_info.json.pre-bf-fix-{FINDING}.bak").is_file()
            ledger = (workspace / "reports" / "escalations" / "ledger.jsonl").read_text(encoding="utf-8")
            # The registered scan is the one after the stamp (96.5 P3: it must cover the finished tree).
            registered = [json.loads(path.read_text(encoding="utf-8"))["metadata_parse"]["declared_starsector"]
                          for path in (workspace / "reports").glob("scan-*-revive/bridgeforge.compat.json")]
        self.assertEqual(registered, ["0.98.5a-RC10"])
        self.assertEqual(result["target"], "0.98.5a-RC10")
        self.assertEqual(declared, "0.98.5a-RC10")
        self.assertTrue(backup)
        self.assertEqual([a for a in result["applied"] if a["finding"] == FINDING],
                         [{"finding": FINDING, "files": ["mod_info.json"], "why": "approved (target build stamp, 100.11)"}])
        self.assertEqual(result["build_stamp"], {"from": "0.98.5a-RC9", "to": "0.98.5a-RC10", "state": "APPLIED"})
        self.assertIn(FINDING, ledger)

    def test_a_standing_approval_in_the_queue_policy_stamps_too(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC9")
            (workspace.parent / "AUTOMATION_POLICY.json").write_text(json.dumps({"approved_fixers": {FINDING: "owner standing approval"}}), encoding="utf-8")
            revive(workspace, vanilla_core=core, apply=True)
            self.assertEqual(_declared(workspace), "0.98.5a-RC10")

    def test_without_approval_the_stamp_waits_and_nothing_changes(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC9")
            result = revive(workspace, vanilla_core=core, apply=True)
            declared = _declared(workspace)
        self.assertEqual(declared, "0.98.5a-RC9")
        self.assertEqual(result["build_stamp"]["state"], "AWAITING_APPROVAL")
        self.assertEqual(result["status"], "FIXES_PENDING")  # not UNATTENDED_DONE while the label is short of the target
        self.assertIn("`0.98.5a-RC9` -> `0.98.5a-RC10` not written (AWAITING_APPROVAL)", render(result))
        self.assertNotIn(FINDING, [a["finding"] for a in result["applied"]])

    def test_a_dry_run_reports_the_stamp_and_changes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC9")
            result = revive(workspace, vanilla_core=core, approve=[FINDING])
            declared = _declared(workspace)
        self.assertEqual(declared, "0.98.5a-RC9")
        self.assertEqual(result["build_stamp"], {"from": "0.98.5a-RC9", "to": "0.98.5a-RC10", "state": "READY_NOT_APPLIED"})

    def test_a_target_without_a_release_candidate_stamps_nothing(self) -> None:
        # Only an exact build is a label worth writing: "0.98.5a" names no build.
        with resolved_temp_dir() as root:
            workspace = _mod(root, "0.98.5")
            result = revive(workspace, target="0.98.5a", apply=True, approve=[FINDING])
            declared = _declared(workspace)
        self.assertEqual(declared, "0.98.5")
        self.assertIsNone(result["build_stamp"])

    def test_a_newer_release_candidate_than_the_target_is_never_lowered(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC11")
            result = revive(workspace, vanilla_core=core, apply=True, approve=[FINDING])
            declared = _declared(workspace)
        self.assertEqual(declared, "0.98.5a-RC11")
        self.assertIsNone(result["build_stamp"])
        self.assertEqual(result["status"], "UNATTENDED_DONE")

    def test_a_game_version_the_fixer_cannot_edit_is_reported_refused(self) -> None:
        # The lenient reader sees the key, but the fixer's pattern needs a quoted key: it refuses and the run says so.
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC9")
            path = workspace / "working" / "mod_info.json"
            path.write_text('{id:"mod", name:"Mod", version:"1", gameVersion:"0.98.5a-RC9"}', encoding="utf-8")
            result = revive(workspace, vanilla_core=core, apply=True, approve=[FINDING])
        self.assertEqual(result["build_stamp"]["state"], "FIXER_REFUSED")
        self.assertEqual(result["status"], "FIXES_PENDING")

    def test_a_mod_already_on_the_target_build_is_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.98.5a-RC10")
            result = revive(workspace, vanilla_core=core, apply=True, approve=[FINDING])
        self.assertIsNone(result["build_stamp"])
        self.assertEqual(result["applied"], [])

    def test_a_different_base_goes_through_the_finding_once(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.97a-RC11")
            result = revive(workspace, vanilla_core=core, apply=True, approve=[FINDING])
            declared = _declared(workspace)
        self.assertEqual(declared, "0.98.5a-RC10")
        self.assertEqual([a["why"] for a in result["applied"] if a["finding"] == FINDING], ["approved"])
        self.assertIsNone(result["build_stamp"])

    def test_a_different_base_awaiting_approval_is_the_finding_s_packet_not_a_stamp(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root / "FS" / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            workspace = _mod(root, "0.97a-RC9")
            result = revive(workspace, vanilla_core=core, apply=True)
        self.assertIsNone(result["build_stamp"])
        self.assertIn(FINDING, {p["finding"] for p in result["packets"]})


class WildcardTargetTests(unittest.TestCase):
    """ROADMAP-3 item 100.14: `revive --target 0.98.x` wrote the literal "0.98.x" into gameVersion (the check raises the
    finding for another series, and revive handed the fixer the raw target)."""

    def _revive(self, declared: str, target: str) -> tuple[dict, str, list[dict]]:
        with resolved_temp_dir() as root:
            workspace = _mod(root, declared)
            result = revive(workspace, target=target, apply=True, approve=[FINDING])
            return result, _declared(workspace), [p for p in list_packets(workspace) if p["finding"] == FINDING]

    def test_a_wildcard_target_is_never_written_into_game_version(self) -> None:
        result, declared, packets = self._revive("0.97a-RC11", "0.98.x")
        self.assertEqual(declared, "0.97a-RC11")
        self.assertNotIn(FINDING, [a["finding"] for a in result["applied"]])
        self.assertEqual([p["fixer"]["state"] for p in packets], ["FIXER_REFUSED"])  # the finding stays open, with the reason
        self.assertIn("wildcard", packets[0]["fixer"]["reason"])
        self.assertIn("0.98.5a-RC10", packets[0]["fixer"]["reason"])  # names an exact build to rerun with

    def test_a_wildcard_target_on_another_rc_of_the_series_writes_nothing(self) -> None:
        result, declared, _packets = self._revive("0.98.5a-RC9", "0.98.x")
        self.assertEqual(declared, "0.98.5a-RC9")
        self.assertIsNone(result["build_stamp"])

    def test_an_exact_target_still_rewrites_another_series(self) -> None:
        result, declared, _packets = self._revive("0.97a-RC11", "0.98.5a-RC10")
        self.assertEqual(declared, "0.98.5a-RC10")
        self.assertIn(FINDING, [a["finding"] for a in result["applied"]])


if __name__ == "__main__":
    unittest.main()

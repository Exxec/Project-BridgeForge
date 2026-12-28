"""ROADMAP-3 104.64: `probe-group install` names the mods a member's last pass had and this install lacks."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.probe.last_pass_mods import left_out, left_out_lines
from tests.support import resolved_temp_dir
from tests.support import write_text as _write


def _run(root: Path, test_id: str, enabled: list[str], targets: list[str], verdict: str = "PASS") -> None:
    log = root / "q" / "Nomads" / "reports" / "live_runs.jsonl"
    earlier = log.read_text(encoding="utf-8") if log.is_file() else ""
    _write(log, earlier + json.dumps({"test_id": test_id, "date": "2026-12-22", "verdict": verdict}) + "\n")
    _write(root / "rig" / "logs" / f"{test_id}.manifest.json",
           json.dumps({"enabled": [{"id": mod_id} for mod_id in enabled], "targets": {mod_id: {} for mod_id in targets}}))


class LastPassModsTests(unittest.TestCase):
    def test_names_the_mods_the_last_pass_had(self) -> None:
        with resolved_temp_dir() as root:
            _run(root, "OLD", ["nomads", "older_mod"], ["nomads"])
            _run(root, "G32N", ["lw_lazylib", "nomads", "lw_console", "lunalib"], ["nomads"])
            _run(root, "BAD", ["nomads", "other"], ["nomads"], verdict="FAIL")
            lines = left_out_lines(root / "q", ["Nomads"], root / "rig", ["lw_lazylib", "nomads"])
        self.assertEqual(lines, ["  WARN Nomads: its last pass, G32N, also had lw_console, lunalib; add --also-enable lw_console "
                                 "--also-enable lunalib to test it the same way"])

    def test_is_quiet_when_nothing_is_left_out_or_known(self) -> None:
        with resolved_temp_dir() as root:
            workspace, rig = root / "q" / "Nomads", root / "rig"
            self.assertEqual(left_out(workspace, rig, []), ("", []))  # never run
            _run(root, "SAME", ["nomads"], ["nomads"])
            self.assertEqual(left_out(workspace, rig, ["nomads", "extra"]), ("", []))
            _run(root, "SHARED", ["nomads", "other", "its_library"], ["nomads", "other"])
            self.assertEqual(left_out(workspace, rig, ["nomads"]), ("", []))  # another member may have needed it
            (rig / "logs" / "SHARED.manifest.json").unlink()
            self.assertEqual(left_out(workspace, rig, ["nomads"]), ("", []))


if __name__ == "__main__":
    unittest.main()

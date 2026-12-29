"""ROADMAP-3 104.64: `probe-group install` names the mods a member's last pass had and this install lacks."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge import live_queue, regress
from bridgeforge.probe.last_pass_mods import left_out, left_out_lines, told
from bridgeforge.probe.probe_group import ProbeGroupError, install_group
from tests.support import link_dir, resolved_temp_dir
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


class RepeatTests(unittest.TestCase):
    """129.5: Void-Tec's run of 2026-12-29 lacked Console Commands, which its last pass had, and had to be played again."""

    def _install(self, root: Path, **options) -> dict:
        queue, rig, core = root / "q", root / "rig", root / "core"
        _write(queue / "Nomads" / "working" / "mod_info.json", json.dumps({"id": "nomads", "gameVersion": "0.98a-RC8", "dependencies": [{"id": "lw_lazylib"}]}))
        for mod_id in ("lw_lazylib", "lw_console", "lunalib", "starsector_prepatcher"):
            _write(rig / "mods" / mod_id / "mod_info.json", json.dumps({"id": mod_id}))
        core.mkdir()
        link_dir(core, rig / "starsector-core")
        _run(root, "OLD", ["lw_lazylib", "nomads", "lw_console", "lunalib", "gone_mod", "starsector_prepatcher"], ["nomads"])
        plan = {"groups": [{"group": 1, "members": [{"workspace": "Nomads", "mod_id": "nomads", "dependencies": ["lw_lazylib"]}]}]}
        return install_group(plan, 1, queue, rig, install_probe=False, **options)

    def test_the_mods_of_the_last_pass_are_enabled_again(self) -> None:
        with resolved_temp_dir() as root:
            result = self._install(root)
            warned = left_out_lines(root / "q", ["Nomads"], root / "rig", result["enabled_mods"])
        self.assertEqual(result["as_in_last_pass"], [{"workspace": "Nomads", "test_id": "OLD", "mods": ["lw_console", "lunalib"]}])
        self.assertEqual(result["enabled_mods"], ["lw_lazylib", "nomads", "lw_console", "lunalib", "bridgeforge_probe"])
        self.assertIn("also had gone_mod, starsector_prepatcher;", warned[0])  # gone from the rig, and only for its own launcher

    def test_they_can_be_left_out(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._install(root, repeat_last_pass=False)["enabled_mods"], ["lw_lazylib", "nomads", "bridgeforge_probe"])
        with resolved_temp_dir() as root:
            self.assertEqual(self._install(root, no_lunalib=True)["enabled_mods"], ["lw_lazylib", "nomads", "lw_console", "bridgeforge_probe"])

    def test_a_library_that_only_a_repeated_mod_needs_is_explained(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "libs" / "gone_mod" / "mod_info.json", json.dumps({"id": "gone_mod", "dependencies": [{"id": "nowhere"}]}))
            with self.assertRaisesRegex(ProbeGroupError, "(?s)nowhere.*gone_mod.*--without-last-pass-mods"):
                self._install(root, libs_from=root / "libs")

    def test_a_queue_says_what_was_added_and_what_is_missing(self) -> None:
        with resolved_temp_dir() as root:
            lines = told(root / "q", root / "rig", self._install(root))
        self.assertIn("also enabled as in its last pass, OLD: lw_console, lunalib", lines[0])
        self.assertIn("also had gone_mod", lines[1])
        self.assertEqual(told(root, root, None), [])
        row = {"live": {"verdict": "LIVE_STUCK", "stage": "menu"}, "last_pass_mods": lines}
        for summary in (live_queue._summary, regress._summary):
            self.assertIn("lw_console", summary(row))

    def test_what_was_asked_for_is_not_named_again(self) -> None:
        with resolved_temp_dir() as root:
            result = self._install(root, also_enable=["lw_console"])
        self.assertEqual(result["as_in_last_pass"][0]["mods"], ["lunalib"])
        self.assertEqual(result["enabled_mods"].count("lw_console"), 1)


if __name__ == "__main__":
    unittest.main()

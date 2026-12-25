"""Which launcher a live command starts when none is named (ROADMAP-3 93.42)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.live import live_run
from bridgeforge.probe import probe_record
from bridgeforge.rig.default_launcher import DIRECT_BAT, FRPP_BAT, launcher_for
from bridgeforge.save import save_reload_run
from tests.support import link_dir, resolved_temp_dir


def _rig(base: Path, *, enabled: list[str], frpp: bool = True) -> Path:
    rig, core = base / "_rig", base / "install" / "starsector-core"
    (rig / "mods").mkdir(parents=True)
    core.mkdir(parents=True)
    link_dir(core, rig / "starsector-core")
    (rig / "mods" / "enabled_mods.json").write_text(json.dumps({"enabledMods": enabled}), encoding="utf-8")
    for name in (DIRECT_BAT, *([FRPP_BAT] if frpp else [])):
        (rig / name).write_text("@echo off\r\n", encoding="utf-8")
    return rig


class DefaultLauncherTests(unittest.TestCase):
    def test_a_rig_with_the_launcher_and_prepatcher_enabled_uses_it(self) -> None:
        with resolved_temp_dir() as base:
            self.assertEqual(launcher_for(_rig(base, enabled=["m", "starsector_prepatcher"])), FRPP_BAT)

    def test_without_prepatcher_or_the_launcher_the_plain_one_starts(self) -> None:
        with resolved_temp_dir() as base:
            self.assertEqual(launcher_for(_rig(base / "a", enabled=["m"])), DIRECT_BAT)
            self.assertEqual(launcher_for(_rig(base / "b", enabled=["starsector_prepatcher"], frpp=False)), DIRECT_BAT)
            self.assertEqual(launcher_for(base / "nothing-here"), DIRECT_BAT)

    def test_a_named_launcher_always_wins(self) -> None:
        with resolved_temp_dir() as base:
            self.assertEqual(launcher_for(_rig(base, enabled=["starsector_prepatcher"]), DIRECT_BAT), DIRECT_BAT)

    def test_live_reload_and_smoke_start_the_rigs_default(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base, enabled=["starsector_prepatcher"])
            stuck = live_run.LiveResult("LIVE_STUCK")
            with mock.patch.object(live_run, "_live_run", return_value=stuck) as live, \
                    mock.patch.object(live_run, "with_evidence", side_effect=lambda result, *a, **k: result) as evidence:
                live_run.live_run(rig, "T1")
                self.assertEqual(live.call_args.args[2], FRPP_BAT)
                self.assertEqual(evidence.call_args.args[3], rig / FRPP_BAT)
                with mock.patch.object(save_reload_run, "_reload", return_value=stuck) as reload:
                    save_reload_run.reload_run(rig, "T1-reload")
                self.assertEqual(reload.call_args.args[2], FRPP_BAT)
            boot = {"status": "FAIL", "reason": "stubbed", "log": None}
            with mock.patch("bridgeforge.boot_test.run_boot_test", return_value=boot) as started:
                probe_record.smoke_group(rig)
            self.assertEqual(started.call_args.kwargs["bat_name"], FRPP_BAT)


if __name__ == "__main__":
    unittest.main()

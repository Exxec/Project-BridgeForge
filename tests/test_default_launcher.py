"""Which launcher a live command starts when none is named (ROADMAP-3 93.42)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.live import live_run
from bridgeforge.probe import probe_record
from bridgeforge.rig.default_launcher import DIRECT_BAT, FRPP_BAT, enable_for, launcher_for
from bridgeforge.save import save_reload_run
from tests.support import link_dir, resolved_temp_dir, room_on_disk


def setUpModule() -> None:
    room_on_disk()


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


    def _with_prepatcher(self, rig: Path) -> Path:
        (rig / "mods" / "Prepatcher").mkdir()
        (rig / "mods" / "Prepatcher" / "mod_info.json").write_text('{"id": "starsector_prepatcher"}', encoding="utf-8")
        return rig

    def test_an_unattended_pass_enables_prepatcher_only_for_its_own_launcher(self) -> None:
        with resolved_temp_dir() as base:
            rig = self._with_prepatcher(_rig(base / "a", enabled=[]))
            self.assertEqual(enable_for(rig, None, ["x"]), ["x", "starsector_prepatcher"])
            self.assertEqual(enable_for(rig, FRPP_BAT), ["starsector_prepatcher"])
            self.assertEqual(enable_for(rig, None, ["aotd"]), ["aotd"])  # the set names it already
            self.assertEqual(enable_for(rig, DIRECT_BAT), [])
            self.assertEqual(enable_for(_rig(base / "b", enabled=[]), None), [])  # not installed in the rig
            self.assertEqual(enable_for(self._with_prepatcher(_rig(base / "c", enabled=[], frpp=False)), None), [])

    def test_regress_and_the_live_queue_install_every_group_with_prepatcher(self) -> None:
        from bridgeforge.live_queue import live_queue
        from bridgeforge.regress import run_regression

        plan = {"groups": [{"group": 1, "members": [{"workspace": "A"}]}]}
        with resolved_temp_dir() as base:
            rig = self._with_prepatcher(_rig(base, enabled=[]))
            (base / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            with mock.patch("bridgeforge.probe.probe_group.install_group", side_effect=ValueError("stop")) as install, \
                    mock.patch("bridgeforge.probe.probe_group.plan_groups", return_value=plan), \
                    mock.patch("bridgeforge.regress.Checkpoint") as checkpoint:
                checkpoint.return_value.get.return_value = None
                run_regression(base, rig, base / "r.json", quiet=True, play=mock.Mock(), judge=mock.Mock())
                live_queue(base / "plan.json", base, rig, base / "q.json", quiet=True, play=mock.Mock(), judge=mock.Mock(), record=mock.Mock())
        self.assertEqual([call.kwargs["also_enable"] for call in install.call_args_list], [["starsector_prepatcher"]] * 2)
        self.assertEqual(checkpoint.call_args.args[1]["bat"], FRPP_BAT)


if __name__ == "__main__":
    unittest.main()

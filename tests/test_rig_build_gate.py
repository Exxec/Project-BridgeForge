"""ROADMAP-3 93.4: a rig says which build its core is, and a run on another build than the target needs a reason."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.probe.cmd_probe_group import RUNS_THE_RIG, _refuse_other_build
from bridgeforge.probe.probe_group import ProbeGroupError
from bridgeforge.cli import build_parser
from bridgeforge.rig import rig_doctor
from tests.support import resolved_temp_dir


def _rig(root: Path, build: str | None) -> Path:
    core = root / "rig" / "starsector-core"
    core.mkdir(parents=True)
    if build:
        with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
            jar.writestr("com/fs/starfarer/StarfarerLauncher.class", b"\x01" + build.encode() + b"\x01")
    return core.parent


class RigBuildTests(unittest.TestCase):
    def _state(self, root: Path, build: str | None) -> Path:
        (root / "state").mkdir()
        if build:
            (root / "state/target.json").write_text(json.dumps({"build": build, "core": "x"}), encoding="utf-8")
        return root / "state"

    def test_another_build_is_refused_without_a_reason_and_an_unknown_one_is_only_said(self) -> None:
        for core, target, refused, status in (("0.98.5a-RC10", "0.98.5a-RC10", False, "PASS"), ("0.98a-RC8", "0.98.5a-RC10", True, "WARN"),
                                              (None, "0.98.5a-RC10", False, "SKIPPED"), ("0.98a-RC8", None, False, "SKIPPED")):
            with self.subTest(core=core, target=target), resolved_temp_dir() as root, \
                    mock.patch("bridgeforge.targets.state_dir", return_value=self._state(root, target)), contextlib.redirect_stderr(io.StringIO()) as err:
                rig = _rig(root, core)
                self.assertEqual(rig_doctor._check_rig_build(rig)["status"], status)
                if refused:
                    for reason in (None, "  "):
                        with self.assertRaisesRegex(ProbeGroupError, "core is 0.98a-RC8 and the target is 0.98.5a-RC10"):
                            _refuse_other_build(rig, reason)
                    _refuse_other_build(rig, "the gene bank stays on RC8")
                    self.assertIn("other build allowed: the gene bank stays on RC8", err.getvalue())
                else:
                    _refuse_other_build(rig, None)
                self.assertIn(f"core {core or 'of an unknown build'}, target {target or 'not set'}", err.getvalue())

    def test_a_damaged_target_file_is_a_message_not_a_traceback(self) -> None:
        with resolved_temp_dir() as root:
            state = self._state(root, None)
            (state / "target.json").write_text("{bad", encoding="utf-8")
            with mock.patch("bridgeforge.targets.state_dir", return_value=state):
                self.assertEqual(rig_doctor._check_rig_build(_rig(root, "0.98a-RC8"))["status"], "WARN")
                with self.assertRaisesRegex(ProbeGroupError, "cannot read target"):
                    _refuse_other_build(root / "rig", None)

    def test_every_command_that_runs_the_rig_takes_the_reason(self) -> None:
        needs = {"install": ["1"], "live": ["T-20261224"], "live-queue": ["--plan", "p"], "duel": ["T-20261224"]}
        for command in RUNS_THE_RIG:
            args = build_parser().parse_args(["probe-group", command, *needs.get(command, []), "--other-build", "why"])
            self.assertEqual(args.other_build, "why")


if __name__ == "__main__":
    unittest.main()

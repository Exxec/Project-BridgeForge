"""The probe mission's icon is vanilla art: the public repo never carries it, the release copies it from --core."""

import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.probe.probe_config import _install_probe_mod
from bridgeforge.probe.probe_mod_build import PROBE_MISSION_ICON, RELEASE_RELATIVE, VANILLA_MISSION_ICON, ProbeModBuildError, install_release
from tests.support import resolved_temp_dir


def _repo(root: Path) -> Path:
    mod = root / "probe-mod"
    (mod / "jars").mkdir(parents=True)
    (mod / "mod_info.json").write_text('{"id":"bridgeforge_probe"}', encoding="utf-8")
    (mod / "jars" / "bridgeforge-probe.jar").write_bytes(b"PK")
    mission = mod / "data" / "missions" / "bfprobe_combat"
    mission.mkdir(parents=True)
    (mission / "descriptor.json").write_text('{"icon":"icon.jpg"}', encoding="utf-8")
    return root


class ProbeReleaseIconTests(unittest.TestCase):
    def test_icon_is_copied_from_core(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = _repo(Path(directory) / "repo")
            core = Path(directory) / "core"
            (core / VANILLA_MISSION_ICON).parent.mkdir(parents=True)
            (core / VANILLA_MISSION_ICON).write_bytes(b"vanilla-icon")
            release = Path(install_release(root, core)["release_dir"])
            self.assertEqual((release / PROBE_MISSION_ICON).read_bytes(), b"vanilla-icon")

    def test_missing_icon_without_core_fails_instead_of_shipping_a_fatal_mission(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = _repo(Path(directory) / "repo")
            with self.assertRaises(ProbeModBuildError):
                install_release(root)
            self.assertFalse((root / "probe-mod" / "releases" / "bridgeforge-probe").exists())

    def test_a_checkout_without_the_icon_takes_it_from_the_rigs_core(self) -> None:
        # ROADMAP-3 98.23 b: a fresh clone's release copy has no icon, and the game stopped at startup (WLVAN-A).
        with resolved_temp_dir() as directory:
            root, rig = directory / "repo", directory / "rig"
            mission = (root / RELEASE_RELATIVE / PROBE_MISSION_ICON).parent
            mission.mkdir(parents=True)
            (mission / "descriptor.json").write_text('{"icon":"icon.jpg"}', encoding="utf-8")
            (rig / "mods").mkdir(parents=True)
            with mock.patch("bridgeforge.paths.checkout_root", return_value=root):
                without = _install_probe_mod(rig)
                core_icon = rig / "starsector-core" / VANILLA_MISSION_ICON
                core_icon.parent.mkdir(parents=True)
                core_icon.write_bytes(b"vanilla-icon")
                core_icon.chmod(stat.S_IREAD)
                _install_probe_mod(rig)  # a read-only icon carried over would stop the next install
                result = _install_probe_mod(rig)
                core_icon.chmod(stat.S_IREAD | stat.S_IWRITE)
            installed = rig / "mods" / "bridgeforge-probe" / PROBE_MISSION_ICON
            self.assertEqual(installed.read_bytes(), b"vanilla-icon")
            self.assertFalse((root / RELEASE_RELATIVE / PROBE_MISSION_ICON).exists())  # never into the checkout
        self.assertEqual((without["mission_icon"], result["mission_icon"]), (False, True))


if __name__ == "__main__":
    unittest.main()

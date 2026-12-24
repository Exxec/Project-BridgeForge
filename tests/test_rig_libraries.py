"""ROADMAP-3 93.5: `probe-group install` and `rig-up` copy the libraries a mod needs and the rig lacks, or refuse and say which."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.probe.probe_group import ProbeGroupError, _providers_for, install_group, plan_groups
from bridgeforge.rig import rig_libraries
from bridgeforge.rig.rig_create import RigCreateError
from bridgeforge.rig.rig_libraries import COPYING_DIR, library_lines, missing_libraries
from bridgeforge.rig.rig_up import RigUpError, rig_up
from tests.support import link_dir, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_probe_group import _workspace
from tests.test_rig_create import _core, _libs, _mod


def _linked_rig(root: Path) -> Path:
    rig = root / "rig"
    (rig / "mods").mkdir(parents=True)
    link_dir(_core(root), rig / "starsector-core")
    return rig


def _group(*members: tuple[str, str]) -> dict:
    return {"groups": [{"group": 1, "members": [{"workspace": ws, "mod_id": mod_id, "dependencies": []} for ws, mod_id in members]}]}


def _files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if "starsector-core" not in p.parts)


class InstallTests(unittest.TestCase):
    def test_a_missing_library_and_what_it_needs_are_copied_and_enabled(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["MagicLib"])
            result = install_group(_group(("A", "mod_a")), 1, root / "q", rig, install_probe=False, libs_from=libs)
            copied = sorted(p.name for p in (rig / "mods").iterdir() if p.is_dir())
            leftover = (rig / COPYING_DIR).exists()
        self.assertEqual(copied, ["A", "LazyLib-3.0.0", "MagicLib-1.6.1"])  # the higher MagicLib, not 1.5.6
        self.assertEqual(result["enabled_mods"], ["lw_lazylib", "MagicLib", "mod_a", "bridgeforge_probe"])
        self.assertFalse(leftover)
        lines = "\n".join(library_lines(result["libraries"]))
        self.assertIn("not MagicLib-1.5.6", lines)
        self.assertIn("WARN lw_lazylib: gameVersion 0.98a-RC5 predates", lines)

    def test_a_missing_library_stops_the_install_before_the_rig_changes(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["MagicLib", "nowhere"])
            _write(rig / "saves" / "save_x" / "campaign.xml", "<x/>")
            before = _files(rig)
            for folder, said in ((None, "--libs-from"), (libs, "nowhere"), (root / "absent", "not a folder")):
                with self.subTest(folder=folder), self.assertRaisesRegex(ProbeGroupError, said):
                    install_group(_group(("A", "mod_a")), 1, root / "q", rig, install_probe=False, libs_from=folder)
            after = _files(rig)
        self.assertEqual(after, before)

    def test_a_dependency_on_another_member_is_not_looked_for(self) -> None:
        with resolved_temp_dir() as root:
            rig = _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["mod_b"])
            _workspace(root / "q", "B", "mod_b", "hull_b")
            result = install_group(_group(("A", "mod_a"), ("B", "mod_b")), 1, root / "q", rig, install_probe=False, also_enable=["mod_b"])
        self.assertEqual(result["libraries"], [])

    def test_also_enable_is_copied_too(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a")
            result = install_group(_group(("A", "mod_a")), 1, root / "q", rig, install_probe=False, also_enable=["exotica"], libs_from=libs)
        self.assertEqual([entry["id"] for entry in result["libraries"]], ["lw_lazylib", "MagicLib", "exotica"])


class MissingTests(unittest.TestCase):
    def test_a_library_the_rig_has_need_not_be_in_the_folder_but_its_own_gap_is_found(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = root / "libs", _linked_rig(root)
            _mod(libs, "Top", "top", "1.0", deps=("middle",))
            _mod(libs, "Base", "base", "1.0")
            _mod(rig / "mods", "Middle", "middle", "1.0", deps=("base",))
            found = missing_libraries(rig / "mods", ["top"], {}, libs)
        self.assertEqual([entry["id"] for entry in found], ["top", "base"])

    def test_a_folder_name_another_mod_holds_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            with self.assertRaisesRegex(RigCreateError, "holds another mod"):
                missing_libraries(rig / "mods", ["oldlib"], {"mod_a": "oldLIB"}, libs)
            _mod(rig / "mods", "OldLib", "something_else", "1.0")
            with self.assertRaisesRegex(RigCreateError, "holds another mod"):
                missing_libraries(rig / "mods", ["oldlib"], {}, libs)

    def test_a_copy_that_fails_leaves_no_half_library_in_mods(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            found = missing_libraries(rig / "mods", ["MagicLib"], {}, libs)
            with mock.patch.object(rig_libraries, "_copy_library", side_effect=OSError("disk full")), self.assertRaises(OSError):
                rig_libraries.copy_libraries(found, rig / "mods")
            left = _files(rig)
        self.assertEqual(left, ["mods"])


class RigUpTests(unittest.TestCase):
    def test_rig_up_copies_a_missing_library_and_refuses_without_the_folder(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["MagicLib"])
            doctor = mock.Mock(return_value={"status": "PASS", "checks": []})
            with self.assertRaisesRegex(RigUpError, "MagicLib"):
                rig_up(rig, root / "q", ["mod_a"], doctor=doctor)
            result = rig_up(rig, root / "q", ["mod_a"], libs_from=libs, doctor=doctor)
            enabled = json.loads((rig / "mods" / "enabled_mods.json").read_text(encoding="utf-8"))["enabledMods"]
        self.assertEqual(enabled, ["lw_lazylib", "MagicLib", "mod_a"])
        self.assertEqual([entry["id"] for entry in result["libraries"]], ["lw_lazylib", "MagicLib"])


class PlanTests(unittest.TestCase):
    def test_the_plan_takes_the_higher_of_two_copies_and_reports_a_tie(self) -> None:
        with resolved_temp_dir() as root:
            libs = _libs(root)
            (root / "q").mkdir()
            found, problems = _providers_for(root / "q", ["MagicLib"], [libs])
            self.assertEqual(([p["workspace"] for p in found], problems), (["MagicLib-1.6.1", "LazyLib-3.0.0"], []))
            _mod(libs, "MagicLib-copy", "MagicLib", "1.6.1")
            _, problems = _providers_for(root / "q", ["MagicLib"], [libs])
        self.assertIn("two or more copies", problems[0])

    def test_a_planned_group_installs_with_its_staged_library(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["MagicLib"])
            plan = plan_groups(root / "q", rig, extra_sources=[libs])
            result = install_group(plan, 1, root / "q", rig, install_probe=False, stage=True)
        self.assertEqual(result["libraries"], [])
        self.assertEqual(result["enabled_mods"], ["lw_lazylib", "MagicLib", "mod_a", "bridgeforge_probe"])


if __name__ == "__main__":
    unittest.main()

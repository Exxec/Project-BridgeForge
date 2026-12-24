"""ROADMAP-3 93.5: `probe-group install` and `rig-up` copy the libraries a mod needs and the rig lacks, or refuse and say which."""
from __future__ import annotations

import json
import shutil
import stat
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.probe.probe_group import ProbeGroupError, _providers_for, install_group, lunalib_rule, plan_groups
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

    def test_an_older_rig_copy_and_an_older_plan_do_not_decide_what_is_needed(self) -> None:
        with resolved_temp_dir() as root:
            rig = _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["mod_b"])
            _workspace(root / "q", "B", "mod_b", "hull_b")
            _mod(rig / "mods", "B", "mod_b", "0.9", deps=("oldlib",))  # this install overwrites it
            plan = _group(("A", "mod_a"), ("B", "mod_b"))
            plan["groups"][0]["members"][0]["dependencies"] = ["dropped_since"]
            result = install_group(plan, 1, root / "q", rig, install_probe=False, also_enable=["mod_b"])
            up = rig_up(rig, root / "q", ["mod_a", "mod_b"], doctor=mock.Mock(return_value={"status": "PASS", "checks": []}))
        self.assertEqual(result["enabled_mods"], ["mod_b", "mod_a", "bridgeforge_probe"])
        self.assertEqual(up["libraries"], [])

    def test_a_staged_providers_own_library_is_needed(self) -> None:
        with resolved_temp_dir() as root:
            rig = _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["base"])
            _workspace(root / "q", "Base", "base", "hull_base", deps=["MagicLib"])
            plan = _group(("A", "mod_a"))
            plan["groups"][0]["members"][0]["stage_providers"] = [{"mod_id": "base", "workspace": "Base", "version": ""}]
            with self.assertRaisesRegex(ProbeGroupError, "MagicLib"):
                install_group(plan, 1, root / "q", rig, install_probe=False, stage=True)

    def test_a_failed_copy_leaves_the_saves_where_they_were(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a", deps=["MagicLib"])
            _write(rig / "saves" / "save_x" / "campaign.xml", "<x/>")
            before = _files(rig)
            with mock.patch.object(rig_libraries, "_copy_library", side_effect=RigCreateError("does not hash")), \
                    self.assertRaisesRegex(ProbeGroupError, "does not hash"):
                install_group(_group(("A", "mod_a")), 1, root / "q", rig, install_probe=False, libs_from=libs)
            after = _files(rig)
        self.assertEqual(after, before)

    def test_also_enable_of_an_absent_mod_stops_before_the_rig_changes_but_the_probe_is_on_its_way(self) -> None:
        with resolved_temp_dir() as root:
            rig = _linked_rig(root)
            _workspace(root / "q", "A", "mod_a", "hull_a")
            before = _files(rig)
            with self.assertRaisesRegex(ProbeGroupError, "--also-enable names mods"):
                install_group(_group(("A", "mod_a")), 1, root / "q", rig, install_probe=False, also_enable=["absent"])
            after = _files(rig)
            result = install_group(_group(("A", "mod_a")), 1, root / "q", rig, also_enable=["bridgeforge_probe"])
        self.assertEqual(after, before)
        self.assertEqual(result["enabled_mods"].count("bridgeforge_probe"), 1)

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
                missing_libraries(rig / "mods", ["lw_lazylib"], {"mod_a": "lazylib-3.0.0"}, libs)
            _mod(rig / "mods", "LazyLib-3.0.0", "something_else", "1.0")
            with self.assertRaisesRegex(RigCreateError, "holds another mod"):
                missing_libraries(rig / "mods", ["lw_lazylib"], {}, libs)

    def test_a_copy_that_fails_half_way_leaves_nothing_and_the_next_one_works(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            locked = libs / "MagicLib-1.6.1" / ".git" / "object"
            _write(locked, "x")
            locked.chmod(stat.S_IREAD)  # Windows will not delete it as it is
            found = missing_libraries(rig / "mods", ["MagicLib"], {}, libs)

            def half(source: Path, destination: Path) -> str:
                shutil.copytree(source, destination)
                if source.name.startswith("MagicLib"):
                    raise OSError("disk full")
                return ""

            with mock.patch.object(rig_libraries, "_copy_library", side_effect=half), self.assertRaisesRegex(OSError, "disk full"):
                rig_libraries.copy_libraries(found, rig / "mods")
            left = _files(rig)
            shutil.copytree(libs / "MagicLib-1.6.1", rig / COPYING_DIR / "MagicLib-1.6.1")  # as a killed run leaves it
            rig_libraries.copy_libraries(found, rig / "mods")
            after = sorted(p.name for p in (rig / "mods").iterdir())
            leftover = (rig / COPYING_DIR).exists()
            for path in (locked, rig / "mods" / "MagicLib-1.6.1" / ".git" / "object"):
                path.chmod(stat.S_IREAD | stat.S_IWRITE)  # so the test's own folder can go
        self.assertEqual(left, ["mods"])
        self.assertEqual(after, ["LazyLib-3.0.0", "MagicLib-1.6.1"])
        self.assertFalse(leftover)

    def test_a_copy_the_launcher_would_not_enable_is_passed_over_or_refused(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _mod(libs, "MagicLib-2.0", "MagicLib", "2.0", game_version="0.99a-RC1", deps=("lw_lazylib",))
            _mod(libs, "MagicLib-1.6.1-RC2", "MagicLib", "1.6.1-RC2", deps=("lw_lazylib",))
            found = missing_libraries(rig / "mods", ["MagicLib"], {}, libs)
            with self.assertRaisesRegex(RigCreateError, "different major"):
                missing_libraries(rig / "mods", ["oldlib"], {}, libs)
        self.assertEqual([entry["folder"] for entry in found], ["LazyLib-3.0.0", "MagicLib-1.6.1"])

    def test_a_library_holding_a_link_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            (root / "elsewhere").mkdir()
            link_dir(root / "elsewhere", libs / "LazyLib-3.0.0" / "linked")
            with self.assertRaisesRegex(RigCreateError, "junction/symlink"):
                missing_libraries(rig / "mods", ["lw_lazylib"], {}, libs)

    def test_odd_dependency_lists_and_a_cycle_end(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = root / "libs", _linked_rig(root)
            _write(libs / "Odd" / "mod_info.json", '{"id": "odd", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": true}')
            _mod(libs, "One", "one", "1.0", deps=("two", "odd"))
            _mod(libs, "Two", "two", "1.0", deps=("one",))
            found = missing_libraries(rig / "mods", ["one"], {}, libs)
        self.assertEqual(sorted(entry["id"] for entry in found), ["odd", "one", "two"])

    def test_speedup_is_enabled_so_its_dependency_is_needed(self) -> None:
        with resolved_temp_dir() as root:
            rig = _linked_rig(root)
            _mod(rig / "mods", "SpeedUp", "speedUp", "1.0", deps=("lw_lazylib",))
            with self.assertRaisesRegex(RigCreateError, "lw_lazylib"):
                missing_libraries(rig / "mods", [], {}, None)


class LunaLibTests(unittest.TestCase):
    def test_lunalib_comes_with_graphicslib_when_asked_for_or_used_and_is_named_when_absent(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = root / "libs", _linked_rig(root)
            _mod(libs, "GraphicsLib", "shaderLib", "1.12.1")
            _mod(libs, "LunaLib", "lunalib", "2.0", deps=("lw_lazylib",))
            _mod(libs, "LazyLib", "lw_lazylib", "3.0")

            def ids(asked: bool | None) -> list[str]:
                return [entry["id"] for entry in missing_libraries(rig / "mods", ["shaderLib"], {}, libs, lunalib=asked)]

            forced, unused = ids(True), ids(None)
            with mock.patch("bridgeforge.probe.probe_group.graphicslib_needs_lunalib", return_value=True):
                used, declined = ids(None), ids(False)
                _mod(rig / "mods", "GraphicsLib", "shaderLib", "1.12.1")
                in_rig = missing_libraries(rig / "mods", ["shaderLib"], {}, libs)
                advice = lunalib_rule(["shaderLib"], {"shaderLib": "GraphicsLib"}, rig / "mods")[2]
        self.assertEqual((forced, used), (["shaderLib", "lw_lazylib", "lunalib"],) * 2)
        self.assertEqual((unused, declined), (["shaderLib"], ["shaderLib"]))
        self.assertEqual([entry["id"] for entry in in_rig], ["lw_lazylib", "lunalib"])
        self.assertIn("the rig has no LunaLib", advice or "")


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

    def test_a_provider_named_to_rig_up_brings_its_dependency(self) -> None:
        with resolved_temp_dir() as root:
            libs, rig = _libs(root), _linked_rig(root)
            _mod(rig / "mods", "Exotica", "exotica", "2.1.1", deps=("MagicLib",))
            result = rig_up(rig, root / "q", ["exotica"], libs_from=libs, doctor=mock.Mock(return_value={"status": "PASS", "checks": []}))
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
            _mod(root / "older", "MagicLib", "MagicLib", "1.2.0")
            _, fallback = _providers_for(root / "q", ["MagicLib"], [libs, root / "older"])
        self.assertIn("two or more copies", problems[0])
        self.assertIn("two or more copies", fallback[0])  # an older copy elsewhere does not settle the tie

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

import tempfile
import os
import unittest
from pathlib import Path

from bridgeforge.copy_drift import compare_copies
from bridgeforge.cli import main


def _make_mod(root: Path, mod_id: str = "fixture") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "mod_info.json").write_text('{"id":"%s"}' % mod_id, encoding="utf-8")
    (root / "data" / "scripts").mkdir(parents=True)
    (root / "data" / "scripts" / "Plugin.java").write_text("class Plugin {}", encoding="utf-8")
    (root / "jars").mkdir()
    (root / "jars" / "mod.jar").write_bytes(b"jar-bytes")
    (root / "runtime_settings.json").write_text('{"enabled":true}', encoding="utf-8")
    return root


class CopyDriftTests(unittest.TestCase):
    def test_identical_copies_report_no_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "mods" / "MyMod")
            result = compare_copies(working.parent, deployed.parent)
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(result["drift_count"], 0)

    def test_detects_missing_different_and_extra(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "MyMod")
            # missing in deployed
            (working / "data" / "scripts" / "Extra.java").write_text("class Extra {}", encoding="utf-8")
            # different content, working newer
            (working / "jars" / "mod.jar").write_bytes(b"jar-bytes-updated")
            # extra in deployed only
            (deployed / "data" / "scripts" / "OnlyDeployed.java").write_text("class OnlyDeployed {}", encoding="utf-8")
            # Explicit mtimes exercise every direction without relying on filesystem clock resolution.
            for working_time, deployed_time, expected in ((200, 100, "working"), (100, 200, "deployed"), (100, 100, "equal")):
                with self.subTest(newer_side=expected):
                    os.utime(working / "jars" / "mod.jar", (working_time, working_time))
                    os.utime(deployed / "jars" / "mod.jar", (deployed_time, deployed_time))
                    result = compare_copies(working, deployed)
                    self.assertEqual(result["status"], "DRIFT")
                    self.assertIn("data/scripts/Extra.java", result["missing_in_deployed"])
                    self.assertIn("data/scripts/OnlyDeployed.java", result["extra_in_deployed"])
                    different = {item["path"]: item["newer_side"] for item in result["different"]}
                    self.assertEqual(different["jars/mod.jar"], expected)

    def test_detects_root_runtime_payload_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "MyMod")
            (deployed / "runtime_settings.json").unlink()
            result = compare_copies(working, deployed)
            self.assertIn("runtime_settings.json", result["missing_in_deployed"])

    def test_ignores_backup_and_report_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "MyMod")
            (working / "jars" / "mod.jar.pre-fix.bak").write_bytes(b"old")
            (working / "jars" / "mod.jar.orig-backup").write_bytes(b"old2")
            (working / "reports").mkdir()
            (working / "reports" / "notes.txt").write_text("n", encoding="utf-8")
            (working / "src.zip").write_bytes(b"z")
            result = compare_copies(working, deployed)
            self.assertEqual(result["status"], "PASS")

    def test_missing_mod_info_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "working").mkdir()
            (root / "deployed").mkdir()
            with self.assertRaises(ValueError):
                compare_copies(root / "working", root / "deployed")

    def test_cli_exit_code_reflects_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "MyMod")
            self.assertEqual(main(["copy-drift", str(working), str(deployed)]), 0)
            (working / "data" / "scripts" / "Extra.java").write_text("class Extra {}", encoding="utf-8")
            self.assertEqual(main(["copy-drift", str(working), str(deployed), "--json"]), 1)


class CustomTopFolderTests(unittest.TestCase):
    def test_a_mod_specific_top_level_folder_ships_and_tool_folders_do_not(self) -> None:
        # GRP-3 (2026-09-27): Flux Reticle's sprites live in sun_fr/graphics/; leaving them out crashed startup.
        from bridgeforge.copy_drift import _collect

        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory)
            for relative in ("mod_info.json", "sun_fr/graphics/half.png", "data/config/settings.json",
                             "scratch/old.txt", "out/production/X.class", "disabled_files/Old.java", ".git/HEAD",
                             "src/Main.java", "reports/REVIVAL_REPORT.md", "sun_fr/graphics/half.png.bak"):
                (mod / relative).parent.mkdir(parents=True, exist_ok=True)
                (mod / relative).write_text("x", encoding="utf-8")
            files = sorted(_collect(mod))
        self.assertEqual(files, ["data/config/settings.json", "mod_info.json", "sun_fr/graphics/half.png"])

    def test_every_root_file_ships_except_backups(self) -> None:
        # GRP-7 (2026-09-27): Transfer All Items loads "transfer_all_items_settings.json.default" from its root;
        # the old *.json-style allowlist dropped it and the game stopped with a Fatal at startup.
        from bridgeforge.copy_drift import _collect

        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory)
            for name in ("mod_info.json", "transfer_all_items_settings.json.default", "readme.txt", "old.bak", "Thumbs.db"):
                (mod / name).write_text("x", encoding="utf-8")
            files = sorted(_collect(mod))
        self.assertEqual(files, ["mod_info.json", "readme.txt", "transfer_all_items_settings.json.default"])


class CapitalisedDataFolderTests(unittest.TestCase):
    # 2026-10-04: Faction Relationships Uniquified ships Data/ (capital D); on Windows it was walked as data/ and Data/.
    def test_a_capitalised_data_folder_is_listed_once(self) -> None:
        import tempfile

        from bridgeforge.copy_drift import _collect

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Data" / "campaign").mkdir(parents=True)
            (root / "Data" / "campaign" / "rules.csv").write_text("id\n", encoding="utf-8")
            (root / "mod_info.json").write_text('{"id": "fx"}', encoding="utf-8")
            files = sorted(_collect(root))
        self.assertEqual(files, ["Data/campaign/rules.csv", "mod_info.json"])


def _tree(root: Path, *relatives: str) -> Path:
    for relative in relatives:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text("x", encoding="utf-8")
    return root


class NestedExclusionTests(unittest.TestCase):
    # ROADMAP-3 104.9 (2026-12-19): IndEvo 5.1.d keeps ten icons in graphics/icons/reports/ and settings.json names
    # graphics/icons/reports/rep.png. "reports" was dropped at every depth, so probe-group --stage-providers copied 938 of
    # 948 files, said "files verified", and the game stopped with a Fatal: "Image with filename
    # [graphics/icons/reports/rep.png] not found" (RC10RV-G23-0985a-20261219).
    def test_a_nested_reports_folder_ships_and_the_top_level_one_does_not(self) -> None:
        from bridgeforge.copy_drift import _collect

        with tempfile.TemporaryDirectory() as directory:
            mod = _tree(Path(directory), "mod_info.json", "graphics/icons/reports/rep.png", "graphics/reports/a.png",
                        "reports/REVIVAL_REPORT.md", "reports/revive/REVIVE.json")
            files = sorted(_collect(mod))
        self.assertEqual(files, ["graphics/icons/reports/rep.png", "graphics/reports/a.png", "mod_info.json"])

    def test_source_folders_stay_out_at_every_depth(self) -> None:
        # The 2026-12-19 queue survey found nested src* only as source or build folders.
        from bridgeforge.copy_drift import _collect

        with tempfile.TemporaryDirectory() as directory:
            mod = _tree(Path(directory), "mod_info.json", "src/Main.java", "jars/src/a/B.java", "jars/mod.jar",
                        "data/shipsystems/scripts/ai/src/Ai.java", "data/config/settings.json")
            files = sorted(_collect(mod))
        self.assertEqual(files, ["data/config/settings.json", "jars/mod.jar", "mod_info.json"])

    def test_is_excluded_reads_reports_as_top_level_only(self) -> None:
        from bridgeforge.copy_drift import _is_excluded

        self.assertTrue(_is_excluded("reports/REVIVAL_REPORT.md"))
        self.assertFalse(_is_excluded("graphics/icons/reports/rep.png"))
        self.assertTrue(_is_excluded("data/scripts/src/A.java"))
        self.assertTrue(_is_excluded(".idea/libraries/data.xml"))


class DroppedResourcesTests(unittest.TestCase):
    # 104.9: the copy check compared two copies made by the same filter, so a file the filter wrongly dropped was never
    # seen. dropped_resources walks the shipped top-level folders unfiltered and lists what the filter left out beyond
    # source code, build files and OS/VCS litter. BridgeForge's own reports/ and a top-level src/ are not walked at all.
    def test_a_resource_inside_a_nested_source_folder_is_reported(self) -> None:
        from bridgeforge.copy_drift import dropped_resources

        with tempfile.TemporaryDirectory() as directory:
            mod = _tree(Path(directory), "mod_info.json", "data/scripts/src/icon.png", "jars/src/a/B.java",
                        "jars/src/build.xml", "graphics/.git/HEAD", "graphics/ship.png.bak", "graphics/ship.png",
                        "graphics/icons/reports/rep.png", "reports/revive/REVIVE.json", "src/res/logo.png")
            dropped = dropped_resources(mod)
        self.assertEqual(dropped, ["data/scripts/src/icon.png"])

    def test_compare_copies_carries_the_working_side_drops(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            working = _make_mod(root / "working" / "MyMod")
            deployed = _make_mod(root / "deployed" / "MyMod")
            _tree(working, "graphics/src_art/hull.png")
            _tree(deployed, "graphics/src_art/hull.png")
            result = compare_copies(working.parent, deployed.parent)
        self.assertEqual(result["dropped_resources"], ["graphics/src_art/hull.png"])
        self.assertEqual(result["status"], "PASS")

"""bump-version, restore-from-done, revive-review, decompile repair and Object-owner noise (ROADMAP P15 item 33)."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from bridgeforge.bytecode.jar_batch import repair_decompile
from bridgeforge.bytecode.jar_patch import _only_return_type_relinks
from bridgeforge.workspace_tools import bump_version, next_version, restore_from_done, review_applied
from tests.support import resolved_temp_dir
from bridgeforge.mod_changelog import merged_text


class WorkspaceToolTests(unittest.TestCase):
    def test_next_version(self) -> None:
        self.assertEqual(next_version("1.0.0"), "1.0.0+bf.1")
        self.assertEqual(next_version("v2.0a DEV+bf.2"), "v2.0a DEV+bf.3")

    def test_bump_version_writes_mod_info_report_and_changelog(self) -> None:
        with resolved_temp_dir() as root:
            working = root / "Mod" / "working"
            working.mkdir(parents=True)
            (working / "mod_info.json").write_text('{"id":"m","name":"Some Mod","version":"1.2"}', encoding="utf-8")
            result = bump_version(root / "Mod", "Relinked a tooltip call.\nEvidence: javap.", day="2026-10-01", changelog=root / "MOD_CHANGELOG.md")
            info = json.loads((working / "mod_info.json").read_text(encoding="utf-8"))
            report = (working / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8")
            log = merged_text(root / "MOD_CHANGELOG.md")
        self.assertEqual((result["new"], info["version"]), ("1.2+bf.1", "1.2+bf.1"))
        self.assertTrue(report.rstrip().endswith("READY_FOR_LIVE_TEST"))
        self.assertIn("- **Some Mod** 1.2+bf.1: Relinked a tooltip call.", log)

    def test_bump_version_moves_the_name_build_tag_with_the_version(self) -> None:
        # ROADMAP-3 98.23 (e): `[BF rN]` and `+bf.N` name the same build (project_board warns when they disagree).
        with resolved_temp_dir() as root:
            working = root / "Mod" / "working"
            working.mkdir(parents=True)
            (working / "mod_info.json").write_text('{\n  # kept\n  "id":"m",\n  "name":"Some Mod [BF r2]",\n  "version":"1.2+bf.2",\n}\n',
                                                   encoding="utf-8")
            result = bump_version(root / "Mod", "Fixed a crash.", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
            text = (working / "mod_info.json").read_text(encoding="utf-8")
            log = merged_text(root / "MOD_CHANGELOG.md")
        self.assertIn('"name":"Some Mod [BF r3]"', text)
        self.assertIn('"version":"1.2+bf.3"', text)
        self.assertIn("# kept", text)  # edited in place, comments and trailing commas survive
        self.assertEqual(result["new_name"], "Some Mod [BF r3]")
        self.assertIn("- **Some Mod [BF r3]** 1.2+bf.3: Fixed a crash.", log)

    def test_bump_version_leaves_an_untagged_name_alone(self) -> None:
        with resolved_temp_dir() as root:
            working = root / "Mod" / "working"
            working.mkdir(parents=True)
            (working / "mod_info.json").write_text('{"id":"m","name":"Some Mod","version":"1.2"}', encoding="utf-8")
            result = bump_version(root / "Mod", "note", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
            info = json.loads((working / "mod_info.json").read_text(encoding="utf-8"))
        self.assertEqual((info["name"], info["version"]), ("Some Mod", "1.2+bf.1"))
        self.assertIsNone(result["new_name"])

    def test_bump_version_keeps_the_mod_info_line_endings(self) -> None:
        for tagged in ("Some Mod", "Some Mod [BF r1]"):
            with self.subTest(name=tagged), resolved_temp_dir() as root:
                working = root / "Mod" / "working"
                working.mkdir(parents=True)
                (working / "mod_info.json").write_bytes(f'{{\n"id":"m",\n"name":"{tagged}",\r\n"version":"1.2+bf.1"\n}}\n'.encode())
                bump_version(root / "Mod", "note", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
                raw = (working / "mod_info.json").read_bytes()
            self.assertEqual(raw.count(b"\r\n"), 1)
            self.assertIn(b'"version":"1.2+bf.2"', raw)


    def test_restore_from_done_brings_back_reports_and_baseline(self) -> None:
        with resolved_temp_dir() as root:
            done = root / "Done" / "Mod"
            (done / "Mod").mkdir(parents=True)
            (done / "Mod" / "mod_info.json").write_text("{}", encoding="utf-8")
            (done / "workspace").mkdir()
            (done / "workspace" / "REVIVAL_REPORT.md").write_text("LIVE_VALIDATED\n", encoding="utf-8")
            (done / "workspace" / "baseline.json").write_text("{}", encoding="utf-8")
            result = restore_from_done(done, root / "In operation")
            restored = (root / "In operation" / "Mod" / "working" / "reports" / "baseline.json").is_file()
        self.assertTrue(result["baseline"] and restored)
        self.assertIsNone(result["note"])

    def _archive(self, root, shipped: str = "Mod"):
        done = root / "Done" / "Mod"
        (done / shipped).mkdir(parents=True)
        (done / shipped / "mod_info.json").write_text('{"id":"m"}', encoding="utf-8")
        (done / "original").mkdir()
        (done / "original" / "mod_info.json").write_text('{"id":"m-original"}', encoding="utf-8")  # never the shipped folder
        (done / "workspace").mkdir()
        (done / "workspace" / "REVIVAL_REPORT.md").write_text("LIVE_VALIDATED\n", encoding="utf-8")
        (done / "workspace" / "REVIVAL_PLAN.md").write_text("plan\n", encoding="utf-8")
        return done

    def test_restore_finds_a_shipped_folder_named_otherwise(self) -> None:
        # 96.10: Station Augments ships "Station Augments" in Done/Station.Augments-2.4.3+bf.1.
        with resolved_temp_dir() as root:
            done = self._archive(root, shipped="Mod Folder")
            result = restore_from_done(done, root / "In operation")
            info = (root / "In operation" / "Mod" / "working" / "mod_info.json").read_text(encoding="utf-8")
        self.assertEqual((result["shipped_folder"], info), ("Mod Folder", '{"id":"m"}'))

    def test_restore_refuses_an_archive_with_two_mod_folders(self) -> None:
        with resolved_temp_dir() as root:
            done = self._archive(root, shipped="A")
            (done / "B").mkdir()
            (done / "B" / "mod_info.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "2 folders with a mod_info.json"):
                restore_from_done(done, root / "In operation")

    def test_restore_keeps_an_existing_workspace_unless_for_retarget(self) -> None:
        with resolved_temp_dir() as root:
            done = self._archive(root)
            old = root / "In operation" / "Mod" / "working"
            old.mkdir(parents=True)
            (old / "september.txt").write_text("old work", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "already exists"):
                restore_from_done(done, root / "In operation")
            self.assertTrue((old / "september.txt").is_file())  # the refusal touched nothing
            result = restore_from_done(done, root / "In operation", for_retarget=True, day="2026-11-19")
            moved = root / "In operation" / "_stale-2026-11-19" / "Mod" / "working" / "september.txt"
            reports = root / "In operation" / "Mod" / "working" / "reports"
            names = sorted(p.name for p in reports.iterdir())
            self.assertTrue(moved.is_file())
            self.assertEqual(Path(result["moved_aside"]), moved.parents[1])
            # The archived report says LIVE_VALIDATED for the previous build: kept under another name, so revive drafts anew
            self.assertEqual(names, ["REVIVAL_PLAN.previous-build.md", "REVIVAL_REPORT.previous-build.md"])
            # A second re-port the same day keeps the first stale copy too
            again = restore_from_done(done, root / "In operation", for_retarget=True, day="2026-11-19")
            self.assertTrue(again["moved_aside"].endswith("Mod-2"))
            self.assertTrue(moved.is_file())

    def test_review_flags_a_misplaced_guard_and_a_jar_source_edit(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "Mod"
            source = ws / "working" / "src" / "data" / "Gen.java"
            source.parent.mkdir(parents=True)
            (ws / "reports" / "revive").mkdir(parents=True)
            (ws / "reports" / "revive" / "REVIVE.json").write_text(json.dumps({"applied": [
                {"finding": "hard-coded-campaign-system-reference", "files": ["src/data/Gen.java"]}]}), encoding="utf-8")
            backup = source.with_name("Gen.java.pre-bf-fix-hard-coded-campaign-system-reference.bak")
            backup.write_text("/**\n */\nclass Gen { void g() { StarSystemAPI s = x.getStarSystem(\"A\"); } }\n", encoding="utf-8")
            source.write_text("/**\nif (s == null) { // BridgeForge: guard a missing star system\n */\nclass Gen {}\n", encoding="utf-8")
            os.utime(backup, (1790000000, 1790000000))  # 2026-09-21
            result = review_applied(root, "2026-09-01")
        flags = result["flagged"][0]["flags"]
        self.assertIn("guard-misplaced", flags)
        self.assertTrue(any(f.startswith("jar-source-edit") for f in flags))


class RelinkHelperTests(unittest.TestCase):
    def test_object_method_owner_swaps_are_noise(self) -> None:
        calls = {"java/lang/Object.equals:(Ljava/lang/Object;)Z": -1, "a/Fleet.equals:(Ljava/lang/Object;)Z": 1,
                 "a/Tip.add:(F)V": -1, "a/Tip.add:(F)La/Panel;": 1}
        self.assertEqual(_only_return_type_relinks(calls), ["a/Tip.add:(F)V -> La/Panel;"])

    def test_repair_decompile_comments_out_a_redeclaration(self) -> None:
        with resolved_temp_dir() as root:
            source = root / "H.java"
            source.write_text("switch (k) {\ncase 1:\n  String disc;\n  disc = \"a\";\ncase 2:\n  String disc;\n  disc = \"b\";\n}\n", encoding="utf-8")
            changed = repair_decompile(source, [{"file": str(source), "message": "variable disc is already defined in method f()"}])
            text = source.read_text(encoding="utf-8")
        self.assertTrue(changed)
        self.assertEqual(text.count("String disc;"), 1)


if __name__ == "__main__":
    unittest.main()


class OverloadGateTests(unittest.TestCase):
    def test_balanced_overload_calls_drop_and_unbalanced_stay(self) -> None:
        from bridgeforge.bytecode.jar_batch import _drop_overloads
        site = "com/fs/starfarer/api/ui/TooltipMakerAPI.addCustom"
        calls = {site + ":(Lcom/fs/starfarer/api/ui/CustomPanelAPI;F)Lx;": -1, site + ":(Lcom/fs/starfarer/api/ui/UIComponentAPI;F)Lx;": 1}
        self.assertEqual(_drop_overloads(calls, {site}), {})  # Void-Tec: same call site, new overload
        self.assertEqual(_drop_overloads({**calls, site + ":(F)Lx;": 1}, {site}), {**calls, site + ":(F)Lx;": 1})
        self.assertEqual(_drop_overloads(calls, set()), calls)

    def test_renames_are_listed_with_the_rc8_name(self) -> None:
        from bridgeforge.bytecode.jar_batch import RENAMED_METHODS
        self.assertEqual(RENAMED_METHODS["com/fs/starfarer/api/impl/campaign/events/OfficerManagerEvent.pickPortrait"], "pickPortraitPreferNonDuplicate")


class CopyBackTests(unittest.TestCase):
    def test_an_edited_copy_goes_back_over_the_mod_source_with_a_backup(self) -> None:
        from bridgeforge.bytecode.jar_batch import _copy_back_sources
        with resolved_temp_dir() as root:
            working = root / "working"
            source = working / "jars" / "src" / "data" / "Gate.java"
            source.parent.mkdir(parents=True)
            source.write_text("new CampaignEntityPickerListener() {}", encoding="utf-8")
            edited = root / "scratch" / "data" / "Gate.java"
            edited.parent.mkdir(parents=True)
            edited.write_text("new com.fs.starfarer.api.campaign.BaseCampaignEntityPickerListener() {}", encoding="utf-8")
            updated = _copy_back_sources({edited: source}, [edited], working, "port-interfaces")
            backup = source.with_name("Gate.java.pre-bf-port-interfaces.bak").read_text(encoding="utf-8")
            now = source.read_text(encoding="utf-8")
        self.assertEqual(len(updated), 1)
        self.assertIn("BaseCampaignEntityPickerListener", now)
        self.assertIn("new CampaignEntityPickerListener()", backup)


class CloseTests(unittest.TestCase):
    def test_a_closed_mod_ends_its_report_and_is_skipped(self) -> None:
        from bridgeforge.report_status import is_closed
        from bridgeforge.workspace_tools import close_workspace
        with resolved_temp_dir() as root:
            ws = root / "Mod"
            (ws / "working").mkdir(parents=True)
            self.assertFalse(is_closed(ws))
            close_workspace(ws, "NOT_REVIVABLE", "Calls the game's obfuscated Cloud class; no public replacement.", day="2026-10-01")
            closed = is_closed(ws)
            text = (ws / "working" / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8")
        self.assertTrue(closed)
        self.assertTrue(text.rstrip().endswith("NOT_REVIVABLE"))
        with self.assertRaises(ValueError):
            close_workspace(root, "READY", "no")


class ThisCheckNoiseTests(unittest.TestCase):
    def test_require_non_null_on_this_is_not_a_call(self) -> None:
        import shutil
        import subprocess
        from bridgeforge.bytecode.jar_patch import _javap_stats
        javac, javap = shutil.which("javac"), shutil.which("javap")
        if not (javac and javap):
            self.skipTest("no JDK on PATH")
        with resolved_temp_dir() as root:
            (root / "C.java").write_text(
                "public class C { static final String ID = \"x\"; Object o;\n"
                "  String a() { java.util.Objects.requireNonNull(this); return ID; }\n"
                "  void b() { java.util.Objects.requireNonNull(o); } }\n", encoding="utf-8")
            subprocess.run([javac, "-encoding", "UTF-8", "-d", str(root), str(root / "C.java")], check=True, capture_output=True)
            calls, _ = _javap_stats(Path(javap), root / "C.class")
        self.assertEqual(calls["java/util/Objects.requireNonNull:(Ljava/lang/Object;)Ljava/lang/Object;"], 1)  # o, not this


class SettledTests(unittest.TestCase):
    def test_live_validated_mods_are_left_alone_by_queue_commands(self) -> None:
        from bridgeforge.report_status import is_closed
        with resolved_temp_dir() as root:
            ws = root / "Mod"
            (ws / "working" / "reports").mkdir(parents=True)
            (ws / "working" / "reports" / "REVIVAL_REPORT.md").write_text("# r\n\nLIVE_VALIDATED\n", encoding="utf-8")
            settled = is_closed(ws)
            (ws / "working" / "reports" / "REVIVAL_REPORT.md").write_text("# r\n\nREADY_FOR_LIVE_TEST\n", encoding="utf-8")
            open_again = is_closed(ws)
        self.assertTrue(settled)
        self.assertFalse(open_again)


class DeclareProvidersTests(unittest.TestCase):
    def test_a_swap_declares_its_providers_and_nothing_else(self) -> None:
        from bridgeforge.workspace_tools import declare_providers
        with resolved_temp_dir() as root:
            ws = root / "Addon"
            (ws / "working").mkdir(parents=True)
            (ws / "working" / "mod_info.json").write_text('{"id":"addon","name":"Addon","version":"1"}', encoding="utf-8")
            packets = ws / "reports" / "escalations"
            packets.mkdir(parents=True)
            swap = {"options": {"substitutes": {"strategy": "SWAP", "uncovered": [], "providers": [
                {"mod_id": "ORA", "name": "Outer Rim Alliance", "game_version": "0.98a-RC8"}]}}}
            (packets / "content-reference-unresolved--mod.json").write_text(json.dumps(swap), encoding="utf-8")
            result = declare_providers(ws, apply=True)
            info = json.loads((ws / "working" / "mod_info.json").read_text(encoding="utf-8"))
            swap["options"]["substitutes"]["strategy"] = "ESCALATE"
            (packets / "content-reference-unresolved--mod.json").write_text(json.dumps(swap), encoding="utf-8")
            refused = declare_providers(ws, apply=True)
        self.assertEqual(info["dependencies"], [{"id": "ORA", "name": "Outer Rim Alliance"}])
        self.assertEqual(result["state"], "DECLARED")
        self.assertEqual(refused["state"], "NOT_SWAP")


class ObjectVersionBumpTests(unittest.TestCase):
    """ROADMAP-3 100.6: 11 of 226 workspaces carry `"version": {"major", "minor", "patch"}`; RC10's launcher (javap,
    ModManager$VersionInfo, 2026-12-17) reads all three as text and joins them, so `+bf.N` goes into patch."""

    def _bump(self, mod_info: bytes, name: str = "Some Mod") -> tuple[dict, bytes, str]:
        with resolved_temp_dir() as root:
            working = root / "Mod" / "working"
            working.mkdir(parents=True)
            (working / "mod_info.json").write_bytes(mod_info)
            result = bump_version(root / "Mod", "Retargeted.", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
            return result, (working / "mod_info.json").read_bytes(), merged_text(root / "MOD_CHANGELOG.md")

    def test_an_int_patch_becomes_a_suffixed_string_and_ints_stay_ints(self) -> None:
        raw = b'{\r\n  "id": "m", # kept\r\n  "name": "Some Mod",\r\n  "version": {"major":0, "minor":4, "patch":3},\r\n}\r\n'
        result, after, log = self._bump(raw)
        self.assertEqual(after, raw.replace(b'"patch":3', b'"patch":"3+bf.1"'))  # byte-identical outside the patch token
        self.assertEqual((result["old"], result["new"]), ("0.4.3", "0.4.3+bf.1"))
        self.assertIn("- **Some Mod** 0.4.3+bf.1: Retargeted.", log)

    def test_a_string_patch_is_suffixed_in_its_own_quotes(self) -> None:
        raw = '{"id":"m","name":"Some Mod","version":{"major":"2","minor":"1","patch":"1"}}'.encode()
        result, after, _ = self._bump(raw)
        self.assertEqual(after, raw.replace(b'"patch":"1"', b'"patch":"1+bf.1"'))
        self.assertEqual(result["new"], "2.1.1+bf.1")

    def test_an_already_suffixed_patch_counts_on(self) -> None:
        raw = b'{"id":"m","name":"Some Mod [BF r1]","version":{"major":"2","minor":"1","patch":"1+bf.1"}}'
        result, after, _ = self._bump(raw)
        info = json.loads(after)
        self.assertEqual(info["version"], {"major": "2", "minor": "1", "patch": "1+bf.2"})
        self.assertEqual((info["name"], result["new"], result["new_name"]), ("Some Mod [BF r2]", "2.1.1+bf.2", "Some Mod [BF r2]"))

    def test_an_object_without_a_patch_is_refused_and_left_alone(self) -> None:
        # A null patch too: str(None) would have joined it as "2.1.None+bf.1" (review of #289).
        for raw in (b'{"id":"m","name":"Some Mod","version":{"major":2,"minor":1}}',
                    b'{"id":"m","name":"Some Mod","version":{"major":2,"minor":1,"patch":null}}'):
            with self.subTest(raw=raw), resolved_temp_dir() as root:
                working = root / "Mod" / "working"
                working.mkdir(parents=True)
                (working / "mod_info.json").write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "no patch"):
                    bump_version(root / "Mod", "note", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
                self.assertEqual((working / "mod_info.json").read_bytes(), raw)

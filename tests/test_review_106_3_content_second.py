"""ROADMAP-3 106.3, review area 7 A, second review: classes only shipped jars keep, partial old trees file by file, and what could not be read."""
from __future__ import annotations

import json
import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import conversion_checks as cc
from bridgeforge import dropped_sweep, substitutes
from bridgeforge.archive_checks import pre_archive_checks
from bridgeforge.carry_records import carry_records
from bridgeforge.dropped_sweep import check_workspace, render_row, sweep_queue
from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.forwarding_methods import add_forwards, missing_forwards
from bridgeforge.hand_remove import RemoveError, find_references, remove_files
from bridgeforge.models import ScanResult, TargetProfile
from bridgeforge.preset_check import check_presets, parse_presets
from bridgeforge.renamed_ids import find_renamed
from bridgeforge.scan.scan_port import _scan_port_dropped_feature
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests import test_review_106_3_content
from tests.test_review_106_3_content import CORE, FACTION, HEAD, INFO

LISTED = INFO[:-1] + ',"jars":["jars/m.jar"]}'


def _jar(path: Path, *members: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as jar:
        for member in members:
            jar.writestr(member, b"")


class ShippedClassTests(unittest.TestCase):
    """Finding 1."""

    def _workspace(self, root: Path) -> Path:
        for tree in ("original/mod", "working"):
            _write(root / tree / "mod_info.json", LISTED)
        _jar(root / "original/mod/jars/m.jar", "a/Keep.class", "a/Lost.class")
        return root

    def test_a_class_only_an_unlisted_jar_holds_is_lost_and_said_to_lie_there(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _jar(ws / "working/jars/m.jar", "a/Keep.class")
            _jar(ws / "working/jars/old.jar", "a/Lost.class")
            row = check_workspace(ws)
            self.assertEqual((row["verdict"], row["dropped"]["classes"]["unexplained"]), ("DROPS_UNEXPLAINED", ["a.Lost"]))
            self.assertIn("class not shipped (1): a.Lost (jars/old.jar)", "\n".join(render_row(row)))
            self.assertIn("a.Lost", " ".join(pre_archive_checks(ws)["problems"]))
            _write(ws / "working/reports/PORT_SOURCE.json", '{"old_tree":"original/mod"}')
            result = ScanResult(str(ws), TargetProfile())
            _scan_port_dropped_feature(ws / "working", result)
            self.assertIn("source or unlisted jar present, class not shipped: a.Lost (jars/old.jar)", result.findings[0].evidence)

    def test_a_source_beside_the_mod_hides_no_unreadable_jar(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _write(ws / "working/jars/m.jar", "no zip")
            for name in ("Keep", "Lost"):
                _write(ws / f"working/src/a/{name}.java", f"package a;\nclass {name} {{}}\n")
            row = check_workspace(ws)
            self.assertEqual((row["verdict"], row["undecided_classes"]), ("UNDETERMINED", ["a.Keep", "a.Lost"]))
            self.assertIn("working/jars/m.jar", row["unread_jars"][0])
            self.assertIn("a jar cannot be read: working/jars/m.jar", " ".join(pre_archive_checks(ws)["problems"]))

    def test_an_unreadable_jar_stays_in_the_row_when_no_old_class_hangs_on_it(self) -> None:
        with resolved_temp_dir() as root:
            for tree in ("original/mod", "working"):
                _write(root / tree / "mod_info.json", INFO)
            _write(root / "working/jars/extra.jar", "no zip")
            row = check_workspace(root)
            self.assertEqual((row["verdict"], len(row["unread_jars"]), row["undecided_classes"]), ("UNDETERMINED", 1, []))
            checks = pre_archive_checks(root)
            self.assertIn("extra.jar", " ".join(checks["warnings"]))
            self.assertNotIn("extra.jar", " ".join(checks["problems"]))

    def test_what_the_old_version_did_not_ship_either_is_not_lost(self) -> None:
        script = "package a;\nclass %s {}\n"
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _jar(ws / "working/jars/m.jar", "a/Keep.class")
            _write(ws / "working/data/scripts/Lost.java", script % "Lost")  # the game compiles it
            for tree in ("original/mod", "working"):
                _write(ws / tree / "src/a/Draft.java", script % "Draft")
                _jar(ws / tree / "lib/unlisted.jar", "b/Spare.class")
            self.assertEqual(check_workspace(ws)["verdict"], "CLEAN")

    def test_a_mod_info_that_lists_no_jar_any_more_ships_none(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _jar(ws / "working/jars/m.jar", "a/Keep.class", "a/Lost.class")
            self.assertEqual(check_workspace(ws)["verdict"], "CLEAN")
            _write(ws / "working/mod_info.json", INFO)
            self.assertEqual(check_workspace(ws)["dropped"]["classes"]["unexplained"], ["a.Keep", "a.Lost"])


class PartialOldTreeTests(unittest.TestCase):
    """Finding 2."""

    def _port(self, root: Path, *, original: bool = True) -> Path:
        _write(root / "working/mod_info.json", INFO)
        _write(root / "working/reports/PORT_SOURCE.json", '{"old_tree":"scratch/before"}')
        for tree in ("scratch/before", "working"):
            _write(root / tree / "data/hulls/a.ship", "{}")
        if original:
            _write(root / "original/mod/mod_info.json", INFO)
            for name in ("data/hulls/a.ship", "data/hulls/b.ship", "data/strings.txt", "data/config/settings.json"):
                _write(root / "original/mod" / name, '{"mine":1}')
        return root

    def test_each_file_the_old_tree_lacks_is_judged_from_the_original(self) -> None:
        with resolved_temp_dir() as root:
            row = check_workspace(self._port(root))
            self.assertEqual(row["dropped"]["files"]["unexplained"], ["data/config/settings.json", "data/hulls/b.ship", "data/strings.txt"])
            self.assertEqual(row["dropped"]["settings"]["unexplained"], ["mine"])
            self.assertEqual(row["completed_from"], {"original/mod": ["data/strings.txt", "data/config", "data/hulls/b.ship"]})

    def test_a_file_both_have_is_judged_from_the_old_tree(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._port(root)
            for name in ("data/hulls/b.ship", "data/strings.txt", "data/config/settings.json"):
                _write(ws / "working" / name, '{"mine":1}')
            _write(ws / "original/mod/data/campaign/rules.csv", "id,trigger\nr,Later\n")
            for tree in ("scratch/before", "working"):
                _write(ws / tree / "data/campaign/rules.csv", "id,trigger\n")
            self.assertEqual(check_workspace(ws)["verdict"], "CLEAN")

    def test_a_partial_tree_with_a_mod_info_is_undetermined_without_an_original(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._port(root, original=False)
            _write(ws / "scratch/before/mod_info.json", INFO)
            self.assertEqual(check_workspace(ws)["verdict"], "UNDETERMINED")

    def test_a_whole_version_in_original_is_not_completed_from_another(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._port(root)
            _write(ws / "original/older/mod_info.json", INFO)
            _write(ws / "working/reports/PORT_SOURCE.json", '{"old_tree":"original/older"}')
            row = check_workspace(ws)
            self.assertEqual((row["verdict"], row["completed_from"]), ("CLEAN", {}))


class SweepSmallTests(unittest.TestCase):
    """Findings 8 and 9."""

    def test_another_reference_rig_is_noticed(self) -> None:
        with resolved_temp_dir() as root:
            for tree in ("original/mod", "working"):
                _write(root / "q/A" / tree / "mod_info.json", INFO)
            _write(root / "q/A/original/mod/data/config/x.json", "{mine}")
            _write(root / "one/data/config/x.json", "{}")
            _write(root / "two/data/other.json", "{}")
            verdicts = []
            for core in ("one", "two"):
                with mock.patch("bridgeforge.reference_rigs.reference_core_for_game_version", return_value=root / core):
                    verdicts += [sweep_queue(root / "q", checkpoint=root / "saved.jsonl", quiet=True, auto_core=True)["rows"][0]["verdict"]]
            self.assertEqual(verdicts, ["REVIEW", "DROPS_UNEXPLAINED"])
            _write(root / "two/data/config/x.json", "{}")  # the same folder, another game
            with mock.patch("bridgeforge.reference_rigs.reference_core_for_game_version", return_value=root / "two"), \
                    mock.patch.object(dropped_sweep, "check_workspace", wraps=check_workspace) as asked:
                for _again in range(2):
                    sweep_queue(root / "q", checkpoint=root / "saved.jsonl", quiet=True, auto_core=True)
            self.assertEqual(asked.call_count, 1)

    def test_a_provider_rescanned_since_is_asked_again(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "q/A/working/mod_info.json", INFO)
            _write(root / "q/P/working/mod_info.json", '{"id":"p"}')

            def answer(working: Path, *_args, **_kwargs) -> dict:
                item = {"mod_id": "p", "name": "P", "game_version": "", "targets_0.98a": False, "workspace": substitutes._workspace_state(root / "q", "p")}
                return {"mod_id": "m", "strategy": "x", "provider_set": [item] if working.parent.name == "A" else [], "uncovered": []}

            with mock.patch.object(substitutes, "dependency_substitutes", side_effect=answer) as asked:
                counts = []
                for manual in (None, None, 3):
                    if manual:
                        _write(root / "q/P/reports/scan-1/bridgeforge.compat.json", json.dumps({"findings": [{"classification": "MANUAL"}] * manual}))
                    asked.reset_mock()
                    graph = substitutes.dependency_graph(root / "q", [], checkpoint=root / "saved.jsonl")
                    counts.append(asked.call_count)
            self.assertEqual(counts, [2, 0, 1])
            self.assertEqual(graph["revival_order"][0]["workspace"]["manual_findings"], 3)

    def test_a_table_that_added_nothing_to_the_games_is_no_drop(self) -> None:
        with resolved_temp_dir() as root:
            ws, core = root / "ws", root / "core"
            for tree in ("original/mod", "working"):
                _write(ws / tree / "mod_info.json", INFO)
            for name, text in {"same.csv": "id\nx\n", "empty.csv": "id\n", "mine.csv": "id\nmine\n"}.items():
                _write(ws / "original/mod/data/config" / name, text)
                _write(core / "data/config" / name, "id\nx\n")
            self.assertEqual(check_workspace(ws, core)["dropped"]["files"]["unexplained"], ["data/config/mine.csv"])
            _write(ws / "original/mod/mod_info.json", INFO[:-1] + ',"replace":["data/config/empty.csv"]}')  # it emptied the game's table
            self.assertEqual(check_workspace(ws, core)["dropped"]["files"]["unexplained"], ["data/config/empty.csv", "data/config/mine.csv"])


class CarriedNameTests(unittest.TestCase):
    """Findings 3 and 9."""

    def _pair(self, root: Path) -> tuple[Path, Path]:
        for ws in ("old", "new"):
            _write(root / ws / "working/mod_info.json", INFO)
        return root / "old", root / "new"

    def test_an_exclamation_mark_in_a_path_is_part_of_it(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            names = ["data/!hulls/x.ship", "!readme.txt", "jars/m.jar!a/B.class"]
            _write(old / "working/reports/probe_accepted.json", json.dumps({"accepted": [{"check": n, "subject": "s", "files": [n]} for n in names]}))
            for ws in (old, new):
                for name in names[:2]:
                    _write(ws / "working" / name, ws.name)
                _write(ws / "working/jars/m.jar", "the same")
            result = carry_records(old, new)
            self.assertEqual([r["subject"] for r in result["carried"]], ["jars/m.jar!a/B.class|s"])
            self.assertEqual([r["reason"] for r in result["left_behind"]], ["changed: data/!hulls/x.ship", "changed: !readme.txt"])

    def test_an_entry_nobody_can_use_is_listed(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            _write(old / "reports/SHIPPED_CHANGES.json", '{"files":{"mod_info.json":"because"}}')
            _write(old / "working/reports/probe_accepted.json", '{"accepted":[{"check":"c"},"text"]}')
            left = {r["subject"]: r["reason"] for r in carry_records(old, new)["left_behind"]}
            self.assertEqual(sorted(left), ['"text"', "mod_info.json", '{"check": "c"}'])
            _write(old / "reports/SHIPPED_CHANGES.json", '{"files":["mod_info.json"]}')
            with self.assertRaisesRegex(ValueError, "`files` is no object"):
                carry_records(old, new)


class DuplicateRemovalTests(unittest.TestCase):
    """Findings 4 and 9."""

    def _mod(self, root: Path) -> None:
        _write(root / "working/mod_info.json", INFO)
        _write(root / "working/data/hulls/wing_data.csv", "id,variant\nw,hop_Escort\n")
        for name in ("old/khopesh_copy", "khopesh"):
            _write(root / f"working/data/variants/{name}.variant", '{"variantId":"hop_Escort","hullId":"h"}')

    def test_the_copy_goes_and_the_last_one_does_not(self) -> None:
        with resolved_temp_dir() as root:
            self._mod(root)
            both = ["data/variants/old/khopesh_copy.variant", "data/variants/khopesh.variant"]
            self.assertEqual({tuple(users) for users in find_references(root / "working", both).values()}, {("data/hulls/wing_data.csv",)})
            remove_files(root, both[:1], reason="a copy")
            with self.assertRaisesRegex(RemoveError, "wing_data.csv"):
                remove_files(root, both[1:], reason="the last")

    def test_a_copy_the_game_does_not_read_keeps_no_id(self) -> None:
        with resolved_temp_dir() as root:
            self._mod(root)
            os.unlink(root / "working/data/variants/old/khopesh_copy.variant")
            _write(root / "working/backup/khopesh.variant", '{"variantId":"hop_Escort"}')
            _write(root / "working/data/variants/old/damaged.variant", '{"variantId":"hop_Escort", ]]]')
            with self.assertRaisesRegex(RemoveError, "wing_data.csv"):
                remove_files(root, ["data/variants/khopesh.variant"], reason="r")

    def test_a_copy_of_the_same_name_goes_too(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "working/mod_info.json", INFO)
            _write(root / "working/data/hulls/wing_data.csv", "id,variant\nw,hop\n")
            for folder in ("a", "b"):
                _write(root / f"working/data/variants/{folder}/hop.variant", '{"variantId":"hop"}')
            self.assertEqual(find_references(root / "working", ["data/variants/a/hop.variant"]), {})

    def test_a_damaged_spec_is_looked_up_by_the_id_in_its_text_or_said_unknown(self) -> None:
        with resolved_temp_dir() as root:
            self._mod(root)
            os.unlink(root / "working/data/variants/old/khopesh_copy.variant")
            _write(root / "working/data/variants/khopesh.variant", '{"variantId":"hop_Escort", ]]]')
            with self.assertRaisesRegex(RemoveError, "wing_data.csv"):
                remove_files(root, ["data/variants/khopesh.variant"], reason="r")
            _write(root / "working/data/variants/khopesh.variant", "]]]")
            [entry] = remove_files(root, ["data/variants/khopesh.variant"], reason="r")
            self.assertIn("its own id cannot be told", entry["reason"])


class NestedClassTests(unittest.TestCase):
    """Finding 5."""

    NESTED = "  static class Inner {\n    @Override\n    public void b(int n) {}\n  }\n"

    def test_a_nested_classs_method_is_not_the_classs_own(self) -> None:
        source = test_review_106_3_content.ForwardingTests()._class(more=self.NESTED)
        self.assertEqual([name for name, _d in missing_forwards(source, CORE)[0]["missing"]], ["a", "b"])
        text, count = add_forwards(source, CORE, "RC10")
        self.assertEqual((count, text.count("@Override")), (2, 1))
        base = HEAD + f"abstract class Base {{\n  public void a() {{}}\n{self.NESTED}}}\n"
        self.assertEqual([name for name, _d in missing_forwards(test_review_106_3_content.ForwardingTests()._class("extends Base "), CORE, {"Base": base}.get)[0]["missing"]], ["b"])

    def test_a_nested_class_keeps_its_override(self) -> None:
        other = "  static class Inner extends Thing {\n    @Override\n    public void gone() {}\n  }\n  @Override\n  public void gone() {}\n"
        text, _count = add_forwards(test_review_106_3_content.ForwardingTests()._class(more=other), CORE, "RC10")
        self.assertEqual(text.count("@Override"), 1)
        self.assertIn("@Override", text.partition("class Inner")[2].partition("  }")[0])


class UnjudgedTableTests(unittest.TestCase):
    """Finding 6, and the one-line end of a list from finding 9."""

    def _mod(self, root: Path, table: bytes | None) -> tuple[Path, Path]:
        mod, core = root / "mod", root / "core"
        _write(core / "data/world/factions/hegemony.faction", FACTION)
        _write(core / "data/variants/wolf.variant", '{"variantId":"lasher_Std","hullId":"lasher"}')
        _write(mod / "mod_info.json", '{"id":"conv",\n"replace":[\n"data/hulls/ship_data.csv",\n]}')
        (mod / "data/hulls").mkdir(parents=True)
        if table is not None:
            (mod / "data/hulls/ship_data.csv").write_bytes(table)
        return mod, core

    def test_a_table_nobody_can_read_accuses_no_faction_and_is_not_repaired(self) -> None:
        tables = {"absent": None, "UTF-16": "name,id\nWolf,wolf\n".encode("utf-16"), "no id": b"name,ident\nWolf,wolf\n",
                  "long cell": b"name,id\n" + b"x" * 140_000 + b",wolf\n"}
        for label, table in tables.items():
            with self.subTest(label), resolved_temp_dir() as root:
                mod, core = self._mod(root, table)
                self.assertEqual((cc.factions_naming_missing_content(mod, core), cc.factions_naming_removed_hulls(mod, core)), ({}, {}))
                self.assertEqual(cc.unjudged_tables(mod), ["data/hulls/ship_data.csv"])
                for fixer in ("conversion-faction-names-missing-content", "conversion-faction-names-removed-hull"):
                    with self.assertRaisesRegex(FixerError, "ship_data.csv.*cannot be judged"):
                        compute_fix(mod, fixer, {"vanilla_core": core})
                _write(root / "old/data/hulls/ship_data.csv", "name,id,designation\nWolf,wolf,Frigate\n")
                self.assertEqual(find_renamed(root / "old", mod, ["hull:wolf"])[0]["verdict"], "UNREADABLE_TABLE")

    def test_a_table_without_rows_is_judged(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, b"name,id\n")
            self.assertEqual(cc.unjudged_tables(mod), [])
            self.assertIn("wolf", cc.factions_naming_missing_content(mod, core)["hegemony.faction"]["hulls"])

    def test_a_list_closed_behind_its_last_item_ends_there(self) -> None:
        source = b'{\n"knownShips":{\n"hulls":[\n"lasher",\n"wolf"],\n},\n"knownHullMods":{\n"hullMods":[\n"armor",\n],\n},\n}\n'
        copy, dropped = cc.faction_copy_without_content(source, {"hulls": {"wolf"}}, [], None)
        self.assertEqual(dropped, 1)
        self.assertIn(b'"armor",', copy)
        with self.assertRaisesRegex(ValueError, "wolf"):
            cc.faction_copy_without_content(source, {"hulls": {"lasher"}}, [], None)


class PresetLayoutTests(unittest.TestCase):
    """Finding 7."""

    GOOD = '"a" = @{ Folder = "a"; Mods = @("a") }'

    def _errors(self, root: Path, script: str) -> list[str]:
        _write(root / "mods/a/mod_info.json", '{"id":"a"}')
        _write(root / "x.ps1", script)
        result = check_presets(root / "x.ps1", root / "mods")
        self.assertEqual(result["status"], "FAIL" if result["errors"] else "PASS")
        return result["errors"]

    def test_a_preset_in_another_layout_is_said_once(self) -> None:
        for bad in ('"bad" = @{\n  Folder = "b"\n  Mods = @("b")\n}', '"bad" = @{\n  Folder = $x\n  Mods = @("b")\n}',
                    "'bad' = [ordered]@{ Mods = @('b'); Folder = 'b' }", '$p["bad"] = @{ Folder = "b" }'):
            for joined in ("\n", "; "):
                with self.subTest(bad, joined=joined), resolved_temp_dir() as root:
                    errors = self._errors(root, f"$presets = @{{\n{self.GOOD}{joined}{bad}\n}}\n")
                    self.assertEqual(len(errors), 1, errors)
                    self.assertIn("was not read", errors[0])

    def test_comments_and_other_hashes_are_no_presets(self) -> None:
        script = (f'# "old" = @{{ Folder = "b"; Mods = @("b") }}\n<# it\'s gone\n{self.GOOD.replace("a", "b", 1)}\n#>\n$presets = @{{\n{self.GOOD}\n}}\n'
                  '$Folder = $presets["a"].Folder\n$opts = @{ Name = "x" }\nWrite-Host "# no comment"\n')
        with resolved_temp_dir() as root:
            self.assertEqual(self._errors(root, script), [])
        self.assertEqual(list(parse_presets(script)), ["a"])


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, review area 7 A: total conversions, removals, carried records, forwards, renamed ids, presets, dropped features."""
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
from bridgeforge.file_drops import dropped_files
from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.forwarding_methods import add_forwards, missing_forwards, scan_forwarding
from bridgeforge.hand_remove import RemoveError, find_references, remove_files
from bridgeforge.linkage import ClassInfo
from bridgeforge.models import ScanResult, TargetProfile
from bridgeforge.preset_check import check_presets
from bridgeforge.removals import add_removals, make_entry
from bridgeforge.renamed_ids import find_renamed
from bridgeforge.scan.scan_port import _scan_port_dropped_feature
from bridgeforge.strip_plan import strip_plan
from bridgeforge.substitution_proposals import ProposalError, propose
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_strip_plan import _core as _strip_core

FACTION = ('{\n\t"id":"hegemony",\n\t"knownShips":{\n\t\t"hulls":[\n\t\t\t"wolf",\n\t\t\t"wolf_hegemony",\n\t\t\t"wolf_twice",\n\t\t\t"lasher",\n\t\t],\n\t},\n'
           '\t"shipRoles":{\n\t\t"combatSmall":{\n\t\t\t"wolf_hegemony_Std":10,\n\t\t\t"lasher_Std":5,\n\t\t},\n\t},\n}\n')
INFO = '{"id": "m", "name": "M", "author": "A", "version": "1.0", "gameVersion": "0.98a-RC8"}'


class ReplacedHullTableTests(unittest.TestCase):
    """A3, A4."""

    def _mod(self, root: Path, table: str, faction: str = FACTION) -> tuple[Path, Path]:
        mod, core = root / "mod", root / "core"
        _write(core / "data/world/factions/hegemony.faction", faction)
        _write(core / "data/hulls/skins/a.skin", '{"skinHullId":"wolf_hegemony","baseHullId":"wolf"}')
        _write(core / "data/hulls/skins/hegemony/b.skin", '{"skinHullId":"wolf_twice","baseHullId":"wolf_hegemony"}')
        for hull in ("wolf_hegemony", "lasher"):
            _write(core / f"data/variants/{hull}.variant", '{"variantId":"%s_Std","hullId":"%s"}' % (hull, hull))
        _write(mod / "mod_info.json", '{"id":"conv",\n"replace":[\n"data/hulls/ship_data.csv",\n]}')
        _write(mod / "data/hulls/ship_data.csv", table)
        return mod, core

    def test_a_skin_of_a_kept_hull_is_kept_and_stays_in_the_copy(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, "name,id\nWolf,wolf\nLasher,lasher\n")
            self.assertEqual((cc.factions_naming_missing_content(mod, core), cc.factions_naming_removed_hulls(mod, core)), ({}, {}))
            _write(mod / "data/hulls/ship_data.csv", "name,id\nWolf,wolf\n")
            self.assertEqual(cc.factions_naming_missing_content(mod, core), {"hegemony.faction": {"hulls": ["lasher"]}})
            copy = compute_fix(mod, "conversion-faction-names-missing-content", {"vanilla_core": core}).changes[0].after.decode()
        self.assertIn('"wolf_hegemony",', copy)
        self.assertNotIn('"lasher",', copy)

    def test_a_skin_goes_with_its_hull(self) -> None:
        # Ironclads replaces the table and keeps no hull a vanilla skin is based on: its faction copies stand.
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, "name,id\nMine,mine\n")
            self.assertEqual(cc.factions_naming_missing_content(mod, core)["hegemony.faction"]["hulls"], ["wolf", "wolf_hegemony", "wolf_twice", "lasher"])
            self.assertEqual(cc.factions_naming_removed_hulls(mod, core), {"hegemony.faction": ["lasher_Std", "wolf_hegemony_Std"]})

    def test_a_commented_out_hull_is_gone(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, "name,id\nWolf,wolf\n#Lasher,lasher\n")
            self.assertEqual(cc.factions_naming_missing_content(mod, core), {"hegemony.faction": {"hulls": ["lasher"]}})
            self.assertEqual(cc.factions_naming_removed_hulls(mod, core), {"hegemony.faction": ["lasher_Std"]})

    def test_a_list_on_one_line_is_read_and_never_called_repaired(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, "name,id\nWolf,wolf\n", '{\n"id":"hegemony","knownShips":{"hulls":["wolf","lasher"]}\n}\n')
            self.assertEqual(cc.factions_naming_missing_content(mod, core), {"hegemony.faction": {"hulls": ["lasher"]}})
            with self.assertRaisesRegex(FixerError, "not on a line of its own: lasher"):
                compute_fix(mod, "conversion-faction-names-missing-content", {"vanilla_core": core})

    def test_replace_entries_pass_over_comments(self) -> None:
        for head in ('"replace":[ # don\'t load vanilla\n"a.csv" # the "table"\n]', '#"replace":["old"],\n"replace":["a.csv"]'):
            with self.subTest(head):
                text = cc.add_replace_entries('{"id":"x",\n' + head + ',\n"author":"y"}', ["b.faction"])
                with resolved_temp_dir() as root:
                    _write(root / "mod_info.json", text)
                    self.assertEqual(cc.replace_list(root), {"a.csv", "b.faction"})


class RemovalReferenceTests(unittest.TestCase):
    """A5."""

    def _refused(self, files: dict[str, str], path: str, needle: str, *, with_: tuple[str, ...] = ()) -> None:
        with resolved_temp_dir() as root:
            for name, text in {"mod_info.json": INFO, path: "x", **files}.items():
                _write(root / "working" / name, text)
            with self.assertRaisesRegex(RemoveError, needle):
                remove_files(root, [path], reason="tidy")
            self.assertTrue((root / "working" / path).is_file())
            remove_files(root, [path, *(with_ or files)], reason="tidy")  # with everything that uses it, it may go

    def test_the_glow_of_a_phase_hull(self) -> None:
        self._refused({"data/hulls/ship_data.csv": "name,id,shield type,defense id\nP,ph,PHASE,phasecloak\n", "data/hulls/ph.ship": '{"hullId":"ph","spriteName":"graphics/ships/ph.png"}'},
                      "graphics/ships/ph_glow1.png", r"data/hulls/ph\.ship \(phaseHighlight")

    def test_the_glow_of_a_hull_whose_row_is_the_games(self) -> None:
        self._refused({"data/hulls/afflictor.ship": '{"hullId":"afflictor","spriteName":"graphics/ships/af.png"}'}, "graphics/ships/af_glow2.png", "should this one phase")

    def test_a_later_frame_of_an_animated_weapon(self) -> None:
        self._refused({"data/weapons/gun.wpn": '{"id":"gun","numFrames":3,"turretSprite":"graphics/weapons/gun_turret00.png"}'},
                      "graphics/weapons/gun_turret01.png", "turretSprite frame 1 of numFrames 3")

    def test_the_id_inside_the_file(self) -> None:
        self._refused({"data/hulls/wing_data.csv": "id,variant\nw,hop_Escort\n", "data/variants/khopesh.variant": '{"variantId":"hop_Escort","hullId":"h"}'},
                      "data/variants/khopesh.variant", "wing_data.csv")

    def test_a_path_in_other_letter_case(self) -> None:
        self._refused({"data/config/settings.json": '{"graphics":{"ui":{"i":"graphics/ui/Icon.png"}}}'}, "graphics/ui/icon.png", "settings.json")

    def test_an_image_nothing_needs_may_go(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data/hulls/ship_data.csv", "name,id,hints\nP,plain,\n")
            _write(root / "data/hulls/plain.ship", '{"hullId":"plain","spriteName":"graphics/ships/plain.png"}')
            _write(root / "graphics/ships/plain_glow1.png", "x")
            self.assertEqual(find_references(root, ["graphics/ships/plain_glow1.png"]), {})


class CarriedRecordTests(unittest.TestCase):
    """A9."""

    def _pair(self, root: Path) -> tuple[Path, Path]:
        for ws in ("old", "new"):
            _write(root / ws / "working/mod_info.json", INFO)
        return root / "old", root / "new"

    def test_an_unreadable_record_on_either_side_refuses_and_is_left_as_it_is(self) -> None:
        entry = '{"accepted":[{"check":"c","subject":"%s","files":["mod_info.json"]}]%s}'
        for broken in ("old", "new"):
            with self.subTest(broken), resolved_temp_dir() as root:
                old, new = self._pair(root)
                for ws in (old, new):
                    _write(ws / "working/reports/probe_accepted.json", entry % (ws.name, ",," if ws.name == broken else ""))
                before = (root / broken / "working/reports/probe_accepted.json").read_bytes()
                with self.assertRaisesRegex(ValueError, "probe_accepted.json cannot be read"):
                    carry_records(old, new, apply=True)
                self.assertEqual((root / broken / "working/reports/probe_accepted.json").read_bytes(), before)

    def test_a_record_with_a_byte_order_mark_is_carried(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            _write(old / "working/reports/probe_accepted.json", '\ufeff{"accepted":[{"check":"c","subject":"s","files":["mod_info.json"]}]}')
            self.assertEqual(len(carry_records(old, new, apply=True)["carried"]), 1)

    def test_a_plain_text_waiver_is_carried_or_listed(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            _write(old / "reports/SHIPPED_CHANGES.json", '{"files":{},"baseline":"owner said so","live":["odd"]}')
            result = carry_records(old, new, apply=True)
            written = json.loads((new / "reports/SHIPPED_CHANGES.json").read_text(encoding="utf-8"))
        self.assertEqual(written["baseline"]["reason"], "owner said so")
        self.assertEqual([(r["subject"], r["reason"]) for r in result["left_behind"]], [("live", "the waiver is neither a text nor an object")])

    def test_a_key_about_a_folder_compares_what_is_in_it(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            _write(old / "working/reports/baseline.json", json.dumps({"findings": ["check|data/x|e"], "stamp": {"version": "1.0"}}))
            for ws in (old, new):
                _write(ws / "working/data/x/a.json", "{}")
            self.assertEqual([r["kind"] for r in carry_records(old, new)["carried"]], ["baseline-key"])
            _write(new / "working/data/x/a.json", '{"a":1}')
            self.assertEqual([r["reason"] for r in carry_records(old, new)["left_behind"]], ["changed: data/x"])

    def test_ledger_lines_that_cannot_be_read_are_listed(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._pair(root)
            _write(old / "reports/escalations/ledger.jsonl", "{broken\n")
            self.assertIn("1 line(s) of it cannot be read", carry_records(old, new)["left_behind"][0]["reason"])


SHIP = "com/fs/starfarer/api/combat/ShipAPI"
CORE = {SHIP: ClassInfo(SHIP, "java/lang/Object", [], methods={("a", "()V"), ("b", "(I)V")}, abstract_methods={("a", "()V"), ("b", "(I)V")}),
        "java/lang/Object": ClassInfo("java/lang/Object", None, [], methods={("toString", "()Ljava/lang/String;")}),
        "com/fs/starfarer/api/combat/Half": ClassInfo("com/fs/starfarer/api/combat/Half", "java/lang/Object", [SHIP], methods={("a", "()V")})}
CALLS = "".join(f"  public void f{i}() {{ drone.a(); }}\n" for i in range(6))
HEAD = "package data.scripts;\nimport com.fs.starfarer.api.combat.*;\n"


class ForwardingTests(unittest.TestCase):
    """A10."""

    def _class(self, extends: str = "", more: str = "") -> str:
        return HEAD + f"public class Fw {extends}implements ShipAPI {{\n  ShipAPI drone;\n{CALLS}{more}}}\n"

    def test_the_forwards_go_into_the_class_itself(self) -> None:
        after = "class Other implements Runnable {\n  @Override\n  public void run() {}\n  public void a() {}\n}\n"
        text, count = add_forwards(self._class() + after, CORE, "RC10")
        self.assertEqual(count, 2)  # Other's own a() is not Fw's
        self.assertTrue(text.endswith("}\n" + after))
        self.assertIn("public void b(int a0) { drone.b(a0); }", text.partition("class Other")[0])

    def test_what_the_base_class_does_is_not_missing(self) -> None:
        base = HEAD + "abstract class Base {\n  public void a() {}\n  public void b(int n) {}\n}\n"
        self.assertEqual([n for n, _d in missing_forwards(self._class("extends Half "), CORE)[0]["missing"]], ["b"])
        self.assertEqual(missing_forwards(self._class("extends Base "), CORE, {"Base": base}.get), [])
        self.assertEqual(add_forwards(self._class("extends Half "), CORE, "RC10")[1], 0)  # left to a person

    def test_a_base_nobody_can_read_is_said(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data/scripts/Fw.java", self._class("extends Gone "))
            result = ScanResult(str(root), TargetProfile())
            with mock.patch("bridgeforge.linkage.core_index", return_value=CORE):
                scan_forwarding(root, result, root)
        [found] = result.findings
        self.assertEqual((found.id, found.confidence), ("forwarding-class-method-missing", "LOW"))
        self.assertIn("base class Gone could not be read", found.explanation)


class RenamedIdTests(unittest.TestCase):
    """A11."""

    def _tables(self, root: Path, new: str) -> list[dict]:
        _write(root / "old/data/hulls/ship_data.csv", "name,id,designation\nOld Ship,old_ship,Frigate\n")
        _write(root / "new/data/hulls/ship_data.csv", "name,id,designation\n" + new)
        return find_renamed(root / "old", root / "new", ["hull:old_ship"])

    def test_a_commented_out_row_defines_nothing(self) -> None:
        with resolved_temp_dir() as root:
            [found] = self._tables(root, "#Old Ship,old_ship,Frigate\nOld Ship,new_ship,Frigate\n")
            self.assertEqual((found["verdict"], found["renamed_to"]), ("RENAMED", ["new_ship"]))
            [found] = self._tables(root, "#Old Ship,new_ship,Frigate\n")
            self.assertEqual(found["verdict"], "NOT_FOUND")

    def test_the_old_copys_retired_rows_still_name_the_id(self) -> None:
        with resolved_temp_dir() as root:
            self._tables(root, "Old Ship,new_ship,Frigate\n")
            _write(root / "old/data/hulls/ship_data.csv", "name,id,designation\n#Old Ship,old_ship,Frigate\n")
            self.assertEqual(find_renamed(root / "old", root / "new", ["hull:old_ship"])[0]["verdict"], "RENAMED")

    def test_a_table_that_cannot_be_read_is_said(self) -> None:
        with resolved_temp_dir() as root:
            self._tables(root, "Old Ship,new_ship,Frigate\n")
            _write(root / "new/data/hulls/ship_data.csv", "name,id,designation\n" + "x" * 140_000 + ",new_ship,Frigate\n")  # a cell over the csv module's limit
            self.assertEqual(find_renamed(root / "old", root / "new", ["hull:old_ship"])[0]["verdict"], "UNREADABLE_TABLE")
            with self.assertRaises(ProposalError):
                propose(root / "new", root / "new", reference_core=root / "old", unresolved={"hull": {"old_ship": []}})


class PresetTests(unittest.TestCase):
    """A12."""

    def _check(self, root: Path, script: str, mods: dict[str, list[str]]) -> dict:
        for name, needs in mods.items():
            _write(root / f"mods/{name}/mod_info.json", json.dumps({"id": name, "dependencies": [{"id": need} for need in needs]}))
        _write(root / "x.ps1", script)
        return check_presets(root / "x.ps1", root / "mods")

    def test_a_script_no_preset_is_read_from_fails(self) -> None:
        with resolved_temp_dir() as root:
            self.assertIn("nothing was checked", self._check(root, "$presets = @{}\n", {})["errors"][-1])
            good = '"a" = @{ Folder = "a"; Mods = @("a") }\n'
            result = self._check(root, good + "'b' = @{ Mods = @('a'); Folder = 'a' }\n", {"a": []})
            self.assertEqual((result["status"], len(result["errors"]), len(result["presets"])), ("FAIL", 1, 1))
            self.assertEqual(self._check(root, good, {"a": []})["status"], "PASS")

    def test_a_dependency_of_a_dependency_must_be_enabled(self) -> None:
        # SPARKLE -> SOTF -> four libraries
        with resolved_temp_dir() as root:
            result = self._check(root, '"p" = @{ Folder = "a"; Mods = @("a", "b") }\n', {"a": ["b"], "b": ["c"], "c": []})
            self.assertEqual(result["presets"][0]["errors"], ["'b' declares dependency 'c', which is not enabled"])


class DroppedFeatureTests(unittest.TestCase):
    """The small ones on dropped-features, and what area 6 passed on."""

    def _workspace(self, root: Path, files: dict[str, str]) -> Path:
        for tree in ("original/mod", "working"):
            _write(root / tree / "mod_info.json", INFO)
        for name, text in files.items():
            _write(root / name, text)
        return root

    def _port(self, root: Path, files: dict[str, str], *, original: bool = True) -> Path:
        _write(root / "working/mod_info.json", INFO)
        _write(root / "working/reports/PORT_SOURCE.json", '{"old_tree":"scratch/before"}')
        if original:
            _write(root / "original/mod/mod_info.json", INFO)
        for name, text in {"scratch/before/data/campaign/rules.csv": "id,trigger\n", "working/data/campaign/rules.csv": "id,trigger\n", **files}.items():
            _write(root / name, text)
        return root

    def test_what_a_partial_old_tree_lacks_is_judged_from_the_original(self) -> None:
        # Templars: scratch/port-0.9.9e-code/before has no data/hulls
        with resolved_temp_dir() as root:
            ws = self._port(root, {"original/mod/data/hulls/crusader.ship": "{}", "original/mod/data/campaign/rules.csv": "id,trigger\nr,Later\n"})
            row = check_workspace(ws)
            self.assertEqual((row["verdict"], row["dropped"]), ("DROPS_UNEXPLAINED", {"files": {"unexplained": ["data/hulls/crusader.ship"], "explained": []}}))
            self.assertEqual(row["completed_from"], {"original/mod": ["data/hulls"]})
            _write(ws / "working/data/hulls/crusader.ship", "{}")
            self.assertEqual(check_workspace(ws)["verdict"], "CLEAN")

    def test_a_partial_old_tree_alone_is_never_clean(self) -> None:
        with resolved_temp_dir() as root:
            row = check_workspace(self._port(root, {}, original=False))
            self.assertEqual(row["verdict"], "UNDETERMINED")
            self.assertIn("part of a mod", "\n".join(render_row(row)))

    def test_a_files_record_explains_the_class_of_a_removed_script(self) -> None:
        script = "package data.scripts;\nclass Gone {}\n"
        with resolved_temp_dir() as root:
            ws = self._workspace(root, {"original/mod/data/scripts/Gone.java": script, "original/mod/data/scripts/Lost.java": script.replace("Gone", "Lost")})
            add_removals(ws / "working", [make_entry("files", item="data/scripts/Gone.java", reason="r", source="owner")])
            self.assertEqual(check_workspace(ws)["dropped"]["classes"], {"unexplained": ["data.scripts.Lost"], "explained": ["data.scripts.Gone"]})
            with zipfile.ZipFile(ws / "original/mod/old.jar", "w") as jar:
                jar.writestr("data/scripts/Gone.class", b"")
            self.assertEqual(check_workspace(ws)["dropped"]["classes"]["explained"], [])  # the jar held it too, and no record names the jar

    def test_the_classes_of_an_unreadable_jar_are_not_called_dropped(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, {"working/jars/m.jar": "no zip", "original/mod/data/scripts/A.java": "package data.scripts;\nclass A {}\n"})
            (ws / "original/mod/jars").mkdir()
            with zipfile.ZipFile(ws / "original/mod/jars/m.jar", "w") as jar:
                jar.writestr("x/B.class", b"")
            row = check_workspace(ws)
            self.assertEqual((row["verdict"], row["dropped"], row["unread_jars"][0][:18]), ("UNDETERMINED", {}, "working/jars/m.jar"))
            self.assertIn("a jar cannot be read: working/jars/m.jar", " ".join(pre_archive_checks(ws)["problems"]))
            _write(ws / "working/reports/PORT_SOURCE.json", '{"old_tree":"original/mod"}')
            result = ScanResult(str(ws), TargetProfile())
            _scan_port_dropped_feature(ws / "working", result)
            self.assertEqual(result.findings, [])
            (ws / "working/jars/m.jar").unlink()
            self.assertEqual(check_workspace(ws)["dropped"]["classes"]["unexplained"], ["data.scripts.A", "x.B"])

    def test_a_lost_file_the_game_has_too_is_not_clean(self) -> None:
        with resolved_temp_dir() as root:
            ws, core = self._workspace(root / "ws", {"original/mod/data/config/sounds.json": "{mine}", "original/mod/data/config/same.json": "{}"}), root / "core"
            for name, text in {"sounds.json": "{}", "same.json": "{}", "table.csv": "id\n"}.items():
                _write(core / "data/config" / name, text)
            row = check_workspace(ws, core)
            self.assertEqual((row["verdict"], row["overlays"]["unexplained"]), ("REVIEW", ["data/config/sounds.json"]))
            self.assertIn("data/config/sounds.json", "\n".join(render_row(row)))
            add_removals(ws / "working", [make_entry("files", item="data/config/sounds.json", reason="r", source="owner")])
            self.assertEqual(check_workspace(ws, core)["verdict"], "CLEAN")
            _write(ws / "original/mod/data/config/table.csv", "id\nmine\n")
            self.assertEqual(check_workspace(ws, core)["dropped"]["files"]["unexplained"], ["data/config/table.csv"])

    def test_a_jar_the_game_does_not_load_ships_no_class(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, {"original/mod/data/scripts/A.java": "package data.scripts;\nclass A {}\n", "working/mod_info.json": INFO[:-1] + ',"jars":["jars/m.jar"]}'})
            (ws / "working/jars").mkdir()
            for name, member in (("m.jar", "x/B.class"), ("old.jar", "data/scripts/A.class")):
                with zipfile.ZipFile(ws / "working/jars" / name, "w") as jar:
                    jar.writestr(member, b"")
            self.assertEqual(dropped_files(ws / "original/mod", ws / "working"), ["data/scripts/A.java"])

    def test_a_resumed_sweep_looks_again_at_a_mod_that_changed(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("A", "B"):
                self._workspace(root / "q" / name, {"original/mod/data/x.json": "{}", "working/data/x.json": "{}"})
            saved = root / "saved.jsonl"
            sweep_queue(root / "q", checkpoint=saved, quiet=True)
            os.unlink(root / "q/B/working/data/x.json")
            with mock.patch.object(dropped_sweep, "check_workspace", wraps=check_workspace) as asked:
                rows = {row["workspace"]: row["verdict"] for row in sweep_queue(root / "q", checkpoint=saved, quiet=True)["rows"]}
                self.assertEqual((rows, asked.call_count), ({"A": "CLEAN", "B": "DROPS_UNEXPLAINED"}, 1))
                sweep_queue(root / "q", checkpoint=saved, quiet=True, vanilla_core=root / "core")
                self.assertEqual(asked.call_count, 3)  # another core: from the start


class ResumedGraphTests(unittest.TestCase):
    def test_a_changed_mod_or_provider_is_asked_again(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("A", "B"):
                _write(root / f"q/{name}/working/mod_info.json", INFO)
            _write(root / "mods/p/mod_info.json", '{"id":"p"}')
            answer = {"mod_id": "m", "strategy": "NONE_NEEDED", "provider_set": [], "uncovered": []}
            with mock.patch.object(substitutes, "dependency_substitutes", return_value=answer) as asked:
                def run() -> int:
                    asked.reset_mock()
                    substitutes.dependency_graph(root / "q", [root / "mods"], checkpoint=root / "saved.jsonl")
                    return asked.call_count
                self.assertEqual((run(), run()), (2, 0))
                _write(root / "q/B/working/data/x.json", "{}")
                self.assertEqual(run(), 1)
                _write(root / "mods/p/data/hullmods/hull_mods.csv", "id\nnew_mod\n")
                self.assertEqual(run(), 2)


class StripPlanTests(unittest.TestCase):
    def test_a_deleted_variant_names_who_uses_it_and_every_faction_list_counts(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = root / "mod", _strip_core(root)
            for name, text in {
                "mod_info.json": INFO, "data/variants/v.variant": '{"variantId":"gone_Std","hullId":"gone_hull"}',
                "data/hulls/wing_data.csv": "id,variant\nw,gone_Std\n",
                "data/world/factions/f.faction": '{"id":"f","knownShips":{"hulls":["gone_hull"]},"priorityShips":{"hulls":["gone_hull"]},"hullFrequency":{"hulls":{"gone_hull":2}}}',
            }.items():
                _write(mod / name, text)
            plan = strip_plan(mod, core, ["hull:gone_hull"])
        by_file = {name: [edit for edit in plan["edits"] if edit["file"] == name] for name in ("data/variants/v.variant", "data/world/factions/f.faction")}
        [deletion] = by_file["data/variants/v.variant"]
        self.assertEqual(deletion["still_used_by"], ["data/hulls/wing_data.csv"])
        self.assertIn("still used by data/hulls/wing_data.csv", deletion["action"])
        self.assertEqual([edit["action"] for edit in by_file["data/world/factions/f.faction"]],
                         ["remove from knownShips.hulls", "remove from priorityShips.hulls", "remove from hullFrequency.hulls"])


if __name__ == "__main__":
    unittest.main()

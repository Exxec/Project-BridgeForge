"""probe-group fix-coverage (ROADMAP-3 93.10): what a run's log shows about the things a revival changed, and never more than that."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.probe import fix_coverage
from bridgeforge.probe.fix_coverage import FixCoverageError, changed_items, coverage, coverage_lines
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

HEAD = "id,name,system id,hints\n"


def _jar(path: Path, entries: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in entries.items():
            archive.writestr(zipfile.ZipInfo(name), text)  # a fixed date: two jars made either side of a tick would differ in bytes


def _line(check: str, status: str, subject: str, detail: str = "x") -> str:
    return f"1 [main] INFO  x  - BF-PROBE|0.3.13|{check}|{status}|{subject}|{detail}\n"


RAN = _line("content-ids", "OK", "all-content") + _line("content-parity", "INFO", "mod=m") + _line("class-sweep", "OK", "all-classes")
FOUGHT_A = _line("combat-deployment", "INFO", "h_a", "hull=h_a owner=0")
CONFIG = {"variants": {"h_a": "a_Std", "h_b": "b_Std"}, "content_variants": {"ship": ["a_Std", "b_Std"], "other": []}, "content_wings": [],
          "content_ship_hulls": {}, "class_sweep": ["p.Fix", "p.FixTwo", "p.Alone", "p.OnB"],
          "content_parity": {"m": {"hulls": ["h_a", "h_b"], "weapons": ["w_a", "w_b", "w-a"], "hullmods": ["hm_a"]}}}


class CoverageFixture(unittest.TestCase):
    def workspace(self, root: Path) -> Path:
        """Hull h_a (system s_a, weapon w_a) and hull h_b (system s_b, weapon w_b); original/ and working/ the same."""
        ws = root / "Ws"
        for tree in (ws / "original" / "M", ws / "working"):
            _write(tree / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            _write(tree / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,\nh_b,B,s_b,\n")
            _write(tree / "data" / "weapons" / "weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,100\nw-a,C,100\n")
            _write(tree / "data" / "hullmods" / "hull_mods.csv", "id,name,script\nhm_a,H,p.FixTwo\n")
            for side in ("a", "b"):
                _write(tree / "data" / "variants" / f"{side}_Std.variant", json.dumps(
                    {"variantId": f"{side}_Std", "hullId": f"h_{side}", "displayName": "S", "weaponGroups": [{"weapons": {"WS1": f"w_{side}"}}],
                     "hullMods": ["hm_a"] if side == "b" else []}))
                _write(tree / "data" / "shipsystems" / f"s_{side}.system", json.dumps(
                    {"id": f"s_{side}", "statsScript": "p.Fix" if side == "a" else "p.OnB"}))
            _jar(tree / "jars" / "m.jar", {f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "Alone", "OnB")})
        return ws

    def evidence(self, ws: Path, log: str, config: dict | None = None) -> dict[str, str]:
        return {f"{row['kind']} {row['id']}": row["evidence"] for row in coverage(ws, log, config or CONFIG)["items"]}

    def changed(self, ws: Path) -> Path:
        """Every item on both sides changed."""
        w = ws / "working" / "data"
        _write(w / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,X\nh_b,B,s_b,X\n")
        _write(w / "weapons" / "weapon_data.csv", "id,name,range\nw_a,A,200\nw_b,B,200\nw-a,C,200\n")
        for side in ("a", "b"):
            for path, key in ((w / "variants" / f"{side}_Std.variant", "fluxVents"), (w / "shipsystems" / f"s_{side}.system", "aiType")):
                path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), key: 5}), encoding="utf-8")
        _jar(ws / "working" / "jars" / "m.jar", {f"p/{n}.class": "2" for n in ("Fix", "FixTwo", "Alone", "OnB")})
        return ws


class ChangedItemsTests(CoverageFixture):
    def test_an_unchanged_workspace_has_no_items(self) -> None:
        with resolved_temp_dir() as root:
            found = changed_items(self.workspace(root))
        self.assertEqual(found, {"items": {}, "removed": [], "files": []})

    def test_rows_specs_classes_and_removals_are_told_apart(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,SHIP_WITH_MODULES\nh_new,N,,\n")
            _write(ws / "working" / "data" / "campaign" / "rules.csv", "id\n")
            _write(ws / "working" / "BRIDGEFORGE_CREDITS.txt", "x")
            (ws / "working" / "data" / "variants" / "b_Std.variant").unlink()
            _jar(ws / "working" / "jars" / "m.jar", {"p/Fix.class": "1", "p/Fix$Inner.class": "2", "p/New.class": "1", "p/Alone.class": "1"})
            found = changed_items(ws)
        self.assertEqual({key: item["what"] for key, item in found["items"].items()},
                         {("hull", "h_a"): ["hints"], ("hull", "h_new"): ["added"], ("class", "p.Fix"): ["inner class Inner"], ("class", "p.New"): ["code"]})
        # A class that is gone from the jar is a change too: Omega Trauma's five shadowed API classes were removed on purpose.
        self.assertEqual(found["removed"], [("class", "p.FixTwo"), ("class", "p.OnB"), ("hull", "h_b"), ("variant", "b_Std")])
        self.assertEqual(found["files"], ["data/campaign/rules.csv"])

    def test_a_hull_whose_file_is_gone_but_whose_row_changed_is_not_removed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "original" / "M" / "data" / "hulls" / "h_a.ship", '{"hullId": "h_a"}')
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,X\nh_b,B,s_b,\n")
            found = changed_items(ws)
        self.assertEqual((list(found["items"]), found["removed"]), ([("hull", "h_a")], []))

    def _what(self, ws: Path) -> dict[str, list[str]]:
        return {f"{kind} {ident}": item["what"] for (kind, ident), item in changed_items(ws)["items"].items()}

    def test_a_file_that_cannot_be_read_is_no_text_change(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            for tree, weapon in ((ws / "original" / "M", b"w_a"), (ws / "working", b"w_b")):
                (tree / "data" / "variants" / "odd.variant").write_bytes(b'{"variantId":"odd","displayName":"\xe9","x":"' + weapon + b'"')
                (tree / "data" / "variants" / "accent.variant").write_bytes(b'{"variantId":"accent","displayName":"\xe9","x":"' + weapon + b'"}')
            path = ws / "working" / "data" / "variants" / "a_Std.variant"
            path.write_text(path.read_text(encoding="utf-8").replace("{", "{ ", 1), encoding="utf-8")
            result = coverage(ws, RAN, CONFIG)
        rows = {row["id"]: row for row in result["items"]}
        self.assertEqual(rows["odd"]["what"], ["a file BridgeForge cannot read, so what changed is not known"])
        self.assertEqual(rows["accent"]["what"], ["x"])  # a byte that is not UTF-8 does not stop the game or this reader
        self.assertEqual(rows["a_Std"]["what"], ["written differently, same values"])  # it may be a repair the game needed
        self.assertEqual([rows[i]["text_only"] for i in ("odd", "a_Std")], [False, False])

    def test_comment_rows_dropped_columns_and_extra_cells(self) -> None:
        table = ("data", "hulls", "ship_data.csv")
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            original, working = (ws / "original" / "M").joinpath(*table), (ws / "working").joinpath(*table)
            _write(original, HEAD + "#A,h_a,s_a,\nh_b,B,s_b,X\n#note,h_c,,\n".replace("#A,h_a", "h_a,A").replace("#note,h_c", "#h_c,note"))
            _write(working, "id,name,system id\nh_a,A,s_a\nh_b,B,s_b,extra\n#h_c,other note,\n")
            self.assertEqual(self._what(ws), {"hull h_b": ["cells past the header", "hints"]})
            name_first = "name,id,system id\n"
            _write(original, name_first + "#A,h_a,s_a\nB,h_b,s_b\n")
            _write(working, name_first + "A,h_a,s_a\n#B,h_b,s_b\n")  # one hull switched on, one off
            found = changed_items(ws)
        self.assertEqual(({k: v["what"] for k, v in found["items"].items()}, found["removed"]), ({("hull", "h_a"): ["added"]}, [("hull", "h_b")]))

    def test_a_changed_file_that_gives_no_item_is_still_listed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            w = ws / "working"
            _write(w / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,\nh_b,B,s_b,\nh_b,B,s_b,\n")
            for tree, text in ((ws / "original" / "M", "1"), (w, "2")):
                _jar(tree / "jars" / "old_backup.jar", {"p/Alone.class": text})  # mod_info does not name it, so the game loads nothing of it
            _jar(w / "jars" / "m.jar", {**{f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "Alone", "OnB")}, "cfg/x.json": "1", "META-INF/MANIFEST.MF": "m"})
            _write(w / "data" / "scripts" / "Loose.java", "x")
            found = changed_items(ws)
            lines = coverage_lines(coverage(ws, RAN, CONFIG), limit=1)
        self.assertEqual((found["items"], found["removed"]), ({}, []))
        self.assertEqual(found["files"], ["data/hulls/ship_data.csv (no row's cells changed)", "data/scripts/Loose.java", "jars/m.jar!cfg/x.json",
                                          "jars/old_backup.jar"])
        self.assertIn("not judged, code and tables (3): data/hulls/ship_data.csv (no row's cells changed), data/scripts/Loose.java, jars/old_backup.jar",
                      "\n".join(lines))
        self.assertIn("not judged, other files (1): jars/m.jar!cfg/x.json", "\n".join(lines))

    def test_a_table_that_cannot_be_read_removes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", "changed")
            real = fix_coverage._rows
            with mock.patch.object(fix_coverage, "_rows", lambda path: None if path and path.read_text(encoding="utf-8") == "changed" else real(path)):
                found = changed_items(ws)
        self.assertEqual((found["removed"], found["files"]), ([], ["data/hulls/ship_data.csv (cannot be read)"]))
        with mock.patch("bridgeforge.scan.scan_json._read_csv_rows_lenient", return_value=None):
            self.assertIsNone(fix_coverage._rows(Path("x.csv")))

    def test_a_jar_that_was_only_renamed_changes_no_class(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            (ws / "working" / "jars" / "m.jar").rename(ws / "working" / "jars" / "n.jar")
            _write(ws / "working" / "mod_info.json", '{"id": "m", "jars": ["jars/n.jar"]}')
            found = changed_items(ws)
        self.assertEqual(found, {"items": {}, "removed": [], "files": ["mod_info.json (jars)"]})

    def _two_jars(self, ws: Path, original: tuple[dict, dict], working: tuple[dict, dict]) -> dict:
        for tree, pair in ((ws / "original" / "M", original), (ws / "working", working)):
            _write(tree / "mod_info.json", '{"id": "m", "jars": ["./jars/m.jar", "jars/FX.jar"]}')  # the file is Fx.jar
            for name, entries in zip(("m.jar", "Fx.jar"), pair):
                _jar(tree / "jars" / name, {f"p/{k}.class": v for k, v in entries.items()})
        return changed_items(ws)

    def test_a_change_to_either_of_two_copies_of_a_class_is_seen(self) -> None:
        for name, working in (("first", ({"Fix": "2"}, {"Fix": "9"})), ("second", ({"Fix": "1"}, {"Fix": "8"})), ("first dropped", ({}, {"Fix": "9"}))):
            with self.subTest(name), resolved_temp_dir() as root:
                found = self._two_jars(self.workspace(root), ({"Fix": "1"}, {"Fix": "9"}), working)
                self.assertEqual({k: v["what"] for k, v in found["items"].items()}, {("class", "p.Fix"): ["code"]})
        with resolved_temp_dir() as root:
            found = self._two_jars(self.workspace(root), ({"Fix": "1"}, {"Glow": "1"}), ({"Fix": "1"}, {"Glow": "2"}))
        self.assertEqual(found["items"][("class", "p.Glow")]["files"], ["jars/Fx.jar"])  # which jar it is in

    def test_an_original_jar_that_is_broken_does_not_stop_the_report(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "original" / "M" / "jars" / "m.jar", "not a zip")
            found = changed_items(ws)
        self.assertIn("jars/m.jar (the original cannot be read, so every class counts as changed)", found["files"])
        self.assertIn(("class", "p.Alone"), found["items"])

    def test_one_damaged_entry_is_marked_and_the_rest_compared(self) -> None:
        # Nightcross: one bad CRC among its original jar's 442 entries stopped the whole command.
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _jar(ws / "original" / "M" / "jars" / "m.jar", {**{f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "OnB")}, "p/Alone.class": "0", "junk.txt": "DAMAGE-ME"})
            path = ws / "original" / "M" / "jars" / "m.jar"
            path.write_bytes(path.read_bytes().replace(b"DAMAGE-ME", b"DAMAGE-IT", 1))
            found = changed_items(ws)
        self.assertEqual((list(found["items"]), found["files"]), ([("class", "p.Alone")], ["jars/m.jar!junk.txt"]))

    def test_a_named_jar_without_a_changed_class_is_still_listed(self) -> None:
        classes = {f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "Alone", "OnB")}
        for extra, expected in (({"META-INF/services/x": "1"}, ["jars/m.jar!META-INF/services/x"]),
                                ({"META-INF/MANIFEST.MF": "1", "META-INF/A.SF": "1"}, ["jars/m.jar (no class or other entry changed)"])):
            with self.subTest(expected), resolved_temp_dir() as root:
                ws = self.workspace(root)
                _jar(ws / "working" / "jars" / "m.jar", {**classes, **extra})
                self.assertEqual(changed_items(ws), {"items": {}, "removed": [], "files": expected})

    def test_what_mod_info_loads_is_listed_and_its_stamp_is_not(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"], "version": "2", "gameVersion": "x"}')
            self.assertEqual(changed_items(ws)["files"], [])
            _write(ws / "working" / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"], "modPlugin": "p.Alone", "dependencies": []}')
            lines = "\n".join(coverage_lines(coverage(ws, RAN, CONFIG)))
        self.assertIn("not judged, code and tables (1): mod_info.json (dependencies, modPlugin)", lines)

    def test_a_removal_is_not_hidden_by_another_change_to_the_same_id(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "original" / "M" / "data" / "hulls" / "h_a.ship", '{"hullId": "h_a"}')
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,Alpha,s_a,\nh_b,B,s_b,\n")
            row = coverage(ws, RAN, CONFIG)["items"][0]
        self.assertEqual((row["what"], row["text_only"]), (["its file or row was removed", "name"], False))

    def test_an_inner_class_that_shadowed_one_of_the_games_is_reported_when_gone(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            entries = {f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "Alone", "OnB")}
            _jar(ws / "original" / "M" / "jars" / "m.jar", {**entries, "com/fs/Api$Stack.class": "1"})
            self.assertEqual(changed_items(ws)["removed"], [("class", "com.fs.Api$Stack")])

    def test_a_jar_that_cannot_be_read_stops_with_its_name(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "jars" / "m.jar", "not a zip")
            with self.assertRaisesRegex(FixCoverageError, "m.jar cannot be read as a jar"):
                changed_items(ws)

    def test_without_an_original_there_is_no_answer(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Ws" / "working" / "mod_info.json", '{"id": "m"}')
            with self.assertRaisesRegex(FixCoverageError, "no single original"):
                changed_items(root / "Ws")


class EvidenceTests(CoverageFixture):
    def test_each_item_gets_the_strongest_evidence_the_log_holds(self) -> None:
        with resolved_temp_dir() as root:
            found = self.evidence(self.changed(self.workspace(root)), RAN + FOUGHT_A)
        self.assertEqual(found, {
            "hull h_a": "FOUGHT", "variant a_Std": "FOUGHT", "weapon w_a": "ABOARD", "system s_a": "ABOARD", "class p.Fix": "ABOARD",
            "hull h_b": "LOADED", "variant b_Std": "LOADED", "weapon w_b": "LOADED", "weapon w-a": "LOADED", "system s_b": "NOT_SEEN",
            "class p.OnB": "LOADED", "class p.FixTwo": "LOADED", "class p.Alone": "LOADED"})  # hm_a, FixTwo's hull mod, is on h_b only

    def test_a_run_without_the_checks_shows_nothing_it_did_not_log(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            self.assertEqual(set(self.evidence(ws, "").values()), {"NOT_SEEN"})
            only_sweep = self.evidence(ws, _line("class-sweep", "OK", "all-classes"))
        self.assertEqual({k for k, v in only_sweep.items() if v == "LOADED"}, {"class p.Fix", "class p.FixTwo", "class p.Alone", "class p.OnB"})

    def test_what_a_check_reported_is_not_loaded(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            log = RAN + _line("class-sweep", "FAIL", "p.OnB", "NoClassDefFoundError") + _line("content-ids", "FAIL", "variant:b_Std") + _line("content-ids", "FAIL", "variant:xa_Std") \
                + _line("content-parity", "FAIL", "mod=m", "kind=weapons missing 2/3: w_b")
            found = self.evidence(ws, log)
        self.assertEqual(found["variant a_Std"], "LOADED")  # xa_Std, which ends the same, is the one reported
        self.assertEqual([found[k] for k in ("class p.OnB", "variant b_Std", "weapon w_b", "weapon w_a", "weapon w-a")],
                         ["NOT_SEEN", "NOT_SEEN", "NOT_SEEN", "LOADED", "LOADED"])

    def test_a_check_that_stopped_part_way_vouches_for_nothing(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            found = self.evidence(ws, _line("class-sweep", "FAIL", "p.OnB") + _line("content-ids", "FAIL", "variant:zzz") + _line("content-parity", "INFO", "mod=other"))
        self.assertEqual(set(found.values()), {"NOT_SEEN"})

    def test_a_list_of_missing_ids_the_probe_cut_vouches_for_none(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            found = self.evidence(ws, RAN + _line("content-parity", "FAIL", "mod=m", "kind=weapons missing 1/3: w_a ..."))
        self.assertEqual(found["weapon w_b"], "NOT_SEEN")

    def test_another_mods_missing_content_says_nothing_about_this_one(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            found = self.evidence(ws, RAN + _line("content-parity", "FAIL", "mod=other", "kind=weapons missing 1/3: w_b"))
        self.assertEqual(found["weapon w_b"], "LOADED")

    def test_a_name_inside_a_longer_name_is_not_that_item(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            _write(ws / "working" / "data" / "shipsystems" / "s_a.system", '{"id": "s_a", "statsScript": "p.AloneTwo", "aiScript": "q.p.Alone"}')
            found = self.evidence(ws, RAN + FOUGHT_A + _line("content-parity", "FAIL", "mod=m", "kind=weapons missing 1/3: w_a2, w_b-x, xw-a"))
        self.assertEqual(found["class p.Alone"], "LOADED")  # not aboard through p.AloneTwo or q.p.Alone
        self.assertEqual((found["weapon w_b"], found["weapon w-a"]), ("LOADED", "LOADED"))

    def test_an_inner_class_alone_is_not_what_the_probe_loaded(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _jar(ws / "working" / "jars" / "m.jar", {**{f"p/{n}.class": "1" for n in ("Fix", "FixTwo", "Alone", "OnB")}, "p/Fix$Inner.class": "2", "p/OnB$New.class": "1"})
            found = self.evidence(ws, RAN + FOUGHT_A)
        self.assertEqual(found, {"class p.Fix": "ABOARD", "class p.OnB": "NOT_SEEN"})

    def test_the_mods_plugin_is_said_to_run_at_start_up(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            _write(ws / "working" / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"], "modPlugin": "p.Alone"}')
            rows = {row["id"]: row for row in coverage(ws, RAN, CONFIG)["items"]}
        self.assertIn("plugin", rows["p.Alone"]["why"])
        self.assertEqual(rows["p.FixTwo"]["why"].split(";")[0], "loaded, not linked or run")

    def test_an_id_shared_across_kinds_vouches_for_its_own_kind_only(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "hullmods" / "hull_mods.csv", "id,name,script\nhm_a,H,p.FixTwo\na_Std,X,\n")
            self.assertEqual(self.evidence(ws, RAN), {"hullmod a_Std": "NOT_SEEN"})

    def test_a_class_nobody_swept_is_not_seen(self) -> None:
        with resolved_temp_dir() as root:
            found = self.evidence(self.changed(self.workspace(root)), RAN, {**CONFIG, "class_sweep": ["p.FixTwo"]})
        self.assertEqual((found["class p.Fix"], found["class p.FixTwo"]), ("NOT_SEEN", "LOADED"))


class AboardTests(CoverageFixture):
    """Each way a ship that fought carries something, one at a time: the item is ABOARD with it and not without it."""

    def _aboard(self, files: dict[str, object], item: str, table: str = "") -> bool:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            data = ws / "working" / "data"
            for name, content in files.items():
                _write(data / name, content if isinstance(content, str) else json.dumps(content))
            tables = {"weapon": ("weapons/weapon_data.csv", "id,name\nX,x\n"), "wing": ("hulls/wing_data.csv", "id,variant,range\nX,f_Std,9\n"),
                      "system": ("shipsystems/ship_systems.csv", "id,name,flux\nX,x,9\n"), "hullmod": ("hullmods/hull_mods.csv", "id,name,script\nX,x,\n")}
            name, text = tables[item]
            if name not in files:
                _write(data / name, text)
            return self.evidence(ws, RAN + FOUGHT_A).get(f"{item} X") == "ABOARD"

    def test_built_ins_skins_rows_and_variants(self) -> None:
        variant = {"variantId": "a_Std", "hullId": "h_a"}
        cases = {
            "weapon in a .ship": ({"hulls/h_a.ship": {"hullId": "h_a", "builtInWeapons": {"WS": "X"}}}, "weapon"),
            "wing in a .ship": ({"hulls/h_a.ship": {"hullId": "h_a", "builtInWings": ["X"]}}, "wing"),
            "hull mod in a .ship": ({"hulls/h_a.ship": {"hullId": "h_a", "builtInMods": ["X"]}}, "hullmod"),
            "system of a .skin": ({"hulls/skins/h_a.skin": {"skinHullId": "h_a", "systemId": "X"}}, "system"),
            "defence in the row": ({"hulls/ship_data.csv": "id,system id,defense id\nh_a,s_a,X\n"}, "system"),
            "system in the row": ({"hulls/ship_data.csv": "id,system id,defense id\nh_a,X,\n"}, "system"),
            "wing of the variant": ({"variants/a_Std.variant": {**variant, "wings": ["X"]}}, "wing"),
            "hull mod": ({"variants/a_Std.variant": {**variant, "hullMods": ["X"]}}, "hullmod"),
            "permanent hull mod": ({"variants/a_Std.variant": {**variant, "permaMods": ["X"]}}, "hullmod"),
            "s-mod": ({"variants/a_Std.variant": {**variant, "sMods": ["X"]}}, "hullmod"),
        }
        for name, (files, kind) in cases.items():
            with self.subTest(name):
                self.assertTrue(self._aboard(files, kind))
                other = {k.replace("h_a", "h_b"): json.loads(json.dumps(v).replace("h_a", "h_b").replace("a_Std", "b_Std")) for k, v in files.items()}
                self.assertFalse(self._aboard(other, kind))  # on the hull that did not fight

    def test_a_modules_variant_fought_when_its_hull_did(self) -> None:
        files = {"variants/a_Std.variant": {"variantId": "a_Std", "hullId": "h_a", "modules": [{"WS 1": "mod_Std"}]},
                 "variants/mod_Std.variant": {"variantId": "mod_Std", "hullId": "h_mod", "weaponGroups": [{"weapons": {"W": "X"}}]}}
        module = _line("combat-deployment", "INFO", "", "hull=h_mod owner=0")
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            for name, content in files.items():
                _write(ws / "working" / "data" / name, json.dumps(content))
            _write(ws / "working" / "data" / "weapons" / "weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,100\nw-a,C,100\nX,x,1\n")
            with_module, without = self.evidence(ws, RAN + FOUGHT_A + module), self.evidence(ws, RAN + FOUGHT_A)
        self.assertEqual((with_module["variant mod_Std"], with_module["weapon X"]), ("FOUGHT", "ABOARD"))
        self.assertEqual((without["variant mod_Std"], without["weapon X"]), ("NOT_SEEN", "NOT_SEEN"))

    def test_two_module_variants_on_one_hull_are_aboard_not_fought(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            variants = ws / "working" / "data" / "variants"
            _write(variants / "a_Std.variant", json.dumps({"variantId": "a_Std", "hullId": "h_a", "modules": {"L": "m_L", "R": "m_R"}}))
            for name in ("m_L", "m_R"):
                _write(variants / f"{name}.variant", json.dumps({"variantId": name, "hullId": "h_mod"}))
            found = self.evidence(ws, RAN + FOUGHT_A + _line("combat-deployment", "INFO", "", "hull=h_mod owner=0"))
        self.assertEqual((found["variant m_L"], found["variant m_R"]), ("ABOARD", "ABOARD"))

    def test_a_table_spelled_in_another_case_is_read(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            table = ws / "working" / "data" / "hulls" / "ship_data.csv"
            text = table.read_text(encoding="utf-8")
            table.unlink()
            _write(table.with_name("Ship_Data.csv"), text)
            self.assertEqual(self.evidence(ws, RAN + FOUGHT_A)["system s_a"], "ABOARD")

    def test_an_extra_loadout_fought_when_a_ship_was_named_after_it(self) -> None:
        extra = _line("combat-deployment", "INFO", "h_a as a_Hidden", "hull=h_a owner=0")
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "variants" / "a_Hidden.variant", json.dumps({"variantId": "a_Hidden", "hullId": "h_a", "weaponGroups": [{"weapons": {"W": "w_b"}}]}))
            _write(ws / "working" / "data" / "weapons" / "weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,7\nw-a,C,100\n")
            fought, without = self.evidence(ws, RAN + FOUGHT_A + extra), self.evidence(ws, RAN + FOUGHT_A)
        self.assertEqual((fought["variant a_Hidden"], fought["weapon w_b"]), ("FOUGHT", "ABOARD"))
        self.assertEqual((without["variant a_Hidden"], without["weapon w_b"]), ("NOT_SEEN", "LOADED"))

    def test_an_extra_loadout_does_not_vouch_for_the_planned_one(self) -> None:
        # Review of 93.30: the planned ship was in a round that never started, and its variant read FOUGHT through the extra ship's hull.
        extra = _line("combat-deployment", "INFO", "h_a as a_Hidden", "hull=h_a owner=0")
        with resolved_temp_dir() as root:
            found = self.evidence(self.changed(self.workspace(root)), RAN + extra)
        self.assertEqual((found["hull h_a"], found["variant a_Std"], found["weapon w_a"]), ("FOUGHT", "LOADED", "LOADED"))

    def test_a_carried_wings_fighter_is_aboard_and_never_fought(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            data = ws / "working" / "data"
            _write(data / "variants" / "a_Std.variant", json.dumps({"variantId": "a_Std", "hullId": "h_a", "wings": ["wg"]}))
            _write(data / "variants" / "f_Std.variant", json.dumps({"variantId": "f_Std", "hullId": "h_f", "weaponGroups": [{"weapons": {"W": "gun"}}]}))
            _write(data / "hulls" / "wing_data.csv", "id,variant,range\nwg,f_Std,1\n")
            _write(data / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,\nh_b,B,s_b,\nh_f,F,,FIGHTER\n")
            _write(data / "weapons" / "weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,100\nw-a,C,100\ngun,x,1\n")
            found = self.evidence(ws, RAN + FOUGHT_A)
        self.assertEqual({k: found[k] for k in ("wing wg", "hull h_f", "variant f_Std", "weapon gun")}, dict.fromkeys(("wing wg", "hull h_f", "variant f_Std", "weapon gun"), "ABOARD"))

    def test_a_class_is_found_through_a_weapon_its_projectile_and_not_a_comment(self) -> None:
        for name, files, expected in (("weapon", {"w_a.wpn": {"id": "w_a", "everyFrameEffect": "p.Alone"}}, "ABOARD"),
                                      ("projectile", {"w_a.wpn": {"id": "w_a", "projectileSpecId": "shot"}, "s.proj": {"id": "shot", "onHitEffect": "p.Alone"}}, "ABOARD"),
                                      ("comment", {"w_a.wpn": '{"id": "w_a",\n#"everyFrameEffect": "p.Alone"\n}'}, "LOADED")):
            with self.subTest(name), resolved_temp_dir() as root:
                ws = self.workspace(root)
                for file, content in files.items():
                    _write(ws / "working" / "data" / "weapons" / file, content if isinstance(content, str) else json.dumps(content))
                _jar(ws / "working" / "jars" / "m.jar", {**{f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "FixTwo", "OnB")}, "p/Alone.class": "2"})
                self.assertEqual(self.evidence(ws, RAN + FOUGHT_A)["class p.Alone"], expected)


class UsedTests(CoverageFixture):
    """What probe 0.3.14 logs about use in battle (93.10): FSF ExtendPack's fixed system was on ships that fought, and never shown running."""

    LOOKED = _line("probe", "INFO", "combat", "START") + _line("combat-use", "INFO", "combat", "systems=1 weapons=1 problems=0")

    def _systems(self, ws: Path, cells: str = "1,2,1,5,") -> Path:
        """Both trees list s_a in ship_systems.csv; the working one changed a column that is not a time."""
        for tree, flux in ((ws / "original" / "M", "1"), (ws / "working", "2")):
            _write(tree / "data" / "shipsystems" / "ship_systems.csv", f"id,flux/use,charge up,active,down,cooldown,max uses\ns_a,{flux},{cells}\n")
        return ws

    def _why(self, ws: Path, log: str) -> dict[str, tuple[str, str]]:
        return {f"{row['kind']} {row['id']}": (row["evidence"], row["why"]) for row in coverage(ws, log, CONFIG)["items"]}

    def test_a_system_and_weapon_that_were_used_and_the_class_the_system_names(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            log = RAN + FOUGHT_A + _line("combat-system-first", "INFO", "s_a", "started on hull=h_a") + _line("combat-system-first", "INFO", "s_a", "ended on hull=h_a") \
                + _line("combat-system", "INFO", "s_a", "started=3 ended=2 hulls=h_a") + _line("combat-weapons", "INFO", "fired", "w_a,zz") + self.LOOKED
            found = self._why(ws, log)
        self.assertEqual(found["system s_a"], ("USED", "switched on 3x, ended 2x in a battle"))
        self.assertEqual(found["weapon w_a"], ("USED", "fired or began to in a battle"))
        self.assertEqual(found["class p.Fix"], ("USED", "the script of system s_a (switched on 3x, ended 2x)"))
        self.assertEqual((found["hull h_a"][0], found["weapon w_b"][0], found["system s_b"][0], found["class p.OnB"][0]), ("FOUGHT", "LOADED", "NOT_SEEN", "LOADED"))

    def test_not_used_is_only_said_by_a_probe_that_looked(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._systems(self.changed(self.workspace(root)))
            older, looked = self._why(ws, RAN + FOUGHT_A), self._why(ws, RAN + FOUGHT_A + self.LOOKED)
        self.assertEqual(older["system s_a"], ("ABOARD", "with a ship that fought; the log does not show it in use"))
        self.assertEqual(looked["system s_a"], ("ABOARD", "with a ship that fought; not used in the battle"))
        self.assertEqual(looked["weapon w_a"][1], "with a ship that fought; not used in the battle")

    def test_a_battle_that_crashed_still_shows_which_system_had_run(self) -> None:
        started = _line("combat-system-first", "INFO", "s_a", "started on hull=h_a")
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            only_started, ended = self._why(ws, FOUGHT_A + started), self._why(ws, FOUGHT_A + started + _line("combat-system-first", "INFO", "s_a", "ended on hull=h_a"))
        self.assertEqual(only_started["system s_a"], ("USED", "switched on 1x, never seen to end in a battle"))
        self.assertIn("ended 1x", ended["class p.Fix"][1])

    def test_a_hull_mod_named_like_a_weapon_that_fired_was_not_used(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "hullmods" / "hull_mods.csv", "id,name,script\nhm_a,H,p.FixTwo\nw_a,X,\n")
            self.assertEqual(self.evidence(ws, _line("combat-weapons", "INFO", "fired", "w_a") + self.LOOKED), {"hullmod w_a": "NOT_SEEN"})

    def test_not_used_needs_every_battle_watched_to_its_end(self) -> None:
        start = _line("probe", "INFO", "combat", "START")
        problem = start + _line("combat-use", "WARN", "combat", "systems=1 weapons=1 problems=3 first=x")
        with resolved_temp_dir() as root:
            ws = self._systems(self.changed(self.workspace(root)))
            for name, log in (("the second crashed", self.LOOKED + start), ("a ship's use was lost", problem), ("no battle", "")):
                with self.subTest(name):
                    self.assertIn("does not show it in use", self._why(ws, RAN + FOUGHT_A + log)["weapon w_a"][1])
            self.assertIn("not used in the battle", self._why(ws, RAN + FOUGHT_A + self.LOOKED * 2)["weapon w_a"][1])

    def test_a_system_the_probe_cannot_see_is_not_called_unused(self) -> None:
        for cells, words in ((",,,,", "starts and ends within a frame"), (",,,5,", "not used in the battle"), (",,,,3", "not used in the battle"), ("x,,,,", "'charge up' cannot be read")):
            with self.subTest(cells), resolved_temp_dir() as root:
                ws = self._systems(self.workspace(root), cells)
                self.assertIn(words, self._why(ws, RAN + FOUGHT_A + self.LOOKED)["system s_a"][1])
        with resolved_temp_dir() as root:
            self.assertIn("not in the mod's own table", self._why(self.changed(self.workspace(root)), RAN + FOUGHT_A + self.LOOKED)["system s_a"][1])

    def test_a_crash_in_the_second_battle_adds_to_the_first(self) -> None:
        # FSF's pattern: a crash as the system ends must not be hidden by an earlier battle in which it ended.
        first = _line("combat-system-first", "INFO", "s_a", "started on hull=h_a")
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            log = first + _line("combat-system", "INFO", "s_a", "started=1 ended=1 hulls=h_a") + self.LOOKED + first
            self.assertEqual(self._why(ws, log)["system s_a"][1], "switched on 2x, ended 1x in a battle")

    def test_a_class_is_used_only_as_the_script_of_a_system_that_ran(self) -> None:
        used = _line("combat-system", "INFO", "s_a", "started=1 ended=1 hulls=h_a") + _line("combat-weapons", "INFO", "fired", "w_a") + self.LOOKED
        cases = {"ai script": ("shipsystems/s_a.system", {"id": "s_a", "statsScript": "q.Other", "aiScript": "p.Alone"}),
                 "on-hit effect": ("weapons/w_a.wpn", {"id": "w_a", "onHitEffect": "p.Alone"})}
        for name, (file, content) in cases.items():
            with self.subTest(name), resolved_temp_dir() as root:
                ws = self.changed(self.workspace(root))
                _write(ws / "working" / "data" / file, json.dumps(content))
                level, why = self._why(ws, RAN + FOUGHT_A + used)["class p.Alone"]
                self.assertEqual(level, "ABOARD")
                self.assertIn("whether this code ran is not shown", why)

    def test_an_inner_class_is_not_used_through_its_outer_one(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _jar(ws / "working" / "jars" / "m.jar", {**{f"p/{n}.class": "1" for n in ("Fix", "FixTwo", "Alone", "OnB")}, "p/Fix$Inner.class": "2"})
            level, why = self._why(ws, RAN + FOUGHT_A + _line("combat-system", "INFO", "s_a", "started=1 ended=1 hulls=h_a"))["class p.Fix"]
        self.assertEqual(level, "ABOARD")
        self.assertIn("only an inner class changed", why)

    def test_two_battles_are_added_up(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.changed(self.workspace(root))
            found = self._why(ws, "".join(_line("combat-system", "INFO", "s_a", f"started={n} ended=1 hulls=h_a") for n in (2, 3)))
        self.assertEqual(found["system s_a"][1], "switched on 5x, ended 2x in a battle")


class LinesTests(CoverageFixture):
    def test_what_was_not_seen_comes_first_and_translations_are_counted_apart(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,Alpha,s_a,\nh_b,B,s_b,X\n")
            path = ws / "working" / "data" / "variants" / "a_Std.variant"
            path.write_text(path.read_text(encoding="utf-8").replace('"S"', '"Standard"'), encoding="utf-8")
            _write(ws / "working" / "data" / "shipsystems" / "s_b.system", '{"id": "s_b", "statsScript": "p.OnB", "aiType": 1}')
            result = coverage(ws, RAN + FOUGHT_A, CONFIG)
        lines = coverage_lines(result)
        self.assertEqual(lines[0], "Ws: 2 changed item(s): 0 FOUGHT, 0 USED, 0 ABOARD, 1 LOADED, 1 NOT_SEEN")
        self.assertIn("NOT_SEEN system s_b (aiType)", lines[1])
        self.assertIn("only their text changed: 2 more", "\n".join(lines))

    def test_long_lists_are_cut_and_say_so(self) -> None:
        items = [{"kind": "hull", "id": f"h{i}", "what": ["hints"], "evidence": "NOT_SEEN", "why": "w", "text_only": False} for i in range(5)]
        lines = coverage_lines({"workspace": "W", "items": items, "counts": {"FOUGHT": 0, "USED": 0, "ABOARD": 0, "LOADED": 0, "NOT_SEEN": 5}, "removed": [],
                                "files": ["a", "b", "c"]}, limit=2)
        self.assertIn("  NOT_SEEN and 3 more (--json lists them)", lines)
        self.assertIn("a, b and 1 more", lines[-1])


class CommandTests(CoverageFixture):
    def _main(self, ws: Path, rig: Path, *extra: str) -> tuple[int, str]:
        from bridgeforge.cli import main

        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = main(["probe-group", "fix-coverage", str(ws), "T", "--rig", str(rig), "--queue", str(ws.parent), *extra])
        return code, out.getvalue()

    def test_the_run_is_named_and_a_changed_working_copy_is_said(self) -> None:
        from bridgeforge.run_manifest import _tree_hash

        with resolved_temp_dir() as root:
            ws, rig = self.workspace(root), root / "rig"
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,X\nh_b,B,s_b,\n")
            _write(rig / "logs" / "T.stdout.log", RAN + FOUGHT_A)
            held = _tree_hash(ws / "working")
            manifest = {"targets": {"m": {"candidate_sha256": held}}, "enabled": [{"id": "m", "staged_sha256": held}]}
            inputs = {"config": json.dumps(CONFIG).encode("utf-8"), "source": "", "enabled": None}
            with mock.patch("bridgeforge.run_manifest.run_inputs", return_value=inputs), \
                    mock.patch("bridgeforge.run_manifest.read_manifest", return_value=manifest):
                same = self._main(ws, rig)
                _write(ws / "working" / "data" / "x.txt", "later")
                later = self._main(ws, rig)
                manifest["targets"] = {}
                other = self._main(ws, rig, "--json")
        self.assertEqual(same[0], 0)
        self.assertNotIn("WARN", same[1])
        self.assertIn("FOUGHT   hull h_a (hints): in a battle", same[1])
        self.assertIn("WARN: the working copy has changed since the run", later[1])
        self.assertEqual(json.loads(other[1])["warning"], "this mod was not a target of the run")

    def test_a_folder_that_is_no_workspace_or_a_run_that_is_not_there_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            (root / "rig").mkdir()
            self.assertEqual(self._main(root / "nothing", root / "rig")[0], 2)
            self.assertEqual(self._main(ws, root / "rig")[0], 2)


if __name__ == "__main__":
    unittest.main()

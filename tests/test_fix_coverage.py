"""probe-group fix-coverage (ROADMAP-3 93.10): what a run's log shows about the things a revival changed, and never more than that."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.probe.fix_coverage import FixCoverageError, changed_items, coverage, coverage_lines
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

HEAD = "id,name,system id,hints\n"


def _jar(path: Path, entries: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in entries.items():
            archive.writestr(name, text)


def _line(check: str, status: str, subject: str, detail: str = "x") -> str:
    return f"1 [main] INFO  x  - BF-PROBE|0.3.13|{check}|{status}|{subject}|{detail}\n"


RAN = _line("content-ids", "OK", "all-content") + _line("content-parity", "INFO", "mod=m") + _line("class-sweep", "OK", "all-classes")
FOUGHT_A = _line("combat-deployment", "INFO", "h_a", "hull=h_a owner=0")
CONFIG = {"variants": {"h_a": "a_Std", "h_b": "b_Std"}, "content_variants": {"ship": ["a_Std", "b_Std"], "other": []}, "content_wings": [],
          "content_ship_hulls": {}, "class_sweep": ["p.Fix", "p.Fix$Inner", "p.FixTwo", "p.Alone", "p.OnB"],
          "content_parity": {"m": {"hulls": ["h_a", "h_b"], "weapons": ["w_a", "w_b", "w-a"], "hullmods": ["hm_a"]}}}


class CoverageFixture(unittest.TestCase):
    def workspace(self, root: Path) -> Path:
        """Hull h_a (system s_a, weapon w_a) and hull h_b (system s_b, weapon w_b); original/ and working/ the same."""
        ws = root / "Ws"
        for tree in (ws / "original" / "M", ws / "working"):
            _write(tree / "mod_info.json", '{"id": "m"}')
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
                         {("hull", "h_a"): ["hints"], ("hull", "h_new"): ["added"], ("class", "p.Fix"): ["code"], ("class", "p.New"): ["code"]})
        self.assertEqual(found["removed"], [("hull", "h_b"), ("variant", "b_Std")])
        self.assertEqual(found["files"], ["data/campaign/rules.csv"])

    def test_a_hull_whose_file_is_gone_but_whose_row_changed_is_not_removed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.workspace(root)
            _write(ws / "original" / "M" / "data" / "hulls" / "h_a.ship", '{"hullId": "h_a"}')
            _write(ws / "working" / "data" / "hulls" / "ship_data.csv", HEAD + "h_a,A,s_a,X\nh_b,B,s_b,\n")
            found = changed_items(ws)
        self.assertEqual((list(found["items"]), found["removed"]), ([("hull", "h_a")], []))

    def test_without_an_original_there_is_no_answer(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Ws" / "working" / "mod_info.json", '{"id": "m"}')
            with self.assertRaisesRegex(FixCoverageError, "no single original"):
                changed_items(root / "Ws")


class EvidenceTests(CoverageFixture):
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
            log = RAN + _line("class-sweep", "FAIL", "p.OnB", "NoClassDefFoundError") + _line("content-ids", "FAIL", "variant:b_Std") \
                + _line("content-parity", "FAIL", "mod=m", "kind=weapons missing 2/3: w_b")
            found = self.evidence(ws, log)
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

    def test_a_class_nobody_swept_is_not_seen(self) -> None:
        with resolved_temp_dir() as root:
            found = self.evidence(self.changed(self.workspace(root)), RAN, {**CONFIG, "class_sweep": ["p.FixTwo"]})
        self.assertEqual((found["class p.Fix"], found["class p.FixTwo"]), ("NOT_SEEN", "LOADED"))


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
        self.assertEqual(lines[0], "Ws: 2 changed item(s): 0 FOUGHT, 0 ABOARD, 1 LOADED, 1 NOT_SEEN")
        self.assertIn("NOT_SEEN system s_b (aiType)", lines[1])
        self.assertIn("only their text changed: 2 more", "\n".join(lines))

    def test_long_lists_are_cut_and_say_so(self) -> None:
        items = [{"kind": "hull", "id": f"h{i}", "what": ["hints"], "evidence": "NOT_SEEN", "why": "w", "text_only": False} for i in range(5)]
        lines = coverage_lines({"workspace": "W", "items": items, "counts": {"FOUGHT": 0, "ABOARD": 0, "LOADED": 0, "NOT_SEEN": 5}, "removed": [],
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
            manifest = {"targets": {"m": {"candidate_sha256": _tree_hash(ws / "working")}}}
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

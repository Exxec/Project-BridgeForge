"""`research report`: a statement of absence needs everything read, and a label needs evidence that is there and about this mod (ROADMAP-3 106.3, area 6 B3, B8 to B14)."""
from __future__ import annotations

import json
import os
import sqlite3
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from bridgeforge.behavior_discovery import build_archaeology, build_behavior_model
from bridgeforge.research.research_atlas import database_implementers, database_status, tree_concepts
from bridgeforge.research.research_case import content_parity_for, locate_peer, locate_trees
from bridgeforge.research.research_changelog import tree_changelog_quotes
from bridgeforge.research.research_claims import Ledger, change_hypotheses, feature_claims, gate_claims, live_claims, parity_claims
from bridgeforge.research.research_compare import compare
from bridgeforge.research.research_decompile import excerpt
from bridgeforge.research.research_dseries import behavior_model, load_graph
from bridgeforge.research.research_reconcile import Concept
from bridgeforge.research.research_render import render_markdown
from bridgeforge.research.research_report import build_report
from bridgeforge.research.research_runs import gates_for, live_records
from bridgeforge.research.research_search import name_places, search_tree, summarize
from bridgeforge.research.research_terms import Matcher
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_research_report import gate, make_atlas, make_repo, make_workspace

HULL_MODS = "id,name,script\n"
CLOAKER = "package data.hullmods;\npublic class PhaseCloaker {\n}\n"


def mod(folder: Path, ident: str, **files: str) -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": ident, "name": ident, "version": "1.0", "gameVersion": "0.98a"}))
    for name, text in files.items():
        _write(folder / name, text)
    return folder


def hull_mods(*ids: str) -> dict[str, str]:
    return {"data/hullmods/hull_mods.csv": HULL_MODS + "".join(f"{ident},{ident},\n" for ident in ids)}


def damaged_jar(path: Path, entries: dict[str, bytes], bad: str) -> Path:
    """A jar whose one entry has a deflate stream that cannot be read (zlib.error), the others being whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        info = archive.getinfo(bad)
    data = bytearray(path.read_bytes())
    start = info.header_offset + 30 + len(bad)
    data[start:start + 2] = b"\xff\xff"
    path.write_bytes(data)
    return path


def report(root: Path, ws: Path, feature: str) -> dict:
    return build_report(feature, ws, "q?", atlas_db=root / "none.sqlite", repo=root, build=False, decompile=False)


def texts(rows: list[dict], section: str | None = None) -> str:
    return "\n".join(row["text"] for row in rows if section in (None, row.get("section")))


def compared(old: Path, new: Path, term: str, records: list[dict] | None = None, unread: frozenset[str] = frozenset()) -> dict:
    trees = {"working": tree_concepts(new, Matcher((term,))), "original": tree_concepts(old, Matcher((term,)))}
    return compare(trees, {"working": "working", "original": "original"}, [], [], records or [], unread)


class SearchTests(unittest.TestCase):
    def test_a_damaged_entry_or_jar_is_named_and_the_rest_is_still_read(self) -> None:
        with resolved_temp_dir() as root:
            damaged_jar(root / "jars" / "m.jar", {"a/Bad.class": b"x" * 400, "a/Good.class": b"calls zapper"}, "a/Bad.class")
            _write(root / "jars" / "gone.jar", "not a zip")
            found = search_tree(root, Matcher(("zapper",)))
        self.assertEqual([h["file"] for h in found.hits], ["jars/m.jar!a/Good.class"])
        self.assertEqual({u["file"] for u in found.unread}, {"jars/m.jar!a/Bad.class", "jars/gone.jar"})
        self.assertTrue(all(u["content"] for u in found.unread))

    def test_large_and_unlisted_files_are_read_or_named_and_pictures_are_neither(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data" / "big.csv", "x" * 3_000_001)
            _write(root / "data" / "config.xml", "<a>zapper</a>")
            _write(root / "data" / "old.csv.bak", "zapper")
            (root / "blob.dat").write_bytes(b"\0zapper")
            (root / "inner.zip").write_bytes(b"PK")
            _write(root / "graphics" / "zapper.png", "\0")
            found = search_tree(root, Matcher(("zapper",)))
        self.assertEqual([(h["file"], h["how"]) for h in found.hits], [("data/config.xml", "text"), ("graphics/zapper.png", "file-name")])
        self.assertEqual({u["file"]: u["content"] for u in found.unread}, {"data/big.csv": True, "blob.dat": False, "inner.zip": False})

    def test_a_utf16_table_is_not_read_and_said_so(self) -> None:
        with resolved_temp_dir() as root:
            (root / "marked.csv").write_bytes("id\nzapper\n".encode("utf-16"))
            (root / "bare.csv").write_bytes("id\nzapper\n".encode("utf-16-le"))
            _write(root / "plain.csv", "id\nzapper\n")
            found = search_tree(root, Matcher(("zapper",)))
        self.assertEqual([h["file"] for h in found.hits], ["plain.csv"])
        self.assertEqual({u["file"]: u["content"] for u in found.unread}, {"marked.csv": True, "bare.csv": True})

    def test_names_are_found_whole_wherever_the_text_search_reads(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "options.ini", "Ion=1\nstation=2\nmy-ship=3\n")
            _write(root / "jars" / "src" / "a" / "Cloak.java", "x")
            _write(root / "data" / "a.json", '"graphics/ships/a.png", "graphics/other/b.png"')
            places = name_places(root, ["ion", "stat", "ship", "my-ship", "cloak", "graphics/ships/a.png", "graphics/ships/b.png", "gone"])
        self.assertEqual(places, {"ion": ["options.ini"], "ship": ["options.ini"], "my-ship": ["options.ini"], "cloak": ["jars/src/a/Cloak.java"], "graphics/ships/a.png": ["data/a.json"]})

    def test_a_full_class_name_is_found_in_a_jar_and_on_disk(self) -> None:
        with resolved_temp_dir() as root:
            root.joinpath("jars").mkdir()
            with zipfile.ZipFile(root / "jars" / "m.jar", "w") as archive:
                archive.writestr("data/hullmods/Other.class", b"nothing")
                archive.writestr("data/hullmods/User.class", b"Ldata/hullmods/Other;")
            _write(root / "data" / "hullmods" / "Other.java", "class Other {}")
            _write(root / "data" / "hullmods" / "hull_mods.csv", "x,data.hullmods.Other")
            files = {h["file"] for h in search_tree(root, Matcher(("data.hullmods.Other",))).hits}
            slashed = {h["file"] for h in search_tree(root, Matcher(("data/hullmods/Other",))).hits}
        self.assertEqual(files, {"jars/m.jar!data/hullmods/Other.class", "jars/m.jar!data/hullmods/User.class", "data/hullmods/Other.java", "data/hullmods/hull_mods.csv"})
        self.assertEqual(slashed, files)

    def test_a_file_name_term_keeps_its_dot(self) -> None:
        matcher = Matcher(("commands.csv", "data.world.System"))
        self.assertEqual(matcher.name_hits("commands/csv"), [])
        self.assertEqual(matcher.name_hits("data/console/commands.csv"), ["commands.csv"])
        self.assertEqual(matcher.name_hits("data/world/System.class"), ["data.world.System"])

    def test_every_match_is_counted_and_only_a_few_are_kept_to_show(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "data" / "a.csv", "zapper\n" * 50)
            found = search_tree(root, Matcher(("zapper",)))
        self.assertEqual((len(found.hits), summarize(found)["zapper"]["hits"], summarize(found)["zapper"]["files"]), (3, 50, 1))

    def test_no_occurrence_is_only_claimed_of_a_tree_that_was_read_whole(self) -> None:
        tree = {"label": "working", "rel": "working", "terms": ["zapper"], "term_summary": {}}
        for unread, expected in (([], "no occurrence of zapper"), ([{"file": "jars/m.jar", "why": "x", "content": True}], "this does not say it is absent")):
            ledger = Ledger()
            feature_claims(ledger, [{**tree, "unread": unread}])
            self.assertIn(expected, texts(ledger.claims))
            self.assertEqual("no occurrence" in texts(ledger.claims), not unread)
        ledger = Ledger()
        feature_claims(ledger, [{**tree, "unread": [{"file": "rules.xlsx", "why": "not a text file", "content": False}]}])
        self.assertIn("no occurrence of zapper in the working tree (working); not searched, being neither text nor code: rules.xlsx", texts(ledger.claims))


class BaselineTests(unittest.TestCase):
    def test_in_a_pack_the_mod_with_the_same_id_is_the_baseline(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "In operation" / "Case"
            mod(ws / "original" / "Pack" / "AAA", "aaa")
            mod(ws / "original" / "Pack" / "BBB", "bbb", **hull_mods("zapper"))
            mod(ws / "working", "bbb", **hull_mods("other"))
            result = report(root, ws, "zapper")
        self.assertEqual([(t["id"], t["rel"]) for t in result["trees"]], [("working", "working"), ("original", "original/Pack/BBB")])
        self.assertEqual((result["case"]["mod_ids"], result["comparison"]["change_counts"]), (["bbb"], {"absent-in-working": 1}))
        self.assertEqual([p["pair"] for p in result["migrations"]["pairs"]], ["BBB -> working"])
        left_out = next(i for i in result["inputs"] if i["name"] == "original-mods")
        self.assertEqual(left_out["status"], "SKIPPED")
        self.assertIn("Pack/AAA", left_out["note"])

    def test_a_pack_without_the_mod_gives_no_baseline(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("aaa", "ccc"):
                mod(root / "original" / "Pack" / name, name)
            mod(root / "working", "bbb")
            trees, left_out = locate_trees(root)
        self.assertEqual([t["label"] for t in trees], ["working"])
        assert left_out is not None
        self.assertEqual(left_out["status"], "MISSING")
        self.assertIn("no baseline", left_out["note"])

    def test_the_one_original_is_the_baseline_even_with_another_id(self) -> None:
        with resolved_temp_dir() as root:
            mod(root / "original" / "Old", "oldid")
            mod(root / "working", "newid")
            trees, left_out = locate_trees(root)
        self.assertEqual(([t["rel"] for t in trees], left_out), (["working", "original/Old"], None))

    def test_a_peer_of_several_mods_without_a_working_copy_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            mod(root / "original" / "A", "a")
            self.assertEqual(locate_peer(root)["path"].name, "A")  # type: ignore[index]
            mod(root / "original" / "B", "b")
            self.assertIsNone(locate_peer(root))


class PartialBaselineTests(unittest.TestCase):
    """A port's old tree that holds the code only: the ships stand in the other original of the same mod."""

    def _case(self, root: Path, ident: str = "m") -> Path:
        ws = root / "In operation" / "Case"
        ship = {"data/hulls/zapper.ship": '{"hullId": "zapper"}'}
        gone = {"data/variants/zapper_old.variant": '{"variantId": "zapper_old", "hullId": "zapper"}'}
        mod(ws / "original" / "M", ident, **ship, **gone, **hull_mods("zapper_mod"))
        mod(ws / "scratch" / "before", "m", **hull_mods("other"))
        mod(ws / "working", "m", **ship, **hull_mods("other", "zapper_mod"), **{"data/hulls/zapper_new.ship": '{"hullId": "zapper_new"}'})
        _write(ws / "working" / "reports" / "PORT_SOURCE.json", json.dumps({"old_tree": "scratch/before"}))
        return ws

    def test_what_stands_in_a_folder_the_baseline_lacks_is_judged_from_the_other_original(self) -> None:
        with resolved_temp_dir() as root:
            result = report(root, self._case(root), "zapper")
            markdown = render_markdown(result)
        self.assertEqual((result["comparison"]["baseline"], result["comparison"]["baseline_gaps"]), ("old-tree", {"original": ["data/hulls", "data/variants"]}))
        changes = {row["concept"]: (row["change"], row["judged_from"]) for row in result["comparison"]["rows"]}
        self.assertEqual(changes["zapper"], ("kept", ["original"]))
        self.assertEqual(changes["zapper_old"], ("absent-in-working", ["original"]))  # lost, though the baseline never had it
        self.assertEqual(changes["zapper_new"], ("added-in-working", []))
        self.assertEqual(changes["zapper_mod"], ("added-in-working", []))  # the baseline has data/hullmods: there it is new
        self.assertIn("the baseline (old-tree) is partial: it lacks data/hulls, data/variants, which the original tree has", texts(result["claims"], "changes"))
        self.assertIn("not in the baseline (old-tree)", texts(result["claims"], "changes"))
        self.assertIn("from old-tree (partial, completed from original) to working", markdown)
        self.assertIn("old-tree (scratch/before) is partial", next(i["note"] for i in result["inputs"] if i["name"] == "baseline"))

    def test_another_mods_folders_complete_nothing(self) -> None:
        with resolved_temp_dir() as root:
            result = report(root, self._case(root, "somebody_else"), "zapper")
        self.assertEqual(result["comparison"]["baseline_gaps"], {})
        self.assertEqual({row["concept"]: row["change"] for row in result["comparison"]["rows"]}["zapper"], "added-in-working")

    def test_an_unread_other_original_leaves_what_seems_added_undetermined(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._case(root)
            damaged_jar(ws / "original" / "M" / "jars" / "m.jar", {"a/Bad.class": b"x" * 400}, "a/Bad.class")
            rows = {row["concept"]: row["change"] for row in report(root, ws, "zapper")["comparison"]["rows"]}
        self.assertEqual((rows["zapper"], rows["zapper_new"]), ("kept", "undetermined"))


def record(category: str, reason: str = "x", **what: str) -> dict:
    return {"category": category, "reason": reason, "source": "upstream", "date": "2026-10-13", "target": next(iter(what.values())), **what}


def helper(package: str) -> dict[str, str]:
    return {f"{package.replace('.', '/')}/Helper.java": f"package {package};\npublic class Helper {{\n}}\n"}


class LossTests(unittest.TestCase):
    """One record, or one new definition, accounts for one loss."""

    def _losses(self, result: dict) -> tuple[str, str]:
        ledger = Ledger()
        change_hypotheses(ledger, result, {}, [])
        kept = {word: "\n".join(h["text"] for h in ledger.hypotheses if word in h["text"]) for word in ("on purpose", "no recorded decision")}
        return kept["on purpose"], kept["no recorded decision"]

    def test_a_record_of_the_class_leaves_the_row_of_that_name_unrecorded(self) -> None:
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **hull_mods("phasecloaker"), **{"data/hullmods/PhaseCloaker.java": CLOAKER})
            new = mod(root / "new", "m", **hull_mods("arc"))
            one = compared(old, new, "phasecloaker", [record("classes", item="data.hullmods.PhaseCloaker")])
            both = compared(old, new, "phasecloaker", [record("classes", item="data.hullmods.PhaseCloaker"), record("files", item="data/hullmods/hull_mods.csv")])
        self.assertEqual(one["rows"][0]["unrecorded"], ["hullmod phasecloaker"])
        purpose, unrecorded = self._losses(one)
        self.assertIn("phasecloaker (gone: class data.hullmods.PhaseCloaker))", purpose)
        self.assertIn("phasecloaker (gone: hullmod phasecloaker))", unrecorded)
        self.assertEqual((both["rows"][0]["unrecorded"], self._losses(both)[1]), ([], ""))

    def test_a_record_of_one_class_leaves_its_namesake_unrecorded(self) -> None:
        with resolved_temp_dir() as root:
            old, new = mod(root / "old", "m", **helper("data.a"), **helper("data.b")), mod(root / "new", "m", **hull_mods("arc"))
            result = compared(old, new, "Helper", [record("classes", item="data.a.Helper")])
            covered = compared(old, new, "Helper", [record("classes", pattern="data.*")])
        purpose, unrecorded = self._losses(result)
        self.assertIn("helper (gone: class data.a.Helper))", purpose)
        self.assertIn("helper (gone: class data.b.Helper))", unrecorded)
        self.assertEqual(self._losses(covered)[1], "")

    def test_two_classes_that_became_one_are_named_and_a_moved_one_is_not_lost(self) -> None:
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **helper("data.a"), **helper("data.b"))
            one, two = mod(root / "one", "m", **helper("data.c")), mod(root / "two", "m", **helper("data.c"), **helper("data.d"))
            lost, moved = compared(old, one, "Helper"), compared(old, two, "Helper")
        self.assertEqual((lost["rows"][0]["change"], moved["rows"][0]["change"]), ("definition-gone", "moved"))
        self.assertIn("class data.a.Helper, class data.b.Helper; new: class data.c.Helper", self._losses(lost)[1])

    def test_a_new_row_does_not_stand_in_for_a_lost_class(self) -> None:
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **{"data/hullmods/PhaseCloaker.java": CLOAKER})
            new = mod(root / "new", "m", **hull_mods("phasecloaker"))
            row = compared(old, new, "phasecloaker")["rows"][0]
            unread = compared(old, new, "phasecloaker", unread=frozenset({"working"}))["rows"][0]
        self.assertEqual((row["change"], unread["change"]), ("definition-gone", "undetermined"))

    def test_an_inner_class_follows_the_record_of_its_outer_class(self) -> None:
        def side(*names: str) -> dict:
            return {"cloaker$inner": Concept(names=set(names), files={"jars/m.jar"}, roles={"code-class"}, defines={f"class {name}": {"jars/m.jar"} for name in names})}

        labels = {"working": "working", "original": "original"}

        def explained(entry: dict, name: str) -> bool:
            return bool(compare({"working": {}, "original": side(name)}, labels, [], [], [entry])["rows"][0]["removal_records"])

        self.assertTrue(explained(record("classes", item="a.Cloaker"), "a.Cloaker$Inner"))
        self.assertFalse(explained(record("classes", item="a.Cloak"), "a.Cloaker$Inner"))

    def test_a_record_names_a_whole_id_not_a_part_of_one(self) -> None:
        def explained(item: str) -> bool:
            event = Concept(names={"ion_storm"}, files={"data/config/events.json"}, roles={"data-or-string"})
            return bool(compare({"working": {}, "original": {"ion_storm": event}}, {"working": "working", "original": "original"}, [], [], [record("events.json", item=item)])["rows"][0]["removal_records"])

        self.assertEqual([explained(item) for item in ("ion_storm", "ION_STORM", "ion", "storm")], [True, True, False, False])

    def test_only_a_loaded_jar_or_script_defines_a_class(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "jars" / "src" / "data" / "hullmods" / "PhaseCloaker.java", CLOAKER)
            _write(root / "data" / "scripts" / "PhaseCloaker.java", CLOAKER.replace("data.hullmods", "data.scripts"))
            found = tree_concepts(root, Matcher(("PhaseCloaker",)))["phasecloaker"]
        self.assertEqual(found.defines, {"class data.scripts.PhaseCloaker": {"data/scripts/PhaseCloaker.java"}})

    def test_a_record_that_names_no_term_still_explains_the_concept(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "In operation" / "Case"
            mod(ws / "original" / "M", "m", **hull_mods("zapper"))
            mod(ws / "working", "m")
            _write(ws / "working" / "reports" / "REMOVALS.json", json.dumps({"schema": 1, "removals": [
                {"category": "files", "item": "data/hullmods/hull_mods.csv", "reason": "folded", "source": "owner", "date": "2026-12-01"}]}))
            result = report(root, ws, "zapper")
        self.assertEqual((result["removals"], len(result["comparison"]["rows"][0]["removal_records"])), ([], 1))

    def test_a_name_left_in_the_text_is_not_called_absent(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "In operation" / "Case"
            mod(ws / "original" / "M", "m", **hull_mods("zapper", "zapper_two"))
            mod(ws / "working", "m", **hull_mods("arc"), **{"options.ini": "zapper=1\n"})
            result = report(root, ws, "zapper")
        self.assertEqual({r["concept"]: r["change"] for r in result["comparison"]["rows"]}, {"zapper": "text-only", "zapper_two": "absent-in-working"})
        self.assertIn("the name still occurs in its files; present in the baseline (original): zapper (in options.ini)", texts(result["claims"], "changes"))
        self.assertIn("absent from the working copy but present in the baseline (original): zapper_two", texts(result["claims"], "changes"))


class CompareTests(unittest.TestCase):
    def test_a_class_that_is_gone_is_not_hidden_by_the_row_that_stays(self) -> None:
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **hull_mods("phasecloaker"), **{"data/hullmods/PhaseCloaker.java": CLOAKER})
            new = mod(root / "new", "m", **hull_mods("phasecloaker"))
            row = compared(old, new, "phasecloaker")["rows"][0]
            same = compared(old, old, "phasecloaker")["rows"][0]
            result = compared(old, new, "phasecloaker")
        self.assertEqual((row["change"], row["definitions_gone"]), ("definition-gone", ["class data.hullmods.PhaseCloaker"]))
        self.assertEqual((same["change"], same["definitions_gone"]), ("kept", []))
        ledger = Ledger()
        change_hypotheses(ledger, result, {}, [])
        self.assertIn("phasecloaker (gone: class data.hullmods.PhaseCloaker)", texts(ledger.claims))
        self.assertIn("no recorded decision", texts(ledger.hypotheses))

    def test_a_class_in_another_package_is_moved_and_one_of_two_is_gone(self) -> None:
        elsewhere = {"data/scripts/PhaseCloaker.java": CLOAKER.replace("data.hullmods", "data.scripts")}
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **{"data/hullmods/PhaseCloaker.java": CLOAKER})
            new = mod(root / "new", "m", **elsewhere)
            both = mod(root / "both", "m", **{"data/hullmods/PhaseCloaker.java": CLOAKER}, **elsewhere)
            moved, one_of_two = compared(old, new, "phasecloaker")["rows"][0], compared(both, new, "phasecloaker")["rows"][0]
        self.assertEqual((moved["change"], one_of_two["change"]), ("moved", "definition-gone"))

    def test_what_an_unread_tree_lacks_is_undetermined(self) -> None:
        with resolved_temp_dir() as root:
            old, new = mod(root / "old", "m", **hull_mods("zapper")), mod(root / "new", "m", **hull_mods("arc"))
            lost = compared(old, new, "zapper", unread=frozenset({"working"}))
            gained = compared(new, old, "zapper", unread=frozenset({"original"}))
            whole = compared(old, new, "zapper")
        self.assertEqual([lost["change_counts"], gained["change_counts"], whole["change_counts"]], [{"undetermined": 1}, {"undetermined": 1}, {"absent-in-working": 1}])
        ledger = Ledger()
        change_hypotheses(ledger, lost, {}, [])
        self.assertEqual(ledger.hypotheses, [])
        self.assertIn("neither dropped nor added is claimed", texts(ledger.claims))

    def test_a_removal_record_explains_only_what_it_names(self) -> None:
        with resolved_temp_dir() as root:
            old = mod(root / "old", "m", **hull_mods("ion"), **{"data/scripts/OldNews.java": "package data.scripts;\npublic class OldNews {\n}\n"})
            new = mod(root / "new", "m", **hull_mods("arc"))

            def explained(term: str, entry: dict) -> bool:
                return bool(compared(old, new, term, [entry])["rows"][0]["removal_records"])

            self.assertFalse(explained("ion", record("classes", "mission dropped upstream", item="data.scripts.OldNews")))
            self.assertFalse(explained("ion", record("files", item="data/config/ion.json")))
            self.assertTrue(explained("ion", record("files", item="data/hullmods/hull_mods.csv")))
            self.assertTrue(explained("oldnews", record("classes", item="data.scripts.OldNews")))
            self.assertTrue(explained("oldnews", record("classes", pattern="data.scripts.*")))
            self.assertFalse(explained("oldnews", record("classes", item="com.other.OldNews")))


class SavedDiscoveryTests(unittest.TestCase):
    def test_an_added_file_makes_the_saved_graph_stale(self) -> None:
        with resolved_temp_dir() as root:
            ws = make_workspace(root)
            fresh = load_graph(ws / "working", build=False)[1]["status"]
            _write(ws / "working" / "reports" / "OUR_OWN.json", "{}")
            with_report = load_graph(ws / "working", build=False)[1]["status"]
            _write(ws / "working" / "data" / "scripts" / "Added.java", "class Added {}")
            added = load_graph(ws / "working", build=False)[1]["status"]
        self.assertEqual((fresh, with_report, added), ("PRESENT", "PRESENT", "MISSING"))

    def test_saved_behaviours_are_used_only_when_they_are_the_graphs(self) -> None:
        with resolved_temp_dir() as root:
            ws = make_workspace(root)
            discovery = ws / "reports" / "discovery" / "working"
            graph_file = discovery / "archaeology" / "architecture.json"
            graph = json.loads(graph_file.read_text(encoding="utf-8"))
            other = behavior_model(graph, discovery)[1]  # the fixture's saved files hold no behaviour at all
            built = build_behavior_model(graph_file)
            built["behaviors"][0]["runtime_verified"] = "by a person"
            for name in ("behaviors", "hypotheses", "unknowns", "risks"):
                _write(discovery / ("behavior.json" if name == "behaviors" else f"{name}.json"), json.dumps({name: built[name]}))
            model, same = behavior_model(graph, discovery)
        self.assertEqual((other["status"], same["status"]), ("BUILT_IN_MEMORY", "PRESENT"))
        self.assertIn("were not used", other["note"])
        assert model is not None
        self.assertEqual(model["behaviors"][0]["runtime_verified"], "by a person")


    def test_a_mark_in_the_saved_behaviours_is_not_used_after_the_mod_changed(self) -> None:
        with resolved_temp_dir() as root:
            ws = make_workspace(root)
            discovery = ws / "reports" / "discovery" / "working"
            graph_file = discovery / "archaeology" / "architecture.json"
            _write(graph_file, json.dumps(build_archaeology(ws / "working")))
            built = build_behavior_model(graph_file)
            for name in ("behaviors", "hypotheses", "unknowns", "risks"):
                _write(discovery / ("behavior.json" if name == "behaviors" else f"{name}.json"), json.dumps({name: built[name]}))

            def used() -> str:
                result = build_report("Crusade", ws, "q?", atlas_db=root / "none.sqlite", repo=root, build=True, decompile=False)
                return next(i["status"] for i in result["inputs"] if i["name"] == "behavior-map+hypotheses")

            before = used()
            _write(ws / "working" / "data" / "added.json", "{}")  # no behaviour in it: the ids stay the same
            after = used()
        self.assertEqual((before, after), ("PRESENT", "BUILT_IN_MEMORY"))


class RecordTests(unittest.TestCase):
    def _runs(self, root: Path, members: list[dict], **rest: object) -> dict:
        ws = root / "In operation" / "Case"
        _write(root / "In operation" / "_live" / "GRP-1.json", json.dumps({"test_id": "GRP-1", "date": "2026-12-01", "members": members, **rest}))
        found = live_records(ws, {"casemod"}, Matcher(("zapper",)))
        ledger = Ledger()
        live_claims(ledger, found)
        return {**found["runs"][0], "claim": texts(ledger.claims)}

    def test_only_the_mods_own_part_of_a_group_run_names_the_feature(self) -> None:
        own = {"mod_id": "casemod", "workspace": "Case", "version": "1.0", "verdict": "PASS"}
        other = {"mod_id": "zapper_other", "workspace": "Other", "version": "1", "verdict": "PASS"}
        with resolved_temp_dir() as root:
            group = self._runs(root, [own, other], log="zapper fired")
            named = self._runs(root, [{**own, "seen": ["zapper fired"]}, other])
            alone = self._runs(root, [own], log="zapper fired")
        self.assertEqual((group["names_feature"], group["named_elsewhere"]), (False, True))
        self.assertIn("only another part of it", group["claim"])
        self.assertTrue(named["names_feature"] and alone["names_feature"])

    def test_a_run_that_did_not_pass_shows_nothing_working(self) -> None:
        with resolved_temp_dir() as root:
            run = self._runs(root, [{"mod_id": "casemod", "workspace": "Case", "version": "1.0", "verdict": "FAIL", "why": "zapper"}])
        self.assertIn("the run did not pass", run["claim"])
        self.assertNotIn("loaded and ran", run["claim"])

    def test_a_regress_run_cites_the_file_that_holds_it(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "In operation" / "_regress" / "regress-1.json", json.dumps({"date": "2026-12-02", "groups": [
                {"test_id": "RG-1", "members": {"casemod": "FAIL"}, "failures": {"casemod": ["zapper missing"]}}]}))
            _write(root / "In operation" / "_live" / "TORN.json", '{"test_id": ')
            found = live_records(root / "In operation" / "Case", {"casemod"}, Matcher(("zapper",)))
        run = found["runs"][0]
        self.assertIn("1 record file(s) cannot be read: _live/TORN.json", found["input"]["note"])
        self.assertEqual((run["evidence"], run["names_feature"]), ("_regress/regress-1.json", True))

    def test_a_gate_is_validated_only_by_evidence_that_is_there(self) -> None:
        run = {"test_id": "RUN-1", "version": "1.1", "verdict": "PASS"}
        with resolved_temp_dir() as root:
            _write(root / "logs" / "a.log", "x")
            repo = make_repo(root, [gate("g-gone", "PASS", "zapper", ["In operation/_live/GONE.json"]), gate("g-part", "PASS", "zapper", ["logs/a.log", "logs/b.log"]),
                                    gate("g-run", "PASS", "zapper", ["RUN-1"])])
            gates = gates_for(repo, Matcher(("zapper",)), {"casemod"}, root, [run])["gates"]
        self.assertEqual({g["id"]: g["label"] for g in gates}, {"g-gone": "STATIC", "g-part": "VALIDATED", "g-run": "VALIDATED"})
        ledger = Ledger()
        gate_claims(ledger, gates)
        gone, part, by_run = (c["text"] for c in ledger.claims)
        self.assertIn("evidence not found: In operation/_live/GONE.json", gone)
        self.assertIn("evidence not found: logs/b.log", part)
        self.assertIn("the gate does not record which mod version", part)
        self.assertIn("set 2026-10-21, mod version 1.1", by_run)

    def test_a_failed_run_or_a_bare_folder_validates_nothing(self) -> None:
        def record(root: Path, name: str, verdict: str) -> None:
            _write(root / "In operation" / "_live" / f"{name}.json", json.dumps({"test_id": name, "members": [{"mod_id": "other", "verdict": verdict}]}))

        failed = {"test_id": "RUN-F", "version": "1.1", "verdict": "FAIL"}
        evidence = {"dot": ".", "folder": "In operation", "done-itself": "Done", "failed": "RUN-F", "failed-other": "OTHER-F", "failed-file": "In operation/_live/OTHER-F.json",
                    "passed-other": "OTHER-P", "no-archive": "logs/Case-1.1", "torn": "In operation/_live/TORN.json", "archive": "Done/Case-1.1", "note": "Done/Case-1.1/ARCHIVE_NOTE.md"}
        with resolved_temp_dir() as root:
            record(root, "OTHER-F", "FAIL")
            record(root, "OTHER-P", "PASS")
            _write(root / "In operation" / "_live" / "TORN.json", '{"members": ')
            for parent in ("Done", "logs"):
                _write(root / parent / "Case-1.1" / "ARCHIVE_NOTE.md", "x")
            repo = make_repo(root, [gate(name, "PASS", "zapper", [entry]) for name, entry in evidence.items()])
            gates = gates_for(repo, Matcher(("zapper",)), {"casemod"}, root, [failed])["gates"]
        self.assertEqual({g["id"] for g in gates if g["label"] == "VALIDATED"}, {"passed-other", "archive", "note"})
        ledger = Ledger()
        gate_claims(ledger, [g for g in gates if g["id"] in ("failed", "folder")])
        self.assertIn("evidence that does not count: RUN-F (recorded verdict FAIL)", texts(ledger.claims))
        self.assertIn("In operation (a folder, not a file", texts(ledger.claims))

    def test_a_regress_run_of_one_mod_is_wholly_about_that_mod(self) -> None:
        def named(root: Path, members: dict) -> dict:
            _write(root / "In operation" / "_regress" / "regress-1.json", json.dumps({"date": "2026-12-02", "groups": [
                {"test_id": "RG-1", "members": members, "failures": {}, "unattributed": ["zapper missing"]}]}))
            return live_records(root / "In operation" / "Case", {"casemod"}, Matcher(("zapper",)))["runs"][0]

        with resolved_temp_dir() as root:
            alone, group = named(root, {"casemod": "PASS"}), named(root, {"casemod": "PASS", "other": "PASS"})
        self.assertEqual((alone["names_feature"], group["names_feature"], group["named_elsewhere"]), (True, False, True))

    def test_content_parity_of_an_earlier_archive_is_said_to_be_one(self) -> None:
        with resolved_temp_dir() as root:
            audit = _parity(root)
            zipped = root / "Done" / "Case" / "Case-1.1.zip"
            _write(zipped, "zip")
            os.utime(zipped, (1, 1))
            current = content_parity_for(root / "In operation" / "Case", Matcher(("zapper",)))
            _write(root / "Done" / "Case" / "Case-1.2.zip", "zip")
            os.utime(audit, (10, 10))
            stale = content_parity_for(root / "In operation" / "Case", Matcher(("zapper",)))
        self.assertEqual(current["row"]["stale"], "")
        self.assertIn("Case-1.2.zip now", stale["row"]["stale"])
        ledger = Ledger()
        parity_claims(ledger, stale)
        self.assertIn("about an earlier one", texts(ledger.claims))


def _parity(root: Path) -> Path:
    path = root / "Done" / "CONTENT_PARITY.json"
    _write(path, json.dumps({"mods": [{"mod": "Case", "shipped": "Case-1.1.zip", "verdict": "CLEAN"}]}))
    return path


class CountTests(unittest.TestCase):
    def test_all_changelog_lines_and_all_methods_are_counted(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "changelog.txt", "1.0\n" + "zapper fix\n" * 20)
            _write(root / "changes.txt", "x" * 2_000_001)
            quoted = tree_changelog_quotes(root, "working", Matcher(("zapper",)))
        self.assertEqual((len(quoted["quotes"]), quoted["files"][0]["matching_lines"], quoted["unread"]), (6, 20, ["changes.txt"]))
        code = "class X {\n" + "".join(f"  void m{i}() {{\n    zapper({i});\n  }}\n" for i in range(9)) + "}\n"
        cut = excerpt(code, Matcher(("zapper",)))
        self.assertEqual((cut["methods"], len(cut["bytecode"])), (9, 4))

    def test_the_rendered_report_says_how_much_a_table_leaves_out(self) -> None:
        with resolved_temp_dir() as root:
            ws = make_workspace(root)
            for number in range(45):
                _write(ws / "working" / "data" / "hulls" / f"crusade_{number:02}.ship", json.dumps({"hullId": f"crusade_{number:02}"}))
            db = make_atlas(root, tuple((f"peer{n:02}", "1", "Crusade_rule") for n in range(30)))
            result = build_report("Crusade", ws, "q?", atlas_db=db, repo=root, build=True, decompile=False)
            for row in result["reconciliation"]["trees"]["working"]["rows"]:
                row["category"] = "atlas-only"
            markdown = render_markdown(result)
        self.assertRegex(markdown, r"\.\.\. \d+ more disagreement\(s\) in the JSON")
        self.assertIn("... 10 more mod(s) in the JSON", markdown)
        self.assertIn("5 more are only counted", markdown)


class AtlasDatabaseTests(unittest.TestCase):
    def test_a_wildcard_means_the_same_as_in_the_trees_and_a_sentence_is_no_mod(self) -> None:
        with resolved_temp_dir() as root:
            db = make_atlas(root, (("yes", "1", "player_won"), ("no", "1", "battle_player_won"), ("long", "1", "player_" + "x" * 130)))
            found = database_implementers(db, Matcher(("player_*",)))
            status = database_status(db)
        self.assertEqual([m["mod"] for m in found["shown"]], ["yes"])
        self.assertEqual((found["mods_with_any"], found["not_shown"]), (1, 0))
        self.assertRegex(status["note"], r"written \d{4}-\d\d-\d\d")

    def test_a_database_without_the_atlas_tables_is_missing_not_a_traceback(self) -> None:
        with resolved_temp_dir() as root:
            with closing(sqlite3.connect(root / "empty.sqlite")) as conn:
                conn.execute("CREATE TABLE x (a)")
                conn.commit()
            _write(root / "text.sqlite", "no database at all " * 20)
            states = [database_status(root / name)["status"] for name in ("empty.sqlite", "text.sqlite")]
            with closing(sqlite3.connect(root / "half.sqlite")) as conn:
                conn.execute("CREATE TABLE mods (id, version, path)")
                conn.commit()
            ws = root / "In operation" / "Case"
            mod(ws / "working", "m")
            half = build_report("zapper", ws, "q?", atlas_db=root / "half.sqlite", repo=root, build=False, decompile=False)
        self.assertEqual(states, ["MISSING", "MISSING"])
        self.assertIn("cannot be queried", next(i["note"] for i in half["inputs"] if i["name"] == "atlas-database"))


class ReportTests(unittest.TestCase):
    def test_an_unreadable_jar_leaves_no_claim_of_absence_anywhere(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "In operation" / "Case"
            mod(ws / "original" / "M", "m", **hull_mods("zapper"))
            mod(ws / "working", "m", **hull_mods("arc"))
            damaged_jar(ws / "working" / "jars" / "m.jar", {"a/Bad.class": b"x" * 400}, "a/Bad.class")
            result = report(root, ws, "zapper")
            markdown = render_markdown(result)
        self.assertNotIn("no occurrence of zapper in the working", texts(result["claims"]))
        self.assertNotIn("dropped with no recorded decision", texts(result["hypotheses"]))
        self.assertEqual(result["comparison"]["change_counts"], {"undetermined": 1})
        self.assertTrue(any(i["name"] == "unread files (working)" and "a/Bad.class" in i["note"] for i in result["inputs"]))
        self.assertIn("not every file was read (working 1)", markdown)


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, root files (independent review of 2026-12-30): one test for each fault found, and for guards no test watched."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import dossier, library_users as users, supersession
from bridgeforge.merge_train import Result, TrainStop, keep_both_sides
from bridgeforge.models import Finding
from bridgeforge.roadmap_status import merged_table, parse_status
from bridgeforge.translation import option_id_problem, prefill_from_record, prefill_from_reference
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_library_users import _broken, _javac, _mod as _library_mod, _pack, _world
from tests.test_merge_train import REVIEWED, FakeWorld
from tests.test_supersession import _mod, _workspace

CORE = "0.98a-RC8"


@unittest.skipIf(javac_path() is None, "no javac")
class ScriptsThroughTheModsOwnJarTests(unittest.TestCase):
    JAR = {"my/Base.java": "package my; public class Base extends lib.Child { public static lib.Thing get() { return null; } }",
           "my/Make.java": "package my; public class Make { public static Base base() { return null; } }",
           "my/Alone.java": "package my; public class Alone { public int work() { return 1; } }"}

    def judged(self, script: str) -> tuple[dict, list[str]]:
        with resolved_temp_dir() as root:
            library, new, _ = _world(root)
            out = _javac(root / "build", self.JAR, library / "jars/lib.jar")
            folder = _library_mod(root / "Own/M/M", "m", "jars/m.jar")
            _pack(sorted(out.rglob("*.class")), out, folder / "jars/m.jar")
            _write(folder / "data/scripts/S.java", f"package data.scripts;\n{script}")
            result = users.library_users(library, [root / "Own"], new)
            return result, _broken(result).get("M", [])

    def test_a_script_reaches_the_library_through_what_the_jar_extends_and_hands_out(self) -> None:
        gone = "lib.Thing.work() is gone"
        for script in ("import my.Base;\npublic class S { void f() { Base.get().work(); } }", "public class S { void f() { my.Make.base().get().work(); } }"):
            with self.subTest(script):
                self.assertIn(gone, self.judged(script)[1])
        self.assertIn("lib.Base.size() is gone", self.judged("public class S { int x = new my.Base().size(); }")[1])

    def test_a_script_that_names_no_class_of_the_jar_reaches_nothing_through_it(self) -> None:
        result, broken = self.judged("public class S { void f(Other o) { o.work(); int n = o.size(); } }")
        self.assertEqual(broken, ["lib.Child is no longer a lib.Base"])  # the jar's own class, whatever the script does
        self.assertIn("lib.Thing", result["users"][0]["classes"])  # it stands in a descriptor alone


class CheckpointHeaderTests(unittest.TestCase):
    def test_an_interrupted_library_run_is_bound_to_both_jars_and_the_checks(self) -> None:
        with resolved_temp_dir() as root:
            jars = {}
            for name in ("lib", "new"):
                with zipfile.ZipFile(root / f"{name}.jar", "w") as jar:
                    jar.writestr("note.txt", name)
                jars[name] = root / f"{name}.jar"
            _library_mod(root / "mods/A", "a")
            headers = []
            with mock.patch.object(users, "_library", return_value=mock.Mock(classes={}, visible=())), mock.patch.object(users, "changes_between", return_value=[]), \
                    mock.patch.object(users, "side_by_side", return_value=[]), mock.patch.object(users, "_result", return_value={}), \
                    mock.patch.object(users, "Checkpoint", side_effect=lambda path, header: headers.append(header) or mock.MagicMock()):
                users.library_users(jars["lib"], [root / "mods"], jars["new"], checkpoint=root / "c.jsonl")
        self.assertEqual({key for key, value in headers[0].items() if value}, {"schema", "checks", "library", "against"})
        self.assertNotEqual(headers[0]["library"], headers[0]["against"])


class ContentIdTests(unittest.TestCase):
    def judged(self, ours: str, theirs: str) -> dict:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "W", "w", "1.0")
            _write(root / "q/W/original/W/data/hulls/ship_data.csv", ours)
            _mod(root / "ref/W2", "w", "2.0", CORE)
            _write(root / "ref/W2/data/hulls/ship_data.csv", theirs)
            return supersession.find_superseded(root / "q", [root / "ref"], quiet=True)["mods"][0]

    def test_rows_the_game_leaves_out_are_not_kept_content(self) -> None:
        old = "".join(f"#S,old{n}\n" for n in range(12))
        record = self.judged("name,id\n" + old + "".join(f"S,a{n}\n" for n in range(10)), "name,id\n" + old + "".join(f"S,b{n}\n" for n in range(10)))
        self.assertEqual((record["verdict"], record["content_overlap"]["share"]), ("NEWER_DIFFERENT", 0))

    def test_a_header_with_a_blank_is_read_and_one_without_an_id_asks_a_person(self) -> None:
        self.assertEqual(self.judged("name, id\nS,a\n", "name,id\nS,b\n")["verdict"], "NEWER_DIFFERENT")
        for ours, theirs in (("name,key\nS,a\n", "name,id\nS,b\n"), ("name,id\nS,a\n", "name,key\nS,b\n")):
            with self.subTest(ours):
                record = self.judged(ours, theirs)
                self.assertEqual(record["verdict"], "NEWER_NOT_COMPARED")
                self.assertIn("no id could be read from data/hulls/ship_data.csv", record["note"])
        for empty in ("name,id\n", "name,id\n,\n,\n"):  # a table with no rows, or blank ones, really is empty
            self.assertEqual(self.judged(empty, "name,id\nS,b\n")["verdict"], "SUPERSEDED")

    def test_the_same_release_names_a_copy_whose_order_is_unclear_and_what_was_not_read(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "W", "w", "1.2")
            _mod(root / "ref/Same", "w", "1.2", CORE)
            alone = supersession.judge(root / "q/W", self.index(root))
            _mod(root / "ref/Odd", "w", "1.15", CORE)
            both = supersession.judge(root / "q/W", self.index(root), 1)
        self.assertEqual((alone["verdict"], alone.get("note"), alone.get("coverage")), ("SAME_RELEASE", None, None))
        self.assertEqual(both["verdict"], "SAME_RELEASE")
        self.assertRegex(both["note"], r"unclear: 1\.15 at .*Odd")
        self.assertIn("partial: 1 reference", both["coverage"])

    def index(self, root: Path) -> dict:
        found = supersession.References()
        supersession._add_folder(found, root / "ref")
        return found.index

    def test_our_own_revival_does_not_supersede_by_name(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "Kazeron Navy", "kaz_old", "1.0")
            _mod(root / "ref/Ours", "kaz_new", "1.0+bf.3", CORE, "Kazeron Navy")
            self.assertEqual(supersession.judge(root / "q/Kazeron Navy", self.index(root))["verdict"], "NO_MATCH")


class MergeTests(unittest.TestCase):
    def test_a_merge_done_on_github_is_not_a_failure_when_the_branch_could_not_be_deleted(self) -> None:
        refused = Result(1, "", "failed to delete local branch feature: used by worktree")
        merged: list[str] = []
        world = FakeWorld([(r"^gh pr merge", lambda text: merged.append(text.split()[3]) or refused),
                           (r"^gh pr view 1 --json state ", lambda _text: Result(0, "MERGED\n" if merged else "OPEN\n"))])
        world.train().go(["1"], {}, REVIEWED)
        self.assertEqual(merged, ["1"])
        still_open = FakeWorld([(r"^gh pr merge", refused)])
        with self.assertRaisesRegex(TrainStop, "merge failed: failed to delete"):
            still_open.train().go(["1"], {}, REVIEWED)

    def test_a_list_of_changes_that_cannot_be_made_stops_before_the_push(self) -> None:
        world = FakeWorld([(r"^git diff --name-only origin/main\.\.\.HEAD$", Result(128, "", "bad revision"))], main_moved=True)
        with self.assertRaisesRegex(TrainStop, "its tests are not known: bad revision; not pushed"):
            world.train().go(["1"], {"1": Path("wt")}, REVIEWED)
        self.assertFalse(world.ran("^git push|gh pr merge"))

    def test_a_worktree_whose_state_cannot_be_read_is_not_clean(self) -> None:
        world = FakeWorld([(r"^git status --porcelain$", Result(128))])
        with self.assertRaisesRegex(TrainStop, "its state cannot be read"):
            world.train().go(["1"], {"1": Path("wt")}, REVIEWED)

    def test_the_checks_watched_are_those_of_the_pushed_commit(self) -> None:
        world = FakeWorld([])
        shown = iter(("0ld0000\n", "0ld0000\n"))
        world.rules.append((r"headRefOid", lambda _text: Result(0, next(shown, "abc1234\n"))))
        world.train().merge_when_green("1", "abc1234")
        first_check = next(i for i, call in enumerate(world.calls) if " checks " in call)
        self.assertEqual(sum("headRefOid" in call for call in world.calls[:first_check]), 3)


    def test_the_old_text_of_a_diff3_conflict_is_not_kept(self) -> None:
        for newline in ("\n", "\r\n"):
            text = "# C\n<<<<<<< HEAD\n- main\n||||||| base1234\n- old\n- older\n=======\n- branch\n>>>>>>> x\n- end | |||||||\n".replace("\n", newline)
            self.assertEqual(keep_both_sides(text), "# C\n- main\n- branch\n- end | |||||||\n".replace("\n", newline))


class TranslationTests(unittest.TestCase):
    def test_a_record_with_a_byte_order_mark_is_used_and_one_in_another_encoding_counted(self) -> None:
        text = '[{"zh": "黑石", "en": "Blackrock"}]'
        for encoding, wanted in (("utf-8-sig", {"filled": 1, "ambiguous": 0}), ("gb18030", {"filled": 0, "ambiguous": 0, "unreadable_files": 1})):
            with self.subTest(encoding), resolved_temp_dir() as root:
                (root / "r.json").write_bytes(text.encode(encoding))
                self.assertEqual(prefill_from_record({"entries": [{"id": "a", "source": "黑石", "translation": ""}]}, [root / "r.json"]), wanted)

    def test_a_damaged_class_in_the_reference_is_counted(self) -> None:
        with resolved_temp_dir() as root:
            for folder in ("own", "ref"):
                (root / folder).mkdir()
                with zipfile.ZipFile(root / folder / "m.jar", "w", zipfile.ZIP_DEFLATED) as jar:
                    jar.writestr("A.class", b"\xca\xfe\xba\xbe\0\0\0\x34\0\x01" + b"abc" * 500)
            data = bytearray((root / "ref/m.jar").read_bytes())
            data[37:45] = bytes(byte ^ 0xff for byte in data[37:45])
            (root / "ref/m.jar").write_bytes(data)
            entry = {"id": "a", "kind": "jar", "file": "m.jar", "context": {"class": "A", "cp_index": 1}, "source": "黑", "translation": ""}
            self.assertEqual(prefill_from_reference({"entries": [entry]}, root / "own", root / "ref"), {"filled": 0, "spread": 0, "unreadable_files": 1})

    def test_an_option_id_with_a_hyphen_is_an_id(self) -> None:
        entry = {"id": "csv:data/campaign/rules.csv#r1:options", "source": "0:na-zgr_makePitch:卖"}
        self.assertIsNotNone(option_id_problem(entry, "0:zgr-makePitch:Sell"))
        self.assertIsNone(option_id_problem(entry, "0:na-zgr_makePitch:Sell - for: credits"))


class StatusTests(unittest.TestCase):
    def test_a_day_that_does_not_exist_is_no_status(self) -> None:
        for body in ("DONE 2026-13-45", "DONE 2026-02-30 (#1)", "PARKED (owner 2026-00-10)"):
            with self.subTest(body):
                self.assertIsNone(parse_status(body))
        self.assertEqual(parse_status("DONE 2026-02-28 (#1)")["date"], "2026-02-28")

    def test_a_finished_item_is_neither_changed_nor_left_for_anyone(self) -> None:
        self.assertEqual(merged_table("**1. T**\n\n- 1.1 **a**\n  Status: DONE 2026-12-01 (#7)\n- 1.2 **b**\n  Status: PR #7\n", 7, "2026-12-30"), ({"1.2": "DONE 2026-12-30 (#7)"}, []))


def _finding(**more: object) -> Finding:
    return Finding(**{"id": "a", "category": "c", "classification": "MANUAL", "severity": "high", "confidence": "high", "file": None, "explanation": "e", "evidence": [], **more})


class DossierTests(unittest.TestCase):
    def test_a_csv_row_is_found_by_its_whole_id_before_any_other_cell(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "s.csv", "name,id\nBig,hopper\nhop,other\nSmall,hop\nLast,x\n")
            lines = {value: (dossier._build_finding_entries(root, [_finding(file="s.csv", evidence=[f"id:{value}"])], 5)[0]["snippet"] or {}).get("matched_line")
                     for value in ("hop", "Last", "opp")}
        self.assertEqual(lines, {"hop": 4, "Last": 5, "opp": None})

    def test_an_entry_is_cut_to_its_budget_and_says_so(self) -> None:
        def entry(snippet: dict | None) -> dict:
            return {"id": "a", "evidence": ["x" * 300, "y" * 3000], "explanation": "z" * 3000, "snippet": snippet}

        lines = [{"line": n, "text": "q" * 100} for n in range(1, 8)]
        for snippet in (None, {"start_line": 1, "end_line": 7, "matched_line": 5, "lines": lines}):
            with self.subTest(bool(snippet)):
                made = dossier._fit_entry(entry(snippet), 1000)
                self.assertLessEqual(len(dossier._json_bytes(made)), 1000)
                self.assertTrue(made["trimmed"])
                self.assertEqual(made["evidence"], ["x" * 300, "... more, cut to fit"])
        self.assertEqual([row["line"] for row in lines], [5])  # what is left is the line the finding is about
        self.assertNotIn("trimmed", dossier._fit_entry(entry(None), 100_000))

    def test_evidence_left_out_is_counted(self) -> None:
        with resolved_temp_dir() as root:
            made = [dossier._build_finding_entries(root, [_finding(evidence=[str(n) for n in range(count)])], 5)[0]["evidence"] for count in (4, 6)]
        self.assertEqual(made, [["0", "1", "2", "3"], ["0", "1", "2", "3", "... 2 more"]])

    def test_a_manual_finding_with_a_fixer_is_an_open_question_and_a_review_one_is_not(self) -> None:
        with resolved_temp_dir() as root:
            entries = dossier._build_finding_entries(root, [_finding(id="removed-api-call"), _finding(id="removed-api-call", classification="REVIEW", file="r.java"), _finding(id="mine")], 5)
        self.assertEqual(dossier._open_questions(entries), ["mine at unknown location: e", "removed-api-call at unknown location: e [fixer available]"])

    def test_what_the_scan_could_not_check_is_said(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "m/mod_info.json", '{"id":"x","name":"x","version":"1"}')
            made = dossier.build_dossier(root / "m")
        self.assertIsNone(made["index"]["vanilla_core"])
        self.assertTrue(any("No game core was given" in note for note in made["index"]["not_checked"]))
        self.assertIn("## Not checked\n- No game core was given", made["index_markdown"])

    def test_a_baseline_leaves_the_new_findings(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "m/mod_info.json", '{"id":"x","name":"x","version":"1"}')
            _write(root / "m/data/x.json", '{"a":1,"a":2}')
            every = dossier.build_dossier(root / "m")["index"]["finding_counts"]["new"]
            _write(root / "b.json", json.dumps({"findings": []}))
            counts = dossier.build_dossier(root / "m", baseline=root / "b.json")["index"]["finding_counts"]
        self.assertGreater(every, 0)
        self.assertEqual((counts["new"], counts["baselined"]), (every, 0))

    def test_a_mods_id_never_names_another_folder(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(dossier.Path, "cwd", return_value=root):
            home = root / "bridgeforge-dossier"
            for mod_id, name in (("../../victim", "_.._victim"), ("C:/x", "C_x"), ("..", "folder"), (None, "folder"), ("plain_id-1.0", "plain_id-1.0")):
                with self.subTest(mod_id):
                    self.assertEqual(dossier._default_output_dir(mod_id, root / "folder"), home / name)


if __name__ == "__main__":
    unittest.main()

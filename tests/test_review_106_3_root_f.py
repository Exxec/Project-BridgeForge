"""Review 106.3, the root files, sixth batch (2026-12-31): each test is the case in which the fault did harm."""
from __future__ import annotations

import csv
import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

from bridgeforge import compile_check, corpus_coverage as cov, game_click
from bridgeforge.archive_checks import pre_archive_checks
from bridgeforge.bytecode.bytecode_diff import changed_methods
from bridgeforge.bytecode.bytecode_rules import apply_bytecode_class
from bridgeforge.bytecode.bytecode import BytecodeUnavailable
from bridgeforge.content_parity import audit_shipped
from bridgeforge.descriptions import SHEET_FILE, DescriptionsError, _crafted_from_credits, _credits, apply_draft, build_sheet
from bridgeforge.dropped_sweep import check_workspace
from bridgeforge.launcher_text import expanded_lines
from bridgeforge.library_changes import Library, changes_between
from bridgeforge.live.window_gone import GameNotInFront
from bridgeforge.scan.scan_port import dropped_features
from bridgeforge.target_bump import _mod_key, retarget_plan
from bridgeforge.target_impact import _closed_status, data_hits
from tests import test_review_106_3_area8 as area8, test_review_106_3_bytecode as bytecode
from tests.support import javac_path, resolved_temp_dir, write_text as _write


class _InTemp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())


class DescriptionTests(_InTemp):
    def setUp(self) -> None:
        super().setUp()
        self.working = self.root / "q" / "Mod" / "working"
        _write(self.working / "mod_info.json", '{"id": "m", "name": "M"}')
        self.table = self.working / "data" / "strings" / "descriptions.csv"
        _write(self.table, "id,type,text1,text2,text3,text4,text5,notes\n")

    def _sheet(self) -> list[dict]:
        build_sheet(self.root / "q", None)
        return list(csv.DictReader(io.StringIO((self.root / "q" / SHEET_FILE).read_text(encoding="utf-8"))))

    def test_a_new_sheet_keeps_the_descriptions_written_in_the_old_one(self) -> None:
        _write(self.working / "data" / "hulls" / "ship_data.csv", "name,id,designation\nBig,big,Cruiser\nSmall,small,Frigate\n")
        for hull in ("big", "small"):
            _write(self.working / "data" / "hulls" / f"{hull}.ship", json.dumps({"hullId": hull, "hullName": hull}))
        sheet = self.root / "q" / SHEET_FILE
        rows = self._sheet()
        self.assertEqual([row["id"] for row in rows], ["big", "small"])
        _write(sheet, sheet.read_text(encoding="utf-8").replace("Cruiser,,", 'Cruiser,,"Heavy, slow."') + "Gone,SHIP,g,,,,Its words\n")
        self.assertEqual({row["id"]: row["description"] for row in self._sheet()}, {"big": "Heavy, slow.", "small": ""})
        self.assertIn("Its words", sheet.with_suffix(".previous.csv").read_text(encoding="utf-8"))
        sheet.write_bytes(b"mod,description\nm,caf\xe9\n")
        with self.assertRaisesRegex(DescriptionsError, "not UTF-8"):
            self._sheet()
        self.assertIn(b"caf\xe9", sheet.read_bytes())

    def test_a_row_the_draft_reader_cannot_read_is_refused_not_passed_over(self) -> None:
        draft = self.root / "draft.md"
        good = "| ID | Type | Text |\n| --- | --- | --- |\n| `a` | SHIP | A ship. |\n"
        for bad in ("| `b` | ship | B. |", "| b | SHIP | B. |", " | `b` | SHIP | B. |"):
            _write(draft, good + bad + "\n")
            with self.subTest(bad=bad), self.assertRaisesRegex(DescriptionsError, "line 4: "):
                apply_draft(self.root / "q" / "Mod", draft)
        self.assertNotIn("A ship.", self.table.read_text(encoding="utf-8"))
        _write(draft, good)
        self.assertEqual(apply_draft(self.root / "q" / "Mod", draft)["added"], ["a"])

    def test_an_id_with_a_space_keeps_its_credit(self) -> None:
        _credits(self.working, [("old gun", "WEAPON"), ("b", "SHIP")])
        self.assertEqual(_crafted_from_credits(self.working), [("old gun", "WEAPON"), ("b", "SHIP")])


class RowTests(_InTemp):
    def setUp(self) -> None:
        super().setUp()
        self.ws = self.root / "Mod"
        for place in ("original/M", "working"):
            _write(self.ws / place / "mod_info.json", '{"id": "m"}')
        _write(self.ws / "original/M/data/weapons/weapon_data.csv", 'name,id\nGun,gun\nBig gun,"big gun"\n#Off,#off\nBad,"half a sentence, broken off"\n')
        _write(self.ws / "working/data/weapons/weapon_data.csv", "name,id\nGun,gun\n")

    def test_a_row_taken_out_of_a_table_that_is_still_there_is_seen(self) -> None:
        lost = ["data/weapons/weapon_data.csv: big gun"]
        self.assertEqual(dropped_features(self.ws / "original/M", self.ws / "working"), {"rows": lost})
        self.assertEqual(check_workspace(self.ws)["verdict"], "REVIEW")
        self.assertEqual(audit_shipped(self.ws / "working", self.ws / "original", name="Mod")["verdict"], "REVIEW")
        checks = pre_archive_checks(self.ws)
        self.assertEqual(checks["problems"], [])  # it may be meant: said, not refused
        self.assertIn(lost[0], " ".join(checks["warnings"]))

    def test_a_rule_whose_trigger_is_gone_altogether_is_told_once(self) -> None:
        rules = self.ws / "original/M/data/campaign/rules.csv"
        _write(rules, "id,trigger\na,Kept\nb,Kept\nc,Gone\n")
        _write(self.ws / "working/data/campaign/rules.csv", "id,trigger\na,Kept\n")
        found = dropped_features(self.ws / "original/M", self.ws / "working")
        self.assertEqual((found["rules.csv"], found["rows"][0]), (["Gone"], "data/campaign/rules.csv: b"))

    def test_a_removal_that_was_written_down_explains_it(self) -> None:
        _write(self.ws / "working/reports/REMOVALS.json", json.dumps({"schema": 1, "removals": [
            {"category": "rows", "item": "data/weapons/weapon_data.csv: big gun", "reason": "gone upstream", "source": "upstream", "date": "2026-12-31"}]}))
        self.assertEqual(check_workspace(self.ws)["verdict"], "EXPLAINED")

    def test_only_what_the_ports_old_tree_lacks_is_judged_from_the_original(self) -> None:
        _write(self.ws / "scratch/before/mod_info.json", '{"id": "m"}')
        _write(self.ws / "working/reports/PORT_SOURCE.json", json.dumps({"schema_version": 1, "old_version": "1", "old_tree": "scratch/before"}))
        self.assertEqual(check_workspace(self.ws)["dropped"]["rows"]["unexplained"], ["data/weapons/weapon_data.csv: big gun"])


class ShippedSourceTests(_InTemp):
    def test_a_class_of_the_same_name_elsewhere_does_not_stand_in_for_a_lost_script(self) -> None:
        for name, jar, entry, missing in (("other package", "jars/m.jar", "lib/Util.class", True), ("jar not loaded", "old/x.jar", "data/scripts/Util.class", True),
                                          ("shipped", "jars/m.jar", "data/scripts/Util.class", False)):
            base = self.root / name.replace(" ", "")
            for place in ("original", "shipped"):
                _write(base / place / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
                (base / place / "jars").mkdir()
                with zipfile.ZipFile(base / place / "jars" / "m.jar", "w") as archive:
                    archive.writestr("p/A.class", b"x")
            _write(base / "original" / "data" / "scripts" / "Util.java", "package data.scripts;\nclass Util {}\n")
            (base / "shipped" / jar).parent.mkdir(exist_ok=True)
            with zipfile.ZipFile(base / "shipped" / jar, "w") as archive:
                archive.writestr(entry, b"x")
            row = audit_shipped(base / "shipped", base / "original", name="m")
            with self.subTest(name):
                self.assertEqual((row["missing"], row["src"]), (["data/scripts/Util.java"], []) if missing else ([], ["data/scripts/Util.java"]))


class ImpactTests(_InTemp):
    def test_a_removed_setting_that_only_a_jar_reads_is_seen(self) -> None:
        old, new, mod = self.root / "old", self.root / "new", self.root / "mod"
        _write(old / "data/config/settings.json", '{"stipend": 1, "stipendPerLevel": 2, "kept": 3}')
        _write(new / "data/config/settings.json", '{"kept": 3}')
        _write(mod / "mod_info.json", '{"id": "m"}')
        api, key = b"\x01\x00\x23com/fs/starfarer/api/SettingsAPI", b"\x01\x00\x0fstipendPerLevel"
        for data, found in ((api + key, ["stipendPerLevel"]), (key, [])):  # without the settings API it is some other text
            with zipfile.ZipFile(self.root / "m.jar", "w") as archive:
                archive.writestr("p/A.class", b"\xca\xfe\xba\xbe" + data)
            self.assertEqual([hit["detail"] for hit in data_hits(mod, old, new, [self.root / "m.jar"])], found)

    def test_a_closed_mod_is_known_whatever_its_folder_is_called(self) -> None:
        done = self.root / "Done" / "Station.Augments-2"
        _write(done / "workspace" / "REVIVAL_REPORT.md", "# R\n\n**SUPERSEDED**\n")
        _write(self.root / "q" / "Pack" / "working" / "reports" / "REVIVAL_REPORT.md", "# R\n\n**NOT_REVIVABLE**\n")
        self.assertEqual(_closed_status(done / "Station Augments"), "SUPERSEDED")
        self.assertEqual(_closed_status(self.root / "q" / "Pack" / "working" / "A"), "NOT_REVIVABLE")
        self.assertEqual(_closed_status(self.root / "q" / "Pack" / "working"), "NOT_REVIVABLE")
        self.assertIsNone(_closed_status(self.root / "Done" / "Other" / "Other"))

    def test_one_mod_of_a_pack_is_named_for_its_workspace_and_not_called_an_archive(self) -> None:
        record = {"mod": "q/Pack/A", "path": str(self.root / "q" / "Pack" / "working" / "A"), "verdict": "CLEAN"}
        self.assertEqual(_mod_key(record), "Pack")
        self.assertEqual(_mod_key({"path": str(self.root / "q" / "Mod" / "working")}), "Mod")
        with mock.patch("bridgeforge.target_bump._same_build"):
            row = retarget_plan({"records": [record]}, "0.98.5a-RC10")[0]
        self.assertEqual(row["action"], "skip")
        self.assertIn("one mod of a pack", row["why"])


class CoverageTests(unittest.TestCase):
    def test_a_folder_with_nothing_in_it_is_no_clean_result(self) -> None:
        said = io.StringIO()
        self.assertEqual(cov.finish(cov.tally(0, []), 0.1, said), cov.EXIT_LOW_COVERAGE)
        self.assertIn("nothing was found to read", said.getvalue())
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cov.finish(cov.tally(0, [cov.CLOSED]), 0.1), 0)  # there was one, and it is left out by rule


class LauncherTests(unittest.TestCase):
    def test_two_quoted_sets_on_one_line_are_not_one_value(self) -> None:
        told = {text: expanded_lines(text + "\njava %A% X")[-1][0] for text in ('SET "A=-Xmx2g" & SET "B=-Xms1g"', 'SET "A=-Xmx2g"')}
        self.assertEqual(list(told.values()), ["java %A% X", "java -Xmx2g X"])  # the first is left as not known


class ScrollTests(unittest.TestCase):
    def test_the_wheel_is_not_turned_over_another_window(self) -> None:
        for looks, turned in (([False], True), ([True, False], True), ([True, True, True], False)):
            user32 = mock.Mock()
            with self.subTest(looks=looks), mock.patch.object(game_click, "_user32", return_value=user32), \
                    mock.patch.object(game_click, "_another_window_at", side_effect=looks), mock.patch.object(game_click.time, "sleep"):
                if turned:
                    game_click.scroll((1, 100, 50, 200, 100), 0.5, 0.5, -2)
                else:
                    with self.assertRaises(GameNotInFront):
                        game_click.scroll((1, 100, 50, 200, 100), 0.5, 0.5, -2)
            self.assertEqual((user32.SetCursorPos.called, user32.mouse_event.call_count), (turned, 2 * turned))


PUBLIC, PRIVATE, ABSTRACT, INTERFACE = 1, 2, 0x400, 0x200


def _class(name: str, parent: str = "java/lang/Object", interfaces: tuple[str, ...] = (), flags: int = PUBLIC, methods: dict | None = None, fields: dict | None = None):
    def members(found: dict | None) -> dict:
        return {key: SimpleNamespace(access_flags=access) for key, access in (found or {}).items()}

    return SimpleNamespace(class_name=name, super_class=parent, interfaces=interfaces, access_flags=flags, methods=members(methods), fields=members(fields))


def _library(*classes) -> Library:
    return Library({info.class_name: info for info in classes})


class LibraryTests(unittest.TestCase):
    RUN, SIZE = ("run", "()V"), ("size", "I")

    def _told(self, old: Library, new: Library) -> list[str]:
        return [change.what for change in changes_between(old, new)]

    def test_a_member_that_may_have_moved_outside_the_library_is_not_called_gone_outright(self) -> None:
        old = _library(_class("l/A", methods={self.RUN: PUBLIC}))
        self.assertEqual(self._told(old, _library(_class("l/A", parent="g/Base"))), ["l.A.run() is gone, unless g.Base, outside the library, has it"])
        self.assertEqual(self._told(old, _library(_class("l/A"))), ["l.A.run() is gone"])

    def test_a_new_private_field_that_hides_a_parents_is_a_change(self) -> None:
        parent = _class("l/P", fields={self.SIZE: PUBLIC})
        self.assertEqual(self._told(_library(parent, _class("l/A", parent="l/P")), _library(parent, _class("l/A", parent="l/P", fields={self.SIZE: PRIVATE}))),
                         ["l.P.size is gone"])

    def test_a_duty_another_interface_fills_in_is_none(self) -> None:
        interface = PUBLIC | INTERFACE | ABSTRACT
        wide = _class("l/Wide", flags=interface, methods={self.RUN: PUBLIC | ABSTRACT})
        near = _class("l/Near", interfaces=("l/Wide",), flags=interface, methods={self.RUN: PUBLIC})
        old, new = _class("l/A", flags=PUBLIC | ABSTRACT), _class("l/A", interfaces=("l/Wide", "l/Near"), flags=PUBLIC | ABSTRACT)
        self.assertEqual(self._told(_library(wide, near, old), _library(wide, near, new)), [])
        self.assertEqual(self._told(_library(wide, near, old), _library(wide, near, _class("l/A", interfaces=("l/Wide",), flags=PUBLIC | ABSTRACT))),
                         ["l.Wide.run() must be implemented"])


class JaninoTests(unittest.TestCase):
    def test_a_mod_with_more_scripts_than_a_command_line_holds_is_checked(self) -> None:
        judge = area8.LooseScriptVerdictTests()
        judge.javac = javac_path()
        if judge.javac is None:
            self.skipTest("no JDK found")
        long = "Script" + "x" * 90
        with mock.patch.object(compile_check, "_names_to_ask", return_value=({f"data.hullmods.{long}{n}": f"data/hullmods/{long}{n}.java" for n in range(400)}, [])):
            found = judge._judge({f"data/hullmods/{long}{n}.java": f"package data.hullmods; class {long}{n} {{}}" for n in range(400)})
        self.assertEqual((found["status"], found["checked"]), ("PASS", 400))


@unittest.skipUnless(javac_path(), "needs a JDK")
class HelperProgramTests(bytecode._WithBench):
    _inspect = bytecode.HelperTests._inspect

    def setUp(self) -> None:
        super().setUp()
        try:
            self._inspect({"p/A.java": "package p; public class A {}"})
        except BytecodeUnavailable as exc:
            self.skipTest(str(exc))

    def test_a_source_laid_out_anew_is_no_changed_method(self) -> None:
        text = "package p; public class A { static int f(int i) { int r = i;%sr += 2;%sreturn r; } static int g(int i) { return i + %s; } }"
        first, second = (self._inspect({"p/A.java": text % values})[1] for values in ((" ", " ", 1), ("\n\n", "\n", 2)))
        self.assertEqual(changed_methods(first, second)["changed"], [{"name": "g", "descriptor": "(I)I"}])
        self.assertEqual([len(item["method_details"][1]["lines"]) for item in (first, second)], [1, 3])  # the lines are still told

    def test_a_new_whose_constructor_stays_on_the_old_class_is_refused(self) -> None:
        proof = {key: "x" for key in ("provenance", "before_fixture", "after_fixture", "semantic_diff_validation", "idempotence", "conflict_review", "save_risk_assessment")}
        shared = {"classification": "REVIEW", "description": "d", "owner": "g/O", "replacement_owner": "g/N", "expected_matches": 1, "evidence": proof}
        made = {**shared, "id": "NEW", "action": "remap-class-reference", "opcode": 187}
        built = {**shared, "id": "INIT", "action": "remap-method-reference", "opcode": 183, "name": "<init>", "descriptor": "()V",
                 "replacement_name": "<init>", "replacement_descriptor": "()V"}
        _write(self.root / "r.json", json.dumps({"schema_version": 1, "kind": "bridgeforge-bytecode-rules", "rules": [made, built]}))
        classes = self.bench.build({"g/O.java": "package g; public class O {}", "p/A.java": "package p; public class A { static Object f() { return new g.O(); } }"})
        source, out = self.root / "A.class", self.root / "out.class"
        source.write_bytes(classes["p/A.class"])
        with self.assertRaisesRegex(ValueError, "still calls the constructor of g/O"):
            apply_bytecode_class(source, out, self.root / "r.json", {"NEW"})
        self.assertFalse(out.exists())
        apply_bytecode_class(source, out, self.root / "r.json", {"NEW", "INIT"})
        self.assertTrue(out.is_file())


if __name__ == "__main__":
    unittest.main()

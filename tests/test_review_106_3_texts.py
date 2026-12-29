"""ROADMAP-3 106.3, area 7: translations, descriptions and proposed values as the game reads them."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.cmd_translate import _run_renamed_ids, _run_translate_batch
from bridgeforge.descriptions import DescriptionsError, apply_draft, parse_draft_sources
from bridgeforge.descriptions_draft import DRAFT_RELATIVE, draft_workspace
from bridgeforge.game_csv import loader_records, loader_rows, loader_table
from bridgeforge.sibling_assets import SiblingAssetsError, fix_sibling_assets
from bridgeforge.translate_batch import translate_batch
from bridgeforge.translation import TranslationError, apply_translation, check_translation, export_translation, prefill_from_reference
from bridgeforge.translation_formats import _is_chinese_gb18030
from bridgeforge.value_proposals import ValueProposalError, build_sheet
from tests.support import resolved_temp_dir, stub_core
from tests.test_translation import _class_with_string

DESCRIPTIONS = "data/strings/descriptions.csv"
HEADER = "id,type,text1,text2,text3,text4,text5,notes\n"


def _put(path: Path, text: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def _mod(root: Path, files: dict[str, str | bytes], **info: object) -> Path:
    _put(root / "mod_info.json", json.dumps({"id": "fx", "name": "Fx", **info}))
    for name, text in files.items():
        _put(root / name, text)
    return root


def _translate(mod: Path, *english: str) -> dict:
    document = export_translation(mod)
    for entry, text in zip(document["entries"], english, strict=True):
        entry["translation"] = text
    return apply_translation(mod, document, in_place=True)


class CellPlaceTests(unittest.TestCase):
    def test_every_cell_is_found_where_it_stands(self) -> None:
        text = 'id,a\r\nx,"1, ""2""\r\n"\r\n\r\n#n,"\r\n",\r\ny,the "a, b" c'
        columns, records = loader_records(text)
        self.assertEqual(columns, ["id", "a"])
        self.assertEqual([[text[start:end] for _value, start, end in record.cells] for record in records],
                         [["x", '"1, ""2""\r\n"'], [""], ["#n", '"\r\n"', ""], ["y", 'the "a, b" c']])
        self.assertEqual([record.kept for record in records], [True, False, False, True])
        self.assertEqual([(record.cells[-1][0]) for record in records if record.kept], ['1, "2"\r\n', "the a, b c"])

    def test_a_carriage_return_is_out_before_the_marks_are_read(self) -> None:
        text = 'id,a\nx,1"\r"2,3\n\r#n,4\ny,5\n'
        self.assertEqual([(record.cells[0][0], record.kept) for record in loader_records(text)[1]], [("x", True), ("\r#n", False), ("y", True)])
        self.assertEqual(loader_records(text)[1][0].cells[1][0], '1"2')

    def test_rules_take_curly_quotes_for_quotes_and_keep_them_in_the_value(self) -> None:
        text = "id,a\nx,\u201ca, b\u201d\ny,1\n"
        self.assertEqual([len(record.cells) for record in loader_records(text)[1]], [3, 2])
        records = loader_records(text, rules=True)[1]
        self.assertEqual([record.cells[1][0] for record in records], ["\u201ca, b\u201d", "1"])
        self.assertEqual(loader_records("id,a\nx,\u201ca\n")[1][-1].open_quote, None)
        self.assertEqual(loader_records("id,a\nx,\u201ca\n", rules=True)[1][-1].open_quote, 2)


class TranslatedCsvTests(unittest.TestCase):
    """A1: the cell ends where the game ends it."""

    def test_a_quote_inside_a_cell_does_not_cut_it(self) -> None:
        source = 'id,type,text1,text2\nx,SHIP,"这艘 "小" 船, LTD made",\ny,SHIP,"plain, two",\nz,SHIP,third,\n'
        with resolved_temp_dir() as root:
            mod = _mod(root, {DESCRIPTIONS: source})
            self.assertEqual([(e["id"], e["source"]) for e in export_translation(mod)["entries"]],
                             [(f"csv:{DESCRIPTIONS}#x/SHIP:text1", "这艘 小 船, LTD made")])
            result = _translate(mod, 'A "small" ship, LTD made')
            table = loader_table((mod / DESCRIPTIONS).read_text(encoding="utf-8"))
        self.assertEqual((result["status"], result["problems"]), ("OK", []))
        self.assertIsNone(table.open_quote)
        self.assertEqual([(row.cells["id"], row.cells["text1"]) for row in table.rows],
                         [("x", 'A "small" ship, LTD made'), ("y", "plain, two"), ("z", "third")])

    def test_a_file_whose_table_would_change_is_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {DESCRIPTIONS: "id,type,text1\nx,SHIP,中文\n"})
            before = (mod / DESCRIPTIONS).read_bytes()
            with mock.patch("bridgeforge.translation_apply._csv_quote", return_value='a "b'):
                result = _translate(mod, "A ship")
            after = (mod / DESCRIPTIONS).read_bytes()
        self.assertEqual(after, before)
        self.assertIn("the table the game reads would change", result["problems"][0])
        self.assertNotEqual(result["status"], "OK")

    def test_a_translation_in_curly_quotes_stays_in_its_rules_cell(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/campaign/rules.csv": 'id,trigger,text\ngreet,Open,"他说“你好”，走了"\nbye,Close,再见\n'})
            self.assertEqual(export_translation(mod)["entries"][0]["source"], "他说“你好”，走了")
            result = _translate(mod, "He said “hi, there” and left", "Bye")
            rows = loader_table((mod / "data/campaign/rules.csv").read_text(encoding="utf-8"), rules=True).rows
        self.assertEqual(result["status"], "OK")
        self.assertEqual([row.cells["text"] for row in rows], ['He said "hi, there" and left', "Bye"])

    def test_a_speech_in_curly_quotes_keeps_the_source_text_stored_exports_have(self) -> None:
        # FlowerGod's rules.csv: the cell's own quote and the curly one beside it are one literal quote to the game.
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/campaign/rules.csv": 'id,trigger,text\nbye,Close,"“再见！”"\n'})
            self.assertEqual(export_translation(mod)["entries"][0]["source"], "“再见！”")
            _translate(mod, "“Goodbye, then!”")
            rows = loader_table((mod / "data/campaign/rules.csv").read_text(encoding="utf-8"), rules=True).rows
        self.assertEqual([row.cells["text"] for row in rows], ['"Goodbye, then!"'])

    def test_a_name_in_quotes_that_starts_with_a_hash_is_a_row(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/hullmods/hull_mods.csv": 'name,id,desc\n"#中文",a,Text\n#旧的,b,旧的\n旧船,"#c",x\n名,d,x\n'})
            self.assertEqual([e["source"] for e in export_translation(mod)["entries"]], ["#中文", "名"])
            _translate(mod, "#1 Hull", "#2 Hull")
            names = [row["name"] for row in loader_rows((mod / "data/hullmods/hull_mods.csv").read_text(encoding="utf-8"))]
        self.assertEqual(names, ["#1 Hull", "旧船", "#2 Hull"])  # an unquoted '#2 Hull' would have made the row a comment

    def test_stored_ids_of_blank_and_repeated_rows_stay(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/a.csv": 'id,type,text\n\n"",SHIP,一\n,"",二\nx,SHIP,三\r\n#n,,四\nx,SHIP,"五\r\n"\n'})
            ids = [(e["id"].partition("#")[2], e["source"]) for e in export_translation(mod)["entries"]]
        self.assertEqual(ids, [("row2/SHIP:text", "一"), ("row3:text", "二"), ("x/SHIP:text", "三"), ("x/SHIP~2:text", "五\r\n")])

    def test_a_gb18030_table_is_written_as_the_utf8_the_game_reads(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {DESCRIPTIONS: "id,type,text1\nx,SHIP,中文\n".encode("gb18030")})
            result = _translate(mod, "A ship — fast")
            data = (mod / DESCRIPTIONS).read_bytes()
        self.assertEqual(data, "id,type,text1\nx,SHIP,A ship — fast\n".encode())
        self.assertEqual((result["status"], result["reencoded_as_utf8"]), ("OK", [DESCRIPTIONS]))


    def test_a_curly_quote_ends_a_rules_cell_at_export_too(self) -> None:
        text = 'id,trigger,text\ngreet,Open,“你好, 再见”\n'
        for name, sources in (("rules.csv", ["“你好, 再见”"]), ("other.csv", ["“你好", " 再见”"])):
            with self.subTest(name), resolved_temp_dir() as root:
                mod = _mod(root, {f"data/campaign/{name}": text})
                self.assertEqual([e["source"] for e in export_translation(mod)["entries"]], sources)

    def test_a_western_table_is_not_guessed_to_be_chinese(self) -> None:
        files = {DESCRIPTIONS: b"id,type,text1\nx,SHIP,It\x92s fast\n#y,SHIP,Don\x92t touch\nz,SHIP,\xa8Hey\n", "data/strings/a.txt": b"Don\x92t\ncr\xe9\xe9e\n"}
        with resolved_temp_dir() as root:
            mod = _mod(root, files)
            document = export_translation(mod)
            self.assertEqual((document["entries"], len(document["unreadable"])), ([], 2))
            self.assertIn("not valid UTF-8", document["unreadable"][0])
            reference = _mod(root / "ref", files)
            chinese = _mod(root / "zh", {DESCRIPTIONS: "id,type,text1\nx,SHIP,中文\n"})
            document = export_translation(chinese)
            self.assertEqual(prefill_from_reference(document, chinese, reference), {"filled": 0, "spread": 0, "unreadable_files": 1})

    def test_what_counts_as_chinese(self) -> None:
        for raw, chinese in (("重型战斗机，“快”。".encode("gb18030"), True), ("a long English text 护卫 and more".encode("gb18030"), True),
                             (b"cr\xe9\xe9e", False), (b"\x93a\x94s", False), (b"caf\xe9 x", False)):  # one common character; two rare ones together; no GB18030
            with self.subTest(raw):
                self.assertEqual(_is_chinese_gb18030(raw), chinese)

    def test_an_empty_quoted_cell_of_a_reference_is_no_translation(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root / "zh", {DESCRIPTIONS: "id,type,text1\nx,SHIP,中文\n"})
            document = export_translation(mod)
            stats = prefill_from_reference(document, mod, _mod(root / "en", {DESCRIPTIONS: 'id,type,text1\nx,SHIP,""\n'}))
        self.assertEqual((stats["filled"], document["entries"][0]["translation"]), (0, ""))

    def test_a_stored_export_whose_source_differs_only_in_quote_marks_still_applies(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {DESCRIPTIONS: 'id,type,text1\nx,SHIP,这艘 "小" 船\ny,SHIP,大 "船"\nz,SHIP,快船\n'})
            document = export_translation(mod)
            first, second, third = document["entries"]
            first.update(source='这艘 "小" 船', translation="A small ship")
            second.update(source='大 "船"')
            third.update(translation="Fast")
            document["glossary"] = {'大 "船"': "Big ship"}
            changed = {**document, "file_hashes": {DESCRIPTIONS: "0" * 64}}
            with self.assertRaisesRegex(TranslationError, "changed since export"):
                apply_translation(mod, changed, in_place=True)
            self.assertEqual(apply_translation(mod, document, in_place=True)["status"], "OK")
            self.assertEqual([row["text1"] for row in loader_rows((mod / DESCRIPTIONS).read_text(encoding="utf-8"))], ["A small ship", "Big ship", "Fast"])

    def test_a_stored_export_of_a_cell_cut_short_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {DESCRIPTIONS: 'id,type,text1\nx,SHIP,"这艘 "小" 船, LTD made"\n'})
            document = export_translation(mod)
            document["entries"][0].update(source='这艘 小" 船', translation="A small ship")
            with self.assertRaisesRegex(TranslationError, "Protected entry field differs"):
                apply_translation(mod, document, in_place=True)


class NotReadTests(unittest.TestCase):
    """A2: what could not be read is named, and the check is never OK."""

    def _not_read(self, files: dict[str, str | bytes], **info: object) -> list[str]:
        with resolved_temp_dir() as root:
            result = check_translation(_mod(root, files, **info))
        self.assertEqual(result["status"], "ATTENTION" if result["unreadable"] else "OK")
        self.assertEqual(result["leftover_count"], 0)
        return [text.partition(": ")[0] for text in result["unreadable"]]

    def test_files_that_are_not_utf8(self) -> None:
        self.assertEqual(self._not_read({"data/world/factions/f.faction": '{"displayName":"黑石船坞"}'.encode("gbk")}), ["data/world/factions/f.faction"])
        self.assertEqual(self._not_read({"data/scripts/A.java": 'class A { String s = "黑石"; }'.encode("gbk")}), ["data/scripts/A.java"])
        self.assertEqual(self._not_read({"data/a.csv": b"id,text\nx,caf\xe9\n"}), ["data/a.csv"])

    def test_files_that_are_fine_or_differ_only_in_a_comment(self) -> None:
        self.assertEqual(self._not_read({"data/a.json": b'{"a": "b" # caf\xe9\n}', "data/scripts/A.java": b'// \xa9 me\nclass A { String s = "a"; }',
                                         "data/b.json": '{"a": "caf\u00e9 \ufffd"}', "data/a.csv": 'id,text\nx,"6"" gun"\n', "notes.csv": 'a\n"b\n'}), [])

    def test_a_table_the_game_cannot_read(self) -> None:
        self.assertEqual(self._not_read({"data/a.csv": 'id,text\nx,6" gun\n'}), ["data/a.csv"])

    def test_a_table_with_carriage_returns_for_line_ends(self) -> None:
        self.assertEqual(self._not_read({"data/a.csv": "id,text\rx,中文\r", "data/b.csv": "id,text\r\nx,ok\r\n", "data/c.csv": "id,text"}), ["data/a.csv"])

    def test_a_jar_or_a_class_that_cannot_be_read(self) -> None:
        self.assertEqual(self._not_read({"jars/a.jar": b"no zip"}, jars=["jars/a.jar"]), ["jars/a.jar"])
        held = io.BytesIO()
        with zipfile.ZipFile(held, "w") as archive:
            archive.writestr("a/B.class", b"no class")
            archive.writestr("__MACOSX/a/._B.class", b"mac notes")
        self.assertEqual(self._not_read({"jars/a.jar": held.getvalue()}, jars=["jars/a.jar"]), ["jars/a.jar!a/B.class"])

    def test_apply_is_not_ok_either_and_the_batch_command_says_so(self) -> None:
        files = {"data/a.json": '{"t":"一"}', "data/b.json": '{"t":"黑石"}'.encode("gbk")}
        with resolved_temp_dir() as root:
            result = _translate(_mod(root, files), "one")
        self.assertEqual((result["status"], len(result["unreadable"])), ("PARTIAL", 1))
        args = mock.Mock(out=None, mod_dir=Path("m"), work=Path("w"), no_memory=True, json=False)
        done = {"entries": 1, "chunks": 1, "translated": 1, "stopped": None, "failed_chunks": {}, "applied": result, "check": {"status": "ATTENTION", "leftover_count": 0}}
        for status, code in (("PARTIAL", 1), ("OK", 0)):
            out = io.StringIO()
            with mock.patch("bridgeforge.translate_batch.translate_batch", return_value={**done, "applied": {**result, "status": status, "problems": ["p1"]}}), \
                    mock.patch("bridgeforge.translate_batch.agent_translator"), contextlib.redirect_stdout(out):
                self.assertEqual(_run_translate_batch(args), code)
            self.assertIn("problem: p1", out.getvalue())
            self.assertIn("data/b.json", out.getvalue())


class AllOrNoneTests(unittest.TestCase):
    """A8: nothing is written before every file's new bytes are known."""

    FILES = {"data/a.json": '{"t":"一"}', "data/b.json": '{"t":"二", "u":"caf'.encode() + b'\xe9"}'}

    def test_a_file_that_is_not_utf8_is_left_and_the_rest_is_done(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, self.FILES)
            result = _translate(mod, "one", "two")
            texts = [(mod / name).read_bytes() for name in self.FILES]
        self.assertEqual(texts, [b'{"t":"one"}', self.FILES["data/b.json"]])
        self.assertEqual((result["status"], result["applied"]), ("PARTIAL", {"json": 1}))
        self.assertIn("data/b.json: not valid UTF-8", result["problems"][0])

    def test_a_write_that_fails_leaves_the_mod_as_it_was(self) -> None:
        from bridgeforge.safeio import atomic_write_bytes

        def write(path: Path, data: bytes) -> Path:
            if data == b'{"t":"two"}':
                raise PermissionError(13, "held", str(path))
            return atomic_write_bytes(path, data)

        files = {"data/a.json": '{"t":"一"}', "data/b.json": '{"t":"二"}'}
        for in_place in (True, False):
            with self.subTest(in_place=in_place), resolved_temp_dir() as root:
                mod = _mod(root / "mod", files)
                document = export_translation(mod)
                for entry, text in zip(document["entries"], ("one", "two"), strict=True):
                    entry["translation"] = text
                out = None if in_place else root / "out"
                with mock.patch("bridgeforge.translation_apply.atomic_write_bytes", write), self.assertRaisesRegex(TranslationError, "every file is as it was"):
                    apply_translation(mod, document, out_dir=out, in_place=in_place)
                self.assertEqual([(mod / name).read_text(encoding="utf-8") for name in files], list(files.values()))
                self.assertFalse((root / "out").exists())
                self.assertEqual(apply_translation(mod, document, out_dir=out, in_place=in_place)["status"], "OK")


    def test_a_jar_with_a_damaged_entry_is_left_and_the_rest_is_done(self) -> None:
        held = io.BytesIO()
        with zipfile.ZipFile(held, "w") as archive:
            archive.writestr("fx/Hud.class", _class_with_string("fx/Hud", "中文"))
            archive.writestr("fx/readme.txt", b"damaged here")
        jar = held.getvalue().replace(b"damaged here", b"Damaged here", 1)
        with resolved_temp_dir() as root:
            mod = _mod(root, {"jars/a.jar": jar, "data/a.json": '{"t":"一"}'}, jars=["jars/a.jar"])
            result = _translate(mod, "one", "English")
            self.assertEqual((mod / "jars/a.jar").read_bytes(), jar)
        self.assertEqual((result["status"], result["applied"]), ("PARTIAL", {"json": 1}))
        self.assertIn("jars/a.jar: an entry of this jar cannot be read", result["problems"][0])

    def test_a_bad_byte_in_a_comment_stays_and_the_file_is_translated(self) -> None:
        files = {"data/a.json": '{"t":"一" # caf'.encode() + b'\xe9\n}', "data/scripts/A.java": b'// \xa9 me\nclass A { String s = "' + '二"; }'.encode()}
        with resolved_temp_dir() as root:
            mod = _mod(root, files)
            result = _translate(mod, "one", "two")
            texts = [(mod / name).read_bytes() for name in files]
        self.assertEqual((result["status"], result["problems"]), ("OK", []))
        self.assertEqual(texts, [b'{"t":"one" # caf\xe9\n}', b'// \xa9 me\nclass A { String s = "two"; }'])


class LiteralTests(unittest.TestCase):
    def test_a_character_literal_is_no_string(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/scripts/A.java": """class A { char c = '中'; String s = "文"; }"""})
            self.assertEqual([e["source"] for e in export_translation(mod)["entries"]], ["文"])

    def test_a_quote_character_does_not_hide_the_next_string(self) -> None:
        code = """class A { String s = x.replace('"', '\\'') + "中文"; }"""
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/scripts/A.java": code})
            self.assertEqual(_translate(mod, "English")["status"], "OK")
            self.assertEqual((mod / "data/scripts/A.java").read_text(encoding="utf-8"), code.replace("中文", "English"))

    def test_a_raw_tab_leaves_the_escapes_beside_it_escapes(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/a.json": '{"t":"一\t第\\n二"}'})
            self.assertEqual(export_translation(mod)["entries"][0]["source"], "一\t第\n二")
            _translate(mod, "one\ttwo\nthree")
            self.assertEqual((mod / "data/a.json").read_text(encoding="utf-8"), '{"t":"one\\ttwo\\nthree"}')


class DescriptionCopyTests(unittest.TestCase):
    """A6 and A7: the author's row, whole and undamaged, or none."""

    SYSTEM = 'sys,SHIP_SYSTEM,"First para.\n\nSecond | para.",Movement,Short effect line.,,,\n'

    def _queue(self, root: Path, theirs: str | bytes, mine: str | bytes = HEADER) -> Path:
        table = "name,id\nThe System,sys\n"
        for name, rows in (("A", mine), ("B", theirs)):
            _put(root / name / "working/mod_info.json", json.dumps({"id": name, "name": name}))
            _put(root / name / "working/data/shipsystems/ship_systems.csv", table)
            _put(root / name / "working" / DESCRIPTIONS, rows)
        _put(root / "A/working/data/shipsystems/sys.system", '{"id":"sys"}')
        return root / "A"

    def _rows(self, workspace: Path) -> list[dict[str, str]]:
        return loader_rows((workspace / "working" / DESCRIPTIONS).read_bytes().decode("utf-8"))

    def test_a_copied_row_keeps_every_text_and_its_paragraphs(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM)
            draft_workspace(workspace)
            sources = parse_draft_sources(workspace / DRAFT_RELATIVE)
            result = apply_draft(workspace, workspace / DRAFT_RELATIVE)
            rows = self._rows(workspace)
        self.assertEqual(sources, {("sys", "SHIP_SYSTEM"): "sibling: B"})
        self.assertEqual((result["added"], result["first_text_only"]), (["sys"], []))
        self.assertEqual([rows[0][column] for column in ("text1", "text2", "text3")], ["First para.\n\nSecond | para.", "Movement", "Short effect line."])

    def test_an_edited_copy_is_refused_and_a_crafted_one_is_taken_as_written(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM)
            draft_workspace(workspace)
            sheet = (workspace / DRAFT_RELATIVE).read_text(encoding="utf-8").replace("First para.", "My para.")
            draft = _put(root / "d.md", sheet)
            with self.assertRaisesRegex(DescriptionsError, "is not the one in"):
                apply_draft(workspace, draft)
            self.assertEqual((self._rows(workspace), (workspace / "scratch").exists()), ([], False))
            line = next(line for line in sheet.splitlines() if line.startswith("| `sys`"))
            _put(draft, sheet.replace(line, line[:line.index("| sibling")] + "| crafted |"))
            apply_draft(workspace, draft)
            self.assertEqual(self._rows(workspace)[0]["text1"], "My para. Second / para.")

    def test_crafted_with_the_file_name_left_behind(self) -> None:
        for change, crafted in (("My para.", True), ("First para.", False)):
            with self.subTest(change), resolved_temp_dir() as root:
                workspace = self._queue(root, HEADER + self.SYSTEM)
                draft_workspace(workspace)
                sheet = (workspace / DRAFT_RELATIVE).read_text(encoding="utf-8").replace("First para.", change).replace("| sibling: B ", "| crafted ")
                result = apply_draft(workspace, _put(root / "d.md", sheet))
                row = self._rows(workspace)[0]
                credits = (workspace / "working/BRIDGEFORGE_CREDITS.txt").read_text(encoding="utf-8")
                self.assertEqual((row["text1"], row["text3"]), ("My para. Second / para.", "") if crafted else ("First para.\n\nSecond | para.", "Short effect line."))
                self.assertEqual("SHIP_SYSTEM  sys" in credits, crafted)
                self.assertEqual(result["unchanged_from_author"], [] if crafted else ["sys"])

    def test_crafted_text_whose_named_file_is_gone_is_taken_as_written(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER)
            result = apply_draft(workspace, _put(root / "d.md", f"| `sys` | SHIP_SYSTEM | One. | crafted `{root / 'gone.csv'}` |\n"))
        self.assertEqual((result["added"], result["unchanged_from_author"]), (["sys"], []))

    def test_empty_quoted_cells_are_blank(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + 'sys,SHIP_SYSTEM,"","","","","",""\n')
            self.assertEqual(draft_workspace(workspace)["rows"], 0)
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + '"sys","SHIP_SYSTEM","Fast.","","Short.","","",""\n', "id,type,text1,text2,text3\n")
            draft_workspace(workspace)
            apply_draft(workspace, workspace / DRAFT_RELATIVE)
            self.assertEqual((workspace / "working" / DESCRIPTIONS).read_text(encoding="utf-8").splitlines()[1], "sys,SHIP_SYSTEM,Fast.,,Short.")

    def test_a_row_the_target_cannot_hold_or_that_lost_a_character_is_refused(self) -> None:
        line = "| `sys` | SHIP_SYSTEM | {} | sibling: B `{}` |\n"
        for theirs, mine, shown, reason in ((HEADER + "sys,SHIP_SYSTEM,Fast.,,Short.,,,\n", "id,type,text1\n", "Fast.", "the row fills text3"),
                                            (HEADER + "sys,SHIP_SYSTEM,It\ufffds.,,,,,\n", HEADER, "It\ufffds.", "lost character")):
            with self.subTest(reason), resolved_temp_dir() as root:
                workspace = self._queue(root, theirs, mine)
                draft = _put(root / "d.md", line.format(shown, root / "B/working" / DESCRIPTIONS))
                with self.assertRaisesRegex(DescriptionsError, reason):
                    apply_draft(workspace, draft)
                self.assertEqual((workspace / "working" / DESCRIPTIONS).read_text(encoding="utf-8"), mine)

    def test_nothing_is_added_after_an_open_quote(self) -> None:
        mine = HEADER + 'x,SHIP,6" gun,,,,,\n'
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM, mine)
            with self.assertRaisesRegex(DescriptionsError, "quote is still open"):
                apply_draft(workspace, _put(root / "d.md", "| `sys` | SHIP_SYSTEM | Text. |\n"))
            stub_core(root / "core")
            with self.assertRaisesRegex(SiblingAssetsError, "quote is still open"):
                fix_sibling_assets(workspace, root / "core", apply=True)
            self.assertEqual((workspace / "working" / DESCRIPTIONS).read_text(encoding="utf-8"), mine)

    def test_a_damaged_original_beside_its_repaired_copy_is_passed_over(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + "sys,SHIP_SYSTEM,It’s fast.,,,,,\n")
            _put(root / "B/original/B v1/mod_info.json", '{"id":"B"}')
            _put(root / "B/original/B v1" / DESCRIPTIONS, HEADER.encode() + b"sys,SHIP_SYSTEM,It\x92s fast.,,,,,\n")
            stub_core(root / "core")
            result = fix_sibling_assets(workspace, root / "core", apply=True)
            self.assertEqual((result["rows_refused"], [row["text1"] for row in self._rows(workspace)]), ([], ["It’s fast."]))

    def test_a_sheet_from_before_names_no_file_and_says_what_it_loses(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM)
            result = apply_draft(workspace, _put(root / "d.md", "| `sys` | SHIP_SYSTEM | First para. | sibling: B |\n"))
            self.assertEqual((result["first_text_only"], self._rows(workspace)[0]["text1"]), (["sys"], "First para."))

    def test_copies_that_differ_after_the_first_text_are_for_a_person(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM + self.SYSTEM.replace("Short effect", "Other effect"))
            crafter = mock.Mock()
            result = draft_workspace(workspace, crafter=crafter)
        self.assertEqual((result["rows"], crafter.called), (0, False))
        self.assertIn("differ in the others", result["unresolved"][0]["reason"])

    def test_a_row_with_a_lost_character_is_not_copied(self) -> None:
        broken = (HEADER + "sys,SHIP_SYSTEM,It").encode() + b"\x92" + b"s fast.,,Short.,,,\n"
        with resolved_temp_dir() as root:
            workspace = self._queue(root, broken)
            stub_core(root / "core")
            result = fix_sibling_assets(workspace, root / "core", apply=True)
            drafted = draft_workspace(workspace, crafter=mock.Mock())
            self.assertEqual((result["rows"], self._rows(workspace)), ([], []))
            self.assertIn("lost character", result["rows_refused"][0]["reason"])
            self.assertIn("lost character", drafted["unresolved"][0]["reason"])

    def test_nothing_is_copied_into_a_table_that_is_not_utf8(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER + self.SYSTEM, HEADER.encode() + b"x,SHIP,caf\xe9,,,,,\n")
            stub_core(root / "core")
            with self.assertRaisesRegex(SiblingAssetsError, "Nothing was copied"):
                fix_sibling_assets(workspace, root / "core", apply=True)
            with self.assertRaisesRegex(DescriptionsError, "not UTF-8"):
                apply_draft(workspace, _put(root / "d.md", "| `sys` | SHIP_SYSTEM | Text. |\n"))

    def test_one_id_twice_in_a_draft_is_refused(self) -> None:
        row = "| `sys` | SHIP_SYSTEM | One. |\n"
        with resolved_temp_dir() as root:
            workspace = self._queue(root, HEADER)
            with self.assertRaisesRegex(DescriptionsError, "more than one text for sys SHIP_SYSTEM"):
                apply_draft(workspace, _put(root / "d.md", row + row.replace("One", "Two")))
            apply_draft(workspace, _put(root / "d.md", row + row))
            self.assertEqual([r["text1"] for r in self._rows(workspace)], ["One."])


class RenamedIdsOutputTests(unittest.TestCase):
    def test_the_reason_of_a_verdict_is_printed(self) -> None:
        rows = [{"verdict": "UNREADABLE_TABLE", "id": "hull:a", "why": "ship_data.csv is not UTF-8"}, {"verdict": "STILL_DEFINED", "id": "hull:b"}]
        out = io.StringIO()
        with mock.patch("bridgeforge.renamed_ids.find_renamed", return_value=rows), contextlib.redirect_stdout(out):
            _run_renamed_ids(mock.Mock(json=False))
        self.assertEqual(out.getvalue().splitlines(), ["UNREADABLE_TABLE hull:a: ship_data.csv is not UTF-8", "STILL_DEFINED    hull:b"])


class ResumedBatchTests(unittest.TestCase):
    def test_a_checkpoint_of_other_source_texts_is_not_used(self) -> None:
        def translator(chunk_file: Path) -> str:
            document = json.loads(chunk_file.read_text(encoding="utf-8"))
            for entry in document["entries"]:
                entry["translation"] = "A small ship, LTD made"
            chunk_file.write_text(json.dumps(document), encoding="utf-8")
            return ""

        with resolved_temp_dir() as root:
            mod = _mod(root / "mod", {DESCRIPTIONS: 'id,type,text1\nx,SHIP,"这艘 "小" 船, LTD made"\n'})
            cut = export_translation(mod)
            cut["entries"][0]["source"] = '这艘 小" 船'
            with mock.patch("bridgeforge.translate_batch.export_translation", return_value=cut), \
                    mock.patch("bridgeforge.translate_batch.apply_translation", side_effect=OSError("stopped")), self.assertRaises(OSError):
                translate_batch(mod, translator=lambda file: translator(file) or "", work_dir=root / "work", in_place=True, quiet=True)
            calls = mock.Mock(side_effect=translator)
            translate_batch(mod, translator=calls, work_dir=root / "work", in_place=True, quiet=True)
        self.assertEqual(calls.call_count, 1)


class ProposedValueTests(unittest.TestCase):
    def test_quotes_are_read_as_the_game_reads_them_and_an_empty_pair_is_blank(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/hulls/wing_data.csv": 'id,desc,op cost\na_wing,"the "big" one, here",""\nb_wing,x,5\n'})
            self.assertEqual([row["target"] for row in build_sheet(mod)], ["a_wing"])

    def test_a_table_that_is_not_utf8_is_an_error_not_zero_rows(self) -> None:
        table = b"id,role,num,op cost,desc\na_wing,FIGHTER,3,,%s\n"
        with resolved_temp_dir() as root:
            mod = _mod(root, {"data/hulls/wing_data.csv": table % b"cafe"})
            self.assertEqual([row["target"] for row in build_sheet(mod)], ["a_wing"])
            _put(mod / "data/hulls/wing_data.csv", table % b"caf\xe9")
            with self.assertRaisesRegex(ValueProposalError, "not UTF-8"):
                build_sheet(mod)


if __name__ == "__main__":
    unittest.main()

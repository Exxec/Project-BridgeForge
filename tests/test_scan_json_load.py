"""Comments RC10 cannot read (ROADMAP-3 item 104.18). The expected answers in LOADS, SLASH_FAILS, SLASH_FAILS_LINE_2
and HASH_FAILS are RC10's own: each was run through `com.fs.starfarer.loading.LoadingUtils` on 2026-12-22 (RC8-74)."""
from __future__ import annotations

import unittest

from bridgeforge.scan.scan_json_load import HASH_IN_STRING, SLASH_COMMENT, comment_load_problems
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir, write_text as _write

LOADS = ['{"a":1}', '{"a":1, # c\n"b":2}', '{"a":1}\n// c', '{"a":"http://x"}', "{\"a\":'http://x'}", '{"a":"costs #500"}',
         '{#//c\n"a":1}', '{"a":1, #"c\n"b":2}', '# c\n{"a":1}',
         '{"a"=>"http://x"}', "{\"a\"=>'http://x'}", '{"a"=>"costs #5"}',
         '{name:Foo (bar\n}\n// after', '{"a":Foo (bar, "b":1}\n// it', "{d:Frigate ('80s), # note\n\"b\":1}",
         "{a:don't stop, # c\nb:2}", '{"a":("x")}\n// c', '{"a":"\u2028",\n"b":1}', '{"a":["x" # c\n]}']
SLASH_FAILS = ['{"a":1, // c\n"b":2}', '{ // c\n"a":1}', '{"a":1 // c\n}', '// c\n{"a":1}', '{"a":[1, // c\n2]}', '{"a":http://x}',
               '{"a":1, /* c */\n"b":2}', "{\"a\":'x', /* c */\n\"b\":2}", '{a : b // c\n}', "{\"a\":don't // c\n}"]
SLASH_FAILS_LINE_2 = ['{name:a) b,\n"b":1, // c\n"c":2}', '{"a":("x"),\n"b":2 // c\n}', '{"a":{"b":1},\n"c":2 // c\n}']
HASH_FAILS = ["{\"a\":'costs #500'}", '{"a":"q\\" #5",\n"b":2}', '{"a":"q\\" # c",\n"b":2}', "{\"a\":'say \"', # c\n\"b\":2}"]


class CommentLoadProblemTests(unittest.TestCase):
    def test_what_rc10_loads_has_no_problem(self) -> None:
        for text in LOADS:
            with self.subTest(text):
                self.assertEqual(comment_load_problems(text), {})

    def test_a_slash_comment_rc10_rejects_is_named(self) -> None:
        for text in SLASH_FAILS:
            with self.subTest(text):
                self.assertEqual(comment_load_problems(text), {SLASH_COMMENT: [1]})

    def test_a_hash_rc10_misreads_is_named(self) -> None:
        for text in HASH_FAILS:
            with self.subTest(text):
                self.assertEqual(comment_load_problems(text), {HASH_IN_STRING: [1]})

    def test_brackets_inside_an_unquoted_value_do_not_move_the_root(self) -> None:
        for text in SLASH_FAILS_LINE_2:
            with self.subTest(text):
                self.assertEqual(comment_load_problems(text), {SLASH_COMMENT: [2]})

    def test_a_lone_cr_is_deleted_as_the_games_file_reader_does(self) -> None:  # LoadingUtils' stream reader, javap 2026-12-22
        self.assertEqual(comment_load_problems('{"a":"b\r//c"}'), {})

    def test_lines_are_counted_by_the_games_line_breaks(self) -> None:
        self.assertEqual(comment_load_problems('{"a":"\u2028",\r\n"b":1, // c\r\n"c":2}'), {SLASH_COMMENT: [2]})


class CommentLoadFindingTests(unittest.TestCase):
    def test_findings_name_the_line_and_are_high_only_where_the_game_loads_the_file(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id":"demo", // the id\n"name":"D","version":"1","gameVersion":"0.98.5a-RC10"}')
            _write(root / "data" / "config" / "settings.json", "{\"a\":'costs #500'}")
            _write(root / "data" / "hulls" / "demo.ship", '{\n"hullId":"demo", // hull\n"x":1}')
            _write(root / "data" / "hulls" / "block.ship", '{"hullId":"block", /* hull */\n"x":1}')  # _parse_json cannot read it
            _write(root / "notes.json", '{"a":1 // note\n}')
            _write(root / "data" / "config" / "fine.json", '{"a":"http://x", # c\n"b":2}')
            found = {(f.id, f.file): (f.severity, f.classification, list(f.evidence)) for f in scan_mod(root).findings
                     if f.id in ("json-slash-comment", "json-hash-in-string")}
        self.assertEqual(found, {
            ("json-slash-comment", "mod_info.json"): ("high", "REVIEW", ["line:1"]),
            ("json-hash-in-string", "data/config/settings.json"): ("high", "REVIEW", ["line:1"]),
            ("json-slash-comment", "data/hulls/demo.ship"): ("high", "REVIEW", ["line:2"]),
            ("json-slash-comment", "data/hulls/block.ship"): ("high", "REVIEW", ["line:1"]),
            ("json-slash-comment", "notes.json"): ("low", "SAFE", ["line:1", "root-file-unreferenced"])})  # 92.10


if __name__ == "__main__":
    unittest.main()

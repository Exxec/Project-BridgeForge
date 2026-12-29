"""Append-only record files keep every record (ROADMAP-3 106.3 C5)."""
import json
import unittest

from bridgeforge.jsonl_log import append_record, read_records
from tests.support import resolved_temp_dir


class JsonlLogTests(unittest.TestCase):
    def test_a_record_holding_unicode_line_ends_is_read_whole(self):
        with resolved_temp_dir() as root:
            log = root / "new" / "log.jsonl"
            record = {"reason": "a\u0085b\u2028c\u2029d"}
            append_record(log, record)
            self.assertEqual(([record], 0), tuple(read_records(log)))

    def test_a_record_added_after_a_cut_line_is_kept_and_the_cut_line_is_counted(self):
        with resolved_temp_dir() as root:
            log = root / "log.jsonl"
            cut = json.dumps({"reason": "\u00e9"}, ensure_ascii=False).encode("utf-8")
            log.write_bytes(b'{"id": 1}\n' + cut[:-3])  # inside the character
            append_record(log, {"id": 2})
            append_record(log, {"id": 3})
            self.assertEqual(([{"id": 1}, {"id": 2}, {"id": 3}], 1), tuple(read_records(log)))

    def test_a_missing_file_holds_nothing_and_odd_lines_are_counted(self):
        with resolved_temp_dir() as root:
            log = root / "log.jsonl"
            self.assertEqual(([], 0), tuple(read_records(log)))
            log.write_bytes(b'\xef\xbb\xbf{"id": 1}\r\n\r\n[1]\r\n"text"\r\n{"id": 2}')
            self.assertEqual(([{"id": 1}, {"id": 2}], 2), tuple(read_records(log)))


if __name__ == "__main__":
    unittest.main()

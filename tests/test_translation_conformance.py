"""Versioned, repository-owned inputs shared with Project Go's P7 tests."""

import json
import tempfile
import unittest
from pathlib import Path

from bridgeforge.translation import apply_translation, export_translation


class SharedTranslationConformanceTests(unittest.TestCase):
    def test_export_and_apply_match_versioned_shared_bytes(self):
        fixture = Path(__file__).resolve().parents[1] / "fixtures/translation-conformance"
        expected = json.loads((fixture / "expected-export.json").read_text(encoding="utf-8"))
        actual = export_translation(fixture / "input")
        for field in ("entries", "file_hashes", "unreadable", "entry_count", "unique_source_count"):
            self.assertEqual(actual[field], expected[field], field)
        document = json.loads((fixture / "translated.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            result = apply_translation(fixture / "input", document, out_dir=output)
            self.assertEqual(result["problems"], [])
            for path in (fixture / "expected-output").rglob("*"):
                if path.is_file():
                    relative = path.relative_to(fixture / "expected-output")
                    self.assertEqual((output / relative).read_bytes(), path.read_bytes(), str(relative))

    def test_a_rewritten_jar_entry_drops_the_source_utf8_name_flag_on_a_copy(self):
        # CPython 3.15.3 keeps a source entry's flag bits in writestr; 3.15.2 did not (CI, 2026-12-18).
        import zipfile

        from bridgeforge.translation import _rewritten_entry

        source = zipfile.ZipInfo("Fixture.class")
        source.flag_bits = 0x808
        entry = _rewritten_entry(source)
        self.assertEqual(entry.flag_bits, 0x008)
        self.assertEqual(source.flag_bits, 0x808)
        self.assertEqual(entry.filename, "Fixture.class")

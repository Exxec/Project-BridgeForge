"""104.24: a save's campaign.xml may be Zstandard (StarsectorPrepatcher 0.23.0) or a zip (the game's own compressSaveGameData)."""
from __future__ import annotations

import io
import unittest
import zipfile
from compression import zstd
from pathlib import Path
from unittest import mock

from bridgeforge.save import save_reader
from bridgeforge.save.save_compat import _scan_save_tokens
from bridgeforge.save.save_cycles import break_cycle, find_cycles
from bridgeforge.save.save_doctor import _truncated, diagnose
from bridgeforge.save.save_reader import SaveReadError, SaveTruncatedError, campaign_size, iter_elements, open_campaign, open_campaign_text
from tests.support import resolved_temp_dir
from tests.test_save_cycles import CYCLE

XML = CYCLE.replace("<other>", "<name>\u00e9</name>").encode("utf-8")
# Enough of it that the compressed form can be cut in the middle and that the tail is past the first block.
LONG = XML.replace(b"</CampaignEngine>", b"".join(b"<s z=\"%d\"></s>\n" % n for n in range(1000, 60000)) + b"</CampaignEngine>")


def _zip(data: bytes) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("campaign.xml", data)
    return made.getvalue()


FORMS = {"plain": lambda data: data, "zstd": zstd.compress, "zip": _zip}


class CompressedSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(resolved_temp_dir()))
        self.save = self.root / "save"
        self.save.mkdir()
        self.campaign = self.save / "campaign.xml"

    def write(self, data: bytes) -> None:
        self.campaign.write_bytes(data)

    def test_every_form_reads_as_the_same_save(self) -> None:
        seen = {}
        for form, pack in FORMS.items():
            self.write(pack(LONG))
            with open_campaign(self.campaign) as stream:
                self.assertEqual(stream.read(), LONG, form)
            seen[form] = (list(iter_elements(self.campaign)), list(_scan_save_tokens(self.campaign)), find_cycles(self.save), campaign_size(self.campaign))
        self.assertEqual(seen["plain"][3], len(LONG))
        self.assertEqual(len(seen["plain"][2]), 1)
        self.assertEqual(seen["zstd"], seen["plain"])
        self.assertEqual(seen["zip"], seen["plain"])

    def test_save_doctor_reads_a_compressed_save_and_still_sees_one_cut_short(self) -> None:
        for form, pack in FORMS.items():
            with self.subTest(form):
                self.write(pack(LONG))
                self.assertFalse(_truncated(self.campaign))
                problems = diagnose(self.save, self.root / "mods", cycles=True)["problems"]
                self.assertNotIn("TRUNCATED", [p["class"] for p in problems])
                self.assertIn("MEMORY_CYCLE", [p["class"] for p in problems])
                self.write(pack(LONG)[:-40])
                self.assertTrue(_truncated(self.campaign))
                self.write(pack(LONG[:-200]))  # packed whole, but the game stopped writing early
                self.assertTrue(_truncated(self.campaign))

    def test_a_repaired_copy_of_a_compressed_save_is_plain_xml(self) -> None:
        packed = zstd.compress(XML)
        self.write(packed)
        result = break_cycle(self.save, self.root / "fixed")
        self.assertEqual(result["cycles_after"], 0)
        self.assertTrue((self.root / "fixed" / "campaign.xml").read_bytes().startswith(b"<CampaignEngine"))
        self.assertEqual(self.campaign.read_bytes(), packed)

    def test_a_form_nobody_knows_is_an_error_not_an_empty_save(self) -> None:
        for data in (b"\x1f\x8b\x08 gzip", b"\x00\x01\x02"):
            self.write(data)
            with self.subTest(data), self.assertRaisesRegex(SaveReadError, "neither XML nor a compressed form"):
                list(iter_elements(self.campaign))
        self.write(b"\xef\xbb\xbf\r\n<CampaignEngine></CampaignEngine>")
        self.assertEqual([e.tag for e in iter_elements(self.campaign)], ["CampaignEngine"])

    def test_damaged_and_oversize_data_are_errors(self) -> None:
        packed = zstd.compress(LONG)
        self.write(packed[:-40])
        with self.assertRaises(SaveTruncatedError):
            list(iter_elements(self.campaign))
        self.write(packed[:4] + b"\xff" * 60)
        with self.assertRaises(SaveReadError):
            list(iter_elements(self.campaign))
        self.write(packed)
        with mock.patch.object(save_reader, "MAX_CAMPAIGN_BYTES", len(LONG) - 1), self.assertRaisesRegex(SaveReadError, "refusing to read"):
            list(iter_elements(self.campaign))

    def test_bytes_that_are_not_utf8_survive_when_asked(self) -> None:
        self.write(zstd.compress(b"<a>\xff\r\n</a>"))
        with open_campaign_text(self.campaign, errors="surrogateescape", newline="") as text:
            self.assertEqual(text.read().encode("utf-8", "surrogateescape"), b"<a>\xff\r\n</a>")


if __name__ == "__main__":
    unittest.main()

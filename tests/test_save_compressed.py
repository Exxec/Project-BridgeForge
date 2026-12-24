"""104.24: a save's campaign may be campaign.xml as text, campaign.xml as Zstandard (StarsectorPrepatcher 0.23.0), or campaign.zip (the
game's own compressSaveGameData). Every save tool must give the same answer for each, and an error for anything else."""
from __future__ import annotations

import contextlib
import io
import unittest
import zipfile
from compression import zstd
from pathlib import Path
from unittest import mock

from bridgeforge import cli
from bridgeforge.save import save_reader
from bridgeforge.save.save_compat import _scan_save_tokens, check_save_compat
from bridgeforge.save.save_cycles import break_cycle, find_cycles
from bridgeforge.save.save_doctor import _truncated, diagnose
from bridgeforge.save.save_fingerprint_offline import FingerprintError, offline_fingerprint
from bridgeforge.save.save_format_survey import survey_save
from bridgeforge.save.save_inspect import growth_trend
from bridgeforge.save.save_reader import SaveReadError, SaveTruncatedError, campaign_size, campaign_xml_path, iter_elements, open_campaign
from bridgeforge.save.save_removal_plan import plan_removal
from tests.support import resolved_temp_dir
from tests.test_save_cycles import CYCLE
from tests.test_save_fingerprint_offline import DESCRIPTOR, ECONOMY, MARKET, PLAYER

BODY = (ECONOMY + MARKET.format(size=5) + PLAYER + CYCLE.partition("\n")[2].removesuffix("</CampaignEngine>\n")
        + '<gone.pack.Thing z="7001"></gone.pack.Thing>\n<speed>NaN</speed>\n<name>é</name>\n')
XML = ('<?xml version="1.0" ?>\n<CampaignEngine z="1">\n' + BODY + "</CampaignEngine>\n").encode("utf-8")
# Longer than any one buffer, so a cut or damage in the middle is past what has been read ahead.
LONG = XML.replace(b"</CampaignEngine>", b"".join(b'<s z="%d"></s>\n' % n for n in range(10000, 80000)) + b"</CampaignEngine>")


def _zip(data: bytes, name: str = "campaign.xml", method: int = zipfile.ZIP_DEFLATED) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", method) as archive:
        archive.writestr(name, data)
    return made.getvalue()


FORMS = {"plain": ("campaign.xml", bytes), "zstd": ("campaign.xml", zstd.compress), "zip": ("campaign.zip", _zip)}


class CompressedSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(resolved_temp_dir()))
        self.mods = self.root / "mods"
        self.mods.mkdir()

    def save(self, form: str, data: bytes = XML, *, packed: bytes | None = None) -> Path:
        name, pack = FORMS[form]
        folder = self.root / f"save_{len(list(self.root.iterdir()))}"
        folder.mkdir()
        flag = f"<compressed>{'true' if form == 'zip' else 'false'}</compressed>\n</SaveGameData>"
        (folder / "descriptor.xml").write_text(DESCRIPTOR.replace("</SaveGameData>", flag), encoding="utf-8")
        (folder / name).write_bytes(pack(data) if packed is None else packed)
        return folder

    def test_every_save_tool_gives_the_same_answer_for_each_form(self) -> None:
        def answers(folder: Path) -> dict:
            campaign = campaign_xml_path(folder)
            with open_campaign(campaign) as stream:
                self.assertEqual(stream.read(), LONG)
            trend = growth_trend([folder])
            told = {"elements": list(iter_elements(campaign)), "tokens": list(_scan_save_tokens(campaign)), "size": campaign_size(campaign),
                    "cycles": find_cycles(folder), "survey": survey_save(folder), "fingerprint": offline_fingerprint(folder)["sections"],
                    "problems": diagnose(folder, self.mods, cycles=True)["problems"], "removal": plan_removal(folder, self.mods)["rows"],
                    "growth": [{k: v for k, v in p.items() if k != "save"} for p in trend["points"]]}
            return told

        plain = answers(self.save("plain", LONG))
        self.assertEqual(plain["size"], len(LONG))
        self.assertEqual({"NON_FINITE", "CLASS_UNRESOLVED", "MEMORY_CYCLE"}, {p["class"] for p in plain["problems"]})
        self.assertEqual(len(plain["removal"]), 1)
        for form in ("zstd", "zip"):
            told = answers(self.save(form, LONG))
            for name in plain:
                with self.subTest(form, tool=name):
                    self.assertEqual(told[name], plain[name])

    def test_the_file_the_descriptor_names_is_read_when_both_are_there(self) -> None:
        for form, other in (("zip", "campaign.xml"), ("plain", "campaign.zip")):
            folder = self.save(form)
            (folder / other).write_bytes(b"stale")
            with self.subTest(form):
                self.assertEqual(campaign_xml_path(folder).name, FORMS[form][0])
                self.assertEqual(campaign_xml_path(folder / other).name, other)
                (folder / "descriptor.xml").unlink()
                with self.assertRaisesRegex(SaveReadError, "which is current"):
                    campaign_xml_path(folder)

    def test_a_save_cut_short_is_truncated_in_each_form(self) -> None:
        for form, (name, pack) in FORMS.items():
            with self.subTest(form):
                self.assertFalse(_truncated(self.save(form, LONG) / name))
                self.assertTrue(_truncated(self.save(form, packed=pack(LONG)[:-40]) / name))
                self.assertTrue(_truncated(self.save(form, LONG[:-200]) / name))  # packed whole, but the game stopped writing early

    def test_nothing_or_zeros_is_truncated_and_never_an_empty_answer(self) -> None:
        for form, (name, _pack) in FORMS.items():
            for data in (b"", b" \r\n", b"\x00" * 9000):
                folder = self.save(form, data)
                with self.subTest(form, data=data[:3]):
                    self.assertTrue(_truncated(folder / name))
                    self.assertIn("TRUNCATED", [p["class"] for p in diagnose(folder, self.mods)["problems"]])
                    with self.assertRaises(SaveTruncatedError):
                        list(iter_elements(folder / name))
                    with self.assertRaises(ValueError):
                        check_save_compat(folder, self.mods)

    def test_content_that_is_no_save_is_an_error(self) -> None:
        packs = {"gzip": b"\x1f\x8b\x08 x", "text": b"hello", "zstd of text": zstd.compress(b"hello"), "zstd of zip": zstd.compress(_zip(XML)),
                 "zip of zstd": _zip(zstd.compress(XML)), "another zip": _zip(XML, "save_x/campaign.xml"), "bad zstd": save_reader.ZSTD_MAGIC + b"\xff" * 60}
        for label, packed in packs.items():
            folder = self.save("plain", packed=packed)
            with self.subTest(label):
                with self.assertRaises(SaveReadError):
                    list(iter_elements(folder / "campaign.xml"))
                with self.assertRaises(FingerprintError):
                    offline_fingerprint(folder)
                for command in ("save-doctor", "save-removal-plan"):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main([command, str(folder), "--mods", str(self.mods)]), 2)
                    self.assertIn("campaign.xml", err.getvalue())

    def test_a_damaged_zip_entry_is_an_error(self) -> None:
        good = _zip(LONG)
        middle = len(good) // 2
        encrypted, method = bytearray(good), bytearray(good)
        directory = good.rindex(b"PK\x01\x02")
        encrypted[directory + 8] |= 1
        method[directory + 10] = 77
        bad = {"middle": good[:middle] + bytes(200) + good[middle + 200:], "name": good.replace(b"campaign.xml", b"campaigx.xml", 1),
               "encrypted": bytes(encrypted), "method": bytes(method)}
        for label, packed in bad.items():
            with self.subTest(label), self.assertRaises(SaveReadError):
                list(iter_elements(self.save("zip", packed=packed) / "campaign.zip"))

    def test_more_than_the_limit_is_refused(self) -> None:
        folder = self.save("zstd", LONG)
        with mock.patch.object(save_reader, "MAX_CAMPAIGN_BYTES", len(LONG) - 1), self.assertRaisesRegex(SaveReadError, "refusing to read"):
            list(iter_elements(folder / "campaign.xml"))

    def test_a_byte_order_mark_is_read_past(self) -> None:
        folder = self.save("plain", b"\xef\xbb\xbf\r\n<CampaignEngine></CampaignEngine>")
        self.assertEqual([e.tag for e in iter_elements(folder / "campaign.xml")], ["CampaignEngine"])

    def test_a_repaired_copy_is_plain_and_is_the_file_the_game_loads(self) -> None:
        odd = XML.replace(b"<speed>", b"<odd>\xff</odd>\r\n<speed>")
        for form, (name, _pack) in FORMS.items():
            folder, out = self.save(form, odd), self.root / f"fixed-{form}"
            with self.subTest(form):
                before = (folder / name).read_bytes()  # not packed again: a zip holds the time, and 2 seconds later it differs
                self.assertEqual(break_cycle(folder, out)["cycles_after"], 0)
                self.assertEqual((folder / name).read_bytes(), before)
                fixed = (out / "campaign.xml").read_bytes()
                self.assertTrue(fixed.startswith(b"<?xml"))
                self.assertIn(b"<odd>\xff</odd>\r\n", fixed)
                self.assertFalse((out / "campaign.zip").exists())
                self.assertIn("<compressed>false</compressed>", (out / "descriptor.xml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

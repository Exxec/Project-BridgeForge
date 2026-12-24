"""ROADMAP-3 93.31: `sound-file-not-vorbis`, a sound file the game cannot play."""
from __future__ import annotations

import json
import unittest

from bridgeforge.scan.scan_sounds import ogg_problem
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir


def _ogg(packet: bytes, segments: int = 1) -> bytes:
    return b"OggS" + bytes(22) + bytes([segments]) + bytes([len(packet)] * segments) + packet


class SoundFileTests(unittest.TestCase):
    def test_only_vorbis_is_accepted_wherever_the_first_packet_starts(self) -> None:
        self.assertIsNone(ogg_problem(_ogg(b"\x01vorbis" + bytes(23))))
        self.assertIsNone(ogg_problem(_ogg(b"\x01vorbis" + bytes(23), segments=255)))
        for head, problem in ((b"", "empty"), (b"RIFF" + bytes(40), "not an Ogg file"), (b"OggS", "not an Ogg file"),
                              (_ogg(b"\x7fFLAC\x01\x00\x00"), "FLAC audio in an Ogg container"), (_ogg(b"OpusHead"), "Opus audio in an Ogg container"),
                              (_ogg(b"whatever"), "an Ogg file with no Vorbis audio in it")):
            self.assertEqual(ogg_problem(head), problem)

    def test_a_scan_names_each_bad_file(self) -> None:
        with resolved_temp_dir() as root:
            (root / "mod_info.json").write_text(json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}), encoding="utf-8")
            (root / "sounds").mkdir()
            (root / "sounds/good.ogg").write_bytes(_ogg(b"\x01vorbis" + bytes(23)))
            (root / "sounds/BAD.OGG").write_bytes(b"")
            found = [(f.file, f.evidence, f.classification) for f in scan_mod(root).findings if f.id == "sound-file-not-vorbis"]
        self.assertEqual(found, [("sounds/BAD.OGG", ["empty"], "REVIEW")])


if __name__ == "__main__":
    unittest.main()

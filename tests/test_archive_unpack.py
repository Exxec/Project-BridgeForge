"""ROADMAP-3 88.5: `intake` takes a .7z or .rar download."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import archive_unpack
from bridgeforge.archive_unpack import _check_listing, _listed, as_zip, seven_zip
from bridgeforge.intake import intake_archive
from tests.support import resolved_temp_dir

LISTING = """
Path = m.7z
Type = 7z

----------
Path = Mod/mod_info.json
Size = 12
Attributes = A

Path = Mod/data
Size = 0
Attributes = D
"""


class ListingTests(unittest.TestCase):
    def test_a_listing_is_read_and_a_hostile_one_refused(self) -> None:
        self.assertEqual([(e["Path"], e["Size"]) for e in _listed(LISTING)], [("Mod/mod_info.json", "12"), ("Mod/data", "0")])
        _check_listing(_listed(LISTING))
        for entries, reason in (([], "lists no files"), ([{"Path": "..\\up.txt"}], "leave the folder"), ([{"Path": "C:\\x"}], "leave the folder"),
                                ([{"Path": "a", "Size": str(10 ** 10)}], "over the limit"), ([{"Path": f"f{n}"} for n in range(20_001)], "over the limit")):
            with self.assertRaisesRegex(ValueError, reason):
                _check_listing(entries)

    def test_without_7_zip_the_message_says_what_to_do(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(archive_unpack, "seven_zip", return_value=None):
            (root / "m.rar").write_bytes(b"Rar!")
            with self.assertRaisesRegex(ValueError, "m.rar: reading .rar needs 7-Zip"):
                as_zip(root / "m.rar", root)


@unittest.skipIf(seven_zip() is None, "7-Zip is not installed")
class UnpackTests(unittest.TestCase):
    def _packed(self, root: Path, *extra: str) -> Path:
        (root / "repo").mkdir()
        mod = root / "src" / "Mod-1.0"
        (mod / "data/config").mkdir(parents=True)
        (mod / "mod_info.json").write_text(json.dumps({"id": "packed", "name": "Packed", "version": "1"}), encoding="utf-8")
        (mod / "data/config/ünï.txt").write_text("x", encoding="utf-8")
        (mod / "data/config/desktop.ini").write_text("x", encoding="utf-8")
        archive = root / "Mod 1.0.7z"
        subprocess.run([str(seven_zip()), "a", *extra, str(archive), str(mod)], check=True, capture_output=True)
        return archive

    def test_a_7z_download_is_taken_in_and_the_record_names_it(self) -> None:
        with resolved_temp_dir() as root:
            archive, repo = self._packed(root), root / "repo"
            before = archive.read_bytes()
            result = intake_archive(archive, repo, strip_junk=True)
            working = Path(str(result["working"]))
            self.assertEqual((working / "data/config/ünï.txt").read_text(encoding="utf-8"), "x")
            self.assertFalse((working / "data/config/desktop.ini").exists())
            self.assertEqual((result["raw_archive"], result["stripped_members"]), ("Mod 1.0.7z", ["Mod-1.0/data/config/desktop.ini"]))
            self.assertEqual(result["raw_archive_sha256"], archive_unpack_sha(archive))
            self.assertEqual(archive.read_bytes(), before)
            made = repo / "In operation/_raw-zips/Mod 1.0.zip"
            self.assertEqual(as_zip(archive, repo), made)  # the same archive again: the same ZIP, kept
            with zipfile.ZipFile(made, "a") as changed:
                changed.writestr("more.txt", "x")
            with self.assertRaisesRegex(ValueError, "already exists with different content"):
                as_zip(archive, repo)
            self.assertEqual([p.name for p in made.parent.iterdir() if p.name.startswith(".")], [])

    def test_an_encrypted_or_damaged_archive_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(ValueError, "7-Zip could not read it"):
                as_zip(self._packed(root, "-psecret"), root / "repo")
            (root / "bad.rar").write_bytes(b"Rar!\x1a\x07\x00 not really")
            with self.assertRaisesRegex(ValueError, "bad.rar: "):
                as_zip(root / "bad.rar", root / "repo")


def archive_unpack_sha(path: Path) -> str:
    from bridgeforge.archive_intake import _sha256

    return _sha256(path)


if __name__ == "__main__":
    unittest.main()

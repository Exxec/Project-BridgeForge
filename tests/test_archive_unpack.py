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


def _entry(path: str, size: object = 1, **more: str) -> dict[str, str]:
    return {"Path": path, "Size": str(size), **more}


class ListingTests(unittest.TestCase):
    def test_a_listing_is_read(self) -> None:
        about, entries = _listed(LISTING)
        self.assertEqual((about["Type"], [(e["Path"], e["Size"]) for e in entries]), ("7z", [("Mod/mod_info.json", "12"), ("Mod/data", "0")]))
        self.assertEqual(_check_listing(about, entries), {"Mod/mod_info.json": 12})

    def test_a_hostile_listing_is_refused(self) -> None:
        info = _entry("M/mod_info.json")
        for entries, reason in (
                ([], "lists no files"), ([_entry("..\\up.txt")], "leave the folder"), ([_entry("C:\\x")], "leave the folder"), ([_entry("M/CON.txt")], "Windows cannot hold"),
                ([_entry("a", 10 ** 10)], "over the limit"), ([_entry(f"f{n}", 0) for n in range(20_001)], "over the limit"), ([_entry("a", "")], "no size is given"),
                ([info, _entry("M/A.txt"), _entry("M/a.txt")], "two entries with one name"), ([info, _entry("M/data"), _entry("m/Data/x")], "two entries with one name"),
                ([info, _entry("M/j", 0, Attributes="DL")], "holds links"), ([info, _entry("M/j", Attributes="A lrwxrwxrwx")], "holds links"),
                ([info, _entry("M/j", **{"Hard Link": "M/x"})], "holds links"), ([_entry("inner.zip")], "no mod_info.json in it; it holds inner.zip")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                _check_listing({}, entries)
        for about in ({"Multivolume": "+"}, {"Volumes": "2"}):
            with self.assertRaisesRegex(ValueError, "one volume of several"):
                _check_listing(about, [info])
        self.assertEqual(_check_listing({"Volumes": "1"}, [info, _entry("M/readonly", Attributes="R_ -r--r--r--"), _entry("M", 0, Attributes="D")]), {"M/mod_info.json": 1, "M/readonly": 1})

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
            made = repo / f"In operation/_raw-zips/Mod 1.0-{archive_unpack_sha(archive)[:8]}.zip"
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
            (root / "zipped.rar").write_bytes(b"PK\x03\x04" + bytes(40))
            with self.assertRaisesRegex(ValueError, "first bytes are not those"):
                as_zip(root / "zipped.rar", root / "repo")

    def test_what_7_zip_wrote_must_be_what_it_listed_and_the_archive_must_not_change(self) -> None:
        with resolved_temp_dir() as root:
            archive, real = self._packed(root), archive_unpack._run

            def writes_more(command: list[str]) -> str:
                out = real(command)
                if command[1] == "x":
                    (Path(next(part[2:] for part in command if part.startswith("-o"))) / "Mod-1.0/extra.txt").write_text("x", encoding="utf-8")
                return out

            def changes(command: list[str]) -> str:
                out = real(command)
                if command[1] == "x":
                    archive.write_bytes(archive.read_bytes() + b"more")
                return out

            for fake, reason in ((writes_more, "did not write what it had listed: Mod-1.0/extra.txt"), (changes, "changed while it was read")):
                with mock.patch.object(archive_unpack, "_run", fake), self.assertRaisesRegex(ValueError, reason):
                    as_zip(archive, root / "repo")
            self.assertEqual(list((root / "repo/In operation/_raw-zips").iterdir()), [])


def archive_unpack_sha(path: Path) -> str:
    from bridgeforge.archive_intake import _sha256

    return _sha256(path)


if __name__ == "__main__":
    unittest.main()

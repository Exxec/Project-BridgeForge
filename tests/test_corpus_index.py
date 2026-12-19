from __future__ import annotations

import io
import os
import sqlite3
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.corpus.corpus_index import CorpusIndexError, build_index, search_index
from tests.support import resolved_temp_dir


def _trigram_available() -> bool:
    try:
        sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='trigram')")
    except sqlite3.OperationalError:
        return False
    return True


def _write(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(data, bytes) else lambda d: path.write_text(d, encoding="utf-8"))(data)
    return path


def _archive(root: Path) -> Path:
    downloads = root / "Downloads"
    # The 2026-09-20 false negative: the id sat in Ship and Weapon Pack's hull_mods.csv.
    _write(downloads / "Ship and Weapon Pack" / "data" / "hullmods" / "hull_mods.csv",
           "name,id,tags\nShield Bypass,shieldbypass,special\n")
    with zipfile.ZipFile(_write(downloads / "Rebal.zip", b""), "w") as archive:
        archive.writestr("Rebal/data/weapons/lightmg.wpn", '{"id":"lightmg","type":"BALLISTIC"}')
        archive.writestr("Rebal/graphics/lightmg.png", b"\x89PNG\x00\x00")
        archive.writestr("Rebal/nested.zip", b"PK")
    _write(downloads / "Old.7z", b"7z\xbc\xaf")
    _write(downloads / "big.csv", "id\n" + "x" * 200 + "\n")
    _write(downloads / "blob.json", b"\x00\x01binary")
    _write(downloads / "cp1252.csv", "id,name\nq,caf\xe9\n".encode("cp1252"))
    return downloads


@unittest.skipUnless(_trigram_available(), "this Python's SQLite has no FTS5 trigram tokenizer")
class CorpusIndexTests(unittest.TestCase):
    def test_finds_content_inside_folders_and_zips_case_insensitively(self):
        with resolved_temp_dir() as root:
            downloads, db = _archive(root), root / "state" / "index.sqlite"
            build_index(downloads, db, max_bytes=100)
            bypass = search_index(db, "SHIELDBYPASS")
            weapon = search_index(db, "BALLISTIC")
            accent = search_index(db, "café")
        self.assertEqual([h["location"] for h in bypass["content_hits"]], ["Ship and Weapon Pack/data/hullmods/hull_mods.csv"])
        self.assertEqual(bypass["content_hits"][0]["lines"], ["2: Shield Bypass,shieldbypass,special"])
        self.assertEqual([h["location"] for h in weapon["content_hits"]], ["Rebal.zip!Rebal/data/weapons/lightmg.wpn"])
        self.assertEqual([h["location"] for h in accent["content_hits"]], ["cp1252.csv"])

    def test_every_unsearched_file_is_reported(self):
        from unittest.mock import patch

        with resolved_temp_dir() as root, patch.dict("sys.modules", {"py7zr": None}):  # as without the optional reader
            downloads, db = _archive(root), root / "index.sqlite"
            result = build_index(downloads, db, max_bytes=100)
            names = search_index(db, "lightmg.png", names_only=True)
        self.assertEqual(result["not_searched"], {
            ".7z archives are not read (pip install bridgeforge[archives] to read them)": 1, "archive inside an archive": 1,
            "binary content": 1, "larger than 100 bytes": 1})
        self.assertEqual(names["name_hits"], ["Rebal.zip!Rebal/graphics/lightmg.png"])

    def test_rebuild_reads_only_changes_and_forgets_deleted_files(self):
        with resolved_temp_dir() as root:
            downloads, db = _archive(root), root / "index.sqlite"
            first = build_index(downloads, db)
            again = build_index(downloads, db)
            csv = downloads / "Ship and Weapon Pack" / "data" / "hullmods" / "hull_mods.csv"
            csv.write_text("name,id\nPhase Lance,phaselance\n", encoding="utf-8")
            os.utime(csv, ns=(1, 1))
            (downloads / "blob.json").unlink()
            third = build_index(downloads, db)
            gone = search_index(db, "shieldbypass")
            new = search_index(db, "phaselance")
        self.assertEqual((first["reindexed"], again["reindexed"], again["unchanged"]), (6, 0, 6))
        self.assertEqual((third["reindexed"], third["forgotten"]), (1, 1))
        self.assertEqual(gone["content_hits"], [])
        self.assertEqual(len(new["content_hits"]), 1)
        self.assertNotIn("binary content", new["not_searched"])

    def test_interrupted_build_keeps_what_it_indexed(self):
        class Stop(Exception):
            pass

        def stop_after_three(done, total, source, status, seconds):
            if done == 3:
                raise Stop

        with resolved_temp_dir() as root:
            downloads, db = _archive(root), root / "index.sqlite"
            with self.assertRaises(Stop):
                build_index(downloads, db, progress=stop_after_three)
            seen = []
            resumed = build_index(downloads, db, progress=lambda *a: seen.append(a[3]))
            hit = search_index(db, "shieldbypass")
        self.assertEqual((resumed["unchanged"], resumed["reindexed"]), (3, 3))  # the first 3 were committed
        self.assertEqual(seen.count("unchanged"), 3)
        self.assertEqual(len(hit["content_hits"]), 1)

    def test_cli_build_prints_progress(self):
        with resolved_temp_dir() as root:
            downloads, db = _archive(root), root / "index.sqlite"
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(main(["corpus-index", "build", str(downloads), "--db", str(db), "--max-unread-share", "1"]), 0)
                self.assertEqual(main(["corpus-index", "build", str(downloads), "--db", str(db), "--max-unread-share", "1"]), 0)
        self.assertIn("[1/6] indexed ", err.getvalue())
        self.assertIn("[6/6] ... unchanged files skipped", err.getvalue())

    def test_an_index_from_the_old_schema_is_refused_not_slowly_updated(self):
        # 2026-09-27: schema 1 deleted by an unindexed column, a full scan per file; schema 2 maps rows to sources.
        with resolved_temp_dir() as root:
            downloads, db = _archive(root), root / "index.sqlite"
            build_index(downloads, db)
            connection = sqlite3.connect(str(db))
            with connection:
                connection.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
            connection.close()
            with self.assertRaises(CorpusIndexError):
                build_index(downloads, db)

    def test_guards(self):
        with resolved_temp_dir() as root:
            downloads = _archive(root)
            with self.assertRaises(CorpusIndexError):
                build_index(downloads, downloads / "index.sqlite")  # inside the archive
            build_index(downloads, root / "index.sqlite")
            other = root / "Other"
            other.mkdir()
            with self.assertRaises(CorpusIndexError):
                build_index(other, root / "index.sqlite")  # one index per root
            with self.assertRaises(CorpusIndexError):
                search_index(root / "index.sqlite", "ab")
            with self.assertRaises(CorpusIndexError):
                search_index(root / "missing.sqlite", "abc")

    def test_cli_prints_hits_and_coverage(self):
        from unittest.mock import patch

        with resolved_temp_dir() as root, patch.dict("sys.modules", {"py7zr": None}):
            downloads, db = _archive(root), root / "index.sqlite"
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["corpus-index", "build", str(downloads), "--db", str(db), "--max-bytes", "100",
                                       "--max-unread-share", "1"]), 0)
                self.assertEqual(main(["corpus-index", "search", "shieldbypass", "--db", str(db)]), 0)
                self.assertEqual(main(["corpus-index", "search", "nowhere_to_be_found", "--db", str(db)]), 1)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["corpus-index", "search", "ab", "--db", str(db)]), 2)
        text = out.getvalue()
        self.assertIn("Ship and Weapon Pack/data/hullmods/hull_mods.csv (1 matching line(s))", text)
        self.assertIn("No hits for 'nowhere_to_be_found'.", text)
        self.assertIn("NOT searched: 1 .7z archives are not read (pip install bridgeforge[archives] to read them)", text)


def _py7zr_available() -> bool:
    try:
        import py7zr  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(_trigram_available() and _py7zr_available(), "needs FTS5 trigram and the optional py7zr reader")
class SevenZipTests(unittest.TestCase):
    def test_7z_members_are_indexed_like_zip_members(self):
        import py7zr

        with resolved_temp_dir() as root:
            downloads = root / "Downloads"
            downloads.mkdir()
            with py7zr.SevenZipFile(downloads / "Old Mod.7z", "w") as archive:
                archive.writestr("name,id\nShield Bypass,shieldbypass\n", "Old Mod/data/hullmods/hull_mods.csv")
                archive.writestr(b"\x89PNG", "Old Mod/graphics/x.png")
                archive.writestr("x" * 500, "Old Mod/data/big.json")
                archive.writestr(b"PK", "Old Mod/inner.zip")
            _write(downloads / "broken.7z", b"7z\xbc\xaf\x27\x1c garbage")
            db = root / "index.sqlite"
            result = build_index(downloads, db, max_bytes=100)
            hits = search_index(db, "shieldbypass")
            names = search_index(db, "x.png", names_only=True)
        self.assertEqual([h["location"] for h in hits["content_hits"]], ["Old Mod.7z!Old Mod/data/hullmods/hull_mods.csv"])
        self.assertEqual(names["name_hits"], ["Old Mod.7z!Old Mod/graphics/x.png"])
        self.assertEqual(result["not_searched"]["archive inside an archive"], 1)
        self.assertEqual(result["not_searched"]["larger than 100 bytes"], 1)
        self.assertEqual(sum(count for reason, count in result["not_searched"].items() if reason.startswith("unreadable")), 1)

    def test_unsafe_member_paths_are_refused(self):
        from bridgeforge.corpus.corpus_index import _safe_member

        self.assertTrue(_safe_member("Mod/data/x.csv"))
        for bad in ("../evil.csv", "/abs/x.csv", "Mod/../../x.csv", "C:/x.csv", "\\server\\x.csv"):
            self.assertFalse(_safe_member(bad), bad)


if __name__ == "__main__":
    unittest.main()

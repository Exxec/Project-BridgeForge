"""`bridgeforge supersession` (2026-09-27): queued mods whose author has a newer release elsewhere."""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import supersession
from bridgeforge.cli import main
from bridgeforge.supersession import CHECKPOINT_FILE, RESULT_FILE, find_superseded, version_key
from tests.support import resolved_temp_dir


def _mod(folder: Path, mod_id: str, version: str, game: str, name: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mod_info.json").write_text(json.dumps({"id": mod_id, "name": name or mod_id, "version": version, "gameVersion": game}), encoding="utf-8")


def _workspace(queue: Path, name: str, mod_id: str, original_version: str) -> None:
    _mod(queue / name / "original" / name, mod_id, original_version, "0.95.1a-RC6", name)
    _mod(queue / name / "working", mod_id, original_version + "+bf.1", "0.98a-RC8", name)


class SupersessionTests(unittest.TestCase):
    def test_version_key_drops_bridgeforge_suffix_and_letters(self) -> None:
        self.assertEqual(version_key("V18+bf.4"), (18,))
        self.assertEqual(version_key("1.8.2a"), (1, 8, 2))

    def test_verdicts_and_resumable_run(self) -> None:
        with resolved_temp_dir() as root:
            queue, ref = root / "queue", root / "mods"
            _workspace(queue, "Kazeron", "kaz", "1.2")
            _workspace(queue, "Same", "same", "2.5")
            _workspace(queue, "OldGame", "old", "1.0")
            _workspace(queue, "Older", "older", "3.0")
            _workspace(queue, "Numbered", "numbered", "3.0")
            _workspace(queue, "Alone", "alone", "1.0")
            _mod(ref / "Kazeron Navarchy-1.8.0", "kaz", "1.8.0", "0.98a")
            _mod(ref / "Same-2.5", "same", "2.5", "0.98a-RC8")
            _mod(ref / "download" / "OldGame-2.0", "old", "2.0", "0.97a")  # nested one folder down
            _mod(ref / "Older-2.0", "older", "2.0", "0.9.1a")
            _mod(ref / "Numbered-2.0", "numbered", "2.0", "0.98a")  # a lower number for a newer game: 106.3 B1
            _mod(ref / "Deployed", "alone", "1.0+bf.1", "0.98a-RC8")  # our own revival deployed: ignored
            (queue / CHECKPOINT_FILE).write_text(json.dumps({"stale": True}) + "\n", encoding="utf-8")
            result = find_superseded(queue, [ref], quiet=True)
            written = json.loads((queue / RESULT_FILE).read_text(encoding="utf-8"))
            checkpoint_left = (queue / CHECKPOINT_FILE).exists()
        verdicts = {m["workspace"]: m["verdict"] for m in result["mods"]}
        self.assertEqual(verdicts, {"Kazeron": "SUPERSEDED", "Same": "SAME_RELEASE", "OldGame": "NEWER_ELSEWHERE",
                                    "Older": "NOT_SUPERSEDED", "Numbered": "UNCLEAR", "Alone": "NO_MATCH"})
        self.assertEqual(result["coverage"]["read"], 6)
        self.assertEqual(result["not_read"], [])
        self.assertNotIn("coverage", next(m for m in result["mods"] if m["workspace"] == "Older"))
        self.assertEqual(written["counts"]["SUPERSEDED"], 1)
        self.assertFalse(checkpoint_left)

    def test_corpus_index_mods_count_and_our_revival_builds_do_not(self) -> None:
        # ROADMAP P15 31.11: the Downloads archive (a corpus-index database) as a reference.
        with resolved_temp_dir() as root:
            queue, downloads = root / "queue", root / "Downloads"
            _workspace(queue, "Pack", "pack", "1.0")
            _workspace(queue, "Void", "void", "0.2.2")
            _mod(downloads / "Modpack" / "mods" / "Pack", "pack", "2.0", "0.98")
            with zipfile.ZipFile(downloads / "Void-revival.zip", "w") as archive:
                archive.writestr("Void/mod_info.json", json.dumps({"id": "void", "version": "0.2.2-0.98a-revival-r13", "gameVersion": "0.98a"}))
            db = root / "index.sqlite"
            connection = sqlite3.connect(db)
            with connection:
                connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
                connection.execute("CREATE TABLE files (location TEXT PRIMARY KEY, source TEXT, size INTEGER)")
                connection.execute("INSERT INTO meta VALUES ('root', ?)", (str(downloads),))
                connection.execute("INSERT INTO files VALUES (?, ?, 1)", ("Modpack/mods/Pack/mod_info.json", "Modpack/mods/Pack/mod_info.json"))
                connection.execute("INSERT INTO files VALUES (?, ?, 1)", ("Void-revival.zip!Void/mod_info.json", "Void-revival.zip"))
            connection.close()
            result = find_superseded(queue, [], quiet=True, corpus_index=db)
        verdicts = {m["workspace"]: m["verdict"] for m in result["mods"]}
        self.assertEqual(verdicts, {"Pack": "SUPERSEDED", "Void": "NO_MATCH"})


class NameMatchTests(unittest.TestCase):
    def test_a_098_release_under_a_new_id_supersedes_by_name(self) -> None:
        # Dassault-Mikoyan Engineering (2026-10-01): istl_dam 1.18a queued, istl_dassaultmikoyan 1.9f on 0.98a installed.
        from bridgeforge.supersession import judge
        with resolved_temp_dir() as root:
            ws = root / "DME"
            (ws / "working").mkdir(parents=True)
            (ws / "working" / "mod_info.json").write_text('{"id":"istl_dam","name":"Dassault-Mikoyan Engineering","version":"1.18a","gameVersion":"0.9.1a"}', encoding="utf-8")
            index = {"istl_dassaultmikoyan": [{"path": str(root / "mods" / "DME"), "name": "Dassault-Mikoyan Engineering dev",
                                               "version": "1.9fHijacked", "game_version": "0.98a-RC5"}]}
            record = judge(ws, index)
        self.assertEqual((record["verdict"], record["matched_by"]), ("SUPERSEDED", "name"))


def _ships(folder: Path, ids: list[str]) -> None:
    (folder / "data" / "hulls").mkdir(parents=True, exist_ok=True)
    (folder / "data" / "hulls" / "ship_data.csv").write_text("name,id\n" + "".join(f"S,{i}\n" for i in ids), encoding="utf-8")


class ContentOverlapTests(unittest.TestCase):
    # ROADMAP 34.10 (2026-10-04): SEEKER 0.2 shares 5 of 37 ships with SEEKER 0.6.6 and was closed as superseded.
    def test_a_newer_copy_with_little_of_our_content_is_newer_different(self) -> None:
        with resolved_temp_dir() as root:
            queue, ref = root / "q", root / "ref"
            _workspace(queue, "Seeker", "seeker", "0.2")
            _ships(queue / "Seeker" / "original" / "Seeker", [f"art_{n}" for n in range(10)])
            _mod(ref / "Seeker066", "seeker", "0.6.6", "0.98a-RC8")
            _ships(ref / "Seeker066", ["art_0", "art_1", "new_a", "new_b"])
            _workspace(queue, "Kept", "kept", "1.0")
            _ships(queue / "Kept" / "original" / "Kept", ["k_a", "k_b"])
            _mod(ref / "Kept2", "kept", "2.0", "0.98a-RC8")
            _ships(ref / "Kept2", ["k_a", "k_b", "k_c"])
            result = find_superseded(queue, [ref], quiet=True)
        by = {r["workspace"]: r for r in result["mods"]}
        self.assertEqual(by["Seeker"]["verdict"], "NEWER_DIFFERENT")
        self.assertEqual(by["Seeker"]["content_overlap"], {"ours": 10, "shared": 2, "share": 0.2})
        self.assertEqual(by["Kept"]["verdict"], "SUPERSEDED")


class OrderTests(unittest.TestCase):
    """106.3 B1: every version pair here was in the stored SUPERSESSION.json of 2026-10-04."""

    def verdict(self, ours: str, ours_game: str, *theirs: tuple[str, str]) -> dict:
        from bridgeforge.supersession import judge
        with resolved_temp_dir() as root:
            _mod(root / "W" / "original" / "W", "m", ours, ours_game)
            _mod(root / "W" / "working", "m", ours + "+bf.1", "0.98.5a-RC10")
            index = {"m": [{"path": str(root / f"r{n}"), "name": "m", "version": v, "game_version": g} for n, (v, g) in enumerate(theirs)]}
            return judge(root / "W", index)

    def test_a_disagreement_asks_a_person_and_names_both(self) -> None:
        record = self.verdict("1.66", "0.95.1a-RC6", ("1.6.6rc3", "0.98a"))
        self.assertEqual(record["verdict"], "UNCLEAR")
        self.assertIn("ours is 1.66 for game 0.95.1a-RC6, theirs 1.6.6rc3 for 0.98a; a person decides", record["note"])

    def test_padding_and_letters(self) -> None:
        self.assertEqual(self.verdict("1", "0.9.1a", ("1.0", "0.98"))["verdict"], "SAME_RELEASE")
        self.assertEqual(self.verdict("6.9", "0.95a", ("6.9a", "0.98a"))["verdict"], "SUPERSEDED")
        self.assertEqual(self.verdict("1.07", "0.95.1a", ("1.3.4", "0.98a"))["verdict"], "SUPERSEDED")

    def test_a_clear_0_98_copy_decides_before_an_unclear_one(self) -> None:
        record = self.verdict("2.0", "0.95a", ("1.0", "0.98a"), ("3.0", "0.98a"))
        self.assertEqual((record["verdict"], record["reference"]["version"]), ("SUPERSEDED", "3.0"))

    def test_a_retargeted_working_copy_alone_does_not_lend_its_game_version(self) -> None:
        from bridgeforge.supersession import judge
        with resolved_temp_dir() as root:
            _mod(root / "W" / "working", "m", "1.0+bf.1", "0.98.5a-RC10")
            index = {"m": [{"path": "x", "name": "m", "version": "2.0", "game_version": "0.98a"}]}
            self.assertEqual(judge(root / "W", index)["verdict"], "SUPERSEDED")

    def test_an_unclear_order_says_how_much_content_is_shared(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "Scy", "scy", "1.66")
            _ships(root / "q" / "Scy" / "original" / "Scy", ["a", "b"])
            _mod(root / "ref" / "Scy", "scy", "1.6.6rc3", "0.98a")
            _ships(root / "ref" / "Scy", ["a", "b", "c"])
            (record,) = find_superseded(root / "q", [root / "ref"], quiet=True)["mods"]
        self.assertEqual((record["verdict"], record["content_overlap"]["share"]), ("UNCLEAR", 1.0))
        self.assertIn("keeps 2 of our 2", record["note"])


class NotComparedTests(unittest.TestCase):
    """Review 6R 1: SEEKER 0.6.6 in an archive read plain SUPERSEDED, for its content was never looked at."""

    def judged(self, root: Path, theirs: list[str] | None, corrupt: bool = False, inner: str = "S/") -> tuple[dict, str]:
        queue, downloads = root / "q", root / "dl"
        _workspace(queue, "Seeker", "seeker", "0.2")
        _ships(queue / "Seeker" / "original" / "Seeker", [f"art_{n}" for n in range(10)])
        downloads.mkdir()
        with zipfile.ZipFile(downloads / "s!1.zip", "w") as archive:
            archive.writestr(inner + "mod_info.json", json.dumps({"id": "seeker", "version": "0.6.6", "gameVersion": "0.98a"}))
            if theirs is not None:
                archive.writestr(inner + "data/hulls/ship_data.csv", "name,id\n" + "".join(f"S,{i}\n" for i in theirs))
        if corrupt:
            path = downloads / "s!1.zip"
            path.write_bytes(path.read_bytes().replace(b"name,id\n", b"NAME,id\n"))  # its CRC no longer fits
        _index(root / "i.sqlite", downloads, [("s!1.zip!S/mod_info.json", "s!1.zip")], [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["supersession", str(queue), "--corpus-index", str(root / "i.sqlite"), "--quiet"])
        (record,) = json.loads((queue / RESULT_FILE).read_text(encoding="utf-8"))["mods"]
        return record, out.getvalue()

    def test_a_copy_in_an_archive_is_compared(self) -> None:
        for theirs, inner, verdict in ((["art_0", "new"], "S/", "NEWER_DIFFERENT"), ([f"art_{n}" for n in range(9)], "S/", "SUPERSEDED"),
                                       ([f"art_{n}" for n in range(9)], "", "SUPERSEDED"), (None, "S/", "NEWER_DIFFERENT")):
            with self.subTest(theirs=theirs, inner=inner), resolved_temp_dir() as root:
                self.assertEqual(self.judged(root, theirs, inner=inner)[0]["verdict"], verdict)

    def test_content_that_cannot_be_read_asks_a_person(self) -> None:
        with resolved_temp_dir() as root:
            record, out = self.judged(root, ["art_0"], corrupt=True)
        self.assertEqual(record["verdict"], "NEWER_NOT_COMPARED")
        self.assertIn("content not compared", out)
        self.assertIn("a person decides", out)

    def test_a_mod_without_content_says_so_beside_the_verdict(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "Util", "util", "1.0")
            _mod(root / "ref" / "Util", "util", "2.0", "0.98a")
            (record,) = find_superseded(root / "q", [root / "ref"], quiet=True)["mods"]
        self.assertEqual((record["verdict"], record["note"]), ("SUPERSEDED", "content not compared (ours lists no ships, weapons or hull mods)"))


class OursTests(unittest.TestCase):
    def test_an_id_with_a_blank_matches(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "M", "foo ", "1.0")
            _mod(root / "ref" / "M", "foo ", "2.0", "0.98a", "Another Name")
            (record,) = find_superseded(root / "q", [root / "ref"], quiet=True)["mods"]
        self.assertEqual(record["verdict"], "SUPERSEDED")

    def test_our_own_unreadable_mod_info_is_not_no_match(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "M", "m", "1.0")
            for path in (root / "q").rglob("mod_info.json"):
                path.write_text("{{{ broken", encoding="utf-8")
            (root / "ref").mkdir()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                main(["supersession", str(root / "q"), "--against", str(root / "ref"), "--quiet"])
        self.assertIn("OURS_NOT_READ    M: our mod_info.json is unreadable", out.getvalue())

    def test_a_folder_that_cannot_be_opened_does_not_end_the_run(self) -> None:
        real = supersession._inputs_digest

        def locked(workspace: Path) -> str:
            if workspace.name == "A":
                raise PermissionError(5, "Access is denied", str(workspace / "original"))
            return real(workspace)

        with resolved_temp_dir() as root:
            _workspace(root / "q", "A", "a", "1.0")
            _workspace(root / "q", "B", "b", "1.0")
            _mod(root / "ref" / "B", "b", "2.0", "0.98a")
            with mock.patch.object(supersession, "_inputs_digest", locked):
                first, second = find_superseded(root / "q", [root / "ref"], quiet=True)["mods"]
        self.assertEqual((first["verdict"], second["verdict"]), ("OURS_NOT_READ", "SUPERSEDED"))
        self.assertIn("Access is denied", first["note"])

    def test_the_result_before_this_one_is_kept(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "B", "b", "1.0")
            _mod(root / "ref" / "B", "b", "2.0", "0.98a")
            (root / "empty").mkdir()
            find_superseded(root / "q", [root / "ref"], quiet=True)
            find_superseded(root / "q", [root / "empty"], quiet=True)
            kept = json.loads((root / "q" / supersession.PREVIOUS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(kept["counts"], {"SUPERSEDED": 1})


def _index(db: Path, root: Path, files: list[tuple[str, str]], skipped: list[tuple[str, str, str]]) -> None:
    connection = sqlite3.connect(db)
    with connection:
        connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute("CREATE TABLE files (location TEXT PRIMARY KEY, source TEXT, size INTEGER)")
        connection.execute("CREATE TABLE skipped (location TEXT PRIMARY KEY, source TEXT, reason TEXT)")
        connection.execute("INSERT INTO meta VALUES ('root', ?)", (str(root),))
        connection.executemany("INSERT INTO files VALUES (?, ?, 1)", files)
        connection.executemany("INSERT INTO skipped VALUES (?, ?, ?)", skipped)
    connection.close()


class CoverageTests(unittest.TestCase):
    """106.3 B2: a .7z holding the newer release was passed over and the verdict said NO_MATCH, with no word about it."""

    def run_index(self, root: Path, seven_zip: str | None) -> dict:
        queue, downloads = root / "q", root / "dl"
        _workspace(queue, "Sev", "sev", "1.0")
        downloads.mkdir()
        (downloads / "sev.7z").write_bytes(b"7z")
        with zipfile.ZipFile(downloads / "outer.zip", "w") as archive:
            archive.writestr("inner.zip", b"PK")
        _index(root / "i.sqlite", downloads, [], [("sev.7z", "sev.7z", ".7z archives are not read"), ("outer.zip!inner.zip", "outer.zip", "archive inside an archive"),
                                                  ("outer.zip!m.jar", "outer.zip", "archive inside an archive"), ("old.tar", "old.tar", ".tar archives are not read")])
        listing = b"----------\nPath = Sev/mod_info.json\nSize = 30\nFolder = -\n\n"
        info = b'{"id": "sev", "version": "3.0", "gameVersion": "0.98a"}'
        with mock.patch.dict("sys.modules", {"py7zr": None}), mock.patch("bridgeforge.corpus.corpus_releases.find_seven_zip", return_value=seven_zip), \
                mock.patch("bridgeforge.corpus.corpus_releases._seven_zip_run", side_effect=lambda exe, args: listing if args[0] == "l" else info):
            return find_superseded(queue, [], quiet=True, corpus_index=root / "i.sqlite")

    def test_a_7z_the_index_could_not_read_is_opened(self) -> None:
        with resolved_temp_dir() as root:
            result = self.run_index(root, "7z.exe")
        (record,) = result["mods"]
        self.assertEqual((record["verdict"], record["reference"]["version"]), ("SUPERSEDED", "3.0"))
        self.assertNotIn("coverage", record)  # a found newer release needs no word about the rest

    def test_what_nobody_read_is_counted_named_and_said_with_the_verdict(self) -> None:
        with resolved_temp_dir() as root:
            result = self.run_index(root, None)
            stored = json.loads((root / "q" / RESULT_FILE).read_text(encoding="utf-8"))
        (record,) = result["mods"]
        self.assertEqual(record["verdict"], "NO_MATCH")
        self.assertIn("partial: 3 reference item(s) not read", record["coverage"])
        self.assertEqual(sorted(Path(item["path"]).name for item in stored["not_read"]), ["old.tar", "outer.zip", "sev.7z"])
        self.assertEqual((stored["coverage"]["read"], stored["coverage"]["unread"]), (0, 3))

    def test_a_reference_folder_names_what_it_did_not_open(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "M", "m", "1.0")
            (root / "ref" / "deep" / "a" / "b").mkdir(parents=True)
            (root / "ref" / "M.zip").write_bytes(b"PK")
            _mod(root / "ref" / "Broken", "x", "1", "0.98a")
            (root / "ref" / "Broken" / "mod_info.json").write_text("nothing", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["supersession", str(root / "q"), "--against", str(root / "ref"), "--quiet"])
                accepted = main(["supersession", str(root / "q"), "--against", str(root / "ref"), "--quiet", "--max-unread-share", "1"])
        self.assertEqual((code, accepted), (3, 0))
        self.assertIn("coverage: read 0 of 3; skipped 3", err.getvalue())
        for name in ("deep", "M.zip", "Broken"):
            self.assertRegex(out.getvalue(), rf"not read: .*{name}")
        self.assertIn("over partial coverage", out.getvalue())

    def test_a_file_gone_since_the_index_was_built_is_named_as_such(self) -> None:
        # The owner's index of 2026-09-27 names 1,215 files that were since moved out of Downloads (read 2026-12-29).
        with resolved_temp_dir() as root:
            _workspace(root / "q", "M", "m", "1.0")
            _index(root / "i.sqlite", root, [("M/mod_info.json", "M/mod_info.json"), ("m.zip!M/mod_info.json", "m.zip")], [])
            result = find_superseded(root / "q", [], quiet=True, corpus_index=root / "i.sqlite")
        self.assertEqual(result["coverage"]["could_not_read"], {"no longer where the corpus index saw it": 2})
        self.assertIn("coverage", result["mods"][0])

    def test_a_reference_that_is_not_there_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "M", "m", "1.0")
            for option in ("--against", "--corpus-index"):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["supersession", str(root / "q"), option, str(root / "gone")]), 2)
                self.assertIn("gone", err.getvalue())
            self.assertFalse((root / "gone").exists())  # sqlite3.connect used to create an empty database
            self.assertFalse((root / "q" / RESULT_FILE).exists())


class ResumeTests(unittest.TestCase):
    def test_archives_read_before_an_interruption_are_not_read_again(self) -> None:
        with resolved_temp_dir() as root:
            queue, downloads = root / "q", root / "dl"
            _workspace(queue, "M", "a", "1.0")
            downloads.mkdir()
            for name in ("a", "b"):
                with zipfile.ZipFile(downloads / f"{name}.zip", "w") as archive:
                    archive.writestr("M/mod_info.json", json.dumps({"id": name, "version": "2.0", "gameVersion": "0.98a"}))
            (downloads / "c.zip").write_bytes(b"broken")
            _index(root / "i.sqlite", downloads, [(f"{n}.zip!M/mod_info.json", f"{n}.zip") for n in "abc"], [])

            def read(stop: bool) -> list[str]:
                with mock.patch.object(supersession, "scan_archive", wraps=supersession.scan_archive) as scan, \
                        mock.patch.object(supersession, "judge", side_effect=KeyboardInterrupt if stop else supersession.judge):
                    with contextlib.suppress(KeyboardInterrupt):
                        find_superseded(queue, [], quiet=True, corpus_index=root / "i.sqlite")
                return [call.args[0].name for call in scan.call_args_list]

            self.assertEqual(read(stop=True), ["a.zip", "b.zip", "c.zip"])
            (downloads / "b.zip").write_bytes((downloads / "b.zip").read_bytes() + b" ")  # changed since
            self.assertEqual(read(stop=False), ["b.zip", "c.zip"])  # and what could not be read is tried again
            self.assertEqual([p.name for p in queue.iterdir() if "partial" in p.name], [])

    def test_a_changed_workspace_or_reference_is_judged_again(self) -> None:
        # 106.3 B7: the checkpoint named paths only.
        class Stop(Exception):
            pass

        def interrupted(queue: Path, ref: Path) -> None:
            real, calls = supersession.judge, []

            def judge_one(*args):
                if calls:
                    raise Stop
                calls.append(args)
                return real(*args)

            with mock.patch.object(supersession, "judge", judge_one), self.assertRaises(Stop):
                find_superseded(queue, [ref], quiet=True)

        def judged(queue: Path, ref: Path) -> list[str]:
            with mock.patch.object(supersession, "judge", wraps=supersession.judge) as judge:
                find_superseded(queue, [ref], quiet=True)
            return [call.args[0].name for call in judge.call_args_list]

        with resolved_temp_dir() as root:
            queue, ref = root / "q", root / "ref"
            _workspace(queue, "A", "a", "1.0")
            _workspace(queue, "B", "b", "1.0")
            _mod(ref / "A", "a", "1.0", "0.98a")
            interrupted(queue, ref)
            self.assertEqual(judged(queue, ref), ["B"])
            interrupted(queue, ref)
            _mod(queue / "A" / "original" / "A", "a", "0.9", "0.95a")
            self.assertEqual(judged(queue, ref), ["A", "B"])
            interrupted(queue, ref)
            _mod(ref / "A", "a", "2.0", "0.98a")
            self.assertEqual(judged(queue, ref), ["A", "B"])


if __name__ == "__main__":
    unittest.main()

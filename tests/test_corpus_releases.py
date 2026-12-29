from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from bridgeforge.corpus import corpus_releases as cr
from bridgeforge.atlas.atlas_migrations import json_pairs, mine
from bridgeforge.cli import main
from tests.support import resolved_temp_dir

try:
    import py7zr
except ImportError:  # the optional [archives] extra
    py7zr = None


def mod_folder(parent, name, mod_id, version, extra=None, version_file=None):
    folder = parent / name
    folder.mkdir(parents=True)
    info = {"id": mod_id, "name": f"Mod {mod_id}", "version": version, "gameVersion": "0.98a-RC8"}
    info.update(extra or {})
    (folder / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
    if version_file is not None:
        (folder / f"{mod_id}.version").write_text(version_file, encoding="utf-8")
    return folder


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["corpus", "releases", *map(str, argv)])
    return code, out.getvalue(), err.getvalue()


class ParsingTests(unittest.TestCase):
    def test_version_object_form_and_plain_string(self):
        self.assertEqual(cr.version_text({"major": "1", "minor": 2, "patch": "0a"}), "1.2.0a")
        self.assertEqual(cr.version_text({"major": 3, "minor": 0}), "3.0")
        self.assertEqual(cr.version_text(" 0.9.1 "), "0.9.1")
        self.assertEqual(cr.version_text(None), "")

    def test_version_file_links_with_a_lenient_comment(self):
        version_file = '{ # comment\n "masterVersionFile": "https://raw.githubusercontent.com/Someone/Repo/master/x.version",\n "modThreadId": 1234,\n}'
        copy = cr.make_copy(b'{"id": "m", "version": {"major": 1, "minor": 2, "patch": 3}}', version_file.encode(), "src", "folder")
        self.assertEqual((copy.id, copy.version), ("m", "1.2.3"))
        self.assertEqual(copy.forum, "https://fractalsoftworks.com/forum/index.php?topic=1234")
        self.assertEqual(copy.repo, "https://github.com/Someone/Repo")

    def test_thread_zero_and_unknown_host_give_no_links(self):
        copy = cr.make_copy(b'{"id": "m"}', b'{"modThreadId": "0", "masterVersionFile": "https://example.com/a/b/c"}', "s", "folder")
        self.assertEqual((copy.forum, copy.repo), ("", ""))

    def test_other_hosts_and_unreadable_info(self):
        self.assertEqual(cr.repo_link("https://gitlab.com/u/r/-/raw/x"), "https://gitlab.com/u/r")
        self.assertEqual(cr.make_copy(b"not json", None, "s", "folder").id, "")
        self.assertTrue(cr.make_copy(b"[1]", None, "s", "folder").status.startswith("unreadable"))

    def test_natural_version_order(self):
        self.assertEqual(cr.versions_of([cr.Copy(version=v) for v in ("1.10", "1.9", "", "1.9-RC1")]), ["1.9-RC1", "1.9", "1.10", "?"])


class ScanTests(unittest.TestCase):
    def test_groups_by_id_across_folders_and_a_zip_and_finds_multi(self):
        with resolved_temp_dir() as root:
            dl = root / "dl"
            mod_folder(dl / "a", "Alpha", "Alpha", "1.0", version_file='{"modThreadId": 7}')
            mod_folder(dl / "b", "Alpha", "alpha", {"major": 2, "minor": 0, "patch": 0})  # id case differs, version is an object
            mod_folder(dl, "Solo", "solo", "1")
            mod_folder(dl / "c", "Solo", "solo", "1")  # same version twice: still single
            with zipfile.ZipFile(dl / "pack.zip", "w") as archive:
                archive.writestr("Pack/Zeta/mod_info.json", json.dumps({"id": "zeta", "version": "5"}))
                archive.writestr("Pack/Zeta/zeta.version", '{"modThreadId": 99}')
            copies = cr.scan_roots([dl])
            groups = cr.group_by_id(copies)
            self.assertEqual(sorted(groups), ["alpha", "solo", "zeta"])
            self.assertEqual(cr.versions_of(groups["alpha"]), ["1.0", "2.0.0"])
            self.assertEqual(cr.versions_of(groups["solo"]), ["1"])
            self.assertEqual(cr.summary(copies), {"copies": 5, "ids": 3, "multi_version": 1, "single_version": 2, "unread": 0, "order_unclear": 0})
            (zeta,) = groups["zeta"]
            self.assertEqual((zeta.kind, zeta.forum[-2:]), ("zip", "99"))
            self.assertEqual(zeta.folder, "")

    def test_unreadable_archive_is_reported_not_fatal(self):
        with resolved_temp_dir() as root:
            (root / "broken.zip").write_bytes(b"this is not a zip")
            (root / "x.rar").write_bytes(b"Rar!")
            with mock.patch.object(cr, "find_seven_zip", return_value=None):
                copies = cr.scan_roots([root])
            self.assertEqual(cr.summary(copies)["unread"], 2)
            statuses = {c.source.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]: c.status for c in copies}
            self.assertIn("not a readable zip", statuses["broken.zip"])
            self.assertIn("7-Zip", statuses["x.rar"])
            _, md = cr.group_by_id(copies), cr.releases_markdown(copies, {}, frozenset(), [], 0)
            self.assertIn("broken.zip", md)

    def test_unsafe_and_oversized_members_are_skipped(self):
        entries = [("../evil/mod_info.json", 10), ("/abs/mod_info.json", 10), ("big/mod_info.json", cr.MAX_INFO_BYTES + 1),
                   ("ok\\mod_info.json", 10), ("ok/b.version", 5), ("ok/a.version", 5)]
        self.assertEqual(cr.select_members(entries), [("ok/mod_info.json", "ok/a.version")])

    def test_zip_member_over_cap_is_not_read(self):
        with resolved_temp_dir() as root:
            with zipfile.ZipFile(root / "big.zip", "w") as archive:
                archive.writestr("m/mod_info.json", '{"id": "big", "pad": "' + "x" * cr.MAX_INFO_BYTES + '"}')
            (row,) = cr.scan_roots([root])
            self.assertEqual((row.id, cr.summary([row])["unread"]), ("", 1))
            self.assertIn("over the size cap", row.status)

    def test_what_an_archive_holds_and_was_not_read_gets_a_row(self):
        # 106.3 B17: a zip in a zip gave no row and "0 unread".
        with resolved_temp_dir() as root:
            with zipfile.ZipFile(root / "outer.zip", "w") as archive:
                archive.writestr("inner.zip", b"PK")
            with zipfile.ZipFile(root / "pack.zip", "w") as archive:
                archive.writestr("Alpha/mod_info.json", '{"id": "alpha", "version": "1"}')
                archive.writestr("Alpha/jars/alpha.jar", b"PK")  # a mod's own jar is no nested download
                archive.writestr("extra/Beta.tar", b"tar")
            with zipfile.ZipFile(root / "plain.zip", "w") as archive:
                archive.writestr("readme.txt", "x")
            copies = cr.scan_roots([root])
        statuses = {(c.source.replace("\\", "/").rsplit("/", 1)[-1], c.status) for c in copies if not c.id}
        self.assertEqual(statuses, {("outer.zip", "no mod_info.json; 1 archive(s) inside it not opened"),
                                    ("pack.zip", "1 archive(s) inside it not opened"), ("plain.zip", cr.NO_INFO)})
        self.assertEqual(cr.summary(copies)["unread"], 2)  # plain.zip was read whole: it is no mod

    def test_a_run_interrupted_under_another_version_of_the_reader_starts_over(self):
        with resolved_temp_dir() as root:
            (root / "dl").mkdir()
            with zipfile.ZipFile(root / "dl" / "a.zip", "w") as archive:
                archive.writestr("A/mod_info.json", '{"id": "a", "version": "1"}')
            for identity, reads in (("one", 1), ("one", 0), ("two", 1)):
                with mock.patch.object(cr, "scanner_identity", return_value=identity), mock.patch.object(cr, "scan_archive", wraps=cr.scan_archive) as read, \
                        mock.patch.object(cr, "write_outputs", side_effect=ValueError("stopped")):
                    self.assertEqual(run(root / "dl", "--write", root / "out", "--quiet")[0], 2)
                self.assertEqual(read.call_count, reads, identity)

    def test_members_are_read_by_name_whatever_their_case(self):
        with resolved_temp_dir() as root:
            with zipfile.ZipFile(root / "a.zip", "w") as archive:
                archive.writestr("M/Data/Hulls/ship_data.csv", "id")
                archive.writestr("M/big.csv", b"x" * (cr.MAX_INFO_BYTES + 1))
            wanted = "M/data/hulls/ship_data.csv"
            self.assertEqual(cr.read_from_archive(root / "a.zip", [wanted, "M/none.csv"]), {wanted: b"id"})
            with self.assertRaisesRegex(cr.ArchiveNotRead, "size cap"):
                cr.read_from_archive(root / "a.zip", ["M/big.csv"])

    def test_a_corrupt_member_loses_itself_only(self):
        with resolved_temp_dir() as root:
            path = root / "pack.zip"
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("Bad/mod_info.json", '{"id": "bad", "pad": "' + "ab" * 200 + '"}')
                archive.writestr("Good/mod_info.json", '{"id": "good", "version": "1"}')
            data = bytearray(path.read_bytes())
            start = 30 + len("Bad/mod_info.json")
            data[start:start + 8] = b"\xff" * 8  # an invalid deflate block: zlib.error, which ended the whole run
            path.write_bytes(bytes(data))
            copies = cr.scan_roots([root])
        self.assertEqual(sorted(c.id for c in copies), ["", "good"])
        self.assertIn("member could not be read", next(c.status for c in copies if not c.id))

    def test_7z_without_py7zr_is_read_by_7_zip(self):
        listing = b"----------\nPath = Old/mod_info.json\nSize = 30\nFolder = -\n\n"
        with resolved_temp_dir() as root, mock.patch.dict("sys.modules", {"py7zr": None}):
            path = root / "Old.7z"
            path.write_bytes(b"7z")
            with mock.patch.object(cr, "find_seven_zip", return_value="7z.exe"), \
                    mock.patch.object(cr, "_seven_zip_run", side_effect=lambda exe, args: listing if args[0] == "l" else b'{"id": "old", "version": "3"}'):
                (copy,) = cr.scan_archive(path)
            with mock.patch.object(cr, "find_seven_zip", return_value=None):
                (unread,) = cr.scan_archive(path)
        self.assertEqual((copy.id, copy.version, copy.kind), ("old", "3", "7z"))
        self.assertIn(".7z not read", unread.status)

    @unittest.skipIf(py7zr is None, "py7zr (the [archives] extra) is not installed")
    def test_7z_members_are_read_in_memory(self):
        with resolved_temp_dir() as root:
            source = root / "src"
            mod_folder(source, "Seven", "seven", "3", version_file='{"modThreadId": 5}')
            with py7zr.SevenZipFile(root / "s.7z", "w") as archive:
                archive.writeall(source / "Seven", "Seven")
            (copy,) = cr.scan_archive(root / "s.7z")
            self.assertEqual((copy.id, copy.version, copy.kind, copy.forum[-1]), ("seven", "3", "7z", "5"))


class PairOrderTests(unittest.TestCase):
    """106.3 B1 and B18, on made-up copies carrying versions of the stored inventory."""

    def pairs(self, *releases):
        copies = [cr.Copy(id="m", version=v, gameVersion=g, folder=f"F{n}", source=f"F{n}") for n, (v, g) in enumerate(releases)]
        return cr.build_pairs(cr.group_by_id(copies))

    def test_the_game_version_orders_and_a_disagreement_is_no_pair(self):
        pairs, _, unclear = self.pairs(("V7d", "0.7.2a"), ("0.8.2b", "0.98a"), ("0.8.3", "0.98a"))
        self.assertEqual([p["label"] for p in pairs], ["m 0.8.2b -> 0.8.3"])
        self.assertEqual([(u["versions"], u["game_versions"]) for u in unclear], [(["0.8.3", "V7d"], ["0.98a", "0.7.2a"])])
        pairs, _, unclear = self.pairs(("fan club", "0.98a"), ("3", "0.95a"))
        self.assertEqual(([p["label"] for p in pairs], unclear), (["m 3 -> fan club"], []))

    def test_a_release_candidate_and_a_padded_version(self):
        self.assertEqual([p["label"] for p in self.pairs(("1.0", "0.98a"), ("1.0-RC1", "0.98a"))[0]], ["m 1.0-RC1 -> 1.0"])
        self.assertEqual(self.pairs(("1.0", "0.95a"), ("1.0.0", "0.98a"))[0], [])

    def test_the_copy_with_the_oldest_game_stands_for_a_release(self):
        pairs, _, unclear = self.pairs(("1.0", "0.98a"), ("1.0", "0.95a"), ("2.0", "0.96a"))  # the first is a modpack's edited copy
        self.assertEqual(([p["old"] for p in pairs], unclear), (["F1"], []))

        # Also when the copies write the release differently.
        pairs, _, unclear = self.pairs(("1.0", "0.98a"), ("1.0.0", "0.95a"), ("1.1", "0.95.1a"))
        self.assertEqual(([(p["label"], p["old"]) for p in pairs], unclear), ([("m 1.0.0 -> 1.1", "F1")], []))

    def test_the_game_turns_a_pair_round_when_the_words_name_no_order(self):
        (pair,), _, _ = self.pairs(("2.5 Gramada", "0.95.1a"), ("2.5", "0.98a"))
        self.assertEqual((pair["label"], pair["old"], pair["new"]), ("m 2.5 Gramada -> 2.5", "F0", "F1"))

    def test_an_authors_revival_is_paired(self):
        self.assertEqual([p["label"] for p in self.pairs(("1.0", "0.95a"), ("2.0 Revival", "0.98a"))[0]], ["m 1.0 -> 2.0 Revival"])

    def test_our_own_build_is_not_an_authors_release(self):
        self.assertEqual(self.pairs(("1.0", "0.95a"), ("1.0+bf.2", "0.98a")), ([], [], []))

    def test_an_unclear_order_is_written_out(self):
        with resolved_temp_dir() as root:
            mod_folder(root / "dl", "Old", "m", "V7d", {"gameVersion": "0.7.2a"})
            mod_folder(root / "dl", "New", "m", "0.8.2b", {"gameVersion": "0.98a"})
            _, stdout, _ = run(root / "dl", "--write", root / "out", "--quiet", "--repo-root", root)
            data = json.loads((root / "out" / "pairs.json").read_text(encoding="utf-8"))
            markdown = (root / "out" / "RELEASES.md").read_text(encoding="utf-8")
        self.assertIn("1 order unclear", stdout)
        self.assertEqual((data["pairs"], len(data["order_unclear"])), ([], 1))
        self.assertIn("- `m`: 0.8.2b (game 0.98a) / V7d (game 0.7.2a)", markdown)

    def test_a_flat_done_folder_marks_the_mod_as_ours(self):
        with resolved_temp_dir() as root:
            mod_folder(root / "Done", "Flat", "flat", "1")
            mod_folder(root / "Done" / "Nested", "Nested", "nested", "1")
            self.assertEqual(cr.revival_ids(root), {"flat", "nested"})


class OutputTests(unittest.TestCase):
    def fixture(self, root):
        dl = root / "dl"
        mod_folder(dl / "old", "Alpha", "alpha", "1.9")
        mod_folder(dl / "new", "Alpha", "alpha", "1.10")
        mod_folder(dl / "mid", "Alpha", "alpha", "1.9.5")
        mod_folder(dl, "Solo", "solo", "1")
        with zipfile.ZipFile(dl / "pack.zip", "w") as archive:  # archive-only second version of beta
            archive.writestr("Beta/mod_info.json", json.dumps({"id": "beta", "version": "2"}))
        mod_folder(dl / "b", "Beta", "beta", "1")
        repo = root / "repo"
        mod_folder(repo / "In operation" / "Solo", "working", "solo", "1")
        return dl, repo

    def test_write_outputs_and_pairs_are_accepted_by_the_migrations_loader(self):
        with resolved_temp_dir() as root:
            dl, repo = self.fixture(root)
            out = root / "out"
            code, stdout, _ = run(dl, "--write", out, "--repo-root", repo, "--quiet")
            self.assertEqual(code, 0, stdout)
            self.assertIn("6 copies, 3 ids, 2 multi-version, 1 single, 0 unread", stdout)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["RELEASES.md", "pairs.json", "releases.csv"])  # checkpoint removed
            md = (out / "RELEASES.md").read_text(encoding="utf-8")
            self.assertLess(md.index("`solo`"), md.index("## Already have two or more versions"))
            self.assertRegex(md, r"\| `solo` .*\| yes \|")  # revival target marked
            self.assertIn("1.9, 1.9.5, 1.10", md)
            self.assertIn("- `beta`: 1, 2", md)  # version 2 exists only inside a zip
            rows = (out / "releases.csv").read_text(encoding="utf-8").splitlines()
            self.assertEqual(rows[0].split(",")[:3], ["id", "name", "version"])
            data = json.loads((out / "pairs.json").read_text(encoding="utf-8"))
            self.assertEqual([p["label"] for p in data["pairs"]], ["alpha 1.9 -> 1.9.5", "alpha 1.9.5 -> 1.10"])
            self.assertEqual([u["id"] for u in data["not_pairable"]], ["beta"])
            pairs = json_pairs(out / "pairs.json")
            self.assertEqual((pairs[0].old_version, pairs[0].new_version), ("1.9", "1.9.5"))
            self.assertEqual(len(mine(pairs)["pairs"]), 2)
            mcode = main(["atlas", "migrations", "--pairs-json", str(out / "pairs.json"), "--quiet", "--json"])
            self.assertEqual(mcode, 0)

    def test_output_is_deterministic(self):
        with resolved_temp_dir() as root:
            dl, repo = self.fixture(root)
            for name in ("one", "two"):
                run(dl, "--write", root / name, "--repo-root", repo, "--quiet")
            for name in ("RELEASES.md", "pairs.json", "releases.csv"):
                self.assertEqual((root / "one" / name).read_bytes(), (root / "two" / name).read_bytes())

    def test_json_pairs_rejects_a_moved_folder(self):
        with resolved_temp_dir() as root:
            bad = root / "pairs.json"
            bad.write_text(json.dumps({"pairs": [{"label": "x", "old": str(root / "gone"), "new": str(root)}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no mod_info.json"):
                json_pairs(bad)
            bad.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not a pairs.json"):
                json_pairs(bad)

    def test_missing_root_is_an_error(self):
        with resolved_temp_dir() as root:
            code, _, err = run(root / "nope", "--quiet")
            self.assertEqual(code, 2)
            self.assertIn("not a folder", err)


if __name__ == "__main__":
    unittest.main()

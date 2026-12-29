"""94.G5 slice 4: the shadowed-file check. The files a banked gene carries against what other mods and vanilla ship at the
same path (genome/file_collisions.py)."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.genome.bank import member_bytes
from bridgeforge.genome.class_collisions import NO_DONOR_ID
from bridgeforge.genome.collisions import collisions, EXIT_NOT_ALL_CHECKED, render
from bridgeforge.genome.file_collisions import BAD_PATH, file_rows, gene_files, Hosts, is_plain, NO_VANILLA
from bridgeforge.genome.gene import _file_member
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import build as build_atlas, make_mod, make_vanilla
from tests.test_gene_class_collisions import _class_bank
from tests.test_gene_collisions import _cli, _snapshot

SHIP, SPRITE = "data/hulls/x.ship", "graphics/ships/x.png"
SHIP_TEXT = '{"hullId": "x"}\n'


def _gene(root: Path, files: dict[str, str]) -> list[tuple[dict, bytes]]:
    """Members as `gene describe` writes them, from a donor folder outside the indexed mods."""
    for path, text in files.items():
        _write(root / "donor-files" / path, text)
    return [(_file_member(root / "donor-files", path), member_bytes(root / "donor-files", "file", path)) for path in files]


def _files(report: dict) -> dict[str, dict]:
    return {row["id"]: row for row in report["ids"] if row["id"].startswith("file:")}


def _hits(row: dict) -> list[tuple[str, bool | None]]:
    return [(hit["mod"], hit["same_content"]) for hit in row["collisions"]]


class ShadowedFileTests(unittest.TestCase):
    def _report(self, root: Path, hosts: dict[str, dict[str, str]], files: dict[str, str], vanilla: dict[str, str] | None = None,
                mod_id: str | None = "donor", store: bool = False, **kwargs) -> dict:
        make_vanilla(root, vanilla)
        for name, shipped in hosts.items():
            make_mod(root / "mods", name, shipped)
        db, _ = build_atlas(root)
        bank = _class_bank(root, _gene(root, files), mod_id=mod_id, store=store)
        return collisions("hullmod:x_tanks", db=db, bank=bank, **kwargs)

    def test_a_host_file_at_the_same_path_is_found_and_says_whether_the_content_matches(self) -> None:
        with resolved_temp_dir() as root:
            report = self._report(root, {"differs": {SHIP: '{"hullId": "y"}\n'}, "same": {SHIP: SHIP_TEXT.replace("\n", "\r\n")},
                                         "donor": {SHIP: SHIP_TEXT}, "other": {"data/hulls/y.ship": SHIP_TEXT}},
                                  {SHIP: SHIP_TEXT, SPRITE: "pixels"})
        rows = _files(report)
        self.assertEqual(_hits(rows[f"file:{SHIP}"]), [("differs", False), ("same", True)])  # the donor's own copy is left out
        self.assertEqual((_hits(rows[f"file:{SPRITE}"]), rows[f"file:{SPRITE}"]["checked"]), ([], True))
        self.assertEqual((report["counts"]["files"], report["counts"]["defines"]), (2, 2))
        self.assertIn(f"file:{SHIP}  DEFINES  differs: file ships {SHIP}", render(report))

    def test_vanilla_is_checked_even_against_one_named_host(self) -> None:
        with resolved_temp_dir() as root:
            report = self._report(root, {"hosta": {}, "hostb": {SPRITE: "b"}}, {SPRITE: "pixels"}, vanilla={SPRITE: "v"}, host="hosta")
        self.assertEqual(_hits(_files(report)[f"file:{SPRITE}"]), [("vanilla", False)])

    def test_exit_codes_and_neither_the_bank_nor_the_mods_change(self) -> None:
        with resolved_temp_dir() as root:
            self._report(root, {"hosta": {SHIP: "{}"}, "hostb": {}}, {SHIP: SHIP_TEXT}, store=True)
            db, bank = root / "atlas.sqlite", root / "Genes"
            db = db if db.is_file() else next(root.rglob("*.sqlite"))
            before = _snapshot(root)
            collides, clean = (_cli("hullmod:x_tanks", bank, db, host=h)[0] for h in ("hosta", "hostb"))
            self.assertEqual(_snapshot(root), before)
            shutil.rmtree(root / "mods" / "hostb")
            gone, text = _cli("hullmod:x_tanks", bank, db, host="hostb")
        self.assertEqual((collides, clean, gone), (1, 0, EXIT_NOT_ALL_CHECKED))
        row = _files(json.loads(text))[f"file:{SHIP}"]
        self.assertFalse(row["checked"])
        self.assertIn("1 indexed mod(s) are no longer in the folder the atlas recorded (hostb)", row["reason"])

    def test_a_folder_that_no_longer_holds_the_mod_leaves_rows_listed_but_not_checked(self) -> None:
        def emptied(folder: Path) -> None:
            shutil.rmtree(folder)
            folder.mkdir()

        def nested(folder: Path) -> None:
            folder.rename(folder.with_name("aside"))
            folder.mkdir()
            folder.with_name("aside").rename(folder / "new")

        def another_mod(folder: Path) -> None:
            _write(folder / "mod_info.json", '{"id": "someone_else", "version": "1.0"}')

        for change in (emptied, nested, another_mod):
            with self.subTest(change=change.__name__), resolved_temp_dir() as root:
                self._report(root, {"hosta": {SHIP: "{}"}, "hostb": {SHIP: "{}"}}, {SHIP: SHIP_TEXT})
                change(root / "mods" / "hostb")
                row = _files(collisions("hullmod:x_tanks", db=next(root.rglob("*.sqlite")), bank=root / "Genes"))[f"file:{SHIP}"]
                self.assertFalse(row["checked"])
                self.assertIn("(hostb)", row["reason"])
                self.assertIn(("hosta", False), _hits(row))  # what the other folders say is still listed

    def test_a_core_folder_that_no_longer_holds_the_game_is_not_checked(self) -> None:
        with resolved_temp_dir() as root:
            self._report(root, {"hosta": {}}, {SHIP: SHIP_TEXT})
            shutil.rmtree(root / "starsector-core")
            code, text = _cli("hullmod:x_tanks", root / "Genes", next(root.rglob("*.sqlite")), host="hosta")
        self.assertEqual(code, EXIT_NOT_ALL_CHECKED)
        self.assertIn("(vanilla)", _files(json.loads(text))[f"file:{SHIP}"]["reason"])

    def test_a_folder_that_denies_access_is_not_read_as_shipping_nothing(self) -> None:
        with resolved_temp_dir() as root:
            self._report(root, {"hosta": {SPRITE: "a"}, "hostb": {SPRITE: "b"}}, {SPRITE: "pixels", SHIP: SHIP_TEXT})
            real, locked = os.stat, root / "mods" / "hostb" / "graphics"

            def refusing(path, *args, **kwargs):
                if locked in Path(path).parents:
                    raise PermissionError(5, "Access is denied")
                return real(path, *args, **kwargs)

            with mock.patch("bridgeforge.genome.file_collisions.os.stat", side_effect=refusing):
                rows = _files(collisions("hullmod:x_tanks", db=next(root.rglob("*.sqlite")), bank=root / "Genes"))
        self.assertFalse(rows[f"file:{SPRITE}"]["checked"])
        self.assertIn("would not say whether they ship it (access denied or a read error) (hostb)", rows[f"file:{SPRITE}"]["reason"])
        self.assertEqual(_hits(rows[f"file:{SPRITE}"]), [("hosta", False)])
        self.assertTrue(rows[f"file:{SHIP}"]["checked"])  # only the path it refused

    def test_a_donor_file_the_carrier_copies_is_checked_too(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "hosta", {SPRITE: "a"})
            db, _ = build_atlas(root)
            bank = _class_bank(root, _gene(root, {SHIP: SHIP_TEXT}), store=False)
            path = next((bank / "manifests").rglob("*.json"))
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["needs"] = {"donor": [SPRITE, "data/config/hull_styles.json#/X", 7]}
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with mock.patch("bridgeforge.genome.bank_reports._manifest", return_value=manifest):
                report = collisions("hullmod:x_tanks", db=db, bank=bank)
        self.assertEqual(sorted(_files(report)), [f"file:{SHIP}", f"file:{SPRITE}"])
        self.assertEqual(_hits(_files(report)[f"file:{SPRITE}"]), [("hosta", None)])

    def test_without_vanilla_or_a_donor_id_no_file_is_checked(self) -> None:
        with resolved_temp_dir() as root:
            report = self._report(root, {"hosta": {SHIP: "{}"}}, {SHIP: SHIP_TEXT}, mod_id=None)
            self.assertEqual(_files(report)[f"file:{SHIP}"]["reason"], NO_DONOR_ID)
            with contextlib.closing(sqlite3.connect(next(root.rglob("*.sqlite")))) as conn:
                conn.execute("DELETE FROM mods WHERE id = 'vanilla'")
                conn.commit()
            shutil.rmtree(root / "Genes")
            bank = _class_bank(root, _gene(root, {SHIP: SHIP_TEXT}), store=False)
            row = _files(collisions("hullmod:x_tanks", db=next(root.rglob("*.sqlite")), bank=bank))[f"file:{SHIP}"]
        self.assertEqual((row["checked"], row["reason"], row["collisions"]), (False, NO_VANILLA, []))

    def test_files_other_checks_own_are_left_to_them(self) -> None:
        members = [{"what": "file", "path": p, "sha256": "a"} for p in
                   ("data/hullmods/X.java", "data/hullmods/X.JAVA", "data/config/exerelin/customStarts.json", SHIP)]
        members += [{"what": "csv-row", "path": "data/hulls/ship_data.csv [x]", "sha256": "a"},
                    {"what": "file", "path": SHIP, "sha256": "b"}]  # two records of one gene with different contents
        self.assertEqual(gene_files(members), {"data/hullmods/X.JAVA": {"a"}, SHIP: {"a", "b"}})  # the class check takes .java only

    def test_a_path_that_leaves_the_mod_folder_is_never_looked_up(self) -> None:
        for bad in ("", "../x.png", "a/../../x.png", "a\\..\\..\\x.png", "/etc/x", "\\x", "C:/x.png", "C:x.png", "//server/share/x",
                    "graphics/x.png\0", "graphics/x.png:s", "graphics/*.png"):
            self.assertFalse(is_plain(bad), bad)
        self.assertTrue(is_plain("graphics/ships/x..y.png"))
        with resolved_temp_dir() as root:
            make_vanilla(root)
            _write(root / "outside.png", "x")
            row, = file_rows({"../outside.png": {"a"}}, Hosts([], {"id": "vanilla", "path": str(root / "starsector-core")}, donor_without_id=False))
        self.assertEqual((row["checked"], row["reason"], row["collisions"]), (False, BAD_PATH, []))

    def test_a_host_file_that_cannot_be_read_is_still_a_collision(self) -> None:
        with resolved_temp_dir() as root:
            core = {"id": "vanilla", "path": str(make_vanilla(root, {SPRITE: "x", SHIP: SHIP_TEXT}))}
            with (mock.patch("bridgeforge.genome.gene.sha256_file", side_effect=PermissionError("locked")),
                  mock.patch("bridgeforge.genome.gene.MAX_TEXT_BYTES", 1)):
                rows = file_rows({SPRITE: {"a"}, SHIP: {"a"}}, Hosts([], core, donor_without_id=False))
        for row in rows:  # a locked sprite, a text file over the size limit
            self.assertEqual((_hits(row), row["checked"]), ([("vanilla", None)], True))
            self.assertEqual(row["collisions"][0]["rows"][0]["confidence"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()

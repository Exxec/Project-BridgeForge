"""ROADMAP-3 106.3, area 6: a file the atlas cannot read is said, never answered as "nothing there"; and a table is read as the game reads it."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stdout

from bridgeforge.atlas import atlas, atlas_unread
from bridgeforge.atlas.atlas_census_report import api_how, api_how_text, api_usage, api_usage_text
from bridgeforge.atlas.atlas_report import id_data, id_text
from bridgeforge.atlas.atlas_rules import forecast
from bridgeforge.cli import main
from tests.test_atlas import build, class_bytes, make_mod, make_vanilla, temp_root, write
from tests.test_atlas_calls import jar_mod
from tests.test_atlas_census import SECTOR, sector_user

WEAPONS = "data/weapons/weapon_data.csv"


def defined(conn, mod: str, kind: str) -> list[str]:
    return sorted(r["id"] for r in conn.execute("SELECT id FROM facts WHERE mod = ? AND kind = ? AND action = 'defines'", (mod, kind)))


def verdicts(conn, *mods: str) -> dict[str, str]:
    return {mod: v["status"] for mod, v in forecast(conn, atlas.resolve_mods(conn, list(mods)))["verdicts"].items()}


class TableTests(unittest.TestCase):
    def test_a_table_in_another_encoding_is_read_as_the_game_reads_it(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            mod = make_mod(root / "mods", "a")
            (mod / "data/weapons").mkdir(parents=True)
            (mod / WEAPONS).write_bytes("name,id\nCaf\u00e9 Gun,cafe_gun\nX,plain_gun\n".encode("cp1252"))
            make_mod(root / "mods", "b", {WEAPONS: "name,id\nOther,cafe_gun\n"})
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual(defined(conn, "a", "weapon"), ["cafe_gun", "plain_gun"])
            self.assertEqual([f.rule for f in forecast(conn, atlas.resolve_mods(conn, ["a", "b"]))["findings"]], ["ATLAS-DUP-DEFINE"])

    def test_only_a_row_whose_id_starts_with_a_hash_is_a_comment(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            make_mod(root / "mods", "a", {WEAPONS: "name,id\nOther,on_gun\nOff,#off_gun\n\"#Real, x\",real_gun\n",
                                          "data/campaign/rules.csv": "id,trigger,conditions,script,text,options\n#dead,OpenDialog,,,,\nlive,OpenDialog,,,,\n"})
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual((defined(conn, "a", "weapon"), defined(conn, "a", "rule")), (["on_gun", "real_gun"], ["live"]))

    def test_a_table_and_a_json_file_that_cannot_be_read_leave_their_kind_open(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            make_mod(root / "mods", "quote", {WEAPONS: 'name,id\n"never closed,gun\n'})
            make_mod(root / "mods", "braces", {"data/config/settings.json": '{"a": [1, 2'})
            make_mod(root / "mods", "good", {WEAPONS: "name,id\nX,gun\n"})
            db, _ = build(root)
            conn = atlas.connect(db)
            mods = atlas.latest_mods(conn)
            self.assertEqual(sorted(atlas_unread.not_read(conn, mods)), ["braces", "quote"])
            self.assertEqual(atlas_unread.may_define(conn, mods, {"weapon"}), ["quote"])
            self.assertEqual(atlas_unread.may_define(conn, mods, {"hullmod"}), [])
            found = verdicts(conn, "quote", "braces", "good")
            self.assertTrue(found["quote"].startswith(f"NOT CHECKED WHOLE ({WEAPONS}"), found)
            self.assertTrue(found["braces"].startswith("NOT CHECKED WHOLE (data/config/settings.json"), found)
            self.assertIn("2 other mod(s) of the set could not be read whole", found["good"])
            self.assertIn("quote", id_text(id_data(conn, "gun")).partition("NOT READ WHOLE")[2])


class CodeTests(unittest.TestCase):
    def _world(self, root):
        make_vanilla(root)
        jar_mod(root / "mods", "good", {"g/Use.class": sector_user("g/Use", SECTOR, "addMessage")})
        jar_mod(root / "mods", "cut", {"m/Use.class": sector_user("m/Use", SECTOR, "addMessage")[:90], "m/Ok.class": class_bytes("m/Ok")})
        write(jar_mod(root / "mods", "broken", {}) / "jars/x.jar", "not a zip")
        db, _ = build(root)
        return atlas.connect(db), db

    def test_a_broken_jar_and_a_damaged_class_are_named_in_every_answer_about_code(self) -> None:
        with temp_root() as root:
            conn, db = self._world(root)
            mods = atlas.latest_mods(conn)
            self.assertEqual(atlas_unread.may_define(conn, mods, {"class"}), ["broken"])  # a damaged class still has its entry's name
            self.assertEqual(atlas_unread.may_define(conn, mods, {"code"}), ["broken", "cut"])
            found = verdicts(conn, "good", "cut", "broken")
            self.assertTrue(found["broken"].startswith("NOT CHECKED WHOLE (jars/x.jar (BadZipFile"), found)
            self.assertIn("1 of 2 class entries could not be read, e.g. m/Use.class", found["cut"])
            usage = api_usage_text(api_usage(conn, "SectorAPI.addMessage"))
            self.assertIn("NOT READ WHOLE", usage)
            self.assertIn("2 mod(s)", usage.partition("NOT READ WHOLE")[2])
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["atlas", "id", "nothing_has_this", "--db", str(db)]), 0)
            self.assertIn("broken: jars/x.jar", out.getvalue())

    def test_whole_mods_get_the_plain_verdict_and_no_unread_line(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            jar_mod(root / "mods", "good", {"m/Use.class": sector_user("m/Use", SECTOR, "addMessage"),
                                            "__MACOSX/m/._Use.class": b"\x00\x05\x16\x07 a Mac's own note"})
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual((verdicts(conn, "good"), atlas_unread.not_read(conn, atlas.latest_mods(conn))), ({"good": "no static conflicts found"}, {}))
            self.assertNotIn("NOT READ", api_usage_text(api_usage(conn, "SectorAPI.addMessage")))

    def test_a_mod_indexed_before_the_atlas_kept_this_is_not_called_clean(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            make_mod(root / "mods", "old")
            db, _ = build(root)
            conn = atlas.connect(db)
            with conn:
                conn.execute("DELETE FROM facts WHERE id = 'read-errors-1'")
            self.assertIn("rebuild it", verdicts(conn, "old")["old"])
            self.assertEqual(atlas_unread.may_define(conn, atlas.resolve_mods(conn, ["old"]), {"hull"}), ["old"])

    def test_the_members_of_a_removed_class_are_removed_too(self) -> None:
        dotted = SECTOR.replace("/", ".")
        with temp_root() as root:
            conn, _ = self._world(root)
            catalogue = {"note": "", "removed_classes": [{"class": dotted, "same_simple_name_in_new_api": []}], "changed_classes": {}}
            data = api_how(conn, catalogue, "SectorAPI.addMessage")
            self.assertIn("its whole class is gone", api_how_text(data))
            self.assertIn("good", json.dumps(data))
            kept = api_how(conn, {**catalogue, "removed_classes": []}, "SectorAPI.addMessage")
            self.assertNotIn("its whole class is gone", api_how_text(kept))


class SymbolNameTests(unittest.TestCase):
    def test_a_member_is_matched_by_its_own_case(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            jar_mod(root / "mods", "lower", {"m/U.class": sector_user("m/U", SECTOR, "addmessage")})
            jar_mod(root / "mods", "upper", {"m/U.class": sector_user("m/U", SECTOR, "addMessage")})
            db, _ = build(root)
            data = api_usage(atlas.connect(db), SECTOR.replace("/", ".") + ".addMessage")
            self.assertEqual([entry["symbol"].rpartition(".")[2] for entry in data["shown"]], ["addMessage"])
            self.assertNotIn("lower", json.dumps(data))


class ZipKindTests(unittest.TestCase):
    def test_an_encrypted_class_entry_is_named(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            mod = jar_mod(root / "mods", "locked", {"m/A.class": class_bytes("m/A")})
            path = mod / "jars/x.jar"
            data = bytearray(path.read_bytes())
            data[6] |= 1
            data[data.rfind(b"PK\x01\x02") + 8] |= 1
            path.write_bytes(data)
            with zipfile.ZipFile(path) as jar:
                self.assertTrue(jar.infolist()[0].flag_bits & 1)
            db, _ = build(root)
            self.assertTrue(verdicts(atlas.connect(db), "locked")["locked"].startswith("NOT CHECKED WHOLE"))


if __name__ == "__main__":
    unittest.main()

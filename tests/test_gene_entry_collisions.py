"""94.G5 slice 5: the duplicate-registration check. The rows and keys a banked gene puts into shared files against the same
row or key in other mods and vanilla (genome/entry_collisions.py)."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.genome.collisions import collisions, EXIT_NOT_ALL_CHECKED, render
from bridgeforge.genome.entry_collisions import _contents, entry_rows, gene_entries, NO_DONOR_VALUE
from bridgeforge.genome.file_collisions import BAD_PATH, Hosts, NO_VANILLA
from bridgeforge.genome.gene import _row_member
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import build as build_atlas, make_mod, make_vanilla
from tests.test_gene_class_collisions import _class_bank
from tests.test_gene_collisions import _cli, _snapshot

DESCRIPTIONS, FACTIONS = "data/strings/descriptions.csv", "data/world/factions/factions.csv"
STYLES, ROLES = "data/config/hull_styles.json", "data/world/factions/default_ship_roles.json"
GUN = f"{DESCRIPTIONS} [x_gun]"
GUN_TEXT = "id,type,text1\nx_gun,WEAPON,A gun.\n"


def _hosts(root: Path, mods: dict[str, dict[str, str]], vanilla: dict[str, str] | None = None) -> Hosts:
    core = make_vanilla(root, vanilla)
    scope = [{"id": name, "path": str(make_mod(root / "mods", name, files))} for name, files in mods.items()]
    return Hosts(scope, {"id": "vanilla", "path": str(core)}, donor_without_id=False)


def _hits(row: dict) -> list[tuple[str, bool | None]]:
    return [(hit["mod"], hit["same_content"]) for hit in row["collisions"]]


class EntryRowTests(unittest.TestCase):
    def _one(self, entry: str, mods: dict[str, dict[str, str]], vanilla: dict[str, str] | None = None,
             digests: set[str] | None = None) -> dict:
        with resolved_temp_dir() as root:
            row, = entry_rows({entry: digests or set()}, _hosts(root, mods, vanilla))
        return row

    def test_a_row_another_mod_or_vanilla_holds_is_found_and_says_whether_it_matches(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "donor" / DESCRIPTIONS, GUN_TEXT)
            digest = _row_member(root / "donor", GUN)["sha256"]
        row = self._one(GUN, {"same": {DESCRIPTIONS: GUN_TEXT}, "differs": {DESCRIPTIONS: GUN_TEXT.replace("A gun.", "Mine.")},
                              "none": {DESCRIPTIONS: "id,type,text1\n#x_gun,WEAPON,Off.\ny_gun,WEAPON,x_gun\n"}, "no_table": {}},
                        {DESCRIPTIONS: "id,type,text1\nx_gun,SHIP,A ship.\n"}, {digest})
        self.assertEqual(_hits(row), [("differs", False), ("same", True), ("vanilla", False)])
        self.assertTrue(row["checked"])

    def test_factions_csv_is_keyed_by_its_faction_column(self) -> None:
        path = "data/world/factions/x.faction"
        row = self._one(f"{FACTIONS} [{path}]", {"hosta": {FACTIONS: f"faction\n{path}\n"}, "hostb": {FACTIONS: "faction\nother.faction\n"}})
        self.assertEqual((_hits(row), row["checked"]), ([("hosta", None)], True))

    def test_a_json_key_is_found_by_its_pointer(self) -> None:
        mods = {"hosta": {STYLES: '{"X/Y": {"a": 1}, # comment\n}', ROLES: '{"combatSmall": {"x_ship": 1}}'},
                "hostb": {STYLES: '{"Z": {"X/Y": 1}}', ROLES: '{"combatLarge": {"x_ship": 1}, "combatSmall": 3}'}}
        for entry in (f"{STYLES}#/X~1Y", f"{ROLES}#/combatSmall/x_ship"):
            with self.subTest(entry=entry):
                row = self._one(entry, mods)
                self.assertEqual((_hits(row), row["checked"]), ([("hosta", None)], True))

    def test_a_copy_that_cannot_be_read_leaves_the_row_listed_but_not_checked(self) -> None:
        cases = ((GUN, {DESCRIPTIONS: "name,type\nx_gun,WEAPON\n"}), (f"{STYLES}#/X", {STYLES: '{"X": '}), (f"{STYLES}#/X", {STYLES: "[1]"}))
        for entry, broken in cases:
            with self.subTest(broken=broken):
                row = self._one(entry, {"broken": broken, "hosta": {DESCRIPTIONS: GUN_TEXT, STYLES: '{"X": 1}'}})
                self.assertEqual((_hits(row), row["checked"]), ([("hosta", None)], False))
                self.assertIn("that cannot be read (broken)", row["reason"])

    def test_a_key_holding_a_pointer_mark_is_still_a_row(self) -> None:
        row = self._one(f"{DESCRIPTIONS} [a#/b]", {"hosta": {DESCRIPTIONS: "id,type\na#/b,SHIP\n"}})
        self.assertEqual((_hits(row), row["checked"]), ([("hosta", None)], True))

    def test_a_row_python_and_the_game_split_differently_is_not_read_as_absent(self) -> None:
        for text in ('id,type,text1\n "x_gun",WEAPON,x\n', 'id,type,text1,text2\na,SHIP,the 5" gun,"open\nx_gun,WEAPON,x,y\n'):
            with self.subTest(text=text):
                self.assertFalse(self._one(GUN, {"hosta": {DESCRIPTIONS: text}})["checked"])

    def test_a_file_that_cannot_be_read_is_parsed_once(self) -> None:
        _contents.cache_clear()
        with resolved_temp_dir() as root:
            hosts = _hosts(root, {"broken": {STYLES: '{"X": '}})
            with mock.patch("bridgeforge.scan.scan_json._parse_json", side_effect=ValueError("bad")) as parse:
                rows = entry_rows({f"{STYLES}#/{key}": set() for key in "XYZ"}, hosts)
        self.assertEqual(([r["checked"] for r in rows], parse.call_count), ([False] * 3, 1))

    def test_a_copy_over_the_size_limit_or_that_denies_access_is_not_read_as_empty(self) -> None:
        with resolved_temp_dir() as root:
            hosts = _hosts(root, {"hosta": {DESCRIPTIONS: "id\ny\n"}})
            with mock.patch("bridgeforge.genome.gene.MAX_TEXT_BYTES", 1):
                big, = entry_rows({GUN: set()}, hosts)
            _contents.cache_clear()  # the answer is kept per file, and the real limit does not change
            real, locked = os.stat, root / "mods" / "hosta" / "data" / "strings"

            def refusing(path, *args, **kwargs):
                if locked in Path(path).parents:
                    raise PermissionError(5, "Access is denied")
                return real(path, *args, **kwargs)

            with mock.patch("bridgeforge.genome.entry_collisions.os.stat", side_effect=refusing):
                denied, = entry_rows({GUN: set()}, hosts)
            clean, = entry_rows({GUN: set()}, hosts)
        self.assertEqual([r["checked"] for r in (big, denied, clean)], [False, False, True])

    def test_no_vanilla_or_a_bad_path_checks_nothing(self) -> None:
        row, = entry_rows({GUN: set()}, Hosts([], None, donor_without_id=False))
        self.assertEqual((row["checked"], row["reason"]), (False, NO_VANILLA))
        row = self._one("../outside.csv [x]", {})
        self.assertEqual((row["checked"], row["reason"]), (False, BAD_PATH))


class RoleSettingTests(unittest.TestCase):
    """A role's fallback: most faction mods repeat vanilla's, some set another (exigency's, review 2026-12-22)."""

    ENTRY = f"{ROLES}#/combatSmall/fallback"

    def _row(self, donor: dict[str, str] | None) -> dict:
        def role(value: str) -> dict[str, str]:
            return {ROLES: f'{{"combatSmall": {{"fallback": {value}}}}}'}

        with resolved_temp_dir() as root:
            hosts = _hosts(root, {"same": role('{"combatMedium": 0.5}'), "differs": role('{"combatMedium": 2}'), "none": {}},
                           role('{"combatMedium": 0.5}'))
            donors = [make_mod(root / "donors", "donor", donor)] if donor is not None else []
            row, = entry_rows({self.ENTRY: set()}, hosts, donors)
        return row

    def test_only_a_differing_value_is_a_hit(self) -> None:
        row = self._row({ROLES: '{"combatSmall": {"fallback": {"combatMedium": 0.5}}}'})
        self.assertEqual((_hits(row), row["checked"]), ([("differs", False)], True))

    def test_without_the_donors_value_it_is_not_checked(self) -> None:
        for donor in (None, {}, {ROLES: "{"}):
            with self.subTest(donor=donor):
                self.assertEqual((self._row(donor)["checked"], self._row(donor)["reason"]), (False, NO_DONOR_VALUE))


class GeneEntryTests(unittest.TestCase):
    def test_entries_the_id_join_covers_are_left_to_it(self) -> None:
        members = [{"what": "csv-row", "path": p, "sha256": "a"} for p in
                   ("data/weapons/weapon_data.csv [x_gun]", "data/weapons/weapon_data.csv [other]", GUN)]
        members += [{"what": "json-entry", "path": "data/config/settings.json#/plugins/x", "sha256": "a"},
                    {"what": "json-entry", "path": f"{STYLES}#/Y", "sha256": "b"}, {"what": "file", "path": "a.png", "sha256": "a"}]
        needs = [f"{STYLES}#/X", "graphics/cover#1.png", f"{ROLES}#/combatSmall/x_ship", f"{ROLES}#/combatSmall/fallback",
                 f"{ROLES}#/combatSmall/includeDefault"]
        self.assertEqual(gene_entries(members, needs, ["weapon:x_gun", "hull:other"]), {
            "data/weapons/weapon_data.csv [other]": {"a"},  # a row whose key is none of the gene's weapon ids, only a hull's
            GUN: {"a"}, f"{STYLES}#/Y": {"b"}, f"{STYLES}#/X": set(), f"{ROLES}#/combatSmall/x_ship": set(),
            f"{ROLES}#/combatSmall/fallback": set(), f"{ROLES}#/combatSmall/includeDefault": set()})

    def test_the_command_reports_entries_and_changes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "hosta", {DESCRIPTIONS: GUN_TEXT})
            make_mod(root / "mods", "hostb", {})
            make_mod(root / "mods", "hostc", {DESCRIPTIONS: "name\nx\n"})
            db, _ = build_atlas(root)
            bank = _class_bank(root, [({"what": "csv-row", "path": GUN, "sha256": "a"}, b"")], store=False)
            before = _snapshot(root)
            codes = [_cli("hullmod:x_tanks", bank, db, host=h)[0] for h in ("hosta", "hostb", "hostc")]
            report = collisions("hullmod:x_tanks", db=db, bank=bank, host="hosta")
            self.assertEqual(_snapshot(root), before)
        self.assertEqual(codes, [1, 0, EXIT_NOT_ALL_CHECKED])
        self.assertEqual((report["counts"]["entries"], report["counts"]["defines"]), (1, 1))
        self.assertIn(f"entry:{GUN}  DEFINES  hosta: entry defines {DESCRIPTIONS}", render(report))


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, review area 3: tables read as the game's loader reads them, and spec files that name nothing."""
from __future__ import annotations

import json
import unittest

from bridgeforge.game_csv import loader_rows, loader_table
from bridgeforge.scan.scanner import (_csv_first_column_ids, _csv_id_index, _load_lenient_json_file, _read_csv_rows, _wing_id_variant_map,
                                      _wing_ids_set, scan_mod)
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

INFO = json.dumps({"id": "m", "name": "M", "author": "a", "version": "1", "description": "d", "gameVersion": "0.98.5a-RC10"})
HULL_MODS = "name,id,cost_frigate,cost_dest,cost_cruiser,cost_capital\n"
WEAPONS = "name,id,tier\n"
SYSTEMS = "name,id\n"
VARIANT = '{"variantId":"boat_Std","hullId":"boat","displayName":"Std","hullMods":["%s"],"weaponGroups":[{"weapons":{"WS1":"%s"}}]}'
CORE = {
    "data/hullmods/hull_mods.csv": HULL_MODS + "Armor,heavyarmor,1,2,3,4\n#Point Defense Integration,pdintegration,1,2,3,4\n",
    "data/hulls/ship_data.csv": "name,id,mass\nBoat,boat,100\n",
    "data/hulls/wing_data.csv": "id,variant,refit,num\ntalon_wing,talon_Std,5,2\n",
    "data/hulls/boat.ship": '{"hullId":"boat","hullSize":"FRIGATE","weaponSlots":[{"id":"WS1","type":"BALLISTIC","size":"SMALL"}]}',
    "data/weapons/weapon_data.csv": WEAPONS + "Gun,gun,1\n",
    "data/weapons/gun.wpn": '{"id":"gun","specClass":"projectile","type":"BALLISTIC","size":"SMALL","projectileSpecId":"shot"}',
    "data/weapons/proj/shot.proj": '{"id":"shot","specClass":"projectile"}',
    "data/shipsystems/ship_systems.csv": SYSTEMS + "Burn,burn\n",
    "data/config/sounds.json": "{}",
}


class _Case(unittest.TestCase):
    def _scan(self, files: dict[str, str | bytes], core: dict[str, str] | None = None) -> list:
        with resolved_temp_dir() as root:
            for base, contents in (("core", {**CORE, **(core or {})}), ("mod", {"mod_info.json": INFO, **files})):
                for name, text in contents.items():
                    path = root / base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            return scan_mod(root / "mod", vanilla_core=root / "core").findings

    def _found(self, finding: str, files: dict[str, str | bytes], core: dict[str, str] | None = None) -> list[tuple]:
        return [(f.file, f.evidence) for f in self._scan(files, core) if f.id == finding]


class CommentedRowTests(_Case):
    """RC8-47: the `#` that drops a row is the row's first character, not the id's."""

    def test_the_id_readers_leave_out_a_row_that_starts_with_a_hash(self) -> None:
        with resolved_temp_dir() as root:
            table = root / "t.csv"
            _write(table, 'name,id,variant\nA,a_wing,a_Std\n#B,b_wing,b_Std\n"#C",c_wing,c_Std\nD,,\n')
            self.assertEqual(sorted(_csv_id_index(table, None)), ["a_wing", "c_wing"])
            self.assertEqual(sorted(_csv_id_index(root / "none.csv", table)), ["a_wing", "c_wing"])
            self.assertEqual(_wing_ids_set(table), {"a_wing", "c_wing"})
            self.assertEqual(_wing_id_variant_map(table), {"a_wing": "a_Std", "c_wing": "c_Std"})
            self.assertEqual(len(_read_csv_rows(table) or []), 4)  # callers that count lines still get every row
            _write(table, "id,x\nstar,1\n#old,2\n #older,3\n\n")
            self.assertEqual(_csv_first_column_ids(table), {"star"})

    def test_the_probe_and_the_faction_fixer_leave_out_a_row_switched_off_by_its_name(self):
        from bridgeforge.fixers.factions import _hull_ids, _weapon_ids
        from bridgeforge.probe.probe_config import _deployable_hulls, _wreck_pieces

        with resolved_temp_dir() as root:
            _write(root / "data/hulls/ship_data.csv", "name,id,designation,hints\nA,a,Frigate,\n#B,b,Frigate,\n#C,c,Debris,\nD,d,Debris,\n")
            _write(root / "data/weapons/weapon_data.csv", "name,id\nGun,gun\n#Old,old\n")
            self.assertEqual(({"a", "d"}, {"gun"}), (_hull_ids(root), _weapon_ids(root)))
            self.assertEqual((["a"], ["d"]), (_deployable_hulls(root), _wreck_pieces(root)))

    def test_a_variant_with_a_commented_out_hull_mod_or_weapon_is_reported(self) -> None:
        variant = {"data/variants/boat_Std.variant": VARIANT % ("pdintegration", "gun")}
        found = self._found("content-reference-unresolved", variant)
        self.assertIn("pdintegration", str(found))
        own = {**variant, "data/hullmods/hull_mods.csv": HULL_MODS + "PD,pdintegration,1,1,1,1\n"}
        self.assertEqual(self._found("content-reference-unresolved", own), [])


class NotUtf8Tests(_Case):
    """RC8-63: the game replaces a byte that is not UTF-8 and reads on."""

    def test_the_readers_go_on_past_a_bad_byte(self) -> None:
        with resolved_temp_dir() as root:
            (root / "t.csv").write_bytes(b"name,id\nCaf\xe9,a\n")
            (root / "t.json").write_bytes(b'{"name":"Caf\xe9","id":"a"}')
            self.assertEqual([row["id"] for row in _read_csv_rows(root / "t.csv") or []], ["a"])
            self.assertEqual(_load_lenient_json_file(root / "t.json"), {"name": "Caf\ufffd", "id": "a"})
            self.assertEqual(_csv_first_column_ids(root / "t.csv"), {"Caf\ufffd"})

    def test_a_variant_and_its_hull_mod_table_are_still_checked(self) -> None:
        text = (VARIANT % ("own_mod", "gone_gun")).replace("Std\",\"hull", "Std\",\"note\":\"Caf\u00e9\",\"hull").encode("cp1252")
        files = {"data/variants/boat_Std.variant": text,
                 "data/hullmods/hull_mods.csv": (HULL_MODS + "Caf\u00e9,own_mod,1,1,1,1\n").encode("cp1252")}
        found = str(self._found("content-reference-unresolved", files))
        self.assertIn("gone_gun", found)
        self.assertNotIn("own_mod", found)

    def test_the_mission_check_goes_on_past_a_bad_byte_in_wing_data(self) -> None:
        files = {"data/hulls/wing_data.csv": "id,variant,refit,num,note\nm_wing,x,5,2,Caf\u00e9\n".encode("cp1252"),
                 "data/missions/one/MissionDefinition.java":
                     'class A { void a() { api.addToFleet(FleetSide.PLAYER, "m_gone_Std", FleetMemberType.SHIP, "N", true); } }'}
        self.assertEqual([evidence[0] for _file, evidence in self._found("mission-local-fleet-reference-missing", files)], ["SHIP:m_gone_Std"])

    def test_the_fire_sound_check_goes_on_past_a_bad_byte_in_sounds_json(self) -> None:
        ray = {"data/weapons/ray.wpn": '{"id":"ray","specClass":"beam","fireSoundOne":"%s"}'}
        for sound, expected in (("gone", 1), ("own", 0)):
            files = {"data/weapons/ray.wpn": ray["data/weapons/ray.wpn"] % sound,
                     "data/config/sounds.json": '{"own":[{"file":"caf\u00e9.ogg"}]}'.encode("cp1252")}
            self.assertEqual(len(self._found("weapon-fire-sound-undefined", files)), expected, sound)

    def test_a_table_keeps_its_encoding_finding_and_gets_its_row_check(self) -> None:
        files = {"data/strings/descriptions.csv": "id,type,text1\na,SHIP,Caf\u00e9,spilled\n".encode("cp1252")}
        self.assertEqual(len(self._found("csv-encoding-unverified", files)), 1)
        self.assertEqual(len(self._found("csv-row-extra-columns", files)), 1)
        broken = {"data/config/x.json": '{\n"a":"Caf\u00e9"\n"b":1\n}'.encode("cp1252")}
        self.assertEqual(len(self._found("json-encoding-unverified", broken)), 1)
        self.assertEqual(self._found("json-missing-comma", broken), [("data/config/x.json", ["line:2"])])


class BrokenSpecTests(_Case):
    def test_a_spec_file_that_does_not_parse_is_reported(self) -> None:
        for name in ("variants/a.variant", "weapons/a.wpn", "weapons/proj/a.proj", "hulls/a.ship", "hulls/skins/a.skin", "shipsystems/a.system"):
            with self.subTest(name=name):
                self.assertEqual(self._found("json-missing-comma", {f"data/{name}": '{\n"id":"a"\n"b":1\n}'}), [(f"data/{name}", ["line:2"])])
                self.assertEqual([file for file, _ in self._found("unverified-json-syntax", {f"data/{name}": '{"id":"a","b":'})], [f"data/{name}"])

    def test_a_good_one_a_faction_and_a_file_outside_data_are_not(self) -> None:
        files = {"data/weapons/proj/a.proj": '{"id":"a",#note\n"b":1.5f,}', "old/a.wpn": '{"id":', "data/world/factions/a.faction": '{"id":'}
        self.assertEqual(self._found("unverified-json-syntax", files), [])
        self.assertEqual([file for file, _ in self._found("faction-file-unparsed", files)], ["data/world/factions/a.faction"])


class TableFaultTests(_Case):
    def test_a_repeated_key_is_reported(self) -> None:
        self.assertEqual(self._found("csv-duplicate-key", {"data/weapons/weapon_data.csv": WEAPONS + "A,a,1\nB,b,1\nC,a,2\n"}),
                         [("data/weapons/weapon_data.csv", ["key:a"])])
        two_keys = "id,type,text1\na,SHIP,x\na,WEAPON,x\n"
        self.assertEqual(self._found("csv-duplicate-key", {"data/strings/descriptions.csv": two_keys}), [])
        self.assertEqual(self._found("csv-duplicate-key", {"data/strings/descriptions.csv": two_keys + "a,SHIP,y\n"}),
                         [("data/strings/descriptions.csv", ["key:a | SHIP"])])

    def test_rows_the_game_drops_and_rows_of_the_core_do_not_repeat_a_key(self) -> None:
        # A mod's row for a vanilla id replaces it; a commented row and a row with no key are gone before the test.
        files = {"data/weapons/weapon_data.csv": WEAPONS + "Gun,gun,1\n#Gun,gun,1\n,,\n,,\nOdd,gun ,1\n"}
        self.assertEqual(self._found("csv-duplicate-key", files), [])
        self.assertEqual(self._found("csv-row-without-key", files), [])

    def test_a_row_that_stops_before_the_key_is_reported(self) -> None:
        self.assertEqual(self._found("csv-row-without-key", {"data/weapons/weapon_data.csv": WEAPONS + "A,a,1\n\nFrigate guns\n#Notes\n"}),
                         [("data/weapons/weapon_data.csv", ["line:4"])])
        self.assertEqual(self._found("csv-row-without-key", {"data/weapons/weapon_data.csv": "name,ident\nA,a\n"}),
                         [("data/weapons/weapon_data.csv", ["column-missing:id"])])

    def test_a_quote_left_open_is_reported_alone(self) -> None:
        files = {"data/weapons/weapon_data.csv": WEAPONS + 'A,a,1\n6" Gun,b,1\nC\n'}
        self.assertEqual(self._found("csv-quote-left-open", files), [("data/weapons/weapon_data.csv", ["last-quote-line:3"])])
        self.assertEqual(self._found("csv-row-without-key", files), [])
        self.assertEqual(self._found("csv-quote-left-open", {"data/weapons/weapon_data.csv": WEAPONS + '"6"" Gun",b,1\n'}), [])

    def test_a_curly_quote_counts_in_rules_csv_only(self) -> None:
        self.assertEqual(self._found("csv-quote-left-open", {"data/campaign/rules.csv": "id,trigger,text\na,T,\u201chi\n"}),
                         [("data/campaign/rules.csv", ["last-quote-line:2"])])
        self.assertEqual(self._found("csv-quote-left-open", {"data/strings/descriptions.csv": "id,type,text1\na,SHIP,\u201chi\n"}), [])

    def test_the_other_checks_keep_rules_and_person_names(self) -> None:
        files = {"data/campaign/rules.csv": "id,trigger\na,T\na,T\n", "data/characters/person_names.csv": "name,gender\nA,f\nA,f\n"}
        self.assertEqual(self._found("csv-duplicate-key", files), [])
        self.assertEqual(len(self._found("rules-csv-duplicate-id", files)), 1)


class RequiredNumberTests(_Case):
    FINDING = "csv-required-number-missing"

    def test_blank_and_worded_numbers_are_reported(self) -> None:
        self.assertEqual(self._found(self.FINDING, {"data/hullmods/hull_mods.csv": HULL_MODS + "A,a,,2,x,4\nB,b,1\n"}), [(
            "data/hullmods/hull_mods.csv",
            ["a cost_frigate=blank", "a cost_cruiser=x", "b cost_dest=blank", "b cost_cruiser=blank", "b cost_capital=blank"])])
        self.assertEqual(self._found(self.FINDING, {"data/hulls/wing_data.csv": "id,variant,num\na_wing,x,\n"}),
                         [("data/hulls/wing_data.csv", ["column-missing:refit", "a_wing num=blank"])])

    def test_numbers_and_rows_the_game_does_not_read_are_fine(self) -> None:
        files = {"data/hullmods/hull_mods.csv": HULL_MODS + "A,a, 1 ,2.5,3,4\n#B,b,,,,\n,,,,,\n",
                 "data/hulls/ship_data.csv": "name,id,mass\nBoat,boat,5\nGone,no_such_hull,\n"}
        self.assertEqual(self._found(self.FINDING, files), [])

    def test_a_hull_without_a_mass_is_reported(self) -> None:
        self.assertEqual(self._found(self.FINDING, {"data/hulls/ship_data.csv": "name,id,mass\nBoat,boat,\n"}),
                         [("data/hulls/ship_data.csv", ["boat mass=blank"])])


class SpecLinkTests(_Case):
    def test_a_system_without_a_live_row_is_reported(self) -> None:
        system = {"data/shipsystems/dash.system": '{"id":"dash"}'}
        for rows in ("", "#Dash,dash\n"):
            files = {**system, "data/shipsystems/ship_systems.csv": SYSTEMS + "X,x\n" + rows}
            self.assertEqual(self._found("ship-system-without-row", files), [("data/shipsystems/dash.system", ["system:dash"])])
        self.assertEqual(self._found("ship-system-without-row", {**system, "data/shipsystems/ship_systems.csv": SYSTEMS + "Dash,dash\n"}), [])

    def test_a_system_file_over_the_games_own_and_one_in_a_subfolder_are_fine(self) -> None:
        core = {"data/shipsystems/burn.system": '{"id":"burn"}'}
        files = {"data/shipsystems/burn.system": '{"flux":1}', "data/shipsystems/old/dash.system": '{"id":"dash"}'}
        self.assertEqual(self._found("ship-system-without-row", files, core), [])

    def test_a_projectile_nothing_defines_is_reported(self) -> None:
        def weapon(shot: str, kind: str = "projectile") -> dict[str, str | bytes]:
            return {"data/weapons/own.wpn": json.dumps({"id": "own", "specClass": kind, "projectileSpecId": shot}),
                    "data/weapons/weapon_data.csv": WEAPONS + "Own,own,1\n"}

        finding = "weapon-projectile-undefined"
        self.assertEqual(self._found(finding, weapon("gone")), [("data/weapons/own.wpn", ["weapon:own", "projectile:gone"])])
        self.assertEqual(self._found(finding, weapon("shot")), [])
        self.assertEqual(self._found(finding, weapon("gone", "beam")), [])
        self.assertEqual(self._found(finding, {**weapon("mine"), "data/shipsystems/proj/mine.proj": '{"id":"mine"}'}), [])
        self.assertEqual(len(self._found(finding, {**weapon("mine"), "data/weapons/mine.proj": '{"id":"mine"}'})), 1)
        # The game drops a weapon with no row before it looks at the projectile.
        self.assertEqual(self._found(finding, {**weapon("gone"), "data/weapons/weapon_data.csv": WEAPONS + "#Own,own,1\n"}), [])


class LoaderTableTests(unittest.TestCase):
    def test_curly_quotes_become_straight_for_rules_only(self) -> None:
        text = "id,a,b\nx,\u201cone, two\u201d,3\n"
        self.assertEqual(loader_rows(text)[0]["b"], " two\u201d")
        self.assertEqual(loader_table(text, rules=True).rows[0].cells["b"], "3")

    def test_lines_and_the_open_quote_are_counted_in_the_file(self) -> None:
        table = loader_table('id,a\r\nx,"1\r\n2"\r\n\r\ny,3\r\nz,"4\r\n')
        self.assertEqual([(row.cells, row.line) for row in table.rows], [({"id": "x", "a": "1\n2"}, 2), ({"id": "y", "a": "3"}, 5)])
        self.assertEqual(table.open_quote, 6)

    def test_a_carriage_return_alone_is_nothing(self) -> None:
        # LoadingUtils replaces every \r with nothing before the parser sees the text (javap 2026-12-28).
        self.assertEqual(loader_rows("id,a\nx,1\ry,2\n"), [{"id": "x", "a": "1y"}])


class MissionListTests(_Case):
    FINDING = "mission-required-file-missing"

    def test_the_list_is_read_past_a_bad_byte_and_by_column(self) -> None:
        found = self._found(self.FINDING, {"data/missions/mission_list.csv": "note,mission\nCaf\u00e9,gone\n#x,older\n".encode("cp1252")})
        self.assertEqual([evidence[0] for _file, evidence in found], ["mission:gone"])


if __name__ == "__main__":
    unittest.main()

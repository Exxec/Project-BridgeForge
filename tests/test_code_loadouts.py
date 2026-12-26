"""93.30: the loadouts only a mod's own code fields get battles of their own, and the log proves each one."""
from __future__ import annotations

import json
import struct
import unittest
import zipfile
from pathlib import Path

from bridgeforge.probe.code_loadouts import BUILDERS, code_loadouts
from bridgeforge.probe.probe_config import build_probe_config
from bridgeforge.probe.probe_group import merge_configs
from bridgeforge.probe.probe_record import combat_undeployed
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

PLAN = {"h_a": "a_Std", "h_b": "b_Std"}


def _class(strings: list[str], names: list[str]) -> bytes:
    """A class file whose constant pool holds `strings` as string constants and `names` as plain names (methods it calls)."""
    pool, count = b"", 1
    for text in [*strings, *names]:
        raw = text.encode("utf-8")
        pool += b"\x01" + struct.pack(">H", len(raw)) + raw
        count += 1
        if text in strings:
            pool += b"\x08" + struct.pack(">H", count - 1)
            count += 1
    return b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 61, count) + pool + struct.pack(">HHHHHHH", 1, 0, 0, 0, 0, 0, 0)


def _mod(root: Path, classes: dict[str, bytes] | None = None) -> Path:
    mod = root / "mod"
    _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
    _write(mod / "data" / "hulls" / "ship_data.csv", "id,hints\nh_a,\nh_b,\nh_f,FIGHTER\n")
    for variant, hull in (("a_Std", "h_a"), ("a_Zdeath", "h_a"), ("a_Zspare", "h_a"), ("b_Std", "h_b"), ("f_Std", "h_f")):
        _write(mod / "data" / "variants" / f"{variant}.variant", json.dumps({"variantId": variant, "hullId": hull}))
    (mod / "jars").mkdir()
    with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as jar:
        for name, data in (classes or {}).items():
            jar.writestr(name, data)
    return mod


class CodeLoadoutTests(unittest.TestCase):
    def test_only_a_variant_that_fleet_building_code_names_and_the_plan_lacks(self) -> None:
        # Navarchy of Tania: createEmptyFleet, then addFleetMember("tania_blood_stork_main_Death_Special").
        names = ["a_Zdeath", "a_Std", "f_Std", "wolf_CS", "no_such"]
        with resolved_temp_dir() as root:
            mod = _mod(root, {"p/Spawner.class": _class(names, ["addFleetMember"]), "p/Other.class": _class(["a_Zspare"], ["getVariant"])})
            self.assertEqual(code_loadouts(mod, PLAN), {"a_Zdeath": "h_a"})

    def test_a_loose_script_counts_and_a_name_outside_quotes_does_not(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _write(mod / "data" / "scripts" / "S.java", 'f("\\""); fleet.addFleetMember("\\"" + "x", "a_Zdeath"); // addFleetMember("a_Zspare")\n/* "a_Zspare" */')
            _write(mod / "data" / "scripts" / "T.java", 'String x = "a_Zspare";')
            self.assertEqual(code_loadouts(mod, PLAN), {"a_Zdeath": "h_a"})

    def test_a_broken_jar_does_not_stop_the_plan(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {"p/Spawner.class": _class(["a_Zdeath"], ["createEmptyFleet"])})
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/a_broken.jar", "jars/m.jar"]}')
            _write(mod / "jars" / "a_broken.jar", "not a zip")
            self.assertEqual(code_loadouts(mod, PLAN), {"a_Zdeath": "h_a"})
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/a_broken.jar"]}')  # a jar the mod does not load puts nothing into the game
            self.assertEqual(code_loadouts(mod, PLAN), {})
            _write(mod / "mod_info.json", '{"id": "m", "jars": []}')  # and one that says it has none loads the jar lying there no more
            self.assertEqual(code_loadouts(mod, PLAN), {})

    def test_every_way_of_building_a_fleet_counts(self) -> None:
        for name in BUILDERS:
            with self.subTest(name), resolved_temp_dir() as root:
                self.assertEqual(code_loadouts(_mod(root, {"p/S.class": _class(["a_Zdeath"], [name])}), PLAN), {"a_Zdeath": "h_a"})

    def test_one_odd_class_costs_only_its_own_names(self) -> None:
        odd_tag = b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 61, 9) + b"\x63addFleetMember"
        surrogate = _class(["zz"], ["addFleetMember"]).replace(b"\x01\x00\x02zz", b"\x01\x00\x03\xed\xa0\x80", 1)
        for name, data in (("unknown tag", odd_tag), ("lone surrogate", surrogate)):
            with self.subTest(name), resolved_temp_dir() as root:
                mod = _mod(root, {"p/Odd.class": data, "p/S.class": _class(["a_Zdeath"], ["addFleetMember"])})
                self.assertEqual(code_loadouts(mod, PLAN), {"a_Zdeath": "h_a"})

    def test_the_mods_variants_on_vanilla_ships_fight_and_its_fighters_and_modules_do_not(self) -> None:
        # Navarchy of Tania names ten of its own variants of vanilla hulls (tania_invictus_Standard), on ships its plan never held.
        with resolved_temp_dir() as root:
            names = ["m_invictus", "m_wing", "m_module", "f_Std"]
            mod = _mod(root, {"p/S.class": _class(names, ["addFleetMember"])})
            for variant, hull, extra in (("m_invictus", "invictus", {}), ("m_wing", "talon", {}), ("m_module", "vast_bulk_part", {}),
                                         ("a_Std", "h_a", {"modules": [{"WS 1": "m_module"}]})):
                _write(mod / "data" / "variants" / f"{variant}.variant", json.dumps({"variantId": variant, "hullId": hull, **extra}))
            _write(mod / "data" / "hulls" / "wing_data.csv", "id,variant\nw,m_wing\n")
            _write(mod / "data" / "hulls" / "skins" / "s.skin", '{"skinHullId": "h_skin", "baseHullId": "wolf"}')
            _write(mod / "data" / "variants" / "s_Std.variant", '{"variantId": "s_Std", "hullId": "h_skin"}')
            self.assertEqual(code_loadouts(mod, PLAN), {"m_invictus": "invictus"})

    def test_the_config_carries_them_apart_from_the_plan_and_a_group_unites_them(self) -> None:
        with resolved_temp_dir() as root:
            config = build_probe_config(_mod(root, {"p/Spawner.class": _class(["a_Zdeath"], ["flagshipVariantId"])}))
        self.assertEqual((config["extra_loadouts"], config["variants"]), ({"a_Zdeath": "h_a"}, PLAN))
        other = {**config, "target_mod_id": "n", "extra_loadouts": {"x_1": "h_x"}}
        self.assertEqual(merge_configs([config, other])["extra_loadouts"], {"a_Zdeath": "h_a", "x_1": "h_x"})


def _deployed(*ships: tuple[str, str]) -> str:
    return "BF-PROBE|0.3.15|combat-round|INFO|round 1 of 1|hulls 1-3 of 3\n" + "".join(
        f"BF-PROBE|0.3.15|combat-deployment|INFO|{ship}|hull={hull} owner=0\n" for ship, hull in ships)


class ReportTests(unittest.TestCase):
    CONFIG = {"hulls": ["h_a"], "extra_loadouts": {"a_Zdeath": "h_a", "a_Zspare": "h_a"}}

    def test_a_loadout_fought_only_when_a_ship_of_its_name_did(self) -> None:
        report = combat_undeployed(_deployed(("h_a", "h_a"), ("h_a as a_Zdeath", "h_a")), self.CONFIG)
        self.assertEqual(report["loadouts"], {"planned": 2, "missing": ["a_Zspare"]})
        self.assertEqual((report["planned"], report["missing"]), (1, []))  # hulls are counted as before
        alone = combat_undeployed(_deployed(("h_a as a_Zdeath", "h_a"), ("h_a as a_Zspare", "h_b")), self.CONFIG)
        self.assertEqual(alone["missing"], ["h_a"])  # the planned ship did not fight because an extra one of its hull did
        self.assertEqual(alone["loadouts"]["missing"], ["a_Zspare"])  # another mod's hull was built under that variant id
        self.assertNotIn("loadouts", combat_undeployed(_deployed(("h_a", "h_a")), {"hulls": ["h_a"]}))

    def test_the_report_line_names_the_ones_left_out(self) -> None:
        from bridgeforge.probe.cmd_probe_group import UNDEPLOYED_SHOWN, loadouts_line

        self.assertIsNone(loadouts_line(None))
        self.assertIsNone(loadouts_line({"planned": 1, "missing": []}))
        self.assertEqual(loadouts_line({"loadouts": {"planned": 2, "missing": []}}), "  combat: 2 of 2 extra loadouts the mod's code names fought")
        self.assertEqual(loadouts_line({"loadouts": {"planned": 2, "missing": ["v"]}}), "  WARN combat: 1 of 2 extra loadouts the mod's code names fought; not v")
        many = [f"v{i}" for i in range(UNDEPLOYED_SHOWN + 2)]
        self.assertTrue(loadouts_line({"loadouts": {"planned": 99, "missing": many}}).endswith("and 2 more"))

    def test_the_probe_and_the_reader_agree_on_the_ships_name(self) -> None:
        from bridgeforge.probe.probe_record import LOADOUT

        source = Path(__file__).resolve().parent.parent / "probe-mod" / "src" / "com" / "bridgeforge" / "probe" / "ProbeConfig.java"
        self.assertIn(f'LOADOUT = "{LOADOUT}";', source.read_text(encoding="utf-8"))
        self.assertIn('optJSONObject("extra_loadouts")', source.read_text(encoding="utf-8"))  # the key the config writes
        mission = source.parents[4] / "data" / "missions" / "bfprobe_combat" / "MissionDefinition.java"
        self.assertIn("planned.indexOf(ProbeConfig.LOADOUT)", mission.read_text(encoding="utf-8"))  # a station keeps its hull's hints


if __name__ == "__main__":
    unittest.main()

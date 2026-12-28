import json
import tempfile
import unittest
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.probe.probe_config import ProbeConfigError, _content_special_items, build_probe_config, write_probe_config
from tests.support import link_dir, resolved_temp_dir


def _make_fixture_mod(root: Path) -> Path:
    mod = root / "fixture_mod"
    (mod / "data" / "hulls").mkdir(parents=True)
    (mod / "data" / "variants").mkdir(parents=True)
    (mod / "mod_info.json").write_text('{"id":"fixture_mod"}', encoding="utf-8")
    (mod / "data" / "hulls" / "ship_data.csv").write_text(
        "id,hints\n"
        "fx_hull1,\n"
        "fx_hull2,\n"
        "fx_module1,MODULE\n"
        "fx_fighter1,FIGHTER\n",
        encoding="utf-8",
    )
    (mod / "data" / "variants" / "fx_hull1_Standard.variant").write_text(
        '{"hullId":"fx_hull1","id":"fx_hull1_Standard"}', encoding="utf-8"
    )
    # fx_hull2 deliberately has no variant, to exercise hulls_skipped_no_variant.
    return mod


def _make_rig(root: Path) -> Path | None:
    core_real = root / "core_real"
    core_real.mkdir()
    rig = root / "rig"
    rig.mkdir()
    try:
        link_dir(core_real, rig / "starsector-core")
    except OSError:
        return None
    return rig


class ProbeConfigBuildTests(unittest.TestCase):
    def test_build_probe_config_excludes_modules_and_fighters(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _make_fixture_mod(Path(directory))
            config = build_probe_config(mod, track_entities=["exipirated_avesta"])
            self.assertEqual(config["target_mod_id"], "fixture_mod")
            # Owner 2026-11-22, "test all ships hidden or not": a hull with no variant fights as its empty `<id>_Hull`.
            self.assertEqual(config["hulls"], ["fx_hull1", "fx_hull2"])
            self.assertEqual(config["variants"], {"fx_hull1": "fx_hull1_Standard", "fx_hull2": "fx_hull2_Hull"})
            self.assertEqual(config["hulls_empty_variant"], ["fx_hull2"])
            self.assertEqual(config["hulls_skipped_no_variant"], [])
            self.assertEqual(config["track_entities"], ["exipirated_avesta"])

    def test_skins_fight_unless_their_base_is_a_module_fighter_or_wreck(self) -> None:
        # Navarchy of Tania's two skins never fought: a skin is not in ship_data.csv (measured 2026-11-22).
        with tempfile.TemporaryDirectory() as directory:
            mod = _make_fixture_mod(Path(directory))
            skins = mod / "data" / "hulls" / "skins"
            skins.mkdir()
            for skin, base in (("fx_hull1_elite", "fx_hull1"), ("fx_module1_alt", "fx_module1"), ("onslaught_fx", "onslaught"),
                               ("fx_fighter1_alt", "fx_fighter1")):
                (skins / f"{skin}.skin").write_text(f'{{"baseHullId":"{base}","skinHullId":"{skin}"}}', encoding="utf-8")
            (mod / "data" / "variants" / "fx_hull1_elite_Assault.variant").write_text(
                '{"hullId":"fx_hull1_elite","variantId":"fx_hull1_elite_Assault"}', encoding="utf-8")
            config = build_probe_config(mod)
        self.assertEqual(config["hulls"], ["fx_hull1", "fx_hull1_elite", "fx_hull2", "onslaught_fx"])
        self.assertEqual(config["variants"]["fx_hull1_elite"], "fx_hull1_elite_Assault")  # its own variant
        self.assertEqual(config["variants"]["onslaught_fx"], "onslaught_fx_Hull")  # a vanilla base's skin, no variant
        self.assertEqual(config["hulls_empty_variant"], ["fx_hull2", "onslaught_fx"])
        self.assertIn("fx_hull1_elite_Assault", config["content_variants"]["ship"])  # built as a ship, not only looked up
        # review of #217: the substitution check covers a skin's variant too
        self.assertEqual(config["content_ship_hulls"].get("fx_hull1_elite_Assault"), "fx_hull1_elite")

    def test_a_skin_a_wing_or_module_uses_and_a_skin_of_a_module_skin_stay_out(self) -> None:
        # Review of #217: a vanilla fighter's skin is not one of the mod's hulls, so only its use tells it is a fighter.
        with tempfile.TemporaryDirectory() as directory:
            mod = _make_fixture_mod(Path(directory))
            skins = mod / "data" / "hulls" / "skins"
            skins.mkdir()
            for skin, base in (("talon_fx", "talon"), ("fx_module1_alt", "fx_module1"), ("fx_module1_alt2", "fx_module1_alt"),
                               ("station_fx", "station1")):
                (skins / f"{skin}.skin").write_text(f'{{"baseHullId":"{base}","skinHullId":"{skin}"}}', encoding="utf-8")
            variants = mod / "data" / "variants"
            (variants / "talon_fx_wing.variant").write_text('{"hullId":"talon_fx","variantId":"talon_fx_wing"}', encoding="utf-8")
            (variants / "sat_fx.variant").write_text('{"hullId":"sat_fx","variantId":"sat_fx_mod"}', encoding="utf-8")
            (variants / "station_fx_Std.variant").write_text(
                '{"hullId":"station_fx","variantId":"station_fx_Std","modules":[{"WS 001":"sat_fx_mod"}]}', encoding="utf-8")
            (skins / "sat_fx.skin").write_text('{"baseHullId":"station_module","skinHullId":"sat_fx"}', encoding="utf-8")
            (mod / "data" / "hulls" / "wing_data.csv").write_text("id,variant\ntalon_fx_wing_w,talon_fx_wing\n", encoding="utf-8")
            config = build_probe_config(mod)
        self.assertNotIn("talon_fx", config["hulls"])         # a wing flies it: a fighter
        self.assertNotIn("sat_fx", config["hulls"])           # another variant mounts it as a module
        self.assertNotIn("fx_module1_alt2", config["hulls"])  # a skin of the mod's module skin
        self.assertIn("station_fx", config["hulls"])          # the station itself is a ship

    def test_a_ship_section_is_checked_but_fights_only_with_its_parent(self) -> None:
        # 93.68: P035-BULTACH-20261122 gave 32 of 108 planned hulls (ship sections without the MODULE hint) a fleet slot.
        with tempfile.TemporaryDirectory() as directory:
            mod = _make_fixture_mod(Path(directory))
            csv = mod / "data" / "hulls" / "ship_data.csv"
            csv.write_text(csv.read_text(encoding="utf-8") + "fx_big,\nfx_big_arm,\nfx_big_bare_arm,\n", encoding="utf-8")
            variants = mod / "data" / "variants"
            (variants / "fx_big_arm_Std.variant").write_text('{"hullId":"fx_big_arm","variantId":"fx_big_arm_Std"}', encoding="utf-8")
            (variants / "fx_big_Std.variant").write_text(
                '{"hullId":"fx_big","variantId":"fx_big_Std","modules":{"WS 001":"fx_big_arm_Std"}}', encoding="utf-8")
            config = build_probe_config(mod)
        self.assertIn("fx_big_arm", config["hulls"])            # its spec is still checked
        self.assertEqual(config["hulls_sections"], ["fx_big_arm"])
        self.assertNotIn("fx_big_arm", config["variants"])      # no fleet slot of its own
        self.assertEqual(config["variants"]["fx_big"], "fx_big_Std")
        self.assertEqual(config["variants"]["fx_big_bare_arm"], "fx_big_bare_arm_Hull")  # not a section: no variant uses it

    def test_a_parent_takes_its_fullest_variant_and_a_module_that_one_lacks_keeps_its_own_slot(self) -> None:
        # Review of 0.3.6: a hull is a section only when the variant deployed for its parent carries it. Review of 93.11: that
        # variant is the one with the most modules, not the first by name (Dassault-Mikoyan's damaged Preceptor).
        with tempfile.TemporaryDirectory() as directory:
            mod = _make_fixture_mod(Path(directory))
            csv = mod / "data" / "hulls" / "ship_data.csv"
            csv.write_text(csv.read_text(encoding="utf-8") + "fx_big,\nfx_arm,\nfx_leg,\nfx_tail,\n", encoding="utf-8")
            variants = mod / "data" / "variants"
            for hull in ("fx_arm", "fx_leg", "fx_tail"):
                (variants / f"{hull}_Std.variant").write_text(f'{{"hullId":"{hull}","variantId":"{hull}_Std"}}', encoding="utf-8")
            for name, modules in (("Alpha", ""), ("Beta", '"A":"fx_tail_Std"'), ("Std", '"A":"fx_arm_Std","B":"fx_leg_Std"'),
                                  ("Zeta", '"A":"fx_arm_Std","B":"fx_leg_Std"')):
                (variants / f"fx_big_{name}.variant").write_text(
                    f'{{"hullId":"fx_big","variantId":"fx_big_{name}","modules":{{{modules}}}}}', encoding="utf-8")
            config = build_probe_config(mod)
        self.assertEqual(config["variants"]["fx_big"], "fx_big_Std")  # the most modules; of equals, the first by name
        self.assertEqual(config["hulls_sections"], ["fx_arm", "fx_leg"])
        self.assertEqual(config["variants"]["fx_tail"], "fx_tail_Std")

    def test_missing_mod_id_raises(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "bad_mod"
            mod.mkdir()
            (mod / "mod_info.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ProbeConfigError):
                build_probe_config(mod)


class ContentIdsConfigTests(unittest.TestCase):
    """ROADMAP P14 items 49-50: every variant/wing id the mod defines, keyed by the declared id."""

    def _mod(self, root: Path) -> Path:
        mod = _make_fixture_mod(root)
        variants = mod / "data" / "variants"
        (variants / "fighters").mkdir()
        # A file name that differs from the declared variantId, the way real mods ship them.
        (variants / "hull2_file.variant").write_text('{"hullId":"fx_hull2","variantId":"fx_hull2_Assault"}', encoding="utf-8")
        (variants / "fighters" / "fx_fighter1_wing.variant").write_text('{"hullId":"fx_fighter1","variantId":"fx_fighter1_Wing"}', encoding="utf-8")
        (variants / "module.variant").write_text('{"hullId":"fx_module1","variantId":"fx_module1_Std"}', encoding="utf-8")
        (variants / "vanilla_skin.variant").write_text('{"hullId":"onslaught","variantId":"fx_onslaught_Elite"}', encoding="utf-8")
        (variants / "broken.variant").write_text("{not json", encoding="utf-8")
        (mod / "data" / "hulls" / "wing_data.csv").write_text("id,variant\nfx_fighter1_wing,fx_fighter1_Wing\n,\n", encoding="utf-8")
        return mod

    def test_variants_split_by_what_the_probe_may_build_and_wings_listed(self) -> None:
        with resolved_temp_dir() as root:
            config = build_probe_config(self._mod(root))
        self.assertEqual(config["content_variants"]["ship"], ["fx_hull1_Standard", "fx_hull2_Assault"])
        self.assertEqual(config["content_variants"]["other"], ["fx_fighter1_Wing", "fx_module1_Std", "fx_onslaught_Elite"])
        self.assertEqual(config["content_wings"], ["fx_fighter1_wing"])
        # Probe 0.2.4 compares each built SHIP's hull with the one its .variant names (PRB-FIGHTER-01).
        self.assertEqual(config["content_ship_hulls"], {"fx_hull1_Standard": "fx_hull1", "fx_hull2_Assault": "fx_hull2"})

    def test_a_commented_special_item_row_is_not_expected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data" / "campaign" / "special_items.csv"
            path.parent.mkdir(parents=True)
            path.write_text("name,id,tags\nKit,fx_kit,\n#Pirate Package,fx_pirate,package_bp\n", encoding="utf-8")
            self.assertEqual(_content_special_items(Path(directory)), ["fx_kit"])

    def test_an_empty_blueprint_template_is_not_built_but_a_filled_one_is(self) -> None:
        # ROADMAP-3 104.52: Tiandong's tiandong_retrofit_fighter_bp (RC10P-20261226-G14).
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data" / "campaign" / "special_items.csv"
            path.parent.mkdir(parents=True)
            path.write_text('name,id,tags,plugin params\nTemplate,fx_template,"single_bp, fx_bp",\nHound,fx_hound,single_bp,hound\n'
                            'Package,fx_package,package_bp,\n', encoding="utf-8")
            self.assertEqual(_content_special_items(Path(directory)), ["fx_hound", "fx_package"])

    def test_special_items_are_listed_for_the_probe(self) -> None:
        # P15 item 22.7: Yunru's Unpack Blueprints works through special_items.csv plugin classes.
        with resolved_temp_dir() as root:
            mod = self._mod(root)
            (mod / "data" / "campaign").mkdir(parents=True, exist_ok=True)
            (mod / "data" / "campaign" / "special_items.csv").write_text(
                "\ufeffname,id,plugin\nPack,fx_pack,data.scripts.Unpack\n#Old,#old_pack,x\n,,\nKit,fx_kit,\n", encoding="utf-8")
            config = build_probe_config(mod)
        self.assertEqual(config["content_special_items"], ["fx_kit", "fx_pack"])

    def test_probe_deploys_the_declared_variant_id_not_the_file_name(self) -> None:
        with resolved_temp_dir() as root:
            config = build_probe_config(self._mod(root))
        self.assertEqual(config["variants"]["fx_hull2"], "fx_hull2_Assault")
        self.assertIn("fx_hull2", config["hulls"])

    def test_mod_without_variants_or_wings_gives_empty_lists(self) -> None:
        with resolved_temp_dir() as root:
            mod = root / "bare"
            mod.mkdir()
            (mod / "mod_info.json").write_text('{"id":"bare"}', encoding="utf-8")
            config = build_probe_config(mod)
        self.assertEqual(config["content_variants"], {"ship": [], "other": []})
        self.assertEqual(config["content_wings"], [])
        self.assertEqual(config["content_ship_hulls"], {})
        self.assertEqual(config["content_special_items"], [])


class ProbeVersionTests(unittest.TestCase):
    def test_probe_log_version_matches_mod_info(self) -> None:
        # The version in each BF-PROBE line comes from ProbeLog.VERSION inside the jar; if it lags
        # mod_info.json after a source change, the rig is running a stale build.
        probe = Path(__file__).resolve().parent.parent / "probe-mod"
        declared = json.loads((probe / "mod_info.json").read_text(encoding="utf-8"))["version"]
        source = (probe / "src" / "com" / "bridgeforge" / "probe" / "ProbeLog.java").read_text(encoding="utf-8")
        self.assertIn(f'public static final String VERSION = "{declared}";', source)


class CombatRoundCounterTests(unittest.TestCase):
    """Probe 0.3.3: the mission definition only reads the round counter and a battle's end advances it. The game defines the
    mission again after each battle, so 0.3.2's advance-on-read fought round 1 twice in two-round runs (G1-LIVE3-0985a-20261117)."""

    PROBE = Path(__file__).resolve().parent.parent / "probe-mod"
    RELEASE = PROBE / "releases" / "bridgeforge-probe"
    MISSION = Path("data") / "missions" / "bfprobe_combat" / "MissionDefinition.java"

    def test_the_mission_definition_reads_the_round_without_advancing_it(self) -> None:
        for mission in (self.PROBE / self.MISSION, self.RELEASE / self.MISSION):
            with self.subTest(mission=str(mission)):
                source = mission.read_text(encoding="utf-8")
                self.assertIn("ProbeFiles.currentCombatRound()", source)
                self.assertNotIn("nextCombatRound", source)

    def test_a_battle_end_advances_the_round_in_the_source_and_both_built_jars(self) -> None:
        from zipfile import ZipFile

        from bridgeforge.zipsafe import read_class

        done = (self.PROBE / "src" / "com" / "bridgeforge" / "probe" / "ProbeDone.java").read_text(encoding="utf-8")
        self.assertIn("ProbeFiles.advanceCombatRound()", done)
        for jar in (self.PROBE / "jars" / "bridgeforge-probe.jar", self.RELEASE / "jars" / "bridgeforge-probe.jar"):
            with self.subTest(jar=str(jar)), ZipFile(jar) as archive:
                self.assertIn(b"advanceCombatRound", read_class(archive, "com/bridgeforge/probe/ProbeDone.class"))
                self.assertNotIn(b"nextCombatRound", read_class(archive, "com/bridgeforge/probe/ProbeFiles.class"))


class ProbeConfigRigTests(unittest.TestCase):
    def test_refuses_non_junction_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _make_fixture_mod(root)
            runtime = root / "not_a_rig"
            (runtime / "starsector-core").mkdir(parents=True)
            with self.assertRaises(ProbeConfigError):
                write_probe_config(mod, runtime)

    def test_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _make_fixture_mod(root)
            rig = _make_rig(root)
            if rig is None:
                self.skipTest("Directory junctions are not supported in this environment.")
            result = write_probe_config(mod, rig, dry_run=True)
            self.assertFalse(result["written"])
            self.assertFalse((rig / "saves" / "common" / "bf_probe_config.data").exists())

    def test_writes_config_and_marker_into_rig_common(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _make_fixture_mod(root)
            rig = _make_rig(root)
            if rig is None:
                self.skipTest("Directory junctions are not supported in this environment.")
            result = write_probe_config(mod, rig, track_entities=["exipirated_avesta"], combat_seconds=30.0)
            self.assertTrue(result["written"])
            config_path = rig / "saves" / "common" / "bf_probe_config.data"
            marker_path = rig / "saves" / "common" / "bf_probe_rig.data"
            self.assertTrue(config_path.is_file())
            self.assertTrue(marker_path.is_file())
            written = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(written["target_mod_id"], "fixture_mod")
            self.assertEqual(written["combat_seconds"], 30.0)

    def test_cli_probe_config_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _make_fixture_mod(root)
            rig = _make_rig(root)
            if rig is None:
                self.skipTest("Directory junctions are not supported in this environment.")
            rc = main(["probe-config", str(mod), "--runtime", str(rig), "--dry-run", "--json"])
            self.assertEqual(rc, 0)
            self.assertFalse((rig / "saves" / "common" / "bf_probe_config.data").exists())


if __name__ == "__main__":
    unittest.main()


class ProbeSweepConfigTests(unittest.TestCase):
    def test_mission_fleets_and_class_sweep_are_listed(self) -> None:
        # ROADMAP 46 (probe 0.2.12): what the missions name, and the loaded jar's top-level classes.
        import zipfile

        from bridgeforge.probe.probe_config import build_probe_config

        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "data" / "missions" / "m").mkdir(parents=True)
            (mod / "jars").mkdir()
            (mod / "mod_info.json").write_text('{"id": "fx", "jars": ["jars/fx.jar"]}', encoding="utf-8")
            (mod / "data" / "missions" / "m" / "MissionDefinition.java").write_text(
                'class M { void d(MissionDefinitionAPI api) {\n'
                ' api.addToFleet(FleetSide.PLAYER, "never_shipped_variant", FleetMemberType.SHIP, true);\n'
                ' api.addToFleet(FleetSide.ENEMY, "fx_wing", FleetMemberType.FIGHTER_WING, false); } }', encoding="utf-8")
            with zipfile.ZipFile(mod / "jars" / "fx.jar", "w") as z:
                z.writestr("data/scripts/A.class", b"")
                z.writestr("data/scripts/A$1.class", b"")
            config = build_probe_config(mod)
        self.assertEqual(config["mission_fleets"], {"ship": ["never_shipped_variant"], "wing": ["fx_wing"]})
        self.assertEqual(config["class_sweep"], ["data.scripts.A"])

    def test_a_class_packed_under_another_path_is_listed_apart(self) -> None:
        # 104.61 a: Terraformers' jars hold their build output a second time, and each such class "failed" (RC10X-20261226-R2G9).
        import zipfile

        from bridgeforge.probe.class_sweep import class_sweep
        from tests.test_personality_ids import _class_with_strings

        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "mod"
            (mod / "jars").mkdir(parents=True)
            (mod / "mod_info.json").write_text('{"id": "fx", "jars": ["jars/fx.jar"]}', encoding="utf-8")
            with zipfile.ZipFile(mod / "jars" / "fx.jar", "w") as z:
                for path, name in (("fx/A", "fx/A"), ("fx/production/fx/A", "fx/A"), ("fx/production/fx/A$B", "fx/A$B"), ("classes/fx/Lost", "fx/Lost")):
                    z.writestr(f"{path}.class", _class_with_strings(name, [], []))
                z.writestr("fx/Broken.class", b"\xca\xfe")
            self.assertEqual(class_sweep(mod), (["classes.fx.Lost", "fx.A", "fx.Broken"], ["fx/production/fx/A"]))  # Lost has no copy the game can load

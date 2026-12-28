import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

from bridgeforge.log_triage import class_owner_index, triage_log
from bridgeforge.cli import main


def _write_mod(mods_dir: Path, mod_id: str, name: str, jar_name: str, class_entries: list[str]) -> None:
    mod_dir = mods_dir / mod_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    (mod_dir / "mod_info.json").write_text(
        json.dumps({"id": mod_id, "name": name, "version": "1.0", "jars": [jar_name]}),
        encoding="utf-8",
    )
    with zipfile.ZipFile(mod_dir / jar_name, "w") as archive:
        for entry in class_entries:
            archive.writestr(entry, b"")


class DialogFatalTests(unittest.TestCase):
    """PRB-CID-FAIL-20260927: the Fatal dialog never reached the log and triage said FATAL=0."""

    def test_dialog_text_beside_the_log_counts_as_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "PRB-X.stdout.log"
            log.write_text("5 [Thread-2] INFO  com.fs.starfarer.StarfarerLauncher  - Starting\n", encoding="utf-8")
            clean = triage_log(log)
            (Path(directory) / "PRB-X.windows.txt").write_text(
                "09:40:12 window: 'Starsector 0.98a-RC8'\n"
                "09:40:48 dialog: 'Starsector 0.98a-RC8' text: 'Fatal: Weapon spec [ART_dimention_leftGun_BFTYPO] not found! Check starsector.log for more info.'\n"
                "09:40:50 dialog: 'Launcher' text: 'Play Options'\n", encoding="utf-8")
            result = triage_log(log)
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["log-triage", str(log)])
        self.assertEqual(clean["counts"]["FATAL"], 0)
        self.assertEqual(result["counts"]["FATAL"], 1)
        self.assertIn("BFTYPO", result["fatal"][0]["message"])
        self.assertEqual(result["fatal"][0]["source"], "PRB-X.windows.txt:2")
        self.assertEqual(code, 1)
        self.assertIn("FATAL PRB-X.windows.txt:2 [Fatal error dialog (on-screen dialog)]", out.getvalue())


class LogTriageTests(unittest.TestCase):
    def test_classifies_fatal_mod_error_and_known_noise(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text(
                "\n".join(
                    [
                        "100 [Thread-2] ERROR com.fs.starfarer.loading.ShipHullSpreadsheetLoader  - Ship hull spec [flare] not found in ship_data.csv",
                        "200 [Thread-2] WARN  lunalib.lunaSettings.LunaSettings  - LunaSettings: Value enableFullExplosionEffects of type String not found in JSONObject (ModID: shaderLib)",
                        "300 [Thread-2] ERROR com.fs.starfarer.combat.CombatMain  - java.lang.RuntimeException: Spec of class [com.fs.starfarer.api.impl.campaign.procgen.PlanetGenDataSpec] with id [exigency_planetoid] not found",
                        "java.lang.RuntimeException: Spec of class [com.fs.starfarer.api.impl.campaign.procgen.PlanetGenDataSpec] with id [exigency_planetoid] not found",
                        "\tat com.fs.starfarer.loading.SpecStore.o00000(Unknown Source)",
                        "\tat data.scripts.world.exigency.Tasserus.generate(Tasserus.java:250)",
                        "400 [Thread-8] INFO  sound.O  - Creating streaming player for music with id [miscallenous_main_menu.ogg]",
                        "500 [Thread-8] INFO  sound.H  - Playing music with id [miscallenous_main_menu.ogg]",
                        "600 [Thread-2] WARN  com.fs.starfarer.loading.WeaponSpreadsheetLoader  - Weapon [my_mod_gun] from weapon_data.csv not found in store",
                    ]
                ),
                encoding="utf-8",
            )
            result = triage_log(log)
            self.assertEqual(result["counts"]["FATAL"], 1)
            self.assertEqual(result["counts"]["KNOWN-NOISE"], 2)
            self.assertEqual(result["counts"]["OTHER"], 1)
            self.assertEqual(result["fatal"][0]["matched_rule"], "Spec not found")
            self.assertIn("Tasserus.generate", result["fatal"][0]["top_mod_frame"])
            self.assertTrue(result["milestones"]["main_menu_reached"])

    def test_mod_error_classification_uses_stack_frame_mod_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text(
                "\n".join(
                    [
                        "10 [Thread-2] WARN  some.Logger  - Something odd happened in a script",
                        "\tat data.scripts.plugins.myMod_Plugin.advance(myMod_Plugin.java:10)",
                        "20 [Thread-2] INFO  x  - unrelated",
                    ]
                ),
                encoding="utf-8",
            )
            result = triage_log(log, mod_prefixes=["myMod_"])
            self.assertEqual(result["counts"]["MOD-ERROR"], 1)
            self.assertIn("myMod_Plugin", result["mod_errors"][0]["top_mod_frame"])

    def test_whole_word_error_level_avoids_substring_false_positives(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text(
                "\n".join(
                    [
                        "10 [Thread-2] INFO  com.fs.starfarer.loading.SpecStore  - Loaded spec with id [Ferror_|_star, planet, moon, nebula, constellation]",
                        "20 [Thread-2] INFO  com.fs.starfarer.campaign.rules.Rules  - Loading rule: anhCantinaAskTerroristA",
                    ]
                ),
                encoding="utf-8",
            )
            result = triage_log(log)
            self.assertEqual(result["counts"]["FATAL"], 0)
            self.assertEqual(result["counts"]["MOD-ERROR"], 0)
            self.assertEqual(result["counts"]["OTHER"], 0)

    def test_detects_spec_store_ship_system_shadowing_symptom(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text("10 [Thread-2] WARN  com.fs.starfarer.loading.SpecStore  - Ship system [temporalshell] from ship_systems.csv not found in store\n", encoding="utf-8")
            result = triage_log(log)
            self.assertEqual(len(result["vanilla_shadowing_symptoms"]), 1)
            self.assertEqual(result["vanilla_shadowing_symptoms"][0]["ship_system"], "temporalshell")

    def test_campaign_load_uses_real_load_line_not_save_menu_or_mission_preloads(self) -> None:
        # Lines copied from a real RC8 log: the Load menu reads every save's descriptor, and startup
        # preloads every mission's variants; neither is a load. Only "Loading ...saves/..." is.
        lines = [
            r"9639 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Reading save data from [..\saves\save_A_1\descriptor.xml]",
            r"9692 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Reading save data from [..\saves\save_B_2\descriptor.xml]",
            r"5229 [Thread-2] INFO  com.fs.starfarer.loading.B  - Loading saved variants for mission ambush",
            r"31689 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Loading ..\saves/save_A_1...",
            r"31693 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Loading stage 2",
        ]
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            milestones = triage_log(log)["milestones"]
            self.assertEqual(milestones["campaign_loads"], [r"..\saves/save_A_1"])
            self.assertEqual(milestones["mission_variant_preloads"], ["ambush"])

    def test_campaign_load_with_absolute_path_containing_spaces(self) -> None:
        lines = [
            r"19567 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Loading C:\Users\me\Documents\Project BridgeForge\In operation\rig\starsector-core\..\saves\save_Four_55...",
            r"20295 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Finished loading",
            r"20296 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Loading stage 2",
        ]
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "starsector.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            loads = triage_log(log)["milestones"]["campaign_loads"]
            self.assertEqual(loads, [r"C:\Users\me\Documents\Project BridgeForge\In operation\rig\starsector-core\..\saves\save_Four_55"])

    def test_missing_log_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            triage_log(Path("does-not-exist.log"))

    def test_sk13_npe_through_ai_tweaks_with_seeker_in_stack_is_attributed(self) -> None:
        # Realistic SK-13 shape: an NPE inside vanilla Person.getPersonality is reached through AI
        # Tweaks code with SEEKER further down the stack. AI Tweaks ran closest to the throw, so it
        # is the suspect; SEEKER is merely involved.
        with tempfile.TemporaryDirectory() as directory:
            mods_dir = Path(directory) / "mods"
            _write_mod(mods_dir, "ai_tweaks", "AI Tweaks", "ai_tweaks.jar", ["aitweaks/ai/PersonAI.class"])
            _write_mod(mods_dir, "seeker", "SEEKER", "seeker.jar", ["seeker/plugins/SeekerCampaignPlugin.class"])
            (mods_dir / "enabled_mods.json").write_text(json.dumps({"enabledMods": ["ai_tweaks", "seeker"]}), encoding="utf-8")

            log = Path(directory) / "starsector.log"
            log.write_text(
                "\n".join(
                    [
                        "50 [Thread-2] ERROR com.fs.starfarer.campaign.CampaignEngine  - java.lang.NullPointerException",
                        "java.lang.NullPointerException",
                        "\tat com.fs.starfarer.campaign.Person.getPersonality(Person.java:42)",
                        "\tat aitweaks.ai.PersonAI.assignPersonality(PersonAI.java:88)",
                        "\tat seeker.plugins.SeekerCampaignPlugin.advance(SeekerCampaignPlugin.java:120)",
                        "\tat com.fs.starfarer.campaign.CampaignEngine.advance(CampaignEngine.java:500)",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            result = triage_log(log, mods_dir=mods_dir)
            attributed = result["fatal"] + result["mod_errors"] + result["other"]
            self.assertEqual(len(attributed), 1)
            entry = attributed[0]
            self.assertEqual(entry["suspect"], "ai_tweaks")
            self.assertIn("seeker", entry["involved"])
            self.assertIn("ai_tweaks", entry["involved"])
            self.assertIn("PersonAI.assignPersonality", entry["top_mod_frame"])
            self.assertEqual(result["attribution"]["counts_by_suspect"], {"ai_tweaks": 1})

    def test_attribution_works_on_a_foreign_modpack_mods_dir(self) -> None:
        # mods_dir need not be the rig's own -- a foreign modpack's mods dir (different mod ids,
        # no enabled_mods.json at all) must still attribute correctly.
        with tempfile.TemporaryDirectory() as directory:
            mods_dir = Path(directory) / "someone_elses_modpack" / "mods"
            _write_mod(mods_dir, "foreign_mod", "Foreign Mod", "foreign.jar", ["foreignpkg/plugins/Plugin.class"])

            log = Path(directory) / "starsector.log"
            log.write_text(
                "\n".join(
                    [
                        "10 [Thread-2] ERROR some.Logger  - java.lang.RuntimeException: boom",
                        "\tat foreignpkg.plugins.Plugin.advance(Plugin.java:5)",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            result = triage_log(log, mods_dir=mods_dir)
            other = result["other"]
            self.assertEqual(len(other), 1)
            self.assertEqual(other[0]["suspect"], "foreign_mod")

    def test_class_owner_index_maps_package_and_respects_enabled_mods(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mods_dir = Path(directory) / "mods"
            _write_mod(mods_dir, "enabled_mod", "Enabled Mod", "enabled.jar", ["enabledpkg/Thing.class"])
            _write_mod(mods_dir, "disabled_mod", "Disabled Mod", "disabled.jar", ["disabledpkg/Thing.class"])
            (mods_dir / "enabled_mods.json").write_text(json.dumps({"enabledMods": ["enabled_mod"]}), encoding="utf-8")

            index = class_owner_index(mods_dir)
            self.assertEqual(index.get("enabledpkg.Thing"), "enabled_mod")
            self.assertEqual(index.get("enabledpkg"), "enabled_mod")
            self.assertNotIn("disabledpkg.Thing", index)

            index_all = class_owner_index(mods_dir, enabled_only=False)
            self.assertEqual(index_all.get("disabledpkg.Thing"), "disabled_mod")

    def test_cli_json_output_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "clean.log"
            log.write_text("10 [Thread-2] INFO  x  - Playing music with id [miscallenous_main_menu.ogg]\n", encoding="utf-8")
            self.assertEqual(main(["log-triage", str(log), "--json"]), 0)
            fatal_log = Path(directory) / "fatal.log"
            fatal_log.write_text("10 [Thread-2] ERROR x  - java.lang.NoClassDefFoundError: Foo\n", encoding="utf-8")
            self.assertEqual(main(["log-triage", str(fatal_log)]), 1)


class FastRenderingBaseSpawnPointTests(unittest.TestCase):
    def test_the_script_store_line_every_fast_rendering_start_logs_is_noise_not_a_mod_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "x.stdout.log"
            log.write_text("5412 [Thread-3] ERROR com.fs.starfarer.loading.scripts.ScriptStore  - Error while initializing plugin "
                           "[data.scripts.world.BaseSpawnPoint]: data.scripts.world.BaseSpawnPoint\n", encoding="utf-8")
            counts = triage_log(log)["counts"]
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (0, 1))


_STORE = "10329 [Thread-4-FR-Main-Loader] ERROR com.fs.starfarer.loading.scripts.ScriptStore  - Error while initializing plugin "
_FACTORY_NULL = ('Cannot invoke "com.fs.starfarer.api.FactoryAPI.createCargo(boolean)" because the return value of '
                 '"com.fs.starfarer.api.Global.getFactory()" is null')


def _counts(*lines: str) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "x.stdout.log"
        log.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        return triage_log(log)["counts"]


class CleanBuildNoiseTests(unittest.TestCase):
    def test_every_line_a_modless_rc10_start_logs_is_known_noise(self) -> None:
        # ROADMAP-3 93.13: all five WARN and ERROR lines of DIAG-VANILLA-0985a-20261224 (only Prepatcher and the probe enabled).
        loading = "com.fs.starfarer.loading."
        counts = _counts(
            f"6261 [Thread-4-FR-Main-Loader] ERROR {loading}ShipHullSpreadsheetLoader  - Ship hull spec [flare] not found in ship_data.csv",
            f"6261 [Thread-4-FR-Main-Loader] ERROR {loading}ShipHullSpreadsheetLoader  - Ship hull spec [module_hightech_decor] not found in ship_data.csv",
            f"6300 [Thread-4-FR-Main-Loader] WARN  {loading}WeaponSpreadsheetLoader  - Weapon [lightmortar_fighter] from weapon_data.csv not found in store",
            _STORE + "[com.fs.starfarer.api.impl.campaign.submarkets.LocalResourcesSubmarketPlugin]: " + _FACTORY_NULL,
            _STORE + "[data.scripts.world.BaseSpawnPoint]: data.scripts.world.BaseSpawnPoint")
        self.assertEqual(counts, {"FATAL": 0, "MOD-ERROR": 0, "KNOWN-NOISE": 5, "OTHER": 0})


class OwnerRuledStartupNoiseTests(unittest.TestCase):
    """ROADMAP-3 104.13: the start-up lines the owner ruled harmless on 2026-12-20 (95.11) are noise to record too."""

    def test_a_mod_submarket_built_while_the_factory_is_null_is_noise(self) -> None:
        counts = _counts(_STORE + "[data.scripts.submarkets.AS_FuelSiphonSubmarket]: " + _FACTORY_NULL)  # RC10LV-G17
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (0, 1))

    def test_revenantlib_drone_system_and_armatura_counter_shield_init_are_noise(self) -> None:
        counts = _counts(_STORE + '[data.scripts.shipsystems.example.dl_FiverDroneSystem]: Cannot read field "maxDeployedDrones" '
                         'because "<local1>" is null',  # RC10RV-G61
                         _STORE + "[data.scripts.weapons.armaa_counterShieldScript]: data.scripts.weapons.armaa_counterShieldScript")
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (0, 2))

    def test_the_toy_box_harpoon_built_without_a_combat_engine_is_noise(self) -> None:
        # ROADMAP-3 100.8: RC10-CTB5-20261226. Another failure of the same script is still the mod's error.
        harpoon = _STORE + "[data.scripts.weapons.CTBHarpoonGunEffect]: "
        counts = _counts(harpoon + 'Cannot invoke "com.fs.starfarer.api.combat.CombatEngineAPI.getElapsedInLastFrame()" because the return '
                         'value of "com.fs.starfarer.api.Global.getCombatEngine()" is null',
                         harpoon + 'Cannot invoke "com.fs.starfarer.api.combat.ShipAPI.getId()" because "ship" is null')
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (1, 1))

    def test_a_script_the_store_cannot_build_by_itself_is_noise_for_every_mod(self) -> None:
        # ROADMAP-3 104.50: RC10P-20261226-G10. The same class failing for another reason, or outside the store, is the mod's error.
        spawn = "data.scripts.world.CAPSCOSpawnPoint"
        counts = _counts(_STORE + f"[{spawn}]: {spawn}", _STORE + f'[{spawn}]: Cannot invoke "Object.toString()" because "x" is null',
                         f"50000 [main] ERROR {spawn}  - java.lang.InstantiationException: {spawn}")
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (2, 1))

    def test_new_game_plus_online_list_refusal_is_noise(self) -> None:
        # ROADMAP-3 104.53: RC10V-20261226-G2. Another answer, or another message with the same answer, still counts.
        head = "12687 [Thread-18] WARN  data.scripts.campaign.specialist.rules.UNGP_RulesManager  - "
        known = "Error loading rules' pick times, but it doesn't matter..."
        answer = "\njava.io.IOException: Server returned HTTP response code: {} for URL: https://example.invalid/list.txt"
        self.assertEqual(_counts(head + known + answer.format(401))["KNOWN-NOISE"], 1)
        self.assertEqual(_counts(head + known + answer.format(500), head + "Error loading rules" + answer.format(401))["KNOWN-NOISE"], 0)

    def test_other_plugin_init_errors_stay_mod_errors(self) -> None:
        counts = _counts(_STORE + "[data.scripts.submarkets.AS_FuelSiphonSubmarket]: Cannot invoke "
                         '"com.fs.starfarer.api.campaign.CargoAPI.addSpecial()" because "cargo" is null',
                         _STORE + '[data.scripts.shipsystems.example.dl_OtherSystem]: Cannot read field "maxDeployedDrones" '
                         'because "<local1>" is null',
                         _STORE + "[data.scripts.weapons.armaa_otherScript]: data.scripts.weapons.armaa_otherScriptHelper")
        self.assertEqual((counts["MOD-ERROR"], counts["KNOWN-NOISE"]), (3, 0))

    def test_a_factory_null_outside_plugin_init_stays_a_mod_error(self) -> None:
        counts = _counts("50000 [main] ERROR data.scripts.campaign.AS_Thing  - java.lang.NullPointerException: " + _FACTORY_NULL
                         + " at data.scripts.campaign.AS_Thing.advance")
        self.assertEqual(counts["KNOWN-NOISE"], 0)

    def test_a_fatal_printed_after_a_ruled_line_is_still_fatal(self) -> None:
        counts = _counts(_STORE + "[com.fs.starfarer.api.impl.campaign.submarkets.LocalResourcesSubmarketPlugin]: " + _FACTORY_NULL,
                         "java.lang.NoClassDefFoundError: data/scripts/Foo", "\tat data.scripts.Foo.bar(Foo.java:1)")
        self.assertEqual((counts["FATAL"], counts["KNOWN-NOISE"]), (1, 0))

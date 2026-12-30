"""`battle-scenario`: battles from a file instead of compiled Java (ROADMAP-3 128.2)."""
from __future__ import annotations

import contextlib
import io
import json
import re
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import battle_scenario as bs
from bridgeforge import duel_run
from bridgeforge.cli import main
from bridgeforge.rig_guard import RigRefused
from bridgeforge.run_manifest import RIG_STATE_FILE
from tests.support import link_dir, resolved_temp_dir, write_text as _write

SCENARIO = {"schema_version": 1, "kind": "battle-scenario", "subject": "Test system", "why": "does it help", "mods": ["lib", "tested"],
            "fleets": [{"name": "MIXED", "ships": ["eagle_Balanced", "odd_Name"]}, {"name": "GUNS", "ships": ["wolf_Hull"]}],
            "settings": [{"values": {"mark": "NONE"}}, {"values": {"mark": "ITU"}, "hullmods": ["targetingunit"]}, {"values": {"mark": "Lance"}, "adapter": "t.Adapter", "adapter_value": "Lance"}],
            "rounds": 2}


def _line(mark: str, left: float, enemy: float, fleet: str = "MIXED", more: str = "") -> str:
    return f"9 [Thread-3] INFO x.BfBattlePlugin - BF-BATTLE|BALANCE|mark={mark} fleet={fleet} kept=0.5 whole=1 left={left} enemy_left={enemy} seconds=90{more}\r"


class BattleScenarioTests(unittest.TestCase):
    def rig(self, root: Path) -> Path:
        core, rig = root / "core", root / "rig"
        _write(core / "data" / "variants" / "eagle_Balanced.variant", '{"hullId":"eagle","variantId":"eagle_Balanced"}')
        _write(core / "data" / "variants" / "nobody_Has.variant", '{"variantId":"another"}')
        _write(core / "data" / "hulls" / "wolf.ship", '{"hullId":"wolf"}')
        _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nTargeting,targetingunit\n#Old,oldunit\n")
        _write(core / "data" / "missions" / "ambush" / "icon.jpg", "icon")
        _write(rig / "mods" / "Lib" / "mod_info.json", '{"id": "lib",}')
        _write(rig / "mods" / "Tested" / "mod_info.json", '{"id": "tested", "dependencies": [{"id": "lib"}], "jars": ["jars/t.jar"]} # as the game allows')
        _write(rig / "mods" / "Tested" / "data" / "variants" / "deep" / "other.variant", '{"variantId": "odd_Name"}')
        (rig / "mods" / "Tested" / "jars").mkdir()
        with zipfile.ZipFile(rig / "mods" / "Tested" / "jars" / "t.jar", "w") as jar:
            jar.writestr("t/Adapter.class", b"x")
        _write(rig / "mods" / "enabled_mods.json", '{"enabledMods": ["lib", "somebody"]}')
        link_dir(core, rig / "starsector-core")
        return rig

    def scenario(self, root: Path, **changed: object) -> Path:
        path = root / "scenario.json"
        _write(path, json.dumps({**SCENARIO, **changed}))
        return path

    def test_a_scenario_the_rig_can_stage_is_read_with_its_defaults(self) -> None:
        with resolved_temp_dir() as root:
            read = bs.read_scenario(self.scenario(root), self.rig(root))
        self.assertEqual((read["speed"], read["settings"][0]["hullmods"], bs.battles(read)), (2, [], 12))

    def test_what_cannot_be_staged_is_named_all_at_once(self) -> None:
        fleets = [{"name": "A", "ships": ["eagle_Balanced", "nobody_Has", "nobody_Hull"]}]
        settings = [{"values": {"m": "a"}, "hullmods": ["oldunit"]}, {"values": {"m": "b"}, "adapter": "t.Other", "adapter_value": "x"}]
        with resolved_temp_dir() as root:
            rig = self.rig(root)
            for changed, whys in (({"fleets": fleets, "settings": settings}, ["no variant nobody_Has", "no variant nobody_Hull", "no hull mod oldunit", "no class t.Other"]), ({"mods": ["tested"]}, ["tested needs lib"]), ({"mods": ["lib", "tested", "gone"]}, ["gone is not in the rig"]),
                                  ({"rounds": 100}, ["1?200 battles|600 battles; at most 400"])):
                with self.subTest(changed), self.assertRaises(bs.ScenarioError) as raised:
                    bs.read_scenario(self.scenario(root, **changed), rig)
                for why in whys:
                    self.assertRegex(str(raised.exception), why)

    def test_a_wrong_file_is_refused_without_a_rig(self) -> None:
        none = {"values": {"mark": "NONE"}}
        cases = [({"speed": 9}, "speed must be from"), ({"rounds": True}, "rounds must be"), ({"rounds": 1.5}, "rounds must be"), ({"extra": 1}, "unknown key extra"), ({"why": " "}, "why must be said"), ({"schema_version": 2}, "of version 1"), ({"mods": "lib"}, "list of mod ids"),
                 ({"fleets": [{"name": "TWO WORDS", "ships": ["a"]}]}, "one word"), ({"fleets": [{"name": "A", "ships": []}]}, "its ships"), ({"fleets": [{"name": "A", "ships": ["a"]}] * 2}, "same name"),
                 ({"settings": [none]}, "at least two"), ({"settings": [none, none]}, "same values"), ({"settings": [none, {"values": {"other": "x"}}]}, "same names"), ({"settings": [none, {"values": {"mark": "a b"}}]}, "single words"),
                 ({"settings": [none, {"values": {"left": "x"}}]}, "measured numbers"), ({"settings": [none, {"values": {"mark": "x"}, "adapter": "t.A"}]}, "belong together"), ({"settings": [none, {"values": {"mark": "x"}, "weapons": []}]}, "unknown key weapons")]
        with resolved_temp_dir() as root:
            for changed, why in cases:
                with self.subTest(why), self.assertRaisesRegex(bs.ScenarioError, why):
                    bs.read_scenario(self.scenario(root, **changed), None)

    def test_the_rig_is_lent_to_the_battles_and_given_back(self) -> None:
        with resolved_temp_dir() as root:
            rig = self.rig(root)
            listed = rig / "mods" / "enabled_mods.json"
            state, staged = rig / RIG_STATE_FILE, {"schema_version": 1, "candidates": {"somebody": {"working": "w", "workspace": "S"}}}
            _write(state, json.dumps(staged))
            before, seen = json.loads(listed.read_text(encoding="utf-8")), {}

            def run(at: Path, test_id: str, **options: object) -> dict:
                placed = at / "mods" / "bf-battle"
                seen.update(enabled=json.loads(listed.read_text(encoding="utf-8"))["enabledMods"], rounds=json.loads((placed / bs.CONFIG).read_text(encoding="utf-8"))["rounds"],
                            icon=(placed / "data" / "missions" / "bfbattle" / "icon.jpg").is_file(), mod=options["mod"].mod_id)
                self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["candidates"], {})
                with self.assertRaisesRegex(RigRefused, "not put back"):
                    bs.install(at, {**SCENARIO})
                log = at / "logs" / f"{test_id}.stdout.log"
                _write(log, "\n".join([_line("NONE", 0.5, 0.4), "1 x - BF-BATTLE|FAIL|controls-locked|eagle_Balanced\r"]))
                return {"problem": None, "log": str(log), "desktop": None}

            with mock.patch.object(duel_run, "run_duel", run):
                result = bs.play(rig, bs.read_scenario(self.scenario(root), rig), "T-1", bat="x.bat")
            self.assertEqual(seen, {"enabled": ["lib", "tested", "bf_battle"], "rounds": 2, "icon": True, "mod": "bf_battle"})
            self.assertEqual((result["planned"], len(result["battles"]), result["failures"]), (12, 1, ["controls-locked|eagle_Balanced"]))
            self.assertEqual((json.loads(listed.read_text(encoding="utf-8")), (rig / "mods" / "bf-battle").exists()), (before, False))
            self.assertEqual(json.loads(state.read_text(encoding="utf-8")), staged)
            with mock.patch.object(duel_run, "run_duel", side_effect=OSError("gone")), self.assertRaises(OSError):
                bs.play(rig, bs.read_scenario(self.scenario(root), rig), "T-2", bat="x.bat")
            self.assertEqual(json.loads(listed.read_text(encoding="utf-8")), before)
            self.assertFalse(bs.put_back(rig))
            with self.assertRaisesRegex(RigRefused, "holds no mod_info"):
                bs.install(rig, {**SCENARIO}, source=root / "nowhere")
            self.assertEqual((json.loads(listed.read_text(encoding="utf-8")), (rig / "mods" / bs.BEFORE).exists()), (before, False))

    def test_a_battle_cut_off_while_it_is_set_up_gives_the_rig_back(self) -> None:
        with resolved_temp_dir() as root:
            rig = self.rig(root)
            listed = rig / "mods" / "enabled_mods.json"
            before, write = listed.read_text(encoding="utf-8"), bs.atomic_write_text

            def cut(path: Path, text: str) -> None:
                write(path, text)
                if Path(path) == listed and bs.MOD_ID in text:
                    raise KeyboardInterrupt

            with mock.patch.object(bs, "atomic_write_text", cut), self.assertRaises(KeyboardInterrupt):
                bs.play(rig, bs.read_scenario(self.scenario(root), rig), "T-1", bat="x.bat")
            self.assertEqual((json.loads(listed.read_text(encoding="utf-8")), (rig / "mods" / bs.BEFORE).exists(), (rig / "mods" / bs.FOLDER).exists()), (json.loads(before), False, False))

    def test_a_list_staged_since_the_battles_is_not_replaced(self) -> None:
        with resolved_temp_dir() as root:
            rig = self.rig(root)
            listed, state = rig / "mods" / "enabled_mods.json", rig / RIG_STATE_FILE
            _write(state, json.dumps({"schema_version": 1, "candidates": {"somebody": {"workspace": "S"}}}))
            bs.install(rig, bs.read_scenario(self.scenario(root), rig))
            _write(listed, '{"enabledMods": ["another"]}')
            _write(state, json.dumps({"schema_version": 1, "candidates": {"another": {"workspace": "A"}}}))
            self.assertTrue(bs.put_back(rig))
            self.assertEqual(json.loads(listed.read_text(encoding="utf-8")), {"enabledMods": ["another"]})
            self.assertEqual(list(json.loads(state.read_text(encoding="utf-8"))["candidates"]), ["another"])
            self.assertFalse((rig / "mods" / bs.FOLDER).exists())

    def test_a_folder_that_cannot_be_deleted_yet_does_not_keep_the_list(self) -> None:
        with resolved_temp_dir() as root:
            rig = self.rig(root)
            listed = rig / "mods" / "enabled_mods.json"
            before = json.loads(listed.read_text(encoding="utf-8"))
            bs.install(rig, bs.read_scenario(self.scenario(root), rig))
            with mock.patch.object(bs, "safe_rmtree", side_effect=PermissionError("in use")), self.assertRaises(PermissionError):
                bs.put_back(rig)
            self.assertEqual(json.loads(listed.read_text(encoding="utf-8")), before)
            bs.put_back(rig)
            self.assertFalse((rig / "mods" / bs.FOLDER).exists())

    def test_what_an_adapter_adds_does_not_replace_what_was_measured(self) -> None:
        self.assertEqual(bs.read_battles(_line("Lance", 0.5, 0.25, more=" left=9 mark=other"))[0], {"values": {"mark": "Lance"}, "fleet": "MIXED", "lead": 0.25, "points": None})

    def test_settings_are_compared_with_the_first_and_chance_is_said(self) -> None:
        text = "\n".join([_line("NONE", 0.5 + n / 100, 0.5) for n in range(6)] + [_line("Lance", 0.9 + n / 100, 0.1, more=" turned=7") for n in range(6)] + [_line("ITU", 0.6, 0.5)])
        table = {(row["fleet"], row["setting"]): row for row in bs.compare(bs.read_battles(text), {"mark": "NONE"}, {"mark"})}
        self.assertEqual((table["all", "mark=Lance"]["gain"], table["all", "mark=Lance"]["differs"], table["all", "mark=Lance"]["won"]), (0.8, True, 6))
        self.assertEqual((table["MIXED", "mark=ITU"]["gain"], table["MIXED", "mark=ITU"]["differs"]), (0.075, None))
        self.assertIsNone(table["all", "mark=NONE"]["gain"])

    def test_the_command(self) -> None:
        def said(*words: object) -> tuple[int, str]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(["battle-scenario", *map(str, words)])
            return code, out.getvalue()

        with resolved_temp_dir() as root:
            path, log = self.scenario(root), root / "T.stdout.log"
            self.assertEqual(said("check", path)[0], 0)
            self.assertIn("without --rig", said("check", path)[1])
            self.assertEqual(said("check", root / "none.json")[0], 2)
            _write(log, _line("NONE", 0.5, 0.4) + "\n" + _line("Lance", 0.9, 0.1))
            code, text = said("summary", path, log)
            self.assertEqual(code, 0)
            self.assertRegex(text, re.compile(r"^all +mark=Lance +1 +1 +\+0\.80 +\+0\.70$", re.MULTILINE))
            code, text = said("summary", path, log, log)
            self.assertEqual(code, 2)
            self.assertIn("named twice", text)
            played = {"problem": None, "planned": 2, "battles": bs.read_battles(log.read_text(encoding="utf-8")), "log": "l", "failures": [], "desktop": None}
            rig = self.rig(root)
            for change, code in (({}, 0), ({"planned": 3}, 1), ({"failures": ["x"]}, 1), ({"problem": "stuck"}, 1)):
                with self.subTest(change), mock.patch("bridgeforge.cmd_battle_scenario.play", return_value={**played, **change}) as run:
                    self.assertEqual(said("play", path, "T-1", "--rig", rig, "--first-round", "4")[0], code)
                    self.assertEqual(run.call_args.args[1]["first_round"], 4)


class BattleModTests(unittest.TestCase):
    def test_the_mod_and_the_command_agree(self) -> None:
        """The mod reads the keys the command writes, and logs the numbers the command knows."""
        source = (bs.SOURCE / "data" / "scripts" / "bfbattle" / "BfBattlePlugin.java").read_text(encoding="utf-8")
        read = set(re.findall(r'(?:get\w+|has)\("(\w+)"\)', source))
        self.assertLessEqual(read, bs._KEYS | bs._SETTING_KEYS | {"name", "ships"})
        self.assertLessEqual({"first_round", "rounds", "battle_seconds", "real_minutes", "speed", "fleets", "settings", "values", "hullmods"}, read)
        logged = set(re.findall(r'append\(" ?(\w+)=', source)) | set(re.findall(r" (\w+)=", " ".join(re.findall(r'append\("([^"]*)"\)', source))))
        self.assertEqual(logged, bs.RESULTS)
        self.assertIn(f'LABEL = "{bs.LABEL}"', source)
        self.assertEqual(json.loads((bs.SOURCE / "mod_info.json").read_text(encoding="utf-8"))["id"], bs.MOD_ID)


if __name__ == "__main__":
    unittest.main()

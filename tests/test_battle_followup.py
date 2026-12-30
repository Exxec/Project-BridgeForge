"""ROADMAP-3 109.1: the next battle is planned for what a run left open, and only for that; what no battle can show goes to a person."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.probe import battle_followup
from bridgeforge.probe.battle_followup import plan, plan_lines
from bridgeforge.probe.fix_coverage import FixCoverageError
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_fix_coverage import CONFIG, RAN, CoverageFixture, _jar, _line

HULLS = ("a", "b", "c", "d", "e")
SYSTEMS = {"s_a": "p.Fix", "s_b": "p.Fix", "s_c": "p.Fix", "s_d": "p.Other", "s_e": "p.Other"}


def _use(system: str, started: int, ended: int) -> str:
    return _line("combat-system", "INFO", system, f"started={started} ended={ended}")


class Fixture(CoverageFixture):
    """The FSF ExtendPack case (RC10USE-20261225-G8): one changed class is the script of three ship systems. One ran to its end, one started and
    was never seen to end, one was aboard and unused. Two more ships carry something else."""

    CONFIG = {**CONFIG, "variants": {f"h_{n}": f"{n}_Std" for n in HULLS}, "combat_seconds": 60.0}
    LOG = RAN + "".join(_line("combat-deployment", "INFO", f"h_{n}", f"hull=h_{n} owner=0") for n in HULLS) + _use("s_a", 1, 1) + _use("s_b", 1, 0)

    def fsf(self, root: Path) -> Path:
        ws = root / "Ws"
        for tree in (ws / "original" / "M", ws / "working"):
            _write(tree / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            _write(tree / "data/hulls/ship_data.csv", "id,name,system id,hints\n" + "".join(f"h_{n},{n},s_{n},\n" for n in HULLS))
            _write(tree / "data/weapons/weapon_data.csv", "id,name,range\nw_a,A,100\n")
            _write(tree / "data/shipsystems/ship_systems.csv", "id,name,active,cooldown\n" + "".join(f"{s},S,1,5\n" for s in SYSTEMS))
            for n in HULLS:
                _write(tree / f"data/variants/{n}_Std.variant", json.dumps({"variantId": f"{n}_Std", "hullId": f"h_{n}", "weaponGroups": [{"weapons": {"WS1": "w_a"} if n == "a" else {}}]}))
            for system, script in SYSTEMS.items():
                _write(tree / f"data/shipsystems/{system}.system", json.dumps({"id": system, "statsScript": script}))
            _jar(tree / "jars/m.jar", {f"p/{n}.class": "1" for n in ("Fix", "Fix$Inner", "Other", "Alone")})
        return ws

    def change(self, ws: Path, **classes: str) -> Path:
        _jar(ws / "working/jars/m.jar", {f"p/{n}.class": classes.get(n.replace("$", "_"), "1") for n in ("Fix", "Fix$Inner", "Other", "Alone")})
        return ws


class PlanTests(Fixture):
    def test_the_done_system_is_left_alone_and_the_other_two_get_what_each_lacks(self) -> None:
        with resolved_temp_dir() as root:
            result = plan(self.change(self.fsf(root), Fix="2"), self.LOG, self.CONFIG)
        self.assertEqual({target["id"]: (target["state"], target["needs"], target["ships"]) for target in result["targets"]},
                         {"s_a": ("DONE", [], []), "s_b": ("STARTED_ONLY", ["end"], ["h_b as b_Std"]), "s_c": ("NOT_SEEN", ["start", "end"], ["h_c as c_Std"])})
        self.assertEqual((result["state"], result["human"]), ("PLANNED", []))
        for battle in result["attempts"]:
            self.assertLessEqual({"h_b", "h_c"}, battle["variants"].keys())
            self.assertEqual(battle["variants"]["h_b"], "b_Std")
        text = "\n".join(plan_lines(result))
        self.assertIn("done   system s_a: left alone", text)
        self.assertIn("needs  system s_b (end): it started and was never seen to end; on h_b as b_Std", text)

    def test_attempts_differ_last_longer_and_repeat_with_the_same_seed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Fix="2")
            first, again, other = (plan(ws, self.LOG, self.CONFIG, seed=seed, attempts=4) for seed in (7, 7, 8))
        self.assertEqual(first, again)
        self.assertEqual([battle["seed"] for battle in first["attempts"]], [7, 8, 9, 10])
        self.assertEqual([battle["combat_seconds"] for battle in first["attempts"]], [120, 180, 240, 300])
        self.assertEqual(len({battle["fingerprint"] for battle in first["attempts"]}), 4)
        self.assertNotEqual(first["attempts"][0]["seed"], other["attempts"][0]["seed"])

    def test_a_battle_that_would_be_the_same_is_planned_once(self) -> None:
        with resolved_temp_dir() as root:
            result = plan(self.change(self.fsf(root), Fix="2"), self.LOG, {**self.CONFIG, "combat_seconds": 300.0}, attempts=5)
        self.assertEqual(len(result["attempts"]), 1)  # three other ships, all of them in each battle, and no longer time

    def test_the_company_is_chosen_by_the_seed(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(battle_followup, "COMPANY", 1):
            ws = self.change(self.fsf(root), Fix="2")
            seen = {frozenset(plan(ws, self.LOG, self.CONFIG, seed=seed, attempts=1)["attempts"][0]["variants"]) for seed in range(12)}
        self.assertEqual(seen, {frozenset({"h_b", "h_c", extra}) for extra in ("h_a", "h_d", "h_e")})

    def test_nothing_is_planned_when_everything_was_seen(self) -> None:
        with resolved_temp_dir() as root:
            result = plan(self.change(self.fsf(root), Fix="2"), self.LOG + _use("s_b", 1, 1) + _use("s_c", 2, 1), self.CONFIG)
        self.assertEqual((result["state"], result["attempts"], result["human"]), ("COMPLETE", [], []))

    def test_a_weapon_must_fire_and_a_ship_must_be_in_a_battle(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,A,200\n")
            _write(ws / "working/data/variants/d_Std.variant", '{"variantId": "d_Std", "hullId": "h_d", "fluxVents": 5}')
            aboard = RAN + _line("combat-deployment", "INFO", "h_a", "hull=h_a owner=0")
            result = plan(ws, aboard, self.CONFIG)
            fired = plan(ws, aboard + _line("combat-weapons", "INFO", "combat", "w_a"), self.CONFIG)
        self.assertEqual({t["id"]: (t["needs"], t["ships"]) for t in result["targets"]}, {"w_a": (["fire"], ["h_a as a_Std"]), "d_Std": (["deploy"], ["h_d as d_Std"])})
        self.assertEqual({t["id"]: t["needs"] for t in fired["targets"]}, {"w_a": [], "d_Std": ["deploy"]})

    def test_a_loadout_the_probe_does_not_use_is_added_when_no_other_carries_it(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/variants/e_Alt.variant", '{"variantId": "e_Alt", "hullId": "h_e", "weaponGroups": [{"weapons": {"WS1": "w_b"}}]}')
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,5\n")
            with mock.patch.object(battle_followup, "COMPANY", 99):
                result = plan(ws, self.LOG, self.CONFIG)
        self.assertEqual(result["targets"][0]["ships"], ["h_e as e_Alt"])
        ships = result["attempts"][0]
        self.assertEqual((ships["variants"]["h_e"], ships["extra_loadouts"]), ("e_Alt", {"e_Std": "h_e"}))

    def test_other_mods_of_the_same_group_are_not_called_up(self) -> None:
        with resolved_temp_dir() as root:
            config = {**self.CONFIG, "variants": {**self.CONFIG["variants"], "h_other": "other_Std"}}
            result = plan(self.change(self.fsf(root), Fix="2"), self.LOG, config)
        self.assertTrue(all("h_other" not in battle["variants"] for battle in result["attempts"]))

    def test_a_class_a_weapon_names_must_be_seen_firing_and_a_person_decides_the_rest(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Alone="2")
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/weapons/w_a.wpn", '{"id": "w_a", "onHitEffect": "p.Alone"}')
            open_run = plan(ws, self.LOG, self.CONFIG)
            fired = plan(ws, self.LOG + _line("combat-weapons", "INFO", "combat", "w_a"), self.CONFIG)
        self.assertEqual([(t["kind"], t["id"], t["needs"], t["ships"]) for t in open_run["targets"]], [("weapon", "w_a", ["fire"], ["h_a as a_Std"])])
        self.assertEqual((fired["state"], [row["item"] for row in fired["human"]]), ("NEEDS_HUMAN", ["class p.Alone"]))

    def test_what_a_fighter_or_a_module_carries_is_aboard_its_ship(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/hulls/wing_data.csv", "id,variant,range\nwing_x,fx_Std,1\n")
                _write(tree / "data/variants/fx_Std.variant", '{"variantId": "fx_Std", "hullId": "h_fx", "weaponGroups": [{"weapons": {"WS1": "w_f"}}]}')
                _write(tree / "data/variants/mod_Std.variant", '{"variantId": "mod_Std", "hullId": "h_mod", "weaponGroups": [{"weapons": {"WS1": "w_m"}}]}')
                _write(tree / "data/variants/d_Std.variant", '{"variantId": "d_Std", "hullId": "h_d", "wings": ["wing_x"]}')
                _write(tree / "data/variants/e_Std.variant", '{"variantId": "e_Std", "hullId": "h_e", "modules": [{"WS9": "mod_Std"}]}')
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,A,100\nw_f,F,5\nw_m,M,5\n")
            result = plan(ws, self.LOG, self.CONFIG)
        self.assertEqual({t["id"]: t["ships"] for t in result["targets"]}, {"w_f": ["h_d as d_Std"], "w_m": ["h_e as e_Std"]})

    def test_an_extra_loadout_of_the_first_run_counts_as_deployed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/variants/e_Alt.variant", '{"variantId": "e_Alt", "hullId": "h_e", "weaponGroups": [{"weapons": {"WS1": "w_b"}}]}')
                _write(tree / "data/variants/e_Odd.variant", '{"variantId": "e_Odd", "hullId": "h_e", "weaponGroups": [{"weapons": {"WS1": "w_b"}}]}')
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,A,100\nw_b,B,5\n")
            result = plan(ws, self.LOG, {**self.CONFIG, "extra_loadouts": {"e_Alt": "h_e"}})
        self.assertEqual(result["targets"][0]["ships"], ["h_e as e_Alt"])

    def test_a_changed_text_asks_for_no_battle(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,Another name,100\n")
            result = plan(ws, RAN, self.CONFIG)
        self.assertEqual((result["state"], result["targets"], result["items"]), ("COMPLETE", [], []))

    def test_no_battle_is_shorter_than_the_first(self) -> None:
        with resolved_temp_dir() as root:
            result = plan(self.change(self.fsf(root), Fix="2"), self.LOG, {**self.CONFIG, "combat_seconds": 400.0}, attempts=1)
        self.assertEqual(result["attempts"][0]["combat_seconds"], 400)


class PersonTests(Fixture):
    def _human(self, ws: Path, log: str | None = None) -> dict[str, str]:
        result = plan(ws, log or self.LOG, self.CONFIG)
        self.assertEqual(result["state"], "NEEDS_HUMAN")
        self.assertEqual(result["attempts"], [])
        return {row["item"]: row["why"] for row in result["human"]}

    def test_a_person_is_told_what_to_play(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Alone="2")
            _write(ws / "working/data/hullmods/hull_mods.csv", "id,name,script\nracer,Racer,p.Alone\n")
            self.assertIn("data/hullmods/hull_mods.csv names it", self._human(ws)["class p.Alone"])
        self.assertIn("play the mission dara_shiptests", battle_followup._why_not("class", "data.missions.dara_shiptests.MissionDefinition", {}))

    def test_a_class_nothing_runs(self) -> None:
        with resolved_temp_dir() as root:
            self.assertIn("no ship system runs it", self._human(self.change(self.fsf(root), Alone="2"))["class p.Alone"])

    def test_a_class_a_system_names_for_something_else_than_its_effect(self) -> None:
        """Its AI class: the system can run without it (the player's own ship), so a use shows nothing about it."""
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Alone="2")
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/shipsystems/s_a.system", '{"id": "s_a", "statsScript": "p.Fix", "aiScript": "p.Alone"}')
            self.assertIn("s_a.system names it", self._human(ws)["class p.Alone"])

    def test_a_system_too_short_to_see(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Other="2")
            _write(ws / "original/M/data/shipsystems/ship_systems.csv", "id,name,active,cooldown\ns_d,S,0,0\ns_e,S,0,0\n")
            _write(ws / "working/data/shipsystems/ship_systems.csv", "id,name,active,cooldown\ns_d,S,0,0\ns_e,S,0,0\n")
            self.assertIn("within a frame", self._human(ws)["system s_d"])

    def test_a_weapon_on_no_ship(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            _write(ws / "working/data/weapons/weapon_data.csv", "id,name,range\nw_a,A,100\nw_z,Z,5\n")
            self.assertIn("no ship of the mod", self._human(ws)["weapon w_z"])

    def test_an_inner_class_whose_system_ran_is_still_not_shown(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.change(self.fsf(root), Fix_Inner="2")
            self.assertIn("inner class", self._human(ws, self.LOG + _use("s_b", 1, 1) + _use("s_c", 1, 1))["class p.Fix"])


class CommandTests(Fixture):
    def _run(self, root: Path, *more: str, drift: str | None = None, staged: str | None = None, log: str = "T-1") -> tuple[int, str, str]:
        from bridgeforge import run_manifest
        from bridgeforge.cli import main

        ws, rig = self.change(self.fsf(root), Fix="2"), root / "rig"
        (rig / "logs/T-1.stdout.log").unlink(missing_ok=True)
        _write(rig / f"logs/{log}.stdout.log", self.LOG)
        inputs = {"config": json.dumps(self.CONFIG).encode()}
        with (mock.patch.object(run_manifest, "run_inputs", return_value=inputs), mock.patch.object(run_manifest, "read_manifest", return_value={}),
              mock.patch.object(battle_followup, "not_the_run", return_value=drift), mock.patch.object(battle_followup, "not_staged", return_value=staged),
              contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said):
            return main(["probe-group", "followup", str(ws), "T-1", "--rig", str(rig), *more]), out.getvalue(), said.getvalue()

    def test_it_prints_the_plan_and_binds_it_to_the_log(self) -> None:
        with resolved_temp_dir() as root:
            code, text, _said = self._run(root, "--json", "--seed", "3", "--attempts", "1")
        result = json.loads(text)
        self.assertEqual((code, result["test_id"], result["attempts"][0]["seed"], len(result["attempts"]), len(result["log_sha256"])), (0, "T-1", 3, 1, 64))

    def test_a_run_of_other_files_and_no_attempts_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            code, text, said = self._run(root, drift="the working copy has changed since the run")
            self.assertEqual((code, text), (2, ""))
            self.assertIn("has changed since the run", said)
            with self.assertRaises(FixCoverageError):
                battle_followup.followup(root / "Ws", root / "rig", "T-1", attempts=0)

    def test_other_files_on_the_rig_no_log_and_no_mod_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            self.assertIn("were not this", self._run(root, staged="the files on the rig were not this working copy's")[2])
            self.assertIn("no log", self._run(root, log="T-other")[2])
            with self.assertRaisesRegex(FixCoverageError, "no working copy with a mod id"):
                battle_followup.followup(root / "nothing", root / "rig", "T-1")


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.2: the faults the review of live/, rig/ and probe/ found. Each test fails on the code as it was."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
from unittest import mock

from bridgeforge.live.live_ledger import last_runs, read_runs
from bridgeforge.live.live_run import _mission_ids
from bridgeforge.live.live_trust import archive_gate, live_status
from bridgeforge.probe.probe_config import PROFILE_FILE, _hull_inventory, build_probe_config, retire_profile
from bridgeforge.probe.class_sweep import class_sweep
from bridgeforge.probe.probe_expectations import BOUNTY_FILE, MAX_BOUNTIES, bounty_ids
from bridgeforge.probe.probe_record import group_report
from bridgeforge.regress import _attention, _judge_row
from bridgeforge.rig import rig_prefs
from bridgeforge.rig.rig_doctor import _check_real_install_saves_untouched
from bridgeforge.rig.rig_reset import apply_reset, plan_reset
from bridgeforge.run_manifest import ManifestError, milestones_of, prepare_run
from tests.bound_runs import COMBAT, COMBAT_DEFINED, bound_run
from tests.support import resolved_temp_dir
from tests.test_group_accept import OK, PREFIX, _Fixture

THROWN = PREFIX + ("BF-PROBE|0.2.9|submarket-stock|FAIL|some_market/mod_sub|updateCargoPrePlayerInteraction threw "
                   "java.lang.NullPointerException: null")


class RecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())

    def fixture(self, lines: list[str]) -> _Fixture:
        return _Fixture(self.root, lines)

    def test_a_battle_the_game_only_defined_is_not_combat(self) -> None:
        for lines, fought in (([COMBAT_DEFINED], False), ([COMBAT_DEFINED, COMBAT.splitlines()[1]], False), ([COMBAT], True)):
            log = self.root / "x.stdout.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertEqual(fought, milestones_of(log, None)["combat"], lines)

    def test_accept_stops_when_a_planned_round_never_started(self) -> None:
        def record(second_round: bool) -> dict:
            root = self.root / str(second_round)
            root.mkdir()
            fixture = _Fixture(root, [OK])
            start, end = COMBAT.splitlines()[1:]
            rounds = [COMBAT_DEFINED.replace("round 1 of 1", "round 1 of 2"), start, end, COMBAT_DEFINED.replace("round 1 of 1", "round 2 of 2")]
            (fixture.rig / "logs" / "GRP-A.manifest.json").unlink()
            fixture.rig, fixture.log = bound_run(root, {"mod_a": fixture.queue / "A", "mod_b": fixture.queue / "B"}, "GRP-A",
                                                 [*fixture.log.read_text(encoding="utf-8").splitlines(), *rounds, *([start, end] if second_round else [])],
                                                 rig=fixture.rig, kind="live", expected=("main_menu", "combat"))
            return fixture.record(accept=True, note="n")

        unfought = record(False)
        self.assertEqual([], unfought["recorded"])
        self.assertIn("never started for round(s) 2", unfought["stopped"]["why"])
        self.assertEqual(["A", "B"], record(True)["recorded"])

    def test_a_stopped_accept_does_not_open_the_archive_gate(self) -> None:
        fixture = self.fixture([OK, THROWN])
        shutil.copytree(fixture.a, fixture.queue / "A" / "original" / "A")
        self.assertEqual([], fixture.record(accept=True, note="n")["recorded"])
        self.assertNotEqual("CURRENT", live_status(fixture.queue / "A")["status"])
        self.assertFalse(archive_gate(fixture.queue / "A")["allowed"])

    def test_a_plain_record_stops_on_the_same_findings(self) -> None:
        fixture = self.fixture([OK, THROWN])
        self.assertEqual([], fixture.record()["recorded"])
        self.assertNotEqual("CURRENT", live_status(fixture.queue / "A")["status"])

    def test_a_plain_record_of_an_unbound_run_validates_nothing(self) -> None:
        fixture = self.fixture([OK])
        (fixture.rig / "logs" / "GRP-A.manifest.json").unlink()
        fixture.record()
        self.assertIn("Not a validation", fixture.report("A"))
        self.assertNotIn("LIVE_VALIDATED", fixture.report("A"))

    def test_a_plain_record_claims_only_what_the_log_shows(self) -> None:
        fixture = self.fixture([OK])
        fixture.record()
        self.assertIn("LIVE_VALIDATED", fixture.report("A"))
        self.assertIn("The log shows: main menu, campaign load", fixture.report("A"))
        self.assertNotIn("combat", fixture.report("A").split("The log shows")[1])

    def test_a_longer_test_id_does_not_hide_a_shorter_one(self) -> None:
        fixture = self.fixture([OK])
        report = fixture.a / "reports" / "REVIVAL_REPORT.md"
        report.write_text("# r\n\n## Live run GRP-A2 (2026-10-13, x)\n\nREADY_FOR_LIVE_TEST\n", encoding="utf-8")
        fixture.record(accept=True, note="n")
        self.assertIn("## Live run GRP-A (", fixture.report("A"))

    def test_regress_names_a_group_whose_fail_lines_no_member_owns(self) -> None:
        fixture = self.fixture([OK, THROWN])
        report = group_report(fixture.log, fixture.config, mods_dir=fixture.rig / "mods")
        row = {"group": 1, "live": {"verdict": "LIVE_DONE"}, "summary": ""}
        _judge_row(row, report, fixture.log)
        self.assertEqual(["FAIL lines no member owns"], [item["why"] for item in _attention([row])])

    def test_a_content_parity_check_that_threw_is_not_a_pass(self) -> None:
        for check in ("content-parity", "gene-expression"):
            with self.subTest(check):
                root = self.root / check
                root.mkdir()
                fixture = _Fixture(root, [OK, PREFIX + f"BF-PROBE|0.3.11|{check}|FAIL|{check}|java.lang.IllegalStateException: x"])
                report = group_report(fixture.log, fixture.config, mods_dir=fixture.rig / "mods")
                self.assertEqual({"UNCLEAR"}, {v["verdict"] for v in report["members"].values()})

    def test_a_later_fail_of_the_same_files_takes_the_pass_back(self) -> None:
        fixture = self.fixture([OK])
        fixture.record(accept=True, note="n")
        self.assertEqual("CURRENT", live_status(fixture.queue / "A")["status"])
        runs = fixture.queue / "A" / "reports" / "live_runs.jsonl"
        row = json.loads(runs.read_text(encoding="utf-8").splitlines()[-1])
        with runs.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**row, "test_id": "OTHER", "verdict": "FAIL", "shipped_sha256": "other files"}) + "\n")
        self.assertEqual("CURRENT", live_status(fixture.queue / "A")["status"])
        with runs.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**row, "test_id": "LATER", "verdict": "FAIL"}) + "\n")
        self.assertEqual(("CONTRADICTED", "LATER"), tuple(live_status(fixture.queue / "A")[k] for k in ("status", "failed_by")))
        with runs.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**row, "test_id": "AGAIN"}) + "\n")
        self.assertEqual("CURRENT", live_status(fixture.queue / "A")["status"])

    def test_a_lost_line_after_the_last_pass_is_not_current(self) -> None:
        from bridgeforge.archive import _live_line

        fixture = self.fixture([OK])
        fixture.record(accept=True, note="n")
        runs = fixture.queue / "A" / "reports" / "live_runs.jsonl"
        passed = runs.read_bytes()
        runs.write_bytes(b'{"test_id": "OLD", "ver\n' + passed)  # before the PASS: whatever it said, these files passed since
        self.assertEqual("CURRENT", live_status(fixture.queue / "A")["status"])
        runs.write_bytes(passed + b'{"test_id": "LATER", "verdict": "FAI')
        status = live_status(fixture.queue / "A")
        self.assertEqual("UNREADABLE", status["status"])
        self.assertIn("live_runs.jsonl", status["reason"])
        self.assertIn("cannot be read", _live_line(fixture.queue / "A"))


class RigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())

    def test_the_ledger_orders_one_day_by_time(self) -> None:
        (self.root / "_live").mkdir()
        for test_id, verdict, at in (("G2", "PASS", "2026-12-28T10:00:00+00:00"), ("G10", "FAIL", "2026-12-28T12:00:00+00:00")):
            (self.root / "_live" / f"{test_id}.json").write_text(json.dumps(
                {"test_id": test_id, "date": "2026-12-28", "recorded_at": at, "members": [{"mod_id": "m", "verdict": verdict}]}), encoding="utf-8")
        entry = last_runs(read_runs(self.root))["m"]
        self.assertEqual(("G10", True), (entry["last_run"]["test_id"], entry["attention"]))

    def test_a_saves_baseline_of_another_install_compares_nothing(self) -> None:
        for name in ("nine", "ten"):
            (self.root / name / "saves").mkdir(parents=True)
        (self.root / "nine" / "saves" / "a.xml").write_text("x", encoding="utf-8")
        baseline = self.root / "baseline.json"
        _check_real_install_saves_untouched(self.root, self.root / "nine", baseline, True)
        self.assertEqual("SKIPPED", _check_real_install_saves_untouched(self.root, self.root / "ten", baseline, False)["status"])
        self.assertEqual("PASS", _check_real_install_saves_untouched(self.root, self.root / "nine", baseline, False)["status"])

    def test_the_mission_list_skips_the_rows_the_game_skips(self) -> None:
        missions = self.root / "data" / "missions"
        missions.mkdir(parents=True)
        (missions / "mission_list.csv").write_text("mission\nreal_one\n#old_one\n", encoding="utf-8")
        self.assertEqual(["real_one"], _mission_ids(str(self.root)))

    def test_a_leftover_profile_is_put_aside(self) -> None:
        self.assertIsNone(retire_profile(self.root))
        (self.root / PROFILE_FILE).write_text("apply = every-load\n", encoding="utf-8")
        self.assertEqual("apply = every-load\n", retire_profile(self.root).read_text(encoding="utf-8"))
        self.assertFalse((self.root / PROFILE_FILE).exists())

    def test_vanilla_rows_come_from_the_core_the_probe_runs_on(self) -> None:
        for folder, special, goods in (("mod", "mine\nvanilla_item\n", "ore2\nfood\n"), ("core", "vanilla_item\n", "food\n")):
            campaign = self.root / folder / "data" / "campaign"
            campaign.mkdir(parents=True)
            (campaign / "special_items.csv").write_text("id\n" + special, encoding="utf-8")
            (campaign / "commodities.csv").write_text("id\n" + goods, encoding="utf-8")
        (self.root / "mod" / "mod_info.json").write_text('{"id": "m"}', encoding="utf-8")
        config = build_probe_config(self.root / "mod", vanilla_core=self.root / "core")
        self.assertEqual((["mine"], ["ore2"]), (config["content_special_items"], config["mod_commodities"]))

    def test_rig_reset_refuses_a_rig_a_run_owns(self) -> None:
        fixture = _Fixture(self.root, [OK])
        plan = plan_reset(fixture.rig)
        apply_reset(fixture.rig, plan)
        prepare_run(fixture.rig, "GRP-NEXT", "campaign", targets=[], expected=[])
        with self.assertRaises(ManifestError):
            apply_reset(fixture.rig, plan)

    def test_the_rig_is_released_when_a_step_before_the_start_fails(self) -> None:
        from bridgeforge import launch

        with mock.patch.object(launch, "release_manifest") as release:
            with self.assertRaises(OSError), launch.released_on_error(self.root, "T", self.root / "x.bat"):
                raise OSError("listing the preference names failed")
            with launch.released_on_error(self.root, "T", self.root / "x.bat"):
                pass
        release.assert_called_once()



class LeftoverTests(unittest.TestCase):
    """106.5: what the pilot left."""

    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())
        self.kept = rig_prefs.kept_file(self.root)
        self.store: dict[str, str] = {"resolution": "2048x1152"}
        self.enterContext(mock.patch.object(rig_prefs, "pref_names", return_value=[]))
        self.enterContext(mock.patch.object(rig_prefs, "read_prefs", side_effect=lambda names: {n: self.store.get(n) for n in names}))
        self.enterContext(mock.patch.object(rig_prefs, "write_prefs", side_effect=self._write))

    def _write(self, values: dict[str, str | None]) -> None:
        self.store = {k: v for k, v in {**self.store, **values}.items() if v is not None}

    def _killed_run(self) -> None:
        run = rig_prefs.pinned_launcher_prefs(rig_prefs.LIVE_PINNED, self.kept)
        run.__enter__()
        content = self.kept.read_bytes()
        run.__exit__(None, None, None)  # close the generator, then put back what a killed process leaves
        self.kept.write_bytes(content)
        self.store = dict(rig_prefs.LIVE_PINNED)

    def test_the_next_run_gives_back_what_a_killed_one_left_pinned(self) -> None:
        self._killed_run()
        with rig_prefs.pinned_launcher_prefs(rig_prefs.LIVE_PINNED, self.kept):
            self.assertEqual(rig_prefs.LIVE_PINNED, self.store)
        self.assertEqual(({"resolution": "2048x1152"}, False), (self.store, self.kept.exists()))

    def test_a_value_the_owner_set_since_is_kept(self) -> None:
        self._killed_run()
        self.store["resolution"] = "2560x1440"
        rig_prefs.restore_leftover(self.kept)
        self.assertEqual({"resolution": "2560x1440"}, self.store)

    def test_rig_reset_gives_them_back_too(self) -> None:
        (self.root / "fixture").mkdir()
        fixture = _Fixture(self.root / "fixture", [OK])
        self._killed_run()
        shutil.copy2(self.kept, rig_prefs.kept_file(fixture.rig))
        apply_reset(fixture.rig, plan_reset(fixture.rig))
        self.assertEqual(({"resolution": "2048x1152"}, False), (self.store, rig_prefs.kept_file(fixture.rig).exists()))

    def test_an_unreadable_jar_and_dropped_bounties_are_named(self) -> None:
        (self.root / "mod_info.json").write_text('{"id": "m", "jars": ["jars/m.jar"]}', encoding="utf-8")
        (self.root / "jars").mkdir()
        (self.root / "jars" / "m.jar").write_bytes(b"not a jar")
        bounties = self.root / BOUNTY_FILE
        bounties.parent.mkdir(parents=True)
        bounties.write_text(json.dumps({f"b{n:02}": {} for n in range(MAX_BOUNTIES + 1)}), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual([], class_sweep(self.root))
            self.assertEqual(MAX_BOUNTIES, len(bounty_ids(self.root)))
        self.assertIn("m.jar cannot be read", said.getvalue())
        self.assertIn("not checked: b20", said.getvalue())

    def test_a_fighter_in_a_subfolder_is_not_planned_as_a_ship(self) -> None:
        hulls = self.root / "data" / "hulls"
        (hulls / "fighters").mkdir(parents=True)
        (hulls / "ship_data.csv").write_text("name,id,hints\nF,f_hull,\nS,s_hull,\n", encoding="utf-8")
        (hulls / "fighters" / "f.ship").write_text('{"hullId": "f_hull", "hullSize": "FIGHTER"}', encoding="utf-8")
        (hulls / "fighters" / "s.ship").write_text('{"hullId": "s_hull", "hullSize": "FIGHTER"}', encoding="utf-8")
        (hulls / "s.ship").write_text('{"hullId": "s_hull", "hullSize": "CRUISER"}', encoding="utf-8")
        self.assertEqual(["s_hull"], _hull_inventory(self.root))


if __name__ == "__main__":
    unittest.main()

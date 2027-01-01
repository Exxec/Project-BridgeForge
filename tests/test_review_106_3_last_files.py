"""ROADMAP-3 106.3, the files no review had read yet (2027-01-01): one good case beside each fault."""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge import live_queue, regress
from bridgeforge.atlas.atlas_jar import GAME_IDS, _argument_fact
from bridgeforge.baseline import accept_findings, remove_findings
from bridgeforge.bytecode.class_code import Rewrites, differences
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE
from bridgeforge.escalation.escalation_queue import rule
from bridgeforge.escalation.escalation_revoke import revoke_ruling
from bridgeforge.escalation.new_damage import added_damage
from bridgeforge.jsonl_log import append_record
from bridgeforge.live.queue_preview import preview
from bridgeforge.live.run_queue import LOCK_FOLDER
from bridgeforge.portfolio import output_lease
from bridgeforge.probe.probe_config import build_probe_config
from bridgeforge.probe.probe_missions import mission_fleet_refs
from bridgeforge.probe.strict_exit import NEEDS_PERSON_EXIT, all_passed, finish, only_findings
from bridgeforge.research.research_runs import gates_for
from bridgeforge.research.research_terms import Matcher
from bridgeforge.run_manifest import OWNER_FILE
from bridgeforge.scan.scan_mission_variants import mission_fleet_references
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_escalation_revoke import _accepted, _key, _queue
from tests.test_escalation_sheet import FINDING
from tests.test_research_evidence import gate, make_repo
from tests.test_review_106_3_bytecode import _WithBench
from tests.test_review_106_3_scan_code import _of, _scan

MISSION = "package data.missions.m;\npublic class MissionDefinition { void defineMission(MissionDefinitionAPI api) { %s } }"
ADD = 'api.addToFleet(FleetSide.PLAYER, %s, FleetMemberType.%s, "x", false);'


class UnfoughtRoundTests(unittest.TestCase):
    """A battle that never started leaves every member at PASS."""

    def _report(self, *missing: int, verdict: str = "PASS") -> dict:
        return {"members": {"a": {"verdict": verdict, "failures": [], "crashes": []}}, "unattributed": [], "content_ids_ran": True,
                "combat_rounds": {"planned": 2, "missing": list(missing)}}

    def test_a_report_with_a_round_that_never_started_is_no_pass_and_no_finding(self) -> None:
        self.assertTrue(all_passed(self._report()))
        self.assertTrue(only_findings(self._report(verdict="FAIL")))
        self.assertFalse(all_passed(self._report(2)))
        self.assertFalse(only_findings(self._report(2, verdict="FAIL")))
        args = argparse.Namespace(json=False, strict=True, probe_group_command="report")
        self.assertEqual([finish(args, r) for r in (self._report(), self._report(verdict="FAIL"), self._report(2), self._report(2, verdict="FAIL"))], [0, NEEDS_PERSON_EXIT, 1, 1])

    def test_a_queue_and_a_regression_pass_name_the_group(self) -> None:
        row = {"group": 1, "live": {"verdict": "LIVE_DONE"}, "verdicts": {"a": "PASS"}}
        self.assertFalse(live_queue._needs_a_look(row, False))
        self.assertTrue(live_queue._needs_a_look({**row, "rounds_missing": [2]}, False))
        with resolved_temp_dir() as root:
            log = root / "x.log"
            log.write_text("", encoding="utf-8")
            for missing, told in (((), []), ((1, 2), ["the battle never started for round(s) 1, 2"])):
                with self.subTest(missing):
                    judged: dict = {"group": 1, "live": {"verdict": "LIVE_DONE"}, "summary": ""}
                    regress._judge_row(judged, self._report(*missing), log)
                    self.assertEqual([found["why"] for found in regress._attention([judged])], told)

    def test_the_queue_keeps_the_rounds_of_the_report(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / live_queue.CONFIG_RELATIVE, "{}")
            row: dict = {}
            live = mock.Mock(verdict="LIVE_DONE", stage="done", detail="", log=str(root / "x.log"), prepatcher=None, desktop=None, interruption=None)
            with mock.patch("bridgeforge.probe.last_pass_mods.told", return_value=[]):
                live_queue._run_group(row, {}, 1, root, root, "T", None, False, lambda *_a, **_k: live, lambda *_a: None, lambda *_a: self._report(2), lambda *_a: {})
        self.assertEqual(row["rounds_missing"], [2])


class MissionMemberTests(unittest.TestCase):
    """The probe looks up what the scanner reads."""

    def test_the_probe_reads_src_and_random_pickers_and_leaves_out_what_nobody_can_start(self) -> None:
        picker = 'flags.add("drawn"); String flag = (String) flags.pick(); ' + ADD % ("flag", "SHIP") + ' more.add("cast"); ' + ADD % ("(String) more.pick()", "SHIP")
        with resolved_temp_dir() as root:
            for name, body in (("src/data/missions/one", ADD % ('"in_src"', "SHIP")), ("data/missions/two", picker), ("data/missions/off", ADD % ('"unlisted"', "SHIP")),
                               ("data/missions/game", ADD % ('"of_the_games_mission"', "FIGHTER_WING"))):
                _write(root / "mod" / name / "MissionDefinition.java", MISSION % body)
            listed = root / "mod" / "data" / "missions" / "mission_list.csv"
            self.assertEqual(mission_fleet_refs(root / "mod")["ship"], ["cast", "drawn", "in_src", "unlisted"])  # no list: it may be a mission of the game
            _write(listed, "mission\none\ntwo\n")
            _write(root / "core" / "data" / "missions" / "mission_list.csv", "mission\ngame\n")
            self.assertEqual(mission_fleet_refs(root / "mod"), {"ship": ["cast", "drawn", "in_src"], "wing": []})
            self.assertEqual(mission_fleet_refs(root / "mod", root / "core")["wing"], ["of_the_games_mission"])
            self.assertIn("cast", mission_fleet_references(root / "mod"))
            _write(root / "mod" / "mod_info.json", json.dumps({"id": "m", "name": "m", "version": "1", "gameVersion": "0.98.5a"}))
            self.assertEqual(build_probe_config(root / "mod", vanilla_core=root / "core")["mission_fleets"]["wing"], ["of_the_games_mission"])

    def test_a_wing_without_the_usual_ending_is_a_wing_in_a_jar_too(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.scan.scan_mission_variants.compiled_mission_members",
                                                     return_value=[("jars/m.jar!data/missions/m/MissionDefinition.class", name, False) for name in ("drones", "ship")]):
            files = {"data/hulls/wing_data.csv": "id,variant\ndrones,d\n", "data/missions/mission_list.csv": "mission\nm\n"}
            found = _of(_scan(root, files, core={"data/variants/x.variant": "{}"}), "mission-variant-not-defined")
            self.assertEqual(mission_fleet_refs(root / "mod"), {"ship": ["ship"], "wing": ["drones"]})
        self.assertEqual([f.evidence[0] for f in found], ["SHIP:ship"])


class PreviewTests(unittest.TestCase):
    def test_the_rig_of_another_run_is_told_unless_the_queue_gives_it_back(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "rig" / "logs" / OWNER_FILE, '{"run_id": "OTHER"}')
            (root / "rig" / "mods").mkdir()
            _write(root / "plan.json", json.dumps({"rig": str(root / "rig"), "runs": [{"id": "A", "command": [sys.executable]}]}))
            for row, told in (({"step": "done", "result": "PASSED"}, True), ({"step": "played", "result": "FAILED", "cut_off": False}, True),
                              ({"step": "played", "result": "FAILED", "cut_off": True}, False), ({"step": "started"}, False)):
                with self.subTest(row), mock.patch("bridgeforge.live.queue_preview._saved", return_value={"A": row}), \
                        mock.patch("bridgeforge.live.queue_preview.queue._refuse_changed"):
                    stops = preview(root / "plan.json", root / "out.json", state=root / "state")["stops"]
                    self.assertEqual(any("belongs to run OTHER" in stop for stop in stops), told)

    def test_another_queue_at_work_is_told(self) -> None:
        with resolved_temp_dir() as root:
            (root / "rig" / "mods").mkdir(parents=True)
            _write(root / "plan.json", json.dumps({"rig": str(root / "rig"), "runs": [{"id": "A", "command": [sys.executable]}]}))
            lock = root / "state" / LOCK_FOLDER
            lock.mkdir(parents=True)
            with output_lease(lock):
                busy = preview(root / "plan.json", root / "out.json", state=root / "state")["stops"]
            free = preview(root / "plan.json", root / "out.json", state=root / "state")["stops"]
        self.assertIn("another run queue is at work on this machine", busy)
        self.assertNotIn("another run queue is at work on this machine", free)


class DerivedRulingTests(unittest.TestCase):
    def _revoked_twice(self, root: Path, accept_again: bool, account: bool = True) -> set[str]:
        """What mod B still accepts after its derived ruling fell, a person accepted the finding anew, and the ruling it came from fell too."""
        source = rule(_queue(root, "A"), FINDING, accept=True, reason="as authored")
        queue = _queue(root, "B")
        key = _key("B")
        accept_findings(queue / "B" / "working", [key], "as authored")
        derived = {"date": "2026-12-01", "id": "R-derived", "ruling": "accept", "finding": FINDING, "reason": "as authored", "mods": ["B"], "baseline_keys": {"B": [key]},
                   "derived_from": [source["id"]]}
        append_record(queue / RULINGS_FILE, derived)
        if account:
            revoke_ruling(queue, "R-derived", "wrong for B")
            self.assertEqual(_accepted(queue, "B"), set())
        else:  # as the code before 106.3 wrote it
            append_record(queue / RULINGS_FILE, {"date": "2026-12-02", "revokes": "R-derived", "reason": "wrong for B"})
            remove_findings(queue / "B" / "working", [key])
        if accept_again:
            accept_findings(queue / "B" / "working", [key], "looked at it")
        revoke_ruling(queue, source["id"], "wrong after all")
        self.assertEqual(_accepted(queue, "A"), set())
        return _accepted(queue, "B")

    def test_a_newer_acceptance_survives_the_fall_of_the_ruling_it_replaced(self) -> None:
        for accept_again, account, held in ((True, True, {_key("B")}), (False, True, set()), (True, False, {_key("B")}), (False, False, set())):
            with self.subTest(accept_again=accept_again, account=account), resolved_temp_dir() as root:
                self.assertEqual(self._revoked_twice(root, accept_again, account), held)


class GateEvidenceTests(unittest.TestCase):
    def _label(self, evidence: list[str], runs: list[dict], members: dict[str, str] | None = None) -> str:
        with resolved_temp_dir() as root:
            _write(root / "logs" / "a.log", "x")
            if members:
                _write(root / "In operation" / "_live" / "GROUP.json", json.dumps({"test_id": "GROUP", "members": [{"mod_id": m, "verdict": v} for m, v in members.items()]}))
            repo = make_repo(root, [gate("g", "PASS", "zapper", evidence)])
            return gates_for(repo, Matcher(("zapper",)), {"casemod"}, root, runs)["gates"][0]["label"]

    def test_the_latest_record_of_a_run_decides_and_a_failed_one_stands_against_the_rest(self) -> None:
        def run(day: int, verdict: str) -> dict:
            return {"test_id": "RUN", "version": "1", "verdict": verdict, "date": f"2026-12-0{day}"}

        self.assertEqual(self._label(["RUN"], [run(1, "FAIL"), run(2, "PASS")]), "VALIDATED")
        self.assertEqual(self._label(["RUN"], [run(2, "FAIL"), run(1, "PASS")]), "STATIC")
        self.assertEqual(self._label(["logs/a.log", "RUN"], [run(2, "FAIL")]), "STATIC")
        self.assertEqual(self._label(["logs/a.log", "logs"], []), "VALIDATED")

    def test_another_members_pass_is_not_this_mods(self) -> None:
        self.assertEqual(self._label(["GROUP"], [], {"other": "PASS", "third": "FAIL"}), "STATIC")
        self.assertEqual(self._label(["GROUP"], [], {"other": "PASS", "third": "PASS"}), "VALIDATED")


class SmallReadingTests(unittest.TestCase):
    def test_a_mods_own_constant_is_not_read_as_an_id_of_the_game(self) -> None:
        facts = [_argument_fact("industry", "adds", "m.jar", "addIndustry", ("field", owner + "Industries", "HEAVYINDUSTRY")).id for owner in (GAME_IDS, "my/mod/")]
        self.assertEqual(facts, ["heavyindustry", "<dynamic>"])

    def test_a_risen_count_and_a_new_file_are_told_in_words_a_person_can_read(self) -> None:
        def told(before: list[str], after: list[str]) -> list[str]:
            old, new = ([{"id": "x", "file": "", "classification": "REVIEW", "evidence": evidence}] for evidence in (before, after))
            return added_damage(old, new)[0]["worse"]

        self.assertEqual(told(["gun (1 file(s): a)"], ["gun (2 file(s): a, c)"]), ["gun (2 file(s)): 2, 1 before", "gun in c"])
        self.assertEqual(told(["gun (1 file(s))"], ["gun (1 file(s))", "gun (3 file(s))"]), ["gun (3 file(s)): listed 2 times, 1 before"])
        self.assertEqual(told(["gun (5 file(s))", "gun (1 file(s))"], ["gun (5 file(s))", "gun (2 file(s))"]), ["gun (2 file(s)): 2, 1 before"])


class SweepScriptTests(unittest.TestCase):
    """The new-check skill's sweep."""

    def setUp(self) -> None:
        path = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "bridgeforge-new-check" / "scripts" / "sweep_check.py"
        spec = importlib.util.spec_from_file_location("sweep_check", path)
        assert spec is not None and spec.loader is not None
        self.sweep = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "path", list(sys.path)):
            spec.loader.exec_module(self.sweep)

    def test_a_folder_without_a_mod_is_named(self) -> None:
        with resolved_temp_dir() as root, redirect_stderr(io.StringIO()) as said:
            _write(root / "W" / "original" / "M" / "mod_info.json", "{}")
            _write(root / "W" / "working" / "M" / "readme.txt", "x")
            found = self.sweep.copies(root)
        self.assertEqual([kind for kind, _, _ in found], ["original"])
        self.assertIn(f"{Path('W') / 'working'}: no mod in it", said.getvalue())
        self.assertNotIn(str(Path("W") / "original"), said.getvalue())

    def test_a_sweep_written_over_the_one_it_is_compared_with_still_compares(self) -> None:
        class _Pool:
            def __init__(self, _jobs: int) -> None: ...
            def __enter__(self): return self
            def __exit__(self, *_exc) -> None: ...
            def submit(self, *_args) -> mock.Mock: return mock.Mock(result=lambda: [["new-finding", "high", "HIGH", ["e"]]])

        with resolved_temp_dir() as root, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as said:
            _write(root / "In operation" / "W" / "working" / "mod_info.json", "{}")
            _write(root / "out.json", json.dumps([["working", "W", "old-finding", "high", "HIGH", ["e"]]]))
            out = str(root / "out.json")
            with mock.patch.object(sys, "argv", ["sweep_check.py", out, "a:b", "--core", str(root), "--compare", out]), mock.patch.object(self.sweep, "ProcessPoolExecutor", _Pool), \
                    mock.patch.object(self.sweep, "as_completed", list), mock.patch("bridgeforge.paths.data_root", return_value=root):
                self.assertEqual(self.sweep.main(), 0)
        self.assertRegex(said.getvalue(), r"GONE .*old-finding")
        self.assertRegex(said.getvalue(), r"NEW .*new-finding")


class AuthoredTextTests(_WithBench):
    def test_a_text_the_author_made_is_not_taken_for_javacs(self) -> None:
        source = ("package p; public class C {{ Object f; Object[] l = new Object[1]; void put(Object o) {{}}"
                  " Object go(Object o, String s) {{ String t = \"n\" + {}; {} }} }}")
        for plain in ("put({}); return t;", "f = {}; return t;", "l[0] = {}; return t;", "return {};", "Object k = {}; return k + t;"):
            with self.subTest(plain):
                # The other method makes one value less into text and joins one more, so that counting them does not tell the two apart.
                made, bare = (self.bench.build({"p/C.java": source.format(joined, plain.format(value))}) for joined, value in (("s", "String.valueOf(o)"), ("(Object) s", "o")))
                self.assertIn("p/C.class", differences(self.jdk.javap, {"p/C.class": (made["p/C.class"], bare["p/C.class"])}, Rewrites()))


if __name__ == "__main__":
    unittest.main()

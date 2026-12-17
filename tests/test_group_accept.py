"""ROADMAP item 73 G5: `probe-group record --accept` records through accept_run and carries only covered findings."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.group_accept import assess_group, context_of, split_uncovered
from bridgeforge.live.live_accept import accept_run
from bridgeforge.probe.probe_config import build_probe_config
from bridgeforge.run_manifest import read_manifest
from bridgeforge.probe.probe_group import ProbeGroupError, merge_configs
from bridgeforge.probe.probe_record import record_group
from tests.bound_runs import bound_run
from tests.support import resolved_temp_dir
from tests.test_probe_group import _workspace

PREFIX = "9 [Thread-2] INFO  com.bridgeforge.probe.ProbeLog  - "
MENU = "100 [Thread-8] INFO  sound.H  - Playing music with id [miscallenous_main_menu.ogg]"
LOAD = "150 [Thread-2] INFO  com.fs.starfarer.campaign.save.CampaignGameManager  - Loading C:\\rig\\saves\\save_Test_1..."
OK = PREFIX + "BF-PROBE|0.2.9|content-ids|OK|all-content|checked=2 failed=0"
FAIL_A = PREFIX + "BF-PROBE|0.2.9|content-ids|FAIL|variant:hull_a_Std|broken"
FAIL_B = PREFIX + "BF-PROBE|0.2.9|content-ids|FAIL|variant:hull_b_Std|broken"


class _Fixture:
    def __init__(self, root: Path, log_lines: list[str], names: str = "AB") -> None:
        self.queue = root / "In operation"
        working = {f"mod_{n.lower()}": _workspace(self.queue, n, f"mod_{n.lower()}", f"hull_{n.lower()}") for n in names}
        self.a, self.b = working["mod_a"], working["mod_b"]
        self.config = merge_configs([build_probe_config(w) for w in working.values()])
        self.rig, self.log = bound_run(root, {m: self.queue / n for m, n in zip(working, names)}, "GRP-A", [MENU, LOAD, *log_lines],
                                       core_build="0.98.5a-RC7")

    def record(self, **kwargs):
        return record_group(self.log, self.config, self.queue, self.rig, test_id="GRP-A", today="2026-10-14", **kwargs)

    def report(self, name: str) -> str:
        return (self.queue / name / "working" / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8")

    def accept_standing(self, name: str, check: str, subject: str, reason: str) -> None:
        path = self.queue / name / "working" / "reports" / "probe_accepted.json"
        path.write_text(json.dumps({"accepted": [{"check": check, "subject": subject, "reason": reason}]}), encoding="utf-8")


class AcceptRecordTests(unittest.TestCase):
    def test_a_clean_group_is_recorded_through_accept_run_with_the_note(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            result = fx.record(accept=True, note="ran New Game and a day")
            run = json.loads((fx.queue / "_live" / "GRP-A.json").read_text(encoding="utf-8"))
            report_a = fx.report("A")
        self.assertEqual(result["recorded"], ["A", "B"])
        self.assertIsNone(result["stopped"])
        self.assertIn("## Live run GRP-A (2026-10-14, 0.98.5a-RC7 rig)", report_a)
        self.assertIn("Owner's account: ran New Game and a day", report_a)
        self.assertNotIn("## Live probe run", report_a)
        self.assertEqual(sorted(m["workspace"] for m in run["members"]), ["A", "B"])  # the group record was not replaced by a one-member one

    def test_a_plain_record_names_the_rigs_build_and_not_the_owner(self) -> None:
        # 96.5 A1: the heading said "RC8 rig" on the 0.98.5a-RC7 rig, and the body credited the owner with runs the harness played.
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            fx.record()
            report_a = fx.report("A")
        self.assertIn("## Live probe run GRP-A (group run, 0.98.5a-RC7 rig)", report_a)
        self.assertIn("The run started a New Game, played one in-game day and the probe combat mission.", report_a)
        self.assertNotIn("Owner ran", report_a)

    def test_accept_needs_a_note(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            with self.assertRaises(ProbeGroupError):
                fx.record(accept=True)

    def test_a_fail_line_an_earlier_standing_acceptance_covers_is_carried(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, FAIL_A])
            fx.accept_standing("A", "content-ids", "variant:hull_a_Std", "hidden faction builds no patrol")
            result = fx.record(accept=True, note="played")
            report_a = fx.report("A")
        self.assertEqual(result["recorded"], ["A", "B"])
        self.assertIn("carried from earlier acceptance of the same mod version: hidden faction builds no patrol", report_a)

    def test_a_content_parity_line_every_id_of_which_is_accepted_is_carried(self) -> None:
        # ROADMAP-3 93.26: per-id acceptances cover the probe's per-mod content-parity line (Tania, G4B-LIVE-0985a-20261117).
        parity = PREFIX + "BF-PROBE|0.3.2|content-parity|FAIL|mod=mod_a|kind=hulls missing 1/2: hull_x"
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, parity])
            fx.accept_standing("A", "content-parity", "hulls:hull_x", "a CSV row with no .ship file")
            result = fx.record(accept=True, note="played")
            report_a = fx.report("A")
        self.assertEqual(result["recorded"], ["A", "B"])
        self.assertIn("carried from earlier acceptance of the same mod version: a CSV row with no .ship file", report_a)

    def test_a_content_parity_line_with_an_id_not_accepted_leaves_that_member_out(self) -> None:
        parity = PREFIX + "BF-PROBE|0.3.2|content-parity|FAIL|mod=mod_a|kind=hulls missing 0/2: hull_x,hull_y"
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, parity])
            fx.accept_standing("A", "content-parity", "hulls:hull_x", "a CSV row with no .ship file")
            result = fx.record(accept=True, note="played")
            report_a = fx.report("A")
        self.assertEqual(result["recorded"], ["B"])
        self.assertIsNone(result["stopped"])
        self.assertEqual([(i["workspace"], i["uncovered_probe_fail"]) for i in result["left_out"]], [("A", ["content-parity|mod=mod_a"])])
        self.assertNotIn("Live run", report_a)

    def test_a_fail_line_nothing_covers_leaves_out_only_its_member(self) -> None:
        # 98.23 (m): one member's uncovered line stopped the whole group (re-archiving 15 mods, 2026-11-27).
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, FAIL_A, FAIL_B])
            fx.accept_standing("A", "content-ids", "variant:hull_a_Std", "known")
            result = fx.record(accept=True, note="played")
            report_a, report_b = fx.report("A"), fx.report("B")
            remembered = (fx.queue / "A" / "reports" / "live_accepted.jsonl").read_text(encoding="utf-8")
        self.assertEqual(result["recorded"], ["A"])
        self.assertEqual(result["left_out"], [{"mod_id": "mod_b", "workspace": "B", "uncovered_probe_fail": ["content-ids|variant:hull_b_Std"],
                                               "uncovered_caught_exceptions": []}])
        self.assertIn("Live run GRP-A", report_a)
        self.assertIn("Not accepted here: the findings of B, left out of this record (1 probe FAIL line(s)", report_a)
        self.assertNotIn("Live run", report_b)
        # never remembered as accepted for A: a later run must not carry B's line through A's record
        self.assertIn("content-ids|variant:hull_a_Std", remembered)
        self.assertNotIn("hull_b_Std", remembered)

    def test_three_members_one_uncovered_records_the_other_two(self) -> None:
        fail_c = PREFIX + "BF-PROBE|0.2.9|content-ids|FAIL|variant:hull_c_Std|broken"
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, fail_c], names="ABC")
            result = fx.record(accept=True, note="played")
            report_c = fx.report("C")
        self.assertEqual(result["recorded"], ["A", "B"])
        self.assertIsNone(result["stopped"])
        self.assertEqual([i["workspace"] for i in result["left_out"]], ["C"])
        self.assertEqual(result["left_out"][0]["uncovered_probe_fail"], ["content-ids|variant:hull_c_Std"])
        self.assertIn("left out: content-ids|variant:hull_c_Std", " ".join(s["archive"] for s in result["skipped"]))
        self.assertNotIn("Live run", report_c)

    def test_a_key_only_a_left_out_members_acceptance_covers_leaves_its_owner_out_too(self) -> None:
        # A is left out for its own line; B's line is covered only by A's standing acceptance, which no recorded member may use.
        fail_c = PREFIX + "BF-PROBE|0.2.9|content-ids|FAIL|variant:hull_c_Std|broken"
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, FAIL_A, FAIL_B, fail_c], names="ABC")
            fx.accept_standing("A", "content-ids", "variant:hull_b_Std", "A's word on B's variant")
            fx.accept_standing("C", "content-ids", "variant:hull_c_Std", "C's own")
            result = fx.record(accept=True, note="played")
            report_c = fx.report("C")
        self.assertIsNone(result["stopped"])
        self.assertEqual(result["recorded"], ["C"])
        self.assertEqual([(i["workspace"], i["uncovered_probe_fail"]) for i in result["left_out"]],
                         [("A", ["content-ids|variant:hull_a_Std"]), ("B", ["content-ids|variant:hull_b_Std"])])
        self.assertIn("C's own", report_c)
        self.assertNotIn("A's word", report_c)

    def test_three_members_all_covered_record_as_before(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, FAIL_A], names="ABC")
            fx.accept_standing("A", "content-ids", "variant:hull_a_Std", "known")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], ["A", "B", "C"])
        self.assertIsNone(result["stopped"])
        self.assertEqual(result["left_out"], [])

    def test_a_fail_line_no_member_owns_still_stops_the_group(self) -> None:
        stray = PREFIX + "BF-PROBE|0.2.9|content-ids|FAIL|variant:nobody_Std|broken"
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, stray], names="ABC")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], [])
        self.assertEqual(result["stopped"]["uncovered_probe_fail"], ["content-ids|variant:nobody_Std"])

    def test_a_remembered_acceptance_covers_the_same_version_only(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, FAIL_A])
            accept_run(fx.queue / "A", fx.log, test_id="GRP-A", note="first run", accept_findings="harmless, checked by hand",
                       mods_dir=fx.rig / "mods", today="2026-10-01", write_record=False, rig=fx.rig)
            kept = (fx.queue / "A" / "reports" / "live_accepted.jsonl").read_text(encoding="utf-8")
            context = context_of(read_manifest(fx.rig, "GRP-A"))
            same = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"], context=context)
            other = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"], context={**context, "probe_config_sha256": "changed"})
            info = fx.queue / "A" / "working" / "mod_info.json"
            info.write_text(json.dumps({"id": "mod_a", "gameVersion": "0.98a-RC8", "version": "2.0"}), encoding="utf-8")
            newer = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"], context=context)
        self.assertIn("content-ids|variant:hull_a_Std", kept)
        self.assertEqual(same["uncovered_keys"], [])
        self.assertIn("harmless, checked by hand", same["reason"])
        self.assertEqual(newer["uncovered_keys"], ["content-ids|variant:hull_a_Std"])
        self.assertEqual(other["uncovered_keys"], ["content-ids|variant:hull_a_Std"])  # same version, other circumstances: not carried

    def test_a_log_without_the_main_menu_is_refused_by_accept_run_and_stops(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            fx.log.write_text(OK + "\n", encoding="utf-8")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], [])
        self.assertIn("main_menu", " ".join(result["stopped"]["problems"]))


class SplitUncoveredTests(unittest.TestCase):
    """98.23 (m): uncovered caught exceptions go to the member whose frame threw; the rest stop the group as before."""

    def _carry(self, groups: list[dict]) -> dict:
        return {"keys": [], "caught": len(groups), "uncovered_keys": [], "uncovered_caught": True, "caught_groups": groups,
                "entries": [], "reason": None}

    def test_caught_exceptions_of_one_member_leave_it_out(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            split = split_uncovered(self._carry([{"exception": "java.lang.NullPointerException", "first_frame": "at b.X.y(X.java:1)",
                                                  "suspect": "b", "involved": ["b"]}]), {"a": [], "b": []}, tested)
        self.assertEqual(list(split["left_out"]), ["b"])
        self.assertEqual(split["left_out"]["b"]["uncovered_caught_exceptions"], ["java.lang.NullPointerException at at b.X.y(X.java:1)"])
        self.assertEqual(split["kept_caught"], 0)
        self.assertFalse(split["unattributed_caught"])
        self.assertIsNone(split["reason"])

    def test_a_caught_exception_no_member_threw_stays_the_groups(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            split = split_uncovered(self._carry([{"exception": "java.lang.RuntimeException", "first_frame": "", "suspect": None}]),
                                    {"a": [], "b": []}, tested)
        self.assertEqual(split["left_out"], {})
        self.assertTrue(split["unattributed_caught"])

    def test_a_left_out_members_covered_caught_exceptions_are_not_given_to_the_others(self) -> None:
        # Review of 0dd95527: A left out for a key kept its 2 caught exceptions, covered by A's own waiver, in B's record.
        context = {"probe_config_sha256": "x"}
        groups = [{"exception": f"java.lang.E{i}", "first_frame": f"at a.X.m{i}", "suspect": "a", "involved": ["a"]} for i in (1, 2)]
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            (tested["a"] / "reports" / "live_accepted.jsonl").parent.mkdir(parents=True, exist_ok=True)
            (tested["a"] / "reports" / "live_accepted.jsonl").write_text(json.dumps(
                {"test_id": "OLD", "version": "", "keys": [], "caught_distinct": 2, "reason": "A's two NPEs", "context": context}) + "\n",
                encoding="utf-8")
            entries = [{"keys": set(), "caught": 2, "reason": "A's two NPEs", "source": "A OLD"}]
            carry = {"keys": ["content-ids|variant:hull_a_Std"], "caught": 2, "uncovered_keys": ["content-ids|variant:hull_a_Std"],
                     "uncovered_caught": False, "caught_groups": groups, "entries": entries, "reason": None}
            split = split_uncovered(carry, {"a": ["content-ids|variant:hull_a_Std|broken"], "b": []}, tested, context=context)
        self.assertEqual(list(split["left_out"]), ["a"])
        self.assertEqual(len(split["left_out"]["a"]["uncovered_caught_exceptions"]), 2)
        self.assertEqual(split["kept_caught"], 0)
        self.assertFalse(split["unattributed_caught"])
        self.assertIsNone(split["reason"])

    def test_a_stack_through_two_members_has_no_single_owner_and_stops(self) -> None:
        # B's loose script calls A's jar, which throws: the suspect is A, but B is on the stack too.
        group = {"exception": "java.lang.NullPointerException", "first_frame": "at a.Api.call", "suspect": "a", "involved": ["a", "b"]}
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            alone = split_uncovered(self._carry([group]), {"a": [], "b": []}, tested)
            with_key = split_uncovered({**self._carry([group]), "keys": ["content-ids|variant:hull_a_Std"], "uncovered_caught": False,
                                        "uncovered_keys": ["content-ids|variant:hull_a_Std"]},
                                       {"a": ["content-ids|variant:hull_a_Std|broken"], "b": []}, tested,
                                       group_members={"a": {"variants": ["hull_a_Std"]}, "b": {"variants": ["hull_b_Std"]}})
        self.assertEqual(alone["left_out"], {})
        self.assertTrue(alone["unattributed_caught"])
        self.assertEqual(list(with_key["left_out"]), ["a"])
        self.assertTrue(with_key["unattributed_caught"])  # A is left out and the trace runs through A: the group stops

    def test_a_content_id_two_members_define_has_no_single_owner(self) -> None:
        # group_report gives a shared id (an addon overriding a base variant) to the first member listed.
        key = "content-ids|variant:hull_x_Std"
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            split = split_uncovered({"keys": [key], "caught": 0, "uncovered_keys": [key], "uncovered_caught": False, "caught_groups": [],
                                     "entries": [], "reason": None},
                                    {"a": [key + "|broken"], "b": []}, tested,
                                    group_members={"a": {"variants": ["hull_x_Std"]}, "b": {"variants": ["hull_x_Std", "hull_b_Std"]}})
        self.assertEqual(split["left_out"], {})
        self.assertEqual(split["unattributed_keys"], [key])


class RecordExitCodeTests(unittest.TestCase):
    def test_record_exits_non_zero_when_a_member_was_left_out(self) -> None:
        import contextlib
        import io
        from unittest import mock

        from bridgeforge.cli import main

        result = {"schema_version": 1, "mode": "PROBE_GROUP_RECORD", "test_id": "G1", "probe_version": "0.2.9", "recorded": ["A"],
                  "archived": [], "skipped": [], "stopped": None, "left_out": [{"mod_id": "mod_b", "workspace": "B",
                  "uncovered_probe_fail": ["content-ids|variant:hull_b_Std"], "uncovered_caught_exceptions": []}]}
        codes = []
        out = io.StringIO()
        with resolved_temp_dir() as root:
            for left_out in (result["left_out"], []):
                with mock.patch("bridgeforge.run_manifest.run_inputs", return_value={"config": b"{}", "enabled": [], "source": "test"}), \
                        mock.patch("bridgeforge.probe.probe_record.record_group", return_value={**result, "left_out": left_out}), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    codes.append(main(["probe-group", "record", "G1", "--queue", str(root), "--rig", str(root)]))
        self.assertEqual(codes, [1, 0])
        self.assertIn("LEFT OUT B (mod_b): no acceptance covers content-ids|variant:hull_b_Std", out.getvalue())


if __name__ == "__main__":
    unittest.main()

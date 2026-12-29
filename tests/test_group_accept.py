"""ROADMAP item 73 G5: `probe-group record --accept` records through accept_run and carries only covered findings."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.group_accept import assess_group, context_of, split_uncovered, sweep_artefact_keys
from bridgeforge.live.live_accept import accept_run, caught_id, remember_accepted
from bridgeforge.log_triage import triage_log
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


WHC1_CLASSES = [("org.widehorizons.campaign.customstart.WHBlackProjectStart", "exerelin/campaign/customstart/CustomStart"),
                 ("org.widehorizons.dev.WHCommand", "org/lazywizard/console/BaseCommand"),
                 ("org.widehorizons.dev.WHDiagRuntimeCommand", "org/lazywizard/console/BaseCommand")]


def _accept_all(fx: _Fixture, name: str, lines: list[tuple[str, str]]) -> None:
    path = fx.queue / name / "working" / "reports" / "probe_accepted.json"
    path.write_text(json.dumps({"accepted": [{"check": check, "subject": subject, "reason": f"accepted {subject}"}
                                             for check, subject in lines]}), encoding="utf-8")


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
        self.assertIn("The log shows: main menu, campaign load, content ids.", report_a)  # 106.2: only what the log holds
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

    def test_whc1_core_left_out_for_its_classes_takes_its_layout_and_summary_lines_and_content_is_recorded(self) -> None:
        # 100.21: RC10-WHC1-0985a-20261218's FAIL lines (A = Wide Horizons Core, B = Content). Core's class-sweep lines are not
        # accepted here, so Core is left out; its accepted mod-systems and Hybrasil Echo lines then cover nothing, and before the
        # fix `_key_owner` gave them and class-sweep|all-classes to no one, so the whole record stopped.
        fails = ["content-parity|FAIL|mod=mod_a|kind=systems missing 0/1: Hybrasil Echo",
                 "campaign-layout|FAIL|system:Hybrasil Echo|the mod creates this system but it is not in the sector",
                 "campaign-layout|FAIL|type:wh_dark_star_02|in 1 system(s) the mod did not create (no procgen weight: should not happen): [Zykra]",
                 "campaign-layout|FAIL|type:wh_dark_star_01|in 1 system(s) the mod did not create (no procgen weight: should not happen): [Ulmar]",
                 "campaign-layout|FAIL|mod-systems|systems expected=1 missing=1; mod body types=3 counts={wh_dark_star_01=1, wh_dark_star_02=1}",
                 *[f"class-sweep|FAIL|{name}|java.lang.NoClassDefFoundError: {parent}" for name, parent in WHC1_CLASSES],
                 "class-sweep|FAIL|all-classes|loaded=134 failed=3"]
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *(PREFIX + "BF-PROBE|0.3.6|" + line for line in fails)])
            fx.config["group_members"]["mod_a"]["classes"] = [name for name, _ in WHC1_CLASSES] + ["org.widehorizons.WideHorizonsModPlugin"]
            fx.config["content_parity"] = {"mod_a": {"systems": ["Hybrasil Echo"]},
                                           "mod_b": {"planet_types": ["wh_dark_star_01", "wh_dark_star_02", "wh_static_neutron_star"]}}
            _accept_all(fx, "A", [("campaign-layout", "system:Hybrasil Echo"), ("campaign-layout", "mod-systems"),
                                  ("content-parity", "systems:Hybrasil Echo")])
            _accept_all(fx, "B", [("campaign-layout", "type:wh_dark_star_01"), ("campaign-layout", "type:wh_dark_star_02")])
            result = fx.record(accept=True, note="played")
            report_b = fx.report("B")
        self.assertIsNone(result["stopped"])
        self.assertEqual(result["recorded"], ["B"])
        self.assertEqual([item["workspace"] for item in result["left_out"]], ["A"])
        self.assertEqual(sorted(result["left_out"][0]["uncovered_probe_fail"]),
                         sorted(["campaign-layout|mod-systems", "campaign-layout|system:Hybrasil Echo", "class-sweep|all-classes",
                                 "content-parity|mod=mod_a", *(f"class-sweep|{name}" for name, _ in WHC1_CLASSES)]))
        self.assertIn("Live run GRP-A", report_b)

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

    def test_a_refused_run_names_the_members_own_problem(self) -> None:  # 104.22: the list was empty
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            for name in ("A", "B"):
                (fx.queue / name / "working" / "data" / "late.csv").write_text("id\n", encoding="utf-8")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], [])
        self.assertIn("mod_a: the working copy changed after the run was prepared", result["stopped"]["problems"])


SANDBOX = "java.lang.SecurityException: File access and reflection are not allowed to scripts."
MODULE_INFO = "java.lang.NoClassDefFoundError: module-info is not a class because access_flag ACC_MODULE is set"


class SweepArtefactTests(unittest.TestCase):
    """104.14: a `module-info` class-sweep line (not a class at all) needs no acceptance in record; a sandbox refusal still does,
    since the sweep loads through the game's own script loader (RC8-40). RC10LV-G25-0985a-20261221: Fast Engine Rendering."""

    def _fixture(self, root: Path, sweep: list[tuple[str, str]], summary: str) -> _Fixture:
        lines = [PREFIX + f"BF-PROBE|0.3.6|class-sweep|FAIL|{name}|{detail}" for name, detail in sweep]
        fx = _Fixture(root, [OK, *lines, PREFIX + f"BF-PROBE|0.3.6|class-sweep|FAIL|all-classes|{summary}"])
        fx.config["group_members"]["mod_a"]["classes"] = [name for name, _ in sweep] + ["org.mod.Plugin"]
        return fx

    def test_a_member_whose_only_sweep_failure_is_module_info_is_recorded(self) -> None:
        with resolved_temp_dir() as root:
            fx = self._fixture(root, [("module-info", MODULE_INFO)], "loaded=57 failed=1")
            result = fx.record(accept=True, note="played")
        self.assertIsNone(result["stopped"])
        self.assertEqual(result["left_out"], [])
        self.assertEqual(sorted(result["recorded"]), ["A", "B"])

    def test_a_sandbox_refusal_still_needs_an_acceptance(self) -> None:
        # The reviewer's case: an ordinary mod class touching java.lang.reflect fails the same way in the game (RC8-40).
        with resolved_temp_dir() as root:
            fx = self._fixture(root, [("com.x.Util", SANDBOX), ("module-info", MODULE_INFO)], "loaded=9 failed=2")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], ["B"])
        self.assertEqual(sorted(result["left_out"][0]["uncovered_probe_fail"]), ["class-sweep|all-classes", "class-sweep|com.x.Util"])

    def test_a_class_of_a_library_not_enabled_beside_module_info_still_leaves_its_member_out_with_the_summary(self) -> None:
        with resolved_temp_dir() as root:
            fx = self._fixture(root, [("module-info", MODULE_INFO), ("data.scripts.console.commands.fer_StressTest",
                                       "java.lang.NoClassDefFoundError: org/lazywizard/console/BaseCommand")], "loaded=57 failed=2")
            result = fx.record(accept=True, note="played")
        self.assertEqual(result["recorded"], ["B"])
        self.assertEqual(sorted(result["left_out"][0]["uncovered_probe_fail"]),
                         ["class-sweep|all-classes", "class-sweep|data.scripts.console.commands.fer_StressTest"])

    def test_a_subject_with_a_second_failure_that_is_not_module_info_is_not_set_aside(self) -> None:
        with resolved_temp_dir() as root:
            log = root / "x.log"
            log.write_text("\n".join(PREFIX + f"BF-PROBE|0.3.6|class-sweep|FAIL|{line}" for line in
                                     (f"module-info|{MODULE_INFO}", f"module-info|{SANDBOX}", "all-classes|loaded=1 failed=2")) + "\n",
                           encoding="utf-8")
            self.assertEqual(sweep_artefact_keys(log), set())
            log.write_text(PREFIX + f"BF-PROBE|0.3.6|class-sweep|FAIL|module-info|{MODULE_INFO}\n"
                           + PREFIX + "BF-PROBE|0.3.6|class-sweep|FAIL|all-classes|loaded=1 failed=1\n", encoding="utf-8")
            self.assertEqual(sweep_artefact_keys(log), {"class-sweep|module-info", "class-sweep|all-classes"})

    def test_assess_group_without_set_aside_keys_counts_every_line_as_before(self) -> None:
        with resolved_temp_dir() as root:
            fx = self._fixture(root, [("org.joml.Matrix2d", SANDBOX)], "loaded=57 failed=1")
            plain = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"])
            aside = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"],
                                 set_aside={"class-sweep|org.joml.Matrix2d", "class-sweep|all-classes"})
        self.assertEqual(plain["uncovered_keys"], ["class-sweep|all-classes", "class-sweep|org.joml.Matrix2d"])
        self.assertEqual((aside["uncovered_keys"], aside["reason"]), ([], None))


class SummaryCoverTests(unittest.TestCase):
    """A summary line (`mission-fleets|all-missions`, `class-sweep|all-classes`) repeats the per-item FAIL lines above it, and
    `group_report` skips it; `record --accept` still asked a reason for it when every line it counts was accepted
    (RC10LV-G45-0985a-20261221: Vayra's Ship Pack, eight accepted mission variants, left out for `mission-fleets|all-missions`)."""

    MISSIONS = [PREFIX + f"BF-PROBE|0.3.6|content-ids|FAIL|mission-variant:{v}|doesVariantExist=false" for v in ("ii_x", "swp_y")]
    MISSION_SUMMARY = PREFIX + "BF-PROBE|0.3.6|mission-fleets|FAIL|all-missions|2 of 9 mission ship(s) missing"

    def test_a_mission_summary_whose_every_line_is_accepted_is_covered_and_the_member_recorded(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *self.MISSIONS, self.MISSION_SUMMARY])
            _accept_all(fx, "A", [("content-ids", "mission-variant:ii_x"), ("content-ids", "mission-variant:swp_y")])
            carry = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"])
            result = fx.record(accept=True, note="played")
        self.assertEqual(carry["uncovered_keys"], [])
        self.assertEqual(sorted(result["recorded"]), ["A", "B"])
        self.assertEqual(result["left_out"], [])

    def test_a_mission_summary_with_one_line_not_accepted_stays_uncovered(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *self.MISSIONS, self.MISSION_SUMMARY])
            _accept_all(fx, "A", [("content-ids", "mission-variant:ii_x")])
            carry = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"])
        self.assertEqual(sorted(carry["uncovered_keys"]), ["content-ids|mission-variant:swp_y", "mission-fleets|all-missions"])

    def test_a_summary_with_no_line_of_its_own_to_count_stays_uncovered(self) -> None:
        # The dangerous direction: a summary that counts failures the log names nowhere is never covered by default.
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, self.MISSION_SUMMARY, PREFIX + "BF-PROBE|0.3.6|class-sweep|FAIL|all-classes|loaded=5 failed=1"])
            carry = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"])
        self.assertEqual(sorted(carry["uncovered_keys"]), ["class-sweep|all-classes", "mission-fleets|all-missions"])

    def test_a_class_summary_is_covered_by_accepted_classes_and_a_set_aside_one(self) -> None:
        sweep = [PREFIX + "BF-PROBE|0.3.6|class-sweep|FAIL|org.mod.Console|java.lang.NoClassDefFoundError: org/lazywizard/console/BaseCommand",
                 PREFIX + f"BF-PROBE|0.3.6|class-sweep|FAIL|module-info|{MODULE_INFO}",
                 PREFIX + "BF-PROBE|0.3.6|class-sweep|FAIL|all-classes|loaded=57 failed=2"]
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *sweep])
            _accept_all(fx, "A", [("class-sweep", "org.mod.Console")])
            carry = assess_group(fx.log, [fx.queue / "A", fx.queue / "B"], set_aside={"class-sweep|module-info"})
        self.assertEqual(carry["uncovered_keys"], [])

    def test_a_covered_summary_stays_covered_when_another_member_is_left_out(self) -> None:
        # Review of 104.19: split_uncovered rebuilt the cover without the summary rule, so B's unrelated line stopped the group.
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *self.MISSIONS, self.MISSION_SUMMARY, FAIL_B])
            _accept_all(fx, "A", [("content-ids", "mission-variant:ii_x"), ("content-ids", "mission-variant:swp_y")])
            result = fx.record(accept=True, note="played")
        self.assertIsNone(result["stopped"])
        self.assertEqual(result["recorded"], ["A"])
        self.assertEqual([(i["workspace"], i["uncovered_probe_fail"]) for i in result["left_out"]], [("B", ["content-ids|variant:hull_b_Std"])])

    def test_a_summary_covered_only_by_a_left_out_members_acceptance_is_not_covered_for_the_rest(self) -> None:
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK, *self.MISSIONS, self.MISSION_SUMMARY, FAIL_A])
            _accept_all(fx, "A", [("content-ids", "mission-variant:ii_x"), ("content-ids", "mission-variant:swp_y")])
            result = fx.record(accept=True, note="played")
        self.assertNotIn("A", result["recorded"])
        named = [key for item in result["left_out"] for key in item["uncovered_probe_fail"]] + ((result["stopped"] or {}).get("uncovered_probe_fail") or [])
        self.assertIn("mission-fleets|all-missions", named)


class ConditionalBountyRecordTests(unittest.TestCase):
    """104.17 (owner 2026-12-21): a bounty whose required mods the run did not enable needs no acceptance in record."""

    def test_a_conditional_bounty_is_recorded_without_a_reason_and_an_ungated_one_is_not(self) -> None:
        line = PREFIX + "BF-PROBE|0.3.6|bounty|FAIL|mod_b/b_hunt|MagicLib has no bounty data for this id (not loaded)"
        with resolved_temp_dir() as root:
            fx = _Fixture(root / "gated", [OK, line])
            fx.config["bounty_required_mods"] = {"mod_b": {"b_hunt": ["diableavionics"]}}
            gated = fx.record(accept=True, note="played")
            other = _Fixture(root / "ungated", [OK, line])
            ungated = other.record(accept=True, note="played")
        self.assertEqual(sorted(gated["recorded"]), ["A", "B"])
        self.assertEqual(ungated["recorded"], ["A"])


class CaughtExceptionIdentityTests(unittest.TestCase):
    """106.3 C7: an acceptance covers the exceptions it was given for, not any equal number of them."""

    CONTEXT = {"probe_config_sha256": "x"}

    def _group(self, exception: str, *mods: str) -> dict:
        return {"exception": f"java.lang.{exception}", "message": "m", "first_frame": f"at {mods[0] if mods else 'com.fs'}.X.run(X.java:1)",
                "suspect": mods[0] if mods else None, "involved": sorted(mods)}

    def _bench(self, root: Path) -> dict[str, Path]:
        return {m: _workspace(root / "In operation", m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}

    def _version(self, workspace: Path, version: str) -> None:
        path = workspace / "working" / "mod_info.json"
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "version": version}), encoding="utf-8")

    def _accept(self, workspace: Path, *groups: dict) -> None:
        remember_accepted(workspace, "RUN1", [], {"distinct": len(groups), "groups": list(groups)}, "harmless", "2026-12-01", self.CONTEXT)

    def _assess(self, root: Path, tested: dict[str, Path], *groups: dict) -> dict:
        log = root / "log.txt"
        log.write_text("", encoding="utf-8")
        with mock.patch("bridgeforge.log_triage.triage_log", return_value={"caught_exceptions": {"distinct": len(groups), "groups": list(groups)}}):
            carry = assess_group(log, list(tested.values()), context=self.CONTEXT)
        return {**carry, "split": split_uncovered(carry, {m: [] for m in tested}, tested, context=self.CONTEXT)}

    def test_another_exception_or_another_version_is_not_covered_by_the_other_members_record(self) -> None:
        null, state = self._group("NullPointerException", "a"), self._group("IllegalStateException", "a")
        with resolved_temp_dir() as root:
            tested = self._bench(root)
            for workspace in tested.values():
                self._version(workspace, "1")
                self._accept(workspace, null)
            same = self._assess(root, tested, null)
            other = self._assess(root, tested, state)
            self._version(tested["a"], "2")
            newer = self._assess(root, tested, state)
            newer_same = self._assess(root, tested, null)
        self.assertFalse(same["uncovered_caught"])
        self.assertIn("harmless", same["reason"])
        for carry in (other, newer, newer_same):
            self.assertTrue(carry["uncovered_caught"])
            self.assertEqual(["a"], list(carry["split"]["left_out"]))
            self.assertEqual((0, False), (carry["split"]["kept_caught"], carry["split"]["unattributed_caught"]))
        self.assertEqual([caught_id(state)], newer["split"]["others_caught"])

    def test_an_exception_no_member_threw_needs_a_record_of_every_tested_member(self) -> None:
        with resolved_temp_dir() as root:
            tested = self._bench(root)
            for workspace in tested.values():
                self._version(workspace, "1")
            self._accept(tested["b"], self._group("NullPointerException"))
            self.assertTrue(self._assess(root, tested, self._group("NullPointerException"))["uncovered_caught"])
            self._accept(tested["a"], self._group("NullPointerException"))
            self._version(tested["a"], "2")  # a changed since: it may be what throws this now
            self.assertTrue(self._assess(root, tested, self._group("NullPointerException"))["uncovered_caught"])
            self._version(tested["a"], "1")
            self.assertFalse(self._assess(root, tested, self._group("NullPointerException"))["uncovered_caught"])
            other = self._assess(root, tested, self._group("IllegalStateException"))
        self.assertTrue(other["uncovered_caught"])
        self.assertTrue(other["split"]["unattributed_caught"])

    def test_an_exception_through_two_members_needs_a_record_of_both(self) -> None:
        both = self._group("NullPointerException", "a", "b")
        with resolved_temp_dir() as root:
            tested = self._bench(root)
            self._accept(tested["b"], both)
            self.assertTrue(self._assess(root, tested, both)["uncovered_caught"])
            self._accept(tested["a"], both)
            self.assertFalse(self._assess(root, tested, both)["uncovered_caught"])

    def test_a_record_without_the_exceptions_covers_only_its_own_mod(self) -> None:
        with resolved_temp_dir() as root:
            tested = self._bench(root)
            path = tested["b"] / "reports" / "live_accepted.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"test_id": "OLD", "version": "1.0", "keys": [], "caught_distinct": 1, "reason": "old",
                                        "context": self.CONTEXT}) + "\n", encoding="utf-8")
            self._version(tested["b"], "1.0")
            own = self._assess(root, tested, self._group("NullPointerException", "b"))
            others = self._assess(root, tested, self._group("NullPointerException", "a"))
        self.assertFalse(own["uncovered_caught"])
        self.assertEqual(["a"], list(others["split"]["left_out"]))

    def test_a_left_out_members_exceptions_are_not_remembered_for_a_recorded_one(self) -> None:
        a, b = self._group("NullPointerException", "a"), self._group("IllegalStateException", "b")
        with resolved_temp_dir() as root:
            fx = _Fixture(root, [OK])
            workspace = fx.queue / "B"
            triage = {**triage_log(fx.log), "caught_exceptions": {"total_events": 2, "distinct": 2, "groups": [a, b]}}
            with mock.patch("bridgeforge.live.live_accept.triage_log", return_value=triage):
                manifest = read_manifest(fx.rig, "GRP-A")
                accept_run(workspace, fx.log, test_id="GRP-A", note="n", accept_findings="b's is harmless", write_record=False,
                           evidence={"status": "ACCEPTABLE", "members": {"mod_b": {"ok": True}}}, manifest=manifest,
                           others={"members": ["A"], "keys": [], "caught": 1, "caught_ids": [caught_id(a)]})
            remembered = json.loads((workspace / "reports" / "live_accepted.jsonl").read_text(encoding="utf-8"))
        self.assertEqual([caught_id(b)], remembered["caught"])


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


    def test_a_summary_line_belongs_to_the_member_owning_every_line_it_summarises(self) -> None:
        # 100.21: class-sweep|all-classes repeats the per-class lines; it is one member's only when they all are.
        summary = "class-sweep|all-classes"
        members = {"a": {"classes": ["a.One", "a.Two"]}, "b": {"classes": ["b.One"]}}
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}

            def split(keys: list[str]) -> dict:
                return split_uncovered({"keys": keys, "caught": 0, "uncovered_keys": keys, "uncovered_caught": False,
                                        "caught_groups": [], "entries": [], "reason": None},
                                       {"a": [], "b": []}, tested, config={"group_members": members})

            one = split(["class-sweep|a.One", "class-sweep|a.Two", summary])
            two = split(["class-sweep|a.One", "class-sweep|b.One", summary])
        self.assertEqual(one["unattributed_keys"], [])
        self.assertEqual(sorted(one["left_out"]["a"]["uncovered_probe_fail"]), ["class-sweep|a.One", "class-sweep|a.Two", summary])
        self.assertEqual(two["unattributed_keys"], [summary])
        self.assertEqual(sorted(two["left_out"]), ["a", "b"])

    def test_the_market_and_mission_summaries_follow_the_lines_they_count(self) -> None:
        # market-supply|commodities counts market-supply lines ("commodity" or "commodity@industry"); mission-fleets|all-missions
        # counts the probe's content-ids|mission-variant:/mission-wing: lines (CampaignProbeScript.checkMissionFleets).
        members = {"a": {"commodities": ["c_a"], "variants": ["a_Std"], "wings": ["a_wing"]},
                   "b": {"commodities": ["c_b"], "variants": ["b_Std"]}}
        cases = [("market-supply|commodities", ["market-supply|c_a", "market-supply|c_a@farming"], "a"),
                 ("market-supply|commodities", ["market-supply|c_a", "market-supply|c_b@farming"], None),
                 ("mission-fleets|all-missions", ["content-ids|mission-variant:a_Std", "content-ids|mission-wing:a_wing"], "a"),
                 ("mission-fleets|all-missions", ["content-ids|mission-variant:a_Std", "content-ids|variant:b_Std"], "a"),
                 ("mission-fleets|all-missions", ["content-ids|mission-variant:a_Std", "content-ids|mission-variant:b_Std"], None)]
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            tested = {m: _workspace(queue, m.upper(), m, f"hull_{m}").parent for m in ("a", "b")}
            for summary, items, owner in cases:
                with self.subTest(summary=summary, items=items):
                    keys = [*items, summary]
                    split = split_uncovered({"keys": keys, "caught": 0, "uncovered_keys": [summary], "uncovered_caught": False,
                                             "caught_groups": [], "entries": [], "reason": None},
                                            {"a": [], "b": []}, tested, config={"group_members": members})
                    if owner:
                        self.assertEqual(split["left_out"][owner]["uncovered_probe_fail"][0], summary)
                        self.assertEqual(split["unattributed_keys"], [])
                    else:
                        self.assertEqual(split["unattributed_keys"], [summary])


class RecordExitCodeTests(unittest.TestCase):
    def test_record_exits_non_zero_when_a_member_was_left_out(self) -> None:
        import contextlib
        import io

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

"""Evidence and verdicts that said more than was checked (ROADMAP-3 106.3, area 7, report 7D faults 1, 5, 6, 8 and 10 to 13)."""
import io
import json
import os
import shutil
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge import balance_record as br
from bridgeforge import balance_verdict as bv
from bridgeforge import behavior_comparison as comparison
from bridgeforge import case_qualification as q
from bridgeforge import recipe_trial as rt
from bridgeforge.behavior_discovery import _architecture_markdown, build_archaeology
from bridgeforge.behavior_comparability import is_save_scenario
from bridgeforge.behavior_evaluation import _change_matches, behavior_diff, build_coverage, check_expected_changes, evaluate_behavior_release
from bridgeforge.build_inputs import build_input_manifest
from bridgeforge.build_tag import record_current_manifest
from bridgeforge.cli import main
from bridgeforge.fixers import FixerError
from bridgeforge.fixers.common import FileChange, FixPlan
from bridgeforge.project_board import project_board, render_board
from bridgeforge.release import release_mod
from bridgeforge.test_plan import _matching_section, plan_tests
from tests import test_balance_record as balance
from tests import test_behavior_comparison as compared
from tests import test_release as releases
from tests.save_fixtures import build_class_file
from tests.support import resolved_temp_dir, write_text as _write
from tests import test_case_qualification
from tests.test_case_qualification import fixture

RECIPE = "mod-info-game-version-inexact"


class CaseTargetTests(unittest.TestCase):
    def _qualify(self, root, core_build, launched=None):
        store, case, candidate, _view, rig, manifest = test_case_qualification.BoundLiveQualificationTests().prepare(root, core_build=core_build)
        if launched:
            log = Path(manifest["log"])
            log.write_text(f"1 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector {launched} launcher\n" + log.read_text())
        return q.qualify_case(store, case, candidate["record_id"], live=(rig, manifest["run_id"]))

    def test_a_core_of_another_build_is_not_qualified_by_the_label_in_the_policy_file(self):
        with resolved_temp_dir() as root:
            report = self._qualify(root, "0.98.5a-RC10", "0.98.5a-RC10")
        self.assertEqual("REFUSED", report["state"])
        self.assertEqual("FAIL", report["dimensions"]["target"]["status"])
        self.assertIn("0.98.5a-RC10", report["dimensions"]["target"]["reason"])
        self.assertIn("played 0.98.5a-RC10", report["dimensions"]["live"]["reason"])

    def test_the_named_build_keeps_its_answer(self):
        with resolved_temp_dir() as root:
            report = self._qualify(root, "0.98a-RC8", "0.98a-RC8")
        self.assertEqual("QUALIFIED_FOR_DECLARED_SCOPE", report["state"], report)

    def test_a_core_whose_build_cannot_be_read_is_incomplete(self):
        with resolved_temp_dir() as root:
            store, case, _view, inputs = fixture(root)
            core = inputs["core"]["starsector"]
            (core / "starfarer_obf.jar").unlink()
            policy = inputs["policy"]["target"]
            policy.write_text(json.dumps({**json.loads(policy.read_text()), "core_sha256": q.tree_digest(q.tree_files(core))}))
            candidate = store.add_candidate(case, inputs=inputs)
            with mock.patch.object(q, "_worker", return_value={"error": "not executed"}):
                target = q.qualify_case(store, case, candidate["record_id"])["dimensions"]["target"]
        self.assertEqual("INCOMPLETE", target["status"])
        self.assertIn("cannot be read", target["reason"])


def _mod(root: Path, mod_id: str = "m") -> Path:
    _write(root / "mod_info.json", json.dumps({"id": mod_id, "name": mod_id, "version": "1", "gameVersion": "0.95a-RC15"}))
    return root


def _finding(ident=RECIPE, file="data/A.java", **more) -> dict:
    return {"id": ident, "classification": "SAFE", "file": file, "evidence": [], "category": "", **more}


class RecipeTrialTests(unittest.TestCase):
    def test_one_mod_listed_twice_is_refused(self):
        with resolved_temp_dir() as root:
            one, other = _mod(root / "one", "a"), _mod(root / "other", "b")
            shutil.copytree(one, root / "copy")
            for second, why in ((one, "folder"), (root / "copy", "mod id a"), (other, None)):
                _write(root / "c.json", json.dumps({"schema_version": 1, "cases": [{"name": "x", "path": str(one), "split": "training"},
                                                                                     {"name": "y", "path": str(second), "split": "holdout"}]}))
                with self.subTest(why):
                    if why is None:
                        self.assertEqual(2, len(rt.read_cohort(root / "c.json")))
                    else:
                        with self.assertRaisesRegex(rt.RecipeTrialError, why):
                            rt.read_cohort(root / "c.json")

    def _try(self, root: Path, *, file="data/A.java", core=None, after=(), info=None) -> dict:
        source = _mod(root / "M")
        if info:
            _write(source / "mod_info.json", json.dumps(info))
        _write(source / file, "class A{}")

        def compute(working, ident, _options):
            path = Path(working) / file
            if path.read_bytes() != b"class A{}":
                raise FixerError("nothing to do")
            return FixPlan(finding_id=ident, mod_root=working, changes=[FileChange(path=path, before=b"class A{}", after=b"class A{ }", existed_before=True)])

        def scan(working, _core, compile_check):
            changed = (Path(working) / file).read_bytes() != b"class A{}"
            old = _finding("removed-api-call", evidence=["Old.gone"])
            return [old, *([dict(f) for f in after] if changed else [_finding(file=file)])]

        with mock.patch.object(rt, "compute_fix", compute):
            return rt.try_recipe(source, RECIPE, [_finding(file=file)], [_finding(file=file), _finding("removed-api-call", evidence=["Old.gone"])],
                                 root / "copies", "0", core=core, scan=scan)

    def test_changed_java_nobody_compiled_is_no_positive(self):
        unavailable = _finding("loose-script-compile-unavailable", None, classification="UNKNOWN", explanation="No JDK was available")
        janino = _finding("loose-script-janino-not-run", None, classification="UNKNOWN", explanation="Janino stopped")
        with resolved_temp_dir() as root:
            core = root / "core"
            core.mkdir()
            for number, (options, why) in enumerate((({}, "no core"), ({"core": core, "after": [unavailable]}, "No JDK"), ({"core": core, "after": [janino]}, "Janino"),
                                                     ({"core": core, "file": "src/A.java"}, "not a loose script"))):
                with self.subTest(why), mock.patch.object(rt, "added_damage", return_value=[]):
                    row = self._try(root / str(number), **options)
                    self.assertEqual((rt.NOT_COMPILED, False), (row["outcome"], row["compile_checked"]), row)
                    self.assertIn(why, row["reasons"][0])
            row = self._try(root / "good", core=core)
            self.assertEqual((rt.VERIFIED, True), (row["outcome"], row["compile_checked"]), row)

    def test_a_script_the_game_takes_from_a_jar_was_not_compiled(self):
        by_dependency = _finding("loose-script-shadowed-by-dependency-jar", "data/scripts/P.java", classification="MANUAL")
        with resolved_temp_dir() as root:
            _write(root / "own/M/mod_info.json", "{}")
            (root / "own/M/jars").mkdir()
            with zipfile.ZipFile(root / "own/M/jars/m.jar", "w") as jar:
                jar.writestr("data/scripts/P.class", build_class_file("data/scripts/P"))
            info = {"id": "m", "name": "m", "version": "1", "gameVersion": "0.95a-RC15", "jars": ["jars/m.jar"]}
            for name, after in (("own", []), ("other", [by_dependency])):
                with self.subTest(name), mock.patch.object(rt, "added_damage", return_value=[]):
                    row = self._try(root / name, file="data/scripts/P.java", core=root, after=after, info=info if name == "own" else None)
                    self.assertEqual((rt.NOT_COMPILED, False), (row["outcome"], row["compile_checked"]), row)
                    self.assertIn("from a jar", row["reasons"][0])

    def test_java_is_java_however_the_name_is_typed(self):
        with resolved_temp_dir() as root:
            row = self._try(root, file="data/A.JAVA")
        self.assertEqual(rt.NOT_COMPILED, row["outcome"], row)

    def test_a_second_accepted_finding_in_a_file_is_introduced(self):
        for ident in ("variant-weapon-slot-mismatch", "variant-wings-exceed-bays"):
            one, two = _finding(ident, "v.variant", evidence=["slot:A"]), _finding(ident, "v.variant", evidence=["slot:B"])
            self.assertEqual([], rt._introduced([one], [one], RECIPE))
            self.assertEqual(1, len(rt._introduced([one], [one, two], RECIPE)), ident)

    def test_mods_that_cannot_be_told_apart_are_refused(self):
        with resolved_temp_dir() as root:
            _mod(root / "a", "m")
            for ident, why in (("M ", "same mod"), ("", "no readable mod id")):
                _mod(root / "b", ident)
                _write(root / "c.json", json.dumps({"schema_version": 1, "cases": [{"name": n, "path": str(root / n), "split": "training"} for n in ("a", "b")]}))
                with self.assertRaisesRegex(rt.RecipeTrialError, why):
                    rt.read_cohort(root / "c.json")

    def test_a_second_finding_of_a_kind_in_the_same_file_is_introduced(self):
        with resolved_temp_dir() as root:
            row = self._try(root, core=root, after=[_finding("removed-api-call", evidence=["New.gone"])])
        self.assertEqual(rt.FAILED, row["outcome"])
        self.assertIn("New.gone", row["reasons"][0])

    def test_a_changed_number_in_a_finding_that_asks_for_nothing_is_no_damage(self):
        def found(ident, columns):
            return [_finding(ident, "data/hulls/ship_data.csv", evidence=[f"columns:{columns}"])]

        self.assertEqual([], rt._introduced(found("csv-missing-design-type-column", 43), found("csv-missing-design-type-column", 44), RECIPE))
        self.assertEqual(1, len(rt._introduced(found("removed-api-call", 43), found("removed-api-call", 44), RECIPE)))
        self.assertEqual([], rt._introduced(found(RECIPE, 43), found(RECIPE, 44), RECIPE))

    def test_the_gate_counts_neither_uncompiled_nor_changed_input_as_evidence(self):
        def case(name, split, outcome=rt.VERIFIED, errors=()):
            return {"name": name, "split": split, "recipes": [{"finding": RECIPE, "outcome": outcome, "reasons": []}], "errors": list(errors)}

        good = [case("a", "training"), case("b", "training"), case("c", "training")]
        self.assertEqual("READY_FOR_OWNER_REVIEW", rt.gate([*good, case("h", "holdout")], set(), set())[0]["state"])
        changed = rt.gate([*good, case("h", "holdout", errors=["the input changed during the trial"])], set(), set())[0]
        self.assertEqual("BLOCKED", changed["state"])
        self.assertEqual(["the input changed during the trial"], changed["failures"][0]["reasons"])
        uncompiled = rt.gate([*good, case("h", "holdout", rt.NOT_COMPILED)], set(), set())[0]
        self.assertEqual("NEEDS_MORE_EVIDENCE", uncompiled["state"])
        self.assertIn("not compiled", uncompiled["why"][0])

    def test_another_build_in_the_core_folder_starts_the_trial_over(self):
        from tests.bound_runs import write_core_build
        with resolved_temp_dir() as root:
            cases = [{"name": n, "split": "training", "path": str(_mod(root / n, n))} for n in ("A", "B")]
            (root / "core").mkdir()
            tried = []

            def trial(case, *, core, scan):
                tried.append(case["name"])
                if case["name"] == "B" and len(tried) == 2:
                    raise KeyboardInterrupt
                return {"name": case["name"], "split": case["split"], "input_digest": rt.tree_digest(Path(case["path"])), "recipes": [], "errors": []}

            with mock.patch.object(rt, "trial_case", trial):
                write_core_build(root / "core", "0.98.5a-RC9")
                with self.assertRaises(KeyboardInterrupt):
                    rt.run_trial(cases, core=root / "core", output=root / "o.json", quiet=True)
                write_core_build(root / "core", "0.98.5a-RC10")
                report = rt.run_trial(cases, core=root / "core", output=root / "o.json", quiet=True)
        self.assertEqual(["A", "B", "A", "B"], tried)
        self.assertEqual("0.98.5a-RC10", report["core_identity"]["build"])


class BehaviourGateTests(unittest.TestCase):
    def _baseline(self, root, name, value=None, *, scenario="s", build=None, kind="build", observation="x", **more):
        build = build or ("r0" if name == "a" else "r1")  # "a" is the original side
        rows = [] if value is None else [{"behavior_id": "BEH-1", "observation": observation, "subject": "s", "fields": {"n": value}}]
        path = root / f"{name}.json"
        _write(path, json.dumps({"schema_version": 1, "mode": "NO_VERDICT_BASELINE", "scenario": scenario, "reference": {"kind": kind, "id": build}, "observations": rows, **more}))
        return path

    def _expected(self, root, *, build="r1", to=0, **more):
        path = root / "expected.json"
        entry = {"id": "EXP-M-001", "build": build, "layer": "runtime", "summary": "s", "why": "w", "links": {"test": ["T"]}, "status": "APPROVED", "approved_by": "owner",
                 "approved_on": "2026-12-29", "match": {"observation": "x", "subject": "s", "change": "from_to", "from": 5, "to": to}, **more}
        _write(path, json.dumps({"schema_version": 1, "mod_id": "m", "changes": [{k: v for k, v in entry.items() if v is not None}]}))
        return path

    def test_nothing_compared_is_not_a_pass(self):
        with resolved_temp_dir() as root:
            one, other = self._baseline(root, "a"), self._baseline(root, "b")
            diff = behavior_diff(one, other)
            self.assertEqual("REVIEW_REQUIRED", diff["status"])
            self.assertIn("nothing-compared", diff["problems"][0])
            _write(root / "d.json", json.dumps(diff))
            self.assertEqual(["behavior-diff-is-not-a-comparison"], evaluate_behavior_release(root / "d.json")["blocking_reasons"])
            _write(root / "d.json", json.dumps({"schema_version": 1, "status": "PASS", "deltas": [], "blocking_count": 0}))  # as written before
            self.assertEqual(["behavior-diff-compared-nothing"], evaluate_behavior_release(root / "d.json")["blocking_reasons"])

    def test_different_and_unnamed_scenarios_are_said(self):
        with resolved_temp_dir() as root:
            before = self._baseline(root, "a", 5, scenario="market")
            for scenario, why in (("fleet", "different-scenarios"), (None, "after not recorded")):
                diff = behavior_diff(before, self._baseline(root, "b", 5, scenario=scenario))
                self.assertEqual("REVIEW_REQUIRED", diff["status"])
                self.assertIn(why, diff["problems"][0])
            self.assertEqual(("PASS", []), (lambda d: (d["status"], d["problems"]))(behavior_diff(before, self._baseline(root, "b", 5, scenario="market"))))

    def test_files_not_given_are_named_and_are_no_pass(self):
        with resolved_temp_dir() as root:
            _write(root / "d.json", json.dumps(behavior_diff(self._baseline(root, "a", 5), self._baseline(root, "b", 5))))
            _write(root / "r.json", '{"schema_version": 1, "risks": []}')
            _write(root / "u.json", '{"schema_version": 1, "unknowns": []}')
            gate = evaluate_behavior_release(root / "d.json", risks_path=root / "r.json")
            self.assertEqual(("NOT_FULLY_CHECKED", ["unknowns"]), (gate["status"], gate["not_supplied"]))
            self.assertEqual("PASS", evaluate_behavior_release(root / "d.json", risks_path=root / "r.json", unknowns_path=root / "u.json")["status"])

    def test_an_approval_that_fails_its_check_explains_nothing(self):
        with resolved_temp_dir() as root:
            before, after = self._baseline(root, "a", 5, build="r0"), self._baseline(root, "b", 0)
            self.assertEqual("PASS", behavior_diff(before, after, expected_path=self._expected(root))["status"])
            for broken, why in (({"approved_by": None}, "approval-provenance-missing"), ({"build": None}, "missing-fields")):
                diff = behavior_diff(before, after, expected_path=self._expected(root, **broken))
                self.assertEqual(("REVIEW_REQUIRED", {"UNEXPLAINED_CHANGE": 1}), (diff["status"], diff["counts"]))
                self.assertIn(why, diff["problems"][0])

    def test_an_approval_covers_its_own_and_later_builds_only(self):
        """`build` is the build that introduced the change, and each diff is against the original (docs/EXPECTED_CHANGES_FORMAT.md)."""
        with resolved_temp_dir() as root:
            before = self._baseline(root, "a", 5, build="r0")
            for build, status in (("r2", "REVIEW_REQUIRED"), ("r3", "PASS"), ("r10", "PASS")):
                diff = behavior_diff(before, self._baseline(root, "b", 0, build=build), expected_path=self._expected(root, build="r3"))
                self.assertEqual((status, ["EXP-M-001"] if build == "r2" else []), (diff["status"], diff["expected_for_later_builds"]), build)

    def test_builds_whose_order_is_unknown_are_said(self):
        with resolved_temp_dir() as root:
            before = self._baseline(root, "a", 5)
            for entry, build, answer in (("r3", "r1b", "unclear"), ("r3", "m-r1", "unclear"), ("r3", "0.9+bf.1", "unclear"), ("r3", "1", "unclear"), ("r3b", "r1", "unclear"), ("1.0+bf.1", "0.9+bf.3", "unclear"),
                                         ("0.9+bf.3", "0.9+bf.1", "later"), ("+bf.3", "0.9+bf.1", "later"), ("r3", "Mod [BF r1]", "later"),
                                         ("0.9+bf.1", "0.9+bf.3", "covers"), ("r1b", "r1b", "covers"), ("r1", "[BF r1]", "covers")):
                diff = behavior_diff(before, self._baseline(root, "b", 0, build=build), expected_path=self._expected(root, build=entry))
                with self.subTest(f"{entry} against {build}"):
                    self.assertEqual("PASS" if answer == "covers" else "REVIEW_REQUIRED", diff["status"])
                    self.assertEqual(["EXP-M-001"] if answer == "later" else [], diff["expected_for_later_builds"])
                    self.assertEqual(["build-not-comparable"] if answer == "unclear" else [], [text.split(":")[0] for text in diff["problems"]])

    def test_an_entry_that_explains_nothing_needs_no_order(self):
        with resolved_temp_dir() as root:
            diff = behavior_diff(self._baseline(root, "a", 5), self._baseline(root, "b", 5), expected_path=self._expected(root, build="next", status="PROPOSED"))
        self.assertEqual(("PASS", []), (diff["status"], diff["problems"]))

    def test_one_thing_on_both_sides_is_no_comparison(self):
        save = {"kind": "starsector-save", "sha256": "5" * 64}
        with resolved_temp_dir() as root:
            one = self._baseline(root, "a", 5)
            for after, why in ((one, "same-on-both-sides"), (self._baseline(root, "b", 5, build="r0"), "same-on-both-sides"), (self._baseline(root, "c", 5, kind="static-floor"), "after-is-not-a-build"),
                               (self._baseline(root, "d", 5, kind="partial-original"), "after-is-not-a-build")):
                self.assertEqual([why], [text.split(":")[0] for text in behavior_diff(one, after)["problems"]])
            saves = [self._baseline(root, name, 5, kind="old-game-rig", input=save) for name in ("a", "b")]
            self.assertIn("same save", behavior_diff(*saves)["problems"][0])
            captures = [self._baseline(root, name, 5, input={**save, "kind": "captured-observations"}) for name in ("a", "b")]
            self.assertEqual([], behavior_diff(*captures)["problems"])  # equal captures of two builds are what a good revival gives

    def test_a_scenario_is_compared_by_its_words_and_the_way_out_is_named(self):
        with resolved_temp_dir() as root:
            before = self._baseline(root, "a", 5, scenario="New  Game")
            self.assertEqual([], behavior_diff(before, self._baseline(root, "b", 5, scenario=" new game"))["problems"])
            self.assertIn("again with the same --scenario", behavior_diff(before, self._baseline(root, "b", 5, scenario="fleet"))["problems"][0])

    def test_a_diff_that_is_no_comparison_covers_and_releases_nothing(self):
        with resolved_temp_dir() as root:
            _write(root / "beh.json", '{"schema_version": 1, "behaviors": [{"id": "BEH-1"}]}')
            _write(root / "r.json", '{"schema_version": 1, "risks": []}')
            _write(root / "u.json", '{"schema_version": 1, "unknowns": []}')
            after = self._baseline(root, "b", 5)
            good = behavior_diff(self._baseline(root, "a", 5), after)
            old = {key: value for key, value in good.items() if key != "problems"}
            for diff, status, reasons in ((good, "PASS", []), (old, "OPEN", ["behavior-diff-does-not-say-what-it-compared"]),
                                          ({**good, "problems": ["different-scenarios: x"]}, "OPEN", ["behavior-diff-is-not-a-comparison"])):
                _write(root / "d.json", json.dumps(diff))
                covered = build_coverage(root / "beh.json", baselines=[after], diff_path=root / "d.json")
                self.assertEqual((status, status == "OPEN"), (covered["status"], bool(covered["diff_not_counted"])))
                self.assertEqual(reasons, evaluate_behavior_release(root / "d.json", risks_path=root / "r.json", unknowns_path=root / "u.json")["blocking_reasons"])

    def test_required_evidence_must_be_whole_to_release(self):
        with resolved_temp_dir() as root:
            mod = root / "mod"
            mod.mkdir()
            releases._clean_fixture_mod(mod)
            releases._write_empty_baseline(root / "baseline.json")
            releases.apply_build_tag(mod, record_manifest=False)
            _write(root / "d.json", json.dumps(behavior_diff(self._baseline(root, "a", 5), self._baseline(root, "b", 5))))
            _write(root / "r.json", '{"schema_version": 1, "risks": []}')
            _write(root / "u.json", '{"schema_version": 1, "unknowns": []}')

            def release(required, **files):
                result = release_mod(mod, original=mod / "jars/fixture.jar", baseline=root / "baseline.json", out_dir=root / "out", behavior_diff_path=root / "d.json", require_behavior_evidence=required, **files)
                return result["status"], result["blocking_gates"]

            self.assertEqual(("BLOCKED", ["behavior"]), release(True))
            self.assertEqual(("DRY_RUN_READY", []), release(True, behavior_risks_path=root / "r.json", behavior_unknowns_path=root / "u.json"))
            self.assertEqual(("DRY_RUN_READY", []), release(False))

    def test_an_open_risk_is_open_however_it_is_typed(self):
        with resolved_temp_dir() as root:
            _write(root / "d.json", json.dumps(behavior_diff(self._baseline(root, "a", 5), self._baseline(root, "b", 5))))
            _write(root / "r.json", '{"schema_version": 1, "risks": [{"id": "R", "level": "High", "status": "open"}]}')
            _write(root / "u.json", '{"schema_version": 1, "unknowns": [{"id": "U", "status": "Unknown"}]}')
            gate = evaluate_behavior_release(root / "d.json", risks_path=root / "r.json", unknowns_path=root / "u.json")
        self.assertEqual((["R"], ["U"]), (gate["high_risks_open"], gate["unknowns_open"]))

    def test_a_save_entry_covers_what_a_save_recorded_and_nothing_else(self):
        """The three approved entries of Flu-X (`save.known-list` added, layer `save`) were EXPECTED_BUT_ABSENT though the diff held them."""
        with resolved_temp_dir() as root:
            for observation, layer, status in (("save.known-list", "save", "PASS"), ("market.stock", "save", "REVIEW_REQUIRED"), ("save.known-list", "runtime", "PASS"), ("save.known-list", "static", "REVIEW_REQUIRED")):
                before, after = (self._baseline(root, name, value, observation=observation, kind="old-game-rig") for name, value in (("a", 5), ("b", 0)))
                expected = self._expected(root, layer=layer, match={"observation": observation, "subject": "s", "change": "from_to", "from": 5, "to": 0})
                self.assertEqual(status, behavior_diff(before, after, expected_path=expected)["status"], (observation, layer))

    def test_a_rename_needs_both_names(self):
        with resolved_temp_dir() as root:
            before, after = self._baseline(root, "a", "Old"), self._baseline(root, "b", "x", observation="y")
            expected = self._expected(root, match={"observation": "x", "subject": "s", "change": "renamed", "old": "Old"})
            self.assertEqual("renamed-without-old-and-new", check_expected_changes(expected)["errors"][0]["code"])
            self.assertEqual(1, behavior_diff(before, after, expected_path=expected)["counts"]["MISSING_OBSERVATION"])
            self.assertFalse(_change_matches({"match": {"change": "renamed", "old": "Old"}}, {"before": "Old", "after": None}))
            renamed = self._expected(root, match={"observation": "x", "subject": "s", "change": "renamed", "old": "Old", "new": "New"})
            self.assertEqual("PASS", behavior_diff(before, self._baseline(root, "b", "New"), expected_path=renamed)["status"])

    def test_only_the_word_makes_a_save_scenario(self):
        for scenario in ("save", "load", "save-reload", "Load game", "new-game_save"):
            self.assertTrue(is_save_scenario(scenario), scenario)
        for scenario in ("reload-missiles", "weapon-loading", "unloaded-hangar", "preload", "load-out check", "autoload weapons", "loadout-check", "saveral"):
            self.assertFalse(is_save_scenario(scenario), scenario)

    def test_any_value_is_not_no_value(self):
        with resolved_temp_dir() as root:
            before, expected = self._baseline(root, "a", 5), self._expected(root, to="*")
            self.assertEqual("PASS", behavior_diff(before, self._baseline(root, "b", 7), expected_path=expected)["status"])
            gone = behavior_diff(before, self._baseline(root, "b", 5, observation="y"), expected_path=expected)
            self.assertEqual(1, gone["counts"]["MISSING_OBSERVATION"])

    def test_what_the_saves_were_made_with_is_compared(self):
        with resolved_temp_dir() as root:
            made = {"game_version": "0.98a-RC8", "mods": {"a": "1"}}
            old, same, other = self._baseline(root, "a", 5), self._baseline(root, "b", 5, made_with=made), self._baseline(root, "c", 5, made_with={**made, "mods": {"b": "1"}})
            self.assertEqual(["NOT_RECORDED", "COMPARABLE", "UNKNOWN"], [behavior_diff(*pair)["made_with"]["status"] for pair in ((old, old), (same, same), (same, other))])

    def test_coverage_counts_the_revived_build_and_real_save_scenarios(self):
        with resolved_temp_dir() as root:
            _write(root / "none.json", '{"schema_version": 1, "behaviors": []}')
            self.assertEqual("NOTHING_TO_COVER", build_coverage(root / "none.json")["status"])
            _write(root / "beh.json", '{"schema_version": 1, "behaviors": [{"id": "BEH-1", "persistent_state": ["x"]}]}')

            def row(**options):
                result = build_coverage(root / "beh.json", baselines=[self._baseline(root, "a", 5, **options)])
                return result["coverage"][0]["runtime"], result["coverage"][0]["save_load"], len(result["baselines_not_counted"])

            self.assertEqual((False, False, 1), row(kind="old-game-rig", scenario="save-reload"))
            self.assertEqual((True, False, 0), row(scenario="loadout-check"))
            self.assertEqual((True, True, 0), row(scenario="save-reload"))


class BalanceTests(unittest.TestCase):
    def _run(self, root, run_id, others=(), config=None, tail="", manifest=None):
        log = root / f"{run_id}.stdout.log"
        _write(log, balance.HEAD + balance.line("NORMAL", 30, 9) + tail)
        _write(root / f"{run_id}.manifest.json", json.dumps({"manifest_id": "m", "runtime": {"probe_config_sha256": config}, "enabled": [{"id": "invented", "staged_sha256": "aa"}, *others], **(manifest or {})}))
        return log

    def _record(self, root, log, targets):
        _write(root / "t.json", json.dumps(targets))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            return main(["balance-record", str(log), "--targets", str(root / "t.json"), "--to", str(root / "out")]), err.getvalue()

    def test_two_subjects_and_new_thresholds_of_one_run_are_kept_apart(self):
        with resolved_temp_dir() as root:
            log = self._run(root, "R1")
            stricter = {**balance.TARGETS, "targets": [{"when": {"salvo": 30}, "below": balance.BELOW_100}]}
            for targets in (balance.TARGETS, {**balance.TARGETS, "subject": "Other"}, stricter, balance.TARGETS):
                self.assertEqual(0, self._record(root, log, targets)[0])
            self.assertEqual(3, len(list((root / "out").iterdir())))

    def test_order_and_remark_make_no_second_record(self):
        with resolved_temp_dir() as root:
            one, other = self._run(root, "R1"), self._run(root, "R3")
            _write(other, balance.HEAD + balance.line("NORMAL", 30, 12))
            paths = set()
            for logs, basis in (((one, other), "first guess"), ((other, one), "first guess"), ((one, other), "agreed")):
                record = br.build_record(list(logs), {**balance.TARGETS, "basis": basis})
                path = br.record_path(root / "out", record)
                _write(path, json.dumps(record))
                paths.add(path)
            self.assertEqual(1, len(paths))
            _write(other, balance.HEAD + balance.line("NORMAL", 30, 20))
            with self.assertRaisesRegex(br.BalanceError, "other battles"):
                br.record_path(root / "out", br.build_record([other, one], balance.TARGETS))

    def test_the_record_named_the_old_way_is_kept_and_other_battles_do_not_replace_it(self):
        with resolved_temp_dir() as root:
            log = self._run(root, "R1")
            old = br.build_record([log], balance.TARGETS)
            for run in old["runs"]:
                for key in ("manifest_echo", "other_mods", "probe_config_sha256"):
                    del run[key]
            _write(root / "out" / "R1.json", json.dumps(old))
            self.assertEqual(0, self._record(root, log, balance.TARGETS)[0])
            self.assertEqual(["R1.json"], os.listdir(root / "out"))
            _write(log, balance.HEAD + balance.line("NORMAL", 30, 20))
            code, said = self._record(root, log, balance.TARGETS)
            self.assertEqual(2, code)
            self.assertIn("other battles", said)

    def test_runs_that_differ_in_what_else_ran_are_not_combined(self):
        with resolved_temp_dir() as root:
            one = self._run(root, "R1", config="c")
            for number, (options, why) in enumerate((({"others": [{"id": "extra", "staged_sha256": "z"}], "config": "c"}, r"other mods \(extra\)"), ({"config": "d"}, "probe settings"))):
                with self.subTest(why), self.assertRaisesRegex(br.BalanceError, why):
                    br.build_record([one, self._run(root, f"X{number}", **options)], balance.TARGETS)
            self.assertEqual(2, len(br.build_record([one, self._run(root, "R2", config="c")], balance.TARGETS)["battles"]))

    def test_the_manifest_must_be_the_runs_own(self):
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(br.BalanceError, "of run OTHER"):
                br.build_record([self._run(root, "R1", manifest={"run_id": "OTHER"})], balance.TARGETS)
            with self.assertRaisesRegex(br.BalanceError, "MISMATCH"):
                br.build_record([self._run(root, "R2", tail="BF-PROBE|0.3|run|manifest_id=other\n")], balance.TARGETS)
            silent = br.build_record([self._run(root, "R3", manifest={"run_id": "R3"})], balance.TARGETS)
            self.assertIn("does not name its manifest", br.render_text(silent))

    def test_a_verdict_on_one_game_build_does_not_hide_another(self):
        verdicts = [{"subject": "s", "mod_sha256": "a", "settings": {}, "when": None, "by": "owner", "game": game} for game in ("RC9", "RC10", "RC10")]
        self.assertEqual(["RC9", "RC10"], [v["game"] for v in bv.newest(verdicts)])


class TestPlanTests(unittest.TestCase):
    def test_only_the_whole_name_picks_a_section(self):
        rows: list = []
        for heading, mod_id, name, found in (("Armaments Extended", "arma", "Arma", None), ("Void-Tec r13", "voidtec", "VoidTec [BF r3]", "Void-Tec r13"), ("Flu-X re-test (FLX-1)", "infected", "Flu-X [BF r3]", "Flu-X re-test (FLX-1)"),
                                             ("Zorg18 r2 (added 2026-09-14)", "zorg", "Zorg [BF r13]", None), ("Edmund's Church 2.5", "edmund", "Edmunds Church [BF r2]", "Edmund's Church 2.5"), ("Omega Trauma", "Omega_Psychasthenia", "Omega-Trauma [BF r7]", "Omega Trauma")):
            section, similar = _matching_section({heading: rows}, mod_id, name)
            self.assertEqual((found, [] if found else [heading]), (section, similar))
        self.assertEqual("Pack", _matching_section({"Pack 2": rows, "Pack": rows}, "pack", None)[0])

    def test_the_workspace_folder_names_the_mod_too(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "Zorg18" / "working", "zorg")
            _write(root / "live.md", "## 9c. Zorg18 r2 (added 2026-09-14)\n")
            record_current_manifest(mod, manifests_dir=root / "mf")
            plan = plan_tests(mod, "r0", manifests_dir=root / "mf", live_test_instructions=root / "live.md")
        self.assertEqual("Zorg18 r2 (added 2026-09-14)", plan["live_test_section"])

    def test_a_number_or_the_word_test_can_make_it_another_mod(self):
        for heading, mod_id, name in (("Armada", "armada2", "Armada 2"), ("Armada 2", "armada", "Armada"), ("Mod Pack 3", "mp4", "Mod Pack 4"), ("UAF Test", "uaf_test", "UAF Test Fleet")):
            self.assertEqual((None, [heading]), _matching_section({heading: []}, mod_id, name))
        for heading, mod_id, name in (("Armada 2", "x", "Armada 2 [BF r3]"), ("Armada v1.2", "x", "Armada"), ("UAF Test", "x", "UAF Test"), ("UAF Test", "uaf", "x")):
            self.assertEqual((heading, []), _matching_section({heading: []}, mod_id, name))

    def test_hulls_scripts_and_unknown_files_ask_for_something(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "w", "arma")
            files = {"data/hulls/ship_data.csv": {"combat", "refit"}, "data/hulls/wing_data.csv": {"combat", "refit"}, "data/weapons/a.wpn": {"combat", "refit"}, "data/scripts/P.java": {"scripted"},
                     "data/missions/x/descriptor.json": {"missions"}, "data/config/settings.json": {"launcher", "new_game"}, "lib/x.jar": {"scripted"}, "graphics/a.txt": set()}
            for name in files:
                _write(mod / name, "a")
            record_current_manifest(mod, manifests_dir=root / "mf")
            for name in files:
                _write(mod / name, "b")
            plan = plan_tests(mod, "r0", manifests_dir=root / "mf", live_test_instructions=root / "none.md")
        self.assertEqual({name: sorted(features) for name, features in files.items()}, plan["file_features"])
        self.assertIn("graphics/a.txt", plan["probe_assertions"][-1])


class BuildInputTests(unittest.TestCase):
    def test_a_star_import_counts_and_unread_source_is_not_checked(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "M")
            for text, status in (("import lombok.*;\nclass A{}", "REQUIRED"), ("import static lombok.AccessLevel.*;", "REQUIRED"), ("import java.util.*;", "NOT_OBSERVED"),
                                 ("@lombok.Data class A{}", "REQUIRED"), ("import java.util.*; import lombok.Data;", "REQUIRED"), ("import  lombok . Data;", "REQUIRED"),
                                 ('// import lombok.Data;\nclass A{String s = "lombok.Data";}', "NOT_OBSERVED"), ("import my.lombok.Data;", "NOT_OBSERVED")):
                _write(mod / "src/A.java", text)
                self.assertEqual(status, build_input_manifest(mod)["annotation_processing"]["status"], text)
            _write(mod / "source/B.java", "import lombok.Data;")
            self.assertEqual("NOT_CHECKED", build_input_manifest(mod)["annotation_processing"]["status"])


class ArchaeologyTests(unittest.TestCase):
    def test_what_could_not_be_read_is_named(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "M")
            _write(mod / "data/config/settings.json", '{"plugins":{"a":"data.scripts.P"')
            _write(mod / "data/scripts/P.java", "package data.scripts;\npublic class P{}")
            _write(mod / "data/campaign/rules.csv", 'id,script\n#off,"data.scripts.Off"\non,"data.scripts.On"\n')
            result = build_archaeology(mod)
            ids = {node["id"] for node in result["nodes"]}
            self.assertEqual(["data/config/settings.json"], result["unread_inputs"])
            self.assertIn("Could not be read", _architecture_markdown(result))
            lone = next(item for item in result["no_known_reference"] if item["class"] == "data.scripts.P")
            self.assertNotIn("json", lone["checked"])
            self.assertIn("json (not all files could be read)", lone["not_verified"])
            self.assertIn("symbol:data.scripts.On", ids)
            self.assertNotIn("symbol:data.scripts.Off", ids)
            _write(mod / "data/config/settings.json", '{"plugins":{"a":"data.scripts.P"}}')
            self.assertEqual([], build_archaeology(mod)["unread_inputs"])

    def test_an_empty_file_was_read(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "M")
            _write(mod / "data/config/a.json", "")
            _write(mod / "data/config/b.json", "# nothing here yet\n\n")
            _write(mod / "data/config/c.json", "# broken\n{")
            self.assertEqual(["data/config/c.json"], build_archaeology(mod)["unread_inputs"])

    def test_one_damaged_jar_entry_loses_that_class_only(self):
        with resolved_temp_dir() as root:
            mod = _mod(root / "M")
            (mod / "jars").mkdir()
            jar = mod / "jars/x.jar"
            with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("a/A.class", b"x" * 500)
                archive.writestr("a/B.class", b"y" * 500)
            data = bytearray(jar.read_bytes())
            start = data.find(b"a/A.class") + 9
            data[start:start + 4] = b"\xff\xff\xff\xff"
            jar.write_bytes(data)
            result = build_archaeology(mod)
        self.assertEqual({"class:a.A", "class:a.B"}, {node["id"] for node in result["nodes"] if node["kind"] == "class"})
        self.assertEqual(["jars/x.jar"], result["unread_inputs"])


class ComparisonTests(unittest.TestCase):
    def test_a_run_is_not_compared_with_itself_and_other_inputs_are_listed(self):
        with resolved_temp_dir() as root:
            candidate, reference = compared.endpoint(root, "candidate"), compared.endpoint(root, "reference")
            run = compared.ComparisonTests().compare
            self.assertEqual([], run(candidate, reference)["context_differences"])
            reference[0].load_candidate.return_value = {"content": {"context": {"inputs": {"core": {"starsector": {"kind": "tree", "path": "r", "sha256": "d" * 64}}, "dependencies": None}}}}
            value = run(candidate, reference)
            self.assertEqual(("ASSERTION_VECTOR_MATCH", ["core: starsector"]), (value["state"], value["context_differences"]))
            for side in (candidate, reference):
                side[2]["manifest_id"] = "a" * 64
            with self.assertRaisesRegex(ValueError, "same run"):
                run(candidate, reference)
        self.assertEqual("probe-assertion-vector/v1", comparison.SCOPE)


    def test_one_run_named_twice_is_refused_before_it_is_read(self):
        with resolved_temp_dir() as root:
            run = {"store": str(root), "case_id": "1", "candidate_id": "2", "scenario": "s", "rig": str(root / "rig"), "run_id": "R1"}
            with mock.patch.object(comparison, "_endpoint", side_effect=LookupError("read")), mock.patch.object(comparison, "engine_identity", return_value="e"):
                with self.assertRaisesRegex(ValueError, "same run"):
                    comparison.compare_behavior_scenarios(run, {**run, "case_id": "3", "rig": str(root / "x" / ".." / "rig")})
                with self.assertRaises(LookupError):
                    comparison.compare_behavior_scenarios(run, {**run, "run_id": "R2"})


class ProjectBoardTests(unittest.TestCase):
    def test_risks_are_read_where_the_discovery_commands_write_them(self):
        with resolved_temp_dir() as root:
            folder = root / "In operation" / "M"
            _mod(folder / "working")
            _write(folder / "reports/discovery/original/risks.json", json.dumps({"risks": [{"status": "OPEN"}] * 5}))
            self.assertIsNone(project_board(root)["mods"][0]["open_risks"])
            risks = folder / "reports/discovery/working/risks.json"
            _write(risks, json.dumps({"risks": [{"status": s} for s in ("OPEN", "closed", "Accepted ")]}))
            self.assertEqual(1, project_board(root)["mods"][0]["open_risks"])
            _write(risks.with_name("risks.decided.json"), json.dumps({"risks": [{"status": "ACCEPTED"}] * 3}))
            os.utime(risks, (1_000_000, 1_000_000))
            self.assertEqual(0, project_board(root)["mods"][0]["open_risks"])

    @unittest.skipUnless(os.name == "nt", "only Windows names a drive that may be unplugged")
    def test_a_snapshot_drive_that_is_not_there_is_said(self):
        with resolved_temp_dir() as root:
            gone = next(f"{letter}:/" for letter in "QRSTUVWXYZ" if not Path(f"{letter}:/").exists())
            for destination, said in ((gone + "backup", True), (str(root / "later"), False)):
                _write(root / "bridgeforge-state/snapshot.json", json.dumps({"to": destination}))
                board = project_board(root)
                self.assertEqual((True, said), (board["backup"]["snapshot_configured"], "drive that is not there" in render_board(board)))

    def test_decided_risks_are_not_open_and_a_broken_snapshot_config_is_no_backup(self):
        with resolved_temp_dir() as root:
            folder = root / "In operation" / "M"
            _mod(folder / "working")
            risks = folder / "reports/discovery/risks.json"
            _write(risks, json.dumps({"risks": [{"status": s} for s in ("ACCEPTED", "MITIGATED", "OPEN")]}))
            _write(folder / "reports/revive/REVIVE.json", '{"status": "UNATTENDED_DONE"}')
            for text in ("{broken", "[]", "{}"):
                _write(root / "bridgeforge-state/snapshot.json", text)
                board = project_board(root)
                self.assertEqual((1, False, ["M"]), (board["mods"][0]["open_risks"], board["backup"]["snapshot_configured"], board["backup"]["revived_unbacked"]))
                self.assertIn("no snapshot can be made", render_board(board))
            decided = risks.with_name("risks.decided.json")
            _write(decided, json.dumps({"risks": [{"status": "EXPLAINED"}] * 3}))
            os.utime(risks, (1_000_000, 1_000_000))
            self.assertEqual(0, project_board(root)["mods"][0]["open_risks"])
            os.utime(decided, (900_000, 900_000))
            row = project_board(root)["mods"][0]
            self.assertEqual(1, row["open_risks"])
            self.assertTrue(any("rerun behavior-decide" in text for text in row["warnings"]))


if __name__ == "__main__":
    unittest.main()

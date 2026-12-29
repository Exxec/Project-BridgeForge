"""revalidate-plan, second round (ROADMAP-3 item 95.11, owner 2026-12-19: "Yes"): a queue copy at a later, unarchived
version is smoked as it is, never restored over; Done/'s live-validated archives provide dependencies after the queue and
before the outside sources; the retarget step names the plan's own target build; revive's exit 1 for a fixer that could not
run applies only when the fixer would have run."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from bridgeforge.probe.revalidate_plan import plan_revalidation, render
from bridgeforge.probe.revalidate_steps import later_version
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_revalidate_plan import RESTORE, FixtureMixin, _archive, _group_of, _record
from tests.test_revalidate_plan_followups import RC10, _held, _member, _steps


class LaterVersionTests(unittest.TestCase):
    def test_a_later_base_or_a_higher_bf_number_is_later_and_unorderable_is_none(self) -> None:
        for copy, archive, expected in [("1.0.1+bf.2", "1.0.1", True), ("1.0+bf.3", "1.0+bf.1", True),
                                        ("1.3.0+bf.3", "1.2.0+bf.1", True), ("0.95rc1+bf.2", "0.95rc1", True),
                                        ("1.4.11-rc2+bf.2", "1.4.11-rc2", True), ("0.4.5 Alpha+bf.1", "0.4.5 Alpha", True),
                                        ("1.0+bf.1", "1.0+bf.2", False), ("0.9", "1.0", False), ("1.0", "1.0+bf.1", False),
                                        ("1.0a", "1.0", None), ("beta", "alpha", None),
                                        # A pre-release or a trailing zero is not later (review 2026-12-19).
                                        ("1.4.11-rc2", "1.4.11", None), ("1.2.0", "1.2+bf.1", None), ("1.10", "1.9.9", True)]:
            with self.subTest(copy=copy, archive=archive):
                self.assertIs(later_version(copy, archive), expected)


class NewerCopyTests(FixtureMixin, unittest.TestCase):
    def test_a_copy_at_a_later_unarchived_version_is_smoked_as_it_is_and_never_restored_over(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _held(queue, "Delta", version="1.0+bf.2")  # Navarchy of Tania: 1.0.1 archived, 1.0.1+bf.2 in the queue
            _archive(done, "Rev", "rev", version="1.2.0+bf.1", runs=("G9-0985a-20261127",))
            impact["records"].append(_record("Rev", "rev", version="1.2.0+bf.1"))
            _held(queue, "Rev", version="1.3.0+bf.3")  # RevenantLib
            plan = plan_revalidation(impact, done, queue, plan_path=root / "PLAN.json", target_build=RC10)
            text = render(plan)
        for name in ("Delta", "Rev"):
            copy = _member(plan, name)["queue_copy"]
            self.assertEqual(copy["state"], "newer")
            self.assertFalse(any(RESTORE in step for step in _steps(plan, name)))  # restore-from-done is what moves it to _stale-
            self.assertTrue(any(step.startswith("newer than archive: archive after it passes") for step in _steps(plan, name)))
            self.assertFalse(_group_of(plan, name)["blocked"])
            # The smoke tests the queue copy: it is the one retargeted before the run.
            self.assertIn(str(queue / name / "working"), _group_of(plan, name)["commands"][0])
        self.assertIn("1.0+bf.2 in the queue, 1.0 in the archive", _member(plan, "Delta")["queue_copy"]["evidence"])
        self.assertEqual(plan["summary"]["newer"], 2)
        self.assertEqual(plan["summary"]["restores"], 4)  # Alpha, Beta, Gamma, Epsilon: absent
        self.assertIn("newer than archive: archive after it passes", text)

    def test_a_retarget_recorded_in_a_kept_report_still_counts(self) -> None:
        # revive --draft-report keeps the report it replaces as REVIVAL_REPORT.<version>.md (43 copies on 2026-12-19).
        from tests.test_revalidate_plan_followups import _retarget_record

        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _held(queue, "Delta", version="1.0+bf.1", game_version=RC10, report="# Revival Report: Delta\n\nREADY_FOR_LIVE_TEST\n")
            _write(queue / "Delta" / "working" / "reports" / "REVIVAL_REPORT.1.0.md", _retarget_record("1.0", "1.0+bf.1", RC10))
            plan = plan_revalidation(impact, done, queue)
        self.assertEqual(_member(plan, "Delta")["queue_copy"]["state"], "retargeted")

    def test_a_copy_behind_its_archive_is_restored_and_one_that_cannot_be_ordered_is_a_check(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Sylph", "sylph", version="1.0+bf.3", runs=("G9-0985a-20261127",))
            impact["records"].append(_record("Sylph", "sylph", version="1.0+bf.3"))
            _held(queue, "Sylph", version="1.0+bf.1")
            _held(queue, "Delta", version="1.0a")
            plan = plan_revalidation(impact, done, queue)
        self.assertEqual(_member(plan, "Sylph")["queue_copy"]["state"], "differs")
        self.assertIn("behind", _member(plan, "Sylph")["queue_copy"]["evidence"])
        self.assertTrue(_steps(plan, "Sylph")[0].startswith(RESTORE))
        self.assertEqual(_member(plan, "Delta")["queue_copy"]["state"], "check")
        self.assertFalse(any(RESTORE in step and "check:" not in step for step in _steps(plan, "Delta")))
        self.assertFalse(_group_of(plan, "Delta")["blocked"])


class DoneProviderTests(FixtureMixin, unittest.TestCase):
    def _setup(self, root: Path) -> tuple[Path, Path, dict, Path]:
        done, queue, impact = self.corpus(root)
        _archive(done, "Muda", "muda", runs=("GRP2D-20261005",), dependencies=("ORA",))
        impact["records"].append(_record("Muda", "muda"))
        rig = root / "rig"
        (rig / "mods").mkdir(parents=True)
        _write(rig / "mods" / "Lazy" / "mod_info.json", json.dumps({"id": "lw_lazylib"}))
        return done, queue, impact, rig

    def _ora(self, done: Path, name: str = "Outer-Rim-Alliance", status: str = "LIVE_VALIDATED") -> Path:
        folder = _archive(done, name, "ORA", version="0.95rc1", runs=("GRP4-20261005f",), status=status)
        info = json.loads((folder / name / "mod_info.json").read_text(encoding="utf-8"))
        _write(folder / name / "mod_info.json", json.dumps({**info, "gameVersion": "0.98a-RC8"}))
        return folder

    def test_a_live_validated_archive_provides_what_the_queue_has_no_ready_copy_of(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact, rig = self._setup(root)
            archive = self._ora(done)
            # The queue's copy is FIXES_PENDING (its latest revive), so the queue offers no ready provider.
            _held(queue, "Outer-Rim-Alliance", version="0.95rc1+bf.2")
            _write(queue / "Outer-Rim-Alliance" / "working" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.95rc1+bf.2"}))
            _write(queue / "Outer-Rim-Alliance" / "reports" / "revive" / "REVIVE.json", json.dumps({"status": "FIXES_PENDING"}))
            source = root / "install" / "mods"
            _write(source / "ORA" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.96", "gameVersion": "0.98a"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        staged = _member(plan, "Muda")["stage_providers"]
        self.assertEqual([(p["mod_id"], p["workspace"], p["source"], p["provided_by"]) for p in staged],
                         [("ORA", "Outer-Rim-Alliance", str(archive / "Outer-Rim-Alliance"), "Done")])
        self.assertFalse(_group_of(plan, "Muda")["blocked"])
        self.assertEqual(_group_of(plan, "Muda")["providers"],
                         [f"ORA 0.95rc1 from Done ({archive / 'Outer-Rim-Alliance'})"])
        # ORA's own group smokes its newer queue copy: the rig cannot hold both, so the order is named (review 2026-12-19).
        ora_group = _group_of(plan, "Outer-Rim-Alliance")["group"]
        archived = [n for n in _group_of(plan, "Muda")["notes"] if "staged from its archive" in n]
        self.assertEqual(len(archived), 1)
        self.assertIn(f"group {ora_group} smokes its queue copy: run this group first", archived[0])
        self.assertFalse(any("staged from its archive" in n for n in _group_of(plan, "Outer-Rim-Alliance")["notes"]))

    def test_a_provider_from_an_outside_source_says_so(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact, rig = self._setup(root)
            source = root / "install" / "mods"
            _write(source / "ORA" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.96", "gameVersion": "0.98a"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        self.assertEqual([p["provided_by"] for p in _member(plan, "Muda")["stage_providers"]], ["provider source"])
        self.assertEqual(_group_of(plan, "Muda")["providers"], [f"ORA 0.96 from {source / 'ORA'}"])

    def test_an_archived_provider_s_own_dependencies_are_followed(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact, rig = self._setup(root)
            folder = self._ora(done)
            info = json.loads((folder / "Outer-Rim-Alliance" / "mod_info.json").read_text(encoding="utf-8"))
            _write(folder / "Outer-Rim-Alliance" / "mod_info.json", json.dumps({**info, "dependencies": [{"id": "orabase"}]}))
            base = _archive(done, "Ora-Base", "orabase", runs=("GRP4-20261005f",))
            _write(base / "Ora-Base" / "mod_info.json", json.dumps({"id": "orabase", "version": "2.0", "gameVersion": "0.98a-RC8"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[])
        self.assertEqual([(p["mod_id"], p["provided_by"]) for p in _member(plan, "Muda")["stage_providers"]],
                         [("ORA", "Done"), ("orabase", "Done")])
        self.assertFalse(_group_of(plan, "Muda")["blocked"])

    def test_a_ready_queue_copy_comes_before_done_and_done_before_an_outside_source(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact, rig = self._setup(root)
            self._ora(done)
            source = root / "install" / "mods"
            _write(source / "ORA" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.96", "gameVersion": "0.98a"}))
            from_done = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
            _write(queue / "OraWs" / "working" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.95rc1+bf.2"}))
            _write(queue / "OraWs" / "reports" / "revive" / "REVIVE.json", json.dumps({"status": "UNATTENDED_DONE"}))
            from_queue = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        self.assertEqual(_member(from_done, "Muda")["stage_providers"][0]["provided_by"], "Done")
        self.assertEqual([(p["workspace"], p["provided_by"]) for p in _member(from_queue, "Muda")["stage_providers"]],
                         [("OraWs", "queue")])

    def test_a_closed_unvalidated_or_flat_archive_provides_nothing(self) -> None:
        for case in ("closed", "unvalidated", "flat"):
            with self.subTest(case=case), resolved_temp_dir() as root:
                done, queue, impact, rig = self._setup(root)
                if case == "flat":  # 100.20, parked: never read as an archive
                    _write(done / "ORA-0.95" / "mod_info.json", json.dumps({"id": "ORA", "version": "0.95", "gameVersion": "0.98a"}))
                else:
                    self._ora(done, status="SUPERSEDED" if case == "closed" else "READY_FOR_LIVE_TEST")
                plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[])
                self.assertTrue(_group_of(plan, "Muda")["blocked"])
                self.assertTrue(any("ORA" in step for step in _steps(plan, "Muda")))

    def test_two_validated_archives_of_one_id_are_a_problem_not_a_guess(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact, rig = self._setup(root)
            self._ora(done)
            self._ora(done, "ORA-copy")
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[])
        self.assertTrue(_group_of(plan, "Muda")["blocked"])
        self.assertTrue(any("two or more live-validated archives" in step for step in _steps(plan, "Muda")))


class RetargetBuildTests(FixtureMixin, unittest.TestCase):
    def test_the_retarget_step_names_the_plan_s_target_build(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue, target_build=RC10)
            unknown = plan_revalidation(impact, done, queue)
        retarget = next(c for c in _group_of(plan, "Delta")["commands"] if c.startswith("bridgeforge retarget"))
        self.assertTrue(retarget.endswith(f'--build "{RC10}" --apply'), retarget)
        # No build read from the new core: no retarget step, since target.json might name another build.
        self.assertFalse(any(c.startswith("bridgeforge retarget") for c in _group_of(unknown, "Delta")["commands"]))
        self.assertTrue(any("target build" in step for step in _group_of(unknown, "Delta")["notes"]))

    def test_retarget_build_overrides_target_json_and_needs_none(self) -> None:
        from bridgeforge import target_bump

        with resolved_temp_dir() as root:
            working = root / "In operation" / "A" / "working"
            _write(working / "mod_info.json", json.dumps({"id": "a", "version": "1.0", "gameVersion": "0.98.5a-RC9"}))
            impact = root / "TARGET_IMPACT.json"
            impact.write_text(json.dumps({"old_core_build": "0.98.5a-RC9", "new_core_build": RC10, "records": [{"mod": "A/working", "path": str(working), "verdict": "CLEAN"}]}), encoding="utf-8")
            args = argparse.Namespace(command="retarget", impact=impact, apply=True, json=True, build=RC10)
            out = io.StringIO()
            with patch.object(target_bump, "state_dir", return_value=root / "state"), \
                    patch.object(target_bump, "apply_retarget", return_value={"new": "1.0+bf.1"}) as applied, \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = target_bump.run_cli(args)
            # A target.json naming another build loses to --build.
            from bridgeforge.targets import set_target
            from tests.test_target_bump import _core

            set_target(root / "state", _core(root, "old", "0.98.5a-RC9"))
            with patch.object(target_bump, "state_dir", return_value=root / "state"), \
                    patch.object(target_bump, "apply_retarget", return_value={"new": "1.0+bf.1"}) as again, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                target_bump.run_cli(args)
        self.assertEqual(code, 0)
        self.assertEqual(applied.call_args.args[1], RC10)
        self.assertEqual(again.call_args.args[1], RC10)
        self.assertEqual(json.loads(out.getvalue())[0]["action"], "retarget")

    def test_retarget_without_build_or_target_is_an_error(self) -> None:
        from bridgeforge import target_bump

        with resolved_temp_dir() as root:
            impact = root / "TARGET_IMPACT.json"
            impact.write_text(json.dumps({"records": []}), encoding="utf-8")
            err = io.StringIO()
            with patch.object(target_bump, "state_dir", return_value=root / "state"), contextlib.redirect_stderr(err):
                code = target_bump.run_cli(argparse.Namespace(command="retarget", impact=impact, apply=False, json=True, build=None))
        self.assertEqual(code, 2)
        self.assertIn("no target set", err.getvalue())


if __name__ == "__main__":
    unittest.main()

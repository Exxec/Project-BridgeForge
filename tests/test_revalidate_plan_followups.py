"""revalidate-plan follow-ups (ROADMAP-3 item 95.11, owner 2026-12-19: "Yes"): done-audit first, then a restore only for a
queue copy that differs from its archive by evidence ("check" where none decides it); groups already live-validated on the
target build exempt; providers found with `probe-group plan`'s resolver and staged; `retarget --apply` for CLEAN members
before their smoke run."""
from __future__ import annotations

import contextlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.probe.revalidate_plan import plan_revalidation, render
from bridgeforge.probe.revalidate_steps import AUDIT_TIME
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_revalidate_plan import RESTORE, FixtureMixin, _archive, _group_of, _record

RC10 = "0.98.5a-RC10"


def _steps(plan: dict, workspace: str) -> list[str]:
    return next((p["steps"] for g in plan["groups"] for p in g["prerequisites"] if p["workspace"] == workspace), [])


def _member(plan: dict, workspace: str) -> dict:
    return next(m for g in plan["groups"] for m in g["members"] if m["workspace"] == workspace)


def _held(queue: Path, name: str, version: str = "1.0", game_version: str = "0.98.5a-RC9", report: str | None = None) -> None:
    _write(queue / name / "working" / "mod_info.json", json.dumps({"id": name.lower(), "version": version, "gameVersion": game_version}))
    if report is not None:
        _write(queue / name / "working" / "reports" / "REVIVAL_REPORT.md", report)


def _retarget_record(old: str, new: str, build: str) -> str:
    """What `retarget --apply` writes (target_bump.retarget_note through workspace_tools.bump_version)."""
    return (f"# Revival report\n\n## {new} (2026-12-19) (BridgeForge by Exxec)\n\nRetargeted to Starsector {build} (gameVersion "
            f"0.98.5a-RC9 -> {build}): `target-impact` found no API, linkage or data change affecting this mod. Not yet live-tested "
            f"on {build}.\n\nVersion {old} -> {new}.\n\nREADY_FOR_LIVE_TEST\n")


def _rc10_archive(done: Path, name: str, mod_id: str, test_id: str, rig: str = f"{RC10} rig", **kwargs) -> Path:
    """An archive whose last live run is recorded with the build its core reported (`rig_label`)."""
    folder = _archive(done, name, mod_id, **kwargs)
    _write(folder / "workspace" / "REVIVAL_REPORT.md",
           f"# Report\n\n## Live probe run G1-0985a-20261127 (group run, 0.98.5a-RC9 rig)\n\nPASS\n\n"
           f"## Live run {test_id} (2026-12-18, {rig})\n\nPASS\n\nLIVE_VALIDATED\n")
    return folder


class QueueStateTests(FixtureMixin, unittest.TestCase):
    def test_a_held_copy_of_another_version_is_restored_and_the_versions_are_the_evidence(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _held(queue, "Delta", version="0.9")
            plan = plan_revalidation(impact, done, queue)
        steps = _steps(plan, "Delta")
        self.assertEqual(steps[0], f'{RESTORE} "{done / "Delta"}" --queue "{queue}" --for-retarget')
        self.assertEqual(_member(plan, "Delta")["queue_copy"], {"state": "differs", "evidence": "version 0.9 in the queue, 1.0 in the archive (behind)"})
        self.assertFalse(_group_of(plan, "Delta")["blocked"])

    def test_a_copy_retargeted_from_this_archive_is_tested_as_it_is(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _held(queue, "Delta", version="1.0+bf.1", game_version=RC10, report=_retarget_record("1.0", "1.0+bf.1", RC10))
            _held(queue, "Gamma", version="1.0+bf.1", game_version=RC10, report=_retarget_record("0.8", "1.0+bf.1", RC10))
            # A version with a space, as bump_version writes it (review 2026-12-19: "0.4.5 Alpha" read as differing).
            _archive(done, "Kappa", "kappa", version="0.4.5 Alpha", runs=("G5-0985a-20261127",))
            impact["records"].append(_record("Kappa", "kappa", version="0.4.5 Alpha"))
            _held(queue, "Kappa", version="0.4.5 Alpha+bf.1", game_version=RC10,
                  report=_retarget_record("0.4.5 Alpha", "0.4.5 Alpha+bf.1", RC10))
            plan = plan_revalidation(impact, done, queue)
        self.assertFalse(any(RESTORE in step for step in _steps(plan, "Delta")))  # replanning after retarget restores nothing
        self.assertEqual(_member(plan, "Delta")["queue_copy"]["state"], "retargeted")
        self.assertIn(RC10, _member(plan, "Delta")["queue_copy"]["evidence"])
        # A retarget recorded from another version is not this archive's; the copy is still later than the archive (1.0), so
        # it is newer, smoked as it is, never restored over (owner 2026-12-19; round 2).
        self.assertEqual(_member(plan, "Gamma")["queue_copy"]["state"], "newer")
        self.assertFalse(any(RESTORE in step for step in _steps(plan, "Gamma")))
        self.assertEqual(_member(plan, "Kappa")["queue_copy"]["state"], "retargeted")

    def test_a_held_copy_of_the_same_version_follows_done_audit_and_is_a_check_without_it(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            for name in ("Alpha", "Beta", "Gamma", "Delta"):
                _held(queue, name)
            audit = {"mode": "DONE_AUDIT", "done": str(done), "queue": str(queue), "code": {"head": "abc123"}, AUDIT_TIME: time.time() + 3600,
                     "mods": [{"mod": "Delta", "status": "STALE", "stale": True}, {"mod": "Gamma", "status": "CLEAN", "stale": False},
                              {"mod": "Alpha", "status": "ERROR", "stale": None}]}
            plan = plan_revalidation(impact, done, queue, audit=audit)
            other_queue = plan_revalidation(impact, done, queue, audit={**audit, "queue": str(root / "elsewhere")})
            # Gamma's copy changed after the audit that found it equal, or the audit's time is unknown: no longer evidence.
            older = plan_revalidation(impact, done, queue, audit={**audit, AUDIT_TIME: 0})
            untimed = plan_revalidation(impact, done, queue, audit={k: v for k, v in audit.items() if k != AUDIT_TIME})
        self.assertTrue(_steps(plan, "Delta")[0].startswith(RESTORE))
        self.assertIn("done-audit", _member(plan, "Delta")["queue_copy"]["evidence"])
        self.assertEqual(_member(plan, "Gamma")["queue_copy"]["state"], "same")
        self.assertFalse(any(RESTORE in step or "check" in step for step in _steps(plan, "Gamma")))
        for name in ("Alpha", "Beta"):  # done-audit could not compare Alpha; Beta has no record
            self.assertEqual(_member(plan, name)["queue_copy"]["state"], "check")
            self.assertTrue(any(step.startswith("check:") for step in _steps(plan, name)))
        self.assertEqual(plan["summary"]["checks"], 2)
        self.assertFalse(_group_of(plan, "Delta")["blocked"])  # a restore is setup, not a blocker
        self.assertIn("changed after that audit", _member(older, "Gamma")["queue_copy"]["evidence"])
        self.assertEqual(_member(untimed, "Gamma")["queue_copy"]["state"], "check")
        self.assertEqual(_member(other_queue, "Delta")["queue_copy"]["state"], "check")  # an audit of another queue is not evidence

    def test_done_audit_on_the_current_code_is_the_first_step(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
            text = render(plan)
        self.assertEqual(plan["first_steps"][0], f'bridgeforge done-audit --done "{done}" --queue "{queue}" --vanilla-core @target')
        self.assertIn("## First", text)
        self.assertLess(text.index("done-audit"), text.index("## Groups"))


class ExemptTests(FixtureMixin, unittest.TestCase):
    def test_a_group_live_validated_on_the_target_build_is_exempt_with_its_test_id(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _rc10_archive(done, "SA", "sa", "RC10-SA1-0985a-20261217")
            _rc10_archive(done, "Old", "old", "RC10-X1-0985a-20261217", rig="0.98.5a-RC9 rig")
            impact["records"] += [_record("SA", "sa"), _record("Old", "old")]
            plan = plan_revalidation(impact, done, queue, target_build=RC10)
            without_build = plan_revalidation(impact, done, queue)
            text = render(plan)
        group = _group_of(plan, "SA")
        self.assertEqual(group["exempt"], {"test_id": "RC10-SA1-0985a-20261217", "build": RC10})
        self.assertEqual((group["smoke"], group["live"], group["commands"], group["prerequisites"]), (False, False, [], []))
        self.assertIsNone(_group_of(plan, "Old")["exempt"])  # its run's core reported RC9
        self.assertTrue(_group_of(plan, "Old")["smoke"])
        self.assertIsNone(_group_of(plan, "Delta")["exempt"])  # the fixture's runs name no RC10 rig
        self.assertEqual(plan["summary"]["exempt"], 1)
        self.assertIsNone(_group_of(without_build, "SA")["exempt"])  # no target build read: nothing is exempt
        self.assertIn("exempt: live-validated on 0.98.5a-RC10 (RC10-SA1-0985a-20261217)", text)

    def test_a_run_named_only_in_the_archive_note_exempts_nothing(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            folder = _archive(done, "Noted", "noted", note_test="RC10-N1-0985a-20261218")
            _write(folder / "ARCHIVE_NOTE.md", f"Revival for Starsector {RC10}.\n\nLive-validated 2026-12-18 (test RC10-N1-0985a-20261218).\n")
            impact["records"].append(_record("Noted", "noted"))
            plan = plan_revalidation(impact, done, queue, target_build=RC10)
        self.assertIsNone(_group_of(plan, "Noted")["exempt"])  # the note records no build the core reported


class ProviderTests(FixtureMixin, unittest.TestCase):
    def _rig(self, root: Path) -> Path:
        rig = root / "rig"
        _write(rig / "mods" / "Magic" / "mod_info.json", json.dumps({"id": "magiclib", "dependencies": [{"id": "lw_lazylib"}]}))
        return rig

    def test_a_provider_the_resolver_finds_is_staged_and_does_not_block(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            source = root / "modpack" / "mods"
            _write(source / "LazyLib" / "mod_info.json", json.dumps({"id": "lw_lazylib", "version": "3.0", "gameVersion": "0.98a-RC8"}))
            rig = self._rig(root)
            before = sorted(p.relative_to(rig).as_posix() for p in rig.rglob("*"))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
            after = sorted(p.relative_to(rig).as_posix() for p in rig.rglob("*"))
        alpha = _member(plan, "Alpha")
        self.assertEqual([(p["mod_id"], p["workspace"], p["source"]) for p in alpha["stage_providers"]],
                         [("lw_lazylib", "LazyLib", str(source / "LazyLib"))])
        self.assertFalse(any("lw_lazylib" in step for step in _steps(plan, "Alpha")))
        self.assertEqual(_group_of(plan, "Alpha")["providers"], ["lw_lazylib 3.0 from " + str(source / "LazyLib")])
        self.assertTrue(any("--stage-providers" in c for c in _group_of(plan, "Alpha")["commands"]))
        self.assertEqual(before, after)  # the rig's mods/ is read, never written
        self.assertEqual(plan["summary"]["providers_staged"], 1)

    def test_a_provider_s_own_dependency_the_rig_holds_is_not_staged_again(self) -> None:
        # The resolver follows armaa's dependencies without looking in the rig; stage_providers would refuse a differing copy.
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("armaa",))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Arma" / "mod_info.json", json.dumps({"id": "armaa", "version": "3.3.9", "gameVersion": "0.98a",
                                                                 "dependencies": [{"id": "lw_lazylib"}]}))
            _write(source / "LazyLib" / "mod_info.json", json.dumps({"id": "lw_lazylib", "version": "3.0", "gameVersion": "0.98a"}))
            rig = self._rig(root)
            _write(rig / "mods" / "LazyLib-3.0.0" / "mod_info.json", json.dumps({"id": "lw_lazylib"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        self.assertEqual([p["mod_id"] for p in _member(plan, "Theta")["stage_providers"]], ["armaa"])
        self.assertFalse(_group_of(plan, "Theta")["blocked"])

    def test_a_provider_s_dependency_only_the_rig_holds_does_not_block(self) -> None:
        # The resolver reports lw_lazylib as having no provider (no source holds it); the rig has it, so nothing is missing.
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("armaa",))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Arma" / "mod_info.json", json.dumps({"id": "armaa", "version": "3.3.9", "gameVersion": "0.98a",
                                                                 "dependencies": [{"id": "lw_lazylib"}]}))
            rig = self._rig(root)
            _write(rig / "mods" / "LazyLib-3.0.0" / "mod_info.json", json.dumps({"id": "lw_lazylib"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        self.assertEqual([p["mod_id"] for p in _member(plan, "Theta")["stage_providers"]], ["armaa"])
        self.assertEqual(_steps(plan, "Theta"), [f'{RESTORE} "{done / "Theta"}" --queue "{queue}" --for-retarget'])
        self.assertFalse(_group_of(plan, "Theta")["blocked"])

    def test_a_dependency_of_a_dependency_is_found_and_one_no_provider_covers_blocks(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("magiclib",))
            _archive(done, "Iota", "iota", runs=("G8-0985a-20261127",), dependencies=("nowhere",))
            impact["records"] += [_record("Theta", "theta"), _record("Iota", "iota")]
            plan = plan_revalidation(impact, done, queue, rig=self._rig(root), provider_sources=[])
        # magiclib is in the rig but needs lw_lazylib, which is not: the closure finds it, no provider covers it.
        self.assertTrue(any("lw_lazylib" in step for step in _steps(plan, "Theta")))
        self.assertTrue(_group_of(plan, "Theta")["blocked"])
        self.assertTrue(any("nowhere" in step and "no ready provider" in step for step in _steps(plan, "Iota")))
        self.assertTrue(_group_of(plan, "Iota")["blocked"])


class RetargetTests(FixtureMixin, unittest.TestCase):
    def test_clean_members_are_retargeted_before_the_smoke_run(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue, plan_path=root / "out" / "PLAN.json", target_build=RC10)
        commands = _group_of(plan, "Beta")["commands"]  # Alpha CLEAN, Beta BREAKS
        impact_dir = root / "out" / f"retarget-group-{_group_of(plan, 'Beta')['group']}"
        self.assertEqual(commands[0], f'bridgeforge target-impact "C:/old/starsector-core" "C:/new/starsector-core" '
                                      f'"{queue / "Alpha" / "working"}" --write "{impact_dir}"')
        self.assertEqual(commands[1], f'bridgeforge retarget --impact "{impact_dir / "TARGET_IMPACT.json"}" --build "{RC10}" --apply')
        self.assertTrue(commands[2].startswith("bridgeforge probe-group install"))
        self.assertFalse(any("Beta" in c for c in commands[:2]))  # BREAKS is fixed first, never retargeted as it is

    def test_a_workspace_root_is_labelled_by_its_workspace(self) -> None:
        # So target-impact over several members' working/ folders keeps one record (and one checkpoint line) each.
        from bridgeforge.target_impact import discover_mods

        with resolved_temp_dir() as root:
            _write(root / "A" / "working" / "mod_info.json", '{"id": "a"}')
            _write(root / "B" / "working" / "mod_info.json", '{"id": "b"}')
            found = discover_mods([root / "A" / "working", root / "B" / "working"])
        self.assertEqual([label for label, _ in found], ["A/working", "B/working"])


class CliTests(FixtureMixin, unittest.TestCase):
    def test_the_command_reads_the_target_build_from_the_new_core_and_the_done_audit_beside_done(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _rc10_archive(done, "SA", "sa", "RC10-SA1-0985a-20261217")
            impact["records"].append(_record("SA", "sa"))
            _held(queue, "Gamma")
            _held(queue, "Delta")
            _write(done / "DONE_AUDIT.json", json.dumps({"mode": "DONE_AUDIT", "done": str(done), "queue": str(queue),
                                                         "mods": [{"mod": "Gamma", "stale": True}, {"mod": "Delta", "stale": False}]}))
            (root / "i.json").write_text(json.dumps(impact), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch("bridgeforge.game_version.core_game_version", return_value=RC10) as read, \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["revalidate-plan", "--impact", str(root / "i.json"), "--done", str(done), "--queue", str(queue), "--json"])
            plan = json.loads(out.getvalue())
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(Path(read.call_args.args[0]), Path("C:/new/starsector-core"))
        self.assertEqual(plan["target_build"], RC10)
        self.assertEqual(_group_of(plan, "SA")["exempt"]["test_id"], "RC10-SA1-0985a-20261217")
        self.assertTrue(_steps(plan, "Gamma")[0].startswith(RESTORE))
        self.assertEqual(_member(plan, "Delta")["queue_copy"]["state"], "same")  # audited after the copy was written


class ProgressExemptionTests(unittest.TestCase):
    def test_the_planner_is_exempt_from_the_progress_rule_by_the_owner_s_decision(self) -> None:
        from bridgeforge.progress import LONG_RUNNING_COMMANDS, NOT_LONG_RUNNING

        self.assertIn("owner 2026-12-19", NOT_LONG_RUNNING[("revalidate-plan",)])
        self.assertNotIn(("revalidate-plan",), LONG_RUNNING_COMMANDS)


if __name__ == "__main__":
    unittest.main()

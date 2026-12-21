"""revalidate-plan names every provider a group's smoke runs against (ROADMAP-3 item 95.11 follow-up, owner 2026-12-20: "yes to
all"). The G30 rerun plan did not list RetroLib because the rig already held it; the smoke ran against the rig's copy. A provider
the rig holds is now listed with its folder and version and never staged; without a rig the sources' providers are listed and
nothing is staged or blocked."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.probe.probe_group import stage_providers
from bridgeforge.probe.revalidate_plan import plan_revalidation, render
from tests.support import link_dir, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_revalidate_plan import FixtureMixin, _archive, _group_of, _record
from tests.test_revalidate_plan_followups import _member, _rc10_archive, _steps


def _rig(root: Path) -> Path:
    rig = root / "rig"
    _write(rig / "mods" / "Magic" / "mod_info.json", json.dumps({"id": "magiclib", "version": "1.5.6", "dependencies": [{"id": "lw_lazylib"}]}))
    _write(rig / "mods" / "LazyLib-3.0.0" / "mod_info.json", json.dumps({"id": "lw_lazylib", "version": {"major": 3, "minor": 0, "patch": 0}}))
    return rig


class HeldProviderTests(FixtureMixin, unittest.TestCase):
    def test_providers_the_rig_holds_are_listed_with_folder_and_version_and_never_staged(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("magiclib",))
            impact["records"].append(_record("Theta", "theta"))
            plan = plan_revalidation(impact, done, queue, rig=_rig(root), provider_sources=[])
        theta = _member(plan, "Theta")
        self.assertEqual(theta["rig_providers"], [{"mod_id": "lw_lazylib", "folder": "LazyLib-3.0.0", "version": "3.0.0"},
                                                  {"mod_id": "magiclib", "folder": "Magic", "version": "1.5.6"}])
        self.assertEqual(theta["stage_providers"], [])
        group = _group_of(plan, "Theta")
        self.assertEqual(group["providers_held"], ["lw_lazylib 3.0.0 (the rig's mods/LazyLib-3.0.0)", "magiclib 1.5.6 (the rig's mods/Magic)"])
        self.assertEqual(group["providers"], [])
        self.assertFalse(group["blocked"])
        self.assertEqual(plan["summary"]["providers_held"], 2)
        text = render(plan)
        self.assertIn("- provider the rig holds: magiclib 1.5.6 (the rig's mods/Magic)", text)
        self.assertIn("0 provider(s) to stage, 2 the rig already holds.", text)

    def test_a_staged_provider_s_own_dependency_the_rig_holds_is_listed_as_held(self) -> None:
        # G30R2: Roider Union staged from a source, RetroLib (its dependency) already in the rig.
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider",))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a",
                                                                   "dependencies": [{"id": "lw_lazylib"}]}))
            plan = plan_revalidation(impact, done, queue, rig=_rig(root), provider_sources=[source])
        theta = _member(plan, "Theta")
        self.assertEqual([p["mod_id"] for p in theta["stage_providers"]], ["roider"])
        self.assertEqual([p["mod_id"] for p in theta["rig_providers"]], ["lw_lazylib"])
        self.assertFalse(_group_of(plan, "Theta")["blocked"])

    def test_a_dependency_on_another_member_of_the_group_is_not_a_provider(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("kappa",))
            _archive(done, "Kappa", "kappa", runs=("G7-0985a-20261127",))
            impact["records"] += [_record("Theta", "theta"), _record("Kappa", "kappa")]
            rig = _rig(root)
            _write(rig / "mods" / "Kappa" / "mod_info.json", json.dumps({"id": "kappa", "version": "1.0"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[])
        self.assertEqual(_member(plan, "Theta")["rig_providers"], [])
        self.assertEqual(_group_of(plan, "Theta")["providers_held"], [])

    def test_a_group_member_reached_through_a_held_provider_is_not_a_provider(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("magiclib",))
            _archive(done, "Kappa", "kappa", runs=("G7-0985a-20261127",))
            impact["records"] += [_record("Theta", "theta"), _record("Kappa", "kappa")]
            rig = _rig(root)
            _write(rig / "mods" / "Magic" / "mod_info.json", json.dumps({"id": "magiclib", "version": "1.5.6", "dependencies": [{"id": "kappa"}]}))
            _write(rig / "mods" / "Kappa" / "mod_info.json", json.dumps({"id": "kappa", "version": "1.0"}))
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[])
        self.assertEqual([p["mod_id"] for p in _member(plan, "Theta")["rig_providers"]], ["magiclib"])

    def test_a_held_provider_a_source_also_has_is_listed_as_held_and_not_staged(self) -> None:
        # stage_providers would refuse the rig's copy if the source's differs (LazyLib from the real install, 2026-12-19).
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider",))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a",
                                                                   "dependencies": [{"id": "lw_lazylib"}]}))
            _write(source / "LazyLib" / "mod_info.json", json.dumps({"id": "lw_lazylib", "version": "3.0.1", "gameVersion": "0.98a"}))
            plan = plan_revalidation(impact, done, queue, rig=_rig(root), provider_sources=[source])
        theta = _member(plan, "Theta")
        self.assertEqual([p["mod_id"] for p in theta["stage_providers"]], ["roider"])
        self.assertEqual([(p["mod_id"], p["version"]) for p in theta["rig_providers"]], [("lw_lazylib", "3.0.0")])

    def test_an_exempt_group_lists_no_provider(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _rc10_archive(done, "Theta", "theta", "RC10-T1-0985a-20261218", dependencies=("magiclib",))
            impact["records"].append(_record("Theta", "theta"))
            plan = plan_revalidation(impact, done, queue, rig=_rig(root), provider_sources=[], target_build="0.98.5a-RC10")
        group = _group_of(plan, "Theta")
        self.assertTrue(group["exempt"])
        self.assertEqual(group["providers_held"], [])

    def test_without_a_rig_the_sources_providers_are_listed_and_nothing_is_staged_or_blocked(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider", "nowhere"))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a"}))
            plan = plan_revalidation(impact, done, queue, provider_sources=[source])
        theta = _member(plan, "Theta")
        self.assertEqual([(p["mod_id"], p["provided_by"]) for p in theta["providers_no_rig"]], [("roider", "provider source")])
        self.assertNotIn("stage_providers", theta)
        self.assertFalse(any("nowhere" in step for step in _steps(plan, "Theta")))
        group = _group_of(plan, "Theta")
        self.assertFalse(group["blocked"])
        self.assertEqual(group["providers"], [])
        self.assertIn("- provider (no rig's mods/ was read, so whether to stage it is not known): roider 2.3.2 from " + str(source / "Roider"),
                      render(plan))

    def test_without_a_rig_a_queue_not_made_yet_plans_restores_and_does_not_crash(self) -> None:
        with resolved_temp_dir() as root:
            done, _, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider",))
            impact["records"].append(_record("Theta", "theta"))
            plan = plan_revalidation(impact, done, root / "new-queue")
        self.assertEqual(_member(plan, "Theta")["queue_copy"]["state"], "absent")
        self.assertEqual(_member(plan, "Theta")["providers_no_rig"], [])

    def test_a_rig_without_mods_is_read_as_no_rig(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider",))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a"}))
            (root / "rig").mkdir()
            plan = plan_revalidation(impact, done, queue, rig=root / "rig", provider_sources=[source])
        self.assertEqual([p["mod_id"] for p in _member(plan, "Theta")["providers_no_rig"]], ["roider"])
        self.assertFalse(_group_of(plan, "Theta")["blocked"])

    def test_a_dependency_a_held_provider_needs_and_the_rig_lacks_is_looked_up(self) -> None:
        # Theta needs roider (staged); roider needs lw_lazylib, which the rig holds; the rig's LazyLib needs xlib, which the rig
        # lacks. The resolver follows only the source copies, so xlib is looked up from the rig's copy (review 2026-12-20).
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider",))
            _archive(done, "Iota", "iota", runs=("G8-0985a-20261127",), dependencies=("roider",))
            impact["records"] += [_record("Theta", "theta"), _record("Iota", "iota")]
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a",
                                                                   "dependencies": [{"id": "lw_lazylib"}]}))
            rig = _rig(root)
            _write(rig / "mods" / "LazyLib-3.0.0" / "mod_info.json", json.dumps({"id": "lw_lazylib", "version": "3.0.0", "dependencies": [{"id": "xlib"}]}))
            with_x = root / "xsource" / "mods"
            _write(with_x / "XLib" / "mod_info.json", json.dumps({"id": "xlib", "version": "1.0", "gameVersion": "0.98a"}))
            staged = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source, with_x])
            blocked = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
        self.assertEqual([p["mod_id"] for p in _member(staged, "Theta")["stage_providers"]], ["roider", "xlib"])
        self.assertFalse(_group_of(staged, "Theta")["blocked"])
        self.assertTrue(any("xlib" in step for step in _steps(blocked, "Theta")))
        self.assertTrue(_group_of(blocked, "Theta")["blocked"])

    def test_install_stages_only_what_a_real_plan_stages_never_a_held_provider(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("roider", "magiclib"))
            impact["records"].append(_record("Theta", "theta"))
            source = root / "install" / "mods"
            _write(source / "Roider" / "mod_info.json", json.dumps({"id": "roider", "version": "2.3.2", "gameVersion": "0.98a"}))
            _write(source / "Magic" / "mod_info.json", json.dumps({"id": "magiclib", "version": "9.9", "gameVersion": "0.98a"}))
            rig = _rig(root)
            core = root / "core"
            core.mkdir()
            link_dir(core, rig / "starsector-core")
            plan = plan_revalidation(impact, done, queue, rig=rig, provider_sources=[source])
            group = next(g for g in plan["groups"] if any(m["workspace"] == "Theta" for m in g["members"]))
            staged = stage_providers(group, queue, rig)
            magic = json.loads((rig / "mods" / "Magic" / "mod_info.json").read_text(encoding="utf-8"))
        self.assertEqual([(s["mod_id"], s["action"]) for s in staged], [("roider", "copied")])
        self.assertEqual(magic["version"], "1.5.6")  # the rig's copy, untouched


if __name__ == "__main__":
    unittest.main()

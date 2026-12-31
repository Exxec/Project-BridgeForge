"""dependency-substitutes: replacing a missing or discontinued dependency (2026-09-14)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.substitutes import required_from_scan
import io
import shutil
from contextlib import redirect_stderr, redirect_stdout

from bridgeforge.cli import main
from bridgeforge.substitutes import (
    Provider,
    dependency_graph,
    dependency_substitutes,
    load_provider_index,
    provider_for,
    provider_index,
    rank,
    revival_licence,
    save_provider_index,
    strategy,
)
from tests.support import stub_core
from tests.support import write_text as _write


def _core(root: Path) -> Path:
    core = stub_core(root / "core")
    _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nArmor,heavyarmor\n")
    _write(core / "data" / "hulls" / "wing_data.csv", "id,variant\ntalon_wing,t\n")
    _write(core / "data" / "hulls" / "lasher.ship", json.dumps({"hullId": "lasher", "hullSize": "FRIGATE"}))
    _write(core / "data" / "weapons" / "weapon_data.csv", "name,id\nLight MG,lightmg\n")
    return core


def _addon(root: Path) -> Path:
    """A Communist-Clouds-like add-on: builds another mod's hull mod in and fields its wing."""
    mod = root / "addon"
    _write(mod / "mod_info.json", json.dumps({"id": "addon", "name": "Addon", "version": "1", "gameVersion": "0.98a-RC8", "dependencies": [{"id": "oldsector"}]}))
    _write(mod / "data" / "variants" / "x.variant", json.dumps({"variantId": "x", "hullId": "lasher", "hullMods": ["old_red_army"], "wings": ["old_yak_wing"]}))
    return mod


def _provider(root: Path, name: str, game_version: str, hullmods: str, wings: str) -> Path:
    mod = root / "mods" / name
    _write(mod / "mod_info.json", json.dumps({"id": name, "name": name, "version": "1", "gameVersion": game_version}))
    _write(mod / "data" / "hullmods" / "hull_mods.csv", "name,id\n" + hullmods)
    _write(mod / "data" / "hulls" / "wing_data.csv", "id,variant\n" + wings)
    return mod


class ProviderIndexTests(unittest.TestCase):
    """ROADMAP P14 items 2-3: the provider index as an artefact, and the queue-wide dependency graph."""

    def test_index_round_trip_keeps_ids_and_versions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "oldsector", "0.9a", "Red,old_red_army\n", "old_yak_wing,v\n")
            info = root / "mods" / "oldsector" / "mod_info.json"
            info.write_text(json.dumps({"id": "oldsector", "name": "Old Sector", "gameVersion": "0.9a", "version": {"major": 1, "minor": 2, "patch": 3}}), encoding="utf-8")
            summary = save_provider_index(provider_index([root / "mods"]), root / "state" / "index.json", [root / "mods"])
            loaded = load_provider_index(root / "state" / "index.json")
        self.assertEqual(summary["providers"], 1)
        self.assertEqual((loaded[0].mod_id, loaded[0].version, loaded[0].game_version), ("oldsector", "1.2.3", "0.9a"))
        self.assertEqual(loaded[0].provides["hullmod"], {"old_red_army"})

    def test_an_indexed_provider_still_counts_after_its_folder_is_gone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "newsector", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            save_provider_index(provider_index([root / "mods"]), root / "index.json", [root / "mods"])
            shutil.rmtree(root / "mods" / "newsector")
            without = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none")
            with_index = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none", index_path=root / "index.json")
            bad = root / "bad.json"
            bad.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_provider_index(bad)
        self.assertEqual(without["strategy"], "STRIP_FROM_MOD")
        self.assertEqual(with_index["strategy"], "SWAP")

    def _queue(self, root: Path) -> Path:
        queue = root / "In operation"
        for name, hullmod in (("AddonA", "old_red_army"), ("AddonB", "old_red_army"), ("AddonC", "rare_mod")):
            working = queue / name / "working"
            _write(working / "mod_info.json", json.dumps({"id": name.lower(), "name": name, "gameVersion": "0.98a-RC8"}))
            _write(working / "data" / "variants" / "x.variant", json.dumps({"variantId": "x", "hullId": "lasher", "hullMods": [hullmod]}))
        _provider(root, "oldsector", "0.9a", "Red,old_red_army\n", "")
        _provider(root, "raresector", "0.9a", "Rare,rare_mod\n", "")
        return queue

    def test_graph_orders_revivals_by_how_many_queued_mods_they_unblock(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            graph = dependency_graph(self._queue(root), [root / "mods"], vanilla_core=_core(root))
        self.assertEqual(graph["queued_mods"], 3)
        self.assertEqual([(e["mod_id"], e["unblocks"]) for e in graph["revival_order"]],
                         [("oldsector", ["AddonA", "AddonB"]), ("raresector", ["AddonC"])])
        self.assertEqual(graph["unprovided"], [])

    def test_a_locked_workspace_is_left_out_of_the_graph_and_counted(self) -> None:
        import bridgeforge.substitutes as subs

        real = subs.dependency_substitutes

        def refused(working: Path, *args, **kwargs) -> dict:
            if working.parent.name == "AddonB":
                raise PermissionError(5, "Access is denied", str(working))
            return real(working, *args, **kwargs)

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(subs, "dependency_substitutes", refused), redirect_stderr(io.StringIO()) as said:
            root = Path(directory)
            graph = dependency_graph(self._queue(root), [root / "mods"], vanilla_core=_core(root))
        self.assertEqual([mod["workspace"] for mod in graph["mods"]], ["AddonA", "AddonC"])
        self.assertEqual(graph["coverage"]["could_not_read"], {"folder could not be opened": 1})
        self.assertIn("AddonB is left out", said.getvalue())

    def test_graph_checkpoint_resumes_and_progress_is_reported(self) -> None:
        from unittest import mock

        import bridgeforge.substitutes as subs

        class Stop(Exception):
            pass

        def stop_after_one(done, total, name, report, seconds):
            if done == 1:
                raise Stop

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue, checkpoint = self._queue(root), root / "graph.partial.jsonl"
            whole = dependency_graph(queue, [root / "mods"], vanilla_core=_core(root))
            with self.assertRaises(Stop):
                dependency_graph(queue, [root / "mods"], vanilla_core=_core(root), checkpoint=checkpoint, progress=stop_after_one)
            seen = []
            with mock.patch.object(subs, "dependency_substitutes", wraps=subs.dependency_substitutes) as computed:
                resumed = dependency_graph(queue, [root / "mods"], vanilla_core=_core(root), checkpoint=checkpoint,
                                           progress=lambda *a: seen.append(a[4] is None))
            self.assertEqual(computed.call_count, 2)  # AddonA came from the checkpoint
            self.assertEqual(seen, [True, False, False])
            self.assertEqual(resumed["revival_order"], whole["revival_order"])
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = main(["dependency-graph", "--queue", str(queue), "--providers", str(root / "mods"),
                             "--vanilla-core", str(_core(root)), "--write"])
            self.assertEqual(code, 0)
            self.assertFalse((queue / "DEPENDENCY_GRAPH.partial.jsonl").exists())
        self.assertIn("[1/3] AddonA: ", err.getvalue())
        self.assertIn("[3/3] AddonC: STRIP_FROM_MOD, needs raresector", err.getvalue())

    def test_graph_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = self._queue(root)
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["dependency-graph", "--queue", str(queue), "--providers", str(root / "mods"), "--vanilla-core", str(_core(root))])
        self.assertEqual(code, 0)
        self.assertIn("1. revive oldsector (0.9a, not a workspace here", out.getvalue())
        self.assertIn("unblocks 2: AddonA, AddonB", out.getvalue())


class DependencyEvidenceOnBoardTests(unittest.TestCase):
    """Owner decision 2026-09-25: the graph (A) and per-mod results (C) are recorded evidence board reads."""

    def test_graph_write_records_queue_and_per_mod_evidence_and_board_shows_both(self) -> None:
        import os
        from datetime import datetime, timezone

        from bridgeforge.project_board import project_board, render_board
        from bridgeforge.substitutes import write_dependency_graph

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = ProviderIndexTests()._queue(root)
            now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
            graph = dependency_graph(queue, [root / "mods"], vanilla_core=_core(root), write_reports=True, now=now)
            written = write_dependency_graph(graph, queue, now=now)
            recorded = json.loads((queue / "AddonA" / "reports" / "dependencies.json").read_text(encoding="utf-8"))
            markdown = (queue / "DEPENDENCY_GRAPH.md").read_text(encoding="utf-8")
            board = project_board(root)
            rendered = render_board(board)
            # A later scan makes AddonA's recorded dependencies stale.
            scan = queue / "AddonA" / "reports" / "scan-2" / "bridgeforge.compat.json"
            scan.parent.mkdir(parents=True)
            scan.write_text("{}", encoding="utf-8")
            later = (queue / "AddonA" / "reports" / "dependencies.json").stat().st_mtime + 10
            os.utime(scan, (later, later))
            stale = next(row for row in project_board(root)["mods"] if row["folder"] == "AddonA")
        self.assertEqual([Path(path).name for path in written], ["DEPENDENCY_GRAPH.json", "DEPENDENCY_GRAPH.md"])
        self.assertEqual((recorded["generated_at"], recorded["strategy"]), ("2026-09-25T12:00:00+00:00", "STRIP_FROM_MOD"))
        self.assertIn("| 1 | oldsector | 0.9a | 2: AddonA, AddonB |", markdown)
        row = next(row for row in board["mods"] if row["folder"] == "AddonA")
        self.assertEqual(row["dependencies"], {"strategy": "STRIP_FROM_MOD", "needs_revival_of": ["oldsector"], "unprovided": 0, "recorded": "2026-09-25"})
        self.assertIn("STRIP_FROM_MOD: revive oldsector (as of 2026-09-25)", rendered)
        self.assertIn("## Revival order (dependency-graph, as of 2026-09-25)", rendered)
        self.assertIn("1. oldsector: unblocks 2 (AddonA, AddonB)", rendered)
        self.assertNotIn("root-stray", json.dumps(board["layout_findings"]))  # the graph files are expected at the queue root
        self.assertIn("rescanned since dependencies.json was recorded; rerun dependency-substitutes --write", stale["warnings"])

    def test_per_mod_write_needs_the_convention_layout(self) -> None:
        from bridgeforge.substitutes import write_dependency_report

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                write_dependency_report({"strategy": "SWAP"}, root / "not-working")
            path = write_dependency_report({"strategy": "SWAP"}, root / "Mod" / "working")
            self.assertEqual(path, (root / "Mod" / "reports" / "dependencies.json").resolve())


class RevivalLicenceTests(unittest.TestCase):
    """ROADMAP P14 item 9: a dependency we would revive carries its release_policy.json decision."""

    def _policy(self, root: Path, mods: dict) -> Path:
        path = root / "policy.json"
        path.write_text(json.dumps({"schema_version": 1, "mods": mods, "default": {"local_only": False, "reason": None}}), encoding="utf-8")
        return path

    def test_decisions_by_id_or_name_and_unrecorded_is_not_releasable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy = self._policy(Path(directory), {"oldsector": {"local_only": True, "reason": "no licence"}, "Open Lib": {"local_only": False, "reason": "MIT"}})
            self.assertEqual(revival_licence("OLDSECTOR", None, policy), {"decision": "LOCAL_ONLY", "reason": "no licence"})
            self.assertEqual(revival_licence("openlib", "Open Lib", policy), {"decision": "RELEASABLE", "reason": "MIT"})
            self.assertEqual(revival_licence("unknown", "Unknown", policy)["decision"], "UNRECORDED")

    def test_revive_candidates_carry_their_licence_and_notes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "oldsector", "0.9a", "Red,old_red_army\n", "old_yak_wing,v\n")
            local = self._policy(root, {"oldsector": {"local_only": True, "reason": "author unreachable"}})
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none", policy_path=local)
            self.assertEqual(report["provider_set"][0]["licence"], {"decision": "LOCAL_ONLY", "reason": "author unreachable"})
            self.assertEqual(len(report["licence_notes"]), 1)
            self.assertIn("cannot be published", report["licence_notes"][0])
            unrecorded = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none", policy_path=self._policy(root, {}))
            self.assertIn("no licence decision", unrecorded["licence_notes"][0])
            releasable = self._policy(root, {"oldsector": {"local_only": False, "reason": "permission on file"}})
            clean = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none", policy_path=releasable)
            self.assertEqual(clean["licence_notes"], [])

    def test_current_providers_need_no_licence_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "newsector", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertNotIn("licence", report["provider_set"][0])
        self.assertEqual(report["licence_notes"], [])


class SubstituteTests(unittest.TestCase):
    def test_exact_provider_for_0_98a_means_swap(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "newsector", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            _provider(root, "halfsector", "0.98a", "Red,old_red_army\n", "")
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertEqual(report["needed"], {"hullmod": ["old_red_army"], "wing": ["old_yak_wing"]})
        self.assertEqual(report["declared_dependencies_missing"], ["oldsector"])
        self.assertEqual([(c["mod_id"], c["verdict"]) for c in report["candidates"]], [("newsector", "EXACT"), ("halfsector", "PARTIAL")])
        self.assertEqual(report["strategy"], "SWAP")

    def test_on_a_0_98_5a_core_a_0_98_5a_provider_is_current_and_a_0_98a_one_is_not(self) -> None:
        # 96.3/96.5 A8: a fixed "0.98a" never counted a 0.98.5a provider as current after the move to 0.98.5a-RC7.
        import zipfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            core = _core(root)
            with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
                jar.writestr("com/fs/starfarer/StarfarerLauncher.class", b"\xca\xfe\x00" + b"0.98.5a-RC7" + b"\x00")
            _provider(root, "rc8sector", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            _provider(root, "rc7sector", "0.98.5a-RC7", "Red,old_red_army\n", "old_yak_wing,v\n")
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=core, ops=root / "none")
        self.assertEqual(report["target_series"], "0.98.5a")
        self.assertEqual([(c["mod_id"], c["verdict"]) for c in report["candidates"]], [("rc7sector", "EXACT"), ("rc8sector", "PARTIAL")])
        self.assertEqual([item["mod_id"] for item in report["provider_set"]], ["rc7sector"])
        self.assertEqual(report["strategy"], "SWAP")

    def test_without_a_core_the_recorded_target_names_the_series(self) -> None:
        from bridgeforge.substitutes import target_series

        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            self.assertEqual(target_series(state=state), "0.98a")  # no target recorded
            (state / "target.json").write_text(json.dumps({"build": "0.98.5a-RC7", "core": "c"}), encoding="utf-8")
            self.assertEqual(target_series(state=state), "0.98.5a")
            self.assertEqual(target_series(vanilla_core=state / "no-core", state=state), "0.98a")  # a named core wins

    def test_a_full_provider_for_an_old_game_version_is_only_partial(self) -> None:
        provider = Provider("oldsector", "Old", "p", "0.9.1a")
        provider.provides["hullmod"] = {"old_red_army"}
        ranked = rank({"hullmod": {"old_red_army"}, "weapon": set(), "wing": set(), "hull": set(), "class": set()}, [provider])
        self.assertEqual(ranked[0]["verdict"], "PARTIAL")
        self.assertFalse(ranked[0]["targets_0.98a"])

    def test_nothing_visible_with_a_small_footprint_is_a_strip_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "mods").mkdir()
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertEqual(report["candidates"], [])
        self.assertEqual(report["strategy"], "STRIP_FROM_MOD")  # 2 ids in 2 places

    def test_nothing_visible_with_a_large_footprint_escalates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "mods").mkdir()
            mod = _addon(root)
            _write(mod / "data" / "variants" / "x.variant", json.dumps({"variantId": "x", "hullId": "lasher", "hullMods": ["old_a", "old_b", "old_c"], "wings": ["old_yak_wing", "old_mig_wing"]}))
            report = dependency_substitutes(mod, [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertEqual(report["strategy"], "ESCALATE")
        self.assertIn("No visible mod provides", report["reason"])

    def test_an_outdated_full_provider_means_revive_it_then_stripping_covers_small_gaps(self) -> None:
        # FX Example: FX Core (0.91a, a workspace here) provides all three classes.
        needed = {"class": {"data.scripts.fx_Particle", "data.scripts.fx_Trail", "data.scripts.fx_SharedLib"}}
        chosen = [{"name": "FX Core", "game_version": "0.91a", "targets_0.98a": False, "workspace": {"workspace": "Xenoargh-FX-Core", "manual_findings": 10}}]
        course, reason = strategy(needed, {"data.scripts.fx_Particle": 1}, chosen, set())
        self.assertEqual(course, "REVIVE_DEPENDENCY")
        self.assertIn("workspace Xenoargh-FX-Core: 10 MANUAL", reason)
        course, _reason = strategy({"weapon": {"thruster_fighter_sm"}}, {"thruster_fighter_sm": 1}, [], {"weapon:thruster_fighter_sm"})
        self.assertEqual(course, "STRIP_FROM_MOD")

    def test_an_id_only_a_large_workspace_has_is_stripped_not_revived(self) -> None:
        # Explorer Society: EZ Damage is current, but shields_formshield exists only in Rebal (84 MANUAL).
        needed = {"class": {"data.scripts.EZ_Damage"}, "hullmod": {"shields_formshield"}}
        chosen = [
            {"name": "EZ Damage", "game_version": "0.98a-RC8", "targets_0.98a": True, "covers": ["class:data.scripts.EZ_Damage"]},
            {"name": "Rebal", "game_version": "0.9a", "targets_0.98a": False, "covers": ["hullmod:shields_formshield"], "workspace": {"workspace": "Xenoargh-Rebal", "manual_findings": 84}},
        ]
        course, reason = strategy(needed, {"shields_formshield": 2}, chosen, set())
        self.assertEqual(course, "STRIP_FROM_MOD")
        self.assertIn("declare EZ Damage", reason)
        self.assertIn("hullmod:shields_formshield (only in Rebal", reason)

    def test_several_providers_together_can_cover_a_mod(self) -> None:
        # Rebal-like: one id from each of two current mods.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "redsector", "0.98a", "Red,old_red_army\n", "")
            _provider(root, "yaksector", "0.98a", "", "old_yak_wing,v\n")
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertEqual(sorted(item["mod_id"] for item in report["provider_set"]), ["redsector", "yaksector"])
        self.assertEqual(report["uncovered"], [])
        self.assertEqual(report["strategy"], "SWAP")

    def test_a_total_conversion_is_only_a_provider_when_declared(self) -> None:
        # Vacuum (a total conversion) defines thruster_fighter_sm, but Explorer Society can't run beside it.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tc = _provider(root, "vacuum", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            info = json.loads((tc / "mod_info.json").read_text(encoding="utf-8"))
            info["totalConversion"] = True
            (tc / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
            addon = _addon(root)
            report = dependency_substitutes(addon, [root / "mods"], vanilla_core=_core(root), ops=root / "none")
            self.assertEqual(report["provider_set"], [])
            self.assertEqual(report["total_conversions_excluded"], ["vacuum"])
            info = json.loads((addon / "mod_info.json").read_text(encoding="utf-8"))
            info["dependencies"] = [{"id": "vacuum"}]
            (addon / "mod_info.json").write_text(json.dumps(info), encoding="utf-8")
            report = dependency_substitutes(addon, [root / "mods"], vanilla_core=_core(root), ops=root / "none")
        self.assertEqual(report["strategy"], "SWAP")

    def test_provider_lists_jar_classes_as_dotted_names(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as directory:
            mod = Path(directory) / "fxcore"
            _write(mod / "mod_info.json", json.dumps({"id": "fxcore", "name": "FX Core", "gameVersion": "0.91a"}))
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "core.jar", "w") as archive:
                archive.writestr("data/scripts/fx_Particle.class", b"\xca\xfe\xba\xbe")
            provider = provider_for(mod)
        self.assertIn("data.scripts.fx_Particle", provider.provides["class"])


class RequiredFromScanTruncationTests(unittest.TestCase):
    """`content-reference-unresolved`/`source-import-unresolved`'s own evidence lines are capped
    (25/20 ids) for human readability, which used to be the only thing `required_from_scan` read -
    a mod with more ids than that would silently understate what dependency-substitutes/the strip
    planner see as needed. Fixed by preferring the full, untruncated data both checks now also
    store in `migration_context`.
    """

    def test_more_than_25_unresolved_content_ids_are_all_returned(self) -> None:
        from bridgeforge.scan.scanner import scan_mod
        from bridgeforge.models import TargetProfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            core = root / "core"
            _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nArmor,heavyarmor\n")
            _write(core / "data" / "hulls" / "wing_data.csv", "id,variant\ntalon_wing,t\n")
            _write(core / "data" / "hulls" / "lasher.ship", json.dumps({"hullId": "lasher", "hullSize": "FRIGATE"}))
            _write(core / "data" / "weapons" / "weapon_data.csv", "name,id\nLight MG,lightmg\n")
            mod = root / "mod"
            _write(mod / "mod_info.json", json.dumps({"id": "many", "name": "Many", "gameVersion": "0.98a-RC8"}))
            for i in range(30):
                _write(mod / "data" / "variants" / f"v{i}.variant", json.dumps({"variantId": f"v{i}", "hullId": "lasher", "hullMods": [f"missing_{i}"], "wings": []}))
            result = scan_mod(mod, TargetProfile(), core)
            needed, files = required_from_scan(result)
        self.assertEqual(len(needed["hullmod"]), 30)
        self.assertEqual(files["missing_15"], 1)

    def test_more_than_20_unresolved_imports_are_all_returned(self) -> None:
        from bridgeforge.scan.scanner import scan_mod
        from bridgeforge.models import TargetProfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = root / "mod"
            _write(mod / "mod_info.json", json.dumps({"id": "many", "name": "Many"}))
            for i in range(25):
                _write(mod / "src" / f"Uses{i}.java", f"package data.scripts;\nimport data.scripts.other.Foreign{i};\nclass Uses{i} {{ Foreign{i} f; }}\n")
            result = scan_mod(mod, TargetProfile())
            needed, _files = required_from_scan(result)
        self.assertEqual(len(needed["class"]), 25)


class LicenceAwareRevivalTests(unittest.TestCase):
    """ROADMAP P14 item 7/9: before recommending REVIVE_DEPENDENCY, check `release_policy.json` so
    a revived library that can't be redistributed is flagged right where the recommendation is
    made, not discovered later at `release` time.
    """

    def _policy(self, root: Path, mod_id: str, local_only: bool, reason: str = "") -> Path:
        path = root / "policy.json"
        path.write_text(json.dumps({"schema_version": 1, "mods": {mod_id: {"local_only": local_only, "reason": reason}}}), encoding="utf-8")
        return path

    def test_a_local_only_provider_is_flagged_in_the_revive_recommendation(self) -> None:
        from bridgeforge.substitutes import strategy

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            policy = self._policy(root, "fxcore", True, "Xenoargh: no licence text, author unresponsive.")
            needed = {"class": {"data.scripts.fx_Particle"}}
            chosen = [{"mod_id": "fxcore", "name": "FX Core", "game_version": "0.91a", "targets_0.98a": False, "workspace": {"workspace": "Xenoargh-FX-Core", "manual_findings": 10}}]
            course, reason = strategy(needed, {"data.scripts.fx_Particle": 1}, chosen, set(), policy)
        self.assertEqual(course, "REVIVE_DEPENDENCY")
        self.assertIn("licence: local-only", reason)
        self.assertIn("Xenoargh: no licence text", reason)

    def test_a_redistributable_provider_gets_no_licence_note(self) -> None:
        from bridgeforge.substitutes import strategy

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            policy = self._policy(root, "fxcore", False)
            needed = {"class": {"data.scripts.fx_Particle"}}
            chosen = [{"mod_id": "fxcore", "name": "FX Core", "game_version": "0.91a", "targets_0.98a": False, "workspace": {"workspace": "Xenoargh-FX-Core", "manual_findings": 10}}]
            course, reason = strategy(needed, {"data.scripts.fx_Particle": 1}, chosen, set(), policy)
        self.assertEqual(course, "REVIVE_DEPENDENCY")
        self.assertNotIn("licence", reason)

    def test_an_unlisted_mod_defaults_to_no_note(self) -> None:
        from bridgeforge.substitutes import strategy

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            policy = self._policy(root, "some-other-mod", True)
            needed = {"class": {"data.scripts.fx_Particle"}}
            chosen = [{"mod_id": "fxcore", "name": "FX Core", "game_version": "0.91a", "targets_0.98a": False, "workspace": {"workspace": "Xenoargh-FX-Core", "manual_findings": 10}}]
            course, reason = strategy(needed, {"data.scripts.fx_Particle": 1}, chosen, set(), policy)
        self.assertEqual(course, "REVIVE_DEPENDENCY")
        self.assertNotIn("licence", reason)

    def test_real_bundled_policy_flags_a_known_local_only_mod(self) -> None:
        from bridgeforge.substitutes import _licence_note

        note = _licence_note("xxx_ss_FX_mod_core", None)
        self.assertIn("licence: local-only", note)
        self.assertIn("Xenoargh", note)

    def test_dependency_substitutes_threads_the_custom_policy_path_through(self) -> None:
        # A workspace-backed revivable provider needs a real scan report on disk to compute
        # manual_findings (see _workspace_state); construct that real layout so this exercises
        # dependency_substitutes end to end, not just strategy() directly.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "oldsector_provider", "0.9.1a", "Red,old_red_army\n", "old_yak_wing,v\n")
            info_path = root / "mods" / "oldsector_provider" / "mod_info.json"
            info = json.loads(info_path.read_text(encoding="utf-8"))
            info["id"] = "oldsector"
            info_path.write_text(json.dumps(info), encoding="utf-8")

            ops = root / "ops"
            base = ops / "OldSector"
            _write(base / "working" / "mod_info.json", json.dumps({"id": "oldsector", "name": "OldSector"}))
            scan_dir = base / "reports" / "scan-1"
            _write(scan_dir / "bridgeforge.compat.json", json.dumps({"findings": [{"classification": "REVIEW"}]}))

            policy = self._policy(root, "oldsector", True, "No redistribution licence found.")
            report = dependency_substitutes(_addon(root), [root / "mods"], vanilla_core=_core(root), ops=ops, policy_path=policy)
        self.assertEqual(report["strategy"], "REVIVE_DEPENDENCY")
        self.assertIn("licence: local-only", report["reason"])


class LegacyProviderCacheTests(unittest.TestCase):
    """The per-mod folder cache the local `provider-index-update` wrote (bridgeforge-state/provider-index/,
    one JSON per mod) stays readable after that command was folded into `provider-index build`
    (2026-09-27): `load_provider_index` and `--provider-index` accept the folder as well as the file.
    """

    def _cache(self, root: Path, *providers) -> Path:
        from bridgeforge.substitutes import _serialize_provider

        cache_dir = root / "cache"
        cache_dir.mkdir()
        for provider in providers:
            (cache_dir / f"{provider.mod_id}.json").write_text(json.dumps(_serialize_provider(provider)), encoding="utf-8")
        (cache_dir / "broken.json").write_text("{not json", encoding="utf-8")  # skipped, not fatal
        return cache_dir

    def test_a_folder_cache_loads_with_versions_even_when_the_mod_is_gone(self) -> None:
        from bridgeforge.substitutes import load_provider_index, merged_providers

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "gone", "0.98a-RC8", "Red,old_red_army\n", "old_yak_wing,v\n")
            provider = provider_for(root / "mods" / "gone")
            provider.version = "1.2.3+bf.4"
            cache_dir = self._cache(root, provider)
            shutil.rmtree(root / "mods")  # no longer visible anywhere live
            loaded = load_provider_index(cache_dir)
            merged = merged_providers([], cache_dir)
        self.assertEqual([(p.mod_id, p.version, p.game_version) for p in loaded], [("gone", "1.2.3+bf.4", "0.98a-RC8")])
        self.assertEqual(loaded[0].provides["hullmod"], {"old_red_army"})
        self.assertEqual(loaded[0].provides["wing"], {"old_yak_wing"})
        self.assertEqual([p.mod_id for p in merged], ["gone"])

    def test_a_missing_folder_loads_nothing(self) -> None:
        from bridgeforge.substitutes import load_provider_index

        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(load_provider_index(Path(directory) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main()


class WorkspaceStatusTests(unittest.TestCase):
    """A provider workspace's status is its report's final completion status, wherever the report sits."""

    def _state(self, report_path: str, text: str):
        from bridgeforge.substitutes import _workspace_state

        with tempfile.TemporaryDirectory() as directory:
            ops = Path(directory)
            _write(ops / "RevenantLib/working/mod_info.json", '{"id": "revenantlib"}')
            _write(ops / "RevenantLib" / report_path, text)
            return _workspace_state(ops, "revenantlib")

    def test_top_level_reports_folder_is_read_first(self) -> None:
        # RevenantLib's layout since 2026-09-25: reports/REVIVAL_REPORT.md beside PROVENANCE.md.
        self.assertEqual(self._state("reports/REVIVAL_REPORT.md", "## Status\n\n**READY_WITH_REVIEW_ITEMS**\n")["status"], "READY_WITH_REVIEW_ITEMS")
        self.assertEqual(self._state("working/reports/REVIVAL_REPORT.md", "READY\n")["status"], "READY")

    def test_a_trailing_note_is_not_a_status(self) -> None:
        # Before 2026-09-25 the last line was taken verbatim: RevenantLib's "status" was a sentence about FX Example.
        state = self._state("reports/REVIVAL_REPORT.md", "**READY_WITH_REVIEW_ITEMS** - notes\n\nFX Example still compile-checks PASS.\n")
        self.assertIsNone(state["status"])


class IdOnlyProviderIndexTests(unittest.TestCase):
    """ROADMAP-3 96.5 P2: a scan asks providers only for their id, path and version, so it reads only their mod_info.json.
    The full index reads every CSV, .wpn, .ship, .skin, jar and .java of every provider: about 35 s more per scan with
    providers (Bultach Coalition: 29.9 s without, 68.2 s with; measured 2026-11-17)."""

    def test_an_id_only_index_reads_nothing_but_mod_info(self) -> None:
        from bridgeforge import substitutes

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _provider(root, "lib", "0.98a-RC8", "Armor,lib_armor\n", "lib_wing,v\n")
            _write(mod / "jars" / "lib.jar", "not a jar")
            _write(mod / "data" / "weapons" / "gun.wpn", json.dumps({"id": "lib_gun"}))
            _write(mod / "data" / "scripts" / "A.java", "package lib;\npublic class A {}\n")
            dict_version = root / "mods" / "dictlib"
            _write(dict_version / "mod_info.json", json.dumps({"id": "dictlib", "name": "dictlib",
                                                               "version": {"major": 1, "minor": 2, "patch": 3}}))
            with mock.patch.object(substitutes, "_csv_ids", side_effect=AssertionError("read a CSV")), \
                    mock.patch.object(substitutes.zipfile, "ZipFile", side_effect=AssertionError("opened a jar")), \
                    mock.patch.object(Path, "rglob", side_effect=AssertionError("walked the mod's files")):
                providers = substitutes.provider_index([root / "mods"], contents=False)
        self.assertEqual(sorted((p.mod_id, p.version, Path(p.path).name) for p in providers),
                         [("dictlib", "1.2.3", "dictlib"), ("lib", "1", "lib")])
        self.assertTrue(all(p.provides == {kind: set() for kind in substitutes.KINDS} for p in providers))

    def test_every_scan_step_asks_for_ids_only(self) -> None:
        """A static check: a small fixture does not reach every scan step, so each `provider_index` call under
        bridgeforge/scan must pass `contents=False` (review 2026-11-17)."""
        import ast

        scan_dir = Path(__file__).resolve().parents[1] / "bridgeforge" / "scan"
        calls = []
        for path in sorted(scan_dir.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "provider_index":
                    contents = next((keyword.value for keyword in node.keywords if keyword.arg == "contents"), None)
                    calls.append((path.name, isinstance(contents, ast.Constant) and contents.value is False))
        self.assertGreaterEqual(len(calls), 5, calls)
        self.assertEqual([name for name, ids_only in calls if not ids_only], [])

    def test_a_scan_asks_providers_for_ids_only(self) -> None:
        from bridgeforge import substitutes
        from bridgeforge.scan.scanner import scan_mod

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _provider(root, "lib", "0.98a-RC8", "Armor,lib_armor\n", "lib_wing,v\n")
            mod = root / "mod"
            _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "m", "version": "1", "gameVersion": "0.98a-RC8",
                                                       "dependencies": [{"id": "lib", "version": "1"}]}))
            asked: list[bool] = []
            real = substitutes.provider_for

            def recording(folder, **kwargs):
                asked.append(kwargs.get("contents", True))
                return real(folder, **kwargs)

            with mock.patch.object(substitutes, "provider_for", side_effect=recording):
                scan_mod(mod, provider_roots=[root / "mods"])
        self.assertTrue(asked)  # the scan did look its providers up
        self.assertNotIn(True, asked)

"""probe-group live-queue --variant (ROADMAP-3 88.4): one planned group played once per build of a mod, and the results compared."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.live.live_variants import (PARKED, STATE_FILE, LiveVariantError, build_root, compare_rows, comparison_facts, comparison_lines,
                                               parse_variants, restore_rig, staged_for, variant_plan)
from bridgeforge.live_queue import live_queue
from bridgeforge.probe.probe_group import ProbeGroupError, install_group, plan_groups
from bridgeforge.probe.probe_record import accepted_probe_findings, record_group
from bridgeforge.run_manifest import prepare_run, release_run
from bridgeforge.safeio import safe_rmtree
from tests.bound_runs import CONTENT_IDS, LOAD, MENU, SAVED
from tests.support import link_dir, resolved_temp_dir, room_on_disk
from tests.support import write_text as _write


def setUpModule() -> None:
    room_on_disk()


def _build(folder: Path, hull: str, mod_id: str = "mod_a", deps: list[str] | None = None) -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": mod_id, "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": d} for d in deps or []]}))
    _write(folder / "data" / "hulls" / "ship_data.csv", f"id,hints\n{hull},\n")
    _write(folder / "data" / "variants" / f"{hull}_Std.variant", json.dumps({"hullId": hull, "variantId": f"{hull}_Std"}))
    return folder


def _member(workspace: str, mod_id: str) -> dict:
    return {"workspace": workspace, "mod_id": mod_id, "dependencies": []}


PLAN = {"groups": [{"group": 1, "members": [_member("X", "mod_x")]},
                   {"group": 4, "members": [_member("A", "mod_a"), _member("B", "mod_b")]}]}


class VariantFixture(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path, dict[str, Path]]:
        queue, rig = root / "q", root / "rig"
        (rig / "mods").mkdir(parents=True)
        (root / "core").mkdir()
        link_dir(root / "core", rig / "starsector-core")
        _build(queue / "A" / "working", "hull_now")
        _build(queue / "B" / "working", "hull_b", "mod_b")
        builds = {"old": _build(root / "builds" / "rc3", "hull_old"), "new": _build(root / "builds" / "rc4", "hull_new")}
        return queue, rig, builds


class VariantPlanTests(VariantFixture):
    def test_the_chosen_group_is_written_once_per_build_and_the_other_member_stays(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            before = json.dumps(PLAN)
            plan = variant_plan(PLAN, 4, builds, queue, rig)
        self.assertEqual([(g["group"], g["variant"], [m["workspace"] for m in g["members"]]) for g in plan["groups"]],
                         [(1, "old", ["A--old", "B"]), (2, "new", ["A--new", "B"])])
        self.assertEqual(plan["groups"][0]["members"][0]["source"], str(builds["old"]))
        self.assertNotIn("source", plan["groups"][0]["members"][1])
        self.assertEqual(json.dumps(PLAN), before)

    def test_what_cannot_be_compared_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            (root / "nested").mkdir()
            link_dir(_build(rig / "mods-disabled-providers" / "Hand", "hull_h"), root / "nested" / "working")
            cases = [("no group 9", 9, builds),
                     ("no member with the mod id mod_a", 1, builds),
                     ("different mods", 4, {**builds, "other": _build(root / "other", "h", "mod_z")}),
                     ("ship the same files", 4, {**builds, "copy": _build(root / "copy", "hull_new")}),
                     ("inside the rig", 4, {**builds, "rigged": _build(rig / "mods" / "A", "hull_rig")}),
                     ("inside the rig", 4, {**builds, "parked": _build(rig / "mods-disabled-providers" / "A", "hull_p")}),
                     ("inside the rig", 4, {**builds, "junction": root / "nested"}),
                     ("is not a folder", 4, {**builds, "gone": root / "gone"})]
            for text, number, variants in cases:
                with self.subTest(text), self.assertRaisesRegex(LiveVariantError, text):
                    variant_plan(PLAN, number, variants, queue, rig)

    def test_names_that_cannot_be_a_rig_folder_are_refused(self) -> None:
        for text, specs in [("NAME=FOLDER", ["old", "new=b"]), ("NAME=FOLDER", ["old= ", "new=b"]), ("a name is up to", ["../x=a", "new=b"]),
                            ("a name is up to", [f"{'n' * 31}=a", "new=b"]), ("not ending in a dot", ["rc3.=a", "new=b"]), ("used twice", ["Old=a", "old=b"]), ("at least two", ["old=a"])]:
            with self.subTest(specs), self.assertRaisesRegex(LiveVariantError, text):
                parse_variants(specs)
        self.assertEqual(parse_variants(["old=C:/a=b", "new=c"]), {"old": Path("C:/a=b"), "new": Path("c")})

    def test_a_build_is_a_workspace_a_mod_folder_or_an_archive_folder(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _build(root / "ws" / "working", "h")
            _write(root / "ws" / "mod_info.json", "{}")  # the working copy wins over anything beside it
            archive = _build(root / "done" / "Mod", "h")
            _write(root / "done" / "reports" / "x.md", "x")
            self.assertEqual(build_root(root / "ws"), workspace)
            self.assertEqual(build_root(archive), archive)
            self.assertEqual(build_root(root / "done"), archive)
            _build(root / "done" / "Second", "h")
            with self.assertRaisesRegex(LiveVariantError, "holds 2 mod folders"):
                build_root(root / "done")


class VariantInstallTests(VariantFixture):
    def test_each_build_gets_its_own_rig_folder_and_the_probe_checks_that_build(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            plan = variant_plan(PLAN, 4, builds, queue, rig)
            for number, name in ((1, "old"), (2, "new")):
                install_group(plan, number, queue, rig, install_probe=False)
                config = json.loads((rig / "saves" / "common" / "bf_probe_config.data").read_text(encoding="utf-8"))
                self.assertEqual(config["group_members"]["mod_a"]["hulls"], [f"hull_{name}"])
                self.assertEqual(config["live_variants"], {"mod_a": name})
                # one folder with the id: the game would load either of two
                self.assertEqual(sorted(p.name for p in (rig / "mods").iterdir() if p.is_dir()), sorted([f"A--{name}", "B"]))
            self.assertFalse((builds["old"] / "data" / "missions").exists())

    def test_a_dependency_only_one_build_declares_is_enabled_for_that_build(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _write(rig / "mods" / "Lib" / "mod_info.json", json.dumps({"id": "lib"}))
            builds["new"] = _build(root / "builds" / "rc5", "hull_new", deps=["lib"])
            plan = variant_plan(PLAN, 4, builds, queue, rig)
            enabled = [install_group(plan, number, queue, rig, install_probe=False)["enabled_mods"] for number in (1, 2)]
        self.assertNotIn("lib", enabled[0])
        self.assertIn("lib", enabled[1])

    def test_a_library_only_the_build_needs_is_copied_for_it(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _write(root / "libs" / "Lib" / "mod_info.json", json.dumps({"id": "lib", "version": "1.0", "gameVersion": "0.98.5a-RC10"}))
            builds["new"] = _build(root / "builds" / "rc5", "hull_new", deps=["lib"])
            install_group(variant_plan(PLAN, 4, builds, queue, rig), 2, queue, rig, install_probe=False, libs_from=root / "libs")
            self.assertTrue((rig / "mods" / "Lib" / "mod_info.json").is_file())

    def test_an_ordinary_install_names_no_build(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, _ = self.fixture(root)
            install_group(PLAN, 4, queue, rig, install_probe=False)
            config = json.loads((rig / "saves" / "common" / "bf_probe_config.data").read_text(encoding="utf-8"))
        self.assertEqual(config["live_variants"], {})

    def test_an_unrelated_folder_with_the_builds_name_is_not_overwritten(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(rig / "mods" / "A--old", "hull_z", "mod_z")
            with self.assertRaisesRegex(LiveVariantError, "not a build this command staged"):
                install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            self.assertIn("hull_z", (rig / "mods" / "A--old" / "data" / "hulls" / "ship_data.csv").read_text(encoding="utf-8"))

    def test_the_workspaces_accepted_findings_cover_its_builds(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(queue / "A-older" / "working", "hull_o")  # two workspaces with the id: only the staged folder tells which is tested
            item = {"check": "bounty", "subject": "b", "reason": "r"}
            _write(queue / "A" / "working" / "reports" / "probe_accepted.json", json.dumps({"accepted": [item]}))
            install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            self.assertEqual(accepted_probe_findings(queue, rig / "mods"), {"mod_a": [item]})


class NeverRecordedTests(VariantFixture):
    """The run of a compared build is bound to its files like any other, and still never evidence for the workspace."""

    def _played(self, root: Path, builds: dict[str, Path], queue: Path, rig: Path, number: int) -> Path:
        _write(rig / "mods" / "bridgeforge-probe" / "mod_info.json", json.dumps({"id": "bridgeforge_probe"}))
        install_group(variant_plan(PLAN, 4, builds, queue, rig), number, queue, rig, install_probe=False)
        return self._run(rig)

    def _run(self, rig: Path) -> Path:
        prepare_run(rig, "T", "live", targets=["mod_a", "mod_b"], expected=["main_menu", "campaign_load"])
        log = rig / "logs" / "T.stdout.log"
        _write(log, "\n".join([MENU, LOAD, SAVED, CONTENT_IDS]) + "\n")
        release_run(rig, "T")
        return log

    def test_accept_refuses_it_even_when_the_build_is_the_workspace_itself(self) -> None:
        from bridgeforge.live.live_accept import AcceptError, accept_run

        for name, same in (("old", False), ("new", True)):
            with self.subTest(name), resolved_temp_dir() as root:
                queue, rig, builds = self.fixture(root)
                if same:
                    builds["new"] = queue / "A"
                log = self._played(root, builds, queue, rig, 2 if same else 1)
                for workspace in ("A", "B"):  # B ran beside a build nobody validated
                    with self.assertRaisesRegex(AcceptError, rf"comparison run of a named build \(mod_a \({name}\)\)"):
                        accept_run(queue / workspace, log, test_id="T", note="n", rig=rig)
                    self.assertFalse((queue / workspace / "working" / "reports" / "REVIVAL_REPORT.md").exists())

    def test_the_manifest_binds_the_run_to_the_builds_own_files(self) -> None:
        from bridgeforge.run_manifest import read_manifest

        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            self._played(root, builds, queue, rig, 1)
            targets = read_manifest(rig, "T")["targets"]
        self.assertEqual(targets["mod_a"]["working"], str(builds["old"]))
        self.assertEqual(targets["mod_b"]["working"], str(queue / "B" / "working"))

    def test_record_refuses_it_also_after_the_config_was_rewritten(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            self._played(root, builds, queue, rig, 1)
            path = rig / "saves" / "common" / "bf_probe_config.data"
            config = json.loads(path.read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ProbeGroupError, "never recorded"):
                record_group(rig / "logs" / "T.stdout.log", config, queue, rig, test_id="T", accept=True, note="n")
            del config["live_variants"]
            path.write_text(json.dumps(config), encoding="utf-8")
            for kept in (rig / "logs").glob("T.*"):
                kept.unlink()
            log = self._run(rig)
            with self.assertRaisesRegex(ProbeGroupError, "never recorded"):
                record_group(log, config, queue, rig, test_id="T", accept=True, note="n")
            self.assertFalse((queue / "_live").exists())

    def test_an_install_that_failed_halfway_still_marks_the_run(self) -> None:
        # Reproduced in review: a run started by hand after it was accepted for B, which had played beside the build.
        from bridgeforge.live.live_accept import AcceptError, accept_run

        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _write(rig / "mods" / "bridgeforge-probe" / "mod_info.json", json.dumps({"id": "bridgeforge_probe"}))
            install_group(PLAN, 4, queue, rig, install_probe=False)
            _write(builds["old"] / "reports" / "PROBE_SCENARIO.json", "{broken")
            with self.assertRaises(ProbeGroupError):
                install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            with self.assertRaisesRegex(AcceptError, "comparison run of a named build"):
                accept_run(queue / "B", self._run(rig), test_id="T", note="n", rig=rig)

    def test_class_rule_writes_nothing_from_it(self) -> None:
        from bridgeforge.probe.class_rule import class_rule

        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            self._played(root, builds, queue, rig, 1)
            with self.assertRaisesRegex(ValueError, "comparison run of a named build"):
                class_rule(rig, queue, "T", apply=True)

    def test_an_ordinary_run_after_a_comparison_is_accepted(self) -> None:
        from bridgeforge.live.live_accept import accept_run

        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            _write(rig / "mods" / "bridgeforge-probe" / "mod_info.json", json.dumps({"id": "bridgeforge_probe"}))
            install_group(PLAN, 4, queue, rig, install_probe=False)
            accept_run(queue / "A", self._run(rig), test_id="T", note="n", rig=rig)
            self.assertIn("LIVE_VALIDATED", (queue / "A" / "working" / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8"))


class RigAfterwardsTests(VariantFixture):
    """What a comparison leaves behind decides what the next runs play."""

    def _mods(self, rig: Path) -> list[str]:
        return sorted(p.name for p in (rig / "mods").iterdir() if p.is_dir())

    def _compare(self, root: Path, plan: dict, queue: Path, rig: Path, play=None, judged: dict | None = None) -> dict:
        path = root / "ab.json"
        _write(path, json.dumps(plan))
        done = SimpleNamespace(verdict="LIVE_DONE", stage=None, detail="d", log=str(root / "x.log"))
        with mock.patch("bridgeforge.live_queue.refusal", return_value=None):
            return live_queue(path, queue, rig, root / "out.json", play=play or (lambda _rig, _id: done), judge=lambda _log, _config: judged or {"members": {}},
                              install=lambda p, n: install_group(p, n, queue, rig, install_probe=False, stage=True), quiet=True, test_prefix="AB")

    def test_the_rigs_own_copy_is_back_and_no_build_stays(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _write(_build(rig / "mods" / "A", "hull_rig") / "src" / "Keep.java", "kept")
            _build(rig / "mods-disabled-providers" / "A", "hull_parked_before")
            self._compare(root, variant_plan(PLAN, 4, builds, queue, rig), queue, rig)
            self.assertEqual(self._mods(rig), ["A", "B"])
            self.assertEqual((rig / "mods" / "A" / "src" / "Keep.java").read_text(encoding="utf-8"), "kept")
            self.assertTrue((rig / "mods-disabled-providers" / "A" / "mod_info.json").is_file())
            self.assertEqual((list((rig / PARKED).iterdir()), staged_for(rig)), ([], {}))
            self.assertTrue(all((folder / "mod_info.json").is_file() for folder in builds.values()))

    def test_a_queue_that_was_killed_is_undone_by_the_next_install(self) -> None:
        # Reproduced in review: C depends on mod_a, and ran on the build the comparison had left.
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(queue / "C" / "working", "hull_c", "mod_c", deps=["mod_a"])
            install_group(PLAN, 4, queue, rig, install_probe=False)
            install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            self.assertEqual(self._mods(rig), ["A--old", "B"])
            with mock.patch("bridgeforge.probe.probe_group.DEFAULT_PROVIDER_SOURCES", ()):
                plan = plan_groups(queue, rig, workspaces=[queue / "C"])
            install_group(plan, 1, queue, rig, install_probe=False, stage=True)
            self.assertIn("A", self._mods(rig))
            self.assertNotIn("A--old", self._mods(rig))
            self.assertIn("hull_now", (rig / "mods" / "A" / "data" / "hulls" / "ship_data.csv").read_text(encoding="utf-8"))

    def test_a_row_keeps_what_the_comparison_reads(self) -> None:
        judged = {"members": {"mod_a": {"verdict": "FAIL", "failures": ["x|1|t", "content-parity|ship|missing 3: h1, h2"], "crashes": ["Fatal: c"],
                                        "accepted": ["y|2|t"]}},
                  "unattributed": ["z|3|t"], "content_ids_ran": False, "combat_rounds": {"missing": [2]}, "combat_undeployed": {"missing": ["h"]},
                  "content_parity": {"mod_a": {"status": "FAIL", "missing": {"ship": ["h1", "h2"]}, "missing_counts": {"ship": 3}},
                                     "mod_b": {"status": "NOT_OBSERVED", "missing": {}, "missing_counts": {}}}}
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            row = self._compare(root, variant_plan(PLAN, 4, builds, queue, rig), queue, rig, judged=judged)["groups"][0]
        self.assertEqual([row[k] for k in ("accepted", "covered", "rounds_missing", "undeployed", "parity_unseen", "combat_seen")],
                         [["y|2|t"], False, [2], ["h"], ["mod_b"], True])
        self.assertEqual(row["findings"], ["x|1|t", "Fatal: c", "content-parity|ship:h1|missing", "content-parity|ship:h2|missing",
                                           "content-parity|ship, not listed by the probe|1 more missing; which ones is not known", "z|3|t"])

    def test_a_folder_in_use_is_left_whole_and_the_next_install_tries_again(self) -> None:
        # Reproduced in review with an open file: shutil.move copied, then could not delete, and mods/A kept one file of the mod.
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(rig / "mods" / "A", "hull_rig")
            plan = variant_plan(PLAN, 4, builds, queue, rig)
            files = sorted(p.relative_to(rig / "mods") for p in (rig / "mods" / "A").rglob("*"))
            with mock.patch("bridgeforge.live.live_variants.os.rename", side_effect=PermissionError("in use")):
                with self.assertRaises(PermissionError):
                    install_group(plan, 1, queue, rig, install_probe=False)
                self.assertEqual(sorted(p.relative_to(rig / "mods") for p in (rig / "mods" / "A").rglob("*")), files)
            install_group(plan, 1, queue, rig, install_probe=False)
            with mock.patch("bridgeforge.live.live_variants.os.rename", side_effect=PermissionError("in use")), self.assertRaises(PermissionError):
                restore_rig(rig)
            self.assertTrue((rig / STATE_FILE).is_file())
            self.assertEqual(restore_rig(rig), ["A"])
            self.assertEqual(sorted(p.relative_to(rig / "mods") for p in (rig / "mods" / "A").rglob("*")), files)

    def test_a_folder_made_again_meanwhile_stops_the_clean_up_and_names_both(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(rig / "mods" / "A", "hull_rig")
            install_group(variant_plan(PLAN, 4, builds, queue, rig), 1, queue, rig, install_probe=False)
            _build(rig / "mods" / "A", "hull_by_hand")
            for _ in range(2):
                with self.assertRaisesRegex(LiveVariantError, "A is both in .*mods and in .*_live-variants"):
                    install_group(PLAN, 4, queue, rig, install_probe=False)
            self.assertTrue((rig / PARKED / "A" / "mod_info.json").is_file())
            self.assertTrue((rig / STATE_FILE).is_file())

    def test_an_unreadable_state_file_says_what_to_do(self) -> None:
        for text in ("", "[1]", '{"staged": {"A--old": "A"}, "parked": []}', '{"parked": []}', '{"staged": {}, "parked": [1]}'):
            with self.subTest(text), resolved_temp_dir() as root:
                queue, rig, _ = self.fixture(root)
                _write(rig / STATE_FILE, text)
                with self.assertRaisesRegex(LiveVariantError, r"live_variants.json cannot be read \(.*then delete the file"):
                    install_group(PLAN, 4, queue, rig, install_probe=False)

    def test_a_crashed_play_still_puts_the_rig_back_and_a_failed_clean_up_is_said(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            plan = variant_plan(PLAN, 4, builds, queue, rig)

            def play(_rig, _id):
                raise RuntimeError("no game")

            self._compare(root, plan, queue, rig, play)
            self.assertEqual(self._mods(rig), ["B"])

            def in_use(path, roots):
                if Path(path).name == "A--new":
                    raise PermissionError("in use")
                return safe_rmtree(path, roots)

            with mock.patch("bridgeforge.live.live_variants.safe_rmtree", in_use):
                result = self._compare(root, plan, queue, rig, play)
            self.assertIn("still staged (PermissionError: in use)", result["rig"])
            restore_rig(rig)
            self.assertEqual(self._mods(rig), ["B"])

    def test_a_member_that_would_stage_the_compared_mod_gets_the_build(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig, builds = self.fixture(root)
            _build(queue / "B" / "working", "hull_b", "mod_b", deps=["mod_a"])
            provider = {"mod_id": "mod_a", "workspace": "A", "version": ""}
            plan = {"groups": [{"group": 4, "members": [_member("A", "mod_a"), {**_member("B", "mod_b"), "stage_providers": [provider]}]}]}
            seen = []

            def play(_rig, _id):
                seen.append(self._mods(rig))
                return SimpleNamespace(verdict="LIVE_STUCK", stage="s", detail="d", log=None)

            result = self._compare(root, variant_plan(plan, 4, builds, queue, rig), queue, rig, play)
            self.assertEqual([row.get("error") for row in result["groups"]], [None, None])
            self.assertEqual(seen, [["A--old", "B"], ["A--new", "B"]])
            self.assertFalse((rig / "mods-disabled-providers").exists())  # the workspace's copy was never staged beside the build
            install_group(plan, 4, queue, rig, install_probe=False, stage=True)


def _row(variant: str, findings: list[str], verdict: str = "LIVE_DONE", **extra) -> dict:
    return {"variant": variant, "test_id": f"T-{variant}", "findings": findings, "verdicts": {"mod_a": "FAIL" if findings else "PASS"},
            "live": {"verdict": verdict, "stage": "combat-round-1", "detail": "Fatal: x"}, **extra}


class CompareTests(unittest.TestCase):
    def test_the_same_check_with_another_text_is_a_difference(self) -> None:
        result = compare_rows([_row("old", ["content-parity|weapons|missing 1: a", "bounty|b|gone"]), _row("new", ["content-parity|weapons|missing 40: b"])])
        self.assertEqual(result["changed"], {"content-parity|weapons": {"old": ["content-parity|weapons|missing 1: a"], "new": ["content-parity|weapons|missing 40: b"]}})
        self.assertEqual([b["not_in_every_run"] for b in result["builds"]], [["bounty|b|gone"], []])
        self.assertIn("    new: content-parity|weapons|missing 40: b", comparison_lines(result))

    def test_the_same_failure_in_each_builds_own_folder_is_the_same(self) -> None:
        result = compare_rows([_row(name, [f"mod-load|A--{name}|bad json", f"x|1|wanted --{name}"], members=[f"A--{name}", "B"])
                               for name in ("old", "new")])
        self.assertEqual(result["same_in_every_run"], ["mod-load|A|bad json"])
        self.assertEqual(list(result["changed"]), ["x|1"])  # a mod's own text is not the folder's name

    def test_the_same_text_up_to_the_reports_cut_is_marked(self) -> None:
        result = compare_rows([_row(name, ["x|1|" + "t" * 200, "y|2|short"]) for name in ("old", "new")])
        self.assertEqual(result["same_in_every_run"], ["x|1|" + "t" * 200 + " [cut here; what follows is not compared]", "y|2|short"])

    def test_builds_missing_different_content_past_the_lines_cut_differ(self) -> None:
        def facts(last: str) -> dict:
            ids = [f"h{i}" for i in range(40)] + [last]
            return comparison_facts({"members": {"m": {"failures": ["content-parity|ship|missing 41: h0, h1"]}},
                                     "content_parity": {"m": {"status": "FAIL", "missing": {"ship": ids}, "missing_counts": {"ship": 41}}}})

        rows = [{**_row(name, []), **facts(last)} for name, last in (("old", "left"), ("new", "right"))]
        self.assertEqual([b["not_in_every_run"] for b in compare_rows(rows)["builds"]], [["content-parity|ship:left|missing"], ["content-parity|ship:right|missing"]])

    def test_a_crash_line_is_known_by_its_words_not_its_numbers(self) -> None:
        result = compare_rows([_row("old", ["Fatal: index 3 of 4"]), _row("new", ["Fatal: index 7 of 9"])])
        self.assertEqual(list(result["changed"]), ["Fatal: index # of #"])

    def test_a_finding_the_owner_accepted_is_still_compared(self) -> None:
        result = compare_rows([_row("old", [], accepted=["bounty|b|gone"]), _row("new", [])])
        self.assertEqual(result["builds"][0]["not_in_every_run"], ["bounty|b|gone (accepted for the workspace)"])

    def test_with_three_builds_a_finding_two_have_is_not_in_every_run(self) -> None:
        result = compare_rows([_row("a", ["x|1|t"]), _row("b", ["x|1|t"]), _row("c", [])])
        self.assertEqual([b["not_in_every_run"] for b in result["builds"]], [["x|1|t"], ["x|1|t"], []])

    def test_a_run_that_did_not_get_through_its_checks_is_not_read_as_clean(self) -> None:
        for name, row in {"crashed": _row("old", [], "LIVE_STUCK"), "errored": _row("old", [], error="RuntimeError: x"),
                          "no content checks": _row("old", [], covered=False)}.items():
            with self.subTest(name):
                result = compare_rows([row, _row("new", ["fleet|f|4 of 9"])])
                self.assertFalse(result["findings_compared"])
                self.assertEqual([b["not_in_every_run"] for b in result["builds"]], [None, None])
                self.assertIn("fewer than two runs finished", "\n".join(comparison_lines(result)))
        self.assertIn("old: LIVE_STUCK at combat-round-1: Fatal: x (T-old)", "\n".join(comparison_lines(compare_rows([_row("old", [], "LIVE_STUCK")]))))

    def test_what_a_finished_run_left_out_is_said(self) -> None:
        lines = "\n".join(comparison_lines(compare_rows([_row("old", [], rounds_missing=[2], undeployed=["hull_x"]), _row("new", [])])))
        self.assertIn("not covered: combat rounds that never started: 2", lines)
        unseen = "\n".join(comparison_lines(compare_rows([_row("old", [], parity_unseen=["mod_a"], combat_seen=False), _row("new", [])])))
        self.assertIn("loaded against shipped content never ran for mod_a", unseen)
        self.assertIn("not covered: no combat round was logged", unseen)
        left = comparison_facts({"members": {}, "combat_undeployed": {"missing": [], "loadouts": {"planned": 2, "missing": ["v"]}}})
        said = comparison_lines(compare_rows([{**_row("old", []), **left}, _row("new", [])]))
        self.assertIn("    not covered: 1 extra loadout(s) never fought: v", said)
        self.assertFalse(comparison_facts({"members": {}, "combat_undeployed": None})["combat_seen"])
        self.assertIn("not covered: 1 planned hull(s) never deployed: hull_x", lines)


class VariantCommandTests(VariantFixture):
    def _main(self, root: Path, builds: dict[str, Path], *extra: str, out_arg: bool = True) -> tuple[int, str, list[tuple], Path]:
        from bridgeforge.cli import main

        plan, out, played = root / "plan.json", root / "out" / "ab.json", []
        _write(plan, json.dumps(PLAN))

        def play(rig, test_id, **_options):
            config = json.loads((rig / "saves" / "common" / "bf_probe_config.data").read_text(encoding="utf-8"))
            played.append((test_id, config["live_variants"]))
            log = root / f"{test_id}.log"
            _write(log, "BF-PROBE|0.3.13|content-ids|OK|all-content|ok\n"
                   + ("BF-PROBE|0.3.13|content-ids|FAIL|hull_old_Std|broken\nBF-PROBE|0.3.13|entity|FAIL|nobodys|lost\n" if test_id.endswith("old") else ""))
            return SimpleNamespace(verdict="LIVE_DONE", stage=None, detail="d", log=str(log))

        printed = io.StringIO()
        specs = [part for name, folder in builds.items() for part in ("--variant", f"{name}={folder}")]
        with mock.patch("bridgeforge.live.live_run.live_run", play), mock.patch("bridgeforge.probe.probe_group._install_probe_mod", return_value={"mission_icon": True}), \
                mock.patch("bridgeforge.live_queue.refusal", return_value=None), redirect_stdout(printed), redirect_stderr(printed):
            code = main(["probe-group", "live-queue", "--plan", str(plan), "--queue", str(root / "q"), "--rig", str(root / "rig"),
                         *(["--out", str(out)] if out_arg else []), "--test-prefix", "AB", "--quiet", *specs, *extra])
        return code, printed.getvalue(), played, out

    def test_both_builds_are_played_and_the_difference_is_printed_and_kept(self) -> None:
        with resolved_temp_dir() as root:
            _, _, builds = self.fixture(root)
            code, printed, played, out = self._main(root, builds, "--group", "4")
            summary = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(code, 0, printed)
        self.assertEqual(played, [("AB-old", {"mod_a": "old"}), ("AB-new", {"mod_a": "new"})])
        self.assertIn("not in every run: content-ids|hull_old_Std|broken", printed)
        self.assertIn("not in every run: entity|nobodys|lost", printed)  # no member owns it
        self.assertEqual([b["variant"] for b in summary["comparison"]["builds"]], ["old", "new"])
        self.assertEqual(code, 0)

    def test_archive_or_more_than_one_group_is_refused_before_anything_is_installed(self) -> None:
        with resolved_temp_dir() as root:
            _, rig, builds = self.fixture(root)
            for text, extra in [("never recorded", ("--group", "4", "--archive")), ("exactly one --group", ()),
                                ("exactly one --group", ("--group", "1", "--group", "4"))]:
                with self.subTest(text):
                    code, printed, played, _ = self._main(root, builds, *extra)
                    self.assertEqual((code, played), (2, []))
                    self.assertIn(text, printed)
            self.assertEqual(list((rig / "mods").iterdir()), [])

    def test_a_comparison_has_its_own_default_summary(self) -> None:
        with resolved_temp_dir() as root:
            _, _, builds = self.fixture(root)
            self._main(root, builds, "--group", "4", out_arg=False)
            names = sorted(p.name.split("-2")[0] for p in (root / "q" / "_live-queue").iterdir())
        self.assertEqual(names, ["live-variants", "live-variants"])  # the summary and its plan; an ordinary queue's is live-queue-<date>

    def test_a_stopped_comparison_does_not_reuse_the_result_of_a_build_that_changed(self) -> None:
        with resolved_temp_dir() as root:
            _, _, builds = self.fixture(root)
            with mock.patch("bridgeforge.live_queue.Checkpoint.finish"):  # as if the queue had been stopped after both
                self._main(root, builds, "--group", "4")
            _, _, again, _ = self._main(root, builds, "--group", "4")
            with mock.patch("bridgeforge.live_queue.Checkpoint.finish"):
                self._main(root, builds, "--group", "4")
            replays = []
            for folder in (builds["new"], root / "q" / "B" / "working"):  # the other member's files count too
                csv = folder / "data" / "hulls" / "ship_data.csv"
                _write(csv, csv.read_text(encoding="utf-8").replace("id,hints", "id,hintz"))  # the same size
                with mock.patch("bridgeforge.live_queue.Checkpoint.finish"):
                    replays.append([test_id for test_id, _ in self._main(root, builds, "--group", "4")[2]])
        self.assertEqual(again, [])
        self.assertEqual(replays, [["AB-old", "AB-new"]] * 2)


if __name__ == "__main__":
    unittest.main()

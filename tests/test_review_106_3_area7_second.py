"""ROADMAP-3 106.3, area 7, the second review of logs, runs and releases (2026-12-29). No game starts."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import boot_test, launch, mass_test, run_manifest
from bridgeforge.bytecode import java_matrix
from bridgeforge.content_parity import audit_shipped, render_markdown
from bridgeforge.gates import _state_matches
from bridgeforge.live.live_accept import AcceptError, accept_run
from bridgeforge.live.live_trust import live_status, write_run_record
from bridgeforge.log_triage import triage_log
from bridgeforge.master_log import _last_pass
from bridgeforge.regress_changed import last_manifest_summary
from bridgeforge.run_manifest import environment_drift, evaluate_run, read_manifest
from tests.bound_runs import BASIC_LOG, bound_run, make_rig, write_core_build
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_mass_test import VARIANTS, _archive, _row
from tests.test_probe_group import _workspace

UNCAUGHT = 'Exception in thread "{}" java.lang.NullPointerException: x\n\tat org.mymod.Plug.advance(P.java:3)\n'


def _started(build: str) -> str:
    """The line the launcher writes first in every real log."""
    return f"1571 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector {build} launcher"


class UncaughtExceptionTests(unittest.TestCase):
    GAME = "9 [Thread-17] INFO  com.fs.starfarer.combat.CombatMain  - Loading\n10 [Thread-VC-1] INFO  org.lazywizard.versionchecker.X  - y\n"

    def _triage(self, stdout: str = "", stderr: str = "") -> dict:
        with resolved_temp_dir() as root:
            (root / "T.stdout.log").write_text(self.GAME + stdout, encoding="utf-8")
            (root / "T.stderr.log").write_text(stderr, encoding="utf-8")
            return triage_log(root / "T.stdout.log")

    def test_in_a_thread_that_wrote_the_games_lines_it_is_fatal(self) -> None:
        for where in ("stdout", "stderr"):
            result = self._triage(**{where: UNCAUGHT.format("Thread-17")})
            self.assertEqual([event["matched_rule"] for event in result["fatal"]], ["Uncaught exception in the game's thread Thread-17"], where)
            self.assertEqual(result["caught_exceptions"]["distinct"], 0)

    def test_in_any_other_thread_it_is_a_caught_exception(self) -> None:
        for where in ("stdout", "stderr"):
            result = self._triage(**{where: UNCAUGHT.format("Thread-VC-1")})
            groups = result["caught_exceptions"]["groups"]
            self.assertEqual((result["counts"]["FATAL"], [g["exception"] for g in groups]), (0, ["java.lang.NullPointerException"]), where)
            self.assertEqual(groups[0].get("source"), "T.stderr.log" if where == "stderr" else None)

    def test_one_whose_class_has_an_unusual_name_is_not_lost(self) -> None:
        for text, name in (("a.b.Broken: gone", "a.b.Broken"), ("", "(no class named)")):
            groups = self._triage(stderr=f'Exception in thread "T" {text}\n\tat a.B.c(B.java:1)\n')["caught_exceptions"]["groups"]
            self.assertEqual([g["exception"] for g in groups], [name])

    def test_acceptance_asks_for_a_reason_or_refuses(self) -> None:
        for thread, said in (("Thread-9", "findings need a reason"), ("Thread-2", "1 FATAL event")):  # the fixture's log is written by Thread-2
            with self.subTest(thread=thread), resolved_temp_dir() as root:
                _workspace(root / "q", "A", "mod_a", "hull_a")
                rig, log = bound_run(root, {"mod_a": root / "q" / "A"}, "R-1")
                (rig / "logs" / "R-1.stderr.log").write_text(UNCAUGHT.format(thread), encoding="utf-8")
                with self.assertRaisesRegex(AcceptError, said):
                    accept_run(root / "q" / "A", log, test_id="R-1", note="ok", rig=rig)

    def test_a_printed_trace_and_java_lang_error(self) -> None:
        # CTBBlueHouse.apply prints its NullPointerException to stderr itself: 10 such traces in the rig's logs, none of them uncaught.
        printed = self._triage(stderr="java.lang.NullPointerException: x\n\tat data.scripts.CTBBlueHouse.apply(C.java:3)\n")
        self.assertEqual((sum(printed["counts"].values()), printed["caught_exceptions"]["distinct"]), (0, 0))
        result = self._triage("9 [Thread-3] ERROR a.B  - broken\njava.lang.Error: Unresolved compilation problem\n\tat a.B.c(B.java:1)\n")
        self.assertEqual([event["matched_rule"] for event in result["fatal"]], ["Java error"])


class TestedBuildTests(unittest.TestCase):
    """The build a run used is what its own log says, never what the core's folder holds today."""

    def _run(self, root: Path, started: str | None, core: str = "0.98.5a-RC9") -> tuple[Path, Path]:
        _workspace(root / "q", "A", "mod_a", "hull_a")
        lines = [*([_started(started)] if started else []), *BASIC_LOG]
        return bound_run(root, {"mod_a": root / "q" / "A"}, "R-1", lines, core_build=core)

    def _old(self, root: Path, rig: Path, log: Path) -> dict:
        """The run's record as it was written before 106.3: a manifest without `core`, a line without `game_build`."""
        path = rig / "logs" / "R-1.manifest.json"
        body = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k not in ("manifest_id", "created_at", "created_epoch", "core")}
        kept = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in ("created_at", "created_epoch")}
        old = {**body, "manifest_id": hashlib.sha256(run_manifest._canonical(body)).hexdigest(), **kept}
        path.write_text(json.dumps(old), encoding="utf-8")
        done = rig / "logs" / "R-1.completed.json"
        done.write_text(json.dumps({**json.loads(done.read_text(encoding="utf-8")), "manifest_id": old["manifest_id"]}), encoding="utf-8")
        queue = root / "q"
        write_run_record(queue, "R-1", [queue / "A"], triage={"counts": {}}, verdicts={"mod_a": "PASS"}, evidence=evaluate_run(rig, old, log), manifest=old)
        lines = queue / "A" / "reports" / "live_runs.jsonl"
        lines.write_text(json.dumps({k: v for k, v in json.loads(lines.read_text(encoding="utf-8")).items() if k != "game_build"}) + "\n", encoding="utf-8")
        (queue / "_rig" / "logs").mkdir(parents=True)
        for file in (path, log):
            (queue / "_rig" / "logs" / file.name).write_bytes(file.read_bytes())
        return old

    def test_a_log_of_another_build_than_the_manifests_refuses(self) -> None:
        for started, status, build in (("0.98.5a-RC9", "ACCEPTABLE", "0.98.5a-RC9"), ("0.98.5a-RC10", "REFUSED", "0.98.5a-RC10"), (None, "ACCEPTABLE", "0.98.5a-RC9")):
            with self.subTest(started=started), resolved_temp_dir() as root:
                rig, log = self._run(root, started)
                found = evaluate_run(rig, read_manifest(rig, "R-1"), log)
                self.assertEqual((found["status"], found["game_build"]), (status, build))
                self.assertEqual(found["problems"], [] if status == "ACCEPTABLE" else ["the log is of a game of build 0.98.5a-RC10, the manifest of 0.98.5a-RC9"])

    def test_an_old_record_has_the_build_of_its_log_whatever_the_folder_holds_now(self) -> None:
        for started, build in (("0.98.5a-RC9", "0.98.5a-RC9"), (None, "not recorded")):
            with self.subTest(started=started), resolved_temp_dir() as root:
                rig, log = self._run(root, started)
                self._old(root, rig, log)
                summary = last_manifest_summary(root / "q", root / "q" / "A")
                same = [] if started else ["the game core of the last run was not recorded"]
                self.assertEqual(environment_drift(rig, {**(summary or {}), "core": None}), same)
                write_core_build((rig / "starsector-core").resolve(), "0.98.5a-RC11")
                status = live_status(root / "q" / "A")
                self.assertEqual((status["status"], status["game_build"]), ("CURRENT", build))
                self.assertIn(build if started else "build not recorded", _last_pass(root / "q", "A", "1.0"))
                changed = ["the game core changed since the last run (0.98.5a-RC9 -> 0.98.5a-RC11)"] if started else same
                self.assertEqual(environment_drift(rig, {**(summary or {}), "core": None}), changed)

    def test_a_manifest_of_another_run_with_the_same_id_says_nothing(self) -> None:
        with resolved_temp_dir() as root:
            rig, log = self._run(root, "0.98.5a-RC9")
            self._old(root, rig, log)
            lines = root / "q" / "A" / "reports" / "live_runs.jsonl"
            lines.write_text(json.dumps({**json.loads(lines.read_text(encoding="utf-8")), "manifest_id": "f" * 64}) + "\n", encoding="utf-8")
            self.assertEqual(live_status(root / "q" / "A")["game_build"], "not recorded")
            summary = {"manifest_id": "f" * 64, "run_id": "R-1"}
            self.assertEqual(environment_drift(rig, summary), ["the game core of the last run was not recorded"])

    def test_the_record_keeps_the_logs_build(self) -> None:
        with resolved_temp_dir() as root:
            rig, log = self._run(root, "0.98.5a-RC10")
            manifest, queue = read_manifest(rig, "R-1"), root / "q"
            write_run_record(queue, "R-1", [queue / "A"], triage={"counts": {}}, verdicts={"mod_a": "FAIL"}, evidence=evaluate_run(rig, manifest, log), manifest=manifest)
            line = json.loads((queue / "A" / "reports" / "live_runs.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(line["game_build"], "0.98.5a-RC10")

    def test_the_master_log_says_a_later_line_is_unreadable(self) -> None:
        with resolved_temp_dir() as root:
            passed = {"test_id": "T-1", "date": "2026-12-01", "verdict": "PASS", "shipped_sha256": "aa", "version": "1.0", "game_build": "b"}
            _write(root / "Mod" / "reports" / "live_runs.jsonl", json.dumps(passed) + "\n{torn\n")
            self.assertIn("a later run's line is unreadable", _last_pass(root, "Mod", "1.0"))


def _jar(*classes: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        for name in classes:
            jar.writestr(f"{name}.class", b"x")
    return buffer.getvalue()


class ContentParityTests(unittest.TestCase):
    def _audit(self, original: dict, shipped: dict, jars: str = "", core: dict | None = None) -> dict:
        with resolved_temp_dir() as root:
            info = f'{{"id": "m", "jars": [{jars}]}}'
            for base, files in (("original/M", {"mod_info.json": info, **original}), ("ship", {"mod_info.json": info, **shipped}), ("core", core or {})):
                for name, body in files.items():
                    path = root / base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
            return audit_shipped(root / "ship", root / "original", name="M", vanilla_core=root / "core")

    def test_a_picture_of_the_same_name_elsewhere_is_not_the_lost_one(self) -> None:
        row = self._audit({"graphics/ships/base.png": "SHIP", "graphics/weapons/base.png": "WPN"}, {"graphics/weapons/base.png": "WPN"})
        self.assertEqual((row["verdict"], row["asset_missing"], row["asset_moved"]), ("REVIEW", ["graphics/ships/base.png"], []))

    def test_a_moved_picture_is_review_and_named(self) -> None:
        row = self._audit({"graphics/ships/base.png": "SHIP"}, {"graphics/old/base.png": "SHIP"})
        self.assertEqual((row["verdict"], row["asset_missing"], row["asset_moved"]), ("REVIEW", [], ["graphics/ships/base.png -> graphics/old/base.png"]))
        self.assertIn("graphics/sounds moved: 1 (graphics/ships/base.png -> graphics/old/base.png)", render_markdown({"mods": [row], "counts": {}}))

    def test_a_sound_under_a_copys_name_is_content_and_artwork_sources_are_litter(self) -> None:
        # RC10X-20261226-R1G35: "Resource [sounds/TFsquatter/techno_rave_1(1).ogg] not found" was a Fatal dialog.
        row = self._audit({"sounds/techno_rave_1(1).ogg": "S", "graphics/a.psd": "1", "graphics/b.png.old": "2", "graphics/Thumbs.db": "3"}, {})
        self.assertEqual((row["verdict"], row["asset_missing"]), ("REVIEW", ["sounds/techno_rave_1(1).ogg"]))
        self.assertEqual(self._audit({"graphics/a.psd": "1", "graphics/Thumbs.db": "3", "sounds/x.tmp": "4", "graphics/debug.log": "5"}, {})["verdict"], "CLEAN")

    def test_a_picture_the_game_has_too_is_still_gone(self) -> None:
        row = self._audit({"graphics/hud/x.png": "mine"}, {}, core={"graphics/hud/x.png": "vanilla"})
        self.assertEqual((row["verdict"], row["asset_missing"]), ("REVIEW", ["graphics/hud/x.png"]))

    def test_an_unreadable_jar_hides_only_what_its_original_held(self) -> None:
        script = "package data.missions.x; class MissionDefinition {}"
        kept = {"jars/m.jar": _jar("a/Kept")}
        row = self._audit({**kept, "jars/lib.jar": _jar("lib/One", "lib/Two", "data/scripts/Src"), "data/scripts/Src.java": "package data.scripts; class Src {}",
                           "data/missions/x/MissionDefinition.java": script}, {**kept, "jars/lib.jar": b"torn"}, '"jars/m.jar", "jars/lib.jar"')
        self.assertEqual((row["verdict"], row["missing"]), ("LOSS_SUSPECTED", ["data/missions/x/MissionDefinition.java"]))
        self.assertEqual(row["unexplained"], {"classes": ["data.missions.x.MissionDefinition"]})
        self.assertIn("shipped jars/lib.jar", row["notes"][0])
        self.assertIn("3 not compared: data.scripts.Src, lib.One, lib.Two", row["notes"][1])

    def test_a_recorded_removal_of_a_script_explains_its_class(self) -> None:
        removals = {"schema": 1, "removals": [{"category": "files", "item": "data/scripts/Gone.java", "reason": "unused", "source": "owner", "date": "2026-12-01"}]}
        lost = {"data/scripts/Gone.java": "package data.scripts; class Gone {}"}
        self.assertEqual(self._audit(lost, {})["verdict"], "LOSS_SUSPECTED")
        row = self._audit(lost, {"reports/REMOVALS.json": json.dumps(removals)})
        self.assertEqual((row["missing"], row["unexplained"], row["explained"]), ([], {}, {"classes": ["data.scripts.Gone"]}))

    def test_an_unreadable_jar_the_original_lacks_sets_all_aside_and_says_so(self) -> None:
        row = self._audit({"jars/old.jar": _jar("a/One")}, {"jars/new.jar": b"torn"}, '"jars/old.jar", "jars/new.jar"')
        self.assertEqual((row["verdict"], row["unexplained"]), ("UNDETERMINED", {}))
        self.assertIn("1 not compared: a.One", " ".join(row["notes"]))


class MassTestTests(unittest.TestCase):
    @staticmethod
    def _variant(name: str, *statuses: str) -> dict:
        return {**_row(name, sum(s == "PASS" for s in statuses) / len(statuses)), "statuses": list(statuses)}

    def test_a_variant_that_failed_decides_first(self) -> None:
        v = self._variant
        for matrix, verdict in (([v("a", "PASS"), v("b", "FAIL"), v("c", "REFUSED")], "ENVIRONMENT_SENSITIVE"),
                                ([v("a", "FAIL"), v("b", "REFUSED")], "ALL_FAIL"), ([v("a", "PASS"), v("b", "REFUSED")], "REFUSED"),
                                ([v("a", "LAUNCH_NO_PROCESS")], "REFUSED"), ([v("a", "PASS"), v("b", "LAUNCH_NO_PROCESS")], "REFUSED"),
                                ([v("a", "PASS", "LAUNCH_NO_PROCESS")], "ALL_PASS"), ([v("a", "PASS", "FAIL")], "FLAKY")):
            self.assertEqual(mass_test.classify(matrix), verdict, matrix)

    def _command(self, root: Path, statuses: list[str]) -> int:
        from bridgeforge.cli import main

        def fake(rig, mods, variants, **kwargs):
            return {"matrix": [{**_row(v["id"], float(s == "PASS")), "statuses": [s]} for v, s in zip(variants, statuses)]}

        with mock.patch.object(java_matrix, "run_java_matrix", fake), mock.patch.object(java_matrix, "discover_jdks", return_value=[]), \
             mock.patch.object(java_matrix, "plan_variants", return_value=VARIANTS[:2]), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(["java-matrix", "mass", str(root / "rig"), "--done-dir", str(root / "Done"), "--output", str(root / "out"),
                         "--ledger", str(root / "ledger.json"), "--no-screen", "--retest-baseline", "--quiet"])

    def test_a_mod_that_was_not_tested_does_not_exit_0(self) -> None:
        for statuses, code in ((["PASS", "PASS"], 0), (["PASS", "REFUSED"], 1), (["LAUNCH_NO_PROCESS"] * 2, 1), (["PASS", "FAIL"], 1)):
            with self.subTest(statuses=statuses), resolved_temp_dir() as root:
                _archive(root / "Done", "Alpha", "alpha")
                (root / "rig").mkdir()
                self.assertEqual(self._command(root, statuses), code)

    def test_the_failure_and_the_variant_that_never_started_are_both_named(self) -> None:
        with resolved_temp_dir() as root:
            _archive(root / "Done", "Alpha", "alpha")
            (root / "rig").mkdir()
            self._command(root, ["FAIL", "REFUSED"])
            text = (root / "out" / "MASS_TEST.md").read_text(encoding="utf-8")
        self.assertIn(f"- Alpha 1.2.3 (never started on {VARIANTS[1]['id']})", text)

    def _resume(self, root: Path, statuses: list[str], core: str | None = None) -> list[str]:
        """Alpha is tested, Beta interrupts the run; the mods booted when it is resumed."""
        for name in ("Alpha", "Beta"):
            _archive(root / "Done", name, name.lower())
        make_rig(root, core_build="0.98.5a-RC9")
        calls: list[str] = []

        def fake(rig, mods, variants, **kwargs):
            if "beta" in mods and not calls.count("resumed"):
                raise KeyboardInterrupt
            calls.extend(mods)
            return {"matrix": [{**_row(v["id"], float(statuses[0] == "PASS")), "statuses": statuses} for v in variants]}

        def run() -> None:
            mass_test.run_mass(root / "rig", mass_test.collect_targets(root / "Done"), VARIANTS, {}, root / "out", screen=False, quiet=True)

        with mock.patch.object(java_matrix, "run_java_matrix", fake):
            with self.assertRaises(KeyboardInterrupt):
                run()
            calls[:] = ["resumed"]
            if core:
                write_core_build((root / "rig" / "starsector-core").resolve(), core)
            run()
        return calls[1:]

    def test_a_resumed_run_boots_again_what_was_refused_or_ran_on_another_core(self) -> None:
        for statuses, core, booted in ((["PASS"], None, ["beta"]), (["REFUSED"], None, ["alpha", "beta"]), (["PASS"], "0.98.5a-RC10", ["alpha", "beta"])):
            with self.subTest(statuses=statuses, core=core), resolved_temp_dir() as root:
                self.assertEqual(self._resume(root, statuses, core), booted)

    def test_the_mod_at_the_top_is_tested_not_the_one_inside_it(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Flat" / "mod_info.json", '{"id": "flat"}')
            _write(root / "Flat" / "addon" / "mod_info.json", '{"id": "addon"}')
            targets, left_out = mass_test.survey(root)
        self.assertEqual([t["id"] for t in targets], ["flat"])
        self.assertEqual([row["reason"] for row in left_out], ["several mod folders: only Flat is tested, not addon"])

    def test_only_finds_a_folder_in_any_case_and_names_what_it_cannot_test(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Foo" / "mod_info.json", '{"id": "foo"}')
            _write(root / "_previous" / "Foo" / "mod_info.json", '{"id": "foo"}')
            targets, left_out = mass_test.survey(root, ["foo", "_previous", "Nope"])
        self.assertEqual([t["name"] for t in targets], ["Foo"])
        self.assertEqual({row["name"]: row["reason"] for row in left_out}, {"_previous": "a folder of set-aside archives, not a mod", "Nope": "no such archive"})


class SmallOnesTests(unittest.TestCase):
    def test_a_launcher_that_cannot_be_started_is_no_failure_of_the_mod(self) -> None:
        with resolved_temp_dir() as root, mock.patch.dict(os.environ), mock.patch("bridgeforge.live.pause.refusal", return_value=None):
            rig = make_rig(root)
            (rig / boot_test.BAT_NAME).write_text("rem", encoding="utf-8")
            with mock.patch.object(boot_test, "_running_java_under", return_value=[]), mock.patch.object(launch, "start_game", side_effect=OSError("no")):
                result = boot_test.run_boot_test(rig, [])
        self.assertEqual(result["status"], boot_test.LAUNCH_NO_PROCESS)

    def test_a_denied_pass_is_no_pass(self) -> None:
        for line in ("not yet passed", "**not** passed", "never passed", "didn't pass", "didn\u2019t pass", "has not been passed", "`not` PASS", "no longer passes", "failed to pass"):
            self.assertFalse(_state_matches(line, "PASS"), line)
        for line in ("not passed on RC9, passed on RC10", "nothing failed: PASS", "Notes: passed", "no findings; passed"):
            self.assertTrue(_state_matches(line, "PASS"), line)
        self.assertFalse(_state_matches("no longer live pending", "LIVE_PENDING"))

    def test_a_jar_left_out_of_the_release_is_not_judged_by_its_licence(self) -> None:
        from tests.test_review_106_3_area7_releases import ReleaseTests

        entry = {"local_only": False, "reason": "free", "paths": [{"prefix": "jars/old.jar", "local_only": True, "reason": "another author's"}]}
        with resolved_temp_dir() as root:
            _write(root / "mod" / "jars" / "old.jar", "left over")
            result = ReleaseTests._release(self, root, {"fixture_mod": entry})  # type: ignore[arg-type]
        self.assertEqual((result["excluded_unlisted_jars"], result["gates"]["licence"]["status"]), (["jars/old.jar"], "PASS"))


if __name__ == "__main__":
    unittest.main()

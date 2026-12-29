"""ROADMAP-3 106.3, area 7: what a run's log, its manifest and the records after it are read to say. No game starts."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge import log_triage
from bridgeforge.boot_test import LAUNCH_NO_PROCESS, _matrix_verdict
from bridgeforge.live.live_trust import live_status, write_run_record
from bridgeforge.log_triage import triage_log
from bridgeforge.master_log import _last_pass, write_master_log
from bridgeforge.regress_changed import _archive_verdicts, last_manifest_summary
from bridgeforge.run_manifest import environment_drift, evaluate_run, read_manifest, staged_drift, summary_for_record
from tests.bound_runs import bound_run, write_core_build
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_probe_group import _workspace

COMBAT = "2000 [Thread-3] ERROR com.fs.starfarer.combat.CombatMain  - "
STORE = "1500 [main] ERROR com.fs.starfarer.loading.scripts.ScriptStore  - "


def _triage(text: str, **beside: str) -> dict:
    with resolved_temp_dir() as root:
        log = root / "T1.stdout.log"
        log.write_text(text, encoding="utf-8")
        for name, content in beside.items():
            (root / f"T1.{name}.{'txt' if name == 'windows' else 'log'}").write_text(content, encoding="utf-8")
        return triage_log(log)


def _rules(result: dict) -> list[str]:
    return [event["matched_rule"] for event in result["fatal"]]


class LogTriageTests(unittest.TestCase):
    def test_an_uncaught_exception_without_a_log_prefix_is_fatal(self) -> None:
        result = _triage("1 [main] INFO  x.Y  - Starting\nException in thread \"main\" java.lang.IllegalStateException: no\n\tat data.scripts.Foo.bar(Foo.java:3)\n")
        self.assertEqual(_rules(result), ["Uncaught exception in the main thread"])

    def test_the_stderr_file_of_the_run_is_read(self) -> None:
        # GRP-ARK-AOTD-J27FR-20261012: Prepatcher refused Java 27, the game never started, and triage counted nothing.
        stderr = "WARNING: A terminally deprecated method has been called\nException in thread \"main\" java.lang.reflect.InvocationTargetException\n\tat a.B.c(B.java:1)\n"
        result = _triage("", stderr=stderr)
        self.assertEqual(result["counts"]["FATAL"], 1)
        self.assertEqual((result["fatal"][0]["line"], result["fatal"][0]["source"]), (None, "T1.stderr.log:2"))

    def test_stderr_chatter_and_another_threads_exception_are_not_fatal(self) -> None:
        stderr = "[StarsectorPrepatcher] [INFO] APPLIED x\nException in thread \"Thread-9\" java.net.SocketException: closed\n\tat a.B.c(B.java:1)\n"
        result = _triage("", stderr=stderr)
        self.assertEqual((result["counts"]["FATAL"], result["counts"]["OTHER"]), (0, 1))

    def test_any_exception_class_leaving_the_combat_loop_is_fatal(self) -> None:
        for name in ("java.util.ConcurrentModificationException", "org.json.JSONException: x", "com.fs.starfarer.api.util.RuleException: y"):
            self.assertEqual(_rules(_triage(f"{COMBAT}{name}\n{name}\n\tat data.scripts.Foo.advance(Foo.java:3)\n")), ["Combat loop exception"], name)

    def test_a_harmless_class_on_the_stack_excuses_nothing(self) -> None:
        stack = "java.lang.NullPointerException: x\n\tat exerelin.campaign.ExerelinSetupData.getInstance(X.java:3)\n"
        self.assertEqual(_rules(_triage(COMBAT + "java.lang.NullPointerException: x\n" + stack)), ["Combat loop exception"])
        self.assertEqual(_triage("9 [main] ERROR some.Loader  - Broken\n" + stack)["counts"]["KNOWN-NOISE"], 0)

    def test_the_standing_nexerelin_lines_stay_harmless(self) -> None:
        # The real lines (76 of them in the rig's logs, 2026-12-29); only the logger and the stack name the class.
        for logger, message in (("exerelin.campaign.questskip.QuestChainSkipEntry$Companion", "Failed to load quest skip list"),
                                ("exerelin.campaign.ExerelinSetupData", "Failed to load setup data")):
            text = (f"9 [Thread-2] ERROR {logger}  - {message}\norg.json.JSONException: A JSONObject text must begin with '{{' at 1 [character 2 line 1]\n"
                    f"\tat {logger}.read(X.java:132)\n")
            self.assertEqual(_triage(text)["counts"], {"FATAL": 0, "MOD-ERROR": 0, "KNOWN-NOISE": 1, "OTHER": 0})

    def test_every_java_error_class_is_fatal(self) -> None:
        for name in ("NoSuchFieldError", "IllegalAccessError", "IncompatibleClassChangeError", "ExceptionInInitializerError", "UnsupportedClassVersionError",
                     "VerifyError", "OutOfMemoryError", "StackOverflowError"):
            self.assertEqual(_rules(_triage(f"{STORE}java.lang.{name}: a\njava.lang.{name}: a\n\tat com.x.Foo.bar(Foo.java:3)\n")), ["Java error"], name)
        self.assertEqual(_triage(f"{STORE}java.lang.IllegalArgumentException: a\n")["counts"]["FATAL"], 0)

    def test_a_dialog_no_rule_knows_is_listed_and_not_counted(self) -> None:
        dialogs = "10:00:01 dialog: 'Starsector' text: 'Something is odd'\n10:00:02 dialog: 'Starsector' text: 'Fatal: gone'\n"
        result = _triage("", windows=dialogs)
        self.assertEqual(result["counts"]["FATAL"], 1)
        self.assertEqual([(d["message"], d["source"]) for d in result["unknown_dialogs"]], [("Something is odd", "T1.windows.txt:1")])
        self.assertIn("Something is odd", log_triage.unknown_dialog_lines(result)[0])

    def test_the_rig_fingerprint_names_a_mod_whose_mod_info_has_comments(self) -> None:
        with resolved_temp_dir() as mods:
            _write(mods / "A" / "mod_info.json", '{\n "id":"a", # comment\n "version":"1",\n}')
            _write(mods / "enabled_mods.json", '{"enabledMods":["a"]}')
            self.assertEqual(log_triage._rig_fingerprint(mods)["enabled_mods"], {"a": "1"})


class GameCoreTests(unittest.TestCase):
    """Fault B8: the manifest named the core's folder, and nothing compared the build in it."""

    def _run(self, root: Path) -> tuple[Path, Path, Path]:
        _workspace(root / "q", "A", "mod_a", "hull_a")
        rig, log = bound_run(root, {"mod_a": root / "q" / "A"}, "R-1", core_build="0.98.5a-RC9")
        return rig, log, (rig / "starsector-core").resolve()

    def test_a_core_replaced_in_place_is_drift_for_the_run_and_for_the_next_selection(self) -> None:
        with resolved_temp_dir() as root:
            rig, log, core = self._run(root)
            manifest = read_manifest(rig, "R-1")
            summary = summary_for_record(manifest)
            self.assertEqual((manifest["core"]["build"], staged_drift(rig, manifest), environment_drift(rig, summary)), ("0.98.5a-RC9", [], []))
            self.assertEqual(evaluate_run(rig, manifest, log)["status"], "ACCEPTABLE")
            write_core_build(core, "0.98.5a-RC10")
            self.assertEqual(staged_drift(rig, manifest), ["the game core changed since launch (0.98.5a-RC9 -> 0.98.5a-RC10)"])
            self.assertEqual(evaluate_run(rig, manifest, log)["status"], "REFUSED")
            self.assertEqual(environment_drift(rig, summary), ["the game core changed since the last run (0.98.5a-RC9 -> 0.98.5a-RC10)"])

    def test_a_record_from_before_the_core_was_kept_falls_back_to_its_manifest(self) -> None:
        with resolved_temp_dir() as root:
            rig, _, core = self._run(root)
            old = {key: value for key, value in summary_for_record(read_manifest(rig, "R-1")).items() if key not in ("core", "rig_core")}
            self.assertEqual(environment_drift(rig, old), [])
            other = root / "RC10" / "starsector-core"
            other.mkdir(parents=True)
            from bridgeforge import run_manifest
            from unittest import mock

            with mock.patch.object(run_manifest, "read_manifest", return_value={"manifest_id": old["manifest_id"], "rig_core": str(other)}):
                self.assertIn("the game core changed since the last run (RC10 -> ", environment_drift(rig, old)[0])
            self.assertEqual(environment_drift(rig, {**old, "run_id": "GONE"}), ["the game core of the last run was not recorded"])

    def test_an_old_manifest_says_not_recorded_and_is_judged_as_before(self) -> None:
        with resolved_temp_dir() as root:
            rig, log, _ = self._run(root)
            manifest = {key: value for key, value in read_manifest(rig, "R-1").items() if key != "core"}
            evidence = evaluate_run(rig, manifest, log)
        self.assertEqual((evidence["status"], evidence["game_build"]), ("ACCEPTABLE", "NOT_RECORDED"))

    def test_the_record_and_live_status_name_the_build(self) -> None:
        with resolved_temp_dir() as root:
            rig, log, _ = self._run(root)
            queue, manifest = root / "q", read_manifest(rig, "R-1")
            write_run_record(queue, "R-1", [queue / "A"], triage={"counts": {}}, verdicts={"mod_a": "PASS"}, evidence=evaluate_run(rig, manifest, log), manifest=manifest)
            status = live_status(queue / "A")
            self.assertEqual((status["status"], status["game_build"]), ("CURRENT", "0.98.5a-RC9"))
            summary = last_manifest_summary(queue, queue / "A")
            assert summary is not None
            self.assertEqual((summary["run_id"], summary["core"]["build"]), ("R-1", "0.98.5a-RC9"))
            path = queue / "A" / "reports" / "live_runs.jsonl"
            path.write_text(json.dumps({key: value for key, value in json.loads(path.read_text(encoding="utf-8")).items() if key != "game_build"}) + "\n", encoding="utf-8")
            self.assertEqual(live_status(queue / "A")["game_build"], "not recorded")
            (queue / "_rig" / "logs").mkdir(parents=True)  # an older record: the run's manifest in a rig of the queue still names the core
            (queue / "_rig" / "logs" / "R-1.manifest.json").write_bytes((rig / "logs" / "R-1.manifest.json").read_bytes())
            self.assertEqual(live_status(queue / "A")["game_build"], "0.98.5a-RC9")


class RegressVerdictTests(unittest.TestCase):
    def _verdict(self, row: dict, member: str = "PASS") -> tuple[str, bool]:
        with resolved_temp_dir() as root:
            _workspace(root / "q", "A", "mod_a", "hull_a")
            (root / "rig" / "mods").mkdir(parents=True)
            found = _archive_verdicts(root / "q", root / "rig", {"groups": [{"group": 1, "members": {"mod_a": member}, **row}]}, {"A": "why"}, {"A": "PASS"})["A"]
        return found["verdict"], found["regression"]

    def test_a_pass_in_a_stuck_group_or_beside_a_fail_nobody_owns_is_unclear(self) -> None:
        done = {"live": {"verdict": "LIVE_DONE"}}
        self.assertEqual(self._verdict({"live": {"verdict": "LIVE_STUCK"}}), ("UNCLEAR", True))
        self.assertEqual(self._verdict({**done, "unattributed": ["setup|x|y"]}), ("UNCLEAR", True))
        self.assertEqual(self._verdict({**done, "unattributed": []}), ("PASS", False))
        self.assertEqual(self._verdict({"live": {"verdict": "LIVE_STUCK"}}, "FAIL"), ("FAIL", True))


class MasterLogTests(unittest.TestCase):
    PASSED = {"test_id": "T-1", "date": "2026-12-01", "verdict": "PASS", "shipped_sha256": "aa", "version": "1.0", "game_build": "0.98.5a-RC9", "provenance": "BOUND"}

    def _says(self, *runs: dict, version: str = "1.0") -> str:
        with resolved_temp_dir() as root:
            _write(root / "Mod" / "reports" / "live_runs.jsonl", "".join(json.dumps(run) + "\n" for run in runs))
            return _last_pass(root, "Mod", version)

    def test_the_last_pass_names_its_build_and_what_speaks_against_it(self) -> None:
        self.assertEqual(self._says(self.PASSED), "2026-12-01 (T-1, 0.98.5a-RC9)")
        self.assertIn("tested as version 1.0", self._says(self.PASSED, version="1.1"))
        failed = {"test_id": "T-2", "date": "2026-12-02", "verdict": "FAIL", "shipped_sha256": "aa"}
        self.assertIn("THE SAME FILES FAILED LATER in T-2", self._says(self.PASSED, failed))
        self.assertNotIn("FAILED", self._says(self.PASSED, {**failed, "shipped_sha256": "bb"}))
        self.assertIn("build not recorded", self._says({key: value for key, value in self.PASSED.items() if key != "game_build"}))
        self.assertIn("not bound to its files", self._says({**self.PASSED, "provenance": "UNKNOWN"}))
        self.assertEqual(self._says(failed), "")

    def test_archives_without_a_note_are_named(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "Done" / "Silent" / "mod_info.json", "{}")
            counts = write_master_log(root / "Done", root / "MOD_CHANGELOG.md", root / "op")
            text = (root / "Done" / "MASTER_LOG.md").read_text(encoding="utf-8")
        self.assertEqual((counts["mods"], counts["without_note"]), (0, 1))
        self.assertIn("no ARCHIVE_NOTE.md (1): Silent.", text)


class BootMatrixTests(unittest.TestCase):
    def test_a_game_that_never_started_is_not_the_mods_failure(self) -> None:
        passed, never, failed = {"status": "PASS"}, {"status": LAUNCH_NO_PROCESS}, {"status": "FAIL"}
        self.assertEqual([_matrix_verdict(never, passed), _matrix_verdict(passed, never), _matrix_verdict(failed, passed), _matrix_verdict(passed, failed)],
                         [LAUNCH_NO_PROCESS, LAUNCH_NO_PROCESS, "FAIL_ALONE", "FAIL_WITH_PACK_ONLY"])


class CommandTests(unittest.TestCase):
    def test_log_triage_prints_a_stderr_mod_error_and_the_unknown_dialog(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root, contextlib.redirect_stdout(io.StringIO()) as out:
            (root / "T1.stdout.log").write_text("", encoding="utf-8")
            (root / "T1.windows.txt").write_text("10:00:01 dialog: 'T' text: 'Odd'\n", encoding="utf-8")
            (root / "T1.stderr.log").write_text('Exception in thread "Thread-9" java.io.IOException: x\n\tat data.scripts.Foo.bar(Foo.java:3)\n', encoding="utf-8")
            self.assertEqual(main(["log-triage", str(root / "T1.stdout.log")]), 0)
        self.assertIn("MOD-ERROR T1.stderr.log:1:", out.getvalue())
        self.assertIn("Unknown dialog T1.windows.txt:1 (not counted; read it)", out.getvalue())


if __name__ == "__main__":
    unittest.main()

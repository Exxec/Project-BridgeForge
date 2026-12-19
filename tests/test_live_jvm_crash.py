"""ROADMAP-3 100.12: a live run's JVM crash report stays in the run's logs, and the verdict names the crash.

The fixture is the head of RC10-CTB3-0985a-20261218's hs_err file (EXCEPTION_ACCESS_VIOLATION in
StarsectorPrepatcherOpenAL.dll under ALC10.alcCreateContext, 4 s in), with the user's path and the host line removed.
"""
from __future__ import annotations

import os
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from bridgeforge.live import jvm_crash, live_run
from bridgeforge.live.live_run import LiveResult
from tests.support import resolved_temp_dir

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hs_err" / "RC10-CTB3.hs_err_pid28888.log"
TEST_ID = "RC10-CTB3-0985a-20261218"


def _rig(base: Path) -> Path:
    (base / "logs").mkdir()
    (base / "starsector-core").mkdir()
    (base / "logs" / f"{TEST_ID}.stdout.log").write_text("", encoding="utf-8")
    return base


class OptionTests(unittest.TestCase):
    def test_the_option_is_relative_to_the_core_and_keeps_the_pid_placeholder(self) -> None:
        self.assertEqual(jvm_crash.error_file_option(TEST_ID), f"-XX:ErrorFile=../logs/{TEST_ID}.hs_err_pid%p.log")

    def test_an_id_the_option_cannot_carry_gets_none(self) -> None:
        # JAVA_TOOL_OPTIONS splits on whitespace; a quote or % in the id is refused as launch.command_line refuses them (93.47).
        for test_id in ("RC10 CTB3", 'x"y', "a%b", "", "a&b"):
            with self.subTest(test_id=test_id):
                self.assertIsNone(jvm_crash.error_file_option(test_id))
                self.assertIsNone(jvm_crash.launch_env(test_id))

    def test_the_option_is_added_to_a_direct_starts_options(self) -> None:
        env = jvm_crash.launch_env(TEST_ID, {"JAVA_TOOL_OPTIONS": "-DlaunchDirect=true", "PATH": "p"})
        self.assertEqual(env["JAVA_TOOL_OPTIONS"], f"-DlaunchDirect=true -XX:ErrorFile=../logs/{TEST_ID}.hs_err_pid%p.log")
        self.assertEqual(env["PATH"], "p")

    def test_without_a_given_environment_it_is_this_processs_plus_the_option(self) -> None:
        with mock.patch.dict(os.environ, {"JAVA_TOOL_OPTIONS": "", "BF_MARK": "1"}):
            env = jvm_crash.launch_env(TEST_ID)
        self.assertEqual((env["BF_MARK"], env["JAVA_TOOL_OPTIONS"]), ("1", jvm_crash.error_file_option(TEST_ID)))


class FindTests(unittest.TestCase):
    def test_the_runs_own_file_in_logs_names_the_frame_and_the_top_java_frame(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            (rig / "logs" / f"{TEST_ID}.hs_err_pid28888.log").write_bytes(FIXTURE.read_bytes())
            found = jvm_crash.find(rig, TEST_ID)
        self.assertEqual(found["where"], "logs")
        self.assertEqual(found["problem"], "EXCEPTION_ACCESS_VIOLATION (0xc0000005) at pc=0x00007ffa6afa83b0, pid=28888, tid=30472")
        self.assertEqual(found["frame"], "C  [StarsectorPrepatcherOpenAL.dll+0x783b0]")
        self.assertEqual(found["java_frame"], "j  org.lwjgl.openal.ALC10.nalcCreateContext(JJ)J+0")
        line = jvm_crash.describe(found)
        self.assertIn("problematic frame C  [StarsectorPrepatcherOpenAL.dll+0x783b0]", line)
        self.assertNotIn("in the game's core", line)

    def test_another_runs_file_is_not_this_runs(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            (rig / "logs" / "RC10-OTHER.hs_err_pid1.log").write_bytes(FIXTURE.read_bytes())
            self.assertIsNone(jvm_crash.find(rig, TEST_ID))

    def test_a_file_left_in_the_core_is_reported_and_left_alone(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            old = rig / "starsector-core" / "hs_err_pid1.log"
            old.write_bytes(FIXTURE.read_bytes())
            past = time.time() - 3600
            os.utime(old, (past, past))
            since = datetime.now(timezone.utc).replace(microsecond=0)
            self.assertIsNone(jvm_crash.find(rig, TEST_ID, since))  # an older crash is not this launch's
            new = rig / "starsector-core" / "hs_err_pid28888.log"
            new.write_bytes(FIXTURE.read_bytes())
            found = jvm_crash.find(rig, TEST_ID, since)
            self.assertEqual((found["where"], Path(found["file"]).name), ("core", "hs_err_pid28888.log"))
            self.assertIn("in the game's core", jvm_crash.describe(found))
            self.assertEqual(sorted(p.name for p in (rig / "starsector-core").iterdir()), ["hs_err_pid1.log", "hs_err_pid28888.log"])


class VerdictTests(unittest.TestCase):
    def test_a_crashed_run_names_the_crash_and_a_passed_one_only_keeps_it(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            (rig / "logs" / f"{TEST_ID}.hs_err_pid28888.log").write_bytes(FIXTURE.read_bytes())
            log = str(rig / "logs" / f"{TEST_ID}.stdout.log")
            stuck = live_run.with_evidence(LiveResult("LIVE_STUCK", "main-menu", "the game never logged that the main menu was up",
                                                      log=log), rig, None)
            done = live_run.with_evidence(LiveResult("LIVE_DONE", log=log), rig, None)
        self.assertEqual(stuck.verdict, "LIVE_STUCK")
        self.assertTrue(stuck.detail.startswith("the game never logged that the main menu was up; JVM crash: EXCEPTION_ACCESS_VIOLATION"))
        self.assertIn("StarsectorPrepatcherOpenAL.dll+0x783b0", stuck.detail)
        self.assertIn("org.lwjgl.openal.ALC10.nalcCreateContext", stuck.detail)
        self.assertEqual(stuck.jvm_crash["where"], "logs")
        self.assertEqual((done.verdict, done.detail), ("LIVE_DONE", None))
        self.assertIsNotNone(done.jvm_crash)

    def test_log_triage_counts_the_runs_own_file(self) -> None:
        from bridgeforge.log_triage import _jvm_crashes_beside

        with resolved_temp_dir() as base:
            rig = _rig(base)
            (rig / "logs" / f"{TEST_ID}.hs_err_pid28888.log").write_bytes(FIXTURE.read_bytes())
            (rig / "logs" / "RC10-OTHER.hs_err_pid2.log").write_bytes(FIXTURE.read_bytes())
            crashes = _jvm_crashes_beside(rig / "logs" / f"{TEST_ID}.stdout.log", None)
        self.assertEqual([c["file"] for c in crashes], [f"{TEST_ID}.hs_err_pid28888.log"])


if __name__ == "__main__":
    unittest.main()

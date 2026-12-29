"""ROADMAP-3 109.2: the planned battles are played within limits, each kept, and what stays open goes to a person. No game is started here."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import run_manifest
from bridgeforge.live import live_run, rig_config
from bridgeforge.live.live_run import LiveResult
from bridgeforge.probe import battle_followup, battle_retry
from bridgeforge.probe.battle_retry import report_lines, report_path, retry
from bridgeforge.probe.fix_coverage import FixCoverageError
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_battle_followup import Fixture, _use

BOTH = _use("s_b", 1, 1) + _use("s_c", 1, 1)


class RetryFixture(Fixture):
    """After the first run s_b lacks its end and s_c its start and end. `logs` holds what each attempt's log says beyond the first run's."""

    def play(self, root: Path, logs: list[str], *, verdict: str = "LIVE_DONE", crash: dict | None = None, drift: dict[str, list[str]] | None = None,
             changed: dict[str, str] | None = None, minutes_each: float = 1.0, **more: object) -> dict:
        self.ws, self.rig, self.ran, self.configs = root / "Ws", root / "rig", [], []
        self.now, self.config = 0.0, self.rig / run_manifest.CONFIG_RELATIVE
        if not self.ws.exists():
            self.change(self.fsf(root), Fix="2")
            _write(self.rig / "logs/T-1.stdout.log", self.LOG)
            _write(self.config, json.dumps(self.CONFIG))

        def launch(test_id: str) -> LiveResult:
            self.configs.append(json.loads(self.config.read_text(encoding="utf-8")))
            _write(self.rig / f"logs/{test_id}.stdout.log", self.HEAD + logs[len(self.ran)])
            self.ran.append(test_id)
            self.now += minutes_each * 60
            return LiveResult(verdict, "combat-round-1" if verdict != "LIVE_DONE" else None, "why" if verdict != "LIVE_DONE" else None, jvm_crash=crash)

        with (mock.patch.object(run_manifest, "read_manifest", side_effect=lambda _rig, run_id: {"run": run_id}),
              mock.patch.object(run_manifest, "run_inputs", return_value={"config": json.dumps(self.CONFIG).encode()}),
              mock.patch.object(run_manifest, "staged_drift", side_effect=lambda _rig, manifest: (drift or {}).get(manifest["run"], [])),
              mock.patch.object(battle_followup, "not_the_run", return_value=None),
              mock.patch.object(battle_retry, "not_the_run", side_effect=lambda _ws, manifest: (changed or {}).get(manifest["run"]))):
            return retry(self.ws, self.rig, "T-1", launch, clock=lambda: self.now, **more)

    HEAD = "".join(line for line in Fixture.LOG.splitlines(True) if "combat-system" not in line)

    def left(self, report: dict) -> list[str]:
        return [target["id"] for target in report["left"]]


class StopTests(RetryFixture):
    def test_it_stops_once_everything_was_seen(self) -> None:
        with resolved_temp_dir() as root:
            report = self.play(root, [BOTH])
            self.assertEqual((report["stop"], self.ran, self.left(report), report["person"]), ("SEEN", ["T-1-F1"], [], []))
            self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), self.CONFIG)

    def test_items_seen_in_different_battles_add_up(self) -> None:
        with resolved_temp_dir() as root:
            report = self.play(root, [_use("s_b", 1, 1), _use("s_c", 2, 1)])
        self.assertEqual((report["stop"], self.ran), ("SEEN", ["T-1-F1", "T-1-F2"]))

    def test_the_attempts_run_out_and_the_rest_goes_to_a_person(self) -> None:
        with resolved_temp_dir() as root:
            report = self.play(root, [_use("s_b", 1, 1), "", ""])
            kept = sorted(path.name for path in (self.rig / "logs").glob("*.stdout.log"))
        self.assertEqual((report["stop"], len(self.ran), self.left(report)), ("ATTEMPTS", 3, ["s_c"]))
        self.assertEqual(report["person"], [{"item": "system s_c", "why": "still not seen (start, end) after 3 battle(s)"}])
        self.assertEqual(kept, ["T-1-F1.stdout.log", "T-1-F2.stdout.log", "T-1-F3.stdout.log", "T-1.stdout.log"])
        self.assertIn("person system s_c", "\n".join(report_lines(report)))

    def test_only_the_battle_part_of_the_config_changes(self) -> None:
        with resolved_temp_dir() as root:
            self.play(root, ["", "", ""])
        self.assertEqual([config["combat_seconds"] for config in self.configs], [120, 180, 240])
        for config in self.configs:
            self.assertEqual({**config, **{key: self.CONFIG.get(key) for key in battle_followup.BATTLE_KEYS}}, {**self.CONFIG, "extra_loadouts": None})

    def test_a_fatal_in_the_log_is_a_crash_even_when_the_run_says_done(self) -> None:
        fatal = "9 [Thread-3] ERROR com.fs.starfarer.combat.CombatMain  - java.lang.NullPointerException\njava.lang.NullPointerException\n\tat p.Fix.run(Fix.java:1)\n"
        with resolved_temp_dir() as root:
            report = self.play(root, [BOTH + fatal, ""])
            restored = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual((report["stop"], len(self.ran), restored), ("CRASH", 1, self.CONFIG))
        self.assertIn("NullPointerException", report["why"])
        self.assertEqual(self.left(report), ["s_b", "s_c"])

    def test_a_java_crash_and_a_failed_run_stop_it(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self.play(root / "a", [""], verdict="LIVE_STUCK", crash={"x": 1})["stop"], "CRASH")
            report = self.play(root / "b", [BOTH], verdict="LIVE_INTERRUPTED")
        self.assertEqual((report["stop"], report["why"], self.left(report)), ("RUN_FAILED", "LIVE_INTERRUPTED at combat-round-1: why", ["s_b", "s_c"]))

    def test_a_log_about_other_files_shows_nothing(self) -> None:
        with resolved_temp_dir() as root:
            for name, how in (("a", {"changed": {"T-1-F1": "the working copy has changed"}}), ("b", {"drift": {"T-1-F1": ["staged files of m changed"]}})):
                report = self.play(root / name, [BOTH, BOTH], **how)
                self.assertEqual((report["stop"], len(self.ran), self.left(report)), ("UNBOUND", 1, ["s_b", "s_c"]))

    def test_the_time_budget_starts_no_further_battle(self) -> None:
        with resolved_temp_dir() as root:
            report = self.play(root, ["", "", ""], minutes=20, minutes_each=12)
        self.assertEqual((report["stop"], report["why"], len(self.ran)), ("TIME", "24 of 20 minutes used", 2))

    def test_a_second_call_repeats_no_battle_and_writes_over_none(self) -> None:
        with resolved_temp_dir() as root:
            self.play(root, ["one", "two", "three"])
            again = self.play(root, [""])
            self.assertEqual((again["stop"], self.ran, len(again["attempts"])), ("REPEATED", [], 3))
            other = self.play(root, [BOTH], attempts=4)
            self.assertEqual((other["stop"], self.ran, len(other["attempts"])), ("SEEN", ["T-1-F4"], 4))
            self.assertEqual(self.configs[0]["combat_seconds"], 300)
            self.assertTrue((self.rig / "logs/T-1-F1.stdout.log").read_text(encoding="utf-8").endswith("one"))


class RefusalTests(RetryFixture):
    def test_a_rig_that_holds_something_else_is_refused_before_any_start(self) -> None:
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(FixCoverageError, "install that group again first"):
                self.play(root, [BOTH], drift={"T-1": ["staged files of m changed since launch"]})
            self.assertEqual((self.ran, report_path(self.rig, "T-1").exists()), ([], False))

    def test_a_report_that_cannot_be_read_is_not_written_over(self) -> None:
        with resolved_temp_dir() as root:
            path = root / "rig/logs/T-1.followup.json"
            _write(path, "{")
            with self.assertRaisesRegex(FixCoverageError, "move it aside"):
                self.play(root, [BOTH])
            self.assertEqual((self.ran, path.read_text(encoding="utf-8")), ([], "{"))

    def test_a_budget_that_is_no_number_of_minutes(self) -> None:
        with resolved_temp_dir() as root:
            for minutes in (0, -1, float("nan"), float("inf")):
                with self.assertRaises(FixCoverageError):
                    self.play(root, [BOTH], minutes=minutes)

    def test_an_error_in_a_run_puts_the_config_back(self) -> None:
        with resolved_temp_dir() as root:
            with self.assertRaises(IndexError):
                self.play(root, [""])
            self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), self.CONFIG)
            self.assertEqual(len(json.loads(report_path(self.rig, "T-1").read_text(encoding="utf-8"))["attempts"]), 1)


class HarnessTests(unittest.TestCase):
    def test_the_harness_waits_as_long_as_the_battle(self) -> None:
        with resolved_temp_dir() as root:
            for text, expected in (('{"combat_seconds": 240}', 180), ('{"combat_seconds": 60}', 0), ('{"combat_seconds": 5}', 0), ('{"combat_seconds": NaN}', 0), ("{}", 0), ("[", 0), ("[]", 0)):
                _write(root / run_manifest.CONFIG_RELATIVE, text)
                self.assertEqual((rig_config.battle_extra(root), live_run.real_hands(root).battle_extra), (expected, expected), text)

    def test_the_command_checks_the_build_and_says_what_is_left(self) -> None:
        from bridgeforge.cli import main
        from bridgeforge.probe import cmd_probe_group

        report = {"workspace": "Ws", "test_id": "T-1", "stop": "TIME", "why": "46 of 45 minutes used", "attempts": [], "person": []}
        with resolved_temp_dir() as root, mock.patch.object(battle_retry, "retry", return_value=report) as run, mock.patch.object(cmd_probe_group, "_refuse_other_build") as build:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["probe-group", "followup", str(root), "T-1", "--rig", str(root), "--run", "--minutes", "45"])
        self.assertEqual((code, build.called, run.call_args.kwargs["minutes"]), (1, True, 45.0))
        self.assertIn("Ws after T-1: TIME: 46 of 45 minutes used", out.getvalue())


if __name__ == "__main__":
    unittest.main()

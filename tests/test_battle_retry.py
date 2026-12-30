"""ROADMAP-3 109.2: the planned battles are played within limits, each kept, and what stays open goes to a person. No game is started here."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import boot_test, run_manifest
from bridgeforge.live import live_run, pause, rig_config
from bridgeforge.live.live_run import LiveResult
from bridgeforge.probe import battle_followup, battle_retry, cmd_probe_group
from bridgeforge.probe.battle_retry import report_lines, report_path, retry
from bridgeforge.probe.fix_coverage import FixCoverageError, fix_coverage
from tests.bound_runs import make_rig, stage
from tests.support import link_dir, resolved_temp_dir, stub_core, write_text as _write
from tests.test_battle_followup import Fixture, _use

BOTH = _use("s_b", 1, 1) + _use("s_c", 1, 1)


FATAL = "9 [Thread-3] ERROR com.fs.starfarer.combat.CombatMain  - java.lang.NullPointerException\njava.lang.NullPointerException\n\tat p.Fix.run(Fix.java:1)\n"


class RetryFixture(Fixture):
    """A rig with real run manifests. After the first run s_b lacks its end and s_c its start and end; `logs` holds what each attempt's log says beyond
    the ships and checks."""

    HEAD = "".join(line for line in Fixture.LOG.splitlines(True) if "combat-system" not in line)

    def setup(self, root: Path, changes: dict[str, str] | None = None, log: str | None = None) -> None:
        self.ws, self.rig = self.change(self.fsf(root), **(changes or {"Fix": "2"})), make_rig(root)
        self.config, self.ran, self.configs, self.now = self.rig / run_manifest.CONFIG_RELATIVE, [], [], 0.0
        _write(self.config, json.dumps(self.CONFIG))
        _write(self.rig / "usual.bat", "java -Xmx2g")
        stage(self.rig, {"m": self.ws})
        self._run("T-1", self.LOG if log is None else log, "usual.bat")

    def _run(self, test_id: str, log: str, bat: str | None) -> None:
        launcher = self.rig / bat if bat else None
        run_manifest.prepare_run(self.rig, test_id, "live", targets=["m"], expected=["main_menu"], launcher=launcher)
        _write(self.rig / f"logs/{test_id}.stdout.log", log)
        run_manifest.release_run(self.rig, test_id, launcher)

    def play(self, logs: list[str], *, verdict: str = "LIVE_DONE", crash: dict | None = None, before=lambda: None, after=lambda: None, bat: str | None = None, minutes_each: float = 1.0, **more: object) -> dict:
        self.ran, self.configs = [], []

        def launch(test_id: str, usual: str | None) -> LiveResult:
            before()
            self.configs.append(json.loads(self.config.read_text(encoding="utf-8")))
            self._run(test_id, self.HEAD + logs[len(self.ran)], bat or usual)
            self.ran.append(test_id)
            self.now += minutes_each * 60
            after()
            return LiveResult(verdict, "combat-round-1" if verdict != "LIVE_DONE" else None, "why" if verdict != "LIVE_DONE" else None, jvm_crash=crash)

        return retry(self.ws, self.rig, "T-1", launch, clock=lambda: self.now, **more)

    def left(self, report: dict) -> list[str]:
        return [target["id"] for target in report["left"]]

    def config_is_back(self) -> bool:
        return json.loads(self.config.read_text(encoding="utf-8")) == self.CONFIG and not (self.rig / "logs" / rig_config.LENT).exists()


class StopTests(RetryFixture):
    def test_it_stops_once_everything_was_seen(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            report = self.play([BOTH])
            self.assertEqual((report["stop"], self.ran, self.left(report), report["person"]), ("SEEN", ["T-1-F1"], [], []))
            self.assertTrue(self.config_is_back())
            self.assertEqual(list(run_manifest.read_manifest(self.rig, "T-1-F1")["runtime"]["launcher_files"]), ["usual.bat"])

    def test_items_seen_in_different_battles_add_up(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            report = self.play([_use("s_b", 1, 1), _use("s_c", 2, 1)])
        self.assertEqual((report["stop"], self.ran), ("SEEN", ["T-1-F1", "T-1-F2"]))

    def test_the_attempts_run_out_and_the_rest_goes_to_a_person(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            report = self.play([_use("s_b", 1, 1), "", ""])
            kept = sorted(path.name for path in (self.rig / "logs").glob("*.stdout.log"))
        self.assertEqual((report["stop"], len(self.ran), self.left(report)), ("ATTEMPTS", 3, ["s_c"]))
        self.assertEqual(report["person"], [{"item": "system s_c", "why": "still not seen (start, end) after 3 battle(s)"}])
        self.assertEqual(kept, ["T-1-F1.stdout.log", "T-1-F2.stdout.log", "T-1-F3.stdout.log", "T-1.stdout.log"])
        self.assertIn("person system s_c", "\n".join(report_lines(report)))

    def test_only_the_battle_part_of_the_config_changes(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            self.play(["", "", ""])
        self.assertEqual([config["combat_seconds"] for config in self.configs], [120, 180, 240])
        for config in self.configs:
            self.assertEqual({**config, **{key: self.CONFIG.get(key) for key in battle_followup.BATTLE_KEYS}}, {**self.CONFIG, "extra_loadouts": None})

    def test_a_fatal_in_the_log_is_a_crash_even_when_the_run_says_done_and_stays_the_answer(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            report = self.play([BOTH + FATAL, ""])
            self.assertEqual((report["stop"], len(self.ran), self.config_is_back()), ("CRASH", 1, True))
            self.assertIn("T-1-F1: 1 Fatal line(s), the first: java.lang.NullPointerException", report["why"])
            self.assertEqual(self.left(report), ["s_b", "s_c"])
            again = self.play([BOTH])
            self.assertEqual((again["stop"], self.ran, len(again["attempts"])), ("CRASH", [], 1))

    def test_a_java_crash_and_a_failed_run_stop_it(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root / "a")
            self.assertEqual(self.play([""], verdict="LIVE_STUCK", crash={"x": 1})["stop"], "CRASH")
            self.setup(root / "b")
            report = self.play([BOTH], verdict="LIVE_INTERRUPTED")
            self.assertEqual((report["stop"], report["why"], self.left(report)), ("RUN_FAILED", "LIVE_INTERRUPTED at combat-round-1: why", ["s_b", "s_c"]))
            first = self.configs[0]
            self.assertEqual((self.play([BOTH])["stop"], self.ran, self.configs[0]), ("SEEN", ["T-1-F2"], first))  # nobody judged that battle: it is played again

    def test_a_log_about_other_files_shows_nothing(self) -> None:
        def edit() -> None:
            self.change(self.ws, Fix="3-rewritten")

        with resolved_temp_dir() as root:
            for name, how in (("before", {"before": edit}), ("after", {"after": edit}), ("launcher", {"bat": "other.bat"}), ("config", {"before": lambda: _write(self.config, json.dumps(self.CONFIG))}), ("staged", {"after": lambda: _write(self.rig / "mods/Ws/data/new.txt", "x")})):
                with self.subTest(how=name):
                    self.setup(root / name)
                    _write(self.rig / "other.bat", "java -Xmx1g")
                    report = self.play([BOTH, BOTH], **how)
                    self.assertEqual((report["stop"], len(self.ran), self.left(report)), ("UNBOUND", 1, ["s_b", "s_c"]))
                    self.assertTrue(self.config_is_back())

    def test_the_time_budget_starts_no_further_battle(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            report = self.play(["", "", ""], minutes=20, minutes_each=10)
        self.assertEqual((report["stop"], report["why"], len(self.ran)), ("TIME", "20 of 20 minutes used", 2))

    def test_a_second_call_repeats_no_battle_and_writes_over_none(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            self.play(["one", "two", "three"])
            again = self.play([""])
            self.assertEqual((again["stop"], self.ran, len(again["attempts"])), ("REPEATED", [], 3))
            other = self.play([BOTH], attempts=4)
            self.assertEqual((other["stop"], self.ran, len(other["attempts"])), ("SEEN", ["T-1-F4"], 4))
            self.assertEqual(self.configs[0]["combat_seconds"], 300)
            self.assertTrue((self.rig / "logs/T-1-F1.stdout.log").read_text(encoding="utf-8").endswith("one"))


class PersonTests(RetryFixture):
    def test_a_change_only_its_user_showed_goes_to_a_person(self) -> None:
        """An inner class changed: its systems ran, and no log says whether the inner class did."""
        with resolved_temp_dir() as root:
            self.setup(root, {"Fix_Inner": "2"})
            report = self.play([_use("s_b", 1, 1), _use("s_c", 1, 1)])
        self.assertEqual((report["stop"], self.left(report), [row["item"] for row in report["person"]]), ("SEEN", [], ["class p.Fix"]))
        self.assertIn("no log shows this change itself", report["person"][0]["why"])

    def test_a_class_whose_system_is_too_short_to_see_was_not_seen_in_use(self) -> None:
        with resolved_temp_dir() as root:
            ws = self.fsf(root)
            for tree in (ws / "original/M", ws / "working"):
                _write(tree / "data/shipsystems/ship_systems.csv", "id,name,active,cooldown\ns_a,S,1,5\ns_b,S,1,5\ns_c,S,1,5\ns_d,S,0,0\ns_e,S,0,0\n")
            with mock.patch.object(self, "fsf", return_value=ws):
                self.setup(root, {"Fix": "2", "Other": "2"})
            why = {row["item"]: row["why"] for row in self.play([BOTH])["person"]}
        self.assertIn("no battle can show all that runs it", why["class p.Other"])

    def test_what_no_battle_shows_stays_in_the_packet(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root, {"Fix": "2", "Alone": "2"})
            report = self.play([BOTH])
        self.assertEqual((report["stop"], [row["item"] for row in report["person"]]), ("SEEN", ["class p.Alone"]))


class RefusalTests(RetryFixture):
    def _refused(self, words: str, **more: object) -> None:
        started: list[int] = []
        with self.assertRaisesRegex(ValueError, words):
            self.play([BOTH], before=lambda: started.append(1), **more)
        self.assertEqual(started, [])  # refused before the config was touched, not by the launch

    def test_a_rig_that_holds_something_else_is_refused_before_any_start(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            _write(self.rig / "mods/Ws/data/new.txt", "x")
            self._refused("install that group again first")
            self.assertFalse(report_path(self.rig, "T-1", "Ws").exists())

    def test_another_game_core_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            with mock.patch.object(run_manifest, "staged_drift", return_value=[]):
                (self.rig / "starsector-core").rename(self.rig / "was")
                link_dir(stub_core(root / "other"), self.rig / "starsector-core")
                self._refused("game core is not the one")

    def test_a_first_run_of_files_the_rig_did_not_hold_is_refused(self) -> None:
        """The working copy was edited after the install: the manifest names the edited files, the log is about the staged ones."""
        with resolved_temp_dir() as root:
            self.setup(root)
            self.change(self.ws, Fix="3")
            self._run("T-2", self.LOG, "usual.bat")
            with self.assertRaisesRegex(FixCoverageError, "files on the rig were not this working copy's"):
                battle_followup.followup(self.ws, self.rig, "T-2")
            self.assertIn("were not this working copy's", fix_coverage(self.ws, self.rig, "T-2")["warning"])

    def test_a_first_run_that_crashed_comes_first(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root, log=self.HEAD + _use("s_a", 1, 1) + BOTH + FATAL)
            self._refused("T-1 itself crashed")

    def test_a_rig_in_use_keeps_its_config(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            run_manifest.prepare_run(self.rig, "OTHER", "live", targets=["m"], expected=["main_menu"])
            self._refused("OTHER owns the rig")
            run_manifest.release_run(self.rig, "OTHER")
            with mock.patch.object(boot_test, "_running_java_under", return_value=[{"pid": 1}]):
                self._refused("java is already running")
            with mock.patch.object(pause, "refusal", return_value="live testing is paused"):
                self._refused("paused")
            self.assertTrue(self.config_is_back())

    def test_a_report_that_cannot_be_used_is_not_written_over(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            self.play(["", "", ""])
            path = report_path(self.rig, "T-1", "Ws")
            good = json.loads(path.read_text(encoding="utf-8"))
            for text in ("{", json.dumps({**good, "workspace": "Other"}), json.dumps({**good, "log_sha256": "0"}), json.dumps({**good, "attempts": [{**good["attempts"][0], "seen": None}]})):
                _write(path, text)
                self._refused("move it aside")
                self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_a_budget_that_is_no_number_of_minutes(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            for minutes in (0, -1, float("nan"), float("inf")):
                self._refused("above 0", minutes=minutes)

    def test_an_error_in_a_run_puts_the_config_back(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            with self.assertRaises(IndexError):
                self.play([""])
            self.assertTrue(self.config_is_back())
            self.assertEqual([row["verdict"] for row in json.loads(report_path(self.rig, "T-1", "Ws").read_text(encoding="utf-8"))["attempts"]], ["LIVE_DONE", "NOT_FINISHED"])

    def test_a_killed_calls_battle_is_taken_out_of_the_config(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            rig_config.lend_config(self.rig, json.dumps({**self.CONFIG, "combat_seconds": 240}).encode())
            self.assertEqual((self.play([BOTH])["stop"], self.config_is_back()), ("SEEN", True))

    def test_what_a_killed_call_kept_never_replaces_a_config_installed_since(self) -> None:
        with resolved_temp_dir() as root:
            self.setup(root)
            _write(self.config, json.dumps({"other": "group"}))
            rig_config.lend_config(self.rig, b'{"battle": 1}')
            _write(self.config, json.dumps(self.CONFIG))  # another group was installed after the kill
            self.assertEqual((self.play([BOTH])["stop"], self.config_is_back()), ("SEEN", True))
            _write(self.rig / "logs" / rig_config.LENT, "{")
            with self.assertRaisesRegex(ValueError, "cannot be read"):
                rig_config.give_back_config(self.rig)
            self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), self.CONFIG)

    def test_a_usual_live_run_takes_a_left_battle_out_only_while_the_rig_is_free(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            self.setup(root)
            rig_config.lend_config(self.rig, b'{"battle": 1}')
            run_manifest.prepare_run(self.rig, "OTHER", "live", targets=["m"], expected=["main_menu"])
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()), mock.patch.object(cmd_probe_group, "_play", side_effect=InterruptedError):
                self.assertEqual(main(["probe-group", "live", "T-9", "--rig", str(self.rig)]), 2)
                self.assertEqual(self.config.read_bytes(), b'{"battle": 1}')
                run_manifest.release_run(self.rig, "OTHER")
                with contextlib.suppress(InterruptedError):
                    main(["probe-group", "live", "T-9", "--rig", str(self.rig)])
            self.assertTrue(self.config_is_back())

    def test_a_crash_is_not_forgotten_when_the_call_itself_ends_in_an_error(self) -> None:
        def stopped() -> None:
            raise KeyboardInterrupt

        with resolved_temp_dir() as root:
            self.setup(root)
            with self.assertRaises(KeyboardInterrupt):
                self.play([BOTH + FATAL], after=stopped)
            self.assertTrue(self.config_is_back())
            again = self.play([BOTH])
            self.assertEqual((again["stop"], self.ran, self.left(again)), ("CRASH", [], ["s_b", "s_c"]))

    def test_a_battle_nobody_judged_is_played_again(self) -> None:
        def stopped() -> None:
            raise KeyboardInterrupt

        with resolved_temp_dir() as root:
            self.setup(root)
            with self.assertRaises(KeyboardInterrupt):
                self.play([BOTH], after=stopped)
            first = self.configs[0]
            again = self.play([BOTH])
            self.assertEqual((again["stop"], self.ran, self.configs[0]), ("SEEN", ["T-1-F2"], first))


class HarnessTests(unittest.TestCase):
    def test_the_harness_waits_as_long_as_the_battle(self) -> None:
        with resolved_temp_dir() as root:
            for text, expected in (('{"combat_seconds": 240}', 270), ('{"combat_seconds": 60}', 0), ('{"combat_seconds": 5}', 0), ('{"combat_seconds": NaN}', 0), ("{}", 0), ("[", 0), ("[]", 0)):
                _write(root / run_manifest.CONFIG_RELATIVE, text)
                self.assertEqual((rig_config.battle_extra(root), live_run.real_hands(root).battle_extra), (expected, expected), text)

    def test_the_command_checks_the_build_and_says_what_is_left(self) -> None:
        from bridgeforge.cli import main
        from bridgeforge.probe import cmd_probe_group

        report = {"workspace": "Ws", "test_id": "T-1", "stop": "TIME", "why": "46 of 45 minutes used", "attempts": [], "person": []}
        with resolved_temp_dir() as root, mock.patch.object(battle_retry, "retry", return_value=report) as run, mock.patch.object(cmd_probe_group, "_refuse_other_build") as build:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["probe-group", "followup", str(root), "T-1", "--rig", str(root), "--run", "--minutes", "45"])
            report |= {"stop": "SEEN", "person": [{"item": "class p.X", "why": "w"}]}
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["probe-group", "followup", str(root), "T-1", "--rig", str(root), "--run"]), 40)  # seen, and still something for a person
                report |= {"stop": "CRASH"}
                self.assertEqual(main(["probe-group", "followup", str(root), "T-1", "--rig", str(root), "--run"]), 1)
        self.assertEqual((code, build.called), (40, True))
        self.assertEqual(run.call_args_list[0].kwargs["minutes"], 45.0)
        self.assertIn("Ws after T-1: TIME: 46 of 45 minutes used", out.getvalue())


if __name__ == "__main__":
    unittest.main()

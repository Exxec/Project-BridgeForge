"""Review 106.3, root files, third batch (2026-12-31): duels and battles, scenarios, the dossier, spam counts, parking, fits."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import duel_run, owner_inbox, scenarios
from bridgeforge import variant_battles as vb
from bridgeforge.cli import main
from bridgeforge.dossier_render import _render_performance_line
from bridgeforge.dossier_sections import _performance_artifact
from bridgeforge.live import live_run
from bridgeforge.rig_guard import enabled_mods
from bridgeforge.spw_bridge import log_spam
from tests.support import link_dir, resolved_temp_dir, write_text as _write

# As BfBattlePlugin writes them: its SECOND line has no frame time.
BATTLE = ("BF-DUEL|battles|START|battles=2\nBF-DUEL|battles|SECOND|t=1.0 battle=0 alive=3/3\nBF-DUEL|battles|SECOND|t=2.0 battle=1 alive=1/3\n"
          "BF-DUEL|battles|END|battles=2 planned=2\n")


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class DuelTests(unittest.TestCase):
    def _rig(self, base: Path, linked: bool = True) -> Path:
        core = base / "core"
        core.mkdir()
        rig = base / "rig"
        _write(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": ["mine"]}))
        if linked:
            link_dir(core, rig / "starsector-core")
        else:
            (rig / "starsector-core").mkdir()
        return rig

    @contextlib.contextmanager
    def _machine(self, paused: str | None = None, java: tuple = ()):
        with mock.patch("bridgeforge.live.pause.refusal", return_value=paused), mock.patch("bridgeforge.boot_test._running_java_under", return_value=list(java)):
            yield

    def test_a_run_of_the_battle_mod_is_summarised(self) -> None:
        with resolved_temp_dir() as base:
            log = _write(base / "x.log", BATTLE) or base / "x.log"

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                yield log, live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None), 14

            with mock.patch.object(live_run, "running_game", game), mock.patch.object(live_run, "wait_for", return_value=True), mock.patch.object(duel_run, "_play_duels", return_value=None):
                row = duel_run.run_duel(base, "T", mod=duel_run.DuelMod("m", ("battles",), lambda _rig: None))["summary"]["battles"]
        self.assertEqual((row["seconds_logged"], row["avg_ms_before"], row["worst_frame_ms"], row["final_frame_ms"], row["finished"]), (2, None, None, None, True))

    def test_a_paused_second_is_no_frame_time_and_the_last_part_second_counts(self) -> None:
        text = ("BF-DUEL|a|SECOND|t=1.0 frames=60 avgMs=16.0 maxMs=20.0\nBF-DUEL|a|SECOND|t=1.0 frames=0 avgMs=0.0 maxMs=0.0\n"
                "BF-DUEL|a|SECOND|t=2.0 frames=60 avgMs=16.0 maxMs=20.0\nBF-DUEL|a|END|t=2.4 frames=130 avgMs=17.0 worstMs=900.0\n")
        row = duel_run.summarise(duel_run.parse_duel_log(text))["a"]
        self.assertEqual((row["avg_ms_before"], row["worst_frame_ms"]), (16.0, 900.0))

    def test_nothing_is_written_when_the_run_would_be_refused(self) -> None:
        for name, linked, machine, why in (("a real install", False, {}, "not a junction"), ("paused", True, {"paused": "live testing is paused"}, "paused"), ("open", True, {"java": ({"pid": 1},)}, "already running")):
            with self.subTest(name), resolved_temp_dir() as base, self._machine(**machine):
                rig = self._rig(base, linked)
                with self.assertRaisesRegex(live_run.GameRefused, why):
                    duel_run.run_duel(rig, "T")
                self.assertEqual((enabled_mods(rig), (rig / "mods" / "bf-duel").exists()), (["mine"], False))

    def test_a_mod_list_that_cannot_be_read_is_refused_and_kept(self) -> None:
        with resolved_temp_dir() as base, self._machine():
            rig = self._rig(base)
            _write(rig / "mods" / "enabled_mods.json", "{ cut")
            for start in (lambda: duel_run.install_duel_mod(rig), lambda: duel_run.run_duel(rig, "T")):
                with self.assertRaisesRegex(live_run.GameRefused, "cannot read"):
                    start()
            self.assertEqual((rig / "mods" / "enabled_mods.json").read_text(encoding="utf-8"), "{ cut")

    def test_the_duel_mod_is_enabled_for_the_run_only(self) -> None:
        with resolved_temp_dir() as base, self._machine():
            rig, seen = self._rig(base), []

            @contextlib.contextmanager
            def game(*_args, **_kwargs):
                seen.append(enabled_mods(rig))
                raise live_run.GameRefused("launcher not found")
                yield

            with mock.patch.object(live_run, "running_game", game), self.assertRaises(live_run.GameRefused):
                duel_run.run_duel(rig, "T")
            self.assertEqual((seen, enabled_mods(rig)), ([["mine", "bf_duel"]], ["mine"]))

    def _wait(self, lines: dict[int, str], evidence: list[str]) -> tuple[bool, float, int]:
        """(ended, after how many seconds, captures) of a wait of at most an hour, with these lines logged at these seconds."""
        clock, captures = _Clock(), []
        with resolved_temp_dir() as base:
            log = base / "x.log"
            log.write_text("BF-DUEL|a|START|x\n", encoding="utf-8")

            def sleep(seconds: float) -> None:
                clock.sleep(seconds)
                if (line := lines.get(int(clock.now))):
                    with log.open("a", encoding="utf-8") as out:
                        out.write(line + "\n")

            hands = live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=sleep)
            with mock.patch("time.monotonic", clock.monotonic), mock.patch.object(duel_run, "stop_on_fatal"), \
                    mock.patch.object(duel_run, "capture_stall", lambda *_: captures.append(1) or list(evidence)):
                ended, _found = duel_run.wait_for_end(log, "a", 3600, hands, base, "T")
        return ended, clock.now, len(captures)

    def test_a_stall_without_evidence_is_given_up_as_one_with_it(self) -> None:
        for evidence in ([], ["a.png"]):
            with self.subTest(evidence):
                ended, after, captures = self._wait({}, evidence)
                self.assertEqual((ended, captures), (False, 1))
                self.assertLess(after, 60)

    def test_a_fight_that_goes_on_after_a_hitch_is_played_to_its_end(self) -> None:
        lines = {second: f"BF-DUEL|a|SECOND|t={second}.0" for second in range(25, 90)} | {90: "BF-DUEL|a|END|t=90"}
        self.assertEqual(self._wait(lines, ["a.png"])[:2], (True, 90))


class ScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)

    def _check(self, expect: dict, lines: list[str], **options) -> dict:
        _write(self.root / "s.json", json.dumps({"schema_version": 1, "expect": expect}))
        _write(self.root / "x.log", "\n".join(f"1 [T] INFO P - BF-PROBE|1.0|{line}" for line in lines))
        return scenarios.scenario_check("s", self.root / "x.log", directory=self.root, **options)

    def test_what_nobody_looked_at_is_not_a_pass(self) -> None:
        none = {"probe": [{"check": "x", "max_count": 0}]}
        save = {"save": [{"class": "Foo", "field": "a", "condition": 1}]}
        for expect, lines, status in ((none, [], "NOT_CHECKED"), (none, ["probe|INFO|combat|START"], "PASS"), (save, ["probe|INFO|combat|START"], "NOT_CHECKED"),
                                      ({}, ["probe|INFO|combat|START"], "NOT_CHECKED"), ({"probe": [{"check": "x"}], **save}, [], "FAIL")):
            with self.subTest(expect=expect, lines=lines):
                self.assertEqual(self._check(expect, lines)["status"], status)

    def test_the_command_says_so(self) -> None:
        log, out = self.root / "empty.log", io.StringIO()
        _write(log, "nothing\n")
        with mock.patch.object(scenarios, "SCENARIOS_DIR", self.root), contextlib.redirect_stdout(out):
            _write(self.root / "quiet.json", json.dumps({"schema_version": 1, "expect": {"probe": [{"check": "x", "max_count": 0}]}}))
            self.assertEqual(main(["scenario", "check", "quiet", str(log)]), 3)
        self.assertIn("the log holds no BF-PROBE line", out.getvalue())

    def test_a_save_is_asked_for_the_class_and_its_values(self) -> None:
        campaign = _write(self.root / "save" / "campaign.xml", '<Campaign><Foo z="1"><stage>3</stage><open>true</open></Foo><Foo z="2"><stage>5</stage><open>true</open></Foo></Campaign>') or self.root / "save"
        for name, field, condition, status in (("Foo", "stage", {"min": 3}, "PASS"), ("Foo", "stage", {"min": 4}, "FAIL"), ("Foo", "stage", {"max": 5}, "PASS"), ("Foo", "open", True, "PASS"),
                                               ("Foo", "stage", {"equals": 3}, "FAIL"), ("Foo", "gone", {"min": 0}, "FAIL"), ("Foo", "open", {"min": 0}, "FAIL"), ("Bar", "stage", 1, "FAIL")):
            with self.subTest(name=name, field=field, condition=condition):
                got = self._check({"save": [{"class": name, "field": field, "condition": condition}]}, ["probe|INFO|x|"], save_path=campaign)
                self.assertEqual(got["status"], status, got["save_assertions"])


class SmallerTests(unittest.TestCase):
    def test_a_line_with_two_prefixes_is_one_line_and_a_prefix_starts_a_word(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "x.log", "\n".join([*(f"{i} [T] INFO  data.scripts.loa.X  - tick" for i in range(6)), *(f"{i} [T] INFO  com.fs.Y  - reloading shader" for i in range(7))]))
            self.assertEqual(log_spam(root / "x.log", ["data.scripts.loa", "loa.X"])["total_spam_lines"], 6)
            self.assertEqual(log_spam(root / "x.log", ["loa"])["total_spam_lines"], 6)

    def test_the_dossier_does_not_say_zero_when_nothing_was_counted(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "p.json", json.dumps({"mods": [], "startup": {"total_ms": 1}}))
            _write(root / "x.log", "1 [T] INFO  a.B  - tick\n" * 9)
            self.assertIn("repeated lines not counted", _render_performance_line(_performance_artifact(root / "p.json", root / "x.log", [])))
            self.assertIn("9 spam line(s)", _render_performance_line(_performance_artifact(root / "p.json", root / "x.log", ["a.B"])))

    def test_a_mod_is_parked_under_its_folders_own_name(self) -> None:
        with resolved_temp_dir() as root:
            (root / "ops" / "UAF").mkdir(parents=True)
            self.assertEqual(owner_inbox._workspace_name(root / "ops", "uaf"), "UAF")
            self.assertEqual(owner_inbox._workspace_name(root / "ops", "UAF"), "UAF")
            with self.assertRaises(owner_inbox.InboxError):
                owner_inbox._workspace_name(root / "ops", "UA")

    def test_two_fits_under_one_id_are_told_apart(self) -> None:
        fits = [{"variant": {"variantId": name, "hullId": "h"}, "note": "n"} for name in ("a", "a", "a_2", "A")]
        named = vb._named_apart(fits)
        self.assertEqual([fit["variant"]["variantId"] for fit in named], ["a", "a_3", "a_2", "A_4"])
        self.assertEqual(named[1]["note"], "n (its own id is a)")
        self.assertEqual(fits[1]["variant"]["variantId"], "a")

    def test_a_report_that_names_no_file_of_its_mod_is_refused(self) -> None:
        with resolved_temp_dir() as root, self.assertRaisesRegex(vb.ScenarioError, "names no file of host"):
            vb._same_host({"mod_id": "host", "files": {}}, root)


if __name__ == "__main__":
    unittest.main()

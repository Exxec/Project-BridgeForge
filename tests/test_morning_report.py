"""ROADMAP-3 129.7: a night with a crash and an interrupted run, told without leaving anything out."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import morning_report
from bridgeforge.cli import main
from bridgeforge.live import idle_gate
from bridgeforge.live.run_queue import KNOWN_FILE, KNOWN_KEPT, LOCK_FOLDER, OWED_FILE, _remember, remembered_queues, run_queue
from bridgeforge.morning_report import build, render
from bridgeforge.targets import TargetError
from tests.support import resolved_temp_dir, room_on_disk, write_text as _write


def setUpModule() -> None:
    room_on_disk()


NOW = 1_700_000_000.0  # past, so a file a test writes without a date is newer
HOUR = 3600.0
HEALTHY = {"repos": [{"repo": "o/a", "state": "HEALTHY", "rows": []}], "roadmap": {"disagree": [], "needs_owner": []}, "verdict": "HEALTHY"}


class _Night:
    def __init__(self, root: Path) -> None:
        self.rig, self.queue, self.done, self.state = root / "rig", root / "ops", root / "Done", root / "state"
        for folder in (self.rig / "logs", self.queue / "_live", self.done, self.state / LOCK_FOLDER):
            folder.mkdir(parents=True)

    def file(self, path: Path, text: str, ago: float = 1.0) -> Path:
        _write(path, text)
        os.utime(path, (NOW - ago * HOUR, NOW - ago * HOUR))
        return path

    def run(self, name: str, *, ago: float = 1.0, expected: tuple[str, ...] = (), drift: tuple[str, ...] = (), log: str | None = "1 [main] INFO  x  - fine\n", ended: bool = True, dialog: str = "") -> None:
        logs = self.rig / "logs"
        self.file(logs / f"{name}.manifest.json", json.dumps({"expected_milestones": list(expected)}), ago)
        if log is not None:
            self.file(logs / f"{name}.stdout.log", log, ago)
        if ended:
            self.file(logs / f"{name}.completed.json", json.dumps({"drift": list(drift)}), ago)
        if dialog:
            self.file(logs / f"{name}.windows.txt", f"01:02:03 dialog: 'Starsector' text: '{dialog}'\n", ago)

    def record(self, name: str, **verdicts: str) -> None:
        members = [{"mod_id": mod, "verdict": verdict} for mod, verdict in verdicts.items()]
        self.file(self.queue / "_live" / f"{name}.json", json.dumps({"test_id": name, "members": members}))

    def report(self, *, playing: bool = False, at_work: bool = False, **options) -> dict:
        options.setdefault("health", lambda: HEALTHY)
        return build(self.rig, self.queue, self.done, self.state, NOW - 14 * HOUR, now=NOW, running=lambda: playing, at_work=lambda: at_work, **options)


def _ends(report: dict) -> dict[str, str]:
    return {row["run"]: row["end"] for row in report["runs"]}


class RunTests(unittest.TestCase):
    def test_a_crash_and_an_interrupted_run_are_both_named(self):
        person = {"foreign": 4, "first": "02:10:00 (cursor 1,1, other in front)", "last": "02:11:00"}
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("GOOD", ago=5)
            night.record("GOOD", somemod="PASS")
            night.run("CRASHED", ago=4, dialog="Fatal: Weapon spec [x] not found!")
            night.run("TOUCHED", ago=3)
            night.run("DIED", ago=2, ended=False)
            with mock.patch.object(morning_report, "judge_run", side_effect=lambda log: person if log.name.startswith("TOUCHED") else None):
                report = night.report()
        self.assertEqual(_ends(report), {"GOOD": "FINISHED", "CRASHED": "FATAL", "TOUCHED": "INTERRUPTED", "DIED": "CUT OFF"})
        self.assertEqual([line.split(":")[0] for line in report["look"]], ["CRASHED", "TOUCHED", "DIED"])
        page = render(report)
        self.assertIn("Weapon spec [x] not found", page)
        self.assertIn("GOOD: FINISHED; somemod PASS", page)
        self.assertLess(page.index("Needs a look"), page.index("Live runs"))

    def test_a_crash_that_also_cut_the_run_off_is_a_crash(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("BOTH", ended=False, dialog="Fatal: Weapon spec [x] not found!")
            self.assertEqual(_ends(night.report()), {"BOTH": "FATAL"})

    def test_a_finished_run_without_a_record_is_not_called_a_pass(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("DIAG-1")
            page = render(night.report())
        self.assertIn("DIAG-1: FINISHED; not recorded", page)
        self.assertNotIn("PASS", page)

    def test_a_recorded_failure_needs_a_look(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("GROUP")
            night.record("GROUP", good="PASS", bad="FAIL")
            self.assertEqual(night.report()["look"], ["GROUP: bad FAIL"])

    def test_an_older_run_is_left_out(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("OLD", ago=20, ended=False)
            self.assertEqual(night.report()["runs"], [])

    def test_a_run_that_is_playing_is_not_cut_off_but_its_leftover_is(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("NOW", ago=0.1, ended=False)
            night.file(night.rig / "logs" / "run_owner.json", json.dumps({"run_id": "NOW"}))
            self.assertEqual(_ends(night.report(playing=True)), {"NOW": "PLAYING"})
            self.assertEqual(_ends(night.report()), {"NOW": "CUT OFF"})
            night.run("NOW", ago=9, ended=False)  # another Java program is open, and the run wrote nothing for hours
            self.assertEqual(_ends(night.report(playing=True)), {"NOW": "CUT OFF"})
            night.run("NOW", ago=0.1, ended=False, dialog="Fatal: Weapon spec [x] not found!")
            self.assertEqual(_ends(night.report(playing=True)), {"NOW": "FATAL"})

    def test_a_stuck_run_has_an_end_file_and_is_still_not_finished(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("STUCK", expected=("main_menu", "combat"))
            night.run("CHANGED", drift=("somemod was enabled at launch and is not now",))
            night.run("ASKED", dialog="Do you want to go on?")
            report = night.report()
        self.assertEqual(set(_ends(report).values()), {"NOT WHOLE"})
        page = render(report)
        for said in ("STUCK: NOT WHOLE: not seen in its log: main_menu, combat", "somemod was enabled at launch", "Do you want to go on?"):
            self.assertIn(said, page)

    def test_a_run_played_again_is_judged_by_its_last_try(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("AGAIN", ago=20)
            night.file(night.rig / "logs" / "AGAIN.stdout.log", "1 [main] INFO  x  - fine\n", ago=1)
            self.assertEqual(_ends(night.report()), {"AGAIN": "CUT OFF"})

    def test_a_record_that_cannot_be_read_is_said(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.file(night.queue / "_live" / "G.json", '{"members": [')
            self.assertIn("the record G.json cannot be read", night.report()["look"][0])

    def test_what_cannot_be_read_is_said(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.run("NOLOG", log=None)
            night.run("BROKEN")
            night.file(night.rig / "logs" / "BROKEN.manifest.json", "{ cut")
            report = night.report()
            self.assertEqual(_ends(report), {"NOLOG": "UNREADABLE", "BROKEN": "UNREADABLE"})
            night.done.rmdir()
            self.assertIn("Done is not there", night.report()["look"][0])


class QueueTests(unittest.TestCase):
    def _queue(self, night: _Night, code: int = 0) -> Path:
        (night.rig / "mods").mkdir()
        plan, out = night.state / "plan.json", night.state / "result.json"
        _write(plan, json.dumps({"rig": str(night.rig), "runs": [{"id": "A", "command": ["a"]}]}))
        with mock.patch.object(idle_gate, "machine_dir", return_value=night.state):
            run_queue(plan, out, quiet=True, gate=lambda: idle_gate.READY, runner=lambda *_: code, running=lambda: False, state=night.state)
        return out

    def test_a_queue_is_remembered_and_its_failure_told(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            out = self._queue(night, 3)
            rows, look = (report := night.report())["queues"], report["look"]
        self.assertEqual([(row["queue"], row["runs"], row["state"]) for row in rows], [(str(out), ["A FAILED"], "finished")])
        self.assertEqual(rows[0]["look"], ["A: FAILED exit code 3"])
        self.assertEqual(look, ["result.json: A: FAILED exit code 3"])

    def test_a_passed_queue_is_quiet_and_one_named_by_hand_is_read_once(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            out = self._queue(night)
            report = night.report(named=[out])
        self.assertEqual((len(report["queues"]), report["look"]), (1, []))

    def test_a_queue_that_died_is_told_and_one_at_work_is_not(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            out = night.state / "died.json"
            partial = night.file(night.state / "died.partial.jsonl", '{"command": "x"}\n{"key": "A", "value": {"result": "PASSED", "step": "done"}}\n{"key": "B", "va')
            died = night.report(named=[out])
            _remember(night.state / LOCK_FOLDER, out)
            working = night.report(at_work=True)
            _remember(night.state / LOCK_FOLDER, night.state / "none.json")
            night.file(partial, "", ago=30)
            missing = night.report()
        self.assertEqual((died["queues"][0]["runs"], died["queues"][0]["state"]), (["A PASSED"], "cut off"))
        self.assertEqual(len(died["look"]), 1)
        self.assertEqual((working["queues"][0]["state"], working["look"]), ("at work", []))
        self.assertEqual(missing["look"], ["none.json: its result is gone"])

    def test_a_queue_that_goes_on_is_not_told_by_its_old_result(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            out = night.file(night.state / "q.json", json.dumps({"runs": [], "attention": [], "stopped": "live testing is paused", "not_played": ["A"]}), ago=1)
            partial = night.file(night.state / "q.partial.jsonl", '{"command": "x"}\n', ago=2)
            self.assertIn("q.json: the queue stopped: live testing is paused; not played: A", night.report(named=[out])["look"])
            _remember(night.state / LOCK_FOLDER, out)
            self.assertEqual(night.report(at_work=True)["queues"][0]["state"], "at work")
            os.utime(partial, (NOW, NOW))
            self.assertEqual(night.report(named=[out])["queues"][0]["state"], "cut off")

    def test_the_queue_at_work_is_the_one_started_last_not_the_one_written_last(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            for name, ago in (("ancient", 900), ("dead", 1), ("resumed", 30)):
                night.file(night.state / f"{name}.partial.jsonl", '{"command": "x"}\n', ago)
                _remember(night.state / LOCK_FOLDER, night.state / f"{name}.json")
            rows = night.report(at_work=True)["queues"]
        self.assertEqual([(Path(row["queue"]).stem, row["state"]) for row in rows], [("resumed", "at work"), ("dead", "cut off")])

    def test_an_archive_that_failed_after_a_pass_is_told_before_the_queue_ends(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            row = {"result": "PASSED", "step": "done", "detail": "exit code 0", "when_passed": "exit code 1"}
            night.file(night.state / "q.partial.jsonl", '{"command": "x"}\n' + json.dumps({"key": "A", "value": row}) + "\n")
            _remember(night.state / LOCK_FOLDER, night.state / "q.json")
            self.assertEqual(night.report(at_work=True)["look"], ["q.json: A: PASSED exit code 0; when_passed: exit code 1"])

    def test_a_list_of_queues_that_cannot_be_read_is_told(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.file(night.state / LOCK_FOLDER / KNOWN_FILE, "[ cut")
            self.assertIn("cannot be read", night.report()["look"][0])

    def test_a_rig_that_waits_to_be_put_back_is_told(self):
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.file(night.state / LOCK_FOLDER / OWED_FILE, "{}")
            self.assertIn("put back", night.report()["look"][0])
            self.assertEqual(night.report(at_work=True)["look"], [])

    def test_only_the_last_queues_are_remembered(self):
        with resolved_temp_dir() as root:
            for number in range(KNOWN_KEPT + 2):
                queue = root / f"{number}.json"
                _remember(root, queue)
            _remember(root, root / "5.json")
            known = remembered_queues(root)
            self.assertEqual((len(known), known[0], known[1]), (KNOWN_KEPT, root / "5.json", root / f"{KNOWN_KEPT + 1}.json"))
            _write(root / KNOWN_FILE, "{ cut")
            self.assertEqual(remembered_queues(root), [])


class PageTests(unittest.TestCase):
    def test_archives_and_the_projects(self):
        look = {"repos": [{"repo": "o/a", "state": "LOOK", "rows": []}, HEALTHY["repos"][0]], "verdict": "LOOK",
                "roadmap": {"disagree": ["1.1: #2 is merged"], "needs_owner": ["1.2: a yes"]}}
        with resolved_temp_dir() as root:
            night = _Night(root)
            night.file(night.done / "New" / "ARCHIVE_NOTE.md", "# New Mod 1.0: archive note\n\ntext")
            night.file(night.done / "Old" / "ARCHIVE_NOTE.md", "# Old Mod: archive note\n", ago=30)
            night.file(night.done / "_replaced-x" / "ARCHIVE_NOTE.md", "# Gone: archive note\n")
            report = night.report(health=lambda: look)
        self.assertEqual(report["archived"], ["New Mod 1.0"])
        self.assertEqual((report["look"], report["needs_owner"]), (["o/a: LOOK", "roadmap: 1.1: #2 is merged"], ["1.2: a yes"]))
        self.assertIn("1 of 2 healthy", render(report))

    def test_a_target_that_cannot_be_read_is_told_and_the_projects_are_still_asked(self):
        with mock.patch("bridgeforge.suite_health.current_target", side_effect=TargetError("cannot read target")), \
                mock.patch("bridgeforge.suite_health.health", return_value=HEALTHY) as asked, resolved_temp_dir() as root:
            report = _Night(root).report(health=lambda: morning_report._ask_github(root / "ROADMAP.md"))
        self.assertIsNone(asked.call_args.args[-1])
        self.assertEqual(report["look"], ["cannot read target"])

    def test_the_command_writes_the_page_and_says_whether_somebody_is_needed(self):
        with resolved_temp_dir() as root:
            night, page = _Night(root), root / "page.md"
            words = ["morning-report", "--offline", "--rig", str(night.rig), "--queue", str(night.queue), "--done", str(night.done), "--write", str(page)]
            with mock.patch.object(morning_report, "machine_dir", return_value=night.state), mock.patch.object(idle_gate, "machine_dir", return_value=night.state), \
                    mock.patch.object(morning_report, "_left_behind", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as said:
                quiet = main(words)
                _write(night.rig / "logs" / "X.manifest.json", "{}")
                loud = main(words)
            self.assertEqual((quiet, loud), (0, 1))
            self.assertIn("Not asked (--offline)", said.getvalue())
            self.assertIn("X: CUT OFF", page.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

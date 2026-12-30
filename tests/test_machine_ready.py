"""`machine-ready`: a long job starts only with room for it, and what earlier jobs left is named and never touched (ROADMAP-3 118.1)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge import machine_ready as mr
from bridgeforge import morning_report, test_guard
from bridgeforge.cli import main
from bridgeforge.live import idle_gate, pause
from bridgeforge.live.rig_config import LENT
from bridgeforge.live.run_queue import KNOWN_FILE, LOCK_FOLDER, OWED_FILE, run_queue
from bridgeforge.run_manifest import OWNER_FILE
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import link_dir, resolved_temp_dir, write_text as _write

NOW = 2_000_000_000.0


def _disk(free: float):
    return mock.patch.object(mr.shutil, "disk_usage", return_value=SimpleNamespace(free=free * 2**30))


class MachineReadyTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.machine = self.root / "machine"
        self.rig = self.root / "In operation" / "_rig-one"
        self.core = self.root / "game"
        self.core.mkdir()
        (self.rig / "mods").mkdir(parents=True)
        link_dir(self.core, self.rig / "starsector-core")

    def test_low_space_is_judged_at_the_fullest_place_also_for_a_folder_not_made_yet(self) -> None:
        with _disk(3):
            self.assertRegex(mr.low_space([self.root / "not" / "there"]) or "", r"only 3\.0 GB is free where .*there is")
            self.assertIsNone(mr.low_space([self.root], need=2))
        with _disk(50):
            self.assertIsNone(mr.low_space([self.root]))

    def test_a_queue_stops_on_a_full_disk_and_goes_on_when_there_is_room(self) -> None:
        plan, out, started = self.root / "plan.json", self.root / "out.json", []
        _write(plan, json.dumps({"rig": str(self.rig), "runs": [{"id": "A", "command": ["a"]}, {"id": "B", "command": ["b"]}]}))
        mine = self.root / "the owner's.txt"
        _write(mine, "kept")

        def play(command: list[str], *_more: object) -> int:
            started.append(command[0])
            return 0

        def queue() -> dict:
            return run_queue(plan, out, quiet=True, gate=lambda: idle_gate.READY, runner=play, running=lambda: False, sleep=lambda _s: None, state=self.machine)

        with _disk(3):
            result = queue()
        self.assertEqual((started, result["not_played"]), ([], ["A", "B"]))
        self.assertIn("3.0 GB", result["stopped"])
        with _disk(50):
            result = queue()
        self.assertEqual((started, result["stopped"]), (["a", "b"], None))
        self.assertTrue(mine.is_file())

    def test_the_suite_does_not_start_on_a_full_disk(self) -> None:
        said = io.StringIO()
        with _disk(3), contextlib.redirect_stderr(said), mock.patch.object(test_guard, "run_in_parts") as run:
            self.assertEqual(test_guard.main(["--jobs", "2"]), 2)
        run.assert_not_called()
        self.assertIn("3.0 GB", said.getvalue())

    def _queue_files(self) -> Path:
        out = self.machine / "night.json"
        _write(self.machine / LOCK_FOLDER / OWED_FILE, json.dumps({"queue": str(out), "run": "N3"}))
        _write(self.machine / LOCK_FOLDER / KNOWN_FILE, json.dumps([str(out)]))
        _write(out.with_name("night.partial.jsonl"), "")
        return out

    def test_what_a_dead_queue_left_is_named_and_a_living_one_left_nothing(self) -> None:
        self._queue_files()
        said = "\n".join(mr.left_jobs(self.machine, False, NOW))
        self.assertIn("not put back after N3", said)
        self.assertIn("a queue is not finished", said)
        self.assertEqual(mr.left_jobs(self.machine, True, NOW), [])
        self.assertEqual(mr.left_jobs(self.root / "none", False, NOW), [])

    def test_a_forgotten_hold(self) -> None:
        hold = self.machine / idle_gate.HOLD_NAME
        _write(hold, "")
        os.utime(hold, (NOW - 3600, NOW - 3600))
        self.assertEqual(mr.left_jobs(self.machine, True, NOW), [])
        os.utime(hold, (NOW - 5 * 3600, NOW - 5 * 3600))
        self.assertIn("held since 5 h", mr.left_jobs(self.machine, True, NOW)[0])

    def test_only_old_programs_in_our_folders_whose_starter_ended(self) -> None:
        import psutil

        kinds = {1: (13, None, self.root), 2: (13, "shell", self.root), 3: (1, None, self.root), 4: (13, None, Path("/elsewhere"))}
        listed = [{"name": f"java.exe ({number})", "places": [str(place / "x")]} for number, (_hours, _parent, place) in kinds.items()]

        def process(number: int) -> SimpleNamespace:
            hours, parent, _place = kinds[number]
            return SimpleNamespace(create_time=lambda: NOW - hours * 3600, parent=lambda: parent)

        with mock.patch("bridgeforge.worktrees.programs", return_value=listed), mock.patch.object(psutil, "Process", side_effect=process):
            found = mr.orphans([self.root], NOW)
        self.assertEqual(len(found), 1)
        self.assertIn("java.exe (1) has worked", found[0])

    def test_rigs_that_cannot_be_used(self) -> None:
        with mock.patch("bridgeforge.rig.rig_doctor.core_build", return_value="0.98.5a-RC10"):
            self.assertEqual(mr.rig_faults(self.rig, False), [])
            _write(self.rig / "logs" / OWNER_FILE, json.dumps({"run_id": "N3"}))
            _write(self.rig / "logs" / LENT, "{}")
            said = "\n".join(mr.rig_faults(self.rig, False))
            self.assertIn(f'run-manifest release "{self.rig}" N3', said)
            self.assertIn("follow-up battle's config", said)
            self.assertEqual(mr.rig_faults(self.rig, True), [])
            _write(self.rig / "logs" / OWNER_FILE, "{")
            self.assertIn("cannot be read", mr.rig_faults(self.rig, False)[0])
        self.assertIn("names no build", mr.rig_faults(self.rig, True)[0])
        self.core.rmdir()
        self.assertEqual(mr.rigs_in(self.root / "In operation"), [self.rig])
        self.assertIn("is gone", mr.rig_faults(self.rig, True)[0])

    def test_trees_with_unsaved_work_are_not_proposed(self) -> None:
        rows = [{"path": "a", "state": "REMOVABLE", "reasons": []}, {"path": "b", "state": "KEEP", "reasons": ["2 changed or new file(s)"]}, {"path": "c", "state": "KEEP", "reasons": ["could not be looked at: no"]}]
        with mock.patch("bridgeforge.worktrees.inventory", return_value={"trees": rows}):
            self.assertEqual(mr.stale_trees(self.root), (["1 worktree(s) can go (`bridgeforge worktrees`)"], ["c could not be looked at: no"]))

    def _look(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch("bridgeforge.suite_session.home_of", return_value=self.root), mock.patch.object(pause, "machine_dir", return_value=self.machine), mock.patch.object(idle_gate, "machine_dir", return_value=self.machine), \
                mock.patch.object(idle_gate, "game_running", return_value=False), mock.patch.object(mr, "orphans", return_value=[]), mock.patch.object(mr, "stale_trees", return_value=([], [])), \
                mock.patch("bridgeforge.rig.rig_doctor.core_build", return_value="0.98.5a-RC10"), _disk(50), contextlib.redirect_stdout(out):
            code = main(["machine-ready", *words])
        return code, out.getvalue()

    def test_the_command(self) -> None:
        self.assertEqual(self._look(), (0, "Nothing in the way of a long job was found.\n"))
        self._queue_files()
        code, text = self._look("--json")
        self.assertEqual((code, len(json.loads(text)["jobs"])), (1, 2))
        _write(self.machine / LOCK_FOLDER / KNOWN_FILE, "{")
        code, text = self._look("--no-worktrees")
        self.assertEqual(code, 2)
        self.assertIn("not known: the queues could not be looked at", text)

    def test_the_morning_page_names_it(self) -> None:
        for name in ("rig/logs", "queue/_live", "done"):
            (self.root / name).mkdir(parents=True)
        report = morning_report.build(self.root / "rig", self.root / "queue", self.root / "done", self.machine, 0, machine=lambda: ["disk: full"], running=lambda: False, at_work=lambda: False)
        self.assertEqual(report["look"], ["disk: full"])

    def test_the_worktrees_of_this_repository_can_be_judged(self) -> None:
        repo = self.root / "repo"
        repo.mkdir()
        made_there.git(repo, "init", "-q", "-b", "main")
        self.assertEqual(mr.stale_trees(repo), ([], []))


if __name__ == "__main__":
    unittest.main()

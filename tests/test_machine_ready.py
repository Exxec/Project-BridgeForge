"""`machine-ready`: a long job starts only with room for it, and what earlier jobs left is named and never touched (ROADMAP-3 118.1)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge import machine_ready as mr
from bridgeforge import live_queue, morning_report, test_guard
from bridgeforge.cli import main
from bridgeforge.live import idle_gate, pause
from bridgeforge.live.rig_config import LENT
from bridgeforge.live import run_queue as run_queue_module
from bridgeforge.live.run_queue import KNOWN_FILE, LOCK_FOLDER, OWED_FILE, run_queue
from bridgeforge.portfolio import output_lease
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
        with mock.patch.object(Path, "is_dir", return_value=False), self.assertRaisesRegex(OSError, "no drive"):
            mr.low_space([self.root])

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

    def test_a_disk_that_fills_during_a_run_holds_its_record_back_and_not_the_rig(self) -> None:
        plan, out, done, free = self.root / "plan.json", self.root / "out.json", [], [50.0]
        _write(plan, json.dumps({"rig": str(self.rig), "runs": [{"id": "A", "command": ["a"], "put_back": ["back"], "when_passed": ["record"]}, {"id": "B", "command": ["b"]}]}))

        def play(command: list[str], *_more: object) -> int:
            done.append(command[0])
            if command[0] == "a":
                free[0] = 1.0
            return 0

        def queue() -> dict:
            with mock.patch.object(mr, "free_gb", side_effect=lambda _place: free[0]):
                return run_queue(plan, out, record=True, quiet=True, gate=lambda: idle_gate.READY, runner=play, running=lambda: False, sleep=lambda _s: None, state=self.machine)

        for _ in range(2):  # asked again on the full disk, it neither records nor plays
            self.assertIn("1.0 GB", queue()["stopped"])
            self.assertEqual(done, ["a", "back"])
        free[0] = 50.0
        self.assertIsNone(queue()["stopped"])
        self.assertEqual(done, ["a", "back", "record", "b"])

    def test_a_group_queue_installs_nothing_on_a_full_disk(self) -> None:
        plan = self.root / "plan.json"
        _write(plan, json.dumps({"groups": [{"group": 1, "members": [{"workspace": "M"}]}]}))
        install = mock.Mock()
        with _disk(3), mock.patch.object(live_queue, "refusal", return_value=None):
            result = live_queue.live_queue(plan, self.root, self.rig, self.root / "out.json", quiet=True, play=mock.Mock(), install=install, judge=mock.Mock(), record=mock.Mock())
        install.assert_not_called()
        self.assertRegex(result["stopped"], r"3\.0 GB.*when there is room")

    def test_a_queue_that_starts_while_somebody_asks_for_one_is_not_refused(self) -> None:
        folder = self.root / "locks"
        folder.mkdir()
        lease = output_lease(folder)
        lease.__enter__()
        with mock.patch.object(run_queue_module.time, "sleep", side_effect=lambda _s: lease.__exit__(None, None, None)) as slept, run_queue_module._only_queue(folder):
            slept.assert_called_once()
        with output_lease(folder), mock.patch.object(run_queue_module.time, "sleep"), self.assertRaisesRegex(ValueError, "another run queue"), run_queue_module._only_queue(folder):
            self.fail("two queues at once")

    def test_the_suite_does_not_start_on_a_full_disk(self) -> None:
        for words in (["--jobs", "2"], []):
            said = io.StringIO()
            with self.subTest(words), _disk(3), contextlib.redirect_stderr(said), mock.patch.object(test_guard, "run_in_parts") as run, mock.patch.object(test_guard, "run_recorded_suite") as whole:
                self.assertEqual(test_guard.main(words), 2)
                run.assert_not_called()
                whole.assert_not_called()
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

        here = self.root
        #         name, hours, parent, folder
        kinds = {1: ("java", 13, None, here), 2: ("java", 13, 20, here), 3: ("java", 1, None, here), 4: ("java", 13, None, Path("/elsewhere")),
                 5: ("java", 13, 30, here), 6: ("java", 13, 40, here), 7: ("java", 13, "gone", here), 8: ("java", 13, "closed", here),
                 20: ("explorer", 99, None, here / ".."), 30: ("cmd", 13, 31, here / ".."), 31: ("bash", 13, None, here / ".."), 40: ("cmd", 13, 20, here / "..")}
        listed = [{"name": f"java.exe ({number})", "places": [str(kinds[number][3] / "x")]} for number in range(1, 9)]

        def process(number: int):
            name, hours, parent, _place = kinds[number]
            if parent in ("gone", "closed"):
                raise psutil.NoSuchProcess(number) if parent == "gone" else psutil.AccessDenied(number)
            return SimpleNamespace(create_time=lambda: NOW - hours * 3600, name=lambda: f"{name}.exe", parent=lambda: process(parent) if parent else None)

        with mock.patch("bridgeforge.worktrees.programs", return_value=listed), mock.patch.object(psutil, "Process", side_effect=process):
            found, unread = mr.orphans([here], NOW)
        self.assertEqual([text.partition(" has")[0] for text in found], ["java.exe (1)", "java.exe (5)"])
        self.assertEqual(unread, ["java.exe (8) could not be looked at: AccessDenied"])

    def _hold(self, minutes: float) -> None:
        since = datetime.fromtimestamp(NOW - minutes * 60, timezone.utc).isoformat(timespec="seconds")
        _write(self.rig / "logs" / OWNER_FILE, json.dumps({"run_id": "N3", "since": since}))

    def test_rigs_that_cannot_be_used(self) -> None:
        def faults(busy: bool = False) -> list[str]:
            return mr.rig_faults(self.rig, lambda: busy, NOW)

        with mock.patch("bridgeforge.rig.rig_doctor.core_build", return_value="0.98.5a-RC10"):
            self.assertEqual(faults(), [])
            self._hold(90)
            _write(self.rig / "logs" / LENT, "{}")
            said = "\n".join(faults())
            self.assertIn(f'run-manifest release "{self.rig}" N3', said)
            self.assertIn("follow-up battle's config", said)
            self.assertEqual(faults(busy=True), [])
            self._hold(5)  # a run that is just starting has no game yet
            said = "\n".join(faults())
            self.assertIn("5 minutes ago", said)
            self.assertNotIn("release", said)
            self._hold(60)  # an hour is too long for that
            self.assertIn("release", faults()[0])
            _write(self.rig / "logs" / OWNER_FILE, json.dumps({"run_id": "N3"}))
            self.assertIn("since when is not known", faults()[0])
            _write(self.rig / "logs" / OWNER_FILE, "{")
            self.assertIn("cannot be read", faults()[0])
        self.assertIn("names no build", faults(busy=True)[0])
        self.core.rmdir()
        self.assertEqual(mr.rigs_in(self.root / "In operation"), [self.rig])
        self.assertIn("is gone", faults(busy=True)[0])
        (self.root / "In operation/_rig-two/mods").mkdir(parents=True)  # no link to a game at all
        (self.root / "In operation/_rig-notes").mkdir()
        self.assertEqual([rig.name for rig in mr.rigs_in(self.root / "In operation")], ["_rig-one", "_rig-two"])

    def test_trees_with_unsaved_work_are_not_proposed(self) -> None:
        rows = [{"path": "a", "state": "REMOVABLE", "reasons": []}, {"path": "b", "state": "KEEP", "reasons": ["2 changed or new file(s)"]}, {"path": "c", "state": "KEEP", "reasons": ["could not be looked at: no"]}]
        with mock.patch("bridgeforge.worktrees.inventory", return_value={"trees": rows}):
            self.assertEqual(mr.stale_trees(self.root), (["1 worktree(s) can go (`bridgeforge worktrees`)"], ["c could not be looked at: no"]))

    def _look(self, *words: str, java: bool | None = False, queue: bool | None = None, home: Path | None = None) -> tuple[int, str]:
        out = io.StringIO()
        asked = mock.patch.object(idle_gate, "queue_at_work", return_value=queue) if queue is not None else contextlib.nullcontext()
        with mock.patch("bridgeforge.suite_session.home_of", return_value=home or self.root), mock.patch.object(pause, "machine_dir", return_value=self.machine), mock.patch.object(idle_gate, "machine_dir", return_value=self.machine), \
                asked, mock.patch.object(idle_gate, "java_seen", return_value=java), mock.patch.object(mr, "orphans", return_value=([], [])), mock.patch.object(mr, "stale_trees", return_value=([], [])), \
                mock.patch("bridgeforge.rig.rig_doctor.core_build", return_value="0.98.5a-RC10"), _disk(50), contextlib.redirect_stdout(out):
            code = main(["machine-ready", *words])
        return code, out.getvalue()

    def test_the_command(self) -> None:
        self.assertEqual(self._look(), (0, "Nothing in the way of a long job was found.\n"))
        self._queue_files()
        code, text = self._look("--json")
        self.assertEqual((code, len(json.loads(text)["jobs"])), (1, 2))
        for damaged in ("{", '["a", 5]'):
            _write(self.machine / LOCK_FOLDER / KNOWN_FILE, damaged)
            code, text = self._look("--no-worktrees")
            self.assertEqual(code, 2)
            self.assertIn("not known: the queues could not be looked at", text)

    def test_work_that_is_going_on_and_what_is_not_known_are_no_all_clear(self) -> None:
        self._hold(24 * 60)
        self.assertEqual(self._look(home=self.root / "fresh clone")[0], 0)
        self.enterContext(mock.patch.dict(os.environ, {"BRIDGEFORGE_DATA_ROOT": "x"}))
        for how, code, said in (({"queue": True}, 1, "now: a live queue is at work"), ({"java": True}, 1, "a rig that is held was not judged"), ({"java": None}, 2, "whether a game runs is not known"),
                                ({"home": self.root / "mistyped"}, 2, "the rigs could not be looked at")):
            with self.subTest(how):
                self.assertEqual(self._look(**how)[0], code)
                text = self._look(**how)[1]
                self.assertIn(said, text)
                self.assertNotIn("Nothing in the way", text)
                self.assertNotIn("release", text)

    def test_a_run_that_begins_while_the_machine_is_looked_at_keeps_its_rig(self) -> None:
        self._hold(24 * 60)
        with mock.patch.object(idle_gate, "queue_at_work", side_effect=[False, True]):
            self.assertNotIn("release", self._look()[1])

    def test_a_list_of_programs_that_cannot_be_read_is_not_known_and_counts_as_a_game(self) -> None:
        for answer, seen in ((SimpleNamespace(returncode=0, stdout='"java.exe","1"\n'), True), (SimpleNamespace(returncode=0, stdout='"a.exe","1"\n'), False), (SimpleNamespace(returncode=1, stdout=""), None), (OSError(), None)):
            with mock.patch.object(idle_gate.subprocess, "run", **({"side_effect": answer} if isinstance(answer, OSError) else {"return_value": answer})):
                self.assertEqual((idle_gate.java_seen(), idle_gate.game_running()), (seen, seen is not False))

    def test_a_system_without_that_list_is_asked_another_way(self) -> None:
        for name, seen in (("java", True), ("bash", False), (None, False)):
            with mock.patch.object(idle_gate.subprocess, "run", side_effect=FileNotFoundError), mock.patch("psutil.process_iter", return_value=[SimpleNamespace(info={"name": name})]):
                self.assertIs(idle_gate.java_seen(), seen)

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

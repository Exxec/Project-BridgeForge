"""`bridgeforge recovery-rehearsal`: parts of a snapshot come back, a queue that was cut off goes on, and what cannot be done is said (ROADMAP-3 118.2)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import psutil

from bridgeforge import recovery_rehearsal as rr
from bridgeforge.cli import main
from bridgeforge.snapshot_restore import RestoreRefused, restore_check
from bridgeforge.state_snapshot import claude_memory_dir, take_snapshot
from tests.support import resolved_temp_dir, room_on_disk, write_text as _write

GONE_ON = {"runs": [{"id": run, "result": "PASSED"} for run in rr.RUNS], "stopped": None, "not_played": []}


LATER = "29990101-000000"  # what these tests write is older than their snapshot
NOW = datetime(2999, 1, 2, 3)


def setUpModule() -> None:
    room_on_disk()


def gone_within(pid: int, seconds: float) -> bool:
    try:
        psutil.Process(pid).wait(seconds)
    except psutil.NoSuchProcess:
        return True
    except psutil.TimeoutExpired:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE  # ended; nobody has asked for its end yet
    return True


def _machine(base: Path) -> tuple[Path, Path]:
    """A data root with three archives and a working copy, and its snapshot."""
    root = base / "repo"
    for mod in ("Alpha", "Beta", "Gamma"):
        _write(root / "Done" / mod / mod / "mod_info.json", json.dumps({"id": mod.lower(), "name": mod, "version": "1.0"}))
        _write(root / "Done" / mod / mod / "data" / "a.csv", f"id\n{mod}\n")
        _write(root / "Done" / mod / "ARCHIVE_NOTE.md", mod)
    _write(root / "In operation" / "W1" / "working" / "mod_info.json", '{"id": "w1", "version": "1"}')
    _write(root / "bridgeforge-state" / "s.json", "{}")
    _write(claude_memory_dir(root, base / "home") / "MEMORY.md", "- a note")
    take_snapshot(root, base / "backup", base / "home", quiet=True, stamp=LATER)
    return root, base / "backup"


class RecoveryRehearsalTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.base = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)

    def snapshot(self, root: Path, snapshot: Path, to: str = "to", **more) -> dict:
        return rr.rehearse_snapshot(snapshot, self.base / to, root, now=NOW, quiet=True, **more)

    def again(self, root: Path, snapshot: Path, stamp: str = LATER) -> None:
        take_snapshot(root, snapshot, self.base / "home", quiet=True, stamp=stamp)

    def test_parts_of_the_snapshot_come_back_and_make_workspaces(self) -> None:
        root, snapshot = _machine(self.base)
        row = self.snapshot(root, snapshot, mods=2)
        said = " ".join(row["lines"])
        self.assertEqual((row["state"], row["missing"], row["newer"]), (rr.PASS, [], []), row)
        self.assertIn("claude-memory, Done/Alpha, Done/Beta, In operation/W1/working", said)
        self.assertIn("1 day(s) old", said)
        self.assertIn("all of its 12 files were looked for", said)
        self.assertIn("2 of 3 archives, 1 of 1 working copies", said)
        self.assertIn("WARNING: the snapshot is on the same drive", said)
        self.assertTrue((self.base / "to" / "In operation again" / "Alpha" / "working" / "data" / "a.csv").is_file())
        self.assertFalse((self.base / "to" / "Done" / "Gamma").exists())
        self.assertIn("claude-memory, Done/Gamma, In operation", " ".join(self.snapshot(root, snapshot, "next", mods=1)["lines"]))  # the one not tried yet
        self.assertEqual(rr.pick(["a", "b", "c"], 2, {"a": "2026-02-01", "b": "2026-01-01", "c": "2026-03-01"}), ["b", "a"])  # then the longest ago
        _write(root / rr.TRIED, '{"parts": []}')
        self.assertEqual(rr.read_tried(root), {})

    def test_a_plain_mod_folder_in_done_needs_no_workspace(self) -> None:
        root, snapshot = _machine(self.base)
        _write(root / "Done" / "Alpha" / "mod_info.json", "{}")
        self.again(root, snapshot)
        self.assertEqual(self.snapshot(root, snapshot, mods=1)["state"], rr.PASS)

    def test_what_the_snapshot_lacks_is_named_and_fails_when_it_is_older(self) -> None:
        root, snapshot = _machine(self.base)
        _write(root / "Done" / "Late" / "Late" / "mod_info.json", "{}")
        _write(root / "In operation" / "W2" / "working" / "mod_info.json", "{}")
        row = self.snapshot(root, snapshot)
        self.assertEqual((row["state"], row["missing"]), (rr.FAIL, ["Done/Late", "In operation/W2/working"]))
        self.assertIn("NOT IN THE SNAPSHOT though older than it: Done/Late, In operation/W2/working", row["lines"])
        record = snapshot / f"snapshot-{LATER}.json"
        old = json.loads(record.read_text(encoding="utf-8")) | {"stamp": "20200101-000000"}
        record.unlink()
        _write(snapshot / "snapshot-20200101-000000.json", json.dumps(old))
        row = self.snapshot(root, snapshot, "second")
        self.assertEqual((row["state"], row["missing"]), (rr.NOT_CHECKED, []))
        self.assertEqual(row["newer"], ["Done/Alpha", "Done/Beta", "Done/Gamma", "Done/Late", "In operation/W1/working", "In operation/W2/working"])

    def test_a_file_lost_from_any_archive_fails(self) -> None:
        root, snapshot = _machine(self.base)
        (snapshot / "current" / "Done" / "Gamma" / "Gamma" / "data" / "a.csv").unlink()  # not one of those restored
        row = self.snapshot(root, snapshot, mods=1)
        self.assertEqual(row["state"], rr.FAIL)
        self.assertEqual(row["lines"][0], "Done: the snapshot recorded 9 file(s) and current/ holds 8")
        self.assertEqual(rr.read_tried(root), {})  # what failed is not counted as tried
        shutil.rmtree(snapshot / "current" / "Done" / "Gamma")
        self.assertIn("Done/Gamma", self.snapshot(root, snapshot, "second", mods=1)["missing"])

    def test_a_snapshot_that_gives_back_too_little_fails(self) -> None:
        root, snapshot = _machine(self.base)
        (snapshot / "current" / "Done" / "Alpha" / "Alpha" / "mod_info.json").unlink()
        row = self.snapshot(root, snapshot, mods=1)
        self.assertEqual(row["state"], rr.FAIL)
        self.assertIn("Done/Alpha: no workspace can be made from it", " ".join(row["lines"]))
        self.assertEqual(self.snapshot(root, self.base / "none", "third")["state"], rr.FAIL)
        _write(snapshot / f"snapshot-{LATER}.json", json.dumps({"stamp": LATER, "source_labels": ["Done"], "gone": {"Done": None}}))
        self.assertIn("its list of deleted files is damaged", self.snapshot(root, snapshot, "fourth")["lines"][0])

    def test_a_workspace_with_other_bytes_than_its_archive_fails(self) -> None:
        root, snapshot = _machine(self.base)
        with mock.patch("bridgeforge.live.live_trust.shipped_hash", side_effect=["a", "b"]):
            row = self.snapshot(root, snapshot, mods=1)
        self.assertIn("Done/Alpha: the workspace made from it does not hold the archive's bytes", row["lines"])

    def test_a_deleted_archive_is_neither_restored_nor_missed_also_without_the_data(self) -> None:
        root, snapshot = _machine(self.base)
        (root / "Done" / "Alpha" / "ARCHIVE_NOTE.md").unlink()
        shutil.rmtree(root / "Done" / "Beta")
        self.again(root, snapshot, "29990102-000000")
        row = self.snapshot(root, snapshot)
        self.assertEqual(row["state"], rr.PASS, row)
        self.assertNotIn("Done/Beta", " ".join(row["lines"]))
        self.assertFalse((self.base / "to" / "Done" / "Alpha" / "ARCHIVE_NOTE.md").exists())  # the snapshot says it was deleted
        row = self.snapshot(self.base / "empty disk", snapshot, "second")
        self.assertEqual(row["state"], rr.NOT_CHECKED)
        self.assertIn("claude-memory, Done/Alpha, Done/Gamma, In operation/W1/working", " ".join(row["lines"]))
        self.assertIn("there is no Done/ here", " ".join(row["lines"]))

    def test_what_was_never_kept_is_not_checked(self) -> None:
        root, snapshot = _machine(self.base)
        record = snapshot / f"snapshot-{LATER}.json"
        held = json.loads(record.read_text(encoding="utf-8"))
        for change, said in (({"unlisted": ["Done/Gamma/shut"]}, "could not be opened when it was taken, so what is in them is not kept: Done/Gamma/shut"),
                             ({"source_labels": ["Done", "In operation/W1/working"], "files": {"Done": 9, "In operation/W1/working": 1}}, "holds no memory folder"),
                             ({"source_labels": ["Done", "claude-memory"], "files": {"Done": 9, "claude-memory": 1}}, "holds no working copy")):
            with self.subTest(said):
                _write(record, json.dumps({**held, **change}))
                row = self.snapshot(root, snapshot, said[:9].replace(" ", "") + str(len(said)), mods=1)
                self.assertIn(said, " ".join(row["lines"]))
                self.assertEqual(row["state"], rr.FAIL if "working copy" in said else rr.NOT_CHECKED)  # W1 is here, and older

    def test_an_empty_working_copy_is_named_and_stops_nothing(self) -> None:
        root, snapshot = _machine(self.base)
        (root / "In operation" / "A0" / "working").mkdir(parents=True)
        self.again(root, snapshot, "29990102-000000")
        row = self.snapshot(root, snapshot)
        self.assertEqual(row["state"], rr.PASS, row)
        self.assertIn("empty in the snapshot, nothing to restore: In operation/A0/working", row["lines"])

    def test_only_what_the_snapshot_holds_can_be_asked_for(self) -> None:
        root, snapshot = _machine(self.base)
        for part in ("Doneless", "Other/Alpha", "Done/../bridgeforge-state"):
            with self.subTest(part), self.assertRaisesRegex(RestoreRefused, "the snapshot holds no"):
                restore_check(snapshot, self.base / "x", source_root=root, quiet=True, parts=[part])
        self.assertEqual(restore_check(snapshot, self.base / "x", source_root=root, quiet=True, parts=["Done/Alpha"])["verdict"], "RESTORED_PART")
        record = snapshot / f"snapshot-{LATER}.json"
        held = json.loads(record.read_text(encoding="utf-8"))
        for number, (folder, verdict) in enumerate((("Done/Alpha", "RESTORED_INCOMPLETE"), ("Done/.", "RESTORED_INCOMPLETE"), ("Done/Alpha/x", "RESTORED_INCOMPLETE"), ("Done/Alphabet", "RESTORED_PART"))):
            with self.subTest(folder):
                _write(record, json.dumps({**held, "unlisted": [folder]}))
                self.assertEqual(restore_check(snapshot, self.base / f"y{number}", source_root=root, quiet=True, parts=["Done/Alpha"])["verdict"], verdict)

    def test_a_queue_that_was_killed_goes_on_and_repeats_nothing(self) -> None:
        row = rr.rehearse_queue(self.base / "queue")
        self.assertEqual(row["state"], rr.PASS, row)
        self.assertEqual((self.base / "queue" / "started.txt").read_text(encoding="utf-8").split(), rr.EXPECTED)

    def test_what_a_killed_queue_started_ends_with_it(self) -> None:
        started = self.base / "pids.txt"
        run = "import os, sys, time; open(sys.argv[1], 'a').write(f'{os.getpid()} '); time.sleep(120)"
        queue = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {run!r}, sys.argv[1]], start_new_session=True).wait()"
        self.assertFalse(rr._play([sys.executable, "-c", queue, str(started)], dict(os.environ), self.base / "q.log", 60, until=lambda: started.is_file() and started.read_text().endswith(" ")))
        pid = int(started.read_text())
        self.assertTrue(gone_within(pid, 10))

    def test_a_queue_that_does_not_go_on_right_fails(self) -> None:
        self.assertEqual(rr.judge_queue(["FIRST", "CUT"], rr.EXPECTED, GONE_ON), [])
        cases = {"played twice": (["FIRST", "CUT"], ["FIRST", "CUT", "FIRST", "BACK", "CUT", "BACK", "LAST"], GONE_ON), "cut off at another place": ([], rr.EXPECTED, GONE_ON),
                 "no record of LAST": (["FIRST", "CUT"], rr.EXPECTED, {**GONE_ON, "runs": GONE_ON["runs"][:2]}), "CUT ended FAILED": (["FIRST", "CUT"], rr.EXPECTED, {**GONE_ON, "runs": [{"id": "CUT", "result": "FAILED"}]}),
                 "did not come to its end": (["FIRST", "CUT"], rr.EXPECTED, {**GONE_ON, "stopped": "a pause"})}
        for said, case in cases.items():
            with self.subTest(said):
                self.assertIn("started: FIRST CUT FIRST" if said == "played twice" else said, " ".join(rr.judge_queue(*case)))

    def test_a_queue_that_hangs_or_dies_fails(self) -> None:
        for name, body, said in (("hangs", "import time; time.sleep(60)", "did not end in 2 s"), ("dies", "raise SystemExit(1)", "left no result")):
            with self.subTest(name), mock.patch.object(rr, "_QUEUE", body):
                row = rr.rehearse_queue(self.base / name, patience=1)
                self.assertEqual(row["state"], rr.FAIL)
                self.assertIn(said, row["lines"][0])

    def drift(self, code: int, said: str, measured: object = "2026-12-01", today: date = date(2026, 12, 30)) -> dict:
        _write(self.base / "co" / "uv.lock", "")
        for name in rr.LISTS:
            _write(self.base / "co" / "tests" / name, json.dumps({"measured_on": measured if name == "slow_tests.json" else "2026-12-29"}))
        with mock.patch.object(rr.subprocess, "run", return_value=mock.Mock(returncode=code, stdout="", stderr=said)):
            return rr.rehearse_drift(self.base / "co", today)

    def test_drift_is_told_and_what_cannot_be_asked_is_not_checked(self) -> None:
        row = self.drift(0, "Resolved 20 packages\nUpdate lxml v1 -> v2\nAdd x v1\n")
        self.assertEqual((row["state"], row["lines"]), (rr.PASS, ["2 locked dependencies have moved on: Update lxml v1 -> v2; Add x v1", *(f"tests/{name} was measured {29 if name.startswith('slow') else 1} day(s) ago" for name in rr.LISTS)]))
        self.assertIn("90 day(s) ago: time for a timed run", " ".join(self.drift(0, "", today=date(2027, 3, 1))["lines"]))
        self.assertEqual(self.drift(2, "Using CPython 3.15 at: x\nerror: no network")["lines"][0], "the dependencies could not be looked at: error: no network")
        for row in (self.drift(2, "error: no network"), self.drift(0, "", measured=None)):
            self.assertEqual(row["state"], rr.NOT_CHECKED)
        with mock.patch.object(rr.subprocess, "run", side_effect=FileNotFoundError("uv")):
            self.assertEqual(rr.rehearse_drift(self.base / "co", date(2026, 12, 30))["state"], rr.NOT_CHECKED)
        self.assertEqual(rr.rehearse_drift(self.base, date(2026, 12, 30))["state"], rr.NOT_CHECKED)

    def run_it(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["recovery-rehearsal", *words])
        return code, out.getvalue()

    def test_the_command_says_all_parts_and_leaves_nothing_behind(self) -> None:
        root, snapshot = _machine(self.base)
        work = self.base / "work"
        work.mkdir()
        with mock.patch.object(rr, "data_root", return_value=root), mock.patch.object(rr, "checkout_root", return_value=self.base), mock.patch.object(rr, "busy", return_value=None) as busy:
            code, said = self.run_it("--work", str(work), "--write", str(self.base / "r.json"))
            self.assertEqual(code, 3)  # no snapshot is named here, no checkout either
            self.assertIn("no snapshot is kept on this machine", said)
            _write(root / rr.CONFIG_RELATIVE, json.dumps({"to": str(snapshot)}))
            with mock.patch.object(rr, "rehearse_drift", return_value=rr._part("drift", rr.PASS, 0, ["fine"])):
                code, said = self.run_it("--work", str(work), "--mods", "1")
                self.assertEqual(code, 0, said)
                self.assertIn("snapshot: PASS", said)
                self.assertIn("licence key: the owner types it", said)
                with mock.patch.object(rr, "low_space", return_value="only 1 GB is free"):
                    code, said = self.run_it("--work", str(work))
                    self.assertEqual((code, said.count("NOT CHECKED (0 s)\n  only 1 GB is free")), (3, 2))
                with mock.patch.object(rr, "safe_rmtree", side_effect=PermissionError("held")):
                    code, said = self.run_it("--work", str(work), "--mods", "1")
                    self.assertEqual(code, 3)
                    self.assertIn("could not be taken away, delete it by hand: held", said)
                shutil.rmtree(work)
                work.mkdir()
                (snapshot / "current" / "Done" / "Alpha" / "Alpha" / "mod_info.json").write_text("x", encoding="utf-8")
                self.assertEqual(self.run_it("--work", str(work), "--snapshot", str(self.base), "--quiet", "--json")[0], 1)
            self.assertEqual(self.run_it("--mods", "0")[0], 2)
            _write(root / rr.CONFIG_RELATIVE, "{")
            code, said = self.run_it("--work", str(work))
            self.assertEqual(code, 2)
            self.assertIn("does not say where the snapshots are", said)
            busy.return_value = "a game is running"
            self.assertEqual(self.run_it()[0], 3)
            busy.return_value = None
            self.assertEqual(self.run_it("--work", str(self.base / "absent"))[0], 2)
        self.assertEqual(list(work.iterdir()), [])
        self.assertEqual([row["state"] for row in json.loads((self.base / "r.json").read_text(encoding="utf-8"))["parts"]], [rr.NOT_CHECKED, rr.PASS, rr.NOT_CHECKED])

    def test_a_restored_read_only_file_does_not_keep_the_folder(self) -> None:
        file = self.base / "work" / "bf-recovery-x" / "a" / "locked.txt"
        _write(file, "x")
        file.chmod(stat.S_IREAD)
        self.assertIsNone(rr._take_away(self.base / "work" / "bf-recovery-x"))
        self.assertEqual(list((self.base / "work").iterdir()), [])

    def test_nothing_starts_beside_a_game_or_a_live_queue(self) -> None:
        for game, queue, said in ((True, False, "a game is running"), (False, True, "a live run queue is at work"), (False, False, None)):
            with mock.patch("bridgeforge.live.idle_gate.game_running", return_value=game), mock.patch("bridgeforge.live.idle_gate.queue_at_work", return_value=queue):
                self.assertEqual(rr.busy(), said)


if __name__ == "__main__":
    unittest.main()

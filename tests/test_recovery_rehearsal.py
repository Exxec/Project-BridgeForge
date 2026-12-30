"""`bridgeforge recovery-rehearsal`: parts of a snapshot come back, a queue that was cut off goes on, and what cannot be done is said (ROADMAP-3 118.2)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from bridgeforge import recovery_rehearsal as rr
from bridgeforge.cli import main
from bridgeforge.snapshot_restore import RestoreRefused, restore_check
from bridgeforge.state_snapshot import claude_memory_dir, take_snapshot
from tests.support import resolved_temp_dir, room_on_disk, write_text as _write

GONE_ON = {"runs": [{"id": run, "result": "PASSED"} for run in rr.RUNS], "stopped": None, "not_played": []}


def setUpModule() -> None:
    room_on_disk()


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
    take_snapshot(root, base / "backup", base / "home", quiet=True, stamp="s1")
    return root, base / "backup"


class RecoveryRehearsalTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.base = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)

    def snapshot(self, root: Path, snapshot: Path, to: str = "to", **more) -> dict:
        return rr.rehearse_snapshot(snapshot, self.base / to, root, month=more.pop("month", 0), quiet=True, **more)

    def test_parts_of_the_snapshot_come_back_and_make_workspaces(self) -> None:
        root, snapshot = _machine(self.base)
        row = self.snapshot(root, snapshot, mods=2)
        self.assertEqual((row["state"], row["missing_archives"]), (rr.PASS, []), row)
        self.assertIn("Done/Alpha, Done/Beta, In operation/W1/working", row["lines"][0])
        self.assertIn("claude-memory", row["lines"][0])
        self.assertTrue((self.base / "to" / "In operation again" / "Alpha" / "working" / "data" / "a.csv").is_file())
        self.assertFalse((self.base / "to" / "Done" / "Gamma").exists())
        self.assertIn("Done/Gamma, Done/Alpha", self.snapshot(root, snapshot, "next", mods=2, month=1)["lines"][0])
        self.assertIn("all 12 files would take", row["lines"][1])

    def test_a_plain_mod_folder_in_done_needs_no_workspace(self) -> None:
        root, snapshot = _machine(self.base)
        _write(snapshot / "current" / "Done" / "Alpha" / "mod_info.json", "{}")
        self.assertEqual(self.snapshot(root, snapshot, mods=1)["state"], rr.PASS)

    def test_an_archive_the_snapshot_lacks_is_named(self) -> None:
        root, snapshot = _machine(self.base)
        _write(root / "Done" / "Late" / "Late" / "mod_info.json", "{}")
        row = self.snapshot(root, snapshot)
        self.assertEqual((row["state"], row["missing_archives"]), (rr.PASS, ["Late"]))
        self.assertIn("NOT IN THE SNAPSHOT, so lost with this disk: Late", " ".join(row["lines"]))

    def test_a_snapshot_that_gives_back_too_little_fails(self) -> None:
        root, snapshot = _machine(self.base)
        (snapshot / "current" / "Done" / "Alpha" / "Alpha" / "mod_info.json").unlink()
        row = self.snapshot(root, snapshot, mods=1)
        self.assertEqual(row["state"], rr.FAIL)
        self.assertIn("Done/Alpha: no workspace can be made from it", " ".join(row["lines"]))
        (snapshot / "current" / "In operation" / "W1" / "working" / "mod_info.json").unlink()
        self.assertIn("recorded 1 file(s) and current/ holds 0", " ".join(self.snapshot(root, snapshot, "again", mods=1, month=1)["lines"]))
        self.assertEqual(self.snapshot(root, self.base / "none", "third")["state"], rr.FAIL)

    def test_a_workspace_with_other_bytes_than_its_archive_fails(self) -> None:
        root, snapshot = _machine(self.base)
        with mock.patch("bridgeforge.live.live_trust.shipped_hash", side_effect=["a", "b"]):
            row = self.snapshot(root, snapshot, mods=1)
        self.assertIn("Done/Alpha: the workspace made from it does not hold the archive's bytes", row["lines"])

    def test_a_deleted_archive_is_neither_restored_nor_missed(self) -> None:
        root, snapshot = _machine(self.base)
        (root / "Done" / "Alpha" / "ARCHIVE_NOTE.md").unlink()
        for file in sorted((root / "Done" / "Beta").rglob("*"), reverse=True):
            file.unlink() if file.is_file() else file.rmdir()
        (root / "Done" / "Beta").rmdir()
        take_snapshot(root, snapshot, self.base / "home", quiet=True, stamp="s2")
        row = self.snapshot(root, snapshot, mods=3)
        self.assertEqual(row["state"], rr.PASS, row)
        self.assertNotIn("Done/Beta", row["lines"][0])
        self.assertFalse((self.base / "to" / "Done" / "Alpha" / "ARCHIVE_NOTE.md").exists())  # the snapshot says it was deleted

    def test_only_what_the_snapshot_holds_can_be_asked_for(self) -> None:
        root, snapshot = _machine(self.base)
        for part in ("Doneless", "Other/Alpha", "Done/../bridgeforge-state"):
            with self.subTest(part), self.assertRaisesRegex(RestoreRefused, "the snapshot holds no"):
                restore_check(snapshot, self.base / "x", source_root=root, quiet=True, parts=[part])
        self.assertEqual(restore_check(snapshot, self.base / "x", source_root=root, quiet=True, parts=["Done/Alpha"])["verdict"], "RESTORED_PART")

    def test_a_queue_that_was_killed_goes_on_and_repeats_nothing(self) -> None:
        row = rr.rehearse_queue(self.base / "queue")
        self.assertEqual(row["state"], rr.PASS, row)
        self.assertEqual((self.base / "queue" / "started.txt").read_text(encoding="utf-8").split(), rr.EXPECTED)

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
        _write(self.base / "co" / "tests" / "doc_tests.json", json.dumps({"measured_on": measured}))
        with mock.patch.object(rr.subprocess, "run", return_value=mock.Mock(returncode=code, stdout="", stderr=said)):
            return rr.rehearse_drift(self.base / "co", today)

    def test_drift_is_told_and_what_cannot_be_asked_is_not_checked(self) -> None:
        row = self.drift(0, "Resolved 20 packages\nUpdate lxml v1 -> v2\nAdd x v1\n")
        self.assertEqual((row["state"], row["lines"]), (rr.PASS, ["2 locked dependencies have moved on: Update lxml v1 -> v2; Add x v1", "the tests that read documents were last looked for 29 day(s) ago"]))
        self.assertIn("run `python tests/run_doc_readers.py --write`", self.drift(0, "", today=date(2027, 3, 1))["lines"][1])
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
        with mock.patch.object(rr, "data_root", return_value=root), mock.patch.object(rr, "checkout_root", return_value=self.base):
            code, said = self.run_it("--work", str(work), "--write", str(self.base / "r.json"))
            self.assertEqual(code, 3)  # no snapshot is named here, no checkout either
            self.assertIn("no snapshot is kept on this machine", said)
            _write(root / rr.CONFIG_RELATIVE, json.dumps({"to": str(snapshot)}))
            with mock.patch.object(rr, "rehearse_drift", return_value=rr._part("drift", rr.PASS, 0, ["fine"])):
                code, said = self.run_it("--work", str(work), "--mods", "1")
                self.assertEqual(code, 0, said)
                self.assertIn("snapshot: PASS", said)
                self.assertIn("licence key: the owner types it", said)
                (snapshot / "current" / "Done" / "Alpha" / "Alpha" / "mod_info.json").write_text("x", encoding="utf-8")
                self.assertEqual(self.run_it("--work", str(work), "--snapshot", str(self.base), "--quiet", "--json")[0], 1)
            self.assertEqual(self.run_it("--mods", "0")[0], 2)
            self.assertEqual(self.run_it("--work", str(self.base / "absent"))[0], 2)
        self.assertEqual(list(work.iterdir()), [])
        self.assertEqual([row["state"] for row in json.loads((self.base / "r.json").read_text(encoding="utf-8"))["parts"]], [rr.NOT_CHECKED, rr.PASS, rr.NOT_CHECKED])


if __name__ == "__main__":
    unittest.main()

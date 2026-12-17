"""carry-records: a workspace's records carried to a newer workspace of the same mod (ROADMAP-3 item 98.23 d).

A re-intaked upstream version, and `restore-from-done --for-retarget`, built a new workspace without the old one's probe
acceptances, baseline and the records the shipped-copy audit reads; on 2026-11-27 they were carried by a one-off script, each
from the stale record and only for byte-identical files.
"""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge.baseline_audit import audit_workspace
from bridgeforge.carry_records import CARRIED_RECORDS, carry_records
from bridgeforge.live.live_trust import _recorded_changes
from bridgeforge.workspace_tools import restore_from_done
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

DAY = "2026-12-17"


def _mod(working: Path, version: str = "1.0", b_text: str = "B") -> None:
    _write(working / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": version}))
    _write(working / "data" / "a.csv", "A\n")
    _write(working / "data" / "b.csv", b_text + "\n")
    _write(working / "jars" / "j.jar", "jar bytes")


def _records(ws: Path) -> None:
    """Every record kind the carry knows, one about data/a.csv and one about data/b.csv each."""
    working = ws / "working"
    _write(working / "reports" / "probe_accepted.json", json.dumps({"accepted": [
        {"check": "faction-fleet-gen", "subject": "x", "reason": "the owner's ruling on x", "files": ["data/a.csv"]},
        {"check": "faction-fleet-gen", "subject": "y", "reason": "the owner's ruling on y", "files": ["data/b.csv"]},
        {"check": "campaign-layout", "subject": "mod-systems", "reason": "about the whole mod"}]}))
    _write(working / "reports" / "baseline.json", json.dumps({
        "findings": ["id-a|data/a.csv|ev", "id-b|data/b.csv|ev"], "reasons": {"id-a|data/a.csv|ev": "accepted as authored"},
        "stamp": {"version": "1.0", "date": "2026-11-01"}}))
    _write(working / "data" / "a.csv.pre-bf-fix-fa.bak", "A before\n")
    _write(working / "data" / "b.csv.pre-bf-fix-fb.bak", "B before\n")
    _write(ws / "scratch" / "jar-patch-2026-11-01" / "PATCH-j.json", json.dumps({"jar": "jars/j.jar"}))
    _write(ws / "scratch" / "jar-patch-2026-11-01" / "j.jar.before", "old jar")
    _write(ws / "scratch" / "work-files" / "notes.txt", "author notes")
    _write(ws / "reports" / "escalations" / "ledger.jsonl", "\n".join(json.dumps(line) for line in [
        {"at": "2026-11-01T00:00:00Z", "packet": None, "finding": "fa", "files": ["data/a.csv"], "outcome": "APPLIED"},
        {"at": "2026-11-01T00:00:00Z", "packet": None, "finding": "fb", "files": ["data/b.csv"], "outcome": "APPLIED"}]) + "\n")
    _write(ws / "reports" / "revive" / "REVIVE.json", json.dumps({"status": "READY", "applied": [
        {"finding": "fa", "files": ["data/a.csv"]}, {"finding": "fb", "files": ["data/b.csv"]}]}))
    _write(ws / "reports" / "SHIPPED_CHANGES.json", json.dumps({"schema_version": 1, "files": {
        "data/a.csv": {"reason": "explained a", "date": "2026-11-01"}, "data/b.csv": {"reason": "explained b", "date": "2026-11-01"}}}))


def _pair(root: Path, *, new_version: str = "1.0") -> tuple[Path, Path]:
    old, new = root / "q" / "_stale-2026-12-17" / "Mod", root / "q" / "Mod"
    _mod(old / "working")
    _records(old)
    _mod(new / "working", version=new_version, b_text="B changed")
    return old, new


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class CarryRecordsTests(unittest.TestCase):
    def test_records_about_byte_identical_files_are_carried_with_a_dated_note(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            result = carry_records(old, new, apply=True, day=DAY)
            accepted = _json(new / "working" / "reports" / "probe_accepted.json")["accepted"]
            baseline = _json(new / "working" / "reports" / "baseline.json")
            shipped = _json(new / "reports" / "SHIPPED_CHANGES.json")
            carried = _json(new / "reports" / CARRIED_RECORDS)
            recorded = _recorded_changes(new)
            copied = [(new / rel).is_file() for rel in ("working/data/a.csv.pre-bf-fix-fa.bak", "scratch/jar-patch-2026-11-01/PATCH-j.json",
                                                         "scratch/jar-patch-2026-11-01/j.jar.before", "scratch/work-files/notes.txt")]
        self.assertTrue(all(copied))
        self.assertEqual([(e["subject"], e["reason"]) for e in accepted], [("x", "the owner's ruling on x")])  # ruling text kept
        self.assertEqual(accepted[0]["carried_from"], {"workspace": "_stale-2026-12-17/Mod", "date": DAY,
                                                       "why": "every file it names is byte-identical (sha256) in both working copies"})
        self.assertEqual(baseline["findings"], ["id-a|data/a.csv|ev"])
        self.assertEqual(baseline["reasons"], {"id-a|data/a.csv|ev": "accepted as authored"})
        self.assertEqual(list(shipped["files"]), ["data/a.csv"])
        self.assertEqual(shipped["files"]["data/a.csv"]["reason"], "explained a")
        self.assertEqual([e["finding"] for e in carried["revive_applied"]], ["fa"])
        self.assertEqual([e["finding"] for e in carried["ledger_applied"]], ["fa"])
        self.assertEqual(recorded["data/a.csv"], "explained: explained a")
        self.assertEqual(recorded["jars/j.jar"], "patch-jar-class jar-patch-2026-11-01")
        self.assertEqual(len(result["carried"]), 8)  # one of each kind

    def test_the_audit_reads_carried_revive_and_ledger_entries(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            (old / "reports" / "SHIPPED_CHANGES.json").unlink()
            (old / "working" / "data" / "a.csv.pre-bf-fix-fa.bak").unlink()
            carry_records(old, new, apply=True, day=DAY)
            recorded = _recorded_changes(new)
        self.assertEqual(recorded["data/a.csv"], "revive fa (carried)")

    def test_a_record_about_a_changed_file_is_left_behind_and_named(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            result = carry_records(old, new, apply=True, day=DAY)
            backup_b = (new / "working" / "data" / "b.csv.pre-bf-fix-fb.bak").exists()
            accepted = _json(new / "working" / "reports" / "probe_accepted.json")["accepted"]
        left = {(row["kind"], row["subject"]): row["reason"] for row in result["left_behind"]}
        for key in [("probe-acceptance", "faction-fleet-gen|y"), ("probe-acceptance", "campaign-layout|mod-systems"),
                    ("baseline-key", "id-b|data/b.csv|ev"), ("backup", "data/b.csv.pre-bf-fix-fb.bak"), ("ledger", "fb"),
                    ("revive-applied", "fb"), ("shipped-change", "data/b.csv")]:
            self.assertIn(key, left)
            self.assertIn("data/b.csv", left[key])  # the changed file is named
        self.assertFalse(backup_b)
        self.assertNotIn("y", [e["subject"] for e in accepted])
        # an acceptance naming no files speaks about the whole shipped copy
        whole = [row for row in result["left_behind"] if row["subject"] == "campaign-layout|mod-systems"][0]
        self.assertEqual(whole["files"], "the whole shipped copy")

    def test_a_dry_run_writes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            before_new, before_old = _tree(new), _tree(old)
            result = carry_records(old, new, day=DAY)
            after_new, after_old = _tree(new), _tree(old)
        self.assertFalse(result["apply"])
        self.assertTrue(result["carried"])
        self.assertEqual(before_new, after_new)
        self.assertEqual(before_old, after_old)

    def test_apply_never_changes_the_old_workspace_and_a_second_run_finds_everything_present(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            before_old = _tree(old)
            carry_records(old, new, apply=True, day=DAY)
            after_old = _tree(old)
            again = carry_records(old, new, apply=True, day=DAY)
            accepted = _json(new / "working" / "reports" / "probe_accepted.json")["accepted"]
        self.assertEqual(before_old, after_old)
        self.assertEqual(again["carried"], [])
        self.assertEqual(again["present"], 8)
        self.assertEqual(len(accepted), 1)

    def test_a_record_naming_a_path_outside_the_workspace_is_left_behind(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            _write(old / "working" / "reports" / "probe_accepted.json", json.dumps({"accepted": [
                {"check": "c", "subject": "s", "reason": "r", "files": ["../../../outside.txt"]}]}))
            result = carry_records(old, new, day=DAY)
        rows = [row for row in result["left_behind"] if row["kind"] == "probe-acceptance"]
        self.assertIn("outside the workspace", rows[0]["reason"])

    def test_a_baseline_carried_across_a_version_change_stays_stale_until_accepted(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root, new_version="2.0")
            result = carry_records(old, new, apply=True, day=DAY)
            row = audit_workspace(new)
            baseline = _json(new / "working" / "reports" / "baseline.json")
        self.assertEqual(baseline["findings"], ["id-a|data/a.csv|ev"])
        self.assertEqual(baseline["stamp"]["version"], "1.0")  # never re-stamped: a version change expires it (ROADMAP 70)
        self.assertEqual(row["status"], "STALE_VERSION")
        self.assertIn("baseline-accept", result["baseline_note"])

    def test_a_baseline_is_not_merged_into_another_version_s_own_baseline(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root, new_version="2.0")
            _write(new / "working" / "reports" / "baseline.json", json.dumps({"findings": [], "stamp": {"version": "2.0", "date": DAY}}))
            result = carry_records(old, new, apply=True, day=DAY)
            baseline = _json(new / "working" / "reports" / "baseline.json")
        self.assertEqual(baseline["findings"], [])
        left = [row for row in result["left_behind"] if row["kind"] == "baseline-key" and row["subject"].startswith("id-a")]
        self.assertIn("1.0 -> 2.0", left[0]["reason"])

    def test_the_command_is_a_dry_run_unless_apply(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            old, new = _pair(root)
            before = _tree(new)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["carry-records", str(old), str(new)])
            unchanged = _tree(new) == before
            with contextlib.redirect_stdout(io.StringIO()) as applied:
                main(["carry-records", str(old), str(new), "--apply"])
            written = (new / "working" / "reports" / "probe_accepted.json").is_file()
        self.assertEqual(code, 0)
        self.assertTrue(unchanged)
        self.assertIn("dry run", out.getvalue())
        self.assertIn("leave  probe-acceptance faction-fleet-gen|y", out.getvalue())
        self.assertTrue(written)
        self.assertIn("carried", applied.getvalue())


class RestoreCarriesTests(unittest.TestCase):
    def test_restore_for_retarget_carries_the_stale_workspace_s_records(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "In operation"
            done = root / "Done" / "Mod"
            _mod(done / "Mod")
            _write(done / "workspace" / "REVIVAL_REPORT.md", "LIVE_VALIDATED\n")
            old = queue / "Mod"
            _mod(old / "working")
            _records(old)
            result = restore_from_done(done, queue, for_retarget=True, day=DAY)
            new = queue / "Mod"
            accepted = _json(new / "working" / "reports" / "probe_accepted.json")["accepted"]
            backup = (new / "working" / "data" / "b.csv.pre-bf-fix-fb.bak").is_file()
            stale_kept = (queue / "_stale-2026-12-17" / "Mod" / "working" / "reports" / "probe_accepted.json").is_file()
        # the archive ships the same bytes, so every record carries, from the _stale-<date>/ folder restore made
        self.assertEqual([e["subject"] for e in accepted], ["x", "y", "mod-systems"])
        self.assertEqual(accepted[0]["carried_from"]["workspace"], "_stale-2026-12-17/Mod")
        self.assertTrue(backup and stale_kept)
        self.assertEqual(result["carried"]["left_behind"], [])
        self.assertGreater(result["carried"]["carried"], 0)

    def test_restore_without_an_earlier_workspace_carries_nothing(self) -> None:
        with resolved_temp_dir() as root:
            done = root / "Done" / "Mod"
            _mod(done / "Mod")
            result = restore_from_done(done, root / "In operation", for_retarget=True, day=DAY)
        self.assertIsNone(result["carried"])


if __name__ == "__main__":
    unittest.main()

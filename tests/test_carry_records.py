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
from bridgeforge.carry_records import CARRIED_RECORDS, _apply_baseline, carry_records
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
        self.assertIn("patch-jar-class jar-patch-2026-11-01", recorded["jars/j.jar"])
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

    def test_a_carried_baseline_keeps_its_stamp_history(self) -> None:
        """Review of 104.7: only `stamp` was copied, so the stamps before it were lost from the new baseline."""
        with resolved_temp_dir() as root:
            old, new = _pair(root, new_version="2.0")
            path = old / "working" / "reports" / "baseline.json"
            history = [{"version": "0.9", "date": "2026-10-01", "reason": "first"}, {"version": "1.0", "date": "2026-11-01"}]
            _write(path, json.dumps({**_json(path), "stamp_history": history}))
            carry_records(old, new, apply=True, day=DAY)
            baseline = _json(new / "working" / "reports" / "baseline.json")
        self.assertEqual(baseline["stamp_history"], history)

    def test_a_baseline_is_not_merged_into_another_version_s_own_baseline(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root, new_version="2.0")
            _write(new / "working" / "reports" / "baseline.json", json.dumps({"findings": [], "stamp": {"version": "2.0", "date": DAY}}))
            result = carry_records(old, new, apply=True, day=DAY)
            baseline = _json(new / "working" / "reports" / "baseline.json")
        self.assertEqual(baseline["findings"], [])
        left = [row for row in result["left_behind"] if row["kind"] == "baseline-key" and row["subject"].startswith("id-a")]
        self.assertIn("1.0 -> 2.0", left[0]["reason"])

    def test_a_carried_key_keeps_the_version_it_was_accepted_at(self) -> None:
        """Merged into the new workspace's current baseline, a stale key read as accepted at that baseline's version (review 2026-12-24)."""
        key, own = "id-a|data/a.csv|ev", "id-n|data/a.csv|ev"
        for stamp, at, status in (({"version": "0.9"}, "0.9", "STALE_VERSION"), (None, None, "UNSTAMPED"), ({"version": "1.0"}, "absent", "OK")):
            with resolved_temp_dir() as root, self.subTest(stamp=stamp):
                old, new = _pair(root)
                source = _json(old / "working/reports/baseline.json")
                source.pop("stamp")
                _write(old / "working/reports/baseline.json", json.dumps({**source, **({"stamp": stamp} if stamp else {})}))
                _write(new / "working/reports/baseline.json", json.dumps({"findings": [own], "stamp": {"version": "1.0"}}))
                result = carry_records(old, new, apply=True, day=DAY)
                baseline = _json(new / "working/reports/baseline.json")
                self.assertEqual(baseline["findings"], [key, own])
                self.assertEqual(baseline.get("accepted_at", {}).get(key, "absent"), at)
                self.assertEqual(audit_workspace(new)["status"], status)
                self.assertEqual(result["baseline_note"] is None, status == "OK")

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


class ReviewFixTests(unittest.TestCase):
    """The 2026-12-17 review of the first commit."""

    def _left(self, result: dict, kind: str) -> dict[str, str]:
        return {row["subject"]: row["reason"] for row in result["left_behind"] if row["kind"] == kind}

    def test_a_baseline_key_inside_a_changed_jar_is_left_behind(self) -> None:
        # Broken-Star's baseline keeps `hullmod-instance-state|jars/brokenstar.jar!.../X.class|field:enabled`: the member path
        # exists in neither copy, so it read as identical and carried while the jar had changed
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            key = "hullmod-instance-state|jars/j.jar!data/hullmods/X.class|field:enabled"
            _write(old / "working" / "reports" / "baseline.json", json.dumps({"findings": [key], "stamp": {"version": "1.0"}}))
            _write(new / "working" / "jars" / "j.jar", "a rebuilt jar")
            result = carry_records(old, new, day=DAY)
        self.assertIn("jars/j.jar", self._left(result, "baseline-key")[key])

    def test_a_probe_acceptance_naming_a_jar_member_compares_the_jar(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            _write(old / "working" / "reports" / "probe_accepted.json", json.dumps({"accepted": [
                {"check": "c", "subject": "s", "reason": "r", "files": ["jars/j.jar!data/X.class"]}]}))
            same = carry_records(old, new, day=DAY)
            _write(new / "working" / "jars" / "j.jar", "a rebuilt jar")
            changed = carry_records(old, new, day=DAY)
        self.assertEqual([row["subject"] for row in same["carried"] if row["kind"] == "probe-acceptance"], ["c|s"])
        self.assertIn("jars/j.jar", self._left(changed, "probe-acceptance")["c|s"])

    def test_a_baseline_key_about_a_file_absent_from_both_is_left_behind(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            key = "id-g|data/gone.csv|ev"
            _write(old / "working" / "reports" / "baseline.json", json.dumps({"findings": [key], "stamp": {"version": "1.0"}}))
            result = carry_records(old, new, day=DAY)
        self.assertIn("file absent", self._left(result, "baseline-key")[key])

    def test_a_second_carry_keeps_what_the_first_carried_with_its_first_note(self) -> None:
        with resolved_temp_dir() as root:
            first, middle = _pair(root)
            carry_records(first, middle, apply=True, day=DAY)
            later = root / "q" / "Mod-later"
            _mod(later / "working", b_text="B changed")
            carry_records(middle, later, apply=True, day="2026-12-18")
            carried = _json(later / "reports" / CARRIED_RECORDS)
        self.assertEqual([e["finding"] for e in carried["revive_applied"]], ["fa"])
        self.assertEqual([e["finding"] for e in carried["ledger_applied"]], ["fa"])
        self.assertEqual(carried["revive_applied"][0]["carried_from"]["workspace"], "_stale-2026-12-17/Mod")
        self.assertEqual(carried["revive_applied"][0]["carried_from"]["date"], DAY)

    def test_a_carried_audit_record_stops_excusing_a_file_changed_after_the_carry(self) -> None:
        from bridgeforge.carry_records import carried_changes

        with resolved_temp_dir() as root:
            old, new = _pair(root)
            carry_records(old, new, apply=True, day=DAY)
            before = carried_changes(new)
            _write(new / "working" / "data" / "a.csv", "edited later\n")
            after = carried_changes(new)
        self.assertEqual(before.get("data/a.csv"), "revive fa (carried)")
        self.assertNotIn("data/a.csv", after)

    def test_an_entry_without_recorded_hashes_excuses_nothing(self) -> None:
        from bridgeforge.carry_records import carried_changes

        with resolved_temp_dir() as root:
            _mod(root / "Mod" / "working")
            _write(root / "Mod" / "reports" / CARRIED_RECORDS, json.dumps({"revive_applied": [{"finding": "f", "files": ["data/a.csv"]}]}))
            self.assertEqual(carried_changes(root / "Mod"), {})

    def test_a_present_jar_patch_folder_with_other_files_is_left_behind(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            _write(new / "scratch" / "jar-patch-2026-11-01" / "PATCH-j.json", json.dumps({"jar": "jars/j.jar", "other": 1}))
            result = carry_records(old, new, day=DAY)
        self.assertIn("scratch/jar-patch-2026-11-01", self._left(result, "jar-patch"))

    def test_a_name_leaving_the_working_copy_is_outside_the_workspace(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            _write(old / "working" / "reports" / "probe_accepted.json", json.dumps({"accepted": [
                {"check": "c", "subject": "s", "reason": "r", "files": ["../reports/SHIPPED_CHANGES.json"]}]}))
            result = carry_records(old, new, day=DAY)
        self.assertIn("outside the workspace", self._left(result, "probe-acceptance")["c|s"])

    def test_a_linked_folder_in_the_old_working_copy_is_not_walked(self) -> None:
        from tests.support import link_dir

        with resolved_temp_dir() as root:
            old, new = _pair(root)
            elsewhere = root / "elsewhere"
            _write(elsewhere / "secret.txt.pre-bf-fix-x.bak", "not the mod's")
            _write(elsewhere / "data" / "a.csv", "A\n")
            link_dir(elsewhere, old / "working" / "linked")
            _write(old / "working" / "reports" / "probe_accepted.json", json.dumps({"accepted": [
                {"check": "c", "subject": "s", "reason": "r", "files": ["linked/data/a.csv"]}]}))
            result = carry_records(old, new, apply=True, day=DAY)
            copied = (new / "working" / "linked").exists()
        self.assertFalse(copied)
        self.assertNotIn("linked/secret.txt.pre-bf-fix-x.bak", [row["subject"] for row in result["carried"]])
        self.assertIn("outside the workspace", self._left(result, "probe-acceptance")["c|s"])

    def test_files_that_are_not_a_list_of_names_are_ignored(self) -> None:
        from bridgeforge.carry_records import carried_changes

        with resolved_temp_dir() as root:
            old, new = _pair(root)
            _write(old / "reports" / "revive" / "REVIVE.json", json.dumps({"applied": [{"finding": "fs", "files": "data/a.csv"}]}))
            _write(old / "reports" / "escalations" / "ledger.jsonl", json.dumps(
                {"finding": "fl", "files": 7, "outcome": "APPLIED"}) + "\n")
            result = carry_records(old, new, day=DAY)
            _write(new / "reports" / CARRIED_RECORDS, json.dumps({"revive_applied": [{"finding": "x", "files": "data/a.csv"}],
                                                                   "ledger_applied": [{"finding": "y", "files": 3}]}))
            excused = carried_changes(new)
        self.assertEqual([row for row in result["carried"] + result["left_behind"] if row["kind"] in ("revive-applied", "ledger")], [])
        self.assertEqual(excused, {})


class RestoreCarriesTests(unittest.TestCase):
    def test_a_failed_carry_still_reports_the_restore_and_how_to_rerun_it(self) -> None:
        from unittest import mock

        with resolved_temp_dir() as root:
            queue = root / "In operation"
            done = root / "Done" / "Mod"
            _mod(done / "Mod")
            _mod(queue / "Mod" / "working")
            with mock.patch("bridgeforge.carry_records.carry_records", side_effect=OSError("disk full")):
                result = restore_from_done(done, queue, for_retarget=True, day=DAY)
            restored = (queue / "Mod" / "working" / "mod_info.json").is_file()
        self.assertTrue(restored)
        self.assertIn("disk full", result["carried"]["error"])
        self.assertIn("carry-records", result["carried"]["rerun"])
        self.assertIn("_stale-2026-12-17", result["carried"]["rerun"])
        self.assertTrue(result["carried"]["rerun"].endswith("--apply"))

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

    def test_a_baseline_that_is_gone_is_named_and_nothing_is_written(self) -> None:
        with resolved_temp_dir() as root:
            old, new = _pair(root)
            (old / "working" / "reports" / "baseline.json").unlink()
            before = _tree(new)
            with self.assertRaisesRegex(ValueError, "has no baseline to carry from"):
                _apply_baseline(["id-a|data/a.csv|ev"], old, new, {})
            self.assertEqual(_tree(new), before)


if __name__ == "__main__":
    unittest.main()

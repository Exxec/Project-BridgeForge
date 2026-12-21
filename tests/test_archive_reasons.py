"""ROADMAP-3 100.25: an archive's note names each changed file's recorded reason, keeps SHIPPED_CHANGES.json, and a restore
puts it back where the shipped-copy audit reads it.

Found 2026-12-21 archiving Outer Rim Alliance: the note said "At least one jar differs from the original: see the revival
report", the report never named `jars/ORA.jar`, and the reason (three VERIFIED null-guard escalations) was only in the
workspace's SHIPPED_CHANGES.json and escalation sheet, neither of which Done/ kept.
"""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from bridgeforge.archive import REASON_CHARS, _jar_sentence, _reason_text, archive_mod
from bridgeforge.live.live_trust import audit_shipped
from bridgeforge.master_log import _files_vs_original
from bridgeforge.release import record_policy_decision
from bridgeforge.workspace_tools import restore_from_done
from tests.support import resolved_temp_dir
from tests.test_archive import REPO_POLICY, _workspace

JAR_REASON = "ORA_groom.class rebuilt with null guards in getSectorAccess() (escalation --820c3c1e, VERIFIED)"


def _archived(root: Path, *, jar_reason: str | None = JAR_REASON, waivers: bool = False) -> tuple[Path, dict, str]:
    """Archive the Radar fixture with its jar changed; the jar's reason (if any) recorded by audit-explain's file."""
    ws = _workspace(root)
    (ws / "working" / "jars" / "radar.jar").write_bytes(b"PK\x05\x06" + b"\x01" * 18)  # differs from the author's
    record: dict = {"schema_version": 1, "files": {}}
    if jar_reason:
        record["files"]["jars/radar.jar"] = {"reason": jar_reason, "date": "2026-12-21"}
    if waivers:
        record["live"] = {"reason": "a waiver about that workspace's run", "date": "2026-12-21"}
        record["baseline"] = {"reason": "a waiver about that workspace's baseline", "date": "2026-12-21"}
    (ws / "reports").mkdir(exist_ok=True)
    (ws / "reports" / "SHIPPED_CHANGES.json").write_text(json.dumps(record), encoding="utf-8")
    policy = root / "policy.json"
    shutil.copy2(REPO_POLICY, policy)
    record_policy_decision("bf_fixture_radar", local_only=True, reason="author unreachable", policy_path=policy)
    result = archive_mod(ws, root / "Done", policy_path=policy, today="2026-12-21")
    return root / "Done" / "Radar", result, (root / "Done" / "Radar" / "ARCHIVE_NOTE.md").read_text(encoding="utf-8")


class ArchiveNoteReasonTests(unittest.TestCase):
    def test_each_changed_file_names_its_recorded_reason(self) -> None:
        with resolved_temp_dir() as root:
            target, result, note = _archived(root)
            kept = json.loads((target / "workspace" / "SHIPPED_CHANGES.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(result["changed"]), ["jars/radar.jar", "mod_info.json"])
        self.assertIn(f"- changed: `jars/radar.jar`: {JAR_REASON}", note)
        self.assertIn("- changed: `mod_info.json`: fixer x", note)  # a fixer backup is a recorded reason too
        self.assertIn("1 jar(s) differ from the original; the reason recorded for each is beside it above.", note)
        self.assertNotIn("see the revival report for how it was rebuilt", note)
        self.assertIn("`workspace/SHIPPED_CHANGES.json` for each recorded reason in full", note)
        self.assertEqual(kept["files"]["jars/radar.jar"]["reason"], JAR_REASON)

    def test_the_note_still_reads_as_before_for_the_master_log(self) -> None:
        with resolved_temp_dir() as root:
            _target, _result, note = _archived(root)
        self.assertEqual(_files_vs_original(note), "2 changed, 0 added")

    def test_a_jar_with_no_recorded_reason_is_named(self) -> None:
        sentence = _jar_sentence(False, ["jars/a.jar", "jars/b.jar"], ["jars/a.jar", "jars/b.jar"], [], {"jars/a.jar": "relink"})
        self.assertEqual(sentence, "At least one jar differs from the original; no reason is recorded for `jars/b.jar`: "
                                   "see the revival report for how it was rebuilt and tested.")
        self.assertIn("byte-identical", _jar_sentence(True, ["jars/a.jar"], [], [], {}))
        self.assertIn("1 jar(s) differ", _jar_sentence(False, ["jars/a.jar", "jars/c.jar"], ["jars/a.jar"], [], {"jars/a.jar": "x"}))

    def test_a_reason_is_one_line_cut_to_its_limit_and_a_missing_one_is_said(self) -> None:
        long = "explained: " + "word " * 200
        text = _reason_text(long)
        self.assertLessEqual(len(text), REASON_CHARS)
        self.assertGreater(len(text), REASON_CHARS - 10)
        self.assertTrue(text.startswith("word word") and text.endswith("..."))
        self.assertEqual(_reason_text("explained: two\nlines"), "two lines")
        self.assertEqual(_reason_text(None), "no recorded reason")
        self.assertEqual(_reason_text("explained: None"), "no recorded reason")  # an entry without "reason"

    def test_a_reason_is_never_read_as_the_note_s_live_date(self) -> None:
        text = _reason_text("explained: it was Live-validated 2026-11-01 (test OLD-RUN) on RC8")
        self.assertNotRegex(text, r"(?i)live-validated")
        self.assertIn("live validated 2026-11-01", text)

    def test_a_jar_past_the_listed_lines_is_named_as_without_a_reason(self) -> None:
        from bridgeforge.archive import MAX_CHANGED_LINES

        changed = [f"data/f{i:03}.csv" for i in range(MAX_CHANGED_LINES)] + ["jars/late.jar"]
        sentence = _jar_sentence(False, ["jars/late.jar"], changed, [], {"jars/late.jar": "relink"})
        self.assertIn("no reason is recorded for `jars/late.jar`", sentence)


class RestoreShippedChangesTests(unittest.TestCase):
    def test_archive_then_restore_keeps_the_audit_explained(self) -> None:
        with resolved_temp_dir() as root:
            target, _result, _note = _archived(root, waivers=True)
            restore_from_done(target, root / "Restored", day="2026-12-22")
            ws = root / "Restored" / "Radar"
            restored = json.loads((ws / "reports" / "SHIPPED_CHANGES.json").read_text(encoding="utf-8"))
            in_working = (ws / "working" / "reports" / "SHIPPED_CHANGES.json").exists()
            audit = audit_shipped(ws)
        self.assertEqual(restored["files"]["jars/radar.jar"]["reason"], JAR_REASON)
        self.assertNotIn("live", restored)  # the waivers spoke about the archived workspace, not this one
        self.assertNotIn("baseline", restored)
        self.assertEqual(restored["restored_from"], {"archive": "Radar", "date": "2026-12-22"})
        self.assertFalse(in_working)  # where nothing reads it
        row = next(r for r in audit["differences"] if r["file"] == "jars/radar.jar")
        self.assertEqual(row["explained_by"], f"explained: {JAR_REASON}")

    def test_a_restored_reason_stops_explaining_its_file_once_the_file_changes(self) -> None:
        with resolved_temp_dir() as root:
            target, _result, _note = _archived(root)
            restore_from_done(target, root / "Restored", day="2026-12-22")
            ws = root / "Restored" / "Radar"
            bound = json.loads((ws / "reports" / "SHIPPED_CHANGES.json").read_text(encoding="utf-8"))["files"]["jars/radar.jar"]
            before = next(r for r in audit_shipped(ws)["differences"] if r["file"] == "jars/radar.jar")["explained_by"]
            (ws / "working" / "jars" / "radar.jar").write_bytes(b"PK\x05\x06" + b"\x02" * 18)  # a retarget's rebuild
            after = audit_shipped(ws)
        self.assertEqual(len(bound["sha256"]), 64)
        self.assertEqual(before, f"explained: {JAR_REASON}")
        self.assertIn("jars/radar.jar", after["unexplained"])  # the old reason no longer covers the new bytes

    def test_an_audit_explain_entry_without_a_hash_still_stands(self) -> None:
        with resolved_temp_dir() as root:
            ws = _workspace(root)
            (ws / "working" / "jars" / "radar.jar").write_bytes(b"PK\x05\x06" + b"\x03" * 18)
            (ws / "reports").mkdir()
            (ws / "reports" / "SHIPPED_CHANGES.json").write_text(json.dumps(
                {"files": {"broken": "not an object", "jars/radar.jar": {"reason": "hand-written"}}}), encoding="utf-8")
            audit = audit_shipped(ws)  # a malformed entry is skipped and the entries after it still read
        row = next(r for r in audit["differences"] if r["file"] == "jars/radar.jar")
        self.assertEqual(row["explained_by"], "explained: hand-written")

    def test_an_unreadable_or_empty_record_is_not_restored(self) -> None:
        from bridgeforge.workspace_tools import _restore_shipped_changes

        with resolved_temp_dir() as root:
            bad, empty = root / "bad.json", root / "empty.json"
            bad.write_text("{not json", encoding="utf-8")
            empty.write_text('{"schema_version": 1, "files": {}, "live": {"reason": "r"}}', encoding="utf-8")
            _restore_shipped_changes(bad, root / "a" / "SHIPPED_CHANGES.json", root, "2026-12-22", root)
            _restore_shipped_changes(empty, root / "b" / "SHIPPED_CHANGES.json", root, "2026-12-22", root)
            written = [(root / "a").exists(), (root / "b").exists()]
        self.assertEqual(written, [False, False])


if __name__ == "__main__":
    unittest.main()

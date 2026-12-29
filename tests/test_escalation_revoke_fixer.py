"""`escalation revoke --fixer`: withdraw a fixer approval recorded before rulings had ids (ROADMAP-3 98.23 h).

On 2026-11-27 Test1's three 2026-09-29 approvals were taken out of AUTOMATION_POLICY.json by a script, with a backup and one
dated `revokes_fixer` line each in ESCALATION_RULINGS.jsonl; `revoke` named rulings only by id, and these have none.
"""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, load_log
from bridgeforge.escalation.escalation_revoke import revoke_fixer_approval
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

POLICY = {"approved_fixers": {
    "variant-wings-exceed-bays": {"reason": "owner ruling 2026-09-29", "recorded_on": "2026-09-29"},
    "csv-fullwidth-number": {"reason": "full-width digits", "recorded_on": "2026-09-27"},
}}
OLD_RULING = {"date": "2026-09-29", "finding": "variant-wings-exceed-bays", "ruling": "approve-fixer", "reason": "owner ruling", "mods": []}


def _queue(root: Path, extra_rulings: list[dict] | None = None) -> Path:
    _write(root / "AUTOMATION_POLICY.json", json.dumps(POLICY, indent=2) + "\n")
    _write(root / RULINGS_FILE, "".join(json.dumps(r) + "\n" for r in [OLD_RULING, *(extra_rulings or [])]))
    return root


class RevokeFixerApprovalTests(unittest.TestCase):
    def test_removes_the_approval_keeps_a_backup_and_logs_a_dated_line(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            before = (queue / "AUTOMATION_POLICY.json").read_bytes()
            result = revoke_fixer_approval(queue, "variant-wings-exceed-bays", "kept as authored (RC8-56)", today="2026-12-17")
            policy = json.loads((queue / "AUTOMATION_POLICY.json").read_text(encoding="utf-8"))
            backup = Path(result["backup"])
            backup_bytes = backup.read_bytes()
            log = load_log(queue)
        self.assertNotIn("variant-wings-exceed-bays", policy["approved_fixers"])
        self.assertIn("csv-fullwidth-number", policy["approved_fixers"])
        self.assertEqual(backup_bytes, before)
        self.assertEqual(backup.parent, root)
        self.assertEqual(log[-1], {"date": "2026-12-17", "revokes_fixer": "variant-wings-exceed-bays",
                                   "reason": "kept as authored (RC8-56)"})
        self.assertEqual(len(log), 2)  # appended, the old ruling kept

    def test_a_second_revocation_the_same_day_keeps_the_first_backup(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            first = revoke_fixer_approval(queue, "variant-wings-exceed-bays", "r1", today="2026-12-17")
            first_bytes = Path(first["backup"]).read_bytes()
            second = revoke_fixer_approval(queue, "csv-fullwidth-number", "r2", today="2026-12-17")
            first_after = Path(first["backup"]).read_bytes()
        self.assertNotEqual(first["backup"], second["backup"])
        self.assertEqual(first_bytes, first_after)

    def test_refuses_a_fixer_without_a_standing_approval_and_writes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            log_before = (queue / RULINGS_FILE).read_bytes()
            with self.assertRaisesRegex(ValueError, "no standing approval"):
                revoke_fixer_approval(queue, "slot-missing-nope", "why")
            unchanged = (queue / RULINGS_FILE).read_bytes() == log_before
            backups = sorted(p.name for p in queue.glob("AUTOMATION_POLICY.json.*"))
        self.assertTrue(unchanged)
        self.assertEqual(backups, [])

    def test_the_log_line_is_written_before_the_policy_changes(self) -> None:
        # As revoke_ruling does: a failed policy write still leaves the revocation on record (backup first).
        from unittest import mock

        with resolved_temp_dir() as root:
            queue = _queue(root)
            with mock.patch("bridgeforge.safeio.atomic_write_text", side_effect=OSError("disk full")), self.assertRaises(OSError):
                revoke_fixer_approval(queue, "variant-wings-exceed-bays", "why", today="2026-12-17")
            log = load_log(queue)
            backups = list(queue.glob("AUTOMATION_POLICY.json.*.bak"))
        self.assertEqual(log[-1].get("revokes_fixer"), "variant-wings-exceed-bays")
        self.assertEqual(len(backups), 1)

    def test_refuses_without_a_reason(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            with self.assertRaisesRegex(ValueError, "reason"):
                revoke_fixer_approval(queue, "variant-wings-exceed-bays", "  ")

    def test_an_approval_with_a_ruling_id_is_revoked_by_its_id(self) -> None:
        ruled = {"id": "r-abc", "date": "2026-11-27", "finding": "csv-fullwidth-number", "ruling": "approve-fixer", "reason": "x"}
        with resolved_temp_dir() as root:
            queue = _queue(root, [ruled])
            with self.assertRaisesRegex(ValueError, "r-abc"):
                revoke_fixer_approval(queue, "csv-fullwidth-number", "why")


class RevokeFixerCliTests(unittest.TestCase):
    def _run(self, argv: list[str]) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(argv)
            except SystemExit as exc:  # argparse usage errors
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def test_revoke_takes_a_fixer_id(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            code, output = self._run(["escalation", "revoke", str(queue), "--fixer", "variant-wings-exceed-bays", "--reason", "as authored"])
            policy = json.loads((queue / "AUTOMATION_POLICY.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0, output)
        self.assertIn("variant-wings-exceed-bays", output)
        self.assertNotIn("variant-wings-exceed-bays", policy["approved_fixers"])

    def test_revoke_needs_exactly_one_of_a_ruling_id_and_a_fixer(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            neither, _ = self._run(["escalation", "revoke", str(queue), "--reason", "x"])
            both, _ = self._run(["escalation", "revoke", str(queue), "r-1", "--fixer", "variant-wings-exceed-bays", "--reason", "x"])
        self.assertEqual((neither, both), (2, 2))


if __name__ == "__main__":
    unittest.main()

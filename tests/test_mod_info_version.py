"""ROADMAP-3 100.6: stored versions written before the object form was joined still match (review of #289)."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from bridgeforge import revise
from bridgeforge.group_accept import _earlier_entries
from bridgeforge.live.live_accept import ACCEPTED_LOG
from bridgeforge.live.live_trust import RUN_LOG, live_status
from bridgeforge.mod_info_version import VersionFormError, stored_version, version_of
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

OLD_REPR = "{'major': '2', 'minor': '1', 'patch': '1'}"  # Exotica's live_accepted.jsonl, written before 100.6


class StoredVersionTests(unittest.TestCase):
    def test_a_stored_object_repr_is_joined(self) -> None:
        self.assertEqual(stored_version(OLD_REPR), "2.1.1")
        self.assertEqual(stored_version("{'major': 0, 'minor': 4, 'patch': '3+bf.1'}"), "0.4.3+bf.1")
        self.assertEqual(stored_version({"major": 2, "minor": 1, "patch": 1}), "2.1.1")

    def test_anything_else_is_left_as_written(self) -> None:
        for value in ("1.2+bf.1", "{not python}", "{'major': '1', 'evil': 2}", "{1, 2}", "{'minor': '1'}", "{'major': True}",
                      "{'major': __import__('os').getcwd()}"):
            with self.subTest(value=value):
                self.assertEqual(stored_version(value), value)

    def test_a_null_patch_is_refused(self) -> None:
        with self.assertRaisesRegex(VersionFormError, "no patch"):
            version_of({"version": {"major": 2, "minor": 1, "patch": None}})


class StoredRecordMatchTests(unittest.TestCase):
    def _workspace(self, root):
        ws = root / "Exotica"
        _write(ws / "working" / "mod_info.json", json.dumps({"id": "exotica", "name": "Exotica",
                                                            "version": {"major": "2", "minor": "1", "patch": "1"}}))
        return ws

    def test_an_acceptance_stored_as_an_object_repr_still_applies_at_the_same_version(self) -> None:
        context = {"providers": []}
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _write(ws / "reports" / ACCEPTED_LOG, json.dumps({"test_id": "T1", "version": OLD_REPR, "keys": ["a|b"],
                                                               "reason": "owner ruled", "context": context}) + "\n")
            entries = _earlier_entries(ws, context)
        self.assertEqual([e["keys"] for e in entries], [{"a|b"}])

    def test_a_run_stored_as_an_object_repr_qualifies_for_the_same_version(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _write(ws / "reports" / RUN_LOG, json.dumps({"test_id": "T1", "verdict": "PASS", "provenance": "BOUND",
                                                          "shipped_sha256": "abc", "version": OLD_REPR}) + "\n")
            journal = {"candidate": {"shipped_sha256": "abc"}, "new_version": "2.1.1"}
            with mock.patch("bridgeforge.live.live_trust.live_status", return_value={"status": "CURRENT", "test_id": "T1"}):
                line = revise._bound_run(ws, journal, "T1")
            with mock.patch("bridgeforge.live.live_trust.shipped_hash", return_value="abc"):
                status = live_status(ws)
        self.assertEqual(line["test_id"], "T1")
        self.assertEqual((status["status"], status["tested_version"]), ("CURRENT", "2.1.1"))


if __name__ == "__main__":
    unittest.main()

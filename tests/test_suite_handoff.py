import tempfile
import unittest
from pathlib import Path

from tools.suite_session import git
from tools.suite_handoff import capture, compare, save


class HandoffTests(unittest.TestCase):
    def test_changed_checkout_and_missing_or_dirty_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            git(path, "init", "-qb", "main")
            git(path, "-c", "user.name=t", "-c", "user.email=t@example.org",
                "commit", "--allow-empty", "-qm", "initial")
            before = capture(path)
            self.assertEqual(compare(before, capture(path)), [])
            git(path, "switch", "-qc", "other")
            self.assertIn("branch", compare(before, capture(path)))
            (path / "notes").touch()
            dirty = capture(path)
            self.assertIn("notes", dirty["status"])
            self.assertIn("dirty", compare(dirty, dirty))
            self.assertIn("unavailable", compare(before, {}))

    def test_cannot_replace_a_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "handoff.json"
            save(dest, {"note": "first"})
            with self.assertRaises(FileExistsError):
                save(dest, {"note": "second"})
            self.assertIn("first", dest.read_text())

    def test_invalid_metadata_and_explicit_worktree(self):
        from unittest.mock import patch
        from tools.suite_handoff import ROOT, snapshot, validate
        with self.assertRaises(ValueError):
            validate({"version": 1, "root": str(ROOT), "checkouts": {"repo": {}}})
        with tempfile.TemporaryDirectory() as tmp, patch("tools.suite_handoff.checkouts", return_value=[]):
            path = Path(tmp).resolve()
            git(path, "init", "-qb", "main")
            git(path, "-c", "user.name=t", "-c", "user.email=t@example.org",
                "commit", "--allow-empty", "-qm", "initial")
            first = snapshot([path])
            (path / "new").touch()
            self.assertIn("dirty", compare(first[str(path)], snapshot([path])[str(path)]))

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.suite_session import git, inspect_checkout, report


class SuiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.base / "source"
        self.src.mkdir()
        git(self.src, "init", "-q", "-b", "main")
        self.commit(self.src, "initial")
        self.repo = self.base / "SPW"
        git(self.base, "clone", "-q", str(self.src), "SPW")
        self.commit(self.src, "new")
        self.old = git(self.repo, "rev-parse", "HEAD")

    def commit(self, path, title):
        git(path, "-c", "user.name=test", "-c", "user.email=t@example.org",
            "commit", "--allow-empty", "-qm", title)

    def test_block_unknown_remote(self):
        self.assertEqual(inspect_checkout(self.repo, "SPW", True)["state"], "unexpected origin")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.old)

    @patch("tools.suite_session.trusted", return_value=True)
    def test_ff_and_dirty(self, _):
        (self.repo / "notes").touch()
        self.assertEqual(inspect_checkout(self.repo, "SPW", True)["state"], "dirty")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.old)
        (self.repo / "notes").unlink()
        self.assertEqual(inspect_checkout(self.repo, "SPW")["state"], "behind")
        self.assertEqual(inspect_checkout(self.repo, "SPW", True)["state"], "updated")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), git(self.src, "rev-parse", "HEAD"))

    @patch("tools.suite_session.trusted", return_value=True)
    def test_divergence_and_detached(self, _):
        self.commit(self.repo, "local")
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(inspect_checkout(self.repo, "SPW", True)["state"], "diverged")
        git(self.repo, "switch", "--detach", "-q")
        self.assertEqual(inspect_checkout(self.repo, "SPW", True)["state"], "detached")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    @patch("tools.suite_session.trusted", return_value=True)
    def test_missing_and_offline(self, _):
        self.src.rename(self.base / "unavailable")
        rows = report(self.base, apply=True)["projects"]
        self.assertEqual(rows["SPW"]["checkouts"][0]["state"], "unavailable")
        self.assertEqual(rows["SpriteForge"]["checkouts"], [])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.old)

    @patch("tools.suite_session.trusted", return_value=True)
    def test_deleted_branch_and_busy_checkout(self, _):
        (self.repo / ".git/BISECT_START").touch()
        self.assertEqual(inspect_checkout(self.repo, "SPW")["state"], "operation in progress")
        (self.repo / ".git/BISECT_START").unlink()
        git(self.src, "branch", "-m", "retired")
        self.assertEqual(inspect_checkout(self.repo, "SPW", fetch=True)["state"], "upstream deleted")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.old)

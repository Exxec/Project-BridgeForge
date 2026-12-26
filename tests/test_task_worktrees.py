import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.suite_session import git
from tools.task_worktrees import allocate, preview


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "primary"
        self.repo.mkdir()
        git(self.repo, "init", "-qb", "main")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.org",
            "commit", "--allow-empty", "-qm", "initial")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def test_race_and_late_changes(self):
        def claim(owner):
            try:
                return allocate(self.repo, "121.2", owner, apply=True, expected=self.base)
            except (ValueError, FileExistsError, subprocess.CalledProcessError):
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            wins = [r for r in pool.map(claim, ["one", "two"]) if r]
        self.assertEqual(len(wins), 1)
        path = Path(wins[0]["path"])
        first = preview(self.repo, "121.2")
        self.assertIn("locked", first["blockers"])
        self.assertIn(wins[0]["owner"], first["reason"])
        (path / "local").touch()
        self.assertIn("dirty", preview(self.repo, "121.2")["blockers"])
        self.assertTrue((path / "local").exists())

    def test_preview_only_and_protected_path(self):
        plan = allocate(self.repo, "120.2", "agent")
        path = Path(plan["path"])
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            allocate(self.repo, "120.2", "agent", apply=True, expected="0" * 40)
        self.assertFalse(path.exists())
        path.mkdir()
        with self.assertRaises(FileExistsError):
            allocate(self.repo, "120.2", "agent", apply=True, expected=self.base)
        with self.assertRaises(ValueError):
            allocate(self.repo, "../escape", "agent", apply=True, expected=self.base)

    def test_ignored_and_unmerged(self):
        path = Path(allocate(self.repo, "123", "agent", apply=True, expected=self.base)["path"])
        (self.repo / ".git/info/exclude").write_text("evidence\n")
        (path / "evidence").touch()
        git(path, "-c", "user.name=t", "-c", "user.email=t@example.org",
            "commit", "--allow-empty", "-qm", "private")
        reasons = preview(self.repo, "123")["blockers"]
        self.assertIn("ignored files", reasons)
        self.assertIn("unmerged", reasons)

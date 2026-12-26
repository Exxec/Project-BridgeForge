import tempfile
import unittest
from pathlib import Path

from tools.suite_session import git
from tools.worktree_inventory import inventory


class InventoryTests(unittest.TestCase):
    def test_status_and_reachability(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            repo = root / "primary"
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")
            git(repo, "-c", "user.email=t@example.org", "-c", "user.name=test",
                "commit", "-qm", "base", "--allow-empty")
            git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
            for name in ("clean", "locked", "gone", "edited", "unique"):
                git(repo, "worktree", "add", "-q", "-b", name, str(root / name))
            git(repo, "worktree", "add", "-q", "--detach", str(root / "detached"))
            git(repo, "worktree", "lock", str(root / "locked"))
            (root / "gone").rename(root / "relocated")
            (root / "edited" / "local.txt").write_text("keep")
            git(root / "unique", "-c", "user.email=t@example.org", "-c", "user.name=test",
                "commit", "-qm", "private", "--allow-empty")
            before = git(repo, "worktree", "list", "--porcelain")
            rows = {Path(r["path"]).name: r for r in inventory(repo)}
            self.assertTrue(rows["primary"]["primary"])
            self.assertTrue(rows["locked"]["locked"])
            self.assertEqual(rows["gone"]["state"], "missing")
            self.assertEqual(rows["edited"]["state"], "dirty")
            self.assertTrue(rows["detached"]["detached"])
            self.assertEqual(rows["clean"]["outside_base"], 0)
            self.assertEqual(rows["unique"]["outside_base"], 1)
            self.assertEqual(git(repo, "worktree", "list", "--porcelain"), before)
            self.assertEqual((root / "edited/local.txt").read_text(), "keep")

"""`worktrees`: a tree is removable only when everything was seen to be done with it (ROADMAP-3 121.1)."""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import worktrees
from bridgeforge.cli import main
from tests.support import link_dir, resolved_temp_dir, write_text as _write

TWO_DAYS = 48 * 3600


def git(folder: Path, *words: str) -> str:
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *words], capture_output=True, text=True, check=True).stdout


class WorktreeTests(unittest.TestCase):
    def repository(self, root: Path) -> Path:
        origin, repo = root / "origin.git", root / "repo"
        git(root, "init", "-q", "--bare", "-b", "main", str(origin))
        git(root, "clone", "-q", str(origin), str(repo))
        git(repo, "switch", "-q", "-c", "main")
        _write(repo / ".gitignore", "state/\n__pycache__/\nbridgeforge-state/\n")
        self.commit(repo, "one.txt")
        git(repo, "push", "-q", "-u", "origin", "main")
        return repo

    def commit(self, tree: Path, name: str) -> None:
        _write(tree / name, name)
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", name)

    def tree(self, repo: Path, name: str) -> Path:
        git(repo, "worktree", "add", "-q", "-b", name, str(repo.parent / name))
        return repo.parent / name

    def states(self, repo: Path, running: list[dict] | None = None, later: float = TWO_DAYS) -> dict[str, tuple[str, str]]:
        found = worktrees.inventory(repo, running=running or [], now=time.time() + later)
        return {Path(row["path"]).name: (row["state"], "; ".join(row["reasons"])) for row in found["trees"]}

    def test_only_a_tree_that_is_done_with_is_removable(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            for name in ("done", "changed", "new", "ignored", "unmerged", "locked", "worked-in", "gone"):
                self.tree(repo, name)
            _write(root / "done" / "__pycache__" / "x.pyc", "cache")
            _write(root / "done" / "bridgeforge-state" / "last-suite.json", "{}")
            _write(root / "changed" / "one.txt", "other")
            _write(root / "new" / "two.txt", "new")
            _write(root / "ignored" / "state" / "record.json", "the only copy")
            self.commit(root / "unmerged", "three.txt")
            git(repo, "worktree", "lock", str(root / "locked"))
            shutil.rmtree(root / "gone")
            running = [{"name": "java (7)", "places": [str(root / "worked-in" / "sub")]}, {"name": "other (8)", "places": [str(root / "done-later")]}]
            states = self.states(repo, running)
        self.assertEqual(states.pop("done"), (worktrees.REMOVABLE, ""))
        self.assertEqual(states.pop("gone")[0], worktrees.GONE)
        self.assertEqual({state for state, _why in states.values()}, {worktrees.KEEP})
        for name, why in (("repo", "own checkout"), ("changed", "1 changed"), ("new", "1 changed or new"), ("ignored", "ignored files: state/"), ("unmerged", "1 commit(s) not in origin/main"), ("locked", "locked"), ("worked-in", "in use by java (7)")):
            self.assertIn(why, states[name][1])

    def test_a_tree_used_today_stays_and_looking_at_it_is_no_use(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            tree = self.tree(repo, "fresh")
            self.assertIn("used 1 h ago", self.states(repo, later=3700)["fresh"][1])
            own = Path(git(tree, "rev-parse", "--path-format=absolute", "--git-dir").strip())
            old = time.time() - TWO_DAYS
            for name in ("HEAD", "logs/HEAD"):
                os.utime(own / name, (old, old))
            git(tree, "status")
            self.assertEqual(self.states(repo, later=0)["fresh"][0], worktrees.REMOVABLE)

    def test_a_doubt_keeps_the_tree(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.tree(repo, "done")
            git(repo, "worktree", "add", "-q", "--detach", str(root / "done" / "__pycache__" / "inner"))
            self.assertIn("holds another tree", self.states(repo)["done"][1])
            with mock.patch.object(worktrees, "_last_used", side_effect=OSError("denied")):
                self.assertIn("could not be looked at: denied", self.states(repo)["inner"][1])
            git(repo, "remote", "remove", "origin")
            self.assertIn("no remote default branch", self.states(repo)["inner"][1])

    def test_what_git_status_does_not_show_keeps_the_tree(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            for name in ("skipped", "assumed", "linked", "done"):
                self.tree(repo, name)
            for name, flag in (("skipped", "--skip-worktree"), ("assumed", "--assume-unchanged")):
                git(root / name, "update-index", flag, "one.txt")
                _write(root / name / "one.txt", "changed where git was told not to look")
            _write(root / "outside" / "precious.txt", "x")
            (root / "linked" / "__pycache__").mkdir()
            link_dir(root / "outside", root / "linked" / "__pycache__" / "out")
            states = self.states(repo)
        for name, why in (("skipped", "told not to look at 1 file(s): one.txt"), ("assumed", "told not to look at 1 file(s): one.txt"), ("linked", "a link to somewhere else")):
            self.assertEqual(states[name][0], worktrees.KEEP)
            self.assertIn(why, states[name][1])
        self.assertEqual(states["done"][0], worktrees.REMOVABLE)

    def test_a_gone_tree_that_alone_holds_a_commit_is_not_pruned(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            git(repo, "worktree", "add", "-q", "--detach", str(root / "loose"))
            git(repo, "worktree", "add", "-q", "--detach", str(root / "plain"))
            self.commit(root / "loose", "only-here.txt")
            for name in ("loose", "plain"):
                shutil.rmtree(root / name)
            states = self.states(repo)
            self.assertEqual((states["loose"][0], states["plain"][0]), (worktrees.KEEP, worktrees.GONE))
            self.assertIn("no branch holds its last commit", states["loose"][1])
            found = worktrees.inventory(repo, running=[])
            self.assertNotIn("worktree prune", "\n".join(worktrees.report_lines(found)))
            git(repo, "branch", "kept", next(row["head"] for row in found["trees"] if Path(row["path"]).name == "loose"))
            self.assertIn("worktree prune", "\n".join(worktrees.report_lines(worktrees.inventory(repo, running=[]))))

    def test_the_programs_that_run_are_seen_with_their_folder(self) -> None:
        here = os.path.normcase(os.getcwd())
        self.assertTrue(any(os.path.normcase(place) == here for program in worktrees.programs() for place in program["places"]))

    def test_the_command_prints_what_to_run_and_changes_nothing(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(worktrees, "QUIET_HOURS", 0.0), mock.patch.object(worktrees, "programs", return_value=[]):
            repo = self.repository(root)
            tree, out, err = self.tree(repo, "done"), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                codes = main(["worktrees", str(repo), "--sizes"]), main(["worktrees", str(root / "origin.txt")])
            self.assertTrue(tree.is_dir())
        self.assertEqual(codes, (0, 2))
        self.assertIn("2 tree(s), 1 removable", out.getvalue())
        self.assertIn(f'worktree remove "{tree.as_posix()}"', out.getvalue())
        self.assertIn("origin.txt", err.getvalue())


if __name__ == "__main__":
    unittest.main()

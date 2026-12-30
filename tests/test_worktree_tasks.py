"""`worktree`: one folder per task, and no folder removed that is not done with (ROADMAP-3 121.2)."""
from __future__ import annotations

import contextlib
import io
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import worktree_tasks, worktrees
from bridgeforge.cli import main
from bridgeforge.worktree_tasks import TaskError, preview, retire, take
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import link_dir, resolved_temp_dir, write_text as _write

git = made_there.git


class _Repository(unittest.TestCase):
    repository, commit, tree = made_there.WorktreeTests.repository, made_there.WorktreeTests.commit, made_there.WorktreeTests.tree

    def setUp(self) -> None:
        for name, value in (("QUIET_HOURS", 0.0), ("programs", lambda: [])):
            patch = mock.patch.object(worktrees, name, value)
            patch.start()
            self.addCleanup(patch.stop)


class TakeTests(_Repository):
    def test_a_taken_folder_starts_at_the_remote_and_says_whose_it_is(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.commit(repo, "local-only.txt")
            made = take(repo, "121.2", "session A")
            folder = root / "bf-wt-121.2"
            self.assertEqual((made["path"], made["branch"]), (str(folder), "item/121.2"))
            self.assertFalse((folder / "local-only.txt").exists())
            self.assertEqual(git(folder, "status", "--porcelain"), "")  # the note is in no commit and in no status
            row = next(row for row in worktrees.inventory(repo)["trees"] if row["branch"] == "item/121.2")
            self.assertEqual((row["owner"], row["state"]), ("121.2, session A", worktrees.KEEP))
            self.assertIn("no commit of its own yet", "; ".join(row["reasons"]))
            with self.assertRaisesRegex(TaskError, "taken by session A"):
                take(repo, "121.2", "session B", branch="other", parent=repo)

    def test_taking_main_in_is_no_work_and_the_item_can_be_given_back(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            folder = Path(take(repo, "9", "me")["path"])
            self.commit(repo, "newer.txt")
            git(repo, "push", "-q")
            git(folder, "merge", "-q", "--ff-only", "origin/main")  # the note's start is not its head any more
            self.assertEqual(next(row for row in worktrees.inventory(repo)["trees"] if row["owner"])["state"], worktrees.KEEP)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                codes = main(["worktree", "done", "9", "--repo", str(repo)]), main(["worktree", "done", "9", "--repo", str(repo)])
            self.assertEqual((codes, folder.is_dir()), ((0, 2), True), out.getvalue())
            self.assertIn("nobody has 9", out.getvalue())
            self.assertEqual({row["state"] for row in worktrees.inventory(repo)["trees"] if not row["primary"]}, {worktrees.REMOVABLE})

    def test_of_two_at_the_same_moment_one_gets_it(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            start, said = threading.Barrier(4), []

            def ask(who: str) -> None:
                start.wait()
                try:
                    said.append(("got", take(repo, "9", who)["by"]))
                except TaskError as exc:
                    said.append(("refused", str(exc)))

            threads = [threading.Thread(target=ask, args=(f"session {n}",)) for n in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sorted(word for word, _who in said), ["got", "refused", "refused", "refused"], said)
            owner = worktrees.owner_of(root / "bf-wt-9")
            self.assertEqual([("got", owner["by"])], [one for one in said if one[0] == "got"])

    def test_a_folder_that_cannot_be_made_leaves_nothing(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            git(repo, "branch", "item/7")
            with self.assertRaisesRegex(TaskError, "item/7"):
                take(repo, "7", "me")
            self.assertFalse((root / "bf-wt-7").exists())
            for item, by in (("../7", "me"), ("7.", "me"), ("7", " ")):
                with self.assertRaises(TaskError):
                    take(repo, item, by)
            _write(root / "bf-wt-8" / "mine.txt", "kept")
            with self.assertRaisesRegex(TaskError, "is there already"):
                take(repo, "8", "me")
            self.assertTrue((root / "bf-wt-8" / "mine.txt").is_file())


class RetireTests(_Repository):
    def _merged(self, repo: Path, name: str) -> Path:
        """A tree whose one commit is in the remote's main."""
        tree = self.tree(repo, name)
        self.commit(tree, f"{name}.txt")
        git(repo, "merge", "-q", "--no-edit", name)
        git(repo, "push", "-q")
        return tree

    def test_what_changed_after_the_preview_stays(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            names = ("done", "dirty", "moved", "used", "linked")
            trees = {name: self._merged(repo, name) for name in names}
            outside = root / "outside"
            _write(outside / "precious.txt", "x")
            plan = preview(repo, root / "plan.json")
            self.assertEqual(sorted(Path(tree["path"]).name for tree in plan["trees"]), sorted(names))
            _write(trees["dirty"] / "note.txt", "new work")
            self.commit(trees["moved"], "more.txt")
            git(repo, "merge", "-q", "--no-edit", "moved")
            git(repo, "push", "-q")
            (trees["linked"] / "__pycache__").mkdir()
            link_dir(outside, trees["linked"] / "__pycache__" / "out")
            with mock.patch.object(worktrees, "programs", lambda: [{"name": "java (7)", "places": [str(trees["used"])]}]):
                rows = {Path(row["path"]).name: row for row in retire(json.loads((root / "plan.json").read_text(encoding="utf-8")))}
            self.assertEqual({name for name in names if not trees[name].exists()}, {"done"})
            self.assertEqual(rows["done"]["state"], "REMOVED")
            for name, why in (("dirty", "1 changed or new"), ("moved", "since the preview"), ("used", "in use by java (7)"), ("linked", "a link to somewhere else")):
                self.assertIn(why, rows[name]["why"])
            self.assertTrue((outside / "precious.txt").is_file())
            self.assertIn("done", git(repo, "branch", "--list", "done"))  # the branch stays

    def test_a_file_that_appears_after_the_last_look_stops_git_itself(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            tree = self._merged(repo, "late")
            plan = preview(repo, root / "plan.json")

            def look(folder: Path) -> list[str]:
                _write(folder / "late.md", "written just now")
                return []

            with mock.patch.object(worktrees, "links_in", look):
                row = retire(plan)[0]
            self.assertIn("git did not remove it", row["why"])
            self.assertTrue((tree / "late.md").is_file())

    def test_a_tree_that_cannot_be_looked_at_does_not_hide_what_was_removed(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            trees = [self._merged(repo, name) for name in ("first", "second")]
            plan, look = preview(repo, root / "plan.json"), worktree_tasks.inventory

            def fails_later(at: Path, only: str) -> dict:
                if Path(only).name == Path(plan["trees"][1]["path"]).name:
                    raise OSError("the disk is away")
                return look(at, only=only)

            with mock.patch.object(worktree_tasks, "inventory", fails_later):
                rows = retire(plan)
            self.assertEqual([row["state"] == "REMOVED" for row in rows], [True, False])
            self.assertIn("the disk is away", rows[1]["why"])
            self.assertEqual(sum(tree.exists() for tree in trees), 1)

    def test_the_command_removes_nothing_without_yes(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            tree, file = self._merged(repo, "done"), str(root / "plan.json")
            _write(root / "other.json", "{}")

            def run(*words: str) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    return main(["worktree", *words]), out.getvalue()

            self.assertEqual(run("take", "5", "--by", "me", "--repo", str(repo))[0], 0)
            self.assertIn("1 folder(s) can go", run("preview", file, "--repo", str(repo))[1])
            self.assertEqual(run("retire", file)[0], 2)
            self.assertTrue(tree.is_dir())
            self.assertEqual(run("retire", str(root / "other.json"), "--yes")[0], 2)
            code, text = run("retire", file, "--yes")
            self.assertEqual((code, tree.exists()), (0, False), text)
            code, text = run("retire", file, "--yes")
            self.assertEqual(code, 1)
            self.assertIn("no tree of this repository any more", text)


if __name__ == "__main__":
    unittest.main()

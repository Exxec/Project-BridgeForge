"""`roadmap-next`: an item is offered only when nothing it names is unfinished and nobody has it (ROADMAP-3 122.1)."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import roadmap_next
from bridgeforge.cli import main
from tests import test_worktrees
from tests.support import resolved_temp_dir, write_text as _write

git = test_worktrees.git
ROADMAP = """# Roadmap

**201. First things.**

- 201.1 (S) **Finished.** Text.
  Status: DONE 2026-12-01 (#1)
- 201.2 (S) **Free.** Uses 201.1 and 40 files, needs 15% less.
  Status: OPEN
- 201.3 (S) **Held back.** Extends 201.2 and 202.
  Built 2026-12-01: this line reports, and names 201.4.
  Status: OPEN
- 201.4 (S) **With a gate.** Start it when the owner said so.
  Status: OPEN
- 201.5 (S) **Seen live.** Text.
  Status: NEEDS-LIVE (one run)
- 201.6 (S) **Put away.** Text.
  Status: PARKED (owner 2026-12-01)

**202. Second things.**

- 202.1 (S) **After a whole item.** Uses 203.
  Status: OPEN

**203. All done.**

- 203.1 (S) **Also finished.** Text.
  Status: CLOSED (not needed)
"""


class RoadmapNextTests(unittest.TestCase):
    def repository(self, root: Path) -> Path:
        maker = test_worktrees.WorktreeTests()
        repo = maker.repository(root)
        _write(repo / "ROADMAP-3.md", ROADMAP)
        _write(repo / "tests" / "test_one.py", "")
        maker.commit(repo, "two.txt")
        git(repo, "push", "-q")
        return repo

    def commit(self, tree: Path, name: str, subject: str) -> None:
        _write(tree / name, f"{tree.name} {name}")
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", subject)

    def tree(self, repo: Path, branch: str, start: str = "main") -> Path:
        folder = repo.parent / branch.replace("/", "-")
        git(repo, "worktree", "add", "-q", "-b", branch, str(folder), start)
        return folder

    def places(self, repo: Path) -> dict[str, str | None]:
        return {item_id: item["place"] for item_id, item in roadmap_next.plan(repo, repo / "ROADMAP-3.md")["items"].items()}

    def test_what_is_open_waits_or_can_start(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.assertEqual(self.places(repo), {"201.1": None, "201.2": "CAN START", "201.3": "WAITS FOR ITEMS", "201.4": "CAN START", "201.5": "WAITS", "201.6": "WAITS",
                                                 "202.1": "CAN START", "203.1": None})

    def test_only_the_task_is_read_for_names_and_gates_not_the_report(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "ROADMAP-3.md", ROADMAP)
            items = roadmap_next.read_items(root / "ROADMAP-3.md")[0]
            self.assertEqual(items["201.3"]["names"], ["201.2", "202"])
            self.assertEqual({item_id for item_id, item in items.items() if item["gate"]}, {"201.4"})

    def test_a_finished_item_in_the_archive_is_not_waited_for(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "ROADMAP-3.md", ROADMAP.replace("Uses 203.", "Uses 199.1 and 198.1."))
            _write(root / "docs" / "archive" / "ROADMAP-3-done.md", "**199. Old.**\n\n- 199.1 (S) **Old.** Text.\n  Status: DONE 2026-01-01 (#2)\n")
            self.assertEqual(roadmap_next.read_items(root / "ROADMAP-3.md")[0]["202.1"]["names"], [])

    def test_a_roadmap_that_does_not_read_cleanly_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "ROADMAP-3.md", ROADMAP.replace("NEEDS-LIVE (one run)", "ALMOST"))
            with self.assertRaisesRegex(ValueError, "roadmap-lint"):
                roadmap_next.read_items(root / "ROADMAP-3.md")[0]

    def test_a_branch_name_a_commit_or_a_note_puts_an_item_under_way(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.commit(self.tree(repo, "feat/201-2-free"), "a.py", "something")
            self.commit(self.tree(repo, "other"), "b.py", "Add item 201.4: a thing")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["worktree", "take", "202.1", "--by", "somebody", "--repo", str(repo)]), 0)
            places = self.places(repo)
            self.assertEqual({item_id for item_id, place in places.items() if place == "UNDER WAY"}, {"201.2", "201.4", "202.1"})

    def test_an_empty_worktree_is_no_work(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.tree(repo, "feat/201-2-free")
            self.assertEqual(self.places(repo)["201.2"], "CAN START")
            _write(root / "feat-201-2-free" / "new.py", "begun")
            self.assertEqual(self.places(repo)["201.2"], "UNDER WAY")

    def test_two_trees_that_change_one_file_are_named_and_a_branch_on_a_branch_is_not(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            one, two = self.tree(repo, "one"), self.tree(repo, "two")
            self.commit(one, "same.py", "x")
            self.commit(two, "same.py", "x")
            above = self.tree(repo, "above", "one")
            self.commit(above, "same2.py", "x")
            clashes = {tuple(sorted(Path(tree).name for tree in clash["trees"])): clash["files"] for clash in roadmap_next.plan(repo, repo / "ROADMAP-3.md")["overlaps"]}
            self.assertEqual(clashes, {("one", "two"): ["same.py"], ("above", "two"): ["same.py"]})
            _write(one / "same2.py", "not committed below")
            clashes = {tuple(sorted(Path(tree).name for tree in clash["trees"])): clash["files"] for clash in roadmap_next.plan(repo, repo / "ROADMAP-3.md")["overlaps"]}
            self.assertEqual(clashes[("above", "one")], ["same2.py"])

    def said(self, repo: Path, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["roadmap-next", *words, "--repo", str(repo)])
        return code, out.getvalue()

    def test_work_in_a_branch_without_a_folder_is_under_way(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            for branch, subject in (("feat/201-2-free", "begun"), ("plain", "Add item 201.4: a thing")):
                tree = self.tree(repo, branch)
                self.commit(tree, "a.py", subject)
                git(tree, "push", "-q", "origin", "HEAD")
            git(repo, "worktree", "remove", str(root / "feat-201-2-free"))
            git(repo, "worktree", "remove", str(root / "plain"))
            git(repo, "branch", "-q", "-D", "plain")  # as another PC left it: only on GitHub
            self.commit(self.tree(repo, "feat/201-2-more", "feat/201-2-free"), "b.py", "more")
            git(repo, "worktree", "remove", str(root / "feat-201-2-more"))
            self.assertEqual([self.places(repo)[item_id] for item_id in ("201.2", "201.4")], ["UNDER WAY"] * 2)
            text = self.said(repo)[1]
            self.assertIn("201.2: branch feat/201-2-more, no folder here, 2 commit(s)", text)
            self.assertNotIn("feat/201-2-free,", text)  # what the later one is built on
            self.assertIn("branch origin/plain", self.said(repo, "201.4")[1])

    def test_a_whole_item_takes_its_parts(self) -> None:
        for branch, subject in (("feat/201-things", "begun"), ("x", "Add item 201: things")):
            with self.subTest(branch), resolved_temp_dir() as root:
                repo = self.repository(root)
                self.commit(self.tree(repo, branch), "a.py", subject)
                self.assertEqual([self.places(repo)[item_id] for item_id in ("201.2", "201.4", "202.1")], ["UNDER WAY", "UNDER WAY", "CAN START"])
                self.assertIn("Under way in", self.said(repo, "201.2")[1])

    def test_the_main_checkout_counts_and_its_loose_files_are_said_to_be_unseen(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            git(repo, "switch", "-q", "-c", "feat/201-2-free")
            self.commit(repo, "a.py", "begun")
            code, text = self.said(repo, "201.2")
            self.assertEqual(code, 0)
            self.assertIn("UNDER WAY", text)
            self.assertIn("not committed were not looked at", text)

    def test_what_the_main_branch_has_finished_is_not_offered(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            old = git(repo, "rev-parse", "HEAD").strip()
            _write(repo / "ROADMAP-3.md", ROADMAP.replace("needs 15% less.\n  Status: OPEN", "needs 15% less.\n  Status: DONE 2026-12-02 (#3)"))
            git(repo, "commit", "-qam", "done")
            git(repo, "push", "-q")
            git(repo, "reset", "-q", "--hard", old)
            self.assertIsNone(self.places(repo)["201.2"])
            self.assertIn("201.2 is DONE in the main branch; this checkout is older", self.said(repo)[1])

    def test_without_a_known_main_branch_it_gives_no_answer(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            git(repo, "remote", "remove", "origin")
            code, text = self.said(repo)
            self.assertEqual(code, 2)
            self.assertIn("no remote default branch", text)

    def test_a_git_that_does_not_end_is_no_traceback(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            with mock.patch.object(roadmap_next, "listed", side_effect=subprocess.TimeoutExpired("git", 120)):
                self.assertEqual(self.said(repo)[0], 2)

    def test_names_and_gates_wherever_they_are_said(self) -> None:
        ids = ["201", "202", "203", "201.1", "201.2", "201.3", "201.4"]
        for text, names in (("Uses 201.2-201.4.", ["201.2", "201.3", "201.4"]), ("Uses 201.2-4.", ["201.2", "201.3", "201.4"]), ("Uses 201-203.", ["201", "202", "203"]), ("On 2026-12-29, 201 battles.", ["201"]), ("201.2 and 201.", ["201", "201.2"])):
            with self.subTest(text):
                self.assertEqual(roadmap_next.named_in(text, "300.1", ids), names)
        with resolved_temp_dir() as root:
            _write(root / "ROADMAP-3.md", ROADMAP.replace("**202. Second things.**", "**202. Second things.** Only after 201.4, and the owner approves.")
                   .replace("Uses 203.\n  Status: OPEN", "Uses 203.\n  Done when 201.2 passes.\n  Part two extends 201.3.\n  Status: OPEN (after 201.5)"))
            item = roadmap_next.read_items(root / "ROADMAP-3.md")[0]["202.1"]
            self.assertEqual((item["names"], item["gate"], item["parent_names"], item["parent_gate"]), (["201.2", "201.3", "201.5"], False, ["201.4"], True))
            self.assertIn("its parent speaks of the owner", roadmap_next._notes(item))

    def test_a_tree_that_cannot_be_looked_at_keeps_its_item(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            pointer = self.tree(repo, "feat/201-2-free") / ".git"
            pointer.unlink()  # git hides it on Windows, and a hidden file cannot be opened for writing
            _write(pointer, "gitdir: nowhere\n")
            self.assertEqual(self.places(repo)["201.2"], "UNDER WAY")
            code, text = self.said(repo, "201.2")
            self.assertEqual(code, 2)
            self.assertRegex(text, "could not be looked at|its folder is gone")
            self.assertNotIn("To take it", text)

    def test_the_command(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            _write(repo / "bridgeforge" / "one.py", "")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "code")
            git(repo, "push", "-q")
            tree = self.tree(repo, "feat/201-2-free")
            _write(tree / "bridgeforge" / "one.py", "changed")
            _write(tree / "tests" / "test_new.py", "")  # only there

            def said(*words: str) -> tuple[int, str]:
                return self.said(repo, *words)

            code, text = said()
            self.assertEqual(code, 0)
            for part in ("201.2: ", "202.1 After a whole item", "201.3 Held back: 201.2, 202", "speaks of the owner", "201.5 Seen live: NEEDS-LIVE one run", "Parked by the owner: 201.6"):
                self.assertIn(part, text)
            code, text = said("201.2")
            self.assertEqual(code, 0)
            self.assertIn("not committed: bridgeforge/one.py", text)
            self.assertIn("tests.test_new", text)
            self.assertIn("tests.test_one", text)
            self.assertIn("worktree take 201.4 --by", said("201.4")[1])
            self.assertEqual(json.loads(said("--json")[1])["mode"], "ROADMAP_NEXT")
            self.assertEqual(list(json.loads(said("201.4", "--json")[1])["items"]), ["201.4"])
            self.assertEqual(said("999.9")[0], 2)


if __name__ == "__main__":
    unittest.main()

"""`suite-sync`: a clone is moved only when it is merely behind, clean and in nobody's hands (ROADMAP-3 120.1)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import suite_sync as ss
from bridgeforge.cli import main
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import link_dir, resolved_temp_dir, write_text as _write

git = made_there.git
SPW, GO = "Exxec/SPW", "Exxec/Project-Go"


class SuiteSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.there = self.root / "github.com" / "Exxec"  # an address that ends as GitHub's does
        self.here = self.root / "here"
        self.here.mkdir()
        self.there.mkdir(parents=True)
        self.author = self.root / "author"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(self.there / "SPW.git"))
        git(self.root, "clone", "-q", str(self.there / "SPW.git"), str(self.author))
        git(self.author, "switch", "-q", "-c", "main")
        self.commit(self.author, "one.txt", push=True)

    def commit(self, tree: Path, name: str, push: bool = False) -> None:
        _write(tree / name, f"{tree.name} {name}")
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", name)
        if push:
            git(tree, "push", "-q", "-u", "origin", "HEAD")

    def clone(self, name: str) -> Path:
        git(self.root, "clone", "-q", (self.there / "SPW.git").as_posix(), str(self.here / name))
        return self.here / name

    def sync(self, *folders: Path, running: list[dict] | None = None, **how: object) -> dict[str, dict]:
        self.found = ss.sync(list(folders) or [self.here], running=running or [], **how)  # type: ignore[arg-type]
        return {Path(row["path"]).name: row for row in self.found["clones"]}

    def test_only_a_clean_clone_that_is_merely_behind_is_moved(self) -> None:
        names = ("behind", "changed", "new", "ahead", "diverged", "detached", "alone", "half", "in use", "current")
        clones = {name: self.clone(name) for name in names}
        self.commit(clones["ahead"], "mine.txt")
        self.commit(clones["diverged"], "mine.txt")
        git(clones["detached"], "switch", "-q", "--detach")
        git(clones["alone"], "switch", "-q", "-c", "alone")
        self.commit(self.author, "two.txt", push=True)
        git(clones["current"], "pull", "-q")
        _write(clones["changed"] / "one.txt", "other")
        _write(clones["new"] / "note.txt", "new")
        _write(clones["half"] / ".git" / "MERGE_HEAD", "")
        running = [{"name": "java.exe (1)", "places": [str(clones["in use"] / "In operation" / "rig")]}]
        before = {name: git(clone, "rev-parse", "HEAD") for name, clone in clones.items()}
        rows = self.sync(move=True, running=running)
        self.assertEqual({name for name, clone in clones.items() if git(clone, "rev-parse", "HEAD") != before[name]}, {"behind"})
        self.assertEqual((rows["behind"]["state"], rows["behind"]["note"]), (ss.CURRENT, "moved 1 commit(s) forward"))
        self.assertEqual({name: rows[name]["state"] for name in names[3:7]}, {"ahead": ss.DIVERGED, "diverged": ss.DIVERGED, "detached": ss.DETACHED, "alone": ss.NO_UPSTREAM})
        for name, why in (("changed", "1 changed"), ("new", "1 new"), ("half", "MERGE_HEAD"), ("in use", "java.exe (1)")):
            with self.subTest(name):
                self.assertEqual(rows[name]["state"], ss.BEHIND)
                self.assertIn(why, rows[name]["note"])

    def test_a_file_git_ignores_is_not_written_over(self) -> None:
        _write(self.author / ".gitignore", "local.txt\n")
        self.commit(self.author, "a.txt", push=True)
        clone = self.clone("a")
        _write(clone / "local.txt", "the only copy")
        _write(self.author / "local.txt", "from GitHub")
        git(self.author, "add", "-f", "local.txt")
        git(self.author, "commit", "-qm", "now kept")
        git(self.author, "push", "-q")
        row = self.sync(move=True)["a"]
        self.assertIn("could not be moved", row["note"])
        self.assertEqual((clone / "local.txt").read_text(encoding="utf-8"), "the only copy")

    def test_another_branch_than_main_is_left_to_whoever_works_on_it(self) -> None:
        git(self.author, "push", "-q", "origin", "main:feature")
        clone = self.clone("a")
        git(clone, "switch", "-q", "feature")
        self.commit(self.author, "two.txt")
        git(self.author, "push", "-q", "origin", "main:feature")
        row = self.sync(move=True)["a"]
        self.assertEqual(row["state"], ss.BEHIND)
        self.assertIn("not the main one", row["note"])

    def test_without_asking_it_says_as_of_when(self) -> None:
        clone = self.clone("a")
        self.commit(self.author, "two.txt", push=True)
        self.assertEqual(self.sync()["a"]["state"], ss.CURRENT)
        self.assertIn("as fetched when it was cloned", "\n".join(ss.lines_of_report(self.found)))
        self.assertEqual(self.sync(ask=True)["a"]["behind"], 1)
        self.assertNotIn("as fetched", "\n".join(ss.lines_of_report(self.found)))
        self.assertFalse((clone / "two.txt").exists())

    def test_what_cannot_be_asked_is_offline_and_not_moved(self) -> None:
        clone = self.clone("a")
        self.commit(self.author, "two.txt", push=True)
        git(clone, "fetch", "-q")
        (self.there / "SPW.git").rename(self.there / "away.git")
        row = self.sync(move=True)["a"]
        self.assertEqual((row["state"], row["note"]), (ss.BEHIND, "not moved: GitHub could not be asked"))
        self.assertIn("OFFLINE", "\n".join(ss.lines_of_report(self.found)))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["suite-sync", "--fetch", "--in", str(self.here)]), 2)

    def test_a_branch_beside_the_main_one_is_told_how_far_main_is(self) -> None:
        clone = self.clone("a")
        git(clone, "switch", "-q", "-c", "feature")
        git(clone, "push", "-q", "-u", "origin", "feature")
        self.commit(self.author, "two.txt", push=True)
        row = self.sync(ask=True)["a"]
        self.assertEqual((row["state"], row["behind_main"]), (ss.CURRENT, 1))
        self.assertIn("1 behind origin/main", "\n".join(ss.lines_of_report(self.found)))
        git(self.author, "push", "-q", "origin", ":feature")
        git(clone, "fetch", "-q", "--prune")
        row = self.sync()["a"]
        self.assertEqual(row["state"], ss.NO_UPSTREAM)
        self.assertIn("is gone", row["note"])

    def test_missing_and_several_go_by_the_origin_and_not_by_the_name(self) -> None:
        self.clone("Project-Go")
        self.clone("b")
        git(self.root, "init", "-q", str(self.here / "SPW"))  # no origin at all
        git(self.here / "b", "worktree", "add", "-q", "--detach", str(self.here / "tree"))
        link_dir(self.here, self.root / "same")
        rows = self.sync(self.here, self.root / "same", self.root / "none")
        self.assertEqual(set(rows), {"Project-Go", "b"})  # neither the worktree nor the same folder through a link
        self.assertEqual(rows["b"]["worktrees"], 1)
        self.assertEqual(self.found["several"], [SPW])
        self.assertIn(GO, self.found["missing"])
        self.assertEqual(len(self.found["unread"]), 1)

    def test_the_pull_requests_and_who_cannot_be_asked(self) -> None:
        def runner(command: list[str], *_more: object, **_named: object) -> subprocess.CompletedProcess[str]:
            repo = command[command.index("-R") + 1]
            if repo == GO:
                return subprocess.CompletedProcess(command, 1, "", "no access")
            return subprocess.CompletedProcess(command, 0, json.dumps([{"number": 7, "title": "A thing", "headRefName": "x", "isDraft": True}] if repo == SPW else []), "")

        self.sync(prs=runner)
        text = "\n".join(ss.lines_of_report(self.found))
        self.assertIn("SPW #7 A thing [x, draft]", text)
        self.assertIn("Project-Go: its pull requests could not be read", text)

    def test_a_branch_open_in_a_second_worktree_is_not_moved_under_it(self) -> None:
        clone = self.clone("a")
        git(clone, "worktree", "add", "-q", "--force", str(self.root / "second"), "main")
        self.commit(self.author, "two.txt", push=True)
        before = git(clone, "rev-parse", "HEAD")
        row = self.sync(move=True)["a"]
        self.assertIn("is checked out in", row["note"])
        self.assertEqual(git(clone, "rev-parse", "HEAD"), before)

    def test_a_clone_git_cannot_read_is_not_a_missing_one(self) -> None:
        _write(self.clone("a") / ".git" / "config", "[remote")
        self.assertEqual(self.sync(), {})
        self.assertEqual(len(self.found["unread"]), 1)

    def test_a_failed_fetch_leaves_no_time(self) -> None:
        self.clone("a")
        self.sync(ask=True)
        first = self.sync()["a"]["fetched"]
        self.assertIsNotNone(first)
        mark = self.here / "a" / ".git" / ss.OUR_FETCH
        os.utime(mark, (0, 0))
        (self.there / "SPW.git").rename(self.there / "away.git")
        self.assertTrue(self.sync(ask=True)["a"]["fetched"].startswith("1970"))
        _write(self.here / "a" / ".git" / "FETCH_HEAD", "")  # what git leaves of a fetch that failed
        self.assertTrue(self.sync()["a"]["fetched"].startswith("1970"))

    def test_a_branch_deleted_on_github_is_not_up_to_date(self) -> None:
        clone = self.clone("a")
        git(clone, "switch", "-q", "-c", "feature")
        git(clone, "push", "-q", "-u", "origin", "feature")
        git(self.author, "push", "-q", "origin", ":feature")
        row = self.sync(ask=True)["a"]
        self.assertEqual((row["state"], row["note"]), (ss.NO_UPSTREAM, "the branch it followed, origin/feature, is gone on GitHub"))

    def test_a_name_in_an_address_is_not_printed(self) -> None:
        with mock.patch.object(ss, "git_of", side_effect=ValueError("no access to https://somebody:secret@github.com/x")):
            self.assertEqual(ss.fetch(self.here), "no access to https://github.com/x")

    def test_no_hook_of_the_clone_runs(self) -> None:
        clone = self.clone("a")
        hook = clone / ".git/hooks/post-merge"
        _write(hook, "#!/bin/sh\ntouch ran\n")
        hook.chmod(0o755)
        self.commit(self.author, "two.txt", push=True)
        self.assertIn("moved 1", self.sync(move=True)["a"]["note"])
        self.assertFalse((clone / "ran").exists())

    def test_the_shell_that_calls_does_not_hold_its_clone_back(self) -> None:
        names = [f"python ({os.getpid()})", f"bash ({os.getppid()})", "java.exe (999999999)"]
        with mock.patch.object(ss, "programs", return_value=[{"name": name, "places": []} for name in names]):
            self.assertEqual([program["name"] for program in ss._others()], names[2:])


if __name__ == "__main__":
    unittest.main()

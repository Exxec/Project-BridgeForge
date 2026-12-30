"""`suite-start` and `suite-finish`: a handoff says what was left, and the next session sees whether it is still so (ROADMAP-3 120.2)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from bridgeforge import suite_session as ss
from bridgeforge.cli import main
from tests import test_roadmap_next as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
MOMENT = datetime(2026, 12, 30, 5, 0, tzinfo=timezone.utc)


class SuiteSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.maker = made_there.RoadmapNextTests()
        self.repo, self.state = self.maker.repository(self.root), self.root / "state"
        self.tree = self.maker.tree(self.repo, "feat/201-2-free")
        self.maker.commit(self.tree, "bridgeforge/a.py", "begun")

    def finish(self, **changed: object) -> dict:
        words: dict = {"next_step": "write the test", "evidence": ["3 tests OK"], "pending": ["the suite"], "now": MOMENT, **changed}
        return ss.finish(self.repo, self.state, **words)

    def compared(self) -> dict:
        path, note = ss.newest(self.state) or (None, {})
        left = next(tree for tree in note["trees"] if tree["path"] == self.tree.as_posix())
        return ss.compare(self.repo, left, "refs/remotes/origin/main")

    def test_what_was_left_is_told_from_what_moved(self) -> None:
        _write(self.tree / "draft.py", "half")
        self.finish()
        self.assertEqual(self.compared()["state"], ss.AS_LEFT)
        _write(self.tree / "draft.py", "other")
        self.assertEqual((self.compared()["state"], self.compared()["note"]), (ss.CHANGED, "file(s) differ: draft.py"))
        self.maker.commit(self.tree, "more.py", "more")
        self.assertEqual(self.compared()["state"], ss.MOVED_ON)
        self.assertIn("1 new commit(s)", self.compared()["note"])
        git(self.tree, "reset", "-q", "--hard", "HEAD~2")
        self.assertEqual(self.compared()["state"], ss.CHANGED)
        self.assertIn("1 commit(s) of then are not in it", self.compared()["note"])

    def test_a_folder_that_is_gone_is_finished_only_when_main_has_it(self) -> None:
        self.finish()
        git(self.repo, "worktree", "remove", str(self.tree))
        self.assertEqual(self.compared()["state"], ss.GONE)
        git(self.repo, "push", "-q", "origin", "feat/201-2-free:main")
        self.assertEqual(self.compared()["state"], ss.IN_MAIN)

    def test_a_deleted_file_and_a_tree_nobody_could_read(self) -> None:
        (self.tree / "one.txt").unlink()
        self.finish()
        self.assertEqual(self.compared()["state"], ss.AS_LEFT)
        note = json.loads(next((self.state / ss.FOLDER).glob("*.json")).read_text(encoding="utf-8"))
        left = {**next(tree for tree in note["trees"] if tree["loose"]), "problem": "could not be looked at"}
        self.assertEqual(ss.compare(self.repo, left, "refs/remotes/origin/main")["state"], ss.UNREAD)

    def test_the_open_ends_are_named_and_the_note_is_written_all_the_same(self) -> None:
        _write(self.tree / "draft.py", "half")
        note = self.finish()
        said = "\n".join(note["open_ends"][self.tree.as_posix()])
        for part in ("1 file(s) not committed", "1 commit(s) only on this machine", "not reviewed as it is now: bridgeforge/a.py"):
            self.assertIn(part, said)
        self.assertIn("no recorded run", "\n".join(note["open_ends"][str(self.repo)]))
        self.assertIn("ROADMAP_BOARD.md is stale", "\n".join(note["open_ends"][str(self.repo)]))
        with self.assertRaisesRegex(ss.HandoffError, "there already"):
            self.finish()
        with self.assertRaisesRegex(ss.HandoffError, "--next"):
            self.finish(next_step=" ")

    def test_a_contract_another_project_reads_is_an_open_end(self) -> None:
        self.assertIn("SPW uses the gene contract", "\n".join(ss._downstream(self.tree, ["docs/contracts/gene/CONTRACT.json"])))
        self.assertEqual(ss._downstream(self.tree, ["docs/other.md"]), [])

    def _start(self) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch("bridgeforge.paths.state_dir", return_value=self.state), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(ss, "_live_lines", return_value=["live"]), mock.patch.object(ss, "_clone_lines", return_value=["clones"]), mock.patch.object(ss, "_owner_lines", return_value=["owner"]):
            code = main(["suite-start", "--repo", str(self.repo)])
        return code, out.getvalue()

    def test_the_page_quotes_the_note_and_a_damaged_one_is_not_replaced_by_an_older(self) -> None:
        self.assertIn("No handoff was left", self._start()[1])
        self.finish()
        code, text = self._start()
        self.assertEqual(code, 0, text)
        for part in ("next: write the test", "evidence: 3 tests OK", "pending: the suite", f"{ss.AS_LEFT}   201.2", "1 item(s) under way (201.2)", "processors"):
            self.assertIn(part, text)
        _write(self.state / ss.FOLDER / "20261231T000000Z.json", "{")
        code, text = self._start()
        self.assertEqual(code, 2)
        self.assertIn("the handoff could not be read", text)
        self.assertNotIn("write the test", text)
        self.assertIn("under way", text)

    def test_the_finish_command(self) -> None:
        out = io.StringIO()
        with mock.patch("bridgeforge.paths.state_dir", return_value=self.state), contextlib.redirect_stdout(out):
            self.assertEqual(main(["suite-finish", "--next", "go on", "--repo", str(self.repo)]), 1)
        self.assertIn("written: ", out.getvalue())
        self.assertEqual(len(list((self.state / ss.FOLDER).glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()

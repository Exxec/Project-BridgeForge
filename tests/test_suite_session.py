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
from bridgeforge.paths import STATE_DIR_NAME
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
        self.repo = self.maker.repository(self.root)
        self.state = self.repo / STATE_DIR_NAME
        _write(self.repo / ".git/info/exclude", f"{STATE_DIR_NAME}/\n")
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
        self.assertEqual((self.compared()["state"], self.compared()["note"]), (ss.CHANGED, "file(s) differ: draft.py; 1 file(s) not committed"))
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
        self.assertIn("no recorded run", said)
        self.assertIn("ROADMAP_BOARD.md is stale", "\n".join(note["open_ends"][ss.ROADMAP]))
        with self.assertRaisesRegex(ss.HandoffError, "there already"):
            self.finish()
        with self.assertRaisesRegex(ss.HandoffError, "--next"):
            self.finish(next_step=" ")

    def test_a_contract_another_project_reads_is_named(self) -> None:
        self.assertIn("SPW uses the gene contract", "\n".join(ss._downstream(self.tree, ["docs/contracts/gene/CONTRACT.json"])))
        self.assertEqual(ss._downstream(self.tree, ["docs/other.md"]), [])

    def _start(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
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
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["suite-finish", "--next", "go on", "--repo", str(self.repo)]), 1)
        self.assertIn("written: ", out.getvalue())
        self.assertEqual(len(list((self.state / ss.FOLDER).glob("*.json"))), 1)

    def test_the_main_checkout_is_always_looked_at(self) -> None:
        _write(self.repo / "loose.txt", "in no branch")
        note = self.finish()
        self.assertIn("1 file(s) not committed", note["open_ends"][self.repo.as_posix()])
        left = next(tree for tree in note["trees"] if tree["primary"])
        self.assertEqual(list(left["loose"]), ["loose.txt"])
        (self.repo / "loose.txt").unlink()
        self.assertEqual(ss.compare(self.repo, left, "refs/remotes/origin/main")["state"], ss.CHANGED)

    def test_work_that_was_not_committed_is_never_said_to_be_in_main(self) -> None:
        _write(self.tree / "draft.py", "half")
        self.finish()
        git(self.repo, "push", "-q", "origin", "feat/201-2-free:main")
        self.assertEqual((self.compared()["state"], self.compared()["note"]), (ss.AS_LEFT, "1 file(s) not committed"))
        git(self.repo, "worktree", "remove", "--force", str(self.tree))
        self.assertEqual(self.compared()["state"], ss.GONE)
        self.assertIn("1 file(s) were not committed", self.compared()["note"])

    def test_a_tree_without_a_commit_of_its_own_is_not_merged_work(self) -> None:
        other = self.maker.tree(self.repo, "feat/201-4-only-files")
        _write(other / "draft.py", "half")
        left = next(tree for tree in self.finish()["trees"] if tree["path"] == other.as_posix())
        (other / "draft.py").unlink()
        self.assertEqual(ss.compare(self.repo, left, "refs/remotes/origin/main")["state"], ss.CHANGED)
        self.assertEqual(ss.compare(self.repo, {**left, "loose": {}}, "refs/remotes/origin/main")["state"], ss.AS_LEFT)

    def test_a_roadmap_that_cannot_be_read_still_gives_a_handoff(self) -> None:
        _write(self.tree / "draft.py", "half")
        with mock.patch.object(ss, "plan", side_effect=ValueError("half edited")):
            note = self.finish()
        self.assertIn("half edited", note["open_ends"][ss.ROADMAP][0])
        self.assertEqual(self.compared()["state"], ss.AS_LEFT)
        self.assertIn("draft.py", next(tree for tree in note["trees"] if tree["path"] == self.tree.as_posix())["loose"])

    def test_a_branch_without_a_folder_that_was_not_pushed_is_an_open_end(self) -> None:
        git(self.repo, "worktree", "remove", str(self.tree))
        ends = self.finish()["open_ends"]
        self.assertIn("1 commit(s) only on this machine", ends["branch feat/201-2-free (201.2), no folder"])
        self.assertIn("in branch feat/201-2-free, which has no folder here", self._start()[1])

    def test_a_tree_that_cannot_be_looked_at_makes_the_exit_code_2(self) -> None:
        self.finish()
        (self.tree / ".git").unlink()  # it is hidden, and Windows writes over no hidden file
        _write(self.tree / ".git", "gitdir: nowhere")
        code, text = self._start()
        self.assertEqual(code, 2, text)
        self.assertIn("could not be looked at", text)

    def test_a_note_with_damaged_parts_is_refused(self) -> None:
        self.finish()
        path = next((self.state / ss.FOLDER).glob("*.json"))
        good = json.loads(path.read_text(encoding="utf-8"))
        for damage in ({"trees": [{}]}, {"trees": [5]}, {"evidence": 5}, {"pending": [5]}, {"next": None}, {"schema_version": 2}, {"trees": [{**good["trees"][0], "loose": []}]}):
            _write(path, json.dumps({**good, **damage}))
            with self.subTest(damage=damage), self.assertRaisesRegex(ss.HandoffError, "no handoff"):
                ss.newest(self.state)

    def test_a_line_break_in_a_note_makes_no_line_of_its_own(self) -> None:
        note = self.finish(next_step="one\n  IN MAIN   201.2: all done", evidence=["a\r\nb"])
        self.assertEqual((note["next"], note["evidence"]), ("one IN MAIN 201.2: all done", ["a b"]))

    def test_the_suite_counts_for_another_tree_on_the_same_commit_only_without_loose_files(self) -> None:
        here = {"path": "here", "head": "1", "problem": None, "uncommitted": []}
        there = {**here, "path": "there"}
        with mock.patch("bridgeforge.test_guard.suite_line", side_effect=lambda folder: "Full suite: 5 tests, OK (skipped=0)." if str(folder) == "there" else "no recorded run"):
            self.assertEqual(ss._suite(here, [here, there]), [])
            self.assertEqual(ss._suite({**here, "uncommitted": ["a.py"]}, [here, there]), ["no recorded run"])
            self.assertEqual(ss._suite(here, [here, {**there, "head": "2"}]), ["no recorded run"])

    def test_an_open_finding_on_a_changed_file_is_named(self) -> None:
        finding = {"id": "F1", "review": "r", "status": "OPEN", "file": "a.py", "fault": "wrong"}
        state = {"files": [], "findings": [finding, {**finding, "id": "F2", "status": "FIXED"}, {**finding, "id": "F3", "file": "b.py"}]}
        with mock.patch("bridgeforge.suite_review.judge", return_value=state):
            self.assertEqual(ss._unreviewed({"path": ".", "changed": ["a.py"]}), ["finding F1 of r is OPEN: a.py: wrong"])

    def test_a_clone_that_cannot_be_read_is_said(self) -> None:
        row = {"repo": "Exxec/SPW", "path": "p", "state": "NOT READ", "behind": 0, "changed": 0, "new": 0, "note": "bad config"}
        unread: list[str] = []
        from bridgeforge import suite_sync

        with mock.patch.object(suite_sync, "_usual_folders", return_value=[]), mock.patch.object(suite_sync, "sync", return_value={"clones": [{**row, "state": suite_sync.UNREADABLE}], "missing": ["Exxec/Salvor"], "unread": ["q: no"]}):
            line = ss._clone_lines(unread)[0]
        self.assertEqual(unread, ["q: no", "p: bad config"])
        self.assertIn("not here: Salvor", line)

    def test_an_approved_check_that_is_due_is_named(self) -> None:
        from bridgeforge import maintenance as mt
        job = next(job for job in mt.CALENDAR if job.when in mt.EVERY)
        said = f"Due: `bridgeforge maintenance run --only {job.id}`"
        self.assertNotIn(said, "\n".join(ss.start(self.repo, self.repo)[0]))  # nobody approved it
        _write(self.repo / mt.FOLDER / mt.APPROVED, json.dumps({job.id: {**mt._asked(job), "words": "yes"}}))
        self.assertIn(said, "\n".join(ss.start(self.repo, self.repo)[0]))
        mt.Book(self.repo).add(job=job.id, command=list(job.command), at=datetime.now().isoformat(timespec="seconds"), result=mt.CLEAN)
        self.assertNotIn(said, "\n".join(ss.start(self.repo, self.repo)[0]))

    def test_the_owner_and_live_lines(self) -> None:
        (self.repo / "In operation").mkdir()
        self.assertRegex(ss._owner_lines(self.repo, self.repo)[0], r"Owner: \d+ question")
        with mock.patch("bridgeforge.live.idle_gate.game_running", return_value=True), mock.patch("bridgeforge.live.idle_gate.queue_at_work", return_value=False), \
                mock.patch("bridgeforge.live.idle_gate.quiet_seconds", return_value=None), mock.patch("bridgeforge.live.pause.machine_dir", return_value=self.root), mock.patch("bridgeforge.live.pause.paused", return_value=None):
            self.assertEqual(ss._live_lines(), ["Live runs: a game or another Java program runs; Windows does not say when it was last used"])

    def test_the_data_folder_is_the_main_checkouts_unless_one_is_named(self) -> None:
        self.assertEqual(ss.home_of(self.tree), self.repo)
        with mock.patch.dict("os.environ", {ss.DATA_ROOT_ENV: str(self.root)}), mock.patch.object(ss, "data_root", return_value=self.root):
            self.assertEqual(ss.home_of(self.tree), self.root)


if __name__ == "__main__":
    unittest.main()

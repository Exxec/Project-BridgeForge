"""ROADMAP-3 item 101: `roadmap-board` (board, --check, --gh) and `roadmap-archive-done`."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from bridgeforge.cli import build_parser, main
from bridgeforge.roadmap_archive import finished_items, move_text
from bridgeforge.roadmap_board import gh_findings, render, run_cli
from bridgeforge.roadmap_lint import roadmap_text, violations
from bridgeforge.roadmap_status import StatusError, analyse, apply_table, read_raw
from tests.support import resolved_temp_dir

ROADMAP = """**12. A hotfix (owner 2026-12-17).** The owner asked for it.
- 12.1 **Port the four.** Approved.
  Status: NEEDS-OWNER (keep or cull the fourth)
- 12.2 (M) **Rule commands.** Body.
  Status: PR #281, #283 (review fixes)
- 12.3 **Repoint the rigs.** Body.
  Status: OPEN (remainder: mission list; (d) #284)
- 12.4 **The proof run.** Body.
  Status: NEEDS-LIVE (a run on Test1)
- 12.5 **Later.** Body.
  Status: PARKED (owner 2026-11-17: after the G series)
- 12.6 **Old work.** Body.
  Status: DONE 2026-11-20 (#200)
- 12.7 **Newer work.** Body.
  Status: DONE 2026-11-27
- 12.8 **Culled.** Body.
  Status: CLOSED (superseded by 12.7)
- 12.9 **Not yet statused.** Body.

**11. Finished (owner 2026-10-22).** Goal text.
- 11.1 **One.** Body.
  Status: DONE 2026-10-23 (#100)
  - (a) a lettered part.
- 11.2 **Two.** Body.
  Status: CLOSED (culled)

**10. Single, finished.** Text.
  Status: DONE 2026-10-01 (#90)

**9. Single, open.** Text.
  Status: OPEN
"""


def _pull(number: int, state: str, title: str, base: str = "main") -> dict:
    return {"number": number, "state": state, "title": title, "headRefName": f"branch-{number}", "baseRefName": base}


class BoardTests(unittest.TestCase):
    def test_the_board_lists_decisions_then_each_state_in_order_and_is_deterministic(self) -> None:
        board = render(ROADMAP, Path("ROADMAP-3.md"), Path("docs/ROADMAP_BOARD.md"))
        self.assertEqual(board, render(ROADMAP, Path("ROADMAP-3.md"), Path("docs/ROADMAP_BOARD.md")))
        headings = [line for line in board.splitlines() if line.startswith("## ")]
        self.assertEqual(headings, ["## Decisions needed", "## OPEN (2)", "## PR (1)", "## NEEDS-LIVE (1)", "## NEEDS-OWNER (1)",
                                    "## PARKED (1)", "## DONE (4; the latest 4 by date)", "## CLOSED (2)", "## No status yet (1)"])
        self.assertIn("- **12.1** Port the four: keep or cull the fourth", board)
        self.assertIn("- [12.2](../ROADMAP-3.md#L4) **Rule commands** #281, #283 review fixes", board)
        self.assertIn("- 12: 12.9", board)
        done = board.split("## DONE")[1].split("## CLOSED")[0]
        self.assertLess(done.index("12.7"), done.index("12.6"))  # newest first
        self.assertNotIn("Culled", board)  # CLOSED shows a count only

    def test_done_shows_only_the_latest_fifteen(self) -> None:
        subs = "".join(f"- 20.{n} **Item {n}.** Body.\n  Status: DONE 2026-10-{n:02d}\n" for n in range(1, 21))
        board = render("**20. Many.** Text.\n" + subs, Path("ROADMAP-3.md"))
        self.assertIn("## DONE (20; the latest 15 by date)", board)
        self.assertIn("[20.20]", board)
        self.assertNotIn("[20.5]", board)

    def test_check_fails_on_a_stale_board_and_passes_after_write(self) -> None:
        with resolved_temp_dir() as root:
            roadmap, board = root / "ROADMAP-3.md", root / "docs" / "ROADMAP_BOARD.md"
            roadmap.write_text(ROADMAP, encoding="utf-8")
            argv = ["roadmap-board", "--roadmap", str(roadmap), "--write", str(board)]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(argv + ["--check"]), 1)  # missing
                self.assertEqual(main(argv), 0)
                self.assertEqual(main(argv + ["--check"]), 0)
            roadmap.write_text(ROADMAP.replace("Status: OPEN\n", "Status: DONE 2026-12-18\n"), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(argv + ["--check"]), 1)
            self.assertIn("is stale", out.getvalue())


class GhTests(unittest.TestCase):
    def test_a_merged_or_closed_pr_on_an_unfinished_item_is_reported(self) -> None:
        found = gh_findings(ROADMAP, [_pull(281, "MERGED", "Fix item 12.2: x"), _pull(283, "OPEN", "Fix item 12.2: y"),
                                      _pull(284, "CLOSED", "Fix item 12.3 (d): z"), _pull(200, "MERGED", "Fix item 12.6: w")])
        self.assertIn("12.2: #281 is merged but the Status is PR: set DONE or update the remainder", found)
        self.assertIn("12.3: #284 was closed unmerged; the Status still names it", found)
        self.assertFalse([f for f in found if f.startswith("12.6")])  # DONE already
        self.assertFalse([f for f in found if "#283" in f])  # open and named

    def test_an_open_pr_naming_an_item_its_status_does_not_name_is_reported(self) -> None:
        found = gh_findings(ROADMAP, [_pull(290, "OPEN", "Add items 12.4 and 12.9: x"), _pull(284, "OPEN", "Fix items 12.3 (e), (h): y"),
                                      _pull(291, "OPEN", "docs: 12.5, no item word"), _pull(292, "OPEN", "Fix item 0.98.5a nothing")])
        self.assertEqual(found, ["12.4: open PR #290 (Add items 12.4 and 12.9: x) is not named in its Status line",
                                 "12.9: open PR #290 (Add items 12.4 and 12.9: x) is not named in its Status line"])

    def test_stray_numbers_in_a_title_name_no_item(self) -> None:
        from bridgeforge.roadmap_board import _titled_ids
        self.assertEqual(_titled_ids("Fix item 98.4 (RC10 build 3): y"), ["98.4"])
        self.assertEqual(_titled_ids("Fix items in the 2026-12 queue: x"), [])
        self.assertEqual(_titled_ids("chore: update item list for 5 mods"), [])
        self.assertEqual(_titled_ids("Fix item 82: x"), ["82"])
        self.assertEqual(_titled_ids("Fix items 94.G3 and 98.23 (e), (h): x"), ["94.G3", "98.23"])
        self.assertEqual(_titled_ids("docs: 99.4, notes"), [])

    def test_two_open_prs_naming_one_item_are_reported(self) -> None:
        roadmap = ROADMAP.replace("Status: PR #281, #283 (review fixes)", "Status: PR #281")
        found = gh_findings(roadmap, [_pull(281, "OPEN", "Fix item 12.2: a"), _pull(283, "OPEN", "Fix item 12.2: b")])
        self.assertIn("12.2: open PRs #281, #283 all name it", found)

    def test_two_open_prs_the_status_line_names_together_are_an_acknowledged_split(self) -> None:
        # 99.3 on 2026-12-18: #276 into main and #280 stacked on #279, both named in 99.3's Status line.
        found = gh_findings(ROADMAP, [_pull(281, "OPEN", "Fix item 12.2: a"), _pull(283, "OPEN", "Fix item 12.2: b")])
        self.assertEqual(found, [])
        three = [_pull(281, "OPEN", "Fix item 12.2: a"), _pull(283, "OPEN", "Fix item 12.2: b"), _pull(285, "OPEN", "Fix item 12.2: c")]
        self.assertIn("12.2: open PRs #281, #283, #285 all name it", gh_findings(ROADMAP, three))

    def test_a_title_naming_only_a_top_level_item_with_sub_items_is_an_umbrella_mention(self) -> None:
        # Item 104.3: "Fix item 99: ...", "chore: item 100, ..." named the item, not a sub-item's work; 9 has no sub-items.
        found = gh_findings(ROADMAP, [_pull(277, "OPEN", "Fix item 12: rig-doctor"), _pull(278, "OPEN", "chore: item 12, notes"),
                                      _pull(279, "OPEN", "Add items 12: board"), _pull(280, "OPEN", "Fix item 9: z")])
        self.assertEqual(found, ["9: open PR #280 (Fix item 9: z) is not named in its Status line"])

    def test_lettered_parts_are_apart_and_a_status_naming_their_prs_is_satisfied(self) -> None:
        roadmap = ROADMAP.replace("Status: OPEN (remainder: mission list; (d) #284)",
                                  "Status: OPEN (remainder: (b); (d) #283, (e)/(h) #285, (j) #281, (l) #284, (m) #286)")
        pulls = [_pull(281, "OPEN", "Fix item 12.3 (j): duel runner"), _pull(283, "OPEN", "Fix item 12.3 (d): x"),
                 _pull(284, "OPEN", "Fix item 12.3 (l): y"), _pull(285, "OPEN", "Fix items 12.3 (e), (h): z"),
                 _pull(286, "OPEN", "Fix item 12.3 (m): w")]
        self.assertEqual(gh_findings(roadmap, pulls), [])
        from bridgeforge.roadmap_board import _titled_claims
        self.assertEqual(_titled_claims("Fix items 94.G3 and 98.23 (e), (h): x"), {"94.G3": frozenset(), "98.23": frozenset("eh")})
        self.assertEqual(_titled_claims("Fix item 98.4 (RC10 build 3): y"), {"98.4": frozenset()})

    def test_the_same_lettered_part_in_two_open_prs_is_a_duplicate(self) -> None:
        found = gh_findings(ROADMAP, [_pull(284, "OPEN", "Fix item 12.3 (d): a"), _pull(287, "OPEN", "Fix items 12.3 (c), (d): b")])
        self.assertIn("12.3 (d): open PRs #284, #287 all name it", found)
        self.assertFalse([f for f in found if f.startswith("12.3 (c)")])

    def test_stacked_prs_are_one_piece_of_work_and_siblings_on_one_base_are_duplicates(self) -> None:
        pulls = [_pull(299, "OPEN", "Add item 12.1: board"), _pull(300, "OPEN", "Add item 12.1: conversion", "branch-299"),
                 _pull(301, "OPEN", "Add item 12.1: more", "branch-300"),  # three deep: 301 on 300 on 299
                 _pull(310, "OPEN", "Fix item 12.4: a", "branch-299"), _pull(311, "OPEN", "Fix item 12.4: b", "branch-299")]
        duplicates = [f for f in gh_findings(ROADMAP, pulls) if f.endswith("all name it")]
        self.assertEqual(duplicates, ["12.4: open PRs #310, #311 all name it"])

    def test_two_prs_into_main_naming_one_item_in_either_title_form_are_a_true_duplicate(self) -> None:
        # #287 and #298, 2026-12-18: the same CI fix twice.
        roadmap = ROADMAP.replace("Status: PR #281, #283 (review fixes)", "Status: PR #281")  # 100.15 named only #287
        found = gh_findings(roadmap, [_pull(281, "OPEN", "Fix item 12.2: zipfile flag bits"),
                                      _pull(283, "OPEN", "fix: translation jar rewrite clears flags (item 12.2)")])
        self.assertIn("12.2: open PRs #281, #283 all name it", found)

    def test_the_cli_prints_findings_from_an_injected_runner_and_never_writes(self) -> None:
        with resolved_temp_dir() as root:
            roadmap = root / "ROADMAP-3.md"
            roadmap.write_text(ROADMAP, encoding="utf-8")
            calls = []

            def runner(argv: list[str]) -> str:
                calls.append(argv)
                return json.dumps([_pull(281, "MERGED", "Fix item 12.2: x")])

            args = build_parser().parse_args(["roadmap-board", "--roadmap", str(roadmap), "--gh"])
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(run_cli(args, gh_runner=runner), 0)
            self.assertEqual(calls[0][:3], ["gh", "pr", "list"])
            self.assertIn("#281 is merged", out.getvalue())
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["ROADMAP-3.md"])
            with redirect_stdout(io.StringIO()):
                self.assertEqual(run_cli(args, gh_runner=lambda argv: "not json"), 1)


DEST = "docs/archive/ROADMAP-3-done.md"


class ArchiveDoneTests(unittest.TestCase):
    def test_only_items_whose_every_sub_item_is_finished_move(self) -> None:
        self.assertEqual([m.id for m in finished_items(ROADMAP, DEST)], ["11", "10"])
        # a sub-item carrying the number elsewhere (96.8 under 95's heading) keeps its item in place
        elsewhere = ROADMAP + "\n**8. Other.** Text.\n- 11.3 **Stray.** Body.\n  Status: OPEN\n"
        self.assertEqual([m.id for m in finished_items(elsewhere, DEST)], ["10"])

    def test_the_move_is_byte_identical_and_leaves_a_pointer(self) -> None:
        moves = finished_items(ROADMAP, DEST)
        source, archive = move_text(ROADMAP, None, moves, "ROADMAP-3-done", "ROADMAP-3.md")
        lines = ROADMAP.splitlines(keepends=True)
        block_11 = "".join(lines[moves[0].start:moves[0].end])
        self.assertTrue(block_11.startswith("**11. Finished") and block_11.endswith("Status: CLOSED (culled)\n"))
        self.assertIn(block_11, archive)
        self.assertIn("**10. Single, finished.** Text.\n  Status: DONE 2026-10-01 (#90)\n", archive)
        self.assertIn("**11. Finished (owner 2026-10-22)** Moved to docs/archive/ROADMAP-3-done.md (all done).\n\n**10.", source)
        self.assertEqual(source.replace(moves[0].pointer + "\n", block_11).replace(moves[1].pointer + "\n", "**10. Single, finished.** Text.\n  Status: DONE 2026-10-01 (#90)\n"), ROADMAP)
        result = analyse(source)
        self.assertEqual((result["errors"], result["unstatused"]), ([], ["12.9"]))  # a pointer needs no status
        self.assertEqual(finished_items(source, DEST), [])  # and never moves again
        again_source, again_archive = move_text(apply_table(source, {"9": "CLOSED (x)"}), archive,
                                                finished_items(apply_table(source, {"9": "CLOSED (x)"}), DEST), "x", "y")
        self.assertTrue(again_archive.startswith(archive.rstrip("\n")))
        self.assertIn("**9. Single, open.** Text.\n  Status: CLOSED (x)\n", again_archive)

    def test_a_crlf_page_moves_byte_for_byte_and_a_destination_with_spaces_is_still_a_pointer(self) -> None:
        crlf = ROADMAP.replace("\n", "\r\n")
        moves = finished_items(crlf, "docs/my archive/done.md")
        source, archive = move_text(crlf, None, moves, "done", "ROADMAP-3.md")
        self.assertNotIn("\n", source.replace("\r\n", "") + archive.replace("\r\n", ""))
        self.assertIn("**10. Single, finished.** Text.\r\n  Status: DONE 2026-10-01 (#90)\r\n", archive)
        self.assertEqual([i.kind for i in analyse(source)["items"] if i.id in ("10", "11")], ["pointer", "pointer"])

    def test_a_bold_record_after_the_sub_items_stays_but_one_in_the_items_own_text_moves(self) -> None:
        text = ROADMAP.replace("  Status: CLOSED (culled)\n", "  Status: CLOSED (culled)\n\n**Owner follow-ups 2026-10-20.** Kept.\n") \
            .replace("**10. Single, finished.** Text.\n", "**10. Single, finished.** Text.\n\n**Closed 2026-11-23.** Its own note.\n")
        moves = finished_items(text, DEST)
        source, archive = move_text(text, None, moves, "done", "ROADMAP-3.md")
        self.assertIn("**Owner follow-ups 2026-10-20.** Kept.", source)
        self.assertNotIn("Owner follow-ups", archive)
        self.assertIn("**Closed 2026-11-23.** Its own note.\n  Status: DONE 2026-10-01 (#90)\n", archive)

    def test_a_broken_move_is_refused(self) -> None:
        import bridgeforge.roadmap_archive as archive_module
        moves = finished_items(ROADMAP, DEST)
        with self.assertRaises(StatusError):
            archive_module._verify(ROADMAP, ROADMAP, "", moves, {m.id: "x\n" for m in moves})
        source, archive = move_text(ROADMAP, None, moves, "ROADMAP-3-done", "ROADMAP-3.md")
        blocks = {m.id: "".join(ROADMAP.splitlines(keepends=True)[m.start:m.end]) for m in moves}
        archive_module._verify(ROADMAP, source, archive, moves, blocks)  # the real move passes
        with self.assertRaises(StatusError):  # a source that lost a line besides the moved blocks
            archive_module._verify(ROADMAP, source.replace("- 12.9 **Not yet statused.** Body.\n", ""), archive, moves, blocks)

    def test_apply_writes_both_files_and_the_done_evidence_lint_still_sees_moved_items(self) -> None:
        legacy = "**11. Finished (owner 2026-10-22).** Goal text.\n- 11.1 **One.** Body.\n  Status: DONE 2026-10-23\n" \
                 "   11b. **Old form.** **Done.** Nothing proves it.\n"
        with resolved_temp_dir() as root:
            (root / "ROADMAP.md").write_text("1. **First.** Proposed.\n", encoding="utf-8")
            roadmap = root / "ROADMAP-2.md"
            roadmap.write_text(legacy, encoding="utf-8", newline="")
            before = {v["key"] for v in violations(roadmap_text(root / "ROADMAP.md"))}
            self.assertEqual({k.split("|")[0] for k in before}, {"11b"})
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["roadmap-archive-done", "--roadmap", str(roadmap)]), 0)
            self.assertEqual(read_raw(roadmap), legacy)  # dry run
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["roadmap-archive-done", "--roadmap", str(roadmap), "--apply"]), 0)
            done = root / "docs" / "archive" / "ROADMAP-2-done.md"
            self.assertIn(legacy, read_raw(done))
            self.assertEqual(read_raw(roadmap), "**11. Finished (owner 2026-10-22)** Moved to docs/archive/ROADMAP-2-done.md (all done).\n")
            self.assertEqual({v["key"] for v in violations(roadmap_text(root / "ROADMAP.md"))}, before)


if __name__ == "__main__":
    unittest.main()

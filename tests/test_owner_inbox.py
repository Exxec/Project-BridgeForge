"""ROADMAP-3 124.2 / 129.2: no question is lost, and an answer about another state is asked again."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import owner_inbox
from bridgeforge.cli import main
from bridgeforge.owner_inbox import FOLDER, InboxError, answer, ask, collect, park, render, waiting
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_escalation_sheet import _explanation, _rulings, _workspace

ROADMAP = "**1. A (S)**\n- 1.1 (S) **Work.** Text.\n  Status: {}\n"


class _Desk:
    def __init__(self, root: Path) -> None:
        self.root, self.state, self.queue, self.roadmap = root, root / "state", root / "ops", root / "ROADMAP.md"
        self.queue.mkdir()
        _write(self.roadmap, ROADMAP.format("OPEN"))

    def look(self, **options) -> dict:
        return collect(self.state, self.queue, self.roadmap, **options)


class QuestionTests(unittest.TestCase):
    def test_a_question_stays_until_it_is_answered(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            self.assertEqual(waiting(desk.look()), 0)
            ask(desk.state, "which-first", "Which exotic first?", recommend="the Hammerhead", evidence=["EXOTIC-CANDIDATES.md"], blocks=["Salvaged Systems"], today="2026-12-29")
            page = render(desk.look())
            for said in ("1 question(s)", "1. Which exotic first?", "Recommended: the Hammerhead", "Evidence: EXOTIC-CANDIDATES.md", "Waits for it: Salvaged Systems", "answer which-first"):
                self.assertIn(said, page)
            answer(desk.state, "which-first", "the second one")
            self.assertEqual(waiting(desk.look()), 0)

    def test_an_answer_about_a_file_that_changed_is_asked_again(self) -> None:
        with resolved_temp_dir() as root:
            desk, library = _Desk(root), root / "library.jar"
            _write(library, "one")
            ask(desk.state, "keep-it", "Keep the library?")
            answer(desk.state, "keep-it", "yes, keep it", depends_on=[str(library)], today="2026-12-29")
            self.assertEqual(waiting(desk.look()), 0)
            _write(library, "two")
            page = render(desk.look())
            self.assertIn('answered 2026-12-29 with "yes, keep it", but changed since:', page)
            self.assertIn("library.jar", page)
            answer(desk.state, "keep-it", "still yes", depends_on=[str(library)])
            self.assertEqual(waiting(desk.look()), 0)
            library.unlink()
            self.assertEqual(waiting(desk.look()), 1)

    def test_asking_again_keeps_the_earlier_answer(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            ask(desk.state, "q", "One?")
            answer(desk.state, "q", "yes", today="2026-12-01")
            self.assertEqual(ask(desk.state, "q", "Two?")["earlier"], [{"question": "One?", "answer": "yes", "answered": "2026-12-01"}])
            self.assertEqual([row["question"] for row in desk.look()["questions"]], ["Two?"])

    def test_what_cannot_be_kept_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            state = _Desk(root).state
            for attempt in (lambda: ask(state, "../x", "?"), lambda: ask(state, "q", " "), lambda: answer(state, "none", "yes"), lambda: park(state, "M", " ")):
                self.assertRaises(InboxError, attempt)
            ask(state, "q", "One?")
            self.assertRaises(InboxError, answer, state, "q", " ")
            self.assertRaises(InboxError, answer, state, "q", "yes", depends_on=[str(root / "gone")])

    def test_a_broken_question_is_named_and_hides_no_other(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            ask(desk.state, "good", "One?")
            _write(desk.state / FOLDER / "bad.json", "{ cut")
            _write(desk.state / FOLDER / "parked.json", "{ cut")
            result = desk.look()
            self.assertEqual((waiting(result), len(result["unreadable"])), (1, 2))
            self.assertIn("bad.json cannot be read", render(result))


class OtherSourceTests(unittest.TestCase):
    def test_a_roadmap_item_that_needs_the_owner(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            _write(desk.roadmap, ROADMAP.format("NEEDS-OWNER (a yes to the plan)"))
            self.assertIn("1. Roadmap 1.1: a yes to the plan", render(desk.look()))

    def test_mods_with_one_question_are_one_row_with_the_earlier_answers(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            for name in "AB":
                _workspace(desk.queue, name, _explanation(5, "one_key"))
            _rulings(desk.queue, ["accept", "accept", "accept"])
            row, = desk.look()["mods"]
            self.assertEqual((row["mods"], row["standing"]), (["A", "B"], []))  # free-text rulings suggest, they do not decide
            self.assertEqual(row["recommend"], "accept: tuning set is deliberate (3 earlier answer(s))")

    def test_a_parked_mod_is_left_out_and_counted_and_a_locked_one_is_named(self) -> None:
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            for name in "AB":
                _workspace(desk.queue, name, _explanation(5, "one_key"))
            _write(desk.queue / "LOCKED" / "reports" / "revive" / "REVIVE.json", "{ cut")
            park(desk.state, "A", "park it for now")
            result = desk.look()
            self.assertEqual(([row["mods"] for row in result["mods"]], result["parked"]), ([["B"]], ["A"]))
            self.assertIn("Not in this list: LOCKED cannot be read", render(result))
            park(desk.state, "B", "this one too")
            park(desk.state, "LOCKED", "ignore it")
            self.assertEqual((waiting(desk.look()), desk.look()["unreadable"]), (0, []))

    def test_a_decision_draft_is_previewed_and_not_applied(self) -> None:
        action = {"when": "Plan it", "type": "schedule", "file": "plan.md", "anchor": "C4", "line": "New work"}
        text = "- [x] Plan it\n- [ ] Drop it\n\n```bf-decision\n" + json.dumps({"schema": 1, "actions": [action]}) + "\n```\n"
        with resolved_temp_dir() as root:
            desk = _Desk(root)
            _write(root / "plan.md", "## C4\n")
            _write(root / "draft.md", text)
            _write(root / "broken.md", "no block")
            page = render(desk.look(drafts=[root / "draft.md", root / "broken.md"]))
            self.assertEqual((root / "plan.md").read_text(encoding="utf-8"), "## C4\n")
            self.assertEqual((root / "draft.md").read_text(encoding="utf-8"), text)
        self.assertIn("Would do: Plan it: changed", page)
        self.assertIn("Not ticked: drop it", page)
        self.assertIn("Cannot be used:", page)


class CommandTests(unittest.TestCase):
    def test_the_whole_way(self) -> None:
        with resolved_temp_dir() as root, contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()) as wrong:
            desk = _Desk(root)
            (desk.queue / "M").mkdir()
            base = ["owner-inbox", "--queue", str(desk.queue), "--roadmap", str(desk.roadmap)]
            with mock.patch.object(owner_inbox, "state_dir", return_value=desk.state):
                codes = [main([*base, *words]) for words in ([], ["ask", "q", "Go on?", "--recommend", "yes"], [], ["answer", "q", "yes"], [], ["park", "M", "later"], ["park", "N", "later"])]
        self.assertEqual(codes, [0, 0, 1, 0, 0, 0, 2])
        self.assertIn("Go on?", said.getvalue())
        self.assertIn("no workspace N", wrong.getvalue())


if __name__ == "__main__":
    unittest.main()

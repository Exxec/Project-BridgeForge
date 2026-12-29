"""A revocation takes effect, or says where it did not (ROADMAP-3 106.3 C5, and the fixer approvals of C12)."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from bridgeforge.baseline import accept_findings, mod_baseline_keys
from bridgeforge.cli import main
from bridgeforge.escalation import escalation_precedent
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, load_log, precedents, standing_answer
from bridgeforge.escalation.escalation_queue import rule
from bridgeforge.escalation.escalation_revoke import revoke_ruling
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_escalation_sheet import FINDING, _explanation, _workspace

FIXER = "variant-op-over-budget"


def _key(mod: str) -> str:
    return f"{FINDING}|data/config/settings.json|overridden:{mod}"


def _queue(root: Path, *mods: str) -> Path:
    queue = root / "In operation"
    for mod in mods:
        _workspace(queue, mod, _explanation(5, "one_key"))
    return queue


def _accepted(queue: Path, mod: str) -> set[str]:
    return mod_baseline_keys(queue / mod / "working")


def _baseline(queue: Path, mod: str) -> Path:
    return queue / mod / "working" / "reports" / "baseline.json"


class RevocationTests(unittest.TestCase):
    def test_a_ruling_with_a_unicode_line_end_in_its_reason_can_be_revoked(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            ruling = rule(queue, FINDING, accept=True, reason="as authored\u0085 see\u2028note")
            self.assertEqual({_key("A")}, _accepted(queue, "A"))
            result = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertEqual(([ruling["id"]], set()), (result["invalidated"], _accepted(queue, "A")))

    def test_a_revocation_after_a_cut_off_line_counts(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            ruling = rule(queue, FINDING, accept=True, reason="as authored")
            with (queue / RULINGS_FILE).open("ab") as log:
                log.write(b'{"date": "2026-10-01", "find')
            revoke_ruling(queue, ruling["id"], "wrong")
            self.assertIn(ruling["id"], escalation_precedent.invalid_ids(load_log(queue)))

    def test_one_unreadable_baseline_is_named_and_the_same_command_finishes_it(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B")
            ruling = rule(queue, FINDING, accept=True, reason="as authored")
            good = _baseline(queue, "A").read_bytes()
            _baseline(queue, "A").write_bytes(good[:-20])
            first = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertEqual(["A"], [item["mod"] for item in first["outstanding"]])
            self.assertIn("baseline.json", first["outstanding"][0]["why"])
            self.assertEqual(set(), _accepted(queue, "B"))
            accept_findings(queue / "B" / "working", [_key("B")], "asked again, and yes")  # B is done: its new answer stays
            _baseline(queue, "A").write_bytes(good)
            second = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertEqual((True, [], set(), {_key("B")}), (second["resumed"], second["outstanding"], _accepted(queue, "A"), _accepted(queue, "B")))
            self.assertEqual(1, sum(1 for row in load_log(queue) if row.get("revokes")))
            with self.assertRaisesRegex(ValueError, "already invalid"):
                revoke_ruling(queue, ruling["id"], "wrong")

    def test_a_revocation_logged_by_the_old_code_is_finished_but_a_newer_answer_stays(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B")
            ruling = rule(queue, FINDING, accept=True, reason="as authored")
            _baseline(queue, "B").unlink()
            accept_findings(queue / "B" / "working", [_key("B")], "a later answer")
            with (queue / RULINGS_FILE).open("a", encoding="utf-8") as log:
                log.write(json.dumps({"date": "2026-10-01", "revokes": ruling["id"], "reason": "x"}) + "\n")
            result = revoke_ruling(queue, ruling["id"], "x")
            self.assertEqual((set(), {_key("B")}), (_accepted(queue, "A"), _accepted(queue, "B")))
            self.assertIn("a later answer", " ".join(result["kept"]))

    def test_a_renamed_workspace_is_named_and_reached_with_its_new_name(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            ruling = rule(queue, FINDING, accept=True, reason="as authored")
            (queue / "A").rename(queue / "A-r2")
            first = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertEqual((["A"], ["A-r2"]), ([item["mod"] for item in first["outstanding"]], first["also_accepted_in"]))
            self.assertEqual({_key("A")}, _accepted(queue, "A-r2"))  # named, not guessed at
            with self.assertRaisesRegex(ValueError, "A-r9"):
                revoke_ruling(queue, ruling["id"], "wrong", renamed={"A": "A-r9"})
            second = revoke_ruling(queue, ruling["id"], "wrong", renamed={"A": "A-r2"})
            self.assertEqual(([], [], set()), (second["outstanding"], second["also_accepted_in"], _accepted(queue, "A-r2")))

    def test_an_archive_that_holds_the_key_is_named_and_not_changed(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "Other")
            ruling = rule(queue, FINDING, accept=True, reason="as authored", only_mods={"A"})
            archived = root / "Done" / "A Mod" / "workspace" / "baseline.json"
            _write(archived, _baseline(queue, "A").read_text(encoding="utf-8"))
            accept_findings(queue / "Other" / "working", [_key("A")], "a reason of its own")
            before = archived.read_bytes()
            result = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertEqual([str(root / "Done" / "A Mod")], result["also_accepted_in"])
            self.assertEqual((before, []), (archived.read_bytes(), result["outstanding"]))

    def test_the_same_ruling_given_again_the_same_day_stands_and_can_be_revoked(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            first = rule(queue, FINDING, accept=True, reason="as authored", today="2026-12-01")
            revoke_ruling(queue, first["id"], "wrong")
            again = rule(queue, FINDING, accept=True, reason="as authored", today="2026-12-01")
            self.assertNotEqual(first["id"], again["id"])
            self.assertNotIn(again["id"], escalation_precedent.invalid_ids(load_log(queue)))
            revoke_ruling(queue, again["id"], "wrong again")
            self.assertEqual(set(), _accepted(queue, "A"))

    def test_a_key_another_standing_ruling_accepts_stays_and_is_named(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            first = rule(queue, FINDING, accept=True, reason="one")
            second = rule(queue, FINDING, accept=True, reason="two")
            result = revoke_ruling(queue, first["id"], "wrong")
            self.assertEqual({_key("A")}, _accepted(queue, "A"))
            self.assertIn(second["id"], result["kept"][0])
            revoke_ruling(queue, second["id"], "wrong too")
            self.assertEqual(set(), _accepted(queue, "A"))

    def test_the_command_exits_1_and_names_what_is_left(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B")
            ruling = rule(queue, FINDING, accept=True, reason="as authored")
            (queue / "A").rename(queue / "A-r2")
            command = ["escalation", "revoke", str(queue), ruling["id"], "--reason", "wrong"]
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(1, main(command))
            self.assertIn("STILL ACCEPTED, A:", out.getvalue())
            self.assertIn("NOT finished", out.getvalue())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(0, main([*command, "--renamed", "A=A-r2"]))
            with redirect_stderr(io.StringIO()):
                self.assertEqual(2, main([*command, "--renamed", "A"]))


class RuleOrderTests(unittest.TestCase):
    def test_an_unreadable_baseline_refuses_the_ruling_before_any_mod_is_changed(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B")
            _write(_baseline(queue, "B"), "{")
            with self.assertRaisesRegex(ValueError, "B: .*baseline.json"):
                rule(queue, FINDING, accept=True, reason="as authored")
            self.assertEqual((set(), []), (_accepted(queue, "A"), load_log(queue)))


class FixerApprovalTests(unittest.TestCase):
    def test_approving_a_fixer_keeps_the_policy_files_other_keys(self) -> None:
        with resolved_temp_dir() as queue:
            policy = queue / "AUTOMATION_POLICY.json"
            policy.write_bytes(b"\xef\xbb\xbf" + json.dumps({"note": "mine", "approved_fixers": {"other": {"reason": "r"}}}).encode())
            rule(queue, FIXER, approve_fixer=True, reason="trim")
            data = json.loads(policy.read_text(encoding="utf-8"))
            self.assertEqual(("mine", ["other", FIXER]), (data["note"], list(data["approved_fixers"])))

    def test_a_policy_that_cannot_be_read_is_refused_and_kept(self) -> None:
        with resolved_temp_dir() as queue:
            _write(queue / "AUTOMATION_POLICY.json", "[1]")
            policy = queue / "AUTOMATION_POLICY.json"
            with self.assertRaisesRegex(ValueError, "AUTOMATION_POLICY.json"):
                rule(queue, FIXER, approve_fixer=True, reason="trim")
            self.assertEqual(("[1]", []), (policy.read_text(encoding="utf-8"), load_log(queue)))

    def test_an_approval_is_revoked_from_a_policy_with_a_byte_order_mark(self) -> None:
        with resolved_temp_dir() as queue:
            ruling = rule(queue, FIXER, approve_fixer=True, reason="trim")
            policy = queue / "AUTOMATION_POLICY.json"
            policy.write_bytes(b"\xef\xbb\xbf" + policy.read_bytes())
            revoke_ruling(queue, ruling["id"], "no")
            self.assertEqual({}, json.loads(policy.read_text(encoding="utf-8"))["approved_fixers"])

    def test_a_fixer_revoked_by_name_is_no_precedent_until_it_is_approved_again(self) -> None:
        from bridgeforge.recipe_trial import _revoked_fixers

        old = [{"date": "2026-09-29", "finding": FIXER, "ruling": "approve-fixer", "reason": "trim", "mods": []}] * 3
        with resolved_temp_dir() as queue:
            log = queue / RULINGS_FILE
            _write(log, "".join(json.dumps(row) + "\n" for row in old))
            self.assertEqual("approve-fixer", standing_answer(precedents(queue, FIXER))["answer"])
            _write(log, "".join(json.dumps(row) + "\n" for row in [*old, {"date": "2026-10-01", "revokes_fixer": FIXER, "reason": "no"}]))
            self.assertIsNone(standing_answer(precedents(queue, FIXER)))
            self.assertEqual({FIXER}, _revoked_fixers(queue))
            rule(queue, FIXER, approve_fixer=True, reason="yes after all")
            self.assertEqual([False, True, True, True], [entry["revoked"] for entry in precedents(queue, FIXER)])
            self.assertEqual(set(), _revoked_fixers(queue))


if __name__ == "__main__":
    unittest.main()

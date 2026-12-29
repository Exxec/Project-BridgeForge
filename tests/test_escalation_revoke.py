"""A revocation takes effect, or says where it did not (ROADMAP-3 106.3 C5, and the fixer approvals of C12)."""
from __future__ import annotations

import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.baseline import accept_findings, mod_baseline_keys
from bridgeforge.cli import main
from bridgeforge.escalation import escalation_precedent, escalation_revoke
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, load_log, precedents, standing_answer
from bridgeforge.escalation.escalation_queue import rule
from bridgeforge.escalation.escalation_revoke import revocation_text, revoke_ruling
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
            self.assertEqual((["A"], ["A-r2"]), ([item["mod"] for item in first["outstanding"]], [place["place"] for place in first["also_accepted_in"]]))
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
            self.assertEqual([("Other", False, ["a reason of its own"]), (str(root / "Done" / "A Mod"), True, [])],
                             [(p["place"], p["archive"], p["other_reasons"]) for p in result["also_accepted_in"]])
            self.assertIn("an acceptance of their own of the same finding, which stays: Other", revocation_text(result))
            self.assertEqual((before, []), (archived.read_bytes(), result["outstanding"]))

    def test_other_mods_with_the_same_finding_do_not_keep_a_revocation_open(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "Copy", *(f"M{n}" for n in range(7)))
            for name in ("A", "Copy", *(f"M{n}" for n in range(7))):
                _write(queue / name / "working" / "mod_info.json", json.dumps({"id": "a" if name in ("A", "Copy") else name}))
            ruling = rule(queue, FINDING, accept=True, reason="as authored", only_mods={"A"})
            for n in range(7):  # the same key and the same words, and still a mod of its own
                accept_findings(queue / f"M{n}" / "working", [_key("A")], "as authored")
            result = revoke_ruling(queue, ruling["id"], "wrong")
            self.assertTrue(result["finished"])
            self.assertIn("7 other mod(s) or archive(s) have an acceptance of their own", revocation_text(result))
            accept_findings(queue / "Copy" / "working", [_key("A")], "an older reason")
            result = revoke_ruling(queue, ruling["id"], "wrong", also=["M0"])
            self.assertFalse(result["finished"])
            self.assertIn("in Copy, a copy of the mod", revocation_text(result))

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


class CopyTests(unittest.TestCase):
    """The review of 106.3: a copy of a mod keeps the acceptance, and nothing said so or could take it back."""

    def _copied(self, root: Path) -> tuple[Path, str, list[str]]:
        queue = _queue(root, "A")
        ident = rule(queue, FINDING, accept=True, reason="as authored")["id"]
        shutil.copytree(queue / "A", queue / "A-r2")
        return queue, ident, ["escalation", "revoke", str(queue), ident, "--reason", "wrong"]

    def _run(self, command: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            return main(command), out.getvalue()

    def test_renamed_is_refused_while_the_old_workspace_exists_or_when_no_ruling_names_it(self) -> None:
        with resolved_temp_dir() as root:
            queue, _, command = self._copied(root)
            code, text = self._run([*command, "--renamed", "A=A-r2"])
            self.assertEqual(2, code)
            self.assertRegex(text, "A still exists.*--also")
            code, text = self._run([*command, "--renamed", "a2=A-r2"])
            self.assertEqual(2, code)
            self.assertIn("a2", text)
            self.assertEqual([], [row for row in load_log(queue) if row.get("revokes")])  # refused before anything was written

    def test_a_copy_is_named_with_exit_1_and_cleaned_with_also_on_a_finished_revocation(self) -> None:
        with resolved_temp_dir() as root:
            queue, _, command = self._copied(root)
            code, text = self._run(command)
            self.assertEqual((1, set(), {_key("A")}), (code, _accepted(queue, "A"), _accepted(queue, "A-r2")))
            self.assertIn("--also", text)
            self.assertEqual(2, self._run([*command, "--also", "A-r3"])[0])
            code, text = self._run([*command, "--also", "A-r2"])
            self.assertEqual((0, set()), (code, _accepted(queue, "A-r2")))
            self.assertRegex(text, "A-r2: 1 ")
            self.assertEqual(2, self._run(command)[0])  # nothing left

    def test_a_copy_that_cannot_be_changed_is_outstanding_until_it_can(self) -> None:
        with resolved_temp_dir() as root:
            queue, _, command = self._copied(root)
            good = _baseline(queue, "A-r2").read_bytes()
            _baseline(queue, "A-r2").write_bytes(b"{")
            code, text = self._run([*command, "--also", "A-r2"])
            self.assertEqual(1, code)
            self.assertIn("STILL ACCEPTED, A-r2", text)
            _baseline(queue, "A-r2").write_bytes(good)
            self.assertEqual((0, set()), (self._run(command)[0], _accepted(queue, "A-r2")))

    def test_renamed_for_a_mod_an_earlier_run_did_already_points_to_also(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B")
            ident = rule(queue, FINDING, accept=True, reason="as authored")["id"]
            _write(_baseline(queue, "B"), "{")
            revoke_ruling(queue, ident, "wrong")
            (queue / "A").rename(queue / "A-r2")
            accept_findings(queue / "A-r2" / "working", [_key("A")], "as authored")
            with self.assertRaisesRegex(ValueError, "--also"):
                revoke_ruling(queue, ident, "wrong", renamed={"A": "A-r2"})

    def test_a_copy_keeps_what_another_ruling_accepts_in_its_original(self) -> None:
        with resolved_temp_dir() as root:
            queue, ident, _ = self._copied(root)
            rule(queue, FINDING, accept=True, reason="two", only_mods={"A"})
            result = revoke_ruling(queue, ident, "wrong", also=["A-r2"])
            self.assertEqual(({_key("A")}, {_key("A")}, []), (_accepted(queue, "A"), _accepted(queue, "A-r2"), result["also_accepted_in"]))

    def test_a_kept_key_says_what_stays_with_it(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            first = rule(queue, FINDING, accept=True, reason="one")
            second = rule(queue, FINDING, accept=True, reason="two")
            text = revocation_text(revoke_ruling(queue, first["id"], "wrong"))
            self.assertRegex(text, f"by ruling {second['id']}.*only the revoked ruling accepted")


class CutOffRevocationTests(unittest.TestCase):
    def test_a_run_cut_off_before_or_after_a_mod_ends_as_an_uninterrupted_one(self) -> None:
        real = escalation_revoke._take_back
        for cut_at in (1, 2):
            with self.subTest(cut_at=cut_at), resolved_temp_dir() as root:
                queue = _queue(root, "A", "B")
                for mod in "AB":
                    accept_findings(queue / mod / "working", [_key(mod)], "older reason")
                ident = rule(queue, FINDING, accept=True, reason="as authored")["id"]
                calls = []

                def cut(*args, calls=calls, cut_at=cut_at):
                    calls.append(args)
                    if len(calls) == cut_at:
                        raise KeyboardInterrupt
                    return real(*args)

                with mock.patch.object(escalation_revoke, "_take_back", cut), self.assertRaises(KeyboardInterrupt):
                    revoke_ruling(queue, ident, "wrong")
                if cut_at == 2:
                    accept_findings(queue / "A" / "working", [_key("A")], "asked again, and yes")  # A was done
                result = revoke_ruling(queue, ident, "wrong")
                self.assertEqual((set(), []), (_accepted(queue, "B"), result["outstanding"]))
                self.assertEqual({_key("A")} if cut_at == 2 else set(), _accepted(queue, "A"))


class RuleOrderTests(unittest.TestCase):
    def test_an_accept_that_reaches_no_mod_is_not_logged_and_fails(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root, "A")
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(2, main(["escalation", "rule", "no-such-finding", str(queue), "--accept", "--reason", "r"]))
            self.assertIn("no-such-finding", err.getvalue())
            self.assertEqual([], load_log(queue))

    def test_a_baseline_that_cannot_be_written_is_named_with_the_mods_that_hold_the_key(self) -> None:
        from bridgeforge import baseline

        real = baseline.accept_findings

        def locked(working, *args, **kwargs):
            if working.parent.name == "B":
                raise PermissionError("Access is denied")
            return real(working, *args, **kwargs)

        with resolved_temp_dir() as root:
            queue = _queue(root, "A", "B", "C")
            err = io.StringIO()
            with mock.patch.object(baseline, "accept_findings", locked), redirect_stderr(err):
                self.assertEqual(2, main(["escalation", "rule", FINDING, str(queue), "--accept", "--reason", "r"]))
            self.assertRegex(err.getvalue(), "accepted in A, C.*NOT in B.*Access is denied")
            self.assertEqual([1, 0, 1], [len(_accepted(queue, mod)) for mod in "ABC"])

    def test_a_baseline_of_an_odd_shape_is_read_as_empty(self) -> None:
        for text in ("[]", '{"findings": null}'):
            with self.subTest(text), resolved_temp_dir() as root:
                queue = _queue(root, "A")
                _write(_baseline(queue, "A"), text)
                rule(queue, FINDING, accept=True, reason="r")
                self.assertEqual({_key("A")}, _accepted(queue, "A"))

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

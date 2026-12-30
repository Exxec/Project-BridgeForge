"""ROADMAP 70 H1.5: accepted-finding baselines are stamped with the mod version and go stale when it changes."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

from bridgeforge.baseline import accept_findings, load_baseline_keys, remove_findings
from bridgeforge.baseline_audit import accept_workspace, audit_queue, audit_workspace, mod_version, stamp_baseline, stamp_keys, summary
from bridgeforge.cli import main
from tests.support import resolved_temp_dir


def _workspace(queue: Path, name: str, version: str, baseline: dict | None = None) -> Path:
    working = queue / name / "working"
    (working / "reports").mkdir(parents=True)
    (working / "mod_info.json").write_text(json.dumps({"id": name.lower(), "version": version}), encoding="utf-8")
    if baseline is not None:
        (working / "reports" / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    return queue / name


class BaselineAuditTests(unittest.TestCase):
    def test_a_version_change_makes_a_stamped_baseline_stale_and_a_reason_renews_it(self) -> None:
        """Zorg18: its port-bug findings sat accepted while bf.7 shipped without the fixes for them."""
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "Zorg", "V18+bf.7", {"findings": ["procgen-call-argument-suspect|ZorgGen|method:generate"]})
            self.assertEqual(audit_workspace(ws)["status"], "UNSTAMPED")  # a legacy baseline has no stamp
            stamp_baseline(ws / "working" / "reports" / "baseline.json", ws / "working", "port bugs, owner accepted", "2026-10-01")
            row = audit_workspace(ws)
            self.assertEqual((row["status"], row["stamped_version"], row["without_reason"]), ("OK", "V18+bf.7", 0))
            (ws / "working" / "mod_info.json").write_text(json.dumps({"id": "zorg", "version": "V18+bf.8"}), encoding="utf-8")
            row = audit_workspace(ws)
            self.assertEqual((row["status"], row["stamped_version"], row["current_version"]), ("STALE_VERSION", "V18+bf.7", "V18+bf.8"))
            with self.assertRaises(ValueError):
                accept_workspace(ws, "   ")  # a written reason is required
            self.assertEqual(accept_workspace(ws, "re-read at bf.8: still a stale scanner match")["status"], "OK")
            payload = json.loads((ws / "working" / "reports" / "baseline.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["stamp"]["version"], "V18+bf.8")
            self.assertEqual(payload["reasons"]["procgen-call-argument-suspect|ZorgGen|method:generate"], "port bugs, owner accepted")  # kept

    def test_the_old_findings_format_still_loads_and_no_baseline_is_its_own_status(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "1.0", {"findings": ["k1", "k2"]})
            stamp_baseline(ws / "working" / "reports" / "baseline.json", ws / "working")
            self.assertEqual(load_baseline_keys(ws / "working" / "reports" / "baseline.json"), {"k1", "k2"})
            bare = _workspace(queue, "B", "1.0")
            self.assertEqual([audit_workspace(bare)[key] for key in ("status", "entries", "baseline")], ["NO_BASELINE", 0, None])
            self.assertEqual(summary(audit_queue(queue)), {"OK": 1, "STALE_VERSION": 0, "UNSTAMPED": 0, "NO_BASELINE": 1})

    def test_accepting_a_finding_renews_no_other(self) -> None:
        """ROADMAP-3 95.17: one new acceptance used to re-stamp the whole baseline and lend its reason to the older keys."""
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["old"], "stamp": {"version": "1.0", "date": "2026-10-01"}})
            path = accept_findings(ws / "working", ["new"], "owner ruling 2026-10-12")
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((payload["findings"], payload["stamp"]["version"]), (["new", "old"], "1.0"))
            self.assertEqual((payload["accepted_at"], payload["reasons"]), ({"new": "2.0"}, {"new": "owner ruling 2026-10-12"}))
            row = audit_workspace(ws)
            self.assertEqual((row["status"], row["stale_entries"], row["without_reason"]), ("STALE_VERSION", 1, 1))
            accept_findings(ws / "working", ["old"], "read again")  # each on its own: the whole is current now
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((payload["stamp"]["version"], payload["reasons"]["old"], "accepted_at" in payload), ("2.0", "read again", False))
            self.assertEqual(audit_workspace(ws)["status"], "OK")

    def test_the_first_and_a_current_baseline_are_stamped_and_an_unstamped_one_stays_so(self) -> None:
        with resolved_temp_dir() as queue:
            fresh = _workspace(queue, "Fresh", "1.0")
            for key, reason in (("a", "first"), ("b", None)):
                path = accept_findings(fresh / "working", [key], reason)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((audit_workspace(fresh)["status"], payload["reasons"]), ("OK", {"a": "first"}))
            legacy = _workspace(queue, "Legacy", "1.0", {"findings": ["old"]})
            accept_findings(legacy / "working", ["new"], "why")
            self.assertEqual(audit_workspace(legacy)["status"], "UNSTAMPED")
            self.assertEqual(accept_workspace(legacy, "read again")["status"], "OK")

    def test_a_key_accepted_at_its_own_version_goes_stale_with_the_next(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["old"], "stamp": {"version": "1.0"}})
            accept_findings(ws / "working", ["new"], "r")
            remove_findings(ws / "working", ["old"])
            self.assertEqual(audit_workspace(ws)["status"], "OK")
            (ws / "working/mod_info.json").write_text(json.dumps({"id": "a", "version": "3.0"}), encoding="utf-8")
            self.assertEqual(audit_workspace(ws)["status"], "STALE_VERSION")

    def test_a_key_with_a_line_number_is_one_key_however_it_is_given(self) -> None:
        """Rulings hand over raw evidence (`F.java:31`), baselines hold `F.java:#` (review 2026-12-24)."""
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["old", "y|G.java|G.java:9: b"], "stamp": {"version": "1.0"}, "reasons": {"y|G.java|G.java:9: b": "then"}})
            for key in ("x|F.java|F.java:31: a", "y|G.java|G.java:12: b", "old"):
                path = accept_findings(ws / "working", [key], f"why {key[0]}")
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["findings"], ["old", "x|F.java|F.java:#: a", "y|G.java|G.java:#: b"])
            self.assertEqual((audit_workspace(ws)["status"], payload["reasons"]["y|G.java|G.java:#: b"]), ("OK", "why y"))
            remove_findings(ws / "working", ["x|F.java|F.java:31: a"])  # a revoked ruling names it as it did then
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((len(payload["findings"]), sorted(payload["reasons"])), (2, ["old", "y|G.java|G.java:#: b"]))

    def test_a_current_key_keeps_its_reason_and_the_stamp_records_the_new_one(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "1.0")
            accept_findings(ws / "working", ["a"], "first")
            path = accept_findings(ws / "working", ["a", "b"], "second")
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((payload["reasons"], payload["stamp"]["reason"]), ({"a": "first", "b": "second"}, "second"))

    def test_malformed_parts_of_a_baseline_do_not_end_the_audit(self) -> None:
        with resolved_temp_dir() as queue:
            for number, baseline in enumerate(({"findings": None}, {"findings": ["a", {"b": 1}], "reasons": ["x"], "stamp": {"version": "1.0"}, "accepted_at": 3},
                                               {"findings": ["a"], "stamp": "1.0"})):
                _workspace(queue, f"W{number}", "1.0", baseline)
            self.assertEqual([row["status"] for row in audit_queue(queue)], ["UNSTAMPED", "OK", "UNSTAMPED"])

    def test_a_version_written_in_parts_is_one_version(self) -> None:
        with resolved_temp_dir() as queue:
            for number, (version, said) in enumerate((({"major": 1, "minor": 2, "patch": "3a"}, "1.2.3a"), ({"major": 1, "minor": 0}, "1.0"), (None, ""), (7, "7"))):
                self.assertEqual(mod_version(_workspace(queue, f"W{number}", version) / "working"), said)

    def test_the_file_is_the_answer_and_is_written_for_reading(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "1.0", {"findings": ["k"]})
            path = ws / "working" / "reports" / "baseline.json"
            answer = stamp_baseline(path, ws / "working")
            self.assertEqual(path.read_text(encoding="utf-8"), json.dumps(answer, indent=2, sort_keys=True) + "\n")
            self.assertEqual(answer["stamp"], {"version": "1.0", "date": date.today().isoformat()})
            (ws / "working" / "mod_info.json").write_text('{"id": "a", "version": "2.0"}', encoding="utf-8")
            answer = stamp_keys(path, ws / "working", {"new"}, "r")  # `k` stays at 1.0, so the stamp does too
            self.assertEqual(path.read_text(encoding="utf-8"), json.dumps(answer, indent=2, sort_keys=True) + "\n")
            self.assertEqual((answer["stamp"]["version"], answer["accepted_at"]), ("1.0", {"new": "2.0"}))
            first = stamp_keys(ws / "no" / "folder" / "b.json", ws / "working", {"new"}, "r")
            self.assertEqual(first["stamp"]["version"], "2.0")

    def test_a_finding_that_grew_keeps_both_reasons_and_one_that_did_not_keeps_its_own(self) -> None:
        def names(*items: str) -> dict:
            return {"k": {"classification": "REVIEW", "items": {item: [1, 1] for item in items}, "notes": []}}

        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "1.0")
            path, said = ws / "working" / "reports" / "baseline.json", []
            for reason, held in (("first", names("a")), ("again", names("a")), ("more", names("a", "b")), ("more", names("a", "b", "c"))):
                payload = stamp_keys(path, ws / "working", {"k"}, reason, held)
                said.append((payload["reasons"]["k"], sorted(payload["details"]["k"]["items"])))
            self.assertEqual(said, [("first", ["a"]), ("first", ["a"]), ("first | later items: more", ["a", "b"]), ("first | later items: more", ["a", "b", "c"])])
            (ws / "working" / "mod_info.json").write_text('{"id": "a", "version": "2.0"}', encoding="utf-8")
            payload = stamp_keys(path, ws / "working", {"k"}, "at 2.0", names("d"))  # accepted anew: only what is there now
            self.assertEqual((payload["reasons"]["k"], list(payload["details"]["k"]["items"])), ("at 2.0", ["d"]))

    def test_what_the_audit_says_of_each_kind_of_baseline(self) -> None:
        with resolved_temp_dir() as queue:
            held = {"k": {"classification": "REVIEW", "items": {}, "notes": []}}
            for name, baseline in (("None", None), ("Partly", {"findings": ["k", "old", "older"], "details": held, "reasons": {"k": "r"}, "stamp": {"version": "1.0"}}),
                                   ("Empty", {"findings": [], "stamp": {"version": "1.0"}}), ("EmptyOld", {"findings": [], "stamp": {"version": "0.9"}}),
                                   ("NoVersion", {"findings": [], "stamp": {"date": "2026-01-01"}}), ("_stale", {"findings": ["k"]})):
                _workspace(queue, name, "1.0", baseline)
            _workspace(queue, "Unread", "1.0", {})
            (queue / "Unread" / "working" / "reports" / "baseline.json").write_text("{", encoding="utf-8")
            (queue / "a file.txt").write_text("x", encoding="utf-8")
            (queue / "no mod").mkdir()
            rows = {row["workspace"]: row for row in audit_queue(queue)}
            self.assertEqual({name: row["status"] for name, row in rows.items()},
                             {"None": "NO_BASELINE", "Partly": "OK", "Empty": "OK", "EmptyOld": "STALE_VERSION", "NoVersion": "UNSTAMPED", "Unread": "UNSTAMPED"})
            self.assertEqual(rows["None"], {"workspace": "None", "baseline": None, "status": "NO_BASELINE", "entries": 0, "without_reason": 0, "not_fully_recorded": 0, "stale_entries": 0,
                                            "stamped_version": None, "current_version": "1.0"})
            self.assertEqual([rows["Partly"][key] for key in ("entries", "without_reason", "not_fully_recorded")], [3, 2, 2])
            with self.assertRaisesRegex(ValueError, "has no baseline to accept"):
                accept_workspace(queue / "None", "r")

    def test_the_commands_say_it_in_words(self) -> None:
        def said(*words: str) -> str:
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main([*words, "--queue", str(queue)]), 0)
            return out.getvalue()

        with resolved_temp_dir() as queue:
            _workspace(queue, "Fine", "1.0", {"findings": ["k"], "stamp": {"version": "1.0"}})
            _workspace(queue, "Old", "2.0", {"findings": ["k"], "stamp": {"version": "1.0"}})
            _workspace(queue, "Legacy", "1.0", {"findings": ["k"]})
            whole, only = said("baseline-audit"), said("baseline-audit", "--only", "OK")
            self.assertIn("3 of 3 accepted finding(s) are not fully recorded", whole)
            self.assertIn("Old: 1 entr(ies), 1 without a reason; 1 accepted at another version (stamp 1.0), now 2.0\n", whole)
            self.assertIn("Legacy: 1 entr(ies), 1 without a reason\n", whole)
            self.assertNotIn("Fine", whole)
            self.assertIn("Fine", only)
            self.assertNotIn("Old", only)
            for words in (["baseline-audit"], ["baseline-accept", "--all-unstamped", "--reason", "r"], ["baseline-accept", str(queue / "Old"), "--reason", "r"]):
                text = said(*words, "--json")
                self.assertEqual(text, json.dumps(json.loads(text), indent=2) + "\n")
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                main(["baseline-accept", str(queue / "Old")])

    def test_the_commands_list_and_stamp_legacy_baselines(self) -> None:
        with resolved_temp_dir() as queue:
            _workspace(queue, "Legacy", "1.0", {"findings": ["x"]})
            _workspace(queue, "Fresh", "1.0", {"findings": ["y"], "stamp": {"version": "0.9", "date": "2026-01-01"}})
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["baseline-audit", "--queue", str(queue), "--json"]), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["summary"], {"OK": 0, "STALE_VERSION": 1, "UNSTAMPED": 1, "NO_BASELINE": 0})
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["baseline-accept", "--all-unstamped", "--queue", str(queue), "--reason", "legacy start of the clock"]), 0)
                self.assertEqual(main(["baseline-accept", "--queue", str(queue), "--reason", "r"]), 2)  # needs a workspace or --all-unstamped
            self.assertEqual(audit_workspace(queue / "Legacy")["status"], "OK")
            self.assertEqual(audit_workspace(queue / "Fresh")["status"], "STALE_VERSION")  # not touched by --all-unstamped


class StampHistoryTests(unittest.TestCase):
    """ROADMAP-3 104.7: a re-stamp of a baseline whose keys all had reasons kept only the new version and date, so the
    owner's approval was lost, and it dropped the `carried` note a retarget had left (Vayra-Merged, FSF, 2026-12-19)."""

    @staticmethod
    def _read(ws: Path) -> dict:
        return json.loads((ws / "working" / "reports" / "baseline.json").read_text(encoding="utf-8"))

    def test_a_re_stamp_records_its_reason_on_the_stamp_when_every_key_already_has_one(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "Drone", "1.1.1+bf.1", {"findings": ["k"], "reasons": {"k": "regression pass"},
                                                            "stamp": {"version": "1.1.1", "date": "2026-10-12"}})
            row = accept_workspace(ws, "  relink only; owner 2026-12-19: 'Yes'  ")
            payload = self._read(ws)
            self.assertEqual(payload["stamp"]["reason"], "relink only; owner 2026-12-19: 'Yes'")
            self.assertEqual(payload["stamp"]["previous_version"], "1.1.1")
            self.assertEqual(payload["reasons"], {"k": "regression pass"})  # per-key reasons are left as they were
            self.assertEqual(payload["stamp_history"], [{"version": "1.1.1", "date": "2026-10-12"}, payload["stamp"]])
            self.assertEqual((row["status"], row["stamp_reason"], row["stamps"]), ("OK", "relink only; owner 2026-12-19: 'Yes'", 2))

    def test_a_carried_note_and_every_earlier_entry_survive_later_re_stamps(self) -> None:
        carried = {"from": "3.3.14+bf.1", "why": "retarget to 0.98.5a-RC10 changed only mod_info.json (gameVersion and version)"}
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "Vayra", "3.3.14+bf.2", {"findings": ["k"], "reasons": {"k": "r"}})
            stamp_baseline(ws / "working" / "reports" / "baseline.json", ws / "working", today="2026-12-17", carried=carried)
            (ws / "working" / "mod_info.json").write_text(json.dumps({"id": "v", "version": "3.3.14+bf.3"}), encoding="utf-8")
            accept_workspace(ws, "first re-stamp")
            accept_workspace(ws, "second re-stamp")
            history = self._read(ws)["stamp_history"]
            self.assertEqual([entry.get("reason") for entry in history], [None, "first re-stamp", "second re-stamp"])
            self.assertEqual(history[0]["carried"], carried)
            self.assertNotIn("previous_version", history[0])  # the first stamp had none before it
            self.assertEqual([entry.get("previous_version") for entry in history[1:]], ["3.3.14+bf.2", "3.3.14+bf.3"])
            self.assertNotIn("carried", history[1])  # a re-justified stamp is not a carried one

    def test_a_stamp_the_history_does_not_end_with_is_kept_before_the_new_one(self) -> None:
        """A tool that copies only `stamp` (carry_records) or a hand edit leaves a history that does not end with it."""
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["k"], "stamp": {"version": "1.5", "date": "2026-11-01"},
                                                "stamp_history": [{"version": "1.0", "date": "2026-10-01", "reason": "first"}]})
            accept_workspace(ws, "again")
            history = self._read(ws)["stamp_history"]
            self.assertEqual([entry["version"] for entry in history], ["1.0", "1.5", "2.0"])
            self.assertEqual(history[0]["reason"], "first")

    def test_a_malformed_history_neither_breaks_the_audit_nor_survives_a_re_stamp(self) -> None:
        """Review of 104.7: `"stamp_history": 5` made the audit (and so the archive gate) raise TypeError."""
        for bad in (5, True, "x", {"version": "0.1"}, [3, None, {"version": "0.5", "date": "2026-09-01"}]):
            with self.subTest(bad=bad), resolved_temp_dir() as queue:
                ws = _workspace(queue, "A", "2.0", {"findings": ["k"], "stamp": {"version": "1.0", "date": "2026-10-01"},
                                                    "stamp_history": bad})
                self.assertEqual(audit_workspace(ws)["status"], "STALE_VERSION")
                accept_workspace(ws, "again")
                versions = [entry["version"] for entry in self._read(ws)["stamp_history"]]
                self.assertEqual(versions, (["0.5"] if isinstance(bad, list) else []) + ["1.0", "2.0"])

    def test_a_blank_reason_is_refused_and_leaves_the_baseline_untouched(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["k"], "stamp": {"version": "1.0", "date": "2026-10-01"}})
            before = (ws / "working" / "reports" / "baseline.json").read_bytes()
            with redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(["baseline-accept", str(ws), "--reason", "   "]), 2)
            self.assertIn("a reason is required", err.getvalue())
            self.assertEqual((ws / "working" / "reports" / "baseline.json").read_bytes(), before)

    def test_the_audit_json_shows_the_latest_reason(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "A", "2.0", {"findings": ["k"], "stamp": {"version": "1.0", "date": "2026-10-01"}})
            self.assertEqual((audit_workspace(ws)["stamp_reason"], audit_workspace(ws)["stamps"]), (None, 1))
            accept_workspace(ws, "owner: yes")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["baseline-audit", "--queue", str(queue), "--json"]), 0)
            row = json.loads(out.getvalue())["rows"][0]
            self.assertEqual((row["status"], row["stamp_reason"], row["stamps"]), ("OK", "owner: yes", 2))


class ArchiveGateBaselineTests(unittest.TestCase):
    def _gate(self, ws: Path) -> dict:
        from unittest import mock

        from bridgeforge.live import live_trust

        with mock.patch.object(live_trust, "audit_shipped", return_value={"status": "PASS", "unexplained": []}), \
                mock.patch.object(live_trust, "live_status", return_value={"status": "CURRENT"}):
            return live_trust.archive_gate(ws)

    def test_a_stale_or_unstamped_baseline_blocks_archiving_until_renewed_or_waived_with_a_reason(self) -> None:
        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "Zorg", "V18+bf.8", {"findings": ["k"]})
            blocked = self._gate(ws)
            self.assertFalse(blocked["allowed"])
            self.assertIn("baseline UNSTAMPED", blocked["problems"][0])
            stamp_baseline(ws / "working" / "reports" / "baseline.json", ws / "working", "accepted")
            self.assertTrue(self._gate(ws)["allowed"])
            (ws / "working" / "mod_info.json").write_text(json.dumps({"id": "zorg", "version": "V18+bf.9"}), encoding="utf-8")
            stale = self._gate(ws)
            self.assertFalse(stale["allowed"])
            self.assertIn("baseline STALE_VERSION", stale["problems"][0])
            (ws / "reports").mkdir(exist_ok=True)
            (ws / "reports" / "SHIPPED_CHANGES.json").write_text(json.dumps({"baseline": "  "}), encoding="utf-8")
            self.assertFalse(self._gate(ws)["allowed"])  # a blank reason is no reason
            (ws / "reports" / "SHIPPED_CHANGES.json").write_text(json.dumps({"baseline": "re-read at bf.9, unchanged findings"}), encoding="utf-8")
            self.assertTrue(self._gate(ws)["allowed"])

    def test_the_stale_baseline_hint_names_a_path_baseline_accept_takes(self) -> None:
        """ROADMAP-3 100.13: the hint said `baseline-accept Station.Augments-2.4.3+bf.1`, which answered "has no baseline to
        accept" from the repository root; the quoted path it names now works from any folder."""
        import re

        with resolved_temp_dir() as queue:
            ws = _workspace(queue, "Zorg", "V18+bf.8", {"findings": ["k"]})
            stamp_baseline(ws / "working" / "reports" / "baseline.json", ws / "working", "accepted")
            (ws / "working" / "mod_info.json").write_text(json.dumps({"id": "zorg", "version": "V18+bf.9"}), encoding="utf-8")
            hint = re.search(r'baseline-accept "([^"]+)"', self._gate(ws)["problems"][0])
            self.assertIsNotNone(hint)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["baseline-accept", hint.group(1), "--reason", "relink only, findings unchanged"]), 0)
            self.assertEqual(audit_workspace(ws)["status"], "OK")
            with self.assertRaisesRegex(ValueError, "not a workspace: give its path"):
                accept_workspace(Path("Zorg"), "a bare name")

    def test_a_workspace_with_no_baseline_is_not_blocked(self) -> None:
        with resolved_temp_dir() as queue:
            self.assertTrue(self._gate(_workspace(queue, "Plain", "1.0"))["allowed"])

if __name__ == "__main__":
    unittest.main()

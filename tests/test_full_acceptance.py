"""An acceptance covers what the finding named then, not what it names later (ROADMAP-3 106.3 B2, owner 2026-12-28)."""
import json
import re
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from bridgeforge import baseline
from bridgeforge.baseline import AcceptedKeys, accept_findings, details_by_key, finding_baseline_key, is_accepted, mod_baseline_keys, new_details, remove_findings, split_by_baseline
from bridgeforge.baseline_accept_finding import accept_selected
from bridgeforge.baseline_audit import audit_workspace
from bridgeforge.escalation.escalation_queue import accept_in_mod
from bridgeforge.escalation.new_damage import added_damage
from bridgeforge.models import Finding
from tests.support import resolved_temp_dir, write_text as _write

REASON = "optional content, the mod checks before it uses them"


def refs(*evidence: str) -> Finding:
    return Finding(id="content-reference-unresolved", category="c", severity="high", classification="REVIEW", confidence="high", explanation="e", file=None, evidence=list(evidence))


class FullAcceptanceTests(unittest.TestCase):
    def workspace(self, root: Path, payload: dict | None = None) -> Path:
        _write(root / "ws" / "working" / "mod_info.json", json.dumps({"id": "ws", "version": "1.0"}))
        if payload is not None:
            _write(root / "ws" / "working" / "reports" / "baseline.json", json.dumps(payload))
        return root / "ws"

    def accepted(self, workspace: Path) -> AcceptedKeys:
        return mod_baseline_keys(workspace / "working")

    def test_an_item_added_later_reopens_the_finding_and_is_named(self):
        with resolved_temp_dir() as root:
            ws, first = self.workspace(root), refs("hull:a", "weapon:b")
            accept_findings(ws / "working", [finding_baseline_key(first)], REASON, [first])
            held = self.accepted(ws)
            later = refs("hull:a", "weapon:b", "weapon:flagship_gun")
            self.assertTrue(is_accepted(first, held) and is_accepted(asdict(first), held) and is_accepted(refs("hull:a"), held))
            self.assertFalse(is_accepted(later, held))
            self.assertEqual(["weapon:flagship_gun"], new_details(later, held))
            self.assertEqual(([later], 0), split_by_baseline([later], held))

    def test_an_acceptance_without_details_keeps_working_and_is_counted(self):
        with resolved_temp_dir() as root:
            ws = self.workspace(root, {"findings": ["content-reference-unresolved||hull:a"], "stamp": {"version": "1.0"}})
            self.assertTrue(is_accepted(refs("hull:a", "weapon:new"), self.accepted(ws)))
            self.assertEqual(1, audit_workspace(ws)["not_fully_recorded"])
            accept_selected(ws, ["content-reference-unresolved"], REASON, [refs("hull:a", "weapon:new")])  # accepted again: in full
            self.assertEqual(0, audit_workspace(ws)["not_fully_recorded"])
            self.assertFalse(is_accepted(refs("hull:a", "weapon:newer"), self.accepted(ws)))

    def test_accepting_the_later_item_adds_to_the_record_and_keeps_both_reasons(self):
        with resolved_temp_dir() as root:
            ws, one, two = self.workspace(root), refs("hull:a"), refs("hull:a", "hull:b")
            self.assertEqual(1, len(accept_selected(ws, [one.id], REASON, [one])["added"]))
            self.assertEqual([], accept_selected(ws, [one.id], REASON, [one])["added"])
            self.assertEqual(1, len(accept_selected(ws, [one.id], "hull b is optional as well, same check", [two])["added"]))
            self.assertTrue(is_accepted(two, self.accepted(ws)))
            reason = next(iter(json.loads((ws / "working" / "reports" / "baseline.json").read_text(encoding="utf-8"))["reasons"].values()))
            self.assertIn(REASON, reason)
            self.assertIn("hull b", reason)

    def test_moved_lines_notes_and_falling_counts_do_not_reopen_it(self):
        old = refs("a.java:12: x", "line 14: no symbol", "rules.csv: 106", "... 12 more", "wing:w (3 file(s))")
        held = AcceptedKeys({finding_baseline_key(old)}, details_by_key([old]))
        self.assertTrue(is_accepted(refs("a.java:40: x", "line 90: no symbol", "rules.csv: 90", "... 3 more", "wing:w (2 file(s))", "guard:present", "ownership: defined-locally", "null-guarded"), held))
        for worse in ("rules.csv: 107", "... 13 more", "wing:w (4 file(s))", "ownership: unknown"):
            with self.subTest(worse):
                self.assertFalse(is_accepted(refs("a.java:40: x", worse), held))

    def holds(self, old: Finding, new: Finding) -> bool:
        return is_accepted(new, AcceptedKeys({finding_baseline_key(old)}, details_by_key([old])))

    def test_a_count_after_a_colon_a_repeat_and_a_machine_path(self):
        first = "id:x"
        self.assertTrue(self.holds(refs(first, "count:43"), refs(first, "count:40")))
        self.assertFalse(self.holds(refs(first, "count:43"), refs(first, "count:60")))
        self.assertFalse(self.holds(refs(first, "fighter-bays:2"), refs(first, "fighter-bays:0")))
        self.assertTrue(self.holds(refs(first, "total-op:165.5"), refs(first, "total-op:155.0")))
        self.assertFalse(self.holds(refs("a.json:3"), refs("a.json:3", "a.json:9")))  # the same fault on one more line
        self.assertTrue(self.holds(refs(first, "text-cell-at:120"), refs(first, "text-cell-at:95")))
        self.assertTrue(self.holds(refs(first, "supplied by:C:\\Games\\mods\\Lib\\jars\\lib.jar"), refs(first, "supplied by:/home/x/mods/Lib-2/jars/lib.jar")))

    def test_a_higher_classification_and_a_lost_guard_reopen_it(self):
        guarded = replace(refs("getEntityById: gilead", "null-guarded"), classification="SAFE")
        self.assertTrue(self.holds(guarded, guarded))
        self.assertFalse(self.holds(guarded, replace(guarded, evidence=guarded.evidence[:1])))
        self.assertFalse(self.holds(refs("a"), replace(refs("a"), classification="MANUAL")))
        self.assertTrue(self.holds(refs("a"), replace(refs("a"), classification="SAFE")))
        held = AcceptedKeys({finding_baseline_key(guarded)}, details_by_key([guarded]))
        self.assertEqual(["classified REVIEW, SAFE when accepted", "no longer null-guarded"], new_details(refs("getEntityById: gilead"), held))

    def test_accepting_at_a_new_version_covers_only_what_is_there_now(self):
        with resolved_temp_dir() as root:
            ws, old, now = self.workspace(root), refs("hull:a", "hull:b"), refs("hull:a")
            accept_findings(ws / "working", [finding_baseline_key(old)], REASON, [old])
            _write(ws / "working" / "mod_info.json", json.dumps({"id": "ws", "version": "2.0"}))
            accept_findings(ws / "working", [finding_baseline_key(now)], REASON, [now])
            self.assertEqual((True, False), (is_accepted(now, self.accepted(ws)), is_accepted(old, self.accepted(ws))))

    def test_the_gates_ignore_a_new_note_and_see_a_lost_one(self):
        plain, noted = asdict(refs("x")), asdict(refs("x", "null-guarded"))
        self.assertEqual([], added_damage([plain], [noted]))
        self.assertEqual(["no longer null-guarded"], added_damage([noted], [plain])[0]["worse"])
        self.assertEqual([], added_damage([noted, noted, plain], [noted, plain]))  # one was fixed

    def test_two_findings_with_one_key_are_told_apart(self):
        with resolved_temp_dir() as root:
            ws, one, two = self.workspace(root), refs("line:4", "wing:one"), refs("line:9", "wing:two")
            self.assertEqual(finding_baseline_key(one).replace("4", "#"), finding_baseline_key(two).replace("9", "#"))
            accept_findings(ws / "working", [finding_baseline_key(one)], REASON, [one])
            self.assertEqual((True, False), (is_accepted(one, self.accepted(ws)), is_accepted(two, self.accepted(ws))))

    def test_escalation_accept_records_everything_the_packet_names(self):
        with resolved_temp_dir() as root:
            ws, one = self.workspace(root), asdict(refs("hull:a", "weapon:b"))
            _write(ws / "reports" / "escalations" / "content-reference-unresolved--mod.json", json.dumps({"finding": one["id"], "findings": [one]}))
            accept_in_mod(ws, [one["id"]], REASON)
            self.assertEqual((True, False), (is_accepted(one, self.accepted(ws)), is_accepted(refs("hull:a", "weapon:b", "weapon:c"), self.accepted(ws))))

    def test_the_union_of_two_baselines_covers_what_either_covers(self):
        one, two, key = refs("hull:a", "hull:b"), refs("hull:a", "hull:c"), "content-reference-unresolved||hull:a"
        full, other, old = AcceptedKeys({key}, details_by_key([one])), AcceptedKeys({key}, details_by_key([two])), AcceptedKeys({key})
        self.assertTrue(is_accepted(refs("hull:a", "hull:b", "hull:c"), full | other))
        self.assertFalse(is_accepted(refs("hull:a", "hull:d"), full | other))
        self.assertTrue(is_accepted(refs("hull:a", "hull:d"), full | old) and is_accepted(refs("hull:a", "hull:d"), old | full))
        self.assertFalse(is_accepted(refs("hull:a", "hull:c"), AcceptedKeys() | full))

    def test_a_removed_acceptance_leaves_no_details_and_a_malformed_one_reads_as_old(self):
        with resolved_temp_dir() as root:
            ws, one = self.workspace(root), refs("hull:a")
            accept_findings(ws / "working", [finding_baseline_key(one)], REASON, [one])
            path = remove_findings(ws / "working", [finding_baseline_key(one)])
            self.assertEqual({}, json.loads(path.read_text(encoding="utf-8"))["details"])
            _write(path, json.dumps({"findings": [finding_baseline_key(one)], "details": {finding_baseline_key(one): ["hull:a"]}}))
            self.assertTrue(is_accepted(refs("hull:a", "hull:b"), self.accepted(ws)))

    def test_no_code_asks_the_key_alone(self):
        asks = re.compile(r"baseline_key\([^()]*\)\s+(?:not\s+)?in\s(?!asked\b)")  # `asked`: the keys of one question, not an acceptance
        found = [f"{path.name}: {line.strip()}" for path in Path(baseline.__file__).parent.rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines()
                 if asks.search(line) and path.name != "previous_build.py"]  # there two scans are compared, not an acceptance
        self.assertEqual([], found)


if __name__ == "__main__":
    unittest.main()

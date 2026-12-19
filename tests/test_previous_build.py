"""ROADMAP-3 item 95.2 (from 93.34): the owner's decision sheet shows what the target build introduces or changes apart from
what the previous build already had, and labels a finding whose check is newer than the mod's last live validation.

Evidence cases: UAF 0.8.4c ran in the owner's RC8 game, yet its first revive listed 115 findings mostly identical on RC8 (93.34);
Vayra's Sector's three `saved-object-holds-market-ref` packets came from a check that entered BridgeForge on 2026-10-11, after
its 2026-10-05 RC8 archive (96.2 lessons, 2026-11-19)."""
from __future__ import annotations

import json
import re
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import previous_build as pb
from bridgeforge.models import Finding
from tests.support import resolved_temp_dir

ASSET = "asset-reference-missing"
CARRIER = "carrier-without-bays-or-wings"


def _finding(fid: str, file: str = "data/a.json", explanation: str = "text", evidence: list[str] | None = None,
             classification: str = "REVIEW") -> dict:
    return {"id": fid, "file": file, "explanation": explanation, "evidence": list(evidence or ["subject:a"]),
            "classification": classification, "severity": "medium", "confidence": "MEDIUM", "category": "data"}


def _key(finding: dict) -> str:
    return f"{finding['id']}|{finding['file']}|{finding['evidence'][0]}"


def _core(install: Path, version: str, payload: bytes = b"") -> Path:
    core = install / "starsector-core"
    core.mkdir(parents=True)
    with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
        jar.writestr("com/fs/A.class", b"\xca\xfe\xba\xbe..0.9.1a-RC8.." + version.encode())
    (core / "starfarer.api.jar").write_bytes(b"api " + version.encode() + payload)
    return core


class ClassifyTests(unittest.TestCase):
    def test_same_finding_on_both_builds_is_pre_existing(self) -> None:
        a = _finding(ASSET)
        self.assertEqual(pb.classify([a], [dict(a)]), {_key(a): pb.PRE_EXISTING})

    def test_a_finding_only_on_the_target_is_introduced(self) -> None:
        a = _finding(ASSET)
        self.assertEqual(pb.classify([a], []), {_key(a): pb.INTRODUCED})

    def test_same_key_with_other_text_is_changed(self) -> None:
        target, previous = _finding(ASSET, explanation="OP 110 of 100"), _finding(ASSET, explanation="OP 95 of 100")
        self.assertEqual(pb.classify([target], [previous]), {_key(target): pb.CHANGED})

    def test_same_key_with_other_evidence_or_classification_is_changed(self) -> None:
        target = _finding(ASSET, evidence=["subject:a", "cost:12"])
        self.assertEqual(pb.classify([target], [_finding(ASSET, evidence=["subject:a", "cost:9"])]), {_key(target): pb.CHANGED})
        self.assertEqual(pb.classify([target], [dict(target, classification="MANUAL")]), {_key(target): pb.CHANGED})

    def test_without_a_previous_scan_every_finding_is_unknown(self) -> None:
        a = _finding(ASSET)
        self.assertEqual(pb.classify([a], None), {_key(a): pb.UNKNOWN})

    def test_absent_is_unknown_when_the_previous_scan_could_not_decide_something(self) -> None:
        # An UNKNOWN finding only in the previous scan means that scan was less complete: absence there proves nothing.
        a, gap = _finding(ASSET), _finding("source-ast-unavailable", file="data/b.java", classification="UNKNOWN")
        shared = _finding(CARRIER, file="data/c.ship")
        statuses = pb.classify([a, shared], [gap, dict(shared)])
        self.assertEqual(statuses, {_key(a): pb.UNKNOWN, _key(shared): pb.PRE_EXISTING})

    def test_core_paths_and_build_names_are_not_differences(self) -> None:
        target = _finding(ASSET, explanation=r"missing from C:\Games\RC10\starsector-core (0.98.5a-RC10)")
        previous = _finding(ASSET, explanation=r"missing from C:\Games\RC9\starsector-core (0.98.5a-RC9)")
        replace = {r"C:\Games\RC10\starsector-core": "<core>", r"C:\Games\RC9\starsector-core": "<core>",
                   "0.98.5a-RC10": "<build>", "0.98.5a-RC9": "<build>"}
        self.assertEqual(pb.classify([target], [previous], replace=replace), {_key(target): pb.PRE_EXISTING})


class PreviousCoreTests(unittest.TestCase):
    def _registry(self, root: Path, *, tamper: bool = False) -> tuple[Path, Path, Path]:
        from bridgeforge.targets import record_build

        state = root / "bridgeforge-state"
        old = _core(root / "Starsector-RC9", "0.98.5a-RC9")
        new = _core(root / "Starsector-RC10", "0.98.5a-RC10")
        record_build(state, old)
        record_build(state, new, previous="0.98.5a-RC9")
        if tamper:
            (old / "starfarer.api.jar").write_bytes(b"patched")
        return state, old, new

    def test_the_registry_names_the_previous_build_and_its_core(self) -> None:
        with resolved_temp_dir() as root:
            state, old, new = self._registry(root)
            found = pb.find_previous_core(new, state=state)
        self.assertEqual((found["build"], Path(found["core"]), found["reason"]), ("0.98.5a-RC9", old, None))

    def test_a_core_whose_jars_differ_from_the_record_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            state, _, new = self._registry(root, tamper=True)
            found = pb.find_previous_core(new, state=state)
        self.assertIsNone(found["core"])
        self.assertIn("differ", found["reason"])

    def test_no_registry_entry_gives_a_reason_not_a_core(self) -> None:
        with resolved_temp_dir() as root:
            new = _core(root / "Starsector-RC10", "0.98.5a-RC10")
            found = pb.find_previous_core(new, state=root / "bridgeforge-state")
        self.assertIsNone(found["core"])
        self.assertIn("0.98.5a-RC10", found["reason"])

    def test_a_build_with_no_previous_build_recorded_gives_a_reason(self) -> None:
        from bridgeforge.targets import record_build

        with resolved_temp_dir() as root:
            new = _core(root / "Starsector-RC10", "0.98.5a-RC10")
            record_build(root / "state", new)
            found = pb.find_previous_core(new, state=root / "state")
        self.assertIsNone(found["core"])
        self.assertIn("no previous build", found["reason"])


class CompareTests(unittest.TestCase):
    def _workspace(self, root: Path) -> Path:
        (root / "ws" / "working").mkdir(parents=True)
        (root / "ws" / "working" / "mod_info.json").write_text(json.dumps({"id": "m", "name": "M", "version": "1"}), encoding="utf-8")
        return root / "ws"

    def test_a_damaged_registry_record_leaves_findings_unknown_instead_of_failing(self) -> None:
        with resolved_temp_dir() as root:
            new = _core(root / "Starsector-RC10", "0.98.5a-RC10")
            folder = root / "state" / "targets" / "0.98.5a-RC10"
            folder.mkdir(parents=True)
            (folder / "build.json").write_text("{not json", encoding="utf-8")
            result = pb.compare(self._workspace(root), [_finding(ASSET)], vanilla_core=new, state=root / "state")
        self.assertEqual((result["state"], set(result["statuses"].values())), (pb.UNKNOWN, {pb.UNKNOWN}))
        self.assertIn("could not be scanned", result["reason"])

    def test_nothing_to_label_scans_nothing(self) -> None:
        with resolved_temp_dir() as root:
            old = _core(root / "Starsector-RC9", "0.98.5a-RC9")
            with mock.patch.object(pb, "_previous_scan", side_effect=AssertionError("scanned")) as scan:
                result = pb.compare(self._workspace(root), [], vanilla_core=None, previous_core=old, needed=False)
        scan.assert_not_called()  # compare catches any scan error, so the call itself is the evidence
        self.assertEqual((result["state"], result["core"]), (pb.UNKNOWN, None))


class ValidationTests(unittest.TestCase):
    def _workspace(self, root: Path) -> Path:
        (root / "ws" / "working" / "reports").mkdir(parents=True)
        (root / "ws" / "reports").mkdir()
        return root / "ws"

    def test_newest_pass_in_the_run_log(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            runs = [{"test_id": "T1", "date": "2026-10-05", "verdict": "PASS"}, {"test_id": "T2", "date": "2026-11-01", "verdict": "FAIL"},
                    {"test_id": "T3", "date": "2026-10-20", "verdict": "PASS"}]
            (ws / "reports" / "live_runs.jsonl").write_text("\n".join(json.dumps(r) for r in runs) + "\n", encoding="utf-8")
            found = pb.last_validation(ws)
        self.assertEqual((found["date"], found["test_id"]), ("2026-10-20", "T3"))

    def test_the_archived_report_kept_for_a_retarget_counts(self) -> None:
        # restore-from-done --for-retarget keeps the archive's report as REVIVAL_REPORT.previous-build.md; no run log comes with it.
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            (ws / "working" / "reports" / "REVIVAL_REPORT.previous-build.md").write_text(
                "# Revival report\n\n## Live run RC8-G4 (2026-10-01, RC8 rig)\n\nok\n\n"
                "## Live probe run GRP1B-20261005 (group run, RC8 rig)\n\nLIVE_VALIDATED\n", encoding="utf-8")
            found = pb.last_validation(ws)
        # probe_record's heading has no date; the group run's id ends in it (Vayra's Sector's RC8 archive, 2026-10-05).
        self.assertEqual((found["date"], found["test_id"]), ("2026-10-05", "GRP1B-20261005"))

    def test_a_heading_in_a_report_that_is_not_live_validated_is_not_a_validation(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            (ws / "working" / "reports" / "REVIVAL_REPORT.md").write_text(
                "# Revival report\n\n## Live run DIAG-3 (2026-10-06, RC8 rig)\n\nREADY_FOR_LIVE_TEST\n", encoding="utf-8")
            self.assertIsNone(pb.last_validation(ws))

    def test_nothing_recorded_is_none(self) -> None:
        with resolved_temp_dir() as root:
            self.assertIsNone(pb.last_validation(self._workspace(root)))


class CheckDateTests(unittest.TestCase):
    DATES = {"saved-object-holds-market-ref": {"date": "2026-10-11", "commit": "e6a23407"},
             ASSET: {"date": "2026-09-01", "commit": "aaaa"}}

    def test_a_check_newer_than_the_validation_is_labelled_with_both_dates(self) -> None:
        saved = _finding("saved-object-holds-market-ref", file="jars/V.jar!a/B.class", evidence=["class:a.B"])
        old = _finding(ASSET)
        newer = pb.check_newer([saved, old], {"date": "2026-10-05", "test_id": "RC8-G4"}, self.DATES)
        self.assertEqual(newer, {_key(saved): {"check": "saved-object-holds-market-ref", "added": "2026-10-11",
                                               "commit": "e6a23407", "validated": "2026-10-05", "test_id": "RC8-G4"}})

    def test_a_check_dated_the_validation_day_is_not_labelled(self) -> None:
        # The id's date is the first time the id appears: a lower bound, so only a strictly later date is a claim.
        saved = _finding("saved-object-holds-market-ref")
        self.assertEqual(pb.check_newer([saved], {"date": "2026-10-11", "test_id": "T"}, self.DATES), {})

    def test_no_validation_or_no_date_labels_nothing(self) -> None:
        self.assertEqual(pb.check_newer([_finding("saved-object-holds-market-ref")], None, self.DATES), {})
        self.assertEqual(pb.check_newer([_finding("never-dated-id")], {"date": "2026-01-01", "test_id": "T"}, self.DATES), {})

    def test_the_committed_table_dates_every_literal_check_id(self) -> None:
        from bridgeforge.checks_index import gather

        literal = {key for key in gather().checks if "{" not in key}
        table = pb.load_check_dates()
        missing, extra = sorted(literal - set(table)), sorted(set(table) - literal)
        self.assertEqual(missing, [], "new finding ids need a date: run `python tools/check-dates.py` and commit "
                                      "bridgeforge/check_dates.json (a new id gets today's date)")
        self.assertEqual(extra, [], "ids no longer in the checks index: run `python tools/check-dates.py`")
        self.assertTrue(all(re.fullmatch(r"\d{4}-\d\d-\d\d", entry["date"]) for entry in table.values()))
        self.assertEqual(table["saved-object-holds-market-ref"]["date"], "2026-10-11")  # git log --first-parent, 96.2 lessons


class PacketTests(unittest.TestCase):
    COMPARISON = {"state": "COMPARED", "build": "0.98.5a-RC9", "target_build": "0.98.5a-RC10", "reason": None,
                  "statuses": {}, "check_newer": {}}

    def _packet(self, *findings: dict) -> dict:
        return {"id": "p", "finding": findings[0]["id"], "kind": "owner", "tier": "decision", "findings": list(findings)}

    def test_a_packet_is_pre_existing_only_when_every_finding_is(self) -> None:
        a, b = _finding(ASSET, file="a"), _finding(ASSET, file="b")
        comparison = dict(self.COMPARISON, statuses={_key(a): pb.PRE_EXISTING, _key(b): pb.INTRODUCED})
        mixed, = pb.annotate_packets([self._packet(a, b)], comparison)
        same, = pb.annotate_packets([self._packet(a)], comparison)
        self.assertEqual((mixed["previous_build"]["group"], same["previous_build"]["group"]), (pb.TARGET, pb.PRE_EXISTING))

    def test_an_unknown_finding_keeps_the_packet_out_of_pre_existing(self) -> None:
        a, b = _finding(ASSET, file="a"), _finding(ASSET, file="b")
        comparison = dict(self.COMPARISON, statuses={_key(a): pb.PRE_EXISTING})  # b's status was never established
        packet, = pb.annotate_packets([self._packet(a, b)], comparison)
        self.assertEqual(packet["previous_build"]["group"], pb.UNKNOWN)

    def test_annotating_leaves_the_packet_and_its_findings_unchanged(self) -> None:
        original = self._packet(_finding(ASSET))
        snapshot = json.dumps(original, sort_keys=True)
        pb.annotate_packets([original], self.COMPARISON)
        self.assertEqual(json.dumps(original, sort_keys=True), snapshot)

    def test_packet_text_names_the_build_and_the_check_dates(self) -> None:
        saved = _finding("saved-object-holds-market-ref")
        comparison = dict(self.COMPARISON, statuses={_key(saved): pb.PRE_EXISTING},
                          check_newer={_key(saved): {"check": saved["id"], "added": "2026-10-11", "commit": "e6a",
                                                     "validated": "2026-10-05", "test_id": "RC8-G4"}})
        packet, = pb.annotate_packets([self._packet(saved)], comparison)
        text = "\n".join(pb.packet_lines(packet))
        self.assertIn("already so on 0.98.5a-RC9", text)
        self.assertIn("2026-10-11", text)
        self.assertIn("2026-10-05", text)
        self.assertIn("RC8-G4", text)


def _two_core_scan(working, result, core):
    """Stand-in for a check: the asset finding is on both builds, the carrier one only on RC10."""
    result.findings.append(Finding(id=ASSET, category="data", severity="medium", classification="REVIEW", confidence="MEDIUM",
                                   explanation="graphics/a.png is missing", file="data/hulls/a.ship", evidence=["asset:a"]))
    if "RC10" in str(core):
        result.findings.append(Finding(id=CARRIER, category="ships", severity="medium", classification="REVIEW", confidence="MEDIUM",
                                       explanation="no bays", file="data/hulls/b.ship", evidence=["hull:b"]))


class ReviveTests(unittest.TestCase):
    def _revive(self, root: Path, previous: bool = True) -> tuple[dict, Path]:
        from bridgeforge.revive import revive

        old = _core(root / "FS" / "Starsector-RC9", "0.98.5a-RC9")
        new = _core(root / "FS" / "Starsector-RC10", "0.98.5a-RC10")
        workspace = root / "In operation" / "Mod"
        (workspace / "working").mkdir(parents=True)
        (workspace / "working" / "mod_info.json").write_text(
            json.dumps({"id": "mod", "name": "Mod", "version": "1", "gameVersion": "0.98.5a-RC10"}), encoding="utf-8")
        with mock.patch("bridgeforge.scan.scanner._scan_variant_validity", side_effect=_two_core_scan):
            result = revive(workspace, vanilla_core=new, previous_core=old if previous else None)
        return result, workspace

    def test_revive_md_lists_target_changes_before_pre_existing_findings(self) -> None:
        with resolved_temp_dir() as root:
            result, workspace = self._revive(root)
            text = (workspace / "reports" / "revive" / "REVIVE.md").read_text(encoding="utf-8")
            packets = {p["finding"]: json.loads((workspace / "reports" / "escalations" / f"{p['id']}.json").read_text(encoding="utf-8"))
                       for p in result["packets"]}
            packet_md = (workspace / "reports" / "escalations" / f"{packets[ASSET]['id']}.md").read_text(encoding="utf-8")
        self.assertEqual(result["previous_build"]["build"], "0.98.5a-RC9")
        self.assertEqual(packets[ASSET]["previous_build"]["group"], pb.PRE_EXISTING)
        self.assertEqual(packets[CARRIER]["previous_build"]["group"], pb.TARGET)
        introduced = text.index("What 0.98.5a-RC10 introduces or changes")
        already = text.index("Already so on 0.98.5a-RC9")
        self.assertLess(introduced, text.index(packets[CARRIER]["id"]))
        self.assertLess(text.index(packets[CARRIER]["id"]), already)
        self.assertLess(already, text.index(packets[ASSET]["id"]))
        self.assertIn("already so on 0.98.5a-RC9", packet_md)
        self.assertEqual({p["finding"]: p["previous_build"] for p in result["packets"] if p["finding"] in (ASSET, CARRIER)},
                         {ASSET: pb.PRE_EXISTING, CARRIER: pb.TARGET})

    def test_without_a_previous_core_every_packet_is_unknown_and_says_why(self) -> None:
        with resolved_temp_dir() as root:
            result, workspace = self._revive(root, previous=False)
            text = (workspace / "reports" / "revive" / "REVIVE.md").read_text(encoding="utf-8")
        self.assertEqual(result["previous_build"]["state"], pb.UNKNOWN)
        self.assertEqual({p["previous_build"] for p in result["packets"]}, {pb.UNKNOWN})
        self.assertIn("Not established (UNKNOWN)", text)
        self.assertNotIn("Already so on", text)


class SheetTests(unittest.TestCase):
    def test_the_sheet_says_per_mod_whether_the_previous_build_had_it_and_lists_target_rows_first(self) -> None:
        from bridgeforge.escalation.escalation_sheet import build_sheet

        def workspace(queue: Path, name: str, finding: str, group: str) -> None:
            reports = queue / name / "reports"
            (reports / "revive").mkdir(parents=True)
            (reports / "escalations").mkdir(parents=True)
            (queue / name / "working").mkdir()
            (reports / "revive" / "REVIVE.json").write_text(json.dumps({"status": "ESCALATED"}), encoding="utf-8")
            item = _finding(finding)
            status = {pb.TARGET: pb.INTRODUCED, pb.PRE_EXISTING: pb.PRE_EXISTING}[group]
            packet = {"id": f"{finding}--mod", "finding": finding, "tier": "decision", "kind": "owner", "findings": [item],
                      "previous_build": {"group": group, "build": "0.98.5a-RC9", "target_build": "0.98.5a-RC10",
                                         "statuses": {_key(item): status},
                                         "check_newer": {_key(item): {"check": finding, "added": "2026-10-11", "commit": "c",
                                                                      "validated": "2026-10-05", "test_id": "T"}}}}
            (reports / "escalations" / f"{finding}--mod.json").write_text(json.dumps(packet), encoding="utf-8")

        with resolved_temp_dir() as queue:
            workspace(queue, "A", ASSET, pb.PRE_EXISTING)
            workspace(queue, "B", ASSET, pb.PRE_EXISTING)
            workspace(queue, "C", CARRIER, pb.TARGET)
            rows = build_sheet(queue, quiet=True)
        self.assertEqual([r["finding"] for r in rows], [CARRIER, ASSET])  # fewer mods, but the target build's own: first
        self.assertEqual(rows[0]["previous_build"], "C: introduced by 0.98.5a-RC10")
        self.assertEqual(rows[1]["previous_build"], "A: already so on 0.98.5a-RC9;B: already so on 0.98.5a-RC9")
        self.assertIn("2026-10-11", rows[1]["check_newer"])
        self.assertIn("2026-10-05", rows[1]["check_newer"])


class ReportDraftTests(unittest.TestCase):
    def test_report_lines_carry_the_previous_build_label(self) -> None:
        a = _finding(ASSET)
        comparison = dict(PacketTests.COMPARISON, statuses={_key(a): pb.PRE_EXISTING})
        self.assertIn("already so on 0.98.5a-RC9", pb.finding_label(_key(a), comparison))
        self.assertIn("UNKNOWN", pb.finding_label("other|x|y", comparison))
        self.assertEqual(pb.finding_label(_key(a), None), "")

    def test_the_drafted_report_labels_review_items(self) -> None:
        from bridgeforge import revival_report_draft
        from bridgeforge.models import ScanResult, TargetProfile

        item = _finding(ASSET)

        def scan(root, *args, **kwargs):
            result = ScanResult(input_path=root, target=TargetProfile())
            result.add(**{k: item[k] for k in ("id", "category", "severity", "classification", "confidence", "explanation", "file", "evidence")})
            return result

        comparison = dict(PacketTests.COMPARISON, statuses={_key(item): pb.PRE_EXISTING})
        with resolved_temp_dir() as root:
            (root / "mod_info.json").write_text(json.dumps({"id": "m", "name": "M", "version": "1"}), encoding="utf-8")
            with mock.patch.object(revival_report_draft, "scan_mod", scan), \
                    mock.patch.object(revival_report_draft, "compile_loose_scripts", return_value={"status": "PASS", "error_count": 0, "files": []}):
                draft = revival_report_draft.draft_revival_report(root, root, previous_build=comparison)
        self.assertEqual(draft["status"], "OK")
        line = next(x for x in draft["report_text"].splitlines() if x.startswith(f"- [{ASSET}]"))
        self.assertIn("already so on 0.98.5a-RC9", line)


if __name__ == "__main__":
    unittest.main()

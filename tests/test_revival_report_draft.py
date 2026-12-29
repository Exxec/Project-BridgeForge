from __future__ import annotations

import unittest
from pathlib import Path

from bridgeforge.revival_report_draft import draft_revival_report, write_revival_report_draft
from bridgeforge.revival_audit import audit_revival
from tests.support import resolved_temp_dir, stub_core

OLD_BUMPED = "# old\n\n## 1.0+bf.2 (2026-12-17) (BridgeForge by Exxec)\n\nnote\n\nVersion 1.0+bf.1 -> 1.0+bf.2.\n\nREADY_FOR_LIVE_TEST\n"

def _clean_mod(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "mod_info.json").write_text(
        '{"id":"fixture","name":"Fixture","gameVersion":"0.98a","dependencies":[{"id":"lw_lazylib","name":"LazyLib"}]}',
        encoding="utf-8",
    )
    (root / "data" / "weapons").mkdir(parents=True)
    (root / "data" / "weapons" / "weapon_data.csv").write_text("id,name\nfixture_gun,Fixture Gun\n", encoding="utf-8")
    return root


class DraftHonoursBaselineTests(unittest.TestCase):
    def test_a_manual_finding_the_baseline_accepts_is_listed_not_blocking(self) -> None:
        import json

        from bridgeforge.baseline import finding_baseline_key
        from bridgeforge.models import TargetProfile
        from bridgeforge.scan.scanner import scan_mod

        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Fixture")
            (mod_dir / "data" / "weapons" / "weapon_data.csv").write_text("id,name\nfixture_gun,Fixture Gun,extra,more\n", encoding="utf-8")
            manual = [f for f in scan_mod(mod_dir, TargetProfile()).findings if f.classification == "MANUAL"]
            blocked = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
            (mod_dir / "reports").mkdir()
            (mod_dir / "reports" / "baseline.json").write_text(json.dumps({"findings": [finding_baseline_key(f) for f in manual]}), encoding="utf-8")
            accepted = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
        self.assertTrue(manual)
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual((accepted["status"], accepted["accepted_by_baseline"]), ("OK", len(manual)))
        self.assertIn("## Accepted by baseline", accepted["report_text"])
        self.assertIn(f"[{manual[0].id}]", accepted["report_text"])


class DraftRevivalReportTests(unittest.TestCase):
    """A clean mod (0 MANUAL, compile PASS) can skip hand-authoring REVIVAL_REPORT.md/PLAN.md."""

    def test_a_clean_mod_gets_a_drafted_ready_for_live_test_report_and_plan(self) -> None:
        with resolved_temp_dir() as root:
            mod_dir = _clean_mod(root / "Fixture")
            draft = draft_revival_report(mod_dir, vanilla_core=None)
            self.assertEqual(draft["status"], "BLOCKED")
            self.assertTrue(any("vanilla-core" in reason for reason in draft["blocking"]))

    def test_without_manual_findings_and_with_a_real_vanilla_core_stub_drafts_ok(self) -> None:
        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Fixture")
            draft = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
            self.assertEqual(draft["status"], "OK")
            self.assertEqual(draft["completion_status"], "READY_FOR_LIVE_TEST")
            self.assertTrue(draft["report_text"].rstrip().endswith("READY_FOR_LIVE_TEST"))
            self.assertIn("LazyLib", draft["report_text"])
            self.assertIn("- [x] COMPILE", draft["plan_text"])
            self.assertIn("- [ ] LIVE STARSECTOR TEST", draft["plan_text"])

    def test_the_scan_targets_the_build_the_given_core_reports(self) -> None:
        # 104.8: Unofficial-New-Game-Plus on RC10 (2026-12-19): the draft scanned with the default target (0.98.x, read as
        # 0.98a), so a mod declaring 0.98.5a-RC10 drew "another version ... than the configured target (0.98a)".
        from tests.bound_runs import write_core_build

        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            write_core_build(vanilla_core, "0.98.5a-RC10")
            mod_dir = _clean_mod(root / "Fixture")
            info = mod_dir / "mod_info.json"
            info.write_text(info.read_text(encoding="utf-8").replace('"0.98a"', '"0.98.5a-RC10"'), encoding="utf-8")
            current = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
            info.write_text(info.read_text(encoding="utf-8").replace('"0.98.5a-RC10"', '"0.97a-RC11"'), encoding="utf-8")
            older = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
        self.assertNotIn("mod-info-game-version-inexact", current["report_text"])
        self.assertIn("than the configured target (0.98.5a-RC10)", older["report_text"])

    def test_a_manual_finding_blocks_the_draft(self) -> None:
        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = root / "Fixture"
            (mod_dir).mkdir(parents=True)
            # No mod_info.json at all -> missing-mod-info, a MANUAL finding.
            draft = draft_revival_report(mod_dir, vanilla_core=vanilla_core)
            self.assertEqual(draft["status"], "BLOCKED")
            self.assertTrue(any("missing-mod-info" in reason for reason in draft["blocking"]))

    def test_write_creates_both_files_and_refuses_to_clobber_without_force(self) -> None:
        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Fixture")
            written = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            self.assertEqual(written["status"], "WRITTEN")
            report_path = mod_dir / "reports" / "REVIVAL_REPORT.md"
            plan_path = mod_dir / "reports" / "REVIVAL_PLAN.md"
            self.assertTrue(report_path.is_file())
            self.assertTrue(plan_path.is_file())

            refused = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            self.assertEqual(refused["status"], "REFUSED")
            self.assertEqual(len(refused["existing"]), 2)

            forced = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core, force=True)
            self.assertEqual(forced["status"], "WRITTEN")

    def test_after_bump_version_the_old_pair_is_kept_under_its_version_and_redrafted(self) -> None:
        # ROADMAP-3 98.23 (e): revive --draft-report refused to replace the report `bump-version` had just extended.
        from bridgeforge.workspace_tools import bump_version

        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Mod" / "working")
            info = mod_dir / "mod_info.json"
            info.write_text(info.read_text(encoding="utf-8").replace('"name":"Fixture"', '"name":"Fixture","version":"1.0+bf.1"'),
                            encoding="utf-8")
            self.assertEqual(write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)["status"], "WRITTEN")
            old_plan = (mod_dir / "reports" / "REVIVAL_PLAN.md").read_text(encoding="utf-8")
            bump_version(root / "Mod", "Fixed a crash.", day="2026-12-17", changelog=root / "MOD_CHANGELOG.md")
            bumped = (mod_dir / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8")
            redrafted = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            kept_report = (mod_dir / "reports" / "REVIVAL_REPORT.1.0+bf.1.md").read_text(encoding="utf-8")
            kept_plan = (mod_dir / "reports" / "REVIVAL_PLAN.1.0+bf.1.md").read_text(encoding="utf-8")
            new_report = (mod_dir / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8")
            again = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)  # the redraft is not a bump: refused
        self.assertEqual(redrafted["status"], "WRITTEN")
        self.assertEqual(len(redrafted["kept_previous"]), 2)
        self.assertEqual((kept_report, kept_plan), (bumped, old_plan))
        self.assertNotIn("Version 1.0+bf.1 -> 1.0+bf.2.", new_report)
        self.assertEqual(again["status"], "REFUSED")

    def test_a_second_redraft_of_the_same_bump_never_overwrites_the_kept_copy(self) -> None:
        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Fixture")
            info = mod_dir / "mod_info.json"
            info.write_text(info.read_text(encoding="utf-8").replace('"name":"Fixture"', '"name":"Fixture","version":"1.0+bf.2"'),
                            encoding="utf-8")
            reports = mod_dir / "reports"
            reports.mkdir()
            (reports / "REVIVAL_REPORT.md").write_text(OLD_BUMPED, encoding="utf-8")
            (reports / "REVIVAL_REPORT.1.0+bf.1.md").write_text("earlier copy\n", encoding="utf-8")
            redrafted = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            earlier = (reports / "REVIVAL_REPORT.1.0+bf.1.md").read_text(encoding="utf-8")
            second = (reports / "REVIVAL_REPORT.1.0+bf.1-2.md").read_text(encoding="utf-8")
        self.assertEqual(redrafted["status"], "WRITTEN")
        self.assertEqual((earlier, second), ("earlier copy\n", OLD_BUMPED))

    def _bumped_fixture(self, root: Path, report: str) -> tuple[Path, Path]:
        vanilla_core = root / "vanilla-core"
        stub_core(vanilla_core)
        mod_dir = _clean_mod(root / "Fixture")
        info = mod_dir / "mod_info.json"
        info.write_text(info.read_text(encoding="utf-8").replace('"name":"Fixture"', '"name":"Fixture","version":"1.0+bf.1"'),
                        encoding="utf-8")
        (mod_dir / "reports").mkdir()
        (mod_dir / "reports" / "REVIVAL_REPORT.md").write_text(report, encoding="utf-8")
        return mod_dir, vanilla_core

    def test_a_live_run_recorded_after_the_bump_is_never_moved_aside(self) -> None:
        # Review of 98.23 (e): probe_record appends `## Live run <id>` and the verdict after the bump section, version unchanged.
        report = ("# Revival report\n\nLIVE_VALIDATED\n\n## 1.0+bf.1 (2026-12-17) (BridgeForge by Exxec)\n\nFixed.\n\n"
                  "Version 1.0 -> 1.0+bf.1.\n\nREADY_FOR_LIVE_TEST\n\n## Live run T1\n\nPassed.\n\nLIVE_VALIDATED\n")
        with resolved_temp_dir() as root:
            mod_dir, vanilla_core = self._bumped_fixture(root, report)
            result = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            kept = sorted(p.name for p in (mod_dir / "reports").glob("REVIVAL_*.*.md"))
            unchanged = (mod_dir / "reports" / "REVIVAL_REPORT.md").read_text(encoding="utf-8") == report
        self.assertEqual(result["status"], "REFUSED")
        self.assertEqual(kept, [])
        self.assertTrue(unchanged)

    def test_a_bump_tail_with_a_settled_status_after_it_is_refused(self) -> None:
        report = "# R\n\nVersion 1.0 -> 1.0+bf.1.\n\nREADY_FOR_LIVE_TEST\n\nSUPERSEDED\n"
        with resolved_temp_dir() as root:
            mod_dir, vanilla_core = self._bumped_fixture(root, report)
            result = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
        self.assertEqual(result["status"], "REFUSED")

    def test_the_kept_report_and_plan_share_one_suffix(self) -> None:
        report = "# R\n\nVersion 1.0 -> 1.0+bf.1.\n\nREADY_FOR_LIVE_TEST\n"
        with resolved_temp_dir() as root:
            mod_dir, vanilla_core = self._bumped_fixture(root, report)
            reports = mod_dir / "reports"
            (reports / "REVIVAL_PLAN.md").write_text("plan\n", encoding="utf-8")
            (reports / "REVIVAL_REPORT.1.0.md").write_text("earlier\n", encoding="utf-8")  # only the report's name is taken
            result = write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
        self.assertEqual(sorted(Path(p).name for p in result["kept_previous"]), ["REVIVAL_PLAN.1.0-2.md", "REVIVAL_REPORT.1.0-2.md"])

    def test_the_drafted_pair_satisfies_audit_revivals_own_structural_checks(self) -> None:
        """The point of drafting is that `release`'s own gate (audit_revival) can read it - not
        just that it looks like a report. Package attestation is skipped (no archive yet), so
        audit_revival should report REVIEW (a warning about the missing archive), never FAIL."""
        with resolved_temp_dir() as root:
            vanilla_core = root / "vanilla-core"
            stub_core(vanilla_core)
            mod_dir = _clean_mod(root / "Fixture")
            write_revival_report_draft(mod_dir, vanilla_core=vanilla_core)
            audit = audit_revival(mod_dir)
            self.assertEqual(audit["status"], "REVIEW")
            self.assertEqual(audit["declared_completion_status"], "READY_FOR_LIVE_TEST")
            error_ids = [issue["id"] for issue in audit["issues"] if issue["severity"] == "ERROR"]
            self.assertEqual(error_ids, [])

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from bridgeforge.automation import TIER_ORDER, bucket, tier_for, tiered_ids
from bridgeforge.checks_index import gather
from bridgeforge.cli import main
from bridgeforge.finding_stats import FindingStatsError, finding_stats, render
from bridgeforge.fixers import SUPPORTED_FINDINGS
from tests.support import resolved_temp_dir


def _workspace(queue: Path, name: str, finding_ids: list[str], *, scan_name: str = "scan-1") -> Path:
    workspace = queue / name
    (workspace / "working").mkdir(parents=True)
    (workspace / "working" / "mod_info.json").write_text('{"id": "%s"}' % name.lower(), encoding="utf-8")
    scan = workspace / "reports" / scan_name
    scan.mkdir(parents=True)
    findings = [{"id": finding_id, "classification": "REVIEW", "file": "data/x"} for finding_id in finding_ids]
    (scan / "bridgeforge.compat.json").write_text(json.dumps({"findings": findings}), encoding="utf-8")
    return workspace


def _ledger(workspace: Path, *entries: dict) -> None:
    ledger = workspace / "reports" / "escalations" / "ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("".join(json.dumps(entry) + "\n" for entry in entries) + "not json\n", encoding="utf-8")


class TierTableTests(unittest.TestCase):
    def test_every_scan_finding_id_has_a_tier(self):
        # A new check must be placed in automation_tiers.json, or finding-stats would call it unclassified.
        missing = sorted(set(gather().checks) - tiered_ids())
        self.assertEqual(missing, [], "add these ids to bridgeforge/automation_tiers.json")

    def test_tiers_and_patterns(self):
        self.assertEqual(tier_for("json-hash-comment"), "none")
        self.assertEqual(tier_for("bundled-lazylib"), "decision")          # bundled-{...}
        self.assertEqual(tier_for("lazylib-drawable-string-draw"), "code")  # lazylib-drawable-string-{...}
        self.assertEqual(tier_for("never-heard-of-it"), "unclassified")
        self.assertEqual(bucket(["auto", "code", "none"]), "code")
        self.assertEqual(bucket([]), "none")

    def test_auto_tier_names_real_fixers(self):
        table = json.loads(Path("bridgeforge/automation_tiers.json").read_text(encoding="utf-8"))["findings"]
        for finding_id, tier in table.items():
            if tier == "auto":
                self.assertIn(finding_id, SUPPORTED_FINDINGS, f"{finding_id} is '{tier}' but has no fixer")

    def test_every_fixer_is_reachable_from_revive(self):
        # revive only runs fixers for 'auto' findings and packets 'input' ones for the owner; a fixer
        # under any other tier is never used (found 2026-09-27: three fixers from the local history
        # were tiered code/input/decision).
        from bridgeforge.fixers import SUPPORTED_FINDINGS

        # Item 73 B1/B6 (2026-10-18): REVIEW-tier fixers with refusal rules that stay tier code/input on purpose and run
        # through the `fix` command; whether revive should try them first is an open decision for the coordinator.
        # Item 73 B4 (item 75 R4): the preset field merge applies only an approved field-specific proposal or a matching
        # semantic ruling, so it is tier decision and runs through `fix` with that approval, never unattended in revive.
        review_only = {"orbit-period-computed-unguarded", "system-generation-unguarded", "preset-entry-drops-vanilla-fields"}
        # 98.23 (l): a fixer whose finding the owner accepted as authored for every mod is kept for `fix` by hand only.
        from bridgeforge.standing_acceptance import standing_acceptances

        review_only |= {entry["finding"] for entry in standing_acceptances()}
        stranded = sorted(f for f in SUPPORTED_FINDINGS if tier_for(f) not in ("auto", "input") and f not in review_only)
        self.assertEqual(stranded, [])


class FindingStatsTests(unittest.TestCase):
    def _queue(self, root: Path) -> Path:
        queue = root / "In operation"
        _workspace(queue, "DataOnly", ["json-hash-comment", "mod-info-game-version-inexact"])        # auto
        _workspace(queue, "Almost", ["removed-api-call", "json-empty-array-element"])            # mechanical
        _workspace(queue, "OneDecision", ["content-reference-unresolved", "json-hash-comment"])      # decision
        java = _workspace(queue, "Java", ["loose-script-compile-error", "legacy-vanilla-class-import"])  # code
        _workspace(queue, "Odd", ["brand-new-check"])
        (queue / "Unscanned" / "working").mkdir(parents=True)
        (queue / "Unscanned" / "working" / "mod_info.json").write_text("{}", encoding="utf-8")
        (queue / "notes").mkdir()
        _ledger(java, *[{"finding": "loose-script-compile-error", "outcome": "APPLIED", "runner": "agent"}] * 2,
                {"finding": "loose-script-compile-error", "outcome": "FAILED", "runner": "agent"})
        _ledger(queue / "Almost", {"finding": "loose-script-compile-error", "outcome": "VERIFIED", "runner": "agent"},
                {"finding": "removed-api-call", "outcome": "APPLIED", "runner": "fixer"})
        return queue

    def test_buckets_unlocks_and_promotion(self):
        with resolved_temp_dir() as root:
            stats = finding_stats([self._queue(root)])
        buckets = {mod["workspace"]: (mod["bucket"], mod["projected_bucket"]) for mod in stats["mods"]}
        self.assertEqual(buckets, {"DataOnly": ("auto", "auto"), "Almost": ("mechanical", "auto"), "OneDecision": ("decision", "decision"),
                                   "Java": ("code", "code"), "Odd": ("unclassified", "unclassified")})
        self.assertEqual((stats["unattended_now"], stats["unattended_with_mechanical_fixers"]), (1, 2))
        self.assertEqual(stats["unscanned"][0]["workspace"], "Unscanned")
        self.assertEqual(stats["unclassified_ids"], ["brand-new-check"])
        unlocks = {row["id"]: row["unlocks"] for row in stats["by_finding"]}
        self.assertEqual(unlocks["json-empty-array-element"], 1)   # the only thing between Almost and unattended
        self.assertEqual(unlocks["content-reference-unresolved"], 1)
        self.assertEqual(unlocks["loose-script-compile-error"], 0)     # Java has two blockers
        self.assertNotIn("json-hash-comment", unlocks)                  # tier none is not listed
        self.assertEqual(stats["promote_to_fixer"], [{"id": "loose-script-compile-error", "verified_fixes": 3, "mods": ["Almost", "Java"], "tier": "code"}])
        text = render(stats)
        self.assertIn("Unattended now (fixers only): 1 (20%)", text)
        self.assertIn("Unattended if every `mechanical` finding had a fixer: 2 (40%)", text)
        self.assertIn("`loose-script-compile-error` (code): 3 verified fixes in Almost, Java", text)
        self.assertIn("- Unscanned: no stored scan", text)

    def test_findings_the_mod_baseline_accepts_do_not_count(self):
        with resolved_temp_dir() as root:
            queue = root / "q"
            workspace = _workspace(queue, "Accepted", ["content-reference-unresolved", "json-hash-comment"])
            (workspace / "working" / "reports").mkdir()
            (workspace / "working" / "reports" / "baseline.json").write_text(
                json.dumps({"findings": ["content-reference-unresolved|data/x|"]}), encoding="utf-8")
            stats = finding_stats([queue])
        mod = stats["mods"][0]
        self.assertEqual((mod["bucket"], mod["accepted_by_baseline"]), ("none", 1))
        self.assertEqual(stats["unattended_now"], 1)

    def test_done_archive_layout_scans_the_shipped_copy_with_its_archived_baseline(self):
        # 2026-11-15 (owner: scan the entire mod archive against 0.98.5a): Done/<Mod>/ holds the shipped copy in
        # Done/<Mod>/<Mod>/, the author's original/ (never scanned) and workspace/baseline.json; _-folders are history.
        with resolved_temp_dir() as root:
            done = root / "Done"
            shipped = done / "Arc" / "Arc"
            (shipped / "data" / "config").mkdir(parents=True)
            (shipped / "mod_info.json").write_text('{"id": "arc", "name": "Arc", "version": "1", "gameVersion": "0.98a-RC8"}', encoding="utf-8")
            (shipped / "data" / "config" / "settings.json").write_text('{\n# hash comment\n"a": 1}\n', encoding="utf-8")
            (done / "Arc" / "original" / "Arc").mkdir(parents=True)
            (done / "Arc" / "original" / "Arc" / "mod_info.json").write_text('{"id": "arc"}', encoding="utf-8")
            (done / "Arc" / "workspace").mkdir()
            (done / "Arc" / "workspace" / "baseline.json").write_text(json.dumps({"findings": ["json-hash-comment|data/config/settings.json|"]}),
                                                                      encoding="utf-8")
            (done / "_previous" / "Old").mkdir(parents=True)
            (done / "_previous" / "Old" / "mod_info.json").write_text('{"id": "old"}', encoding="utf-8")
            stats = finding_stats([done], scan=True)
        self.assertEqual([m["workspace"] for m in stats["mods"]], ["Arc"])
        self.assertIn(str(Path("Done") / "Arc" / "Arc"), stats["mods"][0]["source"])
        self.assertEqual(stats["unscanned"], [])

    def test_latest_scan_wins_and_fresh_scan(self):
        import os

        with resolved_temp_dir() as root:
            queue = root / "q"
            workspace = _workspace(queue, "Mod", ["loose-script-compile-error"], scan_name="scan-old")
            newer = _workspace(root / "tmp", "Mod", ["json-hash-comment"], scan_name="scan-new")
            (newer / "reports" / "scan-new").rename(workspace / "reports" / "scan-new")
            os.utime(workspace / "reports" / "scan-old" / "bridgeforge.compat.json", (1, 1))
            stored = finding_stats([workspace])  # a single workspace as the root
            fresh = finding_stats([queue], scan=True)
        self.assertEqual(stored["mods"][0]["bucket"], "none")
        self.assertTrue(fresh["mods"][0]["source"].startswith("scanned "))

    def test_checkpoint_resumes_an_interrupted_run(self):
        from unittest import mock

        import bridgeforge.finding_stats as fs

        class Stop(Exception):
            pass

        def stop_after_two(done, total, record, seconds, resumed):
            if done == 2:
                raise Stop

        with resolved_temp_dir() as root:
            queue = self._queue(root)
            checkpoint = root / "out" / fs.CHECKPOINT_NAME
            whole = finding_stats([queue])
            with self.assertRaises(Stop):
                finding_stats([queue], checkpoint=checkpoint, progress=stop_after_two)
            self.assertEqual(len(checkpoint.read_text(encoding="utf-8").splitlines()), 3)  # header + 2 records
            with open(checkpoint, "a", encoding="utf-8") as handle:
                handle.write('{"workspace": "cut sh')  # a line an interrupted write left behind
            seen = []
            with mock.patch.object(fs, "_workspace_record", wraps=fs._workspace_record) as scanned:
                resumed = finding_stats([queue], checkpoint=checkpoint, progress=lambda *a: seen.append(a[4]))
            self.assertEqual(scanned.call_count, whole["workspaces"] - 2)
            self.assertEqual(seen[:2], [True, True])
            self.assertEqual({k: v for k, v in resumed.items() if k != "note"}, {k: v for k, v in whole.items() if k != "note"})
            # Different options: the old checkpoint is ignored and rewritten.
            with mock.patch.object(fs, "_workspace_record", wraps=fs._workspace_record) as scanned:
                finding_stats([queue], scan=True, checkpoint=checkpoint)
            self.assertEqual(scanned.call_count, whole["workspaces"])

    def test_cli_scan_prints_progress_and_clears_checkpoint(self):
        with resolved_temp_dir() as root:
            queue = self._queue(root)
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(main(["finding-stats", str(queue), "--scan", "--write", str(root / "out"), "--max-unread-share", "1", "--jobs", "1"]), 0)
            self.assertFalse((root / "out" / "FINDING_STATS.partial.jsonl").exists())
            self.assertTrue((root / "out" / "FINDING_STATS.md").is_file())
        self.assertIn("[1/6] Almost:", err.getvalue())
        self.assertIn("[6/6] Unscanned:", err.getvalue())

    def test_a_second_write_reports_what_moved_since_the_last_run(self):
        # P15 item 20.3: measure the effect of a fixer instead of recomputing it by hand.
        with resolved_temp_dir() as root:
            queue = self._queue(root)
            out = root / "out"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                main(["finding-stats", str(queue), "--write", str(out)])
                (queue / "Almost" / "reports" / "scan-1" / "bridgeforge.compat.json").write_text(
                    json.dumps({"findings": [{"id": "json-hash-comment", "classification": "REVIEW", "file": "data/x"}]}), encoding="utf-8")
                main(["finding-stats", str(queue), "--write", str(out)])
            text = (out / "FINDING_STATS.md").read_text(encoding="utf-8")
            kept = (out / "FINDING_STATS.previous.json").is_file()
        self.assertIn("## Since the last run", text)
        self.assertIn("| Almost | mechanical | none |", text)
        self.assertTrue(kept)

    def test_cli(self):
        with resolved_temp_dir() as root:
            queue = self._queue(root)
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["finding-stats", str(queue), "--write", str(root / "out"), "--max-unread-share", "1"]), 0)
                self.assertEqual(main(["finding-stats", str(queue), "--json", "--max-unread-share", "1"]), 0)
                self.assertEqual(main(["finding-stats", str(root / "missing")]), 2)
            written = (root / "out" / "FINDING_STATS.md").read_text(encoding="utf-8")
        self.assertIn("# Finding stats (5 of 6 workspaces, latest registered scan)", out.getvalue())
        self.assertIn("## What to automate next", written)
        with self.assertRaises(FindingStatsError):
            finding_stats([Path("definitely/not/here")])
        self.assertEqual(TIER_ORDER[0], "none")


if __name__ == "__main__":
    unittest.main()

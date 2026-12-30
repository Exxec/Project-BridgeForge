"""Coverage in every corpus command (ROADMAP-3 104.1): how much each whole-corpus command read, what it skipped and why, and
a failing exit when the share it could not read passes --max-unread-share. Found 2026-12-18: done-audit had reported 193 of
354 Done/ archives as NO_MOD_ROOT for weeks and checked nothing in them (100.19)."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import corpus_coverage as cov
from bridgeforge.cli import main
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

GOOD = cov.Reason("good reason", cov.UNREAD)
RULE = cov.Reason("a rule", cov.BY_RULE)


class TallyTests(unittest.TestCase):
    def test_read_plus_skipped_is_the_total_and_by_rule_skips_leave_the_share(self) -> None:
        result = cov.tally(8, [GOOD, GOOD, RULE, RULE, RULE])
        self.assertEqual((result["total"], result["read"], result["skipped"], result["unread"]), (13, 8, 5, 2))
        self.assertEqual(result["unread_share"], 0.2)  # 2 of 10: the three by-rule skips are not in the denominator
        self.assertEqual((result["could_not_read"], result["by_rule"]), ({"good reason": 2}, {"a rule": 3}))

    def test_the_done_audit_of_2026_12_18_fails_and_the_corpus_after_100_19_passes(self) -> None:
        before = cov.tally(161, [cov.NO_MOD_ROOT] * 193)  # NO_MOD_ROOT 193, CLEAN 11 + STALE 149 + one more read
        after = cov.tally(348, [cov.NO_MOD_ROOT] * 5 + [cov.CLOSED])
        self.assertTrue(cov.exceeded(before, cov.DEFAULT_MAX_UNREAD_SHARE))
        self.assertFalse(cov.exceeded(after, cov.DEFAULT_MAX_UNREAD_SHARE))

    def test_the_limit_itself_passes_and_nothing_unread_never_fails(self) -> None:
        self.assertFalse(cov.exceeded(cov.tally(9, [GOOD]), 0.10))  # exactly 10%
        self.assertTrue(cov.exceeded(cov.tally(8, [GOOD]), 0.10))  # 11.1%
        self.assertFalse(cov.exceeded(cov.tally(0, [RULE, RULE]), 0.0))
        self.assertEqual(cov.tally(0, [])["unread_share"], 0.0)  # read 0 of 0: nothing there, nothing unread

    def test_a_skip_must_be_a_declared_reason_of_a_known_kind(self) -> None:
        with self.assertRaises(TypeError):
            cov.tally(1, ["no mod_info.json"])
        with self.assertRaises(ValueError):
            cov.Reason("x", "maybe")
        with self.assertRaises(ValueError):
            cov.tally(-1, [])

    def test_merge_adds_tallies(self) -> None:
        merged = cov.merge(cov.tally(3, [GOOD]), cov.tally(2, [GOOD, RULE]))
        self.assertEqual((merged["read"], merged["could_not_read"], merged["by_rule"]), (5, {"good reason": 2}, {"a rule": 1}))


class LineAndExitTests(unittest.TestCase):
    def test_the_line_names_both_kinds_of_skip(self) -> None:
        self.assertEqual(cov.line(cov.tally(348, [cov.NO_MOD_ROOT] * 5 + [cov.CLOSED])),
                         "coverage: read 348 of 354; skipped 6 (could not read: no mod_info.json found 5; "
                         "by rule: closed by the owner (SUPERSEDED or NOT_REVIVABLE) 1)")
        self.assertEqual(cov.line(cov.tally(4, [])), "coverage: read 4 of 4; nothing skipped")

    def test_finish_prints_the_line_and_fails_past_the_share(self) -> None:
        out = io.StringIO()
        self.assertEqual(cov.finish(cov.tally(1, [GOOD]), 0.10, out), cov.EXIT_LOW_COVERAGE)
        self.assertIn("coverage: read 1 of 2", out.getvalue())
        self.assertIn("coverage too low: 1 of 2 item(s) could not be read (50.0%; good reason 1)", out.getvalue())
        out = io.StringIO()
        self.assertEqual(cov.finish(cov.tally(1, [GOOD]), 1.0, out), 0)
        self.assertNotIn("too low", out.getvalue())

    def test_the_option_takes_a_share_between_0_and_1(self) -> None:
        parser = argparse.ArgumentParser()
        cov.add_argument(parser)
        self.assertEqual(parser.parse_args([]).max_unread_share, 0.10)
        self.assertEqual(parser.parse_args(["--max-unread-share", "0.5"]).max_unread_share, 0.5)
        for bad in ("1.5", "-0.1", "ten"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(["--max-unread-share", bad])
        self.assertEqual(cov.limit(argparse.Namespace()), cov.DEFAULT_MAX_UNREAD_SHARE)


class DoneAuditCoverageTests(unittest.TestCase):
    def test_coverage_counts_unread_closed_and_underscore_folders(self) -> None:
        from bridgeforge.done_audit import coverage

        records = [{"status": "CLEAN"}, {"status": "STALE"}, {"status": "NO_MOD_ROOT"}, {"status": "ERROR"},
                   {"status": "SUPERSEDED", "closed": True}]
        result = coverage(records, underscore_folders=2)
        self.assertEqual((result["read"], result["unread"], result["total"]), (2, 2, 7))
        self.assertEqual(result["by_rule"], {cov.UNDERSCORE.text: 2, cov.CLOSED.text: 1})

    def test_this_machines_own_archives_are_judged_against_its_target(self) -> None:
        with resolved_temp_dir() as root:
            for folder in ("Done", "In operation", "state", "core", "given"):
                (root / folder).mkdir()
            for core in ("core", "given"):
                _write(root / core / "starfarer.api.jar", "jar")
            result = {"counts": {}, "coverage": {"read": 1, "unread": 0, "total": 1, "by_rule": {}, "failed": []}}

            def judged(*words: str) -> tuple[int, object, str]:
                err = io.StringIO()
                with (mock.patch("bridgeforge.substitutes.REPO_ROOT", root), mock.patch("bridgeforge.cmd_archive.state_dir", return_value=root / "state"),
                      mock.patch("bridgeforge.done_audit.done_audit", return_value=result) as run, mock.patch("bridgeforge.corpus_coverage.finish", return_value=0),
                      contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err)):
                    code = main(["done-audit", "--jobs", "1", *words])  # a busy machine gets fewer workers and says so
                return code, run.call_args.kwargs["vanilla_core"] if run.called else "not run", err.getvalue()

            self.assertEqual((0, None), judged()[:2])
            self.assertIn("no core given", judged()[2])
            _write(root / "state" / "target.json", json.dumps({"schema_version": 1, "build": "1.0", "core": str(root / "core")}))
            self.assertEqual((0, root / "core", ""), judged())
            self.assertEqual((0, root / "given"), judged("--vanilla-core", str(root / "given"))[:2])
            self.assertEqual((0, None), judged("--done", str(root / "Done"))[:2])  # somebody else's folder: no build is assumed
            (root / "core" / "starfarer.api.jar").unlink()
            self.assertEqual((2, "not run"), judged()[:2])

    def test_the_cli_fails_when_most_archives_have_no_mod_root(self) -> None:
        with resolved_temp_dir() as root:
            done, queue = root / "Done", root / "queue"
            queue.mkdir()
            _write(done / "Mod" / "mod_info.json", '{"id": "m", "version": "1"}')
            _write(done / "Tool" / "readme.txt", "not a mod")
            _write(done / "Cache" / "x.dds", "not a mod")
            _write(done / "_previous" / "Old" / "mod_info.json", '{"id": "o"}')
            err, json_out = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                failed = main(["done-audit", "--done", str(done), "--queue", str(queue), "--quiet"])
            with contextlib.redirect_stdout(json_out), contextlib.redirect_stderr(io.StringIO()):
                accepted = main(["done-audit", "--done", str(done), "--queue", str(queue), "--quiet", "--json",
                                 "--max-unread-share", "1"])
            report = (done / "DONE_AUDIT.md").read_text(encoding="utf-8")
            written = json.loads((done / "DONE_AUDIT.json").read_text(encoding="utf-8"))
        self.assertEqual((failed, accepted), (cov.EXIT_LOW_COVERAGE, 0))
        self.assertIn("coverage: read 1 of 4; skipped 3 (could not read: no single mod folder", err.getvalue())
        self.assertIn("coverage too low: 2 of 3", err.getvalue())
        self.assertIn("coverage: read 1 of 4", report)
        self.assertEqual(written["coverage"]["by_rule"], {cov.UNDERSCORE.text: 1})
        self.assertEqual(json.loads(json_out.getvalue())["coverage"]["read"], 1)  # stdout stays one JSON document


def _fake_impact(folder, old, new, providers) -> dict:
    return {"id": None, "version": None, "path": str(folder), "verdict": "CLEAN", "linkage": [], "interfaces": [], "data": [],
            "sources": [], "touches": {}, "resolved_on_new": [], "next": [], "fixers_only": False}


class TargetImpactCoverageTests(unittest.TestCase):
    def _tree(self, root: Path) -> None:
        for core in ("old", "new"):
            (root / core).mkdir()
            (root / core / "starfarer.api.jar").write_bytes(b"")
        _write(root / "Done" / "Mod" / "Mod" / "mod_info.json", '{"id": "m"}')
        _write(root / "Done" / "Flat" / "mod_info.json", '{"id": "f"}')
        _write(root / "Done" / "TriOS" / "TriOS.exe", "a tool, not a mod")
        _write(root / "Done" / "_replaced-2026-12-18" / "Mod" / "mod_info.json", '{"id": "m"}')

    def test_a_folder_holding_no_mod_is_counted_not_dropped(self) -> None:
        from bridgeforge import target_impact as module

        with resolved_temp_dir() as root:
            self._tree(root)
            found, skipped = module.discover_with_skips([root / "Done"])
            with mock.patch.object(module, "mod_impact", side_effect=_fake_impact):
                result = module.target_impact([root / "Done"], root / "old", root / "new")
        self.assertEqual([label for label, _ in found], ["Done/Flat", "Done/Mod"])
        self.assertCountEqual(skipped, [("Done/TriOS", cov.NO_MOD_ROOT), ("Done/_replaced-2026-12-18", cov.UNDERSCORE)])
        self.assertEqual((result["coverage"]["read"], result["coverage"]["unread"], result["coverage"]["total"]), (2, 1, 4))
        self.assertEqual(result["not_read"], [{"mod": "Done/TriOS", "reason": cov.NO_MOD_ROOT.text}])
        self.assertIn("Could not read: Done/TriOS", module.render(result))

    def test_the_cli_exits_3_past_the_share_and_0_with_a_higher_one(self) -> None:
        from bridgeforge import target_impact as module

        with resolved_temp_dir() as root:
            self._tree(root)
            args = [str(root / "old"), str(root / "new"), str(root / "Done"), "--quiet", "--jobs", "1"]
            err = io.StringIO()
            with mock.patch.object(module, "mod_impact", side_effect=_fake_impact), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                low = main(["target-impact", *args])
                accepted = main(["target-impact", *args, "--max-unread-share", "0.5"])
        self.assertEqual((low, accepted), (cov.EXIT_LOW_COVERAGE, 0))
        self.assertIn("coverage: read 2 of 4", err.getvalue())


class TargetBumpCoverageTests(unittest.TestCase):
    def test_a_half_read_corpus_does_not_become_the_target_and_keeps_its_checkpoint(self) -> None:
        from bridgeforge.target_bump import bump
        from bridgeforge.targets import load_target, set_target
        from tests.test_target_bump import _core, _mod

        with resolved_temp_dir() as root:
            state = root / "state"
            old, new = _core(root, "old", "0.98a-RC8"), _core(root, "new", "0.98.5a-RC3")
            set_target(state, old, status="QUALIFIED")
            queue = root / "In operation"
            _mod(queue / "Alpha" / "working")
            (queue / "Broken" / "working").mkdir(parents=True)  # a workspace whose working/ lost its mod_info.json
            low = bump(new, [queue], state)
            kept = list((Path(low["folder"]) / "impact").glob("*.partial.jsonl"))
            target_after_low = load_target(state)["build"]
            accepted = bump(new, [queue], state, max_unread_share=0.5)
            target_after_accepted = load_target(state)["build"]
        self.assertEqual((low["target_set"], target_after_low, len(kept)), (False, "0.98a-RC8", 1))
        self.assertEqual(low["coverage"]["could_not_read"], {cov.NO_MOD_ROOT.text: 1})
        self.assertEqual((accepted["target_set"], target_after_accepted), (True, "0.98.5a-RC3"))


class RetargetCoverageTests(unittest.TestCase):
    def test_retarget_skips_by_rule_and_counts_a_failed_retarget_as_unread(self) -> None:
        from bridgeforge.target_bump import NOT_CLEAN, RETARGET_FAILED, retarget_coverage

        rows = [{"action": "retarget"}, {"action": "skip", "reason": NOT_CLEAN}, {"action": "failed"}]
        result = retarget_coverage(rows)
        self.assertEqual((result["read"], result["by_rule"], result["could_not_read"]),
                         (1, {NOT_CLEAN.text: 1}, {RETARGET_FAILED.text: 1}))

    def test_retarget_prints_its_coverage_and_the_impacts_and_drops_the_reason_from_the_json(self) -> None:
        from bridgeforge.target_bump import _run_retarget
        from bridgeforge.targets import set_target
        from tests.test_target_bump import _core, _mod

        with resolved_temp_dir() as root:
            state = root / "state"
            set_target(state, _core(root, "new", "0.98.5a-RC3"))
            impact = root / "TARGET_IMPACT.json"
            impact.write_text(json.dumps({"old_core_build": "0.98a-RC8", "new_core_build": "0.98.5a-RC3", "records": [
                {"mod": "q/A/working", "path": str(_mod(root / "A" / "working")), "verdict": "CLEAN"},
                {"mod": "q/B/working", "path": str(_mod(root / "B" / "working")), "verdict": "BREAKS"}]}), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = _run_retarget(argparse.Namespace(impact=impact, apply=False, json=True), state)
        self.assertEqual(code, 0)
        self.assertNotIn("reason", out.getvalue())
        self.assertIn("target-impact coverage: not recorded", err.getvalue())
        self.assertIn("coverage: read 1 of 2; skipped 1 (by rule: not CLEAN", err.getvalue())

    def test_a_failed_retarget_still_exits_1_not_3(self) -> None:
        from bridgeforge import target_bump
        from bridgeforge.targets import set_target
        from tests.test_target_bump import _core, _mod

        with resolved_temp_dir() as root:
            state = root / "state"
            set_target(state, _core(root, "new", "0.98.5a-RC3"))
            impact = root / "TARGET_IMPACT.json"
            impact.write_text(json.dumps({"old_core_build": "0.98a-RC8", "new_core_build": "0.98.5a-RC3", "records": [
                {"mod": "q/A/working", "path": str(_mod(root / "A" / "working")), "verdict": "CLEAN"}]}), encoding="utf-8")
            with mock.patch.object(target_bump, "apply_retarget", side_effect=ValueError("locked")), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                code = target_bump._run_retarget(argparse.Namespace(impact=impact, apply=True, json=False), state)
        self.assertEqual(code, 1)
        self.assertIn("could not read: retarget failed 1", err.getvalue())


class FindingStatsCoverageTests(unittest.TestCase):
    def test_a_flat_archive_is_skipped_by_rule_and_a_stray_folder_could_not_be_read(self) -> None:
        from bridgeforge.finding_stats import NOT_A_WORKSPACE, discover_with_skips, finding_stats

        with resolved_temp_dir() as root:
            done = root / "Done"
            _write(done / "Nested" / "Nested" / "mod_info.json", '{"id": "n"}')
            _write(done / "Nested" / "workspace" / "REVIVAL_REPORT.md", "# r\n")
            _write(done / "Flat" / "mod_info.json", '{"id": "f"}')
            _write(done / "DDSCache" / "a.dds", "x")
            (done / "_previous").mkdir()
            found, skipped = discover_with_skips([done])
            stats = finding_stats([done])
        self.assertEqual([p.name for p in found], ["Nested"])
        self.assertCountEqual(skipped, [("DDSCache", NOT_A_WORKSPACE), ("Flat", cov.FLAT_UNSUPPORTED), ("_previous", cov.UNDERSCORE)])
        self.assertEqual(cov.FLAT_UNSUPPORTED.kind, cov.BY_RULE)  # 100.20 waits on the owner: visible, never failing
        coverage = stats["coverage"]
        self.assertEqual((coverage["read"], coverage["total"]), (0, 4))
        self.assertEqual(coverage["could_not_read"], {NOT_A_WORKSPACE.text: 1, "no registered scan to read (run scan, or pass "
                                                                                  "--scan / --rescan-stale)": 1})

    def test_a_workspace_that_cannot_be_read_is_one_skip_not_the_end_of_the_run(self) -> None:
        from bridgeforge import finding_stats as fs

        with resolved_temp_dir() as root:
            queue = root / "q"
            for name in ("A", "B"):
                _write(queue / name / "working" / "mod_info.json", '{"id": "x"}')
            real = fs.read_ledger

            def locked(workspace):
                if workspace.name == "A":
                    raise PermissionError(13, "Permission denied", str(workspace / "reports" / "escalations" / "ledger.jsonl"))
                return real(workspace)

            with mock.patch.object(fs, "read_ledger", side_effect=locked):
                stats = fs.finding_stats([queue])
        self.assertEqual(stats["workspaces"], 2)
        self.assertEqual(stats["coverage"]["could_not_read"].get("workspace files could not be read"), 1)

    def test_a_ledger_that_is_not_utf8_is_one_skip(self) -> None:
        from bridgeforge import finding_stats as fs

        with resolved_temp_dir() as root:
            queue = root / "q"
            _write(queue / "A" / "working" / "mod_info.json", '{"id": "x"}')
            ledger = queue / "A" / "reports" / "escalations" / "ledger.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_bytes(b"\xff\xfe not utf-8\n")
            stats = fs.finding_stats([queue])
        self.assertEqual(stats["coverage"]["could_not_read"], {"workspace files could not be read": 1})


class DependencyGraphCoverageTests(unittest.TestCase):
    def test_every_queue_folder_that_is_not_a_workspace_is_counted(self) -> None:
        from bridgeforge.substitutes import GRAPH_NO_WORKSPACE, dependency_graph

        with resolved_temp_dir() as root:
            queue = root / "In operation"
            _write(queue / "A" / "working" / "mod_info.json", '{"id": "a", "name": "A", "version": "1", "gameVersion": "0.98a-RC8"}')
            (queue / "Moved" / "working").mkdir(parents=True)
            _write(queue / "Raw" / "mod_info.json", '{"id": "r"}')
            (queue / "_rig").mkdir()
            result = dependency_graph(queue, [queue])
        coverage = result["coverage"]
        self.assertEqual((coverage["read"], coverage["total"]), (1, 4))
        self.assertEqual(coverage["could_not_read"], {GRAPH_NO_WORKSPACE.text: 2})
        self.assertEqual(coverage["by_rule"], {cov.UNDERSCORE.text: 1})


class CorpusIndexCoverageTests(unittest.TestCase):
    def test_every_stored_skip_text_has_a_kind(self) -> None:
        from bridgeforge.corpus.corpus_index import skip_reason

        kinds = {text: skip_reason(text).kind for text in (
            "larger than 4194304 bytes", "binary content", "unsafe member path", "archive inside an archive",
            ".rar archives are not read", ".7z archives are not read (pip install bridgeforge[archives] to read them)",
            "encrypted .7z", "unreadable: File is not a zip file")}
        self.assertEqual([t for t, k in kinds.items() if k == cov.BY_RULE],
                         ["larger than 4194304 bytes", "binary content", "unsafe member path"])
        self.assertEqual(skip_reason(".7z archives are not read (pip install x)").text, ".7z archives are not read")
        from bridgeforge.corpus.corpus_index import CorpusIndexError

        with self.assertRaises(CorpusIndexError):
            skip_reason("a skip site nobody declared")

    def test_build_reports_coverage_and_fails_when_most_files_are_unread(self) -> None:
        with resolved_temp_dir() as root:
            downloads = root / "Downloads"
            _write(downloads / "readme.txt", "hello")
            for name in ("a.rar", "b.rar"):
                _write(downloads / name, "not read")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = main(["corpus-index", "build", str(downloads), "--db", str(root / "index.sqlite"), "--quiet"])
        self.assertEqual(code, cov.EXIT_LOW_COVERAGE)
        self.assertIn("coverage: read 1 of 3; skipped 2 (could not read: .rar archives are not read 2)", err.getvalue())


class GeneCensusCoverageTests(unittest.TestCase):
    def test_census_counts_folders_without_a_mod_duplicates_and_mods_without_an_id(self) -> None:
        from bridgeforge.genome.census import DUPLICATE, NO_ID, run_census

        with resolved_temp_dir() as root:
            corpus = root / "Done"
            for name in ("A", "A copy"):
                _write(corpus / name / "mod_info.json", '{"id": "a", "version": "1"}')
            _write(corpus / "NoId" / "mod_info.json", '{"name": "no id"}')
            _write(corpus / "TriOS" / "TriOS.exe", "tool")
            (corpus / "_previous").mkdir()
            result = run_census(corpus, quiet=True)
        coverage = result["coverage"]
        self.assertEqual((coverage["read"], coverage["total"]), (1, 5))
        self.assertEqual(coverage["could_not_read"], {NO_ID.text: 1, cov.NO_MOD_ROOT.text: 1})
        self.assertEqual(coverage["by_rule"], {DUPLICATE.text: 1, cov.UNDERSCORE.text: 1})


if __name__ == "__main__":
    unittest.main()

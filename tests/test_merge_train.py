"""ROADMAP-3 item 80.1: merge-train with fake gh and git (no network)."""
from __future__ import annotations

import io
import re
import unittest
from contextlib import redirect_stdout
from unittest import mock
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.merge_train import (
    CROSS_CUTTING_TESTS, FINAL_CHECKS, GENERATED_FILES, REGENERATE_STEPS, Result, Train, TrainStop, keep_both_sides, parse_worktrees, test_modules_for,
)
from tests.support import resolved_temp_dir

ROOT = Path(__file__).resolve().parent.parent
CONFLICTED = "# Changelog\n<<<<<<< HEAD\n- main\n=======\n- branch\n>>>>>>> abc (msg)\n"


GREEN = Result(0, '[{"name": "Coverage (ubuntu / Python 3.15)", "state": "SUCCESS"}]')


class FakeWorld:
    """Scripted gh/git: `rules` is a list of (regex on the joined command, Result or callable) tried in order, then USUAL. A command neither
    knows fails the test: the stand-in before this one answered success to anything (106.3 area 9)."""

    USUAL = ((r"^gh pr view \d+ --json state ", Result(0, "OPEN\n")), (r"^gh pr view \d+ --json headRefOid ", Result(0, "abc123\n")),
             (r"^gh pr checks \d+ --json name,state$", GREEN), (r"^gh pr checks \d+ --watch$", Result(0)),
             (r"^gh pr merge \d+ --merge --delete-branch --match-head-commit \w+$", Result(0)),
             (r"^git (fetch origin|rebase origin/main|push --force-with-lease|(checkout --ours|add) -- .+|commit -m .+)$", Result(0)),
             (r"^git (-c core\.editor=true rebase --continue|diff --name-only (origin/main\.\.\.HEAD|--diff-filter=U)|diff --cached --quiet)$", Result(0)),
             (r"^git rev-parse HEAD$", Result(0, "abc123\n")),
             (r"^py -m (unittest .+|tests\.test_cli_golden --write|bridgeforge (docs-index|roadmap-board --write docs/ROADMAP_BOARD\.md))$", Result(0)))

    def __init__(self, rules) -> None:
        self.rules, self.calls, self.now = list(rules), [], 0.0

    def __call__(self, command, cwd=None) -> Result:
        text = " ".join(command)
        self.calls.append(text)
        for pattern, answer in (*self.rules, *self.USUAL):
            if re.search(pattern, text):
                return answer(text) if callable(answer) else answer
        raise AssertionError(f"no answer for: {text}")

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def clock(self) -> float:
        return self.now

    def train(self, **kw) -> Train:
        return Train(runner=self, sleep=self.sleep, clock=self.clock, python="py", log=lambda _m: None, **kw)

    def ran(self, pattern: str) -> bool:
        return any(re.search(pattern, c) for c in self.calls)


class MergeTrainTests(unittest.TestCase):
    def test_modules_cross_cutting_plus_touched_only_when_present(self) -> None:
        with resolved_temp_dir() as tmp:
            for name in ("test_foo.py", "test_foo_more.py", "test_other.py"):
                (tmp / name).write_text("", encoding="utf-8")
            for name in CROSS_CUTTING_TESTS:
                (tmp / (name.split(".")[1] + ".py")).write_text("", encoding="utf-8")
            got = test_modules_for(["bridgeforge/foo.py", "bridgeforge/nope.py", "docs/x.md"], tmp)
            self.assertEqual(got, [*CROSS_CUTTING_TESTS, "tests.test_foo", "tests.test_foo_more"])

    def test_tests_that_import_a_changed_module_are_selected(self) -> None:
        # 96.5 C5: P4 changed bridgeforge/scan/scan_javatext.py, which no test_scan_javatext* covers by name; the tests of
        # the checks that import it were not run before a push.
        with resolved_temp_dir() as tmp:
            for name in CROSS_CUTTING_TESTS:
                (tmp / (name.split(".")[1] + ".py")).write_text("", encoding="utf-8")
            files = {
                "test_campaign.py": "from bridgeforge.scan.scan_javatext import _blank_java_comments\n",
                "test_from_package.py": "from bridgeforge.scan import scan_javatext\n",
                "test_inside_a_test.py": "def test():\n    import bridgeforge.scan.scan_javatext as t\n",
                "test_facade.py": "from bridgeforge.save_doctor import diagnose\n",
                "test_other.py": "from bridgeforge.scan.scan_json import _parse_json\nimport scan_javatext_lookalike\n",
                "test_broken.py": "this is not python (\n",
            }
            (tmp / "nested").mkdir()
            (tmp / "nested" / "test_deep.py").write_text("from bridgeforge.scan.scan_javatext import x\n", encoding="utf-8")
            for name, text in files.items():
                (tmp / name).write_text(text, encoding="utf-8")
            got = test_modules_for(["bridgeforge/scan/scan_javatext.py"], tmp)
            facade = test_modules_for(["bridgeforge/save/save_doctor.py"], tmp)
        self.assertEqual(got, [*CROSS_CUTTING_TESTS, "tests.nested.test_deep", "tests.test_campaign",
                               "tests.test_from_package", "tests.test_inside_a_test"])
        self.assertEqual(facade, [*CROSS_CUTTING_TESTS, "tests.test_facade"])

    def test_a_test_module_with_a_byte_order_mark_is_read_and_a_broken_one_named(self) -> None:
        from bridgeforge import merge_train

        with resolved_temp_dir() as tmp:
            (tmp / "test_bom.py").write_text("from bridgeforge.doctor import diagnose\n", encoding="utf-8-sig")
            (tmp / "test_broken.py").write_text("this is not python (\n", encoding="utf-8")
            modules, notes = merge_train.select_test_modules(["bridgeforge/doctor.py", "bridgeforge/lineage.py"], tmp)
        self.assertEqual(modules, ["tests.test_bom"])
        self.assertEqual(len(notes), 1)
        self.assertIn("tests.test_broken could not be read (SyntaxError)", notes[0])

    def test_changed_tests_helpers_tools_and_probe_files_select_tests(self) -> None:
        from bridgeforge import merge_train

        with resolved_temp_dir() as tmp:
            for name, text in {"test_foo.py": "", "test_uses.py": "from tests.helper import x\n", "test_tool.py": "run('some-tool.py')\n",
                               "test_table.py": "read('table.json')\n", "test_probe_mod_build.py": "", "helper.py": ""}.items():
                (tmp / name).write_text(text, encoding="utf-8")
            for changed, expected in (("tests/test_foo.py", "test_foo"), ("tests/helper.py", "test_uses"), ("tools/some-tool.py", "test_tool"),
                                      ("bridgeforge/data/table.json", "test_table"), ("probe-mod/src/com/x/A.java", "test_probe_mod_build")):
                with self.subTest(changed):
                    self.assertEqual(merge_train.select_test_modules([changed], tmp), (["tests." + expected], []))
            self.assertEqual(merge_train.select_test_modules(["tests/test_gone.py", "docs/table.json.md", "tools/other.py"], tmp), ([], []))
            with mock.patch.object(merge_train, "MAX_IMPORTERS", 0):
                self.assertIn("tools/some-tool.py: 1 test modules name it", merge_train.select_test_modules(["tools/some-tool.py"], tmp)[1][0])

    def test_no_real_test_module_is_unreadable(self) -> None:
        from bridgeforge import merge_train

        modules, notes = merge_train.select_test_modules(["bridgeforge/doctor.py"], ROOT / "tests")
        self.assertEqual(notes, [])
        self.assertIn("tests.test_pipeline", modules)  # starts with a byte order mark

    def test_a_central_modules_importers_are_left_to_ci_with_a_note(self) -> None:
        from bridgeforge import merge_train

        with resolved_temp_dir() as tmp:
            for n in range(4):
                (tmp / f"test_user{n}.py").write_text("from bridgeforge.scan.scanner import scan_mod\n", encoding="utf-8")
            (tmp / "test_scanner_named.py").write_text("", encoding="utf-8")
            (tmp / "test_small.py").write_text("from bridgeforge.scan.scan_json import x\n", encoding="utf-8")
            with mock.patch.object(merge_train, "MAX_IMPORTERS", 3):
                modules, notes = merge_train.select_test_modules(
                    ["bridgeforge/scan/scanner.py", "bridgeforge/scan/scan_json.py"], tmp)
        self.assertEqual(modules, ["tests.test_scanner_named", "tests.test_small"])
        self.assertEqual(len(notes), 1)
        self.assertIn("bridgeforge.scan.scanner: 4 test modules import it", notes[0])

    def test_prepush_script_runs_the_static_tier_then_the_shared_selection(self) -> None:
        script = (ROOT / "tools" / "prepush-check.ps1").read_text(encoding="utf-8")
        self.assertIn("REVIVAL_REPORT", script)
        order = [script.index(marker) for marker in ("ruff check", "docs-index --check", "prepush-select.py",
                                                      "run_partitioned.py') --partition fast --modules")]
        self.assertEqual(order, sorted(order))
        self.assertIn("$budgetSeconds=120", script)

    def test_prepush_select_prints_the_shared_rule(self) -> None:
        import subprocess
        import sys

        changed = ["bridgeforge/scan/scan_javatext.py", "docs/x.md"]
        done = subprocess.run([sys.executable, str(ROOT / "tools" / "prepush-select.py"), *changed],
                              capture_output=True, text=True, check=True, cwd=ROOT)
        expected = test_modules_for(changed, ROOT / "tests")
        self.assertEqual(done.stdout.split(), expected)
        self.assertIn("tests.test_blank_comments_cache", expected)  # imports scan_javatext, not named after it
        self.assertEqual(expected[:len(CROSS_CUTTING_TESTS)], list(CROSS_CUTTING_TESTS))

    def test_keep_both_sides_drops_only_markers(self) -> None:
        self.assertEqual(keep_both_sides(CONFLICTED), "# Changelog\n- main\n- branch\n")

    def test_first_pr_merges_after_checks_register_and_pass(self) -> None:
        polls = iter(["", "", GREEN.stdout, GREEN.stdout])
        world = FakeWorld([(r"gh pr checks 1 --json", lambda _t: Result(0, next(polls)))])
        world.train().go(["1"], {})
        self.assertTrue(world.ran(r"gh pr checks 1 --watch"))
        self.assertTrue(world.ran(r"gh pr merge 1 --merge --delete-branch"))
        self.assertGreaterEqual(world.now, 30)  # polled twice before registration

    def test_no_checks_within_timeout_stops_without_merging(self) -> None:
        world = FakeWorld([(r"gh pr checks 1 --json", Result(1, ""))])
        with self.assertRaises(TrainStop):
            world.train(timeout=60, poll=15).go(["1"], {})
        self.assertFalse(world.ran("gh pr merge"))

    def test_a_run_whose_last_job_is_not_there_yet_is_waited_for(self) -> None:
        # GitHub creates the Coverage job about a second after the last shard ends; in between, nothing is pending and every check is green.
        shard = '{"name": "ubuntu-latest / Python 3.15 / shard 4 of 4", "state": "SUCCESS"}'
        pending = '{"name": "Coverage (ubuntu / Python 3.15)", "state": "%s"}'
        lists = iter([f"[{shard}]", f"[{shard}]", f"[{shard}, {pending % 'SKIPPED'}]", GREEN.stdout])
        world = FakeWorld([(r"gh pr checks 1 --json", lambda _t: Result(0, next(lists)))])
        world.train(poll=15).go(["1"], {})
        self.assertEqual(world.now, 30)
        self.assertEqual(sum("--watch" in c for c in world.calls), 3)
        self.assertTrue(world.ran("gh pr merge 1 "))

    def test_a_last_job_that_never_passes_stops_the_train(self) -> None:
        world = FakeWorld([(r"gh pr checks 1 --json", Result(0, '[{"name": "Lint", "state": "SUCCESS"}]'))])
        with self.assertRaisesRegex(TrainStop, "Coverage .* nor Documentation tests passed"):
            world.train(timeout=60).go(["1"], {})
        self.assertFalse(world.ran("gh pr merge"))

    def test_the_last_jobs_are_named_as_the_workflow_names_them(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        script = (ROOT / ".claude" / "skills" / "bridgeforge-pr" / "scripts" / "merge_when_clean.sh").read_text(encoding="utf-8")
        for name in FINAL_CHECKS:
            self.assertIn(f"    name: {name}\n", workflow)
            self.assertIn(name, script)

    def test_the_merge_names_the_commit_whose_checks_were_watched(self) -> None:
        heads = iter(["first\n", "pushed-later\n"])
        world = FakeWorld([(r"headRefOid", lambda _t: Result(0, next(heads)))])
        world.train().go(["1"], {})
        self.assertTrue(world.ran("gh pr merge 1 .*--match-head-commit first$"))
        self.assertLess(next(i for i, c in enumerate(world.calls) if "headRefOid" in c), next(i for i, c in enumerate(world.calls) if "--watch" in c))
        with self.assertRaisesRegex(TrainStop, "head commit could not be read"):
            FakeWorld([(r"headRefOid", Result(1))]).train().go(["1"], {})

    def test_a_git_step_that_fails_stops_the_train(self) -> None:
        for failing in (r"^git checkout --ours", r"^git add -- docs/COMMANDS.md$", r"^git add -- tests/cli", r"^git commit"):
            with self.subTest(failing), resolved_temp_dir() as tmp:
                (tmp / "tests").mkdir()
                rebased = iter([Result(1), Result(0)])
                world = FakeWorld([(failing, Result(1, "", "index.lock exists")), (r"git rebase origin/main", lambda _t: next(rebased)),
                                   (r"--diff-filter=U", Result(0, "docs/COMMANDS.md\n")), (r"--cached --quiet", Result(1))])
                with self.assertRaisesRegex(TrainStop, "index.lock exists"):
                    world.train().go(["1"], {"1": tmp})
                self.assertFalse(world.ran("push"))

    def test_the_generated_files_are_those_of_the_regeneration_tool(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("regen_generated", ROOT / "tools" / "regen-generated.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        self.assertEqual((GENERATED_FILES, REGENERATE_STEPS), (tool.GENERATED, tool.STEPS))

    def test_failed_checks_do_not_merge_and_later_prs_do_not_start(self) -> None:
        world = FakeWorld([(r"gh pr checks 1 --json", GREEN), (r"gh pr checks 1 --watch", Result(1))])
        with self.assertRaises(TrainStop):
            world.train().go(["1", "2"], {"2": Path("wt2")})
        self.assertFalse(world.ran("gh pr merge"))
        self.assertFalse(world.ran("rebase"))

    def test_second_pr_is_rebased_tested_pushed_then_merged(self) -> None:
        with resolved_temp_dir() as tmp:
            (tmp / "tests").mkdir()
            (tmp / "tests" / "test_foo.py").write_text("", encoding="utf-8")
            for name in CROSS_CUTTING_TESTS:
                (tmp / "tests" / (name.split(".")[1] + ".py")).write_text("", encoding="utf-8")
            world = FakeWorld([
                (r"gh pr checks \d --json", GREEN),
                (r"git diff --name-only origin/main", Result(0, "bridgeforge/foo.py\nCHANGELOG.md\n")),
                (r"rev-parse HEAD", Result(0, "abc123\n")),
                (r"headRefOid", Result(0, "abc123\n")),
            ])
            world.train().go(["1", "2"], {"2": tmp})
            order = [i for i, c in enumerate(world.calls) if re.search(r"git rebase origin/main|-m unittest|--force-with-lease|gh pr merge 2", c)]
            self.assertEqual(len(order), 4)
            self.assertTrue(world.ran(r"-m unittest .*tests\.test_foo -q"))

    def test_changelog_and_generated_conflicts_resolve_and_regenerate(self) -> None:
        with resolved_temp_dir() as tmp:
            (tmp / "tests").mkdir()
            (tmp / "CHANGELOG.md").write_text(CONFLICTED, encoding="utf-8")
            state = {"rebase_continued": False}
            (tmp / "docs").mkdir()

            def continue_(_t):
                state["rebase_continued"] = True
                return Result(0)

            world = FakeWorld([
                (r"git rebase origin/main", Result(1)),
                (r"diff --name-only --diff-filter=U", Result(0, "CHANGELOG.md\ndocs/COMMANDS.md\ndocs/ROADMAP_BOARD.md\n")),
                (r"rebase --continue", continue_),
                (r"diff --cached --quiet", Result(1)),
                (r"gh pr checks \d --json", GREEN),
            ])
            world.train().go(["1", "2"], {"2": tmp})
            self.assertEqual((tmp / "CHANGELOG.md").read_text(encoding="utf-8"), "# Changelog\n- main\n- branch\n")
            self.assertTrue(world.ran(r"checkout --ours -- docs/COMMANDS.md"))
            self.assertTrue(world.ran(r"roadmap-board --write docs/ROADMAP_BOARD.md"))
            self.assertTrue(state["rebase_continued"])
            self.assertTrue(world.ran(r"py -m bridgeforge docs-index"))
            self.assertTrue(world.ran(r"commit -m chore: regenerate"))

    def test_a_clean_rebase_still_regenerates_generated_files(self) -> None:
        # Two PRs that each add a command rebase without a conflict, yet the generated files list only one side's.
        with resolved_temp_dir() as tmp:
            (tmp / "tests").mkdir()
            world = FakeWorld([
                (r"git rebase origin/main", Result(0)),
                (r"diff --cached --quiet", Result(1)),
                (r"gh pr checks \d --json", GREEN),
            ])
            world.train().go(["1", "2"], {"2": tmp})
            self.assertTrue(world.ran(r"py -m tests.test_cli_golden --write"))
            self.assertTrue(world.ran(r"commit -m chore: regenerate"))
            self.assertTrue(world.ran(r"gh pr merge 2"))

    def test_the_first_pr_is_rebased_when_its_worktree_is_given(self) -> None:
        # main can move after a PR is pushed; merging it unrebased failed with a conflict (#48, 2026-10-21).
        with resolved_temp_dir() as tmp:
            (tmp / "tests").mkdir()
            world = FakeWorld([
                (r"git rebase origin/main", Result(0)),
                (r"diff --cached --quiet", Result(0)),
                (r"gh pr checks \d --json", GREEN),
            ])
            world.train().go(["1"], {"1": tmp})
            self.assertTrue(world.ran(r"git rebase origin/main"))
            self.assertTrue(world.ran(r"gh pr merge 1"))

    def test_an_already_merged_pr_is_skipped_without_a_rebase(self) -> None:
        # #49 was merged by hand mid-train; its rebase left no commits and the train waited for a head that never came.
        world = FakeWorld([
            (r"gh pr view 1 --json state", Result(0, "MERGED\n")),
            (r"gh pr checks \d --json", GREEN),
        ])
        world.train().go(["1", "2"], {"1": Path("wt")})
        self.assertFalse(world.ran(r"git rebase"))
        self.assertFalse(world.ran(r"gh pr merge 1"))
        self.assertTrue(world.ran(r"gh pr merge 2"))

    def test_other_conflict_stops_before_tests_and_push(self) -> None:
        world = FakeWorld([
            (r"git rebase origin/main", Result(1)),
            (r"diff --name-only --diff-filter=U", Result(0, "CHANGELOG.md\nbridgeforge/x.py\n")),
            (r"gh pr checks \d --json", GREEN),
        ])
        with self.assertRaisesRegex(TrainStop, r"bridgeforge/x\.py"):
            world.train().go(["1", "2"], {"2": Path("wt")})
        self.assertFalse(world.ran("unittest"))
        self.assertFalse(world.ran("push"))
        self.assertFalse(world.ran("gh pr merge 2"))

    def test_failing_tests_stop_before_push(self) -> None:
        world = FakeWorld([(r"-m unittest", Result(1)), (r"gh pr checks \d --json", GREEN)])
        with self.assertRaisesRegex(TrainStop, "tests failed"):
            world.train().go(["1", "2"], {"2": Path("wt")})
        self.assertFalse(world.ran("push"))

    def test_cli_dry_run_prints_plan_and_validates_arguments(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["merge-train", "10", "11", "--worktree", "11=C:/wt/b", "--dry-run"]), 0)
            self.assertEqual(main(["merge-train", "10", "--worktree", "99=x", "--dry-run"]), 2)
            self.assertEqual(main(["merge-train", "10", "--worktree", "bad", "--dry-run"]), 2)
        text = out.getvalue()
        self.assertIn("PR 11: in C:", text)
        self.assertIn("gh pr merge --merge --delete-branch", text)
        self.assertEqual(parse_worktrees(["#5=a"]), {"5": Path("a")})


if __name__ == "__main__":
    unittest.main()

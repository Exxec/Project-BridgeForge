"""ROADMAP-3 item 102: merge-plan, one ordered merge list of the open PRs, from a fake gh (no network)."""
from __future__ import annotations

import io
import json
import random
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from bridgeforge import merge_plan
from bridgeforge.cli import main
from bridgeforge.merge_plan import PlanError, build_plan, collect, item_ids, render_text
from bridgeforge.merge_train import Result
from tests.support import resolved_temp_dir

GREEN = [{"__typename": "CheckRun", "name": "Lint", "status": "COMPLETED", "conclusion": "SUCCESS", "startedAt": "2026-12-01T00:00:00Z"},
         {"__typename": "CheckRun", "name": "Docs", "status": "COMPLETED", "conclusion": "SKIPPED", "startedAt": "2026-12-01T00:00:00Z"}]


def red(*names: str) -> list[dict]:
    return GREEN + [{"__typename": "CheckRun", "name": n, "status": "COMPLETED", "conclusion": "FAILURE",
                     "startedAt": "2026-12-02T00:00:00Z"} for n in names]


def pr(number, base="main", created="2026-12-01T00:00:00Z", title=None, checks=None, mergeable="MERGEABLE", files=(),
       draft=False) -> dict:
    return {"number": number, "title": title or f"Change {number}", "baseRefName": base, "headRefName": f"b{number}",
            "headRefOid": f"{number:040x}", "isDraft": draft, "createdAt": created, "mergeable": mergeable,
            "mergeStateStatus": "CLEAN", "statusCheckRollup": GREEN if checks is None else checks,
            "files": [{"path": f} for f in files]}


class FakeGh:
    """Answers `gh pr list` and `gh pr view N` from a list of PR dicts shaped like gh's JSON."""

    def __init__(self, prs: list[dict]) -> None:
        self.prs, self.calls = prs, []

    def __call__(self, command, cwd=None) -> Result:
        self.calls.append(list(command))
        if command[:3] == ["gh", "pr", "list"]:
            keys = ("number", "title", "baseRefName", "headRefName", "headRefOid", "isDraft", "createdAt")
            return Result(0, json.dumps([{k: p[k] for k in keys} for p in self.prs]))
        if command[:3] == ["gh", "pr", "view"]:
            found = next(p for p in self.prs if str(p["number"]) == command[3])
            keys = ("mergeable", "mergeStateStatus", "statusCheckRollup", "files")
            return Result(0, json.dumps({k: found[k] for k in keys}))
        return Result(1, "", "unexpected command")


def plan_for(prs: list[dict], first: tuple[int, ...] = ()) -> dict:
    with redirect_stderr(io.StringIO()):
        return build_plan(collect(FakeGh(prs), quiet=True), first=first)


def order(plan: dict) -> list[int]:
    return [entry["number"] for entry in plan["plan"]]


class MergePlanTests(unittest.TestCase):
    def test_a_three_deep_stack_follows_its_base_and_main_prs_come_first(self) -> None:
        # 296 -> 292 -> 284 on 2026-12-18; the oldest PR of the stack is its root.
        prs = [pr(296, base="b292", created="2026-12-03T00:00:00Z"), pr(292, base="b284", created="2026-12-02T00:00:00Z"),
               pr(284, created="2026-12-04T00:00:00Z"), pr(290, created="2026-12-05T00:00:00Z")]
        plan = plan_for(prs)
        self.assertEqual(order(plan), [284, 290, 292, 296])
        entry = {e["number"]: e for e in plan["plan"]}
        self.assertEqual(entry[292]["stacked_on"], 284)
        self.assertEqual(entry[296]["stacked_on"], 292)
        self.assertIn("#292 first", " ".join(entry[296]["needs"]))

    def test_green_and_conflict_free_go_before_pending_and_older_before_newer(self) -> None:
        pending = [{"__typename": "CheckRun", "name": "Lint", "status": "IN_PROGRESS", "conclusion": None, "startedAt": "x"}]
        prs = [pr(10, created="2026-12-01T00:00:00Z", checks=pending), pr(11, created="2026-12-03T00:00:00Z"),
               pr(12, created="2026-12-02T00:00:00Z"), pr(13, created="2026-12-01T00:00:00Z", mergeable="UNKNOWN")]
        self.assertEqual(order(plan_for(prs)), [12, 11, 13, 10])

    def test_first_pins_a_pr_and_its_stack_ancestors_ahead_of_the_rest(self) -> None:
        prs = [pr(280, base="b279", created="2026-12-09T00:00:00Z"), pr(279, created="2026-12-08T00:00:00Z"),
               pr(287, created="2026-12-17T00:00:00Z"), pr(275, created="2026-12-01T00:00:00Z")]
        self.assertEqual(order(plan_for(prs)), [275, 279, 287, 280])
        self.assertEqual(order(plan_for(prs, first=(287,))), [287, 275, 279, 280])
        self.assertEqual(order(plan_for(prs, first=(280,))), [279, 280, 275, 287])
        self.assertTrue(plan_for(prs, first=(287,))["plan"][0]["pinned"])

    def test_first_names_a_pr_that_is_not_open(self) -> None:
        with self.assertRaises(PlanError):
            plan_for([pr(1)], first=(99,))

    def test_red_ci_is_blocked_with_the_failing_check_names_and_its_stack_waits(self) -> None:
        prs = [pr(5, checks=red("windows / shard 2 of 4", "Lint")), pr(6, base="b5"), pr(7), pr(8, mergeable="CONFLICTING"),
               pr(9, draft=True)]
        plan = plan_for(prs)
        self.assertEqual(order(plan), [7])
        blocked = {b["number"]: b["reasons"] for b in plan["blocked"]}
        self.assertEqual(blocked[5], ["red CI: Lint, windows / shard 2 of 4"])
        self.assertEqual(blocked[6], ["waits on blocked #5"])
        self.assertEqual(blocked[8], ["conflicts with its base (CONFLICTING)"])
        self.assertEqual(blocked[9], ["draft"])
        text = render_text(plan)
        self.assertIn("red CI: Lint, windows / shard 2 of 4", text)

    def test_a_rerun_check_counts_by_its_latest_run(self) -> None:
        rerun = [{"__typename": "CheckRun", "name": "Lint", "status": "COMPLETED", "conclusion": "FAILURE", "startedAt": "2026-12-01T00:00:00Z"},
                 {"__typename": "CheckRun", "name": "Lint", "status": "COMPLETED", "conclusion": "SUCCESS", "startedAt": "2026-12-02T00:00:00Z"},
                 {"__typename": "StatusContext", "context": "ext", "state": "SUCCESS"}]
        plan = plan_for([pr(1, checks=rerun)])
        self.assertEqual(plan["plan"][0]["ci"], "green")
        status_red = [{"__typename": "StatusContext", "context": "ext/ci", "state": "ERROR"}]
        self.assertEqual(plan_for([pr(2, checks=status_red)])["blocked"][0]["reasons"], ["red CI: ext/ci"])

    def test_a_base_that_is_neither_main_nor_an_open_pr_is_blocked(self) -> None:
        plan = plan_for([pr(1, base="gone-branch")])
        self.assertEqual(plan["blocked"][0]["reasons"], ["base gone-branch is neither main nor an open PR's branch: retarget it"])

    def test_file_overlap_between_main_prs_is_reported_and_generated_files_kept_apart(self) -> None:
        prs = [pr(1, created="2026-12-01T00:00:00Z", files=("ROADMAP-3.md", "bridgeforge/a.py", "docs/COMMANDS.md")),
               pr(2, created="2026-12-02T00:00:00Z", files=("bridgeforge/a.py", "ROADMAP-3.md", "docs/COMMANDS.md")),
               pr(3, created="2026-12-03T00:00:00Z", files=("bridgeforge/c.py", "CHANGELOG.md")),
               pr(4, base="b3", files=("bridgeforge/c.py",))]
        plan = plan_for(prs)
        entry = {e["number"]: e for e in plan["plan"]}
        self.assertEqual(entry[2]["conflicts_with"], {"1": ["ROADMAP-3.md", "bridgeforge/a.py"]})
        self.assertEqual(entry[1]["conflicts_with"], {"2": ["ROADMAP-3.md", "bridgeforge/a.py"]})
        self.assertEqual(entry[2]["regenerated_overlap"], {"1": ["docs/COMMANDS.md"]})
        self.assertIn("rebase after #1", entry[2]["needs"])
        self.assertEqual(entry[1]["needs"], [])
        self.assertEqual(entry[3]["conflicts_with"], {})
        self.assertEqual(entry[4]["conflicts_with"], {})
        self.assertIn("conflicts with: #1 (ROADMAP-3.md, bridgeforge/a.py)", render_text(plan))

    def test_item_ids_in_titles(self) -> None:
        self.assertEqual(item_ids("Add items 100.10 and 100.12: LIVE_INTERRUPTED"), {"100.10", "100.12"})
        self.assertEqual(item_ids("Fix items 98.23 (e), (h): redraft"), {"98.23(e)", "98.23(h)"})
        self.assertEqual(item_ids("fix ITEM 99.3: gameVersion"), {"99.3"})
        self.assertEqual(item_ids("Fix item 99: rig-doctor survives"), set())
        self.assertEqual(item_ids("chore: item 100, mod-changelog fragments from the RC10 retarget"), set())
        self.assertEqual(item_ids("docs: 99.3, the code fixers"), set())

    def test_two_prs_naming_the_same_item_are_duplicates_and_letters_keep_them_apart(self) -> None:
        prs = [pr(276, title="Fix item 99.3: gameVersion check"), pr(280, title="Fix item 99.3: apply the owner's rulings"),
               pr(284, title="Fix item 98.23 (l): slot rules"), pr(286, title="Fix item 98.23 (m): record"),
               pr(285, title="Fix items 98.23 (e), (h): redraft"), pr(281, title="Fix item 98.23 (e): another"),
               pr(277, title="Fix item 99: rig-doctor"), pr(278, title="Add item 99: skill")]
        self.assertEqual(plan_for(prs)["duplicates"], [{"item": "98.23(e)", "prs": [281, 285]}, {"item": "99.3", "prs": [276, 280]}])
        self.assertIn("item 99.3: #276, #280", render_text(plan_for(prs)))

    def test_the_same_gh_data_in_any_order_gives_the_same_output(self) -> None:
        prs = [pr(n, base="b%d" % (n - 1) if n % 3 == 0 else "main", created=f"2026-12-{n % 5 + 1:02d}T00:00:00Z",
                  files=("ROADMAP-3.md",) if n % 2 else ("x.py",), title=f"Fix item 9.{n % 4}: x") for n in range(1, 13)]
        expected = render_text(plan_for(prs))
        for seed in range(5):
            shuffled = list(prs)
            random.Random(seed).shuffle(shuffled)
            self.assertEqual(render_text(plan_for(shuffled)), expected)

    def test_only_gh_pr_list_and_view_run_and_a_gh_failure_is_an_error(self) -> None:
        fake = FakeGh([pr(1), pr(2)])
        with redirect_stderr(io.StringIO()) as err:
            collect(fake, quiet=False)
        self.assertTrue(all(call[:3] in (["gh", "pr", "list"], ["gh", "pr", "view"]) for call in fake.calls))
        self.assertIn("--limit", fake.calls[0])
        self.assertEqual(len(fake.calls), 3)
        self.assertIn("[2/2] #2: green, MERGEABLE", err.getvalue())

        def failing(command, cwd=None):
            return Result(1, "", "HTTP 502") if command[2] == "view" else FakeGh([pr(1)])(command)
        with self.assertRaises(PlanError), redirect_stderr(io.StringIO()):
            collect(failing, quiet=True)
        with self.assertRaises(PlanError):
            collect(lambda c, cwd=None: Result(0, "not json"), quiet=True)

    def test_cli_prints_text_writes_json_and_rejects_an_unknown_first(self) -> None:
        fake = FakeGh([pr(1, title="Fix item 1.1: a"), pr(2, title="Fix item 1.1: b")])
        with resolved_temp_dir() as tmp, mock.patch.object(merge_plan, "subprocess_runner", fake):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["merge-plan", "--quiet", "--first", "2"]), 0)
            self.assertIn("1. merge #2 (Fix item 1.1: b)", out.getvalue())
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["merge-plan", "--quiet", "--json", "--write", str(tmp / "plan.json")]), 0)
            written = json.loads((tmp / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual([e["number"] for e in written["plan"]], [1, 2])
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                self.assertEqual(main(["merge-plan", "--quiet", "--first", "7"]), 2)
            self.assertIn("#7", out.getvalue())


if __name__ == "__main__":
    unittest.main()

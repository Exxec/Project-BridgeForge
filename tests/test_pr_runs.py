"""ROADMAP-3 108.6: a PR's runs are judged by its head commit, and a run that waits for approval is shown beside the green one."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from bridgeforge.merge_plan import PlanError
from bridgeforge.pr_runs import judge, read, render_text

HEAD, OLD = "b51d9db4" * 5, "67361f53" * 5


def _run(event: str, sha: str = HEAD, conclusion: str | None = "success", number: int = 1, status: str = "completed", name: str = "CI") -> dict:
    return {"id": number, "name": name, "event": event, "head_sha": sha, "status": status, "conclusion": conclusion,
            "created_at": f"2026-12-28T15:{number:02}:00Z", "html_url": f"https://example.invalid/runs/{number}"}


def _outcomes(result: dict) -> dict[str, str]:
    return {row["event"]: row["outcome"] for row in result["runs"]}


class JudgeTests(unittest.TestCase):
    def test_both_runs_of_salvor_29_are_shown_and_the_waiting_one_decides(self) -> None:
        result = judge(HEAD, [_run("workflow_dispatch"), _run("pull_request", conclusion="action_required", number=2)])
        self.assertEqual({"workflow_dispatch": "GREEN", "pull_request": "NEEDS_APPROVAL"}, _outcomes(result))
        self.assertEqual("NEEDS_APPROVAL", result["verdict"])
        text = render_text({"repo": "o/r", "pr": 29, "state": "OPEN", **result})
        self.assertIn("NEEDS_APPROVAL CI (pull_request): https://example.invalid/runs/2", text)

    def test_a_green_run_of_an_older_commit_does_not_count(self) -> None:
        result = judge(HEAD, [_run("workflow_dispatch"), _run("pull_request", sha=OLD, number=2)])
        self.assertEqual(("MISSING", "MISSING"), (_outcomes(result)["pull_request"], result["verdict"]))
        self.assertIn("67361f53's was GREEN and does not count", render_text({"repo": "o/r", "pr": 1, "state": "OPEN", **result}))

    def test_the_newest_run_of_the_head_decides(self) -> None:
        failed, again = _run("push", conclusion="failure", number=1), _run("push", number=2)
        self.assertEqual("GREEN", judge(HEAD, [again, failed])["verdict"])
        self.assertEqual("FAILED", judge(HEAD, [_run("push", conclusion="failure", number=3), again])["verdict"])

    def test_an_expected_run_that_never_was_is_named(self) -> None:
        result = judge(HEAD, [_run("push")], (("CI", "pull_request"),))
        self.assertEqual("MISSING", result["verdict"])
        self.assertIn("expected, no run at all", render_text({"repo": "o/r", "pr": 1, "state": "OPEN", **result}))

    def test_no_run_is_not_green_and_a_scheduled_one_is_not_the_prs(self) -> None:
        self.assertEqual("MISSING", judge(HEAD, [])["verdict"])
        self.assertEqual([], judge(HEAD, [_run("schedule")])["runs"])

    def test_a_running_a_waiting_and_a_cancelled_run(self) -> None:
        for status, conclusion, verdict in (("in_progress", None, "PENDING"), ("waiting", None, "NEEDS_APPROVAL"), ("completed", "cancelled", "FAILED")):
            self.assertEqual(verdict, judge(HEAD, [_run("push", status=status, conclusion=conclusion)])["verdict"], status)


class ReadTests(unittest.TestCase):
    def _runner(self, pages: list[dict]):
        answers = [{"headRefOid": HEAD, "headRefName": "bot/pin", "state": "OPEN", "url": "u"}, *pages]
        self.asked: list[list[str]] = []

        def runner(command):
            self.asked.append(command)
            return SimpleNamespace(returncode=0, stdout=json.dumps(answers.pop(0)), stderr="")
        return runner

    def test_the_heads_runs_are_asked_for_by_commit(self) -> None:
        pages = [{"total_count": 1, "workflow_runs": [_run("push")]}, {"total_count": 2, "workflow_runs": [_run("push"), _run("pull_request", OLD, number=2)]}]
        result = read(self._runner(pages), "o/r", 29)
        self.assertIn(f"head_sha={HEAD}", self.asked[1][2])
        self.assertIn("branch=bot%2Fpin", self.asked[2][2])
        self.assertEqual({"push": "GREEN", "pull_request": "MISSING"}, _outcomes(result))
        self.assertNotIn("cut", result)

    def test_a_cut_list_and_no_list_are_said(self) -> None:
        result = read(self._runner([{"total_count": 1, "workflow_runs": [_run("push")]}, {"total_count": 400, "workflow_runs": [_run("push")]}]), "o/r", 1)
        self.assertIn("runs of the branch were read", render_text(result))
        with self.assertRaises(PlanError):
            read(self._runner([{"message": "Not Found"}]), "o/r", 1)


if __name__ == "__main__":
    unittest.main()

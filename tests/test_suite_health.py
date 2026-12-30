"""ROADMAP-3 108.5: a stopped clock, a waiting run and an unreadable repository are named, and none of them reads as healthy."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from bridgeforge.suite_health import health, judge_workflow, render_text
from tests.support import resolved_temp_dir, write_text as _write

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
CI = {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active", "html_url": "https://example.invalid/ci"}


def _run(event: str = "push", day: str = "2026-12-28", conclusion: str | None = "success", sha: str = "a" * 40, status: str = "completed") -> dict:
    return {"workflow_id": 1, "name": "CI", "event": event, "created_at": f"{day}T08:00:00Z", "status": status, "conclusion": conclusion,
            "head_sha": sha, "html_url": f"https://example.invalid/{event}/{day}"}


def _outcomes(*runs: dict, workflow: dict = CI) -> list[tuple]:
    return [(row["event"], row["outcome"]) for row in judge_workflow(workflow, list(runs), NOW)]


class JudgeTests(unittest.TestCase):
    def test_the_newest_run_of_each_event_decides(self) -> None:
        self.assertEqual([("push", "FAILED")], _outcomes(_run(conclusion="failure"), _run(day="2026-12-20")))
        self.assertEqual([("push", "GREEN")], _outcomes(_run(), _run(day="2026-12-20", conclusion="failure")))

    def test_a_clock_that_stopped_is_named_although_its_last_run_was_green(self) -> None:
        self.assertEqual([("schedule", "STOPPED")], _outcomes(_run("schedule", "2026-12-14")))
        self.assertEqual([("schedule", "GREEN")], _outcomes(_run("schedule", "2026-12-21")))

    def test_a_later_run_by_hand_replaces_a_failed_one_but_not_a_stopped_clock(self) -> None:
        by_hand = _run("workflow_dispatch")
        self.assertEqual([("workflow_dispatch", "GREEN")], _outcomes(_run("push", "2026-12-27", "failure"), by_hand))
        self.assertEqual([("workflow_dispatch", "GREEN")], _outcomes(_run("schedule", "2026-12-27", "failure"), by_hand))
        self.assertIn(("schedule", "STOPPED"), _outcomes(_run("schedule", "2026-12-01"), by_hand))
        self.assertEqual([("push", "FAILED")], _outcomes(_run(conclusion="failure"), _run("workflow_dispatch", "2026-12-20")))

    def test_a_later_main_branch_run_replaces_a_tags(self) -> None:
        self.assertEqual([("push", "GREEN")], _outcomes(_run(), _run("tag", "2026-08-29", "failure")))
        self.assertIn(("tag", "FAILED"), _outcomes(_run(day="2026-12-20"), _run("tag", "2026-12-21", "failure")))

    def test_a_switched_off_workflow_and_one_that_never_ran(self) -> None:
        self.assertEqual([(None, "OFF")], _outcomes(_run(), workflow={**CI, "state": "disabled_inactivity"}))
        self.assertEqual([(None, "NEVER_RUN")], _outcomes())

    def test_a_pull_requests_run_says_nothing_about_the_main_branch(self) -> None:
        self.assertEqual([(None, "NEVER_RUN")], _outcomes(_run("pull_request", conclusion="failure")))


class HealthTests(unittest.TestCase):
    def _health(self, *, head: str = "a" * 40, runs=None, tagged=None, waiting=(), pulls=(), fail: str = "", roadmap: str = "**1. A (S)**\n- 1.1 (S) **Work.** Text.\n  Status: OPEN\n",
                target: str | None = None, checked: object = None) -> dict:
        def runner(command):
            text = " ".join(command)
            if fail and fail in text:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 503")
            if "/contents/bridgeforge-pins/target-build.json" in text:
                if checked is None:
                    return SimpleNamespace(returncode=1, stdout='{"message": "Not Found"}', stderr="gh: Not Found (HTTP 404)")
                return SimpleNamespace(returncode=0, stdout=json.dumps(checked), stderr="")
            if "pr list" in text:
                answer: object = list(pulls)
            elif "/tags?" in text:
                answer = [{"name": "v1"}] if tagged is not None else []
            elif "/runs?event=push" in text:
                answer = {"total_count": 2, "workflow_runs": [{**_run(conclusion="failure"), "head_branch": "some-work"}, *([tagged] if tagged else [])]}
            elif "/runs?branch=" in text:
                answer = {"total_count": 1, "workflow_runs": [r for r in (runs if runs is not None else [_run()]) if f"event={r['event']}&" in text]}
            elif "/commits/" in text:
                answer = {"sha": head}
            elif "status=action_required" in text:
                answer = {"total_count": len(waiting), "workflow_runs": list(waiting)}
            elif "/actions/workflows?" in text:
                answer = {"total_count": 1, "workflows": [CI]}
            else:
                answer = {"default_branch": "main"}
            return SimpleNamespace(returncode=0, stdout=json.dumps(answer), stderr="")

        with resolved_temp_dir() as folder:
            path = Path(folder) / "ROADMAP.md"
            _write(path, roadmap)
            return health(runner, ("o/a", "o/b"), path, NOW, target)

    def test_all_green_is_healthy(self) -> None:
        self.assertEqual("HEALTHY", self._health()["verdict"])

    def test_a_repository_that_cannot_be_read_is_not_healthy(self) -> None:
        report = self._health(fail="repos/o/b")
        self.assertEqual(["HEALTHY", "UNREADABLE"], [repo["state"] for repo in report["repos"]])
        self.assertEqual("INCOMPLETE", report["verdict"])
        self.assertIn("HTTP 503", render_text(report))

    def test_a_failed_run_is_linked(self) -> None:
        report = self._health(runs=[_run(conclusion="failure")])
        self.assertEqual("LOOK", report["verdict"])
        self.assertIn("https://example.invalid/push/2026-12-28", render_text(report))

    def test_a_version_tags_run_counts_and_another_branchs_does_not(self) -> None:
        by_hand = _run("workflow_dispatch", "2026-08-29", "failure")
        self.assertEqual("LOOK", self._health(runs=[by_hand])["verdict"])
        report = self._health(runs=[by_hand], tagged={**_run(day="2026-10-22"), "head_branch": "v1"})
        self.assertEqual([("tag", "GREEN")], [(row["event"], row["outcome"]) for row in report["repos"][0]["rows"]])
        self.assertEqual("LOOK", self._health(tagged={**_run(conclusion="failure"), "head_branch": "v1"})["verdict"])

    def test_a_run_waiting_on_an_open_pull_request_is_named_and_an_old_one_is_not(self) -> None:
        waiting = [_run("pull_request", conclusion="action_required", sha=sha * 40) for sha in "bc"]
        report = self._health(waiting=waiting, pulls=[{"number": 29, "headRefOid": "b" * 40, "state": "OPEN", "title": "pin"}])
        found = [row for row in report["repos"][0]["rows"] if row["outcome"] == "NEEDS_APPROVAL"]
        self.assertEqual(["pull request #29"], [row["why"] for row in found])
        self.assertEqual("LOOK", report["verdict"])

    def test_a_merged_pull_request_still_listed_as_open_work(self) -> None:
        roadmap = "**1. A (S)**\n- 1.1 (S) **Work.** Text.\n  Status: PR #7\n"
        report = self._health(roadmap=roadmap, pulls=[{"number": 7, "state": "MERGED", "title": "x", "headRefOid": "d" * 40}])
        self.assertEqual(1, len(report["roadmap"]["disagree"]))
        self.assertEqual("LOOK", report["verdict"])

    def _target(self, checked: object, target: str | None = "1.0-RC2", **options) -> tuple[str, list[str]]:
        report = self._health(target=target, checked=checked, **options)
        return report["verdict"], [f"{row['outcome']} {row['why']}" for row in report["repos"][0]["rows"] if row["workflow"] == "target build"]

    def test_a_project_on_the_target_behind_it_and_one_that_says_nothing(self) -> None:
        self.assertEqual(("HEALTHY", []), self._target({"build": "1.0-RC2", "checked": "2026-12-20"}))
        self.assertEqual(("LOOK", ["BEHIND last checked against 1.0-RC1 on 2026-11-02; the target is 1.0-RC2"]), self._target({"build": "1.0-RC1", "checked": "2026-11-02"}))
        verdict, rows = self._target(None)
        self.assertEqual(("LOOK", 1), (verdict, len(rows)))
        self.assertIn("NOT_CHECKED it does not say which build", rows[0])

    def test_a_target_file_without_a_build_is_named(self) -> None:
        for broken in ({}, {"build": 3}, ["1.0-RC2"]):
            self.assertIn("names no build", self._target(broken)[1][0])

    def test_a_target_file_that_cannot_be_read_is_not_a_missing_one(self) -> None:
        self.assertEqual("INCOMPLETE", self._health(target="1.0-RC2", fail="/contents/")["verdict"])

    def test_without_a_target_nobody_is_asked(self) -> None:
        self.assertEqual(("HEALTHY", []), self._target(None, target=None))

    def test_pull_requests_that_cannot_be_read_leave_it_incomplete(self) -> None:
        self.assertEqual("INCOMPLETE", self._health(fail="--state all")["verdict"])


if __name__ == "__main__":
    unittest.main()

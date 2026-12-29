"""ROADMAP-3 113.1: a set of versions is called known-good only when every part was checked, for exactly these versions, and passed."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from bridgeforge import contract_check, suite_graph, suite_snapshot
from bridgeforge.suite_graph import BRIDGEFORGE, REVENANTLIB, SALVOR, SUITE, Edge
from bridgeforge.suite_snapshot import FAILED, MISSING, STALE
from tests.support import resolved_temp_dir, write_text as _write

COMMIT = "c" * 40
RUN = {"id": 1, "name": "CI", "event": "push", "status": "completed", "conclusion": "success", "head_sha": COMMIT, "created_at": "2026-12-29T00:00:00Z", "html_url": "https://run/1"}


def _answer(runs: list[dict] | None, total: int | None = None):
    """A stand-in for `gh`: the same list for every question, or a failure."""
    def runner(argv, **_kwargs):
        if runs is None:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
        return subprocess.CompletedProcess(argv, 0, json.dumps({"total_count": len(runs) if total is None else total, "workflow_runs": runs}), "")
    return runner


def _project(*runs: dict, **more) -> dict:
    return {"commit": COMMIT, "changed_files": 0, "dependency_files": {}, "ci": suite_snapshot.runs_of(_answer(list(runs)), "o/r", COMMIT), **more}


def _repo(folder: Path, files: dict[str, str]) -> str:
    """A git project with these files in one commit; the commit."""
    for name, text in files.items():
        _write(folder / name, text)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, stdin=subprocess.DEVNULL)
    return suite_graph.commit_of(folder)


def kinds(found: list[dict]) -> list[str]:
    return [row["kind"] for row in found]


class ProjectTests(unittest.TestCase):
    def test_only_a_passed_run_of_the_commit_itself_counts(self) -> None:
        self.assertEqual(suite_snapshot.judge_project("Exxec/SPW", _project(RUN)), [])
        for runs, wanted in (([], [MISSING]), ([{**RUN, "head_sha": "d" * 40}], [MISSING]), ([{**RUN, "conclusion": "skipped"}], [MISSING]),
                             ([{**RUN, "conclusion": "failure"}], [FAILED, MISSING]), ([RUN, {**RUN, "name": "Docs", "conclusion": "failure"}], [FAILED]),
                             ([RUN, {**RUN, "name": "Docs", "status": "in_progress", "conclusion": None}], [MISSING])):
            with self.subTest(runs=runs):
                self.assertEqual(kinds(suite_snapshot.judge_project("Exxec/SPW", _project(*runs))), wanted)

    def test_a_passed_job_that_runs_no_tests_does_not_count(self) -> None:
        other = {**RUN, "name": "Pin check"}
        self.assertEqual(kinds(suite_snapshot.judge_project(SALVOR, _project(other))), [MISSING])
        self.assertEqual(suite_snapshot.judge_project(SALVOR, _project(RUN, {**other, "id": 2})), [])
        for repo, name in suite_snapshot.TEST_WORKFLOW.items():
            self.assertEqual((suite_snapshot.judge_project(repo, _project({**RUN, "name": name})), kinds(suite_snapshot.judge_project(repo, _project(RUN)))), ([], [MISSING]))

    def test_our_own_pull_request_run_may_have_skipped_the_tests(self) -> None:
        for event, wanted in (("pull_request", [MISSING]), ("push", []), ("workflow_dispatch", [])):
            self.assertEqual(kinds(suite_snapshot.judge_project(BRIDGEFORGE, _project({**RUN, "event": event}))), wanted, event)
        self.assertEqual(suite_snapshot.judge_project(SALVOR, _project({**RUN, "event": "pull_request"})), [])

    def test_a_newer_run_of_the_same_workflow_decides(self) -> None:
        again = {**RUN, "id": 2, "created_at": "2026-12-29T01:00:00Z"}
        self.assertEqual(suite_snapshot.judge_project("Exxec/SPW", _project({**RUN, "conclusion": "failure"}, again)), [])
        self.assertIn(FAILED, kinds(suite_snapshot.judge_project("Exxec/SPW", _project({**again, "conclusion": "failure"}, RUN))))

    def test_what_could_not_be_read_is_missing_and_never_fine(self) -> None:
        self.assertEqual(kinds(suite_snapshot.judge_project("Exxec/SPW", {"commit": None})), [MISSING])
        for runner in (_answer(None), _answer([RUN], total=200)):
            row = {**_project(RUN), "ci": suite_snapshot.runs_of(runner, "o/r", COMMIT)}
            self.assertEqual(kinds(suite_snapshot.judge_project("Exxec/SPW", row)), [MISSING])
        self.assertEqual(kinds(suite_snapshot.judge_project("Exxec/SPW", _project(RUN, changed_files=None))), [MISSING])

    def test_changed_files_on_top_of_the_commit_make_its_results_stale(self) -> None:
        with resolved_temp_dir() as root:
            commit = _repo(root, {"uv.lock": "a", "sub/build.gradle.kts": "b", "notes.txt": "c"})
            before = suite_snapshot.project(root)
            _write(root / "new.py", "")
            after = suite_snapshot.project(root)
        self.assertEqual((before["commit"], before["changed_files"], sorted(before["dependency_files"])), (commit, 0, ["sub/build.gradle.kts", "uv.lock"]))
        self.assertEqual(kinds(suite_snapshot.judge_project("Exxec/SPW", {**after, "ci": _project(RUN)["ci"]})), [STALE])


class LinkTests(unittest.TestCase):
    EDGE = Edge("code", BRIDGEFORGE, SALVOR, ("bridgeforge/used.py",), ("salvor/use.py",), ("tests/test_use.py",), suite_graph.COMMIT, "bridgeforge.pin")

    def _behind(self, changed: str) -> list[dict]:
        with resolved_temp_dir() as root:
            pinned = _repo(root / "bf", {"bridgeforge/__init__.py": "", "bridgeforge/used.py": "", "bridgeforge/other.py": ""})
            _repo(root / "bf", {changed: "x = 1\n"})
            _write(root / "salvor/salvor/__init__.py", "")
            _write(root / "salvor/salvor/use.py", "import bridgeforge.used\n")
            _write(root / "salvor/tests/test_use.py", "")
            _write(root / "salvor/bridgeforge.pin", pinned)
            folders: dict[str, Path | None] = {BRIDGEFORGE: root / "bf", SALVOR: root / "salvor"}
            row = suite_graph.judge(self.EDGE, folders, "", None)
            self.assertEqual(row["outcome"], suite_graph.BEHIND)
            return suite_snapshot.judge_links([row], folders, (self.EDGE,))

    def test_a_pin_behind_matters_only_when_the_changes_since_reach_the_consumer(self) -> None:
        self.assertEqual(self._behind("bridgeforge/other.py"), [])
        found = self._behind("bridgeforge/used.py")
        self.assertEqual(kinds(found), [STALE])
        self.assertIn("bridgeforge/used.py", found[0]["why"])

    def test_every_other_trouble_with_a_link_is_a_reason(self) -> None:
        for outcome, wanted in ((suite_graph.STALE, STALE), (suite_graph.MISSING, FAILED), (suite_graph.UNDECLARED, MISSING), (suite_graph.CYCLE, FAILED), (suite_graph.INACCESSIBLE, MISSING)):
            self.assertEqual(kinds(suite_snapshot.judge_links([{"what": "w", "producer": None, "consumer": SALVOR, "outcome": outcome, "detail": "d"}], {})), [wanted])
        for outcome in (suite_graph.OK, suite_graph.UNPINNED):
            self.assertEqual(suite_snapshot.judge_links([{"what": "w", "producer": None, "consumer": SALVOR, "outcome": outcome, "detail": "d"}], {}), [])

    def test_changes_that_cannot_be_listed_leave_the_link_a_reason(self) -> None:
        with mock.patch.object(suite_snapshot, "_git", return_value=None):
            self.assertIn("could not be listed", self._behind("bridgeforge/other.py")[0]["why"])

    def test_a_broken_or_unread_contract_is_a_reason(self) -> None:
        rows = [{"contract": "c", "repo": SALVOR, "outcome": outcome, "detail": "d"} for outcome in (contract_check.OK, contract_check.NOT_RUN, contract_check.BROKEN, contract_check.INACCESSIBLE)]
        self.assertEqual(kinds(suite_snapshot.judge_contracts(rows)), [MISSING, FAILED, MISSING])


class GameTests(unittest.TestCase):
    GOOD = {"build": "0.98.5a-RC10", "core_files": {"starfarer.api.jar": "1"}, "rig_core_files": {"starfarer.api.jar": "1"}, "runtime": {"java_version": "25"},
            "libraries": {"RevenantLib": {"version": "1", "jars": {"jars/RevenantLib.jar": "j"}}}}

    def test_each_part_must_be_known_and_belong_to_the_target_build(self) -> None:
        self.assertEqual(suite_snapshot.judge_game(self.GOOD, "j"), [])
        for change, jar, wanted in (({"build": None}, "j", MISSING), ({"runtime": None}, "j", MISSING), ({"runtime": {"java_version": None}}, "j", MISSING),
                                    ({"rig_core_files": {"starfarer.api.jar": "2"}}, "j", STALE), ({}, "k", STALE), ({}, None, MISSING), ({"libraries": {}}, "j", MISSING)):
            with self.subTest(change=change, jar=jar):
                self.assertEqual(kinds(suite_snapshot.judge_game({**self.GOOD, **change}, jar)), [wanted])

    def test_two_copies_of_our_library_are_a_reason(self) -> None:
        copy_of = self.GOOD["libraries"]["RevenantLib"]
        found = suite_snapshot.judge_game({**self.GOOD, "libraries": {"RevenantLib (a)": copy_of, "RevenantLib (b)": copy_of}}, "j")
        self.assertEqual(kinds(found), [STALE])
        self.assertIn("2 copies", found[0]["why"])

    def test_only_libraries_are_listed_with_the_hash_of_every_jar(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mods/Lib/mod_info.json", '{"id": "lib", "version": {"major": 1, "minor": 2}, "utility": "true"}')
            _write(root / "mods/Lib/jars/a.jar", "a")
            _write(root / "mods/Lib/jars/deep/b.jar", "b")
            _write(root / "mods/Ship/mod_info.json", '{"id": "ship", "version": "1"}')
            found = suite_snapshot.libraries(root)
        self.assertEqual(list(found), ["lib"])
        self.assertEqual((found["lib"]["version"], sorted(found["lib"]["jars"])), ("1.2", ["jars/a.jar", "jars/deep/b.jar"]))

    def test_no_game_and_no_rig_is_said(self) -> None:
        self.assertEqual(kinds(suite_snapshot.judge_game(suite_snapshot.game(None, None), "j")), [MISSING, MISSING])


class CostTests(unittest.TestCase):
    def _judged(self, *lines: dict) -> list[str]:
        with resolved_temp_dir() as root:
            _write(root / "log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
            return kinds(suite_snapshot.judge_costs(suite_snapshot.costs(root / "log.jsonl", "here"), COMMIT))

    def test_the_newest_row_of_this_machine_must_be_of_this_commit_judged_and_quiet(self) -> None:
        rows = [{"host": "here", "command": name, "commit": COMMIT, "alerts": [], "judged": True} for name in suite_snapshot.COST_COMMANDS]
        self.assertEqual(self._judged(*rows), [])
        self.assertEqual(self._judged(rows[0]), [MISSING])
        with resolved_temp_dir() as root:
            _write(root / "log.jsonl", "{not json\n" + "".join(json.dumps(row) + "\n" for row in rows))
            self.assertEqual(kinds(suite_snapshot.judge_costs(suite_snapshot.costs(root / "log.jsonl", "here"), COMMIT)), [MISSING])
        self.assertEqual(self._judged({**rows[0], "host": "other"}, rows[1]), [MISSING])
        for change, wanted in (({"commit": "d" * 40}, STALE), ({"alerts": ["slower"]}, FAILED), ({"judged": False}, MISSING)):
            self.assertEqual(self._judged(*rows, {**rows[0], **change}), [wanted])
        old = {key: value for key, value in rows[0].items() if key != "alerts"}
        self.assertEqual(self._judged(old, rows[1]), [MISSING])


class SnapshotTests(unittest.TestCase):
    """The whole record, with the network, the game and the other projects' tests replaced."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = cls.enterClassContext(resolved_temp_dir())
        for repo in SUITE:
            _repo(cls.root / repo.rpartition("/")[2], {"a.txt": "a", **({suite_snapshot.OUR_JAR: "jar"} if repo == REVENANTLIB else {})})

    def _record(self, runs: list[dict] | None = None, without: str | None = None, link: str = suite_graph.OK, contract: str = contract_check.OK, build: str | None = "0.98.5a-RC10", alerts: tuple[str, ...] = ()) -> dict:
        root = self.root
        folders = {repo: None if repo == without else root / repo.rpartition("/")[2] for repo in SUITE}
        jar = suite_snapshot.sha256_file(root / "RevenantLib" / suite_snapshot.OUR_JAR)
        played = {**copy.deepcopy(GameTests.GOOD), "build": build}
        played["libraries"]["RevenantLib"]["jars"] = {"jars/RevenantLib.jar": jar}

        def runner(argv, **kwargs):
            commit = argv[-1].partition("head_sha=")[2].partition("&")[0]
            workflow = next((name for repo, name in suite_snapshot.TEST_WORKFLOW.items() if f"/{repo}/" in argv[-1]), "CI")
            return _answer([{**run, "name": workflow, "head_sha": commit} for run in ([RUN] if runs is None else runs)])(argv, **kwargs)

        here = suite_graph.commit_of(root / "Project-BridgeForge")
        rows = [{"host": suite_snapshot.platform.node(), "command": name, "commit": here, "alerts": list(alerts), "judged": True} for name in suite_snapshot.COST_COMMANDS]
        _write(root / "log.jsonl", "".join(json.dumps(row) + "\n" for row in rows))
        with (mock.patch.object(suite_snapshot, "game", return_value=played), mock.patch.object(suite_graph, "check", return_value={"rows": [{"what": "w", "producer": None, "consumer": SALVOR, "outcome": link, "detail": "d"}]}),
              mock.patch.object(contract_check, "check", return_value=[{"contract": "c", "repo": SALVOR, "outcome": contract, "detail": "d"}])):
            return suite_snapshot.snapshot(runner, folders, root, core=None, rig=None, cost_log=root / "log.jsonl", now=datetime(2026, 12, 29, tzinfo=timezone.utc))

    def test_known_good_needs_every_part(self) -> None:
        for more, label, wanted in (({}, "KNOWN_GOOD", []), ({"without": SALVOR}, "NOT_KNOWN_GOOD", [MISSING]), ({"runs": [{**RUN, "conclusion": "failure"}]}, "NOT_KNOWN_GOOD", [FAILED, MISSING] * len(SUITE)),
                                    ({"link": suite_graph.STALE}, "NOT_KNOWN_GOOD", [STALE]), ({"contract": contract_check.BROKEN}, "NOT_KNOWN_GOOD", [FAILED]),
                                    ({"build": None}, "NOT_KNOWN_GOOD", [MISSING]), ({"alerts": ("slower",)}, "NOT_KNOWN_GOOD", [FAILED, FAILED])):
            with self.subTest(more=more):
                record = self._record(**more)
                self.assertEqual((record["label"], kinds(record["reasons"])), (label, wanted))
                self.assertEqual(sorted(record["projects"]), sorted(SUITE))
                self.assertIn(label, suite_snapshot.render(record))

    def test_the_contract_check_works_on_copies(self) -> None:
        with resolved_temp_dir() as root:
            _repo(root / "a", {"x.txt": "x"})
            fetch = suite_snapshot._copy_of({SALVOR: root / "a", REVENANTLIB: None})
            self.assertEqual(fetch(SALVOR, root / "b"), suite_graph.commit_of(root / "a"))
            _write(root / "b/x.txt", "changed")
            self.assertEqual((root / "a/x.txt").read_text(encoding="utf-8"), "x")
            with self.assertRaises(contract_check.Inaccessible):
                fetch(REVENANTLIB, root / "c")

    def test_the_command_writes_the_record_under_its_label_and_fails_when_it_is_not_known_good(self) -> None:
        from bridgeforge.cli import main

        for label, code in (("KNOWN_GOOD", 0), ("NOT_KNOWN_GOOD", 1)):
            record = {"label": label, "at": "now", "reasons": [], "projects": {}, "host": {"python": "3"}, "game": {"build": None, "runtime": None, "libraries": {}}}
            with (resolved_temp_dir() as root, mock.patch.object(suite_snapshot, "snapshot", return_value=record), mock.patch.object(suite_graph, "fetch_all", return_value={}),
                  contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
                self.assertEqual(main(["suite-snapshot", "--to", str(root)]), code)
                written = list(root.glob(f"*-{label}.json"))
                self.assertEqual([json.loads(path.read_text(encoding="utf-8"))["label"] for path in written], [label])


if __name__ == "__main__":
    unittest.main()

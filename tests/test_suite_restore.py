"""ROADMAP-3 113.2: a recorded set of versions can be compared, checked again and brought back beside what exists, never over it."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import suite_graph, suite_restore, suite_snapshot
from bridgeforge.contract_check import Inaccessible
from bridgeforge.file_hash import sha256_file
from bridgeforge.suite_graph import BRIDGEFORGE, REVENANTLIB, SALVOR, SUITE
from bridgeforge.suite_restore import CHANGED, SUBSTITUTED, RecordError, compare, restore
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_suite_snapshot import _repo

LOCK = "uv.lock"
GAME = {"build": "0.98.5a-RC10", "core_files": {"starfarer_obf.jar": "1" * 64}, "rig_core_files": {}, "runtime": {"java_version": "25"},
        "libraries": {"MagicLib": {"version": "1.5.6", "jars": {"jars/MagicLib.jar": "2" * 64}}}}


def _record(commits: dict[str, str], lock: str = "3" * 64) -> dict:
    projects = {repo: {"commit": commits.get(repo, "c" * 40), "changed_files": 0, "dependency_files": {LOCK: lock},
                       "ci": {"runs": [{"workflow": "CI", "event": "push", "outcome": "GREEN", "conclusion": "success", "url": "https://run/1"}]}} for repo in SUITE}
    return {"schema_version": 1, "at": "2026-12-29T00:00:00+00:00", "label": "KNOWN_GOOD", "reasons": [], "projects": projects,
            "host": {"name": "h", "system": "s", "python": "3.15"}, "contracts": {"gene_contract_sha256": "4" * 64, "pairs": [{"contract": "c", "repo": SALVOR, "outcome": "OK"}]},
            "links": [{"what": "w", "producer": None, "consumer": SALVOR, "outcome": "OK"}], "revenantlib_jar_sha256": "5" * 64, "game": copy.deepcopy(GAME), "cost": {}}


class CompareTests(unittest.TestCase):
    def _rows(self, edit) -> list[tuple]:
        before, after = _record({}), _record({})
        edit(after)
        return [(row["kind"], row["about"], row["after"]) for row in compare(before, after)]

    def test_the_same_set_has_no_difference_and_a_run_again_is_none(self) -> None:
        self.assertEqual(self._rows(lambda record: record["projects"][SALVOR]["ci"]["runs"][0].update(url="https://run/2")), [])

    def test_a_file_exchanged_under_the_same_version_is_called_substituted(self) -> None:
        cases = {"library / MagicLib / jar / jars/MagicLib.jar": lambda r: r["game"]["libraries"]["MagicLib"]["jars"].update({"jars/MagicLib.jar": "x"}),
                 "game / core_files / starfarer_obf.jar": lambda r: r["game"]["core_files"].update({"starfarer_obf.jar": "x"}),
                 f"Salvor / file / {LOCK}": lambda r: r["projects"][SALVOR]["dependency_files"].update({LOCK: "x"}),
                 "RevenantLib / jar": lambda r: r.update(revenantlib_jar_sha256="x")}
        for about, edit in cases.items():
            with self.subTest(about=about):
                self.assertEqual([(kind, name.replace("Project-", ""), now) for kind, name, now in self._rows(edit)], [(SUBSTITUTED, about, "x")])

    def test_without_a_known_version_a_changed_file_is_only_changed(self) -> None:
        before, after = _record({}), _record({})
        for record, jar in ((before, "x"), (after, "y")):
            record["game"]["libraries"]["MagicLib"] = {"version": None, "jars": {"jars/MagicLib.jar": jar}}
        self.assertEqual([row["kind"] for row in compare(before, after)], [CHANGED])

    def test_a_new_version_explains_its_files(self) -> None:
        def update(record: dict) -> None:
            record["game"]["libraries"]["MagicLib"] = {"version": "1.5.7", "jars": {"jars/MagicLib.jar": "x"}}
        self.assertEqual([kind for kind, _about, _now in self._rows(update)], [CHANGED, CHANGED])

    def test_what_only_one_record_has_is_a_difference(self) -> None:
        self.assertEqual(self._rows(lambda record: record["game"]["libraries"].clear())[0][2], None)
        self.assertEqual([about for _kind, about, _now in self._rows(lambda record: record["contracts"]["pairs"][0].update(outcome="BROKEN"))], [f"contract / c / {suite_graph._short(SALVOR)}"])
        self.assertEqual([about for _kind, about, _now in self._rows(lambda record: record["links"][0].update(outcome="STALE"))], [f"link / {suite_graph._short(None)} / {suite_graph._short(SALVOR)} / w"])
        self.assertEqual(self._rows(lambda record: record["projects"][SALVOR]["ci"].update(runs=[], error="HTTP 502"))[-1][2], "HTTP 502")

    def test_the_text_names_new_and_gone_reasons(self) -> None:
        before, after = _record({}), _record({})
        before["reasons"], after["reasons"] = [{"kind": "STALE", "about": "a", "why": "old"}], [{"kind": "FAILED", "about": "b", "why": "new"}]
        self.assertEqual(suite_restore.render_compare(compare(before, after), before, after), "no difference\nno longer   STALE a: old\nnew         FAILED b: new\n")


class RecordTests(unittest.TestCase):
    def test_only_a_record_of_this_suite_is_read(self) -> None:
        with resolved_temp_dir() as root:
            path = root / "r.json"
            for text in ("{", "[]", "{}", json.dumps({**_record({}), "schema_version": 2}), json.dumps({**_record({}), "projects": {"../../evil": {"commit": "c" * 40}}})):
                _write(path, text)
                with self.assertRaises(RecordError):
                    suite_restore.read_record(path)
            _write(path, json.dumps(_record({})))
            self.assertEqual(suite_restore.read_record(path)["label"], "KNOWN_GOOD")


class RestoreTests(unittest.TestCase):
    """Real git projects; only the address they are fetched from is this folder instead of GitHub."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = cls.enterClassContext(resolved_temp_dir())
        cls.commits = {}
        for repo in SUITE:
            folder = cls.root / "origin" / repo.rpartition("/")[2]
            cls.commits[repo] = _repo(folder, {LOCK: "lock", "a.txt": "then"})
            _write(folder / "a.txt", "now")
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "later"], cwd=folder, check=True, capture_output=True)
        cls.lock = sha256_file(cls.root / "origin/RevenantLib" / LOCK)

    def _fetch(self, repo: str, commit: str, folder: Path) -> None:
        source = self.root / "origin" / repo.rpartition("/")[2]
        real = subprocess.run

        def run(argv, **more):
            return real([str(source) if str(part).startswith("https://github.com/") else part for part in argv], **more)

        with mock.patch.object(suite_restore, "subprocess", mock.Mock(run=run, DEVNULL=subprocess.DEVNULL, SubprocessError=subprocess.SubprocessError)):
            suite_restore.fetch_at(repo, commit, folder)

    def test_each_project_comes_back_at_its_recorded_commit(self) -> None:
        with resolved_temp_dir() as root:
            wrong = restore(_record(self.commits, self.lock), root / "new", self._fetch)
            self.assertEqual(wrong, {})
            for repo in SUITE:
                folder = root / "new" / suite_graph._short(repo)
                self.assertEqual((suite_graph.commit_of(folder), (folder / "a.txt").read_text(encoding="utf-8")), (self.commits[repo], "then"))
            for repo in SUITE:  # the source is as it was, on its later commit
                self.assertNotEqual(suite_graph.commit_of(self.root / "origin" / repo.rpartition("/")[2]), self.commits[repo])

    def test_what_does_not_come_back_as_recorded_is_named(self) -> None:
        record = _record({**self.commits, SALVOR: "d" * 40}, self.lock)
        record["projects"][REVENANTLIB]["dependency_files"] = {LOCK: "9" * 64, "gone.txt": "8" * 64}
        record["projects"][BRIDGEFORGE]["commit"] = None
        with resolved_temp_dir() as root:
            wrong = restore(record, root / "new", self._fetch)
        self.assertEqual(sorted(wrong), sorted([SALVOR, REVENANTLIB, BRIDGEFORGE]))
        self.assertEqual((wrong[REVENANTLIB], wrong[BRIDGEFORGE]), ("not the recorded file: gone.txt, uv.lock", "the record holds no commit"))

    def test_a_clone_left_on_another_commit_is_named(self) -> None:
        def fetch(repo: str, _commit: str, folder: Path) -> None:
            self._fetch(repo, suite_graph.commit_of(self.root / "origin" / repo.rpartition("/")[2]), folder)

        with resolved_temp_dir() as root:
            wrong = restore(_record(self.commits, self.lock), root / "new", fetch)
        self.assertEqual(sorted(wrong), sorted(SUITE))
        self.assertTrue(all(why.startswith("it is at commit ") for why in wrong.values()))

    def test_a_commit_that_is_no_commit_reaches_no_command(self) -> None:
        with resolved_temp_dir() as root, self.assertRaises(Inaccessible):
            suite_restore.fetch_at(SALVOR, "--upload-pack=x", root / "x")

    def test_nothing_that_exists_is_written_over(self) -> None:
        fetch = mock.Mock(side_effect=AssertionError("fetched"))
        with resolved_temp_dir() as root:
            _write(root / "full/a.txt", "mine")
            _repo(root / "checkout", {"a.txt": "a"})
            _write(root / "file", "x")
            for target in (root / "full", root / "checkout/inside/new", root / "file"):
                with self.subTest(target=target.name), self.assertRaises(RecordError):
                    restore(_record({}), target, fetch)
            self.assertFalse((root / "checkout/inside").exists())
        fetch.assert_not_called()


class CommandTests(unittest.TestCase):
    def _run(self, root: Path, *argv: str, now: dict | None = None) -> tuple[int, str, str]:
        from bridgeforge.cli import main

        with (mock.patch.object(suite_snapshot, "_machine", return_value=(None, None)), mock.patch.object(suite_snapshot, "game", return_value=copy.deepcopy(GAME)),
              mock.patch.object(suite_snapshot, "snapshot", return_value=now), mock.patch.object(suite_restore, "fetch_recorded", return_value=({}, {SALVOR: "gone"})) as self.fetched,
              contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said):
            return main(["suite-snapshot", *argv]), out.getvalue(), said.getvalue()

    def test_restore_only_shows_what_it_would_do_until_told(self) -> None:
        with resolved_temp_dir() as root:
            record = _record({})
            record["game"]["libraries"]["MagicLib"]["version"] = "1.5.5"
            _write(root / "a.json", json.dumps(record))
            code, text, _said = self._run(root, "restore", str(root / "a.json"), "--to", str(root / "new"))
            self.assertEqual((code, (root / "new").exists(), self.fetched.called), (0, False, False))
            self.assertIn("nothing was written; give --apply", text)
            self.assertIn("not restored, differs here: library / MagicLib / version", text)
            code, text, _said = self._run(root, "restore", str(root / "a.json"), "--to", str(root / "new"), "--apply")
            self.assertEqual((code, self.fetched.called), (1, True))
            self.assertIn("WRONG: gone", text)

    def test_verify_compares_the_record_with_one_made_from_its_commits(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "a.json", json.dumps(_record({})))
            code, text, said = self._run(root, "verify", str(root / "a.json"), now=_record({}))
            self.assertEqual((code, text), (0, "no difference\n"))
            self.assertIn("gone", said)
            other = _record({})
            other["game"]["libraries"]["MagicLib"]["jars"]["jars/MagicLib.jar"] = "x"
            code, text, _said = self._run(root, "verify", str(root / "a.json"), now=other)
            self.assertEqual(code, 1)
            self.assertIn("SUBSTITUTED library / MagicLib / jar / jars/MagicLib.jar", text)

    def test_wrong_words_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "a.json", json.dumps(_record({})))
            for argv in (("compare", str(root / "a.json")), ("restore", str(root / "a.json")), ("verify", str(root / "none.json")), ("make", str(root / "a.json")), ("--apply",)):
                with self.subTest(argv=argv[0]):
                    self.assertEqual(self._run(root, *argv)[0], 2)


if __name__ == "__main__":
    unittest.main()

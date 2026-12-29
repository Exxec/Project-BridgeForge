"""ROADMAP-3 111.2: a change is followed to the projects it can reach, also through others; what is not known is reached, and an unrelated link is spared."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import suite_graph as graph
from bridgeforge.suite_graph import BRIDGEFORGE, GO, SALVOR, SPW, Edge
from bridgeforge.suite_impact import code_behind, impact, render, taken_from
from tests.support import resolved_temp_dir, write_text as _write

# SPW hands a fixture to BridgeForge, whose reader of it is part of what Salvor imports. Go only gets a file of BridgeForge.
EDGES = (Edge("fixture", SPW, BRIDGEFORGE, ("fixtures/report",), ("bridgeforge/reader.py",), ("tests/test_reader.py",), graph.COPY, "fixtures/report"),
         Edge("code", BRIDGEFORGE, SALVOR, ("bridgeforge/doctor.py",), ("salvor/use.py",), ("tests/test_use.py",), graph.COMMIT, "bridgeforge.pin"),
         Edge("notes", BRIDGEFORGE, GO, ("docs/notes",), ("Main.java",), ("NotesTest.java",), graph.COPY, "notes"))


def _projects(root: Path, **more: str) -> dict[str, Path | None]:
    files = {"bf/bridgeforge/__init__.py": "", "bf/bridgeforge/doctor.py": "def f():\n    from . import middle\n", "bf/bridgeforge/middle.py": "from .reader import read\n",
             "bf/bridgeforge/reader.py": "", "bf/bridgeforge/other.py": "import json\n", "bf/bridgeforge/data.json": "{}", "bf/tests/test_doctor.py": "",
             "salvor/salvor/__init__.py": "", "salvor/salvor/use.py": "from bridgeforge.doctor import f\n", "salvor/tests/test_use.py": "import bridgeforge.other\n", "spw/spw/__init__.py": ""}
    for name, text in {**files, **more}.items():
        _write(root / name, text)
    return {BRIDGEFORGE: root / "bf", SALVOR: root / "salvor", SPW: root / "spw", GO: None}


class ImpactTests(unittest.TestCase):
    def _reached(self, folders: dict[str, Path | None], start: str, *changed: str) -> dict[str, dict]:
        result = impact(start, list(changed), folders, EDGES)
        self.assertEqual(len(result["reached"]) + len(result["spared"]), len(EDGES))
        self.assertTrue(all(row["why"] for row in (*result["reached"], *result["spared"])))
        return {row["what"]: row for row in result["reached"]}

    def test_a_changed_fixture_reaches_an_indirect_consumer_and_not_an_unrelated_one(self) -> None:
        with resolved_temp_dir() as root:
            found = self._reached(_projects(root), SPW, "fixtures/report/a.json")
        self.assertEqual(sorted(found), ["code", "fixture"])
        self.assertEqual((found["code"]["way"], found["code"]["direct"], found["code"]["tests"]), ([SPW, BRIDGEFORGE, SALVOR], False, ["tests/test_use.py"]))
        self.assertIn("bridgeforge/reader.py (imported by bridgeforge/middle.py)", found["code"]["why"])

    def test_the_way_ends_where_the_consumer_does_not_hand_it_on(self) -> None:
        with resolved_temp_dir() as root:
            found = self._reached(_projects(root, **{"bf/bridgeforge/middle.py": ""}), SPW, "fixtures/report/a.json")
        self.assertEqual(sorted(found), ["fixture"])

    def test_a_module_counts_only_when_the_consumer_imports_it_somehow(self) -> None:
        with resolved_temp_dir() as root:
            folders = _projects(root)
            self.assertEqual(sorted(self._reached(folders, BRIDGEFORGE, "bridgeforge\\middle.py")), ["code"])
            for untouched in ("bridgeforge/other.py", "tests/test_doctor.py", "docs/else.md", "README.md"):
                self.assertEqual(self._reached(folders, BRIDGEFORGE, untouched), {}, untouched)

    def test_what_is_not_known_is_reached(self) -> None:
        with resolved_temp_dir() as root:
            folders = _projects(root)
            for changed, why in (("bridgeforge/removed.py", "is gone"), ("bridgeforge/data.json", "readers are not known"), ("pyproject.toml", "installed")):
                self.assertIn(why, self._reached(folders, BRIDGEFORGE, changed)["code"]["why"])
            self.assertIn("could not be read", self._reached({**folders, BRIDGEFORGE: None}, BRIDGEFORGE, "bridgeforge/other.py")["code"]["why"])
            _write(root / "bf/bridgeforge/middle.py", "def broken(:\n")
            self.assertIn("bridgeforge/middle.py cannot be read as Python", self._reached(folders, BRIDGEFORGE, "bridgeforge/other.py")["code"]["why"])

    def test_without_the_consumer_the_recorded_files_stand_for_what_it_imports(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(sorted(self._reached({**_projects(root), SALVOR: None}, BRIDGEFORGE, "bridgeforge/reader.py")), ["code"])

    def test_a_longer_way_replaces_an_earlier_no(self) -> None:
        # BridgeForge's own link is looked at first with nothing that leads to it, then again with what came back from Salvor.
        edges = (Edge("out", BRIDGEFORGE, GO, ("bridgeforge/doctor.py",), ("Main.java",), ("T",)), Edge("to", BRIDGEFORGE, SALVOR, ("docs/a",), ("salvor/use.py",), ("T",), graph.COPY, "a"),
                 Edge("back", SALVOR, BRIDGEFORGE, ("salvor/use.py",), ("bridgeforge/reader.py",), ("T",)))
        with resolved_temp_dir() as root:
            result = impact(BRIDGEFORGE, ["docs/a/x"], _projects(root), edges)
        self.assertEqual([row["what"] for row in result["reached"]], ["to", "back", "out"])
        self.assertEqual(result["spared"], [])

    def test_the_text_names_the_tests_and_why_a_link_is_spared(self) -> None:
        with resolved_temp_dir() as root:
            text = render(impact(BRIDGEFORGE, ["bridgeforge/reader.py"], _projects(root), EDGES))
        self.assertIn("TEST  Project-BridgeForge -> Project-Salvor: code: bridgeforge/reader.py", text)
        self.assertIn("in Project-Salvor: tests/test_use.py", text)
        self.assertIn("spare Project-BridgeForge -> Project-Go: notes: nothing that changed in Project-BridgeForge leads to it", text)


class ImportTests(unittest.TestCase):
    def test_imports_are_followed_through_packages_and_not_through_the_consumers_tests(self) -> None:
        more = {"bf/bridgeforge/sub/__init__.py": "from ..other import x\n", "bf/bridgeforge/sub/deep.py": "", "bf/bridgeforge/doctor.py": "import bridgeforge.sub.deep\n"}
        with resolved_temp_dir() as root:
            _projects(root, **more)
            self.assertEqual(taken_from(root / "bf", root / "salvor"), ("bridgeforge/__init__.py", "bridgeforge/doctor.py"))
            self.assertEqual(sorted(code_behind(root / "bf", ("bridgeforge/doctor.py",))),
                             [f"bridgeforge/{name}.py" for name in ("__init__", "doctor", "other", "sub/__init__", "sub/deep")])


class CommandTests(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, str, str]:
        from bridgeforge.cli import main

        nobody = {name: None for name in graph.SUITE}
        with mock.patch.object(graph, "fetch_all", return_value=nobody), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said:
            return main(["suite-graph", *args]), out.getvalue(), said.getvalue()

    def test_named_files_of_another_project(self) -> None:
        code, text, _said = self._run("--project", "go", "--changed", "fixtures/coverage-manifest/x.json", "--json")
        first = json.loads(text)["reached"][0]
        self.assertEqual((code, first["what"], first["consumer"]), (0, "localization coverage manifest", BRIDGEFORGE))

    def test_an_unknown_commit_is_an_error_and_not_an_empty_answer(self) -> None:
        code, text, said = self._run("--changed-since", "no-such-commit")
        self.assertEqual((code, text), (2, ""))
        self.assertIn("no-such-commit", said)


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 111.1: the map of the seven projects names a stale pin, a missing file, an unrecorded link and a cycle, and never passes what it could not read."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from bridgeforge import suite_graph as graph
from bridgeforge.contract_check import GENE_CONSUMERS, Inaccessible
from bridgeforge.suite_graph import BRIDGEFORGE, GO, REVENANTLIB, SALVOR, SPW, Edge
from tests.support import resolved_temp_dir, write_text as _write

REPO = Path(__file__).resolve().parent.parent
DIGEST = "a" * 64
DAY_22 = datetime(2026, 12, 22, 13, tzinfo=timezone.utc)


def _git(folder: Path, *args: str, day: int = 1) -> str:
    env_date = f"2026-12-{day:02d}T12:00:00+00:00"
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=none", "-c", "core.autocrlf=false", *args]
    with mock.patch.dict("os.environ", {"GIT_AUTHOR_DATE": env_date, "GIT_COMMITTER_DATE": env_date}):
        return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


def _commit(folder: Path, files: dict[str, str], day: int = 1) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / ".git").exists():
        _git(folder, "init", "-q")
    for name, text in files.items():
        _write(folder / name, text)
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "--allow-empty", "-m", "x", day=day)
    return _git(folder, "rev-parse", "HEAD")


class RecordTests(unittest.TestCase):
    def test_every_project_is_one_of_the_suite_and_every_edge_can_be_checked(self) -> None:
        for edge in graph.EDGES:
            with self.subTest(edge.what, consumer=edge.consumer):
                self.assertIn(edge.producer, (*graph.SUITE, graph.GAME))
                self.assertIn(edge.consumer, graph.SUITE)
                self.assertTrue(edge.used)
                self.assertEqual(edge.pin == graph.NO_PIN, edge.pin_path is None)
                self.assertTrue(edge.tests or edge.producer == graph.GAME, "name the consumer's test that notices a break")

    def test_it_agrees_with_the_contract_check_about_the_gene_contract(self) -> None:
        self.assertEqual({edge.consumer for edge in graph.EDGES if edge.what == "gene contract"}, {consumer.repo for consumer in GENE_CONSUMERS})

    def test_what_it_says_about_this_repository_is_there(self) -> None:
        for edge in graph.EDGES:
            names = (*(edge.produced if edge.producer == BRIDGEFORGE else ()), *((*edge.used, *edge.tests) if edge.consumer == BRIDGEFORGE else ()))
            for name in names:
                with self.subTest(name):
                    self.assertTrue((REPO / name).exists())

    def test_no_pinned_commits_wait_for_each_other(self) -> None:
        self.assertEqual(graph.cycles({(edge.producer, edge.consumer) for edge in graph.EDGES if edge.pin == graph.COMMIT}), [])


class CheckTests(unittest.TestCase):
    EDGE = Edge("contract", BRIDGEFORGE, SPW, ("made.py",), ("reads.py",), ("tests/test_it.py",), graph.CONTRACT, "bridgeforge-pins/gene-contract.sha256")

    def _folders(self, root: Path, consumer: dict[str, str] | None = None) -> dict[str, Path | None]:
        _commit(root / "bf", {"made.py": ""})
        _commit(root / "spw", {"reads.py": "", "tests/test_it.py": "", "bridgeforge-pins/gene-contract.sha256": DIGEST + "\n", **(consumer or {})})
        return {BRIDGEFORGE: root / "bf", SPW: root / "spw"}

    def _rows(self, folders: dict[str, Path | None], *edges: Edge, build: str | None = None) -> dict:
        return graph.check(folders, DIGEST, build, edges or (self.EDGE,))

    def test_a_current_pin_holds_and_another_one_is_stale(self) -> None:
        with resolved_temp_dir() as root:
            result = self._rows(self._folders(root))
            self.assertEqual([row["outcome"] for row in result["rows"]], [graph.OK])
            self.assertEqual(graph.exit_code(result), 0)
            _write(root / "spw/bridgeforge-pins/gene-contract.sha256", "b" * 64)
            result = self._rows({BRIDGEFORGE: root / "bf", SPW: root / "spw"})
        self.assertEqual((result["rows"][0]["outcome"], graph.exit_code(result)), (graph.STALE, 1))

    def test_a_named_file_or_test_that_is_gone_is_said_for_either_side(self) -> None:
        with resolved_temp_dir() as root:
            folders = self._folders(root)
            (root / "bf/made.py").unlink()
            (root / "spw/tests/test_it.py").unlink()
            row = self._rows(folders)["rows"][0]
            self.assertEqual(graph.exit_code(self._rows(folders)), 1)
        self.assertEqual(row["outcome"], graph.MISSING)
        self.assertIn(f"{BRIDGEFORGE}: made.py", row["detail"])
        self.assertIn(f"{SPW}: tests/test_it.py", row["detail"])

    def test_a_project_that_could_not_be_read_is_never_fine(self) -> None:
        with resolved_temp_dir() as root:
            for lost in (BRIDGEFORGE, SPW):
                with self.subTest(lost):
                    result = self._rows({**self._folders(root / lost.rpartition("/")[2]), lost: None})
                    self.assertEqual({row["outcome"] for row in result["rows"]}, {graph.INACCESSIBLE})
                    self.assertEqual(graph.exit_code(result), 2)

    def test_a_link_nobody_recorded_is_named_and_talk_about_a_project_is_not_a_link(self) -> None:
        cases = {"salvor/a.py": "import json, bridgeforge.scan\n", "salvor/b.py": "run([sys.executable, '-m', 'bridgeforge', 'x'])\n",
                 "pyproject.toml": 'dependencies = ["bridgeforge @ git+https://github.com/Exxec/Project-BridgeForge.git@main"]\n',
                 "salvor/x.py": "import json\nfrom bridgeforge.save import a\n", ".github/workflows/ci.yml": "      - uses: a\n        with:\n          repository: Exxec/Project-BridgeForge\n",
                 "bridgeforge.pin": "a" * 40, "bridgeforge-pins/x.sha256": DIGEST}
        with resolved_temp_dir() as root:
            for number, (name, text) in enumerate(cases.items()):
                with self.subTest(name):
                    folder = root / str(number)
                    _commit(folder, {name: text, "README.md": "import spw\n", "a.py": '"""See Exxec/SPW; from spw we take nothing."""\n'})
                    result = self._rows({SALVOR: folder})
                    found = [(row["producer"], row["detail"]) for row in result["rows"] if row["outcome"] == graph.UNDECLARED]
                    self.assertEqual(found, [(BRIDGEFORGE, name)])
                    self.assertEqual(graph.exit_code(result), 1)

    def test_a_link_recorded_one_way_does_not_cover_the_other_way(self) -> None:
        with resolved_temp_dir() as root:
            folders = self._folders(root)
            _commit(root / "bf", {"takes.py": "import spw.interchange\n"})
            found = [(row["producer"], row["consumer"]) for row in self._rows(folders)["rows"] if row["outcome"] == graph.UNDECLARED]
        self.assertEqual(found, [(SPW, BRIDGEFORGE)])

    def test_a_project_without_links_is_named(self) -> None:
        with resolved_temp_dir() as root:
            _commit(root / "x", {"a.py": ""})
            self.assertEqual(self._rows({**self._folders(root), REVENANTLIB: root / "x"})["no_links"], [REVENANTLIB])

    def test_a_copy_is_compared_by_content_and_not_by_line_ends(self) -> None:
        edge = Edge("shared", BRIDGEFORGE, GO, ("fixtures/a",), ("reads.py",), (), graph.COPY, "fixtures/a")
        with resolved_temp_dir() as root:
            _commit(root / "bf", {"fixtures/a/one.txt": "1\n2\n", "fixtures/a/two.txt": "2"})
            _commit(root / "go", {"reads.py": "", "fixtures/a/two.txt": "2"})
            (root / "go/fixtures/a/one.txt").write_bytes(b"1\r\n2\r\n")
            folders: dict[str, Path | None] = {BRIDGEFORGE: root / "bf", GO: root / "go"}
            self.assertEqual(self._rows(folders, edge)["rows"][0]["outcome"], graph.OK)
            _write(root / "go/fixtures/a/more.txt", "x")
            row = self._rows(folders, edge)["rows"][0]
            self.assertEqual((row["outcome"], row["detail"]), (graph.STALE, "its copy is not the original: more.txt is only in the copy"))
            (root / "go/fixtures/a/more.txt").unlink()
            (root / "go/fixtures/a/two.txt").unlink()
            self.assertIn("two.txt is only in the original", self._rows(folders, edge)["rows"][0]["detail"])

    def test_a_copy_of_one_file_is_compared_too(self) -> None:
        edge = Edge("shared", BRIDGEFORGE, GO, ("a.json",), ("reads.py",), (), graph.COPY, "b.json")
        with resolved_temp_dir() as root:
            _commit(root / "bf", {"a.json": "1"})
            for text, state in (("1", graph.OK), ("2", graph.STALE)):
                _commit(root / "go", {"reads.py": "", "b.json": text})
                self.assertEqual(self._rows({BRIDGEFORGE: root / "bf", GO: root / "go"}, edge)["rows"][0]["outcome"], state)

    def test_a_table_per_game_build_needs_the_target_build(self) -> None:
        edge = Edge("fields", graph.GAME, SALVOR, (), ("reads.py",), (), graph.BUILD, "data")
        with resolved_temp_dir() as root:
            _commit(root / "s", {"reads.py": "", "data/0.98.5a-RC7.json": "{}"})
            states = [self._rows({SALVOR: root / "s"}, edge, build=build)["rows"][0]["outcome"] for build in ("0.98.5a-RC7", "0.98.5a-RC10", None)]
        self.assertEqual(states, [graph.OK, graph.STALE, graph.UNPINNED])


class CommitPinTests(unittest.TestCase):
    def test_a_pinned_commit_may_lag_a_few_days_and_not_weeks(self) -> None:
        with resolved_temp_dir() as root:
            old, late = _commit(root / "p", {"a": "1"}, day=1), _commit(root / "p", {"a": "2"}, day=12)
            now = _commit(root / "p", {"a": "3"}, day=15)
            self.assertEqual([graph.commit_state(pin, root / "p", DAY_22)[0] for pin in (now, late, old)], [graph.OK, graph.BEHIND, graph.STALE])
            self.assertIn("2 commit(s) and 10 day(s) behind", graph.commit_state(old, root / "p", DAY_22)[1])

    def test_a_quiet_spell_before_the_first_new_commit_does_not_count(self) -> None:
        with resolved_temp_dir() as root:
            old = _commit(root / "p", {"a": "1"}, day=1)
            _commit(root / "p", {"a": "2"}, day=20)
            self.assertEqual(graph.commit_state(old, root / "p", DAY_22)[0], graph.BEHIND)

    def test_a_commit_the_producer_lacks_and_one_from_another_branch_are_stale(self) -> None:
        with resolved_temp_dir() as root:
            first = _commit(root / "p", {"a": "1"})
            _git(root / "p", "checkout", "-q", "-b", "side")
            side = _commit(root / "p", {"a": "side"})
            _git(root / "p", "checkout", "-q", "-B", "main", first)
            _commit(root / "p", {"a": "2"})
            for pin in ("f" * 40, side, "main"):
                self.assertEqual(graph.commit_state(pin, root / "p")[0], graph.STALE, pin)

    def test_a_checkout_without_history_cannot_judge_it(self) -> None:
        with resolved_temp_dir() as root:
            old = _commit(root / "p", {"a": "1"})
            _commit(root / "p", {"a": "2"})
            _git(root, "clone", "-q", "--depth", "1", (root / "p").as_uri(), str(root / "shallow"))
            self.assertEqual(graph.commit_state(old, root / "shallow")[0], graph.INACCESSIBLE)


class DownstreamTests(unittest.TestCase):
    EDGES = tuple(Edge(f"{a}{b}", a, b, (), (), (f"t{b}",)) for a, b in ("AB", "BC", "CD", "BA", "XY"))

    def test_consumers_are_found_through_others_once_and_not_the_start(self) -> None:
        rows = graph.affected("A", self.EDGES)
        self.assertEqual([("".join(row["way"]), row["direct"]) for row in rows], [("AB", True), ("ABC", False), ("ABCD", False)])
        self.assertEqual(rows[-1]["tests"], ["tD"])
        self.assertEqual(graph.affected("Y", self.EDGES), [])

    def test_two_things_used_from_one_producer_are_both_listed(self) -> None:
        self.assertEqual([row["what"] for row in graph.affected(BRIDGEFORGE) if row["consumer"] == SALVOR], ["gene contract", "save reader and live runner (Python code)",
                         "in-game probe, built with `-m bridgeforge build-probe-mod`"])

    def test_a_change_in_spw_reaches_salvor_only_through_bridgeforge(self) -> None:
        ways = {tuple(row["way"]) for row in graph.affected(SPW) if row["consumer"] == SALVOR}
        self.assertEqual(ways, {(SPW, BRIDGEFORGE, SALVOR)})

    def test_cycles_are_the_groups_that_reach_each_other(self) -> None:
        self.assertEqual(graph.cycles({(edge.producer, edge.consumer) for edge in self.EDGES}), [["A", "B"]])
        self.assertEqual(graph.cycles({("A", "B"), ("B", "C")}), [])

    def test_pinned_commits_that_wait_for_each_other_are_a_fault(self) -> None:
        edges = tuple(Edge("code", a, b, (), (), (), graph.COMMIT, "x.pin") for a, b in ((SALVOR, SPW), (SPW, SALVOR)))
        result = graph.check({SALVOR: None, SPW: None}, DIGEST, None, edges)
        self.assertIn(graph.CYCLE, {row["outcome"] for row in result["rows"]})
        self.assertEqual(graph.exit_code(result), 1)


class CommandTests(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, str]:
        from bridgeforge.cli import main

        with contextlib.redirect_stdout(io.StringIO()) as out:
            return main(["suite-graph", *args]), out.getvalue()

    def test_affected_needs_no_network(self) -> None:
        with mock.patch.object(graph, "fetch_all", side_effect=AssertionError("fetched")):
            code, text = self._run("--affected", "salvor")
            self.assertEqual((code, text), (0, "No project uses Project-Salvor.\n"))
            rows = json.loads(self._run("--affected", "RevenantLib", "--json")[1])["affected"]
        self.assertEqual((rows[0]["consumer"], rows[0]["direct"]), (BRIDGEFORGE, True))

    def test_unread_projects_give_2_or_0_when_allowed(self) -> None:
        def nothing(_repo: str, _folder: Path) -> str:
            raise Inaccessible("no")

        with resolved_temp_dir() as root:
            _commit(root / "here", {"a.py": ""})
            with contextlib.redirect_stderr(io.StringIO()) as said:
                folders = graph.fetch_all(root, root / "here", nothing)
            self.assertIn(f"{SPW}: no", said.getvalue())
            self.assertEqual([repo for repo, folder in folders.items() if folder], [BRIDGEFORGE])
            with mock.patch.object(graph, "fetch_all", return_value={**folders, BRIDGEFORGE: None}):
                self.assertEqual((self._run()[0], self._run("--allow-unchecked")[0]), (2, 0))
            broken = {"rows": [{"producer": SPW, "consumer": BRIDGEFORGE, "what": "w", "outcome": graph.MISSING, "detail": "d"}], "use_each_other": [], "no_links": []}
            with mock.patch.object(graph, "fetch_all", return_value={}), mock.patch.object(graph, "check", return_value=broken):
                self.assertEqual(self._run("--allow-unchecked")[0], 1)


if __name__ == "__main__":
    unittest.main()

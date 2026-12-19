"""ROADMAP-3 item 104.2: each repository lint and parser, run over the repository's current files, still matches them.

On 2026-12-18 `roadmap_lint.HEADER` was found to match 8 of ROADMAP-3's 298 items: it was written for pages 1-2's `NN. **Title**`
form, and ROADMAP-3 writes `**NN. Title.**` and column-0 `- NN.M ...`. Its Done-evidence ratchet passed because it checked
nothing there, and the joined text of all pages still gave it 336 items, so a whole-text count hid the gap. These tests count
per file, cross-check one parser against another, and fail when a pattern matches nothing or implausibly little.

Decision on the Done-evidence check (104.2, evidence 2026-12-18): it now reads ROADMAP-3's forms too (`roadmap_lint._header`
reuses `roadmap_status.TOP` and `SUB`, so the two parsers share one grammar). Extending it found 15 Done sub-items of ROADMAP-3
whose text names no test, live id or docs/ file (89.12, 90.1-90.3, 91.1-91.3, 92.2, 92.7, 92.15, 92.38, 98.1, 98.2, 98.5, and
100.1 and 100.7 once #288 brought item 100 in); they
joined `tests/roadmap_lint_baseline.json` once, as widened coverage rather than new debt, and the baseline only shrinks from
there. Not covered, deliberately: an item finished only by its `Status: DONE` line (no `**Done` in its header). On #300's
converted copy that is 75 items, 21 of them without evidence (100.4, 98.14, 97.5, 96.0, 96.2, 93.19, 79.2, 103.1, 89.1, 89.6,
80.3, 80.5, 80.9, 78.1-78.8); reading a Status line as a Done claim belongs after #300 lands, with its own baseline.

`docs/RC8_BEHAVIOUR.md` has no parser in `bridgeforge/` (grep 2026-12-18: every mention is a citation in a comment), so its rows
are checked here directly: well-formed, unique ids, and every `RC8-NN` cited in code or tests names a row.

Baselines that already fail on a stale entry are not repeated here: `roadmap_lint_baseline` (test_roadmap_lint),
`roadmap_status_baseline` (test_roadmap_status), `safeio_baseline` (test_safeio_ratchet), `duplication_baseline`
(test_duplication_audit), `untested_checks_baseline` (test_checks_index), `fixers_api_baseline` (exact equality,
test_fixers_package) and `doc_tests` (test_ci_scope). `known_failures` is empty and names a test as unittest's FAIL line
does (a bare method name), so there is nothing to resolve. The rest are checked below. Nothing here writes or needs the network.
"""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path

from bridgeforge.roadmap_lint import DONE, items, roadmap_pages
from bridgeforge.roadmap_status import analyse, done_archive, lines_of, read_raw, segment

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
ACTIVE = ROOT / "ROADMAP-3.md"
BEHAVIOUR = ROOT / "docs" / "RC8_BEHAVIOUR.md"
# Measured 2026-12-18 (per file, with #300's converted copy for the active page): page 1 104 items, page 2 224, ROADMAP-3 306
# (289 + 60 after #300 moves finished items to docs/archive/ROADMAP-3-done.md), of which 70 (64 + 9) have `**Done` in the header;
# roadmap_status: 255 + 52 statusable, 17 + 10 top-level. `roadmap-archive-done` keeps moving finished items out, so ROADMAP-3's
# floors count the active page and its done archive together. They sit well below, so ordinary edits never trip them and a
# pattern that stops matching always does.
PAGE_FLOORS = {"ROADMAP.md": 90, "ROADMAP-2.md": 200, "ROADMAP-3.md": 200}
ACTIVE_DONE_FLOOR = 40
BEHAVIOUR_FLOOR = 60
ROW = re.compile(r"^\| (?P<id>RC8-\d{2,}) \| ")
CITED = re.compile(r"\bRC8-(\d{2,})\b")


def _text(path: Path) -> str:
    return read_raw(path).replace("\r\n", "\n")


def _active_and_archive() -> list[Path]:
    return [p for p in (ACTIVE, done_archive(ACTIVE)) if p.is_file()]


def _test_methods(module: str) -> set[str] | None:
    path = TESTS / f"{module}.py"
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return {f"{node.name}.{f.name}" for node in ast.walk(tree) if isinstance(node, ast.ClassDef) for f in node.body
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _module_exists(dotted: str) -> bool:
    path = ROOT.joinpath(*dotted.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


class RoadmapLintOnRealPagesTests(unittest.TestCase):
    def test_each_page_gives_the_done_evidence_lint_a_plausible_number_of_items(self) -> None:
        pages = roadmap_pages(ROOT / "ROADMAP.md")
        self.assertEqual([p.name for p in pages][:3], list(PAGE_FLOORS), "the paged roadmap is no longer pages 1-2 + ROADMAP-3")
        for page in pages:
            floor = PAGE_FLOORS.get(page.name)
            if floor is None:
                continue
            files = _active_and_archive() if page == ACTIVE else [page]
            with self.subTest(page=page.name):
                self.assertGreater(sum(len(items(_text(f))) for f in files), floor,
                                   "roadmap_lint.HEADER no longer matches this page's items")

    def test_every_item_roadmap_status_finds_is_an_item_of_the_done_evidence_lint(self) -> None:
        # One grammar, two readers: an id the Status parser sees but the evidence lint does not is unchecked for evidence.
        for path in _active_and_archive():
            with self.subTest(file=path.name):
                text = _text(path)
                lint_ids = {item["key"].split("|", 1)[0] for item in items(text)}
                status_ids = [item.id for item in segment(lines_of(text)) if item.kind != "pointer"]
                self.assertTrue(status_ids)
                self.assertEqual([i for i in status_ids if i not in lint_ids], [])

    def test_done_claims_on_the_active_page_are_seen(self) -> None:
        claimed = sum(1 for path in _active_and_archive() for item in items(_text(path))
                      if DONE.search(item["text"].split("\n", 1)[0]))
        self.assertGreater(claimed, ACTIVE_DONE_FLOOR, "the Done regex no longer recognises ROADMAP-3's `**Done <date>.**` headers")


class RoadmapStatusOnRealPageTests(unittest.TestCase):
    def test_the_active_page_parses_into_many_statusable_items(self) -> None:
        # Status lines arrive with #300; count items, not statuses, so this holds before and after it.
        found = [item for path in _active_and_archive() for item in analyse(read_raw(path))["items"]]
        self.assertGreater(len(found), 200)
        self.assertGreater(sum(1 for item in found if item.statusable), 200)
        self.assertGreater(sum(1 for item in found if item.kind == "top"), 15)


class BehaviourRegisterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [line for line in _text(BEHAVIOUR).splitlines() if line.startswith("| RC8-")]

    def test_every_row_has_an_id_a_fact_and_evidence(self) -> None:
        self.assertGreater(len(self.rows), BEHAVIOUR_FLOOR)
        for row in self.rows:
            with self.subTest(row=row[:12]):
                self.assertRegex(row, ROW)
                cells = [c.strip() for c in row.strip().strip("|").split(" | ")]
                # RC8-24 has no "Relied on by" cell; id, fact and evidence are what the register requires.
                self.assertIn(len(cells), (3, 4), row[:80])
                self.assertTrue(all(cells[:3]), row[:80])

    def test_ids_are_unique_and_every_cited_id_names_a_row(self) -> None:
        ids = [ROW.match(row).group("id") for row in self.rows if ROW.match(row)]
        self.assertEqual(sorted(i for i in set(ids) if ids.count(i) > 1), [], "two rows share an id (item 100.18)")
        cited: dict[str, set[str]] = {}
        for folder in ("bridgeforge", "tests"):
            for path in (ROOT / folder).rglob("*.py"):
                for m in CITED.finditer(path.read_text(encoding="utf-8-sig")):
                    cited.setdefault(f"RC8-{m.group(1)}", set()).add(path.relative_to(ROOT).as_posix())
        self.assertGreater(len(cited), 10)
        self.assertEqual({i: sorted(p) for i, p in cited.items() if i not in set(ids)}, {})


class BaselineEntriesResolveTests(unittest.TestCase):
    def test_each_slow_test_names_an_existing_test(self) -> None:
        tests = json.loads((TESTS / "slow_tests.json").read_text(encoding="utf-8"))["tests"]
        self.assertTrue(tests)
        stale = [t for t in tests if (_test_methods(t.split(".", 1)[0]) or set()).isdisjoint({t.split(".", 1)[1]})]
        self.assertEqual(stale, [], "remove these from tests/slow_tests.json")

    def test_each_timed_module_exists(self) -> None:
        modules = json.loads((TESTS / "module_timings.json").read_text(encoding="utf-8"))["modules"]
        self.assertGreater(len(modules), 100)
        self.assertEqual([m for m in modules if not (TESTS / f"{m}.py").is_file()], [], "refresh with tools/module-timings.py")

    def test_each_module_move_points_at_an_existing_module(self) -> None:
        moves = json.loads((TESTS / "refactor_module_moves.json").read_text(encoding="utf-8"))["moves"]
        self.assertGreater(len(moves), 50)
        self.assertEqual([new for new in moves.values() if not _module_exists(new)], [])


if __name__ == "__main__":
    unittest.main()

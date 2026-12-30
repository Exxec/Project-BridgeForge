"""`knowledge`: a find says how far it is proved, and a handoff's record is judged as it is now (ROADMAP-3 126.2)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from bridgeforge import failure_index as fi, knowledge as kn, suite_session as ss
from bridgeforge.cli import main
from bridgeforge.paths import DATA_ROOT_ENV, checkout_root
from tests import test_failure_index as made_there, test_roadmap_next as trees_there  # the modules: their test classes by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write

TARGET = "0.98.5a-RC10"
FACTS = """| Id | Fact | Evidence | Relied on by |
|---|---|---|---|
| RC8-01 | A lost wing is dropped. | Live on 0.98.5a-RC10, 2026-12-01. | `wing-check` |
| RC8-02 | A lost weapon is a Fatal (RC10-like, see RC8-10). | Live runs `a\\|b` (2026-09-27). | nothing yet |
"""
CLASSES = """| Bug class | Symptom | Root cause | Check | Test file | First mod hit |
| --- | --- | --- | --- | --- | --- |
| W-1 | A lost wing on RC9 | no row | `wing-check` | `tests/test_wing.py` | Alpha |
| W-2 | A lost sound | no row | `sound-check` | `tests/test_gone.py` | Beta |
"""


class KnowledgeTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.repo = trees_there.RoadmapNextTests().repository(self.root)
        _write(self.repo / kn.FACTS, FACTS)
        _write(self.repo / kn.REGISTRY, CLASSES)
        (self.repo / kn.FAILURES).mkdir(parents=True, exist_ok=True)
        _write(self.root / "data/bridgeforge-state/target.json", json.dumps({"build": TARGET, "core": str(self.root)}))
        _write(self.repo / "tests/test_wing.py", "class WingTests:\n    def test_lost(self):\n        pass\n")

    def failure(self, *, state: str = fi.VERIFIED, build: str = TARGET, test: str = "tests.test_wing.WingTests.test_lost") -> str:
        _write(self.root / "RUN.log", made_there.log_of("Wing [lost] not found"))
        path = fi.add(self.repo, fi.failures_in(self.root / "RUN.log")[0][0], cause="no row", remedy={"kind": fi.CODE, "what": "add the row", "commit": "0" * 40}, test=test, seen={"run": "R1", "build": build, "mods": {"alpha": "1.0"}})
        entry = json.loads(path.read_text(encoding="utf-8"))
        entry |= {"state": state, **({"verified": {"date": "2026-12-30", "how": "x", "of": fi.proved_of(entry)}} if state == fi.VERIFIED else {})}
        _write(path, json.dumps(entry))
        return entry["id"]

    def states(self, *words: str) -> list[tuple[str, str]]:
        return [(row["id"], row["state"]) for row in kn.find(kn.records(self.repo, TARGET), list(words))]

    def test_every_find_says_how_far_it_is_proved(self) -> None:
        name = self.failure()
        self.assertEqual(self.states("LOST", "wing"), [(name, kn.HOLDS), ("RC8-01", kn.NAMES_IT), ("W-1", kn.OTHER_BUILD)])
        self.assertEqual(self.states("weapon"), [("RC8-02", kn.OTHER_BUILD)])  # neither RC10-like nor RC8-10 names a build
        self.assertEqual(self.states("sound"), [("W-2", kn.STALE)])
        self.assertEqual(self.states("wing", "nothing"), [])
        _write(self.repo / kn.FACTS, FACTS + "|RC8-03 | a dragon | b | c\n")
        self.assertEqual(self.states("dragon"), [("RC8-03", kn.OTHER_BUILD)])  # a row the page shows, however it is spaced
        row = kn.named(kn.records(self.repo, TARGET), name.lower())
        self.assertIn("seen on 0.98.5a-RC10 with alpha 1.0", row["scope"])
        self.assertIn("Remedy (code): add the row", row["text"])

    def test_a_proof_that_does_not_fit_any_more_is_rejected(self) -> None:
        for changes, expected, why in (({"build": "0.98.5a-RC9"}, kn.OTHER_BUILD, ""), ({"state": fi.SUGGESTED}, kn.ONLY_SAID, "it is SUGGESTED"), ({"test": "tests.test_wing.WingTests.test_gone"}, kn.STALE, "is gone"),
                                       ({"test": "tests.test_none.T.test_x"}, kn.STALE, "is gone")):
            with self.subTest(changes):
                name = self.failure(**changes)
                row = kn.named(kn.records(self.repo, TARGET), name)
                self.assertEqual(row["state"], expected)
                self.assertIn(why, row["why"])
                (self.repo / fi.FOLDER / f"{name}.json").unlink()
        path = self.repo / fi.FOLDER / f"{self.failure()}.json"
        entry = json.loads(path.read_text(encoding="utf-8"))
        _write(path, json.dumps({**entry, "remedy": {**entry["remedy"], "what": "something else"}}))
        self.assertEqual(self.states("something else"), [(entry["id"], kn.STALE)])

    def test_a_damaged_source_is_no_empty_one(self) -> None:
        for name, text in ((kn.FACTS, FACTS + "| RC8-03 | no evidence |  | x |\n"), (kn.FACTS, FACTS + "| RC8-03 | a | b | c | d |\n"), (kn.FAILURES / "F-1.json", "{}"), (kn.FAILURES / "F-1.json", "{"),
                           (kn.FACTS, ""), (kn.FACTS, FACTS + "| `RC8-03` | a | b | c |\n"), (kn.FACTS, FACTS + " | RC8-03 | a | b | c |\n"), (kn.REGISTRY, ""),
                           (kn.REGISTRY, CLASSES + "| W-3 | a | b | c | d |\n"), (kn.REGISTRY, CLASSES + "| W-3 | a | b | c | d | e | f |\n")):
            with self.subTest(text[-20:]):
                before = (self.repo / name).read_text(encoding="utf-8") if (self.repo / name).is_file() else None
                _write(self.repo / name, text)
                with self.assertRaises(ValueError):
                    kn.records(self.repo, TARGET)
                self.assertEqual(self.run_it("wing")[0], 2)
                (self.repo / name).unlink() if before is None else _write(self.repo / name, before)

    def test_a_missing_folder_or_a_half_merged_test_is_said_and_not_a_crash(self) -> None:
        self.failure()
        _write(self.repo / "tests/test_wing.py", "<<<<<<< HEAD\n")
        code, said = self.run_it("wing")
        self.assertEqual(code, 2)
        self.assertIn("tests/test_wing.py is no Python", said)
        (self.repo / kn.FAILURES).rename(self.repo / "elsewhere")
        code, said = self.run_it("wing")
        self.assertEqual(code, 2)
        self.assertIn("failures.d is not there", said)

    def test_the_same_number_of_another_version_is_another_build(self) -> None:
        for text, expected in (("on 0.98.5a-RC10", kn.NAMES_IT), ("on RC10", kn.NAMES_IT), ("on 0.99a-RC10", kn.OTHER_BUILD), ("not reproduced on 0.98.5a-RC10", kn.OTHER_BUILD), ("Not seen on RC10, but later on RC10", kn.NAMES_IT)):
            with self.subTest(text):
                self.assertEqual(kn._by_build(text, TARGET)[0], expected)
        for text in ("on RC8", "on 0.98.5a-RC8", "on RC10"):
            self.assertEqual(kn._by_build(text, "0.99a-RC8")[0], kn.OTHER_BUILD)
        self.assertEqual(kn._by_build("on RC8", "0.98a-RC8")[0], kn.NAMES_IT)
        _write(self.repo / kn.FACTS, FACTS + "| RC8-03 | a dragon | read | `RC10` |\n")
        self.assertEqual(self.states("dragon"), [("RC8-03", kn.OTHER_BUILD)])  # who relies on it does not say where it was seen

    def test_a_message_is_found_as_the_game_wrote_it_and_a_field_name_is_no_text(self) -> None:
        name = self.failure()
        path = self.repo / kn.FAILURES / f"{name}.json"
        entry = json.loads(path.read_text(encoding="utf-8"))
        _write(path, json.dumps({**entry, "cause": 'JSONObject["logo"] not found'}))
        self.assertEqual(self.states('JSONObject["logo"]', "found"), [(name, kn.HOLDS)])
        self.assertEqual(self.states("schema_version"), [])
        self.assertEqual(self.states("alpha", "1.0", "wing"), [(name, kn.HOLDS)])
        self.assertEqual(self.states("a|b"), [("RC8-02", kn.OTHER_BUILD)])

    def test_the_record_that_is_named_decides_and_not_one_that_mentions_it(self) -> None:
        _write(self.repo / kn.FACTS, FACTS + "| RC8-10 | rests on RC8-02 | seen on RC10 | x |\n| RC8-101 | " + "x" * 700 + " | seen on RC10, by javap only | x |\n")
        _write(self.repo / kn.REGISTRY, CLASSES + "| W-3 / W-4 | two | b | c | d | e |\n")
        self.assertEqual([one[0] for one in self.states("RC8-02")], ["RC8-02", "RC8-10"])
        self.assertEqual(self.run_it("RC8-02")[0], 1)
        self.assertEqual(self.run_it("rests")[0], kn.READ_IT)
        self.assertNotIn("RC8-101", [one[0] for one in self.states("RC8-10")])
        self.assertEqual(kn.named(kn.records(self.repo, TARGET), "w-4")["id"], "W-3")
        code, said = self.run_it("RC8-101")
        self.assertEqual(code, kn.READ_IT)
        self.assertIn("by javap only", said)  # what has to be read is not cut
        self.assertIn("cut here, read docs/RC8_BEHAVIOUR.md:", kn.compared(kn.records(self.repo, TARGET), {"id": "RC8-101", "hash": "x"}))

    def test_an_unreadable_note_hides_nothing_and_is_named(self) -> None:
        for text in ("{", "{}"):
            _write(self.root / "data/bridgeforge-state" / ss.FOLDER / "20260101T000000Z.json", text)
            code, said = self.run_it("wing")
            self.assertEqual(code, 2)
            self.assertIn("RC8-01", said)
            self.assertIn("20260101T000000Z.json", said)

    def run_it(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.dict(os.environ, {DATA_ROOT_ENV: str(self.root / "data")}):
            return main([*words, "--repo", str(self.repo)] if words[0].startswith("suite-") else ["knowledge", *words, "--repo", str(self.repo)]), out.getvalue()

    def test_the_command_counts_only_what_holds_and_a_note_is_no_proof(self) -> None:
        self.assertEqual(self.run_it("wing")[0], kn.READ_IT)
        self.failure()
        self.assertEqual(self.run_it("wing")[0], 0)
        self.assertEqual(self.run_it("lost weapon")[0], 1)
        self.assertEqual(self.run_it("")[0], 2)
        code, said = self.run_it("dragon")
        self.assertEqual((code, said), (1, "0 find(s): nothing is on file, which is no proof that it is new\n"))
        self.run_it("suite-finish", "--next", "tame the dragon")
        code, said = self.run_it("dragon")
        self.assertEqual(code, 1)
        self.assertIn(kn.ONLY_SAID, said)
        self.assertIn("on this machine only", said)
        self.assertEqual([row["kind"] for row in json.loads(self.run_it("dragon", "--json")[1])["found"]], ["handoff"])
        _write(self.repo / kn.FACTS, FACTS + "".join(f"| RC8-{n} | wing {n} | seen | x |\n" for n in range(20, 30)))
        self.assertIn("5 not shown (--all)", self.run_it("wing")[1])
        self.assertNotIn("not shown", self.run_it("wing", "--all")[1])
        self.assertEqual(self.run_it("wing", "--build", "0.99a-RC1")[0], 1)
        (self.root / "data/bridgeforge-state/target.json").unlink()
        self.assertIn("no target build is set", self.run_it("wing")[1])
        self.assertEqual(self.run_it("wing")[0], 2)
        _write(self.root / "data/bridgeforge-state/target.json", "{")
        self.assertEqual(self.run_it("wing")[0], 2)

    def test_a_handoffs_record_is_judged_as_it_is_now(self) -> None:
        name = self.failure()
        for wrong in ("RC8-99", "W"):
            self.assertEqual(self.run_it("suite-finish", "--next", "go on", "--known", wrong)[0], 2)
        self.assertEqual(self.run_it("suite-finish", "--next", "go on", "--known", name, "--known", "RC8-01")[0], 1)
        code, said = self.run_it("suite-finish", "--next", "go on", "--known", name, "--known", "RC8-01")  # once: a second one in the same second is refused
        self.assertEqual(code, 1)
        self.assertIn(f"known: {kn.NAMES_IT}", said)
        note = ss.newest(self.root / "data" / "bridgeforge-state")
        assert note is not None

        def lines() -> list[str]:
            with mock.patch.dict(os.environ, {DATA_ROOT_ENV: str(self.root / "data")}):
                return ss._known_lines(self.repo, note[1]["known"], unread)

        unread: list[str] = []
        for line, start in zip(lines(), (f"  known: {kn.HOLDS} {name} (", f"  known: {kn.NAMES_IT} RC8-01 ("), strict=True):
            self.assertTrue(line.startswith(start), line)
        self.assertNotIn("changed since", "".join(lines()))
        with mock.patch.dict(os.environ, {DATA_ROOT_ENV: str(self.root / "data")}):
            self.assertIn(lines()[0], ss._handoff_lines(self.repo, self.root / "data" / "bridgeforge-state", unread))
        self.assertTrue(ss._is_note(note[1]))
        for bad in (["RC8-01"], [{"id": "RC8-01"}], "RC8-01"):
            self.assertFalse(ss._is_note({**note[1], "known": bad}))
        _write(self.repo / kn.FACTS, FACTS.replace("A lost wing is dropped", "A lost wing is kept"))
        self.assertIn("changed since", lines()[1])
        path = self.repo / fi.FOLDER / f"{name}.json"
        entry = json.loads(path.read_text(encoding="utf-8"))
        _write(path, json.dumps({**entry, "cause": "quite another"}))
        self.assertIn("changed since", lines()[0])
        self.assertIn(kn.HOLDS, lines()[0])
        _write(path, json.dumps({**entry, "remedy": {**entry["remedy"], "what": "something else"}}))
        _write(self.repo / kn.FACTS, FACTS.replace("| RC8-01 |", "| RC8-77 |"))
        first, second = lines()
        self.assertIn(kn.STALE, first)
        self.assertIn("it was changed since: read it again", first)
        self.assertIn("NOT USABLE RC8-01: no records are called RC8-01", second)
        _write(path, "{")
        self.assertEqual(lines(), [])
        self.assertIn("could not be read", unread[0])

    def test_this_repositorys_own_records_can_be_read_and_are_told_apart(self) -> None:
        rows = kn.records(checkout_root(), TARGET)
        self.assertGreater(len(rows), 150)
        self.assertEqual(len({row["id"] for row in rows}), len(rows))
        self.assertEqual([row["id"] for row in rows if row["state"] == kn.STALE], [])


if __name__ == "__main__":
    unittest.main()

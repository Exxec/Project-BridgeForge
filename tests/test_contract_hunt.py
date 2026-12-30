"""`contract-hunt`: the side, the commit and the readers of a broken contract (ROADMAP-3 123.3)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import contract_check
from bridgeforge import contract_hunt as ch
from bridgeforge.cli import main
from bridgeforge.suite_graph import BRIDGEFORGE, SUITE
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
SPW = "Exxec/SPW"
FITS, BREAKS = {"outcome": "OK", "detail": "fine"}, {"outcome": "BROKEN", "detail": "mods[a].samples: read None"}
OURS, THEIRS = [f"b{n}" for n in range(8)], [f"o{n}" for n in range(8)]
# The check as an old commit of BridgeForge holds it: LIMIT is what its reader accepts, and the other project's file says what it writes.
CHECK = '''from pathlib import Path
class Inaccessible(Exception):
    pass
def check(fetch, here, work):
    commit = fetch("Exxec/SPW", work / "SPW")
    said = (work / "SPW" / "format.txt").read_text().strip()
    fits = said in READS
    return [{"contract": "spw-performance", "repo": "Exxec/SPW", "commit": commit, "outcome": "OK" if fits else "BROKEN", "detail": "fits" if fits else f"format {said} is not read"}]
'''


class HuntTests(unittest.TestCase):
    def hunt(self, breaks, runs: int = 40, good: ch.Pair = ("b0", "o0"), bad: ch.Pair = ("b7", "o7"), other=None) -> dict:
        self.asked: list[ch.Pair] = []

        def ask(pair: ch.Pair) -> dict:
            self.asked.append(pair)
            where = int(pair[0][1:]), int(pair[1][1:])
            return (other or {}).get(pair) or (BREAKS if breaks(*where) else FITS)

        return ch.hunt(good, bad, (lambda: OURS, lambda: THEIRS), ask, runs)

    def test_the_side_and_the_commit_are_named_for_every_place(self) -> None:
        for first in range(1, 8):
            for side in (0, 1):
                with self.subTest(first=first, side=side):
                    found = self.hunt(lambda *at, first=first, side=side: at[side] >= first)
                    self.assertEqual((found["stop"], found["how"]), ("FOUND", ch.ALONE))
                    self.assertEqual([(one["side"], one["first_bad"], one["held"]) for one in found["guilty"]], [(side, (OURS, THEIRS)[side][first], ("o0", "b0")[side])])
                    self.assertEqual(len(self.asked) - len(set(self.asked)), 2)  # only the two decisive pairs are run twice

    def test_a_fault_that_takes_both_sides_names_both_commits(self) -> None:
        found = self.hunt(lambda ours, theirs: ours >= 3 and theirs >= 5)
        self.assertEqual((found["stop"], found["how"], [(one["side"], one["first_bad"]) for one in found["guilty"]]), ("FOUND", ch.TOGETHER, [(0, "b3"), (1, "o5")]))

    def test_two_sides_that_each_break_it_are_both_named(self) -> None:
        found = self.hunt(lambda ours, theirs: ours >= 3 or theirs >= 5)
        self.assertEqual([(one["side"], one["first_bad"]) for one in found["guilty"]], [(0, "b3"), (1, "o5")])

    def test_only_one_project_moved(self) -> None:
        found = self.hunt(lambda _ours, theirs: theirs >= 5, good=("b7", "o0"))
        self.assertEqual([(one["side"], one["first_bad"]) for one in found["guilty"]], [(1, "o5")])

    def test_what_is_not_clear_names_no_commit(self) -> None:
        nothing, elsewhere = {"outcome": "NOT_RUN", "detail": "skipped"}, {"outcome": "BROKEN", "detail": "another fault"}
        ours = lambda at, _theirs: at >= 3  # noqa: E731
        for name, kwargs, stop in (("the new pair fits", {"breaks": lambda *_at: False}, "ENDS"), ("the old pair is broken too", {"breaks": lambda *_at: True}, "ENDS"),
                                   ("next to the fault no answer", {"breaks": ours, "other": {("b2", "o0"): nothing, ("b3", "o0"): elsewhere}}, "UNRESOLVED"),
                                   ("neither side can be tried alone", {"breaks": ours, "other": {("b7", "o0"): nothing, ("b0", "o7"): nothing}}, "UNRESOLVED"), ("no runs left", {"breaks": ours, "runs": 5}, "BUDGET")):
            with self.subTest(name):
                found = self.hunt(**kwargs)
                self.assertEqual(found["stop"], stop, found)
                self.assertFalse([one for one in found["guilty"] if one["first_bad"]])
        around = self.hunt(ours, other={("b4", "o0"): elsewhere, ("b5", "o0"): nothing})
        self.assertEqual((around["stop"], around["guilty"][0]["first_bad"]), ("FOUND", "b3"))

    def test_a_fault_that_does_not_come_every_time_is_not_named(self) -> None:
        seen: set[ch.Pair] = set()

        def ask(pair: ch.Pair) -> dict:
            again = pair in seen
            seen.add(pair)
            return FITS if again or int(pair[0][1:]) < 3 else BREAKS

        found = ch.hunt(("b0", "o0"), ("b7", "o7"), (lambda: OURS, lambda: THEIRS), ask)
        self.assertEqual(found["stop"], "CHANGED")
        self.assertIn("does not come every time", found["why"])

    def test_the_fault_is_told_without_what_differs_per_commit(self) -> None:
        drift = "it pins another contract; first difference: {}; its reader rejects the current contract: FAIL: test_x (a.B)"
        self.assertEqual(ch.signature(drift.format("a.json /x (new)")), ch.signature(drift.format("b.json (new)")))
        self.assertEqual(ch.signature("commit 0123456789abcdef"), "commit #")

    def test_the_other_sides_and_the_readers_are_those_of_contract_check_and_the_graph(self) -> None:
        self.assertEqual(ch.OTHER_SIDES, {"spw-performance": (contract_check.SPW,), "bridgeforge-gene": tuple(sorted(consumer.repo for consumer in contract_check.GENE_CONSUMERS))})
        readers = {row["consumer"]: row["way"] for row in ch.readers_of("spw-performance", SPW)}
        self.assertEqual(readers[BRIDGEFORGE], [SPW, BRIDGEFORGE])
        self.assertEqual(readers["Exxec/Project-Salvor"][:2], [SPW, BRIDGEFORGE])
        self.assertLessEqual(set(ch.OTHER_SIDES["bridgeforge-gene"]), {row["consumer"] for row in ch.readers_of("bridgeforge-gene", BRIDGEFORGE)})
        self.assertLessEqual(set(readers), set(SUITE))


class CommandTests(unittest.TestCase):
    """Two real repositories: the other project writes format 2 from its third commit on, and BridgeForge reads only format 1."""

    def _projects(self, root: Path) -> dict[str, list[str]]:
        commits: dict[str, list[str]] = {}
        steps = {"ours": [{"bridgeforge/__init__.py": "", "bridgeforge/contract_check.py": "READS = ['1']\n" + CHECK}, {"other.txt": "1"}],
                 "theirs": [{"format.txt": "1\n"}, {"a.txt": "1"}, {"format.txt": "2\n"}, {"a.txt": "2"}]}
        for name, changes in steps.items():
            git(root, "init", "-q", "-b", "main", str(root / name))
            for number, files in enumerate(changes):
                for path, text in files.items():
                    _write(root / name / path, text)
                git(root / name, "add", "-A")
                git(root / name, "commit", "-qm", f"{name} change {number}")
                commits.setdefault(name, []).append(git(root / name, "rev-parse", "HEAD").strip())
        return commits

    def _run(self, root: Path, *more: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["contract-hunt", "spw-performance", SPW, "--from", f"Project-BridgeForge={root / 'ours'}", "--from", f"SPW={root / 'theirs'}", "--to", str(root / "out"), *more])
        return code, out.getvalue()

    def test_the_commit_is_found_and_the_report_can_be_replayed(self) -> None:
        with resolved_temp_dir() as root:
            made = self._projects(root)
            ours, theirs = made["ours"], made["theirs"]
            code, text = self._run(root, "--good", ours[0], theirs[0])
            self.assertEqual(code, 0, text)
            self.assertIn(f"SPW {theirs[2][:12]} theirs change 2", text)
            self.assertIn("the fault: format 2 is not read", text)
            self.assertIn("SPW -> Project-BridgeForge: tests/test_spw_bridge.py", text)
            report = next((root / "out").glob("*.json"))
            self.assertEqual(self._run(root, "--replay", str(report))[0], 0)
            told = json.loads(report.read_text(encoding="utf-8"))
            told["guilty"][0]["first_bad"] = theirs[1]
            _write(root / "wrong.json", json.dumps(told))
            code, text = self._run(root, "--replay", str(root / "wrong.json"))
            self.assertEqual(code, 1)
            self.assertIn("the report says FAILED", text)
            for wrong in (("--good", ours[0], "nothing"), ("--good", "main", "main"), ("--replay", str(root / "none.json")), ("--from", "elsewhere=x")):
                with self.subTest(wrong):
                    self.assertEqual(self._run(root, *wrong)[0], 2)

    def test_a_used_up_budget_goes_on_from_there_and_the_named_pairs_are_seen_again(self) -> None:
        with resolved_temp_dir() as root:
            made = self._projects(root)
            first = ("--good", made["ours"][0], made["theirs"][0], "--runs", "4")  # the four pairs that say which side it is
            code, text = self._run(root, *first)
            self.assertEqual((code, text.count("[")), (1, 4), text)
            self.assertIn("BUDGET", text)
            code, text = self._run(root, *first)
            self.assertEqual((code, text.count("[")), (0, 4), text)  # two new ones, and the two decisive pairs once more
            self.assertFalse(list((root / "out").glob("*.partial.jsonl")))

    def test_the_last_pair_that_fitted_is_where_it_starts(self) -> None:
        with resolved_temp_dir() as root:
            made = self._projects(root)
            row = {"contract": "spw-performance", "repo": SPW, "bridgeforge_commit": made["ours"][0], "commit": made["theirs"][0], "outcome": "OK"}
            state = root / "state"
            state.mkdir()
            self.assertEqual(ch.remember([row], state, clean=False), [])
            with mock.patch("bridgeforge.paths.state_dir", return_value=state):
                self.assertIn("no pair that fitted is on record", self._run(root)[1])
                self.assertEqual(ch.remember([row, {**row, "repo": "x", "outcome": "BROKEN"}], state, clean=True), [f"spw-performance {SPW}"])
                code, text = self._run(root)
                self.assertEqual(code, 0, text)
                ch.remember([{**row, "commit": made["theirs"][3], "outcome": "BROKEN"}], state, clean=True)
                self.assertEqual(ch.last_good("spw-performance", SPW, state), (made["ours"][0], made["theirs"][0]))


if __name__ == "__main__":
    unittest.main()

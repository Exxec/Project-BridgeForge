"""ROADMAP-3 112.2: a set is called minimal only when it fails and no optional mod of it can go; a library stays as long as a mod needs it."""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import boot_test
from bridgeforge.cli import main
from bridgeforge.mod_set_minimize import error_text, minimize, without
from bridgeforge.suite_bisect import FAILED, FLAKY, OTHER_FAILURE, PASSED
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

IDS = list("abcdefghij")


class SearchTests(unittest.TestCase):
    def _minimize(self, fails, *, needs: dict[str, str] | None = None, keep: str = "", runs: int = 999, repeat: int = 1, ids: list[str] = IDS) -> dict:
        self.asked: list[str] = []
        links = {mod: frozenset((needs or {}).get(mod, "")) for mod in ids}

        def test(key: str, _code: object) -> dict:
            mods = set(json.loads(key))
            self.assertEqual([mod for mod in mods if links[mod] - mods], [], "a mod was tested without what it needs")
            self.assertLessEqual(set(keep), mods)
            self.asked.append("".join(json.loads(key)))
            word = fails(mods)
            return {"mods": sorted(mods), "outcome": word if isinstance(word, str) else FAILED if word else PASSED, "runs": repeat, "exit": 1, "said": ""}
        return minimize(ids, links, keep, test, runs=runs, repeat=repeat, again=test)

    def test_every_pair_that_fails_only_together_is_found(self) -> None:
        for pair in itertools.combinations(IDS, 2):
            found = self._minimize(lambda mods, pair=pair: set(pair) <= mods)
            self.assertEqual((found["stop"], found["mods"], found["optional"]), ("MINIMAL", list(pair), list(pair)))
            for one in pair:
                self.assertIn(pair[0] if one == pair[1] else pair[1], self.asked, "each half was tested alone")
            self.assertEqual(len(self.asked), len(set(self.asked)))
            self.assertLess(len(self.asked), 40)

    def test_libraries_stay_and_go_with_the_mods_that_need_them(self) -> None:
        found = self._minimize(lambda mods: {"a", "j"} <= mods, needs={"a": "e", "e": "f", "b": "e"})
        self.assertEqual((found["stop"], found["mods"]), ("MINIMAL", ["a", "e", "f", "j"]))
        self.assertEqual(without("abef", "f", {"a": frozenset("e"), "e": frozenset("f"), "b": frozenset(), "f": frozenset()}), {"b"})
        self.assertEqual(without("ab", "a", {"a": frozenset("b"), "b": frozenset("a")}), set())  # two that need each other

    def test_what_is_kept_is_never_taken_out(self) -> None:
        found = self._minimize(lambda mods: {"c"} <= mods, keep="h", needs={"h": "g"})
        self.assertEqual((found["stop"], found["mods"], found["optional"]), ("MINIMAL", ["c", "g", "h"], ["c"]))
        found = self._minimize(lambda mods: True)
        self.assertEqual((found["stop"], found["mods"], len(self.asked)), ("MINIMAL", [], 2))

    def test_a_mod_needed_only_beside_another_goes_too(self) -> None:
        # without `a` alone it passes; with `j` gone as well it fails again
        found = self._minimize(lambda mods: "e" in mods and ("a" in mods or "j" not in mods))
        self.assertEqual((found["stop"], found["mods"]), ("MINIMAL", ["e"]))
        # here only the round of single mods takes `d` out, and `a` can go in the round after it
        found = self._minimize(lambda mods: {"b", "c"} <= mods and ("a" in mods or "d" not in mods), ids=list("abcd"))
        self.assertEqual((found["stop"], found["mods"]), ("MINIMAL", ["b", "c"]))

    def test_another_failure_takes_nothing_out_and_leaves_it_open(self) -> None:
        for word in (OTHER_FAILURE, FLAKY):
            found = self._minimize(lambda mods, word=word: True if {"b", "g"} <= mods else word if "b" in mods else False)
            self.assertEqual((found["stop"], found["mods"], found["undecided"]), ("UNRESOLVED", ["b", "g"], ["g"]))
        self.assertEqual(self._minimize(lambda mods: FLAKY)["stop"], "ENDS")
        self.assertEqual(self._minimize(lambda mods: False)["mods"], IDS)

    def test_a_used_up_budget_names_the_smallest_set_seen_to_fail(self) -> None:
        for runs in range(1, 40, 3):
            found = self._minimize(lambda mods: {"b", "i"} <= mods, runs=runs, repeat=2)
            self.assertLessEqual(found["runs"], runs)
            self.assertLessEqual({"b", "i"}, set(found["mods"]))
            self.assertEqual(found["stop"] == "MINIMAL", len(found["mods"]) == 2 and found["stop"] != "BUDGET")
        self.assertEqual(self._minimize(lambda mods: True, runs=1, repeat=2)["why"], "not even the full set could be tested")


class CommandTests(unittest.TestCase):
    """Six mods in a folder; two of them fail together, one of which needs a library."""

    def setUp(self) -> None:
        self.root = self.enterContext(resolved_temp_dir())
        self.mods = self.root / "mods"
        for mod, needs in {"alpha": ["lib"], "beta": [], "gamma": ["lib", "absent"], "delta": [], "epsilon": [], "lib": []}.items():
            _write(self.mods / f"folder {mod}" / "mod_info.json", json.dumps({"id": mod, "dependencies": [{"id": other} for other in needs]}))
        _write(self.mods / "enabled_mods.json", json.dumps({"enabledMods": ["alpha", "beta", "gamma", "delta", "epsilon", "lib"]}))
        _write(self.root / "check.py", "import json, sys\nfrom pathlib import Path\nmods = set(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['enabledMods'])\n"
                                       "Path(sys.argv[1]).write_text('spoiled')\n"
                                       "if {'alpha', 'delta'} <= mods: print('same id twice'); sys.exit(3)\nif 'alpha' in mods and 'epsilon' not in mods: print('something else'); sys.exit(3)\n")
        self.run_it = f'"{sys.executable}" "{self.root / "check.py"}" {{enabled}}'

    def _main(self, *more: str, mods: Path | None = None) -> tuple[int, str, str]:
        with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()) as errors:
            code = main(["minimize-mods", str(mods or self.mods), "--to", str(self.root / "out"), "--repeat", "1", *more])
        return code, said.getvalue(), errors.getvalue()

    def _files(self) -> dict[str, bytes]:
        return {str(path): path.read_bytes() for path in sorted(self.mods.rglob("*")) if path.is_file()}

    def test_the_pair_is_named_with_its_library_and_the_mods_are_only_read(self) -> None:
        before = self._files()
        code, said, errors = self._main("--run", self.run_it, "--match", "same id", "--keep", "epsilon")
        self.assertEqual((code, self._files()), (0, before), said + errors)
        self.assertIn("4 of 6 mods still fail: alpha, delta, epsilon, lib\nkept by --keep: epsilon\nthe failure: exit code 3 with same id\n", said)
        self.assertIn("note: gamma declares absent, which is not enabled", said)
        self.assertIn(" 6 mods: FAILED (", errors)
        [kept] = (self.root / "out").iterdir()  # the result; the checkpoint is gone
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8"))["optional"], ["alpha", "delta", "lib"])

    def test_another_failure_with_the_same_exit_code_is_not_taken_for_it(self) -> None:
        code, said, _errors = self._main("--run", self.run_it, "--match", "same id")
        self.assertEqual((code, said.split(":")[0]), (1, "UNRESOLVED"))
        self.assertIn("without these the failure was neither seen nor gone: delta", said)

    def test_a_used_up_budget_goes_on_unless_a_mod_changed(self) -> None:
        more = ("--run", self.run_it, "--match", "same id", "--keep", "epsilon", "--runs", "3")
        code, said, _errors = self._main(*more)
        self.assertEqual((code, said.split(":")[0]), (1, "BUDGET"))
        self.assertEqual(self._main(*more)[2].count("(from checkpoint)"), 3)
        _write(self.mods / "folder beta" / "data" / "new.csv", "a")
        self.assertEqual(self._main(*more)[2].count("(from checkpoint)"), 0)
        self.assertEqual(self._main(*more)[2].count("(from checkpoint)"), 3)
        _write(self.root / "check.py", (self.root / "check.py").read_text(encoding="utf-8") + "\n")  # the test itself changed
        self.assertEqual(self._main(*more)[2].count("(from checkpoint)"), 0)

    def test_what_cannot_be_asked_is_refused(self) -> None:
        other = self.root / "other"
        _write(other / "enabled_mods.json", '{"enabledMods": ["alpha"]}')
        for said, more, mods in (("must hold {enabled}", ("--run", "x", "--match", "x"), None), ("needs --match", ("--run", self.run_it), None), ("--match: ", ("--run", self.run_it, "--match", "("), None),
                                 ("names what is not enabled: zeta", ("--run", self.run_it, "--match", "x", "--keep", "zeta"), None), ("above 0", ("--run", self.run_it, "--match", "x", "--runs", "0"), None),
                                 ("--repeat or more", ("--run", self.run_it, "--match", "x", "--repeat", "3", "--runs", "2"), None), ("go with --boot", ("--run", self.run_it, "--match", "x", "--bat", "y.bat"), None), ("--match goes with --run", ("--boot", "--match", "x"), None),
                                 ("not in", ("--run", self.run_it, "--match", "x"), other), ("own mods folder", ("--boot",), other), ("is no folder", ("--boot",), self.root / "none")):
            with self.subTest(said=said):
                code, _out, errors = self._main(*more, mods=mods)
                self.assertEqual(code, 2)
                self.assertIn(said, errors)
        _write(self.mods / "copy" / "mod_info.json", '{"id": "beta"}')
        self.assertIn("two folders hold the mod beta", self._main("--run", self.run_it, "--match", "x")[2])
        self.assertFalse((self.root / "out").exists())

    def _boots(self, answer, *more: str) -> tuple[int, str, str]:
        with mock.patch.object(boot_test, "run_boot_test", side_effect=lambda rig, mods, **_more: answer(set(mods))) as started:
                result = self._main("--boot", *more)
        self.assertLessEqual({call.args[0] for call in started.call_args_list}, {self.root})
        return result

    def test_a_start_is_judged_by_its_error_text(self) -> None:
        def boot(mods: set[str]) -> dict:
            if {"alpha", "beta"} <= mods:
                return {"status": "FAIL", "reason": "exited", "triage": {"fatal": [{"message": "noise"}, {"message": f"Duplicate hull @{len(mods):04x}", "level": "DIALOG"}, {"message": "later"}]}}
            return {"status": "PASS", "reason": "menu", "triage": {"fatal": []}}
        code, said, errors = self._boots(boot)
        self.assertEqual(code, 0, said + errors)
        self.assertIn("3 of 6 mods still fail: alpha, beta, lib\nthe failure: Duplicate hull *\n", said)

    def test_a_start_that_shows_no_error_or_never_happened_is_no_answer(self) -> None:
        logged = [{"message": "version checker: uncaught exception", "level": "ERROR"}]  # it did not stop the game
        for triage in ({"fatal": []}, {"fatal": logged}, {"fatal": [{"message": "Fatal: x", "level": "DIALOG"}], "unknown_dialogs": [{"title": "Odd", "message": "what is this"}]}):
            silent = {"status": "SUSPECT_FATAL_DIALOG", "reason": "no menu", "triage": triage}
            self.assertIn("ENDS: the full set is TIMED_OUT", self._boots(lambda mods, silent=silent: silent)[1])
        [kept] = (self.root / "out").iterdir()
        self.assertIn("Odd: what is this", json.loads(kept.read_text(encoding="utf-8"))["tested"][0]["said"])
        for status in ("REFUSED", boot_test.LAUNCH_NO_PROCESS):
            self.assertEqual(self._boots(lambda mods, status=status: {"status": status, "reason": "paused"})[0::2], (2, "minimize-mods: paused\n"))

    def test_the_error_text_leaves_out_what_changes_from_start_to_start(self) -> None:
        self.assertEqual(error_text({"status": "FAIL", "triage": {"fatal": [{"message": "Exception in Thread-12: x@1a2b3c4d", "top_mod_frame": "at mod.A"}]}}), "Exception in *: x* | at mod.A")
        self.assertEqual(error_text({"status": "FAIL", "triage": {"fatal": [{"message": "crash pid=1234, tid=1238"}]}}), "crash pid=*, tid=*")
        self.assertEqual(error_text({"status": "FAIL", "triage": None}), "")

    def test_an_error_that_a_good_start_logs_too_is_not_the_failure(self) -> None:
        def boot(mods: set[str]) -> dict:
            return {"status": "FAIL" if "beta" in mods else "PASS", "reason": "exited", "triage": {"fatal": [{"message": "version checker: uncaught exception"}]}}
        code, said, _errors = self._boots(boot)
        self.assertEqual((code, said.split(", ")[0]), (1, "UNRESOLVED: a start that passed shows the same error text"))

    def test_another_launcher_or_window_is_another_question(self) -> None:
        def boot(mods: set[str]) -> dict:
            return {"status": "FAIL" if {"alpha", "beta"} <= mods else "PASS", "reason": "", "triage": {"fatal": [{"message": "Duplicate hull"}] if {"alpha", "beta"} <= mods else []}}
        bat = self.root / "run.bat"
        _write(bat, "one")
        ask = ("--bat", "run.bat", "--runs", "2")
        self.assertEqual(self._boots(boot, *ask)[1].split(":")[0], "BUDGET")
        self.assertEqual(self._boots(boot, *ask)[2].count("(from checkpoint)"), 2)
        self.assertEqual(self._boots(boot, *ask, "--direct")[2].count("(from checkpoint)"), 0)
        self.assertEqual(self._boots(boot, *ask, "--direct", "--resolution", "1280x720")[2].count("(from checkpoint)"), 0)
        _write(bat, "two")
        self.assertEqual(self._boots(boot, *ask)[2].count("(from checkpoint)"), 0)

    def test_a_mod_that_changes_during_the_search_ends_it(self) -> None:
        starts: list[set[str]] = []

        def boot(mods: set[str]) -> dict:
            starts.append(mods)
            if len(starts) == 3:
                _write(self.mods / "folder beta" / "new.csv", "x")
            return {"status": "FAIL", "reason": "", "triage": {"fatal": [{"message": "Duplicate hull"}]}} if "beta" in mods else {"status": "PASS", "reason": "", "triage": {"fatal": []}}
        code, said, errors = self._boots(boot)
        self.assertEqual((code, said, len(starts)), (2, "", 3))
        self.assertIn("changed during the search: stamps; ask again", errors)

    def test_a_log_a_mod_writes_at_every_start_is_no_change_of_it(self) -> None:
        def boot(mods: set[str]) -> dict:
            log = self.mods / "folder beta" / "logs" / "agent.log"
            _write(log, (log.read_text(encoding="utf-8") if log.is_file() else "") + "started\n")
            _write(log.with_name("agent.log.1"), "older")
            return {"status": "FAIL", "reason": "", "triage": {"fatal": [{"message": "Duplicate hull"}]}} if "beta" in mods else {"status": "PASS", "reason": "", "triage": {"fatal": []}}
        code, said, errors = self._boots(boot)
        self.assertEqual((code, said.split(":")[0].split(",")[0]), (0, "MINIMAL"), errors)

    def test_an_earlier_answer_is_seen_again_before_the_set_is_called_minimal(self) -> None:
        _write(self.root / "pair", "alpha delta")  # a file the command does not name
        _write(self.root / "check.py", "import json, sys\nfrom pathlib import Path\nmods = set(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['enabledMods'])\n"
                                       "if set(Path(__file__).with_name('pair').read_text().split()) <= mods: print('same id twice'); sys.exit(3)\n")
        more = ("--run", self.run_it, "--match", "same id")
        rows = json.loads(self._main(*more, "--json")[1])["runs"]
        self.assertEqual(self._main(*more, "--runs", str(rows - 1))[1].split(":")[0], "BUDGET")
        again = self._main(*more, "--runs", "3")[1]
        self.assertIn("must be seen again before the set is called minimal: that takes ", again)
        _write(self.root / "pair", "epsilon")
        code, said, _errors = self._main(*more)
        self.assertEqual((code, said.split(":")[0]), (1, "CHANGED"))
        self.assertIn("1 of 6 mods still fail: epsilon", self._main(*more)[1])


if __name__ == "__main__":
    unittest.main()

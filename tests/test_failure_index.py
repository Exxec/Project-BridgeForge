"""`failures`: a repeat is recognised on another machine and build, a similar failure is not called the same, and a remedy counts only once proved (ROADMAP-3 116.1)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import failure_index as fi
from bridgeforge.cli import main
from bridgeforge.fixers.common import FixerError
from bridgeforge.paths import checkout_root
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
REGISTRY = "| Bug class | Symptom | Root cause | Check | Test | First |\n| --- | --- | --- | --- | --- | --- |\n| R-1 | `Fatal: Error loading [data/missions/<id>/mission_text.txt] resource, not found` | No text | `mission-file` | `t` | M |\n| R-2 | `SecurityException` | short | x | y | z |\n"
SEEN = {"run": "R1", "build": "0.98.5a-RC10", "mods": {"m": "1.0"}}


def log_of(message: str, place: str = "data.scripts.Gen.make(Gen.java:12)", *, kind: str = "java.lang.RuntimeException", millis: int = 100) -> str:
    return (f"{millis} [Thread-2] ERROR com.fs.starfarer.combat.CombatMain  - java.util.concurrent.ExecutionException: {kind}: {message}\n"
            f"java.util.concurrent.ExecutionException: {kind}: {message}\n\tat java.util.concurrent.FutureTask.report(FutureTask.java:1)\n"
            f"Caused by: {kind}: {message}\n\tat org.json.JSONObject.get(JSONObject.java:5)\n\tat {place}\n\tat com.fs.starfarer.loading.super.o00000(Unknown Source)\n")


class FailureIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.repo = self.root / "repo"
        _write(self.repo / fi.REGISTRY, REGISTRY)

    def log(self, text: str, name: str = "RUN.stdout.log") -> Path:
        _write(self.root / name, text)
        return self.root / name

    def one(self, text: str) -> dict:
        found = fi.match(self.repo, [self.log(text)])[0]["failures"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def put_on_file(self, text: str, **more: object) -> dict:
        words: dict = {"cause": "why", "remedy": {"kind": fi.CODE, "what": "fixed", "commit": "0" * 40}, "test": "tests.test_x.T.test_y", "seen": SEEN, **more}
        fi.add(self.repo, fi.failures_in(self.log(text))[0], **words)
        return next(iter(fi.read_index(self.repo).values()))

    def test_a_repeat_is_the_same_on_another_machine_run_and_build(self) -> None:
        self.put_on_file(log_of(r"Resource [C:\Games\Star sector\mods\m\a.png] of 14 not found, x@1f3a2b4c"))
        again = log_of("Resource [/home/me/games/m/a.png] of 3 not found, x@77aa01bc", "data.scripts.Gen.make(Gen.java:99)", millis=5).replace("loading.super.o00000", "loading.if.Oo0000")
        self.assertEqual(self.one(again)["answer"], fi.SAME)

    def test_similar_failures_are_told_apart(self) -> None:
        self.put_on_file(log_of("Hullmod [one] not found"))
        other_name = self.one(log_of("Hullmod [two] not found", "data.scripts.Other.make(Other.java:1)"))
        self.assertEqual((other_name["answer"], len(other_name["records"])), (fi.ALIKE, 1))
        self.assertIn("other names in it", other_name["why"][0])
        self.assertIn("another message", self.one(log_of("something else"))["why"][0])
        self.assertEqual(self.one(log_of("something else", "data.scripts.Other.make(Other.java:1)"))["answer"], fi.NEW)
        self.assertEqual(self.one(log_of("Hullmod [one] not found", kind="java.lang.IllegalStateException"))["answer"], fi.NEW)

    def test_a_place_only_the_obfuscator_named_makes_nothing_alike(self) -> None:
        self.put_on_file(log_of("one thing", "com.fs.starfarer.loading.B.o(Unknown Source)"))
        self.assertEqual(self.one(log_of("another thing", "com.fs.starfarer.loading.C.o(Unknown Source)"))["answer"], fi.NEW)

    def test_a_dialog_without_a_line_in_the_log_is_read_and_one_with_it_is_not_counted_twice(self) -> None:
        text = "12:00:00 dialog: 'Starsector' text: 'Fatal: java.lang.RuntimeException: Hullmod [one] not found Cause: Hullmod [one] not found Check starsector.log for more info.'\n"
        _write(self.root / "RUN.windows.txt", text)
        alone = self.one("1 [main] INFO  a.B  - fine\n")
        self.assertEqual(alone["signature"], {"exception": "RuntimeException", "message": "Hullmod [one] not found", "frames": []})
        self.assertEqual(self.one(log_of("Hullmod [one] not found"))["count"], 1)

    def test_the_registry_answers_alike_and_never_same(self) -> None:
        _write(self.root / "RUN.windows.txt", "12:00:00 dialog: 'S' text: 'Fatal: Error loading [data/missions/zorg/mission_text.txt] resource, not found'\n")
        failure = self.one("1 [main] INFO  a.B  - fine\n")
        self.assertEqual((failure["answer"], failure["registry"][0]["name"]), (fi.ALIKE, "R-1"))
        (self.root / "RUN.windows.txt").unlink()
        self.assertEqual(self.one(log_of("no", kind="java.lang.SecurityException"))["answer"], fi.NEW)  # a class name alone is too short a quote

    def test_noise_is_left_out_and_an_empty_log_is_no_good_run(self) -> None:
        self.assertEqual(fi.failures_in(self.log("1 [main] INFO  a.B  - fine\n")), [])
        with self.assertRaisesRegex(ValueError, "empty"):
            fi.failures_in(self.log("\n"))

    def test_what_is_on_file_is_only_added_to(self) -> None:
        text = log_of("Hullmod [one] not found")
        self.put_on_file(text)
        failure = fi.failures_in(self.log(text))[0]
        nothing = {"kind": fi.CODE, "what": ""}
        fi.add(self.repo, failure, "", nothing, None, {**SEEN, "run": "R2"})
        fi.add(self.repo, failure, "", nothing, None, SEEN)
        entry = next(iter(fi.read_index(self.repo).values()))
        self.assertEqual(([seen["run"] for seen in entry["seen"]], entry["cause"], entry["state"]), (["R1", "R2"], "why", fi.SUGGESTED))
        with self.assertRaisesRegex(ValueError, "change them there"):
            fi.add(self.repo, failure, "another reason", nothing, None, SEEN)
        with self.assertRaisesRegex(ValueError, "needs --cause"):
            fi.add(self.repo, fi.failures_in(self.log(log_of("new")))[0], "", nothing, None, SEEN)

    def test_a_damaged_record_is_an_error_and_a_state_needs_its_proof(self) -> None:
        good = self.put_on_file(log_of("x y"))
        path = self.repo / fi.FOLDER / f"{good['id']}.json"
        for damage in ({"id": "F-0"}, {"state": fi.VERIFIED}, {"state": fi.MANUAL}, {"signature": {}}, {"remedy": None}, {"seen": None}, {"schema_version": 2}):
            _write(path, json.dumps({**good, **damage}))
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                fi.read_index(self.repo)

    def _run(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["failures", *words, "--repo", str(self.repo)])
        return code, out.getvalue()

    def test_the_command_counts_a_suggestion_as_not_known(self) -> None:
        log = str(self.log(log_of("Hullmod [one] not found")))
        self.assertEqual(self._run("match", log)[0], 1)
        code, said = self._run("add", log, "--run", "R1", "--build", "RC10", "--mod", "m=1", "--cause", "why", "--remedy", "asked the owner", "--kind", "manual")
        self.assertEqual(code, 0, said)
        code, said = self._run("match", log)
        self.assertEqual(code, 0)
        self.assertIn("MANUAL: why Remedy (manual): asked the owner", said)
        name = next(iter(fi.read_index(self.repo)))
        code, said = self._run("verify", name)
        self.assertEqual(code, 2)
        self.assertIn("person's decision", said)
        self.put_on_file(log_of("a suggestion", "data.scripts.B.b(B.java:1)"))
        self.assertEqual(self._run("match", str(self.log(log_of("a suggestion", "data.scripts.B.b(B.java:1)"))))[0], 1)
        self.assertEqual(self._run("match", str(self.root / "none.log"))[0], 2)

    def _history(self) -> str:
        """A repository whose second commit repairs a fault and brings its test; the commit."""
        git(self.repo, "init", "-q", "-b", "main")
        _write(self.repo / "code.py", "def answer():\n    return 1\n")
        _write(self.repo / "tests/__init__.py", "")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "fault")
        _write(self.repo / "code.py", "def answer():\n    return 2\n")
        _write(self.repo / "tests/test_x.py", "import unittest\nimport code_ as code\nclass T(unittest.TestCase):\n    def test_y(self):\n        self.assertEqual(code.answer(), 2)\n    def test_always(self):\n        pass\n".replace("code_ as code", "importlib.util\nspec = importlib.util.spec_from_file_location('code_here', 'code.py'); code = importlib.util.module_from_spec(spec); spec.loader.exec_module(code)"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "repair")
        return git(self.repo, "rev-parse", "HEAD").strip()

    def test_a_code_remedy_is_proved_by_a_test_that_fails_without_it(self) -> None:
        commit = self._history()
        entry = self.put_on_file(log_of("one"), remedy={"kind": fi.CODE, "what": "fixed", "commit": commit})
        proved = fi.verify(self.repo, entry["id"], None)
        self.assertEqual(proved["state"], fi.VERIFIED)
        self.assertIn(f"fails on {commit[:12]}^", proved["verified"]["how"])
        for test, why in (("tests.test_x.T.test_always", "does not fail without"), ("tests.test_x.T.test_none", "did not run")):
            weak = self.put_on_file(log_of(test), remedy={"kind": fi.CODE, "what": "fixed", "commit": commit}, test=test) if test not in str(fi.read_index(self.repo)) else {}
            name = next(each["id"] for each in fi.read_index(self.repo).values() if each["test"] == test) if weak else ""
            with self.subTest(test), self.assertRaisesRegex(ValueError, why):
                fi.verify(self.repo, name, None)
            self.assertEqual(fi.read_index(self.repo)[name]["state"], fi.SUGGESTED)

    def test_a_remedy_that_was_taken_out_again_is_not_verified(self) -> None:
        commit = self._history()
        entry = self.put_on_file(log_of("one"), remedy={"kind": fi.CODE, "what": "fixed", "commit": commit})
        _write(self.repo / "code.py", "def answer():\n    return 1\n")
        git(self.repo, "commit", "-qam", "taken out")
        with self.assertRaisesRegex(ValueError, "does not pass at"):
            fi.verify(self.repo, entry["id"], None)

    def test_a_fixer_is_tried_on_a_copy_only(self) -> None:
        mod = self.root / "mod"
        _write(mod / "mod_info.json", '{"id":"m","gameVersion":"0.98a"}')
        _write(mod / "data/world/factions/a.json", '{"a":1\n "b":2}')
        finding = "json-missing-comma"
        entry = self.put_on_file(log_of("one"), remedy={"kind": fi.FIXER, "what": finding}, test=None)
        with self.assertRaisesRegex(ValueError, "--copy"):
            fi.verify(self.repo, entry["id"], None)
        self.assertEqual(fi.verify(self.repo, entry["id"], mod)["state"], fi.VERIFIED)
        self.assertEqual((mod / "data/world/factions/a.json").read_text(encoding="utf-8"), '{"a":1\n "b":2}')
        with mock.patch("bridgeforge.fixers.apply_fix"), mock.patch("bridgeforge.fixers.compute_fix", side_effect=[mock.Mock(changes=[1]), FixerError("nothing to do")]), self.assertRaisesRegex(ValueError, "the scan still reports .*a.json"):
            fi.verify(self.repo, entry["id"], mod)
        _write(mod / "data/world/factions/a.json", '{"a":1,\n "b":2}')
        with self.assertRaisesRegex(ValueError, "No flagged JSON"):
            fi.verify(self.repo, entry["id"], mod)

    def test_the_real_records_and_registry_can_be_read(self) -> None:
        index = fi.read_index(checkout_root())
        self.assertTrue(index)
        self.assertNotRegex(json.dumps(list(index.values())), r"[A-Za-z]:\\\\|/home/|Users")
        self.assertTrue(fi.registry(checkout_root()))

    def test_the_triage_shows_what_is_on_file(self) -> None:
        from bridgeforge.rig import cmd_rig

        self.put_on_file(log_of("Hullmod [one] not found"))
        with mock.patch("bridgeforge.paths.checkout_root", return_value=self.repo):
            self.assertIn("On file", cmd_rig._seen_before(self.log(log_of("Hullmod [one] not found")))[0])
            self.assertEqual(cmd_rig._seen_before(self.log(log_of("new", "a.b.C.d(C.java:1)"))), [])
            _write(self.repo / fi.FOLDER / "F-1.json", "{")
            self.assertIn("Not compared", cmd_rig._seen_before(self.log(log_of("new")))[0])


if __name__ == "__main__":
    unittest.main()

"""`failures`: a repeat is recognised on another machine and build, a similar failure is not called the same, and a remedy counts only once proved (ROADMAP-3 116.1)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import failure_index as fi, failure_signature as sg
from bridgeforge.cli import main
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
        fi.add(self.repo, fi.failures_in(self.log(text))[0][0], **words)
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
        self.assertEqual(alone["signature"], {"exception": "RuntimeException", "message": "Hullmod [one] not found", "cause": None, "frames": []})
        self.assertEqual(self.one(log_of("Hullmod [one] not found"))["count"], 1)

    def test_the_registry_answers_alike_and_never_same(self) -> None:
        _write(self.root / "RUN.windows.txt", "12:00:00 dialog: 'S' text: 'Fatal: Error loading [data/missions/zorg/mission_text.txt] resource, not found'\n")
        failure = self.one("1 [main] INFO  a.B  - fine\n")
        self.assertEqual((failure["answer"], failure["registry"][0]["name"]), (fi.ALIKE, "R-1"))
        (self.root / "RUN.windows.txt").unlink()
        self.assertEqual(self.one(log_of("no", kind="java.lang.SecurityException"))["answer"], fi.NEW)  # a class name alone is too short a quote

    def test_noise_is_left_out_and_an_empty_log_is_no_good_run(self) -> None:
        known = "5 [Thread-9] ERROR a.B  - Failed to load master version file from URL\njava.io.IOException: no route\n\tat a.b.C.d(C.java:1)\n"
        self.assertEqual(fi.failures_in(self.log("1 [main] INFO  a.B  - fine\n" + known)), ([], []))
        for text in ("\n", "a letter, not a log\n", "\0".join(log_of("x y"))):  # the last as Windows PowerShell's `>` writes it
            with self.assertRaisesRegex(ValueError, "no line of a game's log"):
                fi.failures_in(self.log(text))

    def test_what_is_on_file_is_only_added_to(self) -> None:
        text = log_of("Hullmod [one] not found")
        self.put_on_file(text)
        failure = fi.failures_in(self.log(text))[0][0]
        nothing = {"kind": fi.CODE, "what": ""}
        fi.add(self.repo, failure, "", nothing, None, {**SEEN, "run": "R2"})
        fi.add(self.repo, failure, "", nothing, None, SEEN)
        entry = next(iter(fi.read_index(self.repo).values()))
        self.assertEqual(([seen["run"] for seen in entry["seen"]], entry["cause"], entry["state"]), (["R1", "R2"], "why", fi.SUGGESTED))
        with self.assertRaisesRegex(ValueError, "has a cause already"):
            fi.add(self.repo, failure, "another reason", nothing, None, SEEN)
        with self.assertRaisesRegex(ValueError, "needs --cause"):
            fi.add(self.repo, fi.failures_in(self.log(log_of("new")))[0][0], "", nothing, None, SEEN)

    def test_a_damaged_record_is_an_error_and_a_state_needs_its_proof(self) -> None:
        good = self.put_on_file(log_of("x y"))
        path = self.repo / fi.FOLDER / f"{good['id']}.json"
        for damage in ({"id": "F-0"}, {"cause": 5}, {"test": 5}, {"remedy": {"kind": "code"}}, {"signature": {**good["signature"], "frames": [1]}}, {"verified": True, "state": fi.VERIFIED}, {"seen": [1]}, {"state": fi.VERIFIED}, {"state": fi.MANUAL}, {"signature": {}}, {"remedy": None}, {"seen": None}, {"schema_version": 2}):
            _write(path, json.dumps({**good, **damage}))
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                fi.read_index(self.repo)
        _write(path, json.dumps(good))
        _write(path.with_name("F-zz.json"), json.dumps({**good, "cause": "another"}))
        with self.assertRaisesRegex(ValueError, "F-zz.json has an id"):
            fi.read_index(self.repo)

    def test_a_proof_holds_only_for_the_remedy_and_test_it_was_made_with(self) -> None:
        commit = self._history()
        entry = fi.verify(self.repo, self.put_on_file(log_of("one"), remedy={"kind": fi.CODE, "what": "fixed", "commit": commit})["id"], None)
        for change in ({"test": "tests.no.such"}, {"remedy": {**entry["remedy"], "what": "something else"}}):
            _write(self.repo / fi.FOLDER / f"{entry['id']}.json", json.dumps({**entry, **change}))
            with self.assertRaisesRegex(ValueError, "without a proof of the remedy and test it names now"):
                fi.read_index(self.repo)

    def test_a_record_names_no_person_and_no_machine(self) -> None:
        failure = fi.failures_in(self.log(log_of("Hullmod [one] not found")))[0][0]
        for text in (r"it lay in C:\Games", "see /home/max/x", "ask Zorblax", "on RIG-7"):
            with self.subTest(text), mock.patch("getpass.getuser", return_value="zorblax"), mock.patch("platform.node", return_value="RIG-7"), self.assertRaisesRegex(ValueError, "a person's folder or machine"):
                fi.add(self.repo, failure, text, {"kind": fi.CODE, "what": "fixed"}, None, SEEN)
        self.assertEqual(fi.read_index(self.repo), {})

    def test_a_suggestion_is_completed_and_a_contradiction_refused(self) -> None:
        text, nothing = log_of("one"), {"kind": fi.CODE, "what": ""}
        self.put_on_file(text, remedy={"kind": fi.CODE, "what": "fixed"}, test=None)
        failure = fi.failures_in(self.log(text))[0][0]
        fi.add(self.repo, failure, "", {**nothing, "commit": "1" * 40}, "tests.test_x.T.test_y", SEEN)
        entry = next(iter(fi.read_index(self.repo).values()))
        self.assertEqual((entry["remedy"], entry["test"]), ({"kind": fi.CODE, "what": "fixed", "commit": "1" * 40}, "tests.test_x.T.test_y"))
        with self.assertRaisesRegex(ValueError, "has a commit already"):
            fi.add(self.repo, failure, "", {**nothing, "commit": "2" * 40}, None, SEEN)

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
        _write(self.repo / "tests/test_x.py", "import unittest\nimport code_ as code\nclass T(unittest.TestCase):\n    def test_y(self):\n        self.assertEqual(code.answer(), 2)\n    def test_always(self):\n        pass\n    def test_skips(self):\n        self.skipTest('no')\n    def test_breaks(self):\n        code.no_such()\n".replace("code_ as code", "importlib.util\nspec = importlib.util.spec_from_file_location('code_here', 'code.py'); code = importlib.util.module_from_spec(spec); spec.loader.exec_module(code)"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "repair")
        return git(self.repo, "rev-parse", "HEAD").strip()

    def test_a_code_remedy_is_proved_by_a_test_that_fails_without_it(self) -> None:
        commit = self._history()
        entry = self.put_on_file(log_of("one"), remedy={"kind": fi.CODE, "what": "fixed", "commit": commit})
        proved = fi.verify(self.repo, entry["id"], None)
        self.assertEqual(proved["state"], fi.VERIFIED)
        self.assertIn(f"fails on {commit[:12]}^", proved["verified"]["how"])
        for test, why in (("tests.test_x.T.test_always", "does not fail without"), ("tests.test_x.T.test_none", "did not run"), ("tests.test_x.T.test_skips", "did not run"), ("tests.test_x.T.test_breaks", "broke down")):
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
        broken = '{"a":1\n "b":2}'
        _write(mod / "data/world/factions/a.json", broken)
        entry = self.put_on_file(log_of("one"), remedy={"kind": fi.FIXER, "what": "json-missing-comma"}, test=None)
        with self.assertRaisesRegex(ValueError, "--copy"):
            fi.verify(self.repo, entry["id"], None)
        with mock.patch("bridgeforge.fixers.apply_fix"), self.assertRaisesRegex(ValueError, "still reports json-missing-comma 1 time"):
            fi.verify(self.repo, entry["id"], mod)
        with mock.patch("bridgeforge.fixers.compute_fix", return_value=mock.Mock(notes=["b.json: by hand"])), self.assertRaisesRegex(ValueError, "left something alone: b.json"):
            fi.verify(self.repo, entry["id"], mod)
        self.assertEqual(fi.read_index(self.repo)[entry["id"]]["state"], fi.SUGGESTED)
        proof = fi.verify(self.repo, entry["id"], mod)["verified"]["how"]
        self.assertIn("reported it 1 time(s) before and not after", proof)
        self.assertEqual((mod / "data/world/factions/a.json").read_text(encoding="utf-8"), broken)
        _write(mod / "data/world/factions/a.json", '{"a":1,\n "b":2}')
        with self.assertRaisesRegex(ValueError, "the scan does not report"):
            fi.verify(self.repo, entry["id"], mod)

    def test_the_real_records_and_registry_can_be_read(self) -> None:
        index = fi.read_index(checkout_root())
        self.assertTrue(index)
        self.assertNotRegex(json.dumps(list(index.values())), r"[A-Za-z]:\\\\|/home/|Users")
        self.assertTrue(fi.registry(checkout_root()))

    def _triage(self, *words: str) -> str:
        out = io.StringIO()
        with mock.patch("bridgeforge.paths.checkout_root", return_value=self.repo), contextlib.redirect_stdout(out):
            self.assertEqual(main(["log-triage", str(self.root / "RUN.stdout.log"), *words]), 1)
        return out.getvalue()

    def test_the_triage_shows_what_is_on_file_about_the_fatal_ones(self) -> None:
        fatal = "java.lang.NoSuchMethodError"
        self.put_on_file(log_of("'void a.B.c()'", kind=fatal), cause="the old reason")
        self.log(log_of("'void a.B.c()'", kind=fatal))
        self.assertIn("SAME", self._triage())
        self.assertIn("the old reason", self._triage())
        start = "1 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector\n"
        new = log_of("no such thing", "d.X.y(X.java:1)", kind=fatal)
        self.log(start + log_of("'void a.B.c()'", kind=fatal) + "\n" + start + new)
        said = self._triage("--last-sessions", "1")  # the crash on file is an older session's
        self.assertIn("None of these failures is on file", said)
        self.assertNotIn("the old reason", said)
        _write(self.repo / fi.FOLDER / "F-1.json", "{")
        self.assertIn("Not compared", self._triage())

    def test_a_crash_of_the_jvm_and_one_only_the_error_output_has_are_failures(self) -> None:
        self.log("1 [main] INFO  com.fs.starfarer.A  - fine\n")
        _write(self.root / "RUN.stderr.log", 'Exception in thread "main" java.lang.IllegalStateException: Java 27 is not known\n\tat a.Agent.premain(Agent.java:1)\n')
        crash = {"during_this_log": True, "message": "EXCEPTION_ACCESS_VIOLATION in nvoglv64.dll"}
        with mock.patch("bridgeforge.log_triage._jvm_crashes_beside", return_value=[crash, {**crash, "during_this_log": False, "message": "an older one"}]):
            found = fi.failures_in(self.root / "RUN.stdout.log")[0]
        self.assertEqual([(row["signature"]["exception"], row["fatal"]) for row in found], [("IllegalStateException", True), ("JVM crash", True)])

    def test_a_dialog_is_dropped_only_for_the_same_fatal_failure(self) -> None:
        survived = "9 [main] ERROR a.B  - java.lang.IllegalStateException: null\njava.lang.IllegalStateException: null\n\tat a.b.C.d(C.java:1)\n"
        _write(self.root / "RUN.windows.txt", "12:00:00 dialog: 'S' text: 'Fatal: null'\n12:00:01 dialog: 'Java' text: 'Could not create the Java Virtual Machine.'\n")
        found, unknown = fi.failures_in(self.log(survived))
        self.assertEqual([(row["signature"]["exception"], row["fatal"]) for row in found], [("IllegalStateException", False), ("Fatal dialog", True)])
        self.assertEqual(unknown, ["'Java': Could not create the Java Virtual Machine."])
        fine = self.root / "OTHER.stdout.log"
        _write(fine, "1 [main] INFO  a.B  - fine\n")
        _write(self.root / "OTHER.windows.txt", "12:00:01 dialog: 'Java' text: 'Could not create the Java Virtual Machine.'\n")
        code, said = self._run("match", str(fine))
        self.assertEqual((code, "a dialog no rule knows" in said), (1, True))


class SignatureTests(unittest.TestCase):
    def test_what_tells_failures_apart_is_kept(self) -> None:
        for one, other in (("Hullmod [mod-1] not found", "Hullmod [mod-2] not found"), ("Ship [12] gone", "Ship [13] gone"), ("class file major version 69", "class file major version 72"), ("by Bj\u00f6rk", "by H\u00f6ger"),
                           (r"C:\g\mods\a\data\missions\one\descriptor.json is bad", r"C:\g\mods\a\data\missions\two\descriptor.json is bad"),
                           (r"Could not read C:\g\one.png because hull alpha has no graphics/x.png", r"Could not read C:\g\one.png because hull beta has no graphics/x.png")):
            with self.subTest(one):
                self.assertNotEqual(sg.plain(one), sg.plain(other))

    def test_what_differs_between_machines_runs_and_builds_is_not(self) -> None:
        game = 'Cannot invoke "com.fs.starfarer.loading.{}()" because "this.{}" is null'
        for one, other in ((game.format("B.super", "Object"), game.format("oOo.new", "String")), ("stopped at line 14.", "stopped at line 15."), ("took 1204ms", "took 7ms"), ("x@1f3a2b4c", "x@77aa01bc"), ("[character 5 line 88]", "[character 6 line 8]"),
                           ("id 3f2504e0-4f89-11d3-9a0c-0305e82c3301", "id 0f2504e0-4f89-11d3-9a0c-0305e82c3302"), ("[a.png] resource, not found in [../mods/A,CLASSPATH]", r"[a.png] resource, not found in [C:\g\mods\A,C:\g\mods\B]"),
                           (r"C:\Games\Star sector\mods\Foo 1.2\data\a.csv", "/home/me/s/mods/Foo/data/a.csv")):
            with self.subTest(one):
                self.assertEqual(sg.plain(one), sg.plain(other))

    def test_no_folder_of_a_person_stays(self) -> None:
        for text in (r"C:\Users\zorblax", "/home/zorblax", r"\\PC-9\Users\zorblax\a.png", r"C:\\Users\\zorblax\\a.png", r"in 'C:\Users\zorblax\My mods'", "/home/zorblax/a b/c.png gone"):
            with self.subTest(text):
                self.assertNotRegex(sg.plain(text), "zorblax|PC-9|Users")

    def test_another_cause_is_another_failure(self) -> None:
        def of(cause: str, message: str = "Error creating plugin") -> dict:
            return sg.signature_of("java.lang.RuntimeException", message, ["\tat java.base/java.lang.X.y(X.java:1)", cause, "\tat app//data.Foo.<clinit>(Foo.java:9)"])

        one, other = of("Caused by: java.lang.NullPointerException: Cannot invoke x"), of("Caused by: java.lang.NoSuchMethodError: 'void a.B.c()'")
        self.assertNotEqual(sg.id_of(one), sg.id_of(other))
        self.assertEqual(one["frames"], ["data.Foo.<clinit>"])
        self.assertIsNone(of("Caused by: java.lang.IllegalStateException: no", "java.lang.IllegalStateException: no")["cause"])
        self.assertEqual(sg.signature_of("a.B", "java.lang.NullPointerException", [])["exception"], "NullPointerException")

    def test_a_failure_without_words_or_place_is_never_the_same(self) -> None:
        bare = sg.signature_of("java.lang.NullPointerException", "null", ["\tat com.fs.starfarer.loading.B.o(Unknown Source)"])
        self.assertTrue(sg.says_too_little(bare))
        failure = {"id": sg.id_of(bare), "signature": bare, "said": "", "count": 1, "fatal": True}
        self.assertEqual(fi.judge(failure, {failure["id"]: {"state": fi.VERIFIED}}, [])["answer"], fi.NEW)
        with resolved_temp_dir() as root, self.assertRaisesRegex(ValueError, "says too little"):
            fi.add(root, failure, "why", {"kind": fi.CODE, "what": "x"}, None, SEEN)


if __name__ == "__main__":
    unittest.main()

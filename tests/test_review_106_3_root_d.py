"""Review 106.3, the root files, fourth batch (2026-12-31): each test is the case in which the fault did harm."""
from __future__ import annotations

import json
import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import decision, lookup, suite_session
from bridgeforge import maintenance as mt
from bridgeforge.behavior_discovery import write_archaeology
from bridgeforge.novelty import novelty
from bridgeforge.rebuild_jar import rebuild_jar
from tests import test_maintenance, test_morning_report, test_rebuild_jar
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_lookup_novelty import _mod


class RebuildTests(unittest.TestCase):
    setUp = test_rebuild_jar.RebuildJarEndToEndTests.setUp
    _build_original_jar = test_rebuild_jar.RebuildJarEndToEndTests._build_original_jar
    _make_workspace = test_rebuild_jar.RebuildJarEndToEndTests._make_workspace
    # The constructor is written out: the default one would lose its own `public` with the class, which was seen before.
    SOURCE = test_rebuild_jar.RebuildJarEndToEndTests.ORIGINAL_SOURCE.replace("Foo {\n", "Foo {\n    public Foo() {}\n")

    def _ready(self, root: Path, source: str) -> tuple[Path, Path, Path]:
        workspace = self._make_workspace(root)
        original, working = workspace / "original" / "Arc" / "jars" / "MyMod.jar", workspace / "working" / "jars" / "MyMod.jar"
        self._build_original_jar(root, self.SOURCE, original)
        with zipfile.ZipFile(original, "a") as jar:
            jar.writestr("data/x.txt", "old")
        working.write_bytes(original.read_bytes())
        _write(workspace / "working" / "data" / "scripts" / "Foo.java", source)
        return workspace, original, working

    def _install(self, workspace: Path, **options) -> dict:
        return rebuild_jar(workspace, "working/data/scripts", "jars/MyMod.jar", provider_roots=[], install=True, **options)

    def test_a_class_that_is_no_longer_public_is_not_a_pass(self) -> None:
        with resolved_temp_dir() as root:
            workspace, _original, _working = self._ready(root, self.SOURCE.replace("public class", "class"))
            result = self._install(workspace)
            self.assertEqual((result["status"], result["installed"]), ("REVIEW", False))
            self.assertEqual(result["comparison"]["header_changes"], {"data/scripts/Foo.class": ["public class -> class"]})
            self.assertTrue(self._install(workspace, allow_changed=["data.scripts.Foo"])["installed"])

    def test_what_the_working_jar_gained_is_not_dropped(self) -> None:
        for name, text in (("data/x.txt", "patched"), ("lib/Extra.class", "a class added since")):
            with self.subTest(name), resolved_temp_dir() as root:
                workspace, original, working = self._ready(root, self.SOURCE)
                with zipfile.ZipFile(original) as before, zipfile.ZipFile(working, "w") as jar:
                    for entry in before.namelist():
                        if entry != name:
                            jar.writestr(entry, before.read(entry))
                    jar.writestr(name, text)
                    jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")  # each tool writes its own
                held = working.read_bytes()
                result = self._install(workspace)
                self.assertEqual((result["status"], result["installed"]), ("PASS", False))
                self.assertIn(f"1 file(s) the new jar lacks or takes from the original with other bytes (a patch?): {name}.", result["install_note"])
                self.assertEqual(working.read_bytes(), held)

    def test_a_working_jar_that_is_no_jar_is_replaced(self) -> None:
        with resolved_temp_dir() as root:
            workspace, _original, working = self._ready(root, self.SOURCE)
            working.write_bytes(b"cut")
            self.assertTrue(self._install(workspace)["installed"])


class MorningTests(unittest.TestCase):
    def test_a_failure_recorded_now_is_told_although_its_run_is_not_in_the_page(self) -> None:
        with resolved_temp_dir() as root:
            night = test_morning_report._Night(root)
            night.run("OLD", ago=15)
            night.record("OLD", bad="FAIL", good="PASS")
            night.record("ELSEWHERE", other="FAIL")
            night.file(night.queue / "_live" / "ODD.json", json.dumps({"test_id": "ODD", "recorded_at": "yesterday", "members": [{"mod_id": "m", "verdict": "FAIL"}]}), ago=1)
            night.file(night.queue / "_live" / "LONG.json", json.dumps({"test_id": "LONG", "members": [{"mod_id": "m", "verdict": "FAIL"}]}), ago=20)
            said = " (recorded; the run itself is not in this page)"
            self.assertEqual(sorted(night.report()["look"]), ["ELSEWHERE: other FAIL" + said, "ODD: m FAIL" + said, "OLD: bad FAIL" + said])

    def test_a_game_may_write_a_little_after_the_end(self) -> None:
        with resolved_temp_dir() as root:
            night = test_morning_report._Night(root)
            night.run("SHORT")
            log = night.rig / "logs" / "SHORT.stdout.log"
            ended = log.stat().st_mtime
            for later, end in ((60, "FINISHED"), (600, "CUT OFF")):
                os.utime(log, (ended + later, ended + later))
                self.assertEqual(test_morning_report._ends(night.report()), {"SHORT": end})


class LookupTests(unittest.TestCase):
    def test_an_added_file_makes_the_saved_graph_stale_for_lookup_and_novelty(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            discovery = mod.parent / "reports" / "discovery" / "working"
            write_archaeology(mod, discovery)
            self.assertNotIn("stale", lookup.lookup(mod, "DemoHelper")["graph"])
            _write(mod / "src" / "data" / "scripts" / "Newer.java", "package data.scripts;\npublic class Newer { int x = DemoHelper.twice(1); }\n")
            self.assertEqual(lookup.lookup(mod, "Newer")["status"], "OK")
            self.assertIn("stale", novelty(mod, corpus_dir=root / "corpus")["graph"])
            _write(discovery / "archaeology" / "architecture.json", "{ cut")
            self.assertEqual(lookup.lookup(mod, "Newer")["status"], "OK")

    def test_a_class_is_not_given_the_findings_of_a_longer_name(self) -> None:
        node = {"id": "class:a.Ship", "kind": "class", "name": "a.Ship"}
        index = lookup.Index({"nodes": [node]})
        for text, meant in (("ShipSystemAPI.gone()", False), ("a.ShipSystem", False), ("new Ship()", True), ("a.Ship$In", True), ("import a.Ship;", True)):
            self.assertEqual(index._mentions(text, node), meant, text)

    def test_a_baseline_that_is_no_object_is_named_and_the_rest_is_read(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            folder = mod.parent / "reports" / "discovery" / "baselines"
            _write(mod.parent / "reports" / "discovery" / "working" / "behavior.json", "{}")
            for name, text in (("a.json", "[1]"), ("b.json", "{ cut"), ("c.json", "{}")):
                _write(folder / name, text)
            result = lookup.lookup(mod, "DemoHelper")
        self.assertEqual(result["baselines"], 1)
        self.assertEqual([line.partition(":")[0] for line in result["baselines_not_read"]], ["a.json", "b.json"])


class DecisionTests(unittest.TestCase):
    PLAN = "# Plan\n- C40 other plan\n- C4 texts\n- D9 Do not: Recreate texts of the old fleet (dropped)\n"

    def _draft(self, root: Path, boxes: str, *actions: dict) -> Path:
        _write(root / "ROADMAP.md", self.PLAN)
        return _write(root / "DRAFT.md", f"{boxes}\n\n```bf-decision\n{json.dumps({'schema': 1, 'actions': actions})}\n```\n") or root / "DRAFT.md"

    GATE = {"when": "Gate", "type": "rig_step", "gates_repo": ".", "gate": {"id": "live"}}

    @staticmethod
    def _plan(anchor: str = "C4") -> dict:
        return {"when": "Plan", "type": "schedule", "file": "ROADMAP.md", "anchor": anchor, "line": "Recreate texts"}

    def test_an_action_that_cannot_run_stops_the_draft_before_the_first_write(self) -> None:
        with resolved_temp_dir() as root:
            draft = self._draft(root, "- [x] Gate\n- [x] Plan", self.GATE, self._plan("nowhere"))
            with self.assertRaisesRegex(decision.DecisionError, "anchor"):
                decision.apply_draft(draft)
            self.assertFalse((root / "gates.json").exists())

    def test_a_write_that_fails_leaves_word_of_what_was_done(self) -> None:
        with resolved_temp_dir() as root:
            draft = self._draft(root, "- [x] Gate\n- [x] Plan", self.GATE, self._plan())
            real = decision.atomic_write_text

            def write(path: Path, text: str, **options) -> None:
                if Path(path).name == "ROADMAP.md":
                    raise OSError("the disk is full")
                real(path, text, **options)

            with mock.patch.object(decision, "atomic_write_text", write), self.assertRaisesRegex(decision.DecisionError, "disk is full"):
                decision.apply_draft(draft)
            said = draft.read_text(encoding="utf-8")
        self.assertIn("- changed: Gate (rig_step)", said)
        self.assertIn("- STOPPED: schedule for 'Plan': the disk is full", said)

    def test_two_boxes_of_one_text_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            draft = self._draft(root, "- [x] Gate\n## Mod B\n- [ ] gate", self.GATE)
            with self.assertRaisesRegex(decision.DecisionError, "more than one checkbox reads: 'Gate'"):
                decision.apply_draft(draft)

    def test_a_line_and_its_anchor_are_whole_words(self) -> None:
        with resolved_temp_dir() as root:
            draft = self._draft(root, "- [x] Plan", self._plan())
            self.assertEqual(decision.apply_draft(draft, today="2026-12-31")["results"][0]["status"], "changed")
            self.assertEqual((root / "ROADMAP.md").read_text(encoding="utf-8").splitlines()[2:4], ["- C4 texts", "- 2026-12-31: Recreate texts"])
            self.assertEqual(decision.apply_draft(draft, today="2027-01-01")["results"][0]["status"], "unchanged")


class SessionTests(unittest.TestCase):
    def test_what_github_did_not_answer_is_named(self) -> None:
        checks = {"repos": [{"repo": "o/a", "state": "UNREADABLE", "why": "HTTP 401"}, {"repo": "o/b", "state": "LOOK"}, {"repo": "o/c", "state": "HEALTHY"}],
                  "roadmap": {"disagree": ["9.9 is merged"], "needs_owner": [], "error": "no roadmap"}, "target_problem": "no target"}
        unread: list[str] = []
        with mock.patch("bridgeforge.morning_report._ask_github", return_value=checks):
            lines = suite_session._github_lines(Path("."), unread)
        self.assertEqual(lines, ["GitHub: 1 of 3 healthy", "GitHub: o/b: LOOK", "GitHub: roadmap: 9.9 is merged"])
        self.assertEqual(unread, ["GitHub: o/a: UNREADABLE (HTTP 401)", "GitHub: the roadmap: no roadmap", "GitHub: the target: no target"])


class MaintenanceTests(unittest.TestCase):
    setUp = test_maintenance.MaintenanceTests.setUp
    enter, play, book, at = (getattr(test_maintenance.MaintenanceTests, name) for name in ("enter", "play", "book", "at"))

    def test_a_job_that_asked_for_later_was_not_cut_off(self) -> None:
        job = test_maintenance.LOOK
        book = self.book(job)
        row = {"job": job.id, "command": list(job.command), "key": "k"}
        book.add(**row, at="2026-12-30T01:00:00", result=mt.STARTED)
        self.assertEqual(book.cut_off(job), "2026-12-30T01:00:00")
        book.add(**row, at="2026-12-30T01:30:00", result=mt.STARTED)
        book.add(**row, at="2026-12-30T01:30:00", result=mt.SKIPPED, detail="a game is running")
        self.assertEqual(book.cut_off(job), "2026-12-30T01:00:00")  # that one was
        book.add(**row, at="2026-12-30T01:40:00", result=mt.CLEAN)
        book.add(**row, at="2026-12-30T01:50:00", result=mt.STARTED)
        book.add(**row, at="2026-12-30T01:50:00", result=mt.SKIPPED, detail="a game is running")
        self.assertIsNone(book.cut_off(job))
        self.assertEqual(book.not_done(job), [])


if __name__ == "__main__":
    unittest.main()

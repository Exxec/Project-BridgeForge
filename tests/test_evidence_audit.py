"""Is what we say about a mod's live test complete, consistent and of today (ROADMAP-3 124.1)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import evidence_audit
from bridgeforge.file_hash import sha256_file
from bridgeforge.live.live_trust import shipped_hash
from bridgeforge.run_manifest import FILESET_ALGORITHM, MANIFEST_VERSION, _canonical
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

RC10, RC9 = "0.98.5a-RC10", "0.98.5a-RC9"


def _put(path: Path, data: object) -> None:
    _write(path, json.dumps(data))


class Played:
    """A mod with one passing run, and every file that run leaves behind."""

    def __init__(self, root: Path, run: str = "RUN-1"):
        self.queue, self.run = root / "queue", run
        self.workspace = self.queue / "Mod"
        self.working = self.workspace / "working"
        _write(self.working / "mod_info.json", '{"id": "m", "version": "1"}')
        self.report("LIVE_VALIDATED")
        self.logs = self.queue / "_rig-a" / "logs"
        self.log = self.logs / f"{run}.stdout.log"
        _write(self.log, "the game's log\n")
        self.digest = shipped_hash(self.working)
        self.manifest_id = self.manifest()
        self.line()
        self.record()

    def report(self, status: str) -> None:
        _write(self.working / "reports" / "REVIVAL_REPORT.md", f"# R\n\n{status}\n")

    def manifest(self, mod_id: str = "m", digest: str | None = None, note: str = "") -> str:
        body = {"schema_version": MANIFEST_VERSION, "fileset_algorithm": FILESET_ALGORITHM, "run_id": self.run, "scenario": note,
                "targets": {mod_id: {"candidate_sha256": digest or self.digest}}}
        made = hashlib.sha256(_canonical(body)).hexdigest()
        _put(self.logs / f"{self.run}.manifest.json", {**body, "manifest_id": made})
        return made

    def line(self, **changes) -> None:
        row = {"test_id": self.run, "date": "2026-12-29", "verdict": "PASS", "shipped_sha256": self.digest, "version": "1", "provenance": "BOUND",
               "manifest_id": self.manifest_id, "game_build": RC10, **changes}
        _write(self.workspace / "reports" / "live_runs.jsonl", json.dumps(row) + "\n")

    def record(self, kind: str = "live", seen: bool = True, **member) -> None:
        _put(self.queue / "_live" / f"{self.run}.json", {
            "manifest_id": self.manifest_id, "manifest": {"kind": kind},
            "members": [{"workspace": "Mod", "mod_id": "m", "verdict": "PASS", "shipped_sha256": self.digest, "provenance": "BOUND", **member}],
            "evidence": {"log": {"path": str(self.log), "sha256": sha256_file(self.log)}, "expected_milestones": ["combat"], "milestones": {"combat": seen}}})

    def judge(self, build: str | None = RC10) -> dict:
        return evidence_audit.audit(self.queue, build, quiet=True)["mods"][0]


class EvidenceAuditTests(unittest.TestCase):
    def _case(self, change=None, build: str | None = RC10) -> dict:
        with resolved_temp_dir() as root:
            played = Played(root)
            if change:
                change(played)
            return played.judge(build)

    def _says(self, row: dict, verdict: str, text: str) -> None:
        self.assertEqual(row["verdict"], verdict, row["problems"])
        self.assertIn((verdict, True), [(p["kind"], text in p["text"]) for p in row["problems"]], row["problems"])

    def test_a_run_whose_files_all_agree_is_sound(self) -> None:
        row = self._case()
        self.assertEqual((row["verdict"], row["evidence"], row["problems"]), ("SOUND", "LIVE", []))

    def test_a_manifest_of_another_run_with_the_same_name_contradicts(self) -> None:
        self._says(self._case(lambda p: p.manifest(note="played again")), "CONTRADICTORY", "another run's")

    def test_a_manifest_made_for_another_mod_or_other_files_contradicts(self) -> None:
        def other(mod_id: str, digest: str | None):
            def change(p: Played) -> None:
                p.manifest_id = p.manifest(mod_id, digest)
                p.line()
                p.record()
            return change

        self._says(self._case(other("someone", None)), "CONTRADICTORY", "does not name this mod")
        self._says(self._case(other("m", "0" * 64)), "CONTRADICTORY", "other files")

    def test_a_manifest_edited_after_the_run_contradicts(self) -> None:
        def change(p: Played) -> None:
            path = p.logs / "RUN-1.manifest.json"
            _put(path, {**json.loads(path.read_text(encoding="utf-8")), "scenario": "changed"})

        self._says(self._case(change), "CONTRADICTORY", "cannot be trusted")

    def test_a_same_named_manifest_in_another_rig_says_nothing_against_the_right_one(self) -> None:
        def change(p: Played) -> None:
            right = p.logs
            p.logs = p.queue / "_rig-0" / "logs"
            p.manifest(note="another rig")
            p.logs = right

        self.assertEqual(self._case(change)["verdict"], "SOUND")

    def test_a_log_written_over_contradicts(self) -> None:
        self._says(self._case(lambda p: _write(p.log, "another game\n")), "CONTRADICTORY", "not the one the run was judged by")

    def test_the_line_and_the_record_must_say_the_same(self) -> None:
        self._says(self._case(lambda p: p.record(verdict="FAIL")), "CONTRADICTORY", "verdict")
        def another_manifest(p: Played) -> None:
            p.manifest_id = "0" * 64
            p.record(workspace="Else")

        self._says(self._case(another_manifest), "CONTRADICTORY", "the run record does not name this mod")

    def test_a_record_written_again_for_another_mod_leaves_this_one_to_the_manifest(self) -> None:
        def again(mod_id: str = "m", digest: str | None = None, **line):
            def change(p: Played) -> None:
                p.manifest_id = p.manifest(mod_id, digest)
                p.line(**line)
                p.record(workspace="Else", mod_id="else")
            return change

        self.assertEqual(self._case(again())["verdict"], "SOUND")
        self._says(self._case(again("someone")), "CONTRADICTORY", "does not name this mod as one it tests")
        self._says(self._case(again(digest="0" * 64)), "CONTRADICTORY", "other files")
        self._says(self._case(again(provenance="LEGACY")), "CONTRADICTORY", "the run record does not name this mod")

        def refused_later(p: Played) -> None:
            again()(p)
            runs = p.workspace / "reports" / "live_runs.jsonl"
            passed = runs.read_text(encoding="utf-8")
            _write(runs, passed + json.dumps({**json.loads(passed), "verdict": "NOT_ACCEPTED"}) + "\n")

        self._says(self._case(refused_later), "CONTRADICTORY", "recorded again as NOT_ACCEPTED")

    def test_what_the_record_says_of_the_whole_run_counts_for_a_mod_it_does_not_name(self) -> None:
        def says(**change):
            def make(p: Played) -> None:
                p.record(workspace="Else", mod_id="else")
                path = p.queue / "_live" / "RUN-1.json"
                data = json.loads(path.read_text(encoding="utf-8"))
                _put(path, {**data, **change, "evidence": {**data["evidence"], **change.get("evidence", {})}})
            return make

        self._says(self._case(says(jvm_crashes=[{"file": "x"}])), "CONTRADICTORY", "crash of Java")
        self._says(self._case(says(evidence={"status": "REFUSED"})), "CONTRADICTORY", "judged REFUSED")
        self._says(self._case(says(evidence={"milestones": {}})), "INCOMPLETE", "did not show: combat")
        self._says(self._case(says(replaced_members=["Mod"])), "CONTRADICTORY", "played again under the same id")

        def nameless(p: Played) -> None:
            _write(p.working / "mod_info.json", '{"version": "1"}')
            p.digest = shipped_hash(p.working)
            p.manifest_id = p.manifest()
            p.line()
            p.record(workspace="Else", mod_id="else")

        self._says(self._case(nameless), "INCOMPLETE", "id is not known")

    def test_a_report_that_does_not_say_what_the_run_showed(self) -> None:
        self._says(self._case(lambda p: p.report("READY_FOR_LIVE_TEST")), "CONTRADICTORY", "READY_FOR_LIVE_TEST")

    def test_files_changed_since_and_another_build_are_stale(self) -> None:
        self._says(self._case(lambda p: _write(p.working / "data" / "x.csv", "id\n")), "STALE", "changed after")
        self._says(self._case(lambda p: p.line(game_build=RC9)), "STALE", RC9)
        self.assertEqual(self._case(lambda p: p.line(game_build=RC9), build=None)["verdict"], "SOUND")

    def test_what_was_never_recorded_is_incomplete(self) -> None:
        self._says(self._case(lambda p: p.record(seen=False)), "INCOMPLETE", "combat")
        self._says(self._case(lambda p: p.line(provenance="UNKNOWN")), "CONTRADICTORY", "provenance")

        def old_run(p: Played) -> None:
            p.manifest_id = None
            p.line()
            p.record()

        self._says(self._case(old_run), "INCOMPLETE", "without a manifest")

    def test_files_that_are_not_on_this_machine_are_unavailable_and_not_a_fault(self) -> None:
        def no_rig(p: Played) -> None:
            p.log.unlink()
            (p.logs / "RUN-1.manifest.json").unlink()

        row = self._case(no_rig)
        self._says(row, "UNAVAILABLE", "manifest is not here")
        self.assertEqual(row["evidence"], "LIVE")
        gone = self._case(lambda p: (p.queue / "_live" / "RUN-1.json").unlink())
        self.assertEqual((gone["verdict"], gone["evidence"]), ("UNAVAILABLE", "UNREADABLE"))

    def test_a_start_of_the_game_and_no_game_at_all_are_told_apart(self) -> None:
        self.assertEqual(self._case(lambda p: p.record(kind="boot"))["evidence"], "BOOT")
        never = self._case(lambda p: (p.workspace / "reports" / "live_runs.jsonl").unlink())
        self.assertEqual((never["verdict"], never["evidence"]), ("INCOMPLETE", "STATIC"))

    def test_the_command_lists_each_sort_and_ends_with_1_for_a_contradiction(self) -> None:
        with resolved_temp_dir() as root:
            played = Played(root)
            closed = played.queue / "Old" / "working"
            _write(closed / "mod_info.json", "{}")
            _write(closed / "reports" / "REVIVAL_REPORT.md", "SUPERSEDED\n")
            from bridgeforge.cli import main

            def run(*more: str) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = main(["evidence-audit", str(played.queue), "--build", RC10, "--jobs", "1", *more])
                return code, out.getvalue()

            code, text = run()
            self.assertEqual(code, 0, text)
            self.assertIn("1 closed by the owner", text)
            played.manifest(note="again")
            code, text = run()
            self.assertEqual(code, 1, text)
            self.assertIn("Mod: CONTRADICTORY (RUN-1)", text)
            self.assertEqual(run("--mod", "Nope")[0], 2)

    def test_a_run_that_was_not_a_clean_pass_contradicts(self) -> None:
        def changed(**more):
            def change(p: Played) -> None:
                path = p.queue / "_live" / f"{p.run}.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                evidence = {**record["evidence"], **more.pop("evidence", {})}
                _put(path, {**record, **more, "evidence": evidence})
            return change

        self._says(self._case(changed(jvm_crashes=["hs_err_pid7.log"])), evidence_audit.CONTRADICTORY, "a crash of Java")
        self._says(self._case(changed(evidence={"status": "UNACCEPTABLE", "problems": ["cut off"]})), evidence_audit.CONTRADICTORY, "UNACCEPTABLE: cut off")
        self._says(self._case(lambda p: p.record(mod_id=None)), evidence_audit.INCOMPLETE, "id is not known")

    def test_a_queue_with_nothing_to_look_at_is_not_well(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            (root / "queue" / "Raw Folder").mkdir(parents=True)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(main(["evidence-audit", str(root / "queue"), "--build", RC10]), 2)
        self.assertIn("not looked at: Raw Folder", out.getvalue())
        self.assertIn("nothing was looked at", err.getvalue())

    def test_no_target_is_said(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.targets.load_target", return_value=None):
            self.assertIsNone(evidence_audit._target_build())
            text = "\n".join(evidence_audit.lines_of(evidence_audit.audit(Played(root).queue, None, quiet=True)))
        self.assertIn("was not compared", text)


if __name__ == "__main__":
    unittest.main()

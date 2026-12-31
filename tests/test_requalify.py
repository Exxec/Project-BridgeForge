"""May a new game build be called proven (ROADMAP-3 115.2)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import requalify as rq, target_impact
from bridgeforge.cli import main
from bridgeforge.file_hash import tree_state
from bridgeforge.target_impact_inputs import mod_inputs
from bridgeforge.targets import core_identity, load_build, record_build, registry, set_target
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_evidence_audit import RC10, RC9, Played
from tests.test_target_bump import _core


class Proven:
    """A machine where everything speaks for RC10: one archived mod the build touches, played, and one it does not touch."""

    def __init__(self, root: Path):
        self.root, self.state, self.done = root, root / "bridgeforge-state", root / "Done"
        self.core = _core(root, "new", RC10)
        self.entry = record_build(self.state, self.core, previous=RC9)
        self.folder = self.state / "targets" / RC10
        played = Played(root)
        self.queue = root / "In operation"
        played.queue.rename(self.queue)
        self.runs = self.queue / "Mod" / "reports" / "live_runs.jsonl"
        for name, mod_id in (("Mod-1.0", "m"), ("Other-2.0", "other")):
            _write(self.done / name / name / "mod_info.json", (self.queue / "Mod/working/mod_info.json").read_text(encoding="utf-8") if mod_id == "m"
                   else json.dumps({"id": mod_id, "version": "1", "gameVersion": RC9}))
            _write(self.done / name / "ARCHIVE_NOTE.md", "ours")
        self.api({})
        self.impact({})
        self.audit({})
        self.saves({})
        self.rig(self.core)

    def put(self, path: Path, data: object) -> None:
        _write(path, json.dumps(data))

    def api(self, change: dict) -> None:
        self.put(self.folder / "api-diff.json", {"new": {"sha256": self.entry["core_fingerprint"]["starfarer.api.jar"], "unparseable": [], **change}, "summary": {"methods_removed": 1}})

    def impact(self, change: dict, touched: str = "CLEAN", members: tuple[str, ...] = ("a.B.c",)) -> None:
        records = [{"mod": "Done/Mod-1.0", "verdict": touched, "touches": {"members": list(members)}}, {"mod": "Done/Other-2.0", "verdict": "CLEAN", "touches": {"members": []}},
                   {"mod": "In operation/Mod", "verdict": "BREAKS"}]
        for record in records[:2]:
            folder = self.done / record["mod"].partition("/")[2]
            folder = folder / folder.name
            record.update(path=str(folder), mod_files=mod_inputs(folder, []))
        self.put(self.folder / "impact" / "TARGET_IMPACT.json", {"old_core_build": RC9, "new_core_build": RC10, "verdicts": {"CLEAN": 2}, "records": records, **change})

    def audit(self, change: dict, status: str = "CLEAN") -> None:
        self.put(self.done / "DONE_AUDIT.json", {"core": core_identity(self.core), "mods": [{"mod": name, "status": one, "archive_state": tree_state(self.done / name)}
                                                                                                         for name, one in (("Mod-1.0", status), ("Other-2.0", "CLEAN"))], **change})

    def saves(self, change: dict) -> None:
        case = {"case": "industry", "state": "REHEARSED", "target_core": self.entry["core_fingerprint"], **change}
        self.put(self.folder / rq.REHEARSAL, {"mode": "MIGRATION_REHEARSAL", "cases": [case]})

    def rig(self, core: Path) -> None:
        link = self.queue / "_rig-a" / "starsector-core"
        link.mkdir(exist_ok=True)
        (link / "starfarer_obf.jar").write_bytes((core / "starfarer_obf.jar").read_bytes())

    def line(self, **change) -> None:
        _write(self.runs, json.dumps({**json.loads(self.runs.read_text(encoding="utf-8")), **change}) + "\n")

    def judge(self, **options) -> dict:
        return rq.requalify(self.state, self.done, self.queue, RC10, **options)

    def gate(self, name: str) -> tuple[str, str]:
        gate = next(gate for gate in self.judge()["gates"] if gate["gate"] == name)
        return gate["state"], " | ".join(one["text"] for one in gate["said"])


class RequalifyTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = resolved_temp_dir()
        self.made = Proven(folder.__enter__())
        self.addCleanup(folder.__exit__, None, None, None)

    def _is(self, gate: str, state: str, words: str) -> None:
        found, text = self.made.gate(gate)
        self.assertEqual(found, state, text)
        self.assertIn(words, text)

    def test_all_evidence_is_there(self) -> None:
        result = self.made.judge()
        self.assertEqual(result["verdict"], rq.READY, rq.render(result))
        self.assertEqual({gate["state"] for gate in result["gates"]}, {rq.PASSED})
        self.assertEqual(result["mods"], {"Mod-1.0": {"state": rq.PASSED, "text": "RUN-1"}})
        self.assertIn("1 other archive(s) use nothing the new build changed", rq.render(result))
        self.assertIn("Starsector -> Project-Salvor", rq.render(result))
        self.assertNotIn("next:", rq.render(result))

    def test_a_copy_of_somebody_elses_mod_is_named_and_not_judged(self) -> None:
        _write(self.made.done / "Theirs-3.0" / "mod_info.json", json.dumps({"id": "theirs", "version": "3"}))
        result = self.made.judge()
        self.assertEqual((result["verdict"], result["not_ours"]), (rq.READY, ["Theirs-3.0"]))
        self.assertIn("Not judged, 1 folder(s) in Done/ that are not our archives (`set-aside` moves them out of the way): Theirs-3.0", rq.render(result))

    def test_the_core_is_gone_another_build_or_a_changed_copy(self) -> None:
        jar = self.made.core / "starfarer.api.jar"
        jar.write_bytes(jar.read_bytes() + b"patched")
        self._is("core", rq.FAILED, "its files are not the recorded ones")
        (self.made.core / "starfarer_obf.jar").unlink()
        self._is("core", rq.FAILED, "reports no build")
        self.made.core.rename(self.made.core.with_name("elsewhere"))
        self._is("core", rq.UNAVAILABLE, "is not on this machine")

    def test_the_api_comparison(self) -> None:
        self.made.api({"unparseable": ["a.B"]})
        self._is("api", rq.NOT_DONE, "1 class(es)")
        self.made.api({"sha256": "0" * 64})
        self._is("api", rq.OUTDATED, "another starfarer.api.jar")
        _write(self.made.folder / "api-diff.json", "{ cut")
        self._is("api", rq.NOT_DONE, "cannot be read")
        (self.made.folder / "api-diff.json").unlink()
        self._is("api", rq.NOT_DONE, "is not there")

    def test_the_comparison_of_the_archives(self) -> None:
        self.made.impact({"not_read": [{"mod": "Done/Odd"}]})
        self._is("archives", rq.NOT_DONE, "could not read 1: Done/Odd")
        self.made.impact({"not_read": [{"mod": "In operation/Locked"}]})
        self._is("archives", rq.PASSED, "target-impact:")
        self.made.impact({"new_core_build": RC9})
        self._is("archives", rq.OUTDATED, f"made against {RC9}")
        self._is("live", rq.NOT_DONE, "known only after target-impact")

    def test_the_scan_of_the_archives(self) -> None:
        for status, state in (("FINDINGS", rq.FAILED), ("PACKAGING", rq.FAILED), ("STALE", rq.NOT_DONE), ("NO_MOD_ROOT", rq.NOT_DONE)):
            with self.subTest(status):
                self.made.audit({}, status)
                self._is("archives", state, f"1 {status}: Mod-1.0")
        other = core_identity(self.made.core) or {}
        for core, words in ((None, "does not say which core"), ({**other, "build": RC9}, f"made against {RC9}"), ({**other, "fingerprint": {}}, "other files of it")):
            with self.subTest(words):
                self.made.audit({"core": core})
                self._is("archives", rq.OUTDATED, words)

    def test_an_archive_the_scan_did_not_see(self) -> None:
        folder = self.made.done / "Mod-1.0"
        before = folder.stat()
        _write(folder / "Mod-1.0" / "data" / "new.csv", "id\n")
        os.utime(folder, ns=(before.st_atime_ns, before.st_mtime_ns))  # a change further down leaves the folder's own time alone
        self._is("archives", rq.OUTDATED, "1 archive(s) are not the files the audit scanned: Mod-1.0")
        self.made.audit({"mods": [{"mod": "Mod-1.0", "status": "CLEAN"}]})  # an audit of before 2026-12-30 does not say what it scanned
        self._is("archives", rq.OUTDATED, "2 archive(s) are not the files")
        self.made.audit({})
        _write(self.made.done / "DONE_AUDIT.partial.jsonl", "{}\n")
        self._is("archives", rq.OUTDATED, "interrupted")

    def test_closed_archives_and_folders_of_ours_are_not_asked_about(self) -> None:
        self.assertEqual(rq.archives_of(self.made.done), {"Mod-1.0": ["m"], "Other-2.0": ["other"]})
        _write(self.made.done / "_replaced-2026" / "X" / "mod_info.json", "{}")
        with mock.patch.object(rq, "closed_archive_status", lambda folder: "SUPERSEDED" if folder.name == "Mod-1.0" else None):
            self.assertEqual(rq.archives_of(self.made.done), {"Other-2.0": ["other"]})

    def test_which_archives_have_to_be_played(self) -> None:
        archives = {"Mod-1.0": ["m"], "Other-2.0": ["other"], "Pack": ["p", "q"], "Later": ["l"]}
        records = [{"mod": "Done/Mod-1.0", "verdict": "REVIEW"}, {"mod": "Done/Other-2.0", "verdict": "CLEAN", "touches": {"members": []}},
                   {"mod": "Done/Pack/p", "verdict": "CLEAN"}, {"mod": "Done/Pack/q", "verdict": "CLEAN", "touches": {"members": ["a.B.c"]}}, {"mod": "In operation/Later", "verdict": "CLEAN"}]
        self.assertEqual(rq.must_be_played(archives, {"records": records}), (["Mod-1.0", "Pack", "Later"], 1))

    def _other(self) -> str | None:
        return self.made.judge()["mods"].get("Other-2.0", {}).get("state")

    def test_an_archive_that_is_not_the_one_compared_has_to_be_played(self) -> None:
        self.assertIsNone(self._other())
        info = self.made.done / "Other-2.0" / "Other-2.0" / "mod_info.json"
        text = info.read_text(encoding="utf-8")
        _write(info.parent / "data" / "new.csv", "id\n")
        self.assertEqual(self._other(), rq.NOT_DONE)
        self.made.impact({})
        self.assertIsNone(self._other())
        _write(info.parents[1] / "Second" / "mod_info.json", '{"id": "second", "version": "1"}')  # the archive became a pack of two
        self.assertEqual(self._other(), rq.NOT_DONE)
        (info.parents[1] / "Second" / "mod_info.json").unlink()
        for declared, expected in (("0.98a-RC8", rq.NOT_DONE), (RC9, None), (RC10, None)):
            with self.subTest(declared):
                _write(info, text.replace(RC9, declared))
                self.made.impact({})
                self.assertEqual(self._other(), expected)

    def test_a_comparison_that_cannot_show_a_change(self) -> None:
        self.made.impact({"old_core_build": RC10})
        self._is("archives", rq.OUTDATED, "with itself")
        self.made.impact({})
        path = self.made.folder / "impact" / "TARGET_IMPACT.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["records"][1]["mod_files"]
        self.made.put(path, data)
        self._is("archives", rq.OUTDATED, "does not say which files it compared")

    def test_a_run_counts_only_for_an_archive_with_the_files_that_were_played(self) -> None:
        _write(self.made.done / "Mod-1.0" / "Mod-1.0" / "data" / "only_in_archive.csv", "id\n")
        self.made.impact({})
        self._is("live", rq.OUTDATED, "Mod-1.0")
        self.assertIn("RUN-1 played other files than the archive's (workspace Mod)", self.made.judge()["mods"]["Mod-1.0"]["text"])

    def test_the_run_of_a_touched_mod(self) -> None:
        self.made.line(game_build=RC9)
        self._is("live", rq.OUTDATED, "1 of 1 mod(s) the new build touches: Mod-1.0")
        self.assertIn(RC9, self.made.judge()["mods"]["Mod-1.0"]["text"])
        self.made.line(game_build=RC10, verdict="FAIL")
        self._is("live", rq.NOT_DONE, "Mod-1.0")
        self.made.rig(_core(self.made.root, "old", RC9))
        self._is("live", rq.NOT_DONE, f"no rig in {self.made.queue} runs {RC10}")

    def test_a_missing_rig_is_no_matter_when_everything_was_played(self) -> None:
        self.made.rig(_core(self.made.root, "old", RC9))
        self.assertEqual(self.made.gate("live")[0], rq.PASSED)

    def test_a_locked_workspace_is_named_and_counts_only_when_a_run_is_missing(self) -> None:
        _write(self.made.queue / "Locked" / "working" / "mod_info.json", json.dumps({"id": "else", "version": "1"}))
        folders = target_impact._mod_folders

        def refused(place: Path) -> list[Path]:
            if place.name == "Locked":
                raise PermissionError(5, "Access is denied", str(place))
            return folders(place)

        with mock.patch.object(target_impact, "_mod_folders", refused), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(self.made.gate("live")[0], rq.PASSED)
            self.assertNotIn("Locked", self.made.gate("live")[1])
            self.made.line(game_build=RC10, verdict="FAIL")
            self._is("live", rq.NOT_DONE, "1 open workspace(s) could not be read, and may hold a missing run: Locked")
        self.assertIn("Locked is left out", said.getvalue())

    def test_what_a_workspace_is_worth(self) -> None:
        def row(verdict: str, evidence: str) -> dict:
            return {"verdict": verdict, "evidence": evidence, "test_id": "T", "problems": [{"kind": "INCOMPLETE", "text": "small"}, {"kind": verdict, "text": "why"}]}

        for verdict, evidence, expected in (("CONTRADICTORY", "LIVE", (rq.FAILED, "why")), ("STALE", "LIVE", (rq.OUTDATED, "why")), ("SOUND", "LIVE", (rq.PASSED, "T")),
                                            ("UNAVAILABLE", "LIVE", (rq.PASSED, "T")), ("SOUND", "BOOT", (rq.NOT_DONE, "it was only started, never played")),
                                            ("UNAVAILABLE", "UNREADABLE", (rq.UNAVAILABLE, "the files of its run are not on this machine"))):
            with self.subTest(verdict=verdict, evidence=evidence):
                self.assertEqual(rq._played(row(verdict, evidence)), expected)

    def test_the_best_workspace_counts_and_the_worst_mod_of_a_pack(self) -> None:
        rows = {("old", "m"): (rq.FAILED, "f"), ("new", "m"): (rq.PASSED, "p"), ("q", "q"): (rq.OUTDATED, "o")}
        by_id = {"m": ["old", "new"], "q": ["q"]}
        self.assertEqual(rq._of_archive(["m"], by_id, rows), (rq.PASSED, "p"))
        self.assertEqual(rq._of_archive(["m", "q"], by_id, rows), (rq.OUTDATED, "o"))
        self.assertEqual(rq._of_archive(["m", "nowhere"], by_id, rows)[0], rq.NOT_DONE)
        self.assertEqual(rq._of_archive([], by_id, rows)[0], rq.NOT_DONE)

    def test_the_rehearsal_on_copied_saves(self) -> None:
        for change, state, words in (({"state": "FAILED"}, rq.FAILED, "industry: FAILED"), ({"state": "NOT_REHEARSED", "problems": ["no pack"]}, rq.NOT_DONE, "no pack"),
                                     ({"target_core": None}, rq.OUTDATED, "does not say which core"), ({"target_core": {"starfarer.api.jar": "0"}}, rq.OUTDATED, "another core")):
            with self.subTest(words):
                self.made.saves(change)
                self._is("saves", state, words)
        for data in ({"mode": "MIGRATION_REHEARSAL", "cases": []}, {"mode": "OTHER", "cases": [{}]}):
            self.made.put(self.made.folder / rq.REHEARSAL, data)
            self._is("saves", rq.NOT_DONE, "holds no case")

    def test_a_gate_can_be_let_go_only_without_evidence_against_it(self) -> None:
        self.made.saves({"target_core": None})
        result = self.made.judge()
        self.assertEqual(result["verdict"], rq.INCOMPLETE)
        with self.assertRaisesRegex(rq.RequalifyError, "keeps the status OBSERVED"):
            rq.promote(self.made.state, result)
        self.assertEqual((load_build(self.made.state, RC10) or {})["status"], "OBSERVED")
        let_go = self.made.judge(excepted={"saves": "no save pack yet"})
        self.assertEqual(let_go["verdict"], rq.READY)
        self.assertIn("let go: no save pack yet", rq.render(let_go))
        rq.promote(self.made.state, let_go)
        self.assertEqual(record_build(self.made.state, self.made.core)["qualified"], {"without_evidence": {"saves": "no save pack yet"}})  # a refresh keeps it
        self.assertNotIn("qualified", registry(self.made.state)["builds"][0])
        self.assertNotIn("qualified", record_build(self.made.state, self.made.core, status="RETIRED"))
        self.made.saves({"state": "FAILED"})
        self.assertEqual(self.made.judge()["verdict"], rq.NOT_READY)
        with self.assertRaisesRegex(rq.RequalifyError, "saves failed"):
            self.made.judge(excepted={"saves": "never mind"})

    def test_the_last_known_good_record_is_named(self) -> None:
        record = {"schema_version": 1, "projects": {}, "contracts": {}, "links": [], "reasons": [], "host": {}, "label": "x", "at": "then", "game": {"build": RC9}}
        self.assertIn("nothing to compare with", rq.render(self.made.judge()))
        for name in ("20260101-000000-KNOWN_GOOD", "20260301-000000-NOT_KNOWN_GOOD"):
            self.made.put(self.made.state / "suite-snapshots" / f"{name}.json", record)
        _write(self.made.state / "suite-snapshots" / "20260201-000000-KNOWN_GOOD.json", "cut")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            result = self.made.judge()
        self.assertIn("20260201", said.getvalue())
        self.assertEqual(result["last_known_good"], {"file": "20260101-000000-KNOWN_GOOD.json", "at": "then", "build": RC9})
        self.assertIn(f"20260101-000000-KNOWN_GOOD.json ({RC9})", rq.render(result))

    def test_without_an_archive_there_is_nothing_to_say(self) -> None:
        with self.assertRaisesRegex(rq.RequalifyError, "is not a folder"):
            rq.requalify(self.made.state, self.made.root / "nowhere", self.made.queue, RC10)

    def _command(self, *args: str) -> tuple[int, str, str]:
        with mock.patch.dict(os.environ, {"BRIDGEFORGE_DATA_ROOT": str(self.made.root)}), mock.patch.object(rq.targets, "state_dir", lambda: self.made.state), \
                mock.patch("bridgeforge.target_bump.state_dir", lambda: self.made.state), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said:
            return main(list(args)), out.getvalue(), said.getvalue()

    def test_the_command(self) -> None:
        code, _out, said = self._command("requalify", "--jobs", "1", "--quiet")
        self.assertEqual((code, said.strip()), (2, "requalify: no build named and no target set"))
        self.assertEqual(self._command("requalify", RC9)[0], 2)
        set_target(self.made.state, self.made.core)
        code, out, _said = self._command("requalify", "--jobs", "1", "--quiet", "--json")
        self.assertEqual((code, json.loads(out)["verdict"]), (0, rq.READY))
        self.made.saves({"target_core": None})
        self.assertEqual(self._command("requalify", RC10, "--jobs", "1", "--quiet")[0], 3)
        self.assertEqual(self._command("requalify", RC10, "--jobs", "1", "--quiet", "--promote")[0], 2)
        with self.assertRaises(SystemExit):
            self._command("requalify", "--except", "saves=")
        code, _out, said = self._command("requalify", RC10, "--jobs", "1", "--quiet", "--promote", "--except", "saves=owner: no pack yet")
        self.assertEqual(code, 0, said)
        self.assertEqual((load_build(self.made.state, RC10) or {})["status"], "QUALIFIED")
        self.made.audit({}, "FINDINGS")
        self.assertEqual(self._command("requalify", RC10, "--jobs", "1", "--quiet")[0], 1)

    def test_the_word_qualified_is_not_set_by_hand(self) -> None:
        code, _out, said = self._command("target", "set", str(self.made.core), "--status", "QUALIFIED")
        self.assertEqual(code, 2)
        self.assertIn("requalify BUILD --promote", said)
        rq.promote(self.made.state, self.made.judge())
        self.assertEqual(self._command("target", "set", str(self.made.core), "--status", "QUALIFIED")[0], 0)


if __name__ == "__main__":
    unittest.main()

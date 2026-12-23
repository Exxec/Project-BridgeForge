"""`bridgeforge revive-batch` (ROADMAP-3 95.3): intake, revive, one decision sheet, the answers, revive again."""
from __future__ import annotations

import csv
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import revive_batch
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE
from bridgeforge.escalation.escalation_sheet import read_sheet
from bridgeforge.revive_batch import batch_path, BatchError, finish, next_sheet, render, start
from tests.support import resolved_temp_dir, write_text as _write

DECISION, INPUT, AUTO = "settings-json-override-breadth", "csv-vanilla-row-override", "faction-known-lists-missing"
TIERS = {DECISION: "decision", INPUT: "input", AUTO: "auto"}


class FakeRevive:
    """Writes the packets `revive` would for each mod's open findings. A finding closes when it is in the mod's baseline, when its
    fixer was named, or when `fixed` holds it (the input fixer ran)."""

    def __init__(self, open_findings: dict[str, list[str]], agent: dict[str, int] | None = None) -> None:
        self.open, self.agent, self.fixed, self.calls = open_findings, agent or {}, set(), []
        self.interrupt_at: str | None = None

    def __call__(self, workspace: Path, *, approve=None, **_options) -> dict:
        name = workspace.name
        self.calls.append((name, tuple(approve or ())))
        if self.interrupt_at == name:
            self.interrupt_at = None
            raise KeyboardInterrupt
        baseline = workspace / "working" / "reports" / "baseline.json"
        accepted = baseline.read_text(encoding="utf-8") if baseline.is_file() else ""
        left = [f for f in self.open.get(name, []) if f"{f}|" not in accepted and f not in (approve or ()) and (name, f) not in self.fixed]
        packets = [{"id": f"{f}--mod", "finding": f, "tier": TIERS[f], "kind": "owner",
                    "findings": [{"id": f, "file": "data/x.csv", "evidence": [f"of:{name}"], "classification": "REVIEW", "explanation": f"About {f}."}]}
                   for f in left]
        packets += [{"id": f"code--{n}", "finding": "code", "tier": "code", "kind": "agent", "findings": []} for n in range(self.agent.get(name, 0))]
        folder = workspace / "reports" / "escalations"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.json"):
            old.unlink()
        for packet in packets:
            _write(folder / f"{packet['id']}.json", json.dumps(packet))
        status = "ESCALATED" if packets else "UNATTENDED_DONE"
        _write(workspace / "reports" / "revive" / "REVIVE.json", json.dumps({"status": status, "packets": packets}))
        return {"status": status, "packets": packets}


class BatchTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = resolved_temp_dir()
        self.root = holder.__enter__()
        self.addCleanup(holder.__exit__, None, None, None)
        self.queue, self.core, self.sheet = self.root / "In operation", self.root / "core", self.root / "sheet.csv"
        self.core.mkdir()
        ready = mock.patch("bridgeforge.probe.probe_group.ready_workspaces", side_effect=self._ready)
        ready.start()
        self.addCleanup(ready.stop)

    def _ready(self, queue: Path) -> list[Path]:
        return [p.parents[2] for p in queue.glob("*/reports/revive/REVIVE.json") if json.loads(p.read_text(encoding="utf-8"))["status"] == "UNATTENDED_DONE"]

    def _workspace(self, *names: str) -> None:
        for name in names:
            _write(self.queue / name / "working" / "mod_info.json", json.dumps({"id": name, "name": name, "version": "1"}))

    def _start(self, revive: FakeRevive, *mods: str) -> dict:
        return start(list(mods), repo_root=self.root, vanilla_core=self.core, sheet=self.sheet, quiet=True, revive_one=revive)

    def _answer(self, answers: dict[str, str], sheet: Path | None = None) -> None:
        sheet = sheet or self.sheet
        rows = read_sheet(sheet)
        for row in rows:
            row["answer"] = answers.get(row["finding"], "")
            row["reason"] = "looked at it" if row["answer"] else ""
        with sheet.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def _fixer(self, revive: FakeRevive, fail: str | None = None):
        """Stands in for compute_fix and apply_fix: applying closes the finding."""
        def plan(workspace, finding, _core):
            if workspace.name == fail:
                raise BatchError("no exact row")
            return mock.Mock(mod=workspace.name, finding=finding, mod_root=workspace, changes=[mock.Mock(path=workspace / "data" / "x.csv")])

        applied = []
        both = [mock.patch.object(revive_batch, "_plan", side_effect=plan),
                mock.patch("bridgeforge.fixers.apply_fix", side_effect=lambda p: (applied.append((p.mod, p.finding)), revive.fixed.add((p.mod, p.finding))))]
        for patch in both:
            patch.start()
            self.addCleanup(patch.stop)
        return applied

    def test_the_sheet_holds_every_owner_question_of_this_batch_and_no_other_mods(self) -> None:
        self._workspace("A", "B", "Other")
        everything = FakeRevive({"A": [DECISION, INPUT, AUTO], "B": [INPUT], "Other": [DECISION]}, agent={"B": 2})
        everything(self.queue / "Other")
        self._fixer(everything, fail="B")
        result = self._start(everything, "A", "B")
        rows = {row["finding"]: row for row in read_sheet(self.sheet)}
        self.assertEqual({f: (r["mods"], r["can_answer"]) for f, r in rows.items()}, {
            DECISION: ("A", "accept;skip"), INPUT: ("A;B", "fix;accept;skip"), AUTO: ("A", "fix;approve-fixer;accept;skip")})
        self.assertEqual(rows[INPUT]["fix_changes"], "A: 1 file(s), data/x.csv;B: cannot run: no exact row")
        self.assertEqual([(m["workspace"], m["state"], m["questions"], m["agent_packets"]) for m in result["mods"]],
                         [("A", "QUESTIONS", 3, 0), ("B", "QUESTIONS", 1, 2)])
        self.assertIn("revive-batch finish", render(result))

    def test_finish_applies_each_answer_to_this_batch_only_and_reports_the_mods_ready(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION, INPUT, AUTO], "B": [INPUT]})
        applied = self._fixer(revive)
        self._start(revive, "A", "B")
        self._answer({DECISION: "accept", INPUT: "fix", AUTO: "fix"})
        revive.calls.clear()
        result = finish(self.sheet, quiet=True, revive_one=revive)
        self.assertEqual(sorted(applied), [("A", INPUT), ("B", INPUT)])
        self.assertEqual(revive.calls, [("A", (AUTO,)), ("B", ())])
        self.assertFalse((self.queue / "AUTOMATION_POLICY.json").exists())  # `fix` is no standing approval
        self.assertIn(f"{DECISION}|", (self.queue / "A" / "working" / "reports" / "baseline.json").read_text(encoding="utf-8"))
        self.assertEqual([m["state"] for m in result["mods"]], ["READY_FOR_LIVE_TEST"] * 2)
        self.assertIsNone(result["sheet"])
        with self.assertRaisesRegex(BatchError, "already finished"):
            finish(self.sheet, quiet=True, revive_one=revive)

    def test_an_unanswered_or_skipped_row_changes_nothing_and_is_asked_again_on_a_follow_up_sheet(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION, INPUT]})
        applied = self._fixer(revive)
        self._start(revive, "A")
        self._answer({DECISION: "skip"})
        result = finish(self.sheet, quiet=True, revive_one=revive)
        self.assertEqual((applied, (self.queue / RULINGS_FILE).exists()), ([], False))
        follow_up = self.root / "sheet-2.csv"
        self.assertEqual((result["sheet"], result["rows"]), (str(follow_up), 2))
        self._answer({DECISION: "accept", INPUT: "fix"}, follow_up)
        self.assertEqual([m["state"] for m in finish(follow_up, quiet=True, revive_one=revive)["mods"]], ["READY_FOR_LIVE_TEST"])

    def test_a_bad_answer_stops_before_the_revive_and_a_second_finish_applies_only_what_is_left(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION, INPUT]})
        applied = self._fixer(revive)
        self._start(revive, "A")
        self._answer({DECISION: "fix", INPUT: "fix"})  # a decision has no fixer
        revive.calls.clear()
        result = finish(self.sheet, quiet=True, revive_one=revive)
        self.assertEqual((result["status"], revive.calls, applied), ("ANSWERS_NEED_CORRECTION", [], [("A", INPUT)]))
        self.assertIn("'fix' is not one of accept, skip", render(result))
        self._answer({DECISION: "accept", INPUT: "fix"})
        self.assertEqual(finish(self.sheet, quiet=True, revive_one=revive)["status"], "DONE")
        self.assertEqual(applied, [("A", INPUT)])  # not run twice

    def test_an_interrupted_finish_goes_on_without_applying_anything_twice(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION], "B": [DECISION]})
        self._fixer(revive)
        self._start(revive, "A", "B")
        self._answer({DECISION: "accept"})
        revive.calls.clear()
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            finish(self.sheet, quiet=True, revive_one=revive)
        result = finish(self.sheet, quiet=True, revive_one=revive)
        self.assertEqual([name for name, _ in revive.calls], ["A", "B", "B"])
        self.assertEqual(len((self.queue / RULINGS_FILE).read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual([m["state"] for m in result["mods"]], ["READY_FOR_LIVE_TEST"] * 2)

    def test_a_fix_that_fails_for_one_mod_is_not_run_again_on_the_others(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [INPUT], "B": [INPUT]})
        applied = self._fixer(revive, fail="B")
        self._start(revive, "A", "B")
        self._answer({INPUT: "fix"})
        for _ in range(2):
            result = finish(self.sheet, quiet=True, revive_one=revive)
            self.assertEqual([e["error"] for e in result["errors"]], ["B: no exact row"])
        self.assertEqual(applied, [("A", INPUT)])

    def test_another_batch_does_not_take_over_an_interrupted_ones_results(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION], "B": [DECISION]})
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            self._start(revive, "A", "B")
        revive.calls.clear()
        start(["A", "B"], repo_root=self.root, vanilla_core=self.core, sheet=self.root / "new.csv", quiet=True, revive_one=revive)
        self.assertEqual([name for name, _ in revive.calls], ["A", "B"])

    def test_a_row_edited_to_name_a_mod_outside_the_batch_does_not_touch_it(self) -> None:
        self._workspace("A", "Other")
        revive = FakeRevive({"A": [INPUT, DECISION], "Other": [INPUT, DECISION]})
        revive(self.queue / "Other")
        applied = self._fixer(revive)
        self._start(revive, "A")
        self._answer({INPUT: "fix", DECISION: "accept"})
        self.sheet.write_text(self.sheet.read_text(encoding="utf-8").replace(",A,", ",Other,"), encoding="utf-8")
        result = finish(self.sheet, quiet=True, revive_one=revive)
        self.assertEqual((applied, [e["error"] for e in result["errors"]]), ([], ["Other is not in this batch"] * 2))
        self.assertFalse((self.queue / RULINGS_FILE).exists())

    def test_a_zip_and_a_folder_are_taken_in_once_and_a_bad_source_does_not_stop_the_rest(self) -> None:
        info = json.dumps({"id": "zipped", "name": "Zipped", "version": "1", "gameVersion": "0.98a"})
        with zipfile.ZipFile(self.root / "z.zip", "w") as archive:
            archive.writestr("Zipped/mod_info.json", info)
        _write(self.root / "downloads" / "Raw" / "mod_info.json", info.replace("ipped", "aw"))
        revive = FakeRevive({"zipped": [DECISION]})
        sources = [str(self.root / "z.zip"), str(self.root / "downloads" / "Raw"), "NoSuchMod"]
        revive.interrupt_at = "zipped"
        with self.assertRaises(KeyboardInterrupt):
            self._start(revive, *sources)
        result = self._start(revive, *sources)  # resumes: neither mod is taken in twice
        self.assertEqual([item["source"] for item in result["not_taken_in"]], ["NoSuchMod"])
        self.assertEqual(sorted(m["workspace"] for m in result["mods"]), sorted(json.loads(batch_path(self.sheet).read_text(encoding="utf-8"))["workspaces"].values()))
        self.assertEqual(len(result["mods"]), 2)
        self.assertEqual(sorted(p.name for p in (self.root / "downloads" / "Raw").iterdir()), ["mod_info.json"])  # only read

    def test_start_refuses_a_sheet_that_exists_and_leaves_no_record_when_nothing_is_asked(self) -> None:
        self._workspace("A")
        result = self._start(FakeRevive({}), "A")
        self.assertEqual((result["sheet"], result["mods"][0]["state"], batch_path(self.sheet).exists()), (None, "READY_FOR_LIVE_TEST", False))
        _write(self.sheet, "answers")
        with self.assertRaisesRegex(BatchError, "may hold answers"):
            self._start(FakeRevive({}), "A")
        self.assertEqual(self.sheet.read_text(encoding="utf-8"), "answers")

    def test_finish_needs_a_sheet_of_its_own(self) -> None:
        with self.assertRaisesRegex(BatchError, "revive-batch start"):
            finish(self.sheet, quiet=True)

    def test_follow_up_names_never_reuse_a_sheet(self) -> None:
        _write(self.root / "sheet-2.csv", "")
        self.assertEqual(next_sheet(self.sheet).name, "sheet-3.csv")
        self.assertEqual(next_sheet(self.root / "sheet-2.csv").name, "sheet-3.csv")
        self.assertEqual(next_sheet(self.root / "batch-a.csv").name, "batch-a-2.csv")


if __name__ == "__main__":
    unittest.main()

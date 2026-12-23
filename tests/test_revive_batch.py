"""`bridgeforge revive-batch` (ROADMAP-3 95.3): intake, revive, one decision sheet, the answers, revive again."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import revive_batch
from bridgeforge.revive_batch import batch_path, BatchError, finish, next_sheet, render, start
from bridgeforge.revive_batch_sheet import read_answers, SheetError
from tests.support import resolved_temp_dir, write_text as _write

DECISION, INPUT, AUTO = "settings-json-override-breadth", "csv-vanilla-row-override", "faction-known-lists-missing"
WORK_FILE = "shippable-work-file"
TIERS = {DECISION: "decision", INPUT: "input", AUTO: "auto", WORK_FILE: "auto"}
SECOND, SAME_KEY, HELD = "#2", "#k", "~"  # suffixes: another question about the finding; one with the same baseline key; a fix revive holds
READY = "READY_FOR_LIVE_TEST"


class FakeRevive:
    """Writes the REVIVE.json, packets and report `revive` would for each mod's open findings. A finding closes when its key is in the
    mod's baseline, when `fixed` holds it (its fixer ran) or when its automatic fixer is approved for the run. A mod left with
    automatic fixes only ends FIXES_PENDING, as in revive."""

    def __init__(self, open_findings: dict[str, list[str]], agent: dict[str, int] | None = None, blocked: tuple[str, ...] = ()) -> None:
        self.open, self.agent, self.blocked, self.fixed = open_findings, agent or {}, blocked, set()
        self.calls: list[str] = []
        self.approved: list[tuple[str, str]] = []
        self.stuck: set[str] = set()  # approved fixers revive could not apply
        self.interrupt_at: str | None = None

    def _finding(self, name: str, item: str) -> dict:
        finding = item.split("#")[0].removesuffix(HELD)
        second = "#" in item
        return {"id": finding, "file": f"data/{'b' if SECOND in item else 'a'}.csv", "evidence": [f"of:{name}"], "classification": "REVIEW",
                "explanation": f"Another matter about {finding}." if second else f"About {finding}."}

    def __call__(self, workspace: Path, **options) -> dict:
        name = workspace.name
        self.calls.append(name)
        if self.interrupt_at == name:
            self.interrupt_at = None
            raise KeyboardInterrupt
        for finding in options.get("approve") or []:
            self.approved.append((name, finding))
            self.fixed.add((name, finding))
        baseline = workspace / "working" / "reports" / "baseline.json"
        accepted = set(json.loads(baseline.read_text(encoding="utf-8"))["findings"]) if baseline.is_file() else set()
        left = [f for f in (self._finding(name, item) for item in self.open.get(name, []))
                if f"{f['id']}|{f['file']}|{f['evidence'][0]}" not in accepted and (name, f["id"]) not in self.fixed]
        packets = [{"id": f"{f['id']}--{n}", "finding": f["id"], "tier": TIERS[f["id"]], "kind": "owner", "findings": [f],
                    "fixer": {"state": "AWAITING_APPROVAL", "files": ["data/auto.json"]}
                    if TIERS[f["id"]] == "auto" and f"{f['id']}{HELD}" not in self.open[name]
                    else {"state": "FIXER_REFUSED", "files": ["data/auto.json"]}} for n, f in enumerate(left)]
        packets += [{"id": f"code--{n}", "finding": "code", "tier": "code", "kind": "agent", "findings": []} for n in range(self.agent.get(name, 0))]
        folder = workspace / "reports" / "escalations"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.json"):
            old.unlink()
        for packet in packets:
            _write(folder / f"{packet['id']}.json", json.dumps(packet))
        status = "UNATTENDED_DONE" if not packets else "FIXES_PENDING" if {p["tier"] for p in packets} == {"auto"} else "ESCALATED"
        draft = {"status": "NOT_DRAFTED"} if packets else {"status": "BLOCKED", "blocking": ["2 compile problems"]} if name in self.blocked else {"status": "WRITTEN"}
        if draft["status"] == "WRITTEN":
            _write(workspace / "working" / "reports" / "REVIVAL_REPORT.md", READY + "\n")
        result = {"status": status, "packets": packets, "target": "0.98.5a-RC10", "reference_core": None, "report_draft": draft,
                  "applied": [{"finding": f, "files": [name]} for f in options.get("approve") or [] if f not in self.stuck
                              for name in ("data/auto.json", "data/a.csv")]}  # one entry per file, as revive records them
        _write(workspace / "reports" / "revive" / "REVIVE.json", json.dumps(result))
        return result


class BatchCase(unittest.TestCase):
    def setUp(self) -> None:
        holder = resolved_temp_dir()
        self.root = holder.__enter__()
        self.addCleanup(holder.__exit__, None, None, None)
        self.queue, self.core, self.sheet = self.root / "In operation", self.root / "core", self.root / "sheet.csv"
        self.core.mkdir()

    def _workspace(self, *names: str, version: str = "0.98a") -> None:
        for name in names:
            _write(self.queue / name / "working" / "mod_info.json", json.dumps({"id": name, "name": name, "version": "1", "gameVersion": version}))

    def _start(self, revive: FakeRevive, *mods: str, sheet: Path | None = None) -> dict:
        return start(list(mods), repo_root=self.root, vanilla_core=self.core, sheet=sheet or self.sheet, quiet=True, revive_one=revive)

    def _finish(self, revive: FakeRevive, sheet: Path | None = None) -> dict:
        return finish(sheet or self.sheet, quiet=True, revive_one=revive)

    def _write_rows(self, rows: list[dict], sheet: Path | None = None) -> None:
        with (sheet or self.sheet).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def _answer(self, answers: dict[str, str], sheet: Path | None = None) -> None:
        """Answers by finding; `finding#2` is the row of its second question."""
        rows = read_answers(sheet or self.sheet)
        for row in rows:
            key = row["finding"] + (SECOND if row["question"].startswith("Another") else "")
            row["answer"] = answers.get(key, "")
            row["reason"] = "looked at it" if row["answer"] else ""
        self._write_rows(rows, sheet)

    def _fixer(self, revive: FakeRevive, cannot: str | None = None) -> list[tuple[str, str]]:
        """Stands in for the input-tier fixers: applying one closes every finding of its id in the mod, as the real ones do."""
        applied: list[tuple[str, str]] = []

        def run(workspace, finding, _findings, _core, *, apply):
            if workspace.name == cannot:
                return [], ["no exact row"]
            if apply:
                applied.append((workspace.name, finding))
                revive.fixed.add((workspace.name, finding))
                _write(workspace / "working" / "data" / "fixed.csv", f"{finding}\n")  # so a resume finds the files changed
            return ["data/a.csv"], []

        patch = mock.patch.object(revive_batch, "_run_fixer", side_effect=run)
        patch.start()
        self.addCleanup(patch.stop)
        return applied

    def _baseline(self, name: str) -> set[str]:
        path = self.queue / name / "working" / "reports" / "baseline.json"
        return {key.split("|")[0] + ("" if "a.csv" in key else SECOND) for key in json.loads(path.read_text(encoding="utf-8"))["findings"]} if path.is_file() else set()

    def _states(self, result: dict) -> dict[str, str]:
        return {mod["workspace"]: mod["state"] for mod in result["mods"]}


class SheetTests(BatchCase):
    def test_the_sheet_holds_every_owner_question_of_this_batch_and_no_other_mods(self) -> None:
        self._workspace("A", "B", "Other")
        revive = FakeRevive({"A": [DECISION, INPUT, AUTO], "B": [INPUT, AUTO + HELD], "Other": [DECISION]}, agent={"B": 2})
        revive(self.queue / "Other")
        self._fixer(revive, cannot="B")
        result = self._start(revive, "A", "B")
        rows = {(row["finding"], row["mods"]): row for row in read_answers(self.sheet)}
        self.assertEqual({key: row["can_answer"] for key, row in rows.items()}, {
            (DECISION, "A"): "accept;skip", (INPUT, "A;B"): "fix;accept;skip", (AUTO, "A;B"): "fix;accept;skip"})
        self.assertEqual(rows[(AUTO, "A;B")]["fix_changes"], "A: changes 2 file(s), data/a.csv, data/auto.json")  # B's is held by revive: not offered
        self.assertTrue(all(row["group"].startswith("Q") for row in rows.values()))  # `2024-3` is a date to Excel
        self.assertEqual(rows[(INPUT, "A;B")]["fix_changes"], "A: changes 1 file(s), data/a.csv;B: cannot run: no exact row")
        self.assertEqual(rows[(INPUT, "A;B")]["files"], "A: data/a.csv;B: data/a.csv")
        self.assertEqual([(m["workspace"], m["state"], m["questions"], m["agent_packets"]) for m in result["mods"]],
                         [("A", "QUESTIONS", 3, 0), ("B", "QUESTIONS", 2, 2)])
        self.assertIn("revive-batch finish", render(result))

    def test_a_mod_left_with_fixer_approvals_only_is_asked_about_and_can_be_accepted(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [AUTO]})
        self._fixer(revive)
        self.assertEqual(self._start(revive, "A")["rows"], 1)
        self.assertEqual(read_answers(self.sheet)[0]["can_answer"], "fix;accept;skip")
        self._answer({AUTO: "accept"})
        self.assertEqual(self._states(self._finish(revive)), {"A": READY})
        self.assertEqual(self._baseline("A"), {AUTO})

    def test_excel_forms_are_read_and_a_sheet_without_an_answer_column_is_refused(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION]})
        self._start(revive, "A")
        self._answer({DECISION: "accept"})
        rows = read_answers(self.sheet)
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), delimiter=";", lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)
        self.sheet.write_bytes(b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8"))
        self.assertEqual(read_answers(self.sheet), rows)
        self.sheet.write_bytes("group;finding;mods;answer;reason\r\nG001;x;A;accept;déjà".encode("cp1252"))
        with self.assertRaisesRegex(SheetError, "CSV UTF-8"):
            self._finish(revive)
        self.sheet.write_text("group,finding,mods,reason\nG001,x,A,x\n", encoding="utf-8")
        with self.assertRaisesRegex(SheetError, "no answer column"):
            self._finish(revive)

    def test_columns_a_person_deletes_cannot_widen_an_answer(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION, DECISION + SECOND]})
        self._start(revive, "A")
        self._answer({DECISION: "accept", DECISION + SECOND: "skip"})
        kept = [{k: row[k] for k in ("group", "finding", "mods", "answer", "reason")} for row in read_answers(self.sheet)]
        self._write_rows(kept)
        self._finish(revive)
        self.assertEqual(self._baseline("A"), {DECISION})


class FinishTests(BatchCase):
    def test_finish_applies_each_answer_to_this_batch_only_and_reports_the_mods_ready(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION, INPUT, AUTO], "B": [INPUT]})
        applied = self._fixer(revive)
        self._start(revive, "A", "B")
        self._answer({DECISION: "accept", INPUT: "fix", AUTO: "fix"})
        result = self._finish(revive)
        self.assertEqual((sorted(applied), revive.approved), ([("A", INPUT), ("B", INPUT)], [("A", AUTO)]))
        self.assertIn(f"FIX  {AUTO}: A (data/a.csv, data/auto.json)", render(result))
        for name in ("AUTOMATION_POLICY.json", "ESCALATION_RULINGS.jsonl"):  # nothing for the whole queue
            self.assertFalse((self.queue / name).exists())
        self.assertIn("looked at it", (self.queue / "A" / "reports" / "ESCALATION_REVIEW.md").read_text(encoding="utf-8"))
        self.assertEqual((self._baseline("A"), self._baseline("B")), ({DECISION}, set()))
        self.assertEqual((self._states(result), result["sheet"]), ({"A": READY, "B": READY}, None))
        with self.assertRaisesRegex(BatchError, "already finished"):
            self._finish(revive)

    def test_a_fix_never_touches_a_finding_answered_otherwise_or_accepted_before(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [INPUT, INPUT + SECOND]})
        applied = self._fixer(revive)
        self._start(revive, "A")
        for other in ("accept", "skip", ""):
            self._answer({INPUT: "fix", INPUT + SECOND: other})
            result = self._finish(revive)
            self.assertEqual(result["status"], "ANSWERS_NEED_CORRECTION")
            self.assertIn("is not answered `fix` for it", render(result))
        _write(self.queue / "A" / "working" / "reports" / "baseline.json", json.dumps({"findings": [f"{INPUT}|data/old.csv|x"]}))
        self._answer({INPUT: "fix", INPUT + SECOND: "fix"})
        self.assertIn("an accepted", render(self._finish(revive)))
        self.assertEqual(applied, [])

    def test_questions_with_one_baseline_key_are_accepted_together_or_not_at_all(self) -> None:
        # Dassault-Mikoyan-Engineering-dev has six questions on one key: accepting one would have closed the other five.
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION, DECISION + SAME_KEY]})
        self._start(revive, "A")
        self._answer({DECISION: "accept", DECISION + SECOND: "skip"})
        self.assertIn("accepting this also accepts", render(self._finish(revive)))
        self.assertEqual(self._baseline("A"), set())
        self._answer({DECISION: "accept", DECISION + SECOND: "accept"})
        self.assertEqual(self._states(self._finish(revive)), {"A": READY})

    def test_a_row_of_an_older_sheet_answers_nothing(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION]})
        self._start(revive, "A")
        old = read_answers(self.sheet)
        self._answer({DECISION: "skip"})
        self._finish(revive)
        follow_up = self.root / "sheet.2.csv"
        self._write_rows([{**old[0], "answer": "accept", "reason": "x"}], follow_up)
        self.assertIn("no such question on this sheet", render(self._finish(revive, follow_up)))

    def test_an_approved_fix_revive_did_not_apply_is_said(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [AUTO]})
        revive.stuck.add(AUTO)
        self._start(revive, "A")
        self._answer({AUTO: "fix"})
        text = render(self._finish(revive))
        self.assertIn("A: revive did not apply this fix", text)
        self.assertNotIn(f"FIX  {AUTO}", text)

    def test_a_wrong_answer_applies_nothing_at_all(self) -> None:
        self._workspace("A", "Other")
        revive = FakeRevive({"A": [DECISION, INPUT], "Other": [DECISION]})
        revive(self.queue / "Other")
        applied = self._fixer(revive)
        self._start(revive, "A")
        good = {DECISION: "accept", INPUT: "fix"}
        cases = []
        self._answer({**good, DECISION: "fix"})  # a decision has no fixer
        cases.append(("'fix' is not one of accept, skip", read_answers(self.sheet)))
        self._answer(good)
        rows = read_answers(self.sheet)
        cases.append(("needs a reason", [{**r, "reason": ""} for r in rows]))
        cases.append(("Other was not asked this question", [{**r, "mods": "A;Other"} for r in rows]))
        cases.append(("no such question", [*rows, {**rows[0], "group": "G099"}]))
        cases.append((f"about {rows[0]['finding']}, not other-finding", [{**rows[0], "finding": "other-finding"}, *rows[1:]]))
        cases.append(("names no mod", [{**rows[0], "mods": ""}, *rows[1:]]))
        cases.append(("A has two different answers", [*rows, {**rows[0], "answer": "skip"}]))
        revive.calls.clear()
        for text, changed in cases:
            with self.subTest(text=text):
                self._write_rows(changed)
                result = self._finish(revive)
                self.assertEqual(result["status"], "ANSWERS_NEED_CORRECTION")
                self.assertIn(text, render(result))
        self.assertEqual((applied, revive.calls, self._baseline("A"), self._baseline("Other")), ([], [], set(), set()))
        self._write_rows(rows)
        self.sheet.write_text(self.sheet.read_text(encoding="utf-8").rstrip("\n") + "," * 12 + "keep it\n", encoding="utf-8")
        self.assertIn("more cells than columns", render(self._finish(revive)))
        self._write_rows(rows)
        self.assertEqual(self._states(self._finish(revive)), {"A": READY})

    def test_a_row_can_be_split_to_answer_its_mods_differently(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION], "B": [DECISION]})
        self._start(revive, "A", "B")
        self._answer({DECISION: "accept"})
        row, = read_answers(self.sheet)
        self._write_rows([{**row, "mods": "A"}, {**row, "mods": "B", "answer": "skip"}])
        self.assertEqual(self._states(self._finish(revive)), {"A": READY, "B": "QUESTIONS"})
        self.assertEqual((self._baseline("A"), self._baseline("B")), ({DECISION}, set()))

    def test_a_mod_that_changed_since_the_sheet_is_not_touched(self) -> None:
        for change, text in (("closed", "closed or live-validated"), ("revived", "revived again"), ("edited", "working copy was changed")):
            with self.subTest(change=change):
                name = f"M-{change}"
                sheet = self.root / f"{change}.csv"
                self._workspace(name)
                revive = FakeRevive({name: [INPUT]})
                applied = self._fixer(revive)
                self._start(revive, name, sheet=sheet)
                self._answer({INPUT: "fix"}, sheet)
                if change == "closed":
                    _write(self.queue / name / "working" / "reports" / "REVIVAL_REPORT.md", "LIVE_VALIDATED\n")
                elif change == "edited":
                    _write(self.queue / name / "working" / "data" / "hand.csv", "id\n")
                else:
                    revive.open[name].append(DECISION)
                    revive(self.queue / name)
                result = self._finish(revive, sheet)
                self.assertEqual((result["status"], applied), ("ANSWERS_NEED_CORRECTION", []))
                self.assertIn(text, render(result))

    def test_an_unanswered_or_skipped_row_changes_nothing_and_is_asked_again_on_a_follow_up_sheet(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION, INPUT]})
        applied = self._fixer(revive)
        self._start(revive, "A")
        self._answer({DECISION: "skip"})
        result = self._finish(revive)
        self.assertEqual((applied, self._baseline("A")), ([], set()))
        follow_up = self.root / "sheet.2.csv"
        self.assertEqual((result["sheet"], result["rows"]), (str(follow_up), 2))
        self._answer({DECISION: "accept", INPUT: "fix"}, follow_up)
        self.assertEqual(self._states(self._finish(revive, follow_up)), {"A": READY})

    def test_a_mod_that_waits_only_for_its_build_stamp_says_so(self) -> None:
        self._workspace("A")
        revive = FakeRevive({}, blocked=("A",))
        with mock.patch("bridgeforge.revive_version.stamp_pending", return_value=True):
            result = self._start(revive, "A")
        self.assertIn("--approve mod-info-game-version-inexact", render(result))

    def test_an_old_ready_report_does_not_make_a_blocked_draft_ready(self) -> None:
        self._workspace("A")
        revive = FakeRevive({"A": [DECISION]}, blocked=("A",))
        self._start(revive, "A")
        _write(self.queue / "A" / "working" / "reports" / "REVIVAL_REPORT.md", READY + "\n")
        self._answer({DECISION: "accept"})
        result = self._finish(revive)
        self.assertEqual(self._states(result), {"A": "REPORT_BLOCKED"})
        self.assertIn("2 compile problems", render(result))


class InterruptionTests(BatchCase):
    """Whatever step `finish` stops in, a second call goes on and applies nothing twice."""

    def _asked(self) -> tuple[FakeRevive, list[tuple[str, str]]]:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION, INPUT, AUTO], "B": [DECISION]})
        applied = self._fixer(revive)
        self._start(revive, "A", "B")
        self._answer({DECISION: "accept", INPUT: "fix", AUTO: "fix"})
        revive.calls.clear()
        return revive, applied

    def test_stopped_at_any_save_of_the_batch_record(self) -> None:
        real = revive_batch.atomic_write_json
        for stop_at in range(1, 7):
            with self.subTest(stop_at=stop_at), resolved_temp_dir() as root:
                self.root, self.queue, self.sheet, self.core = root, root / "In operation", root / "sheet.csv", root / "core"
                self.core.mkdir()
                revive, applied = self._asked()
                count = 0

                def stopping(path, value, **options):
                    nonlocal count
                    count += 1
                    if count == stop_at:
                        raise KeyboardInterrupt
                    real(path, value, **options)

                with mock.patch.object(revive_batch, "atomic_write_json", side_effect=stopping), contextlib.suppress(KeyboardInterrupt):
                    self._finish(revive)
                self.assertEqual(count, stop_at)  # the answers, A begun and applied, B begun and applied, finished
                if batch_path(self.sheet).is_file() and json.loads(batch_path(self.sheet).read_text(encoding="utf-8"))["phase"] != "finished":
                    self._finish(revive)
                self.assertEqual((self._baseline("A"), self._baseline("B")), ({DECISION}, {DECISION}))
                self.assertEqual((set(applied), set(revive.approved)), ({("A", INPUT)}, {("A", AUTO)}))
                review = (self.queue / "A" / "reports" / "ESCALATION_REVIEW.md").read_text(encoding="utf-8")
                self.assertEqual(review.count("accepted as authored"), 1)
                self.assertFalse(list(root.glob("sheet.*.csv")))

    def test_stopped_during_the_second_revive(self) -> None:
        revive, applied = self._asked()
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            self._finish(revive)
        self._answer({DECISION: "skip"})  # the answers were taken: this edit has no effect
        result = self._finish(revive)
        self.assertEqual((revive.calls, applied), (["A", "B", "A", "B"], [("A", INPUT)]))  # revived anew, not from a checkpoint
        self.assertEqual(self._states(result), {"A": READY, "B": READY})

    def test_stopped_after_the_follow_up_sheet_there_is_still_one_live_sheet(self) -> None:
        revive, _ = self._asked()
        self._answer({DECISION: "accept"})
        with mock.patch("bridgeforge.probe.probe_group.ready_workspaces", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self._finish(revive)
        with self.assertRaisesRegex(BatchError, "answer .*sheet.2.csv"):
            self._finish(revive)
        self.assertEqual(sorted(p.name for p in self.root.glob("sheet*.csv")), ["sheet.2.csv", "sheet.csv"])

    def test_a_fix_applied_but_not_recorded_does_not_block_finish(self) -> None:
        revive, applied = self._asked()
        with mock.patch.object(revive_batch, "_run_fixer", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self._finish(revive)
        revive.fixed.add(("A", INPUT))  # it had written its files
        with mock.patch.object(revive_batch, "_run_fixer", return_value=([], ["No change was computed"])):
            result = self._finish(revive)
        self.assertEqual((result["status"], self._states(result), applied), ("DONE", {"A": READY, "B": READY}, []))
        self.assertIn("A: No change was computed", render(result))

    def test_a_mod_that_changed_while_finish_was_stopped_is_left_alone(self) -> None:
        for change in ("closed", "revived", "edited"):
            with self.subTest(change=change), resolved_temp_dir() as root:
                self.root, self.queue, self.sheet, self.core = root, root / "In operation", root / "sheet.csv", root / "core"
                self.core.mkdir()
                revive, applied = self._asked()
                with mock.patch.object(revive_batch, "_apply_answers", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    self._finish(revive)
                if change == "closed":
                    _write(self.queue / "A" / "working" / "reports" / "REVIVAL_REPORT.md", "LIVE_VALIDATED\n")
                elif change == "edited":
                    _write(self.queue / "A" / "working" / "data" / "hand.csv", "id\n")
                else:
                    revive.open["A"].append(DECISION + SECOND)
                    revive(self.queue / "A")
                revive.calls.clear()
                result = self._finish(revive)
                self.assertEqual((applied, revive.approved, revive.calls), ([], [], ["B"]))
                self.assertEqual((self._states(result), self._baseline("A")), ({"A": "LEFT_ALONE", "B": READY}, set()))
                self.assertEqual(list(result["refused"]), ["A"])

    def test_a_file_edited_between_the_answers_and_the_revive_ends_the_approval(self) -> None:
        revive, _ = self._asked()
        with mock.patch.object(revive_batch, "_revive_and_ask", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self._finish(revive)
        _write(self.queue / "A" / "working" / "data" / "hand.csv", "id\n")
        result = self._finish(revive)
        self.assertEqual((revive.approved, self._states(result)), ([], {"A": "QUESTIONS", "B": READY}))  # asked again

    def test_an_interrupted_start_does_not_take_an_edited_mod_from_its_checkpoint(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION], "B": [DECISION]})
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            self._start(revive, "A", "B")
        revive.calls.clear()
        self._start(revive, "A", "B")
        self.assertEqual(revive.calls, ["A", "B"])

    def test_an_approval_does_not_outlive_the_packets_it_was_given_for(self) -> None:
        revive, _ = self._asked()
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            self._finish(revive)  # A was revived with its approval, B not yet
        revive.approved.clear()
        self._finish(revive)
        self.assertEqual(revive.approved, [])

    def test_a_deleted_sheet_is_written_again_from_its_record(self) -> None:
        revive, _ = self._asked()
        self._answer({})
        before = self.sheet.read_bytes()
        for again in (lambda: self._finish(revive), lambda: self._start(revive, "A", "B")):
            self.sheet.unlink()
            with self.assertRaisesRegex(BatchError, "written again"):
                again()
            self.assertEqual(self.sheet.read_bytes().replace(b"\r\n", b"\n"), before.replace(b"\r\n", b"\n"))

    def test_two_commands_on_one_sheet_do_not_run_together(self) -> None:
        revive, applied = self._asked()
        _write(Path(f"{self.sheet}.lock"), f"{os.getppid()}\n")
        with self.assertRaisesRegex(ValueError, "PID"):
            self._finish(revive)
        self.assertEqual(applied, [])


class RealFixerTests(BatchCase):
    def test_an_input_fixer_runs_with_the_options_revive_gives_it(self) -> None:
        self._workspace("A")
        header = "name,id,designation,tech/manufacturer,hitpoints\n"
        _write(self.core / "data" / "hulls" / "ship_data.csv", header + "Wolf,wolf,Frigate,High Tech,1000\n")
        ships = self.queue / "A" / "working" / "data" / "hulls" / "ship_data.csv"
        _write(ships, header + "Mine,mine,Frigate,Mine,500\nWolf,wolf,Frigate,Mine,1\n")
        revive = FakeRevive({"A": [INPUT]})
        self._start(revive, "A")
        self.assertEqual(read_answers(self.sheet)[0]["fix_changes"], "A: changes 1 file(s), data/hulls/ship_data.csv")
        self.assertIn("wolf", ships.read_text(encoding="utf-8"))  # the preview wrote nothing
        self._answer({INPUT: "fix"})
        result = self._finish(revive)
        self.assertEqual([item["files"] for item in result["applied"]], [["data/hulls/ship_data.csv"]])
        self.assertNotIn("wolf", ships.read_text(encoding="utf-8"))

    def test_a_fixer_is_told_the_build_and_the_core_of_the_last_revive(self) -> None:
        self._workspace("A")
        _write(self.queue / "A" / "reports" / "revive" / "REVIVE.json", json.dumps({"target": "0.98.5a-RC10", "reference_core": str(self.core)}))
        plan = mock.Mock(changes=[], notes=[])
        with mock.patch("bridgeforge.fixers.compute_fix", return_value=plan) as compute:
            revive_batch._run_fixer(self.queue / "A", INPUT, [], self.core, apply=False)
        options = compute.call_args.args[2]
        self.assertEqual((options["target_game_version"], options["vanilla_core"], options["reference_core"]), ("0.98.5a-RC10", self.core, self.core))

    def test_a_fixer_that_moves_a_file_out_of_the_mod_is_reported_not_a_crash(self) -> None:
        self._workspace("A")
        workspace = self.queue / "A"
        _write(workspace / "working" / "graphics" / "x.psd", "work file")
        _write(workspace / "reports" / "revive" / "REVIVE.json", json.dumps({"target": "0.98.5a-RC10"}))
        finding = {"id": WORK_FILE, "file": "graphics/x.psd", "evidence": ["graphics/x.psd"], "classification": "REVIEW"}
        files, reasons = revive_batch._run_fixer(workspace, WORK_FILE, [finding], self.core, apply=False)
        self.assertEqual(reasons, [])
        self.assertIn("graphics/x.psd", files)


class StartTests(BatchCase):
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
        self.assertEqual(sorted(self._states(result)), sorted(p.name for p in self.queue.iterdir() if (p / "working").is_dir()))
        self.assertEqual(len(result["mods"]), 2)
        self.assertEqual([p.name for p in (self.root / "downloads" / "Raw").iterdir()], ["mod_info.json"])  # only read

    def test_an_intake_without_junk_resumes(self) -> None:
        source = self.root / "m.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("M/mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a"}))
            archive.writestr("M/desktop.ini", "junk")

        def begin() -> dict:
            return start([str(source)], repo_root=self.root, vanilla_core=self.core, sheet=self.sheet, strip_junk=True, quiet=True, revive_one=FakeRevive({}))

        with mock.patch("bridgeforge.intake.stage_zip_archive", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            begin()
        self.assertTrue((self.root / "m-clean.zip").is_file())
        result = begin()
        self.assertEqual((result["not_taken_in"], len(result["mods"])), ([], 1))
        self.assertEqual(sorted(p.name for p in self.root.glob("*.zip*")), ["m-clean.zip", "m.zip"])

    def test_no_named_workspace_is_dropped_without_a_word(self) -> None:
        self._workspace("Mod", "Closed", "_aside")
        _write(self.queue / "Closed" / "working" / "reports" / "REVIVAL_REPORT.md", "LIVE_VALIDATED\n")
        result = self._start(FakeRevive({}), "mod", "Closed", "_aside")
        self.assertEqual(self._states(result), {"Mod": READY})  # named in another letter case
        self.assertEqual([item["source"] for item in result["not_taken_in"]], ["Closed", "_aside"])

    def test_start_refuses_a_sheet_or_a_record_of_another_batch(self) -> None:
        self._workspace("A", "B")
        result = self._start(FakeRevive({}), "A")
        self.assertEqual((result["sheet"], self._states(result), batch_path(self.sheet).exists()), (None, {"A": READY}, False))
        self._start(FakeRevive({"A": [DECISION]}), "A")
        with self.assertRaisesRegex(BatchError, "may hold answers"):
            self._start(FakeRevive({}), "A")
        self.sheet.unlink()
        revive = FakeRevive({})
        with self.assertRaisesRegex(BatchError, "another batch"):
            self._start(revive, "B")
        self.assertEqual(revive.calls, [])

    def test_another_batch_does_not_take_over_an_interrupted_ones_results(self) -> None:
        self._workspace("A", "B")
        revive = FakeRevive({"A": [DECISION], "B": [DECISION]})
        revive.interrupt_at = "B"
        with self.assertRaises(KeyboardInterrupt):
            self._start(revive, "A", "B")
        with self.assertRaisesRegex(BatchError, "never written"):
            self._finish(revive)
        revive.calls.clear()
        self._start(revive, "A", "B", sheet=self.root / "new.csv")
        self.assertEqual(revive.calls, ["A", "B"])

    def test_finish_needs_a_sheet_of_its_own_and_follow_up_names_never_reuse_one(self) -> None:
        with self.assertRaisesRegex(BatchError, "revive-batch start"):
            finish(self.sheet, quiet=True)
        _write(self.root / "sheet.2.csv", "")
        self.assertEqual(next_sheet(self.sheet).name, "sheet.3.csv")
        self.assertEqual(next_sheet(self.root / "sheet.2.csv").name, "sheet.3.csv")
        self.assertEqual(next_sheet(self.root / "revive-2026-12-23.csv").name, "revive-2026-12-23.2.csv")


if __name__ == "__main__":
    unittest.main()

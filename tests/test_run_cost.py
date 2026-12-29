"""ROADMAP-3 108.3: the cost measurement must notice repeated work and a real slowdown, and judge nothing before it knows what is usual."""
from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.jsonl_log import read_records
from tests import run_cost, run_interrupted
from tests.support import link_dir, resolved_temp_dir, write_text as _write
from tests.test_run_interrupted import FAKE

# The drill's stand-in names only the mods it reused; the real commands print a line for every mod.
TALKS = FAKE.replace("    result[mod.name] = text\n", "    result[mod.name] = text\n    print(f\"[{n}/{len(mods)}] {mod.name}: done (0.1s)\", file=sys.stderr)\n")

SETUP = {"host": "h", "system": "s", "python": "3.15", "command": "finding-stats", "jobs": 3, "corpus": "c"}


def _row(cold: float = 10.0, **changes) -> dict:
    return {**SETUP, "cold_seconds": cold, "resumed_seconds": 5.0, "peak_mb": 200.0, "repeated": [], **changes}


class JudgeTests(unittest.TestCase):
    USUAL = [_row(cold) for cold in (9.8, 10.0, 10.1, 9.9, 10.3)]

    def test_nothing_is_judged_before_there_is_a_history(self) -> None:
        alerts, notes = run_cost.judge(_row(99.0), self.USUAL[:4])
        self.assertEqual(alerts, [])
        self.assertIn("1 more run(s) needed", notes[0])

    def test_a_slowdown_and_more_memory_are_alerts_and_the_usual_spread_is_not(self) -> None:
        self.assertEqual(run_cost.judge(_row(11.5), self.USUAL)[0], [])
        alerts, _notes = run_cost.judge(_row(13.0, peak_mb=400.0), self.USUAL)
        self.assertEqual([text.split(":")[0] for text in alerts], ["cold_seconds", "peak_mb"])

    def test_one_odd_run_does_not_raise_the_limit(self) -> None:
        self.assertTrue(run_cost.judge(_row(13.0), [*self.USUAL, _row(60.0)])[0])

    def test_a_noisy_command_gets_a_wider_limit(self) -> None:
        noisy = [_row(cold) for cold in (6.0, 8.0, 10.0, 12.0, 14.0)]
        self.assertEqual(run_cost.judge(_row(16.0), noisy)[0], [])

    def test_another_setup_is_no_history(self) -> None:
        for key in run_cost.SAME:
            with self.subTest(key):
                others = [{**row, key: "other"} for row in self.USUAL]
                self.assertEqual(run_cost.judge(_row(99.0), others)[0], [])

    def test_repeated_work_is_an_alert_without_a_history(self) -> None:
        self.assertIn("Mod3", run_cost.judge(_row(repeated=["Mod3"]), [])[0][0])

    def test_a_figure_that_was_not_measured_is_said(self) -> None:
        alerts, notes = run_cost.judge(_row(resumed_seconds=None), self.USUAL)
        self.assertEqual(alerts, [])
        self.assertTrue(any("resumed_seconds: not measured" in note for note in notes))


class MeasureTests(unittest.TestCase):
    def _line(self, fault: str):
        # The last word stands for the number of workers, which `measure` replaces.
        return mock.patch.object(run_interrupted.Command, "line", lambda _self, _name, folder: [sys.executable, "-c", TALKS, str(folder), fault, "same", "3"])

    def _measure(self, root: Path, fault: str = "none") -> dict:
        run_interrupted.make_collection(root / "mods")
        with self._line(fault), mock.patch.object(run_interrupted, "children", return_value=[]):
            return run_cost.measure("finding-stats", root / "mods")

    def test_a_command_that_resumes_well_repeats_nothing(self) -> None:
        with resolved_temp_dir() as root:
            row = self._measure(root)
            left = sorted(p.name for p in (root / "mods/out").iterdir() if p.name.startswith(run_cost.RESULTS))
        self.assertEqual((row["mods"], row["repeated"], left), (8, [], []))
        self.assertGreaterEqual(row["reused"], 4)
        self.assertTrue(row["cold_seconds"] and row["resumed_seconds"])  # not which is longer: a busy machine decides that
        self.assertGreater(row["peak_mb"], 1)

    def test_finished_work_done_again_is_named(self) -> None:
        with resolved_temp_dir() as root:
            row = self._measure(root, "forget")
        self.assertEqual(row["reused"], 0)
        self.assertIn("Mod0", row["repeated"])

    def test_a_mod_done_twice_in_one_run_is_named(self) -> None:
        self.assertEqual(run_cost.twice("[1/2] A: 3 finding(s) (0.1s)\n[2/2] B: none (0.1s)\n[2/2] A: 3 finding(s) (0.1s)\n"), ["A"])

    def test_a_command_that_fails_is_not_a_measurement(self) -> None:
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(run_interrupted.Failure, "exit code 3: broken"):
                run_cost.run([sys.executable, "-c", "import sys; print('broken', file=sys.stderr); sys.exit(3)"], root / "none")

    def test_the_memory_of_a_worker_is_counted(self) -> None:
        worker = "import time; block = bytearray(120 * 2**20); time.sleep(1.5)"
        with resolved_temp_dir() as root:
            result = run_cost.run([sys.executable, "-c", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {worker!r}])"], root / "none")
        self.assertGreater(result["peak"], 120 * 2**20)

    def test_work_a_command_does_again_on_purpose_is_no_fault(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "c.jsonl", '{"header": 1}\n{"key": "A", "value": {"closed": true}}\n{"key": "B", "value": {"unscanned": "x"}}\n{"key": "C", "value": {}}\n')
            self.assertEqual(run_cost.never_reused(root / "c.jsonl"), {"A", "B"})

    def test_a_cold_run_starts_from_nothing_both_times(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mods/out/FINDING_STATS.old.json", "{}")
            seen: list[bool] = []

            def run(_line, checkpoint, stop_at=None):
                seen.append((checkpoint.parent / "FINDING_STATS.old.json").exists())
                _write(checkpoint.parent / "FINDING_STATS.old.json", "{}")
                return {"seconds": 1.0, "peak": 1, "text": "[1/1] A: none (0.1s)\n", "killed": False}

            with mock.patch.object(run_cost, "run", run):
                row = run_cost.measure("finding-stats", root / "mods")
        self.assertEqual((seen, row["resumed_seconds"]), ([False] * (1 + run_cost.TRIES), None))

    def _session(self, rows: list[dict], accept: bool = False, history: list[dict] | None = None) -> tuple[int, str]:
        given = [{key: value for key, value in _row(**row).items() if key not in SETUP} | {"mods": 8, "reused": 4} for row in rows]
        with (resolved_temp_dir() as root, mock.patch.object(run_cost, "measure", side_effect=given), mock.patch.object(run_cost.platform, "node", return_value=SETUP["host"]),
              contextlib.redirect_stdout(io.StringIO()) as out):
            args = argparse.Namespace(repeat=len(rows), jobs=3, log=None, note="", accept=accept)
            return run_cost.session(["finding-stats"], root, "c", args), out.getvalue()

    def test_a_lasting_slowdown_stays_an_alert_until_it_is_accepted(self) -> None:
        code, text = self._session([{}] * 5 + [{"cold_seconds": 20.0}] * 7)
        self.assertEqual((code, text.count("ALERT")), (1, 7))
        old = [{**_row(), "alerts": []} for _ in range(5)] + [{**_row(20.0), "alerts": ["slow"], "accepted": True}] + [{**_row(20.0), "alerts": []} for _ in range(4)]
        self.assertEqual(run_cost.judge(_row(20.5), old)[0], [])
        self.assertTrue(run_cost.judge(_row(40.0), old)[0])

    def test_the_newest_rows_decide(self) -> None:
        old = [_row(100.0)] * run_cost.HISTORY + [_row(10.0)] * run_cost.HISTORY
        self.assertTrue(run_cost.judge(_row(50.0), old)[0])

    def test_a_run_that_could_not_be_stopped_is_not_a_pass(self) -> None:
        code, text = self._session([{"resumed_seconds": None}])
        self.assertEqual(code, 2)
        self.assertIn("NOT MEASURED", text)

    def test_each_measurement_is_added_to_the_log(self) -> None:
        row = {key: value for key, value in _row().items() if key not in SETUP} | {"mods": 8, "reused": 4}
        with resolved_temp_dir() as root, mock.patch.object(run_cost, "measure", return_value=row), contextlib.redirect_stdout(io.StringIO()) as out:
            args = argparse.Namespace(repeat=6, jobs=3, log=root / "log.jsonl", note="why", accept=False)
            self.assertEqual(run_cost.session(["finding-stats"], root, "c", args), 0)
            kept = read_records(root / "log.jsonl").records
        self.assertEqual((len(kept), kept[0]["note"], kept[0]["corpus"]), (6, "why", "c"))
        self.assertEqual([(old["alerts"], old["judged"]) for old in kept], [([], number >= run_cost.MIN_HISTORY) for number in range(6)])
        self.assertIn("usually 10.0", out.getvalue())


class CorpusTests(unittest.TestCase):
    def _source(self, root: Path) -> Path:
        for number in range(6):
            _write(root / "data/Done" / f"M{number}" / "mod_info.json", "{}")
        _write(root / "data/In operation/W/working/mod_info.json", "{}")
        _write(root / "data/In operation/_rig/x.txt", "x")
        _write(root / "data/Done/M0-1.0.zip", "archive")
        return root / "data"

    def test_a_folder_that_was_not_made_here_is_refused_and_nothing_in_it_changes(self) -> None:
        with resolved_temp_dir() as root:
            source = self._source(root)
            _write(source / "Done/DONE_AUDIT.json", "{}")
            before = run_interrupted.tree(source)
            with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                run_cost.main(["--corpus", str(source)])
            self.assertIn("was not made with --make-corpus", said.getvalue())
            self.assertEqual(run_interrupted.tree(source), before)

    def test_forgetting_the_results_leaves_an_archive_beside_them(self) -> None:
        with resolved_temp_dir() as root:
            source = self._source(root)
            _write(source / "Done/DONE_AUDIT.json", "{}")
            run_cost.forget_results(source)
            self.assertEqual([p.name for p in sorted((source / "Done").iterdir()) if p.is_file()], ["M0-1.0.zip"])

    def test_the_copy_is_a_sample_that_stays_the_same_and_the_results_do_not_change_its_fingerprint(self) -> None:
        with resolved_temp_dir() as root:
            source = self._source(root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run_cost.main(["--make-corpus", str(root / "copy"), "--from", str(source), "--sample", "3"]), 0)
            copy = root / "copy"
            self.assertEqual(sorted(p.name for p in (copy / "Done").iterdir()), ["M0", "M2", "M4"])
            self.assertEqual([p.name for p in (copy / "In operation").iterdir()], ["W"])
            before = run_cost.fingerprint(copy)
            _write(copy / "Done/DONE_AUDIT.json", "{}")
            self.assertEqual(run_cost.fingerprint(copy), before)
            _write(copy / "Done/M2/new.txt", "x")
            self.assertNotEqual(run_cost.fingerprint(copy), before)

    def test_what_the_commands_do_no_work_for_is_left_out(self) -> None:
        with resolved_temp_dir() as root:
            source = self._source(root)
            _write(source / "In operation/Empty/notes.txt", "x")
            link_dir(source / "In operation/_rig", source / "Done/M1/core")
            with mock.patch.object(run_cost, "closed_archive_status", side_effect=lambda folder: "SUPERSEDED" if folder.name == "M3" else None):
                self.assertEqual(run_cost.make_corpus(source, root / "copy", 99), 6)
            self.assertEqual(sorted(p.name for p in (root / "copy/Done").iterdir()), ["M0", "M1", "M2", "M4", "M5"])
            self.assertEqual([p.name for p in (root / "copy/In operation").iterdir()], ["W"])
            self.assertEqual([p.name for p in (root / "copy/Done/M1").iterdir()], ["mod_info.json"])

    def test_a_copy_is_not_made_over_a_folder_or_inside_its_source(self) -> None:
        with resolved_temp_dir() as root, contextlib.redirect_stderr(io.StringIO()) as said:
            source = self._source(root)
            self.assertEqual(run_cost.main(["--make-corpus", str(root), "--from", str(source)]), 2)
            self.assertEqual(run_cost.main(["--make-corpus", str(source / "copy"), "--from", str(source)]), 2)
        self.assertIn("made once", said.getvalue())
        self.assertIn("outside the folder", said.getvalue())


if __name__ == "__main__":
    unittest.main()

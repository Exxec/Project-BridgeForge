"""ROADMAP-3 108.2: the drill that kills and resumes long commands must itself notice a wrong result (its real rounds run weekly)."""
from __future__ import annotations

import contextlib
import io
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests import run_interrupted as drill
from tests.support import resolved_temp_dir

# Stands in for a command: writes one record per mod of `In operation`, slowly, then the result. argv: root, fault.
FAKE = r'''
import json, sys, time
from pathlib import Path
root, fault = Path(sys.argv[1]), sys.argv[2]
saved = root / "out" / "FINDING_STATS.partial.jsonl"
old = {}
if saved.is_file():
    for line in saved.read_text(encoding="utf-8").split("\n")[1:]:
        if line.endswith("}"):
            row = json.loads(line); old[row["key"]] = row["value"]
    saved.write_text("".join(json.dumps(r) + "\n" for r in [{}, *({"key": k, "value": v} for k, v in old.items())]), encoding="utf-8")
else:
    saved.write_text(json.dumps({"checkout": sys.argv[3]}) + "\n", encoding="utf-8")
mods = sorted((root / "In operation").iterdir())
result = {}
for n, mod in enumerate(mods, 1):
    text = (mod / "working" / "data" / "hulls" / "ship_data.csv").read_text(encoding="utf-8")
    kept = old.get(mod.name)
    if kept and fault != "forget" and (kept == text or fault == "stale"):
        result[mod.name] = kept
        print(f"[{n}/{len(mods)}] {mod.name}: done (from checkpoint)", file=sys.stderr)
        continue
    time.sleep(0.05)
    result[mod.name] = text
    with saved.open("a", encoding="utf-8") as out:
        out.write(json.dumps({"key": mod.name, "value": text}) + "\n")
if fault == "litter" and old:
    (root / "out" / "x.tmp").write_text("half", encoding="utf-8")
time.sleep(0.3)
(root / "out" / "R.json").write_text(json.dumps(result), encoding="utf-8")
saved.unlink()
'''


class DrillTests(unittest.TestCase):
    def _round(self, stop: str, fault: str = "none") -> str | None:
        with resolved_temp_dir() as root:
            line = mock.patch.object(drill.Command, "line", lambda _self, _name, folder: [sys.executable, "-c", FAKE, str(folder), fault, str(drill.REPO)])
            with line, mock.patch.object(drill, "children", return_value=[]):
                return drill.one_round("finding-stats", stop, Path(root), random.Random(5))

    def test_a_command_that_resumes_well_passes_every_stop_point(self) -> None:
        for stop in drill.STOP_POINTS:
            with self.subTest(stop=stop):
                self.assertIn("reused", self._round(stop) or "")

    def test_a_result_kept_for_changed_content_fails(self) -> None:
        with self.assertRaisesRegex(drill.Failure, "changed"):
            self._round("changed", "stale")

    def test_finished_work_done_again_fails_although_the_result_is_right(self) -> None:
        with self.assertRaisesRegex(drill.Failure, r"reused \[\], expected \['Mod"):
            self._round("between", "forget")

    def test_a_file_left_behind_fails(self) -> None:
        with self.assertRaisesRegex(drill.Failure, r"the resumed run left out/x\.tmp"):
            self._round("between", "litter")

    def test_a_failed_round_is_kept_without_this_machines_folders_and_fails_again_when_replayed(self) -> None:
        with resolved_temp_dir() as root:
            root = Path(root)
            line = mock.patch.object(drill.Command, "line", lambda _self, _name, folder: [sys.executable, "-c", FAKE, str(folder), "stale", str(drill.REPO)])
            with line, mock.patch.object(drill, "children", return_value=[]), self.assertRaisesRegex(drill.Failure, "resumed again: the same failure"):
                drill.one_round("finding-stats", "changed", root / "round", random.Random(5), root / "kept")
            saved = json.loads((root / "kept" / "REPRO.json").read_text(encoding="utf-8"))
            self.assertEqual(("finding-stats", "changed", "the same failure"), (saved["command"], saved["stop"], saved["replayed"]))
            self.assertIn(saved["changed"], saved["note"])
            for path in (p for p in (root / "kept").rglob("*") if p.is_file()):
                for spelled in (str(root), root.as_posix(), drill.in_json(root), str(drill.REPO), drill.in_json(drill.REPO)):
                    self.assertNotIn(spelled, path.read_text(encoding="utf-8"), path.name)
            good = mock.patch.object(drill.Command, "line", lambda _self, _name, folder: [sys.executable, "-c", FAKE, str(folder), "none", str(drill.REPO)])
            with good:
                self.assertIsNone(drill.replay(root / "kept"))

    def test_a_worker_that_outlives_the_kill_fails(self) -> None:
        with mock.patch.object(drill, "children", return_value=[4_000_000]), mock.patch.object(drill, "WORKERS_GONE_IN", 0.0), \
                mock.patch.object(drill.os, "kill") as ended, self.assertRaisesRegex(drill.Failure, "1 worker"):
            drill.await_no_children(1)
        ended.assert_called_once()

    def test_only_whole_records_count(self) -> None:
        with resolved_temp_dir() as root:
            path = Path(root) / "c.jsonl"
            self.assertEqual([], drill.records(path))
            path.write_bytes(b'{}\n{"key": "a", "value": 1}\n{"key": "b", "va')
            self.assertEqual(["a"], drill.records(path))
            drill.cut_last_record(path, random.Random(1))
            self.assertEqual(["a"], drill.records(path))

    def test_a_command_never_caught_running_fails_except_in_the_short_gap_at_the_end(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(drill, "one_round", return_value=None), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, drill.drill(["finding-stats"], 1, 7, Path(root)))
        self.assertIn("MISSED finding-stats last", out.getvalue())
        self.assertIn("seed 7: 1 of 5 rounds held", out.getvalue())


if __name__ == "__main__":
    unittest.main()

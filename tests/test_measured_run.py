"""One played run's frame times, as SPW's `budget` reads them (ROADMAP-3 110.2)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge import measured_run as mr
from bridgeforge.cli import main
from bridgeforge.run_manifest import FILESET_ALGORITHM, MANIFEST_VERSION, _canonical
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

DAY = "9 [t] INFO  x - BF-PROBE|0.3.7|campaign-perf|INFO|day={}|frames={},mean_ms={},p95_ms={},max_ms=90.00,gaps=0,fleets_here=4,fleets_busiest=9,busiest=corvus\n"
DAYS = DAY.format(1, 100, "10.00", "15.00") + DAY.format(2, 300, "20.00", "40.00")
LAUNCH = "1 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector 0.98.5a-RC10 launcher\n"


def _duel(label: str, end: bool = True) -> str:
    return f"5 INFO x - BF-DUEL|{label}|SECOND|t=1.0 frames=60 avgMs=17.0 maxMs=30.0\n" + (f"6 INFO x - BF-DUEL|{label}|END|t=9.0 frames=540 avgMs=18.5 worstMs=44.0\n" if end else "")


def _played(root: Path, text: str, *, config: str | None = "c" * 64) -> Path:
    logs = root / "_rig-a" / "logs"
    log = logs / "PERF-1.stdout.log"
    _write(log, text)
    body = {"schema_version": MANIFEST_VERSION, "fileset_algorithm": FILESET_ALGORITHM, "run_id": "PERF-1", "kind": "live", "scenario": "probe-group live", "java_version": "25.0.4", "core": {"build": "from-core"},
            "enabled": [{"id": "m", "version": "1", "folder": "M", "staged_sha256": "d" * 64}], "targets": {},
            "runtime": {"probe_config_sha256": config, "launcher_files": {"run.bat": "e" * 64}, "prepatcher_agent_sha256": None}}
    _write(logs / "PERF-1.manifest.json", json.dumps({**body, "manifest_id": hashlib.sha256(_canonical(body)).hexdigest()}))
    return log


def _figures(run: dict) -> dict[tuple[str, str], object]:
    return {(f"{row['subject']['kind']} {row['subject']['id']}", row["metric"]): row["value"] if row["value"] is not None else row["missing"] for row in run["measures"]}


class MeasuredRunTests(unittest.TestCase):
    def test_a_campaign_run(self) -> None:
        with resolved_temp_dir() as root:
            run = mr.measured_run(_played(root, LAUNCH + DAYS))
        self.assertEqual((run["schema_version"], run["run_id"], run["scenario"]), ("spw-measured-run-1", "PERF-1", {"id": "probe-group live", "sha256": "c" * 64}))
        self.assertEqual(_figures(run), {("scenario probe-group live", "campaign_frame_ms_mean"): 17.5, ("scenario probe-group live", "campaign_frame_ms_p95_worst_day"): 40.0})
        self.assertEqual({(row["unit"], row["samples"]) for row in run["measures"]}, {("ms", 400)})
        environment = run["environment"]
        self.assertEqual((environment["game_build"], environment["java_version"], environment["mods"], environment["launcher"]), ("0.98.5a-RC10", "25.0.4", {"m": "d" * 64}, {"run.bat": "e" * 64}))

    def test_the_log_names_the_game_before_the_manifest_does(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(mr.measured_run(_played(root, DAYS))["environment"]["game_build"], "from-core")

    def test_a_named_scenario_and_a_hull(self) -> None:
        with resolved_temp_dir() as root:
            scenario = root / "eagle-duel.json"
            _write(scenario, "{}")
            run = mr.measured_run(_played(root, _duel("one")), scenario=scenario, hull="eagle")
        self.assertEqual(run["scenario"], {"id": "eagle-duel", "sha256": hashlib.sha256(b"{}").hexdigest()})
        figures = _figures(run)
        self.assertEqual((figures["scenario one", "duel_frame_ms_mean"], figures["hull eagle", "duel_frame_ms_mean"]), (18.5, 18.5))
        self.assertEqual(figures["hull eagle", "campaign_frame_ms_mean"], "the log has no campaign frame line")

    def test_one_hull_does_not_stand_for_two_duels_and_a_cut_duel_has_no_number(self) -> None:
        with resolved_temp_dir() as root:
            log = _played(root, _duel("one") + _duel("two", end=False))
            with self.assertRaisesRegex(mr.MeasuredRunError, "2 duels are in this log"):
                mr.measured_run(log, hull="eagle")
            figures = _figures(mr.measured_run(log))
        self.assertEqual((figures["scenario one", "duel_frame_ms_mean"], figures["scenario two", "duel_frame_ms_mean"]), (18.5, "the duel did not end"))

    def test_what_cannot_be_bound_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            log = _played(root, DAYS, config=None)
            with self.assertRaisesRegex(mr.MeasuredRunError, "--scenario FILE"):
                mr.measured_run(log)
            manifest = log.with_name("PERF-1.manifest.json")
            _write(manifest, manifest.read_text(encoding="utf-8").replace("25.0.4", "26.0.0"))
            with self.assertRaisesRegex(mr.MeasuredRunError, "does not match its own manifest id"):
                mr.measured_run(log)
            _write(root / "copy.log", DAYS)
            with self.assertRaisesRegex(mr.MeasuredRunError, "not a log in a rig's logs folder"):
                mr.measured_run(root / "copy.log")

    def _command(self, *args: str) -> tuple[int, str, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said:
            return main(["measured-run", *args]), out.getvalue(), said.getvalue()

    def test_the_command(self) -> None:
        with resolved_temp_dir() as root:
            log = _played(root, LAUNCH + DAYS)
            code, out, said = self._command(str(log))
            self.assertEqual((code, json.loads(out)["run_id"], said.strip()), (0, "PERF-1", "PERF-1: 2 of 2 figures measured"))
            self.assertEqual(self._command(str(log), "--write", str(root / "run.json"))[:2], (0, ""))
            self.assertEqual(json.loads((root / "run.json").read_text(encoding="utf-8")), json.loads(out))
            _write(log, LAUNCH)
            self.assertEqual(self._command(str(log))[0], 1)  # a run that measured nothing says so
            self.assertEqual(self._command(str(root / "gone.stdout.log"))[0], 2)


if __name__ == "__main__":
    unittest.main()

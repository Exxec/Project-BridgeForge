from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from bridgeforge.spw_bridge import SpwBridgeError, ingest_spw_report, log_spam, perf_gate, report_metrics
from tests.support import resolved_temp_dir, write_text as _write


class IngestSpwReportTests(unittest.TestCase):
    def test_recognized_schema_extracts_per_mod_and_startup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "performance-report.json"
            _write(
                report_path,
                json.dumps(
                    {
                        "schema_version": 1,
                        "mods": [
                            {"mod_id": "arkgneisis", "cpu_share": 0.12, "top_scripts": [{"name": "loa_awacs_order_manager", "self_ms": 4.2}]},
                            {"mod_id": "exigency", "cpu_share": 0.03, "top_scripts": []},
                        ],
                        "startup": {"total_ms": 8000, "per_mod": {"arkgneisis": 400}},
                    }
                ),
            )
            result = ingest_spw_report(report_path)
            self.assertEqual(result["report_schema_version"], 1)
            self.assertEqual(len(result["per_mod"]), 2)
            arkgneisis = next(entry for entry in result["per_mod"] if entry["mod_id"] == "arkgneisis")
            self.assertEqual(arkgneisis["cpu_share"], 0.12)
            self.assertEqual(arkgneisis["top_scripts"][0]["name"], "loa_awacs_order_manager")
            self.assertEqual(result["startup"]["total_ms"], 8000)
            self.assertEqual(result["startup"]["per_mod_ms"], {"arkgneisis": 400})
            self.assertEqual(result["limitations"], [])

    def test_unrecognized_schema_degrades_with_limitations_not_a_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "performance-report.json"
            _write(report_path, json.dumps({"totally": "unexpected shape"}))
            result = ingest_spw_report(report_path)
            self.assertEqual(result["per_mod"], [])
            self.assertTrue(result["limitations"])

    def test_missing_file_raises(self) -> None:
        with self.assertRaises(SpwBridgeError):
            ingest_spw_report(Path("does-not-exist.json"))

    def test_invalid_json_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            _write(path, "{not json")
            with self.assertRaises(SpwBridgeError):
                ingest_spw_report(path)


class LogSpamTests(unittest.TestCase):
    def test_counts_repeated_lines_per_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "run.log"
            lines = []
            for i in range(7):
                lines.append(f"{i}0000 [Thread-1] WARN  loa_awacs_order_manager  - advance called with null engine")
            lines.append("70000 [Thread-1] INFO  com.fs.starfarer.Main  - Playing music")
            _write(log_path, "\n".join(lines) + "\n")

            result = log_spam(log_path, ["loa_awacs_order_manager"], min_repeats=5)
            entries = result["by_prefix"]["loa_awacs_order_manager"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["count"], 7)
            self.assertEqual(result["total_spam_lines"], 7)

    def test_below_min_repeats_not_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "run.log"
            _write(log_path, "1 [T] WARN foo.Bar - repeated line\n2 [T] WARN foo.Bar - repeated line\n")
            result = log_spam(log_path, ["foo"], min_repeats=5)
            self.assertEqual(result["by_prefix"]["foo"], [])

    def test_missing_log_raises(self) -> None:
        with self.assertRaises(SpwBridgeError):
            log_spam(Path("nope.log"), ["foo"])


class PerfGateTests(unittest.TestCase):
    def test_no_thresholds_is_report_only(self) -> None:
        result = perf_gate({"cpu_share": 0.9}, None)
        self.assertTrue(result["report_only"])
        self.assertEqual(result["status"], "REPORT_ONLY")

    def test_thresholds_produce_pass_warn_fail(self) -> None:
        thresholds = {"cpu_share": {"warn": 0.1, "fail": 0.2}}
        self.assertEqual(perf_gate({"cpu_share": 0.05}, thresholds)["status"], "PASS")
        self.assertEqual(perf_gate({"cpu_share": 0.15}, thresholds)["status"], "WARN")
        self.assertEqual(perf_gate({"cpu_share": 0.25}, thresholds)["status"], "FAIL")

    def test_worst_metric_wins(self) -> None:
        thresholds = {"cpu_share": {"warn": 0.1, "fail": 0.2}, "startup_ms": {"warn": 1000, "fail": 5000}}
        result = perf_gate({"cpu_share": 0.05, "startup_ms": 9000}, thresholds)
        self.assertEqual(result["status"], "FAIL")


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "spw"  # written by SPW's own `performance_export` (653450c), made-up mods


class SampleReportTests(unittest.TestCase):
    """ROADMAP-3 107.3: SPW's real report counts samples. The bridge knew only shares, so it read nothing and the gate passed."""

    def _changed(self, root: Path, **changes: object) -> Path:
        path = root / "performance-report.json"
        data = {**json.loads((FIXTURES / "performance-report.json").read_text(encoding="utf-8")), **changes}
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def _gate(self, path: Path, thresholds: dict) -> dict:
        values, missing, at_most = report_metrics(ingest_spw_report(path))
        return perf_gate(values, thresholds, missing, at_most)

    def test_samples_keep_their_unit_and_are_never_made_a_share(self) -> None:
        report = ingest_spw_report(FIXTURES / "performance-report.json")
        self.assertEqual((report["metric"], report["unit"]), ("attributed_execution_samples", "samples"))
        by_id = {m["mod_id"]: m for m in report["per_mod"]}
        self.assertEqual([by_id[i]["attributed_samples"] for i in ("busy_mod", "calm_mod", "zero_mod", "quiet_mod")], [120, 3, 0, None])
        self.assertEqual({m["cpu_share"] for m in report["per_mod"]}, {None})
        values, missing, at_most = report_metrics(report)
        self.assertEqual(values, {"attributed_samples": 120})
        self.assertGreaterEqual(at_most["attributed_samples"], 120)
        self.assertEqual(sorted(missing), ["cpu_share", "startup_ms"])

    def test_a_required_metric_the_report_lacks_does_not_pass(self) -> None:
        gate = self._gate(FIXTURES / "performance-report.json", {"cpu_share": {"fail": 0.2}})
        self.assertEqual(gate["status"], "NOT_MEASURED")
        self.assertIn("samples", gate["checks"][0]["reason"])

    def test_measured_samples_pass_warn_and_fail(self) -> None:
        for limits, expected in (({"warn": 500}, "PASS"), ({"warn": 100, "fail": 500}, "WARN"), ({"fail": 120}, "FAIL")):
            with self.subTest(limits=limits):
                self.assertEqual(self._gate(FIXTURES / "performance-report.json", {"attributed_samples": limits})["status"], expected)

    def test_a_measured_zero_is_a_measurement(self) -> None:
        mods = [{"mod_id": "m", "attributed_samples": 0, "attribution_confidence": "MIXED_STATIC_OWNER"}]
        with resolved_temp_dir() as root:
            gate = self._gate(self._changed(root, mods=mods, total_attributed_samples=0), {"attributed_samples": {"warn": 1}})
        self.assertEqual((gate["status"], gate["checks"][0]["value"]), ("PASS", 0))

    def test_samples_no_mod_is_named_for_can_pass_only_a_limit_above_all_of_them(self) -> None:
        # SPW names no mod for a class that two mods carry: 600 of the 700 samples may be this mod's
        mods = [{"mod_id": "m", "attributed_samples": 90, "attribution_confidence": "MIXED_STATIC_OWNER"},
                {"mod_id": "n", "attributed_samples": 10, "attribution_confidence": "MIXED_STATIC_OWNER"}]
        with resolved_temp_dir() as root:
            path = self._changed(root, mods=mods, total_attributed_samples=700)
            for limits, expected in (({"fail": 500}, "NOT_MEASURED"), ({"fail": 690}, "NOT_MEASURED"), ({"fail": 691}, "PASS"), ({"fail": 90}, "FAIL"),
                                     ({"warn": 50, "fail": 500}, "NOT_MEASURED"), ({"warn": 50, "fail": 900}, "WARN")):
                with self.subTest(limits=limits):
                    self.assertEqual(self._gate(path, {"attributed_samples": limits})["status"], expected)
            for total in (None, "700", 99):
                with self.subTest(total=total):
                    gate = self._gate(self._changed(root, mods=mods, total_attributed_samples=total), {"attributed_samples": {"fail": 5000}})
                    self.assertEqual(gate["status"], "NOT_MEASURED")

    def test_a_count_that_is_no_number_is_not_passed_over(self) -> None:
        mods = [{"mod_id": "m", "attributed_samples": 1, "attribution_confidence": "MIXED_STATIC_OWNER"},
                {"mod_id": "odd", "attributed_samples": "900", "attribution_confidence": "MIXED_STATIC_OWNER"}]
        with resolved_temp_dir() as root:
            gate = self._gate(self._changed(root, mods=mods, total_attributed_samples=1), {"attributed_samples": {"fail": 5000}})
        self.assertEqual(gate["status"], "NOT_MEASURED")
        self.assertIn("odd", gate["checks"][0]["reason"])

    def test_a_mod_that_could_not_be_told_apart_blocks_a_pass_but_not_a_failure(self) -> None:
        path = FIXTURES / "performance-report-ambiguous.json"
        gate = self._gate(path, {"attributed_samples": {"fail": 500}})
        self.assertEqual((gate["status"], gate["checks"][0]["value"]), ("NOT_MEASURED", 120))
        self.assertIn("twin_mod", gate["checks"][0]["reason"])
        self.assertEqual(self._gate(path, {"attributed_samples": {"fail": 100}})["status"], "FAIL")

    def test_another_unit_or_no_attribution_is_not_measured(self) -> None:
        mods = [{"mod_id": "m", "attributed_samples": None, "attribution_confidence": "UNKNOWN"}]
        with resolved_temp_dir() as root:
            for changes in ({"unit": "milliseconds"}, {"metric": "allocations"}, {"mods": mods}, {"mods": []}):
                with self.subTest(changes=changes):
                    gate = self._gate(self._changed(root, **changes), {"attributed_samples": {"warn": 1000}})
                    self.assertEqual(gate["status"], "NOT_MEASURED")

    def test_a_percentage_is_not_compared_with_a_fraction(self) -> None:
        with resolved_temp_dir() as root:
            path = root / "old.json"
            path.write_text(json.dumps({"mods": [{"mod_id": "m", "cpu_percent": 5}]}), encoding="utf-8")
            gate = self._gate(path, {"cpu_share": {"fail": 0.2}})
        self.assertEqual(gate["status"], "NOT_MEASURED")
        self.assertIn("cpu_percent", gate["checks"][0]["reason"])


class RequiredMetricTests(unittest.TestCase):
    def test_a_failure_stays_visible_beside_a_missing_metric(self) -> None:
        gate = perf_gate({"spam_count": 2000}, {"startup_ms": {"warn": 1}, "spam_count": {"fail": 1000}})
        self.assertEqual(gate["status"], "FAIL")
        self.assertEqual([c["result"] for c in gate["checks"]], ["NOT_MEASURED", "FAIL"])

    def test_a_threshold_without_a_usable_limit_cannot_pass(self) -> None:
        for bounds in ({}, None, {"fail": "20"}, {"warn": True}, {"warn": 100, "fail": "20"}, {"warn": 100, "fial": 20}):
            with self.subTest(bounds=bounds):
                self.assertEqual(perf_gate({"spam_count": 1}, {"spam_count": bounds})["status"], "NOT_MEASURED")

    def test_a_value_that_is_no_number_is_not_measured(self) -> None:
        for value in (float("nan"), True, None, "3"):
            with self.subTest(value=value):
                self.assertEqual(perf_gate({"startup_ms": value}, {"startup_ms": {"warn": 10}})["status"], "NOT_MEASURED")

    def test_the_command_exits_3_for_a_missing_metric_and_1_for_a_failure(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            log, limits = root / "game.log", root / "limits.json"
            log.write_text("1 [main] INFO  loa.X  - same line\n" * 20, encoding="utf-8")
            limits.write_text(json.dumps({"spam_count": {"fail": 10}}), encoding="utf-8")
            command = ["perf-gate", "--log", str(log), "--thresholds", str(limits)]
            for extra, expected, shown in (([], 3, "no --mod-prefix"), (["--mod-prefix", "loa"], 1, "FAIL"), (["--mod-prefix", "other"], 0, "PASS")):
                with self.subTest(extra=extra), redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main([*command, *extra]), expected)
                    self.assertIn(shown, out.getvalue())
            log.write_text("", encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*command, "--mod-prefix", "loa"]), 3)
            self.assertIn("the log is empty", out.getvalue())


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from bridgeforge.corpus.corpus import compare_corpus
from bridgeforge.fixtures import discover_compatibility_fixtures, discover_corpus_baselines



class ProvenanceTests(unittest.TestCase):
    def test_synthetic_fixture_corpus_has_declared_expectations(self) -> None:
        fixtures = discover_compatibility_fixtures()
        self.assertTrue(any(item["name"] == "import-migration" for item in fixtures))
        self.assertTrue(all(item["expected"]["classification"] in {"SAFE", "REVIEW", "MANUAL", "UNKNOWN"} for item in fixtures))
        for fixture in fixtures:
            expected_findings = fixture["expected"].get("findings") or ([{"id": fixture["expected"]["finding_id"], "classification": fixture["expected"]["classification"]}] if fixture["expected"].get("finding_id") else [])
            findings = scan_mod(Path(fixture["path"])).findings
            for expected in expected_findings:
                self.assertTrue(any(finding.id == expected["id"] and finding.classification == expected["classification"] for finding in findings), fixture["name"])


    def test_sanitized_corpus_baselines_have_no_mod_content(self) -> None:
        baselines = discover_corpus_baselines()
        baseline = next(item for item in baselines if item["name"] == "edmunds-church-2.5-ai-rewrite")
        self.assertEqual(baseline["file_count"], 442)
        self.assertRegex(baseline["mod_info_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(baseline["expected_findings"]), 5)


    def test_sanitized_bytecode_baselines_contain_aggregates_only(self) -> None:
        root = Path(__file__).parent / "fixtures" / "bytecode-baselines"
        allowed = {"schema_version", "name", "source_kind", "class_count", "class_file_versions", "method_reference_count", "field_reference_count", "type_reference_count", "invokedynamic_count", "native_method_count", "string_constant_count"}
        for baseline in root.glob("*.json"):
            data = json.loads(baseline.read_text(encoding="utf-8"))
            self.assertEqual(set(data), allowed)
            self.assertNotIn("path", json.dumps(data).lower())


    def test_opt_in_corpus_comparison_uses_only_a_supplied_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = root / "mod"
            mod.mkdir()
            metadata = b'{"id":"fixture","gameVersion":"0.98"}'
            (mod / "mod_info.json").write_bytes(metadata)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({"schema_version": 1, "name": "fixture", "file_count": 1, "mod_info_sha256": __import__("hashlib").sha256(metadata).hexdigest(), "expected_findings": []}), encoding="utf-8")
            self.assertEqual(compare_corpus(mod, baseline)["status"], "PASS")
            baseline_data = json.loads(baseline.read_text(encoding="utf-8"))
            baseline_data["file_count"] = 2
            baseline.write_text(json.dumps(baseline_data), encoding="utf-8")
            self.assertEqual(compare_corpus(mod, baseline)["status"], "MISMATCH")

    def test_corpus_comparison_counts_a_finding_seen_twice_in_one_file(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        twice = [SimpleNamespace(id="x", classification="REVIEW", file="a.json")] * 2
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "mod_info.json").write_bytes(b"{}")
            baseline = {"schema_version": 1, "name": "f", "file_count": 1, "mod_info_sha256": __import__("hashlib").sha256(b"{}").hexdigest()}
            for listed, status, extra in ((1, "MISMATCH", 1), (2, "PASS", 0)):
                expected = [{"id": "x", "classification": "REVIEW", "file": "a.json"}] * listed
                (root / "b.json").write_text(json.dumps({**baseline, "expected_findings": expected}), encoding="utf-8")
                with mock.patch("bridgeforge.corpus.corpus.scan_mod", return_value=SimpleNamespace(findings=twice, files=["mod_info.json"])):
                    result = compare_corpus(root, root / "b.json")
                self.assertEqual((result["status"], len(result["unexpected_findings"]), result["missing_findings"]), (status, extra, []))



from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod


def _listed(findings: Counter) -> list[dict]:
    ordered = sorted(findings.elements(), key=lambda item: tuple("" if value is None else str(value) for value in item))
    return [dict(id=item[0], classification=item[1], file=item[2]) for item in ordered]


def compare_corpus(mod_directory: Path, baseline_path: Path) -> dict:
    baseline_path = baseline_path.expanduser().resolve()
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid corpus baseline: {baseline_path}: {exc}") from exc
    if baseline.get("schema_version") != 1 or not isinstance(baseline.get("expected_findings"), list):
        raise ValueError(f"Invalid corpus baseline: {baseline_path}")
    mod_directory = mod_directory.expanduser().resolve()
    metadata = mod_directory / "mod_info.json"
    if not metadata.is_file():
        raise ValueError("Corpus comparison requires mod_info.json at the selected mod root.")
    scan = scan_mod(mod_directory)
    # Counted, not a set: a second finding of one kind in a file the baseline lists once is a difference (106.3).
    actual = Counter((finding.id, finding.classification, finding.file) for finding in scan.findings)
    expected = Counter((item.get("id"), item.get("classification"), item.get("file")) for item in baseline["expected_findings"])
    actual_fingerprint = {"file_count": len(scan.files), "mod_info_sha256": hashlib.sha256(metadata.read_bytes()).hexdigest()}
    expected_fingerprint = {key: baseline.get(key) for key in actual_fingerprint}
    result = {
        "schema_version": 1,
        "baseline": baseline["name"],
        "status": "PASS" if actual_fingerprint == expected_fingerprint and actual == expected else "MISMATCH",
        "fingerprint": {"expected": expected_fingerprint, "actual": actual_fingerprint},
        "missing_findings": _listed(expected - actual),
        "unexpected_findings": _listed(actual - expected),
    }
    return result

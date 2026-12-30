from __future__ import annotations

from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

from ..models import TargetProfile
from bridgeforge.scan.scanner import scan_mod


def _source_layout(inventory: list[dict], finding_counts: Counter) -> dict:
    java_paths = [Path(item["path"]) for item in inventory if Path(item["path"]).suffix.lower() == ".java"]
    disabled = [path for path in java_paths if "disabled_files" in path.parts]
    archived = [path for path in java_paths if "jar" in path.parts or "jars" in path.parts]
    return {
        "java_file_count": len(java_paths),
        "active_java_file_count": len([path for path in java_paths if path not in disabled and path not in archived]),
        "disabled_java_file_count": len(disabled),
        "bundled_or_archive_java_file_count": len(archived),
        "duplicate_source_layout_findings": finding_counts["duplicate-source-layout"],
    }


def audit_directories(mod_directories: list[Path], target: TargetProfile, continue_on_error: bool = False, max_files_per_mod: int | None = None, max_jars_per_mod: int | None = None) -> dict:
    """Create a deterministic, read-only compatibility summary for explicit mod roots."""
    rows: list[dict[str, Any]] = []
    requested = [path.expanduser().resolve() for path in mod_directories]
    directories = sorted(dict.fromkeys(requested), key=lambda path: path.name.casefold())
    for directory in directories:
        if not directory.is_dir():
            if continue_on_error:
                rows.append({"mod": directory.name, "audit_status": "UNAVAILABLE", "error": "Input directory does not exist."})
                continue
            raise ValueError(f"Corpus mod directory does not exist: {directory}")
        file_count = sum(1 for path in directory.rglob("*") if path.is_file())
        jar_count = sum(1 for path in directory.rglob("*.jar") if path.is_file())
        if ((max_files_per_mod is not None and file_count > max_files_per_mod) or
                (max_jars_per_mod is not None and jar_count > max_jars_per_mod)):
            rows.append({"mod": directory.name, "audit_status": "SKIPPED_BUDGET", "file_count": file_count, "jar_count": jar_count, "budget": {"max_files_per_mod": max_files_per_mod, "max_jars_per_mod": max_jars_per_mod}, "error": "Input exceeds the declared corpus budget; it was not scanned."})
            continue
        try:
            result = scan_mod(directory, target)
        except (OSError, ValueError) as exc:
            if not continue_on_error:
                raise
            rows.append({"mod": directory.name, "audit_status": "UNAVAILABLE", "error": f"Scan unavailable ({type(exc).__name__})."})
            continue
        finding_counts = Counter(finding.id for finding in result.findings)
        rows.append({
            "mod": directory.name,
            "audit_status": "AVAILABLE",
            "metadata_parse_mode": result.metadata_parse_mode,
            "declared_starsector": result.declared_starsector,
            "estimated_starsector": result.estimated_starsector,
            "file_count": len(result.files),
            "jar_count": len(result.jars),
            "finding_counts": dict(sorted(finding_counts.items())),
            "source_layout": _source_layout(result.files, finding_counts),
            "library_usage": result.library_usage,
            "dependency_compatibility": result.migration_context.get("dependency_compatibility", {}),
            "migration_context": result.migration_context,
        })
    aggregate: Counter[str] = Counter()
    for row in rows:
        aggregate.update(row.get("finding_counts", {}))
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_CORPUS_AUDIT",
        "target": asdict(target),
        "mod_count": len(rows),
        "duplicate_input_count": len(requested) - len(directories),
        "unavailable_mod_count": sum(row.get("audit_status") == "UNAVAILABLE" for row in rows),
        "skipped_budget_mod_count": sum(row.get("audit_status") == "SKIPPED_BUDGET" for row in rows),
        "budget_summary": {
            "max_files_per_mod": max_files_per_mod,
            "max_jars_per_mod": max_jars_per_mod,
            "observed_file_count": sum(int(row.get("file_count", 0)) for row in rows),
            "observed_jar_count": sum(int(row.get("jar_count", 0)) for row in rows),
        },
        "finding_counts": dict(sorted(aggregate.items())),
        "mods": rows,
    }


def write_corpus_audit(report: dict, output: Path, mod_directories: list[Path]) -> Path:
    output = output.expanduser().resolve()
    for directory in mod_directories:
        try:
            output.relative_to(directory.expanduser().resolve())
        except ValueError:
            continue
        raise ValueError("Corpus report output must not be inside an input mod directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output

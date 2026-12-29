from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from bridgeforge import __version__

@dataclass(frozen=True)
class TargetProfile:
    starsector: str = "0.98.x"
    java: int = 17


@dataclass
class Finding:
    id: str
    category: str
    severity: str
    classification: str
    confidence: str
    explanation: str
    file: str | None = None
    evidence: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    input_path: Path
    target: TargetProfile
    files: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    jars: list[dict[str, Any]] = field(default_factory=list)
    compiled_class_names: set[str] = field(default_factory=set)
    bytecode_library_references: set[str] = field(default_factory=set)
    library_usage: list[dict[str, Any]] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    source_facts: list[dict[str, Any]] = field(default_factory=list)
    migration_context: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    metadata_parse_mode: str = "UNAVAILABLE"
    declared_starsector: str | None = None
    estimated_starsector: str = "UNKNOWN"
    estimated_java: str = "UNKNOWN"
    vanilla_core: str | None = None  # the game core the scan compared with
    notes: list[str] = field(default_factory=list)  # what the scan could not check, for the report's summary

    def add(self, **kwargs: Any) -> None:
        self.findings.append(Finding(**kwargs))

    def manifest(self) -> dict[str, Any]:
        return {
            "bridgeforge_version": __version__,
            "input_mod": str(self.input_path),
            "target": asdict(self.target),
            "metadata": self.metadata,
            "metadata_parse": {"mode": self.metadata_parse_mode, "declared_starsector": self.declared_starsector},
            "estimated_original_environment": {
                "starsector": self.estimated_starsector,
                "java": self.estimated_java,
            },
            "vanilla_core": self.vanilla_core,
            "notes": self.notes,
            "inventory": self.files,
            "jars": self.jars,
            "library_usage": self.library_usage,
            "imports": self.imports,
            "source_facts": self.source_facts,
            "migration_context": self.migration_context,
            "findings": [asdict(finding) for finding in self.findings],
        }

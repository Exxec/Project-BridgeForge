"""Re-scan every mod with real revival work recorded (ROADMAP P14 item 32).

Generalizes item 23's full corpus recheck (2026-09-21, done by hand with a throwaway script) into
a reusable command. Mod discovery reuses `project_board`'s own tested layout logic rather than
re-deriving it: a mod qualifies when it has a `working/mod_info.json` AND a `REVIVAL_REPORT.md`
(real revival work recorded) - this naturally excludes the Ironclads intake queue (no `working/`
copy exists for any of it yet) and non-canonical copies (`scratch/`, `builds/`, `_rig/mods/`,
anything starting with `_`) without special-casing them.

Uses the corrected item-23 procedure, not the literal roadmap text: `scan_mod(...,
compile_check=False)` for the finding set, plus the standalone `compile_loose_scripts` (which
defaults `provider_roots` the same way the `compile-check` CLI command does) for the compile
signal - `scan --compile-check`'s own code path could not resolve a declared dependency at all
before item 29's fix, and even after it, calling the two separately keeps this module decoupled
from a full scan's slower compile-check integration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import corpus_coverage as cov
from ..baseline import load_baseline_keys, mod_baseline_path as _mod_baseline_path, split_by_baseline
from ..compile_check import compile_loose_scripts
from ..models import TargetProfile
from ..project_board import project_board
from bridgeforge.scan.scanner import scan_mod

SCHEMA_VERSION = 2  # 2: INCOMPLETE, errors, compile_failures, not_compiled, coverage (106.3)
READY_STATUSES = ("READY", "READY_FOR_LIVE_TEST", "READY_WITH_REVIEW_ITEMS")
NO_REPORT = cov.Reason("no REVIVAL_REPORT.md (--include-intake takes it)", cov.BY_RULE)
SCAN_FAILED = cov.Reason("scan failed", cov.UNREAD)


def _qualifying_mods(repo_root: Path, require_report: bool = True) -> tuple[list[dict], list[cov.Reason]]:
    """(the rows to scan, why each other row of the board is not scanned)."""
    rows, skips = [], []
    for row in project_board(repo_root)["mods"]:
        if row["working"] and (row["evidence"]["report"] or not require_report):
            rows.append(row)
        elif row["working"]:
            skips.append(NO_REPORT)
        else:
            flat = row["area"] == "Done" and (repo_root / "Done" / str(row["folder"]) / "mod_info.json").is_file()
            skips.append(cov.FLAT_UNSUPPORTED if flat else cov.NO_MOD_ROOT)
    return sorted(rows, key=lambda r: r["folder"]), skips


def _recheck_one(name: str, working: Path, vanilla_core: Path | None, declared_status: str | None, declared_status_confidence: str | None) -> dict[str, Any]:
    try:
        result = scan_mod(Path(working), TargetProfile(), vanilla_core, compile_check=False)
    except (ValueError, OSError) as exc:
        return {"mod": name, "error": str(exc)}
    findings = result.findings
    baseline_path = _mod_baseline_path(Path(working))
    baselined_count = 0
    if baseline_path is not None:
        try:
            keys = load_baseline_keys(baseline_path)
        except (OSError, ValueError):
            baseline_path = None
        else:
            kept, _resolved = split_by_baseline(findings, keys)
            baselined_count = len(findings) - len(kept)
            findings = kept
    by_classification: dict[str, int] = {}
    for finding in findings:
        by_classification[finding.classification] = by_classification.get(finding.classification, 0) + 1
    manual_ids = sorted({finding.id for finding in findings if finding.classification == "MANUAL"})
    compile_status = None
    compile_errors = None
    if vanilla_core is not None:
        compile_result = compile_loose_scripts(Path(working), vanilla_core=vanilla_core)
        compile_status = compile_result.get("status")
        compile_errors = compile_result.get("error_count")
    return {
        "mod": name,
        "working": str(working),
        "files": len(result.files),
        "findings_total": len(findings),
        "baselined_findings": baselined_count,
        "baseline": str(baseline_path) if baseline_path is not None else None,
        "by_classification": by_classification,
        "manual_ids": manual_ids,
        "compile_status": compile_status,
        "compile_errors": compile_errors,
        "declared_completion_status": declared_status,
        "declared_completion_status_confidence": declared_status_confidence,
    }


def _checked_core(vanilla_core: Path | None) -> Path | None:
    """The core, refused when it is not one: a mistyped path ran without a core and answered OK (106.3 B6)."""
    if vanilla_core is None:
        return None
    core = Path(vanilla_core).expanduser().resolve()
    if not (core / "starfarer.api.jar").is_file():
        raise ValueError(f"--vanilla-core {core} is not a starsector-core (no starfarer.api.jar)")
    return core


def _scan_rows(rows: list[dict], core: Path | None, saved, progress, jobs: int) -> list[dict]:
    """One result per row. A saved result counts only while the working copy and its declared status are as they were: two broken
    `.ship` files added after an interruption gave "0 findings (from checkpoint)" (106.3 B7). A failed scan is not saved."""
    from ..genome.gene_set import fingerprint
    from ..parallel import side_by_side
    from ..scan.scan_common import SETTINGS_BASELINE_FILE

    def beside(copy: str) -> str | None:  # the one record a scan reads outside the working copy
        path = Path(copy).parent / SETTINGS_BASELINE_FILE
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    # By working copy: one folder name can be in `In operation/` and in `Done/`, and once per release there.
    declared = {row["working"]: (row.get("declared_completion_status"), row.get("declared_completion_status_confidence")) for row in rows}
    inputs = {copy: [fingerprint(Path(copy)), beside(copy), *status] for copy, status in declared.items()}
    by_copy = {copy: record["result"] for copy in inputs if (record := saved.get(copy)) is not None and record["inputs"] == inputs[copy]}
    if progress:
        for number, record in enumerate(by_copy.values(), 1):
            progress(number, len(rows), record, None)
    pending = [(row["working"], (row["folder"], Path(row["working"]), core, *declared[row["working"]])) for row in rows if row["working"] not in by_copy]
    for copy, result, seconds in side_by_side(_recheck_one, pending, jobs):
        if "error" not in result:
            saved.add(copy, {"inputs": inputs[copy], "result": result})
        by_copy[copy] = result
        if progress:
            progress(len(by_copy), len(rows), result, seconds)
    return [by_copy[row["working"]] for row in rows]


def corpus_recheck(repo_root: Path, vanilla_core: Path | None = None, require_report: bool = True,
                   checkpoint: Path | None = None, progress=None, jobs: int = 1) -> dict:
    """Re-scan every mod with real revival work recorded under `repo_root`'s `In operation/`.

    See the module docstring for scope and the finding/compile-signal split. `vanilla_core` is
    optional (matching `scan`'s own default), but every vanilla-dependent check - which is most of
    them - returns UNKNOWN without it, and no compile signal is produced at all. A core that is not one is refused.

    Status: REGRESSION when a mod that claims to be ready carries a MANUAL finding or a script that does not compile;
    INCOMPLETE when a mod could not be scanned, or a core was given and no compiler could run; else OK.

    `require_report=False` (ROADMAP P14 item 8 triage pass) widens scope to every mod with a
    `working/mod_info.json`, report or not - the Ironclads intake queue's own 265 workspaces have
    never had a revival pass (no `REVIVAL_REPORT.md`), but share the identical `working/` layout,
    so the same scan/compile-check machinery applies unchanged. The `REGRESSION` status check below
    still only fires for a mod with a declared ready status, so intake-only mods (which have none)
    never trigger it - this widening only adds coverage, it never changes what counts as a
    regression.
    """
    from ..genome.gene_set import fingerprint
    from ..progress import Checkpoint
    from ..scan.scan_registry import scanner_identity

    repo, core = repo_root.expanduser().resolve(), _checked_core(vanilla_core)
    rows, skips = _qualifying_mods(repo, require_report)
    header = {"checkpoint": SCHEMA_VERSION, "repo": str(repo), "vanilla_core": str(core) if core else None, "core": fingerprint(core),
              "checks": scanner_identity(), "require_report": require_report, "keyed_by": "working"}
    with Checkpoint(checkpoint, header) as saved:
        mods = _scan_rows(rows, core, saved, progress, jobs)
    scanned = [m for m in mods if "error" not in m]
    errors = [m["mod"] for m in mods if "error" in m]
    compile_failures = [m["mod"] for m in scanned if m["compile_status"] == "FAIL"]
    not_compiled = [m["mod"] for m in scanned if core is not None and m["compile_status"] not in ("PASS", "FAIL")]
    regressions = [m["mod"] for m in scanned if m["declared_completion_status"] in READY_STATUSES
                   and (m["by_classification"].get("MANUAL", 0) > 0 or m["compile_status"] == "FAIL")]
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "corpus-recheck",
        "status": "REGRESSION" if regressions else "INCOMPLETE" if errors or not_compiled else "OK",
        "repo_root": str(repo),
        "vanilla_core": str(core) if core is not None else None,
        "mod_count": len(mods),
        "regressions": regressions,
        "errors": errors,
        "compile_failures": compile_failures,
        "not_compiled": not_compiled,
        "coverage": cov.tally(len(scanned), [*skips, *(SCAN_FAILED for _ in errors)]),
        "mods": mods,
    }


def render_markdown(recheck: dict) -> str:
    """A roll-up table matching item 23's own hand-written format, for `--write-markdown`."""
    lines = [
        "# Corpus recheck",
        "",
        f"{recheck['mod_count']} mod(s) with real revival work recorded, under `{recheck['repo_root']}`.",
        "",
        cov.line(recheck["coverage"]),
        "",
    ]
    if recheck["regressions"]:
        lines.append(f"**Regression: {len(recheck['regressions'])} mod(s) with a declared ready status now carry a MANUAL finding or do not compile:** " + ", ".join(f"`{m}`" for m in recheck["regressions"]))
        lines.append("")
    lines.append("| Mod | Files | MANUAL | REVIEW | Compile | Errs | Declared status | MANUAL finding ids |")
    lines.append("| --- | ---: | ---: | ---: | --- | ---: | --- | --- |")
    for mod in recheck["mods"]:
        if "error" in mod:
            lines.append(f"| {mod['mod']} | — | — | — | ERROR | — | — | {mod['error']} |")
            continue
        manual = mod["by_classification"].get("MANUAL", 0)
        review = mod["by_classification"].get("REVIEW", 0)
        compile_status = mod["compile_status"] or "—"
        compile_errors = mod["compile_errors"] if mod["compile_errors"] is not None else "—"
        declared = mod["declared_completion_status"] or "—"
        if mod["declared_completion_status_confidence"] == "BEST_EFFORT":
            declared += " (best-effort)"
        ids = ", ".join(mod["manual_ids"]) or "—"
        lines.append(f"| {mod['mod']} | {mod['files']} | {manual} | {review} | {compile_status} | {compile_errors} | {declared} | {ids} |")
    return "\n".join(lines) + "\n"

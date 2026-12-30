"""Draft REVIVAL_REPORT.md/REVIVAL_PLAN.md scaffolding from real scan+compile evidence.

A clean mod (0 MANUAL findings, compile PASS) still needs a hand-shaped `REVIVAL_REPORT.md`/
`REVIVAL_PLAN.md` pair before `board`/`corpus-recheck` can resolve a declared completion status,
or `release`'s `audit_revival` gate can even run (it requires both files to exist). Writing that
prose by hand for a mod that already has nothing left to review is pure friction - the content is
entirely derivable from a scan plus a compile-check.

This only ever drafts for a mod that is *actually* clean: any MANUAL finding, a compile FAIL or a
compile that was not performed (no JDK: run it again with one)
blocks the draft outright (`status: BLOCKED`), same refusal shape as the fixers' `FixerError` -
never fabricate a PASS. SAVE COMPATIBILITY CHECK and LIVE STARSECTOR TEST are not mechanically
checkable at all, so they are always recorded as not performed and the drafted completion status
is always READY_FOR_LIVE_TEST, never READY - matching `revival_audit.COMPLETION_STATUSES` and the
existing convention seen across the real corpus's hand-written reports for a mod in this same
shape (Bionic-Alteration, M3SV, RogueSynth, SEEKER, Silent-Armada, Xenoargh-AI-Overhaul,
Xenoargh-EZ-Damage, Xenoargh-FX-Core - every one of them REVIEW findings and all, `READY_FOR_
LIVE_TEST`). The owner can retitle a draft to `READY_WITH_REVIEW_ITEMS` by hand if the REVIEW
items below warrant flagging more heavily before a live-test pass.

Mirrors `corpus_recheck`'s own scan/compile split (`scan_mod(..., compile_check=False)` for the
finding set, standalone `compile_loose_scripts` for the compile signal) rather than `scan
--compile-check`'s slower integrated path.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .baseline import finding_baseline_key, is_accepted, mod_baseline_keys
from .compile_check import JAVAC_ONLY, UNKNOWN, compile_loose_scripts, discover_loose_scripts
from .mod_files import read_mod_info
from .models import TargetProfile
from .report_status import SETTLED_STATUSES, last_status
from .safeio import atomic_write_bytes, atomic_write_text
from bridgeforge.scan.scanner import _load_lenient_json_file, scan_mod

SCHEMA_VERSION = 1

_VALIDATION_LABELS_NOT_MECHANICALLY_CHECKABLE = (
    "SAVE COMPATIBILITY CHECK",
    "LIVE STARSECTOR TEST",
)


def _compile_texts(result: dict, build: str | None) -> tuple[str, str]:
    """The COMPILE and API SIGNATURE CHECK entries, from what ran. A script only Janino rejects was a PASS where Janino had not run
    (review 106.3 area 7, 2026-12-29). A compile that never ran has no entry: it blocks the draft."""
    core, count = build or "the given core", len(result.get("files") or [])
    if not count:
        text = f"PASS (no loose script to be compiled against {core})"
        return text, text
    passed = f"PASS ({result['error_count']} errors, {count} loose script(s) compiled against {core})"
    if result["status"] == JAVAC_ONLY:
        why = (result.get("janino") or {}).get("reason") or "no reason given"
        return (f"PARTIAL (javac accepts the {count} loose script(s) against {core}; the game's own compiler, Janino, did not check "
                f"them: {why})"), passed
    if result["status"] == UNKNOWN:
        why = (result.get("janino") or {}).get("reason") or "no reason given"
        return f"UNKNOWN (javac and the game's own compiler, Janino, accept what is asked for against {core}, but {why})", passed
    return passed, passed


def _static_text(review_count: int, unknown_count: int, standing_note: str) -> str:
    items = f"{review_count} REVIEW item(s) below{standing_note}"
    if unknown_count:
        return f"PARTIAL (0 MANUAL findings; {unknown_count} UNKNOWN, what could not be checked, listed below; {items})"
    return f"PASS (0 MANUAL findings; {items})"


def draft_revival_report(mod_dir: Path, vanilla_core: Path | None = None, provider_roots: list[Path] | None = None,
                         previous_build: dict | None = None) -> dict:
    """Compute (never write) a REVIVAL_REPORT.md/REVIVAL_PLAN.md draft, or refuse with why not. `previous_build` (revive's
    comparison, ROADMAP-3 95.2) labels each listed finding with whether the previous build already had it."""
    root = Path(mod_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"{root} is not an existing directory.")

    # provider_roots resolve class references against declared dependencies (SEEKER 0.6.6's MagicLib weapon
    # effects were BLOCKED here, 2026-09-28, though revive's own scan resolved them).
    # Scan for the build the given core reports, as revive does (`revive._target_profile`, 92.13). The default (0.98.x, read
    # as 0.98a) made a mod declaring 0.98.5a-RC10 "another version ... than the configured target (0.98a)" in
    # Unofficial-New-Game-Plus's RC10 draft (2026-12-19; ROADMAP-3 104.8). No readable core: the generic default, as before.
    from .game_version import core_game_version

    build = core_game_version(vanilla_core)
    target = TargetProfile(starsector=build) if build else TargetProfile()
    result = scan_mod(root, target, vanilla_core, compile_check=False, provider_roots=provider_roots)
    # Findings the mod's own baseline accepts (working/reports/baseline*.json) don't block the draft,
    # as corpus-recheck and revive treat them; the report lists them in their own section instead.
    accepted_keys = mod_baseline_keys(root)
    accepted = [finding for finding in result.findings if is_accepted(finding, accepted_keys)]
    findings = [finding for finding in result.findings if not is_accepted(finding, accepted_keys)]
    by_classification: dict[str, int] = {}
    for finding in findings:
        by_classification[finding.classification] = by_classification.get(finding.classification, 0) + 1

    blocking = sorted(
        f"{finding.id} (`{finding.file}`)" if finding.file else finding.id
        for finding in findings
        if finding.classification == "MANUAL"
    )

    compile_result: dict | None = None
    if vanilla_core is not None:
        compile_result = compile_loose_scripts(root, vanilla_core=vanilla_core, provider_roots=provider_roots)
        if compile_result["status"] == "FAIL":
            blocking.append(f"compile: {compile_result['error_count']} javac error(s) (run `compile-check` for detail)")
        elif compile_result["status"] == "UNAVAILABLE" and discover_loose_scripts(root):
            # Nothing was compiled, with or without a JDK, and the queues would take READY_FOR_LIVE_TEST for a compiled mod.
            blocking.append(f"compile: not performed ({compile_result.get('reason') or 'no reason given'})")
    else:
        blocking.append("no --vanilla-core given: compile status cannot be established")

    base = {
        "schema_version": SCHEMA_VERSION, "mode": "REVIVAL_REPORT_DRAFT", "mod": str(root),
        "findings_total": len(findings), "by_classification": by_classification, "accepted_by_baseline": len(accepted),
    }
    if blocking:
        return {**base, "status": "BLOCKED", "blocking": blocking}

    metadata = _load_lenient_json_file(root / "mod_info.json") if (root / "mod_info.json").is_file() else {}
    metadata = metadata if isinstance(metadata, dict) else {}
    mod_id = str(metadata.get("id") or "")
    mod_name = str(metadata.get("name") or mod_id or root.name)
    dependencies = metadata.get("dependencies") or []
    dep_names = [str(item.get("name") or item.get("id")) for item in dependencies if isinstance(item, dict) and (item.get("name") or item.get("id"))]
    dependency_check_text = f"PASS (declared: {', '.join(dep_names)})" if dep_names else "PASS (no dependencies declared)"

    from .standing_acceptance import accepted_records, accepts, render_lines

    # Findings the owner accepted as authored for every mod are listed apart from the REVIEW items (98.23 l).
    # A SAFE one too: CSV padding is accepted as authored, only for the SAFE classification (100.8).
    standing = [finding for finding in findings if finding.classification in ("REVIEW", "SAFE") and accepts(finding)]
    review_count = by_classification.get("REVIEW", 0) - sum(1 for finding in standing if finding.classification == "REVIEW")
    standing_note = f", {len(standing)} accepted by standing rule" if standing else ""
    safe_count = by_classification.get("SAFE", 0) - sum(1 for finding in standing if finding.classification == "SAFE")
    file_count = len(result.files)
    # `build`, read above, names the core the draft compiled against (96.5 A1: drafts said RC8 for RC7 revivals).
    compile_text, signature_text = _compile_texts(compile_result or {}, build)
    unknown_findings = [finding for finding in findings if finding.classification == "UNKNOWN"]
    static_text = _static_text(review_count, len(unknown_findings), standing_note)

    report_lines = [
        f"# Revival Report: {mod_name}" + (f" ({build})" if build else ""),
        "",
        f"Date: {date.today().isoformat()}",
        f"Working copy: `{root}`",
        "Drafted by `bridgeforge revival-report-draft` from real scan + compile-check evidence. "
        "SAVE COMPATIBILITY CHECK and LIVE STARSECTOR TEST are not mechanically checkable and are "
        "recorded as not yet performed; review before a release build.",
        "",
        "## Validation",
        "",
        f"- SOURCE REVIEW — PASS ({file_count} files scanned, {review_count} REVIEW item(s) noted below{standing_note}, {safe_count} SAFE)",
        f"- COMPILE — {compile_text}",
        f"- STATIC VALIDATION — {static_text}",
        "- PACKAGE VALIDATION — NOT PERFORMED (no release archive built yet)",
        f"- DEPENDENCY CHECK — {dependency_check_text}",
        f"- API SIGNATURE CHECK — {signature_text}",
        "- SAVE COMPATIBILITY CHECK — NOT PERFORMED (deferred to live test pass)",
        "- LIVE STARSECTOR TEST — NOT PERFORMED (deferred to live test pass)",
        "",
        "## Review items (non-blocking)",
        "",
    ]
    from .previous_build import finding_label

    def label(finding) -> str:
        return finding_label(finding_baseline_key(finding), previous_build)

    review_findings = [finding for finding in findings if finding.classification == "REVIEW" and not accepts(finding)]
    if review_findings:
        for finding in review_findings:
            report_lines.append(f"- [{finding.id}] `{finding.file or ''}` — {finding.explanation}" + label(finding))
    else:
        report_lines.append("(none)")
    if unknown_findings:
        report_lines += ["", "## Could not be checked (UNKNOWN: neither clean nor a fault)", ""]
        report_lines += [f"- [{finding.id}] `{finding.file or ''}` — {finding.explanation}" + label(finding) for finding in unknown_findings]
    if accepted:
        report_lines += ["", "## Accepted by baseline (reviewed earlier, not re-reviewed here)", ""]
        report_lines += [f"- [{finding.id}] `{finding.file or ''}` ({finding.classification}) — {finding.explanation}" + label(finding) for finding in accepted]
    # The owner's standing acceptances (98.23 l): listed with the ruling and its evidence, not as review items.
    report_lines += render_lines(accepted_records(standing))
    report_lines += ["", "READY_FOR_LIVE_TEST"]
    report_text = "\n".join(report_lines) + "\n"

    def box(text: str) -> str:
        return "[x]" if text.startswith("PASS") else "[ ]"

    plan_lines = [
        f"# Revival Plan: {mod_name}",
        "",
        "Drafted by `bridgeforge revival-report-draft`; a ticked stage was performed and "
        "passed. The report says why a stage is not ticked.",
        "",
        "- [x] SOURCE REVIEW",
        f"- {box(compile_text)} COMPILE",
        f"- {box(static_text)} STATIC VALIDATION",
        "- [ ] PACKAGE VALIDATION",
        "- [x] DEPENDENCY CHECK",
        f"- {box(signature_text)} API SIGNATURE CHECK",
        "- [ ] SAVE COMPATIBILITY CHECK (deferred to live test pass)",
        "- [ ] LIVE STARSECTOR TEST (deferred to live test pass)",
    ]
    plan_text = "\n".join(plan_lines) + "\n"

    return {
        **base, "status": "OK", "compile": compile_text, "mod_id": mod_id, "completion_status": "READY_FOR_LIVE_TEST",
        "report_text": report_text, "plan_text": plan_text,
    }


def write_revival_report_draft(mod_dir: Path, vanilla_core: Path | None = None, provider_roots: list[Path] | None = None, force: bool = False,
                               previous_build: dict | None = None) -> dict:
    """`draft_revival_report`, then write `reports/REVIVAL_REPORT.md`/`REVIVAL_PLAN.md` (never overwrites without `force`).

    One exception (ROADMAP-3 98.23 e): when the report ends a `bump-version` section for the mod's current version, the old
    report and plan are copied to `REVIVAL_REPORT.<old version>.md` / `REVIVAL_PLAN.<old version>.md` (a free name, never
    over an earlier copy) and the pair is redrafted for the new build."""
    draft = draft_revival_report(mod_dir, vanilla_core=vanilla_core, provider_roots=provider_roots, previous_build=previous_build)
    if draft["status"] != "OK":
        return draft
    root = Path(mod_dir).expanduser().resolve()
    reports_dir = root / "reports"
    report_path = reports_dir / "REVIVAL_REPORT.md"
    plan_path = reports_dir / "REVIVAL_PLAN.md"
    existing = [path for path in (report_path, plan_path) if path.is_file()]
    bumped_from = _bumped_from(root, report_path) if existing and not force else None
    if existing and not force and bumped_from is None:
        return {**draft, "status": "REFUSED", "reason": "Would overwrite an existing file; pass force=True to replace it.",
                "existing": [str(path) for path in existing]}
    kept = [str(path) for path in _keep_copies(existing, bumped_from)] if bumped_from else []
    reports_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(report_path, draft["report_text"])
    atomic_write_text(plan_path, draft["plan_text"])
    return {**draft, "status": "WRITTEN", "report_path": str(report_path), "plan_path": str(plan_path), "kept_previous": kept}


def _bumped_from(root: Path, report_path: Path) -> str | None:
    """The version `bump-version` moved from, when the report ENDS with its section for the mod's current version: the last
    `Version X -> <current>.` line followed only by READY_FOR_LIVE_TEST. Anything recorded after the bump (a `## Live run`
    section and its LIVE_VALIDATED, written by `probe-group record` without a version change) or a settled status means the
    report is no longer the bump's, so None: it is never moved aside (review of 98.23 e)."""
    version = (read_mod_info(root) or {}).get("version")
    if not isinstance(version, str) or not version or not report_path.is_file():
        return None
    text = report_path.read_text(encoding="utf-8")
    if last_status(text) in SETTLED_STATUSES:
        return None
    found = list(re.finditer(rf"^Version (.+?) -> {re.escape(version)}\.[ \t]*\r?$", text, re.MULTILINE))
    if not found or text[found[-1].end():].strip() != "READY_FOR_LIVE_TEST":
        return None
    return found[-1].group(1)


def _keep_copies(paths: list[Path], version: str) -> list[Path]:
    """Copy each of `paths` beside itself as `<stem>.<version>.md`, all with one suffix (`-N` when any of those names is
    taken), so a kept report and plan stay a pair. Never deletes."""
    label = re.sub(r"[^\w.+-]", "_", version)

    def named(path: Path, n: int) -> Path:
        return path.with_name(f"{path.stem}.{label}{'' if n == 1 else f'-{n}'}{path.suffix}")

    n = 1
    while any(named(path, n).exists() for path in paths):
        n += 1
    kept = []
    for path in paths:
        atomic_write_bytes(named(path, n), path.read_bytes())
        kept.append(named(path, n))
    return kept

"""`bridgeforge revive`: run the mechanical part of a revival unattended, and package the rest (ROADMAP P15 item 2).

Given a workspace (`<ws>/working/mod_info.json`), it loops: scan (with the loose-script compile check
when `--vanilla-core` is given), apply every fixer it is allowed to apply, rescan, until a round
changes nothing. What remains becomes **escalation packets** under `<ws>/reports/escalations/`:

- `agent` packets (tiers `code`, `mechanical`, `inspect`): one per finding id and file. Each holds the
  finding and its evidence, the only files that may change, a numbered excerpt of the file around
  the lines the evidence names, the vanilla/tooling hints for that finding family, and the exact
  check that decides "done" (`bridgeforge escalation verify`). They are written for an AI to work
  on without reading anything else, and BridgeForge, not the AI, decides whether the work passed.
- `owner` packets (tiers `decision`, `input`, and fixers awaiting approval): the question, the
  evidence, and for a fixer its dry-run diff.

What it may apply without asking: a fixer whose findings are all classified SAFE. Anything else
(REVIEW, MANUAL, UNKNOWN) needs approval, either per run (`--approve ID`) or standing, in the queue's
`AUTOMATION_POLICY.json` ("decide once, apply everywhere"). MANUAL and UNKNOWN findings are never
fixed without one of those. `working/` changes only with `--apply`; reports are always written.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import asdict
from pathlib import Path

from .automation import ACTIONABLE, bucket, tier_for
from .fixers import SUPPORTED_FINDINGS, FixerError, apply_fix, compute_fix, unified_diff_for_change
from bridgeforge.file_hash import sha256_file_or_none as _sha256  # 96.5 A10

SCHEMA_VERSION = 1
DEFAULT_TARGET = "0.98a-RC8"
POLICY_NAME = "AUTOMATION_POLICY.json"
AGENT_TIERS = {"code", "mechanical", "inspect", "unclassified"}
EXCERPT_CONTEXT = 40
EXCERPT_MAX_LINES = 400
_LINE_REFS = re.compile(r"(?::|\bline )(\d{1,6})\b")

# Where to look for evidence, per finding family. Packets carry these so an agent starts from the
# right BridgeForge command instead of guessing at the game's API.
HINTS = {
    # The recipe used by hand on Unusually Gullible Hullmods, Molecular Replicator and Flu-X (2026-09-29/30).
    "hullmod-instance-state": ("The game makes ONE instance of a hull mod and shares it across every ship that has it, so a field written "
                               "during combat or refit leaks between ships. Move each listed field into per-ship state: "
                               "`ship.getCustomData()` keyed by a constant plus ship.getId() (or one small static inner State class "
                               "stored there), read and written where the field was. Keep constants and values set only in the "
                               "declaration as they are. Do not change any formula, timing or effect; only where the value is kept."),
    "removed-api-call": "The replacement is named in the finding. `bridgeforge api-diff` lists what RC8 removed or changed; RevenantLib's bf.legacyfleets/bf.legacyworld hold shims for 0.6 world-gen and fleet calls.",
    "legacy-vanilla-class-import": "Find the RC8 successor with `bridgeforge api-diff` or `javap -cp starfarer.api.jar`; never guess a class name.",
    "loose-script-compile-error": "The javac errors are the evidence. Janino compiles loose scripts at runtime: no generics inference beyond Java 5-era, no lambdas, no enhanced switch.",
    "loose-script-janino-risk": "Janino (the game's runtime compiler for data/**.java) rejects generics use it cannot infer, lambdas and newer syntax; rewrite in Java 5-era syntax.",
    "target-interface-method-missing": "Add the RC8-required method with the base class's default behaviour; do not change existing bodies.",
    "configured-source-class-missing-from-jar": "A CSV/JSON names a class that is neither in a jar nor compiled loose. Check `bridgeforge verify-shadow` and the mod's own src/.",
    "content-reference-unresolved": "`bridgeforge dependency-substitutes` and `vendor-plan` show which mod defines the id; `content-diff` whether vanilla removed it.",
    "content-reference-removed-in-vanilla": "Vanilla removed these ids; choose a replacement id or drop the reference (an expected change).",
}
RULES = (
    "Edit only the files listed under 'Files you may change'. Anything else is rejected.",
    "Make the smallest change that resolves the finding. Do not delete or stub out behaviour to make a finding disappear; if removal is the right fix, say so in the note as an expected change.",
    "Every claim about the game or its API needs evidence (javap output, a vanilla file, a log line); cite it in the note.",
    "Write the note to the path in $BF_NOTE: what you changed, why, the evidence, and any behaviour change a player would notice.",
    "BridgeForge re-verifies your work: the finding must be gone and no new MANUAL/UNKNOWN finding may appear. Compiling is not proof of behaviour, so the result is labelled REVIEW.",
    # Agents twice rewrote a file in the main session's memory folder (2026-10-01/02, caught by --watch-dir).
    "Write nothing outside this sandbox: not the project's other folders, not any memory, notes or settings folder. "
    "Put everything you learned in the note.",
)


class ReviveError(ValueError):
    """Raised for a workspace without a working copy, or an unreadable policy file."""


def _now(now=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))


def load_policy(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {"approved_fixers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReviveError(f"{path}: {exc}") from exc
    return {"approved_fixers": dict(data.get("approved_fixers") or {})}


PROVIDER_SOURCES_FILE = "PROVIDER_SOURCES.json"


def outside_provider_sources(queue: Path) -> list[Path]:
    """Extra mods/ folders whose copies of a declared dependency count when scanning (ROADMAP 34.25, 2026-10-04):
    `<queue>/PROVIDER_SOURCES.json` as {"sources": [paths]}. Opt-in per queue so a test or another machine scans the
    same way; list only 0.98 collections (an install's mods/, a 0.98 modpack): an older archive's copies would make
    content RC8's version removed look present (Roider Union 1.4.5 still has what 2.3.1 dropped)."""
    path = Path(queue) / PROVIDER_SOURCES_FILE
    if not path.is_file():
        return []
    try:
        return [Path(p) for p in json.loads(path.read_text(encoding="utf-8")).get("sources") or []]
    except (OSError, ValueError):
        return []


def _provider_roots(working: Path, reference_core: Path | None = None, extra: list[Path] | None = None) -> list[Path] | None:
    """Where a declared dependency's classes and content resolve for a scan or a report draft of `working`.

    - The rig's mods/ holds the libraries mods depend on.
    - The queue itself: a dependency revived alongside (Communist Clouds -> Vayra Merged) is not in the rig, and its content read
      as unresolved in mods that already declared it (2026-10-01).
    - The queue's PROVIDER_SOURCES.json folders (ROADMAP 34.25).
    - The reference install's mods/: the libraries the mod was built against live there, declared or not (Bultach's custom start
      uses Nexerelin's NGCAddStartingShipsByFleetType; ROADMAP-3 item 92.35, 2026-11-16).
    - `extra`: folders named on the command line (`revive --providers`).
    The report draft resolves where the scan does: Sunrider's draft said BLOCKED on "5 javac error(s)" that were only LazyLib and
    MagicLib, which revive's own scan had found in the reference install's mods/ (ROADMAP-3 item 93.36, 2026-11-17)."""
    queue = Path(working).resolve().parent.parent
    reference_mods = [Path(reference_core).resolve().parent / "mods"] if reference_core else []
    roots = [queue / "_rig" / "mods", queue, *outside_provider_sources(queue), *reference_mods, *(extra or [])]
    return [p for p in roots if p.is_dir()] or None


def _target_profile(target: str | None):
    """The scan target for a revive run. ROADMAP-3 item 92.13 (2026-11-16): revive resolved its target from the core
    (0.98.5a-RC7) but scanned with the generic default 0.98.x, so `mod-info-game-version-inexact` never fired for a mod
    declaring "0.98" and, once bumped by hand, fired against the correct value (normalised to 0.98a; 92.21)."""
    from .models import TargetProfile

    return TargetProfile(starsector=target) if target else None


def _reference_comparison(working: Path, vanilla_core: Path | None, reference_core: Path | None) -> dict | None:
    """Over-budget variants on the core the mod was made for vs the target: the difference is what the new build's costs
    pushed over (the only trims the 2026-09-27 ruling allows). It settled the six-mod batch (42 authored, 0 regressions) but
    took a hand-written script (ROADMAP-3 item 92.23, 2026-11-16)."""
    if vanilla_core is None or reference_core is None:
        return None
    from .models import ScanResult, TargetProfile
    from bridgeforge.scan.scanner import _scan_variant_validity

    over = {}
    for label, core in (("reference", Path(reference_core)), ("target", Path(vanilla_core))):
        found = ScanResult(input_path=working, target=TargetProfile())
        _scan_variant_validity(working, found, core)
        over[label] = {f.file for f in found.findings if f.id == "variant-op-over-budget"}
    return {"variant-op-over-budget": {"reference": len(over["reference"]), "target": len(over["target"]),
                                       "regressions": sorted(over["target"] - over["reference"])}}


def _declared_game_version(workspace: Path) -> str | None:
    """mod_info gameVersion as the author shipped it: original/ first (working/ may already be bumped), then working/."""
    from bridgeforge.scan.scanner import _load_lenient_json_file

    originals = sorted((workspace / "original").glob("*/mod_info.json")) + sorted((workspace / "original").glob("*/*/mod_info.json"))
    for path in [*originals, workspace / "working" / "mod_info.json"]:
        info = _load_lenient_json_file(path) if path.is_file() else None
        if isinstance(info, dict) and isinstance(info.get("gameVersion"), str):
            return info["gameVersion"]
    return None


def _resolve_reference_core(workspace: Path, vanilla_core: Path) -> Path | None:
    """The installed core the mod was made for, from its declared gameVersion, among the installs beside the target core
    (CLAUDE.md: reference installs sit beside RC8 under Fractal Softworks/). ROADMAP-3 item 92.17."""
    from .game_version import reference_core_for

    install_root = Path(vanilla_core).resolve().parent.parent
    return reference_core_for(_declared_game_version(workspace), [install_root], exclude=Path(vanilla_core))


def _scan(working: Path, vanilla_core: Path | None, target: str | None = None, reference_core: Path | None = None,
          keep: dict | None = None) -> list[dict]:
    """Scan findings minus the ones the mod's own baseline accepts (working/reports/baseline*.json):
    an accepted finding is never fixed, packeted or counted against the mod. `keep` receives the whole scan result
    (`keep["result"]`) and its provider roots, so revive can register the very scan it decided on (ROADMAP-3 96.5 P3)."""
    from .baseline import finding_dict_baseline_key, mod_baseline_keys
    from bridgeforge.scan.scanner import scan_mod

    accepted = mod_baseline_keys(working)
    providers = _provider_roots(working, reference_core)
    result = scan_mod(working, target=_target_profile(target), vanilla_core=vanilla_core, compile_check=vanilla_core is not None,
                      provider_roots=providers)
    if keep is not None:
        keep.update(result=result, provider_roots=providers)
    findings = [asdict(f) for f in result.findings]
    _record_settings_baseline(working, findings)
    return [f for f in findings if finding_dict_baseline_key(f) not in accepted]


def _record_settings_baseline(working: Path, findings: list[dict]) -> None:
    """First acceptance of a small settings.json tuning set (owner's held rule, ROADMAP item 19): record the exact
    keys in <workspace>/SETTINGS_BASELINE.json so a later change turns the finding back into REVIEW."""
    from bridgeforge.scan.scanner import SETTINGS_BASELINE_FILE

    path = Path(working).parent / SETTINGS_BASELINE_FILE
    if Path(working).name != "working" or path.exists():
        return
    for finding in findings:
        if finding["id"] == "settings-json-override-accepted":
            keys = [e for e in finding.get("evidence") or [] if not e.startswith("overridden:")]
            path.write_text(json.dumps({"schema_version": 1, "keys": sorted(keys),
                                        "rule": "owner 2026-09-27: up to 25 deliberate settings.json value changes accepted"}, indent=2) + "\n",
                            encoding="utf-8")
            return


def finding_key(finding: dict) -> tuple[str, str]:
    return finding["id"], finding.get("file") or ""


def packet_id(finding_id: str, file: str) -> str:
    suffix = hashlib.sha1(file.encode("utf-8")).hexdigest()[:8] if file else "mod"
    return f"{finding_id}--{suffix}"


def _fix_options(finding_id: str, working: Path, target: str, vanilla_core: Path | None, findings: list[dict],
                 reference_core: Path | None = None) -> list[dict]:
    # scan_findings: the fixer reuses this run's scan instead of rescanning the whole mod (the five
    # file-list fixers each did, so one round could cost six full scans on a large mod).
    base = {"target_game_version": target, "vanilla_core": vanilla_core, "scan_findings": findings, "reference_core": reference_core}
    if finding_id == "variant-op-over-budget" and reference_core is None:
        # Owner ruling 2026-09-27 option 2 (RC8-06): trim only what the new build's costs pushed over, which needs the
        # core the mod was made for. Without one, revive refuses rather than trim authored loadouts (ROADMAP-3 92.17).
        return [{**base, "refuse": "variant-op-over-budget needs the core the mod was made for (--reference-core, or an "
                 "installed core matching mod_info gameVersion): only variants that fit there are trimmed (owner ruling "
                 "2026-09-27 option 2, RC8-06)."}]
    if finding_id == "faction-known-lists-missing":
        return [{**base, "faction_file": working / f["file"]} for f in findings if f.get("file")]
    if finding_id == "csv-missing-design-type-column":
        return [{**base, "blank_design_type": True}]  # owner ruling 2026-09-30: add the column blank, invent nothing
    if finding_id in ("procgen-planet-row-missing", "procgen-star-row-missing"):
        # One run per type, copying the nearest vanilla row by name (owner ruling 2026-09-30); frequency is zeroed.
        import csv as _csv

        from .fixers import nearest_vanilla_gen_row
        from bridgeforge.scan.scanner import _load_lenient_json_file

        is_star = finding_id == "procgen-star-row-missing"
        vanilla_csv = Path(vanilla_core or "") / "data" / "campaign" / "procgen" / ("star_gen_data.csv" if is_star else "planet_gen_data.csv")
        if vanilla_core is None or not vanilla_csv.is_file():
            return [base]
        with vanilla_csv.open(encoding="utf-8", errors="replace") as handle:
            vanilla_ids = {row[0].strip() for row in _csv.reader(handle) if row and row[0].strip()}
        planets = _load_lenient_json_file(working / "data" / "config" / "planets.json") if (working / "data" / "config" / "planets.json").is_file() else {}
        runs = []
        for finding in findings:
            type_id = next((e.split(":", 1)[1] for e in finding.get("evidence") or [] if e.startswith("type:")), None)
            spec = planets.get(type_id) if isinstance(planets, dict) and type_id else None
            name = str(spec.get("name") or "") if isinstance(spec, dict) else ""
            source_row = nearest_vanilla_gen_row(type_id or "", name, vanilla_ids, is_star) if type_id else None
            if type_id and source_row:
                runs.append({**base, "type_id": type_id, "from_vanilla_id": source_row})
        return runs or [base]
    if finding_id == "data-file-not-utf8":
        from .fixers import pending_named_encodings
        # A person's earlier `fix --encoding` decisions (<workspace>/NAMED_ENCODINGS.json, ROADMAP P15 20.4).
        return [{**base, "encodings": pending_named_encodings(working)}]
    return [base]


def _try_fixers(working: Path, findings: list[dict], *, target: str, vanilla_core: Path | None, approved: set[str], apply: bool,
                named: frozenset[str] | set[str] = frozenset(), reference_core: Path | None = None) -> tuple[list[dict], list[dict]]:
    """Compute every supported fixer; apply the permitted ones. Returns (applied, not applied). `named`: fixers a person named
    for this run. A standing approval never covers a MANUAL or UNKNOWN finding (owner 2026-11-01); naming the fixer does."""
    applied, pending = [], []
    by_id: dict[str, list[dict]] = {}
    for finding in findings:
        by_id.setdefault(finding["id"], []).append(finding)
    for finding_id in sorted(by_id):
        if finding_id not in SUPPORTED_FINDINGS or tier_for(finding_id) != "auto":
            continue
        group = by_id[finding_id]
        classifications = sorted({f["classification"] for f in group})
        unattended = classifications == ["SAFE"]
        person_gated = bool({"MANUAL", "UNKNOWN"} & set(classifications)) and finding_id not in named
        permitted = unattended or (finding_id in approved and not person_gated)
        for options in _fix_options(finding_id, working, target, vanilla_core, group, reference_core):
            if options.get("refuse"):
                pending.append({"finding": finding_id, "state": "FIXER_REFUSED", "reason": options["refuse"], "classifications": classifications})
                continue
            try:
                plan = compute_fix(working, finding_id, options)
            except FixerError as exc:
                pending.append({"finding": finding_id, "state": "FIXER_REFUSED", "reason": str(exc), "classifications": classifications})
                continue
            for reason in options.get("partial_refusals") or []:
                pending.append({"finding": finding_id, "state": "FIXER_REFUSED", "reason": reason, "classifications": classifications})
            diff = "".join(unified_diff_for_change(change) for change in plan.changes)
            # A move (shippable-work-file) writes outside working/: label it relative to working.
            files = sorted(Path(os.path.relpath(Path(change.path).resolve(), Path(working).resolve())).as_posix() + (" (removed)" if change.removed else "")
                           for change in plan.changes)
            if permitted and apply:
                apply_fix(plan)
                applied.append({"finding": finding_id, "files": files, "why": "all SAFE" if unattended else "approved"})
            else:
                pending.append({"finding": finding_id, "state": "READY_NOT_APPLIED" if permitted else "AWAITING_APPROVAL",
                                "files": files, "diff": diff, "classifications": classifications})
    return applied, pending


RECREATION_FINDINGS = ("port-dropped-feature",)  # packet kind "recreation": a plan skeleton, decided by the owner
CONTENT_FINDINGS = ("content-reference-unresolved", "content-reference-removed-in-vanilla")
MAX_VENDOR_PROVIDERS = 2


def content_options(working: Path, *, vanilla_core: Path | None, provider_roots: list[Path], index_path: Path | None = None,
                    reference_core: Path | None = None) -> dict:
    """The three ways out of missing content, computed once for a decision packet (P15 item 9):
    swap or revive a provider (`dependency-substitutes`), copy just the piece (`vendor-plan`, then
    `vendor-copy --plan`), or strip the references (`strip-plan`). Advisory only: each part that
    cannot be computed says why instead of failing the run.
    """
    from .strip_plan import StripPlanError, strip_plan
    from .substitutes import dependency_substitutes
    from .vendor_plan import KINDS, VendorPlanError, vendor_plan

    options: dict = {"notes": []}
    try:
        subs = dependency_substitutes(working, provider_roots, vanilla_core=vanilla_core, index_path=index_path)
    except (OSError, ValueError) as exc:
        options["notes"].append(f"dependency-substitutes failed: {exc}")
        subs = None
    if subs is not None:
        options["substitutes"] = {key: subs[key] for key in ("strategy", "reason", "needed", "uncovered", "licence_notes")}
        options["substitutes"]["providers"] = [{key: item.get(key) for key in ("mod_id", "name", "game_version", "targets_0.98a", "covers")} | {
            "licence": (item.get("licence") or {}).get("decision")} for item in subs["provider_set"]]
        paths = {row["mod_id"]: row["path"] for row in subs["candidates"]}
        vendor = []
        for item in subs["provider_set"][:MAX_VENDOR_PROVIDERS]:
            ids = [key for key in item["covers"] if key.split(":", 1)[0] in KINDS]
            path = paths.get(item["mod_id"])
            if not ids or not path or not Path(path).is_dir():
                continue
            try:
                plan = vendor_plan(Path(path), ids, vanilla_core=vanilla_core)
            except (OSError, VendorPlanError) as exc:
                options["notes"].append(f"vendor-plan for {item['mod_id']} failed: {exc}")
                continue
            id_args = " ".join(f"--id {key}" for key in ids)
            vendor.append({"provider": item["mod_id"], "ids": ids, "licence": plan["licence"]["decision"],
                           "files": sum(1 for e in plan["include"] if e["what"] == "file"),
                           "csv_rows": sum(1 for e in plan["include"] if e["what"] == "csv-row"),
                           "compiled_only": sum(1 for e in plan["include"] if e["what"] == "jar-class"),
                           "suspects": [e["path"] for e in plan["suspects"]], "missing": plan["missing"],
                           "commands": [f'bridgeforge vendor-plan "{path}" {id_args} --json > vendor-plan.json',
                                        'bridgeforge vendor-copy --plan vendor-plan.json --to <target> [--apply]']})
        options["vendor"] = vendor
    if vanilla_core is None:
        options["notes"].append("strip-plan needs --vanilla-core (it proposes vanilla substitutes for emptied slots)")
    else:
        from .substitution_proposals import propose

        try:  # item 73 C3: a renamed replacement per unresolved id, with its evidence
            options["proposals"] = propose(working, vanilla_core, reference_core=reference_core, provider_roots=provider_roots, index_path=index_path)
        except (OSError, ValueError) as exc:
            options["notes"].append(f"substitution-proposals failed: {exc}")
        try:
            strip = strip_plan(working, vanilla_core)
        except (OSError, StripPlanError) as exc:
            options["notes"].append(f"strip-plan failed: {exc}")
        else:
            options["strip"] = {"edit_count_by_id": strip["edit_count_by_id"],
                                "substitutes": {f"{edit['kind']}:{edit['id']}": edit["substitutes"]["candidates"][:3]
                                                for edit in strip["edits"] if (edit.get("substitutes") or {}).get("candidates")}}
    return options


def import_resolution(findings: list[dict], providers: list, catalogue: dict | None = None) -> dict:
    """Which indexed mod defines each class a `source-import-unresolved` finding names (ROADMAP item 73 B7).

    - exactly one provider defines the class: a `fix_options` entry for the `undeclared-library-dependency` fixer with that
      provider's id, name and version (the version is shown, not written). One entry per provider, covering its imports;
    - several providers: no option, every candidate named (a person picks, as a wrong pick declares the wrong mod);
    - none: the API drift catalogue's entry for the class when `catalogue` (an `api-diff` result) has one, else
      "not provided by any indexed mod", plus any provider that defines a class in the same package (a lead, not a match).
    The finding's evidence is capped at 20 imports; the rest are counted in `unexamined`, never guessed.
    """
    from .substitutes import KINDS, _covers

    imports, unexamined = [], 0
    for finding in findings:
        if finding.get("id") != "source-import-unresolved":
            continue
        for item in finding.get("evidence") or []:
            if str(item).startswith("data.") and " " not in str(item):
                imports.append(str(item))
            elif str(item).startswith("... "):
                unexamined += int(next(iter(re.findall(r"\d+", str(item))), 0))
    entries, by_provider = [], {}
    for name in sorted(set(imports)):
        needed = {kind: set() for kind in KINDS}
        needed["class"].add(name)
        found = [p for p in providers if _covers(p, needed)]
        entry = {"import": name, "providers": [{"mod_id": p.mod_id, "name": p.name, "version": getattr(p, "version", "")} for p in found]}
        if len(found) == 1:
            by_provider.setdefault(found[0].mod_id, {"provider": entry["providers"][0], "covers": []})["covers"].append(name)
        elif not found:
            package = name.rsplit(".", 1)[0]
            entry["same_package_leads"] = sorted(p.mod_id for p in providers if any(c.rsplit(".", 1)[0] == package for c in p.provides["class"]))[:5]
            drift = [row for row in (catalogue or {}).get("removed_classes", []) if row.get("class") == name or row.get("class", "").rsplit(".", 1)[-1] == name.rsplit(".", 1)[-1]]
            entry["note"] = f"API drift catalogue: {drift[0]}" if drift else "not provided by any indexed mod"
        else:
            entry["note"] = "several indexed mods define this class: " + ", ".join(p["mod_id"] for p in entry["providers"]) + "; pick by hand, no automatic option"
        entries.append(entry)
    fix_options = [{"fixer": "undeclared-library-dependency", "options": {"declare_providers": [{"id": row["provider"]["mod_id"], "name": row["provider"]["name"]}]},
                    "provider_version": row["provider"]["version"], "covers": row["covers"],
                    "command": f'bridgeforge fix "<working>" --finding undeclared-library-dependency --declare-provider "{row["provider"]["mod_id"]}={row["provider"]["name"]}" --apply'}
                   for row in by_provider.values()]
    return {"imports": entries, "fix_options": fix_options, "unexamined": unexamined}


def _render_import_resolution(resolution: dict) -> list[str]:
    lines = ["", "## Import resolution (computed from the provider index)", ""]
    for option in resolution["fix_options"]:
        provider = option["options"]["declare_providers"][0]
        lines.append(f"- **Declare `{provider['id']}`** ({provider['name']}, version {option['provider_version'] or 'unknown'}): the only indexed mod defining "
                     f"{', '.join(option['covers'][:6])}. `{option['command']}`")
    for entry in resolution["imports"]:
        if entry.get("note"):
            lines.append(f"- `{entry['import']}`: {entry['note']}" + (f" (same package in: {', '.join(entry['same_package_leads'])})" if entry.get("same_package_leads") else ""))
    if resolution["unexamined"]:
        lines.append(f"- {resolution['unexamined']} more import(s) were beyond the finding's evidence and were not examined.")
    return lines


def _render_options(options: dict) -> list[str]:
    lines = ["", "## Options (computed by BridgeForge)", ""]
    subs = options.get("substitutes")
    if subs:
        lines.append(f"- **Recommended strategy: {subs['strategy']}.** {subs['reason']}")
        for item in subs["providers"]:
            lines.append(f"  - provider {item['name']} ({item['game_version'] or 'no version'}"
                         + (", current" if item["targets_0.98a"] else f", licence {item['licence'] or 'n/a'}") + f"): {', '.join(item['covers'][:8])}")
        lines += [f"  - {note}" for note in subs["licence_notes"]]
    for plan in options.get("vendor", []):
        lines.append(f"- **Vendor from {plan['provider']}** ({plan['licence']}): {plan['files']} file(s), {plan['csv_rows']} CSV row(s)"
                     + (f", {plan['compiled_only']} compiled-only class(es)" if plan["compiled_only"] else "")
                     + (f"; resolve {len(plan['suspects'])} SUSPECT and {len(plan['missing'])} MISSING first" if plan["suspects"] or plan["missing"] else ""))
        lines += [f"  - `{command}`" for command in plan["commands"]]
    if options.get("proposals") and (options["proposals"]["proposals"] or options["proposals"]["unproposed"]):
        from .substitution_proposals import render_lines

        lines += render_lines(options["proposals"])
    strip = options.get("strip")
    if strip:
        lines.append("- **Strip instead:** " + ", ".join(f"{ident} ({count} edit(s))" for ident, count in sorted(strip["edit_count_by_id"].items())))
        for ident, subs_for in sorted(strip["substitutes"].items()):
            lines.append(f"  - {ident}: vanilla fits {', '.join(map(str, subs_for))}")
    lines += [f"- note: {note}" for note in options.get("notes", [])]
    return lines


def _excerpt(path: Path, evidence: list[str]) -> str:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    wanted = sorted({int(n) for text in evidence for n in _LINE_REFS.findall(text) if 0 < int(n) <= len(lines)})
    if not wanted and len(lines) <= EXCERPT_MAX_LINES:
        shown = range(1, len(lines) + 1)
    else:
        keep = {n for line in (wanted or [1]) for n in range(max(1, line - EXCERPT_CONTEXT), min(len(lines), line + EXCERPT_CONTEXT) + 1)}
        shown = sorted(keep)[:EXCERPT_MAX_LINES]
    out, previous = [], 0
    for number in shown:
        if previous and number != previous + 1:
            out.append("     ...")
        out.append(f"{number:5d}  {lines[number - 1]}")
        previous = number
    return "\n".join(out)



def _informational(finding: dict) -> bool:
    """A SAFE finding no fixer handles is a note, not work: nothing to fix, approve or decide. Fantastic Furniture's
    null-guarded getEntityById("gilead") lookups (SAFE) still became an agent packet, and an agent failed twice on
    it (pilot 4, 2026-09-29)."""
    from .fixers import SUPPORTED_FINDINGS

    # A lookup the code already null-checks is a note even though its id now has a fixer (the lookup guard,
    # 2026-09-30): the fixer only touches unguarded ones.
    handled = bool({"null-guarded", "nothing-reads-lists", "created-in-same-file"} & set(finding.get("evidence") or []))
    return finding.get("classification") == "SAFE" and (finding.get("id") not in SUPPORTED_FINDINGS or handled)


def build_packets(workspace: Path, findings: list[dict], pending_fixes: list[dict], *, vanilla_core: Path | None, now=None,
                  options_for=None, imports_for=None) -> list[dict]:
    working = workspace / "working"
    baseline = sorted({"|".join(finding_key(f)) for f in findings})
    packets = []
    fixer_state = {item["finding"]: item for item in pending_fixes}
    groups: dict[tuple[str, str], list[dict]] = {}
    # One packet per class: a finding on a jar class whose source the mod also ships (and the same finding is raised on that
    # source) is fixed in the source and carried into the jar by src-to-jar; `jar-source-not-rebuilt` keeps the mod from
    # UNATTENDED_DONE until it is. Bultach Coalition had 6 hull mods packeted twice, jar and src (ROADMAP-3 item 92.3).
    source_classes = {(f["id"], f["file"].replace("\\", "/")[:-5]) for f in findings
                      if (f.get("file") or "").endswith(".java") and "!" not in f["file"]}

    def covered_by_source(finding: dict) -> bool:
        jar, _, member = (finding.get("file") or "").partition("!")
        if not member.endswith(".class") or not jar.endswith(".jar"):
            return False
        stem = member[:-6].split("$", 1)[0]
        return any(fid == finding["id"] and (src == stem or src.endswith("/" + stem)) for fid, src in source_classes)

    findings = [f for f in findings if not covered_by_source(f)]
    for finding in findings:
        tier = tier_for(finding["id"])
        if tier not in ACTIONABLE or _informational(finding):
            continue
        # An automatic fixer that refused (a lookup the guard fixer cannot edit, 2026-10-01) leaves code work, not a
        # decision: it goes to an agent per file like any code finding.
        refused_auto = tier == "auto" and (fixer_state.get(finding["id"]) or {}).get("state") == "FIXER_REFUSED"
        per_file = (tier in AGENT_TIERS or refused_auto) and finding.get("file")
        groups.setdefault((finding["id"], (finding.get("file") or "") if per_file else ""), []).append(finding)
    for (finding_id, file), group in sorted(groups.items()):
        tier = tier_for(finding_id)
        fix = fixer_state.get(finding_id)
        files = sorted({f["file"] for f in group if f.get("file")})
        refused_auto = tier == "auto" and fix is not None and fix["state"] == "FIXER_REFUSED"
        kind = "agent" if (tier in AGENT_TIERS or refused_auto) and files else "owner"
        if fix is not None and fix["state"] != "FIXER_REFUSED":
            kind = "owner"  # the fix exists; it needs a yes, not a new fix
        if finding_id in RECREATION_FINDINGS:
            kind = "recreation"
        packet = {
            "schema_version": SCHEMA_VERSION, "id": packet_id(finding_id, file), "created": _now(now),
            "workspace": str(workspace), "finding": finding_id, "tier": tier, "kind": kind, "file": file or None,
            "findings": group, "allowed_files": files if kind == "agent" else [],
            "file_sha256": {name: _sha256(working / name) for name in files},
            "baseline_keys": baseline, "vanilla_core": str(vanilla_core) if vanilla_core else None,
            "hint": HINTS.get(finding_id), "fixer": fix,
            "verify": f'bridgeforge escalation verify "{workspace}" {packet_id(finding_id, file)}',
            "excerpts": {name: _excerpt(working / name, [e for f in group for e in f.get("evidence") or []]) for name in files} if kind == "agent" else {},
            "options": options_for() if options_for is not None and finding_id in CONTENT_FINDINGS else None,
        }
        if imports_for is not None and finding_id == "source-import-unresolved":
            packet["import_resolution"] = imports_for(group)
        packets.append(packet)
    return _merge_same_file(packets, working)


def attach_precedent(packets: list[dict], workspace: Path) -> None:
    """Give each decision packet the newest earlier answers to its finding id (ROADMAP item 73 C2): rulings in the queue's
    ESCALATION_RULINGS.jsonl and baseline reasons of the queue's other mods. The queue is the workspace's parent folder."""
    from bridgeforge.escalation.escalation_precedent import packet_precedent

    queue = workspace.parent
    for packet in packets:
        if packet["tier"] != "decision":
            continue
        try:
            earlier = packet_precedent(queue, packet["finding"], exclude=workspace.name)
        except OSError:
            continue  # an unreadable queue folder only means no precedent is shown
        if earlier:
            packet["precedent"] = earlier


def _render_precedent(entries: list[dict]) -> list[str]:
    lines = ["", "## Answered before", "",
             "Earlier answers to this finding id in this queue (newest first). `bridgeforge escalation sheet` pre-fills a standing answer when three agree.", ""]
    for entry in entries:
        mods = ", ".join(entry.get("mods") or []) or "(standing, no mod baseline)"
        if entry.get("revoked"):
            standing = "revoked"
        elif entry.get("predicate_problem"):
            standing = f"precedent only: {entry['predicate_problem']}"
        elif entry.get("predicate_hash"):
            predicate = entry["predicate"]
            standing = (f"predicate {entry['predicate_hash'][:8]}: check revision {predicate['check_revision']}, intent \"{entry.get('intent')}\", "
                        f"{len(predicate['constraints'])} constraint(s)")
        else:
            standing = ""
        lines.append(f"- {entry.get('date') or 'undated'}: **{entry['answer']}** for {mods}" + (f" - {entry['reason']}" if entry.get("reason") else "")
                     + (f" [{standing}]" if standing else ""))
    return lines


def _merge_same_file(packets: list[dict], working: Path) -> list[dict]:
    """One agent packet per file, whatever its findings. Pegasus Belt Council (2026-09-30): an entity packet and a
    system packet on each generator file each got an agent, and each agent's edit was verified against a file the
    other had also changed, so the two had to be merged by hand. The first finding id names the packet; `merged`
    lists every id it covers, and verify requires all of them gone."""
    by_file: dict[str, list[dict]] = {}
    for packet in packets:
        if packet["kind"] == "agent" and packet["file"] and len(packet["allowed_files"]) == 1:
            by_file.setdefault(packet["file"], []).append(packet)
    drop = set()
    for group in by_file.values():
        if len(group) < 2:
            continue
        head = group[0]
        head["merged"] = [p["finding"] for p in group]
        head["findings"] = [f for p in group for f in p["findings"]]
        head["hint"] = "\n\n".join(f"`{p['finding']}`: {p['hint']}" for p in group if p.get("hint")) or None
        head["excerpts"] = {name: _excerpt(working / name, [e for f in head["findings"] for e in f.get("evidence") or []]) for name in head["allowed_files"]}
        drop.update(id(p) for p in group[1:])
    return [p for p in packets if id(p) not in drop]


def render_packet(packet: dict) -> str:
    """The packet as a self-contained prompt (agent) or question (owner)."""
    head = packet["findings"][0]
    lines = [f"# Escalation {packet['id']}", "",
             f"- Finding: `{packet['finding']}` ({head['classification']}, {head['severity']}, confidence {head['confidence']}), tier `{packet['tier']}`",
             f"- For: {'an AI agent, verified by BridgeForge' if packet['kind'] == 'agent' else 'the owner'}",
             f"- Mod working copy: `{packet['workspace']}/working`", "", "## What the scanner found", "", head["explanation"], ""]
    for other in dict.fromkeys(f["id"] for f in packet["findings"][1:] if f["id"] != head["id"]):
        first = next(f for f in packet["findings"] if f["id"] == other)
        lines += [f"Also in this file, `{other}` ({first['classification']}): {first['explanation']}", ""]
    for finding in packet["findings"]:
        if finding.get("file"):
            lines.append(f"- `{finding['file']}`")
        lines += [f"  - {item}" for item in (finding.get("evidence") or [])[:30]]
    if packet.get("hint"):
        lines += ["", "## Where to look", "", packet["hint"]]
    fix = packet.get("fixer")
    if fix and fix.get("diff"):
        state = {"AWAITING_APPROVAL": "A fixer can do this, but its findings are not all SAFE, so it needs your approval.",
                 "READY_NOT_APPLIED": "A permitted fixer is ready; rerun with --apply."}[fix["state"]]
        lines += ["", "## Proposed fix", "", state,
                  f"Approve once: `bridgeforge revive <ws> --apply --approve {packet['finding']}`, or for every mod, add it to `{POLICY_NAME}` in the queue folder.",
                  "", "```diff", fix["diff"].rstrip(), "```"]
    elif fix and fix["state"] == "FIXER_REFUSED":
        lines += ["", "## Fixer refused", "", fix["reason"]]
    if packet.get("options"):
        lines += _render_options(packet["options"])
    if packet.get("precedent"):
        lines += _render_precedent(packet["precedent"])
    if packet.get("import_resolution"):
        lines += _render_import_resolution(packet["import_resolution"])
    if packet["kind"] == "agent":
        lines += ["", "## Files you may change", ""] + [f"- `{name}`" for name in packet["allowed_files"]]
        for name, excerpt in packet["excerpts"].items():
            if excerpt:
                lines += ["", f"## `{name}` (numbered excerpt)", "", "```java" if name.endswith(".java") else "```", excerpt, "```"]
        lines += ["", "## Rules", ""] + [f"{n}. {rule}" for n, rule in enumerate(RULES, 1)]
        lines += ["", "## Done means", "", f"`{packet['verify']}` passes: no " + ", ".join(f"`{i}`" for i in packet.get("merged") or [packet["finding"]]) + " finding remains"
                  + (f" on `{packet['file']}`" if packet["file"] else "") + ", and no new finding of tier decision/inspect/code appears."]
    elif packet["kind"] == "recreation":
        lines += ["", "## Decision needed", "",
                  "A port dropped features the older version had. Either accept them as authored (`bridgeforge escalation accept <workspace> port-dropped-feature --reason ...`) "
                  "or ask for a re-creation plan: `reports/RECREATION_PLAN.md` is a skeleton with the sections of docs/TEMPLAR_CRUSADE_PLAN.md. "
                  "Nothing is restored automatically."]
    else:
        lines += ["", "## Decision needed", "",
                  "Record the answer so it applies next time: a fixer approval in the queue's AUTOMATION_POLICY.json, a dependency or content choice in the mod's REVIVAL_PLAN.md, then rerun `bridgeforge revive`."]
    return "\n".join(lines) + "\n"


def _write_packets(workspace: Path, packets: list[dict]) -> Path:
    folder = workspace / "reports" / "escalations"
    folder.mkdir(parents=True, exist_ok=True)
    for old in list(folder.glob("*.json")) + list(folder.glob("*.md")):
        old.unlink()  # packets are regenerated each run; the ledger (jsonl) is history and stays
    for packet in packets:
        (folder / f"{packet['id']}.json").write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (folder / f"{packet['id']}.md").write_text(render_packet(packet), encoding="utf-8")
        if packet["kind"] == "recreation":
            from .recreation_plan import write_skeleton

            write_skeleton(workspace, packet)
    return folder


def append_ledger(workspace: Path, entry: dict, now=None) -> None:
    ledger = workspace / "reports" / "escalations" / "ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": _now(now), **entry}, ensure_ascii=False) + "\n")


def revive(workspace: Path, *, target: str | None = None, vanilla_core: Path | None = None, policy_path: Path | None = None,
           approve: list[str] | None = None, apply: bool = False, max_rounds: int = 5, write: bool = True,
           draft_report: bool = False, providers: list[Path] | None = None, provider_index: Path | None = None, now=None,
           reference_core: Path | None = None, api_catalogue: dict | None = None, libs: list[Path] | None = None) -> dict:
    workspace = Path(workspace).expanduser().resolve()
    if not target:  # the core's own version, so reviving against 0.98.5a writes 0.98.5a (ROADMAP-3 item 89)
        from .game_version import core_game_version

        target = core_game_version(vanilla_core) or DEFAULT_TARGET
    working = workspace / "working"
    if not (working / "mod_info.json").is_file():
        raise ReviveError(f"{workspace} has no working/mod_info.json; revive works on a workspace copy, never the input mod.")
    if working.is_symlink():
        raise ReviveError(f"{working} is a link; revive edits only a physical working copy.")
    policy_path = policy_path if policy_path is not None else workspace.parent / POLICY_NAME
    policy = load_policy(policy_path)
    approved = set(approve or []) | set(policy["approved_fixers"])
    if reference_core is None and vanilla_core is not None:
        reference_core = _resolve_reference_core(workspace, Path(vanilla_core))
    rounds, applied_all = [], []
    last: dict = {}  # the newest scan of working/, registered as revive's scan (96.5 P3)
    findings = _scan(working, vanilla_core, target, reference_core, keep=last)
    first = [dict(f) for f in findings]
    pending: list[dict] = []
    for number in range(1, max_rounds + 1):
        applied, pending = _try_fixers(working, findings, target=target, vanilla_core=vanilla_core, approved=approved, apply=apply,
                                       named=set(approve or []), reference_core=reference_core)
        rounds.append({"round": number, "applied": applied, "findings": len(findings)})
        applied_all += applied
        if not applied:
            break
        findings = _scan(working, vanilla_core, target, reference_core, keep=last)
    # Rebuild jar classes whose src/ BridgeForge edited, when approved (ROADMAP-3 item 92.25): proven against the reference
    # core first, so a jar built from other source is refused, never overwritten.
    if apply and vanilla_core is not None and "jar-source-not-rebuilt" in approved and any(f["id"] == "jar-source-not-rebuilt" for f in findings):
        from bridgeforge.bytecode.jar_batch import _info
        from bridgeforge.bytecode.src_to_jar import SrcToJarError, src_to_jar

        built = []
        for jar_rel in [j for j in _info(working).get("jars") or [] if isinstance(j, str) and (working / j).is_file()]:
            try:
                run = src_to_jar(workspace, jar_rel, vanilla_core=Path(vanilla_core), reference_core=reference_core,
                                 extra_classpath=libs, apply=True)
            except (SrcToJarError, OSError) as exc:
                pending.append({"finding": "jar-source-not-rebuilt", "state": "FIXER_REFUSED", "reason": f"{jar_rel}: {exc}"})
                continue
            if run.get("installed"):
                built.append(jar_rel)
            elif run["status"] != "NOTHING_TO_BUILD":
                reasons = run.get("refusals") or [str(e) for e in (run.get("compile") or {}).get("errors", [])[:3]]
                pending.append({"finding": "jar-source-not-rebuilt", "state": "FIXER_REFUSED", "reason": f"{jar_rel}: " + "; ".join(reasons)})
        if built:
            entry = {"finding": "jar-source-not-rebuilt", "files": built, "why": "approved (src-to-jar)"}
            applied_all.append(entry)
            rounds.append({"round": len(rounds) + 1, "applied": [entry], "findings": len(findings)})
            findings = _scan(working, vanilla_core, target, reference_core, keep=last)
    # Relink, when approved in the policy: recompile classes whose game calls RC8 changed only by return type, from
    # unedited source, patched only when nothing else changes (jar_batch; 19 queued mods by hand, 2026-09-30).
    if apply and vanilla_core is not None and "jar-linkage-unresolved" in approved and any(f["id"] == "jar-linkage-unresolved" for f in findings):
        from bridgeforge.bytecode.jar_batch import relink_workspace

        relinked = relink_workspace(workspace, vanilla_core, apply=True)
        if relinked["state"] in ("RELINKED", "PARTIAL") and any(j.get("state") == "RELINKED" for j in relinked["jars"]):
            entry = {"finding": "jar-linkage-unresolved", "files": [j["jar"] for j in relinked["jars"] if j.get("state") == "RELINKED"],
                     "why": "approved (relink)"}
            applied_all.append(entry)
            rounds.append({"round": len(rounds) + 1, "applied": [entry], "findings": len(findings)})
            findings = _scan(working, vanilla_core, target, reference_core, keep=last)
    # Interface ports, when approved: known RC8 contract changes on jar classes (jar_batch.port_interfaces).
    if apply and vanilla_core is not None and "jar-interface-method-missing" in approved and any(f["id"] == "jar-interface-method-missing" for f in findings):
        from bridgeforge.bytecode.jar_batch import port_interfaces

        ported = port_interfaces(workspace, vanilla_core, apply=True)
        done = [j["jar"] for j in ported["jars"] if j.get("state") == "PORTED"]
        if done:
            entry = {"finding": "jar-interface-method-missing", "files": done, "why": "approved (port-interfaces)"}
            applied_all.append(entry)
            rounds.append({"round": len(rounds) + 1, "applied": [entry], "findings": len(findings)})
            findings = _scan(working, vanilla_core, target, reference_core, keep=last)
    remaining_tiers = [tier_for(f["id"]) for f in findings if not _informational(f)]
    roots = providers if providers else [workspace.parent, workspace.parent / "_rig" / "mods"]
    cache: dict = {}

    def options_for() -> dict:  # once per run, and only if a missing-content packet needs it
        if "value" not in cache:
            cache["value"] = content_options(working, vanilla_core=vanilla_core, provider_roots=roots, index_path=provider_index, reference_core=reference_core)
        return cache["value"]

    def imports_for(group: list[dict]) -> dict:  # the provider index is read only when a source-import-unresolved packet exists
        from .substitutes import merged_providers

        if "providers" not in cache:
            cache["providers"] = merged_providers(roots, provider_index, exclude=working)
        return import_resolution(group, cache["providers"], api_catalogue)

    packets = build_packets(workspace, findings, pending, vanilla_core=vanilla_core, now=now, options_for=options_for, imports_for=imports_for)
    attach_precedent(packets, workspace)
    hardest = bucket(remaining_tiers)
    if hardest in ("none",):
        status = "UNATTENDED_DONE"
    elif hardest == "auto":
        status = "FIXES_PENDING"  # only fixable findings left: approve them, or rerun with --apply
    else:
        status = "ESCALATED"
    result = {
        "schema_version": SCHEMA_VERSION, "mode": "REVIVE", "workspace": str(workspace), "apply": apply, "target": target,
        "compile_checked": vanilla_core is not None, "reference_core": str(reference_core) if reference_core else None, "policy": str(policy_path), "approved": sorted(approved), "named_approvals": sorted(approve or []),
        "status": status, "hardest_tier": hardest, "rounds": rounds, "applied": applied_all,
        "findings_before": len(first), "findings_after": len(findings),
        "reference_comparison": _reference_comparison(working, vanilla_core, reference_core),
        "packets": [{"id": p["id"], "kind": p["kind"], "tier": p["tier"], "finding": p["finding"], "merged": p.get("merged"), "file": p["file"],
                     "fixer_files": len((p.get("fixer") or {}).get("files") or []) if (p.get("fixer") or {}).get("diff") else 0} for p in packets],
        "next": "Live test (the probe) after UNATTENDED_DONE; `bridgeforge escalation run` for agent packets; owner packets need a decision.",
    }
    if draft_report:
        result["report_draft"] = _draft_report(working, vanilla_core, status, write=write and apply, reference_core=reference_core,
                                               providers=providers)
    if write:
        from .report import write_artifacts

        _write_packets(workspace, packets)
        for item in applied_all:
            append_ledger(workspace, {"packet": None, "finding": item["finding"], "files": item["files"], "runner": "fixer", "outcome": "APPLIED"}, now)
        stamp = time.strftime("%Y-%m-%d-%H%M%S", time.gmtime(now if now is not None else time.time()))
        if apply and applied_all:
            # The last scan above already covers the finished tree: nothing in working/ changes after it (packets and the
            # ledger live in the workspace's reports/, and the fingerprint skips working/reports/). Register that scan, with
            # the providers it used, instead of a second scan without them, which made the registered report differ from the
            # one revive's status came from (ROADMAP-3 96.5 P3).
            write_artifacts(last["result"], workspace / "reports" / f"scan-{stamp}-revive",
                            registry={"vanilla_core": vanilla_core, "compile_check": vanilla_core is not None,
                                      "provider_roots": last["provider_roots"]})
        run_dir = workspace / "reports" / "revive"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "REVIVE.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (run_dir / "REVIVE.md").write_text(render(result), encoding="utf-8")
    return result


def _draft_report(working: Path, vanilla_core: Path | None, status: str, *, write: bool, reference_core: Path | None = None,
                  providers: list[Path] | None = None) -> dict:
    """`revival-report-draft` for a mod revive finished with nothing left to do (P15 item 8).

    Only after UNATTENDED_DONE: any other status still has work in it. The drafter re-checks for
    itself (MANUAL findings, a compile PASS against --vanilla-core) and says BLOCKED rather than
    fabricate a pass. It writes working/reports/REVIVAL_REPORT.md and REVIVAL_PLAN.md only with
    --apply, and never over an existing report, unless `bump-version` extended it: then the old pair is kept as
    `REVIVAL_*.<old version>.md` and redrafted (ROADMAP-3 98.23 e). Libraries resolve where revive's scan found them, plus
    the folders named with `--providers` (ROADMAP-3 item 93.36).
    """
    from .revival_report_draft import draft_revival_report, write_revival_report_draft

    if status != "UNATTENDED_DONE":
        return {"status": "NOT_DRAFTED", "reason": f"revive ended {status}; a report is drafted only when nothing is left to do"}
    providers = _provider_roots(working, reference_core, providers)
    draft = (write_revival_report_draft(working, vanilla_core, providers) if write
             else draft_revival_report(working, vanilla_core, providers))
    return {key: value for key, value in draft.items() if key not in ("report_text", "plan_text")}


def next_action(packet: dict, workspace: Path) -> str:
    """The one command (or decision) that clears a packet (ROADMAP-3 item 92.11)."""
    ws = f'"{workspace}"'
    finding = packet["finding"]
    if finding == "description-missing":
        return f"`bridgeforge descriptions draft {ws}`, review the sheet, then `bridgeforge descriptions apply {ws} <sheet>`"
    if finding == "player-text-non-english":
        return f"`bridgeforge translate-batch {ws}/working --in-place`, then review"
    if finding == "jar-source-not-rebuilt":
        return f"`bridgeforge src-to-jar {ws} --jar <jar> --vanilla-core <core>` (or approve `jar-source-not-rebuilt` in revive)"
    if packet["kind"] == "agent":
        return f"`bridgeforge escalation run {ws} {packet['id']}` (or `--all`)"
    if packet["tier"] == "auto":
        return f"approve the fixer: `bridgeforge revive {ws} --apply --approve {finding}`"
    return (f"decide; if it stands as authored, `bridgeforge escalation accept {ws} {finding} --reason \"<evidence>\"`")


def render(result: dict) -> str:
    lines = [f"# Revive: {Path(result['workspace']).name}", "", f"Status: **{result['status']}** (hardest remaining tier: {result['hardest_tier']})",
             f"Findings: {result['findings_before']} -> {result['findings_after']}; compile check: {'yes' if result['compile_checked'] else 'no (pass --vanilla-core)'}; "
             f"{'applied' if result['apply'] else 'dry run'}", ""]
    for item in result["applied"]:
        lines.append(f"- fixed `{item['finding']}` ({item['why']}): {', '.join(item['files'])}")
    agent = [p for p in result["packets"] if p["kind"] == "agent"]
    owner = [p for p in result["packets"] if p["kind"] in ("owner", "recreation")]
    if agent:
        lines += ["", f"## For an AI agent ({len(agent)})", ""] + [f"- {p['id']} ({p['tier']}): `{p['file']}`" for p in agent]
    if owner:
        # A ready fixer's diff is in the packet; say so here (ROADMAP-3 item 92.6: the Rammer trim was only seen by diffing afterwards).
        lines += ["", f"## For the owner ({len(owner)})", ""] + [
            f"- {p['id']} ({p['tier']})" + (f": fixer ready, {p['fixer_files']} file(s) would change; diff in reports/escalations/{p['id']}.md"
                                            if p.get("fixer_files") else "") for p in owner]
    if result["packets"] and result["status"] != "UNATTENDED_DONE":
        # Say what stands between the mod and UNATTENDED_DONE (the gameVersion bump and the live probe wait for it), with the
        # action that clears each. Scrapyard Armories' only blocker was one cosmetic description and nothing said so
        # (ROADMAP-3 item 92.11, 2026-11-16).
        ws = Path(result["workspace"])
        lines += ["", f"## Blocking UNATTENDED_DONE ({len(result['packets'])})", ""]
        lines += [f"- {p['finding']}: {next_action(p, ws)}" for p in result["packets"]]
    comparison = (result.get("reference_comparison") or {}).get("variant-op-over-budget")
    if comparison and comparison["target"]:
        lines += ["", f"Over-budget variants: {comparison['target']} on the target, {comparison['reference']} on the reference core; "
                      f"{len(comparison['regressions'])} pushed over by the target (only these may be trimmed)."]
    draft = result.get("report_draft")
    if draft:
        lines += ["", f"Report draft: {draft['status']}"]
        lines += [f"- {item}" for item in draft.get("blocking", [])]
        lines += [f"- {draft[key]}" for key in ("reason", "report_path", "plan_path") if draft.get(key)]
    lines += ["", result["next"]]
    return "\n".join(lines) + "\n"

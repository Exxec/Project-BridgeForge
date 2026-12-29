"""Governed recipe trials and the promotion gate (S2.3, docs/S2_RECIPE_GOVERNANCE.md).

A recipe is a fixer plus the conditions under which it may run. This module runs each recipe a case's findings ask for on a
private copy of that case, and records what actually happened: applied and verified, partly applied, refused, abstained or
failed. Training cases supply the positives. Holdout cases can only confirm or block, so they never select a recipe.

Read-only for its inputs: no input mod, automation policy or ruling is written. READY_FOR_OWNER_REVIEW is a report, not an
approval; an approval is still recorded by a person through `escalation rule`.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable

from bridgeforge.automation import TIERS_PATH, tier_for
from bridgeforge.standing_acceptance import blocks_when_new
from bridgeforge.compile_check import discover_loose_scripts
from bridgeforge.escalation.escalation_precedent import STANDING_THRESHOLD, invalid_ids, load_log, person_only, withdrawn_approvals
from bridgeforge.escalation.new_damage import added_damage, in_words
from bridgeforge.fixers import SUPPORTED_FINDINGS, FixerError, apply_fix, compute_fix
from bridgeforge.progress import Checkpoint, report as report_progress
from bridgeforge.revive import DEFAULT_TARGET, _fix_options, load_policy
from bridgeforge.safeio import atomic_write_json
from bridgeforge.scan.scan_classfile import mod_jar_class_names
from bridgeforge.scan.scan_json import _load_lenient_json_file
from bridgeforge.targets import core_identity

SCHEMA = "bridgeforge.recipe-trial"
SCHEMA_VERSION = 1
SPLITS = ("training", "holdout")
VERIFIED, PARTIAL, REFUSED, ABSTAINED, FAILED = "VERIFIED", "PARTIAL", "REFUSED", "ABSTAINED", "FAILED"
# A rescan found nothing wrong, but no compiler looked at the Java the recipe changed: no positive, and no failure either (106.3, D5).
NOT_COMPILED = "NOT_COMPILED"
_COMPILE_NOT_RUN = ("loose-script-compile-unavailable", "loose-script-janino-not-run")
# "columns:44" where it said 43: a repaired ship_data.csv has a column more, and there is one such finding for each file (AI-War, 2026-12-29).
_NAMES_A_SIZE = frozenset({"csv-missing-design-type-column"})
# The same bar a standing ruling needs: three independent mods, not one convenient example.
MIN_TRAINING_POSITIVES = STANDING_THRESHOLD
ENGINE_PATHS = ("fixers", "scan", "bytecode", "compile_check.py", "escalation/new_damage.py", "recipe_trial.py", "revive.py", "automation_tiers.json",
                "standing_acceptance.py", "standing_acceptances.json")

Scan = Callable[[Path, Path | None, bool], list[dict]]


class RecipeTrialError(ValueError):
    """The cohort cannot be trialled as given."""


def read_cohort(path: Path) -> list[dict]:
    """Validated cases of a schema-1 cohort: `{"schema_version": 1, "cases": [{"name", "path", "split"}]}`."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecipeTrialError(f"cannot read cohort {path}: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "cases"} or data["schema_version"] != 1 or not isinstance(data["cases"], list) or not data["cases"]:
        raise RecipeTrialError("expected a schema-1 cohort with a nonempty cases list")
    cases, names = [], set()
    seen: dict[tuple[str, str], str] = {}
    for case in data["cases"]:
        if not isinstance(case, dict) or set(case) != {"name", "path", "split"} or not all(isinstance(case[k], str) and case[k] for k in case):
            raise RecipeTrialError(f"a case needs exactly name, path and split: {case!r}")
        if case["split"] not in SPLITS:
            raise RecipeTrialError(f"{case['name']}: split must be one of {', '.join(SPLITS)}")
        if case["name"] in names:
            raise RecipeTrialError(f"duplicate case name {case['name']}")
        names.add(case["name"])
        root = Path(case["path"])
        if not (root / "mod_info.json").is_file():
            raise RecipeTrialError(f"{case['name']}: {root} has no mod_info.json")
        # The gate asks for independent mods: one folder, or one mod in two copies, is one example (106.3, D5).
        info = _load_lenient_json_file(root / "mod_info.json")
        mod_id = str(info.get("id") or "").strip().casefold() if isinstance(info, dict) else ""
        if not mod_id:
            raise RecipeTrialError(f"{case['name']}: {root / 'mod_info.json'} gives no readable mod id, so nothing shows that it is another mod")
        for key in (("folder", os.path.normcase(root.resolve())), ("mod id", mod_id)):
            if key in seen:
                raise RecipeTrialError(f"{case['name']} and {seen[key]} are the same mod ({key[0]} {key[1]}); each case must be another mod")
            seen[key] = case["name"]
        cases.append({**case, "path": str(root.resolve())})
    return sorted(cases, key=lambda c: c["name"])


def tree_digest(root: Path) -> str:
    """Content identity of a physical mod tree. A link is a refusal: a copy of it would not be a private copy."""
    digest = hashlib.sha256()
    for folder, subdirs, files in os.walk(root):
        subdirs.sort()
        for name in [*subdirs, *files]:
            if Path(folder, name).is_symlink() or Path(folder, name).is_junction():
                raise RecipeTrialError(f"{Path(folder, name)} is a link; a recipe trial needs a physical tree")
        for name in sorted(files):
            path = Path(folder, name)
            digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def engine_digest() -> str:
    """What the trial's meaning depends on: fixers, scanner, this gate and the tier table. A change restarts a checkpoint."""
    package = TIERS_PATH.parent
    digest = hashlib.sha256()
    for name in ENGINE_PATHS:
        target = package / name
        for path in sorted(target.rglob("*.py")) if target.is_dir() else [target]:
            digest.update(path.relative_to(package).as_posix().encode("utf-8") + b"\0" + path.read_bytes())
    return digest.hexdigest()


def scan_findings(working: Path, core: Path | None, compile_check: bool) -> list[dict]:
    from bridgeforge.scan.scanner import scan_mod

    return [asdict(f) for f in scan_mod(working, vanilla_core=core, compile_check=compile_check).findings]


def _introduced(before: list[dict], after: list[dict], finding_id: str) -> list[str]:
    """In words, what is worse after the recipe, item by item as the escalation gate counts it: a second removed call in a file that had
    one was not seen by id and file (106.3, D5). The recipe's own finding with changed evidence is judged by the caller. A finding accepted
    as authored counts too (`blocks_when_new`), but not when only the size of the author's file is told anew."""
    found = []
    for entry in added_damage(before, after):
        if tier_for(entry["id"]) == "none" and not blocks_when_new(entry["id"]):
            continue
        if entry["new"]:
            found.append(f"{entry['id']} in {entry['file'] or 'the mod'}")
        elif entry["id"] != finding_id and entry["id"] not in _NAMES_A_SIZE:
            found.append(in_words(entry))
    return found


def _not_compiled(working: Path, java: list[str], core: Path | None, after: list[dict]) -> str | None:
    """Why the changed Java was not compiled, or None when a compiler looked at all of it. A deleted file needs no compiler."""
    present = [name for name in java if (working / name).is_file()]
    if not present:
        return None
    if core is None:
        return "no core was given"
    unavailable = [f for f in after if f["id"] in _COMPILE_NOT_RUN]
    if unavailable:
        return str(unavailable[0].get("explanation") or unavailable[0]["id"])
    loose = {path.relative_to(working).as_posix() for path in discover_loose_scripts(working)}
    outside = [name for name in present if name not in loose]
    if outside:
        return f"{outside[0]} is not a loose script, so the compile check does not cover it"
    # The game takes such a class from the jar, so the compile check leaves out what is wrong with the loose copy.
    from_jar = mod_jar_class_names(working)
    by_dependency = {f.get("file") for f in after if f["id"] == "loose-script-shadowed-by-dependency-jar"}
    shadowed = [name for name in present if name in by_dependency or ".".join(Path(name).with_suffix("").parts) in from_jar]
    return f"the game loads the class of {shadowed[0]} from a jar, so the compile check leaves its errors out" if shadowed else None


def _evidence(findings: list[dict]) -> list[tuple[str, list[str]]]:
    return sorted((str(f.get("file") or ""), sorted(str(e) for e in f.get("evidence") or [])) for f in findings)


def _private_copy(source: Path, base: Path, name: str) -> Path:
    """`<base>/<name>/working`: the folder above it stands in for the workspace, so a fixer's move out of working/ stays owned."""
    working = base / name / "working"
    shutil.copytree(source, working)
    original = Path(source).parent / "original"
    if Path(source).name == "working" and original.is_dir():  # the author's build, which some rules ask for (100.22)
        for info in [*sorted(original.glob("*/mod_info.json")), *sorted(original.glob("*/*/mod_info.json"))]:
            target = base / name / "original" / info.relative_to(original)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(info, target)
    return working


def _scrub(text: str, base: Path) -> str:
    return text.replace(str(base), "<copy>")


def try_recipe(source: Path, finding_id: str, group: list[dict], before_all: list[dict], base: Path, slot: str, *, core: Path | None,
               scan: Scan, target: str = DEFAULT_TARGET) -> dict:
    """One recipe on one fresh private copy. Never touches `source`."""
    row: dict = {"finding": finding_id, "outcome": FAILED, "reasons": [], "changed_files": [], "compile_checked": False,
                 "classifications": sorted({str(f.get("classification")) for f in group})}
    tier = tier_for(finding_id)
    if tier != "auto":
        return {**row, "outcome": ABSTAINED, "reasons": [f"tier '{tier}' is not an unattended recipe"]}
    if any(person_only(f) for f in group):
        return {**row, "outcome": ABSTAINED, "reasons": ["MANUAL/UNKNOWN, gameplay, balance and save decisions are person-only"]}
    working = _private_copy(source, base, slot)
    owned = working.parent.resolve()
    option_sets = _fix_options(finding_id, working, target, core, group)
    changed: set[str] = set()
    refusals: list[str] = []
    applied = 0
    try:
        for options in option_sets:
            try:
                plan = compute_fix(working, finding_id, options)
            except FixerError as exc:
                refusals.append(_scrub(str(exc), base))
                continue
            refusals += [_scrub(str(r), base) for r in options.get("partial_refusals") or []]
            outside = [c.path for c in plan.changes if not Path(c.path).resolve().is_relative_to(owned)]
            if outside:
                return {**row, "reasons": [f"plan writes outside the workspace: {_scrub(str(outside[0]), base)}"]}
            changed |= {Path(os.path.relpath(Path(c.path).resolve(), working.resolve())).as_posix() for c in plan.changes}
            for entry in apply_fix(plan):
                if entry.get("backup"):
                    Path(str(entry["backup"])).unlink()
            applied += 1
        row["changed_files"] = sorted(changed)
        if not applied:
            return {**row, "outcome": REFUSED, "reasons": sorted(set(refusals)) or ["no change was computed"]}
    except Exception as exc:  # a crashing recipe is the trial's result; the next recipe still gets its turn
        return {**row, "reasons": [_scrub(f"{type(exc).__name__}: {exc}", base)]}
    java = sorted(name for name in changed if name.lower().endswith(".java"))
    compile_check = core is not None and bool(java)
    before = scan(source, core, True) if compile_check else before_all
    after = scan(working, core, compile_check)
    not_compiled = _not_compiled(working, java, core, after)
    row["compile_checked"] = compile_check and not_compiled is None
    # A real second pass rescans first; replaying the first scan's numbers would test the harness, not the fixer.
    remaining = [f for f in after if f["id"] == finding_id]
    for options in _fix_options(finding_id, working, target, core, remaining):
        try:
            again = compute_fix(working, finding_id, options)
        except FixerError:
            continue
        except Exception as exc:
            return {**row, "reasons": [_scrub(f"second run: {type(exc).__name__}: {exc}", base)]}
        return {**row, "reasons": [f"not idempotent: a second run still changes {len(again.changes)} file(s)"]}
    introduced = _introduced(before, after, finding_id)
    if introduced:
        return {**row, "reasons": [_scrub(f"introduced {text}", base) for text in introduced[:5]]}
    if not remaining and not refusals and not_compiled:
        return {**row, "outcome": NOT_COMPILED, "reasons": [_scrub(f"the changed Java was not compiled: {not_compiled}", base)]}
    if not remaining and not refusals:
        return {**row, "outcome": VERIFIED}
    if remaining and _evidence(remaining) == _evidence([f for f in before if f["id"] == finding_id]):
        return {**row, "reasons": ["the finding is still reported, unchanged"]}
    return {**row, "outcome": PARTIAL, "reasons": [f"{len(remaining)} finding(s) remain, with changed evidence", *sorted(set(refusals))]}


def trial_case(case: dict, *, core: Path | None, scan: Scan = scan_findings) -> dict:
    """Every recipe the case's findings ask for, each on its own copy, and proof that the input did not change."""
    source = Path(case["path"])
    identity = tree_digest(source)
    result = {"name": case["name"], "split": case["split"], "input_digest": identity, "recipes": [], "errors": []}
    with tempfile.TemporaryDirectory(prefix="bf-recipe-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp).resolve()
        findings = scan(source, core, False)
        groups: dict[str, list[dict]] = {}
        for finding in findings:
            if finding["id"] in SUPPORTED_FINDINGS:
                groups.setdefault(finding["id"], []).append(finding)
        for index, finding_id in enumerate(sorted(groups)):
            result["recipes"].append(try_recipe(source, finding_id, groups[finding_id], findings, base, str(index), core=core, scan=scan))
    if tree_digest(source) != identity:
        result["errors"].append("the input changed during the trial")
    return result


def _revoked_fixers(queue: Path | None) -> set[str]:
    """Fixers whose newest approve-fixer ruling no longer stands, whether it was revoked by id or by the fixer's name."""
    if queue is None:
        return set()
    log = load_log(queue)
    latest = {r["finding"]: r for r in log if r.get("ruling") == "approve-fixer" and r.get("finding")}
    withdrawn = withdrawn_approvals(log, invalid_ids(log))
    return {finding for finding, ruling in latest.items() if any(ruling is gone for gone in withdrawn)}


def gate(cases: list[dict], approved: set[str], revoked: set[str]) -> list[dict]:
    """One row per recipe seen. Positives come from training only; a holdout confirms or blocks, and a failure anywhere blocks."""
    rows: dict[str, dict] = {}
    for case in cases:
        for recipe in case["recipes"]:
            row = rows.setdefault(recipe["finding"], {"finding": recipe["finding"], "approved": recipe["finding"] in approved,
                                                      "training": {}, "holdout": {}, "failures": []})
            row[case["split"]].setdefault(recipe["outcome"], []).append(case["name"])
            if case.get("errors"):  # e.g. the input changed during the trial: whatever it showed is about no known input
                row["failures"].append({"case": case["name"], "split": case["split"], "reasons": list(case["errors"])})
            elif recipe["outcome"] == FAILED:
                row["failures"].append({"case": case["name"], "split": case["split"], "reasons": recipe["reasons"]})
    out = []
    for finding in sorted(rows):
        row = rows[finding]
        training, holdout = row["training"].get(VERIFIED, []), row["holdout"].get(VERIFIED, [])
        if finding in revoked:
            state, why = "REVOKED", ["the approval ruling for this fixer was revoked or has expired"]
        elif row["failures"]:
            state, why = "BLOCKED", [f"{len(row['failures'])} failed trial(s)"]
        elif len(training) < MIN_TRAINING_POSITIVES or not holdout:
            uncompiled = sum(len(row[split].get(NOT_COMPILED, [])) for split in SPLITS)
            state, why = "NEEDS_MORE_EVIDENCE", [*([f"{uncompiled} case(s) whose changed Java was not compiled"] if uncompiled else []), f"{len(training)} verified training case(s), {MIN_TRAINING_POSITIVES} needed; {len(holdout)} verified holdout case(s), 1 needed"]
        else:
            state, why = "READY_FOR_OWNER_REVIEW", ["trial evidence only: behaviour is not proven and a person still records any approval"]
        out.append({**row, "state": state, "why": why})
    return out


def selection_digest(cases: list[dict]) -> str:
    """Identity of what was selected and how it ended; repeated runs on the same inputs must match."""
    body = [[c["name"], c["split"], c["input_digest"], [[r["finding"], r["outcome"], r["changed_files"]] for r in c["recipes"]]] for c in cases]
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def run_trial(cases: list[dict], *, core: Path | None, output: Path, policy_path: Path | None = None, queue: Path | None = None,
              scan: Scan = scan_findings, quiet: bool = False) -> dict:
    """Trial the cohort, checkpointing per case, and write the report to `output` (outside every input)."""
    output = Path(output).resolve()
    for case in cases:
        if output.is_relative_to(case["path"]):
            raise RecipeTrialError(f"the output {output} is inside the input {case['name']}")
    policy = load_policy(policy_path) if policy_path else {"approved_fixers": {}}
    engine = engine_digest()
    identity = core_identity(core)  # another build in the same folder is another core
    header = {"schema": SCHEMA, "engine": engine, "core": identity, "cases": [[c["name"], c["split"], c["path"]] for c in cases]}
    finished = []
    with Checkpoint(output.with_name(output.name + ".partial.jsonl"), header) as checkpoint:
        for number, case in enumerate(cases, 1):
            saved = checkpoint.get(case["name"])
            if saved is not None and saved["input_digest"] == tree_digest(Path(case["path"])):
                finished.append(saved)
                if not quiet:
                    report_progress(number, len(cases), case["name"], f"{len(saved['recipes'])} recipe(s)", None)
                continue
            started = time.monotonic()
            result = trial_case(case, core=core, scan=scan)
            checkpoint.add(case["name"], result)
            finished.append(result)
            if not quiet:
                report_progress(number, len(cases), case["name"], f"{len(result['recipes'])} recipe(s)", time.monotonic() - started)
        report = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "engine": engine, "core": str(core), "core_identity": identity, "target": DEFAULT_TARGET,
                  "policy_digest": hashlib.sha256(json.dumps(policy, sort_keys=True).encode("utf-8")).hexdigest(),
                  "selection_digest": selection_digest(finished), "cases": finished,
                  "gate": gate(finished, set(policy["approved_fixers"]), _revoked_fixers(queue)),
                  "limits": ["Static trial on private copies: no game was launched and behaviour is not proven.",
                             "Inputs are named by the cohort; already-revived working copies show nothing to fix.",
                             "READY_FOR_OWNER_REVIEW approves nothing; no policy or ruling is written."]}
        atomic_write_json(output, report)
        checkpoint.finish()
    return report

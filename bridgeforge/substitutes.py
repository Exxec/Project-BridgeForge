"""`bridgeforge dependency-substitutes`: can a missing or discontinued dependency be replaced?

For a mod, it collects what the mod needs from other mods: content ids (hull mods, wings, weapons,
hulls) and `data.*` classes that neither it nor vanilla defines (the scanner's
`content-reference-unresolved` / `source-import-unresolved`), plus declared dependencies that no
visible mod provides. It then ranks every visible mod as a provider:
- EXACT: provides every needed id/class and targets the current series (`target_series`); only the dependency line changes;
- PARTIAL: provides some; Starsector has no id aliasing, so the rest means editing this mod's data;
- NONE: no visible mod provides anything.
Known renames and splits that coverage can't see come from `dependency_successors.json` (evidence
recorded per entry). The footprint (how many references and files lean on the dependency) and the
dependency's own revival state, when it is a workspace here, drive a recommended strategy:
SWAP, REVIVE_DEPENDENCY, STRIP_FROM_MOD or ESCALATE (see docs/DEPENDENCY_STRATEGY.md).

Read-only: it never edits a mod.
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from bridgeforge.scan.scan_once import once_per_scan
from bridgeforge.scan.scanner import _base_game_version, _load_lenient_json_file
from . import corpus_coverage as cov
from .game_csv import game_ids as _csv_ids
from .revival_audit import _completion_statuses

SCHEMA_VERSION = 1
from .paths import data_root

REPO_ROOT = data_root()  # In operation/, Done/, bridgeforge-state/ (96.5 A2)
SUCCESSORS_PATH = Path(__file__).resolve().parent / "dependency_successors.json"
# The series a provider must target to count as current, when neither the core nor bridgeforge-state/target.json names one.
# The report key stays "targets_0.98a" (reports and revive options carry it); it means "targets the current series".
TARGET_SERIES = "0.98a"
KINDS = ("hullmod", "weapon", "wing", "hull", "class")
REVIVABLE_MANUAL = 15  # a dependency workspace this clean is worth reviving first


@dataclass
class Provider:
    mod_id: str
    name: str
    path: str
    game_version: str
    provides: dict[str, set[str]] = field(default_factory=lambda: {kind: set() for kind in KINDS})
    total_conversion: bool = False
    version: str = ""  # ROADMAP P14 item 6/2: the mod's own declared version, for the persistent provider-index cache


def data_ids(data: Path) -> dict[str, set[str]]:
    """The hull, weapon, wing and hull mod ids a `data/` folder defines: the CSV rows and the .ship/.skin/.wpn specs. Works
    on a mod's data/ and on the core's (save-doctor uses both, 93.56)."""
    found: dict[str, set[str]] = {"hullmod": set(), "weapon": set(), "wing": set(), "hull": set()}
    found["hullmod"] |= _csv_ids(data / "hullmods" / "hull_mods.csv")
    found["weapon"] |= _csv_ids(data / "weapons" / "weapon_data.csv")
    found["wing"] |= _csv_ids(data / "hulls" / "wing_data.csv")
    for pattern, kind, key in (("*.wpn", "weapon", "id"), ("*.ship", "hull", "hullId"), ("*.skin", "hull", "skinHullId")):
        for path in sorted(data.rglob(pattern)) if data.is_dir() else []:
            spec = _load_lenient_json_file(path)
            if isinstance(spec, dict) and isinstance(spec.get(key), str):
                found[kind].add(spec[key])
    return found


def provider_for(folder: Path, *, contents: bool = True) -> Provider | None:
    """What one mod folder defines. Only file listings and small data files are read.

    `contents=False` reads only mod_info.json and leaves `provides` empty: a scan needs a provider's id, path and version
    only, and the full read cost about 35 s per scan with providers (ROADMAP-3 96.5 P2)."""
    info = _load_lenient_json_file(folder / "mod_info.json") if (folder / "mod_info.json").is_file() else None
    if not isinstance(info, dict) or not info.get("id"):
        return None
    provider = Provider(str(info["id"]), str(info.get("name") or info["id"]), str(folder), str(info.get("gameVersion") or ""))
    provider.total_conversion = bool(info.get("totalConversion"))
    version = info.get("version")
    # Some mods declare {"major":..,"minor":..,"patch":..} instead of a string.
    provider.version = ".".join(str(version.get(part, "")) for part in ("major", "minor", "patch")).strip(".") if isinstance(version, dict) else str(version or "")
    if not contents:
        return provider
    data = folder / "data"
    for kind, ids in data_ids(data).items():
        provider.provides[kind] |= ids
    for jar in sorted(folder.rglob("*.jar")):
        try:
            with zipfile.ZipFile(jar) as archive:
                provider.provides["class"] |= {name[:-6].replace("/", ".") for name in archive.namelist() if name.endswith(".class")}
        except (OSError, zipfile.BadZipFile):
            continue
    for source in sorted(data.rglob("*.java")) if data.is_dir() else []:
        try:
            package = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        provider.provides["class"].add(f"{package.group(1)}.{source.stem}" if package else source.stem)
    return provider


def provider_index(roots: list[Path], exclude: Path | None = None, *, contents: bool = True) -> list[Provider]:
    """Providers from mod folders: each root is a mods folder, a mod folder, or an In operation tree. `contents=False`: ids,
    paths and versions only (`provider_for`)."""
    excluded = Path(exclude).resolve() if exclude is not None else None
    if not contents:
        return [provider for folder, provider in _listed_providers(tuple(Path(root) for root in roots)) if folder != excluded]
    found = ((folder, provider_for(folder)) for folder, resolved in _mod_folders(roots) if resolved != excluded)
    return [provider for _, provider in found if provider is not None]


def _mod_folders(roots: Iterable[Path]) -> Iterator[tuple[Path, Path]]:
    """(folder, resolved) of each mod folder the roots stand for, once."""
    seen: set[Path] = set()
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        if (root / "mod_info.json").is_file():
            candidates = [root]
        else:
            children = [p for p in sorted(root.iterdir()) if p.is_dir()]
            candidates = children + [p / "working" for p in children if (p / "working" / "mod_info.json").is_file()]
        for folder in candidates:
            resolved = folder.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield folder, resolved


@once_per_scan
def _listed_providers(roots: tuple[Path, ...]) -> list[tuple[Path, Provider]]:
    """(resolved folder, its id, path and version) of every mod folder under the roots. The checks of one scan ask for it several times."""
    found = ((resolved, provider_for(folder, contents=False)) for folder, resolved in _mod_folders(roots))
    return [(resolved, provider) for resolved, provider in found if provider is not None]


# ROADMAP P14 item 6/2: a persistent corpus artefact, so a provider lookup is instant and still
# works for a mod that isn't currently installed/enabled anywhere live - one JSON file per mod,
# matching novelty.py's own bridgeforge-state/corpus-fingerprints/ convention exactly.
DEFAULT_PROVIDER_INDEX_DIR = REPO_ROOT / "bridgeforge-state" / "provider-index"


def _serialize_provider(provider: Provider) -> dict:
    return {
        "schema_version": SCHEMA_VERSION, "mod_id": provider.mod_id, "name": provider.name,
        "path": provider.path, "game_version": provider.game_version, "version": provider.version,
        "total_conversion": provider.total_conversion,
        "provides": {kind: sorted(ids) for kind, ids in provider.provides.items()},
    }


def _deserialize_provider(data: dict) -> Provider:
    provider = Provider(str(data["mod_id"]), str(data.get("name") or data["mod_id"]), str(data.get("path") or ""), str(data.get("game_version") or ""))
    provider.version = str(data.get("version") or "")
    provider.total_conversion = bool(data.get("total_conversion"))
    provides = data.get("provides") or {}
    provider.provides = {kind: set(provides.get(kind) or []) for kind in KINDS}
    return provider


def load_provider_index_dir(index_dir: Path = DEFAULT_PROVIDER_INDEX_DIR) -> list[Provider]:
    """Read a per-mod folder cache (one JSON file per mod, written by the local `provider-index-update`
    before it was folded into `provider-index build` on 2026-09-27). Works even when none of these mods
    are installed anywhere live, since nothing here re-reads the mod folders themselves."""
    index_dir = Path(index_dir).expanduser().resolve()
    providers = []
    for path in sorted(index_dir.glob("*.json")) if index_dir.is_dir() else []:
        try:
            providers.append(_deserialize_provider(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    return providers


INDEX_SCHEMA_VERSION = 1


def save_provider_index(providers: list[Provider], path: Path, roots: list[Path]) -> dict:
    """Write the providers' "provides" sets as a corpus artefact (ROADMAP P14 item 2)."""
    payload: dict = {
        "schema_version": INDEX_SCHEMA_VERSION, "mode": "PROVIDER_INDEX", "roots": [str(Path(root).resolve()) for root in roots],
        "providers": [{
            "mod_id": p.mod_id, "name": p.name, "path": p.path, "game_version": p.game_version, "version": p.version,
            "total_conversion": p.total_conversion, "provides": {kind: sorted(p.provides[kind]) for kind in KINDS},
        } for p in sorted(providers, key=lambda item: (item.mod_id, item.path))],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"output": str(path), "providers": len(payload["providers"]),
            "ids": sum(len(ids) for entry in payload["providers"] for ids in entry["provides"].values())}


def load_provider_index(path: Path) -> list[Provider]:
    if Path(path).is_dir() or not Path(path).exists() and Path(path).suffix.lower() != ".json":
        return load_provider_index_dir(path)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != INDEX_SCHEMA_VERSION or not isinstance(data.get("providers"), list):
        raise ValueError(f"{path} is not a schema-{INDEX_SCHEMA_VERSION} provider index.")
    providers = []
    for entry in data["providers"]:
        provider = Provider(entry["mod_id"], entry["name"], entry["path"], entry.get("game_version", ""),
                            total_conversion=bool(entry.get("total_conversion")), version=entry.get("version", ""))
        for kind in KINDS:
            provider.provides[kind] = set(entry.get("provides", {}).get(kind, []))
        providers.append(provider)
    return providers


def merged_providers(roots: list[Path], index_path: Path | None, exclude: Path | None = None) -> list[Provider]:
    """Live providers from `roots`, plus indexed ones for mods not visible live (live wins on the same id)."""
    live = provider_index(roots, exclude=exclude)
    if index_path is None:
        return live
    seen = {provider.mod_id for provider in live}
    excluded = str(Path(exclude).resolve()) if exclude is not None else None
    return live + [p for p in load_provider_index(index_path) if p.mod_id not in seen and p.path != excluded]


_EVIDENCE = re.compile(r"^(hullmod|wing|weapon|hull):(\S+) \((\d+) file")


def required_from_scan(result) -> tuple[dict[str, set[str]], dict[str, int]]:
    """({kind: ids needed from other mods}, {id: files referencing it}) from a scan's findings.

    `content-reference-unresolved`'s own evidence line is a human-readable summary, capped at 25
    ids total (across all four kinds combined) - a mod with more than 25 distinct unresolved ids
    would have silently fed an incomplete `needed` set into `cover()`/`strategy()` here, understating
    what actually needs a provider. `result.migration_context["unresolved_content_references"]`
    already carries the full, untruncated per-kind per-id file list for exactly this reason (see
    `scanner._scan_unresolved_content_references`'s own comment); preferred here when present, with
    the evidence-based extraction kept as a fallback for a `result` that doesn't carry it (e.g. one
    reconstructed from a saved report rather than a live `scan_mod` call).
    """
    needed: dict[str, set[str]] = {kind: set() for kind in KINDS}
    files: dict[str, int] = {}
    context = getattr(result, "migration_context", None) or {}
    unresolved_context = context.get("unresolved_content_references")
    if isinstance(unresolved_context, dict):
        for kind, table in unresolved_context.items():
            if kind not in needed or not isinstance(table, dict):
                continue
            for ident, file_list in table.items():
                needed[kind].add(ident)
                files[ident] = len(file_list) if isinstance(file_list, list) else 1
    else:
        for finding in result.findings:
            if finding.id == "content-reference-unresolved":
                for item in finding.evidence:
                    match = _EVIDENCE.match(item)
                    if match:
                        needed[match.group(1)].add(match.group(2))
                        files[match.group(2)] = int(match.group(3))
    unresolved_imports = context.get("unresolved_foreign_class_imports")
    if isinstance(unresolved_imports, list):
        for item in unresolved_imports:
            if isinstance(item, str):
                needed["class"].add(item)
                files[item] = files.get(item, 0) + 1
    else:
        for finding in result.findings:
            if finding.id == "source-import-unresolved":
                for item in finding.evidence:
                    if item.startswith("data.") and " " not in item:
                        needed["class"].add(item)
                        files[item] = files.get(item, 0) + 1
    return needed, files


def load_successors(path: Path = SUCCESSORS_PATH) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("successors", [])
    except (OSError, json.JSONDecodeError):
        return []


def _covers(provider: Provider, needed: dict[str, set[str]]) -> dict[str, set[str]]:
    covered: dict[str, set[str]] = {}
    for kind, ids in needed.items():
        pool = provider.provides[kind]
        hits = {ident for ident in ids if ident in pool or (kind == "class" and ident.rsplit(".", 1)[0] in pool)}
        if hits:
            covered[kind] = hits
    return covered


def target_series(vanilla_core: Path | None = None, state: Path | None = None) -> str:
    """The base game version current providers target: a given core's own build, else (no core given) the recorded
    target's, else TARGET_SERIES.

    A fixed "0.98a" never counted a 0.98.5a provider as current after the move to 0.98.5a-RC7 (96.3, 96.5 A8), and the
    0.98.5a launcher warns about a 0.98a mod (RC8-64: a warning, not an untick), so a 0.98a provider is not current there."""
    build = None
    if vanilla_core is not None:
        from bridgeforge.rig.rig_doctor import core_build

        build = core_build(Path(vanilla_core))
    else:
        from .targets import TargetError, load_target, state_dir

        try:
            target = load_target(Path(state) if state is not None else state_dir())
        except TargetError:
            target = None
        build = target["build"] if target else None
    return _base_game_version(build) if build else TARGET_SERIES


def _current(provider: Provider, series: str = TARGET_SERIES) -> bool:
    return bool(provider.game_version) and _base_game_version(provider.game_version).startswith(series)


def _keys(needed: dict[str, set[str]]) -> set[str]:
    return {f"{kind}:{ident}" for kind, ids in needed.items() for ident in ids}


def rank(needed: dict[str, set[str]], providers: list[Provider], series: str = TARGET_SERIES) -> list[dict]:
    total = sum(len(ids) for ids in needed.values())
    ranked = []
    for provider in providers:
        covered = _covers(provider, needed)
        count = sum(len(ids) for ids in covered.values())
        if not count:
            continue
        current = _current(provider, series)
        verdict = "EXACT" if count == total and current else "PARTIAL"
        ranked.append({
            "mod_id": provider.mod_id, "name": provider.name, "path": provider.path, "game_version": provider.game_version,
            "targets_0.98a": current, "covered": count, "total": total, "verdict": verdict,
            "covered_ids": sorted(f"{kind}:{ident}" for kind, ids in covered.items() for ident in ids),
            "missing": sorted(f"{kind}:{ident}" for kind, ids in needed.items() for ident in ids if ident not in covered.get(kind, set()))[:25],
        })
    return sorted(ranked, key=lambda item: (-item["covered"], not item["targets_0.98a"], item["mod_id"]))


def cover(needed: dict[str, set[str]], providers: list[Provider], preferred: set[str] | None = None,
          series: str = TARGET_SERIES) -> tuple[list[tuple[Provider, set[str]]], set[str]]:
    """Greedy smallest set of providers covering the needed ids (Rebal needs FX Core + EZ Damage + ...).

    Ties prefer mods that target the current series, then mods the dependent already declares.
    """
    preferred = preferred or set()
    remaining = _keys(needed)
    chosen: list[tuple[Provider, set[str]]] = []
    while remaining:
        best: Provider | None = None
        best_hits: set[str] = set()
        for provider in providers:
            covered = _covers(provider, {kind: {key.split(":", 1)[1] for key in remaining if key.startswith(kind + ":")} for kind in KINDS})
            hits = {f"{kind}:{ident}" for kind, ids in covered.items() for ident in ids}
            key = (len(hits), _current(provider, series), provider.mod_id in preferred)
            if hits and (best is None or key > (len(best_hits), _current(best, series), best.mod_id in preferred)):
                best, best_hits = provider, hits
        if best is None:
            break
        chosen.append((best, best_hits))
        remaining -= best_hits
    return chosen, remaining


def _declared_status(workspace: Path, working: Path) -> str | None:
    """The report's final completion status, read as `board`/`promote` read it (2026-09-25: this used to
    take the report's last line verbatim and look only in working/reports/, so RevenantLib's status read
    as a sentence about FX Example)."""
    for report in (workspace / "reports" / "REVIVAL_REPORT.md", working / "reports" / "REVIVAL_REPORT.md"):
        if report.is_file():
            statuses, final = _completion_statuses(report.read_text(encoding="utf-8", errors="replace"))
            return statuses[0] if len(statuses) == 1 and final else None
    return None


def _workspace_state(ops: Path, mod_id: str) -> dict | None:
    """Revival state of a dependency that is itself a workspace here (REVIVAL_REPORT status, MANUAL count)."""
    for info in sorted(ops.glob("*/working/mod_info.json")):
        data = _load_lenient_json_file(info)
        if isinstance(data, dict) and data.get("id") == mod_id:
            workspace = info.parent.parent
            status = _declared_status(workspace, info.parent)
            scans = sorted((workspace / "reports").glob("scan-*/bridgeforge.compat.json"), key=lambda p: p.stat().st_mtime)
            manual = None
            if scans:
                findings = json.loads(scans[-1].read_text(encoding="utf-8-sig"))
                manual = sum(1 for f in findings.get("findings", findings) if f.get("classification") == "MANUAL")
            return {"workspace": workspace.name, "status": status, "manual_findings": manual}
    return None


def _licence_note(mod_id: str, policy_path: Path | None) -> str:
    """ROADMAP P14 item 7/9: before recommending REVIVE_DEPENDENCY, check `release_policy.json` so
    a revived library that can't be redistributed is flagged right where the recommendation is
    made, not discovered later at `release` time. Read-only; never changes the recommended verdict
    itself - licence status is a distribution constraint on the *outcome*, not a reason to prefer a
    different strategy (STRIP_FROM_MOD/ESCALATE would need their own owner judgement regardless).
    """
    from .licence_ledger import release_gate

    gate = release_gate(mod_id, None, policy_path)
    if not gate["local_only"]:
        return ""
    reason = gate.get("reason")
    return f" [licence: local-only, not for release distribution{f' - {reason}' if reason else ''}]"


def classify_chosen_providers(chosen: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """(current, revive, heavy): `chosen` split by whether it targets the current series already, is a
    revivable workspace here (<= REVIVABLE_MANUAL findings), or is too large/unscanned to revive
    for this. Shared by `strategy()`'s own reasoning and ROADMAP P14 item 4's strip/vendor planner,
    which needs the exact same "hard" id set `strategy()` already computes to decide what a
    STRIP_FROM_MOD recommendation actually strips.
    """
    def revivable(item: dict) -> bool:
        state = item.get("workspace")
        return isinstance(state, dict) and state.get("manual_findings") is not None and state["manual_findings"] <= REVIVABLE_MANUAL

    current = [item for item in chosen if item["targets_0.98a"]]
    revive = [item for item in chosen if not item["targets_0.98a"] and revivable(item)]
    heavy = [item for item in chosen if not item["targets_0.98a"] and not revivable(item)]
    return current, revive, heavy


def hard_to_cover_ids(chosen: list[dict], uncovered: set[str]) -> set[str]:
    """id keys (`"kind:ident"`) with no practical provider: genuinely uncovered, or covered only
    by a `heavy` (too-large-to-revive, unscanned, or not-a-workspace-here) provider.
    """
    current, revive, heavy = classify_chosen_providers(chosen)
    hard = set(uncovered) | {key for item in heavy for key in item.get("covers", [])}
    hard -= {key for item in current + revive for key in item.get("covers", [])}
    return hard


def strategy(needed: dict[str, set[str]], files: dict[str, int], chosen: list[dict], uncovered: set[str], policy_path: Path | None = None) -> tuple[str, str]:
    """Recommended course, with its reason. `chosen` is the provider set cover (each with
    'name', 'targets_0.98a' and optional 'workspace' state); `uncovered` what no provider has.
    `policy_path` (default: the bundled `release_policy.json`) drives the licence note on any
    provider this recommends reviving - see `_licence_note`.
    """
    references = sum(len(ids) for ids in needed.values())
    touched = sum(files.values())
    if not chosen:
        if references <= 3 and touched <= 5:
            return "STRIP_FROM_MOD", f"Only {references} id(s)/class(es) in {touched} place(s) lean on it and no visible mod provides any: removing or substituting them is smaller than reviving a dependency (owner approval, behaviour change)."
        return "ESCALATE", f"No visible mod provides any of the {references} needed id(s)/class(es), used in {touched} place(s): revive the dependency (if its licence allows) or rebuild the mod without it. Owner decision."

    current, revive, heavy = classify_chosen_providers(chosen)
    hard = hard_to_cover_ids(chosen, uncovered)
    hard_places = sum(files.get(key.split(":", 1)[1], 1) for key in hard)

    def describe(items: list[dict]) -> str:
        return "; ".join(
            f"{item['name']} ({item['game_version'] or 'no version'}"
            + (f", workspace {item['workspace']['workspace']}: {item['workspace'].get('manual_findings')} MANUAL" if item.get("workspace") else ", not a workspace here")
            + ")"
            + (_licence_note(item["mod_id"], policy_path) if item.get("mod_id") else "")
            for item in items
        )

    plan = []
    if current:
        plan.append(f"declare {', '.join(item['name'] for item in current)} (current)")
    if revive:
        plan.append(f"revive {describe(revive)} first")
    if not hard:
        if not revive:
            return "SWAP", f"{', '.join(item['name'] for item in current)} provide(s) everything and target the current game version: declare {'it' if len(current) == 1 else 'them'}; nothing else changes."
        return "REVIVE_DEPENDENCY", f"Every needed id/class has a provider: {'; '.join(plan)}. Then this mod works as it is."
    left = f"{', '.join(sorted(hard)[:4])}{' ...' if len(hard) > 4 else ''}"
    heavy_note = f" (only in {describe(heavy)}, too large to revive for this)" if heavy else " (in no visible mod)"
    if len(hard) <= 3 and hard_places <= 5:
        plan.append(f"strip or substitute {left}{heavy_note}; owner approval, behaviour change")
        return "STRIP_FROM_MOD", f"{'; '.join(plan)}."
    return "ESCALATE", f"{len(hard)} id(s)/class(es) in {hard_places} place(s) have no practical provider: {left}{heavy_note}. Other ids: {'; '.join(plan) or 'none'}. Revive, remap, or rebuild without it. Owner decision."


def revival_licence(mod_id: str | None, name: str | None, policy_path: Path | None = None) -> dict[str, Any]:
    """What release_policy.json says about publishing a mod we would revive (ROADMAP P14 item 9).

    LOCAL_ONLY: a revival may be used here but not published, so a mod that needs it cannot ship with
    it. RELEASABLE: an explicit decision allows publishing. UNRECORDED: no entry; the policy's default
    would treat it as releasable, but no one has checked the licence, so record a decision first.
    """
    from .licence_ledger import decision

    return decision(mod_id, name, policy_path)  # the licence ledger answers (94.G1 WP4)


def _licence_notes(chosen: list[dict]) -> list[str]:
    notes = []
    for item in chosen:
        licence = item.get("licence")
        if not licence or licence["decision"] == "RELEASABLE":
            continue
        if licence["decision"] == "LOCAL_ONLY":
            notes.append(f"{item['name']} is local-only under release_policy.json: a revival works here but cannot be published, so this mod cannot ship with it ({licence['reason']})")
        else:
            notes.append(f"{item['name']} has no licence decision in release_policy.json: record one before reviving it")
    return notes


def dependency_substitutes(mod_dir: Path, provider_roots: list[Path], *, vanilla_core: Path | None = None, ops: Path | None = None,
                           policy_path: Path | None = None, index_path: Path | None = None) -> dict:
    from .models import TargetProfile
    from bridgeforge.scan.scanner import scan_mod

    mod_dir = Path(mod_dir).expanduser().resolve()
    result = scan_mod(mod_dir, TargetProfile(), vanilla_core)
    needed, files = required_from_scan(result)
    declared = [str(item.get("id")) for item in (result.metadata.get("dependencies") or []) if isinstance(item, dict) and item.get("id")]
    providers = merged_providers(provider_roots, index_path, exclude=mod_dir)
    provided_ids = {provider.mod_id for provider in providers}
    missing_declared = [dep for dep in declared if dep not in provided_ids]
    # A total conversion can't run beside another mod unless that mod is its add-on (declares it).
    # Vacuum defines thruster_fighter_sm, but Explorer Society and Rebal can't use it.
    excluded_tcs = sorted(p.name for p in providers if p.total_conversion and p.mod_id not in declared)
    providers = [p for p in providers if not p.total_conversion or p.mod_id in declared]
    series = target_series(vanilla_core)
    candidates = rank(needed, providers, series)
    successors = [entry for entry in load_successors() if entry.get("match") in missing_declared or any(ident.startswith(entry.get("match", "\0")) for ids in needed.values() for ident in ids)]
    ops_dir = Path(ops) if ops else REPO_ROOT / "In operation"
    chosen_providers, uncovered = cover(needed, providers, preferred=set(declared), series=series)
    chosen = []
    for provider, hits in chosen_providers:
        item = {"mod_id": provider.mod_id, "name": provider.name, "game_version": provider.game_version, "version": provider.version,
                "targets_0.98a": _current(provider, series), "covers": sorted(hits)}
        if not item["targets_0.98a"]:
            item["workspace"] = _workspace_state(ops_dir, provider.mod_id)
            item["licence"] = revival_licence(provider.mod_id, provider.name, policy_path)
        chosen.append(item)
    if any(needed.values()):
        course, reason = strategy(needed, files, chosen, uncovered, policy_path)
    elif missing_declared:
        course, reason = "ESCALATE", f"Declared dependencies not found among visible mods: {', '.join(missing_declared)}. Install them or check the ids."
    else:
        course, reason = "NONE_NEEDED", "Everything the mod uses is defined by it, vanilla, or a visible declared dependency."
    return {
        "schema_version": SCHEMA_VERSION, "mode": "DEPENDENCY_SUBSTITUTES", "mod": str(mod_dir), "mod_id": result.metadata.get("id"),
        "providers_indexed": len(providers), "target_series": series,
        "total_conversions_excluded": excluded_tcs,
        "needed": {kind: sorted(ids) for kind, ids in needed.items() if ids},
        "declared_dependencies_missing": missing_declared,
        "provider_set": chosen, "uncovered": sorted(uncovered),
        "candidates": candidates[:10],
        "successors": successors,
        "strategy": course, "reason": reason,
        "licence_notes": _licence_notes(chosen) if course in ("REVIVE_DEPENDENCY", "ESCALATE", "STRIP_FROM_MOD") else [],
    }


GRAPH_NO_WORKSPACE = cov.Reason("no working/mod_info.json (not a workspace)", cov.UNREAD)  # ROADMAP-3 104.1


def _graph_checkpoint(queue_root: Path, provider_roots: list[Path], vanilla_core: Path | None, index_path: Path | None, policy_path: Path | None,
                      write_reports: bool) -> dict:
    """The checkpoint's header: every input that is the same for all mods. What the providers hold is one: a provider that changed between two runs
    changes the answer for each mod that needs it (106.3)."""
    import hashlib

    def stamp(path: Path | None) -> list | None:
        return [str(path), path.stat().st_mtime_ns] if path and path.exists() else None

    held = json.dumps([_serialize_provider(provider) for provider in provider_index(provider_roots)], sort_keys=True)
    return {"checkpoint": 3, "queue": str(queue_root), "providers": [str(Path(r).resolve()) for r in provider_roots],  # 3: a record keeps the state of its mod and of its providers' workspaces
            "providers_hold": hashlib.sha256(held.encode("utf-8", "surrogatepass")).hexdigest(), "vanilla_core": str(vanilla_core) if vanilla_core else None,
            "index": stamp(index_path), "policy": stamp(policy_path), "write_reports": write_reports}


def dependency_graph(queue_root: Path, provider_roots: list[Path], *, vanilla_core: Path | None = None,
                     index_path: Path | None = None, policy_path: Path | None = None, write_reports: bool = False, now=None,
                     checkpoint: Path | None = None, progress=None) -> dict:
    """Which queued mods need which non-current providers, ordered by unblocking value (ROADMAP P14 item 3).

    Runs dependency_substitutes on every queued workspace (`<queue>/*/working` with a mod_info.json).
    A provider counts when the plan uses it and it does not target the current series: reviving it is work that
    unblocks every queued mod that needs it. Mods needing ids no visible or indexed mod provides are
    listed separately.
    """
    queue_root = Path(queue_root).expanduser().resolve()
    workspaces = sorted(info.parent for info in queue_root.glob("*/working/mod_info.json"))
    # ROADMAP-3 104.1: every other folder of the queue, and why it was not read.
    listed = {w.parent for w in workspaces}
    passed_over = [cov.UNDERSCORE if p.name.startswith("_") else GRAPH_NO_WORKSPACE
                   for p in sorted(queue_root.iterdir()) if p.is_dir() and p not in listed] if queue_root.is_dir() else []
    needs: dict[str, dict] = {}
    mods = []
    import time

    from .file_hash import tree_state
    from .progress import Checkpoint

    revival_state = lru_cache(maxsize=None)(lambda mod_id: _workspace_state(queue_root, mod_id))
    saved = Checkpoint(checkpoint, _graph_checkpoint(queue_root, provider_roots, vanilla_core, index_path, policy_path, write_reports) if checkpoint else {})
    try:
        results = []
        for number, working in enumerate(workspaces, 1):
            started = time.monotonic()
            kept, state = saved.get(working.parent.name), tree_state(working) if checkpoint else ""
            # A provider under revival here is in the row with its status and MANUAL count: a rescan of it changes the row (106.3).
            resumed = kept is not None and kept["state"] == state and all(
                item["workspace"] == revival_state(item["mod_id"]) for item in kept["report"]["provider_set"] if "workspace" in item)
            report = kept["report"] if kept is not None and resumed else None
            if report is None:
                try:
                    report = dependency_substitutes(working, provider_roots, vanilla_core=vanilla_core, ops=queue_root,
                                                    policy_path=policy_path, index_path=index_path)
                except OSError as exc:  # a folder Windows has locked: it ended the graph of the whole queue (2026-12-30)
                    print(f"dependency-graph: {working.parent.name} is left out: {exc}", file=sys.stderr)
                    passed_over.append(cov.LOCKED)
                    continue
                if write_reports:
                    write_dependency_report(report, working, now)
                report = {key: report[key] for key in ("mod_id", "strategy", "provider_set", "uncovered")}
                saved.add(working.parent.name, {"state": state, "report": report})
            if progress:
                progress(number, len(workspaces), working.parent.name, report, None if resumed else time.monotonic() - started)
            results.append((working, report))
    finally:
        saved.close()
    for working, report in results:
        name = working.parent.name
        blockers = [item for item in report["provider_set"] if not item["targets_0.98a"]]
        for item in blockers:
            entry = needs.setdefault(item["mod_id"], {"mod_id": item["mod_id"], "name": item["name"], "game_version": item["game_version"],
                                                       "workspace": item.get("workspace"), "licence": item.get("licence"), "unblocks": []})
            entry["unblocks"].append(name)
        mods.append({"workspace": name, "mod_id": report["mod_id"], "strategy": report["strategy"],
                     "needs_revival_of": [item["mod_id"] for item in blockers], "unprovided": report["uncovered"]})
    order = sorted(needs.values(), key=lambda entry: (-len(entry["unblocks"]), (entry.get("workspace") or {}).get("manual_findings") or 10**6, entry["mod_id"]))
    return {
        "schema_version": SCHEMA_VERSION, "mode": "DEPENDENCY_GRAPH", "queue": str(queue_root), "queued_mods": len(mods),
        "coverage": cov.tally(len(mods), passed_over),
        "revival_order": order, "mods": mods,
        "unprovided": [{"workspace": mod["workspace"], "ids": mod["unprovided"]} for mod in mods if mod["unprovided"]],
    }


DEPENDENCY_REPORT = "dependencies.json"
DEPENDENCY_GRAPH_NAME = "DEPENDENCY_GRAPH"


def _timestamp(now=None) -> str:
    from datetime import datetime, timezone

    return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def write_dependency_report(report: dict, working: Path, now=None) -> Path:
    """Record one mod's dependency-substitutes result as evidence in <workspace>/reports/ (ROADMAP P14 item 3).

    `board` reads it without scanning. Only the convention layout (<Mod>/working) has a reports folder.
    """
    working = Path(working).expanduser().resolve()
    if working.name != "working":
        raise ValueError(f"{working} is not a <Mod>/working copy; nowhere conventional to record dependency evidence.")
    path = working.parent / "reports" / DEPENDENCY_REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**report, "generated_at": _timestamp(now)}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def render_dependency_graph(graph: dict) -> str:
    lines = [f"# Revival order ({graph['queued_mods']} queued mods, as of {graph.get('generated_at', 'unknown')})", "",
             "Generated by `bridgeforge dependency-graph --write`; rerun after reviving or rescanning a mod.", "",
             "| # | Revive | Game version | Unblocks | Workspace MANUAL | Licence |", "|---|---|---|---|---|---|"]
    for number, entry in enumerate(graph["revival_order"], 1):
        state = entry.get("workspace") or {}
        lines.append(f"| {number} | {entry['name']} | {entry['game_version'] or 'none'} | {len(entry['unblocks'])}: {', '.join(entry['unblocks'])} | "
                     f"{state.get('manual_findings', 'not a workspace')} | {(entry.get('licence') or {}).get('decision', 'n/a')} |")
    if graph["unprovided"]:
        lines += ["", "## Needs content no visible or indexed mod provides", ""]
        lines += [f"- {entry['workspace']}: {', '.join(entry['ids'])}" for entry in graph["unprovided"]]
    return "\n".join(lines) + "\n"


def write_dependency_graph(graph: dict, queue_root: Path, now=None) -> list[str]:
    graph = {**graph, "generated_at": _timestamp(now)}
    queue_root = Path(queue_root).expanduser().resolve()
    outputs = [(queue_root / f"{DEPENDENCY_GRAPH_NAME}.json", json.dumps(graph, indent=2, ensure_ascii=False) + "\n"),
               (queue_root / f"{DEPENDENCY_GRAPH_NAME}.md", render_dependency_graph(graph))]
    for path, text in outputs:
        path.write_text(text, encoding="utf-8")
    return [str(path) for path, _ in outputs]

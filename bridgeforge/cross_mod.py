from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .models import TargetProfile
from bridgeforge.scan.scanner import _mod_declared_script_rows, scan_mod


def _merge_table_rows(directory: Path) -> dict[tuple[str, str], str]:
    """(csv path, row id) -> that row's `script` value, for the merge-by-row tables mods override.

    These CSVs merge by row id, so two mods shipping a row with the same id are last-loaded-wins -
    the same defect as two mods shadowing one file path, one layer up. It is what a path collision
    BECOMES once both mods stop shadowing vanilla and repoint their own rows instead
    (ESCALATIONS E14 stage 3), so the file-path check alone would call such a pair clean.
    """
    rows: dict[tuple[str, str], str] = {}
    for relative in ("data/hullmods/hull_mods.csv", "data/shipsystems/ship_systems.csv"):
        path = directory / relative
        if not path.is_file():
            continue
        try:
            with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
                for row in csv.DictReader(handle):
                    row_id = (row.get("id") or "").strip()
                    if row_id:
                        rows[(relative, row_id)] = (row.get("script") or "").strip()
        except OSError:
            continue
    return rows


def _vanilla_script_shadows(directory: Path, vanilla_core: Path) -> dict[str, str | None]:
    """vanilla-relative .java path -> the mod's own row that names the class, or None if undeclared."""
    declared = _mod_declared_script_rows(directory)
    shadows: dict[str, str | None] = {}
    for path in sorted(directory.rglob("*.java")):
        relative = path.relative_to(directory)
        if not (vanilla_core / relative).is_file():
            continue
        shadows[relative.as_posix()] = declared.get(path.stem)
    return shadows


def _normalize(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _dependency_ids(metadata: dict) -> list[str]:
    raw = metadata.get("dependencies") or metadata.get("requiredDependencies") or []
    values: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            values.extend(str(item[key]).strip() for key in ("id", "name") if item.get(key))
        elif str(item).strip():
            values.append(str(item).strip())
    return sorted(dict.fromkeys(values), key=str.casefold)


def _labels(directories: list[Path]) -> dict[Path, str]:
    """One name per directory: its own, or `<Mod>/working` where several have that name, or its whole path when those are the same too.
    Every working copy is called "working", so the graph took two of them for one mod and saw no duplicate class (106.3)."""
    labels: dict[Path, str] = {}
    for directory in directories:
        short = [sum(other.name == directory.name for other in directories), sum(other.parts[-2:] == directory.parts[-2:] for other in directories)]
        labels[directory] = directory.name if short[0] == 1 else "/".join(directory.parts[-2:]) if short[1] == 1 else directory.as_posix()
    return labels


def analyze_mod_set(mod_directories: list[Path], target: TargetProfile, aliases: dict[str, str] | None = None, vanilla_core: Path | None = None) -> dict:
    """Create a deterministic, read-only ownership/dependency graph.

    Only the explicitly provided mods participate. Absence from this graph is
    reported as unknown, never as evidence that a dependency is not installed.
    """
    requested = [path.expanduser().resolve() for path in mod_directories]
    directories = sorted(dict.fromkeys(requested), key=lambda path: path.name.casefold())
    if not directories or any(not path.is_dir() for path in directories):
        raise ValueError("Cross-mod analysis requires one or more existing mod directories.")
    aliases = aliases or {}
    unknown_aliases = sorted(set(aliases) - {directory.name for directory in directories}, key=str.casefold)
    if unknown_aliases:
        raise ValueError(f"Cross-mod aliases do not match selected directory names: {', '.join(unknown_aliases)}")
    labels = _labels(directories)
    shared = sorted(name for name in aliases if sum(directory.name == name for directory in directories) > 1)
    if shared:
        raise ValueError(f"Cross-mod aliases name several selected directories: {', '.join(shared)}")
    scans = [(directory, scan_mod(directory, target)) for directory in directories]
    nodes: list[dict[str, Any]] = []
    id_owners: dict[str, list[str]] = defaultdict(list)
    class_owners: dict[str, list[str]] = defaultdict(list)
    identifier_owners: dict[tuple[str, str], list[str]] = defaultdict(list)
    node_details: dict[str, dict[str, Any]] = {}
    for directory, result in scans:
        metadata_mod_id = str(result.metadata.get("id") or "").strip() or None
        mod_id = aliases.get(directory.name) or metadata_mod_id
        identity_source = "EXPLICIT_ALIAS" if directory.name in aliases else "METADATA" if metadata_mod_id else "UNAVAILABLE"
        name = labels[directory]
        key = name
        dependencies = _dependency_ids(result.metadata)
        direct_apis = result.migration_context.get("dependency_compatibility", {}).get("direct_api_dependencies", [])
        node = {
            "mod": name,
            "mod_id": mod_id,
            "identity_source": identity_source,
            "declared_dependencies": dependencies,
            "direct_api_dependencies": direct_apis,
            "packaged_class_count": len(result.compiled_class_names),
            "source_class_count": len(result.migration_context.get("configured_class_integrity", {}).get("source_class_names", [])),
        }
        nodes.append(node)
        node_details[key] = {"result": result, "dependencies": dependencies}
        if mod_id:
            id_owners[_normalize(mod_id)].append(key)
        for class_name in result.compiled_class_names:
            class_owners[class_name].append(key)
        for class_name in result.migration_context.get("configured_class_integrity", {}).get("source_class_names", []):
            class_owners[class_name].append(key)
        campaign = result.migration_context.get("campaign_identifier_context", {})
        for identifier in campaign.get("defined_system_ids", []):
            identifier_owners[("system", identifier)].append(key)
        for identifier in campaign.get("defined_entity_ids", []):
            identifier_owners[("entity", identifier)].append(key)

    edges: list[dict[str, Any]] = []
    for node in nodes:
        for dependency in node["declared_dependencies"]:
            owners = id_owners.get(_normalize(dependency), [])
            edges.append({
                "from": node["mod"],
                "dependency": dependency,
                "status": "RESOLVED_IN_SELECTED_SET" if len(owners) == 1 else "AMBIGUOUS_IN_SELECTED_SET" if len(owners) > 1 else "NOT_IN_SELECTED_SET",
                "candidates": sorted(owners, key=str.casefold),
            })

    lookups: list[dict[str, Any]] = []
    for node in nodes:
        result = node_details[node["mod"]]["result"]
        campaign = result.migration_context.get("campaign_identifier_context", {})
        for lookup in campaign.get("lookups", []):
            owners = identifier_owners.get((lookup["kind"], lookup["id"]), [])
            external = [owner for owner in owners if owner != node["mod"]]
            status = "DEFINED_BY_THIS_MOD" if lookup["ownership"] == "defined-locally" else "RESOLVED_BY_SELECTED_MOD" if len(external) == 1 else "AMBIGUOUS_SELECTED_MOD_OWNER" if len(external) > 1 else "NOT_IN_SELECTED_SET"
            lookups.append({"from": node["mod"], "kind": lookup["kind"], "id": lookup["id"], "scanner_ownership": lookup["ownership"], "status": status, "candidates": sorted(external, key=str.casefold)})

    duplicate_classes = [
        {"class": class_name, "owners": sorted(set(owners), key=str.casefold)}
        for class_name, owners in sorted(class_owners.items()) if len(set(owners)) > 1
    ]
    duplicate_identifiers = [
        {"kind": kind, "id": identifier, "owners": sorted(set(owners), key=str.casefold)}
        for (kind, identifier), owners in sorted(identifier_owners.items()) if len(set(owners)) > 1
    ]
    # Two mods shipping a modified copy of the SAME vanilla script at vanilla's own path is a direct
    # conflict, not just duplication: both land at one path, load order picks a winner, and the
    # loser's changes vanish silently. Real case (2026-09-22): Xenoargh-Rebal and
    # Better-Deserving-Smods collide on 25 vanilla hullmod scripts. When every colliding mod also
    # declares the class in its own merge-by-row CSV (see scanner's
    # vanilla-script-shadow-repointable), the collision is resolvable without either mod shadowing
    # vanilla at all: host one reconciled implementation in a shared library (RevenantLib, per the
    # fold-in policy) and repoint each mod's own row at it. `resolution` records which case it is.
    shadow_collisions: list[dict[str, Any]] = []
    if vanilla_core is not None:
        core = Path(vanilla_core).expanduser().resolve()
        shadow_owners: dict[str, dict[str, str | None]] = defaultdict(dict)
        for directory, shadow_result in scans:
            # NOT directory.name: in this repo's layout every working copy is literally named
            # "working", so keying by it collapses every mod into one owner and the check silently
            # finds nothing (caught against the real Rebal/Better-Deserving-Smods pair, 2026-09-22).
            owner = (
                aliases.get(directory.name)
                or str(shadow_result.metadata.get("id") or "").strip()
                or directory.parent.name
                or directory.name
            )
            for relative, declared_in in _vanilla_script_shadows(directory, core).items():
                shadow_owners[relative][owner] = declared_in
        for relative, declarers in sorted(shadow_owners.items()):
            if len(declarers) < 2:
                continue
            undeclared = sorted(name for name, declared in declarers.items() if declared is None)
            shadow_collisions.append({
                "path": relative,
                "owners": sorted(declarers, key=str.casefold),
                "declared_by": {name: declared for name, declared in sorted(declarers.items()) if declared},
                "undeclared_owners": undeclared,
                "resolution": "REPOINT_TO_SHARED_LIBRARY" if not undeclared else "NEEDS_ROW_BEFORE_REPOINTING",
            })

    row_owners: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for directory, row_result in scans:
        owner = (
            aliases.get(directory.name)
            or str(row_result.metadata.get("id") or "").strip()
            or directory.parent.name
            or directory.name
        )
        for row_key, script in _merge_table_rows(directory).items():
            row_owners[row_key][owner] = script
    row_collisions = [
        {
            "table": table,
            "row_id": row_id,
            "owners": sorted(owners, key=str.casefold),
            "scripts": {name: script for name, script in sorted(owners.items()) if script},
            "same_script": len({script for script in owners.values() if script}) == 1,
        }
        for (table, row_id), owners in sorted(row_owners.items()) if len(owners) > 1
    ]

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_CROSS_MOD_ANALYSIS",
        "mod_count": len(nodes),
        "vanilla_script_shadow_collisions": shadow_collisions,
        "vanilla_script_shadow_collisions_checked": vanilla_core is not None,
        # Same defect one layer up, and what a path collision becomes after repointing: two mods
        # shipping a row with the same id in a merge-by-row table. `same_script` true means they
        # already agree (e.g. both point at one shared library class) and it is not a conflict.
        "merge_table_row_collisions": row_collisions,
        "duplicate_input_count": len(requested) - len(directories),
        "explicit_aliases": dict(sorted(aliases.items(), key=lambda item: item[0].casefold())),
        "mods": nodes,
        "dependency_edges": edges,
        "duplicate_class_ownership": duplicate_classes,
        "duplicate_campaign_identifier_ownership": duplicate_identifiers,
        "campaign_lookup_resolution": lookups,
        "limitations": [
            "Only explicitly supplied mods are graph members; NOT_IN_SELECTED_SET does not mean unavailable in the game.",
            "Class and campaign-ID ownership are static evidence only and do not prove load order or runtime behavior.",
        ],
    }

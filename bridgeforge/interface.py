from __future__ import annotations

import json
import shutil
from pathlib import Path

from .workspace import workspace_paths


def inspect_workspace(workspace: Path) -> dict:
    workspace = workspace.expanduser().resolve()
    original, working, manifest = workspace_paths(workspace)
    plan_path = workspace / "migration-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {"migrations": []}
    return {"workspace": str(workspace), "original_reference": str(original), "working_copy": str(working), "checkpoints": manifest["checkpoints"], "planned_migrations": [{key: item[key] for key in ("rule_id", "classification", "file", "diff")} for item in plan["migrations"]]}


def export_patch(workspace: Path, output: Path) -> Path:
    workspace = workspace.expanduser().resolve()
    original, working, _ = workspace_paths(workspace)
    output = output.expanduser().resolve()
    if output.exists():
        raise ValueError(f"Patch export destination already exists: {output}")
    for folder, name in ((original, "original reference"), (working, "working copy")):
        if output.is_relative_to(folder):
            raise ValueError(f"Patch export must not be written inside the {name}.")
    diff = workspace / "patches" / "modernization.diff"
    applied = diff.is_file() and bool(diff.read_text(encoding="utf-8").strip())
    if not applied and not (workspace / "migration-plan.json").is_file():
        raise ValueError("Nothing to export: no migration was planned or applied in this workspace.")
    output.mkdir(parents=True)
    for name in ("migration-manifest.json", "migration-plan.json"):
        source = workspace / name
        if source.is_file():
            shutil.copy2(source, output / name)
    if applied:
        shutil.copy2(diff, output / "modernization.diff")
    (output / "README.md").write_text("# Bridgeforge patch package\n\nThis package contains only migration metadata " + ("and a diff" if applied else "and no diff: nothing was applied yet, the proposed changes are in migration-plan.json") + ". Apply it to a copy of the mod after reviewing every change; it does not include the original mod.\n", encoding="utf-8")
    return output

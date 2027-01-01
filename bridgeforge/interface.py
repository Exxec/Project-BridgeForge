from __future__ import annotations

import difflib
import json
import re
import shutil
from pathlib import Path

from .safeio import atomic_write_bytes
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
    diff, not_shown = _differences(original, working)
    if not diff and not not_shown and not (workspace / "migration-plan.json").is_file():
        raise ValueError("Nothing to export: no migration was planned or applied in this workspace.")
    output.mkdir(parents=True)
    for name in ("migration-manifest.json", "migration-plan.json"):
        source = workspace / name
        if source.is_file():
            shutil.copy2(source, output / name)
    if diff:
        atomic_write_bytes(output / "modernization.diff", diff.encode("utf-8"))  # its line endings are the files' own
    held = "and a diff" if diff else "and no diff: no text file of the working copy differs from the original; any proposed changes are in migration-plan.json"
    listed = "".join(f"- {line}\n" for line in not_shown)
    (output / "README.md").write_text(f"# Bridgeforge patch package\n\nThis package contains only migration metadata {held}. Apply it to a copy of the mod after reviewing every change; "
                                      "it does not include the original mod.\n" + (f"\nAlso different, and not in the diff:\n\n{listed}" if listed else ""), encoding="utf-8")
    return output


def _differences(original: Path, working: Path) -> tuple[str, list[str]]:
    """(the diff of every changed text file, the other differences in words), read from the two trees now: the diff `apply` left behind
    still described changes that were rolled back, and an apply with nothing to do emptied it (106.3)."""
    before, after = ({path.relative_to(tree).as_posix(): path for path in sorted(tree.rglob("*")) if path.is_file()} for tree in (original, working))
    chunks, others = [], []
    for name in sorted(before.keys() | after.keys()):
        if name.startswith("reports/"):
            continue  # BridgeForge's own notes
        if name not in after or name not in before:
            others.append(f"{'added' if name in after else 'removed'}: {name}")
            continue
        old, new = before[name].read_bytes(), after[name].read_bytes()
        if old == new:
            continue
        try:
            left, right = (re.findall(r"[^\n]*\n|[^\n]+", raw.decode("utf-8")) for raw in (old, new))  # `splitlines` also cuts at a form feed
        except UnicodeDecodeError:
            others.append(f"changed, not UTF-8 text: {name}")
            continue
        tab = "\t" if " " in name else ""  # without it `patch` ends the name at the space
        lines = difflib.unified_diff(left, right, f"a/{name}{tab}", f"b/{name}{tab}")
        chunks += [line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines]
    return "".join(chunks), others

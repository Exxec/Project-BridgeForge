from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .baseline import details_by_key, finding_baseline_key
from .build_tag import default_manifests_dir, record_current_manifest
from .mod_files import nearest_mod_root
from bridgeforge.scan.scanner import scan_mod


def _repo_root() -> Path:
    from .paths import data_root

    return data_root()


def default_baselines_dir() -> Path:
    """Default location for scan baselines -- always outside any mod folder, mirroring
    `build_tag.default_manifests_dir`'s `bridgeforge-state/build-manifests/` convention."""
    return _repo_root() / "bridgeforge-state" / "baselines"


def _write_baseline_file(path: Path, keys: list[str], details: dict[str, dict]) -> None:
    # Same format `scan --write-baseline` writes in cli.py: {"findings": [...]}, sorted, indented.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"findings": keys, "details": details}, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _refuse_shared_ids(mod_dirs: list[Path]) -> None:
    """Baselines and manifests are named by mod id: of two folders with one id, the second kept the first's baseline and replaced
    its manifest (106.3). Refused before anything is written."""
    from .mod_files import read_mod_info

    folders: dict[str, Path] = {}
    for mod_dir in mod_dirs:
        folder = Path(mod_dir).expanduser().resolve()
        label = str((read_mod_info(folder) or {}).get("id") or folder.name)
        if folders.setdefault(label.casefold(), folder) != folder:
            raise ValueError(f"{folders[label.casefold()]} and {folder} both have the mod id {label}; bootstrap one of them. Nothing was written.")


def _refuse_other_folder(label: str, mod_dir: Path, manifests_dir: Path | None) -> None:
    """The baseline of `label` is kept: its manifest must not be replaced by that of another folder with the same id, bootstrapped in
    an earlier call. A manifest whose folder is gone is a mod that moved."""
    root = Path(manifests_dir).expanduser().resolve() if manifests_dir is not None else default_manifests_dir()
    folder = nearest_mod_root(Path(mod_dir).expanduser().resolve())
    for path in sorted((root / label).glob("r*.json")):
        try:
            recorded = json.loads(path.read_text(encoding="utf-8")).get("mod_dir")
        except (OSError, ValueError, AttributeError):
            continue  # an unreadable manifest names no folder; it is replaced as before
        if folder is not None and isinstance(recorded, str) and Path(recorded).is_dir() and Path(recorded).resolve() != folder:
            raise ValueError(f"{label} was bootstrapped from {recorded}, and {folder} has the same mod id; pass --overwrite to start over from it. "
                             "Its baseline and manifest were left as they are.")


def bootstrap_mods(
    mod_dirs: list[Path],
    *,
    vanilla_core: Path,
    baselines_dir: Path | None = None,
    manifests_dir: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Give each of `mod_dirs` a starting baseline and an `r0` manifest, without touching the mod itself.

    For every mod dir: run `scan_mod` against `vanilla_core` and write its finding keys to
    `baselines_dir/<mod-id>.json` in exactly the format `scan --write-baseline` uses (see cli.py) --
    unless a baseline already exists there and `overwrite` is False, in which case it is left alone
    and reported as kept. Then call `build_tag.record_current_manifest` to record an `r0` (or
    whatever build the mod is already tagged at) hash manifest, so `test_plan.plan_tests` has
    something to diff against immediately.

    Nothing is ever written inside a mod's own directory: baselines and manifests both live under
    `baselines_dir`/`manifests_dir`, which default to locations under `<repo>/bridgeforge-state/`
    but should be pointed at a temp dir for validation runs that must not touch the real repo state.
    """
    vanilla_root = Path(vanilla_core).expanduser().resolve()
    baselines_root = Path(baselines_dir).expanduser().resolve() if baselines_dir is not None else default_baselines_dir()

    _refuse_shared_ids(mod_dirs)
    summary: dict[str, Any] = {}
    for mod_dir in mod_dirs:
        scan_result = scan_mod(Path(mod_dir), vanilla_core=vanilla_root)
        mod_id = None
        metadata = scan_result.metadata if isinstance(scan_result.metadata, dict) else {}
        raw_id = metadata.get("id")
        if isinstance(raw_id, str) and raw_id:
            mod_id = raw_id
        label = mod_id or Path(mod_dir).name

        baseline_path = baselines_root / f"{label}.json"
        keys = sorted({finding_baseline_key(finding) for finding in scan_result.findings})
        manual_count = sum(1 for finding in scan_result.findings if finding.classification == "MANUAL")

        if baseline_path.is_file() and not overwrite:
            _refuse_other_folder(label, mod_dir, manifests_dir)
        baseline_written = True
        if baseline_path.is_file() and not overwrite:
            baseline_written = False
        else:
            _write_baseline_file(baseline_path, keys, details_by_key(scan_result.findings))

        manifest_info = record_current_manifest(mod_dir, manifests_dir=manifests_dir)

        summary[label] = {
            "mod_dir": str(Path(mod_dir).expanduser().resolve()),
            "mod_id": mod_id,
            "baseline_path": str(baseline_path),
            "baseline_written": baseline_written,
            "baseline_kept_existing": not baseline_written,
            "finding_count": len(scan_result.findings),
            "manual_finding_count": manual_count,
            "manifest_path": str(manifest_info["path"]),
            "manifest_build": manifest_info["build"],
            "manifest_file_count": manifest_info["file_count"],
            "manifest_earlier": str(manifest_info["earlier"]) if manifest_info["earlier"] else None,
        }
    return summary

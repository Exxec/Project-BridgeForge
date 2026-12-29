"""faction-required-field-missing (ROADMAP-3 104.38): a field without which the game's faction loader stops."""
from __future__ import annotations

import json
from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_faction_files import _loaded_faction_paths, faction_files
from .scan_json import _parse_json
from .scan_references import _dependency_roots

# SpecStore reads these with getString/getJSONObject and no `has` test; every other field has a default (0.98.5a-RC10, javap 2026-12-26).
REQUIRED_FIELDS = ("id", "logo", "displayName", "displayNameWithArticle", "names", "portraits")


def missing_faction_fields(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> dict[Path, list[str]]:
    """{faction file: required fields it lacks}, for the factions this mod adds. A file at a path the game or a dependency also
    has is merged with theirs, so what it leaves out is theirs to give."""
    if vanilla_core is None:
        return {}
    dependencies = _dependency_roots(root, provider_roots)
    others = (Path(vanilla_core), *dependencies)
    loaded = _loaded_faction_paths(root, Path(vanilla_core), dependencies) or set()
    found: dict[Path, list[str]] = {}
    for path in faction_files(root, loaded):
        relative = path.relative_to(root)
        if relative.as_posix().lower() not in loaded or any((other / relative).is_file() for other in others):
            continue
        try:
            data = _parse_json(path.read_bytes().decode("utf-8-sig", errors="replace"))[0]
        except (OSError, json.JSONDecodeError):
            continue  # reported as a file that does not parse
        missing = [field for field in REQUIRED_FIELDS if field not in data] if isinstance(data, dict) else []
        if missing:
            found[path] = missing
    return found


def _scan_faction_fields(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    for path, missing in missing_faction_fields(root, vanilla_core, provider_roots).items():
        result.add(
            id="faction-required-field-missing", category="factions", severity="critical", classification="MANUAL", confidence="DETERMINISTIC",
            explanation="This faction lacks a field the game's loader requires, so the game stops with a Fatal before the main menu "
                        "(`JSONObject[\"logo\"] not found`; RC8-85). Mods from before 0.65a often have no `logo` and no "
                        "`displayNameWithArticle`. Add them; `graphics/factions/neutral.png` is a plain picture the game always has.",
            file=_relative(root, path), evidence=[f"missing:{field}" for field in missing])

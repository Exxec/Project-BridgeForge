"""A drone launcher system whose `droneVariant` names no variant (ROADMAP-3 104.21, RC8-73)."""
from __future__ import annotations

import json
from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_json import _parse_json, _read_csv_rows_lenient
from .scan_mission_variants import _folder_content
from .scan_references import _dependency_roots
from .scan_spec_files import spec_files

FINDING = "drone-system-variant-missing"
_SYSTEMS = Path("data") / "shipsystems"


def _load(path: Path) -> dict:
    """The file's object, or {}. A stray non-UTF-8 byte (`data-file-not-utf8`) does not hide it."""
    try:
        data = _parse_json(path.read_bytes().decode("utf-8-sig", errors="replace"))[0]
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _rows(path: Path) -> list[dict[str, str]]:
    """The rows the game keeps: one starting with `#` does not exist for it (RC8-47)."""
    return [{str(k): str(v or "").strip() for k, v in r.items()} for r in _read_csv_rows_lenient(path) or []
            if r and not str(next(iter(r.values())) or "").startswith("#")]


def _systems_carried(source: Path) -> set[str]:
    """Ship system ids the hulls and skins of one folder carry: `system id`, a skin's `systemId`, and a phase ship's
    `defense id`, which the Ship constructor builds as a system too (RC10 javap 2026-12-22)."""
    carried = {_load(path).get("systemId") for path in spec_files(source, ".skin")}
    for row in _rows(source / "data" / "hulls" / "ship_data.csv"):
        carried.add(row.get("system id"))
        if (row.get("shield type") or "").upper() == "PHASE":
            carried.add(row.get("defense id"))
    return {c for c in carried if isinstance(c, str) and c}


def _drone_launchers(root: Path, core: Path) -> dict[Path, tuple[str, str]]:
    """{.system file: (system id, droneVariant or "")} for the mod's drone launchers, the only type that reads droneVariant.
    A file over a vanilla one is merged with it, so a key it leaves out is vanilla's. The name is not trimmed: nor does the game."""
    found = {}
    for path in sorted((root / _SYSTEMS).glob("*.system")):
        spec = {**_load(core / _SYSTEMS / path.name), **_load(path)}
        if str(spec.get("type") or "").strip() == "DRONE_LAUNCHER":
            variant = spec.get("droneVariant")
            found[path] = (str(spec.get("id") or path.stem), variant if isinstance(variant, str) else "")
    return found


def missing_drone_variants(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> dict[Path, dict]:
    """{.system file: {"variant": the missing id ("" for none), "wing_variant": the variant of the wing it names or "",
    "carried": does a hull or skin of the game, the mod or its dependencies carry the system}}. The game also registers
    `<hull>_Hull` for every hull and skin."""
    if vanilla_core is None or not (Path(vanilla_core) / "data" / "variants").is_dir():
        return {}
    core = Path(vanilla_core)
    launchers = _drone_launchers(root, core)
    if not launchers:
        return {}
    sources = [core, *_dependency_roots(root, provider_roots), root]
    variants: set[str] = set()
    for source in sources:
        declared, _wings, hulls = _folder_content(source)
        variants |= declared | {f"{hull}_Hull" for hull in hulls}
    missing = {path: found for path, found in launchers.items() if found[1] not in variants}
    if not missing:
        return {}
    wings = {row["id"]: row.get("variant", "") for source in sources for row in _rows(source / "data" / "hulls" / "wing_data.csv") if row.get("id")}
    carried = {system for source in sources for system in _systems_carried(source)}
    return {path: {"variant": variant, "wing_variant": wings.get(variant, "") if wings.get(variant, "") in variants else "",
                   "carried": system in carried}
            for path, (system, variant) in missing.items()}


def _scan_drone_variants(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    for path, hit in missing_drone_variants(root, vanilla_core, provider_roots).items():
        named = "names no variant of the game, the mod or the dependencies this scan was given" if hit["variant"] else "is missing"
        result.add(
            id="drone-system-variant-missing", category="ships", severity="high" if hit["carried"] else "low", classification="REVIEW",
            confidence="DETERMINISTIC" if hit["wing_variant"] else "MEDIUM",
            explanation=f"This drone system's droneVariant {named}. When a ship launches the drones, the game stops in combat with 'Ship hull "
                        "variant [..] not found!' (Hiigaran Descendants' space station, RC10LV-G34-0985a-20261222). "
                        + (f"It names a fighter wing; that wing's variant is {hit['wing_variant']}. " if hit["wing_variant"] else "Name an existing variant. ")
                        + ("A ship carries the system." if hit["carried"] else "No hull or skin seen by this scan carries the system; another mod or a script still could."),
            file=_relative(root, path),
            evidence=[f"droneVariant:{hit['variant'] or '(none)'}", *([f"wing-variant:{hit['wing_variant']}"] if hit["wing_variant"] else [])])

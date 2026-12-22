"""A drone launcher system whose `droneVariant` names no variant (ROADMAP-3 104.21)."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_campaign import _declared_spec_ids
from .scan_common import _relative
from .scan_json import _load_lenient_json_file, _read_csv_rows_lenient
from .scan_references import _dependency_roots

FINDING = "drone-system-variant-missing"


def _wing_variants(root: Path) -> dict[str, str]:
    rows = _read_csv_rows_lenient(root / "data" / "hulls" / "wing_data.csv") or []
    return {(r.get("id") or "").strip(): (r.get("variant") or "").strip() for r in rows if (r.get("id") or "").strip()}


def _systems_in_use(root: Path) -> set[str]:
    """Ship system ids a hull (`system id` in ship_data.csv) or a skin (`systemId`) of `root` carries."""
    used = {(r.get("system id") or "").strip() for r in _read_csv_rows_lenient(root / "data" / "hulls" / "ship_data.csv") or []}
    for path in (root / "data" / "hulls").rglob("*.skin"):
        skin = _load_lenient_json_file(path)
        used.add(str(skin.get("systemId") or "") if isinstance(skin, dict) else "")
    return used - {""}


def missing_drone_variants(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> dict[Path, dict]:
    """{.system file: {"variant": the missing id, "wing_variant": the variant of the wing it names or "", "used": bool}}."""
    if vanilla_core is None or not (Path(vanilla_core) / "data" / "variants").is_dir():
        return {}
    systems = {}
    for path in sorted((root / "data" / "shipsystems").rglob("*.system")):
        spec = _load_lenient_json_file(path)
        if isinstance(spec, dict) and isinstance(spec.get("droneVariant"), str) and spec["droneVariant"].strip():
            systems[path] = (str(spec.get("id") or path.stem), spec["droneVariant"].strip())
    if not systems:
        return {}
    sources = [Path(vanilla_core), *_dependency_roots(root, provider_roots), root]
    variants = {v for source in sources for v in _declared_spec_ids(source / "data" / "variants", "*.variant", "variantId")}
    wings = {wing: variant for source in sources for wing, variant in _wing_variants(source).items()}
    used = _systems_in_use(root)
    return {path: {"variant": variant, "wing_variant": wings.get(variant, "") if wings.get(variant, "") in variants else "",
                   "used": system in used}
            for path, (system, variant) in systems.items() if variant not in variants}


def _scan_drone_variants(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    for path, hit in missing_drone_variants(root, vanilla_core, provider_roots).items():
        result.add(
            id="drone-system-variant-missing", category="ships", severity="high" if hit["used"] else "low", classification="REVIEW",
            confidence="DETERMINISTIC" if hit["wing_variant"] else "MEDIUM",
            explanation="This drone system's droneVariant names no variant of the game, the mod or its dependencies. When a ship launches the "
                        "drones, the game stops in combat with 'Ship hull variant [..] not found!' (Hiigaran Descendants' space station, "
                        "RC10LV-G34-0985a-20261222). "
                        + (f"It names a fighter wing; that wing's variant is {hit['wing_variant']}. " if hit["wing_variant"] else "Name an existing variant. ")
                        + ("A ship of this mod carries the system." if hit["used"] else "No hull or skin of this mod carries the system, so it does not happen today."),
            file=_relative(root, path),
            evidence=[f"droneVariant:{hit['variant']}", *([f"wing-variant:{hit['wing_variant']}"] if hit["wing_variant"] else [])])

"""A ship whose variant lists modules the game never builds (ROADMAP-3 93.70, RC8-82)."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_drone_variants import _load, _rows
from .scan_references import _dependency_roots

FINDING = "ship-modules-never-built"
BUILDS_MODULES = frozenset({"STATION", "SHIP_WITH_MODULES"})
_NAMED_VARIANTS = 5


def _names(value: object) -> set[str]:
    return {v.strip() for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def _module_variants(variant: dict) -> list[str]:
    """The variant ids a variant's `modules` names: a list of {slot: id} objects, or one such object."""
    listed = variant.get("modules")
    entries = listed if isinstance(listed, list) else [listed]
    return [v for entry in entries if isinstance(entry, dict) for v in entry.values() if isinstance(v, str) and v.strip()]


def _variants(source: Path) -> dict[Path, dict]:
    return {path: _load(path) for path in sorted((source / "data" / "variants").rglob("*.variant"))}


def _ship_ids(sources: list[Path]) -> set[str]:
    return {str(_load(path).get("hullId") or path.stem) for source in sources for path in (source / "data" / "hulls").rglob("*.ship")}


class _Hints:
    """The hints of each hull and skin, as the game works them out: a skin takes its base's, drops `removeHints`, then adds
    `addHints`, and a skin whose id is already a `.ship` hull is not loaded at all (javap of RC10's ShipHullSpecLoader,
    2026-12-25; LTA's Brawler Thunderbirds is both). Later sources win."""

    def __init__(self, sources: list[Path]) -> None:
        self.hulls = {row["id"]: {h.strip() for h in row.get("hints", "").split(",") if h.strip()}
                      for source in sources for row in _rows(source / "data" / "hulls" / "ship_data.csv") if row.get("id")}
        self.skins: dict[str, dict] = {}
        for source in sources:
            for path in sorted((source / "data" / "hulls").rglob("*.skin")):
                skin = _load(path)
                if isinstance(skin.get("skinHullId"), str):
                    self.skins[skin["skinHullId"]] = skin
        if self.skins.keys() & self.hulls.keys():
            for ship in _ship_ids(sources):
                self.skins.pop(ship, None)

    def of(self, hull: str, seen: frozenset[str] = frozenset()) -> set[str] | None:
        """None when the hull, or a base in its chain, is not in the folders given."""
        skin = self.skins.get(hull)
        if skin is None or hull in seen:
            return self.hulls.get(hull)
        base = self.of(str(skin.get("baseHullId") or ""), seen | {hull})
        return None if base is None else (base - _names(skin.get("removeHints"))) | _names(skin.get("addHints"))


def unbuilt_modules(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> dict[str, dict]:
    """{hull id: {"variants": [its .variant files that list modules], "modules": the most one lists, "nested": is the hull
    itself a module of another ship}} for the mod's variants on a hull known to have neither hint."""
    mod_variants = _variants(root)
    listing = {path: spec for path, spec in mod_variants.items() if _module_variants(spec)}
    if not listing:
        return {}
    core = [Path(vanilla_core)] if vanilla_core is not None else []
    hints = _Hints([*core, *_dependency_roots(root, provider_roots), root])
    parts = {name for spec in listing.values() for name in _module_variants(spec)}
    module_hulls = {spec.get("hullId") for path, spec in mod_variants.items() if spec.get("variantId", path.stem) in parts}
    found: dict[str, dict] = {}
    for path, spec in listing.items():
        hull = spec.get("hullId")
        if not isinstance(hull, str):
            continue
        known = hints.of(hull)
        if known is None or known & BUILDS_MODULES:
            continue
        before = found.get(hull, {"variants": [], "modules": 0})
        found[hull] = {"variants": [*before["variants"], path], "modules": max(before["modules"], len(_module_variants(spec))),
                       "nested": hull in module_hulls}
    return found


def _scan_unbuilt_modules(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    for hull, hit in unbuilt_modules(root, vanilla_core, provider_roots).items():
        result.add(
            id="ship-modules-never-built", category="ships", severity="low" if hit["nested"] else "medium", classification="REVIEW",
            confidence="HIGH",
            explanation=(
                "This ship's variant lists modules, but its hull has neither the STATION nor the SHIP_WITH_MODULES hint, so the game "
                "deploys it without them and logs nothing (RC8-82; Epta's Proelefsi listed 4 and built 0, RC10MS3-20261225-G10). "
                + ("The hull is itself a module of another ship, and the game builds modules one level deep: a hint does not help there. "
                   if hit["nested"] else
                   "Adding SHIP_WITH_MODULES to the hull's hints builds them, which changes how the ship fights: the owner decides. ")),
            file=_relative(root, hit["variants"][0]),
            evidence=[f"hull:{hull}", f"modules:{hit['modules']}", *(["nested:yes"] if hit["nested"] else []),
                      *[f"variant:{path.stem}" for path in hit["variants"][:_NAMED_VARIANTS]]])

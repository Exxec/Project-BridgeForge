"""A ship whose variant lists modules the game never builds (ROADMAP-3 93.70, RC8-82)."""
from __future__ import annotations

from functools import reduce
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from .scan_common import _relative
from .scan_drone_variants import _load, _rows
from .scan_references import _dependency_roots

FINDING = "ship-modules-never-built"
BUILDS_MODULES = frozenset({"STATION", "SHIP_WITH_MODULES"})
_NAMED_VARIANTS = 5


def _names(value: object) -> set[str]:
    return {v for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def _text(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _merged(under: dict, over: dict) -> dict:
    """A file laid over one of the same path, as the game's loader does it: objects merge, arrays append, other values replace."""
    both = {}
    for key in under.keys() & over.keys():
        a, b = under[key], over[key]
        both[key] = _merged(a, b) if isinstance(a, dict) and isinstance(b, dict) else [*a, *b] if isinstance(a, list) and isinstance(b, list) else b
    return {**under, **over, **both}


def _layered(sources: list[Path], folder: str, pattern: str, needs: bytes = b"") -> dict[Path, dict]:
    """{path below the source: the file as the game sees it, all sources merged}. With `needs`, only paths where some source's file
    holds those bytes: most variants list no modules, and are not worth parsing."""
    files: dict[Path, list[Path]] = {}
    for source in sources:
        for path in sorted((source / folder).rglob(pattern)):
            files.setdefault(path.relative_to(source), []).append(path)
    return {relative: reduce(_merged, map(_load, paths)) for relative, paths in files.items() if not needs or any(_holds(p, needs) for p in paths)}


def _holds(path: Path, needs: bytes) -> bool:
    try:
        return needs in path.read_bytes()
    except OSError:  # a folder of that name, or a file the game could not read either: it lists no modules
        return False


def _slots(variant: dict) -> dict[str, str]:
    """{slot: module variant id}. `modules` is a list of {slot: id} objects, or one such object."""
    listed = variant.get("modules")
    entries = listed if isinstance(listed, list) else [listed]
    return {slot: name for entry in entries if isinstance(entry, dict) for slot, name in entry.items() if isinstance(name, str) and name.strip()}


class _Hints:
    """The hints of each hull and skin, as the game works them out: a skin takes its base's, drops `removeHints`, then adds
    `addHints`, and a skin whose id is already a `.ship` hull is not loaded at all (javap of RC10's ShipHullSpecLoader,
    2026-12-25; LTA's Brawler Thunderbirds is both). The mod is the last source; a later source's ship_data.csv row replaces an earlier one's."""

    def __init__(self, sources: list[Path]) -> None:
        self.hulls = {row["id"]: {h.strip() for h in row.get("hints", "").split(",") if h.strip()}
                      for source in sources for row in _rows(source / "data" / "hulls" / "ship_data.csv") if row.get("id")}
        files = _layered(sources, "data/hulls", "*.skin")
        self.skins = {_text(skin.get("skinHullId")): skin for skin in files.values()}
        mod = sources[-1]
        self.changed = {row.get("id") for row in _rows(mod / "data" / "hulls" / "ship_data.csv")} | {
            _text(skin.get("skinHullId")) for path, skin in files.items() if (mod / path).is_file()}  # hulls and skins the mod has a say in
        if self.skins.keys() & self.hulls.keys():
            for path, ship in _layered(sources, "data/hulls", "*.ship").items():
                self.skins.pop(_text(ship.get("hullId"), path.stem), None)

    def chain(self, hull: str) -> list[str]:
        """The skin, its base and so on, down to a hull that is no skin. A cycle ends at the repeat."""
        found = [hull]
        while found[-1] in self.skins:
            base = _text(self.skins[found[-1]].get("baseHullId"))
            if base in found:
                return [*found, ""]
            found.append(base)
        return found

    def of(self, hull: str) -> set[str] | None:
        """None when the hull, or a base in its chain, is not in the folders given."""
        *skins, base = self.chain(hull)
        hints = self.hulls.get(base)
        if hints is None:
            return None
        for skin in reversed(skins):
            hints = (hints - _names(self.skins[skin].get("removeHints"))) | _names(self.skins[skin].get("addHints"))
        return hints


def unbuilt_modules(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> dict[tuple[str, bool], dict]:
    """{(hull id, nested): {"variants": [the variant files], "modules": the most one lists}}. Nested: the variant is itself a module of
    another ship, so its own modules are never built, whatever the hints; otherwise its hull is known to have neither hint. A
    variant counts when the mod ships its file, or changes its hull's row or a skin in its chain."""
    core = [Path(vanilla_core)] if vanilla_core is not None else []
    sources = [*core, *_dependency_roots(root, provider_roots), root]
    listing = {path: spec for path, spec in _layered(sources, "data/variants", "*.variant", b"modules").items() if _slots(spec)}
    if not listing:
        return {}
    hints = _Hints(sources)
    parts = {name for spec in listing.values() for name in _slots(spec).values()}
    found: dict[tuple[str, bool], dict] = {}
    for path, spec in listing.items():
        hull = _text(spec.get("hullId"))
        if not (root / path).is_file() and not any(h in hints.changed for h in hints.chain(hull) if h):
            continue
        nested = _text(spec.get("variantId"), path.stem) in parts
        known = hints.of(hull)
        if not nested and (known is None or known & BUILDS_MODULES):
            continue
        before = found.get((hull, nested), {"variants": [], "modules": 0})
        found[hull, nested] = {"variants": [*before["variants"], path], "modules": max(before["modules"], len(_slots(spec)))}
    return found


_REASON = {
    False: "its hull has neither the STATION nor the SHIP_WITH_MODULES hint, so the game deploys it without them and logs nothing (RC8-82; "
           "Epta's Proelefsi listed 4 and built 0, RC10MS3-20261225-G10). With SHIP_WITH_MODULES among the hull's hints the game builds "
           "those whose slot is a STATION_MODULE slot of the hull, which changes how the ship fights: the owner decides.",
    True: "the variant is itself a module of another ship, and the game builds modules one level deep (RC8-82), so its own never appear "
          "there. No hint changes that.",
}


def _scan_unbuilt_modules(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    for (hull, nested), hit in unbuilt_modules(root, vanilla_core, provider_roots).items():
        shipped = [path for path in hit["variants"] if (root / path).is_file()]
        result.add(
            id="ship-modules-never-built", category="ships", severity="low" if nested else "medium", classification="REVIEW", confidence="HIGH",
            explanation=f"This ship's variant lists modules, but {_REASON[nested]}",
            file=_relative(root, root / shipped[0]) if shipped else "data/hulls",
            evidence=[f"hull:{hull}", f"modules:{hit['modules']}", *(["nested:yes"] if nested else []),
                      *first_items([f"variant:{path.stem}" for path in hit["variants"]], _NAMED_VARIANTS)])

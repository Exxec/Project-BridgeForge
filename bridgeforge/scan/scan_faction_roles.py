"""A faction whose known ships are in no fleet role, so the game builds it empty fleets (ROADMAP-3 104.49, RC8-88)."""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_content import _vanilla_faction_ids
from .scan_drone_variants import _rows
from .scan_json import _load_lenient_json_file
from .scan_references import _dependency_roots

FACTIONS = Path("data", "world", "factions")
ROLES = FACTIONS / "default_ship_roles.json"
# The roles a combat fleet draws from; each of the game's combat roles falls back only to others of these.
COMBAT_ROLES = ("combat", "fastAttack", "escort", "carrier", "phase")


_VARIANT_ID = re.compile(r'variantId"?\s*:\s*"?([^",\s}]+)')


def _json(path: Path) -> dict:
    data = _load_lenient_json_file(path) if path.is_file() else None
    return data if isinstance(data, dict) else {}


def _table(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _names(value: object) -> set[str]:
    return {name for name in value if isinstance(name, str)} if isinstance(value, list) else set()


def _role_variants(roles: dict) -> set[str]:
    return {variant for role, block in roles.items() if role.startswith(COMBAT_ROLES) for variant in _table(block)}


def _named_id(path: Path) -> str:
    """The file's `variantId` by a quick look, so that only the wanted ones of the game's thousands are parsed."""
    try:
        found = _VARIANT_ID.search(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:  # unreadable: it names no variant, and `_json` reports nothing for it either
        return ""
    return found.group(1) if found else ""


def _variant_hulls(sources: Iterable[Path], wanted: set[str]) -> set[str]:
    """The hulls of the wanted variants, a mod's after the game's. A variant is its `variantId`, not its file name: RC10's
    kite_Interceptor.variant is `kite_hegemony_Interceptor` (104.41)."""
    hulls: dict[str, str] = {}
    for source in sources:
        for path in (source / "data" / "variants").rglob("*.variant"):
            data = _json(path) if path.stem in wanted or _named_id(path) in wanted else {}
            ident, hull = data.get("variantId", path.stem), data.get("hullId")
            if isinstance(ident, str) and ident in wanted and isinstance(hull, str):
                hulls[ident] = hull
    return set(hulls.values())


def _tagged_hulls(sources: Iterable[Path], tags: set[str]) -> set[str]:
    return {row["id"] for source in sources if tags for row in _rows(source / "data" / "hulls" / "ship_data.csv")
            if row.get("id") and tags & {tag.strip() for tag in (row.get("tags") or "").split(",")}}


def _scan_faction_roles(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """FleetFactoryV3 picks a fleet's ships by role, from default_ship_roles.json and the faction's own shipRoles, and keeps those
    the faction knows. Batavia's 17 known ships were in no role: an empty patrol at 60 to 480 points (RC10P-20261226-G9)."""
    if vanilla_core is None or not (root / FACTIONS).is_dir():
        return
    vanilla_ids = _vanilla_faction_ids(vanilla_core) or set()
    factions = [(path, _json(path)) for path in sorted((root / FACTIONS).glob("*.faction"))]
    new = [(path, data) for path, data in factions if isinstance(data.get("id"), str) and data["id"] not in vanilla_ids and _table(data.get("knownShips"))]
    if not new:
        return
    sources = [vanilla_core, *_dependency_roots(root, provider_roots), root]
    shared = set().union(*(_role_variants(_json(source / ROLES)) for source in sources))
    for path, data in new:
        known = _names(data["knownShips"].get("hulls")) | _tagged_hulls(sources, _names(data["knownShips"].get("tags")))
        if not known or known & _variant_hulls(sources, shared | _role_variants(_table(data.get("shipRoles")))):
            continue
        fields = bool(_table(data.get("fleetCompositions")))
        result.add(
            id="faction-ships-without-role", category="factions", severity="medium" if fields else "low", classification="REVIEW" if fields else "SAFE", confidence="HIGH",
            explanation="None of this faction's known ships is in a fleet role, so the game's fleet builder makes it empty fleets (RC8-88; Batavia, "
                        "RC10P-20261226-G9). Add data/world/factions/default_ship_roles.json with the mod's own variants under combatSmall, "
                        "combatMedium, combatLarge and combatCapital, by hull size." + ("" if fields else " The faction has no fleet list of its own, "
                        "so its fleets may all be made ship by ship in code, which needs no role."),
            file=_relative(root, path), evidence=[f"faction:{data['id']}", f"known-hulls:{len(known)}"])

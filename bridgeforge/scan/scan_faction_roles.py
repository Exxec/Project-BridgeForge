"""Fleet roles: a faction whose known ships are in none, so the game builds it empty fleets (ROADMAP-3 104.49, RC8-88), and a role that
names a loadout nothing defines (104.41 a, RC8-46)."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from .scan_common import FACTION_SPECIAL_ROLE_KEYS, _relative
from .scan_content import _vanilla_faction_ids
from .scan_drone_variants import _rows
from .scan_faction_files import FACTIONS, faction_files, listed_faction_paths
from .scan_json import _wing_ids_set
from .scan_dependencies import _dependency_roots
from .scan_spec_files import spec_files
from .scan_spec_links import _json, _named_id, variant_files

ROLES = FACTIONS / "default_ship_roles.json"
WING_ENDING = "_wing"  # the game looks a role's name up as a wing by this ending alone, and then as a loadout all the same (RC8-93)
# The roles a combat fleet draws from; each of the game's combat roles falls back only to others of these.
COMBAT_ROLES = ("combat", "fastAttack", "escort", "carrier", "phase")


def _table(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _names(value: object) -> set[str]:
    return {name for name in value if isinstance(name, str)} if isinstance(value, list) else set()


def _role_variants(roles: dict) -> set[str]:
    return {variant for role, block in roles.items() if role.startswith(COMBAT_ROLES) for variant in _table(block)}


def _variant_hulls(sources: Iterable[Path], wanted: set[str]) -> set[str]:
    """The hulls of the wanted variants, a mod's after the game's. A variant is its `variantId`, not its file name: RC10's
    kite_Interceptor.variant is `kite_hegemony_Interceptor` (104.41)."""
    hulls: dict[str, str] = {}
    for source in sources:
        for path in spec_files(source, ".variant"):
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
    sources = [vanilla_core, *_dependency_roots(root, provider_roots), root]
    factions = [(path, _json(path)) for path in faction_files(root, listed_faction_paths(sources))]
    new = [(path, data) for path, data in factions if isinstance(data.get("id"), str) and data["id"] not in vanilla_ids and _table(data.get("knownShips"))]
    if not new:
        return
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


def _defined_variants(sources: Iterable[Path]) -> tuple[set[str], dict[str, str]]:
    """Every loadout id of the sources, and {file name: its id} where the two differ."""
    ids: set[str] = set()
    renamed: dict[str, str] = {}
    for source in sources:
        files = variant_files(source)
        ids |= set(files)
        renamed |= {stem: ident for ident, stem in files.items() if ident != stem}
    return ids, renamed


def _loaded_factions(root: Path, below: Iterable[Path]) -> list[Path]:
    """The mod's .faction files the game reads: those a factions.csv lists, its own or that of the game or a dependency whose file it
    lays over. Foundation of Borken keeps an unlisted copy whose loadouts are gone."""
    listed = listed_faction_paths([root, *below])
    return [path for path in faction_files(root, listed) if path.relative_to(root).as_posix().lower() in listed]


def _role_names(root: Path, below: list[Path], wings: set[str]) -> dict[str, list[tuple[Path, str]]]:
    """{name: [(file, role)]} of every name the mod's fleet roles hold. `wings`: those of the mod and the game. One of them written
    without `_wing` in a .faction is left to shiproles-wing-id, which knows no others."""
    tables = [(root / ROLES, _json(root / ROLES)), *((path, _table(_json(path).get("shipRoles"))) for path in _loaded_factions(root, below))]
    named: dict[str, list[tuple[Path, str]]] = {}
    for path, roles in tables:
        for role, block in roles.items():
            for name in _table(block) if role not in FACTION_SPECIAL_ROLE_KEYS else ():
                if name not in FACTION_SPECIAL_ROLE_KEYS and (path.name == ROLES.name or name not in wings or name.endswith(WING_ENDING)):
                    named.setdefault(name, []).append((path, role))
    return named


def _scan_role_variants(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """Every loadout or wing a role names is looked up while the game starts (RC8-46). Thule Legacy and AI War list
    kite_Interceptor, which RC10 calls kite_hegemony_Interceptor (RC10M-20261226-G8)."""
    if vanilla_core is None or not (root / FACTIONS).is_dir():
        return
    below = [vanilla_core, *_dependency_roots(root, provider_roots)]
    sources = [*below, root]
    wings = set().union(*(_wing_ids_set(source / "data" / "hulls" / "wing_data.csv") for source in sources))
    named = _role_names(root, below, set().union(*(_wing_ids_set(source / "data" / "hulls" / "wing_data.csv") for source in (root, vanilla_core))))
    if not named:
        return
    ids, renamed = _defined_variants(sources)
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    for name in sorted(named):
        if name in ids and (name in wings or not name.endswith(WING_ENDING)):
            continue
        places = named[name]
        if name.endswith(WING_ENDING) and name in wings:  # in a .faction that is shiproles-wing-id
            places = [place for place in places if place[0].name == ROLES.name]
        if places:
            _report_role_name(root, result, name, places, renamed.get(name), wings, declares)


def _report_role_name(root: Path, result: ScanResult, name: str, places: list[tuple[Path, str]], now: str | None, wings: set[str], declares: bool) -> None:
    wing = name.endswith(WING_ENDING)
    bare = name.endswith("_Hull")  # the game makes such a loadout of a hull itself; whether a role finds it is unproven
    stops = (f"names the fighter wing '{name}'. The game asks for the hull of the loadout so called, which there is none of, and stops at start-up "
             "(RC8-93, seen in the game 2027-01-02). Name the loadout in the `variant` column of the wing's row instead." if wing and name in wings else
             f"names the fighter wing '{name}', which no wing_data.csv defines. The game stops at start-up with 'Fighter wing spec [{name}] not "
             "found' (RC8-93; read from the game's code, not seen in a run)." if wing else
             f"names the loadout '{name}', which nothing defines. The game stops at start-up with 'Ship hull variant [{name}] not "
             "found!' (RC8-46; Thule Legacy, RC10M-20261226-G8).")
    result.add(
        id="ship-role-variant-missing", category="factions", severity="critical", classification="REVIEW", confidence="MEDIUM" if declares or bare or wing and name not in wings else "HIGH",
        explanation=f"A fleet role {stops}" + (f" The file {name}.variant now defines '{now}'; name that instead." if now else "")
                    + (" A wing has this name, but the game looks a name up as a wing only when it ends in `_wing` (RC8-93)." if name in wings and not wing else "")
                    + (" The game makes a bare-hull loadout of this form for a hull; whether a role finds it is not proven." if bare else "")
                    + (" A declared dependency may define it; confirm." if declares and not (wing and name in wings) else ""),
        file=_relative(root, places[0][0]),
        evidence=[f"{'wing' if wing else 'variant'}:{name}", *first_items([f"role:{_relative(root, path)}:{role}" for path, role in places], 5)])


# The keys of a `factionDoctrine` since 0.9; a block that has them was written for today's game and only carries the old name.
PRESENT_DOCTRINE = {"warships", "carriers", "phaseShips", "officerQuality", "shipQuality", "numShips", "shipSize", "aggression"}


def _scan_old_doctrine(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """A faction's `doctrine` block is not read any more, only `factionDoctrine` is (RC8-92; ROADMAP-3 104.62, The Nomads)."""
    if vanilla_core is None or not (root / FACTIONS).is_dir():
        return
    below = [vanilla_core, *_dependency_roots(root, provider_roots)]
    for path in _loaded_factions(root, below):
        data = _json(path)
        old = _table(data.get("doctrine"))
        if not old or "factionDoctrine" in data or any("factionDoctrine" in _json(source / path.relative_to(root)) for source in below):
            continue
        present = sorted(PRESENT_DOCTRINE & set(old))
        result.add(
            id="faction-doctrine-not-read", category="factions", severity="medium" if present else "low",
            classification="REVIEW" if present else "SAFE", confidence="HIGH",
            explanation="This faction describes its fleets in a block named 'doctrine', which the game no longer reads: it builds the doctrine from "
                        "'factionDoctrine' alone and otherwise keeps its built-in one, without a message (RC8-92). "
                        + ("The block has today's keys, so renaming it applies them." if present else
                           "The block has the keys of 0.8 and earlier, so a factionDoctrine has to be written: warships, carriers, phaseShips, "
                           "officerQuality, shipQuality, numShips, shipSize and aggression."),
            file=_relative(root, path), evidence=[f"faction:{data.get('id') or path.stem}", *(f"key:{key}" for key in present)])

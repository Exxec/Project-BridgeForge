"""What the game asks of a mod's player.faction and event limits, some of it new in 0.98.5a (ROADMAP-3 item 104.23).

The New Game portrait lists are new (RC8-75), and so is one of the fleets the player respawns with (RC8-76); a raised vanilla
minimum can pass a mod's own maximum (RC8-77). Ironclads hit the first and the last
live (RC10LV-G38I/G38J-0985a-20261222). Every check compares with the target core's own files, so a target without the new
lists reports nothing. A file this reader cannot read gives no finding here: other checks report it."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_json import _load_lenient_json_file

PLAYER_FACTION = "data/world/factions/player.faction"
SETTINGS = "data/config/settings.json"
GENDERS = ("male", "female")
# The whole-number limits BaseEventManager.updateMax takes nextInt(max - min + 1) of (javap of RC10's subclasses, 2026-12-22).
LIMIT_PAIRS = tuple((f"min{name}", f"max{name}") for name in ("PersonBounties", "SystemBounties", "PirateBases", "LPBases", "GenericMissions"))


def _object(path: Path) -> dict | None:
    """The JSON object in `path`: {} when there is no file, None when it cannot be read."""
    if not path.is_file():
        return {}
    data = _load_lenient_json_file(path)
    return data if isinstance(data, dict) else None


def _part(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _replaces_player_faction(root: Path) -> bool:
    from ..conversion_checks import replace_list

    return PLAYER_FACTION in replace_list(root)


def new_game_portrait_gaps(root: Path, core: Path) -> tuple[list[str], list[str]]:
    """(genders whose New Game list would be empty, genders with standard portraits New Game does not offer). The first needs a
    mod that replaces player.faction; one that merges into it keeps the game's lists."""
    vanilla, mod = _object(core / PLAYER_FACTION), _object(root / PLAYER_FACTION)
    if not vanilla or not mod:
        return [], []
    offered, mine = _part(vanilla, "portraits"), _part(mod, "portraits")
    wanted = [gender for gender in GENDERS if offered.get(f"player_{gender}")]
    if _replaces_player_faction(root):
        return [gender for gender in wanted if not mine.get(f"player_{gender}")], []
    return [], [gender for gender in wanted if f"player_{gender}" not in mine
                and any(portrait not in offered[f"player_{gender}"] for portrait in mine.get(f"standard_{gender}") or [])]


def missing_respawn_fleets(root: Path, core: Path) -> list[str]:
    """The fleets the game respawns the player with that the player faction lacks once this mod is loaded."""
    vanilla, mod = _object(core / PLAYER_FACTION), _object(root / PLAYER_FACTION)
    core_settings, settings = _object(core / SETTINGS), _object(root / SETTINGS)
    if vanilla is None or mod is None or core_settings is None or settings is None:
        return []
    replaces = bool(mod) and _replaces_player_faction(root)
    if not replaces and "ext_respawnFleetId" not in settings:
        return []
    extended = {**core_settings, **settings}.get("ext_respawnFleetId")
    known = _part(vanilla, "fleetCompositions")
    wanted = [fleet for fleet in ("shuttle", "shuttle_easy") if fleet in known]
    if isinstance(extended, str) and "ext_respawnFleetId" in core_settings and extended not in wanted:
        wanted.append(extended)
    present = {**({} if replaces else known), **_part(mod, "fleetCompositions")}
    return [fleet for fleet in wanted if fleet not in present]


def limits_reversed(root: Path, core: Path) -> list[tuple[str, int, str, int]]:
    """(minimum key, its value, maximum key, its value) for each pair the mod touches whose minimum ends up above its maximum. The
    game reads whole numbers (getInt)."""
    mine, vanilla = _object(root / SETTINGS), _object(core / SETTINGS)
    found: list[tuple[str, int, str, int]] = []
    if not mine or not vanilla:
        return found
    for low, high in LIMIT_PAIRS:
        values = [mine.get(key, vanilla.get(key)) for key in (low, high)]
        numbers = [int(value) for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
        if len(numbers) == 2 and (low in mine or high in mine) and numbers[0] > numbers[1]:
            found.append((low, numbers[0], high, numbers[1]))
    return found


def _scan_player_faction(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    if vanilla_core is None or not (Path(vanilla_core) / PLAYER_FACTION).is_file():
        return
    core = Path(vanilla_core)
    empty, not_offered = new_game_portrait_gaps(root, core)
    if empty:
        result.add(id="player-new-game-portraits-missing", category="factions", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="This mod replaces player.faction, and its copy has no New Game portraits for the listed genders. The game picks "
                               "a gender at random when the New Game panel opens, then a portrait from portraits.player_male or player_female, and "
                               "stops if that list is empty (RC8-75, Ironclads). Add the lists; the standard ones can be copied.",
                   file=PLAYER_FACTION, evidence=[f"empty:player_{gender}" for gender in empty])
    if not_offered:
        result.add(id="player-portraits-not-at-new-game", category="factions", severity="low", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="This mod adds player portraits only to the standard lists, some of them not in the game's own New Game lists. 0.98a offered those at New Game; 0.98.5a offers only "
                               "portraits.player_male and player_female (RC8-75), so those portraits are not in the New Game picker. Nothing "
                               "crashes. Copy the standard lists to the player ones to offer them again.",
                   file=PLAYER_FACTION, evidence=[f"not-offered:standard_{gender}" for gender in not_offered])
    fleets = missing_respawn_fleets(root, core)
    if fleets:
        result.add(id="player-respawn-fleet-missing", category="factions", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="With this mod the player faction's fleetCompositions lacks a fleet the game respawns the player with after the "
                               "whole fleet is lost (shuttle, shuttle_easy on Easy, settings.json's ext_respawnFleetId in Extended mode). The "
                               "game then stops with 'Fleet id [..] not found' (RC8-76, read from the game's code).",
                   file=PLAYER_FACTION if _replaces_player_faction(root) else SETTINGS, evidence=[f"fleet:{fleet}" for fleet in fleets])
    for low, low_value, high, high_value in limits_reversed(root, core):
        result.add(id="event-minimum-above-maximum", category="config", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation=f"With this file {low} is {low_value} and {high} is {high_value}: the minimum is above the maximum, and New Game "
                               "stops with 'bound must be positive' (RC8-77, Ironclads). A key the mod does not set keeps the game's value, which "
                               "0.98.5a raised for bounties. Set both keys.",
                   file=SETTINGS, evidence=[f"{low}:{low_value}", f"{high}:{high_value}"])

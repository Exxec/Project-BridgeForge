"""What 0.98.5a newly asks of a mod's player.faction and bounty settings (ROADMAP-3 item 104.23).

All three stopped or silently changed a mod that ran on 0.98a: the New Game portrait lists (RC8-75), the fleets the player
respawns with (RC8-76), and a bounty minimum raised above a mod's own maximum (RC8-77). Ironclads hit the first and the last
live (RC10LV-G38I/G38J-0985a-20261222). Every check compares with the target core's own files, so a target without the new
lists reports nothing."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_json import _load_lenient_json_file

PLAYER_FACTION = "data/world/factions/player.faction"
SETTINGS = "data/config/settings.json"
CRASH, NOT_OFFERED = "player-new-game-portraits-missing", "player-portraits-not-at-new-game"
RESPAWN, BOUNTIES = "player-respawn-fleet-missing", "bounty-minimum-above-maximum"
GENDERS = ("male", "female")
BOUNTY_PAIRS = (("minPersonBounties", "maxPersonBounties"), ("minSystemBounties", "maxSystemBounties"))  # BaseEventManager's readers


def _object(path: Path) -> dict:
    data = _load_lenient_json_file(path)
    return data if isinstance(data, dict) else {}


def _part(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _replaces_player_faction(root: Path) -> bool:
    from ..conversion_checks import replace_list

    return PLAYER_FACTION in replace_list(root)


def new_game_portrait_gaps(root: Path, core: Path) -> tuple[list[str], list[str]]:
    """(genders whose New Game list would be empty, genders whose standard portraits New Game does not offer). The first needs a
    mod that replaces player.faction; one that merges into it keeps the game's lists."""
    if not (root / PLAYER_FACTION).is_file():
        return [], []
    offered = _part(_object(core / PLAYER_FACTION), "portraits")
    mine = _part(_object(root / PLAYER_FACTION), "portraits")
    wanted = [gender for gender in GENDERS if offered.get(f"player_{gender}")]
    if _replaces_player_faction(root):
        return [gender for gender in wanted if not mine.get(f"player_{gender}")], []
    return [], [gender for gender in wanted if mine.get(f"standard_{gender}") and f"player_{gender}" not in mine]


def missing_respawn_fleets(root: Path, core: Path) -> list[str]:
    """The fleets the game respawns the player with that a replacing player.faction lacks."""
    if not (root / PLAYER_FACTION).is_file() or not _replaces_player_faction(root):
        return []
    settings = {**_object(core / SETTINGS), **_object(root / SETTINGS)}
    wanted = ["shuttle", "shuttle_easy", settings.get("ext_respawnFleetId")]
    vanilla = _part(_object(core / PLAYER_FACTION), "fleetCompositions")
    mine = _part(_object(root / PLAYER_FACTION), "fleetCompositions")
    known = {*vanilla, *([wanted[2]] if isinstance(wanted[2], str) else [])}
    return [fleet for fleet in wanted if fleet in known and fleet not in mine]


def bounty_limits_reversed(root: Path, core: Path) -> list[tuple[str, float, str, float]]:
    """(minimum key, its value, maximum key, its value) for each pair the mod touches whose minimum ends up above its maximum."""
    mine, vanilla = _object(root / SETTINGS), _object(core / SETTINGS)
    found = []
    for low, high in BOUNTY_PAIRS:
        values = [mine.get(key, vanilla.get(key)) for key in (low, high)]
        numbers = all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values)
        if numbers and (low in mine or high in mine) and values[0] > values[1]:
            found.append((low, values[0], high, values[1]))
    return found


def _scan_player_faction(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    if vanilla_core is None or not (Path(vanilla_core) / PLAYER_FACTION).is_file():
        return
    core = Path(vanilla_core)
    empty, not_offered = new_game_portrait_gaps(root, core)
    if empty:
        result.add(id="player-new-game-portraits-missing", category="factions", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="This mod replaces player.faction, and its copy has no New Game portraits for the listed genders. The game picks "
                               "one at random from portraits.player_male or player_female when the New Game panel opens and stops on an empty list "
                               "(RC8-75, Ironclads). Add the lists; the standard ones can be copied.",
                   file=PLAYER_FACTION, evidence=[f"empty:player_{gender}" for gender in empty])
    if not_offered:
        result.add(id="player-portraits-not-at-new-game", category="factions", severity="low", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="This mod adds player portraits only to the standard lists. 0.98a offered those at New Game; 0.98.5a offers only "
                               "portraits.player_male and player_female (RC8-75), so these portraits are not in the New Game picker. Nothing "
                               "crashes. Copy the standard lists to the player ones to offer them again.",
                   file=PLAYER_FACTION, evidence=[f"not-offered:standard_{gender}" for gender in not_offered])
    fleets = missing_respawn_fleets(root, core)
    if fleets:
        result.add(id="player-respawn-fleet-missing", category="factions", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation="This mod replaces player.faction, and its fleetCompositions lacks a fleet the game respawns the player with after "
                               "the whole fleet is lost (shuttle, shuttle_easy on Easy, settings.json's ext_respawnFleetId in Extended mode). The "
                               "game then stops with 'Fleet id [..] not found' (RC8-76, read from the game's code).",
                   file=PLAYER_FACTION, evidence=[f"fleet:{fleet}" for fleet in fleets])
    for low, low_value, high, high_value in bounty_limits_reversed(root, core):
        result.add(id="bounty-minimum-above-maximum", category="config", severity="high", classification="REVIEW", confidence="DETERMINISTIC",
                   explanation=f"With this file {low} is {low_value:g} and {high} is {high_value:g}: the minimum is above the maximum, and New Game "
                               "stops with 'bound must be positive' (RC8-77, Ironclads). A key the mod does not set keeps the game's value, which "
                               "0.98.5a raised. Set both keys.",
                   file=SETTINGS, evidence=[f"{low}:{low_value:g}", f"{high}:{high_value:g}"])

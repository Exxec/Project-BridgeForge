"""A faction's commanderSkills or officerSkills naming a skill the game does not register (ROADMAP-3 104.20, RC8-72)."""
from __future__ import annotations

import json
from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_faction_files import _loaded_faction_paths, dependencies_seen, faction_files
from .scan_json import _parse_json, _read_csv_rows_lenient
from .scan_references import _dependency_roots
from .scan_ships import _unregistered_skill_ids

FINDING = "faction-commander-skill-unregistered"
SKILL_LISTS = ("commanderSkills", "officerSkills")
_SKILL_DATA = Path("data") / "characters" / "skills" / "skill_data.csv"
# The one id CoreLifecyclePluginImpl.verifyFactionData takes out of commanderSkills instead of stopping the game.
FORGIVEN_SKILL = "fighter_doctrine"
# FleetFactoryV3.addCommanderSkills gives a commander one skill from level commanderLevelForOneSkill (4) and two from
# commanderLevelForTwoSkills (6), RC10 settings.json: never a third.
MOST_COMMANDER_SKILLS = 2


def _rows(root: Path) -> list[dict]:
    return [r for r in _read_csv_rows_lenient(root / _SKILL_DATA) or [] if (r.get("id") or "").strip() and not r["id"].strip().startswith("#")]


def _doctrine(path: Path) -> dict:
    """The file's factionDoctrine block, or {}. A stray non-UTF-8 byte (`data-file-not-utf8`) does not hide the list."""
    try:
        data = _parse_json(path.read_bytes().decode("utf-8-sig", errors="replace"))[0]
    except (OSError, json.JSONDecodeError):
        return {}
    doctrine = data.get("factionDoctrine") if isinstance(data, dict) else None
    return doctrine if isinstance(doctrine, dict) else {}


def _commander_can_take(skill: str, listed: list[str], doctrine: dict, vanilla_file: Path, player_only: set[str]) -> bool:
    """A new fleet's commander can be given `skill` before the load check has taken it out of the list. An absent shuffle
    probability is 0 (FactionDoctrine reads it with optDouble); a file over a vanilla faction is merged with vanilla's, so
    its order is not known here."""
    if vanilla_file.is_file():
        return True
    try:
        shuffled = float(doctrine.get("commanderSkillsShuffleProbability") or 0) > 0
    except (TypeError, ValueError):
        shuffled = True
    return shuffled or skill in [s for s in listed if s not in player_only][:MOST_COMMANDER_SKILLS]


def unregistered_faction_skills(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None = None, *,
                                unlisted: bool = False) -> dict[Path, dict[str, dict[str, bool]]]:
    """{faction file: {"commanderSkills" or "officerSkills": {unregistered id: does it stop the game}}} for the factions the
    game loads. An id the core does not know at all counts only when every declared dependency was looked at, since a mod
    this one needs may register it (Sephira Conclave's `bbplus_sephira_ops`). `unlisted` adds the files no visible factions.csv
    names when a declared dependency is not visible, since its table may name them.

    Only `factionDoctrine` counts: RC10's SpecStore builds the FactionDoctrine from that block, while an old `doctrine` block
    goes to the ship roles alone, so a list there is never read (javap 2026-12-22; The Nomads)."""
    if vanilla_core is None or not (Path(vanilla_core) / _SKILL_DATA).is_file():
        return {}
    core, dependencies = Path(vanilla_core), _dependency_roots(root, provider_roots)
    rows = [r for source in (core, root, *dependencies) for r in _rows(source)]
    registered = {r["id"].strip() for r in rows}
    player_only = {r["id"].strip() for r in rows if "player_only" in {t.strip() for t in (r.get("tags") or "").split(",")}}
    known, all_seen = _unregistered_skill_ids(core), dependencies_seen(root, dependencies)
    loaded = _loaded_faction_paths(root, core, dependencies)
    found: dict[Path, dict[str, dict[str, bool]]] = {}
    for path in faction_files(root, loaded):
        relative = path.relative_to(root)
        if loaded is not None and relative.as_posix().lower() not in loaded and (all_seen or not unlisted):
            continue
        doctrine = _doctrine(path)
        for key in SKILL_LISTS:
            listed = [s for s in doctrine.get(key) or [] if isinstance(s, str)] if isinstance(doctrine.get(key), list) else []
            bad = {s: True for s in listed if s not in registered and (s in known or all_seen)}
            if key == "commanderSkills" and FORGIVEN_SKILL in bad:
                bad[FORGIVEN_SKILL] = _commander_can_take(FORGIVEN_SKILL, listed, doctrine, core / relative, player_only)
            if bad:
                found.setdefault(path, {})[key] = bad
    return found


def _scan_faction_skills(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    listed = _loaded_faction_paths(root, vanilla_core, _dependency_roots(root, provider_roots)) or set()
    for path, lists in unregistered_faction_skills(root, vanilla_core, provider_roots, unlisted=True).items():
        read = path.relative_to(root).as_posix().lower() in listed
        stops = any(fatal for skills in lists.values() for fatal in skills.values())
        result.add(
            id="faction-commander-skill-unregistered", category="factions", severity="high" if stops else "low", classification="REVIEW",
            confidence="DETERMINISTIC" if read else "LOW",
            explanation="This faction's commanderSkills or officerSkills lists a skill the game does not register (its skill_data.csv row is "
                        "commented out or gone). When a game loads, CoreLifecyclePluginImpl.verifyFactionData stops with 'Commander skill with "
                        "id [..] not found for faction [..]' (or 'Officer skill ..'). It only takes fighter_doctrine out of commanderSkills "
                        "quietly, but a New Game builds fleets first, and a commander given it is a NullPointerException in "
                        "SkillSpec.isAptitudeEffect (Hiigaran Descendants, RC10LV-G34-0985a-20261221). "
                        + ("Remove the entry." if stops else "Here fighter_doctrine comes after the two skills a commander can take and the list "
                           "is not shuffled, so the game drops it unused; removing the entry is only tidier.")
                        + ("" if read else " No factions.csv this scan can see lists the faction; a declared dependency it cannot see may."),
            file=_relative(root, path),
            evidence=[f"{key}:{skill}" for key, skills in lists.items() for skill in skills])

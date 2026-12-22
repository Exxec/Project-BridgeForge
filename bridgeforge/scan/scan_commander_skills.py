"""A faction's `factionDoctrine.commanderSkills` naming a skill the game does not register (ROADMAP-3 104.20)."""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative
from .scan_json import _load_lenient_json_file, _read_csv_rows_lenient
from .scan_ships import _unregistered_skill_ids

FINDING = "faction-commander-skill-unregistered"
_SKILL_DATA = Path("data") / "characters" / "skills" / "skill_data.csv"
# FleetFactoryV3.addCommanderSkills gives a commander one skill from level commanderLevelForOneSkill (4) and two from
# commanderLevelForTwoSkills (6), RC10 settings.json: never a third.
MOST_COMMANDER_SKILLS = 2


def _rows(root: Path) -> list[dict]:
    return [r for r in _read_csv_rows_lenient(root / _SKILL_DATA) or [] if (r.get("id") or "").strip() and not r["id"].strip().startswith("#")]


def unregistered_commander_skills(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | tuple = ()) -> dict[Path, dict]:
    """{faction file: {"skills": [the unregistered ids it lists], "reachable": bool}}.

    Only a skill the core knows and leaves out of play is reported (`_unregistered_skill_ids`): an id nobody knows may come
    from a mod this one needs (Sephira Conclave's `bbplus_sephira_ops`). `reachable`: a commander can take the skill, because
    it is among the first MOST_COMMANDER_SKILLS once `player_only` skills are dropped, or because the list is shuffled.
    Only `factionDoctrine` counts: RC10's SpecStore builds the FactionDoctrine from that block, while an old `doctrine` block
    goes to the ship roles alone, so a commanderSkills list there is never read (javap 2026-12-22; The Nomads)."""
    bad = _unregistered_skill_ids(vanilla_core)
    for source in (root, *provider_roots):
        bad -= {r["id"].strip() for r in _rows(Path(source))}
    if not bad or vanilla_core is None:
        return {}
    player_only = {r["id"].strip() for source in (Path(vanilla_core), root) for r in _rows(source)
                   if "player_only" in {t.strip() for t in (r.get("tags") or "").split(",")}}
    found: dict[Path, dict] = {}
    for path in sorted((root / "data" / "world" / "factions").glob("*.faction")):
        data = _load_lenient_json_file(path)
        doctrine = data.get("factionDoctrine") if isinstance(data, dict) else None
        listed = doctrine.get("commanderSkills") if isinstance(doctrine, dict) else None
        if not isinstance(listed, list):
            continue
        skills = [s for s in listed if isinstance(s, str) and s in bad]
        if not skills:
            continue
        taken = [s for s in listed if s not in player_only][:MOST_COMMANDER_SKILLS]
        shuffle = doctrine.get("commanderSkillsShuffleProbability")
        found[path] = {"skills": skills, "reachable": any(s in taken for s in skills) or not isinstance(shuffle, (int, float)) or shuffle > 0}
    return found


def _scan_commander_skills(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | tuple = ()) -> None:
    for path, hit in unregistered_commander_skills(root, vanilla_core, provider_roots).items():
        reach = ("A commander takes the first one or two skills of the list (levels 4 and 6), and this one can be among them."
                 if hit["reachable"] else
                 "Commanders take only the first one or two skills of the list and it is not shuffled, so this one is never reached today.")
        result.add(
            id="faction-commander-skill-unregistered", category="factions", severity="high" if hit["reachable"] else "low", classification="REVIEW", confidence="DETERMINISTIC",
            explanation="This faction's commanderSkills lists a skill the game does not register (its skill_data.csv row is commented out "
                        "or gone). FleetFactoryV3.addCommanderSkills gives it to a fleet commander without checking, and the game stops "
                        "with a NullPointerException in SkillSpec.isAptitudeEffect (Hiigaran Descendants, RC10LV-G34-0985a-20261221). "
                        + reach + " Remove the entry.",
            file=_relative(root, path), evidence=[f"skill:{s}" for s in hit["skills"]])

"""`probe-group followup`: the next battle to play for a changed weapon, ship system or ship that a run did not show working (ROADMAP-3 109.1).

`fix-coverage` says what a run's log shows. This turns each changed item into the events that would show it, and drops those the run already had:

- a ship system: switched on, and seen to end (FSF ExtendPack's crash came in the first frame after the end);
- a weapon: fired;
- a hull or loadout: in a battle;
- a class: the same for every ship system whose `statsScript` it is, and firing for a weapon that names it.

For what is left it plans up to `attempts` battles: every ship that carries the item, a few others of the mod chosen by the seed, and more time
in each attempt. The seed decides the company only: the game's own AI and physics have no seed, so the same plan can play out differently. No two
attempts are the same battle. What no battle can show (a hull mod's code, a class nothing names, a system too short to see, an item on no ship) goes to a person, with the reason.

It launches nothing and writes no rig file; 109.2 runs the plan.
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
import re
from pathlib import Path

from .fix_coverage import FOUGHT, USED, FixCoverageError, _Log, _mod_id, _Ships, coverage
from .fix_coverage import _not_the_run as not_the_run
from .fix_coverage import not_staged
from ..scan.scan_class_references import game_class_references

START, END, FIRE, DEPLOY = "start", "end", "fire", "deploy"
DONE, STARTED_ONLY, NOT_SEEN = "DONE", "STARTED_ONLY", "NOT_SEEN"
ATTEMPTS = 3
COMPANY = 6  # other ships per attempt, so the ones under test have something to fight
LONGEST = 300.0  # seconds; live.rig_config.battle_extra makes the harness wait as long
BATTLE_KEYS = ("variants", "extra_loadouts", "combat_seconds")  # the part of the probe's config a planned battle replaces
Loadout = tuple[str, str]  # hull, variant
_MISSION = re.compile(r"data\.missions\.(\w+)\.MissionDefinition")


def _reach(kind: str, ident: str, ships: _Ships) -> list[tuple[str, str]]:
    """The (kind, id) a battle must show for this item to be shown; a class stands for what runs it."""
    if kind != "class":
        return [(kind, ident)] if kind in ("system", "weapon", "hull", "variant") else []
    users = sorted(set(ships.users_of(ident)))
    return [(k, u) for k, u in users if k == "weapon" or (k == "system" and ships.stats_script(u) == ident)]


def _state(kind: str, ident: str, log: _Log, ships: _Ships) -> tuple[str, list[str]]:
    """How far the run got with it, and the events still to be seen."""
    if kind == "system":
        started, ended = log.systems.get(ident, (0, 0))
        return (DONE, []) if ended else (STARTED_ONLY, [END]) if started else (NOT_SEEN, [START, END])
    if kind == "weapon":
        return (DONE, []) if ident in log.fired else (NOT_SEEN, [FIRE])
    fought = ident in (ships.hulls if kind == "hull" else ships.variants)
    return (DONE, []) if fought else (NOT_SEEN, [DEPLOY])


def _carries(ships: _Ships, hull: str, variant: str) -> dict[str, set[str]]:
    """What this one ship brings into a battle: its loadout, its modules and the fighters of its wings."""
    one = copy.copy(ships)
    one.carried = {kind: set() for kind in ships.carried}
    modules = one._modules(variant)
    for loadout in sorted({variant} | modules):
        one._loadout(loadout)
        one._hull(one._hull_of(loadout) or hull)
    for wing in sorted(one.carried["wing"]):
        one._fighter(wing)
    one.carried["variant"] |= {variant} | modules
    one.carried["hull"] |= {hull} | {one._hull_of(module) for module in modules}
    return one.carried


def _fleet(config: dict, ships: _Ships) -> tuple[list[Loadout], list[Loadout]]:
    """The loadouts the probe already deploys, and the mod's others on the same hulls: a hull's carrier may be a loadout the plan does not use."""
    planned = sorted((str(h), str(v)) for h, v in (config.get("variants") or {}).items())
    planned += sorted((str(h), str(v)) for v, h in (config.get("extra_loadouts") or {}).items())
    planned = [(h, v) for h, v in planned if h in ships.hull_files or v in ships.loadouts]  # the run's group may hold other mods' ships
    hulls = {hull for hull, _variant in planned}
    others = sorted((ships._hull_of(v), v) for v in ships.loadouts if ships._hull_of(v) in hulls)
    return planned, [loadout for loadout in others if loadout not in planned]


def _fingerprint(battle: dict) -> str:
    return hashlib.sha256(json.dumps(battle, sort_keys=True).encode()).hexdigest()[:16]


def _battle(focus: list[Loadout], company: list[Loadout], seed: int, seconds: float) -> dict:
    """The part of the probe's config that decides a battle. One loadout per hull is `variants`; a second one on the same hull is an extra loadout."""
    chosen = random.Random(seed).sample(company, min(COMPANY, len(company)))  # noqa: S311 - a choice to repeat, not a secret
    variants: dict[str, str] = {}
    extra: dict[str, str] = {}
    for hull, variant in [*focus, *sorted(chosen)]:
        if variants.setdefault(hull, variant) != variant:
            extra[variant] = hull
    battle = {"variants": variants, "extra_loadouts": extra, "combat_seconds": seconds}
    return {"seed": seed, **battle, "fingerprint": _fingerprint(battle)}


def _why_not(kind: str, ident: str, named: dict[str, str]) -> str:
    """`named`: {class: the data file that names it}, so a person knows what to play."""
    if kind == "hullmod":
        return "the log does not show a hull mod working"
    if kind == "wing":
        return "the log does not name the fighters that flew"
    if mission := _MISSION.fullmatch(ident):
        return f"play the mission {mission.group(1)} from the mission list: nothing else runs it"
    if ident in named:
        return f"{named[ident]} names it, which no battle of the probe is known to show"
    return "no ship system runs it, and no weapon or other data names it, so no battle is known to reach it"


def plan(workspace: Path, log_text: str, config: dict, *, seed: int = 1, attempts: int = ATTEMPTS) -> dict:
    """{"state", "targets", "human", "attempts"}: what the run left open, and the battles that could show it. Deterministic for the same inputs."""
    working = Path(workspace) / "working"
    found = coverage(workspace, log_text, config)
    log = _Log(log_text, config, _mod_id(working))
    ships = _Ships(working, config, log)
    planned, others = _fleet(config, ships)
    carried = {loadout: _carries(ships, *loadout) for loadout in [*planned, *others]}
    named = {name: file for file, _field, name in game_class_references(working)}
    targets: dict[tuple[str, str], dict] = {}
    human: list[dict] = []
    items: list[dict] = []
    for row in found["items"]:
        if row["text_only"]:
            continue
        item = f"{row['kind']} {row['id']}"
        reach = _reach(row["kind"], row["id"], ships)
        # `shown`: this log shows the change itself, not only what runs it (never so for an inner class, or a class a weapon names).
        items.append({"item": item, "reach": [list(pair) for pair in reach], "shown": row["evidence"] in (FOUGHT, USED), "why": row["why"]})
        if not reach:
            human.append({"item": item, "why": _why_not(row["kind"], row["id"], named)})
        for kind, ident in reach:
            target = targets.setdefault((kind, ident), {"kind": kind, "id": ident, "for": []})
            target["for"].append(item)
        if reach and row["evidence"] not in (FOUGHT, USED) and all(_state(kind, ident, log, ships)[0] == DONE for kind, ident in reach):
            human.append({"item": item, "why": row["why"]})  # what runs it was seen, and still not this change (an inner class)
    focus: set[Loadout] = set()
    for (kind, ident), target in sorted(targets.items()):
        state, needs = _state(kind, ident, log, ships)
        target |= {"state": state, "needs": needs, "ships": []}
        if not needs:
            continue
        if kind == "system" and (blind := ships.unseen(ident)):
            human.append({"item": f"{kind} {ident}", "why": blind})
            if blind.startswith("it starts and ends"):
                target["needs"] = []
                continue
        # Those the probe deploys anyway first; a loadout it does not use only when none of them carries it.
        on = [loadout for loadout in planned if ident in carried[loadout][kind]] or [loadout for loadout in others if ident in carried[loadout][kind]]
        target["ships"] = [f"{hull} as {variant}" for hull, variant in on]
        if on:
            focus |= set(on)
        else:
            target["needs"] = []
            human.append({"item": f"{kind} {ident}", "why": "no ship of the mod that the probe can deploy carries it"})
    open_targets = [target for target in targets.values() if target["needs"]]
    seconds = float(config.get("combat_seconds") or 60.0)
    company = [loadout for loadout in planned if loadout not in focus]
    battles: list[dict] = []
    for number in range(attempts if open_targets else 0):
        battle = _battle(sorted(focus), company, seed + number, max(seconds, min(LONGEST, seconds * (number + 2))))
        if battle["fingerprint"] not in {old["fingerprint"] for old in battles}:
            battles.append(battle)
    state = "PLANNED" if battles else "NEEDS_HUMAN" if human else "COMPLETE"
    return {"schema_version": 1, "mode": "BATTLE_FOLLOWUP", "workspace": Path(workspace).name, "state": state, "attempt_limit": attempts,
            "targets": [target for _key, target in sorted(targets.items())], "items": items, "human": human, "attempts": battles}


def followup(workspace: Path, rig: Path, test_id: str, *, seed: int = 1, attempts: int = ATTEMPTS) -> dict:
    """`plan` for one run on the rig. A run of other files than the workspace holds now is refused: its gaps are not this version's."""
    from bridgeforge import run_manifest

    workspace, rig = Path(workspace).expanduser().resolve(), Path(rig).expanduser().resolve()
    if attempts < 1:
        raise FixCoverageError("at least one attempt is needed")
    if not _mod_id(workspace / "working"):
        raise FixCoverageError(f"{workspace} has no working copy with a mod id")
    data = run_manifest.run_inputs(rig, test_id)["config"]
    manifest = run_manifest.read_manifest(rig, test_id)
    if changed := not_the_run(workspace, manifest) or not_staged(workspace, rig, manifest):
        raise FixCoverageError(f"{test_id}: {changed}; play the usual run first")
    log = rig / "logs" / f"{test_id}.stdout.log"
    if not log.is_file():
        raise FixCoverageError(f"no log {log}")
    text = log.read_text(encoding="utf-8", errors="replace")
    return {**plan(workspace, text, json.loads(data.decode("utf-8")), seed=seed, attempts=attempts), "test_id": test_id, "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest()}


def plan_lines(result: dict) -> list[str]:
    lines = [f"{result['workspace']} after {result.get('test_id', 'the run')}: {result['state']}"]
    for target in result["targets"]:
        if target["state"] == DONE:
            lines.append(f"  done   {target['kind']} {target['id']}: left alone")
        elif target["needs"]:
            shown = {STARTED_ONLY: "it started and was never seen to end", NOT_SEEN: "not seen in use" if target["kind"] in ("system", "weapon") else "in no battle"}[target["state"]]
            lines.append(f"  needs  {target['kind']} {target['id']} ({', '.join(target['needs'])}): {shown}; on {', '.join(target['ships'][:4])}{' and more' if len(target['ships']) > 4 else ''}")
    for number, battle in enumerate(result["attempts"], 1):
        lines.append(f"  battle {number} of at most {result['attempt_limit']}: seed {battle['seed']}, {battle['combat_seconds']:.0f} s, {len(battle['variants']) + len(battle['extra_loadouts'])} ships, {battle['fingerprint']}")
    lines += [f"  person {row['item']}: {row['why']}" for row in result["human"]]
    return lines


__all__ = ["followup", "plan", "plan_lines"]

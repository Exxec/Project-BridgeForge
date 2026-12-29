"""Capacity-overage evidence (ROADMAP item 57): install the rig-only capacity mod, read its BF-CAP lines, and check the rules they showed.

The mod (`probe-mod/capacity-mod/bf_capacity`) walks three player fleets through cargo, fuel and crew at 0 to 2 times capacity and logs the
fleet's travel speed and daily supplies. The rules below were read from the 2026-10-12 run (CAP2-20261012, docs/RC8_BEHAVIOUR.md RC8-34
to RC8-36); `check_capacity_log` holds any later log, for example on another game build, to them.

Run:  python -c "from bridgeforge.capacity_run import install_capacity_mod as i; i('In operation/_rig')"
then  python -m bridgeforge probe-group install <N>  (any group, for the probe and the rig marker) and  probe-group live <TESTID>.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from .paths import checkout_root
from .rig_guard import place_test_mod, writable_rig

CAPACITY_MOD_ID = "bf_capacity"
CAPACITY_SOURCE = checkout_root() / "probe-mod" / "capacity-mod" / CAPACITY_MOD_ID

EXCESS_COST_PER_UNIT = 0.1  # supplies per day per unit over capacity, for cargo space, fuel and personnel separately
EXCESS_COST_CAP = 50.0      # per resource
SPEED_PER_BURN_LEVEL = 20.0
MIN_BURN_LEVEL = 1
# What a complete run logs (BfCapScript FLEETS, RESOURCES x LEVELS, COMBOS): per fleet a "built" line and this many states.
FLEETS = ("A-freighter", "B-warships", "C-mixed")
STATES_PER_FLEET = 3 * 8 + 4


def install_capacity_mod(rig: Path | str, source: Path = CAPACITY_SOURCE) -> Path:
    """Copy the capacity mod into the rig's mods folder and enable it beside what is enabled."""
    return place_test_mod(writable_rig(rig, "installing the capacity mod"), source, "bf-capacity", CAPACITY_MOD_ID)


def parse_capacity_log(text: str) -> list[dict[str, str]]:
    """One dict per fleet state: fleet, state and every key=value the mod logged. START, END and SAVE lines are not states."""
    rows = []
    for line in text.splitlines():
        if "BF-CAP|" not in line:
            continue
        parts = line.split("BF-CAP|", 1)[1].strip().split("|")
        if parts[0] in ("START", "END", "SAVE") or len(parts) < 3:
            continue
        row = {"fleet": parts[0], "state": parts[1]}
        for item in parts[2:]:
            key, _, value = item.partition("=")
            row[key] = value
        rows.append(row)
    return rows


def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def _state_problems(row: dict[str, str], base_burn: float) -> list[str]:
    """What one state breaks:

    1. Excess supply cost per resource = min(50, 0.1 x units over capacity); suppliesPerDay = the ships' maintenance + the three costs.
    2. Travel speed = 20 x max(1, round(base burn x (2 - r))), r the largest of used/capacity over cargo, fuel and personnel when above 1.
    """
    problems = []
    used = (float(row["spaceUsed"]), float(row["fuel"]), float(row["crew"]))
    capacity = (float(row["maxCargo"]), float(row["maxFuel"]), float(row["maxPersonnel"]))
    costs = (float(row["excessCargoCost"]), float(row["excessFuelCost"]), float(row["excessPersonnelCost"]))
    label = f'{row["fleet"]} {row["state"]}'
    for name, u, c, cost in zip(("cargo", "fuel", "personnel"), used, capacity, costs):
        expected = min(EXCESS_COST_CAP, EXCESS_COST_PER_UNIT * max(0.0, u - c))
        if abs(cost - expected) > 0.011:
            problems.append(f"{label}: {name} excess cost {cost} but {expected:.2f} expected")
    supplies = float(row["maintenance"]) + sum(costs)
    if abs(float(row["suppliesPerDay"]) - supplies) > 0.011:
        problems.append(f"{label}: {row['suppliesPerDay']} supplies per day but {supplies:.2f} expected")
    ratio = max(u / c for u, c in zip(used, capacity) if c > 0)
    burn = base_burn if ratio <= 1.0 else max(MIN_BURN_LEVEL, _round_half_up(base_burn * (2.0 - ratio)))
    expected_speed = burn * SPEED_PER_BURN_LEVEL
    if abs(float(row["travelSpeed"]) - expected_speed) > 0.5:
        problems.append(f"{label}: speed {row['travelSpeed']} but {expected_speed:.0f} expected (ratio {ratio:.2f})")
    return problems


def _walk(rows: list[dict[str, str]]) -> tuple[Counter[str], list[str], list[str]]:
    """(states checked per fleet, what broke a rule, what could not be checked)."""
    checked: Counter[str] = Counter()
    problems: list[str] = []
    unchecked: list[str] = []
    base_burn: dict[str, float] = {}
    for row in rows:
        built, label = row["state"].startswith("built"), f'{row["fleet"]} {row["state"]}'
        if not built and row["fleet"] not in base_burn:
            unchecked.append(f'{label}: not checked, the log has no "built" line for this fleet before it')
            continue
        try:
            if built:
                base_burn[row["fleet"]] = float(row["travelSpeed"]) / SPEED_PER_BURN_LEVEL
            else:
                problems += _state_problems(row, base_burn[row["fleet"]])
                checked[row["fleet"]] += 1
        except (KeyError, ValueError) as exc:  # a line cut short
            unchecked.append(f"{label}: not checked, the line lacks a value ({exc})")
    if not checked and not unchecked:
        unchecked.append("not checked: the log holds no fleet state")
    return checked, problems, unchecked


def check_rules(rows: list[dict[str, str]]) -> list[str]:
    """Every state that breaks a rule or could not be checked, as text; empty only when states were checked and all hold."""
    _checked, problems, unchecked = _walk(rows)
    return problems + unchecked


def _runs(text: str) -> list[tuple[str, bool]]:
    """Each run's part of the log, from its START line on, and whether it reached its END line. Lines before a START are a cut run."""
    runs: list[tuple[list[str], bool]] = []
    for line in text.splitlines():
        event = line.split("BF-CAP|", 1)[1].strip().split("|")[0] if "BF-CAP|" in line else ""
        if event == "START" or (event and (not runs or runs[-1][1])):
            runs.append(([line] if event == "START" else ["", line], False))
        elif event:
            lines, _ended = runs[-1]
            lines.append(line)
            runs[-1] = (lines, event == "END" and lines[0] != "")
    return [("\n".join(lines), ended) for lines, ended in runs]


def check_capacity_log(text: str) -> tuple[str, str]:
    """(verdict, reason) for a log: RULES_BROKEN when any run in it broke a rule; NOT_OBSERVED when no run went from START to END, or
    the last one that did lacks a state of the mod's walk; RULES_HOLD with the number of states checked in that run otherwise."""
    runs = _runs(text)
    broken = [problem for part, _ended in runs for problem in _walk(parse_capacity_log(part))[1]]
    if broken:
        return "RULES_BROKEN", "; ".join(broken)
    complete = [part for part, ended in runs if ended]
    if not complete:
        checked, _problems, unchecked = _walk(parse_capacity_log(text))
        return "NOT_OBSERVED", "; ".join([f"no complete run (START to END) in the log; {checked.total()} state(s) checked", *unchecked])
    checked, _problems, unchecked = _walk(parse_capacity_log(complete[-1]))
    unchecked += [f"{fleet}: {checked[fleet]} of {STATES_PER_FLEET} states checked" for fleet in FLEETS if checked[fleet] < STATES_PER_FLEET]
    if unchecked:
        return "NOT_OBSERVED", "; ".join(unchecked)
    cut = "" if runs[-1][1] else "; a later run in this log was cut short"
    return "RULES_HOLD", f"{checked.total()} state(s) checked in the last complete run, all hold{cut}"

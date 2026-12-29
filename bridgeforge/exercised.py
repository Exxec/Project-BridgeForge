"""What a live probe run exercised, per mod (ROADMAP item 75 R1, "what was exercised").

The probe tallies, per mod id, how many items each stage touched and logs at the end one line per mod:
`BF-PROBE|<ver>|exercised|mod=<id>|hulls_built=3,variants_resolved=0,...,combat_ships=2`. `probe-group record` keeps the parsed map in the
run record (`exercised`). A mod whose counts are all zero ran through a PASS without anything of its own being looked at: HOLLOW, a
warning for the owner to read, never a failure. A log without exercised lines (older probe) gives no map and flags nothing.

Since probe 0.3.20 (106.3 area 8) an item counts only when its stage gave an answer about it. Older probes counted every id of the
config, also one that failed or was skipped, so their counts are read as before and `tally_note` says what they are.
"""
from __future__ import annotations

import re

_LINE = re.compile(r"BF-PROBE\|([^|\r\n]*)\|exercised\|mod=([^|\r\n]+)\|([^|\r\n]*)")
_VERSION = re.compile(r"BF-PROBE\|(\d+(?:\.\d+)*)\|exercised\|")
ANSWERS_FROM_PROBE = (0, 3, 20)
_COUNT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(\d+)$")
HOLLOW = "HOLLOW"


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split("."))) if re.fullmatch(r"\d+(?:\.\d+)*", version) else ()


def parse_exercised(log_text: str) -> dict[str, dict[str, int]]:
    """{mod id: {stage: count}}. The probe repeats the lines (campaign end, combat end). An older probe's highest count per stage wins;
    since 0.3.20 the last one does, because the probe takes an item out again that fails later. Malformed counts are skipped, never
    guessed."""
    found: dict[str, dict[str, int]] = {}
    for version, mod, body in _LINE.findall(log_text):
        last_wins = _numbers(version) >= ANSWERS_FROM_PROBE
        stages = found.setdefault(mod.strip(), {})
        for part in body.split(","):
            match = _COUNT.match(part.strip())
            if match:
                stages[match[1]] = int(match[2]) if last_wins else max(stages.get(match[1], 0), int(match[2]))
    return found


def hollow_mods(exercised: dict[str, dict[str, int]], mod_ids: list[str] | None = None) -> list[str]:
    """Mods (limited to `mod_ids` when given) with an exercised line whose counts are all zero, sorted."""
    return sorted(mod for mod, stages in exercised.items() if (mod_ids is None or mod in mod_ids) and not any(stages.values()))


def tally_note(log_text: str) -> str | None:
    """What an older probe's counts are, for the reader; None when every line is from a probe that counts answers, or there is none."""
    old = sorted({version for version in _VERSION.findall(log_text) if _numbers(version) < ANSWERS_FROM_PROBE})
    if not old:
        return None
    return (f"exercised counts from probe {', '.join(old)}: they count what the probe was asked to check, also an item that failed or was "
            "skipped; a mod with counts above 0 may still have had nothing checked")


def hollow_warnings(hollow: list[str]) -> list[str]:
    return [f"{HOLLOW}: {mod} passed but the probe exercised none of its content (every stage count is 0)" for mod in hollow]

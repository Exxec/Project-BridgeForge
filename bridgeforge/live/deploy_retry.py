"""Clicking Deploy again when a battle has begun with no ship in it (ROADMAP-3 93.69).

RC10MS-20261224-G20 (Scrapyard Armories): round 2 had one ship a side. The probe logged 'combat START' and nothing after it, and the
screenshot shows the game's deployment window still open, its one ship counted (100/300). The harness had clicked All and Deploy once
and then only pressed SPACE, which does not close that window. The probe logs a 'combat-deployment' line per ship that enters the
battle, so a round without one is paused or undeployed; the clicks are repeated only then, never in a battle that has ships.
"""
from __future__ import annotations

from typing import Any, Callable

SHIP_DEPLOYED = "|combat-deployment|"


def deploy_again(hands: Any, round_text: str, attempt: int, deploy_all: tuple[float, float], deploy: tuple[float, float],
                 capture: Callable[[str], object]) -> bool:
    """Click Deploy again if `round_text` (the log since the round began) names no ship; True when it clicked. The screen is
    pictured before the click, so the next lost click leaves evidence. The first attempt
    clicks Deploy alone, since the window already counted the ship; later ones select all first, as the opening clicks do."""
    if SHIP_DEPLOYED in round_text:
        return False
    capture(f"no-ships-{attempt}")
    if attempt > 1:
        hands.click(*deploy_all)
        hands.sleep(1)
    hands.click(*deploy)
    hands.sleep(2)
    return True

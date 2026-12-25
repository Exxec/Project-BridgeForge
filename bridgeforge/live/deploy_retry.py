"""Clicking Deploy again when a battle has begun and the probe has named no ship in it (ROADMAP-3 93.69).

RC10MS-20261224-G20 (Scrapyard Armories): round 2 had one ship a side. The probe logged 'combat START' and nothing after it, and the
screenshot shows the game's deployment window still open, its one ship counted (100/300). The harness had clicked All and Deploy once
and then only pressed SPACE, which does not close that window. The probe logs a 'combat-deployment' line per ship, but only once the
battle runs, so a round without one is either undeployed or deployed and still paused (93.62). The two look the same in the log: the
clicks are repeated for both, and on a paused battle they land on its map before SPACE starts it. A battle that runs is never clicked.
"""
from __future__ import annotations

from typing import Any, Callable

BATTLE_BEGUN = "probe|INFO|combat|START"
SHIP_NAMED = "|combat-deployment|"


def deploy_again(hands: Any, round_text: str, attempt: int, deploy_all: tuple[float, float], deploy: tuple[float, float],
                 capture: Callable[[str], object]) -> bool:
    """Click Deploy again if `round_text` (the log since the round began) shows the battle begun and names no ship; True when it
    clicked. A log that could not be read shows neither, and is not clicked on. The screen is pictured before the click, so the next
    lost click leaves evidence. The first attempt clicks Deploy alone, since the window already counted the ship; later ones select
    all first, as the opening clicks do."""
    if BATTLE_BEGUN not in round_text or SHIP_NAMED in round_text:
        return False
    capture(f"no-ships-{attempt}")
    if attempt > 1:
        hands.click(*deploy_all)
        hands.sleep(1)
    hands.click(*deploy)
    hands.sleep(2)
    return True

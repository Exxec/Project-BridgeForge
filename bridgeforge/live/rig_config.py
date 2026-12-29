"""What the live harness needs to know from the rig's installed probe config."""
from __future__ import annotations

import json
import math
from pathlib import Path

USUAL_BATTLE = 60.0  # seconds; the harness's waits for a battle were measured on this length (93.62)
SLOWEST = 1.5  # clock seconds per second of battle: the usual waits allow the same for the usual battle (90 s for 60)


def _config(rig: Path) -> dict:
    from bridgeforge.run_manifest import CONFIG_RELATIVE

    try:
        config = json.loads((Path(rig) / CONFIG_RELATIVE).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # no config, or one the probe cannot read either: it then runs on its own defaults, and so do the waits
        return {}
    return config if isinstance(config, dict) else {}


def probe_saves_after_checks(rig: Path) -> bool:
    """Whether the config asks the probe to save after its first checks (`--save-after-checks`)."""
    return _config(rig).get("save_after_checks") is True


def battle_extra(rig: Path) -> float:
    """The clock seconds the config's battle may last beyond the usual one; its own length is in game time, which can run slower. The harness presses SPACE when a battle has not ended after its wait, which
    pauses a battle that is still running, so a planned longer battle (109.1) needs that much longer before the press and before giving up."""
    seconds = _config(rig).get("combat_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return 0.0
    return SLOWEST * max(0.0, float(seconds) - USUAL_BATTLE)

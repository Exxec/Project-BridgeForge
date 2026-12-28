"""The mods a member's last passing run had enabled that this install leaves out (ROADMAP-3 104.64).

The Nomads' run of 2026-12-28 lacked Console Commands and LunaLib, which its pass of 2026-12-22 had, so its two console commands
failed the class sweep and the run had to be repeated. The run manifest lists what was enabled. Only a run that tested this mod
alone is compared: in a shared run nothing says which member an extra mod was enabled for."""
from __future__ import annotations

import json
from pathlib import Path

from bridgeforge.master_log import _live_record


def left_out(workspace: Path, rig: Path, enabled: list[str]) -> tuple[str, list[str]]:
    """(test id, mod ids) of the last pass whose mods are not all enabled now; ("", []) when none are missing or nothing is known."""
    _date, test_id = _live_record(Path(workspace).parent, Path(workspace).name)
    try:
        manifest = json.loads((Path(rig) / "logs" / f"{test_id}.manifest.json").read_text(encoding="utf-8")) if test_id else {}
    except (OSError, ValueError):  # logs are cleared from time to time: then there is nothing to compare with
        return "", []
    if len(manifest.get("targets") or {}) != 1:
        return "", []
    missing = [str(entry["id"]) for entry in manifest.get("enabled") or [] if entry.get("id") and entry["id"] not in enabled]
    return (test_id, missing) if missing else ("", [])


def left_out_lines(queue: Path, members: list[str], rig: Path, enabled: list[str]) -> list[str]:
    """The lines `probe-group install` prints, one per member with a mod left out."""
    found = {member: left_out(Path(queue) / member, rig, enabled) for member in members}
    return [f"  WARN {member}: its last pass, {test_id}, also had {', '.join(missing)}; add "
            + " ".join(f"--also-enable {mod_id}" for mod_id in missing) + " to test it the same way"
            for member, (test_id, missing) in found.items() if missing]

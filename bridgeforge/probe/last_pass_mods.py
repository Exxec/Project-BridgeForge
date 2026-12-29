"""The mods a member's last passing run had enabled that this install leaves out (ROADMAP-3 104.64).

The Nomads' run of 2026-12-28 lacked Console Commands and LunaLib, which its pass of 2026-12-22 had, so its two console commands
failed the class sweep and the run had to be repeated. The run manifest lists what was enabled. Only a run that tested this mod
alone is compared: in a shared run nothing says which member an extra mod was enabled for."""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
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


# Not repeated: the probe and SpeedUp are always enabled, and Prepatcher only works with a launcher that starts its agent.
NOT_REPEATED = ("bridgeforge_probe", "speedUp", "starsector_prepatcher")


def repeat(group: dict, queue: Path, rig: Path, asked: list[str], libs_from: Path | None, without: set[str]) -> list[dict]:
    """What to enable besides `asked` so that each member runs as in its last pass (129.5): {workspace, test_id, mods} for every member
    with something to add. Only mods the rig (or the libraries folder) has; one that is gone stays a warning of `left_out_lines`."""
    from bridgeforge.probe.probe_group import rig_mod_ids

    out = []
    available = {*rig_mod_ids(Path(rig) / "mods"), *(rig_mod_ids(libs_from) if libs_from and Path(libs_from).is_dir() else ())}
    members = {member["mod_id"] for member in group["members"]}
    for member in group["members"]:
        test_id, missing = left_out(Path(queue) / member["workspace"], rig, [*asked, *members, *member.get("dependencies", [])])
        mods = [mod_id for mod_id in missing if mod_id in available and mod_id not in without and mod_id not in NOT_REPEATED]
        if mods:
            out.append({"workspace": member["workspace"], "test_id": test_id, "mods": mods})
    return out


def repeated_lines(repeated: list[dict]) -> list[str]:
    """What `probe-group install` prints about `repeat`'s answer."""
    return [f"  {item['workspace']}: also enabled as in its last pass, {item['test_id']}: {', '.join(item['mods'])} (--without-last-pass-mods leaves them out)"
            for item in repeated]


def left_out_lines(queue: Path, members: list[str], rig: Path, enabled: list[str]) -> list[str]:
    """The lines `probe-group install` prints, one per member with a mod left out."""
    found = {member: left_out(Path(queue) / member, rig, enabled) for member in members}
    return [f"  WARN {member}: its last pass, {test_id}, also had {', '.join(missing)}; add "
            + " ".join(f"--also-enable {mod_id}" for mod_id in missing) + " to test it the same way"
            for member, (test_id, missing) in found.items() if missing]


@contextmanager
def explained(repeated: list[dict]) -> Iterator[None]:
    """A refusal while mods are repeated may be about one of them, so it says which they are and how to do without."""
    from bridgeforge.probe.probe_group import ProbeGroupError

    try:
        yield
    except ProbeGroupError as exc:
        if not repeated:
            raise
        raise ProbeGroupError("\n".join([str(exc), *repeated_lines(repeated)])) from exc


def told(queue: Path, rig: Path, installed: object) -> list[str]:
    """Both kinds of lines for what an install answered, for a queue's summary; a stand-in install in a test may answer nothing."""
    if not isinstance(installed, dict):
        return []
    lines = [*repeated_lines(installed.get("as_in_last_pass") or []),
             *left_out_lines(queue, installed.get("members") or [], rig, installed.get("enabled_mods") or [])]
    return [line.strip() for line in lines]

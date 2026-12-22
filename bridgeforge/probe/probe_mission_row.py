"""The probe mission's row, which `probe-group install` adds to some members' rig copies (ROADMAP-3 item 104.22).

A total conversion that lists data/missions/mission_list.csv in mod_info `replace` wipes every earlier mod's missions, and the
probe loads before it, so nobody could reach the probe mission (Ironclads GRP10N-20261005). The installer appends the probe's row
to that member's rig copy. The run evidence then saw staged files that differ from the working copy and refused every such run
(RC10LV-G38K-0985a-20261222). The installer and that check share this module: the check works out the hash the rig copy must have
had at launch and compares it with the one the manifest recorded then. A scenario's settings (`probe_scenario`) are another
installer edit; those runs are still refused."""
from __future__ import annotations

import hashlib
from pathlib import Path

MISSION_LIST = "data/missions/mission_list.csv"


def probe_mission_rows(rig: Path) -> list[str]:
    """The data rows of the rig's probe mod's own mission list; empty when it has none."""
    probe_list = Path(rig) / "mods" / "bridgeforge-probe" / MISSION_LIST
    if not probe_list.is_file():
        return []
    return [line.strip() for line in probe_list.read_text(encoding="utf-8-sig").splitlines()[1:] if line.strip().strip(",")]


def with_probe_rows(raw: bytes, rows: list[str]) -> bytes:
    """`raw`, a mission_list.csv, with the rows whose id it lacks appended; `raw` itself when it lacks none."""
    text = raw.decode("utf-8-sig", errors="replace")
    have = {line.split(",")[0].strip() for line in text.splitlines()}
    missing = [row for row in rows if row.split(",")[0].strip() not in have]
    if not missing:
        return raw
    newline = "\r\n" if "\r\n" in text else "\n"
    start = raw if raw.endswith((b"\n", b"\r")) else raw + newline.encode("utf-8")
    return start + (newline.join(missing) + newline).encode("utf-8")


def replaces_mission_list(mod: Path) -> bool:
    from bridgeforge.conversion_checks import replace_list

    return MISSION_LIST in replace_list(mod)


def hash_with_probe_row(rig: Path, working: Path) -> str | None:
    """The shipped-files hash of `working` once the installer has added the probe's row; None when it adds none (the mod does not
    replace the list, ships none, or has the row). The list's folder may be spelled in any case, as Windows and the game read it."""
    from bridgeforge.live.live_trust import shipped_files, shipped_hash

    try:
        if not replaces_mission_list(working):
            return None
        lists = [(name, path) for name, path in shipped_files(working).items() if name.lower() == MISSION_LIST]
        if len(lists) != 1:
            return None
        name, path = lists[0]
        before = Path(path).read_bytes()
        after = with_probe_rows(before, probe_mission_rows(rig))
        return None if after == before else shipped_hash(working, {name: hashlib.sha256(after).hexdigest()})
    except OSError:
        return None

"""The one edit `probe-group install` makes to a member's rig copy: the probe mission's row (ROADMAP-3 item 104.22).

A total conversion that lists data/missions/mission_list.csv in mod_info `replace` wipes every earlier mod's missions, and the
probe loads before it, so nobody could reach the probe mission (Ironclads GRP10N-20261005). The installer appends the probe's row
to that member's rig copy. The run evidence then saw staged files that differ from the working copy and refused every such run
(RC10LV-G38K-0985a-20261222). The installer and that check share this module, so the check accepts exactly what the installer
writes and nothing else."""
from __future__ import annotations

from pathlib import Path

from bridgeforge.file_hash import sha256_many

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


def staged_adds_only_probe_row(rig: Path, staged: Path, working: Path) -> bool:
    """Whether `staged` is `working` plus the installer's probe row: the same shipped files, every other file equal, and the
    mission list byte for byte what `with_probe_rows` makes of the working copy's."""
    from bridgeforge.live.live_trust import shipped_files

    try:
        if not replaces_mission_list(working):
            return False
        ours, theirs = shipped_files(working), shipped_files(staged)
        if set(ours) != set(theirs) or MISSION_LIST not in ours:
            return False
        others = [name for name in ours if name != MISSION_LIST]
        digests = sha256_many([files[name] for files in (ours, theirs) for name in others])
        if any(digests[ours[name]] != digests[theirs[name]] for name in others):
            return False
        before = Path(ours[MISSION_LIST]).read_bytes()
        expected = with_probe_rows(before, probe_mission_rows(rig))
        return expected != before and Path(theirs[MISSION_LIST]).read_bytes() == expected
    except OSError:
        return False

"""Raid scenario mod (ROADMAP item 73, G6): install the rig-only `bf_raid` mod, point it at a market, and read its BF-RAID lines.

The mod (`probe-mod/raid-mod/bf_raid`) is the one BridgeForge test mod allowed Nexerelin classes (it depends on `nexerelin`). It creates
one `NexRaidIntel` against the market named in its `data/config/bf_raid.json` and logs `raid-start` and `raid-end`. That turns "raid path
unobserved" (ROADMAP items 56 and 58: Avesta's raid never happened in the live runs) into a test.

Run (needs the game; nothing here starts it):
  python -c "from bridgeforge.raid_run import install_raid_mod as i; i('In operation/_rig', target_market='exipirated_avestamarket', attacker_faction='hegemony')"
then  python -m bridgeforge probe-group install <N>  (any group that enables Nexerelin) and  probe-group live <TESTID>.
Check the log:  raid_run.check_raid_log(parse_raid_log(text)).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from bridgeforge.probe.probe_mod_build import ProbeModBuildError, _core_classpath, _find_javac, _janino_check, _run_javac
from .paths import checkout_root
from .rig_guard import enabled_mods, place_test_mod, writable_rig

RAID_MOD_ID = "bf_raid"
RAID_SOURCE = checkout_root() / "probe-mod" / "raid-mod" / RAID_MOD_ID
RAID_CONFIG_RELATIVE = Path("data") / "config" / "bf_raid.json"
RAID_CLASSES = ("data.scripts.bfraid.BfRaidPlugin", "data.scripts.bfraid.BfRaidScript")
NEXERELIN_JAR_RELATIVE = Path("jars") / "ExerelinCore.jar"
LOG_TAG = "BF-RAID|"
END_STATES = ("raid-end", "raid-timeout", "error", "idle")
# The outcomes Nexerelin itself calls cancelled (javap of 0.12.3's OffensiveFleetIntel$OffensiveOutcome.isCancelled, 2026-12-29); "null" is
# no outcome.
CALLED_OFF = frozenset({"MARKET_NO_LONGER_EXISTS", "NOT_ENOUGH_REACHED", "NO_LONGER_HOSTILE", "RETREAT_BEFORE_ACTION", "OTHER", "null"})


def raid_config(target_market: str, from_market: str = "", attacker_faction: str = "", fleet_points: float = 120.0,
                organize_days: float = 2.0, start_after_days: float = 3.0, max_days: float = 120.0, force_spawn: bool = False) -> dict[str, Any]:
    """The config the mod reads. A raid needs a target and a source: `from_market`, or an `attacker_faction` whose largest market is used."""
    if not target_market:
        raise ValueError("a raid needs a target market id")
    if not from_market and not attacker_faction:
        raise ValueError("a raid needs from_market or attacker_faction")
    return {"targetMarket": target_market, "fromMarket": from_market, "attackerFaction": attacker_faction, "fleetPoints": fleet_points,
            "organizeDays": organize_days, "startAfterDays": start_after_days, "maxDays": max_days, "forceSpawn": force_spawn}


def install_raid_mod(rig: Path | str, target_market: str, from_market: str = "", attacker_faction: str = "", source: Path = RAID_SOURCE,
                     **options: object) -> Path:
    """Copy the raid mod into the rig's mods folder, write its config, and enable it beside what is enabled. Nexerelin must be enabled too."""
    config = raid_config(target_market, from_market, attacker_faction, **options)  # type: ignore[arg-type]
    root = writable_rig(rig, "installing the raid mod")
    if "nexerelin" not in enabled_mods(root):
        raise ValueError("Nexerelin is not enabled in the rig; the raid mod needs it (enable the group first)")
    return place_test_mod(root, source, "bf-raid", RAID_MOD_ID, {RAID_CONFIG_RELATIVE: json.dumps(config, indent=1)})


def parse_raid_log(text: str) -> list[dict[str, str]]:
    """One dict per BF-RAID line: `event` (the first field) and every key=value after it; a free-text field lands in `detail`."""
    rows = []
    for line in text.splitlines():
        if LOG_TAG not in line:
            continue
        parts = line.split(LOG_TAG, 1)[1].strip().split("|")
        row = {"event": parts[0]}
        for item in parts[1:]:
            key, sep, value = item.partition("=")
            if sep:
                row[key] = value
            else:
                row["detail"] = item
        rows.append(row)
    return rows


def check_raid_log(rows: list[dict[str, str]]) -> tuple[str, str]:
    """(verdict, reason): RAID_OBSERVED when a raid started and was played out, won or lost; RAID_CALLED_OFF when it ended
    cancelled (CALLED_OFF) or with no outcome; RAID_STARTED when it started but did not end in the run, or the mod logged an error
    after the start; RAID_NOT_STARTED with the mod's own reason otherwise."""
    start = next((r for r in rows if r["event"] == "raid-start"), None)
    if start is None:
        why = next((r.get("detail", r["event"]) for r in rows if r["event"] in ("error", "idle")), "no BF-RAID line in the log")
        return "RAID_NOT_STARTED", why
    end = next((r for r in rows if r["event"] in ("raid-end", "raid-timeout")), None)
    error = next((r for r in rows[rows.index(start):] if r["event"] == "error"), None)
    if error is not None:
        return "RAID_STARTED", f"raid on {start.get('target', '?')} started, then the mod logged an error: {error.get('detail', 'no detail')}"
    if end is None:
        return "RAID_STARTED", f"raid on {start.get('target', '?')} started and the log stops before it ended"
    if end["event"] == "raid-timeout":
        return "RAID_STARTED", f"raid on {start.get('target', '?')} did not end within the mod's maxDays (outcome {end.get('outcome', '?')})"
    outcome = end.get("outcome", "null")
    verdict = "RAID_CALLED_OFF" if outcome in CALLED_OFF else "RAID_OBSERVED"
    return verdict, f"raid on {start.get('target', '?')} ended: {outcome} after {end.get('days', '?')} days"


def nexerelin_jar(mods_dir: Path | str) -> Path | None:
    """The newest Nexerelin jar under a mods folder (read-only use as a compile classpath entry), or None. Newest by the version its
    mod_info.json gives, else by the folder's name: as text, 0.9.6 came after 0.12.2d."""
    from .atlas.atlas import version_key
    from .corpus.corpus_releases import version_text
    from .mod_files import read_mod_info

    def version(jar: Path) -> tuple:
        folder = jar.parent.parent
        return version_key(version_text((read_mod_info(folder) or {}).get("version")) or folder.name)

    return max(Path(mods_dir).glob("Nexerelin*/" + NEXERELIN_JAR_RELATIVE.as_posix()), key=version, default=None)


def check_raid_mod(jdk_dir: Path | str, core_dir: Path | str, nexerelin: Path | str, work_dir: Path, source: Path = RAID_SOURCE) -> dict[str, Any]:
    """Compile the mod's scripts with javac (API mistakes) and with the game's Janino (what the game does) against RC8 core plus
    Nexerelin's jar. Nothing is written beside the sources. Result: {'javac': 'PASS', 'janino': 'PASS' | 'FAIL' | 'UNAVAILABLE', 'error': ...}."""
    nexerelin = Path(nexerelin)
    if not nexerelin.is_file():
        raise ProbeModBuildError(f"{nexerelin} not found; pass Nexerelin's jars/ExerelinCore.jar")
    javac = _find_javac(Path(jdk_dir))
    classpath = f"{_core_classpath(Path(core_dir))};{nexerelin}"
    scripts_root = Path(source) / "data" / "scripts" / "bfraid"
    sources = sorted(scripts_root.glob("*.java"))
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        _run_javac(javac, classpath, sources, work_dir / "classes")
    except ProbeModBuildError as exc:
        return {"javac": "FAIL", "janino": "SKIPPED", "error": str(exc)}
    status, error = _janino_check(javac, Path(core_dir), classpath, Path(source), ",".join(RAID_CLASSES), work_dir)
    return {"javac": "PASS", "janino": status, "error": error}


def main_check(jdk_dir: str, core_dir: str, mods_dir: str, work_dir: str) -> int:  # pragma: no cover - thin CLI for local builds
    jar = nexerelin_jar(mods_dir)
    if jar is None:
        print(f"no Nexerelin jar under {mods_dir}")
        return 2
    result = check_raid_mod(jdk_dir, core_dir, jar, Path(work_dir))
    print(json.dumps(result, indent=1))
    return 0 if result["javac"] == "PASS" and result["janino"] == "PASS" else 1


__all__ = ["RAID_MOD_ID", "RAID_SOURCE", "check_raid_log", "check_raid_mod", "install_raid_mod", "nexerelin_jar", "parse_raid_log", "raid_config"]
_ = subprocess  # keep the import local to this module's build helpers

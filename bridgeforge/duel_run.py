"""`probe-group duel`: play the rig-only duel missions unattended and read what a destruction costs in frame time.

The missions live in `probe-mod/duel-mod/bf_duel` (SEEKER's Bone-Breaker, the glass sphere that fragments, against Betelgeuse, and a
pair of vanilla Onslaughts as the baseline). Their plugin logs `BF-DUEL|<label>|...` lines: one per real second with the frame
period and the field, one per destruction, and an END line. This module installs the mod into the rig, drives the missions from the
main menu with real clicks (live_run), and summarises the logs. Same rules as live_run: leave the mouse and keyboard alone.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from bridgeforge.live import live_run as lr
from bridgeforge.live.window_gone import stop_on_fatal
from .paths import checkout_root
from .rig_guard import RigRefused, enabled_mods, place_test_mod, writable_rig
from .safeio import atomic_write_text

DUEL_MOD_ID = "bf_duel"
DUEL_MISSIONS = ("seeker", "baseline", "overwhelm", "ubique", "probestop")
DUEL_SOURCE = checkout_root() / "probe-mod" / "duel-mod" / DUEL_MOD_ID
_LINE = re.compile(r"BF-DUEL\|(?P<label>[^|]+)\|(?P<what>[^|]+)\|(?P<detail>.*)$")
_FIELD = re.compile(r"(\w+)=(-?\d+(?:\.\d+)?)")


@dataclasses.dataclass(frozen=True)
class DuelMod:
    """A test mod whose missions are played one after another: its plugin logs `BF-DUEL|<label>|...` lines, an END line last."""

    mod_id: str
    missions: tuple[str, ...]  # the labels, in the order of the mission list
    install: Callable[[Path], object]


def install_duel_mod(rig: Path, source: Path = DUEL_SOURCE) -> Path:
    """Copy the duel mod into the rig's mods folder and enable it beside what is already enabled. Refuses first whatever `running_game` would
    refuse after: a real install, a paused machine and a rig in use were written into before the run was refused (106.3)."""
    try:
        rig = writable_rig(lr.refuse_start(rig), "installing the duel mod")
        target = place_test_mod(rig, source, "bf-duel", DUEL_MOD_ID)
    except RigRefused as exc:
        raise lr.GameRefused(str(exc)) from exc
    # A mission's icon is read from its own folder. Vanilla's is copied in here, in the rig only, so no game file is ever committed.
    icon = rig / "starsector-core" / "data" / "missions" / "ambush" / "icon.jpg"
    for mission in sorted((target / "data" / "missions").iterdir()):
        if mission.is_dir() and icon.is_file():
            shutil.copy2(icon, mission / "icon.jpg")
    return target


@contextlib.contextmanager
def _installed(rig: Path, mod: DuelMod | None):
    """The mod the duels run with; our own is taken out of the mod list again, so the next run plays without it."""
    if mod is not None:
        mod.install(rig)
        yield mod
        return
    try:
        before = enabled_mods(rig)
    except RigRefused as exc:
        raise lr.GameRefused(str(exc)) from exc
    try:
        own = _own_mod()
        own.install(rig)
        yield own
    finally:
        now = enabled_mods(rig)
        if DUEL_MOD_ID in now and DUEL_MOD_ID not in before:
            atomic_write_text(Path(rig) / "mods" / "enabled_mods.json", json.dumps({"enabledMods": [one for one in now if one != DUEL_MOD_ID]}))


def _own_mod() -> DuelMod:
    return DuelMod(DUEL_MOD_ID, DUEL_MISSIONS, install_duel_mod)


def parse_duel_log(text: str) -> dict[str, dict]:
    """{label: {seconds: [...], destroyed: [...], costs: [...], end: {...}}} from BF-DUEL lines."""
    out: dict[str, dict] = {}
    for line in text.splitlines():
        match = _LINE.search(line)
        if not match:
            continue
        entry = out.setdefault(match["label"], {"seconds": [], "destroyed": [], "costs": [], "end": None, "side_gone": None, "fight": None})
        fields = {k: float(v) for k, v in _FIELD.findall(match["detail"])}
        what = match["what"]
        if what == "SECOND":
            entry["seconds"].append(fields)
        elif what == "FIGHT":
            entry["fight"] = fields
        elif what == "DESTROYED":
            hull = re.search(r"hull=(\S+)", match["detail"])
            entry["destroyed"].append({**fields, "hull": hull.group(1) if hull else None})
        elif what == "DESTRUCTION-COST":
            entry["costs"].append(fields)
        elif what == "END":
            entry["end"] = fields
        elif what == "SIDE-GONE":
            entry["side_gone"] = fields
    return out


def summarise(duels: dict[str, dict]) -> dict[str, dict]:
    """Per label: frame period before the first destruction and after it, the worst frame, peak hulks and ships on the field."""
    result: dict[str, dict] = {}
    for label, entry in duels.items():
        seconds = entry["seconds"]
        fight = entry.get("fight")
        timed = [s for s in seconds if "avgMs" in s and s.get("frames", 1) > 0]  # the battle mod logs no frame time, and a second all paused reads 0.0 ms
        first = fight["gameSeconds"] if fight else min((d["t"] for d in entry["destroyed"]), default=None)
        before = [s["avgMs"] for s in timed if first is None or s["t"] < first]
        after = [s["avgMs"] for s in timed if first is not None and s["t"] >= first]

        end = entry["end"] or {}  # the plugin counts every frame; the lines above are one sample per second (106.3 area 8)

        def peak(name: str, whole_fight: str) -> float:
            return max([s.get(name, 0) for s in seconds] + [end.get(whole_fight, 0)])

        def mean(values: list[float]) -> float | None:
            return round(sum(values) / len(values), 2) if values else None

        result[label] = {
            "seconds_logged": len(seconds),
            "first_destruction_t": first,
            "fight_game_seconds": fight["gameSeconds"] if fight else None,
            "fight_real_seconds": fight["realSeconds"] if fight else None,
            "final_frame_ms": timed[-1]["maxMs"] if timed else None,
            "seconds_since_kill_logged": max((s.get("sinceKill", 0) for s in seconds), default=0),
            "avg_ms_before": mean(before),
            "avg_ms_after": mean(after),
            "worst_frame_ms": max([s["maxMs"] for s in timed] + ([end["worstMs"]] if "worstMs" in end else []), default=None),
            "worst_after_destruction_ms": max([c["worstFrameMs"] for c in entry["costs"]]
                                              + ([end["worstAfterKillMs"]] if "worstAfterKillMs" in end else []), default=None),
            "peak_hulks": peak("hulks", "peakHulks"),
            "peak_ships": peak("ships", "peakShips"),
            "peak_projectiles": max((s.get("projectiles", 0) for s in seconds), default=0),
            "finished": entry["end"] is not None,
        }
    return result


STALL_SECONDS = 20  # per-second lines with an unchanged game time for this long: the combat clock is frozen


def capture_stall(rig: Path, test_id: str, hands, tag: str) -> list[str]:
    """Evidence of a stalled combat: three JVM thread dumps a few seconds apart (jcmd from the running java's own JDK) and a
    screenshot of the game window, written beside the log. Returns what was written."""
    import subprocess
    import time

    from . import game_click
    from .boot_test import _running_java_under

    written: list[str] = []
    logs = Path(rig) / "logs"
    for java in _running_java_under(rig):
        jcmd = Path(str(java.get("exe"))).parent / "jcmd.exe"
        if not jcmd.is_file():
            continue
        for i in range(1, 4):
            out = logs / f"{test_id}-{tag}-threads-{i}.txt"
            try:
                result = subprocess.run([str(jcmd), str(java["pid"]), "Thread.print"], capture_output=True, text=True, timeout=60)
                out.write_text(result.stdout, encoding="utf-8")
                written.append(str(out))
            except Exception:
                pass
            time.sleep(4)
        break
    try:
        geometry = hands.geometry() if hands.geometry else None
    except Exception:
        geometry = None
    if geometry is not None:
        shot = logs / f"{test_id}-{tag}.png"
        if game_click.capture_client(geometry, shot):
            written.append(str(shot))
    return written


def game_time_stalled(text: str, seconds: int = STALL_SECONDS) -> bool:
    """The last `seconds` per-second lines all report the same game time: the combat clock is frozen while frames still run."""
    times = re.findall(r"BF-DUEL\|[^|]+\|SECOND\|t=([-\d.]+)", text)
    return len(times) >= seconds and len(set(times[-seconds:])) == 1


def wait_for_end(log: Path, label: str, timeout: float, hands, rig: Path, test_id: str, since: int = 0) -> tuple[bool, list[str]]:
    """Wait for the duel's END line; when the combat clock freezes for STALL_SECONDS capture evidence once, give it 30 s more, then give up.
    A fight that goes on again within them is no stall: one hitch of 20 s ended a night of battles (106.3)."""
    import time

    marker = f"BF-DUEL|{label}|END"
    deadline = time.monotonic() + timeout
    evidence: list[str] = []
    gave_up_at = None
    last_count, last_change = -1, time.monotonic()
    while time.monotonic() < deadline:
        text = lr._log_text(log)[since:]
        if marker in text:
            return True, evidence
        stop_on_fatal(log, hands.sleep)  # 104.42: the process stays alive behind the dialog
        count = text.count("BF-DUEL|")
        if count != last_count:
            last_count, last_change = count, time.monotonic()
        # Two ways combat stalls: the clock freezes while frames run (a pause), or the frames stop coming (the SEEKER sphere's
        # fragments, 67 hulks in a quarter second, took the game to seconds per frame, 2026-10-11).
        silent = last_count > 0 and time.monotonic() - last_change >= STALL_SECONDS
        if not (silent or game_time_stalled(text)):
            gave_up_at = None
        elif gave_up_at is None:  # not "no evidence yet": a hung window gives none, and the wait then never ended (106.3)
            evidence = evidence or capture_stall(rig, test_id, hands, label)
            gave_up_at = time.monotonic() + 30
        if gave_up_at is not None and time.monotonic() > gave_up_at:
            return False, evidence
        if not hands.alive():
            return False, evidence
        hands.sleep(1.0)
    return False, evidence


START_TIMEOUT = 60.0  # seconds for a duel's first line after the clicks that start it; the probe's own START takes about 2.5
CONTINUE_TRIES = 3


def start_duel(log: Path, label: str, hands, layout: tuple[int, int | None], since: int, first: bool) -> tuple[bool, str | None]:
    """Play the mission and confirm its plugin has logged a line; if not, take a picture and try once more, clicking Continue first when
    an earlier battle's results may still be up. Returns (started, the picture's path or None)."""
    marker = f"BF-DUEL|{label}|"
    lr.play_probe_combat(hands, *layout)
    if lr.wait_for(log, marker, START_TIMEOUT, hands, since=since):
        return True, None
    if not hands.alive():
        return False, None
    shot = lr._capture(hands, log, f"{label}-no-start")
    if not first:
        hands.front()
        hands.click(*lr.COMBAT_CONTINUE)
        hands.sleep(4)
    lr.play_probe_combat(hands, *layout)
    return lr.wait_for(log, marker, START_TIMEOUT, hands, since=since), shot


def back_to_mission_list(hands) -> bool:
    """Click Continue on a battle's results until the mission list is read on screen; False when it never is. A screen that cannot be
    read counts as back after one click: the next battle's start is confirmed either way."""
    for _ in range(CONTINUE_TRIES):
        hands.sleep(3)
        hands.front()
        hands.click(*lr.COMBAT_CONTINUE)
        hands.sleep(4)
        if lr.mission_list_up(hands) is not False:
            return True
    return False


def _play_duels(log: Path, hands, vanilla_rows: int, combat_timeout: float, only: tuple[str, ...] | None, played: list[str],
                rig: Path, test_id: str, mod: DuelMod | None = None) -> str | None:
    """From the main menu: open the mission list, play each duel mission, appending to `played`; the run's problem, or None."""
    mod = mod or _own_mod()
    hands.sleep(20)
    hands.front()
    try:
        lr.click_menu(hands, "Missions", lr.MAIN_MENU_MISSIONS)
    except lr.MenuMisread as exc:  # nothing was clicked on a misread menu (98.11)
        return f"main-menu: {exc}"
    hands.sleep(3)
    if lr.mission_list_up(hands) is False:
        return "mission-list: the mission list is not on screen after the click on Missions, so nothing more was clicked"
    layout = lr.mission_list_layout(lr._log_text(log), vanilla_rows, mod.mod_id)
    below, total = layout if layout else (0, None)
    rows_in_mod = len(mod.missions)
    # The mod is named "zz ..." so the launcher lists it last and its missions sit at the bottom of the list; a mission more
    # than MAX_ROWS_REACHABLE rows up is off-screen and a click there replays whatever was selected (DUEL12-20261011).
    if below + rows_in_mod - 1 > lr.MAX_ROWS_REACHABLE:
        return f"the duel missions sit {below} rows above the bottom of the mission list; only {lr.MAX_ROWS_REACHABLE} are reachable"
    wanted = [(position, label) for position, label in enumerate(mod.missions) if not only or label in only]
    for position, label in wanted:
        # 104.65: one lost click on Continue left EXORENDER-15-20261229 waiting out the whole 900 s of a battle that never began.
        if played and not back_to_mission_list(hands):
            return f"{label}: the mission list did not come back after {played[-1]}, so nothing more was clicked"
        offset = len(lr._log_text(log))
        started, shot = start_duel(log, label, hands, (below + (rows_in_mod - 1 - position), total), offset, first=not played)
        if not started:
            return f"{label}: the battle did not start, also on a second try" + (f"; picture: {shot}" if shot else "")
        finished, evidence = wait_for_end(log, label, combat_timeout, hands, rig, test_id, since=offset)
        if not finished:
            return f"{label}: no END line from the duel plugin" + (f"; stall evidence: {', '.join(evidence)}" if evidence else "")
        played.append(label)
    return None


def run_duel(rig: Path, test_id: str, bat_name: str = "run-j25-direct.bat", combat_timeout: float = 600, only: tuple[str, ...] | None = None,
             mod: DuelMod | None = None, direct=None) -> dict:
    """Install the duel mod, start the game, play each duel mission from the main menu, stop the game, return the summary."""
    played: list[str] = []
    problem: str | None = None
    from bridgeforge.live.input_recorder import summary as desktop_summary
    from bridgeforge.live.prepatcher_log import run_started, safe_summary

    since = run_started()  # 98.18: the duel launch carries Prepatcher's summary too
    with _installed(rig, mod) as mod, lr.running_game(rig, test_id, bat_name, **({"direct": direct} if direct else {})) as (log, hands, vanilla_rows):
        hands = dataclasses.replace(hands, front=lr.checked_front(hands.front))  # stop when the game will not come to the front (98.12)
        # MENU_READY, not MENU_LOADED: the main menu writes "Reading save data from" only when `continue` names a save the
        # rig has, so twice the slot-fit runs were reported as never reaching a menu that was up (98.23 j). Live runs
        # accept the menu music line too.
        try:
            if lr.wait_for(log, lr.MENU_READY, 240, hands):
                problem = _play_duels(log, hands, vanilla_rows, combat_timeout, only, played, rig, test_id, mod)
            else:
                problem = "main-menu: the game never logged that the main menu was up"
        except lr.GameNotInFront as exc:  # nothing more was sent to a window that is not in front (98.12)
            problem = f"front: {exc}"
        except lr.GameWindowGone as exc:  # it closed, crashed or shows its Fatal dialog (104.42): the text says which
            problem = f"window: {exc}"
    if "probestop" in mod.missions and (only is None or "probestop" in only):  # its mission carries the probe's combat plugin, which moved the next live run on to round 2
        from bridgeforge.probe.probe_group import _reset_combat_round

        _reset_combat_round(Path(rig) / "saves" / "common")
    duels = parse_duel_log(lr._log_text(log))
    return {"played": played, "problem": problem, "summary": summarise(duels), "log": str(log),
            "prepatcher": safe_summary(rig, since, Path(rig) / bat_name), "desktop": desktop_summary(Path(f"{log}.input.csv"))}

"""Mod Atlas runtime layer (ROADMAP item 67, phase 5): probe results join the static index.

`atlas runtime LOG...` reads a probe-group test log (BF-PROBE lines) into the `runtime` table: every FAIL line, plus the
market-supply lines that say which industries supplied each mod commodity. `forecast` then attaches that evidence:

- ATLAS-RUNTIME-SUPPLY: a mod's commodity had demand and no supply in a live run (probe 0.2.25 market-supply), or an expected
  supplier ("commodity@industry") supplied nothing. Evidence, not a guess: REVIEW, with the test id. The run's own mod list (the
  game's log names it) is kept in `runtime_mods`: a later run shows a shortage fixed only when it held the same mods, and a shortage of a
  commodity the mod only overrides is the mod's only when the mod was in that run (106.3).
- A static ATLAS-READS-REPLACED finding about the same mod is marked as confirmed live when such a run exists (DNEEP x AoTD:
  GRP-DNEEP-SUPPLY-BEFORE-20261011 showed the missing food the static read of `farming` predicted).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from .atlas_rules import SILENT, Finding

PROBE_LINE = re.compile(r"BF-PROBE\|(?P<version>[^|]*)\|(?P<check>[^|]*)\|(?P<status>[^|]*)\|(?P<subject>[^|]*)\|(?P<detail>.*)$")
KEPT = {"FAIL"}
KEPT_ANY_STATUS = {"market-supply"}
RUNTIME_SCHEMA = ("CREATE TABLE IF NOT EXISTS runtime (test TEXT, probe TEXT, chk TEXT, status TEXT, subject TEXT, detail TEXT);"
                  "CREATE INDEX IF NOT EXISTS runtime_by_test ON runtime (test);"
                  "CREATE TABLE IF NOT EXISTS runtime_mods (test TEXT PRIMARY KEY, mods TEXT);")  # a JSON list of [id, version]


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(RUNTIME_SCHEMA)


def run_mods(log_text: str) -> list[list[str]] | None:
    """[id, version] of every mod the run held, the probe's own mod left out, from the game's own list at the top of its log; None
    without one."""
    from ..live.live_run import _MOD_LINE
    from ..probe.probe_config import PROBE_MOD_ID

    block = _MOD_LINE.search(log_text)
    if not block:
        return None
    return [list(pair) for pair in sorted({pair for pair in RUN_MOD.findall(block.group("body")) if pair[0] != PROBE_MOD_ID})]


def ingest(conn: sqlite3.Connection, logs: list[Path]) -> dict:
    """Read each log into the runtime table, replacing whatever the same test id (the log's stem) held before."""
    ensure_schema(conn)
    stats: dict = {"logs": 0, "lines": 0, "tests": []}
    for log in logs:
        test = Path(log).name.removesuffix(".stdout.log").removesuffix(".log")
        rows, text = [], Path(log).read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            match = PROBE_LINE.search(line)
            if match and (match["status"] in KEPT or match["check"] in KEPT_ANY_STATUS):
                rows.append((test, match["version"], match["check"], match["status"], match["subject"], match["detail"].strip()[:400]))
        conn.execute("DELETE FROM runtime WHERE test = ?", (test,))
        conn.execute("DELETE FROM runtime_mods WHERE test = ?", (test,))
        held = run_mods(text)
        if held is not None:
            conn.execute("INSERT INTO runtime_mods VALUES (?, ?)", (test, json.dumps(held)))
        conn.executemany("INSERT INTO runtime VALUES (?, ?, ?, ?, ?, ?)", rows)
        stats["logs"] += 1
        stats["lines"] += len(rows)
        stats["tests"].append(test)
    conn.commit()
    return stats


def _commodity_owners(conn: sqlite3.Connection, mods: list[dict]) -> dict[str, list[tuple[str, str]]]:
    """commodity -> [(mod, "defines" or "overrides")]"""
    owners: dict[str, list[tuple[str, str]]] = {}
    for mod in mods:
        for row in conn.execute("SELECT DISTINCT id, action FROM facts WHERE mod = ? AND version = ? AND kind = 'commodity' "
                                "AND action IN ('defines', 'overrides')", (mod["id"], mod["version"])):
            owners.setdefault(row["id"], []).append((mod["id"], row["action"]))
    return owners


def _mods_by_run(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """The mod ids each run held. A run kept as `id version` texts (106.3's first form) is left out, so it counts as not recorded: a
    version may hold a space, and then the id cannot be told from it."""
    found = {}
    for row in conn.execute("SELECT test, mods FROM runtime_mods"):
        held = json.loads(row["mods"])
        if all(isinstance(item, list) for item in held):
            found[row["test"]] = {ident for ident, _version in held}
    return found


RUN_MOD = re.compile(r"\[id: ([^\]]+)\] \[version ([^\]]*)\]")
SUPPLIED_IN = re.compile(r"supplied in (\d+) market")


def _same_mods(earlier: set[str] | None, later: set[str] | None) -> bool | None:
    """Whether two runs held the same mods, whatever their versions (the fix is a new version of one of them); None when a run's list
    is not recorded."""
    if earlier is None or later is None:
        return None
    return earlier == later


def _supplied_since(conn: sqlite3.Connection, rowid: int, subject: str) -> list[str]:
    """The tests of later ingested runs in which `subject` was supplied (market-supply OK, or INFO with supply in 1+ markets).
    Order is ingest order: the table's rowid, so logs are ingested oldest first and a re-ingested test counts as its newest run."""
    found = []
    for row in conn.execute("SELECT test, status, detail FROM runtime WHERE chk = 'market-supply' AND subject = ? AND rowid > ? "
                            "ORDER BY rowid", (subject, rowid)):
        match = SUPPLIED_IN.search(row["detail"])
        if row["status"] == "OK" or (row["status"] == "INFO" and match and int(match.group(1)) > 0):
            found.append(row["test"])
    return found


def _later_runs(conn: sqlite3.Connection, row: sqlite3.Row, runs: dict[str, set[str]]) -> tuple[str | None, str]:
    """(the later run that shows the shortage of `row` fixed, what to add to the finding)."""
    supplied = _supplied_since(conn, row["rid"], row["subject"])
    same = {test: _same_mods(runs.get(row["test"]), runs.get(test)) for test in supplied}
    fixed = next((test for test in supplied if same[test]), None)
    if fixed:
        return fixed, f" (fixed since: {fixed} supplied it)"
    if not supplied:
        return None, ""
    why = "held other mods" if same[supplied[0]] is False else "has the same mods is not recorded: read both logs in again with `atlas runtime`"
    return None, f" ({supplied[0]} supplied it, but {'whether it ' if same[supplied[0]] is None else 'it '}{why})"


def runtime_findings(conn: sqlite3.Connection, subjects: list[dict]) -> list[Finding]:
    """ATLAS-RUNTIME-SUPPLY for the subjects' commodities, from the runtime table (empty when no log was ingested). A failure that a
    later ingested run shows fixed is kept at SAFE with that run named, so the history stays visible and nothing stale looks open."""
    ensure_schema(conn)
    rows = conn.execute("SELECT rowid AS rid, test, subject, detail FROM runtime WHERE chk = 'market-supply' AND status = 'FAIL' "
                        "AND subject != 'commodities'").fetchall()
    if not rows:
        return []
    owners, runs = _commodity_owners(conn, subjects), _mods_by_run(conn)
    found: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        commodity = row["subject"].split("@", 1)[0]
        for mod, how in owners.get(commodity, []):
            key = (mod, row["subject"], row["test"])
            held = runs.get(row["test"])
            if key in seen or (how == "overrides" and held is not None and mod not in held):
                continue
            seen.add(key)
            fixed, note = _later_runs(conn, row, runs)
            level = "SAFE" if fixed else "REVIEW"
            if how == "overrides" and held is None:
                level, note = "UNKNOWN", f" (the mod overrides this commodity; whether it was in that run is not recorded){note}"
            text = f"{mod}: live run {row['test']} found {row['subject']} unsupplied: {row['detail']}{note}"
            found.append(Finding("ATLAS-RUNTIME-SUPPLY", level, SILENT, text, [mod], [], [commodity]))
    return found


def confirmed_by_runtime(findings: list[Finding]) -> None:
    """Mark ATLAS-READS-REPLACED findings about a mod whose commodity failed live, in place: still failing, or seen failing and fixed."""
    live: dict[str, tuple[str, bool]] = {}
    for finding in findings:
        if finding.rule == "ATLAS-RUNTIME-SUPPLY" and finding.level != "UNKNOWN":
            test, fixed = finding.summary.split("live run ", 1)[1].split(" ", 1)[0], finding.level == "SAFE"
            for mod in finding.mods:
                if mod not in live or (live[mod][1] and not fixed):  # an open failure outranks a fixed one
                    live[mod] = (test, fixed)
    for finding in findings:
        if finding.rule != "ATLAS-READS-REPLACED" or "[confirmed live" in finding.summary or "[seen live" in finding.summary:
            continue
        hit = next((live[mod] for mod in finding.mods if mod in live), None)
        if hit:
            finding.summary += f" [seen live in {hit[0]}, fixed since]" if hit[1] else f" [confirmed live: {hit[0]}]"

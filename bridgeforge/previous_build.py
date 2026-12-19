"""Findings the previous build shares, labelled (ROADMAP-3 item 95.2, from 93.34).

UAF 0.8.4c ran in the owner's RC8 game, yet its first revive listed 115 findings, most of them identical on RC8; the owner
asked why a working mod read as broken (2026-11-17). Vayra's Sector's three `saved-object-holds-market-ref` packets came
from a check that entered BridgeForge on 2026-10-11, after its 2026-10-05 RC8 archive, so the same code had been
live-validated without them (2026-11-19). The owner's decision sheet (REVIVE.md, the packets and `escalation sheet`)
therefore shows:

- what the target build introduces or changes, first;
- what was already so on the previous build;
- what could not be established, as UNKNOWN, never as pre-existing.

How "already so" is decided (evidence, not a guess):
- The previous build is the one `bridgeforge-state/targets/<target build>/build.json` names as `previous`, at the core
  that build's record names. The core's jars must match the recorded fingerprint. A test or caller may pass the core.
- The same `working/` is scanned against that core with the same providers and compile check, the previous build as the
  scan target. A finding is compared by its baseline key (id, file, first evidence): PRE_EXISTING when the previous scan
  has the same key with the same classification, explanation and evidence (core paths and the two build names aside);
  CHANGED when the key is there with other text; INTRODUCED when it is absent. Absent counts only when the previous scan
  decided everything the target scan did: an UNKNOWN finding only in the previous scan makes every absent one UNKNOWN.
- No previous core, or a scan that fails: every finding is UNKNOWN, with the reason.

The check-age label: `check_dates.json` holds the day each literal finding id first appeared in `bridgeforge/` on the
mainline (`git log --first-parent`, by `tools/check-dates.py`). It is a lower bound for the check (an id can be named before
its check reports it), so a finding is labelled only when that day is strictly after the mod's last live validation (the
newest PASS in `reports/live_runs.jsonl` or `## Live run` heading in the revival report, the archived one included).
Nothing here writes a file.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path

from .baseline import finding_dict_baseline_key

INTRODUCED, CHANGED, PRE_EXISTING, UNKNOWN = "INTRODUCED", "CHANGED", "PRE_EXISTING", "UNKNOWN"
TARGET = "TARGET"  # a packet with at least one finding the target build introduces or changes
GROUP_ORDER = (TARGET, UNKNOWN, PRE_EXISTING)
CHECK_DATES = Path(__file__).with_name("check_dates.json")
# `## Live run <id> (<date>, <rig>)` (accept_run) and `## Live probe run <id> (group run, <rig>)` (probe_record, no date: the
# id ends in it, GRP1B-20261005); read only from a report that ends LIVE_VALIDATED.
_LIVE_HEADING = re.compile(r"^## Live (?:probe )?run (\S+) \(([^)\n]*)\)", re.M)
_ISO_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_ID_DAY = re.compile(r"(20\d\d)(\d\d)(\d\d)$")
_REPORTS = ("REVIVAL_REPORT.md", "REVIVAL_REPORT.previous-build.md")


def _normal(text: str, replace: dict[str, str]) -> str:
    for old, new in sorted(replace.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(old, new)
    return text


def _comparable(finding: dict, replace: dict[str, str]) -> tuple:
    return (finding.get("classification"), _normal(finding.get("explanation") or "", replace),
            tuple(_normal(str(e), replace) for e in finding.get("evidence") or []))


def _by_key(findings: list[dict], replace: dict[str, str]) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = {}
    for finding in findings:
        out.setdefault(finding_dict_baseline_key(finding), []).append(_comparable(finding, replace))
    return {key: sorted(values, key=repr) for key, values in out.items()}


def classify(target: list[dict], previous: list[dict] | None, *, replace: dict[str, str] | None = None) -> dict[str, str]:
    """Status per baseline key of `target` (see the module docstring)."""
    replace = replace or {}
    keys = _by_key(target, replace)
    if previous is None:
        return {key: UNKNOWN for key in keys}
    before = _by_key(previous, replace)
    gap = any(f.get("classification") == "UNKNOWN" and finding_dict_baseline_key(f) not in keys for f in previous)
    statuses = {}
    for key, values in keys.items():
        if key not in before:
            statuses[key] = UNKNOWN if gap else INTRODUCED
        else:
            statuses[key] = PRE_EXISTING if before[key] == values else CHANGED
    return statuses


def find_previous_core(vanilla_core: Path, state: Path | None = None) -> dict:
    """`{"build", "core", "reason"}`: the registry's previous build of the target core's build, or why there is none."""
    from .game_version import core_game_version
    from .targets import core_fingerprint, load_build, state_dir

    state = Path(state) if state is not None else state_dir()
    build = core_game_version(vanilla_core)
    if not build:
        return {"build": None, "core": None, "reason": f"{vanilla_core} reports no game version"}
    record = load_build(state, build)
    if not record:
        return {"build": None, "core": None, "reason": f"the target registry ({state}) has no record of {build}"}
    previous = record.get("previous")
    if not previous:
        return {"build": None, "core": None, "reason": f"the target registry records no previous build for {build}"}
    old = load_build(state, previous) or {}
    core = Path(old["core"]) if old.get("core") else None
    if core is None or not (core / "starfarer_obf.jar").is_file():
        return {"build": previous, "core": None, "reason": f"the recorded core of {previous} ({old.get('core')}) is not installed here"}
    if old.get("core_fingerprint") and core_fingerprint(core) != old["core_fingerprint"]:
        return {"build": previous, "core": None, "reason": f"the jars of {core} differ from the recorded {previous} core"}
    if core.resolve() == Path(vanilla_core).resolve():
        return {"build": previous, "core": None, "reason": f"{previous}'s recorded core is the target core itself"}
    return {"build": previous, "core": str(core), "reason": None}


def last_validation(workspace: Path) -> dict | None:
    """`{"date", "test_id", "source"}` of the mod's newest live validation, or None when none is recorded."""
    workspace = Path(workspace)
    found = []
    log = workspace / "reports" / "live_runs.jsonl"
    if log.is_file():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                run = json.loads(line)
            except ValueError:
                continue
            if isinstance(run, dict) and run.get("verdict") == "PASS" and run.get("date"):
                found.append((str(run["date"]), str(run.get("test_id") or ""), "reports/live_runs.jsonl"))
    for name in _REPORTS:
        report = workspace / "working" / "reports" / name
        text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
        if "LIVE_VALIDATED" in text:
            found += [(day, test, f"working/reports/{name}") for test, detail in _LIVE_HEADING.findall(text)
                      if (day := _heading_day(test, detail))]
    if not found:
        return None
    day, test, source = max(found)
    return {"date": day, "test_id": test, "source": source}


def _heading_day(test_id: str, detail: str) -> str | None:
    """The run's day from its heading, else from a test id ending in YYYYMMDD; None when neither says."""
    if day := _ISO_DAY.search(detail):
        return day.group(0)
    match = _ID_DAY.search(test_id)
    return "-".join(match.groups()) if match else None


def load_check_dates(path: Path | None = None) -> dict[str, dict]:
    try:
        return json.loads(Path(path or CHECK_DATES).read_text(encoding="utf-8")).get("ids") or {}
    except (OSError, ValueError):
        return {}


def check_newer(findings: list[dict], validated: dict | None, dates: dict[str, dict]) -> dict[str, dict]:
    """The findings whose id first appeared strictly after the last live validation, keyed by baseline key."""
    if not validated or not validated.get("date"):
        return {}
    out = {}
    for finding in findings:
        entry = dates.get(finding.get("id") or "")
        if entry and entry.get("date", "") > validated["date"]:
            out[finding_dict_baseline_key(finding)] = {"check": finding["id"], "added": entry["date"], "commit": entry.get("commit"),
                                                       "validated": validated["date"], "test_id": validated.get("test_id")}
    return out


def _locate(vanilla_core: Path | None, previous_core: Path | None, state: Path | None) -> dict:
    from .game_version import core_game_version

    if previous_core is not None:
        return {"build": core_game_version(previous_core), "core": str(previous_core), "reason": None}
    if vanilla_core is not None:
        return find_previous_core(Path(vanilla_core), state)
    return {"build": None, "core": None, "reason": "no target core given"}


def _previous_scan(working: Path, core: Path, build: str | None, provider_roots: list[Path] | None) -> list[dict]:
    from .models import TargetProfile
    from bridgeforge.scan.scanner import scan_mod

    result = scan_mod(working, target=TargetProfile(starsector=build) if build else None, vanilla_core=core,
                      compile_check=True, provider_roots=provider_roots)
    return [asdict(f) for f in result.findings]


def compare(workspace: Path, findings: list[dict], *, vanilla_core: Path | None, target: str | None = None,
            provider_roots: list[Path] | None = None, previous_core: Path | None = None, state: Path | None = None,
            needed: bool = True) -> dict:
    """The comparison record revive keeps in REVIVE.json and hands to packets, the sheet and the report draft. With
    `needed` False (no packet and no report draft to label) the previous build is not scanned."""
    workspace = Path(workspace)
    found: dict = {"build": None, "core": None, "reason": "nothing to label (no packet, no report draft)"}
    previous = None
    try:  # a label must never abort the revive: any failure leaves the findings UNKNOWN, with the reason
        if needed:
            found = _locate(vanilla_core, previous_core, state)
        if found["core"]:
            previous = _previous_scan(workspace / "working", Path(found["core"]), found["build"], provider_roots)
    except Exception as exc:  # noqa: BLE001  (a damaged core or registry record: zipfile, json, subprocess errors alike)
        found = {**found, "reason": f"the previous build could not be scanned{' (' + str(found['core']) + ')' if found['core'] else ''}: {exc!r}"}
    reason = found["reason"]
    replace = {str(c): "<core>" for c in (vanilla_core, found["core"]) if c}
    replace.update({str(Path(c).resolve()): "<core>" for c in (vanilla_core, found["core"]) if c})
    replace.update({b: "<build>" for b in (target, found["build"]) if b})
    validated = last_validation(workspace)
    return {"state": "COMPARED" if previous is not None else UNKNOWN, "build": found["build"], "core": found["core"],
            "target_build": target, "reason": reason if previous is None else None,
            "statuses": classify(findings, previous, replace=replace), "validated": validated,
            "check_newer": check_newer(findings, validated, load_check_dates())}


def group_of(statuses: list[str]) -> str:
    if any(s in (INTRODUCED, CHANGED) for s in statuses):
        return TARGET
    return PRE_EXISTING if statuses and all(s == PRE_EXISTING for s in statuses) else UNKNOWN


def annotate_packets(packets: list[dict], comparison: dict) -> list[dict]:
    """New packet dicts with `previous_build`: the group, the status of each finding and its check-age label."""
    out = []
    for packet in packets:
        keys = [finding_dict_baseline_key(f) for f in packet.get("findings") or []]
        statuses = {key: comparison["statuses"].get(key, UNKNOWN) for key in keys}
        newer = {key: comparison["check_newer"][key] for key in keys if key in (comparison.get("check_newer") or {})}
        out.append({**packet, "previous_build": {"group": group_of(list(statuses.values())), "build": comparison.get("build"),
                                                 "target_build": comparison.get("target_build"),
                                                 "reason": comparison.get("reason"), "statuses": statuses, "check_newer": newer}})
    return out


def phrase(status: str, build: str | None, target_build: str | None) -> str:
    return {INTRODUCED: f"introduced by {target_build or 'the target build'}", CHANGED: f"changed by {target_build or 'the target build'}",
            PRE_EXISTING: f"already so on {build}"}.get(status, "previous build: UNKNOWN")


def newer_text(entry: dict) -> str:
    test = f", test {entry['test_id']}" if entry.get("test_id") else ""
    return (f"check `{entry['check']}` first in BridgeForge {entry['added']}, after the last live validation "
            f"{entry['validated']}{test}: the validated build ran without this finding")


def group_heading(group: str, comparison: dict) -> str:
    return {TARGET: f"What {comparison.get('target_build') or 'the target build'} introduces or changes",
            PRE_EXISTING: f"Already so on {comparison.get('build')}", UNKNOWN: "Not established (UNKNOWN)"}[group]


def comparison_note(comparison: dict | None) -> str:
    if not comparison:
        return "Previous build: not compared."
    if comparison["state"] == "COMPARED":
        return (f"Compared with {comparison['build']} (`{comparison['core']}`): a finding with the same id, file, subject and text "
                f"there is already so; one absent there is introduced, one with other text changed.")
    return f"Previous build: not compared ({comparison.get('reason')}); whether these findings are new is UNKNOWN."


def render_grouped(packets: list[dict], comparison: dict | None, line) -> list[str]:
    """REVIVE.md lines for a packet list: the target build's findings first, then UNKNOWN, then the pre-existing ones."""
    comparison = comparison or {"state": UNKNOWN, "reason": "no comparison recorded"}
    lines: list[str] = []
    for group in GROUP_ORDER:
        members = [p for p in packets if (p.get("previous_build") or UNKNOWN) == group]
        if members:
            lines += ([""] if lines else []) + [f"### {group_heading(group, comparison)} ({len(members)})", ""]
            lines += [line(p) + "".join(f"; {newer_text(e)}" for e in _distinct(p.get("check_newer") or [])) for p in members]
    return lines


def _distinct(entries: list[dict]) -> list[dict]:
    """One check-age note per check: a packet's findings of one id share it."""
    return list({(e["check"], e["added"], e["validated"]): e for e in entries}.values())


def packet_lines(packet: dict) -> list[str]:
    """The packet's own section on the previous build."""
    info = packet.get("previous_build")
    if not info:
        return []
    lines = ["", "## On the previous build", ""]
    if info.get("reason"):
        lines.append(f"Not compared: {info['reason']}.")
    lines += [f"- `{key}`: {phrase(status, info.get('build'), info.get('target_build'))}" for key, status in info["statuses"].items()]
    lines += [f"- {newer_text(entry)}" for entry in _distinct(list((info.get("check_newer") or {}).values()))]
    return lines


def packet_summary(packet: dict) -> tuple[str, list[dict]]:
    """(group, check-age entries) for REVIVE.json's packet list."""
    info = packet.get("previous_build") or {}
    return info.get("group", UNKNOWN), list((info.get("check_newer") or {}).values())


def finding_label(key: str, comparison: dict | None) -> str:
    """A report line's suffix: the previous-build status and any check-age note; empty without a comparison."""
    if not comparison:
        return ""
    status = comparison["statuses"].get(key, UNKNOWN)
    text = f" [{phrase(status, comparison.get('build'), comparison.get('target_build'))}]"
    entry = (comparison.get("check_newer") or {}).get(key)
    return text + (f" [{newer_text(entry)}]" if entry else "")

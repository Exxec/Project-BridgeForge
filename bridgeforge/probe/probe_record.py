"""After a probe-group run: per-member verdicts, recording and the startup smoke (split from probe_group.py, 96.5 A6).

- `group_report`: attributes each probe FAIL line to the member whose content id it names, and each crash to the member
  whose jar threw (log-triage attribution), giving one verdict per member; `accepted_probe_findings` hides the lines the
  owner accepted.
- `record_group`: records LIVE_VALIDATED for the members that passed, and archives them with `--archive`.
- `smoke_group`: a startup-only boot of an installed group.
probe_group.py plans and installs the groups.
"""
from __future__ import annotations

import json
import re
from collections.abc import Collection
from pathlib import Path
from typing import Any

from bridgeforge.live.live_content_parity import apply_acceptances as apply_parity_acceptances
from bridgeforge.live.live_content_parity import parity_failure_lines, parity_findings
from bridgeforge.probe.probe_config import _refuse_non_rig
from bridgeforge.scan.scanner import _load_lenient_json_file

from .probe_group import SCHEMA_VERSION, ProbeGroupError, _mod_info

# The owner's standing reason for local-only revivals (owner decision 2026-09-27); defined in release.py since 96.6, where `archive`
# applies it too.
from bridgeforge.release import OWNER_STANDING_REASON  # noqa: F401

_PROBE_LINE = re.compile(r"BF-PROBE\|(?P<version>[^|]*)\|(?P<check>[^|]*)\|(?P<status>[^|]*)\|(?P<subject>[^|]*)\|(?P<detail>.*)$")
ACCEPTED_PROBE_FILE = Path("reports") / "probe_accepted.json"


def accepted_probe_findings(queue: Path, mods_dir: Path | None = None) -> dict[str, list[dict]]:
    """{mod id: [{"check", "subject", "reason"}]} from each tested workspace's working/reports/probe_accepted.json: probe FAIL
    lines the owner accepted, each with its reason (Magellan's hidden magellan_startigers faction builds no patrol and nothing in
    the mod spawns its fleets, GRP5C-20261006). An entry hides exactly one `check|subject` line; the verdict still lists it.
    A content-parity entry names one missing id as `"subject": "<kind>:<id>"` (live_content_parity.apply_acceptances)."""
    found: dict[str, list[dict]] = {}
    for mod_id, workspace in _workspaces_by_mod_id(queue, mods_dir).items():
        path = workspace / "working" / ACCEPTED_PROBE_FILE if workspace is not None else None
        if path is None or not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entries = [item for item in data.get("accepted", []) if isinstance(item, dict) and item.get("check") and item.get("subject") and item.get("reason")]
        if entries:
            found[mod_id] = entries
    return found


# Library packages a mod's optional integration classes extend: a NoClassDefFoundError naming one of these, while that library is not
# enabled in the rig, means the integration is simply inactive. Only well-known libraries are listed; anything else stays a FAIL.
OPTIONAL_LIBRARY_PACKAGES = {"org/lazywizard/console/": "lw_console", "lunalib/": "lunalib", "org/magiclib/": "MagicLib",
                             "org/lazywizard/lazylib/": "lw_lazylib", "org/lazywizard/radar/": "lw_radar",
                             "exerelin/": "nexerelin", "second_in_command/": "second_in_command",
                             "data/scripts/campaign/bases/VayraRaiderBaseBarEvent": "vayrasector"}  # last three: REG-20261012 SEEKER, Nightcross, Kadur Remnant


_NO_CLASS_DEF = re.compile(r"NoClassDefFoundError: (\S+)")


def condition_met(item: dict, details: list[str], enabled: Collection[str] | None) -> bool:
    """Whether an acceptance's own condition holds in this run. `only_while_missing` ({"mod", "class"}, written by `class-rule`, 95.1):
    it covers a line only while that mod is not enabled and every such line fails for exactly that missing class, so a run with the mod
    enabled, or another error, is a finding again. An unknown enabled list does not meet it. An entry without a condition always applies."""
    if "only_while_missing" not in item:
        return True
    needs = item["only_while_missing"]
    if not isinstance(needs, dict) or not needs.get("mod") or not needs.get("class") or enabled is None or needs["mod"] in enabled:
        return False
    missing = [_NO_CLASS_DEF.search(detail) for detail in details]
    return bool(missing) and all(match is not None and match[1] == needs["class"] for match in missing)


# Set aside in the report: module-info.class is not a class at all. A sandbox refusal ("File access and reflection are not allowed
# to scripts") was set aside too until 104.15 (owner 2026-12-21): the sweep loads through the game's own script loader, so it is the
# failure a player meets when that class loads (RC8-40). It is now the member's FAIL, unless probe_accepted.json accepts the line.
_SWEEP_ARTEFACT = re.compile(r"module-info is not a class")
# The one bounty FAIL a gated bounty's absent mods explain: MagicLib holds no spec for the id
# (probe-mod/data/scripts/bfprobe/MagicBountyCheck.java). A spawn, faction or flagship FAIL stays a failure (104.17 review).
_BOUNTY_NOT_LOADED = "MagicLib has no bounty data for this id (not loaded)"


# A ship AI's own debug prints, logged at ERROR level by the mod; every one of 7 group-13 members read UNCLEAR because of them.
_DEBUG_CHATTER = re.compile(r"^Cloak AI: (?:Running|No valid Target\.)\s*$")


def _enabled_mod_ids(mods_dir: Path | None) -> set[str] | None:
    """Mod ids in the rig's enabled_mods.json, or None when it cannot be read (then nothing is treated as optional)."""
    try:
        data = json.loads((Path(mods_dir) / "enabled_mods.json").read_text(encoding="utf-8")) if mods_dir is not None else None
    except (OSError, ValueError):
        return None
    ids = data.get("enabledMods") if isinstance(data, dict) else None
    return {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else None


def _missing_optional_library(detail: str, enabled: set[str]) -> str | None:
    found = _NO_CLASS_DEF.search(detail)
    if not found:
        return None
    for prefix, library in OPTIONAL_LIBRARY_PACKAGES.items():
        if found.group(1).startswith(prefix) and library not in enabled:
            return library
    return None


def _missing_bounty_mods(config: dict, subject: str, enabled: set[str]) -> list[str]:
    """The `required_mods_id` of bounty `<mod id>/<bounty id>` that the run did not enable ([] when it names none, or all are on)."""
    mod_id, _, bounty = subject.partition("/")
    required = ((config.get("bounty_required_mods") or {}).get(mod_id) or {}).get(bounty) or []
    return [mod for mod in required if isinstance(mod, str) and mod not in enabled]


_ROUND_OR_COMBAT_START = re.compile(r"BF-PROBE\|[^|]*\|(?:combat-round\|INFO\|round (?P<round>\d+) of (?P<total>\d+)\|hulls (?P<hulls>\d+-\d+)"
                                    r"|probe\|INFO\|combat\|START)")


def combat_rounds(log_text: str) -> dict:
    """Which slices of the probe's combat plan started a battle: the round the game defined last before each `combat START`.
    Probe 0.3.2 and earlier advanced the round on every definition of the mission, and the game defines it again after each
    battle, so with two rounds the second battle fought round 1 again and round 2 never fought (G1-LIVE3, G2,
    G2B-LIVE-0985a-20261117); a restart click that starts nothing leaves its round out too (UAF, SR3-LIVE-0985a-20261117)."""
    planned, started, last, hulls = 0, [], None, {}
    for match in _ROUND_OR_COMBAT_START.finditer(log_text):
        if match["round"]:
            last, planned = int(match["round"]), max(planned, int(match["total"]))
            hulls[last] = match["hulls"]
        elif last is not None:
            started.append(last)
    missing = [number for number in range(1, planned + 1) if number not in started]
    # Probe 0.3.4 (96.13): why each battle ended and who was left; "side-wiped" and "engine-ended" are battles won early.
    ended = [{"reason": m["reason"], "detail": m["detail"]} for m in _COMBAT_END.finditer(log_text)]
    # A round the game never defined (a run stopped in an earlier round) has no hull range in the log.
    return {"planned": planned, "started": started, "missing": missing, "missing_hulls": [hulls.get(number, "?") for number in missing],
            "ended": ended}


_COMBAT_END = re.compile(r"BF-PROBE\|[^|]*\|combat-end\|[A-Z]+\|(?P<reason>[a-z-]+)\|(?P<detail>[^\r\n]*)")
_COMBAT_DEPLOYMENT = re.compile(r"BF-PROBE\|[^|]*\|combat-deployment\|[A-Z]+\|(?P<ship>[^|]*)\|hull=(?P<hull>[^ |\r\n]+)")
LOADOUT = " as "  # ProbeConfig.LOADOUT: an extra loadout's ship is named "<hull> as <variant>" (93.30)
_COMBAT_ROUND = re.compile(r"BF-PROBE\|[^|]*\|combat-round\|")


def combat_undeployed(log_text: str, config: dict) -> dict | None:
    """The planned hulls (the probe config's `hulls`) that never logged `combat-deployment`, or None when no battle was planned
    in the log. P034-BULTACH-20261122 deployed 67 of 108: the rest waited in reserve until the battle's time ran out (93.67).
    A round that never started leaves its hulls here too."""
    if not _COMBAT_ROUND.search(log_text):
        return None
    planned = list(dict.fromkeys(hull for hull in config.get("hulls") or [] if isinstance(hull, str)))  # once each
    ships = {(match["ship"], match["hull"]) for match in _COMBAT_DEPLOYMENT.finditer(log_text)}
    deployed = {hull for ship, hull in ships if LOADOUT not in ship}  # an extra loadout's ship does not stand in for the planned one
    result: dict = {"planned": len(planned), "deployed": sum(1 for hull in planned if hull in deployed),
                    "missing": sorted(hull for hull in planned if hull not in deployed)}
    extra = config.get("extra_loadouts") or {}
    if extra:
        result["loadouts"] = {"planned": len(extra), "missing": sorted(v for v, hull in extra.items() if (f"{hull}{LOADOUT}{v}", hull) not in ships)}
    return result


# Greedy to the line's last `]`: a folder name may hold one (review of 93.65, 2026-11-20).
_MOD_LOAD_ERROR = re.compile(r"ModManager\s+-\s+Error loading mod from \[(?P<path>.+)\]\s*$")


def mod_load_failures(log_text: str, mods_dir: Path | None, enabled: set[str] | None = None) -> list[dict]:
    """[{folder, mod_id (None when unknown), reason}] for each mod the game could not load. RC7 logs
    `ModManager - Error loading mod from [..\\mods\\<folder>]` and the reason on the next line, then plays on without it:
    P1B-CAR-20261120's gene carrier lacked `description` and the run, vanilla plus the probe, read PASS (2026-11-20). A mod
    that is not enabled is left out: RC7 reads every folder's mod_info, and LOBSTER-SUB-20261120 logged the disabled old
    carrier's failure too."""
    from bridgeforge.mod_files import read_mod_info

    lines, found = log_text.splitlines(), []
    enabled = _enabled_mod_ids(mods_dir) if enabled is None else enabled  # a past run's own list, from its manifest (93.29)
    for i, line in enumerate(lines):
        match = _MOD_LOAD_ERROR.search(line)
        if not match:
            continue
        folder = re.split(r"[\\/]", match["path"].rstrip("\\/"))[-1]
        reason = lines[i + 1].split(" - ", 1)[-1].strip() if i + 1 < len(lines) else ""
        info = read_mod_info(Path(mods_dir) / folder) if mods_dir is not None and (Path(mods_dir) / folder).is_dir() else None
        mod_id = info.get("id") if isinstance(info, dict) and isinstance(info.get("id"), str) else None
        if mod_id is not None and enabled is not None and mod_id not in enabled:
            continue  # the game reads every folder's mod_info; a broken one it was not asked to enable changes nothing
        entry = {"folder": folder, "mod_id": mod_id, "reason": reason[:200]}
        if entry not in found:  # the launcher and the game may log the same failure twice
            found.append(entry)
    return found


def _interruption(log: Path) -> dict | None:
    """100.10: input the harness did not send during the run (interruption.judge_run); the report says so, record refuses."""
    from bridgeforge.live.interruption import judge_run

    return judge_run(Path(log))


_LAYOUT_KINDS = {"system": "systems", "type": "planet_types"}  # campaign-layout subject prefix -> content_parity kind


def _layout_owners(config: dict) -> dict[str, str]:
    """{"system:<name>" or "type:<id>": mod id} from each member's own content_parity: a group's campaign-layout lines name a
    system or a body type, not a content id. A name two members list has no owner. RC10-WHC1-0985a-20261218 (2026-12-18):
    Content's dark-star types and Core's Hybrasil Echo all went to the group, so neither member's acceptance applied (100.16)."""
    seen: dict[str, set[str]] = {}
    for mod_id, kinds in (config.get("content_parity") or {}).items():
        for prefix, kind in _LAYOUT_KINDS.items():
            for name in (kinds or {}).get(kind) or []:
                seen.setdefault(f"{prefix}:{name}", set()).add(mod_id)
    return {subject: next(iter(mods)) for subject, mods in seen.items() if len(mods) == 1}


def _accepting_member(check: str, subject: str, accepted: dict[str, list[dict]] | None, members) -> str | None:
    """The first member (in sorted order) whose acceptances name exactly this `check|subject`, or None."""
    return next((mod_id for mod_id in sorted(members) if any(a["check"] == check and a["subject"] == subject
                                                             for a in (accepted or {}).get(mod_id, []))), None)


# The content-id kinds a FAIL line's subject is matched against, in group_members.
CONTENT_KINDS = ("hulls", "variants", "wings", "items", "factions", "commodities", "missions", "classes")
# Summary lines repeating per-item FAIL lines above them: (check, subject) -> (the per-item lines' check, their subject prefixes).
# mission-fleets counts the probe's `content-ids|mission-variant:<id>` and `mission-wing:<id>` lines (CampaignProbeScript
# checkMissionFleets); the other two count their own check's lines.
SUMMARY_ITEMS = {("market-supply", "commodities"): ("market-supply", ()),
                 ("mission-fleets", "all-missions"): ("content-ids", ("mission-variant:", "mission-wing:")),
                 ("class-sweep", "all-classes"): ("class-sweep", ()),
                 ("hullmod-descriptions", "all-hullmods"): ("hullmod-descriptions", ()),
                 ("content-ids", "all-content"): ("content-ids", ("variant:", "wing:", "item:"))}  # 106.2: one member's bad id stopped every other member's record
SUMMARY_LINES = frozenset(SUMMARY_ITEMS)


def content_subject(subject: str) -> str:
    """The content id a FAIL line's subject names: `variant:x` -> x, `<mod>/<bounty>` -> <mod>, `commodity@industry` -> commodity."""
    return subject.split(":", 1)[-1].split("/", 1)[0].split("@", 1)[0]


class LineOwners:
    """The one attribution of a probe FAIL line (`check`, `subject`) to a group member, shared by `group_report` and
    `group_accept._key_owner` (100.21): RC10-WHC1-0985a-20261218 left Wide Horizons Core out for its class-sweep lines, and
    `_key_owner`, which knew none of group_report's layout and acceptance rules, gave `mod-systems`, `system:Hybrasil Echo` and
    `class-sweep|all-classes` to no one, so the whole record stopped instead of recording Content."""

    def __init__(self, config: dict, accepted: dict[str, list[dict]] | None = None) -> None:
        self.members = config.get("group_members") or {}
        self.accepted = accepted
        self.listing: dict[str, list[str]] = {}  # content id -> the members listing it, in member order
        for mod_id, ids in self.members.items():
            for kind in CONTENT_KINDS:
                for item in (ids.get(kind) or [] if isinstance(ids, dict) else []):
                    owners = self.listing.setdefault(item, [])
                    if mod_id not in owners:
                        owners.append(mod_id)
        self.layout = {subject: mod_id for subject, mod_id in _layout_owners(config).items() if mod_id in self.members}

    def shared(self, check: str, subject: str) -> bool:
        """Two or more members list the content id this line names (an addon overriding a base hull)."""
        return check != "campaign-layout" and len(self.listing.get(content_subject(subject)) or []) > 1

    def owner(self, check: str, subject: str, *, first_listed: bool = True) -> str | None:
        """The member a FAIL line belongs to, or None. A content id two members list goes to the first listed with
        `first_listed` (group_report's verdicts), to no one without it (leaving a member out must not guess)."""
        content = content_subject(subject)
        if check == "campaign-layout":
            mod_id = self.layout.get(subject)
        else:
            listing = self.listing.get(content) or []
            mod_id = listing[0] if len(listing) == 1 or (listing and first_listed) else None
            if listing and mod_id is None:
                return None
        if mod_id is None and check in ("campaign-layout", "combat-perf", "market-supply", "hullmod-descriptions") and len(self.members) == 1:
            mod_id = next(iter(self.members))  # a sector-layout line names a system, not a content id: with one member it is that member's
        if mod_id is None and check == "campaign-layout":
            # A line no member owns (`mod-systems` is one line for the whole group): a member that accepted exactly this line
            # takes it, so its acceptance applies (100.16). Not combat-perf: a runaway field in a group stays the group's.
            mod_id = _accepting_member(check, subject, self.accepted, self.members)
        if mod_id is None and check == "bounty" and content in self.members:
            # A MagicLib bounty line names "<mod id>/<bounty id>", not a content id; YunruCore's eight went to the group and its
            # own acceptances could not apply (P962YC-LIVE-0985a-20261119).
            mod_id = content
        return mod_id

    def summary_owner(self, check: str, subject: str, keys: list[str] | tuple) -> str | None:
        """A summary line (`class-sweep|all-classes`) belongs to the member every per-item line it summarises (the FAIL keys
        `check|subject` in `keys`) belongs to, or to no one when they belong to several, to none, or one has no owner."""
        item_check, prefixes = SUMMARY_ITEMS[(check, subject)]
        items = [(c, s) for c, _, s in (key.partition("|") for key in keys)
                 if c == item_check and (c, s) not in SUMMARY_ITEMS and (not prefixes or s.startswith(prefixes))]
        found = {self.owner(c, s, first_listed=False) for c, s in items}
        return found.pop() if len(found) == 1 and None not in found else None


_NAMED_MOD = re.compile(r"\bmod=([^\s;,]+)")


def _add_warning(match: re.Match, owners: LineOwners, verdicts: dict, unattributed: list[str]) -> None:
    """A probe WARN line goes to the member it is about: the mod its detail names (a hull mod's line does), else the owner a FAIL line
    of the same subject would have."""
    if (match["check"], match["subject"]) in SUMMARY_LINES:
        return
    named = _NAMED_MOD.search(match["detail"])
    mod_id = named[1] if named and named[1] in verdicts else owners.owner(match["check"], match["subject"])
    into = verdicts[mod_id].setdefault("warnings", []) if mod_id else unattributed
    entry = f"{match['check']}|{match['subject']}|{match['detail'].strip()[:200]}"
    if entry not in into:  # a check that runs every interval says the same again
        into.append(entry)


def group_report(log: Path, config: dict, mods_dir: Path | None = None, accepted: dict[str, list[dict]] | None = None,
                 enabled: list[str] | None = None) -> dict:
    """One verdict per member: probe FAIL lines matched by the content id or faction they name, and crashes
    by the mod whose jar threw (log-triage attribution). Unmatched FAILs are reported for the group. `accepted` moves the
    named FAIL lines of a member to its `accepted` list (see accepted_probe_findings); they no longer fail it."""
    from bridgeforge.log_triage import triage_log

    members = config.get("group_members") or {}
    owners = LineOwners(config, accepted)
    verdicts: dict[str, dict[str, Any]] = {mod_id: {"failures": [], "crashes": []} for mod_id in members}
    unattributed: list[str] = []
    seen_content, filler_sides, optional_integrations, sweep_artefacts, conditional_bounties = False, [], [], [], []
    other_bounty_fails: set[str] = set()
    unattributed_warnings: list[str] = []
    # `enabled`: the run's own enabled ids (its manifest's, 93.29 review); without them, the rig's enabled_mods.json now
    active = set(enabled) if enabled is not None else _enabled_mod_ids(mods_dir)
    log_text = Path(log).read_text(encoding="utf-8", errors="replace")
    for line in log_text.splitlines():
        match = _PROBE_LINE.search(line)
        if not match:
            continue
        if match["status"] == "FAIL" and match["check"] == "class-sweep":
            if _SWEEP_ARTEFACT.search(match["detail"]):
                sweep_artefacts.append(match["subject"])
                continue
            library = _missing_optional_library(match["detail"], active) if active is not None else None
            if library:
                # A class of a mod's optional integration (Console Commands commands, LunaLib refit buttons) that extends a library nobody
                # enabled: the game never loads it, so this is not a defect (REG-20261012-G2, Bionic Alteration).
                optional_integrations.append({"class": match["subject"], "library": library})
                continue
        if match["status"] == "FAIL" and match["check"] == "bounty" and active is not None and _BOUNTY_NOT_LOADED in match["detail"]:
            missing = _missing_bounty_mods(config, match["subject"], active)
            if missing:
                # Owner 2026-12-21 (104.17): a bounty whose required_mods_id the run did not enable is conditional, not a failure;
                # MagicLib loads it only with those mods (Locked and Loaded, RC10LV-G24-0985a-20261221; YunruCore 2026-11-19).
                conditional_bounties.append({"bounty": match["subject"], "requires": missing})
                continue
        if match["status"] == "FAIL" and match["check"] == "bounty":
            other_bounty_fails.add(match["subject"])  # its key stays: record must not set it aside with a conditional line
        if match["check"] == "content-ids" and match["subject"] == "all-content":
            seen_content = True
        if match["check"] == "combat-filler" and match["status"] == "INFO":
            if match["subject"] not in filler_sides:
                filler_sides.append(match["subject"])  # ROADMAP P15 31.13: vanilla ships stood in for a side
        if match["check"] in ("content-parity", "campaign-perf", "gene-expression") and match["subject"] != match["check"]:
            # A subject equal to the check is the whole stage having thrown (CampaignProbeScript.runCheck): nothing was compared (106.2).
            continue  # judged by live_content_parity / campaign_perf below, per mod; a gene's checks by genome/expression.py
        if match["status"] == "WARN":
            _add_warning(match, owners, verdicts, unattributed_warnings)
        if match["status"] != "FAIL":
            continue
        if (match["check"], match["subject"]) in SUMMARY_LINES:
            continue  # a summary line repeating the per-item FAIL lines above it
        mod_id = owners.owner(match["check"], match["subject"])
        entry = f"{match['check']}|{match['subject']}|{match['detail'].strip()[:200]}"
        if mod_id and any(a["check"] == match["check"] and a["subject"] == match["subject"] and condition_met(a, [match["detail"]], active)
                          for a in (accepted or {}).get(mod_id, [])):
            verdicts[mod_id].setdefault("accepted", []).append(entry)
            continue
        (verdicts[mod_id]["failures"] if mod_id else unattributed).append(entry)
    # A member the game could not load fails, whatever else passed; another mod that did not load is the group's problem.
    for failure in mod_load_failures(log_text, mods_dir, active):
        entry = f"mod-load|{failure['folder']}|{failure['reason']}"
        (verdicts[failure["mod_id"]]["failures"] if failure["mod_id"] in verdicts else unattributed).append(entry)
    # 77.17: a shortfall between what the working copy defines and what the game loaded fails that member (excess is information).
    parity = parity_findings(log, config)
    for mod_id, lines in apply_parity_acceptances(parity, accepted).items():  # owner-accepted "<kind>:<id>" entries (2026-11-17)
        if mod_id in verdicts:
            verdicts[mod_id].setdefault("accepted", []).extend(lines)
    for mod_id, lines in parity_failure_lines(parity).items():
        if mod_id in verdicts:
            verdicts[mod_id]["failures"].extend(lines)
    from bridgeforge.campaign_perf import campaign_perf_summary

    perf = campaign_perf_summary(log, slow_p95_ms=config.get("campaign_perf_p95_ms") or None)
    triage = triage_log(log, mods_dir=mods_dir) if mods_dir is not None else triage_log(log)
    for event in triage["fatal"] + triage["mod_errors"]:
        # A JVM crash names the mod owning its nearest Java frame (ROADMAP 36.4); a log exception its suspect.
        suspect = event.get("suspect") or event.get("top_mod")
        if _DEBUG_CHATTER.match(str(event.get("message"))):
            continue
        text = f"{event.get('matched_rule') or event.get('level')}: {str(event.get('message'))[:160]}"
        (verdicts[suspect]["crashes"] if suspect in verdicts else unattributed).append(text)
    # combat-perf FAIL (probe 0.2.24): a runaway field in a group of several members belongs to the group, so it is UNCLEAR.
    group_crash = any(not item.startswith(("content-ids", "faction", "planet", "rings", "submarket", "fleet", "setup", "combat", "market-supply"))
                      or item.startswith("combat-perf") for item in unattributed) or (triage["counts"]["FATAL"] and not any(v["crashes"] for v in verdicts.values()))
    for mod_id, verdict in verdicts.items():
        if verdict["failures"] or verdict["crashes"]:
            verdict["verdict"] = "FAIL"
        elif group_crash:
            verdict["verdict"] = "UNCLEAR"  # a crash no member's jar owns: rerun the member alone to clear it
        else:
            verdict["verdict"] = "PASS" if seen_content else "INCOMPLETE"
    return {"schema_version": SCHEMA_VERSION, "mode": "PROBE_GROUP_REPORT", "log": str(log),
            "content_ids_ran": seen_content, "fatal": triage["counts"]["FATAL"], "mod_errors": triage["counts"]["MOD-ERROR"],
            "members": verdicts, "content_parity": parity, "campaign_perf": perf, "unattributed": unattributed, "unattributed_warnings": unattributed_warnings, "combat_filler_sides": filler_sides,
            "combat_rounds": combat_rounds(log_text), "combat_undeployed": combat_undeployed(log_text, config),
            "optional_integration_classes": optional_integrations, "sweep_artefact_classes": sweep_artefacts,
            "conditional_bounties": [item for item in conditional_bounties if item["bounty"] not in other_bounty_fails],
            "interruption": _interruption(log),
            "note": "INCOMPLETE means the probe's content-ids check never ran (start a New Game and wait one in-game day)."}


def _workspaces_by_mod_id(queue: Path, mods_dir: Path | None = None) -> dict[str, Path | None]:
    """{mod id: the workspace that was tested}. `install` copies a member to <rig>/mods/<workspace name>, so a rig
    folder with that id and a same-named workspace decides. Otherwise one workspace per id; two or more is None
    (ambiguous). SEEKER-SOLO2-20260928 recorded and archived the old `SEEKER` workspace, not the tested SEEKER-0.6,
    because the first workspace by name won."""
    candidates: dict[str, list[Path]] = {}
    for workspace in sorted(p for p in Path(queue).iterdir() if p.is_dir() and not p.name.startswith("_")):
        mod_id = _mod_info(workspace / "working").get("id")
        if isinstance(mod_id, str) and mod_id:
            candidates.setdefault(mod_id, []).append(workspace)
    from bridgeforge.live.live_variants import staged_for

    compared = staged_for(Path(mods_dir).parent) if mods_dir is not None else {}  # 88.4: a build's folder stands for its workspace
    in_rig: dict[str, set[str]] = {}
    if mods_dir is not None and Path(mods_dir).is_dir():
        for folder in sorted(Path(mods_dir).iterdir()):
            mod_id = _mod_info(folder).get("id") if folder.is_dir() else None
            if isinstance(mod_id, str):
                in_rig.setdefault(mod_id, set()).add(compared.get(folder.name, folder.name))
    found: dict[str, Path | None] = {}
    for mod_id, workspaces in candidates.items():
        tested = [w for w in workspaces if w.name in in_rig.get(mod_id, set())]
        found[mod_id] = tested[0] if len(tested) == 1 else workspaces[0] if len(workspaces) == 1 else None
    return found


# "CampaignGameManager  - Saving to ..\saves/save_LewisVerdun_4976405174046756277..." (0.98.5a-RC7 log, G3-LIVE-0985a-20261117).
_SAVING_TO = re.compile(r"CampaignGameManager\s+-\s+Saving to (?P<path>.+?)\.\.\.\s*$", re.MULTILINE)


def run_save_made_with(rig: Path, log_text: str, reader) -> dict | None:
    """What the run's own save records: the last folder its log says the game saved to, read with `reader`. None when the run
    saved nothing. The rig's newest save was read before, so a group recorded after a later run described that run's save:
    G3-LIVE-0985a-20261117 (KoC) listed Tania's mods (ROADMAP-3 item 93.38, 2026-11-17). Only the path's last part is looked
    up, and only as a `save_*` folder of the rig's own saves/, so a path in the log never leads outside the rig."""
    names = [re.split(r"[\\/]", match.group("path").strip())[-1] for match in _SAVING_TO.finditer(log_text)]
    names = [name for name in names if re.fullmatch(r"save_[^\\/]+", name)]
    folder = Path(rig) / "saves" / names[-1] if names else None
    return reader(folder) if folder is not None and folder.is_dir() else None


def evaluate_member_scenarios(log: Path, workspaces: dict[str, Path]) -> dict[str, dict]:
    """{mod id: scenario block} for every tested workspace whose working copy has a PROBE_SCENARIO.json, judged against the game log.
    An invalid scenario file is recorded as an ERROR block (verdict INCOMPLETE) rather than hiding the run."""
    from bridgeforge.probe.probe_scenario import ScenarioError, evaluate_expectations, load_for_working

    text = Path(log).read_text(encoding="utf-8", errors="replace")
    blocks: dict[str, dict] = {}
    for mod_id, workspace in workspaces.items():
        try:
            scenario = load_for_working(workspace / "working")
        except ScenarioError as exc:
            blocks[mod_id] = {"verdict": "INCOMPLETE", "required": ["scenario-file"], "failed": [], "not_observed": ["scenario-file"],
                              "expectations": {}, "error": str(exc)}
            continue
        if scenario is not None:
            blocks[mod_id] = {**evaluate_expectations(text, scenario), "settings_staged": sorted(scenario["settings"])}
    return blocks


def record_group(log: Path, config: dict, queue: Path, rig: Path, *, test_id: str, archive: bool = False,
                 done_dir: Path | None = None, policy_path: Path | None = None, today: str | None = None,
                 refresh: bool = False, accept: bool = False, note: str | None = None,
                 observe_exit: bool = False, enabled: list[str] | None = None) -> dict:
    """After a group run: mark every PASS member LIVE_VALIDATED in its report; with `archive`, record the owner's
    standing local-only licence where none exists, archive it into Done/ and copy its zip to Done/'s top level
    (ROADMAP P15 item 31.1; replaces the session's record_group.py and shell loop)."""
    import re
    import shutil
    from datetime import date

    from bridgeforge.archive import ArchiveError, archive_mod
    from bridgeforge.release import apply_standing_licence

    from bridgeforge.live.live_variants import refusal_for

    refused = refusal_for(config.get("live_variants"))
    if refused:
        raise ProbeGroupError(refused)
    today = today or date.today().isoformat()
    from bridgeforge.live.interruption import VERDICT, judge_run

    interrupted = judge_run(Path(log))
    if interrupted:  # 100.10: a person used the machine during the run; nothing is recorded from it
        return {"schema_version": SCHEMA_VERSION, "mode": "PROBE_GROUP_RECORD", "test_id": test_id, "probe_version": None,
                "recorded": [], "archived": [], "skipped": [], "run_record": None, "known_noise": None, "snapshot": None,
                "stopped": {"why": f"{VERDICT}: {interrupted['foreign']} inputs the harness did not send, the first at "
                                   f"{interrupted['first']}; run the group again with nobody at the machine", "interruption": interrupted}}
    accepted = accepted_probe_findings(queue, Path(rig) / "mods")
    report = group_report(log, config, mods_dir=Path(rig) / "mods", accepted=accepted, enabled=enabled)
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    version = (re.search(r"BF-PROBE\|(\d+\.\d+\.\d+)\|", text) or [None, "?"])[1]
    workspaces = {mod_id: found for mod_id, found in _workspaces_by_mod_id(queue, Path(rig) / "mods").items() if found is not None}  # None: two hold the id
    # ROADMAP 36.6: one run record joining inputs and outputs (`write_record` below).
    from bridgeforge.live.live_accept import records_run
    from bridgeforge.live.live_trust import archive_gate, auto_explain_shipped, save_made_with, write_run_record
    from bridgeforge.rig.rig_up import read_rig_state
    from bridgeforge.log_triage import triage_log
    from bridgeforge.rig.rig_doctor import DEFAULT_CORE_BASELINE_RELATIVE, _repo_root

    tested = [workspaces[m] for m in sorted(report["members"]) if m in workspaces]
    from bridgeforge.genome.boot import staged_boot_workspaces

    boot = staged_boot_workspaces(tested)
    if boot:  # a gene boot run is evidence about a gene, never a revival's validation (94.G2)
        raise ProbeGroupError(f"{', '.join(w.name for w in boot)}: a gene boot copy (gene boot stage); read the run with "
                              f"`gene boot evaluate`, never record or archive it.")
    scenario_blocks = evaluate_member_scenarios(log, {m: workspaces[m] for m in sorted(report["members"]) if m in workspaces})
    if scenario_blocks:
        from bridgeforge.probe.probe_scenario import apply_to_verdicts

        apply_to_verdicts(report["members"], scenario_blocks)
    exit_observed, exit_code = None, None  # no flag: the record is exactly what it was
    if observe_exit:  # opt-in: the exit `probe-group live --natural-exit` observed; absent file stays UNKNOWN/None
        from bridgeforge.exit_observation import read_exit_observation

        exit_observed, exit_code = read_exit_observation(Path(rig), test_id)
    # R1: the one evidence evaluator, shared with `accept`. No manifest, no bound provenance.
    from bridgeforge.run_manifest import ManifestError, evaluate_run, read_manifest

    try:
        manifest = read_manifest(Path(rig), test_id)
    except ManifestError:
        manifest = None
    refused = refusal_for((manifest or {}).get("compared_builds"))
    if refused:  # also when the config was rewritten between the install and the run
        raise ProbeGroupError(refused)
    evidence = evaluate_run(Path(rig), manifest, Path(log), mods_dir=Path(rig) / "mods",
                            member_verdicts={m: v["verdict"] for m, v in report["members"].items()})
    from bridgeforge.exercised import hollow_mods, hollow_warnings, parse_exercised, tally_note

    exercised = parse_exercised(text)
    hollow = hollow_mods(exercised, sorted(report["members"]))

    def write_record(refused_members) -> dict:
        """Written once what is accepted is known: a PASS in this record opens the archive gate, so a member the record stops on or
        leaves out must not get one (106.2)."""
        verdicts = {m: NOT_ACCEPTED if m in refused_members and v["verdict"] == "PASS" else v["verdict"] for m, v in report["members"].items()}
        return write_run_record(queue, test_id, tested, triage=triage_log(log, mods_dir=Path(rig) / "mods"),
                                verdicts=verdicts, probe_config=config,
                                core_baseline=_repo_root() / DEFAULT_CORE_BASELINE_RELATIVE, today=today,
                                save_made_with=run_save_made_with(Path(rig), text, save_made_with), rig_state=read_rig_state(Path(rig)),
                                evidence=evidence, manifest=manifest, campaign_perf=report.get("campaign_perf"),
                                process_exit_code=exit_code, process_exit_observed=exit_observed,
                                scenario=scenario_blocks or None, exercised=exercised or None)

    recorded, skipped, archived = [], [], []
    passed: list[tuple[str, Path]] = []
    carry, stopped, left_out, others = None, None, {}, None
    bound = evidence["status"] == "ACCEPTABLE"
    unfought = report["combat_rounds"]["missing"] if bound and "combat" in evidence["expected_milestones"] else []
    if unfought or (accept and not bound):
        run_record = write_record(report["members"])
        return {"schema_version": SCHEMA_VERSION, "mode": "PROBE_GROUP_RECORD", "test_id": test_id, "probe_version": version,
                "recorded": [], "archived": [], "skipped": [], "run_record": str(Path(queue) / "_live" / f"{test_id}.json"),
                "stopped": {"why": f"the probe's battle never started for round(s) {', '.join(map(str, unfought))}" if unfought
                            else "the run is not bound to its staged inputs", "evidence_status": evidence["status"],
                            "problems": evidence["problems"] + [f"{m}: {p}" for m, v in sorted(evidence["members"].items()) for p in v["problems"]]}, "left_out": [],
                "known_noise": run_record["known_noise"], "snapshot": None}
    if accept or bound:
        # G5: record through live_accept.accept_run, carrying probe FAIL lines an earlier acceptance of the same mod version covers.
        from bridgeforge.group_accept import assess_group, context_of, split_uncovered, sweep_artefact_keys

        if accept and not (note or "").strip():
            raise ProbeGroupError("--accept needs --note: say what was run and seen (it is written into each report).")
        set_aside = sweep_artefact_keys(log)  # 104.14: module-info only
        set_aside |= {f"bounty|{item['bounty']}" for item in report.get("conditional_bounties") or []}  # 104.17
        carry = assess_group(log, tested, Path(rig) / "mods", context=context_of(manifest), set_aside=set_aside,
                             enabled={entry["id"] for entry in (manifest or {}).get("enabled") or []} if manifest else None)
        if carry["uncovered_keys"] or carry["uncovered_caught"]:
            # 98.23 (m): leave out only the members the uncovered lines belong to; a line no one member owns still stops the group.
            split = split_uncovered(carry, {m: v.get("failures") or [] for m, v in report["members"].items()},
                                    {m: workspaces[m] for m in sorted(report["members"]) if m in workspaces},
                                    context=context_of(manifest), config=config, accepted=accepted)  # group_report's attribution (100.21)
            if split["unattributed_keys"] or split["unattributed_caught"]:
                stopped = {"why": "findings no earlier acceptance of the same mod version covers, and no single member owns",
                           "uncovered_probe_fail": split["unattributed_keys"] or carry["uncovered_keys"],
                           "uncovered_caught_exceptions": split["unattributed_caught"] or carry["uncovered_caught"]}
                run_record = write_record(report["members"])
                return {"schema_version": SCHEMA_VERSION, "mode": "PROBE_GROUP_RECORD", "test_id": test_id, "probe_version": version,
                        "recorded": [], "archived": [], "skipped": [], "stopped": stopped, "left_out": [],
                        "run_record": str(Path(queue) / "_live" / f"{test_id}.json"), "known_noise": run_record["known_noise"], "snapshot": None}
            left_out = split["left_out"]
            names = [workspaces[m].name for m in sorted(left_out)]
            others = {"members": names, "keys": split["others_keys"], "caught": int(carry["caught"]) - split["kept_caught"],
                      "caught_ids": split["others_caught"]}
            carry = {**carry, "reason": split["reason"]}
    refused_ids = set(left_out)
    for mod_id, verdict in sorted(report["members"].items()):
        workspace = workspaces.get(mod_id)
        if mod_id in left_out:
            item = left_out[mod_id]
            skipped.append({"mod_id": mod_id, "verdict": verdict["verdict"], "workspace": workspaces[mod_id].name, "archive": "left out: "
                            + "; ".join(item["uncovered_probe_fail"] + item["uncovered_caught_exceptions"]) + " (no acceptance covers it)"})
            continue
        if verdict["verdict"] != "PASS" or workspace is None:
            skipped.append({"mod_id": mod_id, "verdict": verdict["verdict"], "workspace": workspace.name if workspace else None,
                            "archive": "" if workspace else "no single workspace: two or more share this mod id (rig folders too)"})
            continue
        path = workspace / "working" / "reports" / "REVIVAL_REPORT.md"
        body = path.read_text(encoding="utf-8").rstrip() if path.is_file() else f"# Revival report: {workspace.name}"
        if accept:
            from bridgeforge.live.live_accept import AcceptError, accept_run

            try:
                if not records_run(body, test_id):
                    accept_run(workspace, log, test_id=test_id, note=note or "", mods_dir=Path(rig) / "mods",
                               accept_findings=carry["reason"] if carry else None, today=today, write_record=False,
                               rig=rig, evidence=evidence, manifest=manifest, others=others, set_aside=set_aside)
            except AcceptError as exc:  # any other refusal stops the group here; members already recorded stay recorded
                stopped = {"why": str(exc), "workspace": workspace.name}
                refused_ids = set(report["members"]) - {m for m, _ in passed}
                skipped.append({"mod_id": mod_id, "verdict": "PASS", "workspace": workspace.name, "archive": f"accept refused: {exc}"})
                break
        elif not records_run(body, test_id, "## Live probe run"):
            from bridgeforge.game_version import rig_label

            # 96.5 A1: the heading named every rig "RC8 rig", and the body credited the owner with runs the harness played.
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body + f"\n\n## Live probe run {test_id} (group run, {rig_label(rig, core=(manifest or {}).get('rig_core'))})\n\n`bridgeforge probe-group report`: **PASS** "
                            f"(probe {version}: content-ids ran, no FAIL line for this mod; group triage FATAL={report['fatal']}, "
                            f"MOD-ERROR={report['mod_errors']}). {_what_ran(evidence, bound)}",
                            encoding="utf-8")
        recorded.append(workspace.name)
        passed.append((mod_id, workspace))
    run_record = write_record(refused_ids)  # before any archive: its gate (36.11) reads this run's shipped hashes
    unproven: list[str] = []
    for mod_id, workspace in passed if archive else []:
        apply_standing_licence(mod_id, _mod_info(workspace / "working").get("name"), live_date=today, policy_path=policy_path)
        done = Path(done_dir or Path(queue).parent / "Done")
        auto_explain_shipped(workspace)
        gate = archive_gate(workspace)
        if not gate["allowed"]:
            skipped.append({"mod_id": mod_id, "verdict": "PASS", "workspace": workspace.name, "archive": "; ".join(gate["problems"])})
            continue
        try:
            # `refresh` replaces an earlier archive of this mod in Done/ (`archive --refresh`): the owner's word each time, because
            # it moves that folder to Done/_replaced-<date>/, never deleting it (Omega Trauma 2026-10-06 and six stale archives 2026-10-11 were refreshed by hand).
            # An existing Done/<Mod> is moved to Done/_replaced-<date>/, never deleted (ROADMAP 60b).
            result = archive_mod(workspace, done, policy_path=policy_path, today=today, refresh=refresh, move_aside=True)
        except ArchiveError as exc:
            skipped.append({"mod_id": mod_id, "verdict": "PASS", "workspace": workspace.name, "archive": str(exc)})
            continue
        shutil.copy2(result["zip"], done / Path(result["zip"]).name)
        archived.append(workspace.name)
        unproven += [f"{workspace.name}: {line}" for line in result["jars_not_proven"]]
    snapshot_note = None
    if archived:
        from bridgeforge.state_snapshot import snapshot_after_archive
        snapshot_note = snapshot_after_archive(done)
    return {"schema_version": SCHEMA_VERSION, "mode": "PROBE_GROUP_RECORD", "test_id": test_id, "probe_version": version,
            "recorded": recorded, "archived": archived, "skipped": skipped, "stopped": stopped,
            "left_out": [{"mod_id": m, "workspace": workspaces[m].name, **left_out[m]} for m in sorted(left_out)],
            "run_record": str(Path(queue) / "_live" / f"{test_id}.json"), "known_noise": run_record["known_noise"], "snapshot": snapshot_note,
            "exercised": exercised, "hollow": hollow, "warnings": hollow_warnings(hollow) + unproven,
            "probe_warnings": {mod: found for mod, found in [*((m, v.get("warnings")) for m, v in report["members"].items()),
                                                             ("", report["unattributed_warnings"])] if found},
            "exercised_note": tally_note(text)}


NOT_ACCEPTED = "NOT_ACCEPTED"  # a member that passed the report and that the record refused: neither a PASS nor a FAIL of its files


def _what_ran(evidence: dict, bound: bool) -> str:
    """The plain record's closing lines: only what the log shows, and LIVE_VALIDATED only for a run bound to its staged files (106.2: every
    plain record said a New Game, a day and the combat mission were played, whatever the log held)."""
    if not bound:
        return "Not a validation: the run is not bound to its staged inputs (" + ("; ".join(evidence["problems"][:3]) or evidence["status"]) + ").\n"
    shown = [name.replace("_", " ") for name, seen in evidence["milestones"].items() if seen]
    return f"The log shows: {', '.join(shown) or 'no milestone'}.\n\nLIVE_VALIDATED\n"


# Load-time failures the game logs from CombatMain before any menu (saved rig logs, 2026-10-05/06): Metelson's rules.csv
# (GRP1-20261005, BIS4G6), duplicate names/rows (GRP10B, GRP4A), a missing class from a library not enabled.
SMOKE_LOAD_ERRORS = (
    re.compile(r"JSONException: Mismatched quotes"),
    re.compile(r"Missing close quote"),
    re.compile(r"Duplicate key \["),
    re.compile(r"NoClassDefFoundError"),
    re.compile(r"ClassNotFoundException"),
)


def smoke_load_errors(log: Path, limit: int = 8) -> list[str]:
    """Log lines that name a load-time failure, first `limit`, each trimmed; [] for a missing or clean log."""
    try:
        lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [line.strip()[:240] for line in lines if any(p.search(line) for p in SMOKE_LOAD_ERRORS)][:limit]


def smoke_group(rig: Path, bat_name: str | None = None, timeout: int = 240, log_name: str | None = None, direct=None) -> dict:
    """Boot the rig with the group `install` just enabled, unattended, and read the startup log (ROADMAP 60a).

    Catches what fails at load time before anyone is asked to play: a `rules.csv` with mismatched quotes, a duplicate
    key, a missing library, a Fatal dialog (Metelson, Free Stars Union, Ironclads, 2026-10-05/06). It starts the game
    with the rig's default launcher (`default_launcher`: Fast Rendering + Prepatcher, or `run-j25-direct.bat`, "direct" meaning
    without `starsector.exe`): the bat runs `StarfarerLauncher`, which shows the launcher window, so the boot clicks Play (`auto_click=True`), then stops at the main menu (ROADMAP-3 item 93.25). It
    cannot reach New Game generation (Tritachyon's missing industry crashed in onNewGame): the real run is still needed.
    Only java processes under the rig are ever stopped (`boot_test._running_java_under`).
    """
    import time

    from bridgeforge.boot_test import run_boot_test
    from bridgeforge.rig.default_launcher import launcher_for

    rig = Path(rig)
    _refuse_non_rig(rig)
    enabled_path = rig / "mods" / "enabled_mods.json"
    data = _load_lenient_json_file(enabled_path) if enabled_path.is_file() else None
    enabled = [item for item in (data.get("enabledMods") or []) if isinstance(item, str)] if isinstance(data, dict) else []
    if not enabled:
        raise ProbeGroupError(f"{enabled_path} lists no enabled mods: run `probe-group install N` first.")
    boot = run_boot_test(rig, enabled, timeout=timeout, log_name=log_name or f"SMOKE-{int(time.time())}", bat_name=launcher_for(rig, bat_name),
                         auto_click=True, direct=direct)
    counts = (boot.get("triage") or {}).get("counts") or {}
    fatal, errors = int(counts.get("FATAL", 0)), int(counts.get("MOD-ERROR", 0))
    load_errors = smoke_load_errors(Path(boot["log"])) if boot.get("log") else []
    if boot["status"] == "PASS" and fatal == 0 and errors == 0 and not load_errors:
        verdict = "SMOKE_PASS"
    elif boot["status"] == "PASS":
        verdict = "SMOKE_ERRORS"
    else:
        verdict = "SMOKE_FAIL"
    return {"verdict": verdict, "enabled_mods": enabled, "fatal": fatal, "mod_errors": errors, "load_errors": load_errors, "boot": boot}

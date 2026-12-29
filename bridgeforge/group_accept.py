"""`probe-group record --accept`: carry earlier accepted findings into a group acceptance (ROADMAP item 73 G5).

`live_accept.accept_run` refuses a log with probe FAIL lines or caught exceptions unless the owner gives a reason. In a group
run the log holds every member's lines, so the check is group-wide. A finding may be carried without asking again only when an
earlier acceptance covers it for the same mod version:

- a probe FAIL line (`check|subject`) listed in a member's `working/probe_accepted.json` (the standing, owner-written list), or in
  a `reports/live_accepted.jsonl` entry that `accept_run` wrote when it accepted that line for the member's current version;
- a caught exception, when such an entry lists that very exception (`caught_id`), and it is an entry of every tested member on its
  stack (of every tested member, when none is on it). Until 106.3 an entry held only how many there were; such a one still covers its own mod's exceptions, by number.

A finding not covered leaves out the member it belongs to (`split_uncovered`, ROADMAP-3 98.23 m): the other members are
recorded, never accepting that member's lines, and the result names it. A finding no single member owns (by
group_report's own attribution, probe_record.LineOwners, 100.21) stops the group: nothing is recorded, and the report names what is uncovered.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from bridgeforge.corpus.corpus_releases import version_text  # an object version joined (100.6)
from bridgeforge.jsonl_log import read_records
from bridgeforge.live.live_accept import ACCEPTED_LOG, caught_id, probe_fail_keys
from bridgeforge.mod_files import read_mod_info

_NOT_A_CLASS = re.compile(r"\bmodule-info is not a class\b")

if TYPE_CHECKING:
    from bridgeforge.probe.probe_record import LineOwners


def _current_version(workspace: Path) -> str:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    info = _load_lenient_json_file(workspace / "working" / "mod_info.json")
    return version_text(info.get("version")) if isinstance(info, dict) else ""


def context_of(manifest: dict | None) -> dict | None:
    """The part of a run's manifest an acceptance waiver depends on: the providers it ran with, the probe config and the launcher files.
    A waiver given in one environment does not carry to another (ROADMAP item 75 R1)."""
    if not manifest:
        return None
    from .run_manifest import summary_for_record

    summary = summary_for_record(manifest)
    return {"dependencies": {k: v["staged_sha256"] for k, v in summary["dependencies"].items()},
            "probe_config_sha256": summary["probe_config_sha256"], "launcher_files": summary["launcher_files"]}


def _earlier_entries(workspace: Path, context: dict | None = None) -> list[dict]:
    """Acceptances that still apply to the workspace: same mod version, plus the standing probe_accepted.json lines."""
    from bridgeforge.probe.probe_record import ACCEPTED_PROBE_FILE

    from bridgeforge.mod_info_version import stored_version  # a pre-100.6 record holds an object version's repr

    entries: list[dict] = []
    version = _current_version(workspace)
    for item in read_records(workspace / "reports" / ACCEPTED_LOG).records:
        # An entry without a recorded context (written before R1) never matches: a version alone is not the same circumstances.
        if (stored_version(item.get("version")) == version and str(item.get("reason") or "").strip()
                and context is not None and item.get("context") == context):
            entries.append({"keys": set(item.get("keys") or []), "caught": int(item.get("caught_distinct") or 0),
                            "caught_ids": set(item["caught"]) if isinstance(item.get("caught"), list) else None,
                            "reason": str(item["reason"]).strip(), "source": f"{workspace.name} {item.get('test_id')}", "workspace": workspace.name})
    standing = workspace / "working" / ACCEPTED_PROBE_FILE
    if standing.is_file():
        try:
            data = json.loads(standing.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for item in data.get("accepted", []) if isinstance(data, dict) else []:
            if isinstance(item, dict) and item.get("check") and item.get("subject") and str(item.get("reason") or "").strip():
                entries.append({"keys": {f"{item['check']}|{item['subject']}"}, "caught": 0, "reason": str(item["reason"]).strip(),
                                "source": f"{workspace.name} probe_accepted.json", "workspace": workspace.name, "item": item})
    return entries


def _condition_holds(entry: dict, details: dict[str, list[str]], enabled: set[str] | None) -> bool:
    """False for a standing entry whose own condition this run does not meet (probe_record.condition_met, 95.1)."""
    from bridgeforge.probe.probe_record import condition_met

    return "item" not in entry or all(condition_met(entry["item"], details.get(key, []), enabled) for key in entry["keys"])


def _covering(group: dict, groups: list[dict], tested: dict[str, Path], entries: list[dict]) -> list[dict]:
    """The earlier acceptances that cover one distinct caught exception, or [] when it is not covered. The version an entry was
    given for is its own mod's, so an exception with tested members on its stack needs an entry of each of them: another
    member's record of the same run says nothing about their version now. With no tested member on the stack any of them may be
    the cause (its data, say), so it needs an entry of every one (ROADMAP-3 106.3 C7)."""
    named = {tested[mod_id].name for mod_id in group.get("involved") or [] if mod_id in tested} or {workspace.name for workspace in tested.values()}
    listed = [e for e in entries if caught_id(group) in (e.get("caught_ids") or ()) and e.get("workspace") in named]
    if listed and named <= {e.get("workspace") for e in listed}:
        return listed
    owner = _caught_owner(group, tested)
    if owner is None:
        return []
    own = sum(1 for other in groups if _caught_owner(other, tested) == owner)
    return [e for e in entries if e.get("caught_ids") is None and e.get("workspace") == tested[owner].name and e["caught"] >= own]


def _fail_details(log: Path) -> dict[str, list[str]]:
    """{`check|subject`: the detail of each probe FAIL line with that key}."""
    from bridgeforge.probe.probe_record import _PROBE_LINE

    details: dict[str, list[str]] = {}
    for match in map(_PROBE_LINE.search, Path(log).read_text(encoding="utf-8", errors="replace").splitlines()):
        if match and match["status"] == "FAIL":
            details.setdefault(f"{match['check']}|{match['subject']}", []).append(match["detail"])
    return details


def _parity_entries(log: Path, workspaces: list[Path]) -> list[dict]:
    """Entries for the content-parity FAIL keys (`content-parity|mod=<id>`) that standing per-id acceptances fully cover.

    The probe logs one `content-parity|FAIL|mod=<id>|kind=<kind> missing <have>/<expected>: <ids>` line per kind, so its key never
    equals a `probe_accepted.json` entry's `content-parity|<kind>:<id>` (live_content_parity.apply_acceptances, ROADMAP-3 93.26).
    The key counts as covered only when every id of every such line of that mod is accepted and no list was capped (fewer ids
    listed than missing): Navarchy of Tania's G4B-LIVE-0985a-20261117 stopped here with its accepted Zufalliger Krieg system."""
    from bridgeforge.live.live_content_parity import _MISSING, _PARITY_LINE
    from bridgeforge.probe.probe_record import ACCEPTED_PROBE_FILE
    from bridgeforge.scan.scanner import _load_lenient_json_file

    try:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rows: dict[str, list[tuple[str, int, list[str]]]] = {}
    for line in text.splitlines():
        match = _PARITY_LINE.search(line)
        if not match or match["status"] != "FAIL":
            continue
        miss = _MISSING.match(match["detail"].strip())
        if not miss:
            rows.setdefault(match["mod"], []).append(("", 1, []))  # unparsed: never covered
            continue
        ids = [ident for ident in miss["ids"].replace(" ...", "").split(",") if ident]
        rows.setdefault(match["mod"], []).append((miss["kind"], int(miss["expected"]) - int(miss["have"]), ids))
    entries: list[dict] = []
    for workspace in workspaces:
        info = _load_lenient_json_file(workspace / "working" / "mod_info.json")
        mod_id = str(info.get("id") or "") if isinstance(info, dict) else ""
        if mod_id not in rows:
            continue
        try:
            data = json.loads((workspace / "working" / ACCEPTED_PROBE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        accepted = {}
        for item in data.get("accepted", []) if isinstance(data, dict) else []:
            if isinstance(item, dict) and item.get("check") == "content-parity" and str(item.get("reason") or "").strip():
                kind, _, ident = str(item.get("subject") or "").partition(":")
                if kind and ident:
                    accepted[(kind, ident)] = str(item["reason"]).strip()
        if all(kind and missing == len(ids) and all((kind, ident) in accepted for ident in ids) for kind, missing, ids in rows[mod_id]):
            used = sorted({accepted[(kind, ident)] for kind, _, ids in rows[mod_id] for ident in ids})
            entries.append({"keys": {f"content-parity|mod={mod_id}"}, "caught": 0, "reason": "; ".join(used),
                            "source": f"{workspace.name} probe_accepted.json", "workspace": workspace.name})
    return entries


def sweep_artefact_keys(log: Path) -> set[str]:
    """The class-sweep FAIL keys of `log` that are not a defect: an entry the game cannot load because it is not a class at all
    (`module-info`, a Java module descriptor), plus the `class-sweep|all-classes` summary when every class-sweep line it counts is
    one (ROADMAP-3 104.14). Not a sandbox refusal ("not allowed to scripts"): the sweep loads through the game's own script
    loader, so that is the failure a player meets (RC8-40). Not a class of a library the run did not enable: the owner's 11-27
    rule still needs it accepted."""
    from bridgeforge.probe.probe_record import _PROBE_LINE

    try:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    lines = [m for m in map(_PROBE_LINE.search, text.splitlines()) if m and m["check"] == "class-sweep" and m["status"] == "FAIL"]
    keys = {f"class-sweep|{m['subject']}" for m in lines}
    aside = {f"class-sweep|{m['subject']}" for m in lines if _NOT_A_CLASS.search(m["detail"])}
    # A key with a second FAIL line that is not "not a class" stays a finding.
    aside -= {f"class-sweep|{m['subject']}" for m in lines if not _NOT_A_CLASS.search(m["detail"])}
    items = [key for key in keys if key != "class-sweep|all-classes"]
    if aside and all(key in aside for key in items) and "class-sweep|all-classes" in keys:
        aside.add("class-sweep|all-classes")
    return aside


def assess_group(log: Path, workspaces: list[Path], mods_dir: Path | None = None, context: dict | None = None,
                 set_aside: set[str] | frozenset[str] = frozenset(), enabled: set[str] | None = None) -> dict:
    """What `accept_run` will ask a reason for in this log, and whether earlier acceptances of the members cover it.
    `set_aside`: probe FAIL keys that need no reason (sweep_artefact_keys). `enabled`: the run's enabled mods, for acceptances that
    hold only while a mod is missing.

    Returns {"keys", "caught", "uncovered_keys", "uncovered_caught", "reason", "covered_by"}; `reason` is the text to pass as
    accept_findings (None when the log has no findings), and the group may be accepted only when nothing is uncovered."""
    from .log_triage import triage_log

    logged = probe_fail_keys(log)
    keys = [key for key in logged if key not in set_aside]
    caught_info = triage_log(log, mods_dir=mods_dir)["caught_exceptions"]
    caught = int(caught_info.get("distinct") or 0)
    entries = [entry for workspace in workspaces for entry in _earlier_entries(workspace, context)]
    if any("only_while_missing" in entry.get("item", {}) for entry in entries):
        details = _fail_details(log)
        entries = [entry for entry in entries if _condition_holds(entry, details, enabled)]
    entries += _parity_entries(log, workspaces)
    covered = {key for entry in entries for key in entry["keys"]}
    covered |= _covered_summaries(logged, covered | set(set_aside))
    uncovered_keys = [key for key in keys if key not in covered]
    groups, tested = list(caught_info.get("groups") or []), {str((read_mod_info(workspace / "working") or {}).get("id") or ""): workspace for workspace in workspaces}
    covers = [_covering(group, groups, tested, entries) for group in groups]
    uncovered_caught = not all(covers)
    used = [entry for entry in entries if entry["keys"] & set(keys) or any(entry is e for cover in covers for e in cover)]
    return {"keys": keys, "caught": caught, "uncovered_keys": uncovered_keys, "uncovered_caught": uncovered_caught,
            "reason": _carried_reason(used) if keys or caught else None, "covered_by": sorted({entry["source"] for entry in used}),
            "caught_groups": groups, "entries": entries}


def _covered_summaries(keys: list[str], covered: set[str]) -> set[str]:
    """The summary keys among the log's FAIL keys `keys` (probe_record.SUMMARY_ITEMS) whose every per-item FAIL line is in
    `covered` (accepted or set aside). A summary only repeats the lines above it, and `group_report` skips it (ROADMAP-3 104.19,
    RC10LV-G45-0985a-20261221). A summary with no per-item line in the log counts failures named nowhere: never covered here."""
    from bridgeforge.probe.probe_record import SUMMARY_ITEMS

    found = set()
    for (check, subject), (item_check, prefixes) in SUMMARY_ITEMS.items():
        summary = f"{check}|{subject}"
        items = [key for key in keys if key != summary and key.partition("|")[0] == item_check
                 and tuple(key.split("|", 1)) not in SUMMARY_ITEMS and (not prefixes or key.partition("|")[2].startswith(prefixes))]
        if summary in keys and items and all(key in covered for key in items):
            found.add(summary)
    return found


def _carried_reason(used: list[dict]) -> str | None:
    if not used:
        return None
    return "carried from earlier acceptance of the same mod version: " + "; ".join(
        sorted({f"{entry['reason']} ({entry['source']})" for entry in used}))


def _owners(config: dict | None, group_members: dict | None, accepted: dict[str, list[dict]] | None) -> LineOwners:
    """The group's shared line attribution (probe_record.LineOwners, 100.21); a bare `group_members` stands for the config."""
    from bridgeforge.probe.probe_record import LineOwners

    return LineOwners(config if config is not None else {"group_members": group_members or {}}, accepted)


def _key_owner(key: str, member_failures: dict[str, list[str]], owners: LineOwners, keys: list[str] | tuple = ()) -> str | None:
    """The one member a probe FAIL key (`check|subject`) belongs to, or None when it is not exactly one.

    The per-mod content-parity key names its mod. A summary key (`class-sweep|all-classes`) belongs to the member owning every
    per-item key in `keys` it summarises (probe_record.SUMMARY_ITEMS). Any other key: group_report's own attribution
    (`owners`, a probe_record.LineOwners), except that a content id two members list (an addon overriding a base hull, which
    group_report gives to the first member listed) has no owner; a key it gives no one goes to the member whose group-report
    failures carry it."""
    from bridgeforge.probe.probe_record import SUMMARY_LINES

    check, _, subject = key.partition("|")
    if check == "content-parity" and subject.startswith("mod="):
        mod_id = subject[len("mod="):]
        return mod_id if mod_id in member_failures else None
    if (check, subject) in SUMMARY_LINES:
        return owners.summary_owner(check, subject, keys)
    if owners.shared(check, subject):
        return None
    mod_id = owners.owner(check, subject, first_listed=False)
    if mod_id is not None:
        return mod_id
    found = [mod_id for mod_id, lines in member_failures.items() if any(line.startswith(key + "|") for line in lines)]
    return found[0] if len(found) == 1 else None


def _caught_owner(group: dict, tested: dict[str, Path]) -> str | None:
    """The one member a distinct caught exception belongs to: only when every mod frame of its stack is that member's
    (`involved == [suspect]`). A trace through two mods (one's loose script calling the other's jar) has no single owner."""
    suspect = group.get("suspect")
    return suspect if suspect in tested and list(group.get("involved") or []) == [suspect] else None


def _uncover_left_out_cover(carry: dict, left: dict, leave, member_failures: dict[str, list[str]], tested: dict[str, Path],
                            owners: LineOwners) -> list[str]:
    """A key the group counted as covered is covered for the recorded members only by a recorded member's own acceptance, never
    by a left-out member's. Repeat until stable (leaving one member out can uncover another's key): a key no recorded acceptance
    covers leaves out its one owner, as an uncovered key does; a key with no single owner is returned, and stops the group."""
    unattributed: list[str] = []
    while True:
        taken = {key for item in left.values() for key in item["uncovered_probe_fail"]}
        recorded = {tested[mod_id].name for mod_id in tested if mod_id not in left}
        covered = {key for entry in carry.get("entries") or [] if entry.get("workspace") in recorded for key in entry["keys"]}
        covered |= _covered_summaries(carry["keys"], covered)
        loose = [key for key in carry["keys"] if key not in taken and key not in covered and key not in unattributed
                 and key not in carry["uncovered_keys"]]  # the uncovered keys were placed already
        if not loose:
            return unattributed
        for key in loose:
            owner = _key_owner(key, member_failures, owners, carry["keys"])
            if owner in tested:
                leave(owner)["uncovered_probe_fail"].append(key)
            else:
                unattributed.append(key)


def split_uncovered(carry: dict, member_failures: dict[str, list[str]], tested: dict[str, Path], context: dict | None = None,
                    group_members: dict | None = None, config: dict | None = None, accepted: dict[str, list[dict]] | None = None) -> dict:
    """ROADMAP-3 98.23 (m): split what `assess_group` found uncovered between the members it belongs to, so the covered members
    can still be recorded.

    A probe FAIL key goes to the one member that owns it (`_key_owner`); a distinct caught exception to the one member every mod
    frame of its stack belongs to (`_caught_owner`). A member is left out for an uncovered key, or for a caught exception of its
    own that no earlier acceptance of its same version covers (`_covering`). Every caught exception of a left-out member, whatever
    left it out, is taken from the rest; what remains must be covered by a recorded member's own acceptance, never a left-out
    member's. What cannot be given to one member stays the group's (`unattributed_*`), and then nothing is recorded, as before.
    `config` (the group's probe config) and `accepted` (accepted_probe_findings) give `_key_owner` group_report's attribution
    (100.21); without `config`, `group_members` alone is used.
    Returns {"left_out": {mod id: {"uncovered_probe_fail", "uncovered_caught_exceptions"}}, "unattributed_keys",
    "unattributed_caught", "others_keys" and "others_caught" (the left-out members' keys and `caught_id`s, which no recorded member
    accepts), "kept_caught" (the distinct caught exceptions left to the recorded members), "reason" (their carried reason)}."""
    def leave(mod_id: str) -> dict:
        return left.setdefault(mod_id, {"uncovered_probe_fail": [], "uncovered_caught_exceptions": []})

    left: dict[str, dict] = {}
    unattributed: list[str] = []
    owners = _owners(config, group_members, accepted)
    for key in carry["uncovered_keys"]:
        owner = _key_owner(key, member_failures, owners, carry["keys"])
        if owner in tested:
            leave(owner)["uncovered_probe_fail"].append(key)
        else:
            unattributed.append(key)
    groups = list(carry.get("caught_groups") or [])
    by_mod: dict[str, list[dict]] = {}
    for group in groups:
        owner = _caught_owner(group, tested)
        if owner:
            by_mod.setdefault(owner, []).append(group)
    earlier = {mod_id: _earlier_entries(workspace, context) for mod_id, workspace in tested.items()}
    for mod_id, own in sorted(by_mod.items()):
        if not all(_covering(group, groups, tested, earlier[mod_id]) for group in own):
            leave(mod_id)
    unattributed += _uncover_left_out_cover(carry, left, leave, member_failures, tested, owners)
    for mod_id in left:
        left[mod_id]["uncovered_caught_exceptions"] = [f"{g.get('exception')} at {g.get('first_frame') or '?'}" for g in by_mod.get(mod_id, [])]
    kept_caught = int(carry["caught"]) - sum(len(by_mod.get(mod_id, [])) for mod_id in left)
    # A trace with no single owner that runs through a left-out member cannot be given to the recorded ones.
    tangled = any(_caught_owner(group, tested) is None and set(group.get("involved") or []) & set(left) for group in groups)
    caught_entries = [entry for mod_id in tested if mod_id not in left for entry in earlier[mod_id]]
    others = [group for group in groups if _caught_owner(group, tested) in left]
    kept_members = {mod_id: workspace for mod_id, workspace in tested.items() if mod_id not in left}
    covers = [_covering(group, groups, kept_members, caught_entries) for group in groups if group not in others]
    unattributed_caught = tangled or not all(covers)
    others_keys = sorted({key for item in left.values() for key in item["uncovered_probe_fail"]})
    kept_keys = set(carry["keys"]) - set(others_keys)
    recorded = {tested[mod_id].name for mod_id in tested if mod_id not in left}
    used = [entry for entry in carry.get("entries") or [] if entry.get("workspace") in recorded and entry["keys"] & kept_keys]
    if kept_caught > 0 and not unattributed_caught:
        used += [entry for entry in caught_entries if any(entry is e for cover in covers for e in cover) and entry not in used]
    return {"left_out": left, "unattributed_keys": unattributed, "unattributed_caught": unattributed_caught,
            "others_keys": others_keys, "others_caught": [caught_id(group) for group in others], "kept_caught": max(kept_caught, 0),
            "reason": _carried_reason(used) if kept_keys or kept_caught > 0 else None}



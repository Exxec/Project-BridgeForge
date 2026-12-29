from __future__ import annotations

from .safeio import atomic_write_text

import json
import re
from pathlib import Path

from .cut_list import SILENT_UNTIL_MARKED
from .escalation.new_damage import COUNTED, RANK, evidence_items, is_note
from .models import Finding


_CUT = f"... {COUNTED} more"  # `cut_list.first_items`' line, as an evidence item
_LINE_NUMBER = re.compile(r":\d+(?=[:\s]|$)")
# An absolute path up to a starsector-core folder (any drive, either slash): the part that differs between machines.
_CORE_PATH = re.compile(r"(?:(?<![A-Za-z])[A-Za-z]:)?[\\/][^|:]*?[\\/]starsector-core(?=[\\/]|$)", re.IGNORECASE)


def stable_evidence(evidence: str) -> str:
    """Evidence without line numbers (`Carinasystem.java:31: Carina` -> `Carinasystem.java:#: Carina`) and without the
    machine's own path to a starsector-core (`vanilla-path:C:/.../Starsector985a/starsector-core/data/...` ->
    `vanilla-path:starsector-core/data/...`): an accepted finding must survive an edit that only moves lines (Navarchy of
    Tania, ROADMAP-3 item 92.29) and a copy to another machine (Everybody loves KoC's accepted vanilla-path-shadowing came
    back on Test1, whose core sits elsewhere; item 92.39, 2026-11-17)."""
    if "starsector-core" in evidence.lower():
        evidence = _CORE_PATH.sub("starsector-core", evidence.replace("\\", "/"))
    return _LINE_NUMBER.sub(":#", evidence)


def stable_key(key: str) -> str:
    """A stored `id|file|evidence` key with its evidence part made line-number free, so older baselines still match."""
    parts = key.split("|", 2)
    return key if len(parts) < 3 else f"{parts[0]}|{parts[1]}|{stable_evidence(parts[2])}"


def normalised(payload: object) -> dict:
    """A baseline file's content with every key in its line-number-free form, in `findings`, `reasons`, `accepted_at` and `details` alike, and
    anything malformed there left out. Written back, one finding never stands under two spellings."""
    data = dict(payload) if isinstance(payload, dict) else {}
    found = data.get("findings")
    data["findings"] = sorted({stable_key(key) for key in found if isinstance(key, str)}) if isinstance(found, list) else []
    for name in ("reasons", "accepted_at", "details"):
        if name in data:
            held = data[name]
            data[name] = {stable_key(str(key)): value for key, value in held.items()} if isinstance(held, dict) else {}
    if "details" in data:  # a malformed entry reads as not recorded
        data["details"] = {key: held for key, held in data["details"].items() if _well_formed(held)}
    return data


def without_core_path(evidence: str) -> str:
    return _CORE_PATH.sub("starsector-core", evidence.replace("\\", "/")) if "starsector-core" in evidence.lower() else evidence


def finding_details(finding: Finding | dict) -> dict:
    """What an acceptance records of a finding (106.3 B2): its classification, every item it names as {item: [count, how often]}, and the
    notes that say it matters less. The items are read as the escalation gates read them, so both agree on what is new. A list the check
    cut short is recorded as far as it was shown, with its `... N more`. `marks_cut`: every check showed that line by then."""
    data = finding if isinstance(finding, dict) else {"evidence": finding.evidence, "classification": finding.classification}
    items: dict[str, list] = {}
    notes = set()
    for item, count in evidence_items([without_core_path(str(text)) for text in data.get("evidence") or []]):
        if is_note(item):
            notes.add(item)
        else:
            most, times = items.get(item, (0, 0))
            items[item] = [max(most, count), times + 1]
    return {"classification": data.get("classification"), "items": items, "notes": sorted(notes), "marks_cut": True}


def _rank(details: dict) -> int:
    return RANK.get(str(details.get("classification")), 2)


def merged_details(one: dict, two: dict) -> dict:
    """What covers whatever either covers: two findings can share one key."""
    items = {name: [max(pair) for pair in zip(one["items"].get(name, (0, 0)), two["items"].get(name, (0, 0)))] for name in sorted({*one["items"], *two["items"]})}
    return {"classification": max(one, two, key=_rank).get("classification"), "items": items, "notes": sorted(set(one["notes"]) & set(two["notes"])),
            **({"marks_cut": True} if one.get("marks_cut") and two.get("marks_cut") else {})}


def _well_formed(held: object) -> bool:
    return (isinstance(held, dict) and isinstance(held.get("items"), dict) and isinstance(held.get("notes"), list)
            and all(isinstance(pair, list) and len(pair) == 2 and all(type(n) in (int, float) for n in pair) for pair in held["items"].values()))


class AcceptedKeys(set):
    """The accepted finding keys, with what each acceptance recorded. A key without `details` was accepted before 2026-12-28,
    when only the key was kept: it still covers its finding whatever that lists, marked as not fully recorded (owner's choice)."""

    def __init__(self, keys=(), details: dict[str, dict] | None = None):
        super().__init__(keys)
        self.details = {key: held for key, held in (details or {}).items() if key in self}

    def __or__(self, other):
        theirs = getattr(other, "details", {})
        both = {}
        for key in {*self.details, *theirs}:
            if (key in self and key not in self.details) or (key in other and key not in theirs):
                continue  # one of the two covers the finding whatever it lists
            held = [side[key] for side in (self.details, theirs) if key in side]
            both[key] = merged_details(held[0], held[-1])
        return AcceptedKeys({*self, *other}, both)


def new_details(finding: Finding | dict, accepted: set[str]) -> list[str]:
    """In words, what is new about the finding since it was accepted: an item, a higher count, more of the same, a higher classification, a
    note that is gone. Empty when the acceptance covers it, when it recorded no details, and when there is no acceptance."""
    key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
    held = getattr(accepted, "details", {}).get(key)
    if held is None:
        return []
    now, new = finding_details(finding), []
    if _rank(now) > _rank(held):
        new.append(f"classified {now['classification']}, {held['classification']} when accepted")
    new += [f"no longer {note}" for note in held["notes"] if note not in now["notes"]]
    # Accepted when this check cut its list without a word: the line that now says so is no news about the mod (106.3).
    unmarked = not held.get("marks_cut") and key.split("|", 1)[0] in SILENT_UNTIL_MARKED
    for name, (count, times) in now["items"].items():
        if name == _CUT and unmarked:
            continue
        most, often = held["items"].get(name, (None, 0))
        if most is None:
            new.append(name.replace(COUNTED, str(count)))
        elif count > most:
            new.append(f"{name.replace(COUNTED, str(count))} ({most} when accepted)")
        elif times > often:
            new.append(f"{name.replace(COUNTED, str(count))}: listed {times} times, {often} when accepted")
    return new


def is_accepted(finding: Finding | dict, accepted: set[str]) -> bool:
    """True when the baseline accepts this finding as it is now. Use this, never `key in accepted`: the key holds the first item only."""
    key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
    return key in accepted and not new_details(finding, accepted)


def details_by_key(findings, keys: set[str] | None = None) -> dict[str, dict]:
    """{key: details} of the findings an acceptance covers, for `accept_findings` and `scan --write-baseline`."""
    found: dict[str, dict] = {}
    for finding in findings:
        key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
        if keys is None or key in keys:
            details = finding_details(finding)
            found[key] = merged_details(found[key], details) if key in found else details
    return found


def finding_baseline_key(finding: Finding) -> str:
    """A finding's identity for baseline comparison: id + file + first evidence item (line numbers removed)."""
    first_evidence = finding.evidence[0] if finding.evidence else ""
    return f"{finding.id}|{finding.file or ''}|{stable_evidence(first_evidence)}"


def load_baseline_keys(path: Path) -> AcceptedKeys:
    """Read a `scan --write-baseline` file and return its accepted finding keys (line-number free, see `stable_key`) with their details."""
    payload = json.loads(Path(path).expanduser().resolve().read_text(encoding="utf-8"))
    data = normalised(payload)
    return AcceptedKeys(data["findings"], data.get("details"))


def split_by_baseline(findings: list[Finding], baseline_keys: set[str]) -> tuple[list[Finding], int]:
    """Return (findings the baseline does not cover, count of baseline keys no longer produced)."""
    current_keys = {finding_baseline_key(finding) for finding in findings}
    new_findings = [finding for finding in findings if not is_accepted(finding, baseline_keys)]
    resolved_count = len(baseline_keys - current_keys)
    return new_findings, resolved_count


def mod_baseline_path(working: Path) -> Path | None:
    """The mod's own accepted-findings baseline (`working/reports/baseline*.json`), if it keeps one.

    A mod whose findings are reviewed and deliberately accepted (Xenoargh-FX-Example's preset
    overrides are intentional custom content, owner call 2026-09-22) otherwise keeps reporting them
    forever. `scan --write-baseline` produces the file; `scan --baseline`, `corpus-recheck`, `revive`
    and `finding-stats` honour it.
    """
    reports = Path(working) / "reports"
    if not reports.is_dir():
        return None
    candidates = sorted(reports.glob("baseline*.json"))
    return candidates[-1] if candidates else None


def mod_baseline_keys(working: Path) -> AcceptedKeys:
    """Accepted finding keys for a working copy; empty when it keeps no (readable) baseline."""
    path = mod_baseline_path(working)
    if path is None:
        return AcceptedKeys()
    try:
        return load_baseline_keys(path)
    except (OSError, ValueError):
        return AcceptedKeys()


def finding_dict_baseline_key(finding: dict) -> str:
    """`finding_baseline_key` for a finding already turned into a dict (scan JSON, asdict)."""
    evidence = finding.get("evidence") or []
    return f"{finding.get('id')}|{finding.get('file') or ''}|{stable_evidence(evidence[0]) if evidence else ''}"


def accept_findings(working: Path, keys: list[str], reason: str | None = None, findings=None) -> Path:
    """Add finding keys to the mod's accepted-findings baseline (the one `mod_baseline_path` reads, else
    working/reports/baseline.json), keeping every key already there. Used for owner rulings that accept a
    finding as authored (variant-op-over-budget, option 2, 2026-09-27).

    `findings`: the findings those keys stand for. Everything they name is recorded, so an item added later is not hidden (106.3 B2);
    a key without its finding is accepted but marked as not fully recorded.

    Only these keys are accepted at the mod's version of today, with `reason`. In a baseline that is stale or was never stamped, the
    stamp stays as it is and the older keys stay stale for `baseline-accept` to settle: accepting one finding used to renew them all,
    with a reason that was not theirs (ROADMAP-3 95.17)."""
    path = mod_baseline_path(working) or Path(working) / "reports" / "baseline.json"
    from .baseline_audit import stamp_keys  # lazy: baseline_audit imports this module

    accepted = {stable_key(key) for key in keys}
    stamp_keys(path, working, accepted, reason, details_by_key(findings or [], accepted))
    return path


def remove_findings(working: Path, keys: list[str]) -> Path | None:
    """Take finding keys (and their reasons) out of the mod's accepted-findings baseline: the ruling that put them there was
    revoked (item 73 R4). Keys not in the baseline are ignored; returns the baseline path, or None when the mod keeps none."""
    path = mod_baseline_path(working)
    if path is None:
        return None
    payload = normalised(json.loads(path.read_text(encoding="utf-8")))
    drop = {stable_key(key) for key in keys}  # a ruling keeps the keys as it wrote them, line numbers and all (review 2026-12-24)
    payload["findings"] = [key for key in payload["findings"] if key not in drop]
    for name in ("reasons", "accepted_at", "details"):
        if name in payload:
            payload[name] = {key: value for key, value in payload[name].items() if key not in drop}
    atomic_write_text(path, json.dumps(payload, indent=2) + "\n")
    return path

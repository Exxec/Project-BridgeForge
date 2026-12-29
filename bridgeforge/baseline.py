from __future__ import annotations

from .safeio import atomic_write_text

import json
import re
from pathlib import Path

from .models import Finding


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
        data["details"] = {key: held for key, held in data["details"].items() if isinstance(held, dict) and all(type(n) is int for n in held.values())}
    return data


_NOTES = frozenset({"guard:present", "ownership: defined-locally", "null-guarded", "created-in-same-file", "nothing-reads-lists"})  # a check saying why a finding matters less
_LINE_WORD = re.compile(r"\bline \d+", re.IGNORECASE)
_COUNT = re.compile(r"(?<=: )\d+$|(?<=^\.\.\. )\d+(?= more)|(?<=\()\d+(?= file\(s\)\)$)")  # `rules.csv: 106`, `... 12 more`, `hull:x (3 file(s))`


def finding_details(finding: Finding | dict) -> dict[str, int]:
    """Everything a finding names, each item with its count (0 when it has none), as an acceptance records it (106.3 B2). Line
    numbers are left out, and so are the notes a check adds to say that the finding matters less."""
    evidence = finding.get("evidence") if isinstance(finding, dict) else finding.evidence
    details: dict[str, int] = {}
    for item in evidence or []:
        text = _LINE_WORD.sub("line #", stable_evidence(str(item)))
        if text in _NOTES:
            continue
        count = _COUNT.search(text)
        name = _COUNT.sub("#", text) if count else text
        details[name] = max(details.get(name, 0), int(count[0]) if count else 0)
    return details


def merged_details(*parts: dict[str, int]) -> dict[str, int]:
    """Every item of the parts, each with its highest count: two findings can share one key."""
    return {name: max(part.get(name, 0) for part in parts) for name in sorted({name for part in parts for name in part})}


class AcceptedKeys(set):
    """The accepted finding keys, with what each acceptance recorded. A key without `details` was accepted before 2026-12-28,
    when only the key was kept: it still covers its finding whatever that lists, marked as not fully recorded (owner's choice)."""

    def __init__(self, keys=(), details: dict[str, dict[str, int]] | None = None):
        super().__init__(keys)
        self.details = {key: held for key, held in (details or {}).items() if key in self}

    def __or__(self, other):
        theirs = getattr(other, "details", {})
        both = {}
        for key in {*self.details, *theirs}:
            if (key in self and key not in self.details) or (key in other and key not in theirs):
                continue  # one of the two covers the finding whatever it lists
            both[key] = merged_details(self.details.get(key, {}), theirs.get(key, {}))
        return AcceptedKeys({*self, *other}, both)


def new_details(finding: Finding | dict, accepted: set[str]) -> list[str]:
    """What the finding names now that its acceptance did not: an item never accepted, or a count that rose. Empty when the
    acceptance covers it, when it recorded no details, and when there is no acceptance."""
    key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
    held = getattr(accepted, "details", {}).get(key)
    if held is None:
        return []
    return [name for name, count in finding_details(finding).items() if name not in held or count > held[name]]


def is_accepted(finding: Finding | dict, accepted: set[str]) -> bool:
    """True when the baseline accepts this finding as it is now. Use this, never `key in accepted`: the key holds the first item only."""
    key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
    return key in accepted and not new_details(finding, accepted)


def details_by_key(findings, keys: set[str] | None = None) -> dict[str, dict[str, int]]:
    """{key: details} of the findings an acceptance covers, for `accept_findings` and `scan --write-baseline`."""
    found: dict[str, dict[str, int]] = {}
    for finding in findings:
        key = finding_dict_baseline_key(finding) if isinstance(finding, dict) else finding_baseline_key(finding)
        if keys is None or key in keys:
            found[key] = merged_details(found.get(key, {}), finding_details(finding))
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

"""The owner's standing acceptances: findings accepted as authored for every mod (ROADMAP-3 98.23 l, 2026-12-17).

Live tests proved RC9 keeps and fires a weapon larger than its slot (RC8-56) or of the wrong type (RC8-57), and keeps
wings beyond the bays, launching as many as there are bays (RC8-58). The owner ruled "Keep as authored" for all three as
the standing rule (99.1), yet revive still asked for the withdrawn fixers on every mod. `standing_acceptances.json` holds
each such ruling with the owner's words and the evidence rows; the findings it names are tier `none`, and revive and the
report draft list them as accepted as authored instead of asking. A per-mod or per-queue acceptance stays with
`baseline-accept` and `escalation accept`; this table is only for rulings the owner made for every mod.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

TABLE_PATH = Path(__file__).with_name("standing_acceptances.json")
REQUIRED_FIELDS = ("id", "finding", "covers", "owner_ruling", "evidence", "date", "roadmap")
CLASSIFICATIONS = frozenset({"SAFE", "REVIEW", "MANUAL", "UNKNOWN"})


@lru_cache(maxsize=1)
def _table() -> tuple[dict, ...]:
    data = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    entries = tuple(data.get("acceptances") or [])
    for entry in entries:
        missing = [field for field in REQUIRED_FIELDS if not entry.get(field)]
        if missing:
            raise ValueError(f"{TABLE_PATH.name}: {entry.get('id') or entry.get('finding') or '?'} lacks {', '.join(missing)}")
        unknown = set(entry.get("classifications") or ()) - CLASSIFICATIONS
        if unknown:
            raise ValueError(f"{TABLE_PATH.name}: {entry['id']} names unknown classifications {', '.join(sorted(unknown))}")
    return entries


def standing_acceptances() -> list[dict]:
    return [dict(entry) for entry in _table()]


def acceptance_for(finding_id: str) -> dict | None:
    return next((dict(entry) for entry in _table() if entry["finding"] == finding_id), None)


def blocks_when_new(finding_id: str) -> bool:
    """Whether a finding that appears after a change (a fixer's, an agent's) is new work. A standing acceptance keeps the
    author's findings, not ones a change introduces: an agent moving a LARGE gun into a SMALL slot must still fail
    verification, though the id is tier `none` (review of 6d030304)."""
    from .automation import ACTIONABLE, tier_for

    return tier_for(finding_id) in ACTIONABLE or acceptance_for(finding_id) is not None


def _value(finding: object, key: str) -> object:
    return finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)


def _covers(entry: dict, finding: object) -> bool:
    """An entry covers a finding of its id; one that names `classifications` covers only those. `csv-row-extra-columns`
    is SAFE for padding (RC8-62 a: the game ignores the cells) and MANUAL for a spilled row, whose cells load into the
    wrong columns, so only the SAFE ones are accepted (ROADMAP-3 100.8). `evidence_has` and `evidence_lacks` narrow an entry by
    what the scan wrote as evidence: a whole line that must be there, and the beginning of a line that must not (104.72)."""
    if _value(finding, "id") != entry["finding"]:
        return False
    allowed = entry.get("classifications")
    evidence = _value(finding, "evidence")
    said = [str(line) for line in evidence] if isinstance(evidence, (list, tuple)) else []
    return ((not allowed or _value(finding, "classification") in allowed) and all(line in said for line in entry.get("evidence_has") or ())
            and not any(line.startswith(start) for line in said for start in entry.get("evidence_lacks") or ()))


def accepts(finding: object) -> bool:
    """Whether a standing acceptance covers this finding (a dict or a Finding): revive neither fixes it nor asks."""
    return any(_covers(entry, finding) for entry in _table())


def accepted_records(findings: list) -> list[dict]:
    """One record per standing acceptance that covers any of `findings` (dicts or Finding objects): the ruling, its
    evidence, how many findings it covers and in which files."""
    records = []
    for entry in _table():
        covered = [f for f in findings if _covers(entry, f)]
        if covered:
            files = sorted({str(_value(f, "file")) for f in covered if _value(f, "file")})
            records.append({"id": entry["id"], "finding": entry["finding"], "covers": entry["covers"],
                            "owner_ruling": entry["owner_ruling"], "evidence": list(entry["evidence"]),
                            "roadmap": entry["roadmap"], "count": len(covered), "files": files})
    return records


def render_lines(records: list[dict]) -> list[str]:
    """Markdown lines for REVIVE.md and the report draft: what was kept as authored, and on whose word."""
    if not records:
        return []
    lines = ["", f"## Accepted as authored by standing rule ({sum(r['count'] for r in records)})", ""]
    for record in records:
        lines.append(f"- `{record['finding']}` x{record['count']} ({record['covers']}): {record['owner_ruling']}; "
                     f"evidence {', '.join(record['evidence'])} (docs/RC8_BEHAVIOUR.md), ROADMAP-3 {record['roadmap']}. "
                     f"Files: {', '.join(record['files']) or '-'}")
    return lines

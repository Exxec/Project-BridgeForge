"""`bridgeforge escalation queue`: what the escalated mods across a queue are waiting on (2026-09-27).

After the first batch revive, 227 of 235 mods came back ESCALATED. Deciding one mod at a time hides that a
few findings block most of them (description-missing 123 mods, undeclared-library-dependency 98, ...), and
that a decision on one finding id can clear every mod it is the only blocker for. This groups every ESCALATED
workspace's packets by finding and tier, counts the mods each blocks and the mods it alone blocks, and writes
ESCALATIONS_BY_FINDING.json/.md into the queue. Read-only apart from those two files and its checkpoint.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from bridgeforge.baseline import finding_dict_baseline_key, load_baseline_keys, mod_baseline_path
from bridgeforge.escalation.escalation_precedent import RULINGS_FILE, load_log, predicate_hash, question_shape, ruling_id
from bridgeforge.jsonl_log import append_record
from bridgeforge.progress import Checkpoint, report
from bridgeforge.report_status import is_closed
from bridgeforge.safeio import atomic_write_json

SCHEMA_VERSION = 1
RESULT_JSON = "ESCALATIONS_BY_FINDING.json"
RESULT_MD = "ESCALATIONS_BY_FINDING.md"
CHECKPOINT_FILE = "ESCALATIONS_BY_FINDING.partial.jsonl"


REVIVE_RECORD = Path("reports") / "revive" / "REVIVE.json"


def _workspace_packets(workspace: Path) -> dict[str, Any]:
    data = json.loads((workspace / REVIVE_RECORD).read_text(encoding="utf-8"))
    if data.get("status") != "ESCALATED":
        return {"status": data.get("status"), "blockers": []}
    blockers = sorted({(finding, p.get("tier"), p.get("kind")) for p in data.get("packets") or [] if p.get("finding")
                       for finding in p.get("merged") or [p["finding"]]})
    return {"status": "ESCALATED", "blockers": [list(b) for b in blockers]}


def summarize_queue(queue: Path, quiet: bool = False) -> dict:
    queue = Path(queue).expanduser().resolve()
    workspaces = sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / REVIVE_RECORD).is_file() and not is_closed(p))
    header = {"schema_version": SCHEMA_VERSION, "queue": str(queue),
              "revive_mtimes": {w.name: (w / REVIVE_RECORD).stat().st_mtime for w in workspaces}}
    by_finding: dict[tuple, dict] = {}
    escalated = 0
    with Checkpoint(queue / CHECKPOINT_FILE, header) as checkpoint:
        for number, workspace in enumerate(workspaces, 1):
            started = time.perf_counter()
            cached = checkpoint.get(workspace.name)
            record: dict[str, Any] = cached if cached is not None else _workspace_packets(workspace)
            if cached is None:
                checkpoint.add(workspace.name, record)
            if not quiet:
                detail = f"{len(record['blockers'])} blocker(s)" if record["status"] == "ESCALATED" else record["status"] or "?"
                report(number, len(workspaces), workspace.name, detail, None if cached is not None else time.perf_counter() - started)
            if record["status"] != "ESCALATED":
                continue
            escalated += 1
            ids = {b[0] for b in record["blockers"]}
            for finding, tier, kind in record["blockers"]:
                entry = by_finding.setdefault((finding, tier, kind), {"finding": finding, "tier": tier, "kind": kind, "mods": [], "only_blocker": []})
                entry["mods"].append(workspace.name)
                if len(ids) == 1:
                    entry["only_blocker"].append(workspace.name)
        rows = sorted(by_finding.values(), key=lambda e: (-len(e["only_blocker"]), -len(e["mods"]), e["finding"]))
        result = {"schema_version": SCHEMA_VERSION, "mode": "ESCALATION_QUEUE", "queue": str(queue), "escalated": escalated, "findings": rows,
                  "result_json": str(queue / RESULT_JSON), "result_md": str(queue / RESULT_MD)}
        (queue / RESULT_JSON).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        (queue / RESULT_MD).write_text(render(result), encoding="utf-8")
        checkpoint.finish()
    return result


def render(result: dict) -> str:
    lines = [f"# What the escalated mods are waiting on ({result['escalated']} mods)", "",
             "One decision on a finding id can clear every mod it is the only blocker for. Sorted by that, then by mods blocked.", "",
             "| Finding | Tier | Kind | Mods blocked | Only blocker for |", "|---|---|---|---|---|"]
    for row in result["findings"]:
        lines.append(f"| `{row['finding']}` | {row['tier']} | {row['kind']} | {len(row['mods'])} | {len(row['only_blocker'])} |")
    lines += ["", "## Mods one decision would clear", ""]
    for row in result["findings"]:
        if row["only_blocker"]:
            lines.append(f"- `{row['finding']}`: " + ", ".join(row["only_blocker"]))
    return "\n".join(lines) + "\n"


def _approve_fixer(policy: Path, fixer: str, reason: str, today: str) -> dict:
    """AUTOMATION_POLICY.json's content with this fixer approved; every other key of the file stays."""
    from bridgeforge.fixers import SUPPORTED_FINDINGS

    if fixer not in SUPPORTED_FINDINGS:
        raise ValueError(f"{fixer} has no fixer to approve; use accept.")
    try:
        data = json.loads(policy.read_bytes().decode("utf-8-sig")) if policy.is_file() else {}
    except ValueError as exc:
        raise ValueError(f"{policy} cannot be read ({exc}); mend it, then give the ruling again.") from exc
    approved = data.get("approved_fixers", {}) if isinstance(data, dict) else None
    if not isinstance(approved, dict):
        raise ValueError(f"{policy} is not a policy: it needs an object with an `approved_fixers` object. Mend it, then give the ruling again.")
    return {**data, "approved_fixers": {**approved, fixer: {"reason": reason, "recorded_on": today}}}


def _findings_to_accept(queue: Path, finding_id: str, only_mods: set[str] | None, shape: str | None, only_keys: dict[str, list[str]] | None) -> dict[str, list[dict]]:
    """{mod: the packet findings to accept} over the ESCALATED mods. A baseline that cannot be read refuses the ruling before anything is
    written: the mods before it would hold keys that no ruling line could take back."""
    found = {}
    for workspace in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and not is_closed(p)):
        record = _workspace_packets(workspace) if (workspace / REVIVE_RECORD).is_file() else None
        if not record or record["status"] != "ESCALATED" or (only_mods is not None and workspace.name not in only_mods):
            continue
        named = []
        for path in sorted((workspace / "reports" / "escalations").glob("*--*.json")):
            packet = json.loads(path.read_text(encoding="utf-8"))
            if finding_id in (packet.get("merged") or [packet.get("finding") or path.name.split("--", 1)[0]]):
                named += [f for f in packet.get("findings") or []
                          if f.get("id") == finding_id and (shape is None or question_shape(f.get("explanation") or "") == shape)]
        if only_keys is not None:
            asked = set(only_keys.get(workspace.name) or [])
            named = [f for f in named if finding_dict_baseline_key(f) in asked]
        if named:
            baseline = mod_baseline_path(workspace / "working")
            try:
                if baseline is not None:
                    load_baseline_keys(baseline)
            except (OSError, ValueError) as exc:
                raise ValueError(f"{workspace.name}: {baseline} cannot be read ({exc}); mend it, then give the ruling again. Nothing was accepted.") from exc
            found[workspace.name] = named
    return found


class RulingIncomplete(ValueError):
    """The ruling is in the log, but not every baseline (or the policy file) could be written. `entry`: the ruling; `accepted`: the mods
    that hold its keys now."""

    def __init__(self, entry: dict, accepted: list[str], failed: dict[str, str]) -> None:
        reached = f"accepted in {', '.join(accepted)}" if accepted else "it changed nothing yet"
        super().__init__(f"ruling {entry['id']} is in {RULINGS_FILE} and {reached}, but NOT in {'; '.join(f'{place} ({why})' for place, why in failed.items())}. "
                         "Close the program that holds the file, then give the same answer again.")
        self.entry, self.accepted, self.failed = entry, accepted, failed


def _nothing_to_accept(queue: Path, finding_id: str, only_mods: set[str] | None) -> ValueError:
    where = f"{', '.join(sorted(only_mods))} in {queue}" if only_mods else str(queue)
    return ValueError(f"no ESCALATED mod that is still open has a {finding_id} finding like that ({where}); nothing was accepted or logged. "
                      f"See `bridgeforge escalation queue \"{queue}\"` for the open ones.")


def _with_free_id(queue: Path, entry: dict) -> dict:
    """The entry with its `id`. The same ruling given again on the same day (after a revocation, say) is a ruling of its own: `repeat`
    keeps their ids apart, or the new one would count as revoked and could never be revoked itself (ROADMAP-3 106.3)."""
    taken = {row.get("id") for row in load_log(queue)}
    repeat, named = 1, {**entry, "id": ruling_id(entry)}
    while named["id"] in taken:
        repeat += 1
        numbered = {**entry, "repeat": repeat}
        named = {**numbered, "id": ruling_id(numbered)}
    return named


def rule(queue: Path, finding_id: str, *, accept: bool = False, approve_fixer: bool = False, reason: str, policy: Path | None = None,
         today: str | None = None, only_mods: set[str] | None = None, shape: str | None = None,
         predicate: dict | None = None, intent: str | None = None, derived_from: list[str] | None = None,
         only_keys: dict[str, list[str]] | None = None) -> dict:
    """Record one owner ruling for a finding id across the queue (ROADMAP P15 31.12), instead of rulings typed into
    chat and applied by hand. `accept`: add the finding's packet entries to every ESCALATED mod's accepted-findings
    baseline, with the reason in ESCALATION_RULINGS.jsonl. `approve_fixer`: add the fixer to AUTOMATION_POLICY.json's
    standing approvals (revive then applies it). `only_mods` / `shape` (decision sheet, item 73 C1) narrow an `accept` to
    the named workspaces and to findings whose explanation has that question shape; `only_keys` ({mod: keys}) to exactly the
    findings that were asked about. `predicate` / `intent` (item 73 R4) make the ruling reusable as a standing source;
    `derived_from` marks a standing application of earlier rulings (never a source itself). A ruling without a complete
    predicate is precedent only. The ruling is logged before a baseline or the policy changes, as a revocation is.
    An `accept` that reaches no mod is refused and not logged; a file that cannot be written raises RulingIncomplete at the end."""
    from datetime import date

    if accept == approve_fixer:
        raise ValueError("choose exactly one of accept or approve_fixer.")
    if not reason.strip():
        raise ValueError("a ruling needs a reason.")
    queue = Path(queue).expanduser().resolve()
    today = today or date.today().isoformat()
    policy = Path(policy or queue / "AUTOMATION_POLICY.json")
    approved = _approve_fixer(policy, finding_id, reason, today) if approve_fixer else None
    named = _findings_to_accept(queue, finding_id, only_mods, shape, only_keys) if accept else {}
    if accept and not named:
        raise _nothing_to_accept(queue, finding_id, only_mods)
    baseline_keys = {mod: sorted({finding_dict_baseline_key(f) for f in found}) for mod, found in named.items()}
    entry: dict[str, Any] = {"date": today, "finding": finding_id, "ruling": "accept" if accept else "approve-fixer", "reason": reason, "mods": list(baseline_keys)}
    if shape is not None:
        entry["shape"] = shape
    if baseline_keys:
        entry["baseline_keys"] = baseline_keys  # so a revocation can take exactly these back out (escalation_revoke.revoke_ruling)
    if predicate is not None:
        entry.update({"predicate": predicate, "predicate_hash": predicate_hash(predicate), "intent": intent or ""})
    if derived_from:
        entry["derived_from"] = sorted(derived_from)  # a standing application: valid only while every source ruling is
    entry = _with_free_id(queue, entry)
    append_record(queue / RULINGS_FILE, entry)
    _carry_out(queue, entry, named, policy, approved)
    return entry


def _carry_out(queue: Path, entry: dict, named: dict[str, list[dict]], policy: Path, approved: dict | None) -> None:
    """Write what a logged ruling decided into the baselines and the policy; every file that cannot be written is named at the end."""
    from bridgeforge.baseline import accept_findings

    failed: dict[str, str] = {}
    if approved is not None:
        try:
            atomic_write_json(policy, approved)
        except OSError as exc:
            failed[policy.name] = str(exc)
    for mod, findings in named.items():
        try:
            accept_findings(queue / mod / "working", entry["baseline_keys"][mod], entry["reason"], findings)  # the reason becomes precedent (escalation_precedent)
        except (OSError, ValueError) as exc:
            failed[mod] = str(exc)
    if failed:
        raise RulingIncomplete(entry, [mod for mod in named if mod not in failed], failed)


def accept_in_mod(workspace: Path, selectors: list[str], reason: str, today: str | None = None) -> dict:
    """Accept one mod's findings as authored (ROADMAP 34.12; done by a scratch script for six mods on 2026-10-04).
    Each selector is `FINDING_ID` or `FINDING_ID:FILE_PART` (a substring of the finding's file). The matching packet
    findings go into the mod's accepted-findings baseline and the reason, with the keys, is appended to
    reports/ESCALATION_REVIEW.md. A selector matching nothing is an error, so a typo never passes silently."""
    from datetime import date

    from bridgeforge.baseline import accept_findings

    if not reason.strip():
        raise ValueError("accepting a finding as authored needs a reason (the evidence).")
    workspace = Path(workspace).expanduser().resolve()
    today = today or date.today().isoformat()
    parsed = [(s.split(":", 1) + [""])[:2] for s in selectors]
    keys: list[str] = []
    named: list[dict] = []
    matched = {s: 0 for s in selectors}
    for path in sorted((workspace / "reports" / "escalations").glob("*--*.json")):
        packet = json.loads(path.read_text(encoding="utf-8"))
        for finding in packet.get("findings") or []:
            for selector, (finding_id, file_part) in zip(selectors, parsed):
                if finding.get("id") == finding_id and file_part in (finding.get("file") or ""):
                    evidence = finding.get("evidence") or []
                    key = f"{finding.get('id')}|{finding.get('file') or ''}|{evidence[0] if evidence else ''}"
                    if key not in keys:
                        keys.append(key)
                    named.append(finding)
                    matched[selector] += 1
    missing = [s for s, n in matched.items() if not n]
    if missing:
        raise ValueError(f"no packet finding matches: {', '.join(missing)} (see `bridgeforge escalation list`).")
    baseline = accept_findings(workspace / "working", keys, findings=named)
    review = workspace / "reports" / "ESCALATION_REVIEW.md"
    old = review.read_text(encoding="utf-8").rstrip() if review.is_file() else "# Escalation review"
    ids = ", ".join(sorted({finding_id for finding_id, _ in parsed}))
    lines = "\n".join(f"- `{k}`" for k in keys)
    review.parent.mkdir(parents=True, exist_ok=True)
    review.write_text(f"{old}\n\n## {today}: {ids} accepted as authored\n\n{reason.strip()}\n\n{lines}\n", encoding="utf-8")
    return {"date": today, "workspace": str(workspace), "keys": keys, "baseline": str(baseline), "reason": reason}

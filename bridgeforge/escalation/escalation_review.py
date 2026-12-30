"""Review aids for escalation agent batches (ROADMAP P15 item 32, 2026-09-30).

`review_sheet`: one Markdown sheet per workspace with each packet's newest attempt: outcome, the diff against the
file it started from, and flags for the changes that needed a human in the 2026-09-29/30 batches:
- a removed ship hint or tag (Covert Actions' agent removed SHIP_WITH_MODULES instead of fixing anything),
- Random, seed or persistent-data logic touched (Vesperon Combine's agent changed its anti-save-scum Random),
- a loop rewritten (Arthr's Faction Blender: an unneeded rewrite),
- an exception swallowed, or more lines deleted than added,
- an agent that asked to run outside its sandbox (dangerouslyDisableSandbox, seen once).
A flag is a pointer for the reviewer, not a verdict.

`snapshot_dir` / `diff_snapshots`: an agent can write the session's memory directory, so a batch records its state
before and reports what changed after.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from bridgeforge.jsonl_log import read_records
from bridgeforge.safeio import atomic_write_text

FLAGS = (
    ("hint-or-tag-removed", "-", re.compile(r"\b(SHIP_WITH_MODULES|CARRIER|CIVILIAN|FREIGHTER|TANKER|UNBOARDABLE|HIDE_IN_CODEX|STATION|hints|tags)\b")),
    ("random-or-save-logic", "±", re.compile(r"\b(Random|getSeed|setSeed|getPersistentData|getMemoryWithoutUpdate|MathUtils\.getRandom)\b")),
    ("loop-rewritten", "±", re.compile(r"^\s*(for|while|do)\b|\.forEach\(|\bIterator\b")),
    ("exception-swallowed", "+", re.compile(r"catch\s*\(\s*(Throwable|Exception|RuntimeException)\b")),
    # ROADMAP 34.7 (2026-10-04): patterns rejected by hand in the agent batches. Review prompts, never verdicts.
    # Mountain-and-Sea's agent used reflection, which RC8's script sandbox forbids.
    ("reflection", "+", re.compile(r"\bjava\.lang\.reflect\b|\.getDeclared(?:Field|Method)s?\s*\(|\.setAccessible\s*\(|\bClass\.forName\s*\(")),
    # Void-Tec's TimerBar moved per-ship state into a static map: session-only, never saved, leaks across battles.
    ("static-map-state", "+", re.compile(r"\bstatic\b[^=;(]*\b(?:Map|HashMap|WeakHashMap|ConcurrentHashMap|LinkedHashMap)\s*<")),
    # ICE's agent hid `this` behind a local to dodge campaign-memory-live-object.
    ("this-hidden-in-local", "+", re.compile(r"\b\w+(?:<[^>]*>)?\s+\w+\s*=\s*this\s*;")),
    # Polaris's agent imported a nested class at the wrong path; worth a look whenever one is added.
    ("nested-class-import", "+", re.compile(r"^\s*import\s+[\w.]*\.[A-Z]\w*\.[A-Z]\w*\s*;")),
)
# A method declaration (return type, name, parameters) whose body is empty; `catch (...) {}` is a different flag.
_EMPTY_BODY = re.compile(r"^\s*(?:(?:public|protected|private|static|final|synchronized)\s+)*[\w<>\[\],.]+\s+(?!catch\b|if\b|while\b|for\b|switch\b)\w+\s*\([^)]*\)\s*(?:throws\s+[\w.,\s]+)?\{\s*\}")
_BARE_RETURN = re.compile(r"^\s*return(?:\s+(?:null|false|true|0|0f))?\s*;\s*$")
TEXT_SUFFIXES = {".java", ".json", ".csv", ".ship", ".variant", ".wpn", ".skin", ".system", ".faction", ".txt", ".md", ".ini", ".settings"}


def snapshot_dir(root: Path) -> dict[str, str]:
    from bridgeforge.file_hash import file_hashes

    root = Path(root)
    return file_hashes(root) if root.is_dir() else {}


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {"added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
            "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k])}


def flag_diff(lines: list[str]) -> list[str]:
    flags = set()
    removed = [line[1:] for line in lines if line.startswith("-") and not line.startswith("---")]
    added = [line[1:] for line in lines if line.startswith("+") and not line.startswith("+++")]
    for name, side, pattern in FLAGS:
        pool = removed if side == "-" else added if side == "+" else removed + added
        if name == "hint-or-tag-removed":
            if any(m.group(1) not in " ".join(added) for line in removed for m in pattern.finditer(line)):
                flags.add(name)
        elif any(pattern.search(line) for line in pool):
            flags.add(name)
    if len(removed) > len(added) + 5:
        flags.add("net-deletion")
        # Void-Tec's HullModDataStorage save hook was gutted to a bare return (34.7).
        if any(_EMPTY_BODY.search(line) or _BARE_RETURN.match(line) for line in added):
            flags.add("method-emptied")
    elif any(_EMPTY_BODY.search(line) for line in added):
        flags.add("method-emptied")
    return sorted(flags)


def _baseline(working: Path, name: str, packet_id: str) -> Path:
    target = working / name
    backup = target.with_name(f"{target.name}.pre-bf-escalation-{packet_id}.bak")
    return backup if backup.is_file() else target


def _read(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []


def review_attempt(workspace: Path, packet_id: str, *, gate: bool = False, before: list[dict] | None = None,
                   packet: dict | None = None) -> dict | None:
    root =Path(workspace) / "scratch" / "escalations" / packet_id
    attempts = sorted(root.glob("attempt-*"), key=lambda p: int(p.name.split("-")[1]) if p.name.split("-")[1].isdigit() else 0)
    if not attempts:
        return None
    attempt = attempts[-1]
    working, sandbox = Path(workspace) / "working", attempt / "working"
    start = json.loads((attempt / "START_TREE.json").read_text(encoding="utf-8")) if (attempt / "START_TREE.json").is_file() else {}
    now = {p.relative_to(sandbox).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
           for p in sorted(sandbox.rglob("*")) if p.is_file() and ".pre-bf-" not in p.name} if sandbox.is_dir() else {}
    changed = sorted(k for k in set(start) | set(now) if start.get(k) != now.get(k)) if start else []
    diffs, flags = {}, set()
    for name in changed:
        if Path(name).suffix.lower() not in TEXT_SUFFIXES:
            diffs[name] = ["(binary or unlisted type; not shown)"]
            continue
        base = _baseline(working, name, packet_id)
        if base.is_file() and start.get(name) and hashlib.sha256(base.read_bytes()).hexdigest() != start[name]:
            # working/ moved on since the attempt started (a hand merge, another packet): a diff would mislead.
            diffs[name] = ["(working/ changed since this attempt started; compare by hand)"]
            flags.add("baseline-moved")
            continue
        lines = list(difflib.unified_diff(_read(base), _read(sandbox / name), "before", "after", lineterm="", n=2))
        diffs[name] = lines
        flags.update(flag_diff(lines))
    output = (attempt / "AGENT_OUTPUT.txt").read_text(encoding="utf-8", errors="replace") if (attempt / "AGENT_OUTPUT.txt").is_file() else ""
    if "dangerouslyDisableSandbox" in output:
        flags.add("asked-to-leave-sandbox")
    note = (attempt / "NOTE.md").read_text(encoding="utf-8", errors="replace").strip() if (attempt / "NOTE.md").is_file() else ""
    review: dict[str, Any] = {"packet": packet_id, "attempt": attempt.name, "changed": changed, "flags": sorted(flags), "diffs": diffs, "note": note}
    if gate:
        if packet is None:
            from bridgeforge.escalation.escalation import EscalationError, load_packet

            try:
                packet = load_packet(Path(workspace), packet_id)
            except (EscalationError, ValueError, OSError):
                packet = None
        from bridgeforge.escalation.escalation_policy import evaluate_attempt

        review["gate"] = evaluate_attempt(packet, Path(workspace), sandbox, changed, review["flags"], diffs, before=before)
    return review


def _outcomes(workspace: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for entry in read_records(Path(workspace) / "reports" / "escalations" / "ledger.jsonl").records:
        if entry.get("runner") == "agent" and entry.get("packet"):
            found[entry["packet"]] = entry.get("outcome", "")
    return found


def _auto_accepted(workspace: Path) -> set[str]:
    ledger = Path(workspace) / "reports" / "escalations" / "ledger.jsonl"
    return {entry["packet"] for entry in read_records(ledger).records if entry.get("auto_accepted") and entry.get("packet")}


def _verdict(review: dict) -> str:
    """One line per packet: ELIGIBLE, NOT ELIGIBLE: <failing gate>, or APPLIED. ELIGIBLE is a report; nothing is applied."""
    if review["outcome"] == "APPLIED":
        return "APPLIED (auto-accepted, not live-accepted)" if review.get("auto_accepted") else "APPLIED"
    gate = review.get("gate")
    if gate is None:
        return "NOT ELIGIBLE: not assessed"
    return "ELIGIBLE" if gate["eligible"] else f"NOT ELIGIBLE: {gate['failed']}"


def _gate_lines(gate: dict) -> list[str]:
    lines = ["Gates (report only: ELIGIBLE applies nothing; only PASS and NOT_APPLICABLE qualify, INCOMPLETE never does):", ""]
    for c in gate["checks"]:
        extra = " [signal, not proof]" if c.get("signal") else ""
        tool = f" tool={json.dumps(c['tool'], sort_keys=True)}" if c.get("tool") else ""
        hashes = f" in={c['input_sha256'][:12]} out={c['output_sha256'][:12]}" if c.get("input_sha256") and c.get("output_sha256") else ""
        lines.append(f"- `{c['check']}` {c['status']}{extra}: {c['reason']}{tool}{hashes}")
    delta = gate.get("scan_delta")
    if delta:
        lines += ["", "Scan delta, findings removed: " + (", ".join(f"`{i}` {f}".strip() for i, f in delta["removed"]) or "none"),
                  "Scan delta, findings added: " + (", ".join(f"`{i}` {f}".strip() for i, f in delta["added"]) or "none")]
    compiled = gate.get("compile")
    if compiled:
        lines += ["Compile-check errors before/after: " + (f"{compiled['errors_before']} / {compiled['errors_after']}" if compiled["checked"] else "not checked (packet has no vanilla core)")]
    return lines + [""]


def review_sheet(workspace: Path, *, write: bool = True, gate: bool = True) -> dict:
    from bridgeforge.escalation.attempt_state import scan_packet_tree, waiting_attempt
    from bridgeforge.escalation.escalation import EscalationError, load_packet
    from bridgeforge.escalation.escalation_policy import evaluate_attempt
    from bridgeforge.revive import packet_provider_roots

    workspace = Path(workspace).expanduser().resolve()
    outcomes, accepted = _outcomes(workspace), _auto_accepted(workspace)
    root = workspace / "scratch" / "escalations"
    reviews = [r for r in (review_attempt(workspace, p.name) for p in sorted(root.iterdir()) if p.is_dir()) if r] if root.is_dir() else []
    before_cache: dict[tuple, list[dict]] = {}
    for review in reviews:
        review["outcome"] = outcomes.get(review["packet"], "")
        review["auto_accepted"] = review["packet"] in accepted
        review["waiting"] = waiting_attempt(workspace, review["packet"])
        if not gate or review["outcome"] == "APPLIED":
            continue
        try:
            packet = load_packet(workspace, review["packet"])
        except (EscalationError, ValueError, OSError):
            packet = None
        before = None
        if packet is not None and review["changed"]:
            core, roots = packet.get("vanilla_core"), packet_provider_roots(packet)
            key = (core, tuple(roots or ()), packet.get("target"))
            if key not in before_cache:
                before_cache[key] = scan_packet_tree(packet, workspace / "working")
            before = before_cache[key]
        review["gate"] = evaluate_attempt(packet, workspace, workspace / "scratch" / "escalations" / review["packet"] / review["attempt"] / "working",
                                      review["changed"], review["flags"], review["diffs"], before=before)
    lines = [f"# Escalation review sheet: {workspace.name}", "",
             "Each packet's newest agent attempt. Flags point at what to read first; they are not verdicts.", ""]
    for r in reviews:
        lines += [f"## {r['packet']} ({r['attempt']}, {r['outcome'] or 'no ledger entry'})", "", f"Verdict: **{_verdict(r)}**", "",
                  "Flags: " + (", ".join(r["flags"]) if r["flags"] else "none"), "",
                  "Changed: " + (", ".join(r["changed"]) if r["changed"] else "nothing"), ""]
        if r["waiting"] is not None and r["attempt"] != f"attempt-{r['waiting']}":
            lines += [f"Attempt {r['waiting']} of an earlier run is VERIFIED and not applied; `escalation apply` takes that one.", ""]
        if r.get("gate"):
            lines += _gate_lines(r["gate"])
        if r["note"]:
            lines += ["Agent note:", "", *[f"> {line}" for line in r["note"].splitlines()], ""]
        for name, diff in r["diffs"].items():
            lines += [f"`{name}`", "", "```diff", *diff, "```", ""]
    if reviews:
        lines += ["## Verdicts", "", *[f"- `{r['packet']}`: {_verdict(r)}" for r in reviews], ""]
    path = workspace / "reports" / "ESCALATION_REVIEW_SHEET.md"
    if write and reviews:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, "\n".join(lines))
    return {"workspace": str(workspace), "reviews": reviews, "sheet": str(path) if write and reviews else None,
            "flagged": [r["packet"] for r in reviews if r["flags"]],
            "eligible": [r["packet"] for r in reviews if (r.get("gate") or {}).get("eligible")]}

"""REVIVE.md and the one action that clears each packet; split from revive.py (ROADMAP-3 98.23 l) to keep it under its cap."""
from __future__ import annotations

from pathlib import Path

from .previous_build import comparison_note, render_grouped
from .revive_build import render_lines as obf_lines
from .standing_acceptance import render_lines


def next_action(packet: dict, workspace: Path) -> str:
    """The one command (or decision) that clears a packet (ROADMAP-3 item 92.11)."""
    ws = f'"{workspace}"'
    finding = packet["finding"]
    if packet.get("could_not_run"):  # 104.6: the fixer's tool could not run; nothing to approve or port
        return f"the fixer could not run ({packet['could_not_run']}); clear that, then `bridgeforge revive {ws} --apply --approve {finding}`"
    if finding == "description-missing":
        return f"`bridgeforge descriptions draft {ws}`, review the sheet, then `bridgeforge descriptions apply {ws} <sheet>`"
    if finding == "player-text-non-english":
        return f"`bridgeforge translate-batch {ws}/working --in-place`, then review"
    if finding == "jar-source-not-rebuilt":
        return f"`bridgeforge src-to-jar {ws} --jar <jar> --vanilla-core <core>` (or approve `jar-source-not-rebuilt` in revive)"
    if packet["kind"] == "agent":
        return f"`bridgeforge escalation run {ws} {packet['id']}` (or `--all`)"
    if packet["tier"] == "auto":
        return f"approve the fixer: `bridgeforge revive {ws} --apply --approve {finding}`"
    return (f"decide; if it stands as authored, `bridgeforge escalation accept {ws} {finding} --reason \"<evidence>\"`")


def render(result: dict) -> str:
    lines = [f"# Revive: {Path(result['workspace']).name}", "", f"Status: **{result['status']}** (hardest remaining tier: {result['hardest_tier']})",
             f"Findings: {result['findings_before']} -> {result['findings_after']}; compile check: {'yes' if result['compile_checked'] else 'no (pass --vanilla-core)'}; "
             f"{'applied' if result['apply'] else 'dry run'}", ""]
    for item in result["applied"]:
        lines.append(f"- fixed `{item['finding']}` ({item['why']}): {', '.join(item['files'])}")
    not_run = result.get("fixers_not_run") or []
    if not_run:  # 104.6: a fixer whose tool could not build or run is not "nothing to do"
        lines += ["", f"## Fixers that could not run ({len(not_run)})", ""]
        lines += [f"- `{item['finding']}`: {item['reason']}" + ("" if item.get("fails_run", True) else " (not applied in this run: a dry "
                  "run or an unapproved fixer)") for item in not_run] + [""]
    left = result.get("fixer_refusals") or []
    if left:  # 104.10: files a fixer refused while it fixed others; the finding stays for them
        lines += ["", f"## Files fixers left alone ({len(left)})", ""] + [f"- `{item['finding']}`: {item['reason']}" for item in left] + [""]
    stamp = result.get("build_stamp")
    if stamp and stamp["state"] != "APPLIED":  # 100.11: a mod revived for the target says so, or the report says why not
        lines.append(f"- gameVersion `{stamp['from']}` -> `{stamp['to']}` not written ({stamp['state']}"
                     + (f": {stamp['reason']}" if stamp.get("reason") else "") + ")"
                     + (": relink first (below)" if stamp["state"] == "HELD" else ": approve `mod-info-game-version-inexact` and rerun with --apply"))
    lines += obf_lines(result.get("obf_relink"), Path(result["workspace"]))  # 96.11
    agent = [p for p in result["packets"] if p["kind"] == "agent"]
    owner = [p for p in result["packets"] if p["kind"] in ("owner", "recreation")]
    previous = result.get("previous_build")  # 95.2: the target build's own findings first, then UNKNOWN, then the pre-existing
    if agent or owner:
        lines += ["", comparison_note(previous)]
    if agent:
        lines += ["", f"## For an AI agent ({len(agent)})", ""] + render_grouped(agent, previous, lambda p: f"- {p['id']} ({p['tier']}): `{p['file']}`")
    if owner:
        # A ready fixer's diff is in the packet; say so here (ROADMAP-3 item 92.6: the Rammer trim was only seen by diffing afterwards).
        lines += ["", f"## For the owner ({len(owner)})", ""] + render_grouped(owner, previous, lambda p: (
            f"- {p['id']} ({p['tier']})" + (f": fixer ready, {p['fixer_files']} file(s) would change; diff in reports/escalations/{p['id']}.md"
                                            if p.get("fixer_files") else "")))
    if result["packets"] and result["status"] != "UNATTENDED_DONE":
        # Say what stands between the mod and UNATTENDED_DONE (the gameVersion bump and the live probe wait for it), with the
        # action that clears each. Scrapyard Armories' only blocker was one cosmetic description and nothing said so
        # (ROADMAP-3 item 92.11, 2026-11-16).
        ws = Path(result["workspace"])
        lines += ["", f"## Blocking UNATTENDED_DONE ({len(result['packets'])})", ""]
        reasons = {item["finding"]: item["reason"] for item in not_run}
        lines += [f"- {p['finding']}: {next_action({**p, 'could_not_run': reasons.get(p['finding'])}, ws)}" for p in result["packets"]]
    lines += render_lines(result.get("standing_acceptances") or [])
    comparison = (result.get("reference_comparison") or {}).get("variant-op-over-budget")
    if comparison and comparison["target"]:
        lines += ["", f"Over-budget variants: {comparison['target']} on the target, {comparison['reference']} on the reference core; "
                      f"{len(comparison['regressions'])} pushed over by the target (only these may be trimmed)."]
    draft = result.get("report_draft")
    if draft:
        lines += ["", f"Report draft: {draft['status']}"]
        lines += [f"- {item}" for item in draft.get("blocking", [])]
        lines += [f"- {draft[key]}" for key in ("reason", "report_path", "plan_path") if draft.get(key)]
    lines += ["", result["next"]]
    return "\n".join(lines) + "\n"

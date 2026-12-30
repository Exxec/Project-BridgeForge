"""Reads the probe's save-and-reload fingerprint lines (next probe version, ROADMAP item 75 R6 evidence emitter).

The probe (`save_reload: {after_days, slot_note}` in the probe config) logs, in the first run, `fingerprint|INFO|phase=before|section=<s>;
count=;len=;fnv=` for each section, then `fingerprint|INFO|save|cmdSave returned true;ts=`. On the next load of that save it logs the stored
digests again (`phase=before`, `source=file`), the recomputed ones (`phase=after`) and `fingerprint|<status>|compare|equal=<bool>;diff=<sections>`.

`parse_fingerprint` is trust-minimal: it never takes the probe's own `equal=` on its word. `milestones.reload_after_save` (the field name
Project Go's RunRecordImport reads) is true only when a compare line was observed; the `fingerprint.equal` flag is true only when the compare
line says equal AND every section has a before and an after digest that match. Pure; reads a log text, launches nothing.

Since probe 0.3.20 a `fingerprint|WARN|diff|section=systems;system=<id>;...;custom_lost=<ids>;custom_added=<ids>` line names each differing
system (`systems_differing`; empty for an older probe, which named only the first and counted asteroids and junk that the game itself
remakes, RC8-109). `more_systems` counts the systems past the probe's 50 lines, `cut` names the sections whose stored text was cut, so that
not every difference could be named, and `not_compared_fell` holds the probe's warnings about what it only counts.
"""
from __future__ import annotations

import re
from pathlib import Path

NAMES_LOSSES_FROM_PROBE = (0, 3, 20)
SECTIONS = ("markets", "systems", "rings", "fleets", "player", "cargo", "mod", "totals")
_LINE = re.compile(r"BF-PROBE\|(?P<version>[^|]*)\|fingerprint\|(?P<status>[A-Z]+)\|(?P<subject>[^|]*)\|(?P<detail>[^|\r\n]*)")


def _fields(detail: str) -> dict[str, str]:
    return {key: value for key, _, value in (part.partition("=") for part in detail.split(";") if "=" in part)}


def names_losses(version: str | None) -> bool:
    """Whether this probe names what each system lost. An unreadable version counts as one that does: only a probe known to be older may
    have its difference explained away."""
    if version is None:
        return False
    parts = version.split(".")
    return not all(part.isdigit() for part in parts) or tuple(map(int, parts)) >= NAMES_LOSSES_FROM_PROBE


def parse_fingerprint(text: str) -> dict | None:
    """The fingerprint block for a log, or None when the log has no fingerprint line at all."""
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    compare: dict | None = None
    saved: bool | None = None
    systems: list[dict[str, str]] = []
    more_systems, cut, fell = 0, [], []
    version: str | None = None
    for match in _LINE.finditer(text):
        version = match.group("version")
        subject, fields = match.group("subject"), _fields(match.group("detail"))
        if subject == "diff" and "note" in fields:
            cut.append(fields.get("section", "?"))
        if subject in ("phase=before", "phase=after") and fields.get("section") in SECTIONS and fields.get("fnv"):
            (before if subject == "phase=before" else after)[fields["section"]] = fields["fnv"]
        elif subject == "compare":
            compare = {"equal_logged": fields.get("equal") == "true",
                       "diff_logged": [s for s in fields.get("diff", "").split(",") if s]}
        elif subject == "diff" and fields.get("section") == "systems" and fields.get("system"):
            systems.append({key: fields.get(key, "none") for key in ("system", "only_before", "only_after", "custom_lost", "custom_added")})
        elif subject == "diff" and fields.get("more_systems", "").isdigit():
            more_systems = int(fields["more_systems"])
        elif subject == "not-compared" and match.group("status") == "WARN":
            fell.append(match.group("detail"))
        elif subject == "save":
            saved = match.group("detail").startswith("cmdSave returned true")
    if version is None:
        return None
    differing = [s for s in SECTIONS if before.get(s) != after.get(s) or s not in before]
    observed = compare is not None
    equal = bool(compare is not None and compare["equal_logged"] and not differing and not compare["diff_logged"] and not cut and not systems and not more_systems)
    diff = sorted(set(differing) | set(compare["diff_logged"] if compare else [])) if observed else []
    return {"compare_observed": observed, "equal": equal, "diff_sections": diff, "save_returned_true": saved,
            "sections_before": len(before), "sections_after": len(after), "digests_before": before, "digests_after": after,
            "systems_differing": systems, "more_systems": more_systems, "cut": sorted(set(cut)), "not_compared_fell": fell, "probe_version": version}


def reload_next_step(rig: Path, test_id: str, block: dict | None) -> str:
    """The hint after a save-reload run (93.63: it named `run-manifest evaluate`, which does not exist). A lone `systems` diff is the
    reload shape RC8-41 records with a nearly vanilla mod set, so the hint names it for a probe older than 0.3.20. A newer one compares
    neither asteroids nor junk (RC8-109), so its diff is never explained away, also when its text was cut and names no system."""
    line = f'  Next: bridgeforge run-manifest check "{rig}" {test_id}-reload --json (milestones.reload_after_save, fingerprint block).'
    if not block:
        return line
    for fell in block.get("not_compared_fell") or []:
        line += f"\n  WARN fewer after the reload, of what is only counted: {fell}"
    if block.get("equal"):
        return line
    if not names_losses(block.get("probe_version")):
        if block.get("diff_sections") == ["systems"]:
            line += ("\n  Only 'systems' differs: compare the WARN diff line with RC8-41 in docs/RC8_BEHAVIOUR.md (one system with fewer"
                     " entities after any reload).")
        return line
    systems, more = block.get("systems_differing") or [], block.get("more_systems") or 0
    if systems:
        rest = len(systems) - 5 + more if len(systems) > 5 else more
        line += "\n  Systems that differ, asteroids and orbital junk left out (RC8-109): " + "; ".join(
            f"{row['system']} lost {row['custom_lost']}, gained {row['custom_added']}" for row in systems[:5]) + (f"; and {rest} more" if rest else "")
    if block.get("cut"):
        line += (f"\n  The stored text of {', '.join(block['cut'])} was cut, so not every difference is named: treat the rest as lost until "
                 "the save itself was looked at.")
    return line

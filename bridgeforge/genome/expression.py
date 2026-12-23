"""94.G6: does a carried gene work in play, not only load? The probe checks of a gene, and their verdict.

`checks(gene)` turns a gene manifest into the probe's `gene_checks` (probe 0.3.7, `GeneChecks.java`); `gene boot stage` writes
them into the carrier's boot workspace (`PROBE_EXPECTATIONS.json`), from where `probe-group install` puts them in the probe
config. `judge(log, checks)` reads the probe's `gene-expression` lines back; `gene boot evaluate` records the result beside the
boot's own verdict, which it never changes: a gene that loads but was not seen to work is BOOTED and NOT_OBSERVED.

What the probe can look at so far (the pilots' kinds; `PHENOTYPE` in gene.py names each kind's obligation):

| Kind | What the game must show |
|---|---|
| star-system | exactly one system of that name in a new sector, with planets |
| industry | on a market and working, and the market's numbers change when its effect is taken off and put back |
| hullmod | cargo its gene names holds still for a day without it, and changes in a day aboard a fleet with one ship carrying it |
| combat-plugin | the plugin runs, and the gene's own hulls appear only after a ship with a hull mod its code looks for joins the enemy's reserves |

An obligation the probe has no check for is listed under `unchecked`, and the gene is then not OBSERVED as a whole.
"""
from __future__ import annotations

from pathlib import Path

CHECK = "gene-expression"  # GeneChecks.CHECK
OBSERVED, FAILED, NOT_OBSERVED = "OBSERVED", "FAILED", "NOT_OBSERVED"
# Used up by any fleet, so a change shows nothing about the gene.
FLEET_CARGO = frozenset({"supplies", "fuel", "crew"})
_PLUGIN_LOCUS = "data/config/settings.json#/plugins/"


def _ids(refs: list, kind: str) -> list[str]:
    return sorted({str(ref).split(":", 1)[1] for ref in refs or [] if str(ref).startswith(f"{kind}:")})


def _hullmod(gene: dict, ref: str) -> dict:
    cargo = _ids((gene.get("needs") or {}).get("vanilla") or [], "commodity")
    return {"ref": ref, "cargo": [c for c in cargo if c not in FLEET_CARGO]}


def _combat_plugin(gene: dict, ref: str) -> dict | None:
    """None when the manifest does not say what sets the plugin off and what it brings in: the probe could not tell."""
    key = ref.split(":", 1)[1]
    statement = next((r.get("statement") for r in gene.get("registrations") or [] if r.get("locus") == _PLUGIN_LOCUS + key), None)
    triggers = _ids([c.get("subject") for c in gene.get("conditions") or [] if c.get("kind") == "checks-for"], "hullmod")
    hulls = _ids(gene.get("provides") or [], "hull")
    if not (statement and triggers and hulls):
        return None
    return {"ref": ref, "class": statement, "triggers": triggers, "hulls": hulls}


def checks(gene: dict) -> tuple[list[dict], list[str]]:
    """(the probe's checks of this gene, the refs with an obligation the probe cannot check). A star system or industry is
    checked wherever it is provided, a hull mod or plugin only as the gene's anchor: the ones a gene merely carries are parts."""
    anchors = [str(a) for a in gene.get("anchors") or []]
    made, unchecked = [], []
    for ref in sorted(set(anchors) | {str(p) for p in gene.get("provides") or []}):
        kind = ref.split(":", 1)[0]
        check = None
        if kind in ("star-system", "industry"):
            check = {"ref": ref}
        elif ref in anchors and kind == "hullmod":
            check = _hullmod(gene, ref)
        elif ref in anchors and kind == "combat-plugin":
            check = _combat_plugin(gene, ref)
        if check:
            made.append(check)
        elif ref in anchors:
            unchecked.append(ref)
    return made, unchecked


def judge(log: Path, gene_checks: list[dict], unchecked: list[str], staged: list[dict]) -> dict:
    """{verdict, checks: {ref: {status, lines}}, unchecked, problems}: a ref is FAILED on any FAIL line, OBSERVED on an OK line,
    else NOT_OBSERVED. The verdict is FAILED when any is, OBSERVED when all are and nothing is unchecked. `staged`: the checks
    the run's probe config had; a check it did not have, or had otherwise, was not made, whatever the log says."""
    from bridgeforge.probe.probe_record import _PROBE_LINE

    lines: dict[str, list[tuple[str, str]]] = {str(check["ref"]): [] for check in gene_checks if check in staged}
    problems = [f"{check['ref']}: the run was not staged with this check; stage and boot the carrier again"
                for check in gene_checks if check not in staged]
    if lines:
        for line in Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
            match = _PROBE_LINE.search(line)
            if not match or match["check"] != CHECK:
                continue
            if match["subject"] in lines:
                lines[match["subject"]].append((match["status"], match["detail"].strip()))
            elif ":" not in match["subject"]:  # the probe's own trouble, about no one gene
                problems.append(f"{match['subject']}: {match['detail'].strip()}"[:400])
    result: dict[str, dict] = {str(check["ref"]): {"status": NOT_OBSERVED, "lines": []} for check in gene_checks}
    for ref, seen in lines.items():
        statuses = {status for status, _detail in seen}
        status = FAILED if "FAIL" in statuses else OBSERVED if "OK" in statuses else NOT_OBSERVED
        result[ref] = {"status": status, "lines": [f"{s}: {detail}"[:400] for s, detail in seen]}
    found = {entry["status"] for entry in result.values()}
    verdict = FAILED if FAILED in found else OBSERVED if found == {OBSERVED} and not unchecked else NOT_OBSERVED
    return {"verdict": verdict, "checks": result, "unchecked": unchecked, "problems": problems}

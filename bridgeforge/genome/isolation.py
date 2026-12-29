"""94.G2: judging a carrier's scan against its donor's (split from proof.py; ROADMAP-3 106.3, review area 5).

- **Which references are the donor's own.** A finding used to count as inherited when the donor had the same (id, file) pair.
  `content-reference-unresolved` is one finding for a whole mod, so one unrelated bad id anywhere in the donor excused every hole in
  the carrier. Each reference is now compared: the unresolved ids from the scan's full list (the evidence is cut at 25), any other
  finding by its evidence items, without line numbers and counts, which differ in a carrier that holds only some of the rows.
- **What the gene itself lists as missing.** The verdict ignored `unknowns.missing`. A part the donor has and the carrier lacks fails
  isolation. A part the donor lacks too is no fault of the closure, but the gene is not whole, so the result says so in words
  (`stated`) wherever the verdict is shown.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from bridgeforge.escalation.new_damage import _MORE, evidence_items, is_note

CARRIER_FILES = ("mod_info.json",)
# About the dependencies the generated mod_info.json declares, though the finding names no file: a needed library no carried code calls
# is no hole in the carrier.
CARRIER_FINDINGS = ("declared-library-unreferenced",)
UNRESOLVED = "content-reference-unresolved"
NOT_RECORDED = "not recorded"


class Held(NamedTuple):
    """What a scan names: {(finding, file): {comparable item: the line it came from}}, the findings whose list the scanner cut short,
    and whether the unresolved ids are the full list (then each is exactly `kind:id`)."""
    items: dict[tuple[str, str], dict[str, str]]
    cut: set[tuple[str, str]]
    full_ids: bool


def id_named(line: str, ident: str) -> bool:
    """`ident` as a whole word of `line`; a dot before it is a boundary, so `data.hullmods.tank_script` names `tank_script`."""
    return re.search(rf"(?<!\w){re.escape(ident)}(?!\w)", line) is not None


def references(result) -> Held:
    """What every finding of a scan names. A list's own "... 3 more" line is kept word for word and marks the finding as cut."""
    items: dict[tuple[str, str], dict[str, str]] = {}
    cut: set[tuple[str, str]] = set()
    listed = (getattr(result, "migration_context", None) or {}).get("unresolved_content_references")
    full, unresolved = isinstance(listed, dict), listed if isinstance(listed, dict) else {}
    for finding in result.findings:
        key = (finding.id, finding.file or "")
        held = items.setdefault(key, {})
        if full and finding.id == UNRESOLVED:
            held.update({f"{kind}:{ident}": f"{kind}:{ident} ({len(files)} file(s))" for kind, table in unresolved.items()
                         for ident, files in table.items()})
            continue
        for line in finding.evidence or [finding.explanation]:
            if _MORE.search(str(line)):
                cut.add(key)
                held[str(line)] = str(line)
            else:
                held.update({shape: str(line) for shape, _count in evidence_items([line]) if not is_note(shape)})
    return Held(items, cut, full)


def classify_isolation(donor, carrier, gene: dict) -> dict:
    """PASS when every reference the carrier's findings name is the donor's own, the carrier's mod_info.json's, or one the gene
    provides or needs. A line that cannot be compared because the scanner cut a list short is `undecided`: listed, never a fault."""
    theirs, ours = references(donor), references(carrier)
    allowed = set(gene["provides"]) | set(gene["needs"]["vanilla"]) | set(gene["needs"].get("genes") or [])
    inherited, carrier_own, failures, undecided = [], [], [], []
    for (finding, file), items in sorted(ours.items.items()):
        if file in CARRIER_FILES or finding in CARRIER_FINDINGS:
            carrier_own.append({"finding": finding, "file": file})
            continue
        held, shared = theirs.items.get((finding, file)), []
        if held is None and not items:  # only notes, and the donor has no such finding
            failures.append({"finding": finding, "file": file, "reference": finding})
        for shape, line in sorted(items.items()):
            row = {"finding": finding, "file": file, "reference": line}
            known = shape in allowed if ours.full_ids else any(id_named(line, ident) for ident in allowed)
            if _MORE.search(line):
                undecided.append(row)
            elif held is not None and shape in held:
                shared.append(shape)
            elif finding == UNRESOLVED and known:
                continue
            elif held is not None and (finding, file) in theirs.cut:
                undecided.append(row)
            else:
                failures.append(row)
        if shared or (held is not None and not items):
            inherited.append({"finding": finding, "file": file, "references": shared})
    return {"verdict": "FAIL" if failures else "PASS", "inherited": inherited, "carrier_own": carrier_own, "failures": failures,
            "undecided": undecided}


# What describe adds after the name when it looked the part up itself, and what that says about the donor.
_SAID = ((re.compile(r": no [\w.]+ defines it\b"), "lacks"),  # a hull style, an engine style or a sound
         (re.compile(r": it has a table row but no \."), "lacks"),  # the row is there, the file the game needs with it is not
         (re.compile(r"so the game leaves it out \(RC8-(?:94|97)\)"), "lacks"),  # a hull or entity whose files are there and not enough
         (re.compile(r": defined by a file this tracer does not read"), "has"))


def part_name(entry: str) -> str:
    """`weapon:x` of `weapon:x (why)` and of `weapon:x: why`."""
    return re.split(r" \(|: ", entry, maxsplit=1)[0].strip()


def missing_parts(root: Path, genes: list[dict], carrier: Path) -> list[dict]:
    """Each part the genes list as missing, with whether the donor holds it: `has`, `lacks` or `unknown`. One the built carrier holds
    after all is `carried`: in a set, a class one gene lacks may be another gene's member."""
    from bridgeforge.genome.holder import Holder

    entries = sorted({str(entry) for gene in genes for entry in (gene.get("unknowns") or {}).get("missing") or []})
    if not entries:
        return []
    donor, built = Holder(root), Holder(carrier)

    def state(entry: str) -> str:
        said = next((word for pattern, word in _SAID if pattern.search(entry)), None)
        if said:
            return said
        name = part_name(entry)
        return "carried" if built.has(name) else {True: "has", False: "lacks", None: "unknown"}[donor.has(name)]

    return [{"part": entry, "donor": state(entry)} for entry in entries]


def judge_missing(isolation: dict, parts: list[dict]) -> dict:
    """`isolation` with the gene's missing parts in its verdict and in the words that go with it."""
    ours = [part for part in parts if part["donor"] in ("has", "unknown")]
    judged = {**isolation, "missing_parts": parts, "verdict": "FAIL" if ours else isolation["verdict"]}
    return {**judged, "stated": stated(judged)}


def stated(isolation: dict) -> str:
    """The verdict as it is shown: never a plain PASS while the gene is known not to be whole."""
    parts = isolation.get("missing_parts") or []
    ours = [part_name(part["part"]) for part in parts if part["donor"] in ("has", "unknown")]
    if isolation["verdict"] != "PASS":
        return isolation["verdict"] + (f", the carrier lacks parts the gene lists as missing: {', '.join(ours)}" if ours else "")
    lacks = {part_name(part["part"]) for part in parts if part["donor"] == "lacks"}
    lacks |= {ref for row in isolation.get("inherited") or [] if row["finding"] == UNRESOLVED for ref in row["references"]}
    text = "PASS" + (f", the donor lacks these too: {', '.join(sorted(lacks))}" if lacks else "")
    undecided = isolation.get("undecided") or []
    return text + (f"; {len(undecided)} finding line(s) could not be compared (a list was cut short)" if undecided else "")


def stated_of(proof: dict, genes: list[dict]) -> str:
    """The words of a proof read back from its file. One made before 106.3 has none, and its verdict never looked at what the gene
    lists as missing: that is said, not passed over."""
    if isinstance(proof.get("stated"), str):
        return proof["stated"]
    parts = [str(entry) for gene in genes for entry in (gene.get("unknowns") or {}).get("missing") or []]
    named = f"; the gene lists {len(parts)} missing part(s)" if parts else ""
    return f"{proof.get('verdict')}, missing parts {NOT_RECORDED} (made before 106.3){named}"


__all__ = ["CARRIER_FILES", "Held", "classify_isolation", "id_named", "judge_missing", "missing_parts", "references", "stated", "stated_of"]

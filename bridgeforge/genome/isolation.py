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

from bridgeforge.cut_list import is_cut_line
from bridgeforge.escalation.new_damage import evidence_items, is_note

CARRIER_FILES = ("mod_info.json",)
# About the dependencies the generated mod_info.json declares, though the finding names no file: a needed library no carried code calls
# is no hole in the carrier.
CARRIER_FINDINGS = ("declared-library-unreferenced",)
UNRESOLVED = "content-reference-unresolved"
NOT_RECORDED = "not recorded"
FROM = "from "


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
            if is_cut_line(line):
                cut.add(key)
                held[str(line)] = str(line)
            else:
                held.update({shape: str(line) for shape, _count in evidence_items([line]) if not is_note(shape)})
    return Held(items, cut, full)


def merged(scans: list[Held]) -> Held:
    """What several donors name together: a composition's parts come from more than one mod."""
    items: dict[tuple[str, str], dict[str, str]] = {}
    for scan in scans:
        for key, held in scan.items.items():
            items.setdefault(key, {}).update(held)
    return Held(items, {key for scan in scans for key in scan.cut}, all(scan.full_ids for scan in scans))


def compare(theirs: Held, ours: Held, allowed: set[str]) -> dict[str, list]:
    """Every line of `ours` as {finding, file, reference}: `inherited` when `theirs` names it too, `undecided` when it cannot be compared
    because the scanner cut a list short, else `failures`, unless it is an unresolved id among `allowed`. `carrier_own`: the findings
    about the mod_info.json the proof itself wrote. One judge for `gene prove`, `prove-set` and `compose`, so they cannot disagree."""
    found: dict[str, list] = {"inherited": [], "carrier_own": [], "failures": [], "undecided": []}
    for (finding, file), named in sorted(ours.items.items()):
        items = {shape: line for shape, line in named.items() if not shape.startswith("count:")} or named  # the other items tell
        if file in CARRIER_FILES or finding in CARRIER_FINDINGS:
            found["carrier_own"].append({"finding": finding, "file": file})
            continue
        held = theirs.items.get((finding, file))
        if not items:  # only notes
            found["inherited" if held is not None else "failures"].append({"finding": finding, "file": file, "reference": finding})
        for shape, line in sorted(items.items()):
            row = {"finding": finding, "file": file, "reference": line}
            known = shape in allowed if ours.full_ids else any(id_named(line, ident) for ident in allowed)
            if is_cut_line(line):
                found["undecided"].append(row)
            elif held is not None and shape in held:
                found["inherited"].append({**row, "item": shape})
            elif finding == UNRESOLVED and known:
                continue
            elif held is not None and (finding, file) in theirs.cut:
                found["undecided"].append(row)
            else:
                found["failures"].append(row)
    return found


def classify_isolation(donor, carrier, gene: dict) -> dict:
    """PASS when every reference the carrier's findings name is the donor's own, the carrier's mod_info.json's, or one the gene
    provides or needs. A line that cannot be compared because the scanner cut a list short is `undecided`: listed, never a fault."""
    allowed = set(gene["provides"]) | set(gene["needs"]["vanilla"]) | set(gene["needs"].get("genes") or [])
    found = compare(references(donor), references(carrier), allowed)
    shared: dict[tuple[str, str], list[str]] = {}
    for row in found["inherited"]:
        shared.setdefault((row["finding"], row["file"]), []).extend([row["item"]] if "item" in row else [])
    inherited = [{"finding": finding, "file": file, "references": items} for (finding, file), items in shared.items()]
    return {"verdict": "FAIL" if found["failures"] else "PASS", **found, "inherited": inherited}


# What describe adds after the name when it looked the part up itself, and what that says about the donor.
_SAID = ((re.compile(r": no [\w.]+ defines it\b"), "lacks"),  # a hull style, an engine style or a sound
         (re.compile(r": it has a table row but no \."), "lacks"),  # the row is there, the file the game needs with it is not
         (re.compile(r"so the game leaves it out \(RC8-(?:94|97)\)"), "lacks"),  # a hull or entity whose files are there and not enough
         (re.compile(r": defined by a file this tracer does not read"), "has"))


def part_name(entry: str) -> str:
    """`weapon:x` of `weapon:x (why)` and of `weapon:x: why`."""
    return re.split(r" \(|: ", entry, maxsplit=1)[0].strip()


def _missing(genes: list[dict]) -> list[str]:
    return sorted({str(entry) for gene in genes for entry in (gene.get("unknowns") or {}).get("missing") or []})


def _said(entry: str) -> str | None:
    return next((word for pattern, word in _SAID if pattern.search(entry)), None)


def from_libraries(root: Path, genes: list[dict], provider_roots: list[Path]) -> dict[str, str]:
    """{a part the genes list as missing: the mod id of the library that holds it}: only of a library the donor declares, whose folder
    is under `provider_roots` and really holds the part. Without the folder a part stays missing."""
    from bridgeforge.bytecode.java_toolchain import declared_dependencies
    from bridgeforge.genome.carrier_load import dependency_folders
    from bridgeforge.genome.holder import Holder
    from bridgeforge.mod_files import read_mod_info

    entries = [entry for entry in _missing(genes) if _said(entry) != "has"]
    folders = dependency_folders(provider_roots, declared_dependencies(Path(root))) if entries and provider_roots else []
    held: dict[str, str] = {}
    if folders:
        donor = Holder(root)
        entries = [entry for entry in entries if not donor.has(part_name(entry))]
    for folder in folders:
        library, ident = Holder(folder), str((read_mod_info(folder) or {}).get("id"))
        held.update({entry: ident for entry in entries if entry not in held and library.has(part_name(entry))})
    return held


def missing_parts(root: Path, genes: list[dict], carrier: Path, libraries: dict[str, str] | None = None) -> list[dict]:
    """Each part the genes list as missing, with whether the donor holds it: `has`, `lacks`, `unknown`, `not loaded` (a class where the
    game does not look for it) or `from <library>` (`from_libraries`). One the built carrier holds after all is `carried`: in a set, a
    class one gene lacks may be another gene's member."""
    from bridgeforge.genome.holder import Holder

    entries, libraries = _missing(genes), libraries or {}
    if not entries:
        return []
    donor, built = Holder(root), Holder(carrier)

    def state(entry: str) -> str:
        if entry in libraries:
            return f"{FROM}{libraries[entry]}"
        said, name = _said(entry), part_name(entry)
        if said:
            return said
        if built.has(name):
            return "carried"
        return "not loaded" if donor.not_loaded(name) else {True: "has", False: "lacks", None: "unknown"}[donor.has(name)]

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
    library = {part_name(part["part"]): part["donor"][len(FROM):] for part in parts if part["donor"].startswith(FROM)}
    unloaded = sorted({part_name(part["part"]) for part in parts if part["donor"] == "not loaded"})
    lacks = {part_name(part["part"]) for part in parts if part["donor"] == "lacks"}
    lacks |= {ref for row in isolation.get("inherited") or [] if row["finding"] == UNRESOLVED for ref in row["references"]} - set(library)
    text = "PASS" + (f", the donor lacks these too: {', '.join(sorted(lacks))}" if lacks else "")
    text += f", the game does not load these from the donor either: {', '.join(unloaded)}" if unloaded else ""
    text += ", from a library: " + ", ".join(f"{name} ({ident})" for name, ident in sorted(library.items())) if library else ""
    return text + undecided_words(isolation)


def undecided_words(proof: dict) -> str:
    undecided = proof.get("undecided") or []
    return f"; {len(undecided)} finding line(s) could not be compared (a list was cut short)" if undecided else ""


def stated_of(proof: dict, genes: list[dict]) -> str:
    """The words of a proof read back from its file. One made before 106.3 has none, and its verdict never looked at what the gene
    lists as missing: that is said, not passed over."""
    if isinstance(proof.get("stated"), str):
        return proof["stated"]
    parts = [str(entry) for gene in genes for entry in (gene.get("unknowns") or {}).get("missing") or []]
    named = f"; the gene lists {len(parts)} missing part(s)" if parts else ""
    return f"{proof.get('verdict')}, missing parts {NOT_RECORDED} (made before 106.3){named}"


__all__ = ["CARRIER_FILES", "Held", "classify_isolation", "compare", "from_libraries", "id_named", "judge_missing", "merged", "missing_parts", "references", "stated", "stated_of", "undecided_words"]

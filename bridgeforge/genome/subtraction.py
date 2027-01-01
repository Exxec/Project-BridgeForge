"""94.G2: judging the donor without the gene against the donor as it is (split from proof.py; ROADMAP-3 106.3, review area 5).

- **What is compared.** The same references as in the isolation proof (`isolation.references`): the full list of unresolved ids, and
  evidence items without line numbers and counts. Comparing whole lines, one id that moved into the shown first 25, or `... 5 more`
  becoming `... 4 more`, read as a new reference and failed a clean gene.
- **Who uses the gene.** Newer checks name a missing part on one line and its user on the next (`system:my_sys`, `hull:ha`). For the
  checks in `_USER_LINES` such a line is where the dependent stands: it becomes the dependent's `from` (the file) and `at` (the
  line). Only a line of the same finding as one naming an id the gene provides counts, and of no other check.
- **A shared picture is a leak.** A donor part that names a file the gene took cannot load without it, whatever the file is called.
"""
from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.cut_list import is_cut_line
from bridgeforge.genome.isolation import id_named, references
from bridgeforge.licence_ledger import member_file

NOT_LOCATED = "(not located)"
Key = tuple[str, str]  # (finding id, file)

# The check: the lines that say which part of the donor names the missing one. A group `file` names another file than the finding's.
_USER_LINES = {
    "hull-system-missing": re.compile(r"(?:hull|skin):"),
    "wing-variant-missing": re.compile(r"wing:"),
    "module-variant-missing": re.compile(r"slot:"),
    "ship-role-variant-missing": re.compile(r"role:(?P<file>.+):[^:]*$"),
    "mission-variant-not-defined": re.compile(r"mission:(?P<file>.+)$"),
    "mission-local-variant-hull-missing": re.compile(r"(?:variant|hull):"),
    "mission-local-variant-weapon-missing": re.compile(r"variant:"),
    "mission-local-fleet-reference-missing": re.compile(r"(?!)"),
}
_STATE_LINES = ("resolution: missing-local",)  # what those checks say about the reference, naming nothing
# These stand at the first file that imports the library: with that file gone, the same import is reported at the next one.
_AT_FIRST_FILE = ("external-mod-api-import", "external-mod-api-import-declared")
_ASSET_CHECKS = ("asset-reference-missing", "startup-asset-missing")
_UNUSED_LIBRARY = "declared-library-unreferenced"
_BACKUP_LEFT = "fixer-backup-orphaned"  # BridgeForge's own `<file>.pre-bf-fix-<id>.bak`, left when the gene took the file: no part of the mod
_UNCHECKED_HULL = "hull-phase-unresolved"

# A qualifier in words: no path, number or punctuation an id carries, and more than one word, as one alone may be an id (106.3).
_PROSE = re.compile(r"^[A-Za-z][A-Za-z,']* [A-Za-z ,']*$")
# A scanner's own totals inside a finding's evidence ("differ:0", "source-only:9", "common prefix: x_ (3 ids)"): counts, not
# references to anything (P2, 2026-11-19). Set aside as summaries when they name nothing of the gene.
_SUMMARY_LINE = re.compile(r"^(?:[\w -]+:\s*\d+|.*\(\d+ ids?\)|common prefix: .*)$")


def registered_classes(gene: dict) -> list[str]:
    """The classes the gene's registrations name: a combat plugin's class, or a star system's generator (`statement` is
    `<class>: <methods called>`)."""
    return sorted({element["statement"].split(":", 1)[0].strip() for element in gene["registrations"]})


def _other_names(gene: dict) -> list[str]:
    """What else of the gene a reference could name: member file stems, settings keys, class names."""
    names = set()
    for member in gene["members"]:
        path = member["path"]
        if member["what"] == "json-entry":
            names.add(path.partition("#")[2][1:])
        elif member["what"] == "jar-class":
            names.add(Path(path.partition("!")[2]).stem)
        else:
            names.add(Path(member_file(path)).stem)
    return sorted(names - {p.split(":", 1)[1] for p in gene["provides"]})


class _Gene:
    """What a line can name of the gene."""

    def __init__(self, gene: dict) -> None:
        self.provides, self.others = gene["provides"], _other_names(gene)
        self.files = {m["path"].casefold() for m in gene["members"] if m["what"] == "file"}
        self.mods = set((gene.get("needs") or {}).get("mods") or [])
        system = gene.get("kind") == "star-system"  # a partial gene (no kind) is not a star system
        classes = registered_classes(gene) if system else []
        self.qualified = {form for cls in classes for form in (cls, cls.replace(".", "/"))}
        self.simple = {cls.rsplit(".", 1)[-1] for cls in classes}

    def provided(self, line: str) -> list[str]:
        return [p for p in self.provides if id_named(line, p) or id_named(line, p.split(":", 1)[1])]

    def registers(self, finding: str, line: str) -> bool:
        # A simple name ("Via") may be any word of a line, so it counts only in an import or class finding (review
        # 2026-11-20: a faction or row named like the generator was filed as the registration, a false PASS).
        names = self.qualified | (self.simple if re.search(r"import|class", finding) else set())
        return any(id_named(line, name) for name in names)

    def took_file(self, finding: str, line: str) -> bool:
        return finding in _ASSET_CHECKS and line.startswith("path:") and line[len("path:"):].strip().replace("\\", "/").lstrip("/").casefold() in self.files

    def only_user_of(self, finding: str, line: str) -> bool:
        from bridgeforge.scan.scan_common import LIBRARY_DEPENDENCY_IDS

        return finding == _UNUSED_LIBRARY and LIBRARY_DEPENDENCY_IDS.get(line, line) in self.mods

    def left_backup(self, finding: str, line: str) -> bool:
        return finding == _BACKUP_LEFT and line.partition(".pre-bf-fix-")[0].replace("\\", "/").casefold() in self.files


def _users(after, names: _Gene) -> tuple[dict[tuple[Key, str], list[tuple[str, str, str]]], set[tuple[Key, str]]]:
    """({(key, line): [(file, provided id, line that names the user)]}, the lines that only describe such a finding) from the checks
    known to name the user. Read finding by finding: two findings of one check and file name different parts."""
    users: dict[tuple[Key, str], list[tuple[str, str, str]]] = {}
    about: set[tuple[Key, str]] = set()
    for finding in after.findings:
        key, lines = (finding.id, finding.file or ""), [str(line) for line in finding.evidence or []]
        if any(names.took_file(finding.id, line) for line in lines):
            about.update((key, line) for line in lines if line.startswith("field:"))
        pattern = _USER_LINES.get(finding.id)
        naming = [line for line in lines if names.provided(line)] if pattern else []
        if pattern is None or not naming:
            continue
        provided = sorted({p for line in naming for p in names.provided(line)})
        found = [(match.groupdict().get("file") or key[1], line) for line in lines if line not in naming and (match := pattern.match(line))]
        rows = [(file, p, at) for file, at in found or [(key[1], "")] for p in provided]
        # Under the user's line too: the id may stand in a note alone (`resolved-via-skin:x`), which is no reference.
        for line in [*naming, *(at for _file, at in found)]:
            users.setdefault((key, line), []).extend(rows)
        about.update((key, line) for line in lines if line in _STATE_LINES)
    return users, about


def _new_lines(before, after) -> tuple[list[tuple[Key, str]], set[Key]]:
    """(each line of `after` that names something `before` does not name, the findings whose list was cut short in `before`)."""
    old, now = references(before), references(after)
    anywhere = {(key[0], shape) for key, items in old.items.items() for shape in items if key[0] in _AT_FIRST_FILE}
    new = {(key, line) for key, items in now.items.items() for shape, line in items.items()
           if shape not in old.items.get(key, {}) and (key[0], shape) not in anywhere}
    new |= {(key, key[0]) for key, items in now.items.items() if not items and key not in old.items}  # a new finding with only notes
    return sorted(new), old.cut


def _dependents(rows: list[tuple[str, str, str]]) -> list[dict]:
    """One row per (from, to), with every place in the file under `at`."""
    places: dict[tuple[str, str], set[str]] = {}
    for source, to, at in rows:
        places.setdefault((source, to), set()).update([at] if at else [])
    return [{"from": source, "to": to, **({"at": ", ".join(sorted(at))} if at else {})} for (source, to), at in sorted(places.items())]


def _used_by(provided: list[str], used_by: list[dict], located: bool) -> list[tuple[str, str, str]]:
    sources = sorted(u["path"] for u in used_by if any(p.split(":", 1)[1] in u["mentions"] for p in provided))
    return [(source, p, "") for p in provided for source in sources or ([] if located else [NOT_LOCATED])]


def _sites(gene: dict) -> list[dict]:
    return [{"locus": e["locus"], "statement": e["statement"], "status": "left in the donor, calling the removed generator"}
            for e in gene["registrations"]] if gene.get("kind") == "star-system" else []


def classify_subtraction(before, after, gene: dict, used_by: list[dict]) -> dict:
    """PASS when every new reference is a dependent, a summary or, for a star system, its registration: the donor's plugin
    calling the removed generator (the gene records that call site; slice 8 cuts it). A line that cannot be compared because the
    donor's own list was cut short is `undecided`: listed, never a fault."""
    names, dependents = _Gene(gene), []
    rows: dict[str, list[dict]] = {name: [] for name in ("leaks", "unexplained", "summaries", "registrations", "context", "undecided")}
    users, about = _users(after, names)
    new, cut = _new_lines(before, after)
    dependent_keys: set[Key] = set()
    for key, line in new:
        row = {"finding": key[0], "file": key[1], "reference": line}
        provided = names.provided(line)
        if is_cut_line(line):
            rows["undecided"].append(row)
        elif names.registers(key[0], line):
            rows["registrations"].append(row)
        elif _SUMMARY_LINE.match(line.strip()) and not provided:
            rows["summaries"].append({"finding": key[0], "file": key[1], "line": line})
        elif names.took_file(key[0], line):
            rows["leaks"].append(row)
        elif names.left_backup(key[0], line):
            rows["context"].append(row)
        elif provided or (key, line) in users:
            located = users.get((key, line), [])
            dependents += [*located, *_used_by(provided, used_by, bool(located))]
            dependent_keys.add(key)
        elif (key, line) in about:
            rows["context"].append(row)
        elif any(id_named(line, name) for name in names.others):
            rows["leaks"].append(row)
        else:
            rows["context" if names.only_user_of(key[0], line) else "undecided" if key in cut else "unexplained"].append(row)

    # One finding's lines are judged together: when a line names what the gene provides, the finding's location line
    # ("mission:data/missions/testbed/MissionDefinition.java") and its plain-prose qualifiers ("no mod under the provider roots
    # defines it") are context, not references (slice 9: the testbed mission's finding failed the whole-lobster proof on them).
    # Anything id-like stays unexplained: a broad finding naming one provided id must not absolve its other lines (review).
    def is_context(item: dict) -> bool:
        line = item["reference"].strip()
        located = bool(item["file"]) and line.endswith(item["file"])
        return (item["finding"], item["file"]) in dependent_keys and (located or _PROSE.match(line) is not None)

    rows["context"] += [u for u in rows["unexplained"] if is_context(u)]
    rows["unexplained"] = [u for u in rows["unexplained"] if not is_context(u)]
    verdict = "FAIL" if rows["leaks"] or rows["unexplained"] else "PASS"
    return {"verdict": verdict, "dependents": _dependents(dependents), **rows, "registration_sites": _sites(gene)}


def split_gaps(gaps: list[dict], gene: dict, dependents: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the load gaps that are faults, context rows for the hulls whose phase sprites cannot be checked only because the ship system or
    the base hull they use is the gene's). Those hulls are dependents; a missing sprite, or a hull of another system, stays a fault."""
    systems = [p.split(":", 1)[1] for p in gene["provides"] if p.startswith("shipsystem:")]
    on_its_hull = {d["from"] for d in dependents if d["to"].startswith("hull:")}
    faults, context = [], []
    for gap in gaps:
        reason = str(gap.get("reason", ""))
        ours = any(id_named(reason, system) for system in systems) or (reason.startswith("its base hull ") and gap["file"] in on_its_hull)
        if gap["finding"] == _UNCHECKED_HULL and ours:
            context.append({"finding": gap["finding"], "file": gap["file"], "reference": f"hull:{gap['hull']}: {reason}"})
        else:
            faults.append(gap)
    return faults, context


__all__ = ["classify_subtraction", "registered_classes", "split_gaps"]

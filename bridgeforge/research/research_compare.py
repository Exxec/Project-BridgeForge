"""Concept presence across the case's trees and the Atlas-indexed peers (82.1: what differs and what is supported). STATIC only.

A concept is present in a tree when the Atlas extractor or the archaeology graph found it there for a feature term (union of the two).
Changes are judged between the baseline tree (the dropped-features old tree, else the first original) and the working copy: kept, moved
(present in both, no file in common or a class in another package), definition-gone (the name is still there, the class or row that carried it is not: one name may be
a class and a csv row, 106.3 B10), absent-in-working, added-in-working, and undetermined where the tree that lacks it was not read whole (B8). A change is a
fact about files; why it
happened is only ever stated by a REMOVALS record, which is quoted, not judged. Concepts only peers carry are counted, not listed.
"""
from __future__ import annotations

import fnmatch

from .research_reconcile import Concept
from .research_terms import STATIC, concept_key

MAX_SHARED_LISTED = 15
MAX_FILES_SHOWN = 4


def merge(*sides: dict[str, Concept] | None) -> dict[str, Concept]:
    out: dict[str, Concept] = {}
    for side in sides:
        for key, concept in (side or {}).items():
            target = out.setdefault(key, Concept())
            target.names |= concept.names
            target.roles |= concept.roles
            target.kinds |= concept.kinds
            target.files |= concept.files
            target.terms |= concept.terms
            target.defines |= concept.defines
            target.locations += [loc for loc in concept.locations if loc not in target.locations][:6 - len(target.locations)]
    return out


def baseline_label(trees: dict[str, dict[str, Concept]], labels: dict[str, str]) -> str | None:
    """The tree id changes are judged from: old-tree, else the first original (None when the case has neither)."""
    for wanted in ("old-tree", "original"):
        for tree_id in trees:
            if labels[tree_id] == wanted:
                return tree_id
    return None


def _change(base: Concept | None, work: Concept | None, base_unread: bool, work_unread: bool) -> str:
    if base and work:
        gone, new = base.defines - work.defines, work.defines - base.defines
        if gone and {text.partition(" ")[0] for text in gone} <= {text.partition(" ")[0] for text in new}:
            return "moved"  # the same kind of thing under another full name: a class in another package
        if gone:
            return "undetermined" if work_unread else "definition-gone"
        return "kept" if base.files & work.files else "moved"
    if base:
        return "undetermined" if work_unread else "absent-in-working"
    if work:
        return "undetermined" if base_unread else "added-in-working"
    return "peers-only"


def _same_class(name: str, target: str) -> bool:
    """The class itself, or an inner class of it: that one follows its outer class's record."""
    return name == target or name.startswith(f"{target}$")


def _explains(record: dict, concept: Concept, key: str) -> bool:
    """Whether a removal record is about this concept: its item is the whole id, class name or file, or its pattern covers it. The reason's
    wording does not count: hull mod `ion` was "explained" by "mission dropped upstream" of an unrelated class (106.3 B11)."""
    item, pattern = record.get("item"), record.get("pattern")
    if record["category"] == "files":
        return bool(concept.files) and all(file == item or (pattern and fnmatch.fnmatchcase(file, pattern)) for file in concept.files)
    names = {name.lstrip("#") for name in concept.names} | {text.partition(" ")[2] for text in concept.defines}
    if record["category"] == "classes":
        names = {name.partition("#")[0] for name in names if "." in name or "code-class" in concept.roles}
        if item:
            return any(_same_class(name, item) for name in names) or ("." not in "".join(names) and "code-class" in concept.roles and concept_key(item) == key.split("$")[0])
    elif item:
        return any(name.lower() == item.lower() for name in names) or concept_key(item) == key
    return any(fnmatch.fnmatchcase(name, pattern) for name in names)


def _record_text(record: dict) -> str:
    return f"{record['category']} {record['target']}: {record['reason']} [{record['source']}, {record['date']}]"


def replacement_links(work: dict[str, Concept], records: list[dict]) -> list[dict]:
    """For each artifact a REMOVALS reason names (and that exists in working/): the feature concepts found in it, so a record that says
    'Re-created as jars/X.jar' is tied to what X actually contains. A fact about files; whether X behaves the same stays unknown."""
    by_artifact: dict[str, dict] = {}
    for record in records:
        for check in record["artifact_checks"]:
            if check["exists_in_working"]:
                entry = by_artifact.setdefault(check["artifact"], {"artifact": check["artifact"], "records": [], "concepts": []})
                entry["records"].append(f"{record['category']} {record['target']}")
    for entry in by_artifact.values():
        entry["concepts"] = sorted(key for key, concept in work.items() if entry["artifact"] in concept.files)
        entry["label"] = STATIC
    return [by_artifact[a] for a in sorted(by_artifact)]


def _row(key: str, trees: dict[str, dict[str, Concept]], base_id: str | None, work_id: str | None, records: list[dict], unread: frozenset[str]) -> dict:
    concept = merge(*({key: t[key]} for t in trees.values() if key in t))[key]
    base, work = trees.get(base_id or "", {}).get(key), trees.get(work_id or "", {}).get(key)
    change = _change(base, work, base_id in unread, work_id in unread) if base_id and work_id else "no-baseline"
    explaining = [r for r in records if _explains(r, base or concept, key)]
    before, now = (set() if side is None else side.defines for side in (base, work))
    return {"concept": key, "names": sorted(concept.names)[:6], "terms": sorted(concept.terms), "change": change,
            "definitions_gone": sorted(before - now) if base and work else [], "definitions_new": sorted(now - before) if base and work else [],
            "present": {t: key in c for t, c in trees.items()},
            "files": {t: sorted(c[key].files)[:MAX_FILES_SHOWN] for t, c in trees.items() if key in c},
            "removal_records": [_record_text(r) for r in explaining], "removal_targets": [r["target"] for r in explaining], "label": STATIC}


def compare(trees: dict[str, dict[str, Concept]], labels: dict[str, str], peers: list[dict], records: list[dict], all_records: list[dict] | None = None,
            unread: frozenset[str] = frozenset()) -> dict:
    """The concept matrix. `trees` maps tree id -> concepts, `labels` tree id -> working/original/old-tree, `peers` Atlas database mods, `records` the
    removals naming a term, `all_records` every removal (one may explain a concept without naming a term), `unread` the trees not read whole."""
    base_id = baseline_label(trees, labels)
    work_id = next((t for t in trees if labels[t] == "working"), None)
    peer_keys = {f"atlas:{p['mod']} {p['version']}": set(p["concept_keys"]) for p in peers}
    keys = sorted(set().union(*trees.values()))
    rows = [{**_row(key, trees, base_id, work_id, records if all_records is None else all_records, unread),
             "peers": sorted(subject for subject, found in peer_keys.items() if key in found)} for key in keys]
    peers_only = sorted(set().union(*peer_keys.values()) - set(keys)) if peer_keys else []
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["change"]] = counts.get(row["change"], 0) + 1
    overlap = []
    work = trees.get(work_id, {}) if work_id else {}
    for peer in peers:
        theirs = peer_keys[f"atlas:{peer['mod']} {peer['version']}"]
        overlap.append({"mod": peer["mod"], "version": peer["version"], "shared": len(set(work) & theirs), "case_only": len(set(work) - theirs),
                        "peer_only": len(theirs - set(work)), "shared_examples": sorted(set(work) & theirs)[:MAX_SHARED_LISTED], "label": STATIC})
    return {"baseline": base_id, "working": work_id, "subjects": list(trees), "rows": rows, "change_counts": dict(sorted(counts.items())),
            "peers_only_concepts": len(peers_only), "peer_overlap": overlap, "replacement_links": replacement_links(work, records), "label": STATIC}

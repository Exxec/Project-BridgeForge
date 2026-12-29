"""Concept presence across the case's trees and the Atlas-indexed peers (82.1: what differs and what is supported). STATIC only.

A concept is present in a tree when the Atlas extractor or the archaeology graph found it there for a feature term (union of the two).
Changes are judged between the baseline tree (the dropped-features old tree, else the first original) and the working copy: kept, moved
(present in both, no file in common, or each lost definition matched by a new one of its kind: a class in another package), definition-gone (the name is still
there, a class or row that carried it is not: one name may be a class and a csv row, 106.3 B10), absent-in-working, text-only (nothing defines or references it, the
text still holds the name), added-in-working, and undetermined where the tree that lacks it was not read whole (B8). Where the baseline lacks a whole content
folder that another original of the mod has, that folder of the other original is part of the past (`gaps`). A change is a fact about files; why it
happened is only ever stated by a REMOVALS record, which is quoted, not judged. One record explains the loss it names, not another of the same short name.
Concepts only peers carry are counted, not listed.
"""
from __future__ import annotations

import fnmatch
from collections import Counter
from typing import Callable

from .research_reconcile import Concept, container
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
            for text, files in concept.defines.items():
                target.defines[text] = target.defines.get(text, set()) | files
            target.locations += [loc for loc in concept.locations if loc not in target.locations][:6 - len(target.locations)]
    return out


def baseline_label(trees: dict[str, dict[str, Concept]], labels: dict[str, str]) -> str | None:
    """The tree id changes are judged from: old-tree, else the first original (None when the case has neither)."""
    for wanted in ("old-tree", "original"):
        for tree_id in trees:
            if labels[tree_id] == wanted:
                return tree_id
    return None


def _folder(file: str) -> str:
    """The content folder of a file as `research_case.baseline_gaps` names them: `data/hulls`, `jars`; "" for a file beside them."""
    parts = file.lower().split("/")
    depth = 2 if parts[0] == "data" else 1
    return "/".join(parts[:depth]) if len(parts) > depth else ""


def _within(concept: Concept, folders: frozenset[str]) -> Concept | None:
    """What the concept is in these folders alone; None when it is not in them."""
    files = {file for file in concept.files if _folder(file) in folders}
    if not files:
        return None
    defines = {text: where & files for text, where in concept.defines.items() if where & files}
    return Concept(set(concept.names), set(concept.roles), set(concept.kinds), files, [loc for loc in concept.locations if container(loc) in files], set(concept.terms), defines)


def _past(trees: dict[str, dict[str, Concept]], base_id: str, gaps: dict[str, frozenset[str]]) -> tuple[dict[str, Concept], dict[str, list[str]]]:
    """(what the baseline holds, with the folders it lacks taken from the other originals, {concept: the other originals it was found in})."""
    lent = {tree_id: {key: part for key, concept in trees[tree_id].items() if (part := _within(concept, folders))} for tree_id, folders in gaps.items()}
    return merge(trees[base_id], *lent.values()), {key: [t for t in lent if key in lent[t]] for part in lent.values() for key in part}


def _change(base: Concept | None, work: Concept | None, base_unread: bool, work_unread: bool) -> str:
    if base and work:
        gone, new = (Counter(text.partition(" ")[0] for text in texts) for texts in (base.defines.keys() - work.defines.keys(), work.defines.keys() - base.defines.keys()))
        if gone and gone <= new:
            return "moved"  # as many new definitions of each kind as were lost: a class in another package. Two classes that became one lost one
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


def _covers_files(record: dict, files: set[str]) -> bool:
    return bool(files) and all(file == record.get("item") or fnmatch.fnmatchcase(file, record.get("pattern") or "") for file in files)


def _explains_definition(record: dict, text: str, files: set[str]) -> bool:
    """Whether a removal record names this lost definition (`class data.a.Helper`) itself. A record of a class says nothing of the csv row of the same
    name, nor of `data.b.Helper`."""
    kind, _, name = text.partition(" ")
    if record["category"] == "files":
        return _covers_files(record, files)
    if (record["category"], kind) not in (("classes", "class"), ("rules.csv", "rule")):
        return False
    item = record.get("item")
    return _same_class(name, item) if item else fnmatch.fnmatchcase(name, record["pattern"])


def _explains(record: dict, concept: Concept, key: str) -> bool:
    """Whether a removal record is about this concept: its item is the whole id, class name or file, or its pattern covers it. The reason's
    wording does not count: hull mod `ion` was "explained" by "mission dropped upstream" of an unrelated class (106.3 B11)."""
    item, pattern = record.get("item"), record.get("pattern")
    if record["category"] == "files":
        return _covers_files(record, concept.files)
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


def _explaining(base: Concept | None, concept: Concept, key: str, gone: list[str], records: list[dict]) -> tuple[list[dict], list[str]]:
    """(the records about this concept, the lost definitions no record names). Where definitions were lost, a record of a class or a file counts only
    for the definitions it names; one of an event, a setting or a trigger still counts for the id."""
    if base is None or not gone:
        return [r for r in records if _explains(r, base or concept, key)], []
    named = {text: [r for r in records if _explains_definition(r, text, base.defines[text])] for text in gone}
    found = [r for r in records if any(r in some for some in named.values()) or (r["category"] not in ("classes", "files") and _explains(r, base, key))]
    return found, [text for text in gone if not named[text]]


def _row(key: str, trees: dict[str, dict[str, Concept]], past: dict[str, Concept] | None, work: Concept | None, records: list[dict], base_unread: bool, work_unread: bool) -> dict:
    concept = merge(*({key: t[key]} for t in trees.values() if key in t))[key]
    base = past.get(key) if past is not None else None
    change = _change(base, work, base_unread, work_unread) if past is not None else "no-baseline"
    before, now = (set() if side is None else side.defines.keys() for side in (base, work))
    gone = sorted(before - now) if past is not None else []
    explaining, unrecorded = _explaining(base, concept, key, gone, records)
    return {"concept": key, "names": sorted(concept.names)[:6], "terms": sorted(concept.terms), "change": change,
            "definitions_gone": gone, "definitions_new": sorted(now - before) if base and work else [], "unrecorded": unrecorded,
            "present": {t: key in c for t, c in trees.items()},
            "files": {t: sorted(c[key].files)[:MAX_FILES_SHOWN] for t, c in trees.items() if key in c},
            "removal_records": [_record_text(r) for r in explaining], "removal_targets": [r["target"] for r in explaining], "label": STATIC}


def _with_text_only(rows: list[dict], find_names: Callable[[list[str]], dict[str, list[str]]] | None) -> list[dict]:
    """An absent concept whose name still stands in the working copy is not called absent: the two indexes read less than the text search (an `.ini`, a
    source beside a jar, a row an open quote swallowed)."""
    absent = [row["concept"] for row in rows if row["change"] == "absent-in-working"]
    still = find_names(absent) if find_names and absent else {}
    return [{**row, "change": "text-only", "text_in": still[row["concept"]]} if row["concept"] in still and row["change"] == "absent-in-working" else row for row in rows]


def compare(trees: dict[str, dict[str, Concept]], labels: dict[str, str], peers: list[dict], records: list[dict], all_records: list[dict] | None = None,
            unread: frozenset[str] = frozenset(), gaps: dict[str, frozenset[str]] | None = None, find_names: Callable[[list[str]], dict[str, list[str]]] | None = None) -> dict:
    """The concept matrix. `trees` maps tree id -> concepts, `labels` tree id -> working/original/old-tree, `peers` Atlas database mods, `records` the
    removals naming a term, `all_records` every removal (one may explain a concept without naming a term), `unread` the trees not read whole,
    `gaps` the content folders the baseline lacks and another original has, `find_names` looks names up in the working copy's text."""
    base_id = baseline_label(trees, labels)
    work_id = next((t for t in trees if labels[t] == "working"), None)
    peer_keys = {f"atlas:{p['mod']} {p['version']}": set(p["concept_keys"]) for p in peers}
    keys = sorted(set().union(*trees.values()))
    work = trees.get(work_id, {}) if work_id else {}
    gaps = gaps or {}
    past, lent = _past(trees, base_id, gaps) if base_id and work_id else (None, {})
    rows = [{**_row(key, trees, past, work.get(key), records if all_records is None else all_records, bool(unread & {base_id, *gaps}), work_id in unread), "judged_from": lent.get(key, []),
             "peers": sorted(subject for subject, found in peer_keys.items() if key in found)} for key in keys]
    rows = _with_text_only(rows, find_names)
    peers_only = sorted(set().union(*peer_keys.values()) - set(keys)) if peer_keys else []
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["change"]] = counts.get(row["change"], 0) + 1
    overlap = []
    for peer in peers:
        theirs = peer_keys[f"atlas:{peer['mod']} {peer['version']}"]
        overlap.append({"mod": peer["mod"], "version": peer["version"], "shared": len(set(work) & theirs), "case_only": len(set(work) - theirs),
                        "peer_only": len(theirs - set(work)), "shared_examples": sorted(set(work) & theirs)[:MAX_SHARED_LISTED], "label": STATIC})
    return {"baseline": base_id, "baseline_gaps": {t: sorted(folders) for t, folders in sorted(gaps.items())}, "working": work_id, "subjects": list(trees), "rows": rows, "change_counts": dict(sorted(counts.items())),
            "peers_only_concepts": len(peers_only), "peer_overlap": overlap, "replacement_links": replacement_links(work, records), "label": STATIC}

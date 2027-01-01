"""`bridgeforge save-removal-plan`: what removing a missing mod's objects from a save would take (Salvor groundwork,
2026-10-02). Read-only.

XStream writes every object once with an id (`z="N"`) and refers back to it elsewhere with `ref="N"`. Removing an
object that still has references from outside itself leaves them dangling, and the save then fails in a new way.
This finds, for each serialized object of a class `save-doctor` reports as CLASS_UNRESOLVED (a missing mod's), the
ids inside it and every reference to them from outside, and classifies it:

- DROPPABLE: nothing outside points in; removing the element (from a copy) leaves no dangling reference.
- BLOCKED: referenced from elsewhere; each outside reference is listed, so a person or a later Salvor fix can decide
  whether that reference can go too. An object a BLOCKED one refers to is BLOCKED as well (`blocked_through`): the blocked one stays
  in the save, and its reference would dangle.

A DROPPABLE object other droppable ones refer to can go only together with them (`together_with` gives their lines). Classes
`save-doctor` reports as CLASS_MISSING are not planned (`not_planned`): an installed mod has their package or registers their name, so
they may be its own; `not_planned_owners` names every mod they can belong to.

The parent element is recorded: an entry in a list or map can usually be removed outright, while a field of a game
object needs that field handled too. Nothing is written.
"""
from __future__ import annotations

import re
from pathlib import Path

from .save_aliases import CLASS_ATTRIBUTES
from .save_doctor import diagnose
from .save_reader import SaveTruncatedError, _decode_element_name, campaign_xml_path, open_campaign_text

SCHEMA_VERSION = 1
_TAG = re.compile(r"<(/?)([A-Za-z_][\w.\-]*)((?:\s+[\w:.\-]+=\"[^\"]*\")*)\s*(/?)>")
_ATTR = re.compile(r'([\w:.\-]+)="([^"]*)"')


class _Flagged:
    """The flagged objects of a save (`trees`) and every reference in it, fed tag by tag."""

    def __init__(self, classes: set[str]) -> None:
        self.classes = classes
        self.trees: list[dict] = []
        self.refs: list[tuple[str, int | None, str]] = []  # (ref id, index of the tree it sits in or None, path)
        self._stack: list[tuple[str, int | None]] = []  # (tag, index of the tree this element belongs to)

    def _named(self, tag: str, attrs: dict[str, str]) -> str | None:
        """The missing class the element names. An element name is encoded (`ECE__Yard` is ECE_Yard, `A_-B` is A$B), an
        attribute value is not (104.25)."""
        names = (*(attrs.get(name, "") for name in CLASS_ATTRIBUTES), _decode_element_name(tag))
        return next((name for name in names if name.removesuffix("-array") in self.classes), None)

    def _path(self, tag: str, depth: int) -> str:
        return "/" + "/".join([*(name for name, _ in self._stack[-depth:]), tag])

    def close(self, tag: str, line_no: int) -> None:
        if not self._stack or self._stack[-1][0] != tag:
            return
        _tag, inside = self._stack.pop()
        # The flagged object's own closing tag: its last line (XStream writes one tag per line).
        if inside is not None and (not self._stack or self._stack[-1][1] != inside):
            self.trees[inside]["end_line"] = line_no

    def open(self, tag: str, attrs: dict[str, str], line_no: int, self_closing: bool) -> None:
        inside = self._stack[-1][1] if self._stack else None
        named = self._named(tag, attrs) if inside is None else None
        if named is not None:
            inside = len(self.trees)
            self.trees.append({"class": named, "line": line_no, "end_line": line_no if self_closing else None,
                               "parent": self._stack[-1][0] if self._stack else None, "path": self._path(tag, 6), "ids": set()})
        if inside is not None and "z" in attrs:
            self.trees[inside]["ids"].add(attrs["z"])
        if "ref" in attrs:
            self.refs.append((attrs["ref"], inside, self._path(tag, 4)))
        if not self_closing:
            self._stack.append((tag, inside))


def _read_flagged(campaign_xml: Path, classes: set[str]) -> _Flagged:
    flagged = _Flagged(classes)
    if not classes:
        return flagged
    with open_campaign_text(campaign_xml) as handle:
        for line_no, line in enumerate(handle, 1):
            for match in _TAG.finditer(line):
                closing, tag, attr_text, self_closing = match.groups()
                if closing:
                    flagged.close(tag, line_no)
                else:
                    flagged.open(tag, dict(_ATTR.findall(attr_text)), line_no, bool(self_closing))
    return flagged


def _rows(flagged: _Flagged) -> list[dict]:
    """One row per flagged object, with its state."""
    owner = {z: index for index, tree in enumerate(flagged.trees) for z in tree["ids"]}
    external: dict[int, list[str]] = {}
    between: dict[int, set[int]] = {}  # flagged object -> the other flagged objects it refers to
    for ref, inside, path in flagged.refs:
        target = owner.get(ref)
        # Blocked only by references from outside every flagged object: removed together, a reference from another
        # flagged object goes too (Ward Franks: a DNEEP industry refers to its own LampRemover script).
        if target is not None and inside is None:
            external.setdefault(target, []).append(path)
        elif target is not None and inside is not None and target != inside:
            between.setdefault(inside, set()).add(target)
    through: dict[int, int | None] = dict.fromkeys(external)
    queue = sorted(external)
    while queue:
        source = queue.pop()
        for target in sorted(between.get(source, set()) - set(through)):
            through[target] = source
            queue.append(target)
    rows = []
    for index, tree in enumerate(flagged.trees):
        outside, via = external.get(index, []), through.get(index)
        row = {"class": tree["class"], "line": tree["line"], "end_line": tree["end_line"], "parent": tree["parent"], "path": tree["path"],
               "ids": len(tree["ids"]), "state": "BLOCKED" if index in through else "DROPPABLE",
               "external_refs": len(outside), "ref_examples": sorted(set(outside))[:3]}
        if via is not None:
            row["blocked_through"] = {"class": flagged.trees[via]["class"], "line": flagged.trees[via]["line"]}
        together = sorted(flagged.trees[source]["line"] for source, targets in between.items() if index in targets)
        if together and index not in through:
            row["together_with"] = together
        rows.append(row)
    return rows


def plan_removal(save: Path, mods_dir: Path, vanilla_core: Path | None = None, *, max_listed: int = 20) -> dict:
    doctor = diagnose(save, mods_dir, vanilla_core)
    if doctor["verdict"] == "TRUNCATED":
        raise SaveTruncatedError(f"{doctor['save']} is cut off: what stands past its end cannot be planned")
    unresolved = [problem for problem in doctor["problems"] if problem["class"] == "CLASS_UNRESOLVED"]
    # The exact class names, not their packages: data.scripts is shared by many installed mods (Ward Franks).
    rows = _rows(_read_flagged(campaign_xml_path(save), {name for problem in unresolved for name in problem["classes"]}))
    droppable = sum(1 for r in rows if r["state"] == "DROPPABLE")
    kept = [problem for problem in doctor["problems"] if problem["class"] == "CLASS_MISSING"]
    return {"schema_version": SCHEMA_VERSION, "mode": "READ_ONLY_SAVE_REMOVAL_PLAN", "save": doctor["save"],
            "packages": sorted({problem["package"] for problem in unresolved}), "objects": len(rows), "droppable": droppable,
            "blocked": len(rows) - droppable, "rows": rows[:max_listed], "rows_not_listed": max(0, len(rows) - max_listed), "skipped": doctor["skipped"],
            "not_planned": sorted({name for problem in kept for name in problem["classes"]}),
            "not_planned_owners": sorted({owner for problem in kept for owner in problem["owners"]}),
            "note": "Read-only. A plan for a copy; nothing in the save was changed."}

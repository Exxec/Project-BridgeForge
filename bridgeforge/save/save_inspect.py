from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .save_aliases import holds_scripts
from .save_compat import ModClassIndex, _mod_id, _package_of, _resolve_save_path
from .save_reader import (
    Element,
    campaign_size,
    campaign_xml_path,
    coerce_scalar,
    iter_elements,
    parse_build_tag,
    parse_descriptor,
)

"""Read-only save inspection (roadmap P3b-A/F/G/H): tracked state, diffs, script-duplication
audit, growth trend across a save chain, and provenance. Everything here streams `campaign.xml`
line-by-line (see `save_reader.iter_elements`); nothing loads the ~10 MB file whole.
"""

_KNOWN_LIST_TAG = re.compile(r"known", re.IGNORECASE)


class _Pass:
    """One streaming pass collecting everything `inspect_save`/`audit_scripts` need, fed element by element: a single shared pass
    keeps this within one read of the file even when several checks are requested together."""

    def __init__(self, track_classes: set[str], track_ids: set[str], mod_index: ModClassIndex | None) -> None:
        self.track_classes, self.track_ids, self.mod_index = track_classes, track_ids, mod_index
        self.tracked_objects: list[dict] = []
        self.tracked_id_hits: list[dict] = []
        self.known_lists: list[dict] = []
        self.namespace_counts: dict[str, int] = {}
        self.script_instances: list[dict] = []
        # Records whose element is still open, with the depth (len(path)) at which each started.
        self._open_tracked: list[tuple[int, dict]] = []
        self._open_known: list[tuple[int, dict]] = []
        # Last <id> leaf seen directly under the element at each depth, so a known list can name its owning faction. Every
        # faction's list has the same path; without this, save baselines had duplicate subjects and behavior-diff refused
        # them (Flu-X, 2026-09-13).
        self._ids: dict[int, str] = {}
        # The elements around the current one, each with its number in the file and its z: two holders can have the same path.
        self._around: list[tuple[int, str | None]] = []
        self._number = 0

    def feed(self, element: Element) -> None:
        depth = len(element.path)
        self._number += 1
        del self._around[depth - 1:]
        for stale in [key for key in self._ids if key >= depth]:
            del self._ids[stale]
        if element.tag == "id" and element.text is not None:
            self._ids[depth - 1] = element.text
        for records in (self._open_tracked, self._open_known):
            while records and depth <= records[-1][0]:
                records.pop()
        self._feed_open(element, depth)
        self._open_new(element, depth)
        if self.track_ids:
            for value in (element.text, *element.attrs.values()):
                if value in self.track_ids:
                    self.tracked_id_hits.append({"id": value, "field": element.tag, "path": "/" + "/".join(element.path)})
        if self.mod_index is not None:
            self._count_class(element, self.mod_index)
        self._around.append((self._number, element.attrs.get("z")))

    def _feed_open(self, element: Element, depth: int) -> None:
        """Adds a direct child to the tracked objects and known lists it stands in."""
        for start, record in self._open_tracked:
            if depth != start + 1:
                continue
            if element.attrs.get("ref"):
                record["fields"][f"{element.tag}@ref"] = element.attrs["ref"]
            elif element.attrs.get("cl"):
                record["fields"].setdefault(f"{element.tag}@cl", element.attrs["cl"])
            elif element.text is not None:
                record["fields"][element.tag] = coerce_scalar(element.text)
        for start, record in self._open_known:
            record["size"] += depth == start + 1

    def _open_new(self, element: Element, depth: int) -> None:
        """Starts a record for a tracked object or a known list; an element with only a `ref` is neither, but points at one. An
        object without fields and an empty list are written `<T z="2"></T>`: text "", not None."""
        if element.text or "ref" in element.attrs:
            return
        path = "/" + "/".join(element.path)
        named = next((name for name in (element.tag, element.attrs.get("cl")) if name in self.track_classes), None)
        if named is not None:
            self.tracked_objects.append({"class": named, "z": element.attrs.get("z"), "path": path, "fields": {}})
            self._open_tracked.append((depth, self.tracked_objects[-1]))
        if _KNOWN_LIST_TAG.search(element.tag):  # heuristic: tag name containing "known"
            self.known_lists.append({"tag": element.tag, "path": path, "size": 0, "owner": self._ids.get(depth - 1)})
            self._open_known.append((depth, self.known_lists[-1]))

    def _count_class(self, element: Element, index: ModClassIndex) -> None:
        """Per-mod object counts by class namespace, and script/listener instances. Every element is a candidate (a class
        reference can be a leaf-looking `<Tag></Tag>` pair too), counted once: by its `cl` class, else by its own name."""
        classes = index.resolve(element.attrs.get("cl", "")) or index.resolve(element.tag)
        if not classes:
            return
        for class_name in classes:
            package = _package_of(class_name)
            self.namespace_counts[package] = self.namespace_counts.get(package, 0) + 1
        if holds_scripts(element.path):
            holder_path = element.path[:-2]
            self.script_instances.append({"class": min(classes), "holder": "/" + "/".join(holder_path) if holder_path else "(sector)",
                                          "container": element.path[-2], "list": self._around[-1][0],
                                          "holder_z": self._around[-2][1] if len(self._around) > 1 else None})


def _read(campaign_xml: Path, *, track_classes: set[str], track_ids: set[str], mod_index: ModClassIndex | None) -> _Pass:
    collected = _Pass(track_classes, track_ids, mod_index)
    for element in iter_elements(campaign_xml):
        collected.feed(element)
    return collected


def inspect_save(
    save: Path | str,
    *,
    track_classes: list[str] | None = None,
    track_ids: list[str] | None = None,
    mod_dir: Path | str | None = None,
    vanilla_core: Path | str | None = None,
) -> dict[str, Any]:
    """Stream `campaign.xml` and report tracked objects/ids, known-list sizes, and per-mod counts.

    - `track_classes`: class aliases to fully capture, as an element's name or its `cl` (e.g. `ExipiratedAvestaMovement`
      -> its `waypoint`/`progress`/`loitering`/... immediate scalar fields, one record per instance).
    - `track_ids`: entity id strings to locate; a hit reports the field it was found in and its
      containment path. This is a streaming, path-based "location" (the save's ancestor-element
      chain), not a resolved sector coordinate -- reported explicitly as `path`, never invented.
    - `mod_dir`/`vanilla_core`: when given, resolves class references the same way `save_compat`
      does (reusing `ModClassIndex`) and reports per-mod object counts grouped by class package
      ("namespace").
    - Faction known-list sizes: heuristic -- any container element whose tag contains "known"
      (`knownFactions`, `knownShips`, ...) reports its immediate-child count. This is intentionally
      broad rather than a curated list of exact vanilla field names, and is labelled as such.
    """
    campaign_xml = campaign_xml_path(save)
    track_classes_set = set(track_classes or [])
    track_ids_set = set(track_ids or [])
    mod_index = ModClassIndex(Path(mod_dir).expanduser().resolve()) if mod_dir is not None else None

    seen = _read(
        campaign_xml, track_classes=track_classes_set, track_ids=track_ids_set, mod_index=mod_index
    )

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_INSPECT",
        "save": str(campaign_xml),
        "tracked_classes": track_classes or [],
        "tracked_objects": seen.tracked_objects,
        "tracked_ids": track_ids or [],
        "tracked_id_hits": seen.tracked_id_hits,
        "known_lists": [
            {**entry, "limitation": "heuristic: any container tag containing 'known'"} for entry in seen.known_lists
        ],
        "mod_object_counts": (
            {
                "mod_dir": str(Path(mod_dir).expanduser().resolve()),
                "by_namespace": dict(sorted(seen.namespace_counts.items())),
                "total": sum(seen.namespace_counts.values()),
            }
            if mod_dir is not None
            else None
        ),
    }


def _paired(left: list[dict], right: list[dict], keys: tuple[str, ...]):
    """Yield (key, index, the only one with this key, left or None, right or None): records matched by key, in file order."""
    grouped: dict[tuple, tuple[list[dict], list[dict]]] = {}
    for side, records in enumerate((left, right)):
        for record in records:
            grouped.setdefault(tuple(record[key] for key in keys), ([], []))[side].append(record)
    for key in sorted(grouped, key=repr):
        a, b = grouped[key]
        for index in range(max(len(a), len(b))):
            yield key, index, max(len(a), len(b)) == 1, a[index] if index < len(a) else None, b[index] if index < len(b) else None


def _differences(left: dict, right: dict) -> dict[str, dict]:
    return {field: {"a": left.get(field), "b": right.get(field)} for field in sorted(set(left) | set(right)) if left.get(field) != right.get(field)}


def diff_saves(
    a: Path | str,
    b: Path | str,
    *,
    track_classes: list[str] | None = None,
    track_ids: list[str] | None = None,
    mod_dir: Path | str | None = None,
    vanilla_core: Path | str | None = None,
) -> dict[str, Any]:
    """Compare `inspect_save(a, ...)` against `inspect_save(b, ...)`.

    Tracked objects are matched by `(class, path)`, **not** `(class, z)`: XStream's `z=` id is
    only a per-file sequence number, not a stable object identity -- confirmed on a real save and
    its own `.bak` predecessor (`In operation/_rig/saves/save_FourthAnderson_*`),
    where the same `ExipiratedAvestaMovement` singleton was `z="889"` in the `.bak` and `z="891"`
    in the current save, while its containment path was byte-identical between the two. Path is
    stable for a singleton-per-campaign tracked class (the common case for a mod's own manager
    script); several instances with one path are matched in the order of the file (`index` says which),
    and what one side has more of falls into added/removed: an instance inserted in the middle shows as
    changes of those after it. Known lists are matched the same way and compared by size. Field-level differences are reported per matched object. Mod object counts are
    diffed per namespace.
    """
    left = inspect_save(a, track_classes=track_classes, track_ids=track_ids, mod_dir=mod_dir, vanilla_core=vanilla_core)
    right = inspect_save(b, track_classes=track_classes, track_ids=track_ids, mod_dir=mod_dir, vanilla_core=vanilla_core)

    changed: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    for key, index, lone, a_obj, b_obj in _paired(left["tracked_objects"], right["tracked_objects"], ("class", "path")):
        if a_obj is None or b_obj is None:
            (removed if b_obj is None else added).append(a_obj or b_obj)
            continue
        fields = _differences(a_obj["fields"], b_obj["fields"])
        if fields:
            changed.append({"class": key[0], "path": key[1], "fields": fields, **({} if lone else {"index": index})})
    known = [{"path": key[0], "owner": key[1], "a": a_list and a_list["size"], "b": b_list and b_list["size"], **({} if lone else {"index": index})}
             for key, index, lone, a_list, b_list in _paired(left["known_lists"], right["known_lists"], ("path", "owner"))
             if (a_list and a_list["size"]) != (b_list and b_list["size"])]

    namespace_diff = {}
    if left["mod_object_counts"] and right["mod_object_counts"]:
        left_ns = left["mod_object_counts"]["by_namespace"]
        right_ns = right["mod_object_counts"]["by_namespace"]
        for namespace in sorted(set(left_ns) | set(right_ns)):
            la, rb = left_ns.get(namespace, 0), right_ns.get(namespace, 0)
            if la != rb:
                namespace_diff[namespace] = {"a": la, "b": rb, "delta": rb - la}

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_DIFF",
        "a": left["save"],
        "b": right["save"],
        "changed_objects": changed,
        "added_objects": added,
        "removed_objects": removed,
        "known_list_changes": known,
        "tracked_id_hits_a": left["tracked_id_hits"],
        "tracked_id_hits_b": right["tracked_id_hits"],
        "mod_object_namespace_diff": namespace_diff,
    }


def audit_scripts(save: Path | str, mod_dir: Path | str, *, vanilla_core: Path | str | None = None) -> dict[str, Any]:
    """Count mod-owned script and listener instances per holder, and flag duplicates.

    Scripts stand in the lists `save_aliases.holds_scripts` knows: `scripts` and the listener lists of the sector, `scr` of a
    location, `sc` of an entity. A "holder" is the object two levels above a script instance (its parent is the list itself);
    reported as that object's tag path, or `"(sector)"` when the list sits at the campaign root, with its `z` as `holder_z`:
    two objects with the same path are two holders. Ownership is attributed the same way `save_compat` attributes any class
    reference; vanilla and other mods' scripts are never counted. A duplicate is >1 instance of the same class in one list -- the
    classic "onGameLoad re-adds a script every load" bug class (VT-7 in the revival plan). UNKNOWN when no class could
    be read although there should be some.
    """
    campaign_xml = _resolve_save_path(Path(save))
    mod_dir = Path(mod_dir).expanduser().resolve()
    mod_index = ModClassIndex(mod_dir)
    instances = _read(campaign_xml, track_classes=set(), track_ids=set(), mod_index=mod_index).script_instances

    counts: dict[tuple[str, str, str, str, int], int] = {}
    for instance in instances:
        key = (instance["holder"], instance["class"], instance["container"], instance["holder_z"] or "", instance["list"])
        counts[key] = counts.get(key, 0) + 1
    per_holder: dict[str, list[dict[str, Any]]] = {}
    duplicates: list[dict[str, Any]] = []
    for (holder, class_name, container, holder_z, _list), count in sorted(counts.items()):
        row = {"class": class_name, "count": count, "container": container, "holder_z": holder_z or None}
        per_holder.setdefault(holder, []).append(row)
        if count > 1:
            duplicates.append({"holder": holder, **row})
    # A mod of data only has no script to find; a folder that is no mod, or lacks a listed jar, was not looked into.
    blind = mod_index.is_empty and (mod_index.notes or _mod_id(mod_dir) is None)
    reasons = [f"no class was found in {mod_dir}, so none of its scripts could be recognised"] if blind else []
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_SCRIPT_AUDIT",
        "save": str(campaign_xml),
        "mod_dir": str(mod_dir),
        "total_instances": len(instances),
        "by_holder": [{"holder": holder, "scripts": scripts} for holder, scripts in sorted(per_holder.items())],
        "duplicates": duplicates,
        "reasons": reasons,
        "notes": list(mod_index.notes),
        "status": "DUPLICATES_FOUND" if duplicates else "UNKNOWN" if reasons else "CLEAN",
    }


def growth_trend(saves: list[Path | str], *, mod_dir: Path | str | None = None, growth_rate_warning: float = 2.0) -> dict[str, Any]:
    """Per-mod object counts and file sizes across an ordered chain of saves, with a growth warning.

    `saves` should be given oldest-first (e.g. day 1, day 30, day 90). `growth_rate_warning` is a
    multiplier on `total object count / file size` growth between consecutive saves; exceeding it
    on either axis is reported (never silently), catching leaks like an ever-growing list that
    never gets cleaned up.
    """
    points: list[dict[str, Any]] = []
    for save in saves:
        campaign_xml = campaign_xml_path(save)
        size = campaign_size(campaign_xml)
        by_namespace: dict[str, int] = {}
        total = 0
        if mod_dir is not None:
            report = inspect_save(save, mod_dir=mod_dir)
            by_namespace = report["mod_object_counts"]["by_namespace"]
            total = report["mod_object_counts"]["total"]
        points.append(
            {
                "save": str(campaign_xml),
                "file_size_bytes": size,
                "mod_object_count": total,
                "by_namespace": by_namespace,
            }
        )

    warnings: list[dict[str, Any]] = []
    reasons = ["fewer than two saves were given, so nothing was compared"] if len(points) < 2 else []
    for prev, curr in zip(points, points[1:]):
        for axis, prev_v, curr_v in (
            ("file_size_bytes", prev["file_size_bytes"], curr["file_size_bytes"]),
            ("mod_object_count", prev["mod_object_count"], curr["mod_object_count"]),
        ):
            if prev_v <= 0:
                if curr_v > 0:
                    reasons.append(f"{axis} went from 0 to {curr_v} ({curr['save']}): no rate can be given")
                continue
            ratio = curr_v / prev_v
            if ratio >= growth_rate_warning:
                warnings.append(
                    {
                        "from": prev["save"],
                        "to": curr["save"],
                        "axis": axis,
                        "from_value": prev_v,
                        "to_value": curr_v,
                        "ratio": ratio,
                    }
                )

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_GROWTH_TREND",
        "mod_dir": str(Path(mod_dir).expanduser().resolve()) if mod_dir is not None else None,
        "growth_rate_warning_threshold": growth_rate_warning,
        "points": points,
        "warnings": warnings,
        "reasons": reasons,
        "status": "GROWTH_WARNING" if warnings else "UNKNOWN" if reasons else "OK",
    }


def _mod_version_lookup(mod_dirs: list[Path | str]) -> dict[str, dict[str, Any]]:
    from ..build_tag import BuildTagError, _find_mod_info
    from bridgeforge.corpus.corpus_releases import version_text
    from bridgeforge.scan.scanner import _load_lenient_json_file

    lookup: dict[str, dict[str, Any]] = {}
    for mod_dir in mod_dirs:
        mod_dir = Path(mod_dir).expanduser().resolve()
        try:
            mod_info_path = _find_mod_info(mod_dir)
        except BuildTagError:
            continue
        data = _load_lenient_json_file(mod_info_path)
        if not isinstance(data, dict):
            continue
        mod_id = data.get("id")
        if not isinstance(mod_id, str):
            continue
        name = data.get("name") if isinstance(data.get("name"), str) else None
        version_str = version_text(data.get("version") or "") or None
        lookup[mod_id] = {
            "mod_dir": str(mod_dir),
            "name": name,
            "version": version_str,
            "build_tag": parse_build_tag(name, version_str),
        }
    return lookup


def save_provenance(save: Path | str, *, mod_dirs: list[Path | str]) -> dict[str, Any]:
    """Compare a save's recorded mod versions/build tags against the current working copies.

    Reads `descriptor.xml`'s `enabled_mods` (see `save_reader.parse_descriptor`) and, for every
    mod id also present in `mod_dirs`, compares recorded vs. current `version` and BF build number.
    Warns when the save's build is older than the working copy's -- the save-side twin of
    `copy-drift` (this project once ran tests against a stale rig copy of SEEKER). CURRENT only when a version was compared and
    every one compared is the same; UNKNOWN, with `reasons`, when nothing was compared or a version could not be read.
    """
    descriptor = parse_descriptor(save)
    current = _mod_version_lookup(mod_dirs)

    comparisons: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    reasons: list[str] = []
    for mod in descriptor["enabled_mods"]:
        mod_id = mod.get("id")
        if not mod_id or mod_id not in current:
            continue
        current_mod = current[mod_id]
        saved_build = mod["build_tag"]["build"]
        current_build = current_mod["build_tag"]["build"]
        comparison = {
            "mod_id": mod_id,
            "saved_version": mod.get("version"),
            "current_version": current_mod.get("version"),
            "saved_build": saved_build,
            "current_build": current_build,
            "version_matches": mod.get("version") == current_mod.get("version"),
        }
        comparisons.append(comparison)
        if comparison["saved_version"] is None or comparison["current_version"] is None:
            reasons.append(f"{mod_id}: the version is not readable in the save or in mod_info.json, so it was not compared")
        if saved_build is not None and current_build is not None and saved_build < current_build:
            warnings.append(
                {
                    "mod_id": mod_id,
                    "reason": "save was made with an older BF build than the current working copy",
                    "saved_build": saved_build,
                    "current_build": current_build,
                }
            )
        elif comparison["saved_version"] is not None and comparison["current_version"] is not None and not comparison["version_matches"]:
            warnings.append(
                {
                    "mod_id": mod_id,
                    "reason": "save's recorded version differs from the current working copy's version",
                    "saved_version": comparison["saved_version"],
                    "current_version": comparison["current_version"],
                }
            )

    absent = sorted(set(current) - {str(mod.get("id")) for mod in descriptor["enabled_mods"]})
    if not comparisons:
        reasons.append("none of the given mods is enabled in the save: nothing was compared")
    elif absent:
        reasons.append("not enabled in the save, so not compared: " + ", ".join(absent))
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_PROVENANCE",
        "save": descriptor["save_dir"],
        "save_game_version": descriptor["game_version"],
        "comparisons": comparisons,
        "warnings": warnings,
        "reasons": reasons,
        "not_in_save": absent,
        "status": "STALE_BUILD" if warnings else "UNKNOWN" if reasons else "CURRENT",
    }

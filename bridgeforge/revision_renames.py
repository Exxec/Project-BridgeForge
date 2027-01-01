"""Renamed or removed ids and classes between a mod's last archive and its next revision (ROADMAP item 73 H3).

A save made with the archived build still names its old content ids and classes. When a revision drops one, the player's save can
break, so the revision needs a migration pack (the evidence contract in `docs/MIGRATION_PACK_CONTRACT.md`, checked with
`save-compat` against a save) or a written reason why none is needed. `revise finalize` enforces this; this module computes the
requirement and judges the evidence.

BridgeForge cannot tell a rename from a removal, so every id or class present in the previous archive and absent now counts. The
evidence file `reports/REVISION_MIGRATION.json` (outside `working/`, so never shipped) carries the digest of that removed set; a file
written for another set is stale.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .safeio import atomic_write_json

EVIDENCE_FILE = "REVISION_MIGRATION.json"
PACK_FIELDS = ("provenance", "before_fixture", "after_fixture", "compile_validation", "idempotence", "conflict_review", "save_risk_assessment")
MIN_REASON_CHARS = 20


def class_names(root: Path) -> set[str]:
    """Dotted class names the game gets from a mod folder: the class entries of the jars mod_info.json names and the shipped loose
    .java scripts. An old jar left in working/build/, or beside the real one, still held a class the revision had dropped, so the
    migration check never named it (106.3 B13). A mod_info.json that names no jar gives every shipped jar."""
    from bridgeforge.save.save_compat import _entry_names
    from .copy_drift import _collect, _declared_jars

    root = Path(root)
    shipped = _collect(root) if root.is_dir() else {}
    declared = {path.casefold() for path in _declared_jars(root / "mod_info.json")}
    jars = {relative: path for relative, path in shipped.items() if relative.lower().endswith(".jar")}
    loaded = {relative: path for relative, path in jars.items() if relative.casefold() in declared} or jars
    names: set[str] = set()
    for _relative, jar in sorted(loaded.items()):
        for entry in _entry_names(jar):
            if entry.lower().endswith(".class"):
                names.add(entry[: -len(".class")].replace("/", "."))
    names |= {relative[: -len(".java")].replace("/", ".") for relative in shipped if relative.endswith(".java")}
    return names


def removed_since(previous_root: Path, working: Path) -> dict:
    """{"ids": {kind: [id...]}, "classes": [name...]} present in the previous archive's mod folder and absent from `working`."""
    from .content_diff import content_ids

    old_ids, new_ids = content_ids(Path(previous_root)), content_ids(Path(working))
    ids = {kind: sorted(old_ids[kind] - new_ids[kind]) for kind in old_ids if old_ids[kind] - new_ids[kind]}
    classes = sorted(class_names(previous_root) - class_names(working))
    return {"ids": ids, "classes": classes}


def removed_digest(removed: dict) -> str:
    return hashlib.sha256(json.dumps(removed, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def migration_requirement(workspace: Path, previous_root: Path | None, working: Path, new_version: str | None = None) -> dict:
    """Whether the revision needs migration evidence and whether it has it.

    {"required", "removed", "removed_sha256", "satisfied", "how" (pack|reason|None), "problems"}. No previous archive means a first
    archive: nothing to migrate from, nothing required."""
    from bridgeforge.save.save_compat import SaveCompatError

    workspace = Path(workspace)
    if previous_root is None or not Path(previous_root).is_dir():
        return {"required": False, "removed": {"ids": {}, "classes": []}, "removed_sha256": None, "satisfied": True, "how": None, "problems": []}
    try:
        removed = removed_since(previous_root, working)
    except SaveCompatError as exc:  # with an unreadable jar "nothing was removed" cannot be said
        return {"required": True, "removed": {"ids": {}, "classes": []}, "removed_sha256": None, "satisfied": False, "how": None,
                "problems": [f"the removed classes cannot be told: {exc}"]}
    if not removed["ids"] and not removed["classes"]:
        return {"required": False, "removed": removed, "removed_sha256": removed_digest(removed), "satisfied": True, "how": None, "problems": []}
    digest = removed_digest(removed)
    summary = f"{sum(len(v) for v in removed['ids'].values())} id(s) and {len(removed['classes'])} class(es) of the previous archive are gone"
    problems: list[str] = []
    how = None
    try:
        evidence = json.loads((workspace / "reports" / EVIDENCE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        evidence = None
    if not isinstance(evidence, dict):
        problems.append(f"{summary}: give a migration pack or a written reason (`revise migration`; reports/{EVIDENCE_FILE})")
    elif evidence.get("removed_sha256") != digest:
        problems.append(f"reports/{EVIDENCE_FILE} was written for a different set of removed ids or classes ({summary} now); write it again")
    elif evidence.get("pack"):
        how = "pack"
        problems.extend(_pack_problems(evidence["pack"], Path(working), removed))
    elif len(str(evidence.get("reason") or "").strip()) >= MIN_REASON_CHARS:
        how = "reason"
    else:
        problems.append(f"reports/{EVIDENCE_FILE} has neither a migration pack nor a written reason of at least {MIN_REASON_CHARS} characters")
    return {"required": True, "removed": removed, "removed_sha256": digest, "satisfied": not problems, "how": how if not problems else None,
            "problems": problems}


def _removed_and_named(removed_classes: list[str], result: dict) -> list[str]:
    """The removed classes the save still names and nothing provides, also when their whole package is gone: save-compat cannot tell
    whose such a name is and lists it under `limitations`; here the removed set tells it (106.3 S3)."""
    from bridgeforge.save.save_class_index import _aliases_for_class

    open_names = {str(row.get("reference")).replace("_-", "$") for row in result.get("limitations") or []}
    return [name for name in removed_classes if _aliases_for_class(name) & open_names]


def _removed_ids_named(removed_ids: dict[str, list[str]], save: Path) -> list[str]:
    """The removed ids the save still names where an id stands (106.3 S3: only the classes were compared)."""
    from bridgeforge.save.save_ids import element_values
    from bridgeforge.save.save_reader import campaign_xml_path, iter_elements

    removed = {value for ids in removed_ids.values() for value in ids}
    if not removed:
        return []
    return sorted({value for element in iter_elements(campaign_xml_path(save)) for value, place, _entry in element_values(element)
                   if place and value in removed})


def _pack_core(compat: dict[str, object]) -> Path | None:
    """The core the pack names (`save_compat.core`), else the registered target's: without one, a class this revision removes from a
    package of the game cannot be told from the game's own."""
    from bridgeforge.targets import TargetError, state_dir, target_core

    if compat.get("core"):
        return Path(str(compat["core"]))
    try:
        return target_core(state_dir())
    except (TargetError, OSError, ValueError):
        return None  # no target on this machine: the answer then lists such classes as unsettled


def _pack_problems(pack: object, working: Path, removed: dict) -> list[str]:
    from bridgeforge.save.save_compat import SaveCompatError, check_save_compat

    if not isinstance(pack, dict):
        return ["the migration pack is not an object"]
    problems = [f"migration pack lacks {field} (docs/MIGRATION_PACK_CONTRACT.md)" for field in PACK_FIELDS if not str(pack.get(field) or "").strip()]
    compat = pack.get("save_compat")
    save, mods = (compat.get("save"), compat.get("mods")) if isinstance(compat, dict) else (None, None)
    if not save or not isinstance(compat, dict):
        problems.append("migration pack names no save to check with save-compat (save_compat.save)")
        return problems
    try:
        result = check_save_compat(Path(save), working, mods_dir=Path(mods) if mods else None, vanilla_core=_pack_core(compat))
        ids = _removed_ids_named(removed["ids"], Path(save))
    except (SaveCompatError, OSError, ValueError) as exc:
        return [*problems, f"save-compat could not check {save}: {exc}"]
    named = _removed_and_named(removed["classes"], result)
    if ids:
        problems.append(f"{save} still names {len(ids)} id(s) this revision removes: {', '.join(ids[:5])}")
    unsettled = [row["reference"] for row in result["limitations"] if row["package_of_this_mod"]]
    if unsettled and not named:
        problems.append(f"{save} names {len(unsettled)} class(es) of this mod's packages that nobody provides: {', '.join(unsettled[:5])}. "
                        "If they are another mod's, name the mods folder of the save in save_compat.mods")
    if named:
        problems.append(f"{save} still names {len(named)} class(es) this revision removes: {', '.join(named[:5])}")
    if result.get("status") not in ("LOADS", "LOADS_WITH_LIMITATIONS"):  # the other names are other mods', not this revision's
        problems.append(f"save-compat says {result.get('status')} for {save}: {len(result.get('missing') or [])} missing class reference(s)")
    return problems


def write_evidence(workspace: Path, requirement: dict, *, reason: str | None = None, pack: dict | None = None) -> Path:
    """Record the owner's answer for the current removed set: a written reason, or a migration pack. Never edits the mod."""
    if not requirement.get("required"):
        raise ValueError("this revision removes no ids or classes: no migration evidence is needed")
    if requirement.get("removed_sha256") is None:
        raise ValueError("; ".join(requirement["problems"]))
    if bool(reason) == bool(pack):
        raise ValueError("give exactly one of a reason or a pack")
    data: dict = {"schema_version": 1, "removed_sha256": requirement["removed_sha256"], "removed": requirement["removed"]}
    data.update({"reason": reason.strip()} if reason else {"pack": pack})
    return atomic_write_json(Path(workspace) / "reports" / EVIDENCE_FILE, data)

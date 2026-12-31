"""`bridgeforge target-impact OLD_CORE NEW_CORE`: which mods a new game version breaks, and why (2026-11-15).

Starsector 0.98.5a-RC3 arrived after every revival had been validated on 0.98a-RC8. A full `scan` of each mod against
the new core answers "what is wrong with this mod" (minutes per mod: 1054 s for AI-War); this answers the narrower
question a version bump asks: what is wrong on the new core that was not wrong on the old one. Per mod, from the same
deterministic checks the scanner uses, each run against both cores and differenced:

- jar linkage (`linkage.unresolved_references`): game members a jar calls that the new core lacks. A change of return
  type alone is a RELINK (recompile the class, no source change: `patch-jar-class`). A member that is there but
  became static, closed, or moved between class and interface breaks the jar too (`linkage_fit`, 106.3 area 7).
- interface contracts (`linkage.missing_interface_methods`): game interfaces or abstract classes that gained a method a
  mod class does not implement, an AbstractMethodError when the game calls it (RevenantLib's `dl_DroneAPI implements
  ShipAPI`, six methods short on 0.98.5a).
- loose sources (`signature_rewrites.TARGET_RULES`): old call forms the new core dropped and the `rc8-signature-changed`
  fixer rewrites, gated on each core's own API jar.

Read-only on every mod and both cores. Providers for linkage are the jars of each mod's declared dependencies among the
mods found, so a library's classes are not reported as missing. Long-running: one progress line per mod, a resumable
checkpoint (house rule 2026-09-27).
"""
from __future__ import annotations

import argparse
import csv
import re
import json
import sys
from collections.abc import Sequence
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import corpus_coverage as cov
from .parallel import add_jobs_argument, jobs_of, side_by_side
from .progress import Checkpoint, report
from .game_version import core_game_version
from .mod_files import jar_files
from .scan.scan_json import _load_lenient_json_file
from .target_impact_inputs import checkpoint_header, mod_inputs, reusable

# 4 (106.3 area 7): the two cores' builds, each record's `mod_files`. 2 (104.5): records carry `unreadable_jars`. 3: meaning_calls (100.22). The checkpoint has its own version (107.1).
SCHEMA_VERSION = 4
# UNREADABLE (104.5, the name `gene impact` uses): a declared jar could not be read whole, so its linkage is unknown. It is
# never CLEAN: retarget, target-bump and the revalidate plan treat any other verdict as work to do first.
UNREADABLE = "UNREADABLE"
VERDICTS = ("BREAKS", "RELINK", "REVIEW", "CLEAN", UNREADABLE)
JAR_UNREADABLE = cov.Reason("a declared jar could not be read", cov.UNREAD)
FILES_UNREADABLE = cov.Reason("some of its files could not be read", cov.UNREAD)
SECOND_COPY = cov.Reason("another copy of a mod already taken from the same folder", cov.BY_RULE)
# Listed, but no REVIEW verdict on their own: Ironclads replaces ship_data.csv, wing_data.csv and weapon_data.csv lacking
# 13 to 17 of RC8's columns each (tags, rarity, tech/manufacturer, ...) and was LIVE_VALIDATED on RC8, so the loader reads a
# missing column as blank (2026-11-15). A fixer adding blank columns would change nothing.
# `vanilla-now-provides` is a lead for retiring a workaround (item 91), not a defect.
# `csv-columns-added` is `gene impact`'s (94.G4): a gene's row reads a column the new core added as blank, as above.
INFORMATIONAL = {"replace-lacks-new-columns", "vanilla-now-provides", "csv-columns-added"}
CHECKPOINT_NAME = "TARGET_IMPACT.partial.jsonl"
_SKIP_DIRS = {"original", "workspace", "scratch", "reports", "_previous", "disabled_files"}


class TargetImpactError(ValueError):
    """A core or root that does not exist."""


def _mod_info(folder: Path) -> dict | None:
    from .mod_files import read_mod_info

    return read_mod_info(folder)


def _mod_folders(candidate: Path) -> list[Path]:
    """The mod folders a root's child stands for: itself, a workspace's `working/`, or the `Done/<Mod>/<Mod>/` copy; every mod
    of a pack, in `working/` or in the child itself (106.3 area 7: only the first was checked)."""
    for folder in (candidate, candidate / "working"):
        if _mod_info(folder) is not None:
            return [folder]
    for place in (candidate / "working", candidate):
        children = sorted(p for p in place.iterdir() if p.is_dir() and p.name not in _SKIP_DIRS and not p.name.startswith("_")) if place.is_dir() else []
        found = [child for child in children if _mod_info(child) is not None]
        if found:
            return found
    return []


def _mod_folder(candidate: Path) -> Path | None:
    """The first of `_mod_folders`, for a reader that takes one."""
    return next(iter(_mod_folders(candidate)), None)


def _pack_labels(label: str, folders: list[Path]) -> tuple[list[tuple[str, Path]], list[tuple[str, cov.Reason]]]:
    """(label, folder) for each mod of one child, and the folders holding a mod id already taken there: a second copy of it."""
    if len(folders) == 1:
        return [(label, folders[0])], []
    found, copies, ids = [], [], set()
    for folder in folders:
        mod_id = str((_mod_info(folder) or {}).get("id") or folder.name)
        (copies.append((f"{label}/{folder.name}", SECOND_COPY)) if mod_id in ids else found.append((f"{label}/{folder.name}", folder)))
        ids.add(mod_id)
    return (found if len(found) > 1 else [(label, found[0][1])]), copies


def discover_mods(roots: list[Path]) -> list[tuple[str, Path]]:
    """(label, mod folder) for each child of each root that holds a mod; labels are `<root name>/<child name>`."""
    return discover_with_skips(roots)[0]


def discover_with_skips(roots: list[Path]) -> tuple[list[tuple[str, Path]], list[tuple[str, cov.Reason]]]:
    """discover_mods, plus (label, reason) for every child it passed over (ROADMAP-3 104.1): a `_` folder by rule, a folder
    holding no mod could not be read. Before, such a child was dropped without a trace."""
    found: list[tuple[str, Path]] = []
    skipped: list[tuple[str, cov.Reason]] = []
    for root in roots:
        root = Path(root).expanduser().resolve()
        if not root.is_dir():
            raise TargetImpactError(f"{root} is not a directory.")
        if _mod_info(root) is not None:
            # A workspace's working/ is labelled by its workspace, so several in one run stay apart (revalidate-plan's retarget).
            found.append((f"{root.parent.name}/{root.name}" if root.name == "working" else root.name, root))
            continue
        for child in sorted(p for p in root.iterdir() if p.is_dir()):
            label = f"{root.name}/{child.name}"
            if child.name.startswith("_"):
                skipped.append((label, cov.UNDERSCORE))
                continue
            try:
                folders = _mod_folders(child)
            except OSError as exc:  # one locked folder ended the whole comparison (Wide-Horizons-1.5.1b, 2026-12-30)
                print(f"target-impact: {label} is left out: {exc}", file=sys.stderr)
                skipped.append((label, cov.LOCKED))
                continue
            if not folders:
                skipped.append((label, cov.NO_MOD_ROOT))
                continue
            mods, copies = _pack_labels(label, folders)
            found += mods
            skipped += copies
    return found, skipped


def _declared_jars(folder: Path, info: dict) -> list[Path]:
    return jar_files(folder, info)


def _dependency_ids(info: dict) -> list[str]:
    ids = []
    for entry in info.get("dependencies") or []:
        if isinstance(entry, dict) and entry.get("id"):
            ids.append(str(entry["id"]))
    return ids


def _linkage_keys(problems: dict[str, list[dict]]) -> dict[tuple, dict]:
    return {(entry, p["kind"], p["owner"], p["name"], p["descriptor"], p.get("misfit", "")): {**p, "class": entry}
            for entry, items in problems.items() for p in items}


def _meaning_calls(jars: list[Path], old_core: Path, new_core: Path, folder: Path) -> list[dict]:
    """Jar calls that link on `new_core` but mean something else there than on `old_core`, which `jar-call-signature-changed`
    rewrites (100.22)."""
    from .jar_call_rewrites import meaning_changed_calls

    def calls(core: Path) -> set[tuple[str, str, str]]:
        return {(entry, rule.owner, rule.member) for entry, rules in meaning_changed_calls(jars, core, folder).items() for rule in rules}

    return [{"class": entry, "owner": owner, "name": name} for entry, owner, name in sorted(calls(new_core) - calls(old_core))]


def _source_hits(folder: Path, core: Path) -> set[tuple[str, int, str]]:
    from .scan.scan_javatext import _blank_java_comments
    from .signature_rewrites import suspects

    hits = set()
    for source in sorted(folder.rglob("*.java")):
        if "disabled_files" in source.relative_to(folder).parts:
            continue
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"), strings=True)
        except OSError:
            continue
        for line, rule, _, _ in suspects(text, core, folder):
            hits.add((source.relative_to(folder).as_posix(), line, rule))
    return hits


_SETTINGS_READ = re.compile(r"getSettings\s*\(\s*\)\s*\.\s*get(?:Float|Int|Integer|Boolean|String|Color|JSONObject|JSONArray|Long|Double)\s*\(\s*\"([\w.]+)\"")


@lru_cache(maxsize=4)
def _core_data(core: str) -> dict:
    """Vanilla rule ids, CSV headers and settings keys of one core, read once per run."""
    root = Path(core) / "data"
    headers = {}
    for path in sorted(root.rglob("*.csv")):
        try:
            with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
                headers[path.relative_to(root.parent).as_posix()] = next(csv.reader(handle), [])
        except OSError:
            continue
    rules: set[str] = set()
    for path in [root / "campaign" / "rules.csv", *sorted((root / "campaign" / "rules").glob("*.csv"))]:
        rules |= _csv_column(path, "id")
    settings = _load_lenient_json_file(root / "config" / "settings.json") if (root / "config" / "settings.json").is_file() else None
    return {"headers": headers, "rules": rules, "settings": set(settings) if isinstance(settings, dict) else set()}


def _csv_column(path: Path, column: str) -> set[str]:
    if not path.is_file():
        return set()
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
        return {(row.get(column) or "").strip() for row in csv.DictReader(handle) if (row.get(column) or "").strip()}


_SETTINGS_API = b"com/fs/starfarer/api/SettingsAPI"


def _utf8_constant(text: str) -> bytes:
    """`text` as a class file's constant pool holds it: tag 1, its length, its bytes."""
    data = text.encode()
    return b"\x01" + len(data).to_bytes(2, "big") + data


def data_hits(folder: Path, old_core: Path, new_core: Path, jars: Sequence[Path] = ()) -> list[dict]:
    """Data a newer core treats differently (REVIEW: not proven to crash): vanilla rule ids the mod overrides that the new
    core removed (the row now adds a rule instead of replacing one), CSVs the mod replaces whole that lack the new core's
    added columns, and settings keys the mod's code (a source, or a class in `jars`) reads that the new core removed and the mod
    does not define."""
    from .scan.scan_classfile import iter_class_files_in_jars

    old, new = _core_data(str(old_core)), _core_data(str(new_core))
    hits = []
    removed_rules = old["rules"] - new["rules"]
    for rid in sorted(_csv_column(folder / "data" / "campaign" / "rules.csv", "id") & removed_rules):
        hits.append({"kind": "rule-override-orphaned", "detail": rid})
    info = _mod_info(folder) or {}
    for rel in info.get("replace") or []:
        if not isinstance(rel, str) or not rel.endswith(".csv") or not (folder / rel).is_file():
            continue
        added = [c for c in new["headers"].get(rel, []) if c and c not in old["headers"].get(rel, [])]
        with (folder / rel).open(encoding="utf-8-sig", errors="replace", newline="") as handle:
            mine = next(csv.reader(handle), [])
        lacking = [c for c in added if c not in mine]
        if lacking:
            hits.append({"kind": "replace-lacks-new-columns", "detail": f"{rel}: {', '.join(lacking)}"})
    gone = old["settings"] - new["settings"]
    if gone:
        own = _load_lenient_json_file(folder / "data" / "config" / "settings.json") if (folder / "data" / "config" / "settings.json").is_file() else None
        own_keys = set(own) if isinstance(own, dict) else set()
        read: set[str] = set()
        for source in sorted(folder.rglob("*.java")):
            try:
                read |= set(_SETTINGS_READ.findall(source.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
        for _jar, _entry, data in iter_class_files_in_jars(jars):  # a mod without sources was never asked (106.3)
            if _SETTINGS_API in data:
                read |= {key for key in gone if _utf8_constant(key) in data}
        hits += [{"kind": "settings-key-removed", "detail": key} for key in sorted((read & gone) - own_keys)]
    return hits


def _descriptor_arity(descriptor: str) -> int:
    count, pos = 0, 1
    while descriptor[pos] != ")":
        while descriptor[pos] == "[":
            pos += 1
        pos = descriptor.index(";", pos) + 1 if descriptor[pos] == "L" else pos + 1
        count += 1
    return count


def meaning_hits(folder: Path, old_core: Path, new_core: Path, jars: list[Path]) -> list[dict]:
    """Calls to a game method whose descriptor survived but a parameter was renamed (`api_sources`; 0.98.5a's
    getOfficerSalary boolean, mercenary -> checkIfInPopulatedSystem). Jar references match owner, name and arity; source
    calls match name and arity in a file that names the class. REVIEW: a rename can be cosmetic."""
    from .api_sources import parameter_renames, source_zip_beside
    from .linkage import jar_classes
    from .procgen_args import _arguments

    old_zip, new_zip = source_zip_beside(old_core), source_zip_beside(new_core)
    renames = parameter_renames(str(old_zip), str(new_zip)) if old_zip and new_zip else ()
    if not renames:
        return []
    from .api_sources import render_rename

    hits: list[dict] = []
    refs = set()
    for jar in jars:
        for info in jar_classes(jar).values():
            refs |= {(owner, name, _descriptor_arity(desc)) for kind, owner, name, desc in info.refs if kind == "method" and desc.startswith("(")}
    texts = []
    for source in sorted(folder.rglob("*.java")):
        try:
            texts.append((source, source.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    for record in renames:
        owner, simple, arity = record["class"].replace(".", "/"), record["class"].rsplit(".", 1)[-1], len(record["types"])
        found = (owner, record["method"], arity) in refs
        call = re.compile(rf"\b{re.escape(record['method'])}\s*\(")
        for source, text in texts if not found else []:
            if simple not in text:
                continue
            for match in call.finditer(text):
                args = _arguments(text, match.end() - 1)
                if args is not None and len([a for a in args if a.strip()]) == arity:
                    found = True
                    break
            if found:
                break
        if found:
            hits.append({"kind": "parameter-meaning-changed", "detail": render_rename(record)})
    return hits


def mod_impact(folder: Path, old_core: Path, new_core: Path, provider_jars: list[Path]) -> dict:
    """What breaks on `new_core` that did not on `old_core`, for one mod folder."""
    from .linkage import jar_read_error, missing_interface_methods, unresolved_references
    from .target_delta import id_collisions, now_provides, touches

    info = _mod_info(folder) or {}
    jars = _declared_jars(folder, info)
    unreadable = [{"jar": jar.relative_to(folder).as_posix(), "error": error} for jar in jars if (error := jar_read_error(jar))]
    linkage, interfaces, resolved = [], [], []
    readable = [jar for jar in jars if jar.relative_to(folder).as_posix() not in {u["jar"] for u in unreadable}]
    if jars and not unreadable:  # a partial class set would read as "nothing breaks" (104.5)
        before = _linkage_keys(unresolved_references(jars, old_core, provider_jars))
        after = _linkage_keys(unresolved_references(jars, new_core, provider_jars))
        linkage = [after[key] for key in sorted(after.keys() - before.keys())]
        broken = {key[:-1] for key in after}  # not one that is broken in another way on the new core
        resolved = sorted({_member(p) for key, p in before.items() if key[:-1] not in broken})  # the new core supplies them
        old_missing = missing_interface_methods(jars, old_core, provider_jars)
        for entry, methods in sorted(missing_interface_methods(jars, new_core, provider_jars).items()):
            new_only = sorted(set(methods) - set(old_missing.get(entry, [])))
            if new_only:
                interfaces.append({"class": entry, "methods": new_only})
    sources = sorted(_source_hits(folder, new_core) - _source_hits(folder, old_core))
    data = (data_hits(folder, old_core, new_core, readable) + meaning_hits(folder, old_core, new_core, readable)
            + id_collisions(folder, old_core, new_core) + now_provides(folder, old_core, new_core))
    record = {"id": info.get("id"), "version": info.get("version"), "path": str(folder), "verdict": "CLEAN",
              "linkage": linkage, "interfaces": interfaces, "data": data,
              "sources": [{"file": f, "line": line, "call": rule} for f, line, rule in sources],
              "meaning_calls": _meaning_calls(readable, old_core, new_core, folder), "touches": touches(folder, readable, old_core, new_core), "resolved_on_new": resolved, "unreadable_jars": unreadable}
    record["verdict"] = verdict_of(record)
    if record["verdict"] == UNREADABLE:
        record["next"] = [f"jar {u['jar']} could not be read ({u['error']}): check it with `jar tf \"{folder / u['jar']}\"`, "
                          "replace it from the mod's release if it is damaged, then run target-impact again" for u in unreadable]
        record["fixers_only"] = False
        return record
    record["next"], record["fixers_only"] = (worklist(folder, record, new_core, old_core) if record["verdict"] != "CLEAN"
                                             else ([], False))
    return record


def _with_files(record: dict, files: str | None) -> dict:
    """The record with the digest of the files it speaks of. Without one a file or a folder could not be read, and nothing found in
    the others is not CLEAN: a workspace whose folder Windows had locked was (2026-12-30)."""
    if files is None and record["verdict"] == "CLEAN":
        record = {**record, "verdict": UNREADABLE, "next": ["some of its files could not be read: close what holds them, or give yourself access, then run target-impact again"], "fixers_only": False}
    return {**record, "mod_files": files}


def _checked_impact(folder: Path, old_core: Path, new_core: Path, provider_jars: list[Path]) -> tuple[str | None, dict]:
    """(digest of the inputs, impact). The digest is taken first: a file changed during the check makes the record stale."""
    inputs = mod_inputs(folder, provider_jars)
    files = mod_inputs(folder, []) if provider_jars else inputs
    return inputs, _with_files(mod_impact(folder, old_core, new_core, provider_jars), files)


def _plain_impact(folder: Path, old_core: Path, new_core: Path, provider_jars: list[Path]) -> tuple[None, dict]:
    """The same without the providers' digest, for a run that keeps no checkpoint. `mod_files` says which files were checked, for
    `retarget` to see a change made since (106.3 area 7)."""
    files = mod_inputs(folder, [])
    return None, _with_files(mod_impact(folder, old_core, new_core, provider_jars), files)


def verdict_of(record: dict) -> str:
    """UNREADABLE when a declared jar could not be read (104.5); else BREAKS, RELINK, REVIEW or CLEAN from an impact record's
    linkage, interfaces, sources, changed meanings and data (also `gene impact`'s)."""
    if record.get("unreadable_jars"):
        return UNREADABLE
    linkage = record["linkage"]
    if record["interfaces"] or record["sources"] or any(not p.get("return_type_only") for p in linkage):
        return "BREAKS"
    if linkage:
        return "RELINK"
    if record.get("meaning_calls") or any(d["kind"] not in INFORMATIONAL for d in record.get("data", [])):
        return "REVIEW"
    return "CLEAN"


def _workspace_for(folder: Path) -> tuple[list[str], Path]:
    """(steps that give the mod a workspace, the mod folder the fix steps act on). A queue workspace acts on its `working/`. A
    `Done/<Mod>/<Mod>` copy is restored first (`restore-from-done` makes `In operation/<Mod>`): `retarget` refuses archives,
    which move with `archive --refresh` after a live run (ROADMAP-3 item 95.13). Any other mod folder is acted on in place."""
    folder = Path(folder)
    if folder.name == "working":
        return [], folder
    if folder.parent.parent.name == "Done":
        # Any shipped folder of a Done/<Archive>, also one named otherwise ("Station Augments" in Station.Augments-2.4.3+bf.1;
        # 96.10): never acted on in place. The queue beside this Done/ is named explicitly: restore-from-done's default is the
        # package's own queue (review 2026-11-17). The workspace takes the archive's name.
        queue = folder.parent.parent.parent / "In operation"
        working = queue / folder.parent.name / "working"
        if working.is_dir():  # `archive` copies, so the workspace the archive came from may still be in the queue
            return [f"the queue already holds {working.parent}: the steps below fix it (if it changed since this archive, "
                    "`done-audit` shows the archive STALE; to start from the archive instead, add --for-retarget to "
                    "restore-from-done, which moves that workspace aside)"], working
        return [f'bridgeforge restore-from-done "{folder.parent}" --queue "{queue}" --for-retarget'], working
    return [], folder


def worklist(folder: Path, record: dict, new_core: Path, old_core: Path | None = None) -> tuple[list[str], bool]:
    """The next steps for one mod, most mechanical first, and whether the gated fixers alone would clear it (ROADMAP-3
    item 89): fixers for dropped call forms in sources and jars and for forwarding classes, `relink` for return-type-only
    changes (recompiles the class from its shipped or decompiled source, unedited; ROADMAP-3 item 95.13), a hand port for
    everything else. An archived mod is restored to a workspace first. Calls into renamed game internals get `obf-relink`
    instead of a hand port when its plan maps every jar (ROADMAP-3 item 100.2)."""
    setup, target = _workspace_for(folder)
    fix = 'bridgeforge fix "{folder}" --finding {fid} --vanilla-core "{core}" --apply'
    steps: list[str] = []
    fixers_only = True
    if record["sources"]:
        steps.append(fix.format(folder=target, fid="rc8-signature-changed", core=new_core))
    by_rule = _rule_matched(record, new_core)
    if by_rule or record.get("meaning_calls"):
        steps.append(fix.format(folder=target, fid="jar-call-signature-changed", core=new_core))
    relinks = [p for p in record["linkage"] if p.get("return_type_only") and p not in by_rule]
    if relinks:
        if target.name == "working":
            steps.append(f'bridgeforge relink "{target.parent}" --vanilla-core "{new_core}" --apply')
        else:  # `relink` works on a workspace; a loose mod folder needs intake first, or the jar route by hand
            steps.append(f'relink {len(relinks)} call(s): bridgeforge jar-packets, then patch-jar-class --vanilla-core "{new_core}"')
        fixers_only = False
    hand = [p for p in record["linkage"] if p not in by_rule and p not in relinks]
    internal = [p for p in hand if _obf_relink_ready(folder, old_core, new_core, p)]
    if internal:
        command = f'bridgeforge obf-relink "{{}}" --old-core "{old_core}" --new-core "{new_core}"'
        if target.name == "working":  # --apply needs a workspace; elsewhere the plan is read-only
            command = command.format(target.parent) + " --apply"
        else:
            command = command.format(target) + " (read-only here: --apply needs a workspace, restore-from-done first)"
        steps.append(f"obf-relink {len(internal)} renamed internal(s) (REVIEW each mapping, then live-test): {command}")
        hand = [p for p in hand if p not in internal]
        fixers_only = False
    if hand:
        steps.append("hand port: " + ", ".join(sorted({_member(p) for p in hand}))[:300])
        fixers_only = False
    if record["interfaces"]:
        if _forwarding_fixable(folder, new_core):
            steps.append(fix.format(folder=target, fid="forwarding-class-method-missing", core=new_core) + ", then patch-jar-class")
        else:
            steps.append("hand: implement " + ", ".join(m.replace("/", ".") for i in record["interfaces"] for m in i["methods"])[:300])
        fixers_only = False  # the jar is rebuilt from the edited source with patch-jar-class
    for d in record.get("data", []):
        if d["kind"] not in INFORMATIONAL:
            # The fixers above take the plain calls. A static import in source or a method reference in a jar is left (100.22).
            after = "after the fixers, " if d["kind"] == "parameter-meaning-changed" and (record.get("meaning_calls") or record["sources"]) else ""
            steps.append(f"{after}review {d['kind']}: {d['detail']}")
            fixers_only = False
    return (setup + steps if steps else steps), fixers_only and bool(steps)


def _obf_relink_ready(folder: Path, old_core: Path | None, new_core: Path, problem: dict) -> bool:
    """`obf-relink`'s plan for the mod's jars maps every jar (none REFUSED), for a problem naming a game internal (or inherited from one)."""
    from .obfuscated_members import is_internal

    # A misfit names a member that is still there under its name: a plan of new names does not touch it (106.3 area 7).
    if old_core is None or problem.get("misfit") or not is_internal(problem.get("inherited_from") or problem["owner"]):
        return False
    return _obf_plan_ready(str(folder), str(old_core), str(new_core))


@lru_cache(maxsize=64)
def _obf_plan_ready(folder: str, old_core: str, new_core: str) -> bool:
    import zipfile

    from .atlas.atlas_classfile import ClassFormatError
    from .bytecode.obf_plan import build_plan

    jars = _declared_jars(Path(folder), _mod_info(Path(folder)) or {})
    try:
        plan = build_plan(jars, Path(old_core), Path(new_core))
    except (OSError, ValueError, zipfile.BadZipFile, ClassFormatError):
        return False  # a core without the obfuscated jars, or a jar it cannot read: the hand port stays
    return bool(jars) and all(row["status"] != "REFUSED" for row in plan["jars"])


def _rule_matched(record: dict, new_core: Path) -> list[dict]:
    """The linkage problems `jar-call-signature-changed` has a rewrite rule for on `new_core`."""
    from .jar_call_rewrites import matching_rule

    return [p for p in record["linkage"] if p["kind"] == "method" and matching_rule(p["owner"], p["name"], p["descriptor"], new_core)]


def _forwarding_fixable(folder: Path, new_core: Path) -> bool:
    """True when a source of `folder` is a forwarding class `forwarding-class-method-missing` can complete."""
    from .forwarding_methods import any_completable
    from .linkage import core_index

    return any_completable(Path(folder), core_index(str(Path(new_core).resolve())))


def gated_fixers(folder: Path, record: dict, new_core: Path) -> list[str]:
    """The gated fixer ids that apply to an impact record, in `worklist`'s order (`gene impact` lists them, 94.G4)."""
    fixers = ["rc8-signature-changed"] if record["sources"] else []
    if _rule_matched(record, new_core) or record.get("meaning_calls"):
        fixers.append("jar-call-signature-changed")
    if record["interfaces"] and _forwarding_fixable(folder, new_core):
        fixers.append("forwarding-class-method-missing")
    return fixers


def _linkage_line(problem: dict) -> str:
    """One linkage problem as a report line. A misfit is in the new core, so neither "lacks" nor a candidate is said of it."""
    verb = "extends or implements" if problem["kind"] == "supertype" else "uses" if problem.get("misfit") else "calls"
    line = f"- jar `{problem['class']}` {verb} `{_short(_member(problem))}`"
    if problem.get("misfit"):
        return line
    return (line + (", which the new core lacks" if problem["kind"] == "supertype" else "")
            + (f" (new core: {', '.join(_short(c) for c in problem['candidates'])})" if problem.get("candidates") else "")
            + (" [return type only]" if problem.get("return_type_only") else ""))


def _member(problem: dict) -> str:
    from .linkage import reference_text

    return reference_text(problem)


# One Station Augments descriptor named an obfuscated class hundreds of characters long (2026-11-17 catalogue, ROADMAP-3 item
# 95.12(i)): the markdown shortens member names, the JSON keeps them whole.
MEMBER_TEXT_LIMIT = 160


def _short(text: str, limit: int = MEMBER_TEXT_LIMIT) -> str:
    return text if len(text) <= limit else f"{text[:limit - 1]}… ({len(text)} chars)"


def target_impact(roots: list[Path], old_core: Path, new_core: Path, *, checkpoint: Path | None = None, progress=None,
                  jobs: int = 1) -> dict:
    """`progress(done, total, label, record, seconds_or_None)` after each mod, in the order they finish. `jobs` > 1 checks
    mods in that many worker processes; the result is the same, its records in the mods' order."""
    old_core, new_core = Path(old_core).expanduser().resolve(), Path(new_core).expanduser().resolve()
    for core in (old_core, new_core):
        if not (core / "starfarer.api.jar").is_file():
            raise TargetImpactError(f"{core} is not a starsector-core folder (no starfarer.api.jar).")
    found, passed_over = discover_with_skips(roots)
    # A mod the owner closed (`close`: SUPERSEDED or NOT_REVIVABLE) is listed, not checked (ROADMAP-3 item 95.15).
    skipped = [{"mod": label, "status": status} for label, folder in found if (status := _closed_status(folder))]
    closed_labels = {s["mod"] for s in skipped}
    mods = [(label, folder) for label, folder in found if label not in closed_labels]
    by_id: dict[str, Path] = {}
    for _, folder in found:  # a closed library still provides its jars to the mods that depend on it (review 2026-11-17)
        mod_id = (_mod_info(folder) or {}).get("id")
        if isinstance(mod_id, str):
            by_id.setdefault(mod_id, folder)
    header = checkpoint_header(old_core, new_core, [str(Path(r).expanduser().resolve()) for r in roots]) if checkpoint else {}
    by_label: dict[str, dict] = {}
    pending: list[tuple[str, Path, list[Path]]] = []
    with Checkpoint(checkpoint, header) as saved:
        done = 0
        for label, folder in mods:
            info = _mod_info(folder) or {}
            providers = [jar for dep in _dependency_ids(info) if dep in by_id for jar in _declared_jars(by_id[dep], _mod_info(by_id[dep]) or {})]
            record = reusable(saved.get(label), folder, providers)
            if record is not None:  # resumed from the checkpoint
                by_label[label] = record
                done += 1
                if progress:
                    progress(done, len(mods), label, record, None)
                continue
            pending.append((label, folder, providers))
        for label, (inputs, impact), seconds in side_by_side(_checked_impact if checkpoint else _plain_impact, [(label, (folder, old_core, new_core, providers)) for label, folder, providers in pending], jobs):
            record = {"mod": label, **impact}
            saved.add(label, {"inputs": inputs, "record": record})
            by_label[label] = record
            done += 1
            if progress:
                progress(done, len(mods), label, record, seconds)
    records = [by_label[label] for label, _ in mods]
    verdicts = Counter(r["verdict"] for r in records)
    unread_mods = [(r["mod"], JAR_UNREADABLE if r["unreadable_jars"] else FILES_UNREADABLE) for r in records if r["verdict"] == UNREADABLE]
    return {"schema_version": SCHEMA_VERSION, "mode": "TARGET_IMPACT", "old_core": str(old_core), "new_core": str(new_core),
            "old_core_build": core_game_version(old_core), "new_core_build": core_game_version(new_core),
            "mods": len(records), "verdicts": {v: verdicts.get(v, 0) for v in VERDICTS},
            "by_member": by_member(records, "mod"),
            "records": records, "skipped": skipped,
            "coverage": cov.tally(len(records) - len(unread_mods), [reason for _, reason in passed_over] + [cov.CLOSED] * len(skipped)
                                  + [reason for _, reason in unread_mods]),
            "not_read": [{"mod": label, "reason": reason.text} for label, reason in passed_over if reason.kind == cov.UNREAD]
                        + [{"mod": mod, "reason": reason.text} for mod, reason in unread_mods],
            "note": "Only what differs between the two cores. CLEAN means none of these checks changed, not that the mod "
                    "works on the new version: content, settings and behaviour changes need the scan and a live test."}


def by_member(records: list[dict], key: str) -> list[dict]:
    """[{"member", "mods"}]: each game member, call form or data kind the records hit, with the `key` labels hitting it, most
    shared first (`gene impact` groups genes the same way)."""
    members: dict[str, set[str]] = {}
    for r in records:
        for p in r["linkage"]:
            members.setdefault(_member(p), set()).add(r[key])
        for item in r["interfaces"]:
            for method in item["methods"]:
                members.setdefault(f"implement {method.replace('/', '.')}", set()).add(r[key])
        for s in r["sources"]:
            members.setdefault(f"source {s['call']}(...)", set()).add(r[key])
        for d in r.get("data", []):
            members.setdefault(f"{d['kind']} {d['detail'].split(':')[0]}", set()).add(r[key])
    return sorted(({"member": m, "mods": sorted(names)} for m, names in members.items()), key=lambda e: (-len(e["mods"]), e["member"]))


def _closed_status(folder: Path) -> str | None:
    """SUPERSEDED or NOT_REVIVABLE for a mod the owner closed: in a queue workspace's `working/`, or in an archive, whatever its
    shipped folder is named, and one mod of a pack in either (until 106.3 only `Done/<Mod>/<Mod>` counted)."""
    from .report_status import CLOSED_STATUSES, closed_archive_status, report_status

    folder = Path(folder)
    working = next((place for place in (folder, folder.parent) if place.name == "working"), None)
    if working is not None:
        status = report_status(working / "reports" / "REVIVAL_REPORT.md")
        return status if status in CLOSED_STATUSES else None
    return closed_archive_status(folder.parent)


def _build_text(result: dict, side: str) -> str:
    build = result.get(f"{side}_core_build")
    return f" ({build})" if build else ""


def render(result: dict) -> str:
    v = result["verdicts"]
    skipped = result.get("skipped") or []
    lines = [f"# Target impact: {result['mods']} mods", "", f"Old core: `{result['old_core']}`{_build_text(result, 'old')}", f"New core: `{result['new_core']}`{_build_text(result, 'new')}", "",
             f"BREAKS {v['BREAKS']}, RELINK {v['RELINK']} (recompile only), REVIEW {v.get('REVIEW', 0)} (data the new core treats differently), CLEAN {v['CLEAN']}"
             + (f", UNREADABLE {v[UNREADABLE]} (a declared jar, or other files, could not be read)" if v.get(UNREADABLE) else ""), "", result["note"], "",
             *([f"Not checked, closed by the owner: {', '.join(f'{s['mod']} ({s['status']})' for s in skipped)}.", ""] if skipped else []),
             *([cov.line(result["coverage"]), ""] if result.get("coverage") else []),
             *([f"Could not read: {', '.join(f'{n['mod']} ({n['reason']})' for n in result['not_read'])}.", ""] if result.get("not_read") else []),
             "## By game member", "", "| Member | Mods | Which |", "|---|---|---|"]
    lines += [f"| `{_short(e['member'])}` | {len(e['mods'])} | {', '.join(e['mods'][:8])}{' ...' if len(e['mods']) > 8 else ''} |" for e in result["by_member"]]
    lines += ["", "## Mods that break or need a relink", ""]
    for r in result["records"]:
        if r["verdict"] == "CLEAN":
            continue
        lines.append(f"### {r['mod']} ({r['id']} {r['version']}): {r['verdict']}")
        lines += [f"- jar `{u['jar']}` could not be read: {u['error']}" for u in r.get("unreadable_jars") or []]
        lines += [_linkage_line(p) for p in r["linkage"]]
        lines += [f"- jar `{i['class']}` lacks {', '.join('`' + _short(m.replace('/', '.')) + '`' for m in i['methods'])}" for i in r["interfaces"]]
        lines += [f"- source `{s['file']}:{s['line']}` uses the old `{s['call']}(...)` (fixer: `rc8-signature-changed` with the new core)" for s in r["sources"]]
        lines += [f"- {d['kind']}: `{d['detail']}`" for d in r.get("data", [])]
        lines += [f"- call that changed meaning: `{c['owner'].replace('/', '.')}.{c['name']}` in `{c['class']}`" for c in r.get("meaning_calls") or []]
        if r.get("resolved_on_new"):
            lines.append(f"- resolves on the new core only: {', '.join('`' + m + '`' for m in r['resolved_on_new'][:6])}")
        if r.get("next"):
            lines.append("- Next" + (" (fixers alone clear it)" if r.get("fixers_only") else "") + ":")
            lines += [f"  {n}. `{step}`" if step.startswith("bridgeforge ") else f"  {n}. {step}" for n, step in enumerate(r["next"], 1)]
        lines.append("")
    plan = [r for r in result["records"] if r["verdict"] != "CLEAN"]
    if plan:
        cleared = [r["mod"] for r in plan if r.get("fixers_only")]
        lines += ["## Worklist", "", f"{len(cleared)} of {len(plan)} mods need only the gated fixers: {', '.join(cleared) or 'none'}.",
                  "The rest need a relink, a hand port or a review (steps above). After fixing, run `target-impact` again; then a "
                  "live run on the new version.", ""]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("target-impact", help="which mods a newer game version breaks: jar linkage, interface contracts and dropped call forms "
                                                           "that fail on NEW_CORE but not OLD_CORE (read-only)")
    command.add_argument("old_core", type=Path, help="starsector-core the mods were validated on (e.g. 0.98a-RC8)")
    command.add_argument("new_core", type=Path, help="starsector-core of the newer version")
    command.add_argument("roots", type=Path, nargs="*", help="Done/ archives, queue folders or single mods; default <repo>/Done and <repo>/In operation")
    command.add_argument("--write", type=Path, help="write TARGET_IMPACT.json and TARGET_IMPACT.md into DIR; a checkpoint there lets an interrupted run resume")
    command.add_argument("--restart", action="store_true", help="with --write: ignore an earlier run's checkpoint")
    add_jobs_argument(command)
    command.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    command.add_argument("--json", action="store_true")
    cov.add_argument(command)


def run_cli(args: argparse.Namespace) -> int:
    from .safeio import atomic_write_json, atomic_write_text
    from .substitutes import REPO_ROOT

    roots = args.roots or [REPO_ROOT / "Done", REPO_ROOT / "In operation"]
    checkpoint = args.write / CHECKPOINT_NAME if args.write else None
    if checkpoint and args.restart and checkpoint.is_file():
        checkpoint.unlink()

    def progress(done: int, total: int, label: str, record: dict, seconds: float | None) -> None:
        detail = record["verdict"]
        if record["verdict"] != "CLEAN":
            detail += f" ({len(record['linkage'])} linkage, {len(record['interfaces'])} interface, {len(record['sources'])} source, {len(record.get('data', []))} data)"
        report(done, total, label, detail, seconds)

    try:
        result = target_impact(roots, args.old_core, args.new_core, checkpoint=checkpoint, progress=None if args.quiet else progress,
                               jobs=jobs_of(args))
    except (TargetImpactError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        atomic_write_json(args.write / "TARGET_IMPACT.json", result, indent=2, ensure_ascii=False)
        atomic_write_text(args.write / "TARGET_IMPACT.md", render(result))
        if checkpoint and checkpoint.is_file():
            checkpoint.unlink()  # the full result is written
        print(f"Written: {args.write / 'TARGET_IMPACT.md'}", file=sys.stderr)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    return cov.finish(result["coverage"], cov.limit(args))

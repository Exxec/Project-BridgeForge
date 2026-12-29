"""94.G7: what `gene compose` checks before it says PASS (split from compose.py; the review of 2026-12-23 found each gap).

- `vanilla_clashes`: a gene's file, row, JSON key or declared id the game has too (classes of the game's own jars are not compared).
- `inside_problems`: ids declared twice in the finished mod (a projectile has no anchor, so `provides` never names it), and one
  class from two places, a loose script counted by its package.
- `prove`: the scan, load, resolution and dependency checks of the finished mod. A finding is a donor's own only when that donor's
  scan has the same finding, file and evidence line; what is excused so is recorded.
"""
from __future__ import annotations

import re
from pathlib import Path

PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)


def vanilla_clashes(genes: list[dict], core: Path, mod: Path) -> list[str]:
    """What the genes hold and the game has too. `mod` is the joined mod, from which declared ids are read."""
    from bridgeforge.genome.campaign import _CampaignIndex
    from bridgeforge.genome.gene_set import _anchor_missing
    from bridgeforge.genome.insertion import _SPECS, _declared_ids, _folded, _json_object, _table_ids
    from bridgeforge.genome.proof import _nested_get, pointer_tokens
    from bridgeforge.vendor_plan import _Index

    index, campaign, files, hits = _Index(core), _CampaignIndex(core), _folded(core), set()
    for gene in genes:
        hits |= {ref for ref in gene["provides"] if _anchor_missing(core, ref, index, campaign) is None}
        for member in gene["members"]:
            path = member["path"]
            if member["what"] == "file" and path.lower() in files:
                hits.add(path)
            elif member["what"] == "csv-row":
                table, _, ident = path.partition(" [")
                there = files.get(table.lower())
                if there and ident.removesuffix("]") in _table_ids(core / there, table_key(table)):
                    hits.add(path)
            elif member["what"] == "json-entry":
                file, _, pointer = path.partition("#")
                there = files.get(file.lower())
                if there:
                    try:
                        _nested_get(_json_object(core / there), pointer_tokens(pointer))
                    except (KeyError, TypeError, IndexError):
                        continue  # the game has the file but not this key, which is what is asked
                    hits.add(path)
    for suffix in _SPECS:
        hits |= {f"the {suffix} id {ident}" for ident in _declared_ids(mod, suffix) & _declared_ids(core, suffix)}
    return sorted(hits)


def table_key(relative: str) -> str:
    from bridgeforge.genome.gene import TABLE_KEYS

    return TABLE_KEYS.get(relative, "id")


def inside_problems(mod: Path) -> list[str]:
    """Ids and classes the finished mod defines twice."""
    from bridgeforge.genome.insertion import _SPECS
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.scan.scanner import _load_lenient_json_file

    problems: list[str] = []
    declared: dict[tuple[str, str], list[str]] = {}
    classes: dict[str, list[str]] = {}
    for path in sorted(p for p in mod.rglob("*") if p.is_file()):
        relative, suffix = path.relative_to(mod).as_posix(), path.suffix.lower()
        if suffix in _SPECS:
            data = _load_lenient_json_file(path)
            ident = data.get(_SPECS[suffix][0][2]) if isinstance(data, dict) else None
            family = ".ship" if suffix == ".skin" else suffix
            declared.setdefault((family, ident if isinstance(ident, str) and ident else path.stem), []).append(relative)
        elif suffix == ".java":
            package = PACKAGE.search(path.read_text(encoding="utf-8-sig", errors="replace"))
            name = (package.group(1).replace(".", "/") + "/" if package else "") + path.stem
            classes.setdefault(name, []).append(relative)
    unread: list[str] = []
    for jar, entry, _data in iter_class_files_in_jars(sorted(mod.rglob("*.jar")), unread, skipped_entries=unread):
        classes.setdefault(entry.removesuffix(".class"), []).append(f"{Path(jar).relative_to(mod).as_posix()}!{entry}")
    problems += [f"cannot be read, so its classes cannot be compared: {what}" for what in unread]
    problems += [f"the id {ident} is in {' and '.join(where)}" for (_, ident), where in sorted(declared.items()) if len(where) > 1]
    problems += [f"the class {where[0]} is also {where[1]}" for _, where in sorted(classes.items()) if len(where) > 1]
    return problems


def bad_paths(genes: list[dict]) -> list[str]:
    """Member paths that would leave the mod folder."""
    from bridgeforge.genome.evidence import path_problem
    from bridgeforge.licence_ledger import member_file

    paths = [m["path"] for g in genes for m in g["members"]] + [p for g in genes for p in g["needs"].get("donor") or []]
    return sorted({problem for path in paths if (problem := path_problem(member_file(path)))})


def out_problem(out: Path, core: Path, donors: list[Path]) -> str | None:
    if out.exists():
        return f"{out} exists; a composition goes into a new folder"
    if any(out.is_relative_to(root) for root in (core.parent, *donors)) or any((p / "mod_info.json").exists() for p in out.parents):
        return f"{out} lies inside a mod or the game's folder; name a folder of its own"
    return None


def prove(mod: Path, genes: list[dict], core: Path, provider_roots: list[Path], donors: list[Path]) -> tuple[dict[str, list], list[dict]]:
    """({check: what is wrong}, the findings excused as a donor's own)."""
    from bridgeforge.genome.carrier_load import dependency_folders, load_gaps
    from bridgeforge.genome.gene_set import unresolved_in_carrier
    from bridgeforge.genome.isolation import CARRIER_FILES, UNRESOLVED, id_named, references
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.models import TargetProfile
    from bridgeforge.scan.scanner import scan_mod

    known = {p for g in genes for p in g["provides"]} | {v for g in genes for v in g["needs"]["vanilla"]}
    theirs: dict[tuple[str, str], set[str]] = {}
    for donor in donors:
        for key, items in references(scan_mod(donor, TargetProfile(), core)).items.items():
            theirs.setdefault(key, set()).update(items)
    failures, inherited = [], []
    ours = references(scan_mod(mod, TargetProfile(), core))
    for (finding, file), items in sorted(ours.items.items()):
        if file in CARRIER_FILES:
            continue
        # The whole list of unresolved ids is compared, not the first 25, and "(2 file(s))" against "(1 file(s))" is the same id
        # (106.3). A count differs with every other line; the items tell. "... 3 more" is excused only by the same line.
        named = {shape: line for shape, line in items.items() if not shape.startswith("count:")} or items
        for shape, line in sorted(named.items()) or [(finding, finding)]:
            row = {"finding": finding, "file": file, "reference": line}
            if shape in theirs.get((finding, file), ()) or (not items and (finding, file) in theirs):
                inherited.append(row)
            elif finding != UNRESOLVED or not (shape in known if ours.full_ids else any(id_named(line, ident) for ident in known)):
                failures.append(row)
    wanted = sorted({m for g in genes for m in g["needs"]["mods"]})
    folders = dependency_folders(provider_roots, wanted)
    held = {(read_mod_info(folder) or {}).get("id") for folder in folders}
    return {"failures": failures, "load_gaps": load_gaps(mod, core, folders), "unresolved_in_carrier": unresolved_in_carrier(mod, {g["anchors"][0]: g for g in genes}),
            "dependencies_not_found": [m for m in wanted if m not in held]}, inherited

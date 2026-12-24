"""`bridgeforge gene compose DESIGN.json --out DIR --vanilla-core CORE`: several genes, from one or more mods, in one new mod (94.G7).

The design is the owner's request, not a repair, so it says who asked for it, and everything beyond the genes as their authors made
them is a *departure* the design names and the result records. The donors are only read.

    {"schema": "bridgeforge-composition", "schema_version": 1, "id": "my_mod", "name": "...", "version": "0.1.0",
     "requested_by": "owner 2026-12-23: \\"...\\"",
     "genes": [{"mod": "<workspace or mod folder>", "anchor": "variant:x_Standard"}, ...],
     "departures": [{"kind": "built-in-hull-mod", "hull": "x", "hullmod": "m", "variant": "x_Standard", "why": "..."},
                    {"kind": "faction-fields", "faction": "independent", "hulls": ["x"], "weapons": [], "wings": [],
                     "roles": {"combatMedium": {"x_Standard": 10}}, "why": "..."}]}

1. **Parts.** Per donor, every gene and the genes it needs (`gene_set.walk`) become one carrier (`proof.build_carrier`).
2. **Join.** The parts go into one folder. Two donors' files, rows, keys, classes or ids of one name are refused, and so is
   anything vanilla has: nothing is renamed or overwritten.
3. **Check.** Every member of every gene is hashed again in the joined mod and must be the donor's, byte for byte in its normal form.
4. **Departures.** Only then. The files that change must be exactly the ones the departures name.
5. **Proof.** The scan, load and resolution checks of `gene prove-set`, on the finished mod. `gene boot stage OUT carrier` takes it
   from there, with the checks of `expression.py` for what the departures promise.

Refused: a star system or a faction gene (their registration needs code), and a gene with a condition or shared code edits. The
result is LOCAL_ONLY when any donor is, and carries each author's credit (GD-2).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from pathlib import Path

from bridgeforge.genome.gene import dumps
from bridgeforge.safeio import atomic_write_text

SCHEMA = "bridgeforge-composition"
SCHEMA_VERSION = 1
RECORD = "composition.json"
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,60}")
_BUILT_IN = re.compile(r'"builtInMods"\s*:\s*\[')
_REFUSED_KINDS = frozenset({"star-system", "faction", "custom-start", "combat-plugin", "campaign-plugin"})
_FIELDS = {"built-in-hull-mod": ("hull", "hullmod", "variant"), "faction-fields": ("faction", "hulls", "roles")}
ROLES = "data/world/factions/default_ship_roles.json"


class CompositionError(ValueError):
    """The design cannot be built; nothing is left written."""


def read_design(path: Path) -> dict:
    try:
        design = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CompositionError(f"cannot read the design {path}: {exc}") from exc
    if not isinstance(design, dict) or design.get("schema") != SCHEMA or design.get("schema_version") != SCHEMA_VERSION:
        raise CompositionError(f"{path} is not a {SCHEMA} {SCHEMA_VERSION}")
    for key in ("id", "name", "version", "requested_by"):
        if not isinstance(design.get(key), str) or not design[key].strip():
            raise CompositionError(f"the design needs {key!r}, a non-empty string")
    if not _ID.fullmatch(design["id"]):
        raise CompositionError("the design's id is letters, digits and '_', starting with a letter")
    genes = design.get("genes")
    if not isinstance(genes, list) or not genes or not all(
            isinstance(g, dict) and isinstance(g.get("mod"), str) and ":" in str(g.get("anchor", "")) for g in genes):
        raise CompositionError("the design's genes are one or more {mod, anchor: 'kind:id'}")
    for departure in design.get("departures") or []:
        needed = _FIELDS.get(str(departure.get("kind"))) if isinstance(departure, dict) else None
        if needed is None:
            raise CompositionError(f"a departure's kind is one of {', '.join(_FIELDS)}")
        if any(not departure.get(key) for key in (*needed, "why")):
            raise CompositionError(f"a {departure['kind']} departure needs {', '.join((*needed, 'why'))}")
    return design


def _rows(path: Path) -> tuple[str, list[dict[str, str]]]:
    """A part's table: the header and the genes' rows only, so no comment or blank row needs telling apart."""
    text = path.read_text(encoding="utf-8-sig", newline="")
    return text, [{k.strip(): v for k, v in row.items() if k and k.strip() and isinstance(v, str) and v.strip()}
                  for row in csv.DictReader(io.StringIO(text, newline=""))]


def _object(path: Path) -> dict:
    from bridgeforge.scan.scan_json import _parse_json

    data = _parse_json(path.read_text(encoding="utf-8-sig", errors="replace"))[0]
    if not isinstance(data, dict):
        raise CompositionError(f"{path.name} is not a JSON object")
    return data


def _merge_json(into: dict, more: dict, where: str) -> dict:
    merged = dict(into)
    for key, value in more.items():
        if key not in merged:
            merged[key] = value
        elif isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _merge_json(merged[key], value, f"{where}/{key}")
        elif merged[key] != value:
            raise CompositionError(f"two donors give {where}/{key} different values")
    return merged


def _table_key(relative: str) -> str:
    from bridgeforge.genome.gene import TABLE_KEYS

    return TABLE_KEYS.get(relative, "id")


def _join_table(source: Path, target: Path, relative: str) -> None:
    from bridgeforge.genome.insertion import InsertionError, add_row

    text, held = _rows(target)
    key = _table_key(relative)
    ids = {row.get(key) for row in held}
    for row in _rows(source)[1]:
        if row.get(key) in ids:
            raise CompositionError(f"two donors have a row {row.get(key)} in {relative}")
        try:
            text = add_row(text, row, relative)
        except InsertionError as exc:
            raise CompositionError(f"{relative}: {exc}") from exc
    atomic_write_text(target, text, newline="")


def _classes(folder: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for jar in sorted(folder.rglob("*.jar")):
        with zipfile.ZipFile(jar) as archive:
            for name in archive.namelist():
                if name.endswith(".class") and found.setdefault(name, jar.name) != jar.name:
                    raise CompositionError(f"{name} is in {found[name]} and {jar.name}")
    return found


def _join(part: Path, dest: Path, partial: set[str]) -> None:
    """Copy one part into the joined mod. `partial`: files the genes hold only a row or a key of, which are joined by content."""
    present = {p.relative_to(dest).as_posix().lower(): p for p in dest.rglob("*") if p.is_file()}
    for source in sorted(p for p in part.rglob("*") if p.is_file()):
        relative = source.relative_to(part).as_posix()
        if relative == "mod_info.json":
            continue
        there = present.get(relative.lower())
        if there is None:
            (dest / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest / relative)
        elif relative in partial and relative.endswith(".csv"):
            _join_table(source, there, relative)
        elif relative in partial and relative.endswith(".json"):
            atomic_write_text(there, json.dumps(_merge_json(_object(there), _object(source), relative), indent=2, ensure_ascii=False) + "\n", newline="")
        elif source.read_bytes() != there.read_bytes():
            raise CompositionError(f"two donors have a different {relative}")


def _vanilla_clashes(genes: list[dict], core: Path) -> list[str]:
    from bridgeforge.genome.proof import _nested_get, pointer_tokens
    from bridgeforge.vendor_plan import _Index

    index, hits = _Index(core), set()
    for gene in genes:
        hits |= {ref for ref in gene["provides"] if index.defines(*ref.split(":", 1))}
        for member in gene["members"]:
            if member["what"] == "file" and (core / member["path"]).is_file():
                hits.add(member["path"])
            elif member["what"] == "json-entry":
                file, _, pointer = member["path"].partition("#")
                if (core / file).is_file():
                    try:
                        _nested_get(_object(core / file), pointer_tokens(pointer))
                    except (KeyError, TypeError, IndexError):
                        continue
                    hits.add(member["path"])
    return sorted(hits)


def _changed_members(genes: list[dict], mod: Path) -> list[str]:
    """The members whose content in `mod` is not the donor's."""
    from bridgeforge.genome.bank import BankError, member_bytes

    changed = []
    for gene in genes:
        for member in gene["members"]:
            try:
                digest = hashlib.sha256(member_bytes(mod, member["what"], member["path"])).hexdigest()
            except (BankError, OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
                digest = f"unreadable: {exc}"
            if digest != member["sha256"]:
                changed.append(member["path"])
    return sorted(set(changed))


def _hull_file(mod: Path, hull: str) -> Path:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    for path in sorted((mod / "data" / "hulls").rglob("*.ship")):
        data = _load_lenient_json_file(path)
        if isinstance(data, dict) and data.get("hullId") == hull:
            return path
    raise CompositionError(f"no .ship file of the composition has the hull {hull}")


def _build_in(mod: Path, departure: dict, provided: set[str]) -> list[str]:
    from bridgeforge.genome.insertion import add_keys
    from bridgeforge.scan.scan_json import _parse_json

    hull, hullmod = departure["hull"], departure["hullmod"]
    for ref in (f"hull:{hull}", f"hullmod:{hullmod}", f"variant:{departure['variant']}"):
        if ref not in provided:
            raise CompositionError(f"the built-in-hull-mod departure names {ref}, which no gene of the design provides")
    path = _hull_file(mod, hull)
    text = path.read_text(encoding="utf-8-sig")
    before = _parse_json(text)[0]
    built_in = before.get("builtInMods") if isinstance(before, dict) else None
    if not isinstance(before, dict) or not isinstance(built_in, list | None):
        raise CompositionError(f"{path.name}: its builtInMods is not a list")
    if hullmod in (built_in or []):
        raise CompositionError(f"{hull} has {hullmod} built in already")
    wanted = {**before, "builtInMods": [hullmod, *(built_in or [])]}
    if "builtInMods" in before:
        made, count = _BUILT_IN.subn(lambda m: f'{m.group(0)}"{hullmod}"' + ("," if built_in else ""), text)
        if count != 1:
            raise CompositionError(f"{path.name} names builtInMods {count} times")
    else:
        made = add_keys(text, {"builtInMods": [hullmod]}, path.name)
    if _parse_json(made)[0] != wanted:
        raise CompositionError(f"{path.name}: building {hullmod} in would change more than its list")
    atomic_write_text(path, made, newline="")
    return [path.relative_to(mod).as_posix()]


def _field(mod: Path, departure: dict, provided: set[str], core: Path) -> list[str]:
    """A vanilla faction knows the hulls and weapons, and ship roles offer the variants: both files merge into the game's own."""
    from bridgeforge.scan.scanner import _load_lenient_json_file

    faction, weapons, wings = departure["faction"], departure.get("weapons") or [], departure.get("wings") or []
    relative = f"data/world/factions/{faction}.faction"
    if not (core / relative).is_file():
        raise CompositionError(f"the game has no {relative}")
    wanted = [f"hull:{h}" for h in departure["hulls"]] + [f"weapon:{w}" for w in weapons] + [f"wing:{w}" for w in wings]
    wanted += [f"variant:{v}" for variants in departure["roles"].values() for v in variants]
    absent = sorted(ref for ref in wanted if ref not in provided)
    if absent:
        raise CompositionError(f"the faction-fields departure names {', '.join(absent)}, which no gene of the design provides")
    roles = _load_lenient_json_file(core / ROLES)
    known = roles if isinstance(roles, dict) else {}
    unknown = sorted(role for role in departure["roles"] if role not in known)
    if unknown:
        raise CompositionError(f"the game has no ship role {', '.join(unknown)}")
    if any((mod / name).exists() for name in (relative, ROLES)):
        raise CompositionError(f"the composition has {relative} or {ROLES} already")
    patch: dict = {"knownShips": {"hulls": list(departure["hulls"])}}
    if weapons:
        patch["knownWeapons"] = {"weapons": list(weapons)}
    if wings:
        patch["knownFighters"] = {"fighters": list(wings)}
    for name, data in ((relative, patch), (ROLES, departure["roles"])):
        (mod / name).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(mod / name, json.dumps(data, indent=2) + "\n", newline="")
    return [relative, ROLES]


def expression_checks(design: dict, genes: list[dict]) -> list[dict]:
    """What the game must show of the departures and their hulls (probe 0.3.9)."""
    from bridgeforge.genome.expression import FLEET_CARGO, _ids

    checks: list[dict] = []
    own_weapons = sorted({w for g in genes for w in _ids(g["provides"], "weapon")})
    hulls: set[str] = set()
    for departure in design.get("departures") or []:
        if departure["kind"] == "built-in-hull-mod":
            gene = next(g for g in genes if f"hullmod:{departure['hullmod']}" in g["provides"])
            cargo = [c for c in _ids(gene["needs"]["vanilla"], "commodity") if c not in FLEET_CARGO]
            checks.append({"ref": f"hullmod:{departure['hullmod']}", "cargo": cargo, "variant": departure["variant"]})
            hulls.add(departure["hull"])
        else:
            checks.append({"ref": f"fields:{departure['faction']}", "hulls": sorted(departure["hulls"]),
                           "weapons": sorted(departure.get("weapons") or []), "wings": sorted(departure.get("wings") or [])})
            hulls.update(departure["hulls"])
    return checks + [{"ref": f"hull:{hull}", "weapons": own_weapons} for hull in sorted(hulls)]


def _tree(folder: Path) -> dict[str, str]:
    from bridgeforge.file_hash import sha256_file

    return {p.relative_to(folder).as_posix(): sha256_file(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def _parts(design: dict, core: Path, work: Path, base: Path, quiet: bool) -> tuple[list[dict], list[tuple[Path, set[str]]]]:
    """(every gene, [(its donor's part, the files the part holds only in part)])."""
    from bridgeforge.genome.gene_set import merge_members, set_identity, walk
    from bridgeforge.genome.proof import build_carrier
    from bridgeforge.licence_ledger import member_file
    from bridgeforge.vendor_plan import _mod_root

    by_mod: dict[Path, list[str]] = {}
    for entry in design["genes"]:
        by_mod.setdefault((base / entry["mod"]).resolve(), []).append(entry["anchor"])
    everything, parts = [], []
    for number, (mod, anchors) in enumerate(by_mod.items(), 1):
        genes: dict[str, dict] = {}
        for anchor in anchors:
            found, refused = walk(mod, anchor, core, quiet=quiet)
            if refused:
                raise CompositionError("; ".join(f"{a}: {why}" for a, why in sorted(refused.items())))
            genes.update(found)
        for anchor, gene in sorted(genes.items()):
            if gene["kind"] in _REFUSED_KINDS or gene["registrations"] or gene["unknowns"]["missing"]:
                raise CompositionError(f"{anchor} needs code that registers it, or misses a part; composing it is not built")
        merged, conflicts = merge_members(genes)
        if conflicts:
            raise CompositionError("genes of one mod hold one path with different contents: " + ", ".join(c["path"] for c in conflicts))
        donor = sorted({d for g in genes.values() for d in g["needs"].get("donor") or []})
        carrier = {"identity": set_identity(genes), "anchors": anchors, "members": merged, "kind": "set", "registrations": [],
                   "needs": {"mods": sorted({m for g in genes.values() for m in g["needs"]["mods"]}), "donor": donor}}
        build_carrier(_mod_root(mod), carrier, work / f"part-{number}", vanilla_core=core)
        partial = {member_file(m["path"]) for m in merged if m["what"] != "file"} | {member_file(p) for p in donor if member_file(p) != p}
        parts.append((work / f"part-{number}", partial))
        everything += [genes[a] for a in sorted(genes)]
    return everything, parts


def _write_info(design: dict, genes: list[dict], mod: Path) -> str:
    """mod_info.json and the credits; the licence decision."""
    from bridgeforge.genome.insertion import _credit

    decision = "LOCAL_ONLY" if any(g["licence"]["decision"] != "RELEASABLE" for g in genes) else "RELEASABLE"
    builds = {g["build"].get("game_version") for g in genes}
    if len(builds) != 1:
        raise CompositionError(f"the genes are described on different builds: {', '.join(sorted(map(str, builds)))}")
    info = {"id": design["id"], "name": design["name"], "version": design["version"], "author": "BridgeForge composition; see the credits",
            "description": f"{design.get('description') or design['name']} Built from other authors' content for local, personal use; do not share.",
            "gameVersion": builds.pop(), "dependencies": [{"id": m} for m in sorted({m for g in genes for m in g["needs"]["mods"]})]}
    jars = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*.jar"))
    atomic_write_text(mod / "mod_info.json", json.dumps({**info, **({"jars": jars} if jars else {})}, indent=2) + "\n", newline="")
    for gene in genes:
        _credit(mod, gene)
    return decision


def _prove(mod: Path, genes: list[dict], core: Path, provider_roots: list[Path], donors: list[Path]) -> dict:
    from bridgeforge.genome.carrier_load import dependency_folders, load_gaps
    from bridgeforge.genome.gene_set import unresolved_in_carrier
    from bridgeforge.genome.proof import classify_isolation
    from bridgeforge.models import TargetProfile
    from bridgeforge.scan.scanner import scan_mod

    allowed = {"provides": sorted({p for g in genes for p in g["provides"]}),
               "needs": {"vanilla": sorted({v for g in genes for v in g["needs"]["vanilla"]}), "genes": []}}
    scanned = scan_mod(mod, TargetProfile(), core)
    # What a donor's scan finds too is the donor's as its author made it, so a finding must be new against all of them.
    failures: list | None = None
    for donor in donors:
        found = classify_isolation(scan_mod(donor, TargetProfile(), core), scanned, allowed)["failures"]
        failures = found if failures is None else [f for f in failures if f in found]
    gaps = load_gaps(mod, core, dependency_folders(provider_roots, sorted({m for g in genes for m in g["needs"]["mods"]})))
    unresolved = unresolved_in_carrier(mod, {g["anchors"][0]: g for g in genes})
    return {"failures": failures or [], "load_gaps": gaps, "unresolved_in_carrier": unresolved}


def compose(design_path: Path, out: Path, vanilla_core: Path, *, provider_roots: list[Path] | None = None, quiet: bool = False) -> dict:
    """Build the design into `out` (a new folder). Raises CompositionError, leaving nothing, when it cannot be built."""
    from bridgeforge.genome.evidence import header
    from bridgeforge.genome.gene_set import SET_PROOF
    from bridgeforge.safeio import safe_rmtree
    from bridgeforge.vendor_plan import _mod_root

    design, out, core = read_design(design_path), Path(out).resolve(), Path(vanilla_core).resolve()
    if out.exists():
        raise CompositionError(f"{out} exists; a composition goes into a new folder")
    out.mkdir(parents=True)
    work, mod = out / "work", out / "work" / "carrier"
    try:
        base = Path(design_path).resolve().parent
        genes, parts = _parts(design, core, work, base, quiet)
        clashes = _vanilla_clashes(genes, core)
        if clashes:
            raise CompositionError(f"vanilla already has {', '.join(clashes[:8])}")
        mod.mkdir()
        for part, partial in parts:
            _join(part, mod, partial)
            safe_rmtree(part, [work])
        _classes(mod)
        provided = {p for g in genes for p in g["provides"]}
        if len(provided) != sum(len(set(g["provides"])) for g in {g["identity"]: g for g in genes}.values()):
            owners: dict[str, set[str]] = {}
            for gene in genes:
                for ref in gene["provides"]:
                    owners.setdefault(ref, set()).add(gene["provenance"]["mod_id"])
            shared = sorted(ref for ref, mods in owners.items() if len(mods) > 1)
            if shared:
                raise CompositionError(f"two donors provide {', '.join(shared)}")
        changed = _changed_members(genes, mod)
        if changed:
            raise CompositionError(f"joined, these parts are not the donors' any more: {', '.join(changed[:8])}")
        decision = _write_info(design, genes, mod)
        before, touched = _tree(mod), set()
        for departure in design.get("departures") or []:
            made = _build_in(mod, departure, provided) if departure["kind"] == "built-in-hull-mod" else _field(mod, departure, provided, core)
            touched.update(made)
        after = _tree(mod)
        differ = {path for path in {*before, *after} if before.get(path) != after.get(path)}
        if differ != touched:
            raise CompositionError(f"the departures changed other files than they name: {', '.join(sorted(differ ^ touched))}")
        donors = sorted({_mod_root((base / entry["mod"]).resolve()) for entry in design["genes"]})
        proof = _prove(mod, genes, core, [Path(p) for p in provider_roots or []], donors)
        verdict = "FAIL" if any(proof.values()) else "PASS"
        identity = hashlib.sha256(json.dumps(sorted(after.items())).encode("utf-8")).hexdigest()
        anchor = genes[0] if len(genes) == 1 else next(g for g in genes if g["anchors"][0] == design["genes"][0]["anchor"])
        record = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "design": {k: v for k, v in design.items() if k != "genes"},
                  "genes": [{"anchor": g["anchors"][0], "identity": g["identity"], "mod_id": g["provenance"]["mod_id"],
                             "mod_version": g["build"].get("mod_version"), "author": g["provenance"].get("author")} for g in genes],
                  "tree": identity, "files": len(after), "departed_files": sorted(touched), "licence": decision,
                  "expression_checks": expression_checks(design, genes), **proof, "verdict": verdict}
        atomic_write_text(out / RECORD, json.dumps(record, indent=2, ensure_ascii=False) + "\n", newline="")
        atomic_write_text(out / "gene.json", dumps(anchor), newline="")
        evidence = {**header(SET_PROOF, anchor, root=mod, inputs=[("composed", path) for path in sorted(after)], verdict=verdict),
                    "half": "static", "composition": design["id"], "carried": [{"anchor": g["anchors"][0], "identity": g["identity"]} for g in genes],
                    **proof}
        atomic_write_text(out / f"{SET_PROOF}.json", json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", newline="")
    except BaseException:
        safe_rmtree(out, [out.parent])
        raise
    return {**record, "out": str(out), "mod": str(mod)}


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("compose", help="build one new mod from several genes, of one or more mods, and the departures a design names "
                                                  "(94.G7); local use only, donors are only read")
    command.add_argument("design", type=Path, help="the design (JSON; see genome/compose.py); its mod paths are relative to it")
    command.add_argument("--out", type=Path, required=True, help="a new folder: work/carrier is the mod, composition.json the record")
    command.add_argument("--vanilla-core", type=Path, required=True)
    command.add_argument("--provider-root", type=Path, action="append", default=[], help="a mods/ folder holding the libraries the genes need (repeatable)")
    command.add_argument("--quiet", action="store_true", help="no per-gene progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    from bridgeforge.genome.gene import GeneError
    from bridgeforge.genome.proof import ProofError

    try:
        result = compose(args.design, args.out, args.vanilla_core, provider_roots=args.provider_root, quiet=args.quiet)
    except (CompositionError, GeneError, ProofError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"composition {result['design']['id']}: {result['verdict']} (static); {len(result['genes'])} gene(s), {result['files']} file(s), {result['licence']}")
        for gene in result["genes"]:
            print(f"  {gene['anchor']} from {gene['mod_id']} {gene['mod_version'] or ''}")
        print(f"  departures: {', '.join(result['departed_files']) or 'none'}")
        for name in ("failures", "load_gaps", "unresolved_in_carrier"):
            for row in result[name][:10]:
                print(f"  {name}: {json.dumps(row, ensure_ascii=False)[:240]}")
        print(f"Next: bridgeforge gene boot stage {result['out']} carrier --queue <boot queue> --rig <rig>")
    return 0 if result["verdict"] == "PASS" else 1

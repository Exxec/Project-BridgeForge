"""`bridgeforge gene compose DESIGN.json --out DIR --vanilla-core CORE`: several genes, from one or more mods, in one new mod (94.G7).

The design is the owner's request, not a repair, so it says who asked for it, and everything beyond the genes as their authors made
them is a *departure* the design names and the result records. The donors are only read.

    {"schema": "bridgeforge-composition", "schema_version": 1, "id": "bf_comp_my_mod", "name": "...", "version": "0.1.0",
     "requested_by": "owner 2026-12-23: \\"...\\"",
     "genes": [{"mod": "<workspace or mod folder>", "anchor": "variant:x_Standard"}, ...],
     "departures": [{"kind": "built-in-hull-mod", "hull": "x", "hullmod": "m", "variant": "x_Standard", "why": "..."},
                    {"kind": "faction-fields", "faction": "independent", "hulls": ["x"], "weapons": [], "wings": [],
                     "roles": {"combatMedium": {"x_Standard": 10}}, "why": "..."},
                    {"kind": "edit", ...}]}  (a gene edited on purpose: edit.py)

A design with blanks is a recipe (recipe.py); `--set` fills them in.

1. **Parts.** Per donor, every gene and the genes it needs (`gene_set.walk`) become one carrier (`proof.build_carrier`).
2. **Join.** The parts go into one folder. Two donors' different files or keys of one name are refused (the same bytes are one
   file), and so is any row, class or id defined twice and anything vanilla has: nothing is renamed or overwritten.
3. **Check.** Every member of every gene is hashed again in the joined mod and must be the donor's, byte for byte in its normal form.
4. **Departures.** Only then. The files that change must be exactly the ones the departures name.
5. **Proof.** The scan, load, resolution and dependency checks of `compose_checks.py`, on the finished mod. `gene boot stage OUT carrier` takes it
   from there, with the checks of `expression.py` for what the departures promise.

Refused: a star system or a faction gene (their registration needs code). A gene's conditions, saved state and suspects are
recorded, not judged. The mod's id starts with `bf_comp_`: the release gate holds every such mod local-only unless a decision says
otherwise, and the result reads LOCAL_ONLY when any donor is. It carries each author's credit (GD-2) and names what was changed.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from contextlib import contextmanager
from pathlib import Path

from bridgeforge.genome.bank import changed_members
from bridgeforge.genome.compose_checks import bad_paths, inside_problems, out_problem, prove, table_key, vanilla_clashes
from bridgeforge.genome.gene import dumps
from bridgeforge.licence_ledger import member_file
from bridgeforge.safeio import atomic_write_text

SCHEMA = "bridgeforge-composition"
SCHEMA_VERSION = 1
RECORD = "composition.json"
CREDITS = "BRIDGEFORGE_CREDITS.txt"
CHANGES = "Changed from the authors' work, at the request of this mod's owner:"
_ID = re.compile(r"bf_comp_[A-Za-z0-9_]{2,60}")
_BUILT_IN = re.compile(r'"builtInMods"\s*:\s*\[')
_REFUSED_KINDS = frozenset({"star-system", "faction", "custom-start", "combat-plugin", "campaign-plugin"})
_FIELDS = {"built-in-hull-mod": ("hull", "hullmod", "variant"), "faction-fields": ("faction", "hulls", "roles"),
           "edit": ("file", "find", "replace", "expect", "by")}
ROLES = "data/world/factions/default_ship_roles.json"


class CompositionError(ValueError):
    """The design cannot be built; nothing is left written."""


@contextmanager
def _naming(what: str):
    """A plain error of reading a file (not UTF-8, not JSON, not a table, not a jar) becomes a refusal that says what was being read;
    until 106.3 it ended in a traceback. The refusals made on purpose already say it."""
    from bridgeforge.genome.gene import GeneError
    from bridgeforge.genome.insertion import InsertionError
    from bridgeforge.genome.proof import ProofError

    try:
        yield
    except (CompositionError, GeneError, InsertionError, ProofError):
        raise
    except (ValueError, csv.Error, zipfile.BadZipFile) as exc:  # UnicodeDecodeError and VendorPlanError are ValueErrors
        raise CompositionError(f"{what}: {exc}") from exc


def _check_utf8(root: Path, files: set[str]) -> None:
    """A carrier takes rows and keys out of these files as strict UTF-8, while the gene was described leniently (106.3)."""
    for name in sorted(files):
        with _naming(f"{root / name} is not UTF-8, so its rows or keys cannot be copied exactly"):
            (root / name).read_bytes().decode("utf-8-sig")


def _donor_roots(design: dict, base: Path) -> list[Path]:
    from bridgeforge.vendor_plan import _mod_root

    roots = set()
    for entry in design["genes"]:
        with _naming(f"the design's mod {entry['mod']}"):
            roots.add(_mod_root((base / entry["mod"]).resolve()))
    return sorted(roots)


def read_design(path: Path, values: dict[str, str] | None = None) -> dict:
    """The design at `path`; a recipe is filled in with `values` first."""
    from bridgeforge.genome import recipe

    try:
        design = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CompositionError(f"cannot read the design {path}: {exc}") from exc
    if isinstance(design, dict) and design.get("schema") == recipe.SCHEMA:
        try:
            design = recipe.fill(design, values or {})
        except recipe.RecipeError as exc:
            raise CompositionError(f"{path}: {exc}") from exc
    elif values:
        raise CompositionError(f"{path} is a design, not a recipe: there is nothing to --set")
    elif isinstance(design, dict) and "recipe" in design:
        raise CompositionError("a design may not say it is from a recipe; compose the recipe with --set")
    if not isinstance(design, dict) or design.get("schema") != SCHEMA or design.get("schema_version") != SCHEMA_VERSION:
        raise CompositionError(f"{path} is not a {SCHEMA} {SCHEMA_VERSION}")
    for key in ("id", "name", "version", "requested_by"):
        if not isinstance(design.get(key), str) or not design[key].strip():
            raise CompositionError(f"the design needs {key!r}, a non-empty string")
    if not _ID.fullmatch(design["id"]):
        raise CompositionError("the design's id is bf_comp_ and then letters, digits and '_'")
    genes = design.get("genes")
    if not isinstance(genes, list) or not genes or not all(
            isinstance(g, dict) and isinstance(g.get("mod"), str) and ":" in str(g.get("anchor", "")) for g in genes):
        raise CompositionError("the design's genes are one or more {mod, anchor: 'kind:id'}")
    for departure in design.get("departures") or []:
        needed = _FIELDS.get(str(departure.get("kind"))) if isinstance(departure, dict) else None
        if needed is None:
            raise CompositionError(f"a departure's kind is one of {', '.join(_FIELDS)}")
        if any(not departure.get(key) and not (key == "replace" and departure.get(key) == "") for key in (*needed, "why")):
            raise CompositionError(f"a {departure['kind']} departure needs {', '.join((*needed, 'why'))}")
        problem = _shape_problem(departure)
        if problem:
            raise CompositionError(f"a {departure['kind']} departure: {problem}")
    return design


def _shape_problem(departure: dict) -> str | None:
    lists = [name for name in ("hulls", "weapons", "wings") if name in departure]
    if any(not isinstance(departure[n], list) or not all(isinstance(i, str) and i for i in departure[n]) for n in lists):
        return "hulls, weapons and wings are lists of ids"
    if departure["kind"] == "faction-fields":
        roles = departure["roles"]
        if not isinstance(roles, dict) or not all(isinstance(v, dict) and v for v in roles.values()) or not all(
                type(w) in (int, float) and 0 < w < 1000 for v in roles.values() for w in v.values()):
            return "roles is {role: {variant: a weight above 0}}"
    texts = [key for key in _FIELDS[departure["kind"]] if key not in ("hulls", "roles", "expect")]
    return next((f"{key} is a string" for key in (*texts, "why") if not isinstance(departure[key], str)), None)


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


def _join_table(source: Path, target: Path, relative: str) -> None:
    from bridgeforge.genome.insertion import InsertionError, add_row

    text, held = _rows(target)
    key = table_key(relative)
    ids = {row.get(key) for row in held}
    for row in _rows(source)[1]:
        if row.get(key) in ids:
            raise CompositionError(f"two donors have a row {row.get(key)} in {relative}")
        try:
            text = add_row(text, row, relative)
        except InsertionError as exc:
            raise CompositionError(f"{relative}: {exc}") from exc
    atomic_write_text(target, text, newline="")


def _join(part: Path, dest: Path, partial: set[str]) -> None:
    """Copy one part into the joined mod. `partial`: files the genes hold only a row or a key of, which are joined by content."""
    present = {p.relative_to(dest).as_posix().lower(): p for p in sorted(dest.rglob("*")) if p.is_file()}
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


def _needs_as_donor(donor_root: Path, needs: list[str]) -> list[dict]:
    """The donor parts a gene needs, hashed in its donor: two donors' styles of one name with different fields read as one style neither
    has (106.3)."""
    from bridgeforge.genome.bank import member_bytes

    rows = []
    for path in needs:
        what = "json-entry" if member_file(path) != path else "file"
        with _naming(f"reading {path}"):
            rows.append({"what": what, "path": path, "sha256": hashlib.sha256(member_bytes(donor_root, what, path)).hexdigest()})
    return rows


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
    from bridgeforge.scan.scanner import _load_lenient_json_file

    flown = [_load_lenient_json_file(p) for p in sorted((mod / "data" / "variants").rglob("*.variant"))]
    if hull not in [v.get("hullId") for v in flown if isinstance(v, dict) and v.get("variantId") == departure["variant"]]:
        raise CompositionError(f"{departure['variant']} is not a variant of {hull}")
    path = _hull_file(mod, hull)
    with _naming(path.relative_to(mod).as_posix()):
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


def _field(mod: Path, departure: dict, provided: set[str], core: Path, touched: set[str]) -> list[str]:
    """A vanilla faction knows the hulls and weapons, and ship roles offer the variants: both files merge into the game's own."""
    from bridgeforge.genome.campaign import _CampaignIndex
    from bridgeforge.scan.scanner import _load_lenient_json_file

    faction, weapons, wings = departure["faction"], departure.get("weapons") or [], departure.get("wings") or []
    relative = _CampaignIndex(core).factions.get(faction)  # by id: persean_league.faction is `persean`
    if relative is None:
        raise CompositionError(f"the game has no faction with the id {faction}")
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
    if (mod / relative).exists() or (mod / ROLES).exists() and ROLES not in touched:
        raise CompositionError(f"the composition has {relative} or {ROLES} already")
    # A second faction's variants join the first's; one variant with two weights is refused.
    merged_roles = _merge_json(_object(mod / ROLES) if (mod / ROLES).exists() else {}, departure["roles"], ROLES)
    patch: dict = {"knownShips": {"hulls": list(departure["hulls"])}}
    if weapons:
        patch["knownWeapons"] = {"weapons": list(weapons)}
    if wings:
        patch["knownFighters"] = {"fighters": list(wings)}
    for name, data in ((relative, patch), (ROLES, merged_roles)):
        (mod / name).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(mod / name, json.dumps(data, indent=2) + "\n", newline="")
    return [relative, ROLES]


def _depart(mod: Path, departure: dict, genes: list[dict], provided: set[str], core: Path, touched: set[str]) -> list[str]:
    from bridgeforge.genome.edit import EditError, apply_edit

    if departure["kind"] == "built-in-hull-mod":
        return _build_in(mod, departure, provided)
    if departure["kind"] == "faction-fields":
        return _field(mod, departure, provided, core, touched)
    try:
        return apply_edit(mod, departure, genes)
    except EditError as exc:
        raise CompositionError(str(exc)) from exc


def expression_checks(design: dict, genes: list[dict]) -> list[dict]:
    """What the game must show of the departures and their hulls (probe 0.3.9)."""
    from bridgeforge.genome.edit import edits_of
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
        elif departure["kind"] == "faction-fields":
            checks.append({"ref": f"fields:{departure['faction']}", "hulls": sorted(departure["hulls"]),
                           "weapons": sorted(departure.get("weapons") or []), "wings": sorted(departure.get("wings") or [])})
            hulls.update(departure["hulls"])
    for edit in edits_of(design):  # an edited hull mod is measured, built in or not
        ref, expected = edit["expect"]["ref"], edit["expect"]["cargo"]
        held = next((c for c in checks if c["ref"] == ref), None)
        if held is None:
            gene = next(g for g in genes if ref in g["provides"])
            held = {"ref": ref, "cargo": [c for c in _ids(gene["needs"]["vanilla"], "commodity") if c not in FLEET_CARGO]}
            checks.append(held)
        if "expect" in held:
            raise CompositionError(f"two edits expect something of {ref}; one is verified at a time")
        if set(expected) != set(held["cargo"]):
            raise CompositionError(f"the edit's expect names {', '.join(sorted(expected))}; {ref} works with {', '.join(held['cargo']) or 'no cargo'}: name each")
        held["expect"] = expected  # staged with the run, so what was promised is on record before it
    checks += [{"ref": f"hull:{hull}", "weapons": own_weapons} for hull in sorted(hulls)]
    return checks


def _own_checks(design: dict, genes: list[dict], checks: list[dict]) -> tuple[list[dict], list[str]]:
    """The checks of the design's genes no departure covers, and the anchors the probe cannot look at: neither may go unsaid."""
    from bridgeforge.genome.expression import _ids
    from bridgeforge.genome.expression import checks as gene_checks

    refs, made, unchecked = {check["ref"] for check in checks}, [], []
    flown = {v for d in design.get("departures") or [] if d["kind"] == "faction-fields" for vs in d["roles"].values() for v in vs}
    flown |= {d["variant"] for d in design.get("departures") or [] if d["kind"] == "built-in-hull-mod"}
    for anchor in dict.fromkeys(entry["anchor"] for entry in design["genes"]):
        gene = next(g for g in genes if anchor in g["anchors"])
        more, missed = gene_checks(gene)
        made += [check for check in more if check["ref"] not in refs]
        refs |= {check["ref"] for check in more}
        covered = refs | {f"variant:{v}" for v in flown & set(_ids(gene["provides"], "variant"))}
        unchecked += [ref for ref in missed if ref not in covered]
    return made, unchecked


def _tree(folder: Path) -> dict[str, str]:
    from bridgeforge.file_hash import sha256_file

    return {p.relative_to(folder).as_posix(): sha256_file(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def tree_identity(folder: Path) -> str:
    """One hash of every file of a mod, by path and content."""
    return hashlib.sha256(json.dumps(sorted(_tree(folder).items())).encode("utf-8")).hexdigest()


def _parts(design: dict, core: Path, work: Path, base: Path, quiet: bool,
           provider_roots: list[Path]) -> tuple[list[dict], list[tuple[Path, set[str], list[dict]]], set[str]]:
    """(every gene, [(its donor's part, the files the part holds only in part, the donor parts it needs)], the libraries that hold parts the genes miss)."""
    from bridgeforge.genome.gene_set import merge_members, set_identity, walk
    from bridgeforge.genome.isolation import from_libraries
    from bridgeforge.genome.proof import build_carrier
    from bridgeforge.vendor_plan import _mod_root

    by_mod: dict[Path, list[str]] = {}
    for entry in design["genes"]:
        by_mod.setdefault((base / entry["mod"]).resolve(), []).append(entry["anchor"])
    everything, parts, libraries = [], [], set()
    for number, (mod, anchors) in enumerate(by_mod.items(), 1):
        genes: dict[str, dict] = {}
        for anchor in anchors:
            with _naming(f"{anchor} of {mod}"):
                found, refused = walk(mod, anchor, core, quiet=quiet)
            if refused:
                raise CompositionError("; ".join(f"{a}: {why}" for a, why in sorted(refused.items())))
            genes.update(found)
        held = from_libraries(_mod_root(mod), list(genes.values()), provider_roots)
        libraries |= set(held.values())
        for anchor, gene in sorted(genes.items()):
            if gene["kind"] in _REFUSED_KINDS or gene["registrations"] or set(gene["unknowns"]["missing"]) - set(held):
                raise CompositionError(f"{anchor} needs code that registers it, or misses a part; composing it is not built")
        merged, conflicts = merge_members(genes)
        if conflicts:
            raise CompositionError("genes of one mod hold one path with different contents: " + ", ".join(c["path"] for c in conflicts))
        donor = sorted({d for g in genes.values() for d in g["needs"].get("donor") or []})
        carrier = {"identity": set_identity(genes), "anchors": anchors, "members": merged, "kind": "set", "registrations": [],
                   "needs": {"mods": sorted({m for g in genes.values() for m in g["needs"]["mods"]}), "donor": donor}}
        escaping = bad_paths(list(genes.values()))
        if escaping:
            raise CompositionError("; ".join(escaping[:4]))
        partial = {member_file(m["path"]) for m in merged if m["what"] != "file"} | {member_file(p) for p in donor if member_file(p) != p}
        _check_utf8(_mod_root(mod), {name for name in partial if not name.lower().endswith(".jar")})
        with _naming(f"copying the genes of {mod}"):
            build_carrier(_mod_root(mod), carrier, work / f"part-{number}", vanilla_core=core)
        parts.append((work / f"part-{number}", partial, _needs_as_donor(_mod_root(mod), donor)))
        everything += [genes[a] for a in sorted(genes)]
    return everything, parts, libraries


def change_line(departure: dict) -> str:
    what = departure.get("file") or departure.get("hull") or departure.get("faction")
    return f"  - {departure['kind']} ({what}): {' '.join(departure['why'].split())}"


def _write_info(design: dict, genes: list[dict], mod: Path, needs_mods: list[str]) -> str:
    """mod_info.json and the credits; the licence decision."""
    from bridgeforge.genome.insertion import _credit

    decision = "LOCAL_ONLY" if any(g["licence"]["decision"] != "RELEASABLE" for g in genes) else "RELEASABLE"
    builds = {g["build"].get("game_version") for g in genes}
    if len(builds) != 1:
        raise CompositionError(f"the genes are described on different builds: {', '.join(sorted(map(str, builds)))}")
    info = {"id": design["id"], "name": design["name"], "version": design["version"], "author": "BridgeForge composition; see the credits",
            "description": f"{design.get('description') or design['name']} Built from other authors' content for local, personal use; do not share.",
            "gameVersion": builds.pop(), "dependencies": [{"id": m} for m in needs_mods]}
    jars = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*.jar"))
    atomic_write_text(mod / "mod_info.json", json.dumps({**info, **({"jars": jars} if jars else {})}, indent=2) + "\n", newline="")
    for gene in genes:
        _credit(mod, gene)
    changes = [change_line(d) for d in design.get("departures") or []]
    if changes:
        credits = mod / CREDITS
        text = credits.read_text(encoding="utf-8").rstrip("\n")
        atomic_write_text(credits, f"{text}\n\n{CHANGES}\n" + "\n".join(changes) + "\n", newline="")
    return decision


def compose(design_path: Path, out: Path, vanilla_core: Path, *, provider_roots: list[Path] | None = None, quiet: bool = False,
            values: dict[str, str] | None = None) -> dict:
    """Build the design into `out` (a new folder). Raises CompositionError, leaving nothing, when it cannot be built."""
    from bridgeforge.genome import made_against
    from bridgeforge.genome.evidence import header
    from bridgeforge.genome.gene_set import SET_PROOF, _manifest_name
    from bridgeforge.genome.insertion import InsertionError
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.safeio import safe_rmtree

    design, out, core = read_design(design_path, values), Path(out).resolve(), Path(vanilla_core).resolve()
    donors = _donor_roots(design, Path(design_path).resolve().parent)
    problem = out_problem(out, core, donors)
    if problem:
        raise CompositionError(problem)
    if design["id"] in {(read_mod_info(donor) or {}).get("id") for donor in donors}:
        raise CompositionError(f"{design['id']} is a donor's id")
    out.mkdir(parents=True)
    work, mod = out / "work", out / "work" / "carrier"
    roots = [Path(p) for p in provider_roots or []]
    try:
        base = Path(design_path).resolve().parent
        genes, parts, libraries = _parts(design, core, work, base, quiet, roots)
        needs_mods = sorted({m for g in genes for m in g["needs"]["mods"]} | libraries)
        mod.mkdir()
        for part, partial, _needs in parts:
            _join(part, mod, partial)
            safe_rmtree(part, [work])
        clashes = vanilla_clashes(genes, core, mod)
        if clashes:
            raise CompositionError(f"vanilla already has {', '.join(clashes[:8])}")
        twice = inside_problems(mod)
        if twice:
            raise CompositionError("; ".join(twice[:8]))
        provided = {p for g in genes for p in g["provides"]}
        if len(provided) != sum(len(set(g["provides"])) for g in {g["identity"]: g for g in genes}.values()):
            owners: dict[str, set[str]] = {}
            for gene in genes:
                for ref in gene["provides"]:
                    owners.setdefault(ref, set()).add(gene["provenance"]["mod_id"])
            shared = sorted(ref for ref, mods in owners.items() if len(mods) > 1)
            if shared:
                raise CompositionError(f"two donors provide {', '.join(shared)}")
        changed = changed_members([*(m for g in genes for m in g["members"]), *(need for _part, _partial, needs in parts for need in needs)], mod)
        if changed:
            raise CompositionError(f"joined, these parts are not the donors' any more: {', '.join(changed[:8])}")
        decision = _write_info(design, genes, mod, needs_mods)
        before = _tree(mod)
        touched: set[str] = set()
        # Edits first: a passage of the authors' text, before the design's own additions, which so cannot be edited away.
        for departure in sorted(design.get("departures") or [], key=lambda d: d["kind"] != "edit"):
            touched.update(_depart(mod, departure, genes, provided, core, touched))
        after = _tree(mod)
        differ = {path for path in {*before, *after} if before.get(path) != after.get(path)}
        if differ != touched:
            raise CompositionError(f"the departures changed other files than they name: {', '.join(sorted(differ ^ touched))}")
        proof, inherited, undecided = prove(mod, genes, core, roots, donors, libraries)
        checks = expression_checks(design, genes)
        more, unchecked = _own_checks(design, genes, checks)
        verdict = "FAIL" if any(proof.values()) else "PASS"
        anchor = genes[0] if len(genes) == 1 else next(g for g in genes if g["anchors"][0] == design["genes"][0]["anchor"])
        record = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "design": {k: v for k, v in design.items() if k != "genes"}, "requested_genes": design["genes"],
                  "genes": [{"anchor": g["anchors"][0], "identity": g["identity"], "mod_id": g["provenance"]["mod_id"],
                             "mod_version": g["build"].get("mod_version"), "author": g["provenance"].get("author"),
                             "conditions": g["conditions"], "persistent_state": g["persistent_state"], "suspects": g["unknowns"]["suspects"]} for g in genes],
                  "tree": tree_identity(mod), "files": len(after), "departed_files": sorted(touched), "licence": decision,
                  "needs_mods": needs_mods, "expression_checks": [*checks, *more],
                  "expression_unchecked": unchecked, "inherited": inherited, "undecided": undecided, **proof, "verdict": verdict}
        atomic_write_text(out / RECORD, json.dumps(record, indent=2, ensure_ascii=False) + "\n", newline="")
        atomic_write_text(out / "gene.json", dumps(anchor), newline="")
        (out / "closure").mkdir()
        for number, gene in enumerate(genes, 1):
            atomic_write_text(out / "closure" / _manifest_name(number, gene["anchors"][0]), dumps(gene), newline="")
        evidence = {**header(SET_PROOF, anchor, root=mod, inputs=[("composed", path) for path in sorted(after)], verdict=verdict),
                    "half": "static", "composition": design["id"], "carried": [{"anchor": g["anchors"][0], "identity": g["identity"]} for g in genes],
                    made_against.FIELD: made_against.record(core, roots, needs_mods), "undecided": undecided, **proof}
        atomic_write_text(out / f"{SET_PROOF}.json", json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", newline="")
    except InsertionError as exc:  # a file of a donor or the core that cannot be read is a refusal
        safe_rmtree(out, [out.parent])
        raise CompositionError(str(exc)) from exc
    except BaseException:
        safe_rmtree(out, [out.parent])
        with _naming(f"composing {design['id']}"):
            raise
    return {**record, "out": str(out), "mod": str(mod)}


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("compose", help="build one new mod from several genes, of one or more mods, and the departures a design names "
                                                  "(94.G7); local use only, donors are only read")
    command.add_argument("design", type=Path, help="the design (JSON; see genome/compose.py); its mod paths are relative to it")
    command.add_argument("--out", type=Path, required=True, help="a new folder: work/carrier is the mod, composition.json the record")
    command.add_argument("--vanilla-core", type=Path, required=True)
    command.add_argument("--provider-root", type=Path, action="append", default=[], help="a mods/ folder holding the libraries the genes need (repeatable)")
    command.add_argument("--set", dest="values", action="append", default=[], metavar="NAME=VALUE", help="fill in a recipe's blank (repeatable; see genome/recipe.py)")
    command.add_argument("--quiet", action="store_true", help="no per-gene progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    from bridgeforge.genome.gene import GeneError
    from bridgeforge.genome.proof import ProofError
    from bridgeforge.genome.recipe import RecipeError, parse_values

    try:
        result = compose(args.design, args.out, args.vanilla_core, provider_roots=args.provider_root, quiet=args.quiet, values=parse_values(args.values))
    except (CompositionError, RecipeError, GeneError, ProofError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"composition {result['design']['id']}: {result['verdict']} (static); {len(result['genes'])} gene(s), {result['files']} file(s), {result['licence']}")
        for gene in result["genes"]:
            print(f"  {gene['anchor']} from {gene['mod_id']} {gene['mod_version'] or ''}")
        print(f"  departures: {', '.join(result['departed_files']) or 'none'}")
        if result["expression_unchecked"]:
            print(f"  the probe cannot check: {', '.join(result['expression_unchecked'])}")
        for name in ("undecided", "failures", "load_gaps", "unresolved_in_carrier", "dependencies_not_found"):
            for row in result[name][:10]:
                print(f"  {name}: {json.dumps(row, ensure_ascii=False)[:240]}")
        print(f"Next: bridgeforge gene boot stage {result['out']} carrier --queue <boot queue> --rig <rig>")
    return 0 if result["verdict"] == "PASS" else 1

"""`bridgeforge gene insert GENE --host MOD --out DIR`: one banked gene into a copy of a host mod (ROADMAP-3 94.G5, GD-5).

The host is only read. It is copied to a new folder, and the gene's members are written there from the bank's blobs: files, table
rows under the host's own header, and top-level JSON keys. Every other byte of the copy is the host's.

- *Qualified first (GD-5, guardrail 4):* the gene's carrier must have booted. `--carrier-boot` names the `gene boot evaluate`
  evidence; it must be a PASS about this gene, its inputs must still hash the same, and the core its run used must report the
  bank's build.
- *Refused, not guessed:* a gene that needs code edited (a registration), another gene, a shared donor part, a condition or saved
  state, or that has compiled classes; a mod the host does not declare; a member the host or vanilla already has; a table whose
  header lacks a column the row fills; a file that cannot be read exactly. Nothing is renamed or overwritten.
- *Proof:* the gene is described again from the copy. Its members must hash as banked and it must need the same ids, and the
  files that differ from the host must be exactly the ones written. Otherwise the copy is removed.
- *Not checked:* other mods enabled beside the host (`gene collisions` does that), and behaviour in the game.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import zipfile
from pathlib import Path

SCHEMA_VERSION = 1
CREDITS = "BRIDGEFORGE_CREDITS.txt"
_PLACED = ("file", "csv-row", "json-entry")
# What the lenient loader allows before a file's opening brace: blanks and whole-line comments.
_OPENING = re.compile(r"\A(?:\s|#[^\n]*(?:\n|\Z)|//[^\n]*(?:\n|\Z))*\{")


class InsertionError(ValueError):
    """The gene cannot be inserted into this host; nothing is left written."""


def choose(bank, query: str) -> dict:
    """The manifest of the one current gene `query` names (an anchor, or 8 or more characters of a manifest hash)."""
    from bridgeforge.genome.impact import _manifest, bank_genes

    found = bank_genes(bank, query)
    if not found:
        raise InsertionError(f"the bank {bank.root} holds no current gene {query!r}")
    if len(found) > 1:
        rows = [f"  {g['manifest'][:12]}  {g['anchor']}  " + "; ".join(f"{s.get('mod_version')} ({s.get('folder')}, {s.get('path')})"
                                                                     for s in g["sources"]) for g in found]
        raise InsertionError(f"{query} names {len(found)} genes; pass one manifest hash:\n" + "\n".join(rows))
    return _manifest(bank, found[0]["manifest"])


def unsupported(gene: dict) -> list[str]:
    """Why this gene cannot be placed by copying members alone."""
    needs = gene["needs"]
    parts = {"registrations": gene.get("registrations"), "conditions": gene.get("conditions"), "saved state": gene.get("persistent_state"),
             "other genes": needs.get("genes"), "shared donor parts": needs.get("donor"),
             "unresolved references": (gene.get("unknowns") or {}).get("missing")}
    reasons = [f"it has {name} ({len(value)})" for name, value in parts.items() if value]
    kinds = sorted({m["what"] for m in gene["members"]} - set(_PLACED))
    if kinds:
        reasons.append(f"it has members of kind {', '.join(kinds)}")
    nested = [m["path"] for m in gene["members"] if m["what"] == "json-entry" and m["path"].partition("#")[2].count("/") != 1]
    if nested:
        reasons.append(f"it sets nested JSON keys ({', '.join(nested[:3])})")
    return reasons


def check_carrier_boot(evidence_file: Path, gene: dict, build: str) -> dict:
    """The boot evidence, refused unless it is a passing carrier boot of this gene on `build`."""
    from bridgeforge.game_version import core_game_version
    from bridgeforge.genome.evidence import check

    evidence_file = Path(evidence_file)
    try:
        made = json.loads(evidence_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InsertionError(f"{evidence_file} is not readable evidence: {exc}") from exc
    if not isinstance(made, dict):
        raise InsertionError(f"{evidence_file} is not gene evidence")
    problems = check(made, gene, evidence_file.parent)
    if not problems and (made.get("kind"), made.get("boot_half"), made.get("verdict")) != ("gene-boot", "carrier", "PASS"):
        problems = [f"it is {made.get('kind')} {made.get('boot_half')} {made.get('verdict')}, not a passing carrier boot"]
    if problems:
        raise InsertionError(f"{evidence_file.name} does not qualify this gene's carrier: " + "; ".join(problems))
    manifest = next((row["path"] for row in made["inputs"] if row["role"] == "boot-manifest"), None)
    core = json.loads((evidence_file.parent / manifest).read_text(encoding="utf-8")).get("rig_core") if manifest else None
    booted = core_game_version(Path(core)) if core else None
    if booted != build:
        raise InsertionError(f"{evidence_file.name}: the carrier booted on {booted or 'a core that no longer reports its build'}, "
                             f"the bank is on {build}; boot the carrier on {build}")
    return {"file": evidence_file.name, "test_id": made.get("test_id"), "build": booted}


def _folded(root: Path) -> dict[str, str]:
    """{path in lower case: the path as the folder has it}: the game's file reads on Windows ignore case."""
    return {rel.lower(): rel for path in sorted(root.rglob("*")) if path.is_file() for rel in [path.relative_to(root).as_posix()]}


def _jar_entries(root: Path, files: dict[str, str]) -> set[str]:
    entries: set[str] = set()
    for lowered, rel in files.items():
        if lowered.endswith(".jar"):
            try:
                with zipfile.ZipFile(root / rel) as jar:
                    entries.update(jar.namelist())
            except (OSError, zipfile.BadZipFile) as exc:
                raise InsertionError(f"{rel} cannot be read, so its classes cannot be compared: {exc}") from exc
    return entries


def _json_object(path: Path) -> dict:
    from bridgeforge.scan.scan_json import _parse_json

    try:
        data, _ = _parse_json(path.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
        raise InsertionError(f"{path.name} cannot be read as JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InsertionError(f"{path.name} is not a JSON object")
    return data


def _table_ids(path: Path, key: str) -> set[str]:
    """Every value of the key column, commented rows included: a second row of a commented id would still confuse a reader."""
    from bridgeforge import game_csv

    try:
        found = [cells for cells, *_ in game_csv.records(path.read_text(encoding="utf-8-sig"))]
    except (ValueError, csv.Error) as exc:
        raise InsertionError(f"{path.name} cannot be read as a table: {exc}") from exc
    header = [cell.strip() for cell in found[0]] if found else []
    if key not in header:
        raise InsertionError(f"{path.name} has no {key} column")
    column = header.index(key)
    return {row[column].strip() for row in found[1:] if len(row) > column}


def _row_key(table: str) -> str:
    from bridgeforge.genome.gene import TABLE_KEYS

    return TABLE_KEYS.get(table, "id")


def occupied(root: Path, members: list[dict], *, jars: bool) -> list[str]:
    """The members `root` (the host or vanilla) already has: the same file, row, JSON key or, with `jars`, compiled class."""
    files = _folded(root)
    classes = _jar_entries(root, files) if jars else set()
    hits = []
    for member in members:
        path = member["path"]
        if member["what"] == "file":
            held = path.lower() in files or (path.endswith(".java") and path.removesuffix(".java") + ".class" in classes)
        elif member["what"] == "csv-row":
            table, _, ident = path.partition(" [")
            there = files.get(table.lower())
            held = there is not None and ident.removesuffix("]") in _table_ids(root / there, _row_key(table))
        else:
            file, _, pointer = path.partition("#")
            there = files.get(file.lower())
            held = there is not None and _key(pointer) in _json_object(root / there)
        if held:
            hits.append(path)
    return hits


def _key(pointer: str) -> str:
    from bridgeforge.genome.proof import pointer_tokens

    return pointer_tokens(pointer)[0]


def add_row(text: str, cells: dict[str, str], label: str) -> str:
    """`text` with one row appended under its own header."""
    header = [cell.strip() for cell in next(csv.reader(io.StringIO(text, newline="")), [])]
    unplaced = sorted(column for column in cells if header.count(column) != 1)
    if unplaced:
        raise InsertionError(f"{label}: the host's table has no single column for {', '.join(unplaced)}")
    newline = "\r\n" if "\r\n" in text else "\n"
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator=newline).writerow([cells.get(column, "") for column in header])
    return text + ("" if text.endswith(("\n", "\r")) else newline) + out.getvalue()


def add_keys(text: str, values: dict[str, object], label: str) -> str:
    """`text`, a JSON object with the game's leniences, with `values` added right after its opening brace. The rest of the text,
    comments included, is kept as it is."""
    from bridgeforge.scan.scan_json import _parse_json

    opening = _OPENING.match(text)
    if opening is None:
        raise InsertionError(f"{label}: no opening brace found after its comments")
    before = _parse_json(text)[0]
    if not isinstance(before, dict):
        raise InsertionError(f"{label} is not a JSON object")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = [f"\t{json.dumps(key, ensure_ascii=False)}: {json.dumps(value, ensure_ascii=False)}" for key, value in values.items()]
    added = newline + f",{newline}".join(lines) + ("," if before else "") + newline
    made = text[:opening.end()] + added + text[opening.end():]
    after, _ = _parse_json(made)
    if after != {**before, **values}:
        raise InsertionError(f"{label}: adding keys to it would change what it says")
    return made


def _write(target: Path, text: str, *, bom: bool = False) -> None:
    from bridgeforge.safeio import atomic_write_bytes

    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(target, (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def _text_of(path: Path) -> tuple[str, bool]:
    data = path.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    try:
        return data[3 if bom else 0:].decode("utf-8"), bom
    except UnicodeDecodeError as exc:
        raise InsertionError(f"{path.name} is not UTF-8: {exc}") from exc


def _place(bank, gene: dict, copy: Path, core: Path) -> set[str]:
    """Write the gene's members into the copy; the relative paths written."""
    from bridgeforge.genome.impact import _blob, _inside
    from bridgeforge.safeio import atomic_write_bytes
    from bridgeforge.target_impact import _core_data

    files, written = _folded(copy), set()
    keys: dict[str, dict[str, object]] = {}
    for member in gene["members"]:
        path = member["path"]
        data = _blob(bank, member["sha256"])
        named = path if member["what"] == "file" else path.partition(" [" if member["what"] == "csv-row" else "#")[0]
        rel = files.get(named.lower(), named)
        if data is None or _inside(copy, rel) is None:
            raise InsertionError(f"{path}: its blob is missing or altered, or its path leaves the mod")
        if member["what"] == "file":
            (copy / rel).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(copy / rel, data)
        elif member["what"] == "csv-row":
            cells = json.loads(data)
            if (copy / rel).is_file():
                text, bom = _text_of(copy / rel)
            else:  # vanilla's own header, so that the game reads every column it knows
                header = _core_data(str(core))["headers"].get(named) or sorted(cells)
                text, bom = ",".join(header) + "\n", False
            _write(copy / rel, add_row(text, cells, rel), bom=bom)
            files[named.lower()] = rel
        else:
            keys.setdefault(rel, {})[_key(path.partition("#")[2])] = json.loads(data)
        written.add(rel)
    for rel, values in keys.items():
        text, bom = _text_of(copy / rel) if (copy / rel).is_file() else ("{\n}\n", False)
        _write(copy / rel, add_keys(text, values, rel), bom=bom)
    return written


def _credit(copy: Path, gene: dict) -> str:
    """The author's credit travels with the gene (GD-2). Returns the file written."""
    source = gene["provenance"]
    target = copy / _folded(copy).get(CREDITS.lower(), CREDITS)
    text, bom = _text_of(target) if target.is_file() else ("", False)
    title = f"Content from {source.get('mod_name') or source.get('mod_id')}"
    note = (f"{title}\n{'-' * len(title)}\n{gene['anchors'][0]} was made by {source.get('author') or 'an author the mod does not name'} "
            f"for {source.get('mod_name') or source.get('mod_id')} {(gene.get('build') or {}).get('mod_version') or ''}".rstrip()
            + ", and was added here by BridgeForge for local, personal use.\n")
    _write(target, text + ("" if not text else "\n" if text.endswith("\n") else "\n\n") + note, bom=bom)
    return target.relative_to(copy).as_posix()


def differences(host: Path, copy: Path) -> set[str]:
    """The files whose bytes differ between the two folders, or that only one of them has."""
    from bridgeforge.file_hash import sha256_file

    trees = [{p.relative_to(root).as_posix(): sha256_file(p) for p in root.rglob("*") if p.is_file()} for root in (host, copy)]
    return {rel for rel in {*trees[0], *trees[1]} if trees[0].get(rel) != trees[1].get(rel)}


def _prove(gene: dict, host: Path, copy: Path, core: Path, written: set[str]) -> None:
    from bridgeforge.genome.gene import GeneError, describe
    from bridgeforge.vendor_plan import VendorPlanError

    stray = differences(host, copy) ^ written
    if stray:
        raise InsertionError(f"the copy does not differ from the host exactly where it was written: {', '.join(sorted(stray)[:5])}")
    try:
        made = describe(copy, gene["anchors"][0], vanilla_core=core)
    except (GeneError, VendorPlanError) as exc:
        raise InsertionError(f"the gene cannot be described from the copy: {exc}") from exc
    want, got = ({(m["what"], m["path"].lower()): m["sha256"] for m in g["members"]} for g in (gene, made))
    changed = sorted(path for what, path in {*want, *got} if want.get((what, path)) != got.get((what, path)))
    if changed:
        raise InsertionError(f"in the copy the gene is not the banked one: {', '.join(changed[:5])}")
    # `needs.mods` is left out: describe keeps every declared dependency it does not know as a library, so in the copy it names
    # the host's own (Tritachyon, 2026-12-23). `_check_host` has already compared the gene's with what the host declares.
    want_needs, got_needs = ({k: v for k, v in g["needs"].items() if k != "mods"} for g in (gene, made))
    if got_needs != want_needs:
        raise InsertionError(f"in the copy the gene needs {got_needs}, banked {want_needs}")


def _check_host(host: Path, gene: dict, core: Path, policy_path: Path | None) -> dict:
    """The host's mod_info; refused when the host lacks a mod the gene needs, may not hold it, or already has part of it."""
    from bridgeforge.licence_ledger import licence_allows, member_file
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.move_machine import is_link

    info = read_mod_info(host) if (host / "mod_info.json").is_file() else None
    if not info:
        raise InsertionError(f"{host} is not a mod folder (no readable mod_info.json)")
    linked = next((p for p in [host, *host.rglob("*")] if is_link(p)), None)
    if linked is not None:
        raise InsertionError(f"{linked} is a link; a copy could not be told from what it leads to")
    declared = {d.get("id") for d in info.get("dependencies") or [] if isinstance(d, dict)} | {info.get("id")}
    absent = sorted(set(gene["needs"].get("mods") or []) - declared)
    if absent:
        raise InsertionError(f"the gene needs {', '.join(absent)}, which the host does not declare")
    source = gene["provenance"]
    verdict = licence_allows(source.get("mod_id"), source.get("mod_name"), "vendor", target=host, policy_path=policy_path,
                             paths=[member_file(m["path"]) for m in gene["members"]])
    if not verdict["allowed"]:
        raise InsertionError(str(verdict["reason"]))
    for root, name, jars in ((host, "the host", True), (core, "vanilla", False)):
        hits = occupied(root, gene["members"], jars=jars)
        if hits:
            raise InsertionError(f"{name} already has {', '.join(hits)}")
    return {"id": info.get("id"), "version": info.get("version"), "licence": verdict["reason"],
            "must_stay_local_only": bool(verdict.get("must_stay_local_only"))}


def insert(query: str, host: Path, out: Path, vanilla_core: Path, carrier_boot: Path, *, bank_folder: Path | None = None,
           policy_path: Path | None = None) -> dict:
    """Copy `host` to `out` with the banked gene in it, prove it, and return the report. On any refusal `out` does not exist."""
    from bridgeforge.genome.bank import Bank, checked_build
    from bridgeforge.safeio import safe_rmtree

    host, out, core = Path(host).resolve(), Path(out).resolve(), Path(vanilla_core).resolve()
    bank = Bank(bank_folder)
    build = checked_build(bank, core)
    gene = choose(bank, query)
    reasons = unsupported(gene)
    if reasons:
        raise InsertionError(f"{gene['anchors'][0]} cannot be inserted by copying its members: " + "; ".join(reasons))
    boot = check_carrier_boot(carrier_boot, gene, build)
    if out.exists() or any(out.is_relative_to(root) for root in (host, core, bank.root.resolve())):
        raise InsertionError(f"{out} exists, or lies inside the host, the core or the bank: name a new folder")
    held = _check_host(host, gene, core, policy_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = False
    try:
        shutil.copytree(host, out)
        written = _place(bank, gene, out, core)
        written.add(_credit(out, gene))
        _prove(gene, host, out, core, written)
        done = True
    finally:
        if not done and out.exists():
            safe_rmtree(out, [out.parent])
    return {"schema_version": SCHEMA_VERSION, "mode": "GENE_INSERT", "gene": gene["anchors"][0], "identity": gene["identity"],
            "build": build, "carrier_boot": boot, "host": held, "out": str(out), "written": sorted(written),
            "suspects": [s.get("path") for s in (gene.get("unknowns") or {}).get("suspects") or []],
            "not_checked": ["other mods enabled beside the host (gene collisions)", "behaviour in the game"]}


def render(result: dict) -> str:
    lines = [f"Inserted {result['gene']} into a copy of {result['host']['id']}: {result['out']}",
             f"- carrier boot: {result['carrier_boot']['test_id']} on {result['carrier_boot']['build']}",
             "- written: " + ", ".join(result["written"]),
             "- proved: the gene described from the copy is the banked one, and no other file differs from the host"]
    if result["suspects"]:
        lines.append(f"- the donor also mentions this gene in: {', '.join(result['suspects'])} (not carried)")
    if result["host"]["must_stay_local_only"]:
        lines.append(f"- LOCAL ONLY: {result['host']['licence']}")
    return "\n".join([*lines, "- not checked: " + "; ".join(result["not_checked"])]) + "\n"


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("insert", help="insert one banked gene into a new copy of a host mod (94.G5): files, table rows and "
                                                 "top-level JSON keys; refuses anything already taken; the host is only read")
    command.add_argument("gene", help="an anchor (kind:id) or 8 or more characters of a manifest hash")
    command.add_argument("--host", type=Path, required=True, help="the host mod's folder (the one holding mod_info.json); only read")
    command.add_argument("--out", type=Path, required=True, help="the new folder for the copy; must not exist")
    command.add_argument("--vanilla-core", type=Path, required=True, help="starsector-core of the bank's build")
    command.add_argument("--carrier-boot", type=Path, required=True,
                         help="the passing boot-carrier-<run>.json `gene boot evaluate` wrote for this gene on that build")
    command.add_argument("--bank", type=Path, help="the bank folder (default: the data root's Genes/)")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    from bridgeforge.genome.bank import BankError

    try:
        result = insert(args.gene, args.host, args.out, args.vanilla_core, args.carrier_boot, bank_folder=args.bank)
    except (InsertionError, BankError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="\n" if args.json else "")
    return 0


__all__ = ["InsertionError", "add_keys", "add_parser", "add_row", "check_carrier_boot", "choose", "differences", "insert", "occupied",
           "render", "run_cli", "unsupported"]

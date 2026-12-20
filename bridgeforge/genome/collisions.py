"""94.G5, first collision slice (moved from 94.G3 slice 3c, owner 2026-11-27): a read-only join of Mod Atlas facts to
banked genes, so an insertion sees its id collisions with a host before anything is written.

For each banked gene the anchor names (`impact.bank_genes`: every current record's distinct manifest), the ids are the
manifest's `provides` (the anchor and its closure ids, computed by describe) and its `data/config/settings.json` json-entry
members. A top-level key is joined (a host that sets it too replaces one of the two values); a nested pointer, such as
`/graphics/ships/x` or `/plugins/x`, is listed as not checked: the atlas indexes settings by top-level key only, and every
mod with a `graphics` or `plugins` block "sets" that key, so joining on it found 148 mods for each pilot that has one (the
first run over the bank, 2026-12-19). Each id is looked up with
the atlas's own `atlas id` query (`atlas_report.id_data`), which returns only each mod's latest indexed version, and each
row is labelled:
- *defines*: another mod defines, overrides, patches or sets the same id of the same kind; one of the two wins at load;
- *uses*: another mod reads, mutates or references it; inserting the gene changes what that mod finds;
- *cross-kind*: the same text as an id of another kind; listed apart, not counted as a collision.
Kinds the atlas does not index (`combat-plugin`, `star-system`, `custom-start`, a nested settings pointer) are reported as not
checked, never as clean.

Read-only on both sides: the atlas is opened with SQLite's `mode=ro` (atlas.connect creates its folder and runs the schema
script, which on an older atlas adds tables), and the bank is only read. Atlas rows hold mod paths and modification times;
neither is written anywhere, and the report omits the atlas's `mods.path`.
Limit: ids only. Classes, shadowed files and duplicate registrations are later G5 checks.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

REPORT_SCHEMA_VERSION = 1
ATLAS_KIND = {"shipsystem": "system"}  # a gene kind the atlas names otherwise (atlas_data: ship_systems.csv -> system)
SETTING_KIND = "setting"
SETTING_PATH_KIND = "setting-path"  # a nested settings.json pointer: the atlas has facts for top-level keys only
UNCHECKED_KINDS = ("combat-plugin", "star-system", "custom-start", SETTING_PATH_KIND)  # no atlas fact kind holds these ids
DEFINING = frozenset({"defines", "overrides", "patches", "sets"})


class CollisionError(Exception):
    """The bank or the atlas cannot answer: missing, unreadable, or no current gene matches."""


def open_atlas(db: Path) -> sqlite3.Connection:
    """A read-only connection to an atlas file; never creates, migrates or journals it."""
    db = Path(db)
    if not db.is_file():
        raise CollisionError(f"no atlas at {db}; run `bridgeforge atlas build` first")
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _atlas_kinds(kind: str) -> frozenset[str]:
    """The atlas fact kinds that name the same thing as a gene id of `kind` (a hull's `.ship` file is `hull-file`, a settings
    list `setting-list`)."""
    base = ATLAS_KIND.get(kind, kind)
    return frozenset({base, f"{base}-file", f"{base}-list"})


def gene_ids(manifest: dict) -> list[str]:
    """`kind:id` for every id of a gene: its `provides` and its settings.json keys (`setting:key` for a top-level key,
    `setting-path:/a/b` for a nested pointer)."""
    from bridgeforge.genome.closure import SETTINGS_FILE
    from bridgeforge.genome.proof import pointer_tokens

    ids = {str(item) for item in manifest.get("provides") or [] if ":" in str(item)}
    for member in manifest.get("members") or []:
        file, _, ptr = str(member.get("path") or "").partition("#")
        if member.get("what") == "json-entry" and file == SETTINGS_FILE and ptr.startswith("/"):
            tokens = pointer_tokens(ptr)
            ids.add(f"{SETTING_KIND}:{tokens[0]}" if len(tokens) == 1 else f"{SETTING_PATH_KIND}:{ptr}")
    return sorted(ids)


def _bank_side(bank, gene: str) -> tuple[list[dict], list[str], set[str]]:
    from bridgeforge.genome.bank import BankError
    from bridgeforge.genome.bank_reports import _manifest
    from bridgeforge.genome.impact import bank_genes

    chosen = bank_genes(bank, only=gene)
    if not chosen:
        raise CollisionError(f"no current record in {bank.root} has the anchor or manifest {gene!r} (`gene bank list`)")
    ids: set[str] = set()
    try:
        for entry in chosen:
            ids.update(gene_ids(_manifest(bank, entry)))
    except BankError as exc:
        raise CollisionError(str(exc)) from exc
    donors = {s["mod_id"] for entry in chosen for s in entry["sources"] if isinstance(s.get("mod_id"), str)}
    genes = [{"manifest": e["manifest"], "anchor": e["anchor"], "records": len(e["records"]),
              "sources": [{k: s.get(k) for k in ("mod_id", "mod_version", "folder")} for s in e["sources"]]} for e in chosen]
    return genes, sorted(ids), donors


def _classify(kind: str, mods: dict[str, list[dict]]) -> tuple[list[dict], list[dict]]:
    same, cross = [], []
    family = _atlas_kinds(kind)
    for mod, rows in sorted(mods.items()):
        mine = [r for r in rows if r["kind"] in family]
        other = [r for r in rows if r["kind"] not in family]
        if mine:
            relation = "defines" if any(r["action"] in DEFINING for r in mine) else "uses"
            same.append({"mod": mod, "relation": relation, "rows": mine})
        if other:
            cross.append({"mod": mod, "rows": other})
    return same, cross


def collisions(gene: str, *, db: Path, bank: Path | None = None, host: str | None = None) -> dict:
    """The id collisions of the banked gene `gene` (an anchor, or 8 or more characters of a manifest hash) with `host`, or
    with every indexed mod but the gene's own when no host is named."""
    from bridgeforge.atlas.atlas import AtlasError, resolve_mods
    from bridgeforge.atlas.atlas_report import id_data
    from bridgeforge.genome.bank import Bank
    from bridgeforge.genome.bank_reports import _root_text

    target = Bank(bank)
    if not (target.root / "ROOT").is_file():
        raise CollisionError(f"no gene bank at {target.root} (no ROOT); pass --bank")
    genes, ids, donors = _bank_side(target, gene)
    conn = open_atlas(db)
    try:
        try:
            hosts = resolve_mods(conn, [host]) if host else []
        except AtlasError as exc:
            raise CollisionError(str(exc)) from exc
        keep = {h["id"] for h in hosts}
        rows = []
        for ident in ids:
            kind, _, name = ident.partition(":")
            if kind in UNCHECKED_KINDS:
                rows.append({"id": ident, "checked": False, "collisions": [], "cross_kind": []})
                continue
            mods = id_data(conn, name)["mods"]
            mods = {m: r for m, r in mods.items() if (m in keep if host else m not in donors)}
            same, cross = _classify(kind, mods)
            rows.append({"id": ident, "checked": True, "collisions": same, "cross_kind": cross})
    finally:
        conn.close()
    return {"schema_version": REPORT_SCHEMA_VERSION, "report": "gene-collisions", "gene": gene, "bank_root": _root_text(target),
            "genes": genes, "donor_mods": sorted(donors),
            "hosts": [{k: h[k] for k in ("id", "version", "name")} for h in hosts], "ids": rows, "counts": _counts(rows)}


def _counts(rows: list[dict]) -> dict:
    relations = [c["relation"] for r in rows for c in r["collisions"]]
    return {"ids": len(rows), "not_checked": sum(not r["checked"] for r in rows),
            "colliding_ids": sum(bool(r["collisions"]) for r in rows),
            "defines": relations.count("defines"), "uses": relations.count("uses"),
            "cross_kind": sum(len(r["cross_kind"]) for r in rows)}


def render(report: dict) -> str:
    counts = report["counts"]
    identities = ", ".join(g["manifest"][:8] for g in report["genes"])
    hosts = ", ".join(f"{h['name']} ({h['id']} {h['version']})" for h in report["hosts"]) or \
        f"every indexed mod but the donor ({', '.join(report['donor_mods']) or 'no mod id'})"
    lines = [f"gene {report['gene']}: {len(report['genes'])} banked manifest(s) ({identities}); bank ROOT "
             f"{(report['bank_root'] or 'missing')[:16]}",
             f"host: {hosts}",
             f"{counts['ids']} id(s), {counts['not_checked']} not checked (the atlas has no kind for "
             f"{', '.join(UNCHECKED_KINDS)})"]
    for row in report["ids"]:
        if not row["checked"]:
            lines.append(f"  {row['id']}  NOT CHECKED")
        for hit in row["collisions"]:
            first = hit["rows"][0]
            where = f"{first['file']}{':' + str(first['line']) if first['line'] else ''}"
            more = f" (+{len(hit['rows']) - 1} more)" if len(hit["rows"]) > 1 else ""
            lines.append(f"  {row['id']}  {hit['relation'].upper()}  {hit['mod']}: {first['kind']} {first['action']} "
                         f"{where} ({first['confidence']}){more}")
        for hit in row["cross_kind"]:
            kinds = ", ".join(sorted({f"{r['kind']} {r['action']}" for r in hit["rows"]}))
            lines.append(f"  {row['id']}  cross-kind  {hit['mod']}: {kinds}")
    lines.append(f"{counts['colliding_ids']} id(s) collide: {counts['defines']} defined and {counts['uses']} used by another "
                 f"mod; {counts['cross_kind']} cross-kind listing(s) apart")
    return "\n".join(lines)


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("collisions", help="id collisions of a banked gene (94.G5): for its anchor and every id in its "
                                                     "closure, the other mods the Mod Atlas says define, read or mutate that id; "
                                                     "read-only on the bank and the atlas")
    command.add_argument("gene", help="the gene's anchor (kind:id) or manifest hash (8 or more characters)")
    command.add_argument("--host", help="only this indexed mod (id, name, folder or acronym, as `atlas show` takes); default: "
                                        "every indexed mod but the gene's own")
    command.add_argument("--bank", type=Path, help="the bank folder (default: the data root's Genes/)")
    command.add_argument("--db", type=Path, help="the atlas file (default: the data root's reports/atlas.sqlite)")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    from bridgeforge.atlas.atlas import DEFAULT_DB
    from bridgeforge.paths import data_root

    try:
        report = collisions(args.gene, db=args.db or data_root() / DEFAULT_DB, bank=args.bank, host=args.host)
    except (CollisionError, sqlite3.Error, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))
    return 1 if report["counts"]["colliding_ids"] else 0

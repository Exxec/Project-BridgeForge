"""94.G5, first collision slice (moved from 94.G3 slice 3c, owner 2026-11-27): a read-only join of Mod Atlas facts to
banked genes, so an insertion sees its id collisions with a host before anything is written.

For each banked gene the anchor names (`impact.bank_genes`: every current record's distinct manifest), the ids are the
manifest's `provides` (the anchor and its closure ids, computed by describe) and its `data/config/settings.json` json-entry
members. A top-level key is joined (a host that sets it too replaces one of the two values). Joining a nested pointer on
its top-level key found 148 mods for each pilot that has one (every mod with a `graphics` or `plugins` block "sets" it; the
first run over the bank, 2026-12-19), so slice 2 (2026-12-19) joins it on its full pointer, the atlas's `setting-path`
facts (`atlas/atlas_registrations.py`), where the atlas indexes that shape (`/plugins/<key>`, `/graphics/<category>/<key>`).
Slice 2 also joins the anchors slice 1 could not, by what registers them: `combat-plugin:<key>` as `/plugins/<key>` (so a
host registering the same key shows on the anchor's row and on its `setting-path` member's row), `star-system:<name>` as
the name a generator passes to `createStarSystem`, `custom-start:<id>` as an id of Nexerelin's `customStarts.json`. These
kinds count as checked only when every mod in scope was indexed with them (each carries the atlas's `atlas-index` marker);
against an older atlas they are not checked, with a "rebuild" reason. A `star-system` id is also not checked when a mod in
scope may create a system under a name the scan cannot read (a star-system `<dynamic>` fact, or an unreadable jar); the
hits among the other mods are still listed (review 2026-12-19: such a host read as clean). Each id is looked up with
the atlas's own `atlas id` query (`atlas_report.id_data`), which returns only each mod's latest indexed version, and each
row is labelled:
- *defines*: another mod defines, overrides, patches or sets the same id of the same kind; one of the two wins at load;
- *uses*: another mod reads, mutates or references it; inserting the gene changes what that mod finds;
- *cross-kind*: the same text as an id of another kind; listed apart, not counted as a collision.
Only kinds the atlas indexes are joined (`atlas_data.DATA_KINDS`, top-level settings keys and the registration kinds above,
under the atlas's names); every other kind (`entity-type`, `terrain-type`, a nested settings pointer of another shape) is
reported as not checked, with its reason, never as clean. An allowlist, not a list of exclusions: review 2026-12-19 found `special-item`
(atlas `special_item`) joined under the wrong name, so a planted collision read as cross-kind and the command exited 0.

Read-only on both sides: the atlas is opened with SQLite's `mode=ro` (atlas.connect creates its folder and runs the schema
script, which on an older atlas adds tables), and the bank is only read. Atlas rows hold mod paths and modification times;
neither is written anywhere, and the report omits the atlas's `mods.path`.
Slice 3 (2026-12-20) adds one `class:<top-level binary name>` row per class the gene carries (`genome/class_collisions.py`),
against the other mods in scope and vanilla. Slice 4 (2026-12-22) adds one `file:<path>` row per file it carries
(`genome/file_collisions.py`), looked up in the hosts' own folders. Slice 5
(2026-12-22) adds one `entry:<file> [key]` or `entry:<file>#/<pointer>` row per shared-file entry the id join does not cover
(`genome/entry_collisions.py`).
106.3 (2026-12-29): the ids the gene's own spec files declare are joined too (a projectile has no anchor, so no `provides` names it);
vanilla is in every join, `--host` or not; and hull, variant and projectile rows are not checked while a mod in scope, or vanilla, was
indexed before variants and skins were read as the game lists them (no `spec-ids-1` marker): the hits found are still listed.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

EXIT_NOT_ALL_CHECKED = 3  # no collision found, but the atlas could not answer for every id (94.G5 slice 3 review)
# 2: registration kinds joined (slice 2); an unchecked row has a `reason`. 3: class rows (slice 3). 4: file rows (slice 4).
# 5: entry rows (slice 5). 6: spec files' ids, projectiles among them, and vanilla always (106.3)
REPORT_SCHEMA_VERSION = 6
# Gene kinds the atlas names otherwise (atlas_data.CSV_KINDS: ship_systems.csv -> system, special_items.csv -> special_item).
ATLAS_KIND = {"shipsystem": "system", "special-item": "special_item"}
SETTING_KIND = "setting"
SETTING_PATH_KIND = "setting-path"  # a nested settings.json pointer: the atlas has facts for top-level keys only
DEFINING = frozenset({"defines", "overrides", "patches", "sets"})
# Gene kinds joined through the atlas's registration facts: {gene kind: atlas kind}. combat-plugin's id becomes a pointer.
REGISTERED_KIND = {"combat-plugin": "setting-path", SETTING_PATH_KIND: "setting-path", "star-system": "star-system",
                   "custom-start": "custom-start"}
PROJECTILE_KIND = "projectile"  # no anchor and no table: only its .proj file names it
# The kind of the id a gene's spec file declares; the atlas facts for the three it reads from such files are marked `spec-ids-1`.
SPEC_FILE_KIND = {".ship": "hull", ".skin": "hull", ".wpn": "weapon", ".proj": PROJECTILE_KIND, ".variant": "variant", ".system": "shipsystem"}
CODE_FAMILY = frozenset({"class", "code"})  # what an unread jar or class leaves open: code creates the star systems
SPEC_KINDS = frozenset({"hull", "variant", PROJECTILE_KIND})
NO_VANILLA_IDS = "the atlas holds no vanilla core, so an id the game has cannot be found; rebuild it with the core"
NOT_INDEXED = "the atlas does not index this kind"
NOT_INDEXED_SHAPE = "the atlas indexes nested settings keys only under /plugins/<key> and /graphics/<category>/<key>"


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


def lookup(kind: str, name: str) -> tuple[str, frozenset[str]] | str:
    """(the atlas id, the atlas fact kinds naming the same thing) for a gene id, or why the atlas cannot answer for it. The
    kinds: a hull's `.ship` file is `hull-file`, a settings list `setting-list`."""
    from bridgeforge.atlas.atlas_data import DATA_KINDS
    from bridgeforge.atlas.atlas_registrations import indexed_setting_path, pointer_token
    from bridgeforge.genome.proof import pointer_tokens

    if kind in REGISTERED_KIND:
        if kind == SETTING_PATH_KIND and not (name.startswith("/") and indexed_setting_path(pointer_tokens(name))):
            return NOT_INDEXED_SHAPE
        ident = "/plugins/" + pointer_token(name) if kind == "combat-plugin" else name
        return ident, frozenset({REGISTERED_KIND[kind]})
    if kind == PROJECTILE_KIND:
        return name, frozenset({"projectile-file"})
    base = ATLAS_KIND.get(kind, kind)
    if base not in DATA_KINDS | {SETTING_KIND}:
        return NOT_INDEXED
    return name, frozenset({base, f"{base}-file", f"{base}-list"})


def _blind(conn: sqlite3.Connection, scope: list[dict]) -> list[str]:
    """The mods in scope that may create a star system under a name the atlas cannot read: a computed `createStarSystem`
    argument (a star-system `<dynamic>` fact). A jar or class it could not read is `_not_read`'s."""
    keys = {(m["id"], m["version"]) for m in scope}
    rows = conn.execute("SELECT DISTINCT mod, version FROM facts WHERE kind = 'star-system' AND id = '<dynamic>'")
    return sorted({r["mod"] for r in rows if (r["mod"], r["version"]) in keys})


def _named(mods: list[str], what: str) -> str:
    return f"{len(mods)} indexed mod(s) {what} ({', '.join(mods[:5])}{' ...' if len(mods) > 5 else ''})"


def _not_read(unread: dict[str, list[dict]], kinds: frozenset[str]) -> str | None:
    """Why an empty answer for these atlas kinds is no answer: the mods with a file that may hold one and could not be read (106.3)."""
    from bridgeforge.atlas.atlas_unread import file_list, open_for

    found = open_for(unread, kinds)
    if not found:
        return None
    named = "; ".join(f"{mod}: {file_list(files)}" for mod, files in list(found.items())[:5])
    return f"{len(found)} indexed mod(s) could not be read whole ({named}{'; ...' if len(found) > 5 else ''})"


def _unmarked(conn: sqlite3.Connection, scope: list[dict], marker: str | None = None) -> list[str]:
    """The mods in scope indexed before the registration facts existed (no `atlas-index` marker), or before the ones `marker`
    names: for them an empty answer means "not indexed", not "no such id"."""
    from bridgeforge.atlas.atlas_registrations import INDEX_MARKER_ID, INDEX_MARKER_KIND

    marked = {(r["mod"], r["version"]) for r in conn.execute("SELECT mod, version FROM facts WHERE kind = ? AND id = ?",
                                                              (INDEX_MARKER_KIND, marker or INDEX_MARKER_ID))}
    return sorted(m["id"] for m in scope if (m["id"], m["version"]) not in marked)


def gene_ids(manifest: dict) -> list[str]:
    """`kind:id` for every id of a gene: its `provides` and its settings.json keys (`setting:key` for a top-level key,
    `setting-path:/a/b` for a nested pointer)."""
    from bridgeforge.genome.closure import SETTINGS_FILE
    from bridgeforge.genome.proof import pointer_tokens

    provides, members = manifest.get("provides"), manifest.get("members")
    ids = {item for item in provides if isinstance(item, str) and ":" in item} if isinstance(provides, list) else set()
    for member in members if isinstance(members, list) else []:
        if not isinstance(member, dict):
            continue
        file, _, ptr = str(member.get("path") or "").partition("#")
        if member.get("what") == "json-entry" and file == SETTINGS_FILE and len(ptr) > 1 and ptr.startswith("/"):
            tokens = pointer_tokens(ptr)
            ids.add(f"{SETTING_KIND}:{tokens[0]}" if len(tokens) == 1 else f"{SETTING_PATH_KIND}:{ptr}")
    return sorted(ids)


def _declared(bank, members: list[dict]) -> tuple[set[str], list[str]]:
    """({`kind:id` the gene's own spec files declare}, the files whose id cannot be read from the bank)."""
    from bridgeforge.genome.impact import _blob
    from bridgeforge.genome.insertion import InsertionError, spec_ids

    ids: set[str] = set()
    unread = []
    for member in members:
        path = str(member.get("path") or "")
        if member.get("what") != "file" or Path(path).suffix.lower() not in SPEC_FILE_KIND:
            continue
        try:
            found = spec_ids(bank, [member]) if _blob(bank, str(member.get("sha256") or "")) is not None else {}
        except InsertionError:  # listed, not checked: the other rows still have an answer
            found = {}
        ids.update(f"{SPEC_FILE_KIND[suffix]}:{ident}" for suffix, ident in found.values())
        if not found:
            unread.append(path)
    return ids, sorted(set(unread))


def _donor_needs(manifest: dict) -> list[str]:
    needs = manifest.get("needs")
    donor = needs.get("donor") if isinstance(needs, dict) else None
    return [path for path in donor if isinstance(path, str)] if isinstance(donor, list) else []


def _bank_side(bank, gene: str) -> tuple[list[dict], list[str], set[str], list[dict], list[str]]:
    """(the genes, their ids, the donors' mod ids, every manifest's members, the donor paths a carrier copies with them)."""
    from bridgeforge.genome.bank import BankError
    from bridgeforge.genome.bank_reports import _manifest
    from bridgeforge.genome.impact import bank_genes

    try:
        chosen = bank_genes(bank, only=gene)
        ids: set[str] = set()
        members: list[dict] = []
        needs: list[str] = []
        for entry in chosen:
            manifest = _manifest(bank, entry)
            ids.update(gene_ids(manifest))
            members += [m for m in manifest.get("members") or [] if isinstance(m, dict)]
            needs += _donor_needs(manifest)
        sources = [[s if isinstance(s, dict) else {} for s in e["sources"]] for e in chosen]
    except BankError as exc:
        raise CollisionError(str(exc)) from exc
    except (KeyError, TypeError, AttributeError, ValueError) as exc:  # a hand-edited or damaged record or entries.json
        raise CollisionError(f"the bank at {bank.root} is malformed ({type(exc).__name__}: {exc}); run `gene bank verify`") from exc
    if not chosen:
        raise CollisionError(f"no current record in {bank.root} has the anchor or manifest {gene!r} (`gene bank list`)")
    donors = {s["mod_id"] for found in sources for s in found if isinstance(s.get("mod_id"), str)}
    genes = [{"manifest": e["manifest"], "anchor": e["anchor"], "records": len(e["records"]),
              "sources": [{k: s.get(k) for k in ("mod_id", "mod_version", "folder")} for s in found]}
             for e, found in zip(chosen, sources, strict=True)]
    return genes, sorted(ids), donors, members, needs


def _classify(family: frozenset[str], mods: dict[str, list[dict]]) -> tuple[list[dict], list[dict]]:
    same, cross = [], []
    for mod, rows in sorted(mods.items()):
        mine = [r for r in rows if r["kind"] in family]
        other = [r for r in rows if r["kind"] not in family]
        if mine:
            relation = "defines" if any(r["action"] in DEFINING for r in mine) else "uses"
            same.append({"mod": mod, "relation": relation, "rows": mine})
        if other:
            cross.append({"mod": mod, "rows": other})
    return same, cross


def _id_rows(conn: sqlite3.Connection, ids: list[str], unread: list[str], scope: list[dict], *, has_vanilla: bool, allowed,
             not_read: dict[str, list[dict]]) -> list[dict]:
    """One row per id. `scope`: the mods checked, vanilla among them; `allowed(mod)`: whether its facts count; `not_read`: what
    the atlas could not read of the scope (`atlas_unread.not_read`)."""
    from bridgeforge.atlas.atlas_registrations import SPEC_MARKER_ID
    from bridgeforge.atlas.atlas_report import id_data
    from bridgeforge.genome.class_collisions import NO_BLOB

    def unindexed(marker: str | None, what: str) -> str | None:
        mods = _unmarked(conn, scope, marker)
        return _named(mods, what) + "; rebuild the atlas" if mods else None

    stale = unindexed(None, "were indexed before these facts")
    old_specs = unindexed(SPEC_MARKER_ID, "were indexed before variants, skins and projectiles were read as the game lists them")
    blind = _blind(conn, scope)
    unreadable = _named(blind, "may create star systems under names the scan cannot read") if blind else None
    rows = [{"id": f"spec-file:{path}", "checked": False, "reason": NO_BLOB, "collisions": [], "cross_kind": []} for path in unread]
    for ident in ids:
        kind, _, name = ident.partition(":")
        found = lookup(kind, name)
        if isinstance(found, str) or (stale and kind in REGISTERED_KIND):
            rows.append({"id": ident, "checked": False, "reason": found if isinstance(found, str) else stale, "collisions": [], "cross_kind": []})
            continue
        atlas_id, family = found
        same, cross = _classify(family, {m: r for m, r in id_data(conn, atlas_id, not_read)["mods"].items() if allowed(m)})
        why = (None if has_vanilla else NO_VANILLA_IDS, unreadable if kind == "star-system" else None, old_specs if kind in SPEC_KINDS else None,
               _not_read(not_read, family | (CODE_FAMILY if kind == "star-system" else frozenset())))
        partial = "; ".join(w for w in why if w) or None  # the hits found are listed all the same
        rows.append({"id": ident, "checked": partial is None, "reason": partial, "collisions": same, "cross_kind": cross})
    return rows


def collisions(gene: str, *, db: Path, bank: Path | None = None, host: str | None = None) -> dict:
    """The id collisions of the banked gene `gene` (an anchor, or 8 or more characters of a manifest hash) with `host`, or
    with every indexed mod but the gene's own when no host is named; with vanilla in either case: a host always runs on it."""
    from bridgeforge.atlas.atlas import AtlasError, latest_mods, resolve_mods
    from bridgeforge.atlas.atlas_unread import not_read
    from bridgeforge.genome.bank import Bank
    from bridgeforge.genome.bank_reports import _root_text
    from bridgeforge.genome.class_collisions import class_rows, gene_classes, VANILLA
    from bridgeforge.genome.entry_collisions import entry_rows, gene_entries
    from bridgeforge.genome.file_collisions import file_rows, gene_files, Hosts

    target = Bank(bank)
    if not (target.root / "ROOT").is_file():
        raise CollisionError(f"no gene bank at {target.root} (no ROOT); pass --bank")
    genes, ids, donors, members, needs = _bank_side(target, gene)
    classes, unread = gene_classes(target.root, members)
    declared, unread_specs = _declared(target, members)
    ids = sorted({*ids, *declared})
    donor_without_id = any(not isinstance(s.get("mod_id"), str) for g in genes for s in g["sources"])
    conn = open_atlas(db)
    try:
        try:
            hosts = resolve_mods(conn, [host]) if host else []
        except AtlasError as exc:
            raise CollisionError(str(exc)) from exc
        keep = {h["id"] for h in hosts}
        scope = hosts if host else [m for m in latest_mods(conn) if m["id"] not in donors]
        core = next((m for m in latest_mods(conn) if m["id"] == VANILLA), None)
        full = scope + ([core] if core and all(m["id"] != VANILLA for m in scope) else [])

        def allowed(mod: str) -> bool:
            return mod == VANILLA or (mod in keep if host else mod not in donors)

        open_files = not_read(conn, full)  # once: every row asks it
        rows = _id_rows(conn, ids, unread_specs, full, has_vanilla=core is not None, allowed=allowed, not_read=open_files)
        rows += class_rows(conn, classes, unread, scope=scope, donor_without_id=donor_without_id, allowed=allowed, not_read=open_files)
        folders = Hosts(scope, core, donor_without_id=donor_without_id)
        rows += file_rows(gene_files(members, needs), folders) + entry_rows(
            gene_entries(members, needs, ids), folders, [Path(m["path"]) for m in latest_mods(conn) if m["id"] in donors])
    finally:
        conn.close()
    return {"schema_version": REPORT_SCHEMA_VERSION, "report": "gene-collisions", "gene": gene, "bank_root": _root_text(target),
            "genes": genes, "donor_mods": sorted(donors),
            "hosts": [{k: h[k] for k in ("id", "version", "name")} for h in hosts], "ids": rows, "counts": _counts(rows)}


def _counts(rows: list[dict]) -> dict:
    relations = [c["relation"] for r in rows for c in r["collisions"]]
    return {"ids": len(rows), "classes": sum(r["id"].startswith("class") for r in rows),
            "files": sum(r["id"].startswith("file:") for r in rows),
            "entries": sum(r["id"].startswith("entry:") for r in rows),
            "not_checked": sum(not r["checked"] for r in rows),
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
             f"{counts['ids']} id(s) ({counts['classes']} class name(s), {counts['files']} file(s), "
             f"{counts['entries']} shared-file entry(ies)), "
             f"{counts['not_checked']} not checked (nothing here can answer for them)"]
    for row in report["ids"]:
        if not row["checked"]:
            lines.append(f"  {row['id']}  NOT CHECKED ({row['reason']})")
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
                                                     "closure, the other mods the Mod Atlas says define, read or mutate that id, "
                                                     "for each class it carries, the mods and vanilla classes of the same "
                                                     "binary name, for each file, the mods and vanilla files at the "
                                                     "same path, and for each row or key it puts in a shared file, "
                                                     "the mods and vanilla copies holding the same one; read-only on the bank and the atlas. Exit 1: a collision; "
                                                     "3: none found, but some ids were not checked; 0: every id checked, "
                                                     "none collides")
    command.add_argument("gene", help="the gene's anchor (kind:id) or manifest hash (8 or more characters)")
    command.add_argument("--host", help="only this indexed mod and vanilla (id, name, folder or acronym, as `atlas show` takes); default: "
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
    counts = report["counts"]
    return 1 if counts["colliding_ids"] else EXIT_NOT_ALL_CHECKED if counts["not_checked"] else 0

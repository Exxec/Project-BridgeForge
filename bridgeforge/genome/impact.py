"""`bridgeforge gene impact OLD_CORE NEW_CORE`: target-impact at gene scope over the gene bank (ROADMAP-3 94.G4, BridgeForge
slice 1, owner 2026-12-18 with item 103's order: "a read-only RC7 -> RC10 report over the gene bank, needs no rig").

`target-impact` judges a whole mod. A gene is a slice of one: its manifest lists the members it carries (jar classes, loose
sources, CSV rows, files, JSON entries), and the bank holds exactly those bytes. Per gene this rebuilds a throwaway mod from
the bank's blobs alone (a jar per donor jar holding only the member classes, the member files, each table's member rows, the
member JSON entries) and runs `target_impact.mod_impact` on it, so the API diff, the data checks and the verdict are
target-impact's own. On top: `csv-column-removed` (REVIEW) when a column a gene's row fills is gone from the new core's table,
`csv-columns-added` (information) for the columns it added, `vanilla-need-removed` (REVIEW, 106.3) for each
`needs.vanilla` entry the new core lacks (`genome/vanilla_needs.py`), and the gated fixers that apply.

Read-only on the bank and both cores. The donor folders are never read: they may have changed since the gene was banked.
A gene whose blob is missing, does not hash to its manifest, or does not parse is UNREADABLE, never CLEAN, and so is a current
record or manifest that cannot be read (106.3: with its only record damaged the report read "0 genes" and exited 0). One progress line
per gene and a resumable checkpoint (house rule 2026-09-27). Limits: the bank holds no dependency jars, so a library class a
gene calls is not judged (as target-impact without providers), and a gene class whose superclass is a mod class outside the
gene is not judged for interface contracts.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path

from bridgeforge.genome.vanilla_needs import need_hits
from bridgeforge.progress import Checkpoint, report

SCHEMA_VERSION = 2  # 2: a gene's vanilla needs are judged (106.3)
CHECKPOINT_NAME = "GENE_IMPACT.partial.jsonl"
UNREADABLE = "UNREADABLE"
VERDICTS = ("BREAKS", "RELINK", "REVIEW", "CLEAN", UNREADABLE)
_WORST = {"CLEAN": 0, "REVIEW": 1, "RELINK": 2, "BREAKS": 3, UNREADABLE: 4}


class GeneImpactError(ValueError):
    """A core, bank or filter that cannot be used."""


def _manifest(bank, digest: str) -> dict:
    return json.loads((bank.root / "manifests" / digest[:2] / f"{digest}.json").read_text(encoding="utf-8"))


def bank_genes(bank, only: str | None = None) -> list[dict]:
    """One entry per distinct manifest among the bank's current records, with the sources holding it; `only` keeps the genes
    whose anchor is `only` or whose manifest hash starts with it (at least 8 characters)."""
    records, current = bank.records(), bank.current_ids()
    genes: dict[str, dict] = {}
    for rid in sorted(rid for rid in current & set(records) if _usable(records[rid])):
        record = records[rid]
        gene = genes.setdefault(record["manifest"], {"manifest": record["manifest"], "anchor": record["anchor"],
                                                     "kind": record["kind"], "builds": set(), "sources": [], "records": []})
        gene["builds"].add(str(record.get("build")))
        gene["sources"].append(record["source"])
        gene["records"].append(rid)
    chosen = [g for g in genes.values()
              if only is None or g["anchor"] == only or (len(only) >= 8 and g["manifest"].startswith(only))]
    for gene in chosen:
        gene["builds"] = sorted(gene["builds"])
        gene["sources"] = sorted(gene["sources"], key=lambda s: (s.get("path") or "", s.get("folder") or ""))
    return sorted(chosen, key=lambda g: (g["anchor"], g["manifest"]))


def _usable(record: dict) -> bool:
    return (all(isinstance(record.get(key), str) for key in ("manifest", "anchor", "kind")) and isinstance(record.get("source"), dict))


def _unreadable(base: dict, problems: list[str]) -> dict:
    return {**base, "verdict": UNREADABLE, "problems": problems, "linkage": [], "interfaces": [], "data": [], "sources": [],
            "fixers": [], "fixers_only": False}


def unreadable_records(bank, only: str | None = None) -> list[dict]:
    """A report entry for each current record that is gone, unreadable or malformed. It names the anchor of the entries.json row that
    holds it; the gene in it may be another of that row's set."""
    records, found = bank.records(), []
    for row in bank.entries():
        for rid in row.get("records") or []:
            if (rid in records and _usable(records[rid])) or (only is not None and row["anchor"] != only):
                continue
            base = {"gene": f"record {rid[:12]} (in the row of {row['anchor']})", "anchor": row["anchor"], "kind": row["anchor"].partition(":")[0],
                    "manifest": None, "record": rid, "builds": [str(row.get("build"))], "members": {},
                    "banked_from": [{"path": row["path"], "folder": row["folder"]}]}
            found.append(_unreadable(base, [f"records/{rid}.json is missing or cannot be read (`gene bank verify`)"]))
    return sorted({entry["record"]: entry for entry in found}.values(), key=lambda entry: entry["record"])


def _inside(root: Path, relative: str) -> Path | None:
    """`root / relative` when `relative` is a plain relative path that stays in `root`; None otherwise (member paths come
    from mods: untrusted)."""
    parts = relative.replace("\\", "/").split("/")
    if ":" in relative or any(part in ("", ".", "..") for part in parts):  # also "" (empty), "/abs" and "a//b"
        return None
    target = root.joinpath(*parts)
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return target


def _blob(bank, digest: str) -> bytes | None:
    path = bank.root / "blobs" / digest[:2] / digest
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return data if hashlib.sha256(data).hexdigest() == digest else None


def _set_pointer(data: dict, pointer: str, value: object) -> None:
    from bridgeforge.genome.proof import pointer_tokens

    tokens = pointer_tokens(pointer)
    for token in tokens[:-1]:
        data = data.setdefault(token, {}) if isinstance(data.get(token, {}), dict) else {}
    data[tokens[-1]] = value


class _Materialized:
    """The throwaway mod a gene is rebuilt into: what was written, and what could not be."""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.rows: dict[str, list[dict[str, str]]] = {}
        self.classes = 0
        self.files = 0


def _write_classes(folder: Path, classes: dict[str, dict[str, bytes]], built: _Materialized) -> list[str]:
    """One jar per donor jar holding only the gene's classes; returns the jars' relative paths. Only read back by Python
    (`linkage.jar_classes`), never loaded by the game, so zipfile is enough."""
    from bridgeforge.linkage import parse_class

    jars = []
    for jar, entries in sorted(classes.items()):
        target = _inside(folder, jar)
        if target is None or not jar.endswith(".jar"):
            built.problems.append(f"{jar}: not a jar path inside the mod")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w") as archive:
            for entry, data in sorted(entries.items()):
                if parse_class(data) is None:
                    built.problems.append(f"{jar}!{entry}: the class does not parse")
                    continue
                archive.writestr(entry, data)
                built.classes += 1
        jars.append(jar)
    return jars


def _write_rows(folder: Path, rows: dict[str, list[dict[str, str]]], old_core: Path) -> None:
    from bridgeforge.safeio import atomic_write_text
    from bridgeforge.target_impact import _core_data

    headers = _core_data(str(old_core))["headers"]
    for table, cells in sorted(rows.items()):
        keys = {key for row in cells for key in row}
        header = [c for c in headers.get(table, []) if c in keys]
        header += sorted(keys - set(header))
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([[row.get(column, "") for column in header] for row in cells])
        atomic_write_text(folder / table, out.getvalue(), newline="")


def materialize(bank, gene: dict, folder: Path, old_core: Path) -> tuple[_Materialized, list[str]]:
    """Rebuild the gene's members from the bank's blobs into `folder` as a minimal mod; return what was built and the jars."""
    from bridgeforge.safeio import atomic_write_bytes, atomic_write_json

    built = _Materialized()
    classes: dict[str, dict[str, bytes]] = {}
    entries: dict[str, dict] = {}
    for member in gene["members"]:
        what, path = member["what"], member["path"]
        data = _blob(bank, member["sha256"])
        if data is None:
            built.problems.append(f"{path}: its blob is missing or does not hash to the manifest")
            continue
        if what == "jar-class":
            from bridgeforge.zipsafe import javap_class_name

            jar, _, entry = path.partition("!")
            if javap_class_name(entry) is None:
                built.problems.append(f"{path}: not a plain class entry")
                continue
            classes.setdefault(jar, {})[entry] = data
        elif what == "csv-row":
            table = path.partition(" [")[0]
            if _inside(folder, table) is None:
                built.problems.append(f"{path}: not a table path inside the mod")
                continue
            built.rows.setdefault(table, []).append(json.loads(data))
        elif what == "json-entry":
            file, _, pointer = path.partition("#")
            _set_pointer(entries.setdefault(file, {}), pointer, json.loads(data))
        elif what == "file":
            target = _inside(folder, path)
            if target is None:
                built.problems.append(f"{path}: not a file path inside the mod")
                continue
            atomic_write_bytes(target, data)
            built.files += 1
        else:
            built.problems.append(f"{path}: no gene-impact form for a member of kind {what!r}")
    jars = _write_classes(folder, classes, built)
    _write_rows(folder, built.rows, old_core)
    for file, value in sorted(entries.items()):
        target = _inside(folder, file)
        if target is None:
            built.problems.append(f"{file}: not a file path inside the mod")
            continue
        if target.exists():  # the whole file is a member too: its bytes already hold these entries
            continue
        atomic_write_json(target, value)
    _write_mod_info(folder, gene, jars)
    return built, jars


def _write_mod_info(folder: Path, gene: dict, jars: list[str]) -> None:
    """The throwaway mod's mod_info: the donor's id and version, and the rebuilt jars."""
    from bridgeforge.safeio import atomic_write_json

    provenance = gene.get("provenance") or {}
    atomic_write_json(folder / "mod_info.json", {"id": provenance.get("mod_id") or "gene", "name": provenance.get("mod_name") or "gene",
                                                 "version": (gene.get("build") or {}).get("mod_version") or "0", "jars": jars})


def column_hits(rows: dict[str, list[dict[str, str]]], old_core: Path, new_core: Path) -> list[dict]:
    """Columns of a vanilla table that the gene's rows sit in, changed between the cores: a filled column the new core dropped
    (REVIEW: the game no longer reads that value) and the columns it added (information: the row reads them as blank)."""
    from bridgeforge.target_impact import _core_data

    old, new = _core_data(str(old_core))["headers"], _core_data(str(new_core))["headers"]
    hits = []
    for table, cells in sorted(rows.items()):
        if table not in old or table not in new:
            continue
        filled = {key for row in cells for key, value in row.items() if value}
        removed = [c for c in old[table] if c and c not in new[table] and c in filled]
        added = [c for c in new[table] if c and c not in old[table]]
        if removed:
            hits.append({"kind": "csv-column-removed", "detail": f"{table}: {', '.join(removed)}"})
        if added:
            hits.append({"kind": "csv-columns-added", "detail": f"{table}: {', '.join(added)}"})
    return hits


def gene_impact(bank, entry: dict, old_core: Path, new_core: Path) -> dict:
    """target-impact of one banked gene, from its own members only."""
    from bridgeforge.safeio import safe_rmtree
    from bridgeforge.target_impact import gated_fixers, mod_impact, verdict_of, worklist

    base = {"gene": f"{entry['anchor']} [{entry['manifest'][:12]}]", "anchor": entry["anchor"], "kind": entry["kind"],
            "manifest": entry["manifest"], "builds": entry["builds"], "banked_from": entry["sources"], "members": {}}
    try:
        gene = _manifest(bank, entry["manifest"])
    except (OSError, ValueError) as exc:
        return _unreadable(base, [f"its manifest cannot be read: {type(exc).__name__} (`gene bank verify`)"])
    base["members"] = dict(Counter(m["what"] for m in gene["members"]))
    scratch = Path(tempfile.mkdtemp(prefix="bf-gene-impact-")).resolve()  # a runner's TEMP is an 8.3 alias (RUNNER~1)
    try:
        folder = scratch / "gene"
        built, _ = materialize(bank, gene, folder, old_core)
        if built.problems:
            return _unreadable(base, built.problems)
        record = mod_impact(folder, old_core, new_core, [])
        gone, unchecked = need_hits((gene.get("needs") or {}).get("vanilla") or [], old_core, new_core)
        record["data"] = record["data"] + column_hits(built.rows, old_core, new_core) + gone
        record["verdict"] = verdict_of(record)
        fixers = gated_fixers(folder, record, new_core) if record["verdict"] != "CLEAN" else []
        fixers_only = worklist(folder, record, new_core)[1] if record["verdict"] != "CLEAN" else False
    finally:
        safe_rmtree(scratch, [scratch.parent])
    return {**base, "verdict": record["verdict"], "problems": [], "linkage": record["linkage"], "interfaces": record["interfaces"],
            "data": record["data"], "sources": record["sources"], "touches": record["touches"],
            "resolved_on_new": record["resolved_on_new"], "fixers": fixers, "fixers_only": fixers_only,
            "unreadable_jars": record.get("unreadable_jars") or [], "needs_not_checked": unchecked,
            "checked": {"classes": built.classes, "files": built.files, "rows": sum(len(r) for r in built.rows.values())}}


def _check_cores(old_core: Path, new_core: Path) -> tuple[Path, Path]:
    old_core, new_core = Path(old_core).expanduser().resolve(), Path(new_core).expanduser().resolve()
    for core in (old_core, new_core):
        if not (core / "starfarer.api.jar").is_file():
            raise GeneImpactError(f"{core} is not a starsector-core folder (no starfarer.api.jar).")
    return old_core, new_core


def _rollup(bank, records: list[dict]) -> list[dict]:
    """Per entries.json row (one source and anchor): the worst verdict over the genes its records hold."""
    by_manifest = {r["manifest"]: r["verdict"] for r in records}
    broken = {r["record"] for r in records if r.get("record")}
    stored = bank.records()
    rows = []
    for row in bank.entries():
        rids = row.get("records") or []
        verdicts = Counter(by_manifest[stored[rid]["manifest"]] for rid in rids
                           if rid not in broken and rid in stored and stored[rid].get("manifest") in by_manifest)
        verdicts.update({UNREADABLE: hit} if (hit := sum(1 for rid in rids if rid in broken)) else {})
        if not verdicts:
            continue
        worst = max(verdicts, key=lambda v: _WORST[v])
        rows.append({"path": row["path"], "folder": row["folder"], "anchor": row["anchor"], "worst": worst,
                     "verdicts": {v: verdicts.get(v, 0) for v in VERDICTS if verdicts.get(v)}})
    return rows


def gene_bank_impact(old_core: Path, new_core: Path, *, bank: Path | None = None, only: str | None = None,
                     checkpoint: Path | None = None, progress=None) -> dict:
    """`progress(done, total, label, record, seconds_or_None)` after each gene."""
    from bridgeforge.game_version import core_game_version
    from bridgeforge.genome.bank import Bank
    from bridgeforge.target_impact import by_member
    from bridgeforge.target_impact_inputs import checkpoint_header

    old_core, new_core = _check_cores(old_core, new_core)
    target = Bank(bank)
    if not (target.root / "entries.json").is_file():
        raise GeneImpactError(f"{target.root} holds no gene bank (no entries.json).")
    genes, damaged = bank_genes(target, only), unreadable_records(target, only)
    if only is not None and not genes and not damaged:
        also = " Some current records cannot be read, so it may be one of them: run `gene bank verify`." if unreadable_records(target) else ""
        raise GeneImpactError(f"no current gene in {target.root} has the anchor or manifest {only!r}.{also}")
    root = (target.root / "ROOT").read_text(encoding="utf-8").strip() if (target.root / "ROOT").is_file() else None
    header = {**checkpoint_header(old_core, new_core, []), "genes": SCHEMA_VERSION, "bank": str(target.root), "root": root} if checkpoint else {}
    old_build, new_build = core_game_version(old_core), core_game_version(new_core)
    records = []
    with Checkpoint(checkpoint, header) as saved:
        for done, entry in enumerate(genes, 1):
            record, seconds = saved.get(entry["manifest"]), None
            if record is None:
                started = time.monotonic()
                record = gene_impact(target, entry, old_core, new_core)
                seconds = time.monotonic() - started
                saved.add(entry["manifest"], record)
            records.append(record)
            if progress:
                progress(done, len(genes), record["gene"], record, seconds)
    records += damaged
    verdicts = Counter(r["verdict"] for r in records)
    other_build = sorted(r["gene"] for r in records if r["builds"] != [old_build])
    return {"schema_version": SCHEMA_VERSION, "mode": "GENE_IMPACT", "old_core": str(old_core), "new_core": str(new_core),
            "old_build": old_build, "new_build": new_build, "bank": str(target.root), "bank_root": root,
            "genes": len(records), "verdicts": {v: verdicts.get(v, 0) for v in VERDICTS},
            "checked": {key: sum((r.get("checked") or {}).get(key, 0) for r in records) for key in ("classes", "files", "rows")},
            "described_on_other_build": other_build,
            "by_member": by_member(records, "gene"), "by_source": _rollup(target, records), "records": records,
            "note": "Only what differs between the two cores, for each gene's own members. CLEAN means none of target-impact's "
                    "checks changed, not that the gene works on the new version: insertion (94.G5) and a live run (94.G6) decide that."}


def render(result: dict) -> str:
    from bridgeforge.target_impact import _member, _short

    v = result["verdicts"]
    checked = result["checked"]
    lines = [f"# Gene impact: {result['genes']} genes", "",
             f"Old core: `{result['old_core']}` ({result['old_build']})", f"New core: `{result['new_core']}` ({result['new_build']})",
             f"Bank: `{result['bank']}` (ROOT `{result['bank_root']}`)", "",
             f"BREAKS {v['BREAKS']}, RELINK {v['RELINK']} (recompile only), REVIEW {v['REVIEW']}, CLEAN {v['CLEAN']}, "
             f"UNREADABLE {v[UNREADABLE]}", "",
             f"Checked {checked['classes']} jar classes, {checked['files']} files and {checked['rows']} table rows.", "", result["note"], ""]
    unchecked = sorted({need for r in result["records"] for need in r.get("needs_not_checked") or []})
    if unchecked:
        lines += [f"Vanilla needs in a form this report cannot look up ({len(unchecked)}), not judged: {', '.join(unchecked[:10])}", ""]
    if result["described_on_other_build"]:
        lines += [f"Described on another build than the old core's ({len(result['described_on_other_build'])}): "
                  + ", ".join(result["described_on_other_build"][:10]), ""]
    lines += ["## By source", "", "| Source | Folder | Anchor | Worst | Genes |", "|---|---|---|---|---|"]
    lines += [f"| {r['path']} | {r['folder']} | `{r['anchor']}` | {r['worst']} | "
              + ", ".join(f"{k} {n}" for k, n in r["verdicts"].items()) + " |" for r in result["by_source"]]
    lines += ["", "## By game member", "", "| Member | Genes | Which |", "|---|---|---|"]
    lines += [f"| `{_short(e['member'])}` | {len(e['mods'])} | {', '.join(e['mods'][:6])}{' ...' if len(e['mods']) > 6 else ''} |"
              for e in result["by_member"]]
    lines += ["", "## Genes that are not CLEAN", ""]
    for r in result["records"]:
        if r["verdict"] == "CLEAN":
            continue
        lines.append(f"### {r['gene']} ({r['kind']}): {r['verdict']}")
        lines += [f"- {problem}" for problem in r["problems"]]
        lines += [f"- jar `{p['class']}` calls `{_short(_member(p))}`" + (" [return type only]" if p.get("return_type_only") else "")
                  for p in r["linkage"]]
        lines += [f"- jar `{i['class']}` lacks {', '.join('`' + _short(m.replace('/', '.')) + '`' for m in i['methods'])}" for i in r["interfaces"]]
        lines += [f"- source `{s['file']}:{s['line']}` uses the old `{s['call']}(...)`" for s in r["sources"]]
        lines += [f"- {d['kind']}: `{d['detail']}`" for d in r["data"]]
        if r["fixers"]:
            lines.append(f"- gated fixers: {', '.join(r['fixers'])}" + (" (they alone clear it)" if r["fixers_only"] else ""))
        lines.append("")
    return "\n".join(lines) + "\n"


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("impact", help="target-impact at gene scope (94.G4): per banked gene, what its own members meet on "
                                                 "NEW_CORE that they did not on OLD_CORE, with the gated fixers that apply; read-only")
    command.add_argument("old_core", type=Path, help="starsector-core the bank's genes were described on")
    command.add_argument("new_core", type=Path, help="starsector-core of the newer version")
    command.add_argument("--bank", type=Path, help="the bank folder (default: the data root's Genes/)")
    command.add_argument("--gene", help="only the gene with this anchor (kind:id) or manifest hash (8 or more characters)")
    command.add_argument("--write", type=Path, help="write GENE_IMPACT.json and GENE_IMPACT.md into DIR (outside the bank); a "
                                                    "checkpoint there lets an interrupted run resume")
    command.add_argument("--restart", action="store_true", help="with --write: ignore an earlier run's checkpoint")
    command.add_argument("--quiet", action="store_true", help="no per-gene progress lines on stderr")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    from bridgeforge.genome.bank import bank_root
    from bridgeforge.safeio import atomic_write_json, atomic_write_text

    checkpoint = args.write / CHECKPOINT_NAME if args.write else None

    def progress(done: int, total: int, label: str, record: dict, seconds: float | None) -> None:
        detail = record["verdict"]
        if record["verdict"] != "CLEAN":
            detail += f" ({len(record['linkage'])} linkage, {len(record['interfaces'])} interface, {len(record['data'])} data)"
        report(done, total, label, detail, seconds)

    try:
        if args.write and args.write.resolve().is_relative_to(bank_root(args.bank).resolve()):
            raise GeneImpactError(f"{args.write} is inside the bank: write the report elsewhere (the bank is read-only here).")
        if checkpoint and args.restart and checkpoint.is_file():
            checkpoint.unlink()
        result = gene_bank_impact(args.old_core, args.new_core, bank=args.bank, only=args.gene, checkpoint=checkpoint,
                                  progress=None if args.quiet else progress)
    except (GeneImpactError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        atomic_write_json(args.write / "GENE_IMPACT.json", result, indent=2, ensure_ascii=False)
        atomic_write_text(args.write / "GENE_IMPACT.md", render(result))
        if checkpoint and checkpoint.is_file():
            checkpoint.unlink()  # the full result is written
        print(f"Written: {args.write / 'GENE_IMPACT.md'}", file=sys.stderr)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    return 1 if result["verdicts"][UNREADABLE] else 0

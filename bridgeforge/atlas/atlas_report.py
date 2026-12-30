"""Mod Atlas output: text, JSON and local self-contained HTML for `atlas show / id / forecast`, plus the CLI entry point.

HTML is plain files with inline CSS and no external URLs (owner decision 2, 2026-10-11: a local file, no web hosting).
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from .atlas import DEFAULT_DB, ORIGINAL_SUFFIX, AtlasError, build_atlas, connect, default_roots, default_vanilla, group_mods, latest_mods, original_roots, resolve_mods
from .atlas_rules import AFact, build_profile, forecast, load_facts
from .atlas_unread import UNFINISHED, lines as unread_lines, not_read, unfinished

DEFAULT_LIMIT = 25
CENSUS_COMMANDS = ("version-impact", "api-usage", "save-risk", "libraries")
CSS = ("body{font-family:system-ui,sans-serif;margin:24px auto;max-width:1100px;padding:0 16px;color:#1b1b1b;background:#fff}"
       "table{border-collapse:collapse;width:100%;margin:8px 0 20px}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left;"
       "font-size:13px;vertical-align:top}th{background:#f1f1f1}code{font-size:12px}.MANUAL{color:#a00}.REVIEW{color:#a60}"
       ".UNKNOWN{color:#555}.SAFE{color:#080}")


# ---------------------------------------------------------------- data shapes

def show_data(conn: sqlite3.Connection, mods: list[dict]) -> list[dict]:
    out = []
    for mod in mods:
        facts = load_facts(conn, [mod])
        groups: dict[str, list[dict]] = defaultdict(list)
        for f in facts:
            groups[f"{f.kind} {f.action}"].append({"id": f.id, "at": f.file + (f":{f.line}" if f.line else ""),
                                                   "evidence": f.evidence, "confidence": f.confidence})
        out.append({"mod": mod, "fact_count": len(facts), "groups": dict(sorted(groups.items())),
                    "profile": build_profile(mod["id"], facts).as_dict()})
    return out


def id_data(conn: sqlite3.Connection, ident: str, unread: dict[str, list[dict]] | None = None) -> dict:
    """`unread`: `atlas_unread.not_read` of the indexed mods, for a caller that asks for many ids."""
    rows = conn.execute("SELECT mod, version, kind, action, file, line, evidence, confidence FROM facts WHERE id = ? "
                        "ORDER BY mod, kind, action, file, line", (ident,)).fetchall()
    current = latest_mods(conn)
    latest = {m["id"]: m["version"] for m in current}
    by_mod: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if latest.get(r["mod"]) == r["version"]:
            by_mod[r["mod"]].append({k: r[k] for k in ("kind", "action", "file", "line", "evidence", "confidence")})
    return {"id": ident, "mods": dict(by_mod), "unread": not_read(conn, current) if unread is None else unread}


def diff_data(conn: sqlite3.Connection, mod: dict) -> dict:
    """Facts only in the working copy, and only in the `+original` copy, of one mod (67c)."""
    originals = [r["version"] for r in conn.execute("SELECT version FROM mods WHERE id = ? AND version LIKE ?",
                                                     (mod["id"], "%" + ORIGINAL_SUFFIX))]
    if not originals:
        raise AtlasError(f"{mod['id']} has no '{ORIGINAL_SUFFIX}' copy indexed; run `atlas build --include-originals`")
    original = {"id": mod["id"], "version": sorted(originals)[0]}

    def keyed(source: dict) -> dict[tuple, list[AFact]]:
        found: dict[tuple, list[AFact]] = defaultdict(list)
        for fact in load_facts(conn, [source]):
            if fact.id != "<dynamic>":
                found[(fact.kind, fact.id, fact.action)].append(fact)
        return dict(found)

    working, before = keyed(mod), keyed(original)
    changed = [k for k in sorted(working.keys() & before.keys()) if {f.evidence for f in working[k]} != {f.evidence for f in before[k]}]

    def rows(only: dict, other: dict) -> list[dict]:
        return [_diff_row(k, facts[-1]) for k, facts in sorted(only.items()) if k not in other]

    return {"mod": mod["id"], "working": mod["version"], "original": original["version"],
            "only_working": rows(working, before), "only_original": rows(before, working),
            "changed": [{**_diff_row(k, working[k][-1]), "was": before[k][-1].evidence} for k in changed]}


def _diff_row(key: tuple, fact: AFact) -> dict:
    return {"kind": key[0], "id": key[1], "action": key[2], "at": _where_of(fact), "evidence": fact.evidence, "confidence": fact.confidence}


def _where_of(fact: AFact) -> str:
    return f"{fact.file}:{fact.line}" if fact.line else fact.file


def diff_text(data: dict, limit: int) -> str:
    lines = [f"{data['mod']}: working {data['working']} vs original {data['original']}"]
    for key, title in (("only_working", "only in the working copy (added)"), ("only_original", "only in the original (removed)"),
                       ("changed", "in both, with other content")):
        lines.append(f"  {title}: {len(data[key])}")
        lines += [f"    {r['kind']} {r['action']} {r['id']}  {r['at']}  ({r['confidence']})" for r in data[key][:limit]]
        if len(data[key]) > limit:
            lines.append(f"    ... {len(data[key]) - limit} more (raise --limit, or use --json)")
    return "\n".join(lines)


def forecast_data(result: dict) -> dict:
    return {"subjects": result["subjects"], "against": result["against"], "unread": result["unread"],
            "verdicts": result["verdicts"], "findings": [f.as_dict() for f in result["findings"]],
            "profiles": {m: p.as_dict() for m, p in result["profiles"].items()}}


# ---------------------------------------------------------------- text

def show_text(data: list[dict], limit: int) -> str:
    lines: list[str] = []
    for entry in data:
        mod = entry["mod"]
        lines.append(f"{mod['name']} ({mod['id']} {mod['version']}) - {entry['fact_count']} fact(s)\n  {mod['path']}")
        for group, items in entry["groups"].items():
            lines.append(f"  [{group}] {len(items)}")
            lines += [f"    {i['id']}  {i['at']}  {i['evidence']}  ({i['confidence']})" for i in items[:limit]]
            if len(items) > limit:
                lines.append(f"    ... {len(items) - limit} more (raise --limit, or use --json)")
        lines.append("  replacement profile:")
        lines += _profile_lines(entry["profile"])
    return "\n".join(lines)


def _profile_lines(profile: dict) -> list[str]:
    lines = [f"    replaces/removes {r['kind']} '{r['id']}' -> {', '.join(r['by']) or 'nothing'} ({r['how']}; {r['at']})"
             for r in profile["replaced"]]
    lines += [f"    overrides {o['kind']} '{o['id']}' ({o['at']})" for o in profile["overrides"][:DEFAULT_LIMIT]]
    lines += [f"    mutates shared '{key}' ({', '.join(where)})" for key, where in profile["mutates"].items()]
    return lines or ["    (none)"]


def id_text(data: dict) -> str:
    unread = unread_lines(data["unread"], "so it may touch the id too")
    if not data["mods"]:
        return "\n".join([f"No indexed mod touches '{data['id']}'" + (", as far as they could be read." if unread else "."), *unread])
    lines = [f"'{data['id']}' is touched by {len(data['mods'])} mod(s):"]
    for mod, rows in data["mods"].items():
        lines.append(f"  {mod}")
        lines += [f"    {r['kind']} {r['action']}  {r['file']}{':' + str(r['line']) if r['line'] else ''}  {r['evidence']}  ({r['confidence']})"
                  for r in rows]
    return "\n".join(lines + unread)


def top_pairs(findings: list[dict], top: int) -> list[dict]:
    """Findings grouped by the mods they involve (a pair, or one mod), ranked: crash-class before silent, MANUAL before REVIEW, then by
    how many findings the group holds. SAFE findings (fixed history) are not ranked. A pack forecast has hundreds of findings; this is
    the list to read first."""
    from .atlas_rules import CATEGORY_ORDER, LEVEL_ORDER

    groups: dict[tuple[str, ...], dict] = {}
    for finding in findings:
        if finding["level"] == "SAFE":
            continue
        key = tuple(sorted(finding["mods"]))
        group = groups.setdefault(key, {"mods": list(key), "count": 0, "category": finding["category"], "level": finding["level"],
                                        "rules": set(), "example": finding["summary"]})
        group["count"] += 1
        group["rules"].add(finding["rule"])
        worse = (CATEGORY_ORDER[finding["category"]], LEVEL_ORDER[finding["level"]]) < (CATEGORY_ORDER[group["category"]], LEVEL_ORDER[group["level"]])
        if worse:
            group["category"], group["level"], group["example"] = finding["category"], finding["level"], finding["summary"]
    ranked = sorted(groups.values(), key=lambda g: (CATEGORY_ORDER[g["category"]], LEVEL_ORDER[g["level"]], -g["count"], g["mods"]))
    return [{**g, "rules": sorted(g["rules"])} for g in ranked[:top]]


def forecast_text(data: dict) -> str:
    many = len(data["subjects"]) > 12  # a modpack: name the count, list only the mods with something to say
    names = f"{len(data['subjects'])} mod(s)" if many else ", ".join(data["subjects"])
    lines = [f"Forecast for {names}" + (f" against {len(data['against'])} mod(s): {', '.join(data['against'])}" if data["against"] else "")]
    for mod, verdict in data["verdicts"].items():
        if many and not verdict["findings"]:
            continue
        lines.append(f"  {mod}: {verdict['status']} ({verdict['findings']} finding(s))")
    if many:
        clean = sum(1 for v in data["verdicts"].values() if not v["findings"])
        lines.append(f"  ({clean} mod(s) with no static finding not listed)")
    lines += unread_lines(data["unread"], "so a conflict in it may be missing")
    if data.get("pack_missing"):
        lines.append(f"  not in the atlas, not checked: {len(data['pack_missing'])} mod id(s)")
    if data.get("top_pairs"):
        lines.append(f"\nHighest-impact groups ({len(data['top_pairs'])} shown of {len(data['findings'])} finding(s); --top N, or --json for everything):")
        for pair in data["top_pairs"]:
            lines.append(f"  {' + '.join(pair['mods'])}: {pair['count']} finding(s), worst {pair['category']} {pair['level']} [{', '.join(pair['rules'])}]")
            lines.append(f"      e.g. {pair['example'][:170]}")
        return "\n".join(lines)
    for finding in data["findings"]:
        lines.append(f"\n[{finding['level']}] {finding['rule']} ({finding['category']}): {finding['summary']}")
        for side in finding["sides"]:
            where = side["file"] + (f":{side['line']}" if side["line"] else "")
            lines.append(f"    {side['mod']}: {side['kind']} {side['action']} {side['id']} at {where} - {side['evidence']} ({side['confidence']})")
    if not data["findings"]:
        lines.append("\nNo findings.")
    return "\n".join(lines)


# ---------------------------------------------------------------- html

def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>")


def show_html(entry: dict) -> str:
    esc = html.escape
    body = f"<p><code>{esc(entry['mod']['path'])}</code> - {entry['fact_count']} fact(s)</p><h2>Replacement profile</h2><pre>{esc(chr(10).join(_profile_lines(entry['profile'])))}</pre>"
    for group, items in entry["groups"].items():
        rows = [[esc(i["id"]), esc(i["at"]), esc(i["evidence"]), f"<span class=\"{i['confidence']}\">{i['confidence']}</span>"] for i in items]
        body += f"<h2>{esc(group)} ({len(items)})</h2>" + _table(["id", "at", "evidence", "confidence"], rows)
    return _page(f"{entry['mod']['name']} {entry['mod']['version']}", body)


def id_html(data: dict) -> str:
    rows = [[html.escape(mod), html.escape(r["kind"]), html.escape(r["action"]), html.escape(r["file"] + (f":{r['line']}" if r["line"] else "")),
             html.escape(r["evidence"]), r["confidence"]] for mod, items in data["mods"].items() for r in items]
    unread = unread_lines(data["unread"], "so it may touch the id too")
    return _page(f"Id {data['id']}", _table(["mod", "kind", "action", "at", "evidence", "confidence"], rows)
                 + (f"<pre>{html.escape(chr(10).join(unread))}</pre>" if unread else ""))


def forecast_html(data: dict) -> str:
    esc = html.escape
    body = _table(["mod", "verdict", "findings"], [[esc(m), esc(v["status"]), str(v["findings"])] for m, v in data["verdicts"].items()])
    unread = unread_lines(data["unread"], "so a conflict in it may be missing")
    body += f"<pre>{esc(chr(10).join(unread))}</pre>" if unread else ""
    for f in data["findings"]:
        rows = [[esc(s["mod"]), esc(f"{s['kind']} {s['action']} {s['id']}"), esc(s["file"] + (f":{s['line']}" if s["line"] else "")), esc(s["evidence"])]
                for s in f["sides"]]
        body += (f"<h3><span class=\"{f['level']}\">{f['level']}</span> {esc(f['rule'])} <small>({esc(f['category'])})</small></h3>"
                 f"<p>{esc(f['summary'])}</p>" + _table(["mod", "fact", "at", "evidence"], rows))
    return _page("Atlas forecast: " + ", ".join(data["subjects"]), body or "<p>No findings.</p>")


def write_html(folder: Path, name: str, content: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (re.sub(r"[^A-Za-z0-9._-]+", "_", name) + ".html")
    path.write_text(content, encoding="utf-8")
    return path


# ---------------------------------------------------------------- CLI

def _emit(args, data, text: str) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else text)


def _run_build(args) -> int:
    """`atlas build`. Exits 0 when mod folders were unreadable (104.11): the atlas is an index, every readable mod was
    indexed, an unreadable one keeps its earlier facts, and the skips are printed to stderr even with --quiet and listed in
    --json. Exits 1 when the roots were defaulted and the chosen vanilla core was not the one indexed: overrides are then
    judged against whatever vanilla the atlas still holds (an older build's, or none)."""
    from ..targets import state_dir as target_state_dir

    base = args.base or Path.cwd()
    roots, vanilla = args.roots, None
    if not roots:
        vanilla, note = default_vanilla(base, None if args.base else target_state_dir())
        print(f"bridgeforge: atlas: {note}", file=sys.stderr)
        roots = default_roots(base, vanilla)
    originals = original_roots(base) if args.include_originals else []
    # The default roots are chosen from these two folders, so a workspace or an archive gone from them is gone (106.3).
    covered = [] if args.roots else [base / "Done", base / "In operation"]
    stats = build_atlas([Path(r) for r in roots], args.db, args.quiet, originals, covered)
    code = 0 if args.roots or vanilla is None else _check_vanilla(args.db, vanilla, stats)
    skipped = stats["unreadable_folders"]
    if skipped:
        print(f"bridgeforge: WARN: {len(skipped)} folder(s) could not be read and were not indexed; nothing earlier was "
              "removed from the atlas:", file=sys.stderr)
        for entry in skipped:
            kept = f"earlier facts kept: {', '.join(entry['kept'])}" if entry["kept"] else "not in the atlas"
            print(f"  {entry['path']}: {entry['reason']}; {kept}", file=sys.stderr)
    if stats["gone_mods"]:
        print(f"bridgeforge: atlas: {len(stats['gone_mods'])} indexed mod(s) are no longer where they were found and are not answered "
              "from any more:", file=sys.stderr)
        print("\n".join(f"  {name}" for name in stats["gone_mods"]), file=sys.stderr)
    summary = {k: v for k, v in stats.items() if k not in ("unreadable_folders", "gone_mods", "differing_copies")}
    summary["differing_copies"] = len(stats["differing_copies"])
    _emit(args, stats, "Atlas built: " + ", ".join(f"{k}={v}" for k, v in summary.items()))
    return code


def _check_vanilla(db: Path, vanilla: Path, stats: dict) -> int:
    """1, with a WARN naming the vanilla the atlas holds, when `vanilla` was not the core indexed or found unchanged."""
    if stats["vanilla"] and stats["vanilla"].startswith(f"{vanilla} ("):
        return 0
    conn = connect(db)
    try:
        held = [f"{row['version']} from {row['path']}" for row in conn.execute("SELECT version, path FROM mods WHERE id = 'vanilla'")]
    finally:
        conn.close()
    print(f"bridgeforge: WARN: vanilla was meant to come from {vanilla} but "
          + (f"{stats['vanilla']} was indexed" if stats["vanilla"] else "that core was not indexed")
          + "; the atlas holds vanilla " + (", ".join(held) or "from no core") + ", and overrides are judged against it",
          file=sys.stderr)
    return 1


def run_cli(args) -> int:
    conn = None
    try:
        if args.atlas_command in ("outcome", "precision"):
            from . import atlas_predictions as predictions

            if args.atlas_command == "outcome":
                entry = predictions.record(args.rule, args.mod, args.ident, args.outcome, args.run, args.note, other=args.other)
                print(f"Recorded: {entry['rule']} {entry['mod']}/{entry['id']} {entry['outcome']} by {entry['run']}")
                return 0
            table = predictions.precision(predictions.load())
            if args.json:
                print(json.dumps(table, indent=2))
            else:
                for rule, row in sorted(table.items()):
                    rate = "no decided cases" if row["hit_rate"] is None else f"{row['hit_rate']:.0%} held"
                    print(f"  {rule}: {row['confirmed']} confirmed, {row['refuted']} refuted, {row['inconclusive']} inconclusive ({rate})")
                if not table:
                    print("No outcomes recorded yet (atlas outcome ...).")
            return 0
        if args.atlas_command == "build":
            return _run_build(args)
        if args.atlas_command == "migrations":
            from .atlas_migrations import run_migrations

            return run_migrations(args, _emit, lambda text: print(text, file=sys.stderr))
        data: Any  # its shape is the subcommand's
        conn = connect(args.db)
        if unfinished(conn):
            print(f"bridgeforge: WARN: {UNFINISHED}", file=sys.stderr)
        if args.atlas_command == "exemplars":
            from .atlas_exemplars import run_exemplars

            return run_exemplars(args, conn, _emit)
        if args.atlas_command == "show":
            data = show_data(conn, resolve_mods(conn, [args.mod]))
            _emit(args, data, show_text(data, args.limit))
            if args.html:
                for entry in data:
                    print("wrote", write_html(args.html, "mod_" + entry["mod"]["id"], show_html(entry)), file=sys.stderr)
        elif args.atlas_command == "diff":
            data = [diff_data(conn, mod) for mod in resolve_mods(conn, [args.mod])]
            _emit(args, data, "\n".join(diff_text(d, args.limit) for d in data))
        elif args.atlas_command == "id":
            data = id_data(conn, args.id)
            _emit(args, data, id_text(data))
            if args.html:
                print("wrote", write_html(args.html, "id_" + args.id, id_html(data)), file=sys.stderr)
        elif args.atlas_command == "runtime":
            from .atlas_runtime import ingest

            stats = ingest(conn, args.logs)
            _emit(args, stats, f"Read {stats['lines']} probe line(s) from {stats['logs']} log(s): {', '.join(stats['tests'])}")
        elif args.atlas_command in CENSUS_COMMANDS:
            from .atlas_census_report import run_census_cli

            run_census_cli(args, conn, _emit)
        elif args.atlas_command == "sweep":
            from .atlas_sweep import sweep, sweep_text
            checkpoint = args.db.with_name(f"sweep-{args.group}.partial.jsonl")
            data = sweep(conn, args.group, checkpoint, args.quiet, args.limit)
            _emit(args, data, sweep_text(data))
        else:
            if args.pack:
                from .atlas_sweep import read_pack

                subjects, missing = read_pack(conn, args.pack)
                if not subjects:
                    raise AtlasError(f"none of the pack's mods is indexed ({len(missing)} id(s) missing)")
                if missing:
                    print(f"bridgeforge: {len(missing)} of the pack's mod id(s) are not in the atlas and were not checked: "
                          + ", ".join(missing[:25]) + (" ..." if len(missing) > 25 else ""), file=sys.stderr)
            elif args.mods:
                subjects, missing = resolve_mods(conn, args.mods), []
            else:
                raise AtlasError("forecast needs mod names or --pack FILE")
            against = group_mods(conn, args.against) if args.against else None
            if args.against and not against:
                raise AtlasError(f"no indexed mod belongs to group {args.against!r}")
            from .atlas_predictions import load as load_predictions

            try:
                outcomes = load_predictions()
            except ValueError as exc:
                print(f"bridgeforge: WARN: earlier live outcomes are not shown: {exc}", file=sys.stderr)
                outcomes = []
            data = forecast_data(forecast(conn, subjects, against, predictions=outcomes))
            data["pack_missing"] = missing
            if args.pack or len(subjects) > 12:  # a pack: rank the findings instead of listing hundreds
                data["top_pairs"] = top_pairs(data["findings"], args.top)
            _emit(args, data, forecast_text(data))
            if args.html:
                print("wrote", write_html(args.html, "forecast_" + "_".join(data["subjects"]), forecast_html(data)), file=sys.stderr)
        return 0
    except (AtlasError, ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            conn.close()


def add_parser(subcommands) -> None:
    atlas = subcommands.add_parser("atlas", help="Mod Atlas: index what every mod defines, reads, mutates and hooks, then forecast conflicts between mods (docs/MOD_ATLAS_PLAN.md)")
    sub = atlas.add_subparsers(dest="atlas_command", required=True)
    build = sub.add_parser("build", help="index mod folders into a SQLite atlas (default roots: Done/, In operation/*/working, the rig's mods and, as vanilla, the target core from bridgeforge-state/target.json, else the old rig's starsector-core); a mod is re-read only when its files change; a folder that cannot be read is listed and skipped")
    build.add_argument("roots", nargs="*", type=Path, help="folders holding mods (a folder with mod_info.json is a mod; a starsector-core folder is indexed as 'vanilla')")
    build.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    build.add_argument("--include-originals", action="store_true", help="also index each `In operation/*/original/` copy as version '<v>+original', so `atlas diff MOD` can compare before and after")
    build.add_argument("--base", type=Path, help="project folder holding Done/ and In operation/ (default: the current folder)")
    build.add_argument("--json", action="store_true")
    diff = sub.add_parser("diff", help="facts only in a mod's working copy and facts only in its '+original' copy (needs `atlas build --include-originals`)")
    diff.add_argument("mod", help="mod id, name, folder, acronym or part of one")
    diff.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="facts shown per side (text only)")
    diff.add_argument("--json", action="store_true")
    show = sub.add_parser("show", help="everything one mod adds, changes, reads and hooks, plus its replacement profile")
    show.add_argument("mod", help="mod id, name, folder, acronym (DNEEP) or part of one")
    show.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="facts shown per kind/action group (text only)")
    ident = sub.add_parser("id", help="every mod that touches an id, and how")
    ident.add_argument("id")
    fore = sub.add_parser("forecast", help="run every conflict rule over these mods plus vanilla; --against GROUP checks them against a whole mod family (aotd)")
    fore.add_argument("mods", nargs="*", metavar="MOD")
    fore.add_argument("--against", metavar="GROUP", help="a family treated as one set, e.g. aotd (id starts with aotd or name says Ashes of the Domain)")
    fore.add_argument("--pack", type=Path, metavar="FILE", help="an enabled_mods.json (or a list of mod ids): forecast the whole pack as one load set; ids the atlas does not hold are listed")
    fore.add_argument("--top", type=int, default=15, help="with --pack: how many highest-impact mod groups to show (default 15)")
    outcome = sub.add_parser("outcome", help="record what a live run showed about a forecast finding (confirmed, refuted, inconclusive) in docs/atlas_predictions.json; needs the run id and a note")
    outcome.add_argument("rule", help="e.g. ATLAS-READS-REPLACED")
    outcome.add_argument("--mod", required=True, help="the mod the finding is about")
    outcome.add_argument("--other", help="the other mod involved, when the finding names two")
    outcome.add_argument("--id", required=True, dest="ident", help="the content id the finding names (an industry, condition, class ...)")
    outcome.add_argument("--outcome", required=True, choices=("confirmed", "refuted", "inconclusive"))
    outcome.add_argument("--run", required=True, help="the live test id that showed it")
    outcome.add_argument("--note", required=True, help="what was seen")
    precision = sub.add_parser("precision", help="how often each rule's predictions held when they were live-tested (docs/atlas_predictions.json)")
    precision.add_argument("--json", action="store_true")
    runtime = sub.add_parser("runtime", help="read probe-group test logs (BF-PROBE lines) into the atlas: live market-supply FAILs then show in forecasts as ATLAS-RUNTIME-SUPPLY and confirm static findings")
    runtime.add_argument("logs", nargs="+", type=Path, help="<rig>/logs/<TESTID>.stdout.log files")
    runtime.add_argument("--json", action="store_true")
    sweeper = sub.add_parser("sweep", help="forecast every indexed mod against a family (aotd) one by one; one progress line per mod and a checkpoint")
    sweeper.add_argument("group", nargs="?", default="aotd", help="the family (default aotd)")
    sweeper.add_argument("--limit", type=int, help="only the first N mods")
    sweeper.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    sweeper.add_argument("--json", action="store_true")
    usage = sub.add_parser("api-usage", help="which indexed mods use an RC8 API symbol (class, method, field or package prefix), how often, with an example file (census, STATIC)")
    usage.add_argument("symbol", help="dotted prefix, e.g. com.fs.starfarer.api.campaign.SectorAPI or ...SectorAPI.addMessage")
    usage.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="symbols shown (default %d)" % DEFAULT_LIMIT)
    usage.add_argument("--examples", type=int, default=3, help="mods listed per symbol")
    from .atlas_links import add_parser as add_version_impact_parser

    versions = add_version_impact_parser(sub)
    risk = sub.add_parser("save-risk", help="save-risk census (STATIC): persistent-data keys, onGameLoad scripts/listeners added without a guard, readResolve/writeReplace, transient fields in saved classes; leaders, or one MOD in detail")
    risk.add_argument("mod", nargs="?", help="mod id, name, folder or part of one; omit for the leaders")
    risk.add_argument("--top", type=int, default=DEFAULT_LIMIT, help="leaders shown when no MOD is given")
    libs = sub.add_parser("libraries", help="library census (STATIC): calls into LazyLib, MagicLib, GraphicsLib, Nexerelin, LunaLib and other packages, the functions used, which mods use them, and declared dependency versions")
    libs.add_argument("--limit", type=int, default=12, help="libraries and dependencies shown (default 12)")
    mig = sub.add_parser("migrations", help="migration mining (STATIC, proposals only): per OLD/NEW mod pair the API symbols only in OLD and only in NEW per class, clustered into candidate rewrite rules with independent-mod counts (>= 3 = R4-eligible)")
    mig.add_argument("old", nargs="?", type=Path, metavar="OLD_DIR", help="older mod folder")
    mig.add_argument("new", nargs="?", type=Path, metavar="NEW_DIR", help="newer mod folder")
    mig.add_argument("--pairs-from", type=Path, metavar="QUEUE", help="an `In operation` folder: each workspace's original/ vs working/, and Done/ originals vs shipped zips")
    mig.add_argument("--pairs-json", type=Path, metavar="FILE", help="a pairs.json written by `corpus releases --write`: each listed old/new mod folder pair")
    mig.add_argument("--pairs-installed", type=Path, metavar="QUEUE", help="upstream evolution: each queue/Done original paired with the INSTALLED mod of the same id (needs --installed) when the version strings differ")
    mig.add_argument("--installed", type=Path, metavar="MODS_DIR", help="the game's mods folder (read only)")
    mig.add_argument("--stem", default="MIGRATIONS", help="file name stem for --write (default MIGRATIONS)")
    mig.add_argument("--old-api", type=Path, help="older starfarer.api.jar (or its folder): only api-diff-removed symbols are kept, and renames are judged signature-compatible or not")
    mig.add_argument("--new-api", type=Path, help="newer starfarer.api.jar (or its folder)")
    mig.add_argument("--write", type=Path, metavar="DIR", help="write MIGRATIONS.md and MIGRATIONS.json into DIR; an interrupted run resumes from <stem>.partial.jsonl there")
    mig.add_argument("--top", type=int, default=DEFAULT_LIMIT, help="rules shown (default %d)" % DEFAULT_LIMIT)
    mig.add_argument("--quiet", action="store_true", help="no per-pair progress lines on stderr")
    exem = sub.add_parser("exemplars", help="feature exemplars (STATIC): rank indexed mods by how many of a feature's API symbols they reference, with the classes/files that do (needs `atlas build`)")
    exem.add_argument("feature", nargs="?", help="raid-fgi, intel, custom-entities, rings-orbits, station-modules, market-industries, rules-commands or combat-plugins")
    exem.add_argument("--symbols", help="ad-hoc comma-separated symbols (class, member or Class.member) instead of a built-in feature")
    exem.add_argument("--top", type=int, default=10, help="mods shown (default 10)")
    for command in (show, ident, fore, usage, versions, risk, libs, mig, exem):
        command.add_argument("--json", action="store_true")
        if command not in (mig, exem, versions):
            command.add_argument("--html", type=Path, metavar="DIR", help="also write plain self-contained HTML files into DIR")
    for command in (build, show, diff, ident, fore, runtime, sweeper, usage, versions, risk, libs, exem):  # outcome and precision read the ledger, not the atlas
        command.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"atlas file (default: {DEFAULT_DB.as_posix()})")

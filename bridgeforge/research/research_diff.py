"""`research diff OLD NEW` (ROADMAP-3 82.9): readable version diffs of only the methods whose bytecode changed. STATIC.

The bytecode decides which methods changed (`bytecode_diff.changed_methods`: per method, a digest of the opcodes and every operand, never line
numbers); the decompiled text of exactly those methods, found through the 82.8 method map, is then diffed so a reader can see what changed. A decompiled
diff only explains: a method Vineflower cannot place is reported UNMAPPED without a diff, and a method whose bytecode differs while its decompiled text
does not is reported as such. Class headers, fields, access, constants and loose scripts are compared too (`research_sides`), and what could not be is
listed: "no changes" is said only when everything was read. The same decompiler options and cache (by jar sha256) as `research report` are used; nothing is written into OLD or NEW.
"""
from __future__ import annotations

import difflib
import tempfile
from pathlib import Path
from typing import Callable

from bridgeforge.bytecode.bytecode_diff import changed_methods
from .research_decompile import HOW_TO_GET, decompile_jar_classes, find_toolchain, jar_sha256, outer_name, run_vineflower
from .research_methods import MethodMap, jar_method_index
from .research_sides import DiffError, OtherChanges, Side, damaged_classes, other_changes, own_id, read_side
from .research_terms import STATIC, Matcher, parse_terms

DEFAULT_MAX_METHODS = 20
DEFAULT_MAX_LINES = 60
CONTEXT_LINES = 2
MAX_LISTED_CLASSES = 25
NOTE = ("bytecode decides which methods changed; the decompiled diff only explains it (a derived reading aid, STATIC, never evidence of runtime behaviour, never copied into a mod). "
        "Not compared: annotations, generic signatures, throws clauses, and the mod's data files")
CHANGES = ("changed", "added", "removed")


def class_table(jars: list[Path], indexer) -> tuple[dict[str, dict], list[str]]:
    """{internal class name: {"jar", "details"}} over the jars (the first jar in name order wins a duplicate), plus the duplicates found."""
    table: dict[str, dict] = {}
    duplicates: list[str] = []
    for jar in jars:
        index, why = indexer(jar)
        if index is None:
            damaged = damaged_classes(jar)
            if damaged:
                raise DiffError(f"{jar.name} holds {len(damaged)} class(es) that cannot be read ({'; '.join(damaged[:5])}), so which methods changed is not known: compare an intact copy")
            raise DiffError(f"the bytecode helper gave nothing for {jar.name} ({why}); the diff needs it to decide which methods changed (java and javac on PATH)")
        for name, details in index.items():
            if name in table:
                duplicates.append(f"{name} in {table[name]['jar'].name} and {jar.name} (the first is compared)")
            else:
                table[name] = {"jar": jar, "details": details}
    return table, duplicates


def class_filter(matcher: Matcher | None) -> Callable[[str], bool]:
    return (lambda name: bool(matcher.any_name(name.replace("/", ".")))) if matcher else (lambda name: True)


def compare_tables(old: dict[str, dict], new: dict[str, dict], wanted: Callable[[str], bool]) -> dict:
    """Bytecode verdict: classes only on one side, and every method that changed, was added or was removed in a class on both sides."""
    rows = []
    both = sorted(n for n in set(old) & set(new) if wanted(n))
    for name in both:
        verdict = changed_methods({"method_details": old[name]["details"]}, {"method_details": new[name]["details"]})
        rows += [{"class": name, "id": f"{name}#{m['name']} {m['descriptor']}", "change": kind, "name": m["name"], "descriptor": m["descriptor"]}
                 for kind in CHANGES for m in verdict[kind]]
    return {"both": both, "added_classes": sorted(n for n in set(new) - set(old) if wanted(n)),
            "removed_classes": sorted(n for n in set(old) - set(new) if wanted(n)), "methods": rows}


def _read_side(label: str, table: dict[str, dict], rows: list[dict], cache: Path, toolchain, runner, indexer) -> dict[str, dict]:
    """{outer class: decompile info (path, status, map)} for the classes of the selected rows on one side, decompiled once per jar hash."""
    needed: dict[Path, set[str]] = {}
    for row in rows:
        entry = table.get(row["class"])
        if entry is not None and row["change"] in (("removed", "changed") if label == "old" else ("added", "changed")):
            needed.setdefault(entry["jar"], set()).add(outer_name(row["class"] + ".class"))
    out: dict[str, dict] = {}
    for jar, outers in sorted(needed.items()):
        out.update(decompile_jar_classes(jar, jar_sha256(jar), sorted(outers), cache, toolchain, runner, indexer))
    return out


def _sections(side: dict[str, dict], row: dict) -> tuple[list[str], tuple[int, int] | None, str]:
    """(decompiled lines of the method, their (first, last) range, why not) for one side of one row."""
    outer = outer_name(row["class"] + ".class")
    info = side.get(outer)
    if info is None or info["path"] is None:
        return [], None, f"class {outer.replace('/', '.')} was not decompiled ({info['status'] if info else 'not requested'}{': ' + info['log'] if info and info['log'] else ''})"
    method_map: MethodMap | None = info.get("map")
    status = method_map.status_of(row["id"]) if method_map else None
    span = method_map.lines_for(row["id"]) if method_map else None
    if span is None:
        return [], None, (status["why"] if status else (f"no method map ({method_map.index})" if method_map else "no method map")) or "unmapped"
    text = info["path"].read_text(encoding="utf-8", errors="replace").splitlines()
    # A constructor's field initialisers stand outside its body; without them a changed `range = 500f` read as "identical" (106.3 B4).
    outside = [line for line in method_map.outside_lines(row["id"]) if line <= len(text)] if method_map else []
    body = [] if status and status["basis"] == "lines" and outside else text[span[0] - 1:span[1]]
    return [text[line - 1] for line in outside] + body, span, ""


def _diff_row(row: dict, old_side: dict, new_side: dict, max_lines: int) -> dict:
    result: dict = {**row, "label": STATIC, "status": "UNMAPPED", "old_lines": None, "new_lines": None, "diff": [], "truncated": 0, "why": ""}
    old_text, old_span, old_why = _sections(old_side, row) if row["change"] in ("changed", "removed") else ([], None, "")
    new_text, new_span, new_why = _sections(new_side, row) if row["change"] in ("changed", "added") else ([], None, "")
    result["old_lines"], result["new_lines"] = list(old_span) if old_span else None, list(new_span) if new_span else None
    why = [f"{side}: {text}" for side, text in (("old", old_why), ("new", new_why)) if text]
    if why:
        return {**result, "why": "; ".join(why)}
    diff = list(difflib.unified_diff(old_text, new_text, f"old {row['id']}", f"new {row['id']}", lineterm="", n=CONTEXT_LINES))
    if not diff:
        return {**result, "status": "SAME_TEXT", "why": "the bytecode differs but the decompiled lines the map places in this method are identical: look at the bytecode or at the whole class (a compiler difference, or a line the map does not place)"}
    return {**result, "status": "DIFFED", "diff": diff[:max_lines], "truncated": max(0, len(diff) - max_lines)}


def _readable(old_table: dict, new_table: dict, selected: list[dict], toolchain, cache_dir: Path | None, runner, indexer, max_lines: int) -> list[dict]:
    work = tempfile.TemporaryDirectory(prefix="bf-research-diff-") if cache_dir is None else None
    try:
        base = Path(work.name) if work else cache_dir
        assert base is not None
        old_side = _read_side("old", old_table, selected, base, toolchain, runner, indexer)
        new_side = _read_side("new", new_table, selected, base, toolchain, runner, indexer)
        return [_diff_row(row, old_side, new_side, max_lines) for row in selected]
    finally:
        if work:
            work.cleanup()


def _status(verdict: dict, others: OtherChanges, decompiler_missing: bool) -> str:
    """NO_METHOD_CHANGES is said only of two sides that were read whole and differ in nothing that is compared."""
    if verdict["methods"]:
        return "DECOMPILER_MISSING" if decompiler_missing else "DONE"
    if others.members or any(others.scripts.values()) or verdict["added_classes"] or verdict["removed_classes"]:
        return "OTHER_CHANGES"
    if others.unread:
        return "INCOMPLETE"
    return "NO_METHOD_CHANGES" if verdict["both"] or others.scripts_compared else "NOTHING_COMPARED"


def _bytecode_section(verdict: dict) -> dict:
    kinds = [row["change"] for row in verdict["methods"]]
    return {"classes_compared": len(verdict["both"]), "added_classes": verdict["added_classes"], "removed_classes": verdict["removed_classes"],
            **{f"methods_{kind}": kinds.count(kind) for kind in CHANGES}, "classes_with_method_changes": len({r["class"] for r in verdict["methods"]})}


def build_diff(old: Path, new: Path, classes: str = "", max_methods: int = DEFAULT_MAX_METHODS, max_lines: int = DEFAULT_MAX_LINES,
               cache_dir: Path | None = None, home: Path | None = None, indexer=None, runner=None) -> dict:
    """The `research diff` result: bytecode verdict, the other changes, then the decompiled diff of at most `max_methods` changed methods (each at most `max_lines` lines)."""
    indexer, runner = _memoized(indexer or jar_method_index), runner or run_vineflower
    old_side, new_side = read_side(old, own_id(new)), read_side(new, own_id(old))
    old_table, old_dups = class_table(old_side.jars, indexer)
    new_table, new_dups = class_table(new_side.jars, indexer)
    terms = parse_terms(classes) if classes else ()
    wanted = class_filter(Matcher(terms) if terms else None)
    verdict = compare_tables(old_table, new_table, wanted)
    others = other_changes(old_side, new_side, old_table, new_table, verdict["both"], verdict["methods"], wanted)
    selected = verdict["methods"][:max_methods]
    toolchain, missing = find_toolchain(home) if selected else (None, "")
    notes = [f"{label}: {side.note}" for label, side in (("old", old_side), ("new", new_side)) if side.note] + [f"duplicate class: {text}" for text in old_dups + new_dups]
    readable: list[dict] = []
    if selected and toolchain is None:
        notes.append(f"{missing}. To get it: {HOW_TO_GET}")
        readable = [{**row, "label": STATIC, "status": "NOT_DECOMPILED", "old_lines": None, "new_lines": None, "diff": [], "truncated": 0, "why": missing} for row in selected]
    elif selected:
        readable = _readable(old_table, new_table, selected, toolchain, cache_dir, runner, indexer, max_lines)
    return {"schema_version": 2, "mode": "RESEARCH_DIFF", "label": STATIC, "status": _status(verdict, others, toolchain is None),
            "old": _describe(old_side, old_table), "new": _describe(new_side, new_table),
            "classes_filter": list(terms), "limits": {"max_methods": max_methods, "max_lines": max_lines},
            "decompiler": {"vineflower": toolchain.vineflower_version, "jdk": toolchain.jdk} if toolchain else None,
            "bytecode": _bytecode_section(verdict), "members": others.members, "scripts": {**others.scripts, "compared": others.scripts_compared}, "unread": others.unread,
            "shown": len(readable), "not_shown": len(verdict["methods"]) - len(readable), "methods": readable, "notes": notes, "note": NOTE}


def _memoized(indexer):
    """The bytecode helper runs once per jar even though the comparison and the decompile step both ask for it."""
    seen: dict[Path, tuple] = {}

    def index(jar: Path) -> tuple:
        if jar not in seen:
            seen[jar] = indexer(jar)
        return seen[jar]
    return index


def _describe(side: Side, table: dict[str, dict]) -> dict:
    return {"jars": [{"name": jar.name, "sha256": jar_sha256(jar)} for jar in side.jars], "classes": len(table)}


def _listed(items: list[str]) -> str:
    return ", ".join(f"`{item}`" for item in items[:MAX_LISTED_CLASSES]) + (f" and {len(items) - MAX_LISTED_CLASSES} more" if len(items) > MAX_LISTED_CLASSES else "")


def _other_lines(result: dict) -> list[str]:
    """What is not a method body: headers, fields, access, constants, loose scripts, and what was not read."""
    lines: list[str] = []
    if result["unread"]:
        lines += ["Not compared, so nothing is said about it:", ""] + [f"- {text}" for text in result["unread"]] + [""]
    if result["members"]:
        shown = list(result["members"].items())[:MAX_LISTED_CLASSES]
        lines += ["Class headers, fields, access and constants that changed:", ""] + [f"- `{name}` {member}: {text}" for name, members in shown for member, text in members.items()]
        lines += ([f"- and {len(result['members']) - len(shown)} more class(es) in the JSON"] if len(result["members"]) > len(shown) else []) + [""]
    for kind in CHANGES:
        if result["scripts"][kind]:
            lines += [f"Loose scripts {kind}: {_listed(result['scripts'][kind])}", ""]
    return lines


def render_markdown(result: dict) -> str:
    """Deterministic Markdown of a `build_diff` result."""
    bc = result["bytecode"]
    lines = [f"# Research diff (STATIC, {result['status']})", "",
             f"Old: {', '.join(j['name'] for j in result['old']['jars'])} ({result['old']['classes']} classes). New: {', '.join(j['name'] for j in result['new']['jars'])} ({result['new']['classes']} classes).",
             f"Bytecode verdict ({bc['classes_compared']} class(es) on both sides compared): {bc['methods_changed']} method(s) changed, {bc['methods_added']} added, {bc['methods_removed']} removed, "
             f"in {bc['classes_with_method_changes']} class(es); {len(bc['added_classes'])} class(es) only in new, {len(bc['removed_classes'])} only in old.",
             f"Showing {result['shown']} method(s) (limits: {result['limits']['max_methods']} methods, {result['limits']['max_lines']} diff lines each); {result['not_shown']} not shown.",
             result["note"] + ".", ""]
    if result["decompiler"]:
        lines += [f"Decompiled with Vineflower {result['decompiler']['vineflower']}, JDK {result['decompiler']['jdk']}.", ""]
    lines += [f"- {note}" for note in result["notes"]] + ([""] if result["notes"] else [])
    for name, key in (("Classes only in new", "added_classes"), ("Classes only in old", "removed_classes")):
        if bc[key]:
            lines += [f"{name}: {_listed(bc[key])}", ""]
    lines += _other_lines(result)
    for row in result["methods"]:
        where = " ".join(f"{side} lines {span[0]}-{span[1]}" for side, span in (("old", row["old_lines"]), ("new", row["new_lines"])) if span)
        lines += [f"## `{row['id']}`", "", f"Bytecode: {row['change']} ({row['label']}). Readable diff: {row['status']}" + (f" ({where})" if where else "") + (f"; {row['why']}" if row["why"] else "") + ".", ""]
        if row["diff"]:
            lines += ["```diff"] + row["diff"] + (["... " + f"{row['truncated']} more diff line(s) not shown"] if row["truncated"] else []) + ["```", ""]
    return "\n".join(lines).rstrip() + "\n"


def stdout_summary(result: dict, written: list[str]) -> str:
    bc = result["bytecode"]
    shown: dict = {}
    for row in result["methods"]:
        shown[row["status"]] = shown.get(row["status"], 0) + 1
    out = [f"research diff (STATIC, {result['status']}): bytecode {bc['methods_changed']} changed / {bc['methods_added']} added / {bc['methods_removed']} removed method(s) in "
           f"{bc['classes_with_method_changes']} class(es); {len(bc['added_classes'])} class(es) only in new, {len(bc['removed_classes'])} only in old",
           f"  shown {result['shown']} (not shown {result['not_shown']}): " + (", ".join(f"{k} {v}" for k, v in sorted(shown.items())) or "none")]
    scripts = result["scripts"]
    out.append(f"  besides method bodies: {len(result['members'])} class(es) with a changed header, field, access or constant; loose scripts {len(scripts['changed'])} changed / "
               f"{len(scripts['added'])} added / {len(scripts['removed'])} removed")
    if result["unread"]:
        out.append(f"  NOT COMPARED: {len(result['unread'])} item(s): {'; '.join(result['unread'][:3])}" + (" ..." if len(result["unread"]) > 3 else ""))
    return "\n".join(out + [f"  wrote {path}" for path in written])

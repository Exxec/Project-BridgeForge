"""Readable code for `research report` (ROADMAP-3 82.7): decompile only the jar classes a question touches, quote the relevant methods.

Vineflower output is a derived reading aid (STATIC): the bytecode stays authoritative, nothing here proves runtime behaviour and the
decompiled text is never written into a workspace. Classes (with their inner classes) are extracted from the jar into a temporary
folder, decompiled into `<cache>/<jar-sha256>/`, and cached by jar hash: a class already decompiled for that jar and Vineflower is not
decompiled again. A missing Vineflower or JDK is reported as missing, with how to get it; it is never an error.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..decompile import find_vineflower
from bridgeforge.bytecode.java_toolchain import find_jdk
from .research_methods import MethodMap, jar_method_index, parse_line_pairs, resolve_methods, write_map
from .research_terms import STATIC, Matcher
from ..safeio import atomic_write_bytes, atomic_write_json
from ..zipsafe import ENTRY_ERRORS, MAX_CLASS_BYTES, read_limited
from bridgeforge.file_hash import sha256_file as jar_sha256  # 96.5 A10

DEFAULT_MAX_CLASSES = 12
MAX_EXCERPT_METHODS = 4
MAX_METHOD_LINES = 25
MAX_HEADER_LINES = 20
MAX_JAVA_BYTES = 64 * 1024 * 1024
VINEFLOWER_TIMEOUT_SECONDS = 300
HOW_TO_GET = ("put vineflower-*.jar (Vineflower 1.12.0) in In operation/_tools/ and install a JDK 17+ (a rig jdk-*, JAVA_HOME or PATH); "
              "see `python -m bridgeforge decompile-jar --help`")
_VERSION = re.compile(r"vineflower-([\w.]+?)\.jar$", re.IGNORECASE)
_CONTROL = re.compile(r"^(?:if|for|while|switch|catch|synchronized|else|try|do|return|new|throw)\b")
_STRINGS = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
_METHOD_END = re.compile(r"\)\s*(?:throws\s+[\w.,\s]+)?\{\s*$")


@dataclass(frozen=True)
class Toolchain:
    java: Path
    vineflower: Path
    vineflower_version: str
    jdk: str


def find_toolchain(home: Path | None = None) -> tuple[Toolchain | None, str]:
    """(toolchain, "") or (None, why it is missing). `home` is the checkout that holds `In operation/` (the case's queue folder's parent), tried
    when this package's own checkout has none (a git worktree). The one place tests replace to avoid running Java."""
    vineflower = find_vineflower()
    if vineflower is None and home is not None:
        found = sorted((Path(home) / "In operation" / "_tools").glob("vineflower*.jar"))
        vineflower = found[-1] if found else None
    if vineflower is None:
        return None, "Vineflower not found (In operation/_tools/vineflower-*.jar)"
    jdk = find_jdk() or (find_jdk(repo_root=home) if home is not None else None)
    if jdk is None:
        return None, "no JDK found"
    java = jdk.javac.with_name("java.exe" if jdk.javac.suffix == ".exe" else "java")
    found_version = _VERSION.search(vineflower.name)
    return Toolchain(java, vineflower, found_version.group(1) if found_version else vineflower.stem, f"{jdk.home.name} ({jdk.source})"), ""


def run_vineflower(toolchain: Toolchain, source: Path, output: Path) -> tuple[int, str]:
    """Run Vineflower over a folder of .class files into `output`; (exit code, log tail). The one place tests replace.

    Vineflower 1.12.0 options (checked with `--help`): `-dgs=1` decompile-generics, `-bsm=1` bytecode-source-mapping and `-dcl=1` dump-code-lines.
    The line mapping is dumped only into an archive's zip entries, and only when the input is an archive too (checked 2026-10-22: a folder of .class
    files gives an empty mapping), so the classes are packed into a temporary .jar, decompiled into a second .jar and unpacked: each `<class>.java` lands in
    `output` with its `<class>.lines.json` (the raw (original line, decompiled line) pairs) beside it."""
    with tempfile.TemporaryDirectory(prefix="bf-research-vf-") as scratch:
        packed, archive = Path(scratch) / "classes.jar", Path(scratch) / "decompiled.jar"
        try:
            _pack(source, packed)
            run = subprocess.run([str(toolchain.java), "-jar", str(toolchain.vineflower), "-dgs=1", "-bsm=1", "-dcl=1", str(packed), str(archive)], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=VINEFLOWER_TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired, zipfile.BadZipFile) as exc:
            return 1, f"{type(exc).__name__}: {exc}"
        log = (run.stdout + run.stderr)[-400:]
        if archive.is_file():
            try:
                _unpack_archive(archive, output)
            except (OSError, zipfile.BadZipFile, ValueError) as exc:
                return 1, f"{type(exc).__name__}: {exc}"
        return run.returncode, log


def _pack(source: Path, archive: Path) -> None:
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as packed:
        for path in sorted(source.rglob("*.class")):
            packed.write(path, path.relative_to(source).as_posix())


def _unpack_archive(archive: Path, output: Path) -> None:
    with zipfile.ZipFile(archive) as zipped:
        for info in zipped.infolist():
            if not _safe_entry(info.filename, ".java"):
                continue
            atomic_write_bytes(output / info.filename, read_limited(zipped, info, MAX_JAVA_BYTES))
            pairs = parse_line_pairs(info.extra)
            if pairs is not None:
                stem = info.filename[:-len(".java")]
                atomic_write_json(output / f"{stem}.lines.json", {"schema_version": 1, "pairs": [list(p) for p in pairs]})



def outer_name(entry: str) -> str:
    """`a/b/C$D.class` -> `a/b/C` (the top-level class an inner class decompiles inside)."""
    return entry[:-len(".class")].split("$", 1)[0]


def jar_class_rows(trees: dict[str, dict], analysis: dict[str, dict]) -> list[dict]:
    """One row per top-level jar class the search hit, listing every tree (and jar) holding it: duplicates across original/old/working collapse here."""
    rows: dict[str, dict] = {}
    for tree_id, item in analysis.items():
        for hit in item["hits"]:
            if hit["how"] not in ("jar-entry-name", "jar-class-bytes") or "!" not in hit["file"] or not hit["file"].endswith(".class"):
                continue
            jar_rel, entry = hit["file"].split("!", 1)
            row = rows.setdefault(outer_name(entry), {"class": outer_name(entry).replace("/", "."), "entry": outer_name(entry), "trees": [], "jars": [], "terms": set(), "by_name": False, "label": STATIC})
            if tree_id not in row["trees"]:
                row["trees"].append(tree_id)
            location = f"{tree_id}:{jar_rel}"
            if location not in row["jars"]:
                row["jars"].append(location)
            row["terms"].add(hit["term"])
            row["by_name"] = row["by_name"] or hit["how"] == "jar-entry-name"
    tree_order = list(trees)
    out = []
    for row in rows.values():
        row["trees"].sort(key=tree_order.index)
        out.append({**row, "terms": sorted(row["terms"])})
    return sorted(out, key=lambda r: (not r["by_name"], r["class"]))


def _safe_entry(name: str, suffix: str = ".class") -> bool:
    path = PurePosixPath(name)
    return name.endswith(suffix) and not path.is_absolute() and ".." not in path.parts and ":" not in name


def _extract(jar: Path, outers: list[str], target: Path) -> tuple[list[str], dict[str, str]]:
    """Write each outer class and its `$` inner classes from `jar` under `target`; returns the entry names written and, per outer class, why one of its entries
    was not: one damaged entry ended the whole report (106.3 B8)."""
    written: list[str] = []
    damaged: dict[str, str] = {}
    wanted = tuple(outers)
    with zipfile.ZipFile(jar) as archive:
        for info in archive.infolist():
            name = info.filename
            if not _safe_entry(name) or not any(name == f"{o}.class" or name.startswith(f"{o}$") for o in wanted):
                continue
            try:
                data = read_limited(archive, info, MAX_CLASS_BYTES)
            except ENTRY_ERRORS as exc:
                damaged[outer_name(name)] = f"{name} cannot be read ({type(exc).__name__}: {exc})"
                continue
            atomic_write_bytes(target / name, data)
            written.append(name)
    return written, damaged


def _is_method_start(code: str) -> bool:
    stripped = code.strip()
    return "(" in stripped and "=" not in stripped.split("(", 1)[0] and not _CONTROL.match(stripped) and bool(_METHOD_END.search(stripped))


def method_spans(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line index of each outermost method body, found by brace depth (strings and `//` comments ignored)."""
    spans, depth, start, start_depth = [], 0, None, 0
    for index, line in enumerate(lines):
        code = _STRINGS.sub('""', line).split("//", 1)[0]
        if start is None and depth >= 1 and _is_method_start(code):
            start, start_depth = index, depth
        depth += code.count("{") - code.count("}")
        if start is not None and depth <= start_depth:
            spans.append((start, index))
            start = None
    return spans


def excerpt(source: str, matcher: Matcher, method_map: MethodMap | None = None) -> dict:
    """The first methods naming a feature term (each bounded; `methods` counts them all), else the class header; `lines` are `(number, text)` pairs of the decompiled file.
    `bytecode` gives each quoted method its bytecode identity(ies) from the method map (82.8), or `[]` = unmapped, never a guess."""
    lines = source.splitlines()
    naming = [(a, b) for a, b in method_spans(lines) if any(matcher.text_hits(lines[i]) for i in range(a, b + 1))]
    chosen = naming[:MAX_EXCERPT_METHODS]
    shown: list[tuple[int, str]] = []
    if chosen:
        for a, b in chosen:
            block = list(range(a, b + 1))[:MAX_METHOD_LINES]
            shown += [(i + 1, lines[i]) for i in block]
            if b - a + 1 > MAX_METHOD_LINES:
                shown.append((block[-1] + 2, f"    // ... {b - a + 1 - MAX_METHOD_LINES} more line(s) of this method not shown"))
        links = [{"decompiled_lines": [a + 1, b + 1], "identities": method_map.identities_for_range(a + 1, b + 1) if method_map else []} for a, b in chosen]
        return {"kind": "methods", "methods": len(naming), "lines": shown, "bytecode": links}
    declared = next((i for i, line in enumerate(lines) if re.search(r"\b(?:class|interface|enum)\s+\w+", line)), 0)
    shown = [(i + 1, lines[i]) for i in range(declared, min(len(lines), declared + MAX_HEADER_LINES))]
    return {"kind": "header", "methods": 0, "lines": shown, "bytecode": []}


def _locate(trees: dict[str, dict], location: str) -> Path | None:
    tree_id, _, jar_rel = location.partition(":")
    return trees[tree_id]["path"] / jar_rel if tree_id in trees else None


def _link_methods(folder: Path, outer: str, index: dict[str, list[dict]] | None, index_note: str, vineflower: str) -> None:
    """Write the method map beside `<outer>.java` (82.8): bytecode method identity -> decompiled line range, from Vineflower's pairs and the line tables."""
    lines_file = folder / f"{outer}.lines.json"
    try:
        pairs = [(int(a), int(b)) for a, b in json.loads(lines_file.read_text(encoding="utf-8"))["pairs"]]
    except (OSError, ValueError, KeyError, TypeError):
        pairs = []
    spans = method_spans((folder / f"{outer}.java").read_text(encoding="utf-8", errors="replace").splitlines())
    rows: list[dict] = []
    for class_name, details in sorted((index or {}).items()):
        if class_name == outer or class_name.startswith(f"{outer}$"):
            rows += resolve_methods(class_name, details, pairs, spans)
    write_map(folder, outer, pairs, rows, index_note if index is None else "ok", vineflower)


def _decompile_missing(jar: Path, outers: list[str], folder: Path, toolchain: Toolchain, runner) -> dict[str, dict]:
    """Run Vineflower for `outers` into `folder`. What an earlier version left there goes first, or its text would pass for the new one's."""
    out: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="bf-research-classes-") as scratch:
        written, damaged = _extract(jar, outers, Path(scratch))
        present = {outer_name(name) for name in written}
        for outer in outers:
            if outer not in present:
                out[outer] = {"status": "FAILED" if outer in damaged else "NOT_IN_JAR", "path": None, "log": damaged.get(outer, ""), "map": None}
            for stale in (f"{outer}.java", f"{outer}.lines.json", f"{outer}.methods.json"):
                (folder / stale).unlink(missing_ok=True)
        if not present:
            return out
        folder.mkdir(parents=True, exist_ok=True)
        code, log = runner(toolchain, Path(scratch), folder)
    for outer in outers:
        target = folder / f"{outer}.java"
        if outer in present:
            made = target.is_file()
            out[outer] = {"status": "DECOMPILED" if made else "FAILED", "path": target if made else None, "map": None,
                          "log": damaged.get(outer, "") if made else f"exit {code}: {log.strip()[-200:]}"}
    return out


def decompile_jar_classes(jar: Path, sha: str, outers: list[str], cache: Path, toolchain: Toolchain, runner, indexer=None) -> dict[str, dict]:
    """Per outer class: {"status": CACHED|DECOMPILED|FAILED|NOT_IN_JAR, "path", "log", "map"}. A cached class is one this Vineflower version made (each
    class's own map says which did; the jar's `meta.json` spoke for all of them); a map made without the bytecode helper is made again."""
    folder = cache / sha
    maps = {outer: MethodMap.load(folder, outer) for outer in outers}
    cached = {outer: found for outer, found in maps.items() if found and found.vineflower == toolchain.vineflower_version and (folder / f"{outer}.java").is_file()}
    out: dict[str, dict] = {outer: {"status": "CACHED", "path": folder / f"{outer}.java", "log": "", "map": found} for outer, found in cached.items()}
    todo = [outer for outer in outers if outer not in cached]
    if todo:
        out |= _decompile_missing(jar, todo, folder, toolchain, runner)
    unlinked = [outer for outer, info in out.items() if info["path"] and (info["map"] is None or info["map"].index != "ok")]
    if unlinked:
        index, note = (indexer or jar_method_index)(jar)
        for outer in unlinked:
            _link_methods(folder, outer, index, note, toolchain.vineflower_version)
            out[outer]["map"] = MethodMap.load(folder, outer)
    if todo and folder.is_dir():
        atomic_write_json(folder / "meta.json", {"schema_version": 1, "jar_sha256": sha, "vineflower": toolchain.vineflower_version, "jdk": toolchain.jdk,
                                                 "label": STATIC, "note": "derived reading aid; the bytecode stays authoritative"})
    return out


def decompile_report_classes(trees: dict[str, dict], rows: list[dict], matcher: Matcher, cache: Path | None, max_classes: int, home: Path | None = None) -> dict:
    """The report's `decompiled` section. Never raises for a missing tool or a failed class: those become `status` fields."""
    if not rows:
        return {"status": "NO_CLASSES", "note": "the search found no jar class for the feature terms", "classes": [], "label": STATIC}
    toolchain, why = find_toolchain(home)
    if toolchain is None:
        return {"status": "MISSING", "note": why, "how_to_get": HOW_TO_GET, "classes": [], "candidates": len(rows), "label": STATIC}
    selected = rows[:max_classes]
    work = tempfile.TemporaryDirectory(prefix="bf-research-cache-") if cache is None else None
    base = Path(work.name) if work else cache
    try:
        classes = _decompile_selected(trees, selected, matcher, base, toolchain)
    finally:
        if work:
            work.cleanup()
    return {"status": "DONE", "vineflower": toolchain.vineflower_version, "jdk": toolchain.jdk, "candidates": len(rows), "decompiled_classes": len(classes),
            "max_classes": max_classes, "cache": str(cache) if cache else "(not kept: no --write)", "classes": classes, "label": STATIC,
            "note": "STATIC derived reading aid (decompiled by Vineflower); the bytecode stays authoritative and this text is never written into a workspace"}


def _decompile_selected(trees: dict[str, dict], selected: list[dict], matcher: Matcher, base: Path, toolchain: Toolchain, runner=None) -> list[dict]:
    """Each selected class is decompiled from every distinct jar (by hash) that holds it, so an old tree's version is read beside the working one."""
    runner = runner or run_vineflower
    shas: dict[Path, str] = {}
    versions: dict[tuple[str, str], dict] = {}
    jar_of: dict[str, Path] = {}
    for row in selected:
        for location in row["jars"]:
            jar = _locate(trees, location)
            if jar is None or not jar.is_file():
                continue
            sha = shas.setdefault(jar, jar_sha256(jar))
            jar_of.setdefault(sha, jar)
            entry = versions.setdefault((row["entry"], sha), {"row": row, "trees": []})
            tree_id = location.partition(":")[0]
            if tree_id not in entry["trees"]:
                entry["trees"].append(tree_id)
    results = []
    for sha, jar in sorted(jar_of.items()):
        outers = sorted({entry for (entry, s) in versions if s == sha})
        done = decompile_jar_classes(jar, sha, outers, base, toolchain, runner)
        for outer in outers:
            info, row = done[outer], versions[(outer, sha)]["row"]
            text = info["path"].read_text(encoding="utf-8", errors="replace") if info["path"] else ""
            cut: dict = excerpt(text, matcher, info.get("map")) if text else {"kind": "none", "methods": 0, "lines": [], "bytecode": []}
            results.append({"class": row["class"], "trees": versions[(outer, sha)]["trees"], "jar": jar.name, "jar_sha256": sha, "status": info["status"], "log": info["log"],
                            "excerpt": {**cut, "lines": [[n, t] for n, t in cut["lines"]]}, "label": STATIC})
    return sorted(results, key=lambda r: (r["class"], r["jar_sha256"]))

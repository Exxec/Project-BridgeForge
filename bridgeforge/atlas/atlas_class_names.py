"""Mod Atlas `class defines` facts the code extractors missed (ROADMAP-3 94.G5 slice 3, 2026-12-20), so the gene class check
(`genome/class_collisions.py`) never reads a class as unclaimed when the atlas simply did not see it.

Before this slice the atlas held a `class defines` fact only for a top-level class it could parse (`atlas_jar`) or a loose
script whose class header its regex found (`atlas_code`); 49,477 of them over 398 mods in the 2026-10-12 atlas, and none for
vanilla. The gaps, each of which would make a class collision read as clean:
- a jar class entry that cannot be read (bad CRC, a compression Python lacks, over `MAX_CLASS_BYTES`) or that `parse_class`
  refuses left no fact: it now gets one named from its entry, UNKNOWN (`dropped_class_fact`);
- a loose script whose header the regex misses left none: it gets one from its `package` line and file stem, UNKNOWN
  (`atlas_code._loose_class_facts`); a second top-level class in one script (Janino compiles it under its own name) gets
  one too (`source_class_names`);
- a top-level class whose simple name holds `$` (generated or obfuscated code) was taken for a nested class: a `$` name is
  nested only when its outer class is in the same jar (`is_nested`);
- vanilla's code was not read beyond its star systems: its class names are now facts (`vanilla_class_facts`), from the entry
  names of every jar in the core folder and the declarations of its loose `data/**/*.java`. Names only; the atlas still
  reads no other vanilla code, and nothing here parses a vanilla class.
A nested class (`A$B` beside `A`) is not a fact, as before: a class is joined on its top-level name, and a host defining `A`
defines the namespace `A$B` lives in. The atlas's `atlas-index` marker moved to `registrations-2`, so a reader can tell an
atlas built with these facts from one built before them. Review 2026-12-20 found the `$`, second-class, package-spacing and
multi-release cases.
"""
from __future__ import annotations

import re
from pathlib import Path

from .atlas_data import Fact

CORE_JAR_EVIDENCE = "core jar"
CORE_LOOSE_EVIDENCE = "core loose script"
NOT_READ_EVIDENCE = "jar class entry not read"
_PACKAGE = re.compile(r"^\s*package\s+([\w.\s]+?)\s*;", re.MULTILINE)  # Java allows `package a. b;`
_DECLARATION = re.compile(r"(?<![\w$.])(?:class|interface|enum)\s+([A-Za-z_$][\w$]*)")
_VERSIONED = re.compile(r"^META-INF/versions/\d+/")  # a multi-release jar's entry holds the class its path names below this


def entry_class_name(entry: str) -> str | None:
    """The binary name a jar entry holds (`a/b/C$D.class` -> `a.b.C$D`), or None for an entry that is not a plain class path."""
    entry = _VERSIONED.sub("", entry.replace("\\", "/"))
    if not entry.endswith(".class") or entry.startswith("/") or any(p in ("", ".", "..") for p in entry.split("/")):
        return None
    return entry[: -len(".class")].replace("/", ".")


def top_level(binary: str) -> str:
    """The top-level class a binary name sits in: `a.b.C$D$E` -> `a.b.C`."""
    package, _, simple = binary.rpartition(".")
    outer = simple.split("$", 1)[0] or simple  # a name starting with `$` keeps its own text
    return f"{package}.{outer}" if package else outer


def is_nested(binary: str, known: set[str]) -> bool:
    """Whether a `$` name is a nested class: its outer class is among `known` (the binary names beside it)."""
    return "$" in binary.rpartition(".")[2] and top_level(binary) != binary and top_level(binary) in known


def _package(text: str) -> str:
    match = _PACKAGE.search(text)
    return re.sub(r"\s+", "", match.group(1)) + "." if match else ""


def source_class_name(text: str, stem: str) -> str:
    """A loose script's class name as the game looks it up: its `package` line (comments blanked first) plus the file stem."""
    return _package(text) + stem


def source_class_names(text: str, stem: str) -> list[str]:
    """Every top-level class a loose script declares, the file stem's first: Janino compiles a second top-level class under
    its own name. `text` has its comments blanked; string literals are blanked here, then every brace-nested part."""
    from bridgeforge.scan.scan_javatext import _blank_java_comments  # late: scan's package pulls in much of bridgeforge

    blank, top, depth = _blank_java_comments(text, strings=True), [], 0
    for char in blank:
        depth += char == "{"
        top.append(char if depth == 0 else " ")
        depth -= char == "}" and depth > 0
    package = _package(text)
    others = sorted({name for name in _DECLARATION.findall("".join(top)) if name != stem})
    return [package + stem] + [package + name for name in others]


def dropped_class_fact(entry: str, why: str, known: set[str] = frozenset()) -> Fact | None:
    """The fact for a top-level jar class entry the extractor could not read or parse; its file is set by the caller. A
    nested entry (its outer class among `known`) gives none: its outer class has its own entry."""
    name = entry_class_name(entry)
    if name is None or is_nested(name, known):
        return None
    return Fact("class", name, "defines", "", 0, f"{NOT_READ_EVIDENCE}: {why}"[:200], "UNKNOWN")


def vanilla_class_facts(root: Path) -> list[Fact]:
    """vanilla's top-level class names: every `*.jar` in the core folder (the game's classpath is a subset) by entry name,
    through the shared bounded jar walk, and its loose `data/**/*.java`. A jar that cannot be opened is a `jar unreadable`
    fact; an entry that cannot be read still gives its name."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.scan.scanner import _blank_java_comments

    facts: list[Fact] = []
    for jar in sorted(root.glob("*.jar")):
        rel = jar.relative_to(root).as_posix()
        unreadable: list[str] = []
        skipped: list[str] = []
        names = {name for _jar, name, _data in iter_class_files_in_jars([jar], unreadable, skipped_entries=skipped)}
        names |= {item.removeprefix(f"{jar}!").split(": ", 1)[0] for item in skipped}
        if unreadable:
            facts.append(Fact("jar", rel, "unreadable", rel, 0, unreadable[0][-200:], "UNKNOWN"))
        binaries = {entry: entry_class_name(entry) for entry in names}
        known = {b for b in binaries.values() if b}
        facts += [Fact("class", binary, "defines", f"{rel}!{entry}", 0, CORE_JAR_EVIDENCE, "SAFE")
                  for entry, binary in sorted(binaries.items()) if binary and not is_nested(binary, known)]
    data_dir = root / "data"
    for path in sorted(data_dir.rglob("*.java")) if data_dir.is_dir() else []:
        try:
            text = _blank_java_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        facts += [Fact("class", name, "defines", path.relative_to(root).as_posix(), 0, CORE_LOOSE_EVIDENCE, "SAFE")
                  for name in source_class_names(text, path.stem)]
    return facts

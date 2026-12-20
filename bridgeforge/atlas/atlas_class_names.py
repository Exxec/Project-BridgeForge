"""Mod Atlas `class defines` facts the code extractors missed (ROADMAP-3 94.G5 slice 3, 2026-12-20), so the gene class check
(`genome/class_collisions.py`) never reads a class as unclaimed when the atlas simply did not see it.

Before this slice the atlas held a `class defines` fact only for a top-level class it could parse (`atlas_jar`) or a loose
script whose class header its regex found (`atlas_code`); 49,477 of them over 398 mods in the 2026-10-12 atlas, and none for
vanilla. Three gaps, each of which would make a class collision read as clean:
- a jar class entry that cannot be read (bad CRC, a compression Python lacks, over `MAX_CLASS_BYTES`) or that `parse_class`
  refuses left no fact: it now gets one named from its entry, UNKNOWN (`dropped_class_fact`);
- a loose script whose header the regex misses left none: it gets one from its `package` line and file stem, UNKNOWN
  (`atlas_code._loose_class_facts`);
- vanilla's code was not read beyond its star systems: its class names are now facts (`vanilla_class_facts`), from the entry
  names of every jar in the core folder and the `package` line and stem of its loose `data/**/*.java`. Names only; the
  atlas still reads no other vanilla code, and nothing here parses a vanilla class.
Nested classes (`A$B`) are not facts, as before: a class is joined on its top-level name, and a host defining `A` defines
the namespace `A$B` lives in. The atlas's `atlas-index` marker moved to `registrations-2`, so a reader can tell an atlas
built with these facts from one built before them.
"""
from __future__ import annotations

from pathlib import Path

from .atlas_data import Fact

CORE_JAR_EVIDENCE = "core jar"
CORE_LOOSE_EVIDENCE = "core loose script"
NOT_READ_EVIDENCE = "jar class entry not read"


def entry_class_name(entry: str) -> str | None:
    """The binary name a jar entry holds (`a/b/C$D.class` -> `a.b.C$D`), or None for an entry that is not a plain class path."""
    entry = entry.replace("\\", "/")
    if not entry.endswith(".class") or entry.startswith("/") or any(p in ("", ".", "..") for p in entry.split("/")):
        return None
    return entry[: -len(".class")].replace("/", ".")


def top_level(binary: str) -> str:
    """The top-level class a binary name sits in: `a.b.C$D$E` -> `a.b.C`."""
    package, _, simple = binary.rpartition(".")
    outer = simple.split("$", 1)[0] or simple  # a name starting with `$` keeps its own text
    return f"{package}.{outer}" if package else outer


def source_class_name(text: str, stem: str) -> str:
    """A loose script's class name as the atlas names it: its `package` line (comments blanked first) plus the file stem."""
    from .atlas_code import _PACKAGE_RE  # late: atlas_code's jar side imports this module

    package = _PACKAGE_RE.search(text)
    return (package.group(1) + "." if package else "") + stem


def dropped_class_fact(entry: str, why: str) -> Fact | None:
    """The fact for a top-level jar class entry the extractor could not read or parse; its file is set by the caller. A
    nested entry gives none: the fact would be its outer class's, which has its own entry."""
    name = entry_class_name(entry)
    if name is None or "$" in name.rpartition(".")[2]:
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
        names |= {item.rsplit("!", 1)[-1].split(": ", 1)[0] for item in skipped}
        if unreadable:
            facts.append(Fact("jar", rel, "unreadable", rel, 0, unreadable[0][-200:], "UNKNOWN"))
        for entry in sorted(names):
            binary = entry_class_name(entry)
            if binary and "$" not in binary.rpartition(".")[2]:
                facts.append(Fact("class", binary, "defines", f"{rel}!{entry}", 0, CORE_JAR_EVIDENCE, "SAFE"))
    data_dir = root / "data"
    for path in sorted(data_dir.rglob("*.java")) if data_dir.is_dir() else []:
        try:
            text = _blank_java_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        facts.append(Fact("class", source_class_name(text, path.stem), "defines", path.relative_to(root).as_posix(), 0,
                          CORE_LOOSE_EVIDENCE, "SAFE"))
    return facts

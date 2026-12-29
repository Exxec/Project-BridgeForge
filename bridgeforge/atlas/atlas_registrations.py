"""Mod Atlas facts for what registers a combat plugin, a star system or a custom start (ROADMAP-3 94.G5 slice 2, 2026-12-19).

The first gene-collision join (`genome/collisions.py`) could not check 9 of the bank's 423 ids: the anchors of P2
(`combat-plugin`), P3 (`star-system`) and P4 (`custom-start`), and 6 nested settings.json pointers. These facts make them
joinable, by what registers each one:
- `setting-path`: a leaf under settings.json's `plugins` map (`/plugins/<key>`, the registration a `combat-plugin:<key>`
  gene is) or a `graphics` category (`/graphics/<category>/<key>`), under its full JSON Pointer (RFC 6901, the text
  `genome.closure.pointer` writes). Category objects are not facts: every mod with a `graphics` block has one (the first
  join found 148 mods per pilot that way). Other nested keys are not indexed.
- `star-system`: the name passed to `SectorAPI.createStarSystem`, the id a `star-system:<name>` gene carries. In a jar it is
  read as the gene describer reads it (`atlas_classfile.last_argument_constants`, which follows a local assigned from one
  constant: Eridani's `String systemName = ...; createStarSystem(systemName)`); a name it cannot read, or a class that
  names createStarSystem and cannot be read, is a `<dynamic>` fact. In a loose script a string-literal argument is the name
  and any other argument a `<dynamic>` fact. Vanilla creates systems in both: 24 in loose `data/scripts/world/*.java`
  (`Corvus` in SectorGen.java) and more in `starfarer.api.jar` (`Limbo`, `Unknown Location`, `Deep Space` from three
  classes, and a computed name in `procgen/StarSystemGenerator`; RC10, review 2026-12-19). Both are read for this alone: the
  atlas indexes no other vanilla code. A `<dynamic>` fact means the mod may create any system, so the join cannot clear a
  `star-system` id against it.
- `custom-start`: each `starts[].id` of Nexerelin's `data/config/exerelin/customStarts.json` (`genome.gene.CUSTOM_STARTS_FILE`).
  Vanilla 0.98.5a registers no custom starts: RC10's `data/` has no customStarts file (checked 2026-12-19).
Every indexed mod also gets one `atlas-index` marker fact, so a reader can tell a mod indexed with these kinds from one indexed
before them: an empty answer from an older atlas means "not indexed", never "no other mod".

What the game does when two mods register the same key, system name or start id is not proven here; the join reports it as a
definition of the same id by both. Vanilla itself creates "Deep Space" from three classes, so a shared system name is not
proven to be a load-time collision.
"""
from __future__ import annotations

import re
from pathlib import Path

from .atlas_data import SETTINGS_PATH, Fact, _read_json

REGISTRATION_KINDS = frozenset({"setting-path", "star-system", "custom-start"})
INDEX_MARKER_KIND = "atlas-index"
INDEX_MARKER_ID = "registrations-2"  # 2: class names of vanilla and of unread classes (94.G5 slice 3)
SPEC_MARKER_ID = "spec-ids-1"  # variants by variantId, skins one folder down, projectiles (106.3)
READ_MARKER_ID = "read-errors-1"  # says which files could not be read (`atlas_unread`, 106.3)
NESTED_SETTINGS_DEPTH = {"plugins": 1, "graphics": 2}  # keys below the top-level key that name one registration
CUSTOM_STARTS_PATH = "data/config/exerelin/customStarts.json"
CREATE_SYSTEM = ("createStarSystem", "(Ljava/lang/String;)Lcom/fs/starfarer/api/campaign/StarSystemAPI;")
_CREATE_SYSTEM_SOURCE = re.compile(r'createStarSystem\s*\(\s*"([^"\\\n]+)"\s*\)')
_CREATE_SYSTEM_CALL = re.compile(r"\bcreateStarSystem\s*\(")
VANILLA_API_JAR = "starfarer.api.jar"


def marker() -> Fact:
    return Fact(INDEX_MARKER_KIND, INDEX_MARKER_ID, "covers", "", 0,
                "indexed for setting-path, star-system and custom-start facts (94.G5 slice 2) and every class name (slice 3)", "SAFE")


def spec_marker() -> Fact:
    """A marker of its own, so that the answers an atlas without it can give (classes, registrations) stay good."""
    return Fact(INDEX_MARKER_KIND, SPEC_MARKER_ID, "covers", "", 0,
                "indexed for variants and skins as the game lists them, and for projectile ids (106.3)", "SAFE")


def read_marker() -> Fact:
    return Fact(INDEX_MARKER_KIND, READ_MARKER_ID, "covers", "", 0,
                "indexed with a fact for each data file and class that could not be read (106.3)", "SAFE")


def pointer_token(key: object) -> str:
    """One RFC 6901 reference token: `~` is `~0`, `/` is `~1`."""
    return str(key).replace("~", "~0").replace("/", "~1")


def indexed_setting_path(tokens: list[str]) -> bool:
    """Whether the atlas holds `setting-path` facts of this shape (the keys a pointer walks)."""
    return bool(tokens) and len(tokens) == 1 + NESTED_SETTINGS_DEPTH.get(tokens[0], -1)


def _key_line(text: str, key: str, start: int) -> tuple[int, int]:
    """(line, offset) of `"key":` at or after `start`; (0, start) when it is not found."""
    match = re.compile(r'"' + re.escape(key) + r'"\s*:').search(text, start)
    return (text.count("\n", 0, match.start()) + 1, match.end()) if match else (0, start)


def setting_path_facts(data: dict, text: str) -> list[Fact]:
    facts = []
    for top, depth in NESTED_SETTINGS_DEPTH.items():
        value = data.get(top)
        if not isinstance(value, dict):
            continue
        _, at = _key_line(text, top, 0)
        facts += _leaves(value, [top], depth, text, at)
    return facts


def _leaves(value: dict, path: list[str], depth: int, text: str, at: int) -> list[Fact]:
    facts = []
    for key, child in value.items():
        line, after = _key_line(text, str(key), at)
        if depth > 1:
            facts += _leaves(child, [*path, str(key)], depth - 1, text, after) if isinstance(child, dict) else []
            continue
        ptr = "/" + "/".join(pointer_token(token) for token in [*path, key])
        evidence = child if isinstance(child, str) else type(child).__name__
        facts.append(Fact("setting-path", ptr, "sets", SETTINGS_PATH, line, str(evidence)[:120], "SAFE"))
    return facts


def custom_start_facts(root: Path) -> list[Fact]:
    path = root / CUSTOM_STARTS_PATH
    data, unread = _read_json(path, CUSTOM_STARTS_PATH, ("custom-start",))
    starts = data.get("starts") if isinstance(data, dict) else None
    if not isinstance(starts, list):
        return unread
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    facts = []
    for start in starts:
        ident = start.get("id") if isinstance(start, dict) else None
        if isinstance(ident, str) and ident:
            match = re.search(r'"id"\s*:\s*"' + re.escape(ident) + '"', text)
            line = text.count("\n", 0, match.start()) + 1 if match else 0
            facts.append(Fact("custom-start", ident, "defines", CUSTOM_STARTS_PATH, line,
                              f"className={start.get('className')}"[:120], "SAFE"))
    return facts


def source_star_system_facts(text: str, rel: str) -> list[Fact]:
    """Each `createStarSystem(...)` in one loose script whose comments are blanked: the name when it is a string literal,
    else a `<dynamic>` fact."""
    facts = []
    for call in _CREATE_SYSTEM_CALL.finditer(text):
        line = text.count("\n", 0, call.start()) + 1
        literal = _CREATE_SYSTEM_SOURCE.match(text, call.start())
        facts.append(Fact("star-system", literal.group(1), "defines", rel, line, "createStarSystem string literal (loose script)",
                          "REVIEW") if literal else
                     Fact("star-system", "<dynamic>", "defines", rel, line,
                          "createStarSystem with an argument that is not a string literal (loose script)", "UNKNOWN"))
    return facts


def vanilla_star_system_facts(root: Path) -> list[Fact]:
    """The systems vanilla creates: its loose scripts and its API jar, the only vanilla code the atlas reads."""
    jar = root / VANILLA_API_JAR
    return loose_star_system_facts(root) + (jar_star_system_facts(root, jar) if jar.is_file() else [])


def jar_star_system_facts(root: Path, jar: Path) -> list[Fact]:
    """The systems one jar's classes create, through the shared bounded jar walk; a jar it cannot open, or a class entry it
    cannot read, is a `<dynamic>` fact."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars

    rel = jar.relative_to(root).as_posix()
    unreadable: list[str] = []
    skipped: list[str] = []
    facts = []
    for _jar, name, data in iter_class_files_in_jars([jar], unreadable, skipped_entries=skipped):
        facts += class_star_system_facts(data, f"{rel}!{name}")
    if unreadable or skipped:
        facts.append(Fact("star-system", "<dynamic>", "defines", rel, 0,
                          f"the jar or {len(skipped)} class entry(ies) cannot be read for createStarSystem calls", "UNKNOWN"))
    return facts


def loose_star_system_facts(root: Path) -> list[Fact]:
    """The systems a folder's loose `data/**/*.java` scripts create (vanilla's: the atlas reads no other vanilla script)."""
    from bridgeforge.scan.scanner import _blank_java_comments

    data_dir = root / "data"
    facts = []
    for path in sorted(data_dir.rglob("*.java")) if data_dir.is_dir() else []:
        try:
            text = _blank_java_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        facts += source_star_system_facts(text, path.relative_to(root).as_posix())
    return facts


def class_star_system_facts(data: bytes, rel: str) -> list[Fact]:
    """The systems one jar class creates; a name the scan cannot read, or a class naming createStarSystem that cannot be read,
    is a `<dynamic>` fact."""
    import struct

    from .atlas_classfile import ClassFormatError, iter_method_code, last_argument_constants

    if CREATE_SYSTEM[0].encode() not in data:
        return []
    facts = []
    try:
        for owner, method, code, pool, params in iter_method_code(data):
            for _owner, _name, _desc, name in last_argument_constants(
                    code, pool, lambda _o, name, desc: (name, desc) == CREATE_SYSTEM, params):
                where = f"{owner.replace('/', '.')}.{method}"
                facts.append(Fact("star-system", name, "defines", rel, 0, f"createStarSystem in {where} (jar call site)", "REVIEW")
                             if name else Fact("star-system", "<dynamic>", "defines", rel, 0,
                                               f"createStarSystem in {where}: a name the scan cannot read", "UNKNOWN"))
    except (ClassFormatError, struct.error, IndexError, KeyError, ValueError):  # ValueError: a malformed descriptor (review)
        return [Fact("star-system", "<dynamic>", "defines", rel, 0, "a class naming createStarSystem that cannot be read", "UNKNOWN")]
    return facts

"""Translation export / prefill / apply / check for mods whose player-visible text is not English.

Built for Starsector's own lenient formats, so no input normalisation is needed:
- CSV: raw cell spans (quoted or not, padded rows, embedded newlines)
- JSON-like (.json/.faction/.ship/.variant/.wpn/.proj/.skin/.system): string literals and object
  keys, found by a path-tracking tokenizer that understands # and // comments, single quotes and
  barewords
- loose Janino .java scripts outside src/: string literals
- loaded jars: CONSTANT_Utf8 entries referenced by CONSTANT_String (string literals only)

Every unit has a stable id, and export records a hash per file. `apply` refuses changed sources,
works on a copy (or an explicit in-place working copy), edits only each unit's exact span, and
re-verifies CSV structure, JSON-like parsing and class-file parsing afterwards.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .game_csv import loader_rows, text_of
from .safeio import safe_rmtree
from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
from bridgeforge.scan.scanner import _loaded_mod_jars, _parse_class_file, _parse_json
from bridgeforge.zipsafe import ENTRY_ERRORS, MAX_CLASS_BYTES, read_limited
# Reading each file format lives in translation_formats (96.5 A6) and writing it in translation_apply; TranslationError is this module's error.
from .translation_apply import plan_files, write_files
from .translation_formats import (MAX_TRANSLATION_BYTES, NOT_UTF8, TranslationError, _aligned_reference_constants, _class_string_constants,
                                  _csv_cells, _csv_row_keys, _enum_constant_names, _has_cjk, _lookup_path, _translation_csv_text, _units)
from bridgeforge.file_hash import sha256_file as _sha256  # 96.5 A10

SCHEMA_VERSION = 1
EXCLUDED_DIRS = {"src", "out", "build", "target", ".idea", ".vscode", ".git", "__macosx", "meta-inf", "disabled_files", "reports", "scratch"}
# Tokens a translation must carry over unchanged: Java format specifiers, Starsector $variables and
# the \u0001 highlight marker used by getText/format helpers.
# No space flag and only real conversion letters, so English prose like "50% faster" is not a token.
# $variables are ASCII-only: Python's \w also matches CJK, so "$LTHS_Person1标记的NPC" would otherwise
# swallow the Chinese sentence into one "placeholder" no translation can keep (Mirfak rules notes).
# A dot belongs to a $variable only when a name follows it ($player.name), never a sentence period
# ("... $playerName." in Blackrock's rules text).
_PLACEHOLDER = re.compile(r"%(?:\d+\$)?[-#+0,(]*\d*(?:\.\d+)?[sdfxXeEgGcbhno%]|\$[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*|\x01")


# ---- shared helpers ------------------------------------------------------------------------------


def _is_excluded(rel: Path) -> bool:
    # src-decompiled*/ is BridgeForge's decompile of a jar, never loaded: its strings are the jar's own, exported from
    # the jar (FlowerGod 2026-09-29: 960 duplicate entries from src-decompiled/).
    return any(part.lower() in EXCLUDED_DIRS or part.lower() == ".ssmt-backup" or part.lower().startswith("src-decompiled") for part in rel.parts[:-1])


def _mod_id(mod_dir: Path) -> str:
    try:
        data, _ = _parse_json((mod_dir / "mod_info.json").read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TranslationError(f"{mod_dir / 'mod_info.json'} is missing or unreadable: {exc}") from exc
    return str(data.get("id") or "") if isinstance(data, dict) else ""


# ---- export --------------------------------------------------------------------------------------

def _jar_units(rel: str, path: Path, unread: list[str]) -> Iterator[dict]:
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.endswith(".class") or name.rsplit("/", 1)[-1].startswith("._"):  # the latter: macOS's notes on a file
                continue
            try:
                strings = _strings_of(read_limited(archive, name, MAX_CLASS_BYTES))
            except (*ENTRY_ERRORS, ValueError) as exc:
                # The Chinese Nightcross jar had entries with bad CRCs; report, don't abort.
                unread.append(f"{rel}!{name}: {exc}")
                continue
            for index, value in strings.items():
                if _has_cjk(value):
                    yield {"id": f"jar:{rel}!{name[:-6]}#{index}", "file": rel, "kind": "jar", "context": {"class": name[:-6], "cp_index": index}, "source": value}


def _class_units(rel: str, path: Path, _unread: list[str]) -> Iterator[dict]:
    if path.stat().st_size > MAX_TRANSLATION_BYTES:
        raise OSError("Class exceeds size limit")
    for index, value in _strings_of(path.read_bytes()).items():
        if _has_cjk(value):
            yield {"id": f"class:{rel}#{index}", "file": rel, "kind": "class", "context": {"cp_index": index}, "source": value}


def _strings_of(data: bytes) -> dict[int, str]:
    try:
        if _parse_class_file(data) is not None:
            return _class_string_constants(data)
    except (IndexError, KeyError) as exc:
        raise ValueError(f"Invalid class file ({exc!r})") from exc
    raise ValueError("Invalid class file")


def export_translation(mod_dir: Path) -> dict[str, Any]:
    """Collect every non-English (CJK) player-visible string with a stable id; never writes the mod."""
    mod_dir = Path(mod_dir).expanduser().resolve()
    mod_id = _mod_id(mod_dir)
    entries: list[dict] = []
    hashes: dict[str, str] = {}
    unreadable: list[str] = []
    jars = {jar.resolve() for jar in _loaded_mod_jars(mod_dir)}
    for path in sorted(p for p in mod_dir.rglob("*") if p.is_file()):
        rel_path = path.relative_to(mod_dir)
        if _is_excluded(rel_path):
            continue
        rel = rel_path.as_posix()
        if path.suffix.lower() == ".jar" and path.resolve() not in jars:
            continue
        read = {".jar": _jar_units, ".class": _class_units}.get(path.suffix.lower(), _units)
        found: list[dict] = []
        try:
            found.extend(read(rel, path, unreadable))
        except UnicodeDecodeError:
            unreadable.append(f"{rel}: {NOT_UTF8}")
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            unreadable.append(f"{rel}: {exc}")
        if found:
            hashes[rel] = _sha256(path)
            entries.extend(found)
    for entry in entries:
        entry["translation"] = ""
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "TRANSLATION_EXPORT",
        "mod_id": mod_id,
        "source_language": "zh",
        "target_language": "en",
        "instructions": (
            "Translate each entries[].source into natural Starsector English in entries[].translation "
            "(or fill glossary[source] once for repeated strings). Keep %s/%d/$variables/\\u0001 markers, "
            "ids, file paths and punctuation structure unchanged. json-key entries are identifiers used as "
            "keys (e.g. designTypeColors): translate them exactly like the matching tech/manufacturer text."
        ),
        "file_hashes": hashes,
        "unreadable": unreadable,
        "entry_count": len(entries),
        "unique_source_count": len({e["source"] for e in entries}),
        "entries": entries,
        "glossary": {},
    }


# ---- prefill -------------------------------------------------------------------------------------

def prefill_from_record(document: dict, record_paths: list[Path]) -> dict[str, int]:
    """Fill blanks from zh/en record files: JSON arrays of objects with "zh" and "en" (or "c")."""
    pairs: dict[str, set[str]] = defaultdict(set)
    unreadable = 0
    for record in record_paths:
        for path in sorted(Path(record).rglob("*.json")) if Path(record).is_dir() else [Path(record)]:
            try:
                items = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):  # not JSON, or not UTF-8
                unreadable += 1
                continue
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict) and isinstance(item.get("zh"), str) and isinstance(item.get("en", item.get("c")), str):
                    pairs[item["zh"]].add(str(item.get("en", item.get("c"))))
    filled = ambiguous = 0
    for entry in document["entries"]:
        if entry["translation"]:
            continue
        options = pairs.get(entry["source"], set())
        if len(options) == 1:
            entry["translation"] = next(iter(options))
            entry["provenance"] = "record"
            filled += 1
        elif options:
            entry["candidates"] = sorted(options)
            ambiguous += 1
    return {"filled": filled, "ambiguous": ambiguous, **({"unreadable_files": unreadable} if unreadable else {})}


def prefill_from_reference(document: dict, mod_dir: Path, reference_dir: Path) -> dict[str, int]:
    """Fill blanks from an English copy of the same mod: CSV by row key + column, JSON-like by path,
    jar string constants by index when the class layout matches (see _aligned_reference_constants).

    Then spread each learned source -> English pair to other entries with the identical source.
    """
    mod_dir, reference_dir = Path(mod_dir).resolve(), Path(reference_dir).resolve()
    csv_cache: dict[str, dict] = {}
    json_cache: dict[str, Any] = {}
    jar_cache: dict[tuple, dict | None] = {}
    filled = 0
    unreadable: set[str] = set()
    learned: dict[str, set[str]] = defaultdict(set)
    for entry in document["entries"]:
        if entry["translation"] or entry["kind"] not in ("csv", "json", "jar"):
            continue
        ref_path = reference_dir / entry["file"]
        if not ref_path.is_file():
            continue
        english = None
        if entry["kind"] == "jar":
            key = (entry["file"], entry["context"]["class"])
            if key not in jar_cache:
                try:
                    jar_cache[key] = _aligned_reference_constants(mod_dir / entry["file"], ref_path, entry["context"]["class"])
                except (*ENTRY_ERRORS, IndexError, ValueError):  # damaged or too large: counted, and nothing of the class is used
                    unreadable.add(entry["file"])
                    jar_cache[key] = None
            table = jar_cache[key]
            english = table.get(int(entry["context"]["cp_index"])) if table else None
        elif entry["kind"] == "csv":
            if entry["file"] not in csv_cache:
                try:
                    text, _, _ = _translation_csv_text(ref_path.read_bytes())
                except UnicodeDecodeError:  # counted: nothing of this file is used
                    unreadable.add(entry["file"])
                    text = ""
                cells = list(_csv_cells(text, entry["file"]))
                header, keys = _csv_row_keys(cells)
                cell_texts: dict[tuple, str] = {}
                for row, col, s, e, value, q in cells:
                    if row and col < len(header):
                        cell_texts[(keys.get(row), header[col])] = text_of(value)
                csv_cache[entry["file"]] = cell_texts
            english = csv_cache[entry["file"]].get((entry["context"]["row"], entry["context"]["column"]))
        else:
            if entry["file"] not in json_cache:
                try:
                    json_cache[entry["file"]], _ = _parse_json(ref_path.read_text(encoding="utf-8-sig"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    json_cache[entry["file"]] = None
            english = _lookup_path(json_cache[entry["file"]], tuple(entry["context"]["path"]))
        if isinstance(english, str) and english.strip() and not _has_cjk(english):
            if _placeholders(english) != _placeholders(entry["source"]) or option_id_problem(entry, english):
                # The port changed this text since the English copy (e.g. Blackrock's brfluxmod
                # description gained a %s): the old English is stale. Keep it only as a hint.
                entry["reference_hint"] = english
                continue
            entry["translation"] = english
            entry["provenance"] = "reference"
            learned[entry["source"]].add(english)
            filled += 1
    spread = 0
    for entry in document["entries"]:
        if not entry["translation"] and len(learned.get(entry["source"], ())) == 1:
            entry["translation"] = next(iter(learned[entry["source"]]))
            entry["provenance"] = "reference-same-text"
            spread += 1
    return {"filled": filled, "spread": spread, **({"unreadable_files": len(unreadable)} if unreadable else {})}


# ---- apply ---------------------------------------------------------------------------------------

def _placeholders(text: str) -> Counter:
    # "%%" is a literal percent sign, not a value to carry over: Chinese sources write a full-width "％" that English
    # must write as "%%" where the game runs String.format (hull_mods.csv, as Nexerelin's and SWP's do) and as "%"
    # elsewhere (FlowerGod, 2026-09-29), so it is left out of the comparison on both sides.
    # Format specifiers count by the argument each one consumes (_format_arguments), so "%1$s" and "%s" match.
    return Counter(token for token in _PLACEHOLDER.findall(text) if token != "%%" and not token.startswith("%")) \
        + Counter(f"%{index}{conversion}" for index, conversion in _format_arguments(text))


# "id:text" or "order:id:text", one option per line or per "|". 8,059 of vanilla RC10's 8,082 option lines read so;
# most of the others are comments (2026-12-30).
_OPTION_ID = re.compile(r"(?:^|[\n|])\s*((?:\d+:)?\$?[A-Za-z_][A-Za-z0-9_.-]*)\s*:")


def option_id_problem(entry: dict, value: str) -> str | None:
    """What a translation of a dialogue's options cell did to their ids, or None. The rule that answers an option is found by its id:
    Nightcross's `na_zgr_makePitch11` came back as `zgr_makePitch11`, an option nothing answers (104.68)."""
    if not (entry["id"].startswith("csv:") and entry["id"].endswith(":options")):
        return None
    before, after = _OPTION_ID.findall(entry["source"]), _OPTION_ID.findall(value)
    return None if before == after else f"option ids differ ({before} vs {after})"


_FORMAT_SPEC = re.compile(r"%(?:(\d+)\$)?[-#+0,(]*\d*(?:\.\d+)?([sdfxXeEgGcbhno%])")


def _format_arguments(text: str) -> list[tuple[int, str]]:
    """(argument index, conversion) for each String.format specifier, in the order Java reads them: an unindexed
    one takes the next argument, "%2$s" the second. A reordering translation must index its specifiers;
    FlowerGod's "%s posts an emergency bounty of %d credits on %s" fed the name to %d and crashed
    (IllegalFormatConversionException, GRP5B-20261005), which an unordered count of tokens let through."""
    found, ordinary = [], 0
    for match in _FORMAT_SPEC.finditer(text):
        if match.group(2) == "%":
            continue
        if match.group(1):
            found.append((int(match.group(1)), match.group(2)))
        else:
            ordinary += 1
            found.append((ordinary, match.group(2)))
    return found


def reindex_format_slots(source: str, english: str) -> str | None:
    """The English text with its String.format slots numbered (`%1$s ... %3$d ... %2$s`) so each takes the argument the
    source's slot of the same conversion takes, or None when no such rewrite is needed or provable. The k-th slot of a
    conversion in the English maps to the k-th of that conversion in the source. FlowerGod's "%s ... %d ... %s" against
    the source's "%s ... %s ... %d" fed the person's name to %d (GRP5B-20261005)."""
    src = [m for m in _FORMAT_SPEC.finditer(source) if m.group(2) != "%"]
    eng = [m for m in _FORMAT_SPEC.finditer(english) if m.group(2) != "%"]
    if not src or len(src) != len(eng) or any(m.group(1) for m in eng):
        return None
    source_args = _format_arguments(source)
    used: set[int] = set()
    mapping = []
    for match in eng:
        candidates = [index for index, conversion in source_args if conversion == match.group(2) and index not in used]
        if not candidates:
            return None
        mapping.append(candidates[0])
        used.add(candidates[0])
    if mapping == list(range(1, len(mapping) + 1)):
        return None
    out, last = [], 0
    for match, index in zip(eng, mapping):
        out.append(english[last:match.start()])
        out.append("%" + str(index) + "$" + match.group(0)[1:])
        last = match.end()
    out.append(english[last:])
    rewritten = "".join(out)
    return rewritten if _placeholders(rewritten) == _placeholders(source) else None


def _resolved(document: dict) -> tuple[dict[str, dict], list[str]]:
    glossary = document.get("glossary") or {}
    by_file: dict[str, dict] = defaultdict(dict)
    problems: list[str] = []
    for entry in document["entries"]:
        value = entry.get("translation") or glossary.get(entry["source"], "")
        if not value:
            continue
        if _placeholders(value) != _placeholders(entry["source"]):
            reindexed = reindex_format_slots(entry["source"], value)
            if reindexed is not None:
                if entry["id"] not in document.setdefault("_reindexed", []):
                    document["_reindexed"].append(entry["id"])
                value = reindexed
        if _placeholders(value) != _placeholders(entry["source"]):
            problems.append(f"{entry['id']}: placeholders differ ({sorted(_placeholders(entry['source']).elements())} vs {sorted(_placeholders(value).elements())})")
            continue
        if option_problem := option_id_problem(entry, value):
            problems.append(f"{entry['id']}: {option_problem}")
            continue
        by_file[entry["file"]][entry["id"]] = {**entry, "translation": value}
    return by_file, problems


def apply_translation(mod_dir: Path, document: dict, out_dir: Path | None = None, in_place: bool = False) -> dict[str, Any]:
    """Validate source-bound extensions before applying; linked copies publish as one staged operation."""
    from .translation_contract import apply_with_contract
    try:
        return apply_with_contract(mod_dir, document, out_dir, in_place, export_translation, _apply_translation)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        raise TranslationError(str(exc)) from exc


def _apply_translation(mod_dir: Path, document: dict, out_dir: Path | None = None, in_place: bool = False) -> dict[str, Any]:
    """Write translations into a copy of mod_dir (or into mod_dir itself with in_place=True)."""
    mod_dir = Path(mod_dir).expanduser().resolve()
    if (out_dir is None) == (not in_place):
        raise TranslationError("give exactly one of out_dir or in_place=True")
    changed_sources = [rel for rel, digest in (document.get("file_hashes") or {}).items() if not (mod_dir / rel).is_file() or _sha256(mod_dir / rel) != digest]
    if changed_sources:
        raise TranslationError(f"source files changed since export (re-export first): {changed_sources[:5]}")
    by_file, problems = _resolved(document)
    by_file = _without_enum_names(mod_dir, by_file, problems)
    target = mod_dir if out_dir is None else Path(out_dir).expanduser().resolve()
    if out_dir is not None and target.exists():
        raise TranslationError(f"{target} already exists; choose a new output folder")
    if out_dir is not None and mod_dir in target.parents:
        raise TranslationError("the output folder must not be inside the source mod")
    applied: Counter = Counter()
    reencoded: list[str] = []
    # Every file's new bytes before the first write: a file that could not be read stopped the command with half the mod translated,
    # and the next try said the sources had changed (106.3 A8).
    planned = plan_files(mod_dir, by_file, applied, problems, reencoded)
    try:
        if out_dir is not None:
            _copy_mod(mod_dir, target)
        write_files(target, planned)
    except OSError:
        if out_dir is not None:
            safe_rmtree(target, [target.parent])
        raise
    total = sum(1 for e in document["entries"])
    check = check_translation(target)
    remaining, unreadable = check["leftover_count"], check["unreadable"]
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "TRANSLATION_APPLY",
        "status": "OK" if not problems and remaining == 0 and not unreadable else ("PARTIAL" if sum(applied.values()) else "FAIL"),
        "target": str(target),
        "entries": total,
        "applied": dict(applied),
        "problems": problems,
        "format_slots_reindexed": document.get("_reindexed", []),
        "leftover_cjk_units": remaining,
        "unreadable": unreadable,
        "reencoded_as_utf8": reencoded,
    }


def _copy_mod(mod_dir: Path, target: Path) -> None:
    shutil.copytree(mod_dir, target)
    # copytree keeps the read-only attribute, and Mirfak's source has read-only files: writing the
    # translation into our own copy then failed half-way (2026-09-14). The source is left as it is.
    for path in sorted(target.rglob("*")):
        if path.is_file() and not os.access(path, os.W_OK):
            path.chmod(path.stat().st_mode | stat.S_IWRITE)


def _without_enum_names(mod_dir: Path, by_file: dict[str, dict], problems: list[str]) -> dict[str, dict]:
    """`by_file` without the strings that are the name of an enum constant in any of the mod's classes. The constant keeps its
    name, and `valueOf` or a comparison with `name()` may get the string from another class, a script or a data file, so it
    stays everywhere: translated in one class only, `E.valueOf("Red Team")` threw IllegalArgumentException (106.3 A5)."""
    classes = [data for _jar, _name, data in iter_class_files_in_jars(_loaded_mod_jars(mod_dir))]
    classes += [(mod_dir / rel).read_bytes() for rel, entries in by_file.items() if any(e["kind"] == "class" for e in entries.values())]
    enums: dict[str, set[str]] = defaultdict(set)
    for data in classes:
        for name, enum in _enum_constant_names(data):
            enums[name].add(enum)
    kept: dict[str, dict] = {}
    for rel, entries in by_file.items():
        for key, entry in entries.items():
            if entry["source"] in enums:
                problems.append(f"{key}: {entry['source']!r} is the name of an enum constant ({', '.join(sorted(enums[entry['source']]))}) "
                                "that the mod may look up by name; left unchanged here and everywhere else")
        remaining = {key: entry for key, entry in entries.items() if entry["source"] not in enums}
        if remaining:
            kept[rel] = remaining
    return kept


# ---- Project Go translation-memory export ----------------------------------------------------------

# English recovered from the original author (a translator's record or an English copy of the mod)
# outranks machine/AI work in Project Go's provenance order.
_AUTHOR_PROVENANCE = {"record", "reference", "reference-same-text"}


def export_project_go_tm(document: dict, context: str = "") -> dict[str, Any]:
    """Project Go (SSMT) translation-memory JSON for `ssmt tm import <db> json <file>`.

    One entry per distinct Chinese source that has a translation (entry translation or glossary).
    Strings kept unchanged (ids, code keys) are skipped. Exact-match lookups in Project Go ignore
    `context`; only fuzzy matching filters on it, so an empty context reuses most widely.
    """
    glossary = document.get("glossary") or {}
    chosen: dict[str, tuple[str, str]] = {}
    for entry in document["entries"]:
        source = entry["source"]
        value = entry.get("translation") or glossary.get(source, "")
        if not value or value == source or not _has_cjk(source):
            continue
        provenance = "AUTHOR_LOCALIZATION" if entry.get("provenance") in _AUTHOR_PROVENANCE else "AI_TRANSLATED"
        current = chosen.get(source)
        if current is None or (current[1] != "AUTHOR_LOCALIZATION" and provenance == "AUTHOR_LOCALIZATION"):
            chosen[source] = (value, provenance)
    return {
        "schemaVersion": 1,
        "entries": [
            {
                "sourceText": source,
                "sourceLanguage": document.get("source_language", "zh"),
                "targetLanguage": document.get("target_language", "en"),
                "translatedText": value,
                "context": context,
                "provenance": provenance,
            }
            for source, (value, provenance) in sorted(chosen.items())
        ],
    }


# ---- check ---------------------------------------------------------------------------------------

def check_translation(mod_dir: Path) -> dict[str, Any]:
    """Leftover CJK units, what could not be read (never OK: nothing is known about it, 106.3 A2), and designTypeColors keys that no
    tech/manufacturer value uses (and vice versa)."""
    mod_dir = Path(mod_dir).expanduser().resolve()
    document = export_translation(mod_dir)
    leftover, unreadable = document["entries"], document["unreadable"]
    by_file = Counter(entry["file"] for entry in leftover)
    keys: set[str] = set()
    settings = mod_dir / "data" / "config" / "settings.json"
    if settings.is_file():
        try:
            data, _ = _parse_json(settings.read_text(encoding="utf-8-sig"))
            colors = data.get("designTypeColors") if isinstance(data, dict) else None
            keys = set(colors) if isinstance(colors, dict) else set()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    manufacturers: set[str] = set()
    for rel in ("data/hulls/ship_data.csv", "data/weapons/weapon_data.csv", "data/hullmods/hull_mods.csv", "data/campaign/special_items.csv"):
        path = mod_dir / rel
        if path.is_file():
            for row in loader_rows(path.read_bytes().decode("utf-8-sig", errors="replace")):
                value = text_of(row.get("tech/manufacturer", "")).strip()
                if value and not value.startswith("#"):
                    manufacturers.add(value)
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "TRANSLATION_CHECK",
        "status": "OK" if not leftover and not unreadable and not (keys and (keys - manufacturers)) else "ATTENTION",
        "leftover_count": len(leftover),
        "leftover_by_file": dict(by_file.most_common()),
        "unreadable": unreadable,
        "design_type_keys_unused": sorted(keys - manufacturers),
        "manufacturers_without_design_color": sorted(manufacturers - keys) if keys else [],
    }

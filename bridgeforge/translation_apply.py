"""Putting translations back into a mod's files (split from translation.py, ROADMAP-3 106.3 area 7).

`plan_files` computes the new bytes of every file and writes none; `write_files` then writes them all, or puts back what it wrote.
"""
from __future__ import annotations

import copy
import io
import json
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from .safeio import atomic_write_bytes, verify_written
from .translation_formats import (MAX_TRANSLATION_BYTES, TranslationError, _comments_keep, _class_string_constants, _csv_cells, _csv_quote, _csv_row_keys,
                                  _csv_shape, _decode_java_string, _encode_java_string, _has_cjk, _is_rules, _java_strings, _jsonlike_strings,
                                  _text_line_units, _translate_class_strings, _translation_csv_text, _translation_text)
from bridgeforge.scan.scan_json_load import comment_load_problems
from bridgeforge.scan.scanner import _blank_java_comments, _parse_class_file, _parse_json
from bridgeforge.zipsafe import ENTRY_ERRORS, is_signature_file, read_limited

_BOM = b"\xef\xbb\xbf"


def plan_files(mod_dir: Path, by_file: dict[str, dict], applied: Counter, problems: list[str], reencoded: list[str]) -> dict[str, bytes]:
    """{relative path: new bytes} for every file a translation changes. Reads only; a file it cannot take is named in `problems`.
    `reencoded`: tables and texts that were GB18030. The game reads UTF-8 alone, so they are written as that: kept as they were, a
    dash in the English came out as bytes the game cannot read (106.3)."""
    planned: dict[str, bytes] = {}
    in_jars: list[dict] = []
    for rel, entries in sorted(by_file.items()):
        path = mod_dir / rel
        kind = next(iter(entries.values()))["kind"]
        if kind == "jar":
            try:
                jar, taken = _apply_jar(path, entries, problems)
            except ENTRY_ERRORS as exc:
                problems.append(f"{rel}: an entry of this jar cannot be read ({exc}); jar left untouched")
                continue
            if taken:
                planned[rel] = jar
                in_jars += taken
                applied["jar"] += len(taken)
            continue
        raw = path.read_bytes()
        try:
            data = _APPLY[kind](raw, rel, entries, applied, problems)
        except UnicodeDecodeError:
            problems.append(f"{rel}: not valid UTF-8; file left untouched")
            continue
        if data is None:
            continue
        planned[rel] = data
        if kind in ("csv", "text-line") and not _is_utf8(raw):
            reencoded.append(rel)
    _mirror_jar_strings_to_sources(mod_dir, in_jars, applied, planned, problems)
    return planned


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:  # the answer, not a loss
        return False
    return True


def write_files(target: Path, planned: dict[str, bytes]) -> None:
    """Write every planned file, or none: when one cannot be written, those before it get their old bytes back."""
    begun: list[tuple[Path, bytes]] = []
    try:
        for rel, data in planned.items():
            path = target / rel
            begun.append((path, path.read_bytes()))
            atomic_write_bytes(path, data)
            verify_written(path, data)
    except BaseException as exc:
        left = _put_back(begun)
        if not isinstance(exc, OSError):
            raise
        state = f"these stayed changed: {'; '.join(left)}" if left else "every file is as it was"
        raise OSError(f"the translation could not be written ({exc}); {state}") from exc


def _put_back(begun: list[tuple[Path, bytes]]) -> list[str]:
    left = []
    for path, before in reversed(begun):
        try:
            if path.read_bytes() != before:
                atomic_write_bytes(path, before)
        except OSError as exc:
            left.append(f"{path} ({exc})")
    return left


def _mirror_jar_strings_to_sources(mod_dir: Path, in_jars: list[dict], applied: Counter, planned: dict[str, bytes], problems: list[str]) -> None:
    """`in_jars`: the entries the jars took (a refused one stays in the source too, 106.3 A5). Give a jar class's shipped source the same translated literals the jar got. Eridani Combine's 18 jar strings were
    translated while src/ kept the Chinese, so a later src-to-jar rebuild would have reverted them (ROADMAP-3 item 92.33,
    2026-11-16). Only an exact Java literal of the source string, in `<any source root>/<class path>.java`, is replaced."""
    sources: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(mod_dir.rglob("*.java")) if in_jars else ():
        rel = path.relative_to(mod_dir).as_posix()
        if not rel.startswith("data/"):  # loose scripts under data/ are translated as java units already
            sources[path.stem].append(path)
    pairs: dict[Path, list[tuple[str, str]]] = defaultdict(list)
    for entry in in_jars:
        class_path = entry["context"]["class"].split("$", 1)[0]
        for path in sources.get(class_path.rsplit("/", 1)[-1], []):
            if path.with_suffix("").as_posix().endswith("/" + class_path):
                pairs[path].append((entry["source"], entry["translation"]))

    def raw_literal(value: str) -> str:  # the literal as a source file usually holds it: characters as they are
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r") + '"'

    for path, replacements in pairs.items():
        rel = path.relative_to(mod_dir).as_posix()
        try:
            text = planned.get(rel, path.read_bytes()).decode("utf-8")  # bytes both ways: text mode turned an LF source into CRLF (106.3 A15)
        except (OSError, UnicodeDecodeError):  # a source nothing loads: the jar has the translation, the source keeps its text
            problems.append(f"{rel}: this source of a translated class is not valid UTF-8 and keeps its text; a jar built from it would undo the translation")
            continue
        new = text
        for source, translation in replacements:
            for literal in {raw_literal(source), _encode_java_string(source)}:
                new = new.replace(literal, raw_literal(translation))
        if new != text:
            planned[rel] = new.encode("utf-8")
            applied["jar-source"] += 1


def _apply_csv(raw: bytes, rel: str, entries: dict, applied: Counter, problems: list) -> bytes | None:
    text, _encoding, bom = _translation_csv_text(raw)
    cells = list(_csv_cells(text, rel))
    header, keys = _csv_row_keys(cells)
    edits = []
    for row, col, s, e, value, quoted in cells:
        if not row:
            continue
        column = header[col] if col < len(header) else f"#{col}"
        entry = entries.get(f"csv:{rel}#{keys.get(row, row)}:{column}")
        if entry is None:
            continue
        if entry["source"] != value:
            problems.append(f"{entry['id']}: source text differs in the file")
            continue
        translated = entry["translation"]
        if _is_rules(rel):  # the game takes a curly quote in rules.csv for a CSV quote: "hi, there" in curly ones ended its cell
            translated = translated.replace("\u201c", '"').replace("\u201d", '"')
        edits.append((s, e, _csv_quote(translated, quoted)))
    new = _with_edits(text, edits)
    if _csv_shape(new, rel) != _csv_shape(text, rel):
        problems.append(f"{rel}: the table the game reads would change; file left untouched")
        return None
    applied["csv"] += len(edits)
    return (_BOM if bom else b"") + new.encode("utf-8")


def _with_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    for s, e, replacement in sorted(edits, reverse=True):
        text = text[:s] + replacement + text[e:]
    return text


def _without_misread_hashes(text: str, edits: list[tuple[int, int, str]], rel: str, problems: list) -> list[tuple[int, int, str]]:
    """`edits` without those on a line the game would then cut at a `#`: its comment pass counts every `"`, escaped or not, so
    `The \\"#1\\" fan` ends there and the file does not load (RC8-74). An edit never adds or removes a line."""
    def misread(candidate: str) -> set[int]:
        return {line for lines in comment_load_problems(candidate).values() for line in lines}

    worse = misread(_with_edits(text, edits)) - misread(text)
    if not worse:
        return edits
    # The game deletes a CR and counts lines by LF alone, as comment_load_problems does.
    kept = [edit for edit in edits if text.count("\n", 0, edit[0]) + 1 not in worse]
    problems.extend(f"{rel}: line {line}: the game would read a '#' in the translation as a comment; reword it without double quotes before "
                    "the '#'; left unchanged" for line in sorted(worse))
    return kept


def _apply_jsonlike(raw: bytes, rel: str, entries: dict, applied: Counter, problems: list) -> bytes | None:
    text = _comments_keep(raw, java=False)
    if text is None:
        problems.append(f"{rel}: not valid UTF-8; file left untouched")
        return None
    tokens = list(_jsonlike_strings(text))
    # Keys per object, so a translated key never duplicates a sibling. Blackrock's CN settings.json
    # has both "黑石船坞" and "Blackrock" in designTypeColors; org.json may reject a duplicate key.
    siblings: dict[tuple, set[str]] = defaultdict(set)
    for s, e, value, jpath, is_key in tokens:
        if is_key:
            siblings[tuple(jpath[:-1])].add(value)
    edits, ordinal = [], 0
    for s, e, value, jpath, is_key in tokens:
        if not _has_cjk(value):
            continue
        entry = entries.get(f"json:{rel}@{ordinal}")
        ordinal += 1
        if entry is None:
            continue
        if entry["source"] != value:
            problems.append(f"{entry['id']}: source text differs in the file")
            continue
        if is_key and entry["translation"] in siblings[tuple(jpath[:-1])]:
            problems.append(f"{entry['id']}: key {entry['translation']!r} already exists in the same object; left unchanged to avoid a duplicate key")
            continue
        if is_key:  # two keys translated alike would repeat it, a Fatal at startup (106.3 A4)
            siblings[tuple(jpath[:-1])].add(entry["translation"])
        edits.append((s, e, json.dumps(entry["translation"], ensure_ascii=False)))
    edits = _without_misread_hashes(text, edits, rel, problems)
    new = _with_edits(text, edits)
    try:
        _parse_json(text)
        parsed_before = True
    except json.JSONDecodeError:  # it did not parse before either, so parsing cannot judge the edit
        parsed_before = False
    if parsed_before:
        try:
            _parse_json(new)
        except json.JSONDecodeError:
            problems.append(f"{rel}: would no longer parse; file left untouched")
            return None
    applied["json"] += len(edits)
    return (_BOM if raw.startswith(_BOM) else b"") + new.encode("utf-8", errors="surrogateescape")


def _apply_java(raw: bytes, rel: str, entries: dict, applied: Counter, problems: list) -> bytes | None:
    original = _comments_keep(raw, java=True)
    if original is None:
        problems.append(f"{rel}: not valid UTF-8; file left untouched")
        return None
    blanked = _blank_java_comments(original)
    edits, ordinal = [], 0
    for m in _java_strings(blanked):
        value = _decode_java_string(m.group(0))
        if not _has_cjk(value):
            continue
        entry = entries.get(f"java:{rel}@{ordinal}")
        ordinal += 1
        if entry is None:
            continue
        if entry["source"] != value:
            problems.append(f"{entry['id']}: source text differs in the file")
            continue
        edits.append((m.start(), m.end(), _encode_java_string(entry["translation"])))
    applied["java"] += len(edits)
    return (_BOM if raw.startswith(_BOM) else b"") + _with_edits(original, edits).encode("utf-8", errors="surrogateescape")


def _fresh_entry(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
    """A copy of `info` with the general-purpose flags cleared, so the written jar does not depend on the Python version.

    CPython up to 3.15.1 reset `flag_bits` when writing an entry; 3.15.2 (CI, 2026-12-17) keeps the source's, so a jar
    whose entries carry the UTF-8 name flag (0x800) came out with different header bytes. zipfile sets 0x800 itself for
    a name that needs it."""
    fresh = copy.copy(info)
    fresh.flag_bits = 0
    return fresh


def _apply_jar(path: Path, entries: dict, problems: list) -> tuple[bytes, list[dict]]:
    """(the new jar, the entries it took)."""
    by_class: dict[str, dict[int, dict]] = defaultdict(dict)
    for entry in entries.values():
        by_class[entry["context"]["class"]][int(entry["context"]["cp_index"])] = entry
    out = io.BytesIO()
    taken: list[dict] = []
    changed: set[str] = set()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            if is_signature_file(info.filename):
                continue
            data = read_limited(src, info)
            wanted = by_class.get(info.filename[:-6]) if info.filename.endswith(".class") else None
            if wanted:
                strings = _class_string_constants(data)
                replacements = {}
                for index, entry in wanted.items():
                    if strings.get(index) != entry["source"]:
                        problems.append(f"{entry['id']}: constant differs in the jar")
                        continue
                    replacements[index] = entry["translation"]
                if replacements:
                    new = _translate_class_strings(data, replacements)
                    if _parse_class_file(new) is None:
                        problems.append(f"{info.filename}: class would not parse; left untouched")
                    else:
                        data = new
                        changed.add(info.filename)
                        taken += [wanted[index] for index in replacements]
            dst.writestr(_fresh_entry(info), data, compress_type=info.compress_type)
    with zipfile.ZipFile(out) as check:
        for info in check.infolist():
            data = read_limited(check, info)  # CRC verified on read
            if info.filename in changed and _parse_class_file(data) is None:
                raise TranslationError(f"{info.filename} does not parse after rewriting")
    return out.getvalue(), taken


def _apply_class(raw: bytes, rel: str, entries: dict, applied: Counter, problems: list) -> bytes | None:
    try:
        if len(raw) > MAX_TRANSLATION_BYTES:
            raise OSError("Class exceeds size limit")
        strings = _class_string_constants(raw) if _parse_class_file(raw) is not None else {}
    except (OSError, ValueError, IndexError, KeyError) as exc:
        problems.append(f"{rel}: could not read class: {exc}")
        return None
    replacements = {}
    for entry in entries.values():
        index = int(entry["context"]["cp_index"])
        if strings.get(index) != entry["source"]:
            problems.append(f"{entry['id']}: constant differs in the class")
            continue
        replacements[index] = entry["translation"]
    if not replacements:
        return None
    new = _translate_class_strings(raw, replacements)
    if _parse_class_file(new) is None:
        problems.append(f"{rel}: class would not parse; file left untouched")
        return None
    applied["class"] += len(replacements)
    return new


def _apply_text_lines(raw: bytes, rel: str, entries: dict, applied: Counter, problems: list) -> bytes | None:
    if len(raw) > MAX_TRANSLATION_BYTES:
        problems.append(f"{rel}: text exceeds size limit; file left untouched")
        return None
    try:
        text, _encoding, bom = _translation_text(raw, Path(rel))
    except (UnicodeDecodeError, LookupError) as exc:
        problems.append(f"{rel}: could not decode text: {exc}")
        return None
    edits = []
    for line, start, end, value in _text_line_units(rel, text):
        entry = entries.get(f"text:{rel}@{line}")
        if entry is None:
            continue
        if entry["source"] != value:
            problems.append(f"{entry['id']}: source text differs in the file")
            continue
        translated = entry["translation"]
        if "\r" in translated or "\n" in translated:
            problems.append(f"{entry['id']}: text-line translations cannot contain line breaks; file left untouched")
            return None
        edits.append((start, end, translated))
    applied["text"] += len(edits)
    return (_BOM if bom else b"") + _with_edits(text, edits).encode("utf-8")


_APPLY: dict[str, Callable[[bytes, str, dict, Counter, list], bytes | None]] = {
    "class": _apply_class, "text-line": _apply_text_lines, "csv": _apply_csv, "json": _apply_jsonlike, "json-key": _apply_jsonlike, "java": _apply_java}

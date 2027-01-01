"""The first read of a mod's jars: every entry once, for safe limits, corruption, Java levels, class names and bundled libraries."""
from __future__ import annotations

import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from ..zipsafe import ENTRY_ERRORS, read_limited
from .scan_classfile import _loaded_mod_jars, _parse_class_file, game_loaded_jars
from .scan_common import (
    LARGE_BUNDLED_JAR_BYTES,
    LIBRARY_PACKAGES,
    LIBRARY_PATTERNS,
    MAX_JAR_COMPRESSION_RATIO,
    MAX_JAR_ENTRIES,
    MAX_JAR_UNCOMPRESSED_BYTES,
    _java_for_major,
    _relative,
)

_VERSIONED_ENTRY = re.compile(r"META-INF/versions/(\d+)/")
_CLASS_MAGIC = b"\xca\xfe\xba\xbe"


@dataclass
class _JarNotes:
    """What reading one jar's entries found."""

    majors: set[int] = field(default_factory=set)
    unreadable: list[str] = field(default_factory=list)  # entries whose bytes could not be read
    unparsed: list[str] = field(default_factory=list)  # classes the bytecode checks cannot read
    backslashed: list[str] = field(default_factory=list)  # classes whose entry name has a backslash, which Java never finds


def _scan_jars(root: Path, result: ScanResult) -> list[Path]:
    jars = _loaded_mod_jars(root)
    loaded = set(game_loaded_jars(root))
    bundled: Counter[str] = Counter()
    for jar in jars:
        entry: dict[str, Any] = {"path": _relative(root, jar), "class_file_majors": [], "java_levels": []}
        try:
            with zipfile.ZipFile(jar) as archive:
                _scan_open_jar(archive, jar, root, result, entry, jar in loaded)
        except (OSError, zipfile.BadZipFile, ValueError) as exc:  # ValueError: a file name flagged UTF-8 that is not
            result.add(id="unreadable-jar", category="bytecode", severity="high", classification="REVIEW", confidence="DETERMINISTIC", explanation=f"JAR could not be inspected: {exc}", file=_relative(root, jar))
            if jar in loaded:
                result.migration_context.setdefault("jars_not_opened", []).append(_relative(root, jar))
        result.jars.append(entry)
        for library, pattern in LIBRARY_PATTERNS.items():
            if pattern.search(jar.name):
                bundled[library] += 1
                severity = "high" if library == "Kotlin runtime" else "info"
                result.add(id=f"bundled-{library.lower().replace(' ', '-')}", category="dependencies", severity=severity, classification="REVIEW", confidence="HIGH", explanation=f"Bundled {library} archive detected. Confirm it does not conflict with the target dependency strategy.", file=_relative(root, jar))
    for library, count in bundled.items():
        if count > 1:
            result.add(id=f"duplicate-{library.lower().replace(' ', '-')}", category="dependencies", severity="high", classification="REVIEW", confidence="DETERMINISTIC", explanation=f"{count} bundled archives match {library}; duplicate classes or versions are possible.")
    return jars


def _scan_open_jar(archive: zipfile.ZipFile, jar: Path, root: Path, result: ScanResult, entry: dict[str, Any], is_loaded: bool) -> None:
    entries = archive.infolist()
    uncompressed_bytes = sum(item.file_size for item in entries)
    ratio = uncompressed_bytes / max(sum(item.compress_size for item in entries), 1)
    if len(entries) > MAX_JAR_ENTRIES or uncompressed_bytes > MAX_JAR_UNCOMPRESSED_BYTES or ratio > MAX_JAR_COMPRESSION_RATIO:
        result.add(id="jar-scan-limit", category="bytecode", severity="high", classification="MANUAL", confidence="DETERMINISTIC", explanation=f"JAR exceeds safe scan limits ({len(entries)} entries, {uncompressed_bytes} uncompressed bytes, {ratio:.1f}:1 compression ratio).", file=_relative(root, jar))
        if is_loaded:  # the entry list names its classes; no entry is unpacked
            result.compiled_class_names.update(
                item.filename[:-6].replace("/", ".") for item in entries
                if item.filename.endswith(".class") and "\\" not in item.orig_filename and not _VERSIONED_ENTRY.match(item.filename))
        return
    if jar.stat().st_size > LARGE_BUNDLED_JAR_BYTES:
        result.add(id="large-bundled-archive", category="dependencies", severity="medium", classification="REVIEW", confidence="DETERMINISTIC", explanation=f"Archive is {jar.stat().st_size} bytes. Attribute its ownership and dependency role before changing or redistributing it.", file=_relative(root, jar))
    notes = _JarNotes()
    for item in entries:
        member = PurePosixPath(item.filename.replace("\\", "/"))
        if member.is_absolute() or ".." in member.parts:
            result.add(id="jar-path-traversal", category="bytecode", severity="high", classification="MANUAL", confidence="DETERMINISTIC", explanation="JAR contains an absolute or parent-directory member name; it was not opened.", file=_relative(root, jar))
            continue
        if item.is_dir():
            continue
        # Every entry is read so its CRC is checked: the Chinese Nightcross jar had entries
        # whose CRC failed, which used to abort this jar's whole scan as "unreadable".
        try:
            data = read_limited(archive, item)
        except ENTRY_ERRORS as exc:
            notes.unreadable.append(f"{item.filename}: {exc}")
            continue
        if item.filename.endswith(".class"):
            # Python on Windows gives `a\\B.class` as `a/B.class`; Java looks for the name as it is written and finds no class.
            backslashed = "\\" in item.orig_filename
            if backslashed:
                notes.backslashed.append(item.orig_filename)
            _scan_class_entry(item.filename.replace("\\", "/"), data, jar, root, result, notes, is_loaded and not backslashed)
    _report_bad_entries(jar, root, result, notes)
    entry["class_file_majors"] = sorted(notes.majors)
    entry["java_levels"] = sorted({_java_for_major(major) for major in notes.majors})


def _scan_class_entry(name: str, data: bytes, jar: Path, root: Path, result: ScanResult, notes: _JarNotes, is_loaded: bool) -> None:
    if data[:4] != _CLASS_MAGIC or len(data) < 8:
        return
    class_name = name[:-6].replace("/", ".")
    versioned = _VERSIONED_ENTRY.match(name)
    # A multi-release jar keeps classes for newer Java versions beside the normal ones; Java never loads those above its own.
    if versioned is None or int(versioned.group(1)) <= result.target.java:
        notes.majors.add(int.from_bytes(data[6:8], "big"))
    if is_loaded and versioned is None:
        result.compiled_class_names.add(class_name)
    if _parse_class_file(data) is None:
        notes.unparsed.append(class_name)
    for library, prefixes in LIBRARY_PACKAGES.items():
        if any(prefix.replace(".", "/").encode() in data for prefix in prefixes):
            result.bytecode_library_references.add(library)
    if b"Lkotlin/" in data or b"kotlin/jvm/" in data:
        result.bytecode_library_references.add("LazyLib")  # the Kotlin runtime is LazyLib's
    if b"java/lang/UnsupportedOperationException" in data:
        result.add(
            id="bytecode-runtime-placeholder-reference",
            category="bytecode",
            severity="high",
            classification="REVIEW",
            confidence="HIGH",
            explanation="This compiled class references UnsupportedOperationException. It may be an unfinished callback implementation; inspect the class control flow before runtime testing.",
            file=_relative(root, jar),
            evidence=[class_name],
        )


def _report_bad_entries(jar: Path, root: Path, result: ScanResult, notes: _JarNotes) -> None:
    if notes.unreadable:
        result.add(
            id="jar-entry-unreadable",
            category="bytecode",
            severity="high",
            classification="MANUAL",
            confidence="DETERMINISTIC",
            explanation="JAR entries fail their CRC check or cannot be decompressed. Java's class loader rejects a corrupt class the first time it is needed (a crash mid-game, not at boot); rebuild or re-download the jar. The rest of the jar was scanned.",
            file=_relative(root, jar),
            evidence=first_items(notes.unreadable, 25),
        )
    if notes.backslashed:
        result.add(
            id="jar-entry-backslash",
            category="bytecode",
            severity="high",
            classification="MANUAL",
            confidence="DETERMINISTIC",
            explanation="Class entries of this jar are named with a backslash. Java looks for `package/Class.class` and finds none of them (ClassNotFoundException), whatever a zip tool on Windows shows. Unpack the jar and pack it again with the JDK's `jar` tool.",
            file=_relative(root, jar),
            evidence=first_items(notes.backslashed, 25),
        )
    if notes.unparsed:
        result.add(
            id="jar-class-not-parsed",
            category="bytecode",
            severity="medium",
            classification="UNKNOWN",
            confidence="DETERMINISTIC",
            explanation="BridgeForge cannot read these class files (damaged, or a class-file form it does not know), so no bytecode check judged them. That no finding names them says nothing about them.",
            file=_relative(root, jar),
            evidence=first_items(notes.unparsed, 25),
        )

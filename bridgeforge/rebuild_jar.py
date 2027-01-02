"""`bridgeforge rebuild-jar`: rebuild a mod's jar from its sources and compare the result with the original.

Compiles `--sources` against RC8 (+ the mod's other jars and its declared dependencies), packages
the classes into a jar that keeps the original's manifest and any non-class resources, and compares
that rebuild with the ORIGINAL `--jar` at the class and member (method/field) level. Known
compiler-only differences (a class-file version bump, a synchronized-modifier-only change, a
Lombok `$lock`/`$LOCK` field, a synthetic `access$`/`lambda$` member) are normalized into
`expected_differences` rather than reported as changes needing review.

PASS means the rebuild has the original's classes, superclasses, interfaces and members: nothing lost, nothing added or
changed beyond the normalized compiler noise, no forbidden sandbox references, everything parses. It says nothing about the
code inside the methods, which an edited source changes on purpose: `comparison.code_differs` names each class whose code is
not the original's, and its first difference, to be read against what was meant to change (106.3 G8).
REVIEW means nothing was LOST but something else is worth a look (an addition, a non-normalized
modifier change, another superclass or interface unless `--allow-changed` names it, an unparseable class, a forbidden sandbox reference, a class the sources do not
hold: its old bytes are kept in the new jar and `classes_without_source` names it, unless `--keep-class` named
it as one to take over, as for a library the mod bundles; or a text of the author's language where the jar in working/ has a
translation, unless `--allow-untranslated` names the class). FAIL means a class or member
present in the original is missing from the rebuild and isn't one of the normalized cases -- other
code (another mod, a save, rules.csv) may still reference it. `--install` only proceeds on PASS.

Never touches original/ (read-only reference). Never writes into working/ unless --install is
given, and even then only after a PASS: the previous jar at the same working-copy path is moved to
scratch/moved-<date>/ with a MOVES.log line before the new one is copied in.
"""
from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from bridgeforge.bytecode.class_code import ClassCodeError, differences
from bridgeforge.bytecode.jar_texts import shipped_nests, text_changes, undone_translations
from bridgeforge.bytecode.java_toolchain import ClasspathResult, assemble_classpath, find_jdk, run_javac
from .explain_proofs import record_install
from .file_hash import sha256_file
from .workspace import resolve_inside
from bridgeforge.scan.scan_sandbox import sandbox_forbidden
from bridgeforge.zipsafe import MAX_CLASS_BYTES, is_signature_file, read_limited

SCHEMA_VERSION = 1

_ACC_PUBLIC = 0x0001
_ACC_SYNCHRONIZED = 0x0020
_ACC_SYNTHETIC = 0x1000
_LOMBOK_LOCK_FIELD_NAMES = {"$lock", "$LOCK"}
_FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)  # deterministic jar entry timestamp (ZIP epoch minimum)


class RebuildJarError(ValueError):
    """Raised for a refused or invalid rebuild-jar request (bad paths, no JDK-independent input, etc.)."""


# --- workspace / path resolution --------------------------------------------------------------

def _resolve_workspace(mod: Path) -> tuple[Path, Path]:
    """Return (workspace, working) from either a workspace root (holding working/) or working/ itself."""
    mod = Path(mod).expanduser().resolve()
    if mod.name == "working" and mod.is_dir():
        return mod.parent, mod
    if (mod / "working").is_dir():
        return mod, mod / "working"
    raise RebuildJarError(f"{mod} is neither a mod workspace (holding working/) nor a working copy itself.")


def _cli_path(arg: str) -> Path:
    # The documented workflow types Windows paths; accept backslash separators on POSIX too.
    return Path(arg.replace("\\", "/"))


def _resolve_sources_dir(workspace: Path, working: Path, sources_arg: str) -> Path:
    given = _cli_path(sources_arg)
    if given.is_absolute():
        if given.is_dir():
            return given
        raise RebuildJarError(f"--sources {sources_arg} is not an existing directory.")
    for base in (workspace, working):
        candidate = (base / given).resolve()
        if candidate.is_dir():
            return candidate
    raise RebuildJarError(f"--sources {sources_arg} was not found under {workspace} or {working}.")


def _path_in_mod(jar: Path, workspace: Path, working: Path) -> str | None:
    """Where in the mod a jar lies: from working/, or from the mod folder of original/ that holds it (the nearest one above it with
    a mod_info.json). None elsewhere: `original/M/jars/x.jar` was installed as working/original/M/jars/x.jar, `working/jars/x.jar`
    as working/working/jars/x.jar and an absolute path as working/x.jar, each called installed (106.3 B4)."""
    if jar.is_relative_to(working):
        return jar.relative_to(working).as_posix()
    original = workspace / "original"
    if jar.is_relative_to(original):
        for folder in jar.parents:
            if (folder / "mod_info.json").is_file():
                return jar.relative_to(folder).as_posix()
            if folder == original:
                break
    return None


def _resolve_original_jar(workspace: Path, working: Path, jar_arg: str) -> tuple[Path, str | None]:
    """Resolve --jar (the ORIGINAL to rebuild and compare against).

    Tried in order: relative to the workspace root; relative to each single subfolder of
    original/ (the archive's own top folder, per the intake layout -- original/ is never
    written to, only read here), this mod's own folder of a pack first; relative to working/ itself, as a last resort for a mod with
    no original/ snapshot. Returns (resolved path, posix-style path inside the mod, or None when the
    jar lies in no mod folder of this workspace) -- the second value is the working-copy install destination.
    """
    from bridgeforge.live.live_trust import comparison_root

    given = _cli_path(jar_arg)
    if given.is_absolute():
        if given.is_file():
            return given, _path_in_mod(given.resolve(), workspace, working)
        raise RebuildJarError(f"--jar {jar_arg} is not an existing file.")
    tried: list[Path] = []
    candidate = workspace / given
    tried.append(candidate)
    if candidate.is_file():
        elsewhere = given.parts[0] in ("original", "scratch")  # a kept copy, not a place in the mod
        return candidate.resolve(), _path_in_mod(candidate.resolve(), workspace, working) or (None if elsewhere else given.as_posix())
    original_dir = workspace / "original"
    if original_dir.is_dir():
        own = comparison_root(workspace)
        # With this mod's own folder known, a folder that is another mod of the pack is not looked in.
        others = [p for p in sorted(original_dir.iterdir()) if p.is_dir() and p != own and (own is None or not (p / "mod_info.json").is_file())]
        found = []
        for sub in [*([own] if own else []), *others]:
            candidate = sub / given
            tried.append(candidate)
            if candidate.is_file():
                found.append(candidate.resolve())
                if sub == own:
                    break
        if len(found) > 1 and len({sha256_file(path) for path in found}) > 1:
            raise RebuildJarError(f"--jar {jar_arg} is in {len(found)} folders of original/ and none is known to be this mod's; name the one meant: "
                                  + ", ".join(path.relative_to(workspace).as_posix() for path in found))
        if found:
            return found[0], _path_in_mod(found[0], workspace, working) or given.as_posix()
    candidate = working / given
    tried.append(candidate)
    if candidate.is_file():
        return candidate.resolve(), given.as_posix()
    raise RebuildJarError("--jar " + jar_arg + " was not found; tried: " + ", ".join(str(p) for p in tried))


# --- minimal class-file parsing (members + version + referenced classes) ----------------------
# A third small constant-pool walker in this codebase (scanner._parse_class_file and jar_audit's
# parse_constant_pool are the other two), kept self-contained here because this one needs raw
# access_flags and the class-file version, which neither existing parser retains.

def _u2(data: bytes, pos: int) -> tuple[int, int]:
    return int.from_bytes(data[pos:pos + 2], "big"), pos + 2


def _u4(data: bytes, pos: int) -> tuple[int, int]:
    return int.from_bytes(data[pos:pos + 4], "big"), pos + 4


def _skip_attributes(data: bytes, pos: int, count: int) -> int:
    for _ in range(count):
        pos += 2
        length, pos = _u4(data, pos)
        pos += length
    return pos


@dataclass(frozen=True)
class _Member:
    name: str
    descriptor: str
    access_flags: int


@dataclass(frozen=True)
class _ParsedClass:
    class_name: str
    major_version: int
    minor_version: int
    methods: dict[tuple[str, str], _Member] = field(default_factory=dict)
    fields: dict[tuple[str, str], _Member] = field(default_factory=dict)
    referenced_classes: set[str] = field(default_factory=set)
    access_flags: int = 0
    sandbox_refused: list[str] = field(default_factory=list)  # classes it names that the game's script loader refuses
    super_class: str = ""
    interfaces: tuple[str, ...] = ()


def _parse_class(data: bytes) -> _ParsedClass | None:
    """Parse a .class file's version, declared members (with raw access flags) and CONSTANT_Class refs.

    Returns None for anything not a well-formed, currently-understood class file; callers must
    treat that as "unknown", never as "no differences".
    """
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        return None
    try:
        minor, _ = _u2(data, 4)
        major, _ = _u2(data, 6)
        pos = 8
        constant_pool_count, pos = _u2(data, pos)
        utf8: dict[int, str] = {}
        class_name_index: dict[int, int] = {}
        index = 1
        while index < constant_pool_count:
            tag = data[pos]
            pos += 1
            if tag == 1:  # Utf8
                length, pos = _u2(data, pos)
                utf8[index] = data[pos:pos + length].decode("utf-8", errors="replace")
                pos += length
            elif tag == 7:  # Class
                name_index, pos = _u2(data, pos)
                class_name_index[index] = name_index
            elif tag in (9, 10, 11, 12, 17, 18):  # Fieldref/Methodref/IfaceMethodref/NameAndType/Dynamic/InvokeDynamic
                pos += 4
            elif tag == 8:  # String
                pos += 2
            elif tag in (3, 4):  # Integer/Float
                pos += 4
            elif tag in (5, 6):  # Long/Double (two constant-pool slots)
                pos += 8
                index += 1
            elif tag == 15:  # MethodHandle
                pos += 3
            elif tag == 16:  # MethodType
                pos += 2
            elif tag in (19, 20):  # Module/Package
                pos += 2
            else:
                return None
            index += 1
        referenced_classes = {utf8[i] for i in class_name_index.values() if i in utf8}
        class_flags, pos = _u2(data, pos)
        this_index, pos = _u2(data, pos)
        this_class = utf8.get(class_name_index.get(this_index, -1), "")
        super_index, pos = _u2(data, pos)
        interfaces_count, pos = _u2(data, pos)
        interfaces = tuple(sorted(utf8.get(class_name_index.get(_u2(data, pos + 2 * n)[0], -1), "") for n in range(interfaces_count)))
        pos += 2 * interfaces_count
        fields_count, pos = _u2(data, pos)
        fields: dict[tuple[str, str], _Member] = {}
        for _ in range(fields_count):
            access_flags, pos = _u2(data, pos)
            name_index, pos = _u2(data, pos)
            descriptor_index, pos = _u2(data, pos)
            attr_count, pos = _u2(data, pos)
            pos = _skip_attributes(data, pos, attr_count)
            name, descriptor = utf8.get(name_index, ""), utf8.get(descriptor_index, "")
            fields[(name, descriptor)] = _Member(name, descriptor, access_flags)
        methods_count, pos = _u2(data, pos)
        methods: dict[tuple[str, str], _Member] = {}
        for _ in range(methods_count):
            access_flags, pos = _u2(data, pos)
            name_index, pos = _u2(data, pos)
            descriptor_index, pos = _u2(data, pos)
            attr_count, pos = _u2(data, pos)
            pos = _skip_attributes(data, pos, attr_count)
            name, descriptor = utf8.get(name_index, ""), utf8.get(descriptor_index, "")
            methods[(name, descriptor)] = _Member(name, descriptor, access_flags)
        return _ParsedClass(this_class, major, minor, methods, fields, referenced_classes, class_flags,
                            sandbox_forbidden(referenced_classes, data), utf8.get(class_name_index.get(super_index, -1), ""), interfaces)
    except (IndexError, KeyError, UnicodeDecodeError):
        return None


def _is_synthetic_name(name: str) -> bool:
    return name.startswith("access$") or name.startswith("lambda$")


def _label(key: tuple[str, str]) -> str:
    return f"{key[0]}{key[1]}"


def _diff_members(kind: str, old: dict[tuple[str, str], _Member], new: dict[tuple[str, str], _Member]) -> tuple[list[str], list[str], list[dict], list[str]]:
    """(removed, added, modified, expected_difference_notes) for one member kind ("method"/"field")."""
    removed, added, modified, expected = [], [], [], []
    for key in sorted(set(old) - set(new)):
        member = old[key]
        if member.access_flags & _ACC_SYNTHETIC or _is_synthetic_name(member.name) or (kind == "field" and member.name in _LOMBOK_LOCK_FIELD_NAMES):
            expected.append(f"{kind} {_label(key)} removed (expected -- synthetic/compiler-generated or Lombok lock field)")
        else:
            removed.append(_label(key))
    for key in sorted(set(new) - set(old)):
        member = new[key]
        if member.access_flags & _ACC_SYNTHETIC or _is_synthetic_name(member.name) or (kind == "field" and member.name in _LOMBOK_LOCK_FIELD_NAMES):
            expected.append(f"{kind} {_label(key)} added (expected -- synthetic/compiler-generated or Lombok lock field)")
        else:
            added.append(_label(key))
    for key in sorted(set(old) & set(new)):
        old_member, new_member = old[key], new[key]
        if old_member.access_flags == new_member.access_flags:
            continue
        if kind == "method" and (old_member.access_flags ^ new_member.access_flags) == _ACC_SYNCHRONIZED:
            expected.append(f"{kind} {_label(key)}: synchronized modifier changed (expected -- lock-object refactor)")
        else:
            modified.append({"member": _label(key), "name": key[0], "before_flags": old_member.access_flags, "after_flags": new_member.access_flags})
    return removed, added, modified, expected


def _closed_to_others(old: _ParsedClass, new: _ParsedClass) -> tuple[str, bool] | None:
    """(how the class's kind changed, whether that breaks another class), or None. `new A()` of a class made abstract throws, a subclass of one
    made final does not load, and a class made an interface is called another way (106.3, second review); one no longer public cannot be
    created by the game (`newInstance` throws IllegalAccessException). Losing final, or becoming public, harms nobody."""
    closed = bool(old.access_flags & ~new.access_flags & _ACC_PUBLIC)

    def words(flags: int) -> str:
        return " ".join((["public"] if closed and flags & _ACC_PUBLIC else []) + [word for bit, word in ((0x0400, "abstract"), (0x0010, "final")) if flags & bit] + ["interface" if flags & 0x0200 else "class"])

    was, now = old.access_flags & 0x0610, new.access_flags & 0x0610
    if was == now and not closed:
        return None
    return f"{words(old.access_flags)} -> {words(new.access_flags)}", closed or bool(now & ~was or (was ^ now) & 0x0200)


def _header_changes(old: _ParsedClass, new: _ParsedClass, allowed: set[str]) -> list[str]:
    """Another superclass or interface set: every member is there and the class is no longer what the game casts it to (106.3 G8)."""
    changes = []
    kind = _closed_to_others(old, new)
    if kind and kind[1] and new.class_name not in allowed:
        changes.append(kind[0])
    if old.super_class != new.super_class and new.super_class not in allowed:
        changes.append(f"extends {old.super_class} -> {new.super_class}")
    if [name for name in set(old.interfaces) ^ set(new.interfaces) if name not in allowed]:
        changes.append(f"implements {list(old.interfaces)} -> {list(new.interfaces)}")
    return changes


def _set_aside_named(modified: list[dict], allowed: set[str], expected: list[str]) -> list[dict]:
    """The modifier changes the caller did not name; the named ones go to `expected`."""
    named = [entry for entry in modified if allowed & {entry["member"], entry["member"].partition("(")[0], entry["name"]}]
    expected += [f"{entry['member']}: modifiers changed (named by --allow-changed)" for entry in named]
    return [{k: v for k, v in entry.items() if k != "name"} for entry in modified if entry not in named]


def _diff_class(class_name: str, old: _ParsedClass, new: _ParsedClass, allowed: set[str] | None = None) -> dict | None:
    expected: list[str] = []
    header = _header_changes(old, new, allowed or set())
    if (old.major_version, old.minor_version) != (new.major_version, new.minor_version):
        expected.append(f"class-file version {old.major_version}.{old.minor_version} -> {new.major_version}.{new.minor_version} (expected -- different compiler/JDK)")
    methods_removed, methods_added, methods_modified, method_expected = _diff_members("method", old.methods, new.methods)
    fields_removed, fields_added, fields_modified, field_expected = _diff_members("field", old.fields, new.fields)
    methods_modified = _set_aside_named(methods_modified, allowed or set(), expected)
    fields_modified = _set_aside_named(fields_modified, allowed or set(), expected)
    expected += method_expected + field_expected
    # What the shipped class already named is no change of the rebuild: refusing it stopped every relink of a class that logs
    # through a StringWriter (review 106.3 area 3, 2026-12-28). It is said, not judged.
    forbidden = [name.replace("/", ".") for name in new.sandbox_refused if name not in old.sandbox_refused]
    kept = [name.replace("/", ".") for name in new.sandbox_refused if name in old.sandbox_refused]
    if not (header or methods_removed or methods_added or methods_modified or fields_removed or fields_added or fields_modified or expected or forbidden or kept):
        return None
    return {
        "class": class_name, "header_changes": header,
        "methods_removed": methods_removed, "methods_added": methods_added, "methods_modified": methods_modified,
        "fields_removed": fields_removed, "fields_added": fields_added, "fields_modified": fields_modified,
        "expected_differences": expected,
        "forbidden_sandbox_references": sorted(forbidden),
        "forbidden_sandbox_references_kept": sorted(kept),
    }


def _classes_from_jar(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename.replace("\\", "/"): read_limited(archive, info, MAX_CLASS_BYTES) for info in archive.infolist() if not info.is_dir() and info.filename.lower().endswith(".class")}


def _code_differs(javap: Path, original_bytes: bytes, new_bytes: bytes) -> dict[str, str]:
    """{class: its first difference in code} between the two jars, or one entry saying why that could not be read."""
    old, new = _classes_from_jar(original_bytes), _classes_from_jar(new_bytes)
    try:
        return differences(javap, {name: (old[name], new[name]) for name in sorted(old.keys() & new.keys())})
    except ClassCodeError as exc:
        return {"(not compared)": str(exc)}


def compare_jars(original_bytes: bytes, new_bytes: bytes, allow_changed: list[str] | None = None) -> dict:
    """Compare a rebuilt jar with the original: class list added/removed, per-class header and member diff."""
    original_classes = _classes_from_jar(original_bytes)
    new_classes = _classes_from_jar(new_bytes)
    added_classes = sorted(set(new_classes) - set(original_classes))
    removed_classes = sorted(set(original_classes) - set(new_classes))
    common = sorted(set(original_classes) & set(new_classes))

    class_changes: list[dict] = []
    unparseable: list[str] = []
    forbidden_overall: list[dict[str, Any]] = []
    for name in common:
        old_info = _parse_class(original_classes[name])
        new_info = _parse_class(new_classes[name])
        if old_info is None or new_info is None:
            unparseable.append(name)
            continue
        diff = _diff_class(name, old_info, new_info, {given.replace(".", "/") for given in allow_changed or []})
        if diff is not None:
            class_changes.append(diff)
            if diff["forbidden_sandbox_references"]:
                forbidden_overall.append({"class": name, "symbols": diff["forbidden_sandbox_references"]})
    for name in added_classes:
        info = _parse_class(new_classes[name])
        if info is None:
            unparseable.append(name)
            continue
        forbidden = [symbol.replace("/", ".") for symbol in info.sandbox_refused]
        if forbidden:
            forbidden_overall.append({"class": name, "symbols": sorted(forbidden)})

    unexpected_member_loss = any(entry["methods_removed"] or entry["fields_removed"] for entry in class_changes)
    unexpected_addition = bool(added_classes) or any(entry["methods_added"] or entry["fields_added"] or entry["methods_modified"] or entry["fields_modified"] for entry in class_changes)
    return {
        "original_class_count": len(original_classes), "new_class_count": len(new_classes),
        "added_classes": added_classes, "removed_classes": removed_classes,
        "class_changes": class_changes, "unparseable_classes": sorted(unparseable),
        "forbidden_sandbox_references": forbidden_overall,
        "header_changes": {entry["class"]: entry["header_changes"] for entry in class_changes if entry["header_changes"]},
        "unexpected_member_or_class_loss": bool(removed_classes) or unexpected_member_loss,
        "has_unreviewed_additions": unexpected_addition,
    }


def classes_without_source(original_bytes: bytes, built: set[str]) -> tuple[list[str], list[str]]:
    """(classes of the original the sources did not make, compiler-made ones among them). `_package_jar` keeps the original's bytes for
    all of them, so the comparison of the two jars never shows one missing (106.3 B5). A synthetic class (`Outer$1`, what older
    compilers made to reach a private constructor) is this compiler's own difference; any other is old code beside new."""
    unbuilt: list[str] = []
    synthetic: list[str] = []
    for name, data in sorted(_classes_from_jar(original_bytes).items()):
        if name in built:
            continue
        info = _parse_class(data)
        (synthetic if info is not None and info.access_flags & _ACC_SYNTHETIC else unbuilt).append(name)
    return unbuilt, synthetic


def _keep_patterns(keep_classes: list[str]) -> list[str]:
    """`--keep-class` values as jar paths: `lib/` for a package folder, `lib/L` for a class. A value that would name every class is refused."""
    patterns = []
    for given in keep_classes:
        path = given.strip().replace("\\", "/").removesuffix(".class")
        path = (path if "/" in path else path.replace(".", "/")).removeprefix("/")
        if not path.strip("/"):
            raise RebuildJarError(f"--keep-class {given!r} names no package folder (lib/) or class (lib/L).")
        patterns.append(path)
    return patterns


def _is_kept(name: str, pattern: str) -> bool:
    """A folder pattern names everything below it; a class pattern that class and its nested ones."""
    return name.startswith(pattern) if pattern.endswith("/") else name.startswith((f"{pattern}.class", f"{pattern}$"))


def _comparison_status(comparison: dict) -> str:
    if comparison["unexpected_member_or_class_loss"]:
        return "FAIL"
    if comparison.get("classes_without_source") or comparison["unparseable_classes"] or comparison["forbidden_sandbox_references"] or comparison["has_unreviewed_additions"] or comparison.get("header_changes") or comparison.get("translation_undone"):
        return "REVIEW"
    return "PASS"


# --- jar packaging (keeps the original manifest and any non-class resources) ------------------

def _package_jar(original_jar: Path, classes_dir: Path, output_jar: Path) -> list[str]:
    """Rebuild original_jar's content, replacing/adding compiled classes; every other entry (the
    manifest included) but a signature is copied through unchanged. Mirrors build.py's package_compiled_jar."""
    class_files = sorted(path for path in classes_dir.rglob("*.class") if path.is_file())
    replacements = {path.relative_to(classes_dir).as_posix(): path for path in class_files}
    with zipfile.ZipFile(original_jar) as original:
        original_entries = {info.filename: read_limited(original, info) for info in original.infolist() if not info.is_dir() and not is_signature_file(info.filename)}
    contents = {name: (replacements[name].read_bytes() if name in replacements else data) for name, data in original_entries.items()}
    contents.update({name: path.read_bytes() for name, path in replacements.items()})
    output_jar.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_jar, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(contents):
            info = zipfile.ZipInfo(name, date_time=_FIXED_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, contents[name])
    return sorted(contents)


def _lost_from_target(target: Path, new_jar: Path, built: set[str]) -> list[str]:
    """What the jar about to be replaced holds that this build did not make and the new jar lacks or holds with other bytes: a patched class
    or data file, or a class added since the original. Installing would undo it. The manifest and signatures are written anew by every tool."""
    if not target.is_file() or not zipfile.is_zipfile(target):
        return []  # nothing in it can be used, so nothing is lost
    with zipfile.ZipFile(target) as current, zipfile.ZipFile(new_jar) as new:
        there = {info.filename: info for info in new.infolist()}
        return sorted(info.filename for info in current.infolist()
                      if not info.is_dir() and info.filename not in built and not is_signature_file(info.filename) and info.filename.upper() != "META-INF/MANIFEST.MF"
                      and (info.filename not in there or read_limited(current, info) != read_limited(new, there[info.filename])))


# --- orchestration --------------------------------------------------------------------------

def rebuild_jar(
    mod: Path, sources: str, jar: str, *,
    vanilla_core: Path | None = None, jdk: Path | None = None,
    provider_roots: list[Path] | None = None, output: Path | None = None, install: bool = False,
    keep_classes: list[str] | None = None, allow_changed: list[str] | None = None, allow_untranslated: list[str] | None = None,
) -> dict:
    """`keep_classes` names what may be taken over from the old jar without source: a bundled library's folder, or a class.
    `allow_changed` names members whose modifiers, and superclasses or interfaces that, may change. `allow_untranslated` names classes
    whose translated text the sources may put back into the author's language."""
    keep = _keep_patterns(keep_classes or [])
    workspace, working = _resolve_workspace(Path(mod))
    sources_dir = _resolve_sources_dir(workspace, working, sources)
    original_jar, relative_jar = _resolve_original_jar(workspace, working, jar)

    base = {
        "schema_version": SCHEMA_VERSION, "mode": "REBUILD_JAR", "mod": str(workspace),
        "sources": str(sources_dir), "original_jar": str(original_jar), "relative_jar": relative_jar or original_jar.name,
    }

    jdk_info = find_jdk(jdk)
    if jdk_info is None:
        return {**base, "status": "UNAVAILABLE", "reason": "No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).", "installed": False, "install_note": None}

    java_sources = sorted(path for path in sources_dir.rglob("*.java") if "disabled_files" not in path.relative_to(sources_dir).parts)
    if not java_sources:
        return {**base, "status": "FAIL", "reason": f"No .java sources found under {sources_dir}.", "installed": False, "install_note": None}

    classpath_result: ClasspathResult = assemble_classpath(working, vanilla_core, provider_roots)
    working_jar = working / (relative_jar or original_jar.name)
    # A jar named by its path under working/ (`escalation apply --rebuild-jar`) stays on the classpath: it stands in for the
    # classes it has no source for, which the result then lists.
    named_in_working = _cli_path(jar).parts[:1] == ("working",)
    excluded = set() if named_in_working else {str(working_jar)}
    classpath = classpath_result.classpath(exclude=excluded)

    output_dir = Path(output).expanduser().resolve() if output is not None else Path(tempfile.mkdtemp(prefix="bf-rebuild-jar-"))
    # A folder of its own for each run: a reused --output still held the class of a source deleted since, which passed as built.
    output_dir.mkdir(parents=True, exist_ok=True)
    classes_dir = Path(tempfile.mkdtemp(prefix="classes-", dir=output_dir))
    run = run_javac(jdk_info.javac, classpath, java_sources, classes_dir)

    classpath_summary = classpath_result.summary()
    classpath_summary["excluded_from_compile"] = sorted(entry for entry in classpath_result.mod_jars if excluded and Path(entry).resolve() == working_jar.resolve())
    result = {
        **base, "output": str(output_dir), "classes_dir": str(classes_dir), "keep_class": keep,
        "jdk": {"home": str(jdk_info.home), "source": jdk_info.source},
        "classpath": classpath_summary,
        "compile": {"success": run.success, "errors": run.errors, "error_count": len(run.errors), "returncode": run.returncode},
        "installed": False, "install_note": None,
    }
    if not run.success:
        return {**result, "status": "FAIL", "new_jar": None, "comparison": None}

    new_jar_path = output_dir / original_jar.name
    _package_jar(original_jar, classes_dir, new_jar_path)
    comparison = compare_jars(original_jar.read_bytes(), new_jar_path.read_bytes(), allow_changed)
    comparison["code_differs"] = _code_differs(jdk_info.javap, original_jar.read_bytes(), new_jar_path.read_bytes())
    built = {path.relative_to(classes_dir).as_posix() for path in classes_dir.rglob("*.class")}
    unbuilt, comparison["synthetic_classes_kept"] = classes_without_source(original_jar.read_bytes(), built)
    comparison["classes_kept_on_request"] = [name for name in unbuilt if any(_is_kept(name, pattern) for pattern in keep)]
    comparison["classes_without_source"] = [name for name in unbuilt if name not in comparison["classes_kept_on_request"]]
    # The jar about to be replaced holds the translation; the original named by --jar is often the author's own language.
    made = {name: (classes_dir / name).read_bytes() for name in sorted(built)}
    shipped, unread = shipped_nests(working_jar if working_jar.is_file() else original_jar, made)
    comparison["translation_undone"] = undone_translations(shipped, made, allow_untranslated)
    comparison["text_not_compared"] = unread + [f"{name}: {why}" for name in sorted(shipped.keys() & made.keys())
                                                for why in text_changes(shipped[name], made[name]).get("text_not_compared", [])]
    status = _comparison_status(comparison)
    result = {**result, "new_jar": str(new_jar_path), "comparison": comparison, "status": status}

    if install:
        if status != "PASS":
            result["install_note"] = f"refused: status is {status}, not PASS"
            if comparison["classes_without_source"]:
                result["install_note"] = (f"refused: status is {status}, not PASS; {len(comparison['classes_without_source'])} class(es) have no source and are the original's: "
                                          + ", ".join(comparison["classes_without_source"][:5])
                                          + ". For a library the jar bundles, name its folder: --keep-class lib/ (repeatable; or one class, lib/L)")
            elif comparison["translation_undone"]:
                result["install_note"] = f"refused: status is {status}, not PASS; {comparison['translation_undone'][0]}"
            return result
        if relative_jar is None:
            result["install_note"] = (f"refused: {original_jar} lies in no mod folder of this workspace, so where it belongs in working/ is not known; "
                                      "name the jar as mod_info.json does (--jar jars/x.jar)")
            return result
        target = resolve_inside(working, relative_jar)
        patched = _lost_from_target(target, new_jar_path, built)
        if patched:
            result["install_note"] = (f"refused: working/{relative_jar} holds {len(patched)} file(s) the new jar lacks or takes from the original with other bytes "
                                      f"(a patch?): {', '.join(patched[:5])}. Rebuild from the jar in place: --jar working/{relative_jar}")
            return result
        scratch = workspace / "scratch"
        scratch.mkdir(exist_ok=True)
        today = date.today().isoformat()
        moved_to: Path | None = None
        if target.is_file():
            moved_dir = scratch / f"moved-{today}"
            destination = moved_dir / relative_jar
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                stem, suffix, n = destination.stem, destination.suffix, 2
                while destination.exists():
                    destination = destination.parent / f"{stem}-{n}{suffix}"
                    n += 1
            shutil.move(str(target), str(destination))
            moved_to = destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(new_jar_path, target)
        record_install(workspace, target, "rebuild-jar", today)
        log_relative_from = str(Path("working") / relative_jar).replace("/", "\\")
        kept = len(comparison["classes_kept_on_request"])
        kept_note = f"; {kept} class(es) without source kept from the old jar: --keep-class {' '.join(keep)}" if kept else ""
        with (scratch / "MOVES.log").open("a", encoding="utf-8") as handle:
            if moved_to is not None:
                log_relative_to = str(moved_to.relative_to(scratch))
                handle.write(f"{today} moved {log_relative_from} -> scratch\\{log_relative_to} (rebuild-jar: verified PASS against original, installed{kept_note})\n")
            else:
                handle.write(f"{today} added {log_relative_from} (rebuild-jar: verified PASS against original, installed; no previous working jar present{kept_note})\n")
        result["installed"] = True
        result["install_note"] = None
        result["moved_original_to"] = str(moved_to) if moved_to is not None else None
        result["installed_to"] = str(target)

    return result

"""`bridgeforge patch-jar-class`: recompile a few edited classes and swap them into a mod jar, checked with javap.

On 2026-09-29/30 this was done by hand eight times: FlowerGod, Broken Star, Flu-X, Molecular Replicator, Unusually
Gullible Hullmods, Vayra's Sector, Arkships, Pegasus Belt Council and First Persean Empire. Each time the mod's bundled
source did not rebuild the whole jar without losing a member (`rebuild-jar` refuses that, correctly), but the one
edited class compiled cleanly against RC8, the jar itself and the rig's libraries.

What it does:
- Compiles only the given sources, with the working jar on the classpath (the other classes it needs).
- Requires every produced class to replace a class already in the jar. A new top-level class is refused; a new
  inner class is reported.
- Compares each class with the shipped one: members (reusing rebuild-jar's class-file diff) and, with javap, the
  multiset of method calls and the number of null checks. String-concatenation and logging calls are listed apart,
  since compilers build concatenation differently.
- Installs only with install=True. A removed member (one overload too: `foo(LA;)V`) refuses unless `allow_removed` names it, as when a hull-mod
  field moves to per-ship custom data. The old jar and the old sources go to scratch/jar-patch-<date>/, and each
  edited source is copied back to the source tree it came from when `source_root` is given.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path

from bridgeforge.explain_proofs import record_install
from bridgeforge.file_hash import sha256_file
from bridgeforge.safeio import safe_rmtree, verify_written
from bridgeforge.bytecode.class_code import ClassCodeError, Rewrites, differences, member_differences
from bridgeforge.bytecode.java_toolchain import assemble_classpath, find_jdk, run_javac
from bridgeforge.mod_files import jar_files, read_mod_info
from bridgeforge.rebuild_jar import _closed_to_others, _diff_class, _parse_class, _ParsedClass
from bridgeforge.scan.scan_classfile import _parse_class_file, iter_class_files_in_jars
from bridgeforge.scan.scan_sandbox import sandbox_forbidden
from bridgeforge.translation_formats import _class_string_constants
from bridgeforge.zipsafe import MAX_CLASS_BYTES, is_signature_file, read_limited

SCHEMA_VERSION = 1
_UNTRANSLATED = re.compile("[\u0400-\u04ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")  # Cyrillic, kana, Han, Hangul
_NOISE = re.compile(r"StringBuilder|String\.valueOf|StringConcatFactory|makeConcat|Logger|getLogger")


class JarPatchError(ValueError):
    pass


def _in_nest(call: str, class_entry: str) -> bool:
    """`call` ("owner.name:desc", or "name:desc" for the class itself) targets the class's own nest."""
    outer = class_entry.removesuffix(".class").split("$", 1)[0]
    owner = call.split(":", 1)[0].rsplit(".", 1)[0] if "." in call.split(":", 1)[0] else outer
    return owner == outer or owner.startswith(outer + "$")


def _javap_stats(javap: Path, class_file: Path) -> tuple[Counter, int]:
    # Bytes, decoded leniently: javap prints string constants in the platform encoding, and a text-mode read of a class with
    # an 'è' constant left stdout None (Bultach Coalition, 2026-11-16; ROADMAP-3 item 92.25).
    out = subprocess.run([str(javap), "-c", "-p", str(class_file)], capture_output=True, check=False).stdout.decode("utf-8", errors="replace")
    calls: Counter = Counter()
    previous = ""
    for line in out.splitlines():
        found = re.search(r"//\s*(?:Method|InterfaceMethod)\s+(\S+)", line)
        if found:
            # Objects.requireNonNull(this) is javac checking `this` before a static constant written as
            # `this.CONSTANT` (decompiler output; Special Hullmod Upgrades, Bounties Expanded, 2026-10-01). `this` is
            # never null, so the check does nothing and is not counted as a call.
            if not (found.group(1).startswith("java/util/Objects.requireNonNull:") and re.search(r":\s*aload_0\s*$", previous)):
                calls[found.group(1)] += 1
        if re.search(r"^\s*\d+:", line):
            previous = line
    return calls, len(re.findall(r"\bif(?:non)?null\b", out))


def _package_path(source: Path) -> str:
    match = re.search(r"^\s*package\s+([\w.]+)\s*;", source.read_text(encoding="utf-8", errors="replace"), re.M)
    return match.group(1).replace(".", "/") if match else ""


def shipped_release(jar_path: Path, sources: list[Path]) -> str | None:
    """The Java release of the jar class the first source replaces (ROADMAP-3 item 92.26): a jar built for Java 8 gets
    Java 8 classes. None when no source's class is in the jar (javac's default, 17, then applies)."""
    from bridgeforge.bytecode.java_toolchain import class_release
    from bridgeforge.zipsafe import MAX_CLASS_BYTES, read_limited

    with zipfile.ZipFile(jar_path) as archive:
        names = set(archive.namelist())
        for source in sources:
            package = _package_path(Path(source))
            entry = f"{package}/{Path(source).stem}.class" if package else f"{Path(source).stem}.class"
            if entry in names:
                return class_release(read_limited(archive, archive.getinfo(entry), MAX_CLASS_BYTES))
    return None


def shipped_debug(jar_path: Path, sources: list[Path]) -> list[str]:
    """`-g` when the jar's class for one of these sources names its local variables: with `-g` javac also stores a `final` local constant that nothing
    reads, and every later slot moves (Stinger Shipyards' sex_SurveyData, 2026-12-29)."""
    entries = ["/".join(filter(None, (_package_path(Path(source)), Path(source).stem))) + ".class" for source in sources]
    return ["-g"] if any(b"LocalVariableTable" in data for data in _read_named(jar_path, entries).values()) else []


_COMPILER_MADE = ("lambda$", "access$", "$$$reportNull$$$")
_ACC_PRIVATE, _ACC_BRIDGE, _ACC_SYNTHETIC = 0x0002, 0x0040, 0x1000


def _changed_descriptors(class_name: str, old: _ParsedClass, new: _ParsedClass, settled: set[str]) -> list[str]:
    """Members whose name stays while this descriptor goes, as `foo(LA;)V`: a class calling the old one gets
    NoSuchMethodError, and comparing names alone let it through (106.3 A10). Left out: a private member (only its own nest,
    compiled with it, can reach it), a constructor of an anonymous or local class (it grows with the locals the body
    uses) and what the compiler makes (a synthetic constructor for a private one, which javac 11+ no
    longer writes); a bridge method stays in, since outside callers do reach it. `settled` holds names already judged."""
    changed = []
    local = re.search(r"\$\d", class_name) is not None  # A$1, A$1L: named after their number, never by other source
    for kept, members in ((new.methods, old.methods), (new.fields, old.fields)):
        for key, member in members.items():
            name, descriptor = key
            made = member.access_flags & _ACC_SYNTHETIC and not member.access_flags & _ACC_BRIDGE
            label = f"{name}{'' if descriptor.startswith('(') else ':'}{descriptor}"
            if local and name == "<init>":
                continue
            if key in kept or name in settled or label in settled or made or member.access_flags & _ACC_PRIVATE or name.startswith(_COMPILER_MADE):
                continue
            changed.append(label)
    return sorted(changed)


def _read_named(jar_path: Path, names) -> dict[str, bytes]:
    """The jar's entries with these names, looked up by name (not a walk of the jar's classes)."""
    found = {}
    with zipfile.ZipFile(jar_path) as archive:
        for name in names:
            try:
                info = archive.getinfo(name)
            except KeyError:
                continue
            found[name] = read_limited(archive, info, MAX_CLASS_BYTES)
    return found


def _patch_classpath(workspace: Path, working: Path, vanilla_core: Path | None, provider_roots: list[Path] | None, extra: list[Path] | None) -> str:
    if provider_roots is None:
        from bridgeforge.rig.queue_rig import queue_rig_mods

        rig_mods = queue_rig_mods(workspace.parent, vanilla_core)
        provider_roots = [rig_mods] if rig_mods else []
    # Declared dependencies are also looked up in the queue: Magellan Shenanigans needs Magellan Protectorate's
    # classes, a queued mod not in the rig (2026-10-01). Only the rig's jars are added wholesale (below).
    dependency_roots = [*provider_roots, workspace.parent] if workspace.parent not in provider_roots else list(provider_roots)
    classpath = [assemble_classpath(working, vanilla_core, dependency_roots).classpath()]
    # Also every jar the rig's mods declare: the game loads them together, and a mod can use a library it never
    # declared (Vayra's Sector and LazyLib, 2026-09-30). Only declared jars: FlowerGod's build/cp held a game jar copy.
    # Not the rig's own copy of this mod: a class since removed from working/ would still compile from it (106.3 G1).
    own = (read_mod_info(working) or {}).get("id")
    for root in provider_roots:
        for info_path in sorted(Path(root).glob("*/mod_info.json")):
            info = read_mod_info(info_path.parent) or {}
            if own is None or info.get("id") != own:
                classpath += [str(jar) for jar in jar_files(info_path.parent, info)]
    # Library jars named by the caller: a mod can use one it never declared (Navarchy of Tania imports LazyLib and
    # Nexerelin with no mod_info dependency, 2026-11-16; ROADMAP-3 item 92.26).
    classpath += [str(Path(jar)) for jar in extra or [] if Path(jar).is_file()]
    return os.pathsep.join(entry for entry in classpath if entry)


_ACC_PROTECTED, _ACC_STATIC = 0x0004, 0x0008
_ACC_FINAL_ABSTRACT = 0x0410  # newly final: a class that overrides or writes it no longer links; newly abstract: a call has no code to run
_FLAG_WORDS = ((0x0001, "public"), (_ACC_PRIVATE, "private"), (_ACC_PROTECTED, "protected"), (_ACC_STATIC, "static"), (0x0010, "final"), (0x0400, "abstract"))


def _flag_words(flags: int) -> str:
    words = [word for bit, word in _FLAG_WORDS if flags & bit]
    return " ".join(words if flags & 0x0007 else ["package-private", *words])


def _access_rank(flags: int) -> int:
    return 3 if flags & 0x0001 else 2 if flags & _ACC_PROTECTED else 0 if flags & _ACC_PRIVATE else 1


def _changed_access(entry: str, old: _ParsedClass, new: _ParsedClass, allowed: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """(every member whose flags changed, those another class can no longer reach the same way). A member that lost access, or went to
    or from static, passes the member comparison and then throws IllegalAccessError or IncompatibleClassChangeError in the
    class that uses it (106.3 G7). Left out of the second list: what nothing outside the nest reaches, as in `_changed_descriptors`."""
    changed: dict[str, list[str]] = {}
    refused = []
    local = re.search(r"\$\d", entry) is not None
    for kind, before, after in (("methods_modified", old.methods, new.methods), ("fields_modified", old.fields, new.fields)):
        for key in sorted(before.keys() & after.keys()):
            was, now = before[key].access_flags, after[key].access_flags
            if _flag_words(was) == _flag_words(now):
                continue
            label = f"{key[0]}{'' if key[1].startswith('(') else ':'}{key[1]}"
            text = f"{label}: {_flag_words(was)} -> {_flag_words(now)}"
            changed.setdefault(kind, []).append(text)
            reached = not was & (_ACC_PRIVATE | _ACC_SYNTHETIC) and not (local and key[0] == "<init>")
            if reached and (_access_rank(now) < _access_rank(was) or (was ^ now) & _ACC_STATIC or now & ~was & _ACC_FINAL_ABSTRACT) and not allowed & {key[0], label}:
                refused.append(text)
    if old.access_flags & 0x0001 and not new.access_flags & 0x0001 and entry.removesuffix(".class") not in allowed:
        refused.append(f"{entry.removesuffix('.class')}: public -> package-private")
    became = _closed_to_others(old, new)
    if became and not local:
        changed.setdefault("class_modified", []).append(became[0])
        if became[1] and entry.removesuffix(".class") not in allowed:
            refused.append(f"{entry.removesuffix('.class')}: {became[0]}")
    return changed, refused


def _header_refusal(name: str, old: bytes, new: bytes, allowed: set[str]) -> list[str]:
    """The class header must not change. Epta's seven_defensefunnels says `extends BaseHullMod` with `import ...combat.*`; another
    rig mod's jar on the classpath held a data/hullmods/BaseHullMod, javac preferred that same-package class, and the patched
    class extended a class the game did not have: NoClassDefFoundError at startup (EPTA-20261013). A new superclass the
    caller names is meant (`port-interfaces` gives a class the game's own base class)."""
    before, after = _parse_class_file(old), _parse_class_file(new)
    if before is None or after is None:
        return []
    if (before.super_class == after.super_class or after.super_class in allowed) and not (set(before.interfaces) ^ set(after.interfaces)) - allowed:
        return []
    return [f"{name}: class header changed (extends {before.super_class} -> {after.super_class}, implements "
            f"{sorted(before.interfaces)} -> {sorted(after.interfaces)}); import the intended type explicitly, or name what is meant to change with --allow-changed"]


def _compare_class(name: str, old: bytes, data: bytes, javap: Path, allowed: set[str], allowed_changes: set[str]) -> tuple[dict, list[str]]:
    """(the row of a class the jar already has, why it may not replace it)."""
    entry: dict = {"class": name}
    old_parsed, new_parsed = _parse_class(old), _parse_class(data)
    if old_parsed is None or new_parsed is None:
        return entry, [f"{name}: the {'shipped' if old_parsed is None else 'new'} class cannot be read, so its members cannot be compared"]
    diff = _diff_class(name, old_parsed, new_parsed) or {}
    # Compare raw member names: the diff's labels join name and descriptor ("checkF").
    gone = ({key[0] for key in old_parsed.methods} - {key[0] for key in new_parsed.methods}) | \
           ({key[0] for key in old_parsed.fields} - {key[0] for key in new_parsed.fields})
    # $$$reportNull$$$N is IntelliJ's @NotNull instrumentation, generated per class; javac does not emit it, so a
    # recompiled class always loses it (Exotica 2.1.1-RC3 ExoticaTechHM$1/$2, 2026-10-26). Like lambda$/access$,
    # it is compiler-made, never called from outside the class.
    removed = sorted(member for member in gone if member not in allowed and not member.startswith(_COMPILER_MADE))
    removed += _changed_descriptors(name, old_parsed, new_parsed, gone | allowed)
    refusals = [f"{name}: removed {', '.join(removed)} (name them in allow_removed if intended)"] if removed else []
    modified, unreachable = _changed_access(name, old_parsed, new_parsed, allowed_changes)
    if unreachable:
        refusals.append(f"{name}: less access, a static change, or newly final or abstract: {', '.join(unreachable)} (name them with --allow-changed if intended)")
    refusals += _header_refusal(name, old, data, allowed_changes)
    with tempfile.TemporaryDirectory() as tmp:
        before, after = Path(tmp) / "before.class", Path(tmp) / "after.class"
        before.write_bytes(old)
        after.write_bytes(data)
        old_calls, old_null = _javap_stats(javap, before)
        new_calls, new_null = _javap_stats(javap, after)
    changed = {k: new_calls.get(k, 0) - old_calls.get(k, 0) for k in set(old_calls) | set(new_calls) if new_calls.get(k, 0) != old_calls.get(k, 0)}
    entry.update({
        "members": {k: diff.get(k, []) for k in ("methods_removed", "methods_added", "fields_removed", "fields_added") if diff.get(k)} | modified,
        "calls_changed": {k: v for k, v in sorted(changed.items()) if not _NOISE.search(k) and not _in_nest(k, name)},
        "concat_or_logging_calls_changed": sorted(k for k in changed if _NOISE.search(k)),
        # Calls inside the class's own nest: an old javac reached a private inner member through a synthetic
        # access$NNN bridge, Java 11+ calls it directly (VayraGhostShip$NanobotData, 2026-09-30). Shown, not counted.
        "nest_calls_changed": {k: v for k, v in sorted(changed.items()) if not _NOISE.search(k) and _in_nest(k, name)},
        "null_checks": [old_null, new_null],
        "forbidden_sandbox_references": diff.get("forbidden_sandbox_references", []),
        "forbidden_sandbox_references_kept": diff.get("forbidden_sandbox_references_kept", []),  # the shipped class names them too
    })
    if entry["forbidden_sandbox_references"]:
        refusals.append(f"{name}: forbidden sandbox references {entry['forbidden_sandbox_references']}")
    return entry, refusals


def _new_class(name: str, data: bytes, jar: str) -> tuple[dict, list[str]]:
    """(the row of a class the jar does not have, why it may not go in)."""
    refusals = [] if "$" in name.rsplit("/", 1)[-1] else [f"{name} is not in {jar}: a new top-level class"]
    info = _parse_class_file(data)
    forbidden = sandbox_forbidden(info.referenced_classes, data) if info else ["the class cannot be read"]
    if forbidden:
        refusals.append(f"{name}: forbidden sandbox references {forbidden}")
    return {"class": name, "new": True}, refusals


NOT_THE_SOURCE = "the source is not what the jar's class was built from"
NEXT_STEP = ("Do not build from this source: decompile the class from the jar (decompile-jar) and edit that with patch-jar-class. "
             "`relink` takes the bytecode route by itself where only a void return became a value")


def _source_differs(jar_path: Path, new_classes: dict[str, bytes], shipped: dict[str, bytes], javap: Path, rewrites: Rewrites) -> dict[str, str]:
    """{class entry: why it, but for what the calling tool rewrites, is not the jar's own} (106.3 G1), for each that differs, a class
    the source makes and the jar lacks, or the other way round. A compiler-made class (`Outer$1` for a private constructor) is neither."""
    def made_by_hand(data: bytes) -> bool:
        parsed = _parse_class(data)
        return parsed is None or not parsed.access_flags & _ACC_SYNTHETIC

    outer = {name.removesuffix(".class") for name in new_classes if "$" not in name.rsplit("/", 1)[-1]}
    unread: list[str] = []
    nested = {name: data for _jar, name, data in iter_class_files_in_jars([jar_path], unread, skipped_entries=unread)
              if "$" in name and name not in new_classes and name.partition("$")[0] in outer}
    found = differences(javap, {name: (shipped[name], data) for name, data in new_classes.items() if name in shipped}, rewrites)
    found |= {name: "the source makes it, the jar has no such class" for name, data in new_classes.items() if name not in shipped and made_by_hand(data)}
    found |= {name: "the jar has it, the source does not make it" for name, data in nested.items() if made_by_hand(data)}
    found |= {text: "the jar has it and it cannot be read" for text in unread if any(f"{name}$" in text for name in outer)}
    return dict(sorted(found.items()))


def _code_changes(pairs: dict[str, tuple[bytes, bytes]], javap: Path) -> dict[str, list[str]]:
    """{class entry: the members whose code is not the jar's} (104.74). A difference nobody asked for, in a method nobody edited, is how a
    source of another revision shows itself."""
    try:
        return {name: sorted(members) for name, members in member_differences(javap, pairs).items()}
    except ClassCodeError as exc:
        return {name: [f"not compared: {exc}"] for name in pairs}


def _texts(data: bytes) -> Counter:
    """A class's texts, each piece of a concatenation by itself: javac writes `"a " + n + " b"` as one recipe or as two strings."""
    return Counter(piece for text in _class_string_constants(data).values() for piece in re.split("[\x01\x02]", text) if piece.strip())


def _text_changes(old: bytes, new: bytes) -> dict[str, list[str]]:
    """The texts of the jar's class that the rebuild lacks, and those it adds."""
    try:
        had, has = _texts(old), _texts(new)
    except ValueError as exc:  # half of a surrogate pair, as a regular expression over them holds
        return {"text_not_compared": [str(exc)]}
    return {key: texts for key, texts in (("text_lost", sorted((had - has).keys())), ("text_added", sorted((has - had).keys()))) if texts}


def _undone_translation(outer: str, old: list[bytes], new: list[bytes]) -> list[str]:
    """Why a class and its nested ones may not go in: the source would put the author's language back over a translation. Mirfak Parcel Service
    (2027-01-02): its `src/` is the author's Chinese, its jar the English translation, and a build of one corrected source passed every other
    check. Compared over the whole nest, as anonymous classes change places. An author's own edit of a Chinese text takes a Chinese one away,
    and an id that changes beside it is one word, so neither is refused."""
    try:
        had, has = (sum(map(_texts, side), Counter()) for side in (old, new))
    except ValueError:
        return []  # `_text_changes` says so in the class's row
    foreign = sorted(text for text in has.keys() - had.keys() if _UNTRANSLATED.search(text))
    words = re.compile(r"[^\W\d_]" if not any(map(_UNTRANSLATED.search, had)) else r"[^\W\d_]\s+[^\W\d_]")  # a class with no such text: any word
    translated = sorted(text for text in had.keys() - has.keys() if not _UNTRANSLATED.search(text) and words.search(text))
    if not foreign or not translated:
        return []
    return [f"{outer}: the source brings back untranslated text ({foreign[0][:60]!r}) where the jar has {translated[0][:60]!r}: it would undo a "
            f"translation. Edit a source that holds the jar's text (or, if intended, build it with patch-jar-class --allow-untranslated {outer})"]


def patch_jar_classes(workspace: Path, jar: str, sources: list[Path], *, vanilla_core: Path | None = None,
                      provider_roots: list[Path] | None = None, source_root: str | None = None,
                      allow_removed: list[str] | None = None, install: bool = False, jdk: Path | None = None,
                      extra_classpath: list[Path] | None = None, release: str | None = None, allow_changed: list[str] | None = None,
                      allow_untranslated: list[str] | None = None,
                      same_code: Rewrites | None = None, guard: Callable[[dict[str, bytes]], list[str]] | None = None) -> dict:
    """`allow_changed`: members that may lose access or change static, and a new superclass, by name. `allow_untranslated`: classes
    (path/Class) whose translated text may go. `same_code`: refuse unless the sources
    give the jar's own code but for these rewrites. `guard`: given the new classes, says why one may not go in."""
    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    jar_path = (working / jar).resolve()
    if not jar_path.is_file():
        raise JarPatchError(f"{jar_path} is not a file.")
    sources = [Path(s).expanduser().resolve() for s in sources]
    missing = [str(s) for s in sources if not s.is_file()]
    if missing:
        raise JarPatchError("Missing sources: " + ", ".join(missing))
    jdk_info = find_jdk(jdk)
    if jdk_info is None:
        raise JarPatchError("No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).")
    classpath = _patch_classpath(workspace, working, vanilla_core, provider_roots, extra_classpath)
    with tempfile.TemporaryDirectory(prefix="bf-jar-patch-") as directory:
        built = Path(directory) / "classes"
        run = run_javac(jdk_info.javac, classpath, sources, built, release=release or shipped_release(jar_path, sources),
                        extra_args=shipped_debug(jar_path, sources))
        new_classes = {p.relative_to(built).as_posix(): p.read_bytes() for p in sorted(built.rglob("*.class"))}
    result: dict = {"schema_version": SCHEMA_VERSION, "mode": "PATCH_JAR_CLASS", "workspace": str(workspace), "jar": jar,
              "sources": [str(s) for s in sources], "compile": {"success": run.success, "errors": run.errors[:20]},
              "classes": [], "installed": False}
    if not run.success:
        return {**result, "status": "FAIL", "reason": "compile failed"}

    shipped = _read_named(jar_path, new_classes)
    refusals: list[str] = []
    for name, data in sorted(new_classes.items()):
        row, why = _new_class(name, data, jar) if name not in shipped else \
            _compare_class(name, shipped[name], data, jdk_info.javap, set(allow_removed or []), set(allow_changed or []))
        if name in shipped and len(row) > 1:  # a class that could not be read has its name only
            row = {**row, **_text_changes(shipped[name], data)}
        result["classes"].append(row)
        refusals += why
    for outer in sorted({name.removesuffix(".class").partition("$")[0] for name in new_classes} - {name.replace(".", "/") for name in allow_untranslated or []}):
        nest = [name for name in new_classes if name.removesuffix(".class").partition("$")[0] == outer]
        refusals += _undone_translation(outer, [shipped[name] for name in nest if name in shipped], [new_classes[name] for name in nest])
    readable = {row["class"] for row in result["classes"] if "null_checks" in row}
    changes = _code_changes({name: (shipped[name], data) for name, data in new_classes.items() if name in readable}, jdk_info.javap)
    result["classes"] = [{**row, "code_changed": changes[row["class"]]} if row["class"] in changes else row for row in result["classes"]]
    if same_code is not None:
        result["source_differs"] = _source_differs(jar_path, new_classes, shipped, jdk_info.javap, same_code)
        refusals += [f"{name}: {NOT_THE_SOURCE}. First difference: {why}. {NEXT_STEP}" for name, why in result["source_differs"].items()]
    if guard is not None:
        refusals += guard(new_classes)
    result.update({"status": "REFUSED" if refusals else "PASS", "refusals": refusals})
    if not install or refusals:
        return result
    return _install_patch(workspace, jar_path, sources, source_root, new_classes, result)


def _install_patch(workspace: Path, jar_path: Path, sources: list[Path], source_root: str | None, new_classes: dict[str, bytes], result: dict) -> dict:
    working = workspace / "working"
    signatures = signature_files(jar_path)
    backup, kept = install_jar_classes(workspace, jar_path, new_classes)
    copied = []
    built = [source for source in sources if source.is_relative_to(working)]
    if source_root:
        root = (working / source_root).resolve()
        for source in sources:
            target = root / _package_path(source) / source.name
            if target.resolve() == source:
                continue
            if target.is_file():
                (backup / "src-before" / target.relative_to(root)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup / "src-before" / target.relative_to(root))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            verify_written(target, source.read_bytes())
            built.append(target)
            copied.append(str(target.relative_to(working)))
    result = {**result, "installed": True, "backup_jar": str(kept), "sources_copied": copied}
    if signatures:
        result["signature_files_dropped"] = signatures
    (backup / f"PATCH-{jar_path.stem}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if built:  # 104.61 d: `jar-source-not-rebuilt` kept reporting Stinger Shipyards' two sources after this command built them
        from bridgeforge.bytecode.src_to_jar import record_built
        record_built(working, jar_path, built, new_classes)
    return result


def signature_files(jar_path: Path) -> list[str]:
    with zipfile.ZipFile(jar_path) as archive:
        return [name for name in archive.namelist() if is_signature_file(name)]


def install_jar_classes(workspace: Path, jar_path: Path, new_classes: dict[str, bytes], by: str = "patch-jar-class") -> tuple[Path, Path]:
    """Swap `new_classes` ({entry: bytes}) into the jar: the old jar is kept in scratch/jar-patch-<date>/, every other entry
    is copied with its own ZipInfo (the live-proven way; a .NET-rewritten jar loaded no class, Station Augments
    2026-10-11), and the write is verified. Returns (backup folder, kept jar). Used by `patch_jar_classes` and the bytecode
    relink (100.23). A signed jar's signature files are left out (`zipsafe.is_signature_file`)."""
    backup = workspace / "scratch" / f"jar-patch-{date.today().isoformat()}"
    backup.mkdir(parents=True, exist_ok=True)
    kept = backup / f"{jar_path.name}.before"
    n = 2
    while kept.exists():
        kept = backup / f"{jar_path.name}.before-{n}"
        n += 1
    shutil.copy2(jar_path, kept)
    temp = jar_path.with_suffix(jar_path.suffix + ".tmp")
    with zipfile.ZipFile(kept) as source_jar, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as target_jar:
        names = set(source_jar.namelist())
        for info in source_jar.infolist():
            if is_signature_file(info.filename):
                continue
            target_jar.writestr(info, new_classes.get(info.filename) or read_limited(source_jar, info.filename))
        for name, data in new_classes.items():
            if name not in names:
                target_jar.writestr(name, data)
    # A jar that just appeared in the workspace may be held open briefly by an indexer (VS Code's Java extension,
    # Arkgneisis 2026-09-30: WinError 5); retry before giving up, and never leave the temp behind.
    import time

    payload = temp.read_bytes()
    for attempt in range(10):
        try:
            temp.replace(jar_path)
            break
        except PermissionError:
            if attempt == 9:
                temp.unlink(missing_ok=True)
                raise
            time.sleep(1)
    verify_written(jar_path, payload)
    record_install(workspace, jar_path, by)
    return backup, kept


_OBJECT_METHODS = ("equals:(Ljava/lang/Object;)Z", "hashCode:()I", "toString:()Ljava/lang/String;", "getClass:()Ljava/lang/Class;")


def _drop_object_owner_swaps(calls_changed: dict[str, int]) -> dict[str, int]:
    """Remove an Object method whose recorded owner changed (`Object.equals` -> `CampaignFleetAPI.equals`): javac
    versions name the receiver's static type or Object, the same method either way (Epta, Scy Nation, 2026-09-30)."""
    rest = dict(calls_changed)
    # javac 9+ checks an implicit null (an inner-class `outer.new`, a method reference) with Objects.requireNonNull
    # where older javac called getClass() (Special Hullmod Upgrades, 2026-10-01): the same check.
    swap = [c for c in rest if c.endswith(".getClass:()Ljava/lang/Class;")]
    need = "java/util/Objects.requireNonNull:(Ljava/lang/Object;)Ljava/lang/Object;"
    if swap and need in rest and rest[need] > 0 and sum(rest[c] for c in swap) == -rest[need]:
        for call in [*swap, need]:
            del rest[call]
    for method in _OBJECT_METHODS:
        hits = {call: delta for call, delta in rest.items() if call.endswith("." + method) or call == method}
        if hits and sum(hits.values()) == 0:
            for call in hits:
                del rest[call]
    return rest


def _only_return_type_relinks(calls_changed: dict[str, int]) -> list[str]:
    """The changed calls, when they pair up exactly as `owner.name:(args)OLD` -n / `owner.name:(args)NEW` +n: the same
    call sites linked to a new return type. Empty when anything else changed. Object-method owner swaps are ignored."""
    calls_changed = _drop_object_owner_swaps(calls_changed)
    if not calls_changed:
        return ["(Object-method owner only)"]
    by_site: dict[str, dict[int, str]] = {}
    for call, delta in calls_changed.items():
        site, _, returned = call.rpartition(")")
        by_site.setdefault(site, {})[delta] = returned
    relinks = []
    for site, deltas in by_site.items():
        if len(deltas) != 2 or sum(deltas) != 0:
            return []
        relinks.append(f"{site}){deltas[min(deltas)]} -> {deltas[max(deltas)]}")
    return sorted(relinks)


def find_decompiler(workspace: Path) -> Path | None:
    """Vineflower (the maintained Fernflower fork): $BF_DECOMPILER, else the queue's _tools/vineflower-*.jar. Fetched
    from Maven Central 2026-09-30 (1.12.0, SHA-1 checked); a local tool, never committed."""
    import os

    named = os.environ.get("BF_DECOMPILER")
    if named and Path(named).is_file():
        return Path(named)
    found = sorted(Path(workspace).parent.glob("_tools/vineflower-*.jar"))
    return found[-1] if found else None


_failed_decompiles: set[Path] = set()  # in this run: one try each, however many classes ask


def _decompiled_tree(workspace: Path, jar: str, java: Path, decompiler: Path) -> Path | None:
    """The jar decompiled, in a folder named after the jar's content: a jar translated after its first decompile got its
    untranslated texts back from the old folder, and two jars of one name shared it (106.3 G2). A failed run is made again."""
    source, trees = workspace / "working" / jar, workspace / "scratch" / "jar-packets" / "_decompiled"
    out = trees / f"{Path(jar).stem}-{sha256_file(source)[:16]}"
    record = out / "PROVENANCE.txt"
    finished = record.is_file() and "\nExit: 0\n" in record.read_text(encoding="utf-8", errors="replace")
    if not finished and out not in _failed_decompiles:
        safe_rmtree(out, [trees])
        out.mkdir(parents=True)
        run = subprocess.run([str(java), "-jar", str(decompiler), "-log=WARN", "--kt-enable=false", str(source), str(out)],
                             capture_output=True, text=True, check=False)
        record.write_text(
            f"Decompiler output ({decompiler.name}), not the author's source.\nInput: working/{jar}\nExit: {run.returncode}\n"
            + (run.stderr or "")[-2000:], encoding="utf-8")
        if run.returncode:
            _failed_decompiles.add(out)
    return out if any(out.rglob("*.java")) else None


def _packet_row(workspace: Path, row: dict, source: Path, outer: str, check: dict) -> dict:
    """What `jar-packets` says about one packet whose source was found and compiled as it is."""
    main_class: dict = next((c for c in check["classes"] if c["class"] == outer + ".class"), {})
    target = workspace / "scratch" / "jar-packets" / row["packet"] / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(source, target)
    elif target.read_bytes() != source.read_bytes():
        # An edit in progress, or a copy of an earlier source (106.3 G2): never overwritten, and never what the check compiled.
        row = {**row, "edit_differs": f"{target.name} there already differs from {source.relative_to(workspace)}: edited, or from an older source"}
    relinked = _only_return_type_relinks(main_class.get("calls_changed") or {}) if main_class.get("calls_changed") else []
    faithful = check["status"] == "PASS"
    if relinked and faithful:
        # The shipped class calls a method whose return type RC8 changed (Too Much Information:
        # TooltipMakerAPI.beginTable(...)V is ...UIPanelAPI in RC8), a NoSuchMethodError as shipped;
        # the recompile links the RC8 descriptor. Same code otherwise, so still faithful.
        row = {**row, "relinked": relinked}
    differs = {k: main_class.get(k) for k in ("members", "calls_changed") if main_class.get(k)} | ({"why": check["refusals"][:3]} if check.get("refusals") else {})
    return {**row, "source": str(source.relative_to(workspace)), "edit": str(target),
            "state": "FAITHFUL" if faithful else "SOURCE_DIFFERS" if check["compile"]["success"] else "COMPILE_FAILED",
            "differences": differs or None, "errors": check["compile"]["errors"][:5] or None,
            "next": f'edit {target.name}, then bridgeforge patch-jar-class "{workspace}" --jar {row["jar"]} "{target}" --install'
                    if faithful else "compare with the shipped class before editing; the source is not what shipped"}


def prepare_jar_packets(workspace: Path, *, vanilla_core: Path | None = None, provider_roots: list[Path] | None = None,
                        jdk: Path | None = None) -> dict:
    """For each jar-only escalation packet: find the class's source in the working copy, copy it to
    scratch/jar-packets/<packet>/ to edit, and compile the unedited copy with `patch_jar_classes` (no install).
    `faithful` means the source rebuilds the shipped class, the same code in every method (106.3 G1), so an edit there is
    safe to patch in; otherwise the bundled source is older or newer than the jar (VayraGhostShip, 2026-09-30)
    and the class must be edited from a decompile. Replaces the per-packet lookup done by hand for nine mods."""
    from bridgeforge.escalation.escalation import jar_only, list_packets

    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    sources_by_name: dict[str, list[Path]] = {}
    for path in sorted(working.rglob("*.java")):
        sources_by_name.setdefault(path.name, []).append(path)
    rows = []
    for packet in (p for p in list_packets(workspace) if p["kind"] == "agent" and jar_only(p)):
        for entry in packet["allowed_files"]:
            jar, _, class_path = entry.partition("!")
            outer = class_path.split("$", 1)[0].removesuffix(".class")
            wanted = outer + ".java"
            candidates = [p for p in sources_by_name.get(Path(wanted).name, []) if p.as_posix().endswith("/" + wanted)]
            row: dict = {"packet": packet["id"], "finding": packet["finding"], "jar": jar, "class": outer.replace("/", "."), "decompiled": False}
            if not candidates:
                decompiler, jdk_info = find_decompiler(workspace), find_jdk(jdk)
                tree = _decompiled_tree(workspace, jar, jdk_info.javac.with_name("java.exe" if jdk_info.javac.suffix else "java"), decompiler) \
                    if decompiler and jdk_info else None
                if tree is not None and (tree / wanted).is_file():
                    candidates, row["decompiled"] = [tree / wanted], True
            if not candidates:
                rows.append({**row, "source": None, "state": "NO_SOURCE", "next": "no source ships with the mod: decompile the jar (Vineflower/Fernflower; FlowerGod's src-decompiled/PROVENANCE.md has the command) and edit that class"})
                continue
            check = patch_jar_classes(workspace, jar, [candidates[0]], vanilla_core=vanilla_core, provider_roots=provider_roots, jdk=jdk,
                                      same_code=Rewrites(relinked=True))
            rows.append(_packet_row(workspace, row, candidates[0], outer, check))
    return {"schema_version": SCHEMA_VERSION, "mode": "JAR_PACKETS", "workspace": str(workspace), "packets": rows}

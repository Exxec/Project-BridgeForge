"""Carry edited jar sources into the jar the game loads (ROADMAP-3 item 92.25, 2026-11-16).

`escalation run --apply` and the source fixers edit `src/**/*.java`; nothing rebuilt the jar, so Navarchy of Tania's eight
applied agent fixes and Eridani Combine's one were inert in `tania.jar` and its own jar until done by hand. This module:

1. finds the sources to rebuild: `working/<source_root>` files that differ from the author's `original/` copy (plus any
   relink-only classes named by the caller);
2. proves the source tree is authoritative: each ORIGINAL source, compiled against the reference core at the shipped
   class's own Java release, gives bytecode identical to the jar's (`javap -c -p`, constant-pool indexes stripped). A jar
   built from other source is refused; replacing its class would silently revert whatever the jar has that src/ lacks;
3. compiles the edited sources against the target core and patches the jar with `patch_jar_classes` (its member-removal
   and class-header refusals, backup under scratch/jar-patch-<date>/ and atomic write all apply);
4. records each built source's sha256 in `working/reports/src-to-jar.json`, which the `jar-source-not-rebuilt` check reads.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from bridgeforge.bytecode.jar_patch import JarPatchError, _package_path, patch_jar_classes, shipped_release
from bridgeforge.bytecode.java_toolchain import find_jdk, run_javac
from bridgeforge.file_hash import sha256_file as _sha  # 96.5 A10
from bridgeforge.zipsafe import entry_sha256

LEDGER = Path("reports") / "src-to-jar.json"
_CP_INDEX = re.compile(r"#\d+")


class SrcToJarError(ValueError):
    pass



def original_root(workspace: Path) -> Path | None:
    """The author's copy of this mod: in a pack, the folder with the working copy's id, never just the first one (106.3 B3)."""
    from bridgeforge.live.live_trust import comparison_root

    return comparison_root(workspace)


def changed_sources(workspace: Path, source_root: str = "src") -> list[str]:
    """Source files (relative to the source root) the working copy changed or added relative to the author's copy."""
    workspace = Path(workspace)
    working_src, orig = workspace / "working" / source_root, original_root(workspace)
    if not working_src.is_dir():
        return []
    orig_src = orig / source_root if orig else None
    changed = []
    for path in sorted(working_src.rglob("*.java")):
        rel = path.relative_to(working_src).as_posix()
        before = orig_src / rel if orig_src else None
        if before is None or not before.is_file() or before.read_bytes() != path.read_bytes():
            changed.append(rel)
    return changed


def read_ledger(working: Path, part: str = "built") -> dict[str, str]:
    """{source: sha256 of what the jar was built from}, or with `part="classes"` {jar|source: sha256 of its class in that jar then}."""
    path = Path(working) / LEDGER
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    table = data.get(part) if isinstance(data, dict) else None
    return {k: v for k, v in table.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(table, dict) else {}


def class_sha(jar: Path, entry: str) -> str | None:
    """The sha256 of one class of a jar (`entry` without .class), or None when the jar lacks it."""
    with zipfile.ZipFile(jar) as archive:
        try:
            return entry_sha256(archive, f"{entry}.class")
        except KeyError:  # not in this jar
            return None


def record_built(working: Path, jar: Path, sources: list[Path]) -> None:
    """Note that the jar now holds these sources of the working copy as they are, and the class each main type became."""
    from bridgeforge.jar_backed import class_entry
    from bridgeforge.safeio import atomic_write_json

    named = {source.relative_to(working).as_posix(): source for source in sources}
    built = read_ledger(working) | {rel: _sha(source) for rel, source in named.items()}
    shas = {rel: class_sha(jar, class_entry(source)) for rel, source in named.items()}
    in_jar = jar.relative_to(working).as_posix()
    classes = read_ledger(working, "classes") | {f"{in_jar}|{rel}": sha for rel, sha in shas.items() if sha}
    atomic_write_json(Path(working) / LEDGER, {"schema_version": 1, "built": dict(sorted(built.items())), "classes": dict(sorted(classes.items()))})


_INSTRUCTION = re.compile(r"^\s*(\d+): ([a-z][a-z0-9_]*)(.*)$")
_SWITCH_CASE = re.compile(r"^\s*(-?\d+|default): (\d+)$")
_HANDLER_ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+)$")
_BRANCH_OPS = frozenset({"ifeq", "ifne", "iflt", "ifge", "ifgt", "ifle", "if_icmpeq", "if_icmpne", "if_icmplt", "if_icmpge",
                         "if_icmpgt", "if_icmple", "if_acmpeq", "if_acmpne", "ifnull", "ifnonnull", "goto", "goto_w", "jsr",
                         "jsr_w"})
# Same instruction, wider operand: which one javac picks depends only on where the constant or target landed.
_WIDE_FORMS = {"ldc_w": "ldc", "goto_w": "goto", "jsr_w": "jsr"}


_INDY_INDEX = re.compile(r"^(InvokeDynamic )#\d+:")


def _squeeze(code: str) -> str:
    """An instruction without its pool layout. Before the first `//` (the operand): `#N` indexes dropped, whitespace
    collapsed. The `//` comment is the constant or member itself and stays verbatim, `#` included (`"#123456"`, a colour,
    is data); only an `InvokeDynamic #N:` bootstrap index, a table position, is dropped (review of 100.24, 2026-12-19)."""
    head, sep, comment = code.partition("//")
    head = " ".join(_CP_INDEX.sub("", head).split())
    return head + (" // " + _INDY_INDEX.sub(r"\1", comment.removeprefix(" ")) if sep else "")


def _label(offsets: dict[int, int], offset: str, end: int) -> str:
    """An offset as its instruction's ordinal. The code's end offset (an exception range's exclusive end) is `Lend`; an
    offset that starts no instruction stays raw (`?N`), so it can never match a real target."""
    value = int(offset)
    if value in offsets:
        return f"L{offsets[value]}"
    return "Lend" if value > end else f"?{value}"


def _layout_free_method(lines: list[str]) -> list[str]:
    offsets = {int(m.group(1)): i for i, m in enumerate(filter(None, map(_INSTRUCTION.match, lines)))}
    end = max(offsets, default=-1)
    out, in_handlers = [], False
    for line in lines:
        instruction = _INSTRUCTION.match(line)
        case = _SWITCH_CASE.match(line)
        handler = _HANDLER_ROW.match(line) if in_handlers else None
        if instruction:
            op = _WIDE_FORMS.get(instruction.group(2), instruction.group(2))
            rest = instruction.group(3)
            if op in _BRANCH_OPS:
                rest = _label(offsets, rest.strip(), end)
            out.append(_squeeze(f"{offsets[int(instruction.group(1))]}: {op} {rest}"))
        elif case:
            out.append(f"{case.group(1)}: {_label(offsets, case.group(2), end)}")
        elif handler:
            start, stop, target, kind = handler.groups()
            out.append(" ".join([_label(offsets, start, end), _label(offsets, stop, end), _label(offsets, target, end),
                                 " ".join(kind.split())]))
        else:
            in_handlers = in_handlers or line.strip() == "Exception table:"
            out.append(line.strip())  # a declaration may hold a `-constants` string: inner spaces are data
    return out


def layout_free_javap(text: str) -> str:
    """`javap -c -p` text with the constant-pool layout taken out, so two compilers' output of the same source compares
    equal (ROADMAP-3 item 100.24, 2026-12-19). Removed: `#N` pool indexes, byte offsets (each becomes its instruction's
    ordinal in the method, and every branch, switch and exception-table target the ordinal it lands on), `ldc_w`/`goto_w`
    /`jsr_w` versus their short forms, javap's column padding before an instruction's `//` and the `Compiled from` line.
    Kept: every opcode, operand, constant (verbatim, `#` and inner spaces included), member reference, declaration and the
    control flow between instructions. Not seen by javap -c at all: a lambda's or method reference's target (BootstrapMethods),
    annotations and generic signatures.

    Why: a Java 7 javac and JDK 25's javac (release 8) number the pool differently; constants past index 255 then load with
    `ldc_w`, every later offset moves and javap's padding changes. The RC10 queue revive's proofs refused four mods whose
    16 classes were otherwise identical."""
    methods: list[list[str]] = [[]]
    for line in text.splitlines():
        if line.startswith("Compiled from"):
            continue
        if line.strip() == "Code:":
            methods.append([])
        methods[-1].append(line)
    head, *bodies = methods
    return "\n".join([*(line.strip() for line in head), *(x for body in bodies for x in _layout_free_method(body))])


def _javap_text(javap: Path, class_file: Path) -> str:
    """The class's code as `layout_free_javap` text. javap prints in UTF-8 (`stdout.encoding`): in the platform encoding
    (cp1252 on Windows) CJK turned into `?` and 'é'/'ê' into one replacement character, so two different strings compared
    equal; Bultach Coalition's 'è' had crashed a text-mode read (2026-11-16). `-constants` prints `static final` values.
    JDK 17's javap knows only `file.encoding`. A javap that fails or prints nothing raises: two empty outputs would compare equal and pass any proof."""
    run = subprocess.run([str(javap), "-J-Dstdout.encoding=UTF-8", "-J-Dfile.encoding=UTF-8", "-c", "-p", "-constants", str(class_file)],
                         capture_output=True, check=False)
    if run.returncode != 0 or not run.stdout.strip():
        detail = run.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise SrcToJarError(f"javap could not read {Path(class_file).name} (exit {run.returncode}): {detail}")
    return layout_free_javap(run.stdout.decode("utf-8", errors="replace"))


def _class_entries(jar: Path, class_stem: str) -> dict[str, bytes]:
    """The jar's class `pkg/Name.class` and its inner classes `pkg/Name$*.class`.

    Only entries with a plain binary class name (`zipsafe.javap_class_name`) count. `prove_authoritative` writes each one
    under its scratch folder by that name, and an entry stored as `pkg/Name$\\..\\..\\x.class` is a plain file name to javac
    but, read by Python's zipfile on Windows, a path out of the folder (ROADMAP-3 93.48)."""
    from bridgeforge.zipsafe import MAX_CLASS_BYTES, javap_class_name, read_limited

    with zipfile.ZipFile(jar) as archive:
        return {n: read_limited(archive, n, MAX_CLASS_BYTES) for n in archive.namelist()
                if (n == f"{class_stem}.class" or (n.startswith(f"{class_stem}$") and n.endswith(".class")))
                and javap_class_name(n) is not None}


def _classes_of_source(jar: Path, package: str, file_name: str, made: set[str]) -> dict[str, bytes]:
    """The jar's classes named in `made`, and those of the package that name `file_name` as their source file: a class may be compiled
    from a file of another name. A class that cannot be read stops the proof: it may be one of them."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.zipsafe import javap_class_name

    text = file_name.encode("utf-8")
    source_constant = b"\x01" + len(text).to_bytes(2, "big") + text  # the class file's own spelling of its SourceFile attribute
    unread: list[str] = []
    found = {name: data for _jar, name, data in iter_class_files_in_jars([jar], unread, skipped_entries=unread)
             if javap_class_name(name) is not None and (name in made or (name.rpartition("/")[0] == package and source_constant in data))}
    if unread:
        raise SrcToJarError(f"Cannot read every class of the jar, so nothing is proved: {'; '.join(unread[:3])}")
    return found


def prove_authoritative(workspace: Path, jar_rel: str, rels: list[str], *, reference_core: Path, source_root: str = "src",
                        extra_classpath: list[Path] | None = None, reference_jar: Path | None = None,
                        jdk: Path | None = None) -> list[str]:
    """Problems (empty = authoritative): each original source must reproduce the shipped jar's class(es) exactly when
    compiled against the reference core at the shipped release. `reference_jar`: the pre-patch jar, when the working jar
    already holds an earlier patch of the same class. A source original/ does not hold is a problem of its own: the caller
    names only sources whose class the jar has, and nothing shows that class came from it (a decompiled one, 106.3 B1)."""
    workspace = Path(workspace).resolve()
    jar = Path(reference_jar) if reference_jar else workspace / "working" / jar_rel
    orig = original_root(workspace)
    sources = {rel: orig / source_root / rel for rel in rels} if orig else {}
    unproven = [rel for rel in rels if rel not in sources or not sources[rel].is_file()]
    if unproven:
        return [f"{source_root}/{rel}: original/ holds no such source of the author's, so nothing shows the jar's class came from it; "
                "compare the two and use patch-jar-class for this class" for rel in unproven]
    if not rels:
        return []
    return _reproduction_problems(jar, list(sources.values()), Path(reference_core), extra_classpath, _jdk(jdk))


def _jdk(jdk: Path | None):
    found = find_jdk(jdk)
    if found is None:
        raise SrcToJarError("No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).")
    return found


def _reproduction_problems(jar: Path, sources: list[Path], core: Path, extra_classpath: list[Path] | None, jdk_info, *,
                           what: str = "original", core_name: str = "reference", complete: bool = False) -> list[str]:
    """Why these sources, compiled against `core`, do not give the jar's own classes (empty: they do). `complete` (one source): every
    class the source makes is compared, a second top-level class too, and one the jar lacks counts."""
    classpath = os.pathsep.join([*(str(j) for j in sorted(core.glob("*.jar"))), *(str(j) for j in extra_classpath or []), str(jar)])
    problems = []
    with tempfile.TemporaryDirectory(prefix="bf-src2jar-") as tmp:
        out = Path(tmp) / "ref"
        run = run_javac(jdk_info.javac, classpath, sources, out, release=shipped_release(jar, sources))
        if not run.success:
            return [f"{what} source does not compile against the {core_name} core: {e.get('file', '')}:{e.get('line', '')} "
                    f"{e.get('message', '')}" for e in run.errors[:5]] or [
                        # An empty list would mean "proved": a jar built from other source was patched this way (2026-12-23).
                        f"{what} source does not compile against the {core_name} core: {run.why}"]
        for source in sources:
            package = _package_path(source)
            stem = f"{package}/{source.stem}" if package else source.stem
            made = {p.relative_to(out).as_posix() for p in out.rglob("*.class")} if complete else set()
            shipped = _class_entries(jar, stem) | (_classes_of_source(jar, package, source.name, made) if complete else {})
            if f"{stem}.class" not in shipped:
                problems.append(f"{stem}.class: not in {jar.name}")
                continue
            for name, data in shipped.items():
                built = out / name
                if not built.is_file():
                    problems.append(f"{name}: in the jar but not produced by the {what} source")
                    continue
                shipped_file = Path(tmp) / "shipped" / name
                if not shipped_file.resolve().is_relative_to(Path(tmp).resolve()):  # 93.48; _class_entries already refuses
                    problems.append(f"{name}: the entry name points outside the proof's folder; not written")
                    continue
                shipped_file.parent.mkdir(parents=True, exist_ok=True)
                shipped_file.write_bytes(data)
                if _javap_text(jdk_info.javap, built) != _javap_text(jdk_info.javap, shipped_file):
                    problems.append(f"{name}: the {what} source does not reproduce the jar class")
            problems += [f"{name}: made by the {what} source but not in the jar" for name in sorted(made - set(shipped))]
    return problems


def _declares_nothing(source: Path) -> bool:
    """Whether the file is comments only, so that no class can come of it."""
    from bridgeforge.scan.scan_javatext import _blank_java_comments

    return not _blank_java_comments(source.read_text(encoding="utf-8", errors="replace")).strip()


def confirm_built(workspace: Path, jar_rel: str, *, vanilla_core: Path, source_root: str = "src",
                  extra_classpath: list[Path] | None = None, jdk: Path | None = None, apply: bool = False) -> dict:
    """Record the edited sources the jar already holds (ROADMAP-3 104.33). Jars patched before the ledger existed (2026-10)
    were called not rebuilt for good. A source counts only when it compiles, by itself, to exactly the classes in the working
    jar; the jar is never written. Any other source stays reported, with the difference."""
    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    jar = working / jar_rel
    if not jar.is_file():
        raise SrcToJarError(f"{jar} is not a file.")
    jdk_info = _jdk(jdk)
    confirmed, different = [], {}
    for rel in unbuilt_sources(working):
        if not rel.startswith(f"{source_root}/"):
            different[rel] = [f"not under {source_root}/"]
            continue
        if _declares_nothing(working / rel):  # Neutrino Nostalgia Edition's VanillaWeaponAI: every line a comment
            stem = PurePosixPath(rel).relative_to(source_root).with_suffix("")
            package = "" if stem.parent == PurePosixPath(".") else stem.parent.as_posix()
            left = sorted({*_class_entries(jar, stem.as_posix()), *_classes_of_source(jar, package, f"{stem.name}.java", set())})
            if left:
                different[rel] = [f"{name}: in the jar, but the current source is comments only" for name in left]
            else:
                confirmed.append(rel)
            continue
        problems = _reproduction_problems(jar, [working / rel], Path(vanilla_core), extra_classpath, jdk_info, what="current", core_name="target",
                                          complete=True)
        if problems:
            different[rel] = problems
        else:
            confirmed.append(rel)
    if apply and confirmed:
        record_built(working, working / jar_rel, [working / rel for rel in confirmed])
    return {"schema_version": 1, "mode": "SRC_TO_JAR_CONFIRM", "workspace": str(workspace), "jar": jar_rel, "apply": apply,
            "confirmed": confirmed, "different": different, "status": "DIFFERENT" if different else "CONFIRMED" if confirmed else "NOTHING_TO_CONFIRM"}


def moved_state_fields(workspace: Path) -> list[str]:
    """Field names the workspace's `hullmod-instance-state` packets list (`field:NAME`): the fix moves exactly these to
    per-ship custom data, so their removal from the rebuilt class is intended (Bultach Coalition, 13 hull mods, 2026-11-16).
    Any other removed member still has to be named by a person (`--allow-removed`)."""
    from bridgeforge.jar_backed import movable_fields

    names: set[str] = set()
    for packet in sorted((Path(workspace) / "reports" / "escalations").glob("*.json")):  # a merged packet has its first finding's name
        try:
            data = json.loads(packet.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("findings"), list):
            names |= set(movable_fields(data))
    return sorted(names)


def src_to_jar(workspace: Path, jar_rel: str, *, vanilla_core: Path, reference_core: Path | None, source_root: str = "src",
               extra_classpath: list[Path] | None = None, relink: list[str] | None = None, reference_jar: Path | None = None,
               apply: bool = False, jdk: Path | None = None, allow_removed: list[str] | None = None, only: list[str] | None = None,
               movable: list[str] | None = None) -> dict:
    """`only`: build these changed sources and no others. `movable`: the fields a class may lose, instead of every packet's."""
    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    if not (working / jar_rel).is_file():
        raise SrcToJarError(f"{working / jar_rel} is not a file.")
    if reference_jar is None:
        # Prove against the author's untouched jar: the working jar may already hold an earlier patch or translated strings,
        # which no original source reproduces (Tania needed --reference-jar by hand; Eridani's jar was translated;
        # ROADMAP-3 item 92.33, 2026-11-16).
        orig = original_root(workspace)
        if orig is not None and (orig / jar_rel).is_file():
            reference_jar = orig / jar_rel
    rels = sorted(set(changed_sources(workspace, source_root)) | {r if r.endswith(".java") else f"{r}.java" for r in relink or []})
    if only is not None:
        rels = [rel for rel in rels if rel in only]
    # Only sources whose class this jar ships: a mod with two jars is rebuilt one jar at a time.
    with zipfile.ZipFile(Path(reference_jar) if reference_jar else working / jar_rel) as archive:
        shipped = set(archive.namelist())

    def in_jar(rel: str) -> bool:
        source = working / source_root / rel
        package = _package_path(source) if source.is_file() else ""
        return (f"{package}/{source.stem}.class" if package else f"{source.stem}.class") in shipped

    skipped = [rel for rel in rels if not in_jar(rel)]
    rels = [rel for rel in rels if rel not in skipped]
    result = {"schema_version": 1, "mode": "SRC_TO_JAR", "workspace": str(workspace), "jar": jar_rel, "sources": rels,
              "skipped": skipped, "apply": apply}
    if not rels:
        return {**result, "status": "NOTHING_TO_BUILD"}
    if reference_core is None:
        return {**result, "status": "REFUSED", "refusals": [
            "needs the core the jar was built against (--reference-core) to prove src/ reproduces the shipped classes"]}
    problems = prove_authoritative(workspace, jar_rel, rels, reference_core=reference_core, source_root=source_root,
                                   extra_classpath=extra_classpath, reference_jar=reference_jar, jdk=jdk)
    if problems:
        return {**result, "status": "REFUSED", "refusals": problems}
    try:
        patch = patch_jar_classes(workspace, jar_rel, [working / source_root / rel for rel in rels], vanilla_core=vanilla_core,
                                  install=apply, jdk=jdk, extra_classpath=extra_classpath,
                                  allow_removed=sorted(set(allow_removed or []) | set(moved_state_fields(workspace) if movable is None else movable)))
    except JarPatchError as exc:
        return {**result, "status": "REFUSED", "refusals": [str(exc)]}
    result.update({"status": patch["status"], "compile": patch["compile"], "classes": [c["class"] for c in patch["classes"]],
                   "refusals": patch.get("refusals") or [], "installed": patch.get("installed", False),
                   "backup_jar": patch.get("backup_jar")})
    return result


def unbuilt_sources(working: Path) -> list[str]:
    """Sources BridgeForge edited (a `.pre-bf-*.bak` beside them) in a jar mod, whose current bytes were never built into
    the jar (no matching sha256 in the ledger). Read by the `jar-source-not-rebuilt` check."""
    working = Path(working)
    info_path = working / "mod_info.json"
    try:
        from bridgeforge.scan.scanner import _load_lenient_json_file
        info = _load_lenient_json_file(info_path) if info_path.is_file() else None
    except Exception:  # noqa: BLE001 - a malformed mod_info is reported by its own check
        info = None
    if not isinstance(info, dict) or not [j for j in info.get("jars") or [] if isinstance(j, str) and (working / j).is_file()]:
        return []
    ledger = read_ledger(working)
    found = []
    backups: dict[Path, list[Path]] = {}
    for backup in sorted(working.rglob("*.java.pre-bf-*.bak")):
        backups.setdefault(backup.with_name(backup.name.split(".pre-bf-", 1)[0]), []).append(backup)
    for source, before in backups.items():
        if not source.is_file() or source.is_relative_to(working / "data"):
            continue  # loose scripts under data/ are compiled by the game itself
        rel = source.relative_to(working).as_posix()
        # An edit that was taken back leaves a backup and nothing to build (ICE's SUN_ICE_MissionSalvageAICoreIntel, 104.33). With
        # several backups the last may equal the source after an earlier edit, so every one of them has to. A source in the ledger was
        # built since, so there the jar holds the edit and taking it back needs a build.
        if ledger.get(rel) != _sha(source) and (rel in ledger or any(b.read_bytes() != source.read_bytes() for b in before)):
            found.append(rel)
    return found

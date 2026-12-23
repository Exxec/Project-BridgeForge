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
   Sources with non-ASCII text are proved as UTF-8 first, then in the platform encodings an author's javac would have used by
   default before Java 18 (`AUTHOR_ENCODINGS`). The one that reproduces the jar also compiles the patch. `javap -c` does not
   print all text (concatenation recipes, annotations), so every non-ASCII constant must match as well. An edit that adds
   non-ASCII text, or takes some out of a comment, is then refused, because nothing here can prove its encoding; and the
   patched classes may hold no non-ASCII text the shipped ones lack (`jar_patch.non_ascii_constants`);
4. records each built source's sha256 in `working/reports/src-to-jar.json`, which the `jar-source-not-rebuilt` check reads.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

from bridgeforge.bytecode.jar_patch import JarPatchError, _package_path, non_ascii_constants, patch_jar_classes, shipped_release
from bridgeforge.bytecode.java_toolchain import find_jdk, run_javac
from bridgeforge.file_hash import sha256_file as _sha  # 96.5 A10

LEDGER = Path("reports") / "src-to-jar.json"
UTF8 = "UTF-8"
# javac's names for the Windows and Mac defaults: Western, Cyrillic, Chinese, Japanese, Korean, Mac Western.
PYTHON_CODEC = {"windows-1252": "cp1252", "windows-1251": "cp1251", "GBK": "gbk", "windows-31j": "cp932", "x-windows-949": "cp949",
                "x-MacRoman": "mac_roman"}
AUTHOR_ENCODINGS = tuple(PYTHON_CODEC)
_CP_INDEX = re.compile(r"#\d+")


class SrcToJarError(ValueError):
    pass



def original_root(workspace: Path) -> Path | None:
    """The author's mod folder under original/ (intake: original/extracted/<Mod>/; older layout: original/<Mod>/)."""
    for pattern in ("extracted/*/mod_info.json", "*/mod_info.json", "*/*/mod_info.json"):
        found = sorted((Path(workspace) / "original").glob(pattern))
        if found:
            return found[0].parent
    return None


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


def read_ledger(working: Path) -> dict[str, str]:
    path = Path(working) / LEDGER
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in (data.get("built") or {}).items() if isinstance(k, str) and isinstance(v, str)}


def _write_ledger(working: Path, built: dict[str, str]) -> None:
    from bridgeforge.safeio import atomic_write_json

    ledger = read_ledger(working) | built
    atomic_write_json(Path(working) / LEDGER, {"schema_version": 1, "built": dict(sorted(ledger.items()))})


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
    JDK 17's javap knows only `file.encoding` (review of 92.25). A javap that fails or prints nothing raises: two empty outputs would compare equal and pass any proof."""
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


def prove_authoritative(workspace: Path, jar_rel: str, rels: list[str], *, reference_core: Path, source_root: str = "src",
                        extra_classpath: list[Path] | None = None, reference_jar: Path | None = None,
                        jdk: Path | None = None, encoding: str = UTF8, all_text: bool = False) -> list[str]:
    """Problems (empty = authoritative): each original source must reproduce the shipped jar's class(es) exactly when
    compiled against the reference core at the shipped release. `reference_jar`: the pre-patch jar, when the working jar
    already holds an earlier patch of the same class. `all_text`: the classes' non-ASCII constants must match too, which
    tells encodings apart where `javap -c` prints nothing."""
    workspace = Path(workspace).resolve()
    jar = Path(reference_jar) if reference_jar else workspace / "working" / jar_rel
    orig = original_root(workspace)
    jdk_info = find_jdk(jdk)
    if jdk_info is None:
        raise SrcToJarError("No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).")
    sources = [orig / source_root / rel for rel in rels if orig and (orig / source_root / rel).is_file()]
    if not sources:
        return []  # only new sources: nothing shipped to reproduce
    classpath = os.pathsep.join([*(str(j) for j in sorted(Path(reference_core).glob("*.jar"))), *(str(j) for j in extra_classpath or []), str(jar)])
    problems = []
    with tempfile.TemporaryDirectory(prefix="bf-src2jar-") as tmp:
        out = Path(tmp) / "ref"
        run = run_javac(jdk_info.javac, classpath, sources, out, release=shipped_release(jar, sources), encoding=encoding)
        if not run.success:
            return [f"original source does not compile against the reference core: {e.get('file', '')}:{e.get('line', '')} "
                    f"{e.get('message', '')}" for e in run.errors[:5]]
        for source in sources:
            package = _package_path(source)
            stem = f"{package}/{source.stem}" if package else source.stem
            shipped = _class_entries(jar, stem)
            if f"{stem}.class" not in shipped:
                problems.append(f"{stem}.class: not in {jar.name}")
                continue
            before = len(problems)
            for name, data in shipped.items():
                built = out / name
                if not built.is_file():
                    problems.append(f"{name}: in the jar but not produced by the original source")
                    continue
                shipped_file = Path(tmp) / "shipped" / name
                if not shipped_file.resolve().is_relative_to(Path(tmp).resolve()):  # 93.48; _class_entries already refuses
                    problems.append(f"{name}: the entry name points outside the proof's folder; not written")
                    continue
                shipped_file.parent.mkdir(parents=True, exist_ok=True)
                shipped_file.write_bytes(data)
                if _javap_text(jdk_info.javap, built) != _javap_text(jdk_info.javap, shipped_file):
                    problems.append(f"{name}: the original source does not reproduce the jar class")
            if all_text and len(problems) == before and non_ascii_constants(
                    (out / name).read_bytes() for name in shipped) != non_ascii_constants(shipped.values()):
                problems.append(f"{stem}.class: read as {encoding}, the original source gives other non-ASCII text than the jar")
    return problems


def _original_sources(workspace: Path, rels: list[str], source_root: str) -> dict[str, bytes]:
    orig = original_root(workspace)
    return {rel: path.read_bytes() for rel in rels if orig and (path := orig / source_root / rel).is_file()}


def _proven_encoding(originals: dict[str, bytes], prove) -> tuple[str, list[str]]:
    """(the encoding whose compile reproduces the jar, the problems left). `prove(encoding, all_text)` gives an encoding's
    problems. All-ASCII sources read the same in every encoding tried, so only non-ASCII ones are tried beyond UTF-8. When UTF-8
    reproduces the code but not all text, an encoding that reproduces both wins; with none, UTF-8 stands, as it always did."""
    problems = prove(UTF8, False)
    if all(data.isascii() for data in originals.values()) or (not problems and not prove(UTF8, True)):
        return UTF8, problems
    for encoding in AUTHOR_ENCODINGS:
        if not prove(encoding, True):
            return encoding, []
    return UTF8, [*problems, f"also tried as {', '.join(AUTHOR_ENCODINGS)}: none reproduces the jar"] if problems else []


def _live_non_ascii(data: bytes, encoding: str) -> list[tuple[int, str]]:
    """(line number, line) of the non-ASCII lines, comments blanked: text in a comment is in no class, so the proof never saw it."""
    from bridgeforge.scan.scan_javatext import _blank_java_comments

    text = _blank_java_comments(data.decode(PYTHON_CODEC[encoding], errors="replace"))
    return [(number, line.strip()) for number, line in enumerate(text.split("\n"), 1) if not line.isascii()]


def _new_non_ascii(originals: dict[str, bytes], sources: dict[str, bytes], encoding: str) -> list[str]:
    """Refusals for edited sources with a non-ASCII line of code the author's file does not have."""
    refusals = []
    for rel, data in sources.items():
        known = {line for _, line in _live_non_ascii(originals.get(rel, b""), encoding)}
        added = [number for number, line in _live_non_ascii(data, encoding) if line not in known]
        if added:
            refusals.append(f"{rel}:{added[0]}: new or changed non-ASCII text, and the jar was built from {encoding} source: its "
                            "encoding cannot be proved, so patch this class by hand")
    return refusals


def moved_state_fields(workspace: Path) -> list[str]:
    """Field names the workspace's `hullmod-instance-state` packets list (`field:NAME`): the fix moves exactly these to
    per-ship custom data, so their removal from the rebuilt class is intended (Bultach Coalition, 13 hull mods, 2026-11-16).
    Any other removed member still has to be named by a person (`--allow-removed`)."""
    names: set[str] = set()
    for packet in sorted((Path(workspace) / "reports" / "escalations").glob("hullmod-instance-state--*.json")):
        try:
            data = json.loads(packet.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for finding in data.get("findings") or []:
            names |= {e.split(":", 1)[1] for e in finding.get("evidence") or [] if isinstance(e, str) and e.startswith("field:")}
    return sorted(names)


def src_to_jar(workspace: Path, jar_rel: str, *, vanilla_core: Path, reference_core: Path | None, source_root: str = "src",
               extra_classpath: list[Path] | None = None, relink: list[str] | None = None, reference_jar: Path | None = None,
               apply: bool = False, jdk: Path | None = None, allow_removed: list[str] | None = None) -> dict:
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

    def prove(name: str, all_text: bool) -> list[str]:
        return prove_authoritative(workspace, jar_rel, rels, reference_core=reference_core, source_root=source_root,
                                   extra_classpath=extra_classpath, reference_jar=reference_jar, jdk=jdk, encoding=name, all_text=all_text)

    originals = _original_sources(workspace, rels, source_root)
    encoding, problems = _proven_encoding(originals, prove)
    if not problems and encoding != UTF8:
        problems = _new_non_ascii(originals, {rel: (working / source_root / rel).read_bytes() for rel in rels}, encoding)
    result["source_encoding"] = encoding
    if problems:
        return {**result, "status": "REFUSED", "refusals": problems}
    try:
        patch = patch_jar_classes(workspace, jar_rel, [working / source_root / rel for rel in rels], vanilla_core=vanilla_core,
                                  install=apply, jdk=jdk, extra_classpath=extra_classpath, encoding=encoding,
                                  allow_removed=sorted(set(allow_removed or []) | set(moved_state_fields(workspace))))
    except JarPatchError as exc:
        return {**result, "status": "REFUSED", "refusals": [str(exc)]}
    result.update({"status": patch["status"], "compile": patch["compile"], "classes": [c["class"] for c in patch["classes"]],
                   "refusals": patch.get("refusals") or [], "installed": patch.get("installed", False),
                   "backup_jar": patch.get("backup_jar")})
    if patch.get("installed"):
        _write_ledger(working, {f"{source_root}/{rel}": _sha(working / source_root / rel) for rel in rels})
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
    for backup in sorted(working.rglob("*.java.pre-bf-*.bak")):
        source = backup.with_name(backup.name.split(".pre-bf-", 1)[0])
        if not source.is_file() or source.is_relative_to(working / "data"):
            continue  # loose scripts under data/ are compiled by the game itself
        rel = source.relative_to(working).as_posix()
        if ledger.get(rel) != _sha(source) and rel not in found:
            found.append(rel)
    return found

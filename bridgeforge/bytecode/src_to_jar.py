"""Carry edited jar sources into the jar the game loads (ROADMAP-3 item 92.25, 2026-11-16).

`escalation run --apply` and the source fixers edit `src/**/*.java`; nothing rebuilt the jar, so Navarchy of Tania's eight
applied agent fixes and Eridani Combine's one were inert in `tania.jar` and its own jar until done by hand. This module:

1. finds the sources to rebuild: `working/<source_root>` files that differ from the author's `original/` copy (plus any
   relink-only classes named by the caller);
2. proves the source tree is authoritative: each ORIGINAL source, compiled against the reference core at the shipped
   class's own Java release, gives the jar's own code in every class it makes (`class_code.differences`). A jar
   built from other source is refused; replacing its class would silently revert whatever the jar has that src/ lacks.
   So is a class changed in the working jar alone since (a translation), unless the caller names it (106.3 G3);
3. compiles the edited sources against the target core and patches the jar with `patch_jar_classes` (its member-removal
   and class-header refusals, backup under scratch/jar-patch-<date>/ and atomic write all apply);
4. records each built source's sha256 in `working/reports/src-to-jar.json`, which the `jar-source-not-rebuilt` check reads.
"""
from __future__ import annotations

import json
import os
import tempfile
import zipfile
import zlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from bridgeforge.bytecode.class_code import ClassCodeError, Rewrites, differences, member_differences
from bridgeforge.bytecode.jar_patch import JarPatchError, _package_path, patch_jar_classes, shipped_debug, shipped_release
from bridgeforge.bytecode.java_toolchain import comparison_jdks, find_jdk, run_javac
from bridgeforge.file_hash import sha256_file as _sha  # 96.5 A10
from bridgeforge.mod_files import jar_files
from bridgeforge.zipsafe import entry_sha256

LEDGER = Path("reports") / "src-to-jar.json"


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


def record_built(working: Path, jar: Path, sources: list[Path], entries: Iterable[str] = ()) -> None:
    """Note that the jar now holds these sources of the working copy as they are, the class each main type became, and with `entries` every
    class file that went in, so that a later change of a nested one is seen as well (106.3 G3)."""
    from bridgeforge.jar_backed import class_entry
    from bridgeforge.safeio import atomic_write_json

    named = {source.relative_to(working).as_posix(): source for source in sources}
    built = read_ledger(working) | {rel: _sha(source) for rel, source in named.items()}
    shas = {rel: class_sha(jar, class_entry(source)) for rel, source in named.items()}
    in_jar = jar.relative_to(working).as_posix()
    classes = read_ledger(working, "classes") | {f"{in_jar}|{rel}": sha for rel, sha in shas.items() if sha}
    files = read_ledger(working, "class_files") | {f"{in_jar}|{entry}": sha for entry in entries if (sha := class_sha(jar, entry.removesuffix(".class")))}
    atomic_write_json(Path(working) / LEDGER, {"schema_version": 1, "built": dict(sorted(built.items())), "classes": dict(sorted(classes.items())),
                                               "class_files": dict(sorted(files.items()))})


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


def _jar_classes(jar: Path) -> dict[str, bytes]:
    """Every class of the jar with a plain name. One that cannot be read stops the proof: it may be one of the source's."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.zipsafe import javap_class_name

    unread: list[str] = []
    found = {name: data for _jar, name, data in iter_class_files_in_jars([jar], unread, skipped_entries=unread) if javap_class_name(name) is not None}
    if unread:
        raise SrcToJarError(f"Cannot read every class of the jar, so nothing is proved: {'; '.join(unread[:3])}")
    return found


def _of_source(classes: dict[str, bytes], package: str, file_name: str) -> dict[str, bytes]:
    """Those of the package that name `file_name` as their source file: a class may be compiled from a file of another name."""
    text = file_name.encode("utf-8")
    source_constant = b"\x01" + len(text).to_bytes(2, "big") + text  # the class file's own spelling of its SourceFile attribute
    return {name: data for name, data in classes.items() if name.rpartition("/")[0] == package and source_constant in data}


def _synthetic(data: bytes) -> bool:
    """A class the compiler made for itself (`Outer$1`, to reach a private constructor): one javac writes it, another does not."""
    from bridgeforge.rebuild_jar import _ACC_SYNTHETIC, _parse_class

    parsed = _parse_class(data)
    return parsed is not None and bool(parsed.access_flags & _ACC_SYNTHETIC)


def prove_authoritative(workspace: Path, jar_rel: str, rels: list[str], *, reference_core: Path, source_root: str = "src",
                        extra_classpath: list[Path] | None = None, reference_jar: Path | None = None,
                        jdk: Path | None = None, vanilla_core: Path | None = None) -> list[str]:
    """Problems (empty = authoritative): each original source must reproduce the shipped jar's class(es) exactly when
    compiled against the reference core at the shipped release. `reference_jar`: the pre-patch jar, when the working jar
    already holds an earlier patch of the same class. A source original/ does not hold is a problem of its own: the caller
    names only sources whose class the jar has, and nothing shows that class came from it (a decompiled one, 106.3 B1).
    `vanilla_core`: the target, beside which the game's own javac stands; no install before 0.98.5a has one."""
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
    return _problems_with_any_jdk(jar, list(sources.values()), Path(reference_core), extra_classpath, jdk, beside=vanilla_core)


def _jdk(jdk: Path | None):
    found = find_jdk(jdk)
    if found is None:
        raise SrcToJarError("No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).")
    return found


def _problems_with_any_jdk(jar: Path, sources: list[Path], core: Path, extra_classpath: list[Path] | None, jdk: Path | None, beside: Path | None = None,
                           **names: str) -> list[str]:
    """`_reproduction_problems`, once more with the game's own javac where the usual one makes other code of the same source."""
    first: list[str] | None = None
    for jdk_info in comparison_jdks(beside or core, jdk) or [_jdk(jdk)]:
        problems = _reproduction_problems(jar, sources, core, extra_classpath, jdk_info, **names)
        if not problems:
            return []
        first = first or problems
    return first or []


def _reproduction_problems(jar: Path, sources: list[Path], core: Path, extra_classpath: list[Path] | None, jdk_info, *,
                           what: str = "original", core_name: str = "reference") -> list[str]:
    """Why these sources, compiled against `core`, do not give the jar's own classes (empty: they do). Every class a source makes
    is compared, a second top-level class too (106.3 G5: it was replaced without a look), and one the jar lacks counts."""
    classpath = os.pathsep.join([*(str(j) for j in sorted(core.glob("*.jar"))), *(str(j) for j in extra_classpath or []), str(jar)])
    problems = []
    with tempfile.TemporaryDirectory(prefix="bf-src2jar-") as tmp:
        out = Path(tmp) / "ref"
        run = run_javac(jdk_info.javac, classpath, sources, out, release=shipped_release(jar, sources), extra_args=shipped_debug(jar, sources))
        if not run.success:
            return [f"{what} source does not compile against the {core_name} core: {e.get('file', '')}:{e.get('line', '')} "
                    f"{e.get('message', '')}" for e in run.errors[:5]] or [
                        # An empty list would mean "proved": a jar built from other source was patched this way (2026-12-23).
                        f"{what} source does not compile against the {core_name} core: {run.why}"]
        built = {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*.class"))}
    classes = _jar_classes(jar)
    pairs: dict[str, tuple[bytes, bytes]] = {}
    for source in sources:
        package = _package_path(source)
        stem = f"{package}/{source.stem}" if package else source.stem
        made = _of_source(built, package, source.name)
        shipped = _class_entries(jar, stem) | _of_source(classes, package, source.name) | {name: classes[name] for name in made if name in classes}
        if f"{stem}.class" not in shipped:
            problems.append(f"{stem}.class: not in {jar.name}")
            continue
        problems += [f"{name}: in the jar but not produced by the {what} source" for name, data in shipped.items() if name not in built and not _synthetic(data)]
        problems += [f"{name}: made by the {what} source but not in the jar" for name in sorted(made.keys() - shipped.keys()) if not _synthetic(made[name])]
        pairs |= {name: (data, built[name]) for name, data in shipped.items() if name in built}
    try:
        unlike = differences(jdk_info.javap, pairs)
    except ClassCodeError as exc:
        raise SrcToJarError(str(exc)) from exc
    return problems + [f"{name}: the {what} source does not reproduce the jar class ({why})" for name, why in unlike.items()]


def _declares_nothing(source: Path) -> bool:
    """Whether the file is comments only, so that no class can come of it."""
    from bridgeforge.scan.scan_javatext import _blank_java_comments

    return not _blank_java_comments(source.read_text(encoding="utf-8", errors="replace")).strip()


def confirm_built(workspace: Path, jar_rel: str, *, vanilla_core: Path, source_root: str = "src",
                  extra_classpath: list[Path] | None = None, jdk: Path | None = None, apply: bool = False) -> dict:
    """Record the edited sources the jar already holds (ROADMAP-3 104.33). Jars patched before the ledger existed (2026-10)
    were called not rebuilt for good. A source counts only when it compiles, by itself, to exactly the classes in the working
    jar; the jar is never written. Any other source stays reported, with the difference."""
    from bridgeforge.jar_backed import class_entry

    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    jar = working / jar_rel
    if not jar.is_file():
        raise SrcToJarError(f"{jar} is not a file.")
    confirmed, different = [], {}
    for rel in unbuilt_sources(working):
        if source_root != "." and not rel.startswith(f"{source_root}/"):
            different[rel] = [f"not under {source_root}/"]
            continue
        if _declares_nothing(working / rel):  # Neutrino Nostalgia Edition's VanillaWeaponAI: every line a comment
            stem = PurePosixPath(rel).relative_to(source_root).with_suffix("")
            package = "" if stem.parent == PurePosixPath(".") else stem.parent.as_posix()
            left = sorted({*_class_entries(jar, stem.as_posix()), *_of_source(_jar_classes(jar), package, f"{stem.name}.java")})
            if left:
                different[rel] = [f"{name}: in the jar, but the current source is comments only" for name in left]
            else:
                confirmed.append(rel)
            continue
        problems = _problems_with_any_jdk(jar, [working / rel], Path(vanilla_core), extra_classpath, jdk, what="current", core_name="target")
        if problems:
            different[rel] = problems
        else:
            confirmed.append(rel)
    if apply and confirmed:
        nests = {name for rel in confirmed for name in _class_entries(jar, class_entry(working / rel))}
        record_built(working, working / jar_rel, [working / rel for rel in confirmed], nests)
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


def _lost_changes(working: Path, jar_rel: str, reference_jar: Path, new_classes: dict[str, bytes], javap: Path, overwrite: set[str]) -> list[str]:
    """Why these classes may not go into the working jar: it holds a change the build would take back (106.3 G3). The proof compares
    the author's source with the author's jar, so a string translated in the working jar alone was undone and called PASS.

    A method counts when it differs from the author's jar beyond a relinked return type and the new class does not hold it as the working jar does.
    A class this ledger says was built from source since is no such change. An older ledger does not name nested classes, and what it does
    not say is not taken for built: `overwrite` names a class whose change may go."""
    jar = working / jar_rel
    recorded = read_ledger(working, "class_files") | {
        f"{key.partition('|')[0]}|{_entry_of(working, key.partition('|')[2])}": sha for key, sha in read_ledger(working, "classes").items()}
    changed, put_back = {}, []
    for name, data in new_classes.items():
        entry = name.removesuffix(".class")
        now, then = (_read_class(path, name) for path in (jar, reference_jar))
        built = recorded.get(f"{Path(jar_rel).as_posix()}|{name}")
        if now is None or then is None or now == data or entry in overwrite or built == class_sha(jar, entry):
            continue
        if now != then:
            changed[name] = (then, now)
        elif built is not None:
            put_back.append(name)
    only_here = member_differences(javap, changed, Rewrites(relinked=True))
    replaced = member_differences(javap, {name: (changed[name][1], new_classes[name]) for name in only_here}, Rewrites(relinked=True))
    lost = {name: [m for m in members if m in replaced.get(name, {})] for name, members in only_here.items()}
    return [f"{name}: the jar was built from source once and holds the author's class again since. To build it anew: --allow-overwrite {name.removesuffix('.class')}"
            for name in put_back] + [
            f"{name}: {', '.join(members[:3])} was changed in the jar without its source (a translation?), and a rebuild would undo that. Make the same change "
            f"in the source, or name the class to overwrite it: --allow-overwrite {name.removesuffix('.class')}" for name, members in lost.items() if members]


def _with_command(refusals: list[str], workspace: Path, jar_rel: str, vanilla_core: Path, reference_core: Path, source_root: str) -> list[str]:
    """The refusals, and where one names an option the whole command to give it to: `revive` and an agent's fix build through here and take no
    such option themselves."""
    if not any("--allow-" in text for text in refusals):
        return refusals
    return [*refusals, f'The options named here belong to: bridgeforge src-to-jar "{workspace}" --jar "{jar_rel}" --vanilla-core "{vanilla_core}" '
                       f'--reference-core "{reference_core}" --source-root "{source_root}" --apply']


def _entry_of(working: Path, source: str) -> str:
    from bridgeforge.jar_backed import class_entry

    return f"{class_entry(working / source)}.class" if (working / source).is_file() else ""


def _read_class(jar: Path, name: str) -> bytes | None:
    from bridgeforge.zipsafe import read_class

    with zipfile.ZipFile(jar) as archive:
        return read_class(archive, name) if name in archive.namelist() else None


def src_to_jar(workspace: Path, jar_rel: str, *, vanilla_core: Path, reference_core: Path | None, source_root: str = "src",
               extra_classpath: list[Path] | None = None, relink: list[str] | None = None, reference_jar: Path | None = None,
               apply: bool = False, jdk: Path | None = None, allow_removed: list[str] | None = None, only: list[str] | None = None,
               movable: list[str] | None = None, allow_changed: list[str] | None = None, allow_overwrite: list[str] | None = None,
               allow_untranslated: list[str] | None = None) -> dict:
    """`only`: build these changed sources and no others. `movable`: the fields a class may lose, instead of every packet's.
    `allow_changed`, `allow_untranslated`: see `patch_jar_classes`. `allow_overwrite`: classes whose change made in the jar alone may be lost."""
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
    authors_jar = Path(reference_jar) if reference_jar else working / jar_rel
    rels = sorted(set(changed_sources(workspace, source_root)) | {r if r.endswith(".java") else f"{r}.java" for r in relink or []})
    if only is not None:
        rels = [rel for rel in rels if rel in only]
    # Only sources whose class this jar ships: a mod with two jars is rebuilt one jar at a time.
    with zipfile.ZipFile(authors_jar) as archive:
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
                                   extra_classpath=extra_classpath, reference_jar=reference_jar, jdk=jdk, vanilla_core=vanilla_core)
    if problems:
        return {**result, "status": "REFUSED", "refusals": problems}
    try:
        patch = patch_jar_classes(workspace, jar_rel, [working / source_root / rel for rel in rels], vanilla_core=vanilla_core,
                                  install=apply, jdk=jdk, extra_classpath=extra_classpath, allow_changed=allow_changed, allow_untranslated=allow_untranslated,
                                  guard=lambda new: _lost_changes(working, jar_rel, authors_jar, new, _jdk(jdk).javap,
                                                                  {name.replace(".", "/") for name in allow_overwrite or []}),
                                  allow_removed=sorted(set(allow_removed or []) | set(moved_state_fields(workspace) if movable is None else movable)))
    except (JarPatchError, ClassCodeError) as exc:
        return {**result, "status": "REFUSED", "refusals": [str(exc)]}
    result.update({"status": patch["status"], "compile": patch["compile"], "classes": [c["class"] for c in patch["classes"]],
                   "calls_changed": {c["class"]: c["calls_changed"] for c in patch["classes"] if c.get("calls_changed")},
                   "refusals": _with_command(patch.get("refusals") or [], workspace, jar_rel, vanilla_core, reference_core, source_root), "installed": patch.get("installed", False),
                   "backup_jar": patch.get("backup_jar")})
    return result


def shadowed_edits(working: Path, jars: list[Path], ledger: dict[str, str]) -> list[str]:
    """Changed loose scripts under data/ that the game never reads, because a jar of the mod still holds the author's class of that
    name and the jar's class wins (RC8-14). Found 2027-01-02: mission repairs in five archived mods were only in the loose file."""
    from bridgeforge.jar_backed import class_entry

    original = original_root(working.parent) if working.name == "working" else None
    if original is None or not (working / "data").is_dir():
        return []
    changed = {}
    for source in sorted((working / "data").rglob("*.java")):
        rel = source.relative_to(working).as_posix()
        before = original / rel
        if before.is_file() and before.read_bytes().splitlines() != source.read_bytes().splitlines() and ledger.get(rel) != _sha(source):
            changed[f"{class_entry(source)}.class"] = rel
    found = set()
    for jar in jars if changed else []:
        before_jar = original / jar.relative_to(working)
        if before_jar.is_file():
            shipped, now = _entry_shas(before_jar, set(changed)), _entry_shas(jar, set(changed))
            found |= {changed[entry] for entry, sha in now.items() if shipped.get(entry) == sha}
    return sorted(found)


def _entry_shas(jar: Path, wanted: set[str]) -> dict[str, str]:
    try:
        with zipfile.ZipFile(jar) as archive:
            return {name: entry_sha256(archive, name) for name in archive.namelist() if name in wanted}
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
        return {}  # the jar checks report a jar nobody can read


def unbuilt_sources(working: Path) -> list[str]:
    """Sources BridgeForge edited (a `.pre-bf-*.bak` beside them) in a jar mod, whose current bytes were never built into
    the jar (no matching sha256 in the ledger), and `shadowed_edits`. Read by the `jar-source-not-rebuilt` check."""
    working = Path(working)
    info_path = working / "mod_info.json"
    try:
        from bridgeforge.scan.scanner import _load_lenient_json_file
        info = _load_lenient_json_file(info_path) if info_path.is_file() else None
    except Exception:  # noqa: BLE001 - a malformed mod_info is reported by its own check
        info = None
    jars = jar_files(working, info)
    if not jars:
        return []
    ledger = read_ledger(working)
    found = shadowed_edits(working, jars, ledger)
    backups: dict[Path, list[Path]] = {}
    for backup in sorted(working.rglob("*.java.pre-bf-*.bak")):
        backups.setdefault(backup.with_name(backup.name.split(".pre-bf-", 1)[0]), []).append(backup)
    for source, before in backups.items():
        if not source.is_file() or source.is_relative_to(working / "data"):
            continue  # the game compiles it itself, or a jar holds the class: `shadowed_edits`
        rel = source.relative_to(working).as_posix()
        # An edit that was taken back leaves a backup and nothing to build (ICE's SUN_ICE_MissionSalvageAICoreIntel, 104.33). With
        # several backups the last may equal the source after an earlier edit, so every one of them has to. A source in the ledger was
        # built since, so there the jar holds the edit and taking it back needs a build.
        if ledger.get(rel) != _sha(source) and (rel in ledger or any(b.read_bytes() != source.read_bytes() for b in before)):
            found.append(rel)
    return sorted(found)

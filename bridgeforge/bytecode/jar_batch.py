"""Batch jar work that the 2026-09-30 session did with scratch scripts (ROADMAP P15 item 33).

- `relink_workspace` / `relink_queue` (`bridgeforge relink`): recompile each class `jar-linkage-unresolved` names from
  its shipped or decompiled source, unedited, and patch it in only when every changed call is a return-type relink
  and no member changes. 19 queued mods and four archived ones were relinked this way by hand.
- `patch_jar_sources` (`bridgeforge patch-jar-sources`): edits made in a jar's source tree (a fixer or agent, with a
  `*.pre-bf-*` backup beside each file) change nothing until the jar is rebuilt. Prove the pre-edit source rebuilds
  the shipped class, then patch the edited class in, reporting what changed. Five jars were patched this way.
- `repair_decompile`: Vineflower re-declares a variable across one switch scope ("variable disc is already defined",
  RogueSynth); a later bare `Type name;` declaration of the same variable is commented out and the compile retried.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import time
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from bridgeforge.bytecode.class_code import Rewrites
from bridgeforge.bytecode.jar_patch import (NEXT_STEP, NOT_THE_SOURCE, JarPatchError, _decompiled_tree, _only_return_type_relinks, _package_path,
                                            find_decompiler, patch_jar_classes)
from bridgeforge.bytecode.java_toolchain import comparison_jdks, find_jdk
from bridgeforge.file_hash import sha256_file_or_none
from bridgeforge.linkage import reference_text, unresolved_references
from bridgeforge.mod_files import jar_entries, jar_files
from bridgeforge.progress import Checkpoint
from bridgeforge.report_status import is_closed
from bridgeforge.safeio import atomic_write_text, safe_rmtree, verify_written
from bridgeforge.scan.scanner import _load_lenient_json_file

SCHEMA_VERSION = 1
JAR_SOURCE_ROOTS = ("src", "jars/src", "jar/src")


def _info(working: Path) -> dict:
    if not (working / "mod_info.json").is_file():
        return {}
    info = _load_lenient_json_file(working / "mod_info.json")
    return info if isinstance(info, dict) else {}


def rig_providers(rig_mods: Path, exclude_id: str | None) -> list[Path]:
    """Jars the rig's other mods declare (not every jar in their folders: FlowerGod's build/cp held a game jar)."""
    found = []
    for info_path in sorted(Path(rig_mods).glob("*/mod_info.json")) if Path(rig_mods).is_dir() else []:
        info = _load_lenient_json_file(info_path) or {}
        if isinstance(info, dict) and info.get("id") != exclude_id:
            found += jar_files(info_path.parent, info)
    return found


# Renames with the same descriptor, verified against the target jar before use (2026-10-01). A key is "owner.name" (any
# descriptor) or "owner.name(descriptor)" (that one only; ROADMAP-3 100.22).
RENAMED_METHODS = {
    # Kadur Remnant missions; RC8 keeps (FactionAPI, FullName.Gender) -> String and prefers an unused portrait.
    "com/fs/starfarer/api/impl/campaign/events/OfficerManagerEvent.pickPortrait": "pickPortraitPreferNonDuplicate",
    # 0.9.1a's static setExtraSalvage(cargo, memory, expire) is 0.95a's and RC10's addExtraSalvage, same descriptor
    # (jaghaimo/starsector-api 12408ff; RC10 BaseSalvageSpecial.java 58). Not the instance setExtraSalvage(CargoAPI)V, which
    # became addTempExtraSalvage. jar_call_rewrites makes the same rename in bytecode, with no source needed.
    "com/fs/starfarer/api/impl/campaign/rulecmd/salvage/special/BaseSalvageSpecial.setExtraSalvage"
    "(Lcom/fs/starfarer/api/campaign/CargoAPI;Lcom/fs/starfarer/api/campaign/rules/MemoryAPI;F)V": "addExtraSalvage",
}


def renamed_method(owner: str, name: str, descriptor: str) -> str | None:
    """The new name for one call, from a descriptor-keyed entry first, else a name-only one."""
    return RENAMED_METHODS.get(f"{owner}.{name}{descriptor}") or RENAMED_METHODS.get(f"{owner}.{name}")


def _parameter_count(descriptor: str) -> int:
    return len(re.findall(r"\[*(?:L[^;]+;|[ZBCSIJFD])", descriptor[1:descriptor.index(")")]))


def rename_source_calls(text: str, renames: dict[tuple[str, str, str], str]) -> str:
    """`Owner.name(` -> `Owner.new(` in Java source, for each (owner, name, descriptor) rename. A descriptor-keyed entry
    renames only calls with that descriptor's argument count, so a same-name overload keeps its name."""
    from bridgeforge.procgen_args import _arguments

    for (owner, name, descriptor), new_name in renames.items():
        keyed = f"{owner}.{name}{descriptor}" in RENAMED_METHODS
        call = re.compile(rf"\b({re.escape(owner.rsplit('/', 1)[-1])}\s*\.\s*){re.escape(name)}(\s*\()")
        out, last = [], 0
        for match in call.finditer(text):
            args = _arguments(text, match.end() - 1)
            given = 0 if args is None or (len(args) == 1 and not args[0].strip()) else len(args)
            if keyed and (args is None or given != _parameter_count(descriptor)):
                continue
            out.append(text[last:match.start()] + match.group(1) + new_name + match.group(2))
            last = match.end()
        text = "".join(out) + text[last:]
    return text


class SourceTextError(ValueError):
    """A source in no encoding this package reads."""


def source_text(path: Path) -> str:
    """A source as text: UTF-8, else cp1252 (Java's default on the Windows machines most mods were built on). Read with
    replacement characters, `Caf\u00e9` went into the jar as `Caf\ufffd` and was called relinked (106.3 G4)."""
    data = Path(path).read_bytes()
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise SourceTextError(f"{Path(path).name} is neither UTF-8 nor cp1252 text; save it as UTF-8 first")


def _scratch_source(ws: Path, stamp: str, jar_rel: str, outer: str) -> Path:
    """Where a tool's copy of a source goes: a folder for each jar, since two jars may hold one class name with other code."""
    return ws / "scratch" / stamp / jar_rel.removesuffix(".jar").replace("/", "_") / (outer + ".java")


def _write_source(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, text, newline="")


def _jar_named(jars: list[Path], name: str, member: str) -> Path:
    """The listed jar a finding names by file name only. Two of one name that both hold the class cannot be told apart."""
    named = [jar for jar in jars if jar.name == name]
    if len(named) > 1:
        named = [jar for jar in named if member in _entry_names(jar)]
    if len(named) != 1:
        raise JarPatchError(f"{len(named)} of the mod's jars are called {name} and hold {member}: rename one, or patch the class by hand")
    return named[0]


def _entry_names(jar: Path) -> set[str]:
    with zipfile.ZipFile(jar) as archive:
        return set(archive.namelist())


def _checked(ws: Path, jar_rel: str, sources: list[Path], vanilla_core: Path, rewrites: Rewrites,
             **options) -> tuple[dict, list[Path], dict[str, str]]:
    """`_checked_with` the JDK that lets the most sources in; the check names it (`jdk`), for the install."""
    best: tuple[dict, list[Path], dict[str, str]] | None = None
    homes: list[Path | None] = [found.home for found in comparison_jdks(vanilla_core)]
    for home in homes or [None]:
        check, good, differs = _checked_with(ws, jar_rel, sources, vanilla_core, rewrites, jdk=home, **options)
        if best is None or len(good) > len(best[1]):
            best = {**check, "jdk": home}, good, differs
        if not differs:
            break
    assert best is not None
    return best


def _checked_with(ws: Path, jar_rel: str, sources: list[Path], vanilla_core: Path, rewrites: Rewrites,
                  **options) -> tuple[dict, list[Path], dict[str, str]]:
    """(the dry patch, the sources that may go in, {class: why its source is not what the jar was built from}). A source that differs is
    left out and the rest tried again, so that one old file does not hold back the jar's others."""
    check = patch_jar_classes(ws, jar_rel, sources, vanilla_core=vanilla_core, same_code=rewrites, **options)
    differs = check.get("source_differs") or {}
    outers = {name.removesuffix(".class").partition("$")[0] for name in differs}
    rest = [source for source in sources if "/".join(filter(None, (_package_path(source), source.stem))) not in outers]
    if differs and rest and len(rest) == len(sources) - len(outers):
        again = patch_jar_classes(ws, jar_rel, rest, vanilla_core=vanilla_core, same_code=rewrites, **options)
        if again["status"] == "PASS":
            return again, rest, differs
    return check, sources if check["status"] == "PASS" else [], differs


def _why(check: dict, differs: dict[str, str]) -> list:
    return check["compile"]["errors"][:2] or [f"{name}: {NOT_THE_SOURCE}. First difference: {why}. {NEXT_STEP}" for name, why in differs.items()][:4] \
        or (check.get("refusals") or [])[:4]


def repair_decompile(source: Path, errors: list[dict]) -> bool:
    """Comment out later bare re-declarations javac reports as already defined. True if anything changed."""
    names = {m.group(1) for e in errors if e.get("file") and Path(e["file"]).name == source.name
             for m in [re.search(r"variable (\w+) is already defined", e.get("message", ""))] if m}
    if not names:
        return False
    lines = source.read_text(encoding="utf-8").split("\n")
    changed = False
    for name in names:
        seen = False
        for i, line in enumerate(lines):
            if re.fullmatch(rf"\s*[\w.<>\[\]]+\s+{re.escape(name)};\s*", line):
                if seen:
                    lines[i] = re.sub(r"\S.*", f"// BridgeForge: decompiler re-declared {name} in a shared scope", line)
                    changed = True
                seen = True
    if changed:
        source.write_text("\n".join(lines), encoding="utf-8")
    return changed


def _source_for(ws: Path, working: Path, jar_rel: str, outer: str, java: Path | None) -> tuple[Path | None, bool]:
    source = next((p for p in sorted(working.rglob(Path(outer).name + ".java")) if p.as_posix().endswith(f"/{outer}.java")), None)
    if source is not None:
        return source, False
    decompiler = find_decompiler(ws)
    tree = _decompiled_tree(ws, jar_rel, java, decompiler) if decompiler and java else None
    if tree is not None and (tree / (outer + ".java")).is_file():
        return tree / (outer + ".java"), True
    return None, False


def _swap_in_decompiled(ws: Path, jar_rel: str, pairs: list[tuple[Path, bool]], java: Path) -> list[tuple[Path, bool]]:
    """Each shipped source replaced by the jar's own class, decompiled, where the decompiler made one."""
    decompiler = find_decompiler(ws)
    tree = _decompiled_tree(ws, jar_rel, java, decompiler) if decompiler else None
    swapped = []
    for target, decompiled in pairs:
        candidate = tree / _package_path(target) / target.name if tree else None
        if not decompiled and candidate is not None and candidate.is_file():
            shutil.copy2(candidate, target)
            decompiled = True
        swapped.append((target, decompiled))
    return swapped


def _relink_jar(ws: Path, jar_rel: str, pairs: list[tuple[Path, bool]], vanilla_core: Path, renames: dict[tuple[str, str, str], str],
                overloads: list[dict], java: Path | None, providers: list[Path], *, apply: bool) -> list[dict]:
    """The rows of one jar's source route: the sources that may go in, and those that are not what the jar was built from."""
    rewrites = Rewrites(relinked=True, overloads=frozenset(f"{p['owner']}.{p['name']}:{p['descriptor']}" for p in overloads),
                        renamed={f"{owner}.{name}": f"{owner}.{new}" for (owner, name, _), new in renames.items()})
    sources = sorted({source for source, _ in pairs})
    check, good, differs = _checked(ws, jar_rel, sources, vanilla_core, rewrites)
    if (differs or not check["compile"]["success"]) and not good and not all(d for _, d in pairs) and java is not None and find_decompiler(ws):
        # The shipped source does not build (Bounties Expanded's needs Lombok) or is another version: try the jar's own
        # classes, decompiled.
        pairs = _swap_in_decompiled(ws, jar_rel, pairs, java)
        check, good, differs = _checked(ws, jar_rel, sources, vanilla_core, rewrites)
    for _ in range(3):  # decompile repairs, then recompile
        if check["compile"]["success"] or not any(repair_decompile(s, check["compile"]["errors"]) for s, d in pairs if d):
            break
        check, good, differs = _checked(ws, jar_rel, sources, vanilla_core, rewrites)
    base = {"jar": jar_rel, "decompiled": any(d for _, d in pairs)}
    rows = []
    if good:
        named = {call.partition(":")[0] for call in rewrites.overloads} | set(rewrites.renamed) | set(rewrites.renamed.values())
        calls = [{k: v for k, v in (c.get("calls_changed") or {}).items() if k.split(":", 1)[0] not in named} for c in check["classes"]]
        row = {**base, "classes": len(good), "state": "WOULD_RELINK"}
        if apply:
            done = patch_jar_classes(ws, jar_rel, good, vanilla_core=vanilla_core, install=True, same_code=rewrites, jdk=check["jdk"])
            left = unresolved_references([ws / "working" / jar_rel], vanilla_core, providers)
            row.update({"state": "NOT_PATCHED" if not done["installed"] else "PARTIAL" if left else "RELINKED", "backup": done.get("backup_jar"),
                        "relinks": sorted({r for changed in calls if changed for r in _only_return_type_relinks(changed)})})
        rows.append(row)
    refused = [source for source in sources if source not in good]
    if refused:
        rows.append({**base, "classes": len(refused), "state": "NOT_PATCHED", "why": _why(check, differs),
                     "sources": ["/".join(filter(None, (_package_path(source), source.stem))) for source in refused]})
    return rows


def relink_workspace(workspace: Path, vanilla_core: Path, *, apply: bool = False, stamp: str = "relink") -> dict:
    ws = Path(workspace).expanduser().resolve()
    working = ws / "working"
    info = _info(working)
    jars = jar_files(working, info)
    providers = rig_providers(Path(vanilla_core).resolve().parent / "mods", info.get("id"))
    problems = unresolved_references(jars, vanilla_core, providers)
    result: dict = {"workspace": ws.name, "jars": [], "missing_source": [], "state": "CLEAN" if not problems else None}
    if not problems:
        return result
    hard = [p for v in problems.values() for p in v if not p.get("return_type_only")]
    # An RC8 overload of the same name may still take the old arguments (Void-Tec: addCustom(CustomPanelAPI, float)
    # became addCustom(UIComponentAPI, float), and CustomPanelAPI is a UIComponentAPI): the unedited source then
    # recompiles onto it. Tried only when every such reference has a same-name RC8 candidate; checked after compiling.
    from bridgeforge.linkage import core_index
    core = core_index(str(Path(vanilla_core).resolve()))
    renames: dict[tuple[str, str, str], str] = {}
    for p in hard:
        new_name = renamed_method(p["owner"], p["name"], p["descriptor"])
        if new_name and (owner := core.get(p["owner"])) and (new_name, p["descriptor"]) in owner.methods:
            renames[(p["owner"], p["name"], p["descriptor"])] = new_name
    hard = [p for p in hard if (p["owner"], p["name"], p["descriptor"]) not in renames]
    result["renamed"] = sorted({f"{o}.{n} -> {v}" for (o, n, _), v in renames.items()})
    overload = all(p["kind"] == "method" and p.get("candidates") for p in hard)
    if hard and not overload:
        result["state"] = "NEEDS_PORT"
        result["port"] = sorted({reference_text(p, descriptor=False) for p in hard})[:12]
        return result
    result["overload_relink"] = sorted({f"{p['owner']}.{p['name']}{p['descriptor']}" for p in hard}) if hard else []
    jdk = find_jdk(None)
    java = jdk.javac.with_name("java.exe" if jdk.javac.suffix else "java") if jdk else None
    by_jar: dict[str, list[tuple[Path, bool]]] = {}
    # (jar, outer class) -> {class entry: its references}, for the bytecode route (100.23)
    entries: dict[tuple[str, str], dict[str, list[dict]]] = {}
    for entry in problems:
        jar_name, _, member = entry.partition("!")
        jar_rel = _jar_named(jars, jar_name, member).relative_to(working).as_posix()
        outer = member.removesuffix(".class").split("$", 1)[0]
        first = (jar_rel, outer) not in entries
        entries.setdefault((jar_rel, outer), {})[member] = problems[entry]
        if not first:
            continue
        # Always a fresh copy: one left by an earlier run was built although src/ and the jar had changed since (106.3 G2).
        source, decompiled = _source_for(ws, working, jar_rel, outer, java)
        try:
            text = source_text(source) if source is not None else None
        except SourceTextError as exc:
            result.setdefault("unreadable_source", []).append(str(exc))
            text = None
        if text is None:
            if outer not in result["missing_source"]:
                result["missing_source"].append(outer)
            continue
        target = _scratch_source(ws, stamp, jar_rel, outer)
        _write_source(target, rename_source_calls(text, renames))
        by_jar.setdefault(jar_rel, []).append((target, decompiled))
    for jar_rel, pairs in by_jar.items():
        result["jars"] += _relink_jar(ws, jar_rel, pairs, vanilla_core, renames, hard, java, providers, apply=apply)
    _bytecode_fallback(result, ws, entries, vanilla_core, providers, apply=apply)
    states = {r["state"] for r in result["jars"] if not r.get("superseded_by")}
    result["state"] = ("RELINKED" if states <= {"RELINKED"} and not result["missing_source"] else
                       "WOULD_RELINK" if states <= {"WOULD_RELINK"} and not result["missing_source"] else "PARTIAL")
    return result


def _bytecode_fallback(result: dict, ws: Path, entries: dict[tuple[str, str], dict[str, list[dict]]], vanilla_core: Path,
                       providers: list[Path], *, apply: bool) -> None:
    """The classes the source route could not fix (no source, or their jar NOT_PATCHED) go to the bytecode relink
    (`bytecode_relink`, 100.23), which takes only a void return that became a value. A source row it replaces is kept,
    marked `superseded_by`, as the evidence of why."""
    from bridgeforge.bytecode.bytecode_relink import relink_jar_classes

    failed = {r["jar"]: r for r in result["jars"] if r["state"] == "NOT_PATCHED"}
    todo: dict[str, dict[str, list[dict]]] = {}
    for (jar_rel, outer), classes in entries.items():
        if outer in result["missing_source"] or outer in failed.get(jar_rel, {}).get("sources", []):
            todo.setdefault(jar_rel, {}).update(classes)
    for jar_rel, classes in sorted(todo.items()):
        row = relink_jar_classes(ws, jar_rel, classes, vanilla_core, apply=apply, providers=providers)
        if row["state"] == "NOT_PATCHED":
            row["why"] = row["refused"][:2]
        refused = {r["class"] for r in row["refused"]}
        fixed = {e.removesuffix(".class").split("$", 1)[0] for e in classes if e not in refused} if row["state"] != "NOT_PATCHED" else set()
        result["missing_source"] = [o for o in result["missing_source"] if o not in fixed]
        if jar_rel in failed and row["state"] in ("WOULD_RELINK", "RELINKED"):
            failed[jar_rel]["superseded_by"] = "bytecode"
        result["jars"].append(row)
    if apply and todo:  # a source row judged before the bytecode route ran saw its jar's other classes still unresolved
        from bridgeforge.linkage import unresolved_references
        for row in result["jars"]:
            if row.get("route") is None and row["state"] == "PARTIAL" and row["jar"] in todo:
                jar = ws / "working" / row["jar"]
                if not unresolved_references([jar], vanilla_core, providers):
                    row["state"] = "RELINKED"


def _queue_header(mode: str, queue: Path, vanilla_core: Path, apply: bool) -> dict:
    """What a resumed run must share with the one it continues. Without the core, a run stopped on the old build gave its answers
    to one on the new build (106.3 G9); a checkpoint from before that has no `core` and is started over."""
    from bridgeforge.game_version import core_game_version

    core = Path(vanilla_core).expanduser().resolve()
    return {"mode": mode, "apply": apply, "queue": str(queue), "core": str(core), "core_build": core_game_version(core)}


def batch_exit(rows: list[dict]) -> int:
    """The exit code of a `relink`, `port-interfaces` or `patch-jar-sources` answer (106.3): 1 when a workspace could not be done, or
    when a jar or a class was refused, in a dry run too, unless another route did that jar. 0 otherwise: also for NEEDS_PORT, and for a
    PARTIAL jar whose other references are not this command's work. Nothing was tried and refused there; the state names what is left."""
    done = ("PATCHED", "READY")
    if any(row.get("unported") for row in rows) or any(jar.get("refused") for row in rows for jar in row.get("jars") or []):
        return 1
    jars = [jar for row in rows for jar in row.get("jars") or [] if not jar.get("superseded_by")]
    refused = any(jar.get("state") == "NOT_PATCHED" or ("errors" in jar and jar.get("state") not in done) for jar in jars)
    return 1 if refused or any(row.get("state") == "ERROR" or row.get("error") for row in rows) or any(jar.get("state") == "SOURCE_NOT_FAITHFUL" for jar in jars) else 0


def _or_error(ws: Path, work: Callable[[], dict]) -> dict:
    """The workspace's row, or one that says why it could not be made: one mod's unreadable file must not stop the queue. Never kept
    in the checkpoint."""
    try:
        return work()
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return {"workspace": ws.name, "state": "ERROR", "error": f"{type(exc).__name__}: {exc}", "classes": 0, "jars": [], "unported": [], "missing_source": []}


def _inputs(ws: Path) -> str:
    """A digest of the mod's jars and Java sources: what a queue row's answer was made from."""
    working = ws / "working"
    digest = hashlib.sha256()
    for path in sorted({*jar_files(working, _info(working)), *working.rglob("*.java")}):
        digest.update(f"{path.relative_to(working).as_posix()}\0{sha256_file_or_none(path)}\n".encode())
    return digest.hexdigest()


def _queue_row(checkpoint: Checkpoint, ws: Path, work: Callable[[], dict]) -> tuple[dict, bool]:
    """(the workspace's row, whether an interrupted run had made it). A row is taken over only while the mod's jars and sources are what they
    were when it was made: a mod changed since the stop kept its old answer (106.3, second review)."""
    saved = checkpoint.get(ws.name)
    if saved is not None and saved.get("inputs") == _inputs(ws):
        return saved["row"], True
    row = _or_error(ws, work)
    if row.get("state") != "ERROR":
        checkpoint.add(ws.name, {"inputs": _inputs(ws), "row": row})  # after the work: --apply changes the jar
    return row, False


def relink_queue(queue: Path, vanilla_core: Path, *, apply: bool = False, quiet: bool = False, restart: bool = False) -> dict:
    from bridgeforge.progress import report

    queue = Path(queue).expanduser().resolve()
    workspaces = [p for p in sorted(queue.iterdir()) if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file()
                  and _info(p / "working").get("jars") and not is_closed(p)]
    checkpoint_path = queue / "RELINK.partial.jsonl"
    if restart:
        checkpoint_path.unlink(missing_ok=True)
    rows = []
    with Checkpoint(checkpoint_path, _queue_header("RELINK", queue, vanilla_core, apply)) as checkpoint:
        for number, ws in enumerate(workspaces, 1):
            started = time.perf_counter()
            row, resumed = _queue_row(checkpoint, ws, partial(relink_workspace, ws, vanilla_core, apply=apply))
            rows.append(row)
            if not quiet:
                report(number, len(workspaces), ws.name, row["state"], None if resumed else time.perf_counter() - started)
        checkpoint.finish()
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return {"schema_version": SCHEMA_VERSION, "mode": "RELINK_QUEUE", "apply": apply, "counts": counts,
            "workspaces": [r for r in rows if r["state"] != "CLEAN"]}


# RC8 interface contract changes with a mechanical source port (2026-10-01; Wotani, Polaris Prime, UNGP).
# key: the missing "owner.name(desc)" as missing_interface_methods reports it.
_ONHIT = "com/fs/starfarer/api/combat/OnHitEffectPlugin.onHit(Lcom/fs/starfarer/api/combat/DamagingProjectileAPI;Lcom/fs/starfarer/api/combat/CombatEntityAPI;Lorg/lwjgl/util/vector/Vector2f;ZLcom/fs/starfarer/api/combat/listeners/ApplyDamageResultAPI;Lcom/fs/starfarer/api/combat/CombatEngineAPI;)V"
_DIALOG = "com/fs/starfarer/api/campaign/CustomDialogDelegate.createCustomDialog(Lcom/fs/starfarer/api/ui/CustomPanelAPI;Lcom/fs/starfarer/api/campaign/CustomDialogDelegate$CustomDialogCallback;)V"
_BUTTON = "com/fs/starfarer/api/campaign/CustomUIPanelPlugin.buttonPressed(Ljava/lang/Object;)V"


def _port_onhit(text: str) -> str | None:
    # The 5-argument onHit gains ApplyDamageResultAPI before CombatEngineAPI; the body is unchanged.
    pattern = re.compile(r"(public\s+void\s+onHit\s*\([^)]*?\bboolean\s+\w+\s*,\s*)((?:final\s+)?(?:[\w.]+\.)?CombatEngineAPI\s+\w+\s*\))")
    if len(pattern.findall(text)) != 1:
        return None
    return pattern.sub(r"\1com.fs.starfarer.api.combat.listeners.ApplyDamageResultAPI damageResult, \2", text)


def _port_dialog(text: str) -> str | None:
    # createCustomDialog(CustomPanelAPI) gains RC8's callback parameter; the body is unchanged.
    pattern = re.compile(r"(public\s+void\s+createCustomDialog\s*\(\s*(?:final\s+)?(?:[\w.]+\.)?CustomPanelAPI\s+\w+)\s*\)")
    if not pattern.search(text):
        return None
    return pattern.sub(r"\1, com.fs.starfarer.api.campaign.CustomDialogDelegate.CustomDialogCallback callback)", text)


def _port_button(text: str, simple_name: str) -> str | None:
    # A top-level CustomUIPanelPlugin gains RC8's buttonPressed, empty as in BaseCustomUIPanelPlugin.
    if re.search(r"\bvoid\s+buttonPressed\s*\(", text):
        return None
    head = re.search(rf"\bclass\s+{re.escape(simple_name)}\b[^{{]*\{{", text)
    end = text.rstrip().rfind("}")
    if not head or end < head.end():
        return None
    method = ("\n    // BridgeForge: RC8 added this to CustomUIPanelPlugin; empty, as BaseCustomUIPanelPlugin's.\n"
              "    public void buttonPressed(Object buttonId) {\n    }\n")
    return text[:end] + method + text[end:]


# A class that implements one of these interfaces directly, extending nothing, gets RC8's added methods from vanilla's
# own base class (checked 2026-10-01: each is concrete and implements every method of its interface); the mod's own
# methods still override. HullModEffect alone: 24 classes in four mods (getSModDescriptionParam and eight more).
BASE_CLASSES = {
    "com/fs/starfarer/api/combat/HullModEffect": "com.fs.starfarer.api.combat.BaseHullMod",
    "com/fs/starfarer/api/campaign/CustomProductionPickerDelegate": "com.fs.starfarer.api.campaign.BaseCustomProductionPickerDelegateImpl",
    "com/fs/starfarer/api/campaign/CampaignEntityPickerListener": "com.fs.starfarer.api.campaign.BaseCampaignEntityPickerListener",
    "com/fs/starfarer/api/campaign/CustomUIPanelPlugin": "com.fs.starfarer.api.campaign.BaseCustomUIPanelPlugin",
    "com/fs/starfarer/api/campaign/CustomDialogDelegate": "com.fs.starfarer.api.campaign.BaseCustomDialogDelegate",
    # Neutrino, The Nomads (getDisplayNameOverride); BaseShipSystemScript implements ShipSystemStatsScriptAdvanced.
    "com/fs/starfarer/api/plugins/ShipSystemStatsScript": "com.fs.starfarer.api.impl.combat.BaseShipSystemScript",
}


def _port_base(text: str, simple_name: str, owners: set[str]) -> str | None:
    if len(owners) != 1 or next(iter(owners)) not in BASE_CLASSES:
        return None
    head = re.search(rf"(\bclass\s+{re.escape(simple_name)}\b)(\s*(?:<[^>]*>)?)(\s+implements\b)", text)
    if not head or re.search(rf"\bclass\s+{re.escape(simple_name)}\b[^{{]*\bextends\b", text):
        return None
    base = BASE_CLASSES[next(iter(owners))]
    return text[:head.end(2)] + f" extends {base}" + text[head.end(2):]


def _copy_back_sources(origins: dict[Path, Path], edited: list[Path], working: Path, tag: str) -> list[str]:
    """Copy each edited class back over the mod's own source it came from (backup beside it), so the source tree
    matches the patched jar. Decompiled sources have no origin and are left in scratch."""
    updated = []
    for target in edited:
        source = origins.get(target)
        if source is None or not source.is_file() or source.read_bytes() == target.read_bytes():
            continue
        backup = source.with_name(source.name + f".pre-bf-{tag}.bak")
        if not backup.exists():
            shutil.copy2(source, backup)
        shutil.copy2(target, source)
        verify_written(source, target.read_bytes())
        updated.append(str(source.relative_to(working)))
    return updated


def port_interfaces(workspace: Path, vanilla_core: Path, *, apply: bool = False) -> dict:
    """Port jar classes `jar-interface-method-missing` names when every missing method has a known mechanical port:
    edit the shipped or decompiled source, compile, and patch only if each class changes by exactly those
    signatures (plus return-type relinks): the code of every method, the ported ones too, must be the jar's (106.3 G1). Anything else is left with the reason."""
    from bridgeforge.linkage import missing_interface_methods

    ws = Path(workspace).expanduser().resolve()
    working = ws / "working"
    info = _info(working)
    jars = jar_files(working, info)
    providers = rig_providers(Path(vanilla_core).resolve().parent / "mods", info.get("id"))
    missing = missing_interface_methods(jars, vanilla_core, providers)
    jdk = find_jdk(None)
    java = jdk.javac.with_name("java.exe" if jdk.javac.suffix else "java") if jdk else None
    result: dict[str, Any] = {"workspace": ws.name, "classes": len(missing), "jars": [], "unported": []}
    by_jar: dict[str, list[Path]] = {}
    anonymous_done: set[Path] = set()
    superclasses: dict[str, str] = {}  # base class a port gives -> what the class extended
    origins: dict[Path, Path] = {}  # edited scratch copy -> the mod's own source it came from
    for entry, methods in sorted(missing.items()):
        jar_name, _, member = entry.partition("!")
        jar_rel = _jar_named(jars, jar_name, member).relative_to(working).as_posix()
        class_path = member.removesuffix(".class")
        owners = {m.split(".", 1)[0] for m in methods}
        via_base = not set(methods) <= {_ONHIT, _DIALOG, _BUTTON} and len(owners) == 1 and next(iter(owners)) in BASE_CLASSES
        # An anonymous class (`Outer$1`) of one of the base-class interfaces: `new Iface() {` -> `new Base() {` in the
        # outer source; its own methods still override (Arkships' gate picker, a CampaignEntityPickerListener, 2026-10-01).
        anonymous = bool(re.search(r"\$\d+$", class_path)) and len(owners) == 1 and next(iter(owners)) in BASE_CLASSES
        if anonymous:
            outer = class_path.split("$", 1)[0]
            target = _scratch_source(ws, "port-interfaces", jar_rel, outer)
            if target not in anonymous_done and target not in by_jar.get(jar_rel, []):
                source, decompiled = _source_for(ws, working, jar_rel, outer, java)
                try:
                    if source is None:
                        raise SourceTextError("no source")
                    _write_source(target, source_text(source))
                except SourceTextError as exc:
                    result["unported"].append({"class": class_path, "missing": methods, "why": str(exc)})
                    continue
                anonymous_done.add(target)
                if not decompiled:
                    origins[target] = source
            iface = next(iter(owners))
            simple = iface.rsplit("/", 1)[-1]
            edited, count = re.subn(rf"\bnew\s+(?:[\w.]+\.)?{re.escape(simple)}\s*\(\s*\)\s*\{{", f"new {BASE_CLASSES[iface]}() {{", target.read_text(encoding="utf-8"))
            if not count and BASE_CLASSES[iface] not in edited:
                result["unported"].append({"class": class_path, "missing": methods, "why": "anonymous class not found in the outer source"})
                continue
            _write_source(target, edited)
            superclasses[BASE_CLASSES[iface].replace(".", "/")] = "java/lang/Object"
            if target not in by_jar.setdefault(jar_rel, []):
                by_jar[jar_rel].append(target)
            continue
        if "$" in class_path or not (set(methods) <= {_ONHIT, _DIALOG, _BUTTON} or via_base):
            result["unported"].append({"class": class_path, "missing": methods,
                                       "why": "inner or anonymous class" if "$" in class_path else "no known mechanical port"})
            continue
        target = _scratch_source(ws, "port-interfaces", jar_rel, class_path)
        # Always from a fresh copy: a dry run's edited copy would no longer match the port's pattern.
        source, decompiled = _source_for(ws, working, jar_rel, class_path, java)
        try:
            if source is None:
                raise SourceTextError("no source")
            text: str | None = source_text(source)
        except SourceTextError as exc:
            result["unported"].append({"class": class_path, "missing": methods, "why": str(exc)})
            continue
        if not decompiled:
            origins[target] = source
        if via_base:
            superclasses[BASE_CLASSES[next(iter(owners))].replace(".", "/")] = "java/lang/Object"
            text = _port_base(text or "", Path(class_path).name, owners)
        for method in [] if via_base else methods:
            if text is None:
                break
            # A source already in RC8's form (a source fixer ported it, but the jar kept the old class: Explorer
            # Society, Tyrador, 2026-10-01) is built into the jar as it is.
            already = {_ONHIT: r"\bonHit\s*\([^)]*\bApplyDamageResultAPI\b", _DIALOG: r"\bcreateCustomDialog\s*\([^)]*CustomDialogCallback",
                       _BUTTON: r"\bvoid\s+buttonPressed\s*\("}[method]
            if re.search(already, text):
                continue
            text = (_port_onhit(text) if method == _ONHIT else _port_dialog(text) if method == _DIALOG else
                    _port_button(text, Path(class_path).name))
        if text is None:
            result["unported"].append({"class": class_path, "missing": methods, "why": "the source did not match the port's pattern"})
            continue
        _write_source(target, text)
        by_jar.setdefault(jar_rel, []).append(target)
    # `new Iface() {` made `new Base() {` names the interface no longer: the base class implements it.
    inherited = {iface for iface, base in BASE_CLASSES.items() if base.replace(".", "/") in superclasses}
    # The base-class port swaps the constructor's super call; a ported method gains its parameter, and its body stays.
    rewrites = Rewrites(relinked=True, ported=frozenset({"onHit", "createCustomDialog"}), added=frozenset({"buttonPressed"}), superclass=superclasses,
                        inherited=frozenset(inherited))
    named: dict[str, Any] = {"allow_removed": sorted(rewrites.ported), "allow_changed": sorted(inherited | superclasses.keys())}
    for jar_rel, sources in by_jar.items():
        check, good, differs = _checked(ws, jar_rel, sources, vanilla_core, rewrites, **named)
        if good:
            row = {"jar": jar_rel, "classes": len(good), "state": "WOULD_PORT"}
            if apply:
                done = patch_jar_classes(ws, jar_rel, good, vanilla_core=vanilla_core, install=True, same_code=rewrites, jdk=check["jdk"], **named)
                row.update({"state": "PORTED" if done["installed"] else "NOT_PATCHED", "backup": done.get("backup_jar"),
                            "sources_updated": _copy_back_sources(origins, good, working, "port-interfaces") if done["installed"] else []})
            result["jars"].append(row)
        if len(good) < len(sources):
            result["jars"].append({"jar": jar_rel, "classes": len(sources) - len(good), "state": "NOT_PATCHED", "why": _why(check, differs)})
    if apply:
        result["left"] = missing_interface_methods(jars, vanilla_core, providers)
    return result


def patch_jar_sources(workspace: Path, vanilla_core: Path, *, apply: bool = False) -> dict:
    """Edited jar-source files (each with a `*.pre-bf-*` backup) -> their jar, when the pre-edit source is faithful."""
    ws = Path(workspace).expanduser().resolve()
    working = ws / "working"
    info = _info(working)
    jars = [j for j in jar_entries(info) if (working / j).is_file()]
    edited: dict[Path, Path] = {}
    for root in JAR_SOURCE_ROOTS:
        for backup in sorted((working / root).rglob("*.java.pre-bf-*"), key=lambda p: p.stat().st_mtime) if (working / root).is_dir() else []:
            current = backup.with_name(backup.name.split(".pre-bf-")[0])
            if current.is_file() and current not in edited and current.read_bytes() != backup.read_bytes():
                edited[current] = backup  # the earliest backup: the source as shipped
    by_jar: dict[str, list[tuple[Path, Path]]] = {}
    unshipped = []
    for current, backup in edited.items():
        package = re.search(r"^\s*package\s+([\w.]+)\s*;", current.read_text(encoding="utf-8", errors="replace"), re.M)
        entry = (package.group(1).replace(".", "/") + "/" if package else "") + current.stem + ".class"
        jar = next((j for j in jars if entry in zipfile.ZipFile(working / j).namelist()), None)
        if jar is None:
            unshipped.append(str(current.relative_to(working)))
        else:
            by_jar.setdefault(jar, []).append((current, backup))
    rows = []
    before_dir = ws / "scratch" / "patch-jar-sources" / "before"
    safe_rmtree(before_dir, [ws / "scratch"])
    for jar, pairs in by_jar.items():
        before = {}
        for current, backup in pairs:
            # By its whole path: two edited files of one name in different packages overwrote each other here, one was
            # proved and both went in (106.3 G6).
            before[before_dir / current.relative_to(working)] = current
            (before_dir / current.relative_to(working)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, before_dir / current.relative_to(working))
        faithful, good, differs = _checked(ws, jar, list(before), vanilla_core, Rewrites(relinked=True))
        if len(good) < len(before):
            rows.append({"jar": jar, "files": [str(current.relative_to(working)) for source, current in before.items() if source not in good],
                         "state": "SOURCE_NOT_FAITHFUL", "why": _why(faithful, differs)})
        if not good:
            continue
        sources = [before[source] for source in good]
        after = patch_jar_classes(ws, jar, sources, vanilla_core=vanilla_core, install=apply)
        row = {"jar": jar, "files": [str(current.relative_to(working)) for current in sources],
               "state": ("PATCHED" if after.get("installed") else "READY") if after["status"] == "PASS" else after["status"],
               "refusals": after.get("refusals"), "errors": after["compile"]["errors"][:2],
               "classes": {c["class"]: {"null_checks": c.get("null_checks"), "calls": c.get("calls_changed"),
                                        "members": c.get("members")} for c in after["classes"]}}
        rows.append(row)
    return {"schema_version": SCHEMA_VERSION, "mode": "PATCH_JAR_SOURCES", "workspace": ws.name, "jars": rows,
            "not_in_any_jar": unshipped}


def port_interfaces_queue(queue: Path, vanilla_core: Path, *, apply: bool = False, quiet: bool = False, restart: bool = False) -> dict:
    from bridgeforge.progress import report

    queue = Path(queue).expanduser().resolve()
    workspaces = [p for p in sorted(queue.iterdir()) if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file()
                  and _info(p / "working").get("jars") and not is_closed(p)]
    checkpoint_path = queue / "PORT_INTERFACES.partial.jsonl"
    if restart:
        checkpoint_path.unlink(missing_ok=True)
    rows = []
    with Checkpoint(checkpoint_path, _queue_header("PORT_INTERFACES", queue, vanilla_core, apply)) as checkpoint:
        for number, ws in enumerate(workspaces, 1):
            started = time.perf_counter()
            row, resumed = _queue_row(checkpoint, ws, partial(port_interfaces, ws, vanilla_core, apply=apply))
            rows.append(row)
            if not quiet:
                states = row.get("state") or ",".join(j["state"] for j in row["jars"]) or ("CLEAN" if not row["classes"] else "UNPORTED")
                report(number, len(workspaces), ws.name, f"{row['classes']} class(es) {states}", None if resumed else time.perf_counter() - started)
        checkpoint.finish()
    return {"schema_version": SCHEMA_VERSION, "mode": "PORT_INTERFACES_QUEUE", "apply": apply, "workspaces": [r for r in rows if r["classes"] or r.get("state")]}

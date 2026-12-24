"""`rig-create-test --core CORE --name NAME`: make a test rig in one command (ROADMAP-3 item 93.3, with 93.5's library resolution).

Test1's `_rig-0985a` (2026-11-17) and White_Legion's (2026-11-27) were built by hand: a junction to the core, four folders, the
libraries copied (and hash-checked against the other machine's), a JDK copied with a manifest, launchers copied, the Fast
Rendering + Prepatcher launcher written by `setup_frpp.py` (93.42), and rig-doctor run. This does those steps:

1. refuses, before making anything, when the rig folder exists in any form (an empty folder or a dangling junction too), when the
   rig would sit inside the core's own install, when the core reports no build, or when a library cannot be resolved;
2. makes `mods/`, `saves/`, `logs/`, `screenshots/`, the `starsector-core` junction (symlink elsewhere) and an empty
   `mods/enabled_mods.json`;
3. copies the libraries named by `--lib` and the declared dependencies of `--deps-of` mods from `--libs-from`, following dependencies
   of dependencies, picking the highest version when one id has several folders, hash-checking each copy, and noting a library
   whose `gameVersion` predates the core's build (93.5);
4. optionally copies the JDK into `<rig>/jdk/<name>` with a SHA-256 manifest beside it, then writes `run-j<major>-direct.bat`
   through `java_matrix` (the proven direct flag block);
5. with `--fast-rendering`, copies Fast Rendering's files to `<rig>/fast_rendering/` and writes `fr.rig.vmparams` and
   `run-j<major>-frpp.bat` the way `setup_frpp.py` did (Prepatcher's agent last; StarsectorPrepatcher comes from the libraries);
6. records the core's build in `rig_up_state.json` (`rig-up` keeps it) and runs rig-doctor, which writes its shared baselines only
   with `--write-baselines`.

A failure part way removes only the folder this run made, with `safeio.safe_rmtree`, which removes the junction as a link and
never enters the core. The launcher's licence key is never read or copied: rig-doctor's `launcher_prefs` check only asks whether
one is stored. Mikohime (`setup_j28_miko.py`) stays by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from bridgeforge.boot_test import _is_link
from bridgeforge.corpus.corpus_releases import version_text
from bridgeforge.run_manifest import RIG_STATE_FILE
from bridgeforge.safeio import atomic_write_bytes, atomic_write_json, atomic_write_text, safe_rmtree

RIG_FOLDERS = ("mods", "saves", "logs", "screenshots")
PREPATCHER_ID = "starsector_prepatcher"
PREPATCHER_AGENT = "agent/StarsectorPrepatcherAgent.jar"
FR_FILES_SKIPPED = re.compile(r"fr\.rig.*\.vmparams$")  # a rig's own argument files, not Fast Rendering's
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._+-]*")
_CMD_UNSAFE = re.compile(r'["%!\x00-\x1f\x7f]')  # what cmd.exe acts on inside a quoted path (launch.py, 93.47)
_PLAIN = re.compile(r"[^A-Za-z0-9._+-]")


class RigCreateError(ValueError):
    """The rig folder exists, the core or a library is unusable, or an input is missing."""


def _numbers(version: object) -> tuple[int, ...]:
    """`1.6.1` -> (1, 6, 1); LazyLib's {"major": 3, "minor": 0, "patch": 0} -> (3, 0, 0); a `+bf.N` suffix is ignored."""
    text = re.sub(r"\+bf[.\w]*$", "", version_text(version), flags=re.I)
    return tuple(int(n) for n in re.findall(r"\d+", text))


def version_rank(version: object) -> tuple[tuple[int, ...], bool, tuple[int, ...]]:
    """The order copies of one library are chosen in: the number, then a release over its own candidates (1.6.1 over 1.6.1-RC2)."""
    text = version_text(version)
    candidate = re.search(r"[-_. ]?(?:rc|alpha|beta|pre|dev)[-_. ]?(\d*)", text, flags=re.I)
    if candidate is None:
        return _numbers(text), True, ()
    return _numbers(text[:candidate.start()]), False, _numbers(candidate.group(1))


def other_major(game_version: object, build: str) -> bool:
    """Whether the launcher of `build` will not enable a mod of this gameVersion (RC8-64). False when either is unknown."""
    from bridgeforge.scan.scan_game_version import _game_major

    return bool(build) and isinstance(game_version, str) and bool(game_version.strip()) and _game_major(game_version) != _game_major(build)


def _plain(text: object) -> str:
    """A version from a mod's or a download's own file, fit for a REM line or an argument-file comment: a line break or `%` there would
    run a command on every launch or inject a JVM option (93.47's rule: never build a cmd line from a mod's text)."""
    return _PLAIN.sub("?", str(text))[:40] or "unknown"


def _refuse_links(root: Path, what: str) -> None:
    """Refuse a folder that is a link or holds one: copytree would follow a junction into another rig's mods, an install or a loop."""
    if _is_link(root):
        raise RigCreateError(f"{what} {root} is a junction/symlink; give the folder it points at")
    for current, dirs, files in os.walk(root):
        for entry in (*dirs, *files):
            if _is_link(Path(current) / entry):
                raise RigCreateError(f"{what} {root} holds a junction/symlink at {Path(current) / entry}; copy it by hand")


def game_version_note(game_version: object, build: str) -> str | None:
    """None when a library's gameVersion is the core's base version or newer; otherwise what the launcher will make of it."""
    from bridgeforge.scan.scan_game_version import _base_game_version

    if not isinstance(game_version, str) or not game_version.strip():
        return "declares no gameVersion"
    if other_major(game_version, build):
        return f"gameVersion {game_version} is a different major than {build}: the launcher will not enable it (RC8-64)"
    if _numbers(_base_game_version(game_version)) < _numbers(_base_game_version(build)):
        return f"gameVersion {game_version} predates {build}: the launcher warns; check the library still works on this build"
    return None


def _library_index(libs_from: Path) -> dict[str, list[tuple[Path, dict]]]:
    from bridgeforge.mod_files import read_mod_info

    index: dict[str, list[tuple[Path, dict]]] = {}
    for child in sorted(p for p in libs_from.iterdir() if p.is_dir()):
        info = read_mod_info(child) or {}
        if isinstance(info.get("id"), str) and info["id"]:
            index.setdefault(info["id"], []).append((child, info))
    return index


def _choose(mod_id: str, candidates: list[tuple[Path, dict]], build: str) -> tuple[Path, dict, list[str]]:
    """The folder with the highest version among those this build's launcher enables, or among all when it enables none; refuses
    a tie, because nothing says which copy is the right one."""
    def rank(candidate: tuple[Path, dict]) -> tuple:
        info = candidate[1]
        return (not other_major(info.get("gameVersion"), build), *version_rank(info.get("version")))

    ranked = sorted(candidates, key=rank, reverse=True)
    tied = [c[0].name for c in ranked if rank(c) == rank(ranked[0])]
    if len(tied) > 1:
        raise RigCreateError(f"{mod_id}: {', '.join(sorted(tied))} share the id and the version; move one aside")
    return ranked[0][0], ranked[0][1], sorted(c[0].name for c in ranked[1:])


def _declared(info: dict) -> list[str]:
    declared = info.get("dependencies")
    return [d["id"] for d in (declared if isinstance(declared, list) else []) if isinstance(d, dict) and isinstance(d.get("id"), str) and d["id"]]


def _requested_ids(libs: list[str], deps_of: list[Path]) -> list[str]:
    from bridgeforge.mod_files import read_mod_info

    wanted = list(libs)
    for mod in deps_of:
        root = Path(mod) / "working" if (Path(mod) / "working" / "mod_info.json").is_file() else Path(mod)
        info = read_mod_info(root)
        if info is None:
            raise RigCreateError(f"--deps-of {mod}: no mod_info.json there or in its working/")
        wanted += [d for d in _declared(info) if d != info.get("id")]
    return list(dict.fromkeys(wanted))


def resolve_libraries(libs_from: Path, wanted: list[str], build: str, have: set[str] | None = None) -> list[dict]:
    """One plan entry per library: the requested ids and everything they depend on, dependencies first, except the ids in `have`."""
    index = _library_index(libs_from)
    plan: list[dict] = []
    missing: list[str] = []
    seen: set[str] = set(have or ())

    def visit(mod_id: str) -> None:
        if mod_id in seen:
            return
        seen.add(mod_id)
        if mod_id not in index:
            missing.append(mod_id)
            return
        folder, info, others = _choose(mod_id, index[mod_id], build)
        for dep in _declared(info):
            visit(dep)
        plan.append({"id": mod_id, "version": version_text(info.get("version")), "folder": folder.name, "source": str(folder),
                     "not_chosen": others, "game_version": info.get("gameVersion"),
                     "game_version_note": game_version_note(info.get("gameVersion"), build)})

    for mod_id in wanted:
        visit(mod_id)
    if missing:
        raise RigCreateError(f"not in {libs_from}: {', '.join(missing)}")
    return plan


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(_file_hash(path).encode("ascii"))
    return digest.hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_library(source: Path, destination: Path) -> str:
    """Copy one library folder and return its tree hash; refuses a copy that does not hash as its source."""
    shutil.copytree(source, destination)
    copied, original = _tree_hash(destination), _tree_hash(source)
    if copied != original:
        raise RigCreateError(f"{destination} does not hash as {source} after the copy")
    return copied


def _copy_jdk(jdk: Path, rig: Path) -> Path:
    """`<rig>/jdk/<name>` and `<name>.sha256.json` (source and per-file hashes), checked against the source after the copy."""
    destination = rig / "jdk" / jdk.name
    shutil.copytree(jdk, destination)
    wanted = {p.relative_to(jdk).as_posix(): _file_hash(p) for p in sorted(jdk.rglob("*")) if p.is_file()}
    copied = {p.relative_to(destination).as_posix(): _file_hash(p) for p in sorted(destination.rglob("*")) if p.is_file()}
    if copied != wanted:
        raise RigCreateError(f"{destination} differs from {jdk} after the copy")
    atomic_write_json(destination.with_name(jdk.name + ".sha256.json"), {"source": str(jdk), "files": wanted}, indent=1)
    return destination


def fr_rig_vmparams(fr_vmparams: str, fr_jar: str, prepatcher_folder: str, version: str) -> str:
    """Fast Rendering's fr.vmparams for a rig whose starsector-core is a junction (setup_frpp.py's rules, 93.42): fr.jar in the
    rig by a path from starsector-core, logs in the rig, the Prepatcher agent last, and no modal crash dialog to hold an unattended run."""
    out = [f"# Fast Rendering {_plain(version)}'s fr.vmparams for the BridgeForge rig (written by rig-create-test). See run-j*-frpp.bat."]
    lines = fr_vmparams.splitlines()
    classpath_next = False
    for line in lines:
        stripped = line.strip()
        if classpath_next:
            out.append('"' + ";".join(fr_jar if part == "fr.jar" else part for part in stripped.split(";")) + '"')
            classpath_next = False
        elif stripped == "-XX:+ShowMessageBoxOnError":
            out.append("# -XX:+ShowMessageBoxOnError dropped: a modal crash dialog would hold an unattended run")
        elif stripped.startswith("-Dcom.fs.starfarer.settings.paths.logs="):
            out.append("-Dcom.fs.starfarer.settings.paths.logs=../logs")
        elif stripped == "-javaagent:fr.jar":
            out += [f'"-javaagent:{fr_jar}"', f'"-javaagent:../mods/{prepatcher_folder}/{PREPATCHER_AGENT}"']
        else:
            out.append(line)
            classpath_next = stripped == "-classpath"
    text = "\n".join(out) + "\n"
    if "StarsectorPrepatcherAgent" not in text or f'"{fr_jar};' not in text:
        raise RigCreateError("fr.vmparams has no -javaagent:fr.jar line or no -classpath line starting with fr.jar; set it up by hand")
    return text


def _write_fast_rendering(rig: Path, fr_dir: Path, jdk_home: Path, major: int, prepatcher: dict) -> dict:
    from bridgeforge.bytecode.java_matrix import launcher_jdk

    target = rig / "fast_rendering"
    target.mkdir()
    for path in sorted(p for p in fr_dir.iterdir() if p.is_file() and not FR_FILES_SKIPPED.match(p.name)):
        shutil.copy2(path, target / path.name)
    version_file = target / "fr.version.txt"
    version = version_file.read_text(encoding="utf-8", errors="replace").strip() if version_file.is_file() else "unknown"
    vmparams = (target / "fr.vmparams").read_text(encoding="utf-8", errors="replace")
    atomic_write_text(target / "fr.rig.vmparams", fr_rig_vmparams(vmparams, "../fast_rendering/fr.jar", prepatcher["folder"], version))
    bat = f"run-j{major}-frpp.bat"
    atomic_write_bytes(rig / bat, "\r\n".join([
        "@ECHO OFF",
        f"REM BridgeForge rig launcher: JDK {major} + Fast Rendering {_plain(version)} (rig-local fast_rendering\\) + StarsectorPrepatcher "
        f"{_plain(prepatcher['version'])} agent. Written by rig-create-test (ROADMAP-3 93.3, 93.42); the install is only read.",
        "SET RT=%~dp0",
        'CD /D "%RT%starsector-core"',
        f'"{launcher_jdk(jdk_home, rig)}\\bin\\java.exe" "@%RT%fast_rendering\\fr.rig.vmparams"',
        "",
    ]).encode("ascii"))
    return {"version": version, "source": str(fr_dir), "launcher": bat}


def _check_inputs(name: str, core: Path, into: Path, jdk: Path | None, fast_rendering: Path | None) -> tuple[Path, str]:
    from bridgeforge.rig.rig_doctor import core_build

    if not _NAME.fullmatch(name or "") or name in (".", ".."):
        raise RigCreateError(f"--name {name!r} must be a plain folder name (letters, digits, . _ + -)")
    rig = into / name
    if os.path.lexists(rig):
        raise RigCreateError(f"{rig} already exists: rig-create-test never touches an existing rig")
    if not (core / "starfarer.api.jar").is_file():
        raise RigCreateError(f"{core} is not a starsector-core folder (no starfarer.api.jar)")
    build = core_build(core)
    if not build:
        raise RigCreateError(f"{core} reports no game build in starfarer_obf.jar")
    if rig.is_relative_to(core.parent):
        raise RigCreateError(f"{rig} is inside the game install {core.parent}, which stays read-only")
    for path in (rig, jdk):
        if path is not None and (_CMD_UNSAFE.search(str(path)) or not str(path).isascii()):
            raise RigCreateError(f"{path}: a launcher cannot name it (a non-ASCII character, or one cmd.exe acts on: \" % !)")
    if jdk is not None and not (jdk / "bin" / "java.exe").is_file():
        raise RigCreateError(f"--jdk {jdk} has no bin/java.exe (the launchers are Windows batch files)")
    if fast_rendering is not None:
        if jdk is None:
            raise RigCreateError("--fast-rendering needs --jdk for its launcher")
        absent = [f for f in ("fr.jar", "fr.vmparams") if not (fast_rendering / f).is_file()]
        if absent:
            raise RigCreateError(f"--fast-rendering {fast_rendering} lacks {', '.join(absent)}")
    return rig, build


def _plan_libraries(libs_from: Path | None, libs: list[str], deps_of: list[Path], build: str, fast_rendering: Path | None) -> list[dict]:
    wanted = _requested_ids(libs, deps_of)
    if fast_rendering is not None and PREPATCHER_ID not in wanted:
        wanted.append(PREPATCHER_ID)  # the Fast Rendering launcher loads Prepatcher's agent from the rig's mods (93.42)
    if libs_from is None:
        if wanted:
            raise RigCreateError("--lib, --deps-of and --fast-rendering need --libs-from, the folder the libraries come from")
        return []
    if not libs_from.is_dir():
        raise RigCreateError(f"--libs-from {libs_from} is not a folder")
    if not wanted:
        raise RigCreateError("--libs-from needs --lib or --deps-of: a mods folder is never copied whole")
    plan = resolve_libraries(libs_from, wanted, build)
    for entry in plan:
        _refuse_links(Path(entry["source"]), "library")
        if entry["id"] == PREPATCHER_ID and fast_rendering is not None and not (Path(entry["source"]) / PREPATCHER_AGENT).is_file():
            raise RigCreateError(f"{entry['source']} has no {PREPATCHER_AGENT} for the Fast Rendering launcher")
    return plan


def _jdk_major(jdk: Path) -> int:
    from bridgeforge.bytecode.java_matrix import _jdk_info

    info = _jdk_info(jdk)
    if info is None:
        raise RigCreateError(f"--jdk {jdk}: no Java version in its release file or folder name")
    return int(info["major"])


def _build(rig: Path, core: Path, plan: list[dict], jdk: Path | None, copy_jdk: bool, fast_rendering: Path | None, heap_gb: int) -> dict:
    from bridgeforge.bytecode import java_matrix
    from bridgeforge.env_check import verify_rig_launchers

    for folder in RIG_FOLDERS:
        (rig / folder).mkdir()
    java_matrix._link(core, rig / "starsector-core")
    if not _is_link(rig / "starsector-core"):
        raise RigCreateError(f"{rig / 'starsector-core'} did not become a junction/symlink")
    atomic_write_text(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": []}))
    libraries = [{**entry, "sha256": _copy_library(Path(entry["source"]), rig / "mods" / entry["folder"])} for entry in plan]
    made: dict = {"libraries": libraries, "jdk": None, "launchers": [], "fast_rendering": None}
    if jdk is None:
        return made
    major = _jdk_major(jdk)
    home = _copy_jdk(jdk, rig) if copy_jdk else jdk
    made["jdk"] = {"home": str(home), "source": str(jdk), "major": major, "copied": copy_jdk}
    vid = java_matrix.variant_id(major, "direct")
    variant = {"id": vid, "major": major, "launcher": "direct", "jdk_home": str(home), "bat": java_matrix.bat_name(vid),
               "heap_gb": heap_gb, "prepatcher": False}
    java_matrix.write_launcher_files(rig, variant, rig / "starsector-core")
    made["launchers"].append(variant["bat"])
    if fast_rendering is not None:
        prepatcher = next(entry for entry in libraries if entry["id"] == PREPATCHER_ID)
        made["fast_rendering"] = _write_fast_rendering(rig, fast_rendering, home, major, prepatcher)
        made["launchers"].append(made["fast_rendering"]["launcher"])
    problems = verify_rig_launchers(rig, made["launchers"])
    if problems:
        raise RigCreateError("launcher self-test failed: " + "; ".join(f"{p['bat']}: {p['id']} ({p['message']})" for p in problems))
    return made


def remove_rig(rig: Path, into: Path) -> None:
    """Remove a rig this command made. The core junction is removed as a link first; the core is never entered."""
    link = rig / "starsector-core"
    if _is_link(link):
        safe_rmtree(link, [rig])
    safe_rmtree(rig, [into])


def _run_doctor(rig: Path, **kwargs) -> dict:
    from bridgeforge.rig.rig_doctor import rig_doctor

    return rig_doctor(rig, **kwargs)


def create_test_rig(name: str, core: Path, *, into: Path, libs_from: Path | None = None, libs: list[str] | None = None,
                    deps_of: list[Path] | None = None, jdk: Path | None = None, copy_jdk: bool = False,
                    fast_rendering: Path | None = None, heap_gb: int = 4, write_baselines: bool = False, doctor=None,
                    today: str | None = None) -> dict:
    """Make the rig `<into>/<name>`; see the module docstring for the steps. Returns what was made and rig-doctor's verdict."""
    core, into = Path(core).expanduser().resolve(), Path(into).expanduser().resolve()
    jdk = Path(jdk).expanduser().resolve() if jdk is not None else None
    fast_rendering = Path(fast_rendering).expanduser().resolve() if fast_rendering is not None else None
    libs_from = Path(libs_from).expanduser().resolve() if libs_from is not None else None
    rig, build = _check_inputs(name, core, into, jdk, fast_rendering)
    if heap_gb < 1:
        raise RigCreateError(f"--heap-gb {heap_gb}: give at least 1")
    for folder, what in ((jdk, "--jdk"), (fast_rendering, "--fast-rendering")):
        if folder is not None:
            _refuse_links(folder, what)
    plan = _plan_libraries(libs_from, list(libs or []), [Path(p) for p in deps_of or []], build, fast_rendering)
    into.mkdir(parents=True, exist_ok=True)
    rig.mkdir()
    try:
        made = _build(rig, core, plan, jdk, copy_jdk, fast_rendering, heap_gb)
    except BaseException as exc:
        try:
            remove_rig(rig, into)
        except OSError as cleanup:
            exc.add_note(f"and {rig} could not be removed ({cleanup}); remove it by hand before running again")
        raise
    created = {"date": today or date.today().isoformat(), "core": str(core), "core_build": build, "by": "rig-create-test", **made}
    atomic_write_json(rig / RIG_STATE_FILE, {"schema_version": 1, "mode": "RIG_UP_STATE", "date": created["date"], "rig": str(rig),
                                              "core_build": build, "enabled": [], "probe_config": None, "created": created}, indent=2)
    report = (doctor or _run_doctor)(rig, working_copies={}, real_install=core.parent, write_core_baseline=write_baselines,
                                     write_saves_baseline=write_baselines)
    return {"schema_version": 1, "mode": "RIG_CREATE_TEST", "rig": str(rig), "core": str(core), "core_build": build, **made,
            "state": str(rig / RIG_STATE_FILE),
            "doctor": {"status": report["status"], "checks": [c for c in report["checks"] if c["status"] in ("FAIL", "WARN")]}}


def add_parser(subcommands) -> None:
    create = subcommands.add_parser("rig-create-test", help="make a new test rig: folders, a starsector-core junction, libraries from a mods folder (with their dependencies, one version each), an optional JDK copy, launchers, the core's build in rig_up_state.json, then rig-doctor; refuses if the folder exists")
    create.add_argument("--core", required=True, type=Path, help="the starsector-core the rig's junction points at (only read)")
    create.add_argument("--name", required=True, help="the rig folder's name, e.g. _rig-0985a")
    create.add_argument("--into", type=Path, help="folder to make the rig in (default: <data root>/In operation)")
    create.add_argument("--libs-from", type=Path, help="mods folder to copy libraries from (never copied whole)")
    create.add_argument("--lib", action="append", default=[], metavar="ID", help="library mod id to copy with its dependencies; repeatable")
    create.add_argument("--deps-of", action="append", default=[], type=Path, metavar="MOD", help="copy the declared dependencies of this mod or workspace; repeatable")
    create.add_argument("--jdk", type=Path, help="JDK home for the launchers")
    create.add_argument("--copy-jdk", action="store_true", help="copy the JDK into <rig>/jdk/ with a SHA-256 manifest")
    create.add_argument("--fast-rendering", type=Path, metavar="DIR", help="Fast Rendering folder (fr.jar, fr.vmparams): also write run-j<major>-frpp.bat with the Prepatcher agent from the libraries")
    create.add_argument("--heap-gb", type=int, default=4)
    create.add_argument("--write-baselines", action="store_true", help="let rig-doctor write its core and saves baselines (shared files: replaces the current ones)")
    create.add_argument("--json", action="store_true")


def _print(result: dict) -> None:
    print(f"Rig created: {result['rig']} ({result['core_build']})")
    for lib in result["libraries"]:
        others = f"; not chosen: {', '.join(lib['not_chosen'])}" if lib["not_chosen"] else ""
        print(f"  library {lib['id']} {lib['version']} from {lib['folder']}{others}")
        if lib["game_version_note"]:
            print(f"    WARN {lib['game_version_note']}")
    for bat in result["launchers"]:
        print(f"  launcher {bat}")
    if not result["launchers"]:
        print("  no launcher written: pass --jdk")
    print(f"Rig doctor: {result['doctor']['status']}")
    for check in result["doctor"]["checks"]:
        print(f"  {check['status']:<5} {check['name']}: {check['detail']}")


def run_cli(args: argparse.Namespace) -> int:
    from bridgeforge.paths import data_root

    try:
        result = create_test_rig(args.name, args.core, into=args.into or data_root() / "In operation", libs_from=args.libs_from,
                                 libs=args.lib, deps_of=args.deps_of, jdk=args.jdk, copy_jdk=args.copy_jdk,
                                 fast_rendering=args.fast_rendering, heap_gb=args.heap_gb, write_baselines=args.write_baselines)
    except (RigCreateError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        _print(result)
    return 0

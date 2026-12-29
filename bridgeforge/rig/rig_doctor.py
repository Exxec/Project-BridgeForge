from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from pathlib import Path

from bridgeforge.boot_test import _is_link, _running_java_under
from bridgeforge.copy_drift import compare_copies
from bridgeforge.locks import who_locks
from bridgeforge.project_board import layout_findings
from bridgeforge.probe.probe_mod_build import RELEASE_RELATIVE
from bridgeforge.reference_rigs import verify_reference_rig_manifest
from bridgeforge.rig.prepatcher_namespace import check as prepatcher_namespace_check
from bridgeforge.scan.scanner import _base_game_version, _load_lenient_json_file
from bridgeforge.zipsafe import MAX_CLASS_BYTES, read_limited

TARGET_BASE_GAME_VERSION = "0.98a"
DEFAULT_BASELINE_RELATIVE = Path("bridgeforge-state") / "real-saves-baseline.json"

# Working copies are found by the project layout (In operation/README.md), keyed by the mod id in
# each copy's mod_info.json -- never by a hand-kept list:
#   In operation/<Mod>/working/      the one copy BridgeForge edits (wins when a mod is in both places)
#   Done/<Mod>/<release folder>/     a finished mod's released copy
# Folders starting with "_" (the rigs, _attic) and the per-mod original/, scratch/, reports/,
# builds/ and workspace/ folders are never working copies.
NON_WORKING_FOLDER_NAMES = {"original", "scratch", "reports", "builds", "workspace"}


def _repo_root() -> Path:
    """The data root: In operation/, the saves and core baselines (`paths.data_root`, 96.5 A2).

    A separate function (rather than inlining this in rig_doctor()) so tests can monkeypatch it to
    point at a throwaway fixture tree instead of the real repo.
    """
    from bridgeforge.paths import data_root

    return data_root()


def _checkout_root() -> Path:
    """The source tree, where the probe's release copy is built (`paths.checkout_root`). Patchable like _repo_root."""
    from bridgeforge.paths import checkout_root

    return checkout_root()


def _declared_id(folder: Path) -> str | None:
    info = _load_lenient_json_file(folder / "mod_info.json") if (folder / "mod_info.json").is_file() else None
    mod_id = info.get("id") if isinstance(info, dict) else None
    return mod_id if isinstance(mod_id, str) and mod_id else None


def default_working_copies(repo_root: Path) -> dict[str, Path]:
    """Discover working copies by the layout convention (see NON_WORKING_FOLDER_NAMES above)."""
    repo_root = Path(repo_root)
    found: dict[str, Path] = {}
    for area in ("In operation", "Done"):  # In operation first: a mod under re-test beats its release
        base = repo_root / area
        if not base.is_dir():
            continue
        for mod_folder in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_")):
            if area == "In operation":
                candidates = [mod_folder / "working"]
            else:
                candidates = sorted(p for p in mod_folder.iterdir() if p.is_dir() and p.name not in NON_WORKING_FOLDER_NAMES)
            for candidate in candidates:
                mod_id = _declared_id(candidate) if candidate.is_dir() else None
                if mod_id and mod_id not in found:
                    found[mod_id] = candidate
    return found


def _check(name: str, status: str, detail: str) -> dict[str, object]:
    return {"name": name, "status": status, "detail": detail}


def _mods_by_id(mods_dir: Path) -> dict[str, Path]:
    """Map declared mod id -> its folder under mods_dir, reading mod_info.json leniently.

    iterdir()/is_dir() follow NTFS junctions/symlinks the same as a plain directory, so a rig mod
    folder that is itself a link (e.g. Flu-X's rig folder) is included like any other.
    """
    by_id: dict[str, Path] = {}
    if not mods_dir.is_dir():
        return by_id
    for child in sorted(p for p in mods_dir.iterdir() if p.is_dir()):
        info = _load_lenient_json_file(child / "mod_info.json")
        if isinstance(info, dict):
            mod_id = info.get("id")
            if isinstance(mod_id, str) and mod_id:
                by_id.setdefault(mod_id, child)
    return by_id


def _check_isolation(runtime_dir: Path) -> dict[str, object]:
    core_path = runtime_dir / "starsector-core"
    if _is_link(core_path):
        return _check("isolation", "PASS", f"{core_path} is a junction/symlink.")
    return _check(
        "isolation",
        "FAIL",
        f"{core_path} is not a junction/symlink; this rig is not isolated from a real Starsector install.",
    )


def _check_game_not_running(runtime_dir: Path) -> dict[str, object]:
    running = _running_java_under(runtime_dir)
    if not running:
        return _check("game_not_running", "PASS", "No java.exe process is running under this rig.")
    pids = ", ".join(str(item.get("pid")) for item in running)
    return _check(
        "game_not_running",
        "WARN",
        f"java.exe already running under {runtime_dir} (pid {pids}). Stop it before launching a new test.",
    )


def _check_path_locks(runtime_dir: Path) -> dict[str, object]:
    result = who_locks(runtime_dir)
    processes = result["processes"]
    if processes:
        detail = "; ".join(f"pid {p['pid']} {p['name']} ({', '.join(p['sources'])})" for p in processes)
        return _check("path_locks", "WARN", detail + ". Review with who-locks; no process stopped.")
    unavailable = any("psutil unavailable" in str(item) for item in result["limitations"])
    return _check("path_locks", "SKIPPED" if unavailable else "PASS", "No process found. Limited visibility: " + "; ".join(result["limitations"]))


UNLOCK_COMMAND = r"tools\unlock-workspaces.ps1 -Apply"


def locked_workspaces(queue: Path) -> list[str]:
    """Names of folders directly under `queue` (In operation/) that this session cannot list. Twice (2026-10-05, 2026-10-06) workspaces
    ended up with their permissions stripped to SYSTEM and Administrators, and every board-wide command stopped with 'Access is
    denied' (ROADMAP 60e); the cause is still unknown."""
    import os

    denied = []
    try:
        entries = sorted(os.scandir(queue), key=lambda entry: entry.name)
    except OSError:
        return denied
    for entry in entries:
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
            with os.scandir(entry.path) as inside:
                for _ in inside:
                    break
        except PermissionError:
            denied.append(entry.name)
        except OSError:
            continue
    return denied


def _check_workspace_access(repo_root: Path) -> dict[str, object]:
    queue = Path(repo_root) / "In operation"
    if not queue.is_dir():
        return _check("workspace_access", "SKIPPED", f"{queue} does not exist.")
    denied = locked_workspaces(queue)
    if not denied:
        return _check("workspace_access", "PASS", "Every workspace under In operation/ can be listed by this session.")
    shown = ", ".join(denied[:12]) + (f" and {len(denied) - 12} more" if len(denied) > 12 else "")
    return _check("workspace_access", "WARN", f"{len(denied)} workspace(s) under In operation/ deny access to this session ({shown}). "
                  f"From an Administrator PowerShell run: {UNLOCK_COMMAND} (without -Apply it only lists them).")


def _check_layout(repo_root: Path, working_copies: dict[str, Path]) -> dict[str, object]:
    try:
        findings = layout_findings(repo_root, working_copies)
    except (ValueError, OSError) as exc:
        return _check("project_layout", "WARN", str(exc))
    return _check("project_layout", "WARN" if findings else "PASS", "; ".join(
        f"{item['code']}: {item['path']}" for item in findings) or "No convention-layout strays found.")


def _check_probe_installed(runtime_dir: Path, repo_root: Path) -> dict[str, object]:
    release_dir = repo_root / RELEASE_RELATIVE
    rig_probe_dir = runtime_dir / "mods" / "bridgeforge-probe"
    fix_hint = f"probe-config <probe mod_dir> --runtime {runtime_dir} --install"
    if not release_dir.is_dir():
        return _check(
            "probe_installed",
            "FAIL",
            f"Repo probe release copy not found at {release_dir}. Run build-probe-mod --install-release first.",
        )
    if not rig_probe_dir.is_dir():
        return _check(
            "probe_installed",
            "WARN",
            f"Probe is not installed in the rig at {rig_probe_dir}. Fix: {fix_hint}",
        )
    result = compare_copies(release_dir, rig_probe_dir)
    if result["status"] == "PASS":
        return _check("probe_installed", "PASS", "Rig probe copy matches the repo release copy.")
    return _check(
        "probe_installed",
        "WARN",
        f"Rig probe copy has drifted from the repo release copy (drift_count={result['drift_count']}). Fix: {fix_hint}",
    )


def _check_enabled_mods_resolve(runtime_dir: Path, target_base_game_version: str = TARGET_BASE_GAME_VERSION) -> dict[str, object]:
    mods_dir = runtime_dir / "mods"
    enabled_path = mods_dir / "enabled_mods.json"
    if not enabled_path.is_file():
        # A freshly registered reference rig (P10) has no mods enabled yet, so this file
        # legitimately does not exist - that is not a configuration problem (found 2026-09-20/21
        # registering Rebal's 0.9a reference rig, ROADMAP P14 item 22). Only treat the missing file
        # as a real FAIL when the mods folder actually holds mod workspaces with nothing declaring
        # them enabled, which is the situation this check exists to catch.
        if not (mods_dir.is_dir() and _mods_by_id(mods_dir)):
            return _check(
                "enabled_mods_resolve",
                "PASS",
                f"{enabled_path} not found, but {mods_dir} holds no mod workspaces either - a fresh "
                "install/reference rig with nothing enabled yet, not a configuration problem.",
            )
        return _check("enabled_mods_resolve", "FAIL", f"{enabled_path} not found.")
    data = _load_lenient_json_file(enabled_path)
    enabled = data.get("enabledMods") if isinstance(data, dict) else None
    if not isinstance(enabled, list):
        return _check(
            "enabled_mods_resolve",
            "FAIL",
            f"{enabled_path} did not parse to an object with an 'enabledMods' list.",
        )
    enabled_ids = [str(item) for item in enabled]
    enabled_set = set(enabled_ids)
    by_id = _mods_by_id(mods_dir)

    unresolved: list[str] = []
    dep_warnings: list[str] = []
    version_warnings: list[str] = []
    for mod_id in enabled_ids:
        folder = by_id.get(mod_id)
        if folder is None:
            unresolved.append(mod_id)
            continue
        info = _load_lenient_json_file(folder / "mod_info.json")
        if not isinstance(info, dict):
            continue
        dependencies = info.get("dependencies")
        if isinstance(dependencies, list):
            for dependency in dependencies:
                dep_id = dependency.get("id") if isinstance(dependency, dict) else None
                if isinstance(dep_id, str) and dep_id and dep_id not in enabled_set:
                    dep_warnings.append(f"{mod_id} depends on {dep_id} (not enabled)")
        game_version = info.get("gameVersion") or info.get("game_version")
        if isinstance(game_version, str) and game_version.strip():
            if _base_game_version(game_version) != target_base_game_version:
                version_warnings.append(f"{mod_id} declares gameVersion {game_version}")

    if unresolved:
        status = "FAIL"
    elif dep_warnings or version_warnings:
        status = "WARN"
    else:
        status = "PASS"

    parts: list[str] = []
    if unresolved:
        parts.append("Unresolved enabled id(s) with no matching mods/ folder: " + ", ".join(sorted(unresolved)))
    if dep_warnings:
        parts.append("Dependencies not enabled: " + "; ".join(dep_warnings))
    if version_warnings:
        parts.append(f"gameVersion base differs from {target_base_game_version}: " + "; ".join(version_warnings))
    if not parts:
        parts.append(f"All {len(enabled_ids)} enabled mod id(s) resolve; dependencies enabled; gameVersion matches {target_base_game_version}.")
    return _check("enabled_mods_resolve", status, " | ".join(parts))


def _check_revenantlib_contract(runtime_dir: Path) -> dict[str, object]:
    """The rig's RevenantLib must still provide every bf.* method the removed-api-call fixer emits."""
    from bridgeforge.revenantlib_contract import RevenantLibCheckError, check_revenantlib

    folder = _mods_by_id(runtime_dir / "mods").get("revenantlib")
    if folder is None:
        return _check("revenantlib_contract", "PASS", "RevenantLib is not installed in this rig; nothing to check.")
    try:
        result = check_revenantlib(folder)
    except (RevenantLibCheckError, OSError, zipfile.BadZipFile) as exc:
        return _check("revenantlib_contract", "FAIL", f"{folder}: {exc}")
    problems = [f"{entry['call']}: {entry['detail']}" for entry in result["contract"] if entry["status"] != "PASS"]
    stale = result["jar_vs_source"]
    problems += [f"{name}.java has no compiled class in the jar" for name in stale["sources_without_class"]]
    problems += [f"{name} in the jar has no source" for name in stale["classes_without_source"]]
    if problems:
        return _check("revenantlib_contract", "FAIL", f"{folder}: " + "; ".join(problems)
                      + " -- mods rewritten by `fix --finding removed-api-call` would fail to load; rebuild or reinstall RevenantLib.")
    return _check("revenantlib_contract", "PASS", f"{folder}: all {len(result['contract'])} bf.* methods the fixers call are present.")


def copies_to_compare(mods_dir: Path, copies: dict[str, Path], all_mods: bool) -> tuple[dict[str, Path], int]:
    """(the working copies of the mods a run would load, how many mods in the rig are left out as not enabled).

    On 2026-12-29 the rig held 268 mods with a working copy, about 75,000 files a side, and hashing them all ran past the five minutes
    `post_run.py` gives rig-doctor (129.9). Only an enabled mod can change a run, and an install syncs what it enables. A list that
    cannot be read leaves nothing out."""
    installed = _mods_by_id(mods_dir) if mods_dir.is_dir() else {}
    here = {mod_id: path for mod_id, path in copies.items() if mod_id in installed}
    data = _load_lenient_json_file(mods_dir / "enabled_mods.json") if (mods_dir / "enabled_mods.json").is_file() else None
    enabled = data.get("enabledMods") if isinstance(data, dict) else None
    if all_mods or not isinstance(enabled, list):
        return here, 0
    chosen = {mod_id: path for mod_id, path in here.items() if mod_id in {str(item) for item in enabled}}
    return chosen, len(here) - len(chosen)


def _check_working_copy_drift(runtime_dir: Path, working_copies: dict[str, Path]) -> dict[str, object]:
    if not working_copies:
        return _check("working_copy_drift", "SKIPPED", "No working_copies provided.")
    mods_dir = runtime_dir / "mods"
    by_id = _mods_by_id(mods_dir)
    status = "PASS"
    lines: list[str] = []
    for mod_id, working_dir in sorted(working_copies.items()):
        working_dir = Path(working_dir)
        rig_folder = by_id.get(mod_id)
        if rig_folder is None:
            status = "FAIL"
            lines.append(f"{mod_id}: no rig mods/ folder declares this id")
            continue
        try:
            same_folder = rig_folder.resolve() == working_dir.expanduser().resolve()
        except OSError:
            same_folder = False
        if same_folder:
            lines.append(f"{mod_id}: PASS (rig folder is a link to the working copy, same folder)")
            continue
        result = compare_copies(working_dir, rig_folder)
        if result["status"] == "PASS":
            lines.append(f"{mod_id}: PASS (no drift)")
            continue
        if status == "PASS":
            status = "WARN"
        lines.append(
            f"{mod_id}: WARN drift_count={result['drift_count']}. "
            f"Fix: prepare-test {working_dir} {rig_folder} --sync"
        )
    return _check("working_copy_drift", status, "; ".join(lines))


def _list_saves(saves_dir: Path) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for path in sorted(saves_dir.rglob("*")):
        if not path.is_file():
            continue
        stat = path.stat()
        entries.append({"path": path.relative_to(saves_dir).as_posix(), "size": stat.st_size, "mtime": stat.st_mtime})
    return entries


def _same_folder(first: Path, second: Path) -> bool:
    return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())


def _check_real_install_saves_untouched(
    repo_root: Path,
    real_install: Path | None,
    saves_baseline: Path | None,
    write_saves_baseline: bool,
) -> dict[str, object]:
    if real_install is None:
        return _check("real_install_saves_untouched", "SKIPPED", "No real_install provided.")
    real_install = Path(real_install)
    saves_dir = real_install / "saves"
    baseline_path = Path(saves_baseline) if saves_baseline is not None else repo_root / DEFAULT_BASELINE_RELATIVE
    if not saves_dir.is_dir():
        return _check("real_install_saves_untouched", "WARN", f"{saves_dir} does not exist (nothing to compare).")

    current = _list_saves(saves_dir)

    if write_saves_baseline:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps({"saves_dir": str(saves_dir), "entries": current}, indent=2),
            encoding="utf-8",
        )
        return _check(
            "real_install_saves_untouched",
            "PASS",
            f"Baseline written to {baseline_path} ({len(current)} file(s)).",
        )

    if not baseline_path.is_file():
        return _check(
            "real_install_saves_untouched",
            "SKIPPED",
            f"No baseline found at {baseline_path}. Run rig_doctor once with write_saves_baseline=True "
            "(the only write this module ever makes) to record the current real-install saves, then rerun to compare.",
        )

    try:
        baseline_data = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _check("real_install_saves_untouched", "FAIL", f"Baseline at {baseline_path} could not be read: {exc}")

    recorded_dir = baseline_data.get("saves_dir")
    if recorded_dir and not _same_folder(Path(recorded_dir), saves_dir):  # 106.2: rigs of one machine link to different installs
        return _check("real_install_saves_untouched", "SKIPPED", f"The baseline at {baseline_path} is of {recorded_dir}, not {saves_dir}: "
                      "nothing was compared. Give this install its own with --saves-baseline FILE --write-saves-baseline.")

    baseline_entries = {entry["path"]: entry for entry in baseline_data.get("entries", []) if isinstance(entry, dict) and "path" in entry}
    current_entries = {entry["path"]: entry for entry in current}

    added = sorted(set(current_entries) - set(baseline_entries))
    removed = sorted(set(baseline_entries) - set(current_entries))
    changed = sorted(
        path
        for path in (set(current_entries) & set(baseline_entries))
        if current_entries[path]["size"] != baseline_entries[path]["size"]
        or current_entries[path]["mtime"] != baseline_entries[path]["mtime"]
    )

    if added or changed:
        return _check(
            "real_install_saves_untouched",
            "FAIL",
            f"Real install saves changed since the baseline at {baseline_path} "
            f"(isolation may have broken): added={added}, changed={changed}, removed={removed}.",
        )

    detail = f"Real install saves match the baseline at {baseline_path} ({len(current_entries)} file(s)); nothing added or changed."
    if removed:
        detail += f" Note: {len(removed)} file(s) removed since baseline (not treated as a failure): {removed}."
    return _check("real_install_saves_untouched", "PASS", detail)


DEFAULT_CORE_BASELINE_RELATIVE = Path("bridgeforge-state") / "rig-core-baseline.json"


def _core_files(core: Path) -> list[Path]:
    """The files that decide what game a rig runs: every starsector-core jar and the core settings.json."""
    files = sorted(p for p in core.glob("*.jar") if p.is_file())
    settings = core / "data" / "config" / "settings.json"
    return files + ([settings] if settings.is_file() else [])


_BUILD_PATTERN = re.compile(rb"\d+\.\d+(?:\.\d+)?a-RC\d+")


def core_build(core: Path) -> str | None:
    """The game build a core is, e.g. "0.98a-RC8": the version constant in starfarer_obf.jar's
    StarfarerLauncher.class (read 2026-10-04; the jar manifests carry no version)."""
    try:
        with zipfile.ZipFile(Path(core) / "starfarer_obf.jar") as jar:
            data = read_limited(jar, "com/fs/starfarer/StarfarerLauncher.class", MAX_CLASS_BYTES)
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    match = _BUILD_PATTERN.search(data)
    return match.group().decode() if match else None


def rig_base_game_version(runtime_dir: Path) -> str:
    """The base version a rig's launcher accepts ("0.98.5a" for 0.98.5a-RC7), from its core's own build; else
    TARGET_BASE_GAME_VERSION. The fixed "0.98a" warned about every mod revived to 0.98.5a on the 0.98.5a rig (96.3,
    96.5 A8)."""
    build = core_build(Path(runtime_dir) / "starsector-core")
    return _base_game_version(build) if build else TARGET_BASE_GAME_VERSION


def build_against_target(rig: Path, state: Path | None = None) -> tuple[str | None, str | None]:
    """(the build the rig's core reports, the current target's build); None for one that is not known."""
    from bridgeforge.targets import load_target, state_dir

    target = load_target(state or state_dir())
    return core_build(Path(rig) / "starsector-core"), target["build"] if target else None


def _check_rig_build(runtime_dir: Path) -> dict[str, object]:
    """Test1's `_rig` pointed at RC8 while the target was 0.98.5a, and a folder named RC3 was believed to be RC7 (93.4, 92.40)."""
    from bridgeforge.targets import TargetError

    try:
        build, target = build_against_target(runtime_dir)
    except TargetError as exc:
        return _check("rig_build", "WARN", str(exc))
    if build is None or target is None:
        return _check("rig_build", "SKIPPED", f"core {build or 'names no build'}; target {target or 'not set'}")
    if build != target:
        return _check("rig_build", "WARN", f"the core is {build}, the target {target}: runs here need --other-build REASON")
    return _check("rig_build", "PASS", f"the core is {build}, the target")


def _check_core_integrity(runtime_dir: Path, repo_root: Path, core_baseline: Path | None, write_core_baseline: bool) -> dict[str, object]:
    """The rig's starsector-core still hashes the same as when the baseline was recorded (ROADMAP 35.11, from SPW's
    core_integrity, 2026-10-04): "the rig matches vanilla RC8" is checked, not assumed. Hashing alone never claims a
    modification without a baseline; record one from a known-good install with write_core_baseline."""
    import hashlib

    name = "core_integrity"
    core = runtime_dir / "starsector-core"
    if not core.is_dir():
        return _check(name, "SKIPPED", f"{core} does not exist.")
    baseline_path = Path(core_baseline) if core_baseline is not None else repo_root / DEFAULT_CORE_BASELINE_RELATIVE
    current = {}
    for path in _core_files(core):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        current[path.relative_to(core).as_posix()] = digest.hexdigest()
    build = core_build(core)
    if write_core_baseline:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps({"core": str(core.resolve()), "build": build, "sha256": current}, indent=2) + "\n", encoding="utf-8")
        return _check(name, "PASS", f"Core baseline for {build or 'an unknown build'} written to {baseline_path} ({len(current)} file(s)).")
    if not baseline_path.is_file():
        return _check(name, "SKIPPED", f"No core baseline at {baseline_path}; record one with --write-core-baseline on a known-good RC8 install.")
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _check(name, "FAIL", f"Core baseline at {baseline_path} could not be read: {exc}")
    recorded = baseline.get("sha256") or {}
    if baseline.get("build") and build and build != baseline["build"]:
        # A new game release is a different build, not drift: say so, and ask for a baseline of that build.
        return _check(name, "FAIL", f"The rig runs {build} but the baseline records {baseline['build']}; record a baseline for {build} (--write-core-baseline).")
    changed = sorted(f for f in recorded if f in current and current[f] != recorded[f])
    missing = sorted(set(recorded) - set(current))
    added = sorted(set(current) - set(recorded))
    if changed or missing:
        return _check(name, "FAIL", f"starsector-core differs from the baseline at {baseline_path}: changed={changed}, missing={missing}, added={added}.")
    detail = f"starsector-core matches the baseline ({len(recorded)} file(s))."
    if added:
        return _check(name, "WARN", detail + f" New since the baseline: {added}.")
    return _check(name, "PASS", detail)


def _long_paths_enabled() -> bool | None:
    """Windows `LongPathsEnabled`; None where the question does not apply (not Windows) or the key cannot be read."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return bool(winreg.QueryValueEx(key, "LongPathsEnabled")[0])
    except OSError:
        return None


def _check_launcher_prefs() -> dict[str, object]:
    """What an unattended run needs from this Windows user's Java preferences (ROADMAP-3 item 93.28). With no licence key
    neither the launcher nor a direct start can begin a game: group 1's smoke on Test1 waited 240 s at the launcher (93.20).
    With no stored controls the first start shows "Key configuration options have changed" over the main menu. The licence
    key is only checked for presence, never read."""
    from bridgeforge.rig import rig_prefs

    key, controls = rig_prefs.has_pref(rig_prefs.LICENCE_KEY), rig_prefs.has_pref(rig_prefs.CONTROLS_VERSION)
    if key is None:
        return _check("launcher_prefs", "SKIPPED", "Not Windows: the launcher's Java preferences are not read here.")
    if not key:
        return _check("launcher_prefs", "FAIL", "No licence key is stored for this Windows user (Java preference `serial`): "
                      "neither the launcher nor a direct start can begin a game. The owner enters it in the launcher once.")
    notes = [] if controls else ["No game controls are stored: the first start shows \"Key configuration options have changed\" "
                                 "over the main menu until Ok is pressed."]
    if rig_prefs.read_prefs((rig_prefs.CAN_SKIP_TUTORIAL,)).get(rig_prefs.CAN_SKIP_TUTORIAL) != "true":
        notes.append("canSkipTutorial is not set (no game started here yet); live runs pin it for the run and restore it.")
    return _check("launcher_prefs", "WARN" if not controls else "PASS",
                  " ".join(notes) or "Licence key present; controls stored; canSkipTutorial set.")


def _check_environment(runtime_dir: Path, repo_root: Path, long_paths: bool | None = None) -> dict[str, object]:
    """ROADMAP 70 H4: long paths and non-ASCII path hazards (the translator needs ASCII paths; deep mod trees pass 260 characters)."""
    name = "environment"
    problems = []
    long_paths = _long_paths_enabled() if long_paths is None else long_paths
    if long_paths is False:
        problems.append("Windows LongPathsEnabled is off: deep mod trees can pass 260 characters and fail to copy or delete")
    hazards = [str(path) for path in (runtime_dir, repo_root) if not str(path).isascii()]
    if hazards:
        problems.append(f"non-ASCII characters in {hazards}: the translator needs ASCII paths")
    if problems:
        return _check(name, "WARN", "; ".join(problems) + ".")
    return _check(name, "PASS", "Long paths are enabled (or not applicable) and the rig and repository paths are ASCII.")


def rig_doctor(
    runtime_dir: Path,
    *,
    working_copies: dict[str, Path] | None = None,
    real_install: Path | None = None,
    saves_baseline: Path | None = None,
    write_saves_baseline: bool = False,
    reference_manifest: Path | None = None,
    core_baseline: Path | None = None,
    write_core_baseline: bool = False,
) -> dict[str, object]:
    """Read-only pre-flight checks for a Starsector test rig; the only write is the opt-in saves baseline.

    Never touches the real install except (optionally, read-only) to list <real_install>/saves, and
    never launches Starsector.
    """
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    repo_root = _repo_root()

    if reference_manifest is not None:
        reference = verify_reference_rig_manifest(reference_manifest)
        registered_runtime = Path(str(reference["runtime_dir"])).resolve()
        if registered_runtime != runtime_dir:
            raise ValueError(f"runtime {runtime_dir} does not match reference-rig manifest install {registered_runtime}")
        target_base = _base_game_version(str(reference["game_version"]))
        checks = list(reference["checks"])
        checks.extend([
            _check("reference_isolation", "PASS", "Registered as an operator-selected dedicated historical install; this assertion is not independently provable."),
            _check_game_not_running(runtime_dir),
            _check_path_locks(runtime_dir),
            _check("probe_installed", "SKIPPED", "The RC8 probe is unsupported on historical reference rigs; use save-baseline."),
            _check_enabled_mods_resolve(runtime_dir, target_base),
            _check_working_copy_drift(runtime_dir, working_copies or {}),
            _check_real_install_saves_untouched(repo_root, real_install, saves_baseline, write_saves_baseline),
        ])
    else:
        checks = [
            _check_isolation(runtime_dir),
            _check_game_not_running(runtime_dir),
            _check_path_locks(runtime_dir),
            _check_probe_installed(runtime_dir, _checkout_root()),
            _check_enabled_mods_resolve(runtime_dir, rig_base_game_version(runtime_dir)),
            _check_revenantlib_contract(runtime_dir),
            _check_working_copy_drift(runtime_dir, working_copies or {}),
            _check_real_install_saves_untouched(repo_root, real_install, saves_baseline, write_saves_baseline),
            _check_rig_build(runtime_dir),
            _check_core_integrity(runtime_dir, repo_root, core_baseline, write_core_baseline),
            _check_launcher_prefs(),
            prepatcher_namespace_check(runtime_dir),  # the table the Prepatcher agent will load fits this core (98.17)
        ]

    checks.append(_check_environment(runtime_dir, repo_root))
    checks.append(_check_layout(repo_root, working_copies or {}))
    checks.append(_check_workspace_access(repo_root))
    if any(item["status"] == "FAIL" for item in checks):
        overall = "FAIL"
    elif any(item["status"] == "WARN" for item in checks):
        overall = "WARN"
    else:
        overall = "PASS"

    return {
        "schema_version": 1,
        "mode": "RIG_DOCTOR",
        "runtime_dir": str(runtime_dir),
        "reference_manifest": str(Path(reference_manifest).resolve()) if reference_manifest is not None else None,
        "status": overall,
        "checks": checks,
    }

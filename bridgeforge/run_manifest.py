"""Pre-launch run manifests and the one evidence evaluator for live acceptance (ROADMAP item 75 R1).

A log plus today's hash of the working files does not prove the run used those bytes. Before a run starts, `prepare_run` records
a versioned manifest in `<rig>/logs/<run id>.manifest.json`: the rig identity, the exact enabled mods with versions and hashes of the
files STAGED in the rig (dependencies included), the candidate hashes they must equal, runtime configuration hashes (enabled list,
probe config, launcher files) kept apart from shipped-file hashes, the log path, and the milestones the scenario must show. The rig
is owned by the run until `release_run`, which re-hashes the staged files and writes `<run id>.completed.json`; BridgeForge's own
staging commands (`rig-up`, `probe-group install`) refuse while a run owns the rig.

`evaluate_run` is the evaluator both `probe-group record --accept` and `accept` use. It compares the manifest with the rig and the
working copies now (a pre/post comparison: it detects drift, it does not claim tamper-proof execution) and with the log, and
checks the scenario's expected milestones per target. It never invents a manifest: a run without one stays provenance UNKNOWN.

File-set algorithm: `copy_drift._collect` (every root file and top-level folder except tool/build folders) with
`live_trust.shipped_hash`; the algorithm name is pinned in the manifest and a different one is refused.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .boot_test import _is_link
from .manifest_echo import echo_state, write_run_file
from .safeio import atomic_write_json
from bridgeforge.save.save_fingerprint import parse_fingerprint
from bridgeforge.file_hash import cached_hashes, sha256_many
from bridgeforge.file_hash import sha256_file as _sha256_file  # 96.5 A10

MANIFEST_VERSION = 1
FILESET_ALGORITHM = "copy_drift.collect+sha256/1"
MANIFEST_SUFFIX = ".manifest.json"
COMPLETED_SUFFIX = ".completed.json"
OWNER_FILE = "run_owner.json"
RIG_STATE_FILE = "rig_up_state.json"
# ROADMAP-3 95.5 / 93.27: digests of staged and candidate files, reused across prepare, release and evaluate while a file's
# size and modification time are unchanged. Only a speed-up: a missing or unreadable cache means every file is hashed.
HASH_CACHE_FILE = "rig_hash_cache.json"
CONFIG_RELATIVE = Path("saves") / "common" / "bf_probe_config.data"
MILESTONES = ("main_menu", "campaign_load", "save", "content_ids", "combat", "reload_after_save", "campaign_checks")
# What a kind of run can show at all: a smoke boot passes its boot scenario but never a campaign, combat or save requirement.
KIND_CAPABILITY = {
    "boot": {"main_menu"},
    "campaign": {"main_menu", "campaign_load", "save", "content_ids", "campaign_checks"},
    "live": set(MILESTONES),
}
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_CONTENT_IDS = re.compile(r"BF-PROBE\|[^|]*\|content-ids\|[^|]*\|all-content\|")
# 106.2: a battle that was fought, start and end. `combat-round` is written when the game defines the mission, before any battle
# (and again after each one), so a run stuck on the mission list read as having shown combat.
_COMBAT = re.compile(r"BF-PROBE\|[^|]*\|probe\|INFO\|combat\|START.*?BF-PROBE\|[^|]*\|probe\|INFO\|combat\|END", re.DOTALL)
# A quoted command is java*.exe, or (a POSIX launcher) a path whose last part is exactly java/javaw; the Ubuntu CI fixtures
# bind <jdk>/bin/java, which the .exe-only pattern never matched, so every bound case refused there (2026-10-26).
_JAVA_EXE = re.compile(r'"([^"\r\n]*java\w*\.exe|[^"\r\n]*[\\/]javaw?)"|(?<!\S)([^\s"\']*java\w*\.exe)(?=\s|$)', re.IGNORECASE)
_JAVA_VERSION = re.compile(r'\bJAVA_VERSION\s*=\s*"([^"]+)"')
_JAVA_VERSION_OUTPUT = re.compile(r'\bversion\s+"([^"]+)"', re.IGNORECASE)
EPOCH_SLACK_SECONDS = 2.0


class ManifestError(ValueError):
    """A manifest cannot be prepared, read or trusted."""



# Folders a mod writes into while the game runs: output, not staged input, so they stay out of that mod's staged hash.
# Keyed by mod_info id. ROADMAP-3 93.41: StarsectorPrepatcher's agent writes logs/prepatcher.log during the run, so
# SR5-LIVE-0985a-20261117 (Bultach, PASS) read "staged files of starsector_prepatcher changed since launch" and stayed UNBOUND.
# 93.60: GraphicsLib (shaderLib) writes generated normal maps into its own cache/ while the game runs: P962NC-LIVE-0985a-20261119
# (Neutrino Corporation, PASS) wrote 182 files there, all under cache/, and read "staged files of shaderLib changed since launch".
RUNTIME_OUTPUT_DIRS = {"starsector_prepatcher": ("logs",), "shaderLib": ("cache",)}


def core_identity(core: Path) -> dict:
    """{"build", "fingerprint"} of a starsector-core: the build its jar names and the hashes of its jars. The folder alone says neither:
    RC9 was installed over RC7 in one folder (106.3)."""
    from .game_version import core_game_version
    from .targets import core_fingerprint

    return {"build": core_game_version(core), "fingerprint": core_fingerprint(core)}


def _core_change(recorded: dict, now: dict) -> str | None:
    """"0.98.5a-RC9 -> 0.98.5a-RC10" when the jars differ, or None."""
    if recorded.get("fingerprint") == now["fingerprint"]:
        return None
    names = [str(identity.get("build") or "build not read") for identity in (recorded, now)]
    return " -> ".join(names) if names[0] != names[1] else f"{names[0]}, other jars"


def _rig_hash_cache(function):
    """Run `function(rig, ...)` inside the rig's hash cache (95.5)."""
    @functools.wraps(function)
    def wrapper(rig, *args, **kwargs):
        with cached_hashes(Path(rig).expanduser() / HASH_CACHE_FILE):
            return function(rig, *args, **kwargs)
    return wrapper


def _tree_hash(folder: Path) -> str:
    from bridgeforge.live.live_trust import _mod_info, shipped_files, shipped_hash

    try:
        skipped = RUNTIME_OUTPUT_DIRS.get(str(_mod_info(folder).get("id") or ""))
        if not skipped:
            return shipped_hash(folder)  # every other mod hashes exactly as before
        kept = {relative: path for relative, path in shipped_files(folder).items()
                if relative.split("/", 1)[0].lower() not in skipped}
        digests = sha256_many(list(kept.values()))  # 95.5: through a run's hash cache when one is open
        digest = hashlib.sha256()
        for relative, path in kept.items():
            digest.update(f"{relative}\0{digests[path]}\n".encode("utf-8"))
        return digest.hexdigest()
    except OSError as exc:
        raise ManifestError(f"cannot read {folder}: {exc}") from exc


def _canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def manifest_path(rig: Path, run_id: str) -> Path:
    return Path(rig) / "logs" / f"{run_id}{MANIFEST_SUFFIX}"


def check_run_id(run_id: str) -> str:
    if not _RUN_ID.match(run_id or ""):
        raise ManifestError(f"{run_id!r} is not a usable run id (letters, digits, dot, dash and underscore; at most 81 characters)")
    return run_id


# ---- rig ownership ----------------------------------------------------------------------------------------------

def rig_owner(rig: Path) -> dict | None:
    try:
        data = json.loads((Path(rig) / "logs" / OWNER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def refuse_if_owned(rig: Path, action: str) -> None:
    """BridgeForge staging commands call this: a run that has prepared its manifest owns the rig until it is released."""
    owner = rig_owner(rig)
    if owner:
        raise ManifestError(f"run {owner.get('run_id')} owns the rig (manifest {str(owner.get('manifest_id'))[:12]}); {action} refused. "
                            f"Finish it, or `bridgeforge run-manifest release {rig} {owner.get('run_id')}` if it died")


# ---- staging state shared by rig-up and probe-group install ------------------------------------------------------

def read_staging_state(rig: Path) -> dict:
    try:
        data = json.loads((Path(rig) / RIG_STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record_candidates(rig: Path, candidates: dict[str, Path]) -> None:
    """Remember which working copy each staged mod id came from (merged into rig_up_state.json), so the manifest can bind them."""
    state = read_staging_state(rig)
    state["candidates"] = {mod_id: {"working": str(Path(working).resolve()), "workspace": Path(working).resolve().parent.name}
                           for mod_id, working in candidates.items()}
    state.setdefault("schema_version", 1)
    atomic_write_json(Path(rig) / RIG_STATE_FILE, state)


# ---- the manifest -----------------------------------------------------------------------------------------------

def _enabled_ids(rig: Path) -> list[str]:
    path = Path(rig) / "mods" / "enabled_mods.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"cannot read {path}: {exc}") from exc
    ids = data.get("enabledMods") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids):
        raise ManifestError(f"{path} has no usable enabledMods list")
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ManifestError(f"enabled_mods.json lists {', '.join(duplicates)} more than once")
    return ids


def _rig_folders(rig: Path) -> dict[str, list[Path]]:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    found: dict[str, list[Path]] = {}
    mods = Path(rig) / "mods"
    for child in sorted(p for p in mods.iterdir() if p.is_dir()) if mods.is_dir() else []:
        info = _load_lenient_json_file(child / "mod_info.json") if (child / "mod_info.json").is_file() else None
        mod_id = info.get("id") if isinstance(info, dict) else None
        if isinstance(mod_id, str) and mod_id:
            found.setdefault(mod_id, []).append(child)
    return found


def _staged_entries(rig: Path, enabled: list[str]) -> list[dict]:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    folders = _rig_folders(rig)
    entries = []
    for mod_id in enabled:
        candidates = folders.get(mod_id, [])
        if not candidates:
            raise ManifestError(f"enabled mod {mod_id} is not installed in the rig")
        if len(candidates) > 1:
            raise ManifestError(f"enabled mod {mod_id} is installed in {len(candidates)} rig folders: {', '.join(c.name for c in candidates)}")
        info = _load_lenient_json_file(candidates[0] / "mod_info.json")
        entries.append({"id": mod_id, "version": str((info or {}).get("version") or ""), "folder": candidates[0].name,
                        "staged_sha256": _tree_hash(candidates[0])})
    return entries


def _launcher_files(rig: Path, launcher: Path | None) -> tuple[dict[str, str], str | None]:
    files: dict[str, str] = {}
    java = None
    names = [Path(launcher)] if launcher else []
    names += sorted(Path(rig).glob("*.vmparams"))
    for path in names:
        if path.is_file():
            files[path.name] = _sha256_file(path)
    if launcher and Path(launcher).is_file():
        from bridgeforge.env_check import expand_java, without_comments  # lazy: env_check brings in java_matrix

        text = Path(launcher).read_text(encoding="utf-8", errors="replace")
        found = _JAVA_EXE.search(without_comments(text))
        java = next((part for part in found.groups() if part), None) if found else None
        java = expand_java(java, Path(launcher), text) if java else None  # a launcher that travels with its rig (93.9)
    return files, java


def _resolve_java_executable(rig: Path, launcher: Path | None, java: str | None) -> Path | None:
    """Resolve the Java command selected by the launcher without searching for an unrelated installed JDK."""
    if not java:
        return None
    # A batch file may SET these variables/PATH differently from this Python process. Do not substitute the host JDK.
    if "%" in java or "$" in java:
        return None
    candidate = Path(java.strip())
    if candidate.parent == Path("."):
        return None
    candidates = [candidate] if candidate.is_absolute() else [Path(rig) / candidate]
    if launcher and not candidate.is_absolute():
        candidates.insert(0, Path(launcher).parent / candidate)
    for path in candidates:
        if path.is_file():
            return path.resolve()
    return None


def _java_version(rig: Path, launcher: Path | None, java: str | None) -> str | None:
    """Observe the selected JDK version from its release file or bounded `java -version`; never launch mod code."""
    executable = _resolve_java_executable(rig, launcher, java)
    if executable is None:
        return None
    release = executable.parent.parent / "release"
    try:
        match = _JAVA_VERSION.search(release.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        match = None
    if match:
        return match.group(1)
    try:
        result = subprocess.run([str(executable), "-version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    output = f"{result.stdout}\n{result.stderr}"
    match = _JAVA_VERSION_OUTPUT.search(output)
    return match.group(1) if match else None


def runtime_hashes(rig: Path, launcher: Path | None) -> dict:
    """Runtime configuration, hashed apart from the shipped files: the enabled list, the probe config and the launcher files."""
    rig = Path(rig)
    enabled = rig / "mods" / "enabled_mods.json"
    config = rig / CONFIG_RELATIVE
    files, java = _launcher_files(rig, launcher)
    # Which Prepatcher agent ran: the stock 0.18.9 jar crashed RC9 at start-up, the rig jar of 98.14 does not (98.17).
    agent = rig / "mods" / "StarsectorPrepatcher" / "agent" / "StarsectorPrepatcherAgent.jar"
    return {"enabled_mods_sha256": _sha256_file(enabled) if enabled.is_file() else None,
            "probe_config_sha256": _sha256_file(config) if config.is_file() else None,
            "launcher_files": files, "java_executable": java, "java_version": _java_version(rig, launcher, java),
            "prepatcher_agent_sha256": _sha256_file(agent) if agent.is_file() else None}


@_rig_hash_cache
def prepare_run(rig: Path, run_id: str, kind: str, *, targets: list[str], expected: list[str], scenario: str = "",
                candidates: dict[str, Path] | None = None, launcher: Path | None = None, core_baseline: Path | None = None) -> dict:
    """Write the pre-launch manifest and take ownership of the rig. Raises ManifestError (and writes nothing) when the rig is not an
    isolated one, another run owns it, an enabled id is duplicated, missing or unreadable, a target is not enabled, or the scenario
    expects a milestone this kind of run cannot show."""
    rig = Path(rig).expanduser().resolve()
    check_run_id(run_id)
    if kind not in KIND_CAPABILITY:
        raise ManifestError(f"unknown run kind {kind!r} (one of {', '.join(sorted(KIND_CAPABILITY))})")
    unknown = [m for m in expected if m not in MILESTONES]
    if unknown:
        raise ManifestError(f"unknown milestone(s) {', '.join(unknown)} (known: {', '.join(MILESTONES)})")
    beyond = [m for m in expected if m not in KIND_CAPABILITY[kind]]
    if beyond:
        raise ManifestError(f"a {kind} run cannot show {', '.join(beyond)}; use a campaign or live run for that requirement")
    if not _is_link(rig / "starsector-core"):
        raise ManifestError(f"{rig / 'starsector-core'} is not a junction/symlink: no manifest for a non-isolated rig")
    existing = manifest_path(rig, run_id)
    owner = rig_owner(rig)
    if owner and owner.get("run_id") != run_id:
        refuse_if_owned(rig, "a new run")
    enabled = _enabled_ids(rig)
    entries = _staged_entries(rig, enabled)
    by_id = {entry["id"]: entry for entry in entries}
    state_candidates = {k: Path(v["working"]) for k, v in (read_staging_state(rig).get("candidates") or {}).items() if isinstance(v, dict) and v.get("working")}
    bound = dict(candidates) if candidates is not None else state_candidates
    target_rows = {}
    for mod_id in targets:
        if mod_id not in by_id:
            raise ManifestError(f"target {mod_id} is not an enabled mod of the rig")
        if mod_id not in bound:
            raise ManifestError(f"target {mod_id} has no recorded candidate working copy (stage it with rig-up or probe-group install)")
        target_rows[mod_id] = {"candidate_sha256": _tree_hash(Path(bound[mod_id])), "working": str(Path(bound[mod_id]).resolve())}
    from .live.live_variants import staged_builds

    compared = {mod_id: name for mod_id, name in staged_builds(rig).items() if mod_id in by_id}
    log = rig / "logs" / f"{run_id}.stdout.log"
    body: dict[str, Any] = {"schema_version": MANIFEST_VERSION, "fileset_algorithm": FILESET_ALGORITHM, "run_id": run_id, "kind": kind,
            "scenario": scenario, "rig": str(rig), "rig_core": str((rig / "starsector-core").resolve()), "core": core_identity(rig / "starsector-core"),
            "enabled": entries, "targets": target_rows, "runtime": runtime_hashes(rig, launcher),
            "core_baseline_sha256": _sha256_file(core_baseline) if core_baseline and Path(core_baseline).is_file() else None,
            "expected_milestones": sorted(set(expected)), "log": str(log)}
    if compared:  # 88.4: evaluate_run refuses a run of builds staged only to be compared
        body["compared_builds"] = compared
    body["java_version"] = body["runtime"].get("java_version")
    manifest_id = hashlib.sha256(_canonical(body)).hexdigest()
    manifest = {**body, "manifest_id": manifest_id, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "created_epoch": time.time()}
    recorded_config = body["runtime"].get("probe_config_sha256")
    if existing.is_file():
        previous = read_manifest(rig, run_id)
        if previous["manifest_id"] != manifest_id:
            raise ManifestError(f"run id {run_id} already has a different manifest; use a new run id")
        if not run_config_path(rig, run_id).is_file():  # the same manifest id means the same config hash
            keep_run_config(rig, run_id, recorded_config)
        write_run_file(rig, run_id, manifest_id)
        return previous
    (rig / "logs").mkdir(parents=True, exist_ok=True)
    keep_run_config(rig, run_id, recorded_config)  # before the manifest: a run never has a manifest without its config copy
    atomic_write_json(existing, manifest)
    write_run_file(rig, run_id, manifest_id)  # the probe echoes this id as its first line
    atomic_write_json(rig / "logs" / OWNER_FILE, {"run_id": run_id, "manifest_id": manifest_id, "since": manifest["created_at"]})
    return manifest


RUN_CONFIG_SUFFIX = ".probe-config.data"


def run_config_path(rig: Path, run_id: str) -> Path:
    return Path(rig) / "logs" / f"{run_id}{RUN_CONFIG_SUFFIX}"


def keep_run_config(rig: Path, run_id: str, expected_sha256: str | None) -> Path | None:
    """A byte copy of the probe config the run starts with, beside its manifest (ROADMAP-3 93.29): `probe-group report` and
    `record` read this, not the rig's current config, which the next `install` replaces. `expected_sha256` is the hash the
    manifest records; a config that changed after it was hashed is refused rather than kept (review, 2026-11-27)."""
    from .safeio import atomic_write_bytes

    config = Path(rig) / CONFIG_RELATIVE
    if expected_sha256 is None or not config.is_file():
        return None
    data = config.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ManifestError(f"the probe config changed while run {run_id} was being prepared; prepare it again")
    return atomic_write_bytes(run_config_path(rig, run_id), data)


def run_inputs(rig: Path, run_id: str) -> dict:
    """What a past run started with, for judging it: {"config": the probe config's bytes, "source": where they came from,
    "enabled": the run's enabled mod ids from its manifest, or None without one}.

    The config is the run's own copy when its hash is the manifest's; for a run from before 93.29 (no copy), the rig's
    current config only while its hash is still the one recorded at launch. Without a manifest (a run from before the
    manifests, or a log from elsewhere) the current config, said so. A manifest that exists but cannot be trusted refuses,
    as does a run whose config is gone: 2026-11-17, group 3's report after `install 4` named Tania instead of KoC (93.29)."""
    rig = Path(rig)
    current = rig / CONFIG_RELATIVE
    try:
        absent = not manifest_path(rig, check_run_id(run_id)).is_file()
    except ManifestError:
        absent = True  # an id prepare_run refuses never had a manifest
    if absent:
        if not current.is_file():
            raise ManifestError(f"no manifest for run {run_id} and no probe config in the rig")
        return {"config": current.read_bytes(), "source": "the rig's current probe config (this run has no manifest)", "enabled": None}
    manifest = read_manifest(rig, run_id)  # one that exists but cannot be trusted refuses (ManifestError)
    enabled = [entry["id"] for entry in manifest.get("enabled") or [] if isinstance(entry, dict) and isinstance(entry.get("id"), str)]
    recorded = (manifest.get("runtime") or {}).get("probe_config_sha256")
    if recorded is None:
        raise ManifestError(f"run {run_id} started with no probe config in the rig: there is nothing to judge it by")
    kept = run_config_path(rig, run_id)
    if kept.is_file() and _sha256_file(kept) == recorded:
        return {"config": kept.read_bytes(), "source": f"the run's own copy ({kept.name})", "enabled": enabled}
    if current.is_file() and _sha256_file(current) == recorded:
        return {"config": current.read_bytes(), "source": "the rig's current probe config, unchanged since the run started",
                "enabled": enabled}
    raise ManifestError(f"the rig's probe config changed since run {run_id} started and no copy of the run's own was kept: "
                        "give that config with `probe-group report --config FILE`, re-install that group's config "
                        "(probe-group install N, with the options it ran with), or run it again")


def run_id_of_log(log: Path) -> str:
    """The run id a `<run id>.stdout.log` names (any case of the suffix); any other name is returned whole."""
    name = Path(log).name
    return name[:-len(".stdout.log")] if name.lower().endswith(".stdout.log") else name


def read_manifest(rig: Path, run_id: str) -> dict:
    """The manifest of a run. Raises ManifestError when it is missing, unreadable, of another version or algorithm."""
    path = manifest_path(rig, check_run_id(run_id))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"no readable manifest for run {run_id} at {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != MANIFEST_VERSION:
        raise ManifestError(f"{path} is not a version {MANIFEST_VERSION} manifest")
    if data.get("fileset_algorithm") != FILESET_ALGORITHM:
        raise ManifestError(f"{path} was hashed with {data.get('fileset_algorithm')!r}, not {FILESET_ALGORITHM!r}")
    body = {k: v for k, v in data.items() if k not in ("manifest_id", "created_at", "created_epoch")}
    if hashlib.sha256(_canonical(body)).hexdigest() != data.get("manifest_id"):
        raise ManifestError(f"{path} does not match its own manifest id (edited after it was written)")
    return data


@_rig_hash_cache
def staged_drift(rig: Path, manifest: dict, launcher: Path | None = None) -> list[str]:
    """What differs between the manifest and the rig now: staged mod hashes, the enabled list, runtime configuration."""
    rig = Path(rig)
    problems: list[str] = []
    try:
        now = {entry["id"]: entry for entry in _staged_entries(rig, _enabled_ids(rig))}
    except ManifestError as exc:
        return [str(exc)]
    # A manifest from before 106.3 has no core identity: evaluate_run says NOT_RECORDED, and nothing here can be compared.
    core_change = _core_change(manifest["core"], core_identity(rig / "starsector-core")) if manifest.get("core") else None
    if core_change:
        problems.append(f"the game core changed since launch ({core_change})")
    recorded = {entry["id"]: entry for entry in manifest["enabled"]}
    for mod_id in sorted(set(recorded) - set(now)):
        problems.append(f"{mod_id} was enabled at launch and is not now")
    for mod_id in sorted(set(now) - set(recorded)):
        problems.append(f"{mod_id} is enabled now and was not at launch")
    for mod_id in sorted(set(now) & set(recorded)):
        if now[mod_id]["staged_sha256"] != recorded[mod_id]["staged_sha256"]:
            problems.append(f"staged files of {mod_id} changed since launch")
    launcher_names = list((manifest["runtime"].get("launcher_files") or {}))
    chosen = launcher or (rig / launcher_names[0] if launcher_names else None)
    for key, value in runtime_hashes(rig, chosen).items():
        if key == "java_executable":
            continue
        if key not in manifest["runtime"]:
            # A key added after the manifest was written (prepatcher_agent_sha256, 98.17): an older run never recorded it, and
            # reading it as drift refused every such run's record (review, 2026-11-27). Current manifests always carry each key,
            # None when its file is absent, so a file that appears after launch is still drift.
            continue
        if value != manifest["runtime"].get(key):
            problems.append(f"runtime configuration {key} changed since launch")
    return problems


def release_run(rig: Path, run_id: str, launcher: Path | None = None) -> dict:
    """Run ended: re-hash the staged files (completion check), write <run id>.completed.json, and give the rig back."""
    rig = Path(rig).expanduser().resolve()
    manifest = read_manifest(rig, run_id)
    drift = staged_drift(rig, manifest, launcher)
    completed = {"schema_version": 1, "run_id": run_id, "manifest_id": manifest["manifest_id"], "drift": drift,
                 "completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "completed_epoch": time.time()}
    atomic_write_json(rig / "logs" / f"{run_id}{COMPLETED_SUFFIX}", completed)
    owner = rig_owner(rig)
    if owner and owner.get("run_id") == run_id:
        (rig / "logs" / OWNER_FILE).unlink(missing_ok=True)
    return completed


# ---- the evaluator ----------------------------------------------------------------------------------------------

def campaign_checks_observed(text: str) -> bool:
    """Observe ordered probe START/END, not save loading or merely startup references."""
    events = re.finditer(r"BF-PROBE\|[^|\r\n]+\|probe\|INFO\|campaign\|(START|END)(?=\s|$)", text, re.MULTILINE)
    started = False
    for event in events:
        if event.group(1) == 'START':
            started = True
        elif started:
            return True
    return False


def milestones_of(log: Path, mods_dir: Path | None) -> dict[str, bool]:
    from .log_triage import triage_log

    triage = triage_log(log, mods_dir=mods_dir) if mods_dir is not None else triage_log(log)
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    marks = triage["milestones"]
    fingerprint = parse_fingerprint(text)
    return {"main_menu": bool(marks["main_menu_reached"]), "campaign_load": bool(marks["campaign_loads"]),
            "save": bool(marks["finished_saving_count"]), "content_ids": bool(_CONTENT_IDS.search(text)),
            "combat": bool(_COMBAT.search(text)), "reload_after_save": bool(fingerprint and fingerprint["compare_observed"]),
            "campaign_checks": campaign_checks_observed(text)}


@_rig_hash_cache
def evaluate_run(rig: Path, manifest: dict | None, log: Path, *, member_verdicts: dict[str, str] | None = None,
                 mods_dir: Path | None = None, launcher: Path | None = None) -> dict:
    """The shared evidence evaluator. Status ACCEPTABLE only when, for the run as a whole, the manifest is intact, the log is this
    run's own and newer than the manifest, nothing staged or configured drifted (at completion and now), and the expected milestones
    show; and per target when its staged bytes equal its candidate (or add only the
    installer's probe mission row, 104.22), its candidate is unchanged now, and its verdict is PASS.
    A target failing alone is `ok: false` while the run's other targets keep theirs: an unrelated member's success is not enough."""
    rig = Path(rig).expanduser().resolve()
    if manifest is None:
        return {"schema_version": 1, "mode": "RUN_EVIDENCE", "status": "UNKNOWN_PROVENANCE", "run_id": None, "manifest_id": None,
                "problems": ["no pre-launch manifest: the run's inputs were not recorded before launch (provenance UNKNOWN)"], "members": {}}
    problems: list[str] = []
    log = Path(log).expanduser().resolve()
    if log != Path(manifest["log"]).resolve():
        problems.append(f"log {log} is not the manifest's run log {manifest['log']}")
    log_info: dict = {"path": str(log), "sha256": None, "size": 0}
    milestones: dict[str, bool] = {m: False for m in MILESTONES}
    fingerprint = None
    echo = "NOT_EVALUATED"
    if log.is_file():
        stat = log.stat()
        log_info.update(sha256=_sha256_file(log), size=stat.st_size)
        if stat.st_size == 0:
            problems.append("the run log is empty")
        if stat.st_mtime + EPOCH_SLACK_SECONDS < float(manifest.get("created_epoch") or 0):
            problems.append("the log is older than the manifest: not written by this run")
        milestones = milestones_of(log, mods_dir)
        fingerprint = parse_fingerprint(log.read_text(encoding="utf-8", errors="replace"))
        echo, echo_problem = echo_state(log.read_text(encoding="utf-8", errors="replace"), manifest["manifest_id"])
        if echo_problem:
            problems.append(echo_problem)
    else:
        problems.append(f"the run log {log} does not exist")
    for name in manifest["expected_milestones"]:
        if not milestones.get(name):
            problems.append(f"expected milestone {name} not observed in the log")
    completed_path = rig / "logs" / f"{manifest['run_id']}{COMPLETED_SUFFIX}"
    try:
        completed = json.loads(completed_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        completed = None
    if not isinstance(completed, dict) or completed.get("manifest_id") != manifest["manifest_id"]:
        problems.append("no completion record for this manifest (the run was not released, or the record is for another manifest)")
    elif completed.get("drift"):
        problems.append("staged inputs drifted during the run: " + "; ".join(completed["drift"][:5]))
    from .game_version import launched_build
    from .live.live_variants import refusal_for

    recorded, launched = (manifest.get("core") or {}).get("build"), launched_build(log)
    if recorded and launched and recorded != launched:
        problems.append(f"the log is of a game of build {launched}, the manifest of {recorded}")
    comparison = refusal_for(manifest.get("compared_builds"))
    if comparison:
        problems.append(comparison)
    problems.extend(f"now: {item}" for item in staged_drift(rig, manifest, launcher))
    staged = {entry["id"]: entry for entry in manifest["enabled"]}
    members: dict[str, dict] = {}
    for mod_id, target in sorted(manifest["targets"].items()):
        issues: list[str] = []
        additions: list[str] = []
        try:
            now = _tree_hash(Path(target["working"]))
        except ManifestError as exc:
            now = None
            issues.append(str(exc))
        if now is not None and now != target["candidate_sha256"]:
            issues.append("the working copy changed after the run was prepared")
        if mod_id not in staged:
            issues.append("target absent from the enabled mods")
        elif staged[mod_id]["staged_sha256"] != target["candidate_sha256"]:
            from bridgeforge.probe.probe_mission_row import MISSION_LIST, hash_with_probe_row

            # The probe must be enabled: only then does staged_drift prove its mission list is still the launch's (104.22).
            if "bridgeforge_probe" in staged and staged[mod_id]["staged_sha256"] == hash_with_probe_row(rig, Path(target["working"])):
                additions = [f"{MISSION_LIST}: the probe mission's row, added by the installer"]
            elif now == target["candidate_sha256"]:
                issues.append("staged files differ from the candidate working copy")
        verdict = (member_verdicts or {}).get(mod_id, "PASS")
        if verdict != "PASS":
            issues.append(f"verdict {verdict}")
        members[mod_id] = {"verdict": verdict, "candidate_sha256": target["candidate_sha256"], "workspace_sha256_now": now,
                           "ok": not issues, "problems": issues, **({"staged_additions": additions} if additions else {})}
    if not members:
        problems.append("the manifest names no target")
    status = "ACCEPTABLE" if not problems and any(m["ok"] for m in members.values()) else "REFUSED"
    return {"schema_version": 1, "mode": "RUN_EVIDENCE", "status": status, "run_id": manifest["run_id"], "manifest_id": manifest["manifest_id"],
            "kind": manifest["kind"], "game_build": launched or recorded or "NOT_RECORDED", "log": log_info, "milestones": milestones, "manifest_echo": echo, "fingerprint": fingerprint, "expected_milestones": manifest["expected_milestones"],
            "problems": problems, "members": members}


def summary_for_record(manifest: dict) -> dict:
    """What a run record keeps of the manifest so later selection can notice dependency, probe and launcher drift (regress --changed-since)."""
    targets = set(manifest["targets"])
    return {"manifest_id": manifest["manifest_id"], "kind": manifest["kind"], "scenario": manifest["scenario"],
            **{key: manifest[key] for key in ("rig_core", "core") if manifest.get(key)},  # Project Go reads these records too: a run without them keeps the shared shape
            "dependencies": {e["id"]: {"version": e["version"], "staged_sha256": e["staged_sha256"], "folder": e["folder"]}
                             for e in manifest["enabled"] if e["id"] not in targets},
            "launcher_files": manifest["runtime"].get("launcher_files"), "probe_config_sha256": manifest["runtime"].get("probe_config_sha256"),
            "java_executable": manifest["runtime"].get("java_executable"), "java_version": manifest.get("java_version"),
            "expected_milestones": manifest["expected_milestones"]}


def build_of_run(logs: Path, run_id: object, manifest_id: object) -> str | None:
    """The build the log of a run names, for a record that does not name it itself (before 106.3). The manifest beside the log must be the
    recorded one: another run may have used the id since. Never what the core's folder holds today (RC9 was installed over RC7 in one)."""
    from .game_version import launched_build

    if not run_id or not manifest_id:
        return None
    try:
        manifest = json.loads((Path(logs) / f"{run_id}{MANIFEST_SUFFIX}").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # no manifest to read: the caller says "not recorded"
    if not isinstance(manifest, dict) or manifest.get("manifest_id") != manifest_id:
        return None
    return launched_build(Path(logs) / Path(str(manifest.get("log") or f"{run_id}.stdout.log")).name)


def _core_drift(rig: Path, summary: dict) -> list[str]:
    """How the rig's game core differs from the one a recorded run used. A summary from before 106.3 names no core; the run's own log still
    names the build. Jars changed within one build cannot be told for such a run."""
    from .game_version import core_game_version

    core = Path(rig) / "starsector-core"
    if summary.get("core"):
        change = _core_change(summary["core"], core_identity(core))
        return [f"the game core changed since the last run ({change})"] if change else []
    build = build_of_run(Path(rig) / "logs", summary.get("run_id"), summary.get("manifest_id"))
    if build is None:
        return ["the game core of the last run was not recorded"]
    now = core_game_version(core)
    return [] if now == build else [f"the game core changed since the last run ({build} -> {now or 'build not read'})"]


@_rig_hash_cache
def environment_drift(rig: Path, summary: dict | None) -> list[str]:
    """How the rig's game core, providers, probe config and launcher files differ now from a recorded run's manifest summary."""
    if not summary:
        return ["no manifest summary recorded"]
    rig = Path(rig)
    problems: list[str] = _core_drift(rig, summary)
    folders = _rig_folders(rig)
    for mod_id, dep in sorted((summary.get("dependencies") or {}).items()):
        found = folders.get(mod_id, [])
        if len(found) != 1:
            problems.append(f"dependency {mod_id} is not installed exactly once")
        elif _tree_hash(found[0]) != dep["staged_sha256"]:
            problems.append(f"dependency {mod_id} changed since the last run")
    config = rig / CONFIG_RELATIVE
    now_config = _sha256_file(config) if config.is_file() else None
    if summary.get("probe_config_sha256") and now_config != summary["probe_config_sha256"]:
        problems.append("probe config changed since the last run")
    for name, digest in sorted((summary.get("launcher_files") or {}).items()):
        path = rig / name
        if not path.is_file() or _sha256_file(path) != digest:
            problems.append(f"launcher file {name} changed since the last run")
    return problems


# ---- command ----------------------------------------------------------------------------------------------------

def add_parser(subcommands) -> None:
    cmd = subcommands.add_parser("run-manifest", help="pre-launch run manifests (ROADMAP item 75 R1): prepare one before a live run, release the rig after it, check a run against its manifest")
    sub = cmd.add_subparsers(dest="run_manifest_command", required=True)
    prepare = sub.add_parser("prepare", help="record the staged inputs of a run before launch and take ownership of the rig")
    prepare.add_argument("rig", type=Path)
    prepare.add_argument("run_id")
    prepare.add_argument("--kind", choices=sorted(KIND_CAPABILITY), default="live")
    prepare.add_argument("--target", action="append", default=[], metavar="MOD_ID", help="a mod under test (default: every candidate rig-up or install recorded); repeatable")
    prepare.add_argument("--expect", action="append", default=None, metavar="MILESTONE", help=f"milestone the log must show ({', '.join(MILESTONES)}); repeatable; default: main_menu")
    prepare.add_argument("--scenario", default="")
    prepare.add_argument("--launcher", type=Path, help="the launcher .bat (hashed with the rig's *.vmparams)")
    prepare.add_argument("--json", action="store_true")
    release = sub.add_parser("release", help="the run ended: re-hash the staged files, write the completion record, give the rig back")
    release.add_argument("rig", type=Path)
    release.add_argument("run_id")
    release.add_argument("--launcher", type=Path)
    release.add_argument("--json", action="store_true")
    check = sub.add_parser("check", help="evaluate a finished run against its manifest (read-only)")
    check.add_argument("rig", type=Path)
    check.add_argument("run_id")
    check.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        rig = Path(args.rig).expanduser().resolve()
        if args.run_manifest_command == "prepare":
            targets = args.target or sorted(read_staging_state(rig).get("candidates") or {})
            result = prepare_run(rig, args.run_id, args.kind, targets=targets, expected=args.expect or ["main_menu"],
                                 scenario=args.scenario, launcher=args.launcher)
            text = f"Manifest {result['manifest_id'][:12]} for run {args.run_id}: {len(result['enabled'])} enabled mod(s), targets {', '.join(result['targets']) or 'none'}; the rig is owned until release"
        elif args.run_manifest_command == "release":
            result = release_run(rig, args.run_id, args.launcher)
            text = f"Run {args.run_id} released; drift: {'; '.join(result['drift']) or 'none'}"
        else:
            manifest = read_manifest(rig, args.run_id)
            result = evaluate_run(rig, manifest, Path(manifest["log"]))
            text = f"{result['status']}: " + ("; ".join(result["problems"]) or "all identities and milestones match")
    except (ManifestError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else text)
    return 1 if result.get("status") in ("REFUSED", "UNKNOWN_PROVENANCE") else 0

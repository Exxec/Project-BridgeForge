from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path


class ReferenceRigError(ValueError):
    """Raised when a historical Starsector install cannot be registered safely."""


from .paths import data_root
from .game_version import base_version, core_game_version
from bridgeforge.file_hash import sha256_file as _sha256  # 96.5 A10

DEFAULT_REGISTRY_RELATIVE = Path("bridgeforge-state") / "reference-rigs"



def _safe_version(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())


def _other_version(core: Path, game_version: object) -> str | None:
    """The build `core` itself reports when that is not `game_version`; None when they agree or the core names no build. Only the
    digits count: 0.91a and 0.9.1a are one version, written both ways."""
    build = core_game_version(core)
    if build is None or re.sub(r"\D", "", base_version(build)) == re.sub(r"\D", "", base_version(str(game_version or ""))):
        return None
    return build


@lru_cache(maxsize=None)
def _say_once(message: str) -> None:
    """A sweep asks for the same rig once per workspace; say it once."""
    print(f"bridgeforge: {message}", file=sys.stderr)


def _find_java(install: Path) -> Path | None:
    candidates = (
        install / "jre" / "bin" / "java.exe",
        install / "jre" / "bin" / "java",
        install / "starsector-core" / "jre" / "bin" / "java.exe",
        install / "starsector-core" / "jre" / "bin" / "java",
    )
    return next((path for path in candidates if path.is_file()), None)


def _java_release(java: Path | None) -> dict[str, object] | None:
    if java is None:
        return None
    release = java.parent.parent / "release"
    version = None
    if release.is_file():
        match = re.search(r'^JAVA_VERSION="([^"]+)"', release.read_text(encoding="utf-8", errors="replace"), re.M)
        version = match.group(1) if match else None
    return {"path": str(java), "sha256": _sha256(java), "version": version, "version_source": str(release) if version else None}


def _find_run_command(install: Path) -> Path | None:
    names = ("starsector.bat", "starsector.exe", "starsector.sh")
    return next((install / name for name in names if (install / name).is_file()), None)


def build_reference_rig_manifest(install: Path, *, game_version: str) -> dict[str, object]:
    """Inventory a dedicated historical install without changing or launching it."""
    install = Path(install).expanduser().resolve()
    if not game_version.strip():
        raise ReferenceRigError("game version must be non-empty")
    core = install / "starsector-core"
    api = core / "starfarer.api.jar"
    if not install.is_dir() or not core.is_dir() or not api.is_file():
        raise ReferenceRigError("reference install must contain starsector-core/starfarer.api.jar")
    reports = _other_version(core, game_version)
    if reports is not None:
        raise ReferenceRigError(f"{core} reports {reports}, not {game_version.strip()}; register it under its own version")
    run_command = _find_run_command(install)
    if run_command is None:
        raise ReferenceRigError("reference install has no starsector.bat, starsector.exe, or starsector.sh run command")
    java = _java_release(_find_java(install))
    return {
        "schema_version": 1,
        "mode": "REFERENCE_RIG",
        "game_version": game_version.strip(),
        "core_reports": core_game_version(core),  # None: the core names no build, so the typed version is not checked
        "install": str(install),
        "isolation": {
            "kind": "dedicated-install",
            "asserted_by": "rig-create invocation",
            "verified": False,
            "limitation": "BridgeForge cannot prove that the selected folder is not the player's primary install.",
        },
        "core_api": {"path": str(api), "sha256": _sha256(api)},
        "bundled_java": java,
        "run_command": {"path": str(run_command), "working_directory": str(install)},
        "saves_directory": str(install / "saves"),
        "probe_support": "UNSUPPORTED_USE_SAVE_BASELINE",
    }


def write_reference_rig_manifest(
    install: Path,
    *,
    game_version: str,
    output: Path | None = None,
    repo_root: Path | None = None,
    replace: bool = False,
) -> Path:
    manifest = build_reference_rig_manifest(install, game_version=game_version)
    if output is None:
        root = Path(repo_root).resolve() if repo_root is not None else data_root()
        output = root / DEFAULT_REGISTRY_RELATIVE / f"{_safe_version(game_version)}.json"
    path = Path(output).expanduser().resolve()
    if path.exists() and not replace:
        raise ReferenceRigError(f"reference-rig manifest already exists: {path}; pass --replace to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def load_reference_rig_manifest(path: Path) -> dict[str, object]:
    path = Path(path).expanduser().resolve()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReferenceRigError(f"could not read reference-rig manifest at {path}: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("mode") != "REFERENCE_RIG":
        raise ReferenceRigError(f"{path} is not a reference-rig schema version 1 manifest")
    return payload


def verify_reference_rig_manifest(path: Path) -> dict[str, object]:
    """Check that a registered install and its immutable identity inputs have not drifted."""
    manifest = load_reference_rig_manifest(path)
    install = Path(str(manifest.get("install", ""))).resolve()
    expected_api = manifest.get("core_api")
    api = install / "starsector-core" / "starfarer.api.jar"
    checks: list[dict[str, str]] = []
    checks.append({"name": "reference_install_exists", "status": "PASS" if api.is_file() else "FAIL", "detail": str(api)})
    if api.is_file() and isinstance(expected_api, dict):
        actual = _sha256(api)
        expected = expected_api.get("sha256")
        checks.append({"name": "reference_core_identity", "status": "PASS" if actual == expected else "FAIL", "detail": f"expected={expected} actual={actual}"})
    build, other = core_game_version(api.parent), _other_version(api.parent, manifest.get("game_version"))
    checks.append({"name": "reference_game_version", "status": "SKIPPED" if build is None else "FAIL" if other else "PASS",
                   "detail": f"registered as {manifest.get('game_version')}; the core reports {build or 'no build that can be read, so this was not checked'}"})
    run = manifest.get("run_command")
    run_path = Path(str(run.get("path", ""))) if isinstance(run, dict) else Path()
    checks.append({"name": "reference_run_command", "status": "PASS" if run_path.is_file() else "FAIL", "detail": str(run_path)})
    java = manifest.get("bundled_java")
    if isinstance(java, dict):
        java_path = Path(str(java.get("path", "")))
        actual = _sha256(java_path) if java_path.is_file() else None
        checks.append({"name": "reference_bundled_java", "status": "PASS" if actual == java.get("sha256") else "FAIL", "detail": f"{java_path}; version={java.get('version') or 'UNKNOWN'}"})
    else:
        checks.append({"name": "reference_bundled_java", "status": "WARN", "detail": "No bundled Java executable was found at registration."})
    status = "FAIL" if any(item["status"] == "FAIL" for item in checks) else ("WARN" if any(item["status"] == "WARN" for item in checks) else "PASS")
    return {"schema_version": 1, "mode": "REFERENCE_RIG_VERIFY", "manifest": str(Path(path).resolve()), "runtime_dir": str(install), "game_version": manifest.get("game_version"), "status": status, "checks": checks}


def reference_core_for_game_version(game_version: str | None, *, repo_root: Path | None = None) -> Path | None:
    """The `starsector-core` of the registered reference rig whose game version is exactly the mod's `gameVersion`
    (a `-RC<n>` suffix ignored: `0.9a-RC8` -> `0.9a`), else None. No nearest-version guess: `0.95a` is not `0.95.1a`. An install whose
    core now reports another version is not returned, and stderr says so (106.3 D9). A core that names no build is returned as before,
    unless its API jar is no longer the registered one."""
    version = re.sub(r"-RC\d+$", "", str(game_version or "").strip())
    if not version:
        return None
    root = Path(repo_root).resolve() if repo_root is not None else data_root()
    manifest = root / DEFAULT_REGISTRY_RELATIVE / f"{_safe_version(version)}.json"
    try:
        payload = load_reference_rig_manifest(manifest)
    except ReferenceRigError:
        return None
    core = Path(str(payload.get("install", ""))) / "starsector-core"
    if not core.is_dir():
        return None
    other = _other_version(core, version)
    if other is not None:
        _say_once(f"reference rig {version} is not used: {core} reports {other}; register it again (rig-create --replace)")
        return None
    api, registered = core / "starfarer.api.jar", payload.get("core_api")
    expected = registered.get("sha256") if isinstance(registered, dict) else None
    if core_game_version(core) is None and expected and api.is_file() and _sha256(api) != expected:
        _say_once(f"reference rig {version} is not used: {api} changed since it was registered and the core names no build")
        return None
    return core

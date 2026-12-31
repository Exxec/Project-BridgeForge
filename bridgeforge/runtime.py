from __future__ import annotations

import json
import hashlib
import subprocess
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from .agent_command import kill_tree, start_family
from .workspace import resolve_inside, workspace_paths


# A console window or a helper may close a moment after the program: only what runs on after this is what the program was there to start.
LEFT_BEHIND_SECONDS = 2.0
STARTED_AND_LEFT = "the program ended before what it had started: its exit code says nothing about the game, and no log marker was asked for"
RUNTIME_SCENARIOS = {"campaign-load", "mission-launch", "custom-ui"}


def _tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def create_runtime_profile(workspace: Path, executable: Path, arguments: list[str], working_directory: Path, timeout_seconds: int, log_file: str | None = None, required_markers: list[str] | None = None, scenarios: list[str] | None = None, scenario_markers: dict[str, list[str]] | None = None) -> dict:
    workspace = workspace.expanduser().resolve()
    _, staged_mod, _ = workspace_paths(workspace)
    executable = executable.expanduser().resolve()
    working_directory = working_directory.expanduser().resolve()
    if not executable.is_file() or not working_directory.is_dir():
        raise ValueError("Runtime executable or working directory does not exist.")
    if timeout_seconds <= 0:
        raise ValueError("Runtime timeout must be positive.")
    scenarios = scenarios or []
    unsupported = sorted(set(scenarios) - RUNTIME_SCENARIOS)
    if unsupported:
        raise ValueError(f"Unsupported runtime scenario(s): {', '.join(unsupported)}")
    scenario_markers = scenario_markers or {}
    if set(scenario_markers) - set(scenarios):
        raise ValueError("Scenario marker assertions require the corresponding scenario to be selected.")
    if any(not marker for markers in scenario_markers.values() for marker in markers):
        raise ValueError("Scenario marker assertions may not be empty.")
    if log_file is None and (required_markers or any(scenario_markers.values())):
        raise ValueError("Markers are looked for in a log file: name it, or leave the markers out.")
    if log_file is not None:
        resolve_inside(working_directory, log_file)
    profile = {"schema_version": 3, "executable": str(executable), "arguments": arguments, "working_directory": str(working_directory), "staged_mod_directory": str(staged_mod), "staged_mod_tree_sha256": _tree_sha256(staged_mod), "timeout_seconds": timeout_seconds, "log_file": log_file, "required_markers": required_markers or [], "scenarios": scenarios, "scenario_markers": {scenario: list(markers) for scenario, markers in sorted(scenario_markers.items())}, "execution_requires_explicit_flag": True, "limitation": "Scenario labels and log markers are user-authored evidence. Bridgeforge does not prove that the game loaded the staged mod or exercised the labeled scenario."}
    (workspace / "runtime-profile.json").write_text(json.dumps(profile, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return profile


class _Played(NamedTuple):
    code: int | None  # None at the timeout
    stdout: str
    stderr: str
    outlived: bool  # what the program started went on without it, as `start "" /b java ...` in a .bat does


def _play(command: list[str], folder: Path, timeout: float) -> _Played:
    """The output goes to files and nothing is left running: with pipes, a timeout ended only the .bat and then waited for the game under
    it (106.3). A launcher that returns at once is not the end of the run: the game it started has the rest of the time."""
    deadline, outlived = time.monotonic() + timeout, False
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process, family = start_family(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        try:
            process.wait(timeout=timeout)
            code: int | None = process.returncode
            left = time.monotonic()
            while family.running():
                now = time.monotonic()
                outlived = outlived or now - left > LEFT_BEHIND_SECONDS
                if now > deadline:
                    code, outlived = None, True
                    break
                time.sleep(0.1)
        except subprocess.TimeoutExpired:  # the caller gets None, with what it had said
            code = None
        finally:
            if process.poll() is None:
                kill_tree(process)
            family.end()
        said = []
        for stream in (out, err):
            stream.seek(0)
            said.append(stream.read().decode("utf-8", errors="replace").replace("\r\n", "\n"))
    return _Played(code, said[0], said[1], outlived)


def _log_state(path: Path) -> tuple[bytes, int] | None:
    return (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else None


def _written_since(path: Path, before: tuple[bytes, int] | None) -> str | None:
    """What this run wrote to its log, None when it wrote nothing: an old log passed a run that did nothing (106.3)."""
    after = _log_state(path)
    if after is None or after == before:
        return None
    appended = before is not None and len(after[0]) > len(before[0]) and after[0].startswith(before[0])
    return (after[0][len(before[0]):] if appended and before else after[0]).decode("utf-8", errors="replace")


def _judged(profile: dict, code: int, text: str | None, outlived: bool = False) -> dict:
    """`text`: what the run wrote to its log. Markers without a log fail: a profile written before they were refused may have them."""
    def missing_of(markers: list[str]) -> list[str]:
        return [marker for marker in markers if text is None or marker not in text]

    markers = profile.get("required_markers") or []
    log_validation: dict = {"status": "NOT_CONFIGURED"}
    if profile.get("log_file") or markers:
        missing = missing_of(markers)
        log_validation = {"status": "PASS" if text is not None and not missing else "FAILED", "log_file": profile.get("log_file"), "missing_markers": missing}
        if text is None:
            log_validation["reason"] = "this run wrote nothing to the log" if profile.get("log_file") else "the profile names no log to look in"
    scenario_validation = {}
    for scenario in profile.get("scenarios", []):
        expected = profile.get("scenario_markers", {}).get(scenario, [])
        missing = missing_of(expected)
        scenario_validation[scenario] = {"status": "NOT_CONFIGURED" if not expected else "PASS" if not missing else "FAILED", "missing_markers": missing}
    failed = code != 0 or log_validation["status"] == "FAILED" or any(item["status"] == "FAILED" for item in scenario_validation.values())
    unproven = outlived and not markers and not any(profile.get("scenario_markers", {}).values())
    return {"status": "FAILED" if failed or unproven else "PASS", **({"reason": STARTED_AND_LEFT} if unproven else {}), "scenarios": profile.get("scenarios", []), "scenario_validation": scenario_validation, "exit_code": code, "log_validation": log_validation}


def run_runtime_smoke(workspace: Path, execute: bool = False) -> dict:
    workspace = workspace.expanduser().resolve()
    workspace_paths(workspace)
    profile_path = workspace / "runtime-profile.json"
    if not profile_path.is_file():
        raise ValueError("No runtime profile found. Create one first.")
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    if not execute:
        return {"status": "NOT_EXECUTED", "scenarios": profile.get("scenarios", []), "reason": "Pass --execute to explicitly launch the configured runtime profile."}
    from bridgeforge.live.pause import refusal

    refused = refusal()  # 98.16: --execute starts the game, so it obeys the pause like every other start (review)
    if refused:
        return {"status": "REFUSED", "scenarios": profile.get("scenarios", []), "reason": refused}
    staged_mod = Path(profile["staged_mod_directory"])
    if not staged_mod.is_dir() or _tree_sha256(staged_mod) != profile.get("staged_mod_tree_sha256"):
        result = {"status": "STALE_STAGED_MOD", "scenarios": profile.get("scenarios", []), "reason": "The staged working copy changed after this runtime profile was recorded; create a new profile before executing."}
        (workspace / "runtime-result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return result
    command = [profile["executable"], *profile["arguments"]]
    log_path = resolve_inside(Path(profile["working_directory"]), profile["log_file"]) if profile.get("log_file") else None
    before = _log_state(log_path) if log_path else None
    code, stdout, stderr, outlived = _play(command, Path(profile["working_directory"]), profile["timeout_seconds"])
    if code is None:
        result = {"status": "TIMED_OUT", "stdout": stdout, "stderr": stderr}
    else:
        result = _judged(profile, code, _written_since(log_path, before) if log_path else None, outlived) | {"stdout": stdout, "stderr": stderr}
    (workspace / "runtime-result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

"""A live run's JVM crash report stays in the run's logs, and the verdict names the crash (ROADMAP-3 100.12).

RC10-CTB3-0985a-20261218 crashed natively 4 s in (EXCEPTION_ACCESS_VIOLATION in StarsectorPrepatcherOpenAL.dll, under
`ALC10.alcCreateContext` during audio start-up). The JVM writes its fatal-error file to its working directory, the rig's
`starsector-core`, which is a junction to the read-only game install: the file landed in the install and had to be moved by
hand, and the verdict did not mention it.

The launch now asks the JVM to write it to the run's logs folder as `<TESTID>.hs_err_pid<pid>.log`, with
`-XX:ErrorFile=../logs/<TESTID>.hs_err_pid%p.log` in the game process's JAVA_TOOL_OPTIONS:
- JAVA_TOOL_OPTIONS reaches the JVM whatever the rig's .bat does (a direct start already passes its options so, 95.4; CTB3's
  hs_err command line begins with them), and an environment value never passes through cmd.exe, so `%p` stays as the JVM's
  pid placeholder and `launch.command_line` keeps refusing `%` in its own text (93.47);
- JAVA_TOOL_OPTIONS splits on whitespace, and the rig's path has spaces ("Project BridgeForge", "In operation"), so the path is
  relative to the JVM's working directory: every rig .bat changes to `starsector-core` first and already passes `../logs` as
  the game's own log folder; Windows resolves `..` by the path's text, so the file lands in `<rig>/logs`, not in the install.
  A test id holding whitespace, a quote or `%` gets no option (the old behaviour).

When the JVM cannot write there it falls back to its working directory: `find` also reports an `hs_err_pid*.log` in the core
written since the launch (the old place), and never writes or deletes there.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

ENV_NAME = "JAVA_TOOL_OPTIONS"
_PLAIN_ID = re.compile(r"^[A-Za-z0-9._+-]+$")
CLOCK_SLACK_SECONDS = 2.0  # `since` is whole seconds; a file's time is finer


def error_file_option(test_id: str) -> str | None:
    """The JVM option that puts this run's fatal-error file in the rig's logs folder, or None for an id it cannot carry."""
    if not _PLAIN_ID.match(test_id):
        return None
    return f"-XX:ErrorFile=../logs/{test_id}.hs_err_pid%p.log"


def launch_env(test_id: str, env: dict[str, str] | None = None) -> dict[str, str] | None:
    """The game process's environment: `env` (this process's when None) with the ErrorFile option added to JAVA_TOOL_OPTIONS.
    None (inherit, as before) when the id cannot carry the option and no environment was given."""
    option = error_file_option(test_id)
    if option is None:
        return env
    result = dict(os.environ if env is None else env)
    existing = result.get(ENV_NAME, "").strip()
    result[ENV_NAME] = f"{existing} {option}".strip()
    return result


def _written_since(path: Path, since: float | None) -> bool:
    if since is None:
        return True
    try:
        return path.stat().st_mtime >= since - CLOCK_SLACK_SECONDS
    except OSError:
        return False


def _newest(paths: list[Path]) -> Path | None:
    stamped = []
    for path in paths:
        try:
            stamped.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return max(stamped)[1] if stamped else None


def find(rig: Path, test_id: str, since: datetime | float | None = None) -> dict | None:
    """This launch's JVM crash: the newest `<rig>/logs/<TESTID>.hs_err_pid*.log`, else an `hs_err_pid*.log` written to the core
    since `since` (the old place). {"file", "where": "logs"|"core", "problem", "frame", "java_frame"}; None without one."""
    from bridgeforge.crash_log import find_crash_logs, parse_crash_log

    after = since.timestamp() if isinstance(since, datetime) else since
    rig = Path(rig)
    candidates = [p for p in find_crash_logs(rig / "logs", prefix=test_id) if _written_since(p, after)]
    where = "logs"
    if not candidates:
        candidates = [p for p in find_crash_logs(rig / "starsector-core") if _written_since(p, after)]
        where = "core"
    path = _newest(candidates)
    if path is None:
        return None
    crash = parse_crash_log(path)
    summary = crash.get("problem_summary") or []
    frame = next((summary[i + 1] for i, line in enumerate(summary[:-1]) if line.startswith("Problematic frame")), None)
    java = next((f for f in crash.get("java_frames") or [] if f[:1] in "jJ"), None)
    return {"file": str(path), "where": where, "problem": summary[0] if summary else None, "frame": frame, "java_frame": java}


def describe(found: dict | None) -> str | None:
    """One line for the verdict: what crashed, where, and the file."""
    if not found:
        return None
    parts = [found.get("problem") or "a JVM fatal error"]
    if found.get("frame"):
        parts.append(f"problematic frame {found['frame']}")
    if found.get("java_frame"):
        parts.append(f"top Java frame {found['java_frame']}")
    place = "" if found.get("where") == "logs" else " (in the game's core: the JVM could not write it to the run's logs)"
    return "JVM crash: " + "; ".join(parts) + f"; {found['file']}{place}"

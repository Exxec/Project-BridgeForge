"""The default AI agent commands (ROADMAP-3 105.3).

An agent reads text and folders that came from a mod, so a mod must not be able to give it orders that matter. Tested
2026-12-22 with Claude Code 2.1.353 on a scratch folder holding its own `.claude/settings.json`:

- `claude -p --permission-mode acceptEdits`, the default until then, ran the folder's hook command (`-p` skips the trust
  question) and gave the agent a shell;
- `--allowedTools` only pre-approves tools, it takes none away, and it read the task sentence `escalation run` appends as one
  more tool name, so the agent did not start;
- the options below ran no hook, offered only the five file tools, refused a read outside the folder, and still made the edit.

`--tools` takes a list too: keep an option after it, so that appended task text is never read as a tool name.

The agent may write in the folder it runs in, and Windows looks for a program there before PATH: a `claude.bat` written by one
chunk's agent was run by the next chunk's launch (review 2026-12-22). So `resolve_agent_command` returns a full path, found only
in PATH's absolute folders (`find_program`), and every agent is started with `agent_environment()`.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

AGENT_TOOLS = ("Read", "Edit", "Write", "Grep", "Glob")
# --restricted: no command-running tools, file tools confined to the folder, no user/project/local settings files.
# --safe-mode: no CLAUDE.md, hooks, skills or plugins. --strict-mcp-config: no MCP servers.
DEFAULT_AGENT = f"claude -p --restricted --safe-mode --strict-mcp-config --tools {','.join(AGENT_TOOLS)} --permission-mode acceptEdits"
# Translation and description drafts: many small text chunks.
TEXT_AGENT = f"{DEFAULT_AGENT} --model claude-sonnet-5"


def _absolute_folders() -> list[str]:
    """PATH without its empty and relative entries: those mean the current folder, where an agent may have written."""
    return [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if Path(entry.strip('"')).is_absolute()]


def agent_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """This process's environment plus `extra`, with every search of the current folder for programs turned off (Windows' own,
    and PATH's relative entries). It is inherited, so it also holds for what an npm `claude.cmd` or an operator's own command starts."""
    return {**os.environ, "PATH": os.pathsep.join(_absolute_folders()), "NoDefaultCurrentDirectoryInExePath": "1", **(extra or {})}


def find_program(name: str) -> str | None:
    """`shutil.which` over PATH's absolute folders. Plain `which` also looks in this process's current folder (105.6)."""
    for folder in _absolute_folders():
        found = shutil.which(str(Path(folder) / name))  # a name with a folder is looked up there only
        if found:
            return found
    return None


def kill_tree(process: subprocess.Popen) -> None:
    """Stop an agent and everything it started (Windows: taskkill /T; elsewhere its process group)."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False, timeout=60)
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass  # it may have ended by itself; the kill below covers the process we started
    try:
        process.kill()
        process.wait(timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass  # already gone, or beyond our reach: nothing more can be done from here


START_CHECK_SECONDS = 30


def starts(program: str) -> bool:
    """Whether `program --version` runs and exits 0. A launcher left on PATH can name a program that is gone (105.6).

    No pipes, and a timeout kills the whole tree: a `claude.cmd` starts node, which would hold a pipe open after its parent is
    killed. Windows gets a quoted command line, as the launch does: Python leaves `C:/a&b/claude.cmd` unquoted in a list, and
    cmd.exe then runs what follows the `&` (review 2026-12-22)."""
    command = f'"{program}" --version' if os.name == "nt" else [program, "--version"]
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=agent_environment(), start_new_session=os.name != "nt")
    except OSError:  # "does not start" is the answer; the caller reports it
        return False
    try:
        return process.wait(timeout=START_CHECK_SECONDS) == 0
    except subprocess.TimeoutExpired:  # as above
        kill_tree(process)
        return False

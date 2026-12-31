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
import tempfile
from pathlib import Path
from typing import Any

_CREATE_SUSPENDED = 0x00000004  # Windows' own; `subprocess` has no name for it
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
    except (OSError, subprocess.SubprocessError):  # already gone, or beyond our reach: nothing more can be done from here
        pass


class _Family:
    """Everything an agent starts, also what outlives it: a Windows job object that ends its processes when it is closed, elsewhere the
    agent's own process group. Only descendants of the agent are ever in it, so ending it cannot reach another program."""

    def __init__(self, process: subprocess.Popen) -> None:
        self._group, self._job = process.pid, None
        if os.name != "nt":
            return
        from .portfolio_process import _WindowsJob

        try:
            self._job = _WindowsJob()
            self._job.assign(process.pid)
        except OSError:  # Windows refused the job; kill_tree still covers a timeout
            pass

    def running(self) -> bool:
        """Whether anything of it still runs. Without a job (Windows refused it) only the program itself is known, and its end is the answer."""
        if self._job is not None:
            return self._job.active() > 0
        if sys.platform == "win32":
            return False
        try:
            os.killpg(self._group, 0)
        except OSError:  # no such group: all of it has ended
            return False
        return True

    def end(self) -> None:
        try:
            if self._job is not None:
                self._job.close()
            elif sys.platform != "win32":
                os.killpg(self._group, signal.SIGKILL)
        except OSError:  # nothing is left in the group
            pass


def start_family(command: list[str] | str, **options: Any) -> tuple[subprocess.Popen, _Family]:
    """`subprocess.Popen` with everything it will ever start in one family. On Windows the program is held still until it is in the job: the
    `python.exe` of a virtual environment starts the real one at once and puts it in a job of its own, and what that one started then
    outlived us (117.1, 2026-12-30)."""
    if sys.platform != "win32":
        process = subprocess.Popen(command, start_new_session=True, **options)
        return process, _Family(process)
    import psutil

    process = subprocess.Popen(command, creationflags=_CREATE_SUSPENDED, **options)
    try:
        family = _Family(process)
        psutil.Process(process.pid).resume()
    except BaseException:
        process.kill()  # it would stand still for ever
        raise
    return process, family


class AgentTimeout(RuntimeError):
    """The agent was stopped at its timeout. Whatever it wrote is unfinished; `output` is what it had said."""

    def __init__(self, seconds: float, output: str) -> None:
        super().__init__(f"the agent did not finish within {seconds:g}s and was stopped, with everything it had started")
        self.output = output


def run_to_end(command: list[str] | str, folder: Path, timeout: float, *, said_to_it: str = "", env: dict[str, str] | None = None) -> tuple[int | None, str]:
    """Run a shell command in `folder` with `said_to_it` on its stdin; (its exit code, or None when it was stopped at the timeout; what it printed, its errors too).

    Its output goes to a file, not a pipe: `subprocess.run(capture_output=True, timeout=...)` ends only the shell, then waits for the
    pipe that the agent under it still holds, so a 2 s timeout returned after the agent's own 25 s (ROADMAP-3 106.3 C8). What it
    started and left running is ended too: it could go on writing in the folder after its answer was read."""
    with tempfile.TemporaryFile() as said, tempfile.TemporaryFile() as asked:
        asked.write(said_to_it.encode("utf-8"))
        asked.seek(0)
        process, family = start_family(command, shell=True, cwd=folder, stdin=asked, stdout=said, stderr=subprocess.STDOUT,  # noqa: S604 - the operator's own --agent
                                       env=agent_environment() if env is None else env)
        try:
            process.wait(timeout=timeout)
            finished = True
        except subprocess.TimeoutExpired:  # the caller gets None, with what it had said
            finished = False
        finally:
            if process.poll() is None:  # the timeout, or Ctrl+C: nothing the agent started may go on writing
                kill_tree(process)
            family.end()
        said.seek(0)
        output = said.read().decode("utf-8", errors="replace").replace("\r\n", "\n")
    return (process.returncode if finished else None), output


def run_text_agent(command: list[str] | str, prompt: str, folder: Path, timeout: float) -> str:
    """Run an agent in `folder` with `prompt` on its stdin; returns what it printed (its errors too), or raises AgentTimeout."""
    ended, output = run_to_end(command, folder, timeout, said_to_it=prompt)
    if ended is None:
        raise AgentTimeout(timeout, output)
    return output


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

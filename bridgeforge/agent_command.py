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
chunk's agent was run by the next chunk's launch (review 2026-12-22). So `resolve_agent_command` returns a full path, and every
agent is started with `agent_environment()`.
"""
from __future__ import annotations

import os
import subprocess

AGENT_TOOLS = ("Read", "Edit", "Write", "Grep", "Glob")
# --restricted: no command-running tools, file tools confined to the folder, no user/project/local settings files.
# --safe-mode: no CLAUDE.md, hooks, skills or plugins. --strict-mcp-config: no MCP servers.
DEFAULT_AGENT = f"claude -p --restricted --safe-mode --strict-mcp-config --tools {','.join(AGENT_TOOLS)} --permission-mode acceptEdits"
# Translation and description drafts: many small text chunks.
TEXT_AGENT = f"{DEFAULT_AGENT} --model claude-sonnet-5"


def agent_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """This process's environment plus `extra`, with Windows' search of the current folder for programs turned off. It is
    inherited, so it also holds for what an npm `claude.cmd` or an operator's own command starts."""
    return {**os.environ, "NoDefaultCurrentDirectoryInExePath": "1", **(extra or {})}


START_CHECK_SECONDS = 30


def starts(program: str) -> bool:
    """Whether `program --version` runs and exits 0. A launcher left on PATH can name a program that is gone (105.6)."""
    try:
        done = subprocess.run([program, "--version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=START_CHECK_SECONDS,
                              env=agent_environment())
    except (OSError, subprocess.TimeoutExpired):  # "does not start" is the answer; the caller reports it
        return False
    return done.returncode == 0

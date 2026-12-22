"""The default AI agent commands (ROADMAP-3 105.3).

An agent reads text and folders that came from a mod, so a mod must not be able to give it orders that matter. Tested
2026-12-22 with Claude Code 2.1.353 on a scratch folder holding its own `.claude/settings.json`:

- `claude -p --permission-mode acceptEdits`, the default until then, ran the folder's hook command (`-p` skips the trust
  question) and gave the agent a shell;
- `--allowedTools` only pre-approves tools, it takes none away, and it read the task sentence `escalation run` appends as one
  more tool name, so the agent did not start;
- the options below ran no hook, offered only the five file tools, refused a read outside the folder, and still made the edit.

`--tools` takes a list too: keep an option after it, so that appended task text is never read as a tool name.
"""
from __future__ import annotations

AGENT_TOOLS = ("Read", "Edit", "Write", "Grep", "Glob")
# --restricted: no command-running tools, file tools confined to the folder, no user/project/local settings files.
# --safe-mode: no CLAUDE.md, hooks, skills or plugins. --strict-mcp-config: no MCP servers.
DEFAULT_AGENT = f"claude -p --restricted --safe-mode --strict-mcp-config --tools {','.join(AGENT_TOOLS)} --permission-mode acceptEdits"
# Translation and description drafts: many small text chunks.
TEXT_AGENT = f"{DEFAULT_AGENT} --model claude-sonnet-5"

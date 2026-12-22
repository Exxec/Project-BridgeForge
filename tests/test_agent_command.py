"""ROADMAP-3 105.3: the default agent reads a mod's text, so it gets file tools only and no settings from the mod's folder."""
from __future__ import annotations

import shlex
import unittest

import tests.support  # noqa: F401  installs the registry guard when this module runs alone (96.5 C4)
from bridgeforge.agent_command import DEFAULT_AGENT, TEXT_AGENT
from bridgeforge.cli import build_parser

DEFAULTS = {"escalation run": DEFAULT_AGENT, "text": TEXT_AGENT}


class AgentCommandTests(unittest.TestCase):
    def test_the_defaults_offer_file_tools_only(self) -> None:
        for name, command in DEFAULTS.items():
            with self.subTest(command=name):
                words = shlex.split(command)
                self.assertEqual(words[words.index("--tools") + 1], "Read,Edit,Write,Grep,Glob")
                self.assertNotIn("--allowedTools", words)  # pre-approves, takes nothing away

    def test_the_defaults_ignore_what_the_mod_ships(self) -> None:
        for name, command in DEFAULTS.items():
            with self.subTest(command=name):
                # .claude/settings.json and its hooks; CLAUDE.md; .mcp.json
                self.assertLessEqual({"--restricted", "--safe-mode", "--strict-mcp-config"}, set(shlex.split(command)))

    def test_appended_task_text_is_not_read_as_a_tool_name(self) -> None:
        # `escalation run` appends a sentence, and --tools takes a list: the last option must take exactly one value.
        for name, command in DEFAULTS.items():
            with self.subTest(command=name):
                self.assertIn(shlex.split(command)[-2], ("--permission-mode", "--model"))

    def test_the_commands_use_them(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.parse_args(["escalation", "run", "ws", "--all"]).agent, DEFAULT_AGENT)
        self.assertEqual(parser.parse_args(["translate-batch", "mod", "--work", "w", "--out", "o"]).agent, TEXT_AGENT)
        self.assertEqual(parser.parse_args(["descriptions", "draft", "ws"]).agent, TEXT_AGENT)


if __name__ == "__main__":
    unittest.main()

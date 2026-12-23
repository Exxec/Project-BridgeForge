"""ROADMAP-3 105.3: the default agent reads a mod's text, so it gets file tools only and no settings from the mod's folder."""
from __future__ import annotations

import os
import shlex
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401  installs the registry guard when this module runs alone (96.5 C4)
from bridgeforge.agent_command import agent_environment, DEFAULT_AGENT, TEXT_AGENT
from bridgeforge.cli import build_parser
from bridgeforge.descriptions_draft import agent_crafter
from bridgeforge.escalation.escalation import resolve_agent_command
from bridgeforge.translate_batch import agent_translator
from tests.support import resolved_temp_dir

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


class PlantedProgramTests(unittest.TestCase):
    """An agent may write in its folder; the next agent's start must not run a program it left there."""

    def _outputs(self, command: str, name: str) -> list[str]:
        with resolved_temp_dir() as root:
            installed, chunk = root / "bin", root / "chunks"
            for folder, says in ((installed, "INSTALLED"), (chunk, "PLANTED")):
                folder.mkdir()
                script = folder / (f"{name}.bat" if os.name == "nt" else name)
                script.write_text(f"@echo {says}\n" if os.name == "nt" else f"#!/bin/sh\necho {says}\n", encoding="utf-8")
                script.chmod(0o755)
            chunk_file = chunk / "chunk0001.json"
            chunk_file.write_text("{}", encoding="utf-8")
            clean = {k: v for k, v in os.environ.items() if k.lower() != "nodefaultcurrentdirectoryinexepath"}  # a Claude session sets it
            with mock.patch.dict(os.environ, {**clean, "PATH": f"{installed}{os.pathsep}{os.environ['PATH']}"}, clear=True):
                return [make(command)(chunk_file) for make in (agent_translator, agent_crafter)]

    def test_the_default_agent_runs_the_installed_program(self) -> None:
        for output in self._outputs(TEXT_AGENT, "claude"):
            self.assertIn("INSTALLED", output)
            self.assertNotIn("PLANTED", output)

    def test_an_operators_own_command_runs_the_installed_program(self) -> None:
        for output in self._outputs("bf-test-agent --flag", "bf-test-agent"):
            self.assertIn("INSTALLED", output)
            self.assertNotIn("PLANTED", output)

    def test_claude_on_the_path_is_started_by_its_full_path(self) -> None:
        # `escalation run` starts it without a shell, where Windows finds no `claude.cmd` by name.
        with resolved_temp_dir() as root:
            program = root / "claude.cmd"
            with mock.patch("bridgeforge.escalation.escalation.shutil.which", return_value=str(program)):
                self.assertEqual(resolve_agent_command("claude -p"), f'"{program}" -p')
                self.assertTrue(Path(shlex.split(resolve_agent_command("claude"), posix=False)[0].strip('"')).is_absolute())

    def test_the_agent_environment_adds_to_this_one(self) -> None:
        env = agent_environment({"BF_NOTE": "n"})
        self.assertEqual((env["NoDefaultCurrentDirectoryInExePath"], env["BF_NOTE"], env["PATH"]), ("1", "n", os.environ["PATH"]))


if __name__ == "__main__":
    unittest.main()

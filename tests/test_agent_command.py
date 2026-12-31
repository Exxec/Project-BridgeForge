"""ROADMAP-3 105.3: the default agent reads a mod's text, so it gets file tools only and no settings from the mod's folder."""
from __future__ import annotations

import contextlib
import io
import os
import shlex
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401  installs the registry guard when this module runs alone (96.5 C4)
from bridgeforge.agent_command import agent_environment, AgentTimeout, DEFAULT_AGENT, find_program, run_text_agent, starts, TEXT_AGENT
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


def _claude(folder: Path, exit_code: int) -> Path:
    """An npm-style `claude` launcher that exits with `exit_code`."""
    program = folder / ("claude.cmd" if os.name == "nt" else "claude")
    program.write_text(f"@exit /b {exit_code}\n" if os.name == "nt" else f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
    program.chmod(0o755)
    return program


class BrokenClaudeTests(unittest.TestCase):
    """105.6: Test1's PATH held an npm `claude.CMD` whose program was gone, ahead of a working VS Code copy."""

    def _resolve(self, exit_code: int, extension: bool) -> tuple[str, Path, Path, str]:
        with resolved_temp_dir() as root:
            program = _claude(root, exit_code)
            bundled = root / ".vscode/extensions/anthropic.claude-code-2.1.353-x/resources/native-binary" / ("claude.exe" if os.name == "nt" else "claude")
            if extension:
                bundled.parent.mkdir(parents=True)
                bundled.write_bytes(b"")
            noted = io.StringIO()
            with mock.patch("bridgeforge.escalation.escalation.find_program", return_value=str(program)), contextlib.redirect_stderr(noted):
                return resolve_agent_command("claude -p", home=root), program, bundled, noted.getvalue()

    def test_a_claude_that_does_not_start_gives_way_to_the_extensions(self) -> None:
        command, program, bundled, noted = self._resolve(exit_code=1, extension=True)
        self.assertEqual(command, f'"{bundled}" -p')
        self.assertIn(f"{program} does not start", noted)

    def test_a_working_claude_on_the_path_is_kept_without_a_note(self) -> None:
        command, program, _, noted = self._resolve(exit_code=0, extension=True)
        self.assertEqual((command, noted), (f'"{program}" -p', ""))

    def test_a_broken_claude_is_kept_when_there_is_nothing_else(self) -> None:
        command, program, _, _ = self._resolve(exit_code=1, extension=False)
        self.assertEqual(command, f'"{program}" -p')

    def test_a_program_that_cannot_be_run_does_not_start(self) -> None:
        self.assertFalse(starts(str(Path("no-such-folder") / "claude.exe")))

    def test_a_launcher_whose_child_hangs_is_given_up_on_and_killed(self) -> None:
        # npm's claude.cmd starts node: the child, not the launcher, is what hangs, and it must not keep the check waiting.
        with resolved_temp_dir() as root:
            late, child = root / "late.txt", root / "child.py"
            child.write_text(f"import time, pathlib\ntime.sleep(12)\npathlib.Path({str(late)!r}).write_text('x')\n", encoding="utf-8")
            program = _claude(root, 0)
            run = f'"{sys.executable}" "{child}"'
            program.write_text(f"@{run}\n" if os.name == "nt" else f"#!/bin/sh\n{run}\n", encoding="utf-8")
            began = time.monotonic()
            with mock.patch("bridgeforge.agent_command.START_CHECK_SECONDS", 2):
                self.assertFalse(starts(str(program)))
            self.assertLess(time.monotonic() - began, 11)  # the check gives up after 2; under a full suite it took 7.3
            time.sleep(max(0.0, began + 14 - time.monotonic()))
            self.assertFalse(late.exists(), "the child outlived the check")

    def test_a_path_cmd_would_split_is_run_whole(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("a&b", "p(x)", "with space"):
                with self.subTest(folder=name):
                    (root / name).mkdir()
                    self.assertTrue(starts(str(_claude(root / name, 0))))


class FindProgramTests(unittest.TestCase):
    """The current folder may be one an agent wrote in: a `claude` there is never chosen, however PATH names it."""

    def test_a_claude_in_the_current_folder_is_never_found(self) -> None:
        env = {k: v for k, v in os.environ.items() if k.lower() != "nodefaultcurrentdirectoryinexepath"}  # a Claude session sets it
        with resolved_temp_dir() as root:
            planted, installed = root / "planted", root / "installed"
            planted.mkdir()
            installed.mkdir()
            _claude(planted, 0)
            with contextlib.chdir(planted):
                for path in ("", ".", os.pathsep, f".{os.pathsep}{installed}", f"{installed}{os.pathsep}"):
                    with self.subTest(path=path), mock.patch.dict(os.environ, {**env, "PATH": path}, clear=True):
                        self.assertIsNone(find_program("claude"))
                        self.assertNotIn(".", agent_environment()["PATH"].split(os.pathsep))
                program = _claude(installed, 0)
                with mock.patch.dict(os.environ, {**env, "PATH": f".{os.pathsep}{installed}"}, clear=True):
                    self.assertEqual(os.path.normcase(find_program("claude") or ""), os.path.normcase(program))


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
            program = _claude(root, exit_code=0)
            with mock.patch("bridgeforge.escalation.escalation.find_program", return_value=str(program)):
                self.assertEqual(resolve_agent_command("claude -p"), f'"{program}" -p')
                self.assertTrue(Path(shlex.split(resolve_agent_command("claude"), posix=False)[0].strip('"')).is_absolute())

    def test_the_agent_environment_adds_to_this_one(self) -> None:
        env = agent_environment({"BF_NOTE": "n"})
        self.assertEqual((env["NoDefaultCurrentDirectoryInExePath"], env["BF_NOTE"]), ("1", "n"))
        self.assertIn(str(Path(sys.executable).anchor), env["PATH"])


class TimeoutTests(unittest.TestCase):
    """106.3 C8: with captured pipes a 2 s timeout returned when the agent's own child ended, 25 s later, and nothing was stopped."""

    CHILD = "import sys, time\nfor _ in range(300):\n    open(sys.argv[1], 'a').write('x')\n    time.sleep(0.1)\n"
    AGENT = "import subprocess, sys\nprint('started', flush=True)\nsubprocess.run([sys.executable, sys.argv[1], sys.argv[2]])\n"

    def test_an_agent_is_stopped_at_its_timeout_with_what_it_started(self) -> None:
        for make in (agent_translator, agent_crafter):
            with self.subTest(make=make.__name__), resolved_temp_dir() as root:
                child, agent, pulse, chunk = root / "child.py", root / "agent.py", root / "pulse.txt", root / "chunk0001.json"
                child.write_text(self.CHILD, encoding="utf-8")
                agent.write_text(self.AGENT, encoding="utf-8")
                chunk.write_text("{}", encoding="utf-8")
                started = time.monotonic()
                with self.assertRaisesRegex(AgentTimeout, "did not finish within 4s") as stopped:
                    make(f'"{sys.executable}" "{agent}" "{child}" "{pulse}"', timeout=4)(chunk)
                self.assertLess(time.monotonic() - started, 20)
                self.assertIn("started", stopped.exception.output)
                beats = []  # one that lives beats ten times a second for half a minute; on a busy machine Windows takes a moment to end it
                while len(beats) < 5 and (len(beats) < 2 or beats[-1] != beats[-2]):
                    time.sleep(1)
                    beats.append(pulse.stat().st_size if pulse.is_file() else 0)
                self.assertEqual(beats[-1], beats[-2])

    def test_what_an_agent_leaves_running_is_stopped_when_it_ends(self) -> None:
        with resolved_temp_dir() as root:
            child, agent, pulse = root / "child.py", root / "agent.py", root / "pulse.txt"
            child.write_text(self.CHILD, encoding="utf-8")
            agent.write_text("import pathlib, subprocess, sys, time\nsubprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])\n"
                             "while not pathlib.Path(sys.argv[2]).is_file():\n    time.sleep(0.05)\nprint('done')\n", encoding="utf-8")
            said = run_text_agent(f'"{sys.executable}" "{agent}" "{child}" "{pulse}"', "", root, 60)
            time.sleep(0.5)
            beats = pulse.read_text(encoding="utf-8")
            time.sleep(1)
            self.assertEqual(beats, pulse.read_text(encoding="utf-8"))
        self.assertEqual("done", said.strip())

    def test_an_agent_that_ends_in_time_gives_what_it_printed_and_gets_the_prompt(self) -> None:
        with resolved_temp_dir() as root:
            agent, chunk = root / "agent.py", root / "chunk0001.json"
            agent.write_text("import sys\nprint(sys.stdin.read()[:300])\nprint('to stderr', file=sys.stderr)\n", encoding="utf-8")
            chunk.write_text("{}", encoding="utf-8")
            said = agent_translator(f'"{sys.executable}" "{agent}"', timeout=60)(chunk)
        self.assertIn("Edit ONLY the file chunk0001.json", said)
        self.assertIn("to stderr", said)


if __name__ == "__main__":
    unittest.main()

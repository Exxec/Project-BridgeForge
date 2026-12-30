"""Write down what the tests really do: the commands they run and how those end, the programs they start, and what they check (ROADMAP-3 114.1).

`tests/run_partitioned.py --behaviour FILE` installs it before the tests are loaded; `tests/behaviour_map.py` reads the files of all shards. A command counts when it is
run through `bridgeforge.cli.main`, as a person runs it, and its handler was reached: `--help`, a wrong option and a wrong game folder are answered before that and say
nothing about the command. A test that calls the handler itself does not show that its command line works. A command a test starts in another process is not seen. A program
counts when it really started, also one a test wrote itself under that name; what `setUp` checks counts for each test of its class.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

__unittest = True  # unittest leaves the frames of such a module out of a failure's traceback


def leaves(parser: argparse.ArgumentParser, prefix: str = "") -> list[str]:
    """Every command that does something itself: `live run-queue`, not `live`."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            below = [name for word, child in action.choices.items() for name in leaves(child, f"{prefix} {word}".strip())]
            return below if action.required or not prefix else [prefix, *below]  # `owner-inbox` alone does something too
    return [prefix]


def command_of(parser: argparse.ArgumentParser, words: list[str]) -> str:
    """The command a command line names, as far as it names one."""
    found = ""
    for word in words:
        step = next((action for action in parser._actions if isinstance(action, argparse._SubParsersAction)), None)
        if step is None:
            break
        if word in step.choices:
            parser, found = step.choices[word], f"{found} {word}".strip()
    return found


def _program(executable: object, args: object) -> str | None:
    first = executable or (args[0] if isinstance(args, (list, tuple)) and args else args)
    if not isinstance(first, (str, bytes, os.PathLike)):
        return None
    text = os.fsdecode(first).strip()
    first_word = text[1:].partition('"')[0] if text.startswith('"') else text if os.path.exists(text) else text.partition(" ")[0]
    return first_word.replace("\\", "/").rpartition("/")[2].lower().removesuffix(".exe") or None


class Recorder:
    def __init__(self) -> None:
        self.commands: dict[str, set[str]] = {}
        self.programs: set[str] = set()
        self.checks: dict[str, int] = {}
        self.skipped: dict[str, str] = {}
        self.shard = "1/1"
        self.reached: list[str | None] = []  # per `main` that is running, how its handler ended; None: not reached
        self.counted = 0
        self.before = 0

    def begin(self) -> None:
        self.before = self.counted

    def end(self, test: str) -> None:
        self.checks[test] = self.counted - self.before

    def _counts(self, function: Callable) -> Callable:
        @functools.wraps(function)
        def counting(*args, **kwargs):
            self.counted += 1
            return function(*args, **kwargs)
        return counting

    def _main(self, function: Callable, parser_of: Callable[[], argparse.ArgumentParser]) -> Callable:
        @functools.wraps(function)
        def recorded(argv: list[str] | None = None) -> int:
            words = list(sys.argv[1:] if argv is None else argv)
            self.reached.append(None)
            try:
                return function(argv)
            finally:
                if (ended := self.reached.pop()) is not None:
                    self.commands.setdefault(command_of(parser_of(), words), set()).add(ended)
        return recorded

    def _dispatch(self, function: Callable) -> Callable:
        @functools.wraps(function)
        def recorded(args: argparse.Namespace) -> int | None:
            ended = "raised"
            try:
                code = function(args)
                ended = str(2 if code is None else int(code))
                return code
            except SystemExit as exc:
                ended = str(exc.code if isinstance(exc.code, int) else 1 if exc.code else 0)
                raise
            finally:
                if self.reached:
                    self.reached[-1] = ended
        return recorded

    def _start(self, function: Callable) -> Callable:
        @functools.wraps(function)
        def recorded(process: subprocess.Popen, args: object, *more, **named) -> None:
            function(process, args, *more, **named)
            if name := _program(named.get("executable") or (more[1] if len(more) > 1 else None), args):
                self.programs.add(name)
        return recorded

    def install(self) -> None:
        """For the rest of this process, and before a test module takes `main` by name."""
        from bridgeforge import cli

        cli.main, cli.dispatch = self._main(cli.main, functools.cache(cli.build_parser)), self._dispatch(cli.dispatch)
        subprocess.Popen.__init__ = self._start(subprocess.Popen.__init__)  # type: ignore[method-assign]
        for owner, base in ((unittest.TestCase, object), (mock.NonCallableMock, object), (mock.AsyncMock, mock.NonCallableMock)):
            for name in set(dir(owner)) - set(dir(base)):
                if name.startswith("assert") or name == "fail" and owner is unittest.TestCase:
                    setattr(owner, name, self._counts(getattr(owner, name)))

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema_version": 1, "platform": sys.platform, "shard": self.shard, "commands": {name: sorted(ends) for name, ends in sorted(self.commands.items())}, "programs": sorted(self.programs),
                                    "checks": dict(sorted(self.checks.items())), "skipped": dict(sorted(self.skipped.items()))}, indent=1, ensure_ascii=False), encoding="utf-8")

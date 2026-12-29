"""The `bridgeforge` command line. Each command's parser and handler live in a `cmd_<group>.py` module listed in
`cli_commands.COMMAND_MODULES` (ROADMAP 70 H2.1); this file keeps the argv rewrites, stream setup and dispatch."""
from __future__ import annotations

import argparse
import sys

from .cli_commands import dispatch, register_all


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bridgeforge", description="Safe, explainable legacy Starsector mod analysis and migration.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    register_all(subcommands)
    return parser


def _reconfigure_streams_for_pipes(streams=None) -> list:
    """Switch stdout/stderr to UTF-8 (errors="replace") when they aren't an interactive console.

    Windows' default piped/redirected-output codepage (cp1252) corrupts the non-ASCII text several
    modules print (`--json` output built with `ensure_ascii=False`, translate-check's CJK strings,
    ...) -- `UnicodeEncodeError` piping `bridgeforge ... --json > out.json` on Windows (task A9).
    An interactive console is left exactly as the user configured it: this only touches a stream
    that exposes `TextIOWrapper.reconfigure` and whose `isatty()` returns false (a pipe or a
    redirected file) -- a real console's own encoding is never overridden. A stream with no
    `isatty` at all (unusual for real stdout/stderr, but true of some test doubles) is treated as
    non-interactive and reconfigured; one whose `isatty()` call itself raises is left untouched,
    since that failure means the stream's state can't be trusted either way. Returns the streams
    actually reconfigured, so this can be asserted on directly in a test.
    """
    reconfigured = []
    for stream in streams if streams is not None else (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        isatty = getattr(stream, "isatty", None)
        if isatty is not None:
            try:
                if isatty():
                    continue
            except (OSError, ValueError):
                continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue
        reconfigured.append(stream)
    return reconfigured


def main(argv: list[str] | None = None) -> int:
    _reconfigure_streams_for_pipes()
    try:
        parser = build_parser()
    except ModuleNotFoundError as exc:
        # A Python without the package's dependencies (system Python with no psutil, 2026-11-16) died in register_all with
        # a traceback even for --help. Name the module and the fix instead (ROADMAP-3 item 92.12).
        print(f"bridgeforge: missing dependency '{exc.name}' in {sys.executable}. Use the project's virtual environment "
              "(.venv) or install the package with its dependencies: python -m pip install -e .", file=sys.stderr)
        return 2
    args = parser.parse_args(argv)
    from .targets import TargetError, resolve_tokens

    try:
        resolve_tokens(args)  # `--vanilla-core @target` and the like (ROADMAP-3 item 90)
    except TargetError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    from .scan.scan_core import refuse_bad_core

    problem = refuse_bad_core(args)
    if problem:
        print(f"bridgeforge: {problem}.", file=sys.stderr)
        return 2
    registered = dispatch(args)
    return 2 if registered is None else registered

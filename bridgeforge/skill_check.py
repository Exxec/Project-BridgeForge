"""`skill-check`: does what the skills and guides tell a session to type still work? (ROADMAP-3 126.1)

It reads Markdown as an agent would follow it and compares it with this checkout. Nothing an example says is run.

- **commands**: every `bridgeforge ...` in a code span or a code block, and every span that begins with one of its command names, must name a command, a subcommand and options that exist.
  A whole line in a code block is also parsed as the command line would (its placeholders filled in), so a missing required option or a wrong choice is found too;
- **scripts**: `python tools/x.py --flag` and the like: the file must be there and the flag must stand in its text;
- **paths**: a path below one of the repository's folders must exist (names with a placeholder are passed over); `scripts/...` is looked for beside the skill;
- **versions**: a `ruff@X` must be the one `pyproject.toml` pins;
- **rules**: no advice against the house rules: rewriting a pushed branch (123.2), merging a head nobody named, the shared stash, throwing away what is not committed. A sentence that forbids it is fine;
- **discovery**: the repository's skills and their Codex entries must match (`tools/sync_skills.py`).

An option called by its short form (`--app` for `--apply`) counts as unknown, as argparse accepts it only by luck. Exit 1 with a finding, 2 when a named file cannot be read.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from .paths import checkout_root

GUIDES = ("CLAUDE.md", "docs/BRIDGEFORGE_REVIVAL_GUIDE.md")
FOLDERS = ("bridgeforge", "docs", "tests", "tools", "probe-mod", ".github", ".claude", ".agents", "changelog.d", "mod-changelog.d")
CONTINUED = ("\\", "`")  # the last character of a line that goes on, in Bash and in PowerShell
SAMPLE = "1"  # stands for a placeholder: a number, a name and a path in one
_FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", re.M | re.S)
_SPAN = re.compile(r"(?<!`)`([^`]+)`(?!`)")
_PROGRAM = re.compile(r"^(?:\S*python\S*\s+-m\s+)?bridgeforge\s+(?=\S)")
_SCRIPT = re.compile(r"\b(?:tools|tests)/[\w./-]+\.py\b")
_FLAG = re.compile(r"^--[a-z][\w-]*$")
_PATH = re.compile(rf"^(?:{'|'.join(map(re.escape, FOLDERS))}|scripts)/[\w./-]*$")
_ALLOWED = re.compile(r"\b(?:never|not|no|don't|instead of|without|refuses?|forbidden)\b", re.I)
RULES = (
    (re.compile(r"\bgit push\b[^\n`;&|]*\s(?:--force(?:-with-lease)?|-f)\b"), "a pushed branch is never rewritten: merge main into it and push plainly"),
    (re.compile(r"\bgit rebase\b(?! --abort)"), "a pushed branch is never rebased: merge main into it"),
    (re.compile(r"\bgh pr merge\b(?![^\n`]*--match-head-commit)[^\n`]*\S"), "name the commit that was checked: --match-head-commit"),
    (re.compile(r"\bgh pr merge\b[^\n`]*--admin\b"), "a merge does not go around its checks"),
    (re.compile(r"\bgit stash(?: pop| save| push(?![^\n`]* -m)|(?=[ \t]*(?:[;&|`\n]|$)))"), "the stash is shared by every worktree: a work-in-progress commit, or a named stash applied by its id"),
    (re.compile(r"\bgit (?:reset --hard|clean -\w*f\w*)\b"), "this throws away work that is not committed; look at it first"),
)


@dataclass(frozen=True)
class Problem:
    file: str
    line: int
    kind: str
    text: str
    why: str


@dataclass(frozen=True)
class Code:
    line: int
    text: str
    whole: bool  # a line of a code block, not a mention in a sentence


def code_of(text: str) -> Iterator[Code]:
    """The lines of the code blocks, continuations joined, and the code spans of everything else."""
    blank = list(text)
    for block in _FENCE.finditer(text):
        line = text.count("\n", 0, block.start(1)) + 1
        held: list[tuple[int, str]] = []
        for number, row in enumerate(block[1].splitlines(), line):
            if held and (held[-1][1].endswith(CONTINUED) or re.match(r"\s+(?:--|\[--)", row)):
                held[-1] = (held[-1][0], f"{held[-1][1].rstrip(''.join(CONTINUED))} {row.strip()}")
            else:
                held.append((number, row.strip()))
        yield from (Code(number, row, True) for number, row in held if row)
        for at in range(block.start(), block.end()):
            if blank[at] != "\n":
                blank[at] = " "
    rest = "".join(blank)
    for span in _SPAN.finditer(rest):
        if "\n\n" not in span[1]:
            yield Code(rest.count("\n", 0, span.start()) + 1, " ".join(span[1].split()), False)


def words_of(command: str) -> list[str]:
    """The words of one command, up to a comment, a pipe or a second command; placeholders become SAMPLE, an optional part counts as given."""
    command = re.sub(r"<[^<>]*>", SAMPLE, command)
    words = []
    for word in re.findall(r"""(?:"[^"]*"|'[^']*'|[^\s"'])+""", command):
        if word in ("|", "||", "&&", ";", "&", ">", ">>", "<", "2>&1") or word.startswith("#"):
            break
        ends = word.endswith(";")
        word = re.sub(r"""(["'])\.\.\.\1""", SAMPLE, word.strip("[];")).replace('"', "").replace("'", "")
        if word and word != "...":
            words.append(word.removesuffix("...") or SAMPLE)
        if ends:
            break
    return words


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser] | None:
    return next((dict(action.choices) for action in parser._actions if isinstance(action, argparse._SubParsersAction)), None)


def _descend(parser: argparse.ArgumentParser, words: list[str]) -> tuple[list[argparse.ArgumentParser], str | None]:
    """(the parsers these words pass through, the word that should have been a subcommand and is none)."""
    passed = [parser]
    for word in words:
        choices = _subcommands(passed[-1])
        if choices is None or word.startswith("-"):
            break
        if word in choices:
            passed.append(choices[word])
        elif re.fullmatch(r"[a-z][a-z0-9-]*", word):
            return passed, word
        else:
            break
    return passed, None


def _parsed(parser: argparse.ArgumentParser, words: list[str]) -> str | None:
    """What argparse says against the whole line, unless it is only about a placeholder."""
    said = io.StringIO()
    try:
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            parser.parse_args(words)
    except SystemExit as exc:
        error = said.getvalue().strip().splitlines()[-1:] or [""]
        reason = error[0].partition("error: ")[2]
        named = re.search(r"invalid (?:choice|\S+ value): '([^']*)'", reason)
        placeholder = named is not None and (named[1] == SAMPLE or named[1].isupper() or "|" in named[1])
        return None if exc.code in (0, None) or placeholder else reason
    return None


def check_command(parser: argparse.ArgumentParser, words: list[str], whole: bool) -> list[str]:
    passed, unknown = _descend(parser, words)
    if unknown is not None:
        return [f"there is no {'command' if len(passed) == 1 else 'subcommand'} {unknown}"]
    known = {option for part in passed for action in part._actions for option in action.option_strings}
    after = words[words.index("--"):] if "--" in words else []  # what follows a bare -- belongs to another program
    flags = [flag for word in words[: len(words) - len(after)] if _FLAG.match(flag := word.partition("=")[0].partition("|")[0].rstrip(",.:"))]
    if gone := [flag for flag in flags if flag not in known]:
        return [f"{' '.join(words[: len(passed) - 1])} has no {flag}" for flag in gone]
    reason = _parsed(parser, [word.partition("|")[0] if word.startswith("--") else word for word in words]) if whole and len(passed) > 1 and "…" not in words else None
    return [reason] if reason else []


def _script_problems(root: Path, text: str) -> list[str]:
    found = _SCRIPT.search(text)
    if not found or found[0].endswith("test_x.py") or not re.search(r"python\S*\s+\S*$|^$", text[: found.start()]):
        return []
    script = root / found[0]
    if not script.is_file():
        return [f"{found[0]} is not there"] if found.start() else []  # named alone it is a path, and told as one
    source = script.read_text(encoding="utf-8", errors="replace")
    return [f"{found[0]} has no {word}" for word in words_of(text[found.end():]) if _FLAG.match(word) and f'"{word}"' not in source and f"'{word}'" not in source]


def _path_problems(root: Path, beside: Path, text: str) -> list[str]:
    first = text.split()[0] if text.split() else ""
    if not _PATH.match(first) or re.search(r"test_x\.py$|\.\.\.|/[A-Z]+/", first):
        return []
    places = [root / first] if not first.startswith("scripts/") else [beside / first, *(skill / first for skill in (root / ".claude" / "skills").glob("*") if beside == root)]
    return [] if any(place.exists() for place in places) else [f"{first} is not there"]  # a guide of the root speaks of every skill's scripts


def pinned_ruff(root: Path) -> str | None:
    try:
        found = re.search(r'required-version\s*=\s*"==([\d.]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"))
    except OSError:
        return None  # no checkout: an installed package pins nothing
    return found[1] if found else None


def _sentence(text: str, start: int, end: int) -> str:
    before, after = text[:start], text[end:]
    begin = max(before.rfind(mark) for mark in (". ", ".\n", "\n\n", "\n- ", ":\n", "; "))
    stop = min((at for mark in (". ", ".\n", "\n\n", "\n- ", "; ") if (at := after.find(mark)) >= 0), default=len(after))
    return before[begin + 1:] + text[start:end] + after[:stop]


def check_text(name: str, text: str, parser: argparse.ArgumentParser, root: Path, beside: Path) -> list[Problem]:
    problems: list[Problem] = []
    commands = _subcommands(parser) or {}
    for code in code_of(text):
        found: list[tuple[str, str]] = []
        program = _PROGRAM.match(code.text)
        if program:
            found += [("command", why) for why in check_command(parser, words_of(code.text[program.end():]), code.whole)]
        elif not code.whole and code.text.split()[:1] and code.text.split()[0] in commands and " --" in code.text:
            found += [("command", why) for why in check_command(parser, words_of(code.text), False)]
        found += [("script", why) for why in _script_problems(root, code.text)]
        found += [("path", why) for why in _path_problems(root, beside, code.text)]
        problems += [Problem(name, code.line, kind, code.text[:160], why) for kind, why in found]
    pin = pinned_ruff(root)
    for used in re.finditer(r"\bruff@(\d[\d.]*\d)", text):
        if pin and used[1] != pin:
            problems.append(Problem(name, text.count("\n", 0, used.start()) + 1, "version", used[0], f"pyproject.toml pins {pin}"))
    for pattern, why in RULES:
        for used in pattern.finditer(text):
            if not _ALLOWED.search(_sentence(text, used.start(), used.end())):
                problems.append(Problem(name, text.count("\n", 0, used.start()) + 1, "rule", used[0].strip(), why))
    return sorted(set(problems), key=lambda row: (row.file, row.line, row.kind, row.why))


def _discovery(root: Path) -> list[Problem]:
    """What `tools/sync_skills.py` says; it is a script of the checkout, not a part of the package."""
    script = root / "tools" / "sync_skills.py"
    spec = importlib.util.spec_from_file_location("_bf_sync_skills", script) if script.is_file() else None
    if spec is None or spec.loader is None:
        return []
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [Problem("tools/sync_skills.py", 0, "discovery", "", str(said)) for said in module.sync(root)]


def default_files(root: Path, home: Path) -> list[Path]:
    """The repository's skills and guides, then this machine's own skills."""
    return [*(root / guide for guide in GUIDES if (root / guide).is_file()), *sorted((root / ".claude" / "skills").glob("*/*.md")), *sorted((home / ".claude" / "skills").glob("*/*.md"))]


def skill_check(root: Path, files: list[Path], *, discovery: bool = True) -> dict:
    from .cli import build_parser

    parser = build_parser()
    problems: list[Problem] = []
    for file in files:
        name = file.relative_to(root).as_posix() if file.is_relative_to(root) else str(file)
        problems += check_text(name, file.read_text(encoding="utf-8"), parser, root, file.parent)
    if discovery:
        problems += _discovery(root)
    return {"schema_version": 1, "mode": "SKILL_CHECK", "files": len(files), "problems": [asdict(problem) for problem in problems]}


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("skill-check", help="compare the commands, options, scripts, paths and versions that skills and guides name with this checkout, and look for advice against the house rules; nothing is run; exit 1: something no longer fits")
    command.add_argument("files", nargs="*", type=Path, metavar="FILE", help="Markdown files (default: CLAUDE.md, the revival guide, this repository's skills and those in ~/.claude/skills)")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    root = checkout_root()
    files = [Path(file).absolute() for file in args.files] or default_files(root, Path.home())
    if not files:
        print("bridgeforge: no skill or guide was found to check; name a file", file=sys.stderr)
        return 2
    try:
        result = skill_check(root, files, discovery=not args.files)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for row in result["problems"]:
            print(f"{row['file']}:{row['line']}: {row['kind']}: {row['why']}" + (f"\n    {row['text']}" if row["text"] else ""))
        print(f"{result['files']} file(s), {len(result['problems'])} problem(s)")
    return 1 if result["problems"] else 0

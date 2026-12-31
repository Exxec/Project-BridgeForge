"""`skill-check`: does what the skills and guides tell a session to type still exist? (ROADMAP-3 126.1)

It reads Markdown as an agent would follow it and compares it with this checkout. Nothing an example says is run.

- **commands**: every `bridgeforge ...` in a code span or block, every span that begins with one of its command names, and every option that stands alone in a span must name a command, a
  subcommand and options that exist. A whole line in a block is also parsed as the command line would (its placeholders filled in), so a missing required option or a wrong choice is
  found too. A name that was taken away (`tests/retired_commands.json`, which `python -m tests.test_cli_golden --write` keeps) is found wherever a span begins with it;
- **scripts**: a Python script or a `-m tests.x` module that is started must be there, and its flags must stand in its text;
- **paths**: a path below one of the repository's folders, in a code span, a block or a link, must exist; `scripts/...` is looked for beside the skill;
- **versions**: a `ruff@X` must be the one `pyproject.toml` pins;
- **rules**: no advice against the house rules: rewriting a pushed branch (123.2), merging a head nobody named, the shared stash, throwing away what is not committed. Words that forbid
  it just before or after it, or on the line that opens its list, make it fine;
- **discovery**: the repository's skills and their Codex entries must match (`tools/sync_skills.py`).

What it passes over: names with a placeholder in them, the options of PowerShell and shell scripts, an option alone that belongs to another program (`FOREIGN`), indented code without a fence, and
whether an example does what the sentence says. An option called by its short form (`--app` for `--apply`) counts as unknown: argparse accepts it only by luck.
Exit 1 with a finding, 2 when a file cannot be read.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import types
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from .paths import checkout_root

GUIDES = ("CLAUDE.md", "docs/BRIDGEFORGE_REVIVAL_GUIDE.md")
FOLDERS = ("bridgeforge", "docs", "tests", "tools", "probe-mod", ".github", ".claude", ".agents", "changelog.d", "mod-changelog.d")
RETIRED = Path("tests") / "retired_commands.json"
CONTINUED = ("\\", "`")  # the last character of a line that goes on, in Bash and in PowerShell
SAMPLE = "1"  # stands for a placeholder: a number, a name and a path in one
OUTPUT_OPTIONS = {"--write", "--to", "--out", "--out-dir", "--output", "--report", "--keep", "-o"}  # what follows need not be there yet
FOREIGN = {"--force-with-lease", "--java-home", "--match-head-commit", "--no-merge", "--no-verify", "--ps-recorder", "--ff-only", "--exit-status", "--all", "--staged", "--porcelain",
           "--proc", "--safe-mode", "--sets", "--shard", "--suite-line", "--timings", "--restricted", "--jobs", "--help"}
_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)
_OPEN = re.compile(r"^[ \t>]*(?:[-*+]\s+|\d+\.\s+)?(`{3,}|~{3,})[^`]*$")
_FLAG = re.compile(r"^--[a-z][\w-]*$")
_PATH = re.compile(rf"^(?:{'|'.join(map(re.escape, FOLDERS))}|scripts)/[\w./-]*$")
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)\s]*)?\)")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_REDIRECTS = (">", ">>", "<", "2>&1", "2>")
_ENDS = ("|", "||", "&&", ";", "&")
_STRONG = r"\b(?:never|do not|don't|must not|should not|shouldn't|cannot|can't|avoid|instead of|rather than|refus\w+|forbid\w*|banned|prohibited|not allowed)\b"
_BEFORE = re.compile(_STRONG + r"[^.!?]{0,80}$|\b(?:no|not)\s+(?:an?\s+)?[`\"*]*$", re.I)
_AFTER = re.compile(r"^[^.!?\n]{0,60}\b(?:is|are|was|were)\s+(?:forbidden|refused|banned|prohibited|(?:never|not)\s+(?:used|allowed|run|typed|permitted|an option|ok|okay|safe|right|needed|the (?:way|answer|fix)|to be)\b)", re.I)
_CONDITION = re.compile(r"\b(?:if|when|once)\b[^,:;`]*[,:]", re.I)  # "if the push is refused, use X" recommends X
_NO_WORRY = re.compile(r"\b(?:do not|don't|never)\s+(?:worry|wait|panic|hesitate|fear)\b", re.I)
_PREFIXES = ("$", ">", "PS>", "uv", "uvx", "run", "time", "nohup", "timeout", "start", "sudo", "if", "then", "do", "exec", "call", "&", "!")
_ITEM = re.compile(r"\s*(?:[-*+]|\d+\.)\s")
_GIT = r"\bgit(?:\s+-[Cc]\s+\S+)*\s+"
_ON_LINE = r"[^\n`;&|]*"
RULES = (
    (re.compile(_GIT + r"push\b" + _ON_LINE + r"\s(?:--force(?:-with-lease)?(?![\w-])|--mirror\b|-(?!-)\w*f\w*\b|\+\w)"), "a pushed branch is never rewritten: merge main into it and push plainly"),
    (re.compile(_GIT + r"(?:rebase\b(?!\s+--(?:abort|continue|skip|quit)\b)|pull\b" + _ON_LINE + r"\s--rebase\b)"), "a pushed branch is never rebased: merge main into it"),
    (re.compile(r"\bgh\s+pr\s+merge\s+(?=[<\d$\"'A-Z-])(?!--help)(?!" + _ON_LINE + r"--match-head-commit)" + _ON_LINE), "name the commit that was checked: --match-head-commit"),
    (re.compile(r"\bgh\s+pr\s+merge\b" + _ON_LINE + r"--admin\b"), "a merge does not go around its checks"),
    (re.compile(_GIT + r"stash(?:\s+(?:pop|save|drop|clear|-u|--include-untracked)\b|\s+push\b(?!" + _ON_LINE + r"\s-m\b)|(?=[ \t]*(?:[;&|`\n]|$)))"), "the stash is shared by every worktree: a work-in-progress commit, or a named stash applied by its id"),
    (re.compile(_GIT + r"(?:reset\b" + _ON_LINE + r"\s--hard\b|clean\b" + _ON_LINE + r"\s(?:-(?!-)\w*f\w*\b|--force\b)|(?:checkout\s+(?:\S+\s+)?--|restore)\s+\.(?=[\s`;]|$))"), "this throws away work that is not committed; look at it first"),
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


def _blocks(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]], int | None]:
    """(the lines of code blocks, continuations joined; the paragraphs of everything else; the line of a fence that is never closed), each with its line number."""
    code: list[tuple[int, str]] = []
    prose: list[tuple[int, str]] = []
    fence, opened, joins, fresh = "", 0, False, True
    for number, row in enumerate(text.splitlines(), 1):
        opens = _OPEN.match(row)
        if fence:
            if opens and opens[1][0] == fence[0] and len(opens[1]) >= len(fence) and row.strip(" \t>") == opens[1]:
                fence = ""
            elif code and (joins or code[-1][0] > opened and re.match(r"\s+(?:--|\[--)", row)):
                code[-1] = (code[-1][0], f"{code[-1][1].rstrip(''.join(CONTINUED))} {row.strip()}")
                joins = row.endswith(CONTINUED)
            elif row.strip():
                code.append((number, row.strip(" \t>")))
                joins = row.endswith(CONTINUED)
        elif opens:
            fence, opened, joins, fresh = opens[1], number, False, True
        elif not row.strip():
            fresh = True
        elif fresh:
            prose.append((number, row))
            fresh = False
        else:
            prose[-1] = (prose[-1][0], f"{prose[-1][1]}\n{row}")
    return code, prose, opened if fence else None


def code_of(text: str) -> Iterator[Code]:
    """The lines of the code blocks and the code spans of everything else. A span ends with its paragraph, so a stray backtick spoils no other one."""
    code, prose, _open = _blocks(text)
    yield from (Code(number, row, True) for number, row in code)
    for number, paragraph in prose:
        for span in _SPAN.finditer(paragraph):
            yield Code(number + paragraph.count("\n", 0, span.start()), " ".join(span[2].split()), False)


def commands_of(text: str) -> list[list[str]]:
    """The words of each command on a line, up to a comment. Placeholders become SAMPLE, optional parts count as given and alternatives all as said."""
    text = re.sub(r"<[^<>]*>", SAMPLE, text)
    text = re.sub(r"(?<=[\w\])}\"'])\s*[|,/]\s*(?=\[?--[a-z])", " ", text)  # --a|--b, [--a | --b], --a/--b
    found: list[list[str]] = [[]]
    depth = 0
    for word in re.findall(r"""(?:"[^"]*"|'[^']*'|[^\s"'])+""", text):
        bare = re.sub(r""""[^"]*"|'[^']*'""", "", word)
        if word.startswith("#"):
            break
        if word in _ENDS:
            if not depth or word in ("&&", "||"):  # inside ( ) a new command starts too; an alternative is never written so
                found.append([])
            continue
        depth = max(0, depth + sum(map(bare.count, "[{(")) - sum(map(bare.count, "]})")))
        ends = bare.endswith(";") and not depth
        word = re.sub(r"""(["'])\.\.\.\1""", SAMPLE, word.strip("[];")).replace('"', "").replace("'", "")
        word = word.rstrip(")") if "(" not in word else word
        if word and word != "...":
            found[-1].append(word.removesuffix("...") or SAMPLE)
        if ends:
            found.append([])
    return [words for words in found if words]


def program_words(words: list[str]) -> list[str] | None:
    """What follows `bridgeforge` where it is what the line starts: after an environment, a prompt, `uv run` or a Python's `-m`. None: another program."""
    at = next((number for number, word in enumerate(words) if re.split(r"[/\\]", word.lstrip("$(`"))[-1].removesuffix(".exe") == "bridgeforge"), None)
    if at is None:
        return None
    before = words[:at]
    if "-m" in before:
        before = before[: before.index("-m")] if before[-1] == "-m" else ["another"]
        return words[at + 1:] if len(before) <= 6 else None
    return words[at + 1:] if all(word.lstrip("(") in ("", *_PREFIXES) or re.match(r"\w+=|\d+[smh]?$|-\w+$", word) for word in before) else None


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser] | None:
    return next((dict(action.choices) for action in parser._actions if isinstance(action, argparse._SubParsersAction)), None)


def _every_option(parser: argparse.ArgumentParser) -> set[str]:
    own = {option for action in parser._actions for option in action.option_strings}
    return own.union(*(_every_option(child) for child in (_subcommands(parser) or {}).values()))


def _descend(parser: argparse.ArgumentParser, words: list[str]) -> tuple[list[argparse.ArgumentParser], str | None]:
    """(the parsers these words pass through, the word that should have been a subcommand and is none)."""
    passed = [parser]
    for word in words:
        choices = _subcommands(passed[-1])
        if choices is None or word.startswith("-"):
            break
        parts = word.rstrip(",.:").split("|")
        if all(part in choices for part in parts):
            passed.append(choices[parts[0]])
        elif gone := [part for part in parts if part not in choices and re.fullmatch(r"[A-Za-z][\w-]*", part) and not part.isupper()]:
            return passed, gone[0]
        else:
            break
    return passed, None


def _parsed(parser: argparse.ArgumentParser, words: list[str]) -> str | None:
    """What argparse says against the whole line. A placeholder it stumbles over is filled in with something it takes, and the rest is read on."""
    for _try in range(12):
        said = io.StringIO()
        try:
            with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
                parser.parse_args(words)
            return None
        except SystemExit as exc:
            if exc.code in (0, None):
                return None
        shown = _ANSI.sub("", said.getvalue()).strip()
        reason = shown.rpartition("error: ")[2] or shown
        if "not allowed with argument" in reason:  # `[--a] [--b]`, one or the other
            return None
        named = re.search(r"invalid (choice|\S+ value): '([^']*)'(?:, maybe you meant '[^']*'\?)?(?: \(choose from (.*)\))?", reason)
        if not named or named[2] not in words:
            return reason
        choices = [choice.strip(" '") for choice in (named[3] or "").split(",") if choice.strip(" '")]
        if named[1] == "choice":
            loud = any(choice.isupper() for choice in choices)
            if [part for part in named[2].split("|") if part not in choices and part != SAMPLE and not (part.isupper() and not loud) and not part.startswith("{")] or not choices:
                return reason
        elif named[2] == SAMPLE:
            return None  # it wants a date or the like, which no sample is
        words = [choices[0] if named[1] == "choice" and word == named[2] else SAMPLE if word == named[2] else word for word in words]
    return None


def check_command(parser: argparse.ArgumentParser, words: list[str], whole: bool) -> list[str]:
    words = words[: next((at for at, word in enumerate(words) if word in _REDIRECTS), len(words))]
    passed, unknown = _descend(parser, words)
    if unknown is not None:
        return [f"there is no {'command' if len(passed) == 1 else 'subcommand'} {unknown}"]
    known = {option for part in passed for action in part._actions for option in action.option_strings}
    own = words[: words.index("--")] if "--" in words else words  # what follows a bare -- belongs to another program
    flags = [flag for word in own if _FLAG.match(flag := word.partition("=")[0].rstrip(",.:)}"))]
    if gone := [flag for flag in flags if flag not in known]:
        return [f"{' '.join(words[: len(passed) - 1]) or 'bridgeforge'} has no {flag}" for flag in gone]
    reason = _parsed(parser, words) if whole and len(passed) > 1 and "…" not in words else None
    return [reason] if reason else []


def _script_problems(root: Path, beside: Path, words: list[str]) -> list[str]:
    """A Python script or test module that these words start: is it there, and does its text know the flags?"""
    for number, word in enumerate(words):
        module = number and words[number - 1] == "-m" and re.fullmatch(r"(?:tests|bridgeforge)\.[\w.]+", word)
        name = word.replace(".", "/") + ".py" if module else word.removeprefix("./").replace("\\", "/")
        if not module and not (name.endswith(".py") and _PATH.match(name)) or _is_example(name):
            continue
        script = next((place for place in _places(root, beside, name) if place.is_file()), None)
        if script is None:
            return [f"{name} is not there"] if module else []  # a path is told as one
        source = script.read_text(encoding="utf-8", errors="replace")
        flags = [flag for after in words[number + 1:] if _FLAG.match(flag := after.partition("=")[0].rstrip(",.:)}"))]
        return [f"{name} has no {flag}" for flag in flags if f'"{flag}"' not in source and f"'{flag}'" not in source and flag != "--help"]
    return []


def _is_example(path: str) -> bool:
    return bool(re.search(r"test_x\.py$|\.\.\.|/[A-Z]+(?:/|$)|[<>*{}]|/1(?:[./]|$)", path))


def _places(root: Path, beside: Path, path: str) -> list[Path]:
    """Where a path may lie. A guide of the root speaks of every skill's scripts."""
    if not path.startswith("scripts/"):
        return [root / path]
    return [beside / path, *(skill / path for skill in sorted((root / ".claude" / "skills").glob("*")) if beside == root)]


def _path_problems(root: Path, beside: Path, words: list[str]) -> list[str]:
    gone = []
    for number, word in enumerate(words):
        path = re.sub(r"(?::\d+(?:-\d+)?|#[\w-]+)$", "", word.replace("\\", "/").removeprefix("./").rstrip(",.:;)"))
        if _PATH.match(path) and not _is_example(path) and not (number and words[number - 1] in (*OUTPUT_OPTIONS, ">", ">>")) and not any(place.exists() for place in _places(root, beside, path)):
            gone.append(f"{path} is not there")
    return gone


def pinned_ruff(root: Path) -> str | None:
    try:
        found = re.search(r'required-version\s*=\s*"==([\d.]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"))
    except OSError:
        return None  # no checkout: an installed package pins nothing
    return found[1] if found else None


def _said_of_it(words: str) -> str:
    """The words without those that forbid something else: the condition before the advice, and "don't worry"."""
    return _NO_WORRY.sub("", _CONDITION.sub("", words))


def _forbidden(text: str, start: int, end: int, in_block: bool) -> bool:
    """Whether the words around it speak against it: its line in a block, else its sentence or the line that opens its list."""
    line_start = text.rfind("\n", 0, start) + 1
    if in_block:
        comment = text[end:].partition("\n")[0].partition("#")[2]
        return bool(_BEFORE.search(_said_of_it(text[line_start:start])) or re.search(_STRONG, _said_of_it(re.sub(r"\b(?:if|when|once)\b.*", "", comment, flags=re.I)), re.I))
    before = re.sub(r"\b(?:e\.g\.|i\.e\.)", "", text[text.rfind("\n\n", 0, start) + 1:start])
    sentence = re.split(r"[.!?;]\s|(?:^|\n)#[^\n]*|\n\s*(?:[-*+]|\d+\.|\|)\s", before)[-1]
    if _BEFORE.search(_said_of_it(sentence)) or _AFTER.match(text[end:]):
        return True
    if not _ITEM.match(text[line_start:]):
        return False
    above = text[:line_start].splitlines()
    while above and (not above[-1].strip() or _ITEM.match(above[-1])):
        above.pop()
    return bool(above and above[-1].rstrip(" *").endswith(":") and re.search(_STRONG, above[-1], re.I))


def _rule_problems(name: str, text: str) -> list[Problem]:
    joined = re.sub(r"[\\`]\n", "  ", text)  # a wrapped command is one line; every place stays where it is
    block_lines = {number for number, _row in _blocks(text)[0]}
    problems = []
    for pattern, why in RULES:
        for used in pattern.finditer(joined):
            line = text.count("\n", 0, used.start()) + 1
            if not _forbidden(joined, used.start(), used.end(), line in block_lines):
                problems.append(Problem(name, line, "rule", used[0].strip(), why))
    return problems


def retired_names(root: Path) -> list[str]:
    path = root / RETIRED
    return list(json.loads(path.read_text(encoding="utf-8"))["commands"]) if path.is_file() else []


def _command_problems(parser: argparse.ArgumentParser, code: Code, retired: list[str], options: set[str]) -> list[str]:
    commands = _subcommands(parser) or {}
    below = {name for command in commands.values() for name in _subcommands(command) or {}}  # `record --accept`, without its command
    found: list[str] = []
    for words in commands_of(code.text):
        asked = program_words(words)
        if asked:
            found += check_command(parser, asked, code.whole)
        elif asked is None and not code.whole:
            text = " ".join(words)
            if gone := next((name for name in retired if text == name or text.startswith(f"{name} ")), None):
                found.append(f"{gone} was taken away")
            elif words[0] in commands and re.fullmatch(r"[\w.-]+", words[0]):
                found += check_command(parser, words, False) if len(words) > 1 else []
            elif words[0].startswith("--") or words[0] in below:
                found += [f"no command has {flag}" for word in words if _FLAG.match(flag := word.partition("=")[0].rstrip(",.:)}")) and flag not in options | FOREIGN]
            elif re.fullmatch(r"[a-z]+(?:-[a-z0-9]+)+", words[0]) and any(word in options for word in words[1:]):
                found.append(f"there is no command {words[0]}")
    return found


def check_text(name: str, text: str, parser: argparse.ArgumentParser, root: Path, beside: Path) -> list[Problem]:
    problems: list[Problem] = []
    retired, options = retired_names(root), _every_option(parser)
    for code in code_of(text):
        found = [("command", why) for why in _command_problems(parser, code, retired, options)]
        for words in commands_of(code.text):
            found += [("script", why) for why in _script_problems(root, beside, words)]
            found += [("path", why) for why in _path_problems(root, beside, words)]
        problems += [Problem(name, code.line, kind, code.text[:160], why) for kind, why in found]
    code_lines, prose, unclosed = _blocks(text)
    if unclosed is not None:
        problems.append(Problem(name, unclosed, "text", "", "this code block is never closed, so what follows it could not be read rightly"))
    for number, paragraph in prose:
        for link in _LINK.finditer(re.sub(r"`[^`\n]*`", lambda span: " " * len(span[0]), paragraph)):
            target = link[1]
            if "://" not in target and not target.startswith(("mailto:", "/")) and not _is_example(target) and not (beside / target).exists() and not (root / target).exists():
                problems.append(Problem(name, number + paragraph.count("\n", 0, link.start()), "path", link[0], f"{target} is not there"))
    pin = pinned_ruff(root)
    for used in re.finditer(r"\bruff@(\d[\d.]*\d)", text):
        if pin and used[1] != pin:
            problems.append(Problem(name, text.count("\n", 0, used.start()) + 1, "version", used[0], f"pyproject.toml pins {pin}"))
    return sorted({*problems, *_rule_problems(name, text)}, key=lambda row: (row.file, row.line, row.kind, row.why))


def _discovery(root: Path) -> list[Problem]:
    """What `tools/sync_skills.py` says; it is a script of the checkout, not a part of the package. Compiled here, so that no cache is written."""
    script = root / "tools" / "sync_skills.py"
    if not script.is_file():
        return []
    module = types.ModuleType("_bf_sync_skills")
    module.__file__ = str(script)
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), module.__dict__)  # noqa: S102 - this repository's own script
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
    except (OSError, ValueError, KeyError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for row in result["problems"]:
            print(f"{row['file']}:{row['line']}: {row['kind']}: {row['why']}" + (f"\n    {row['text']}" if row["text"] else ""))
        print(f"{result['files']} file(s), {len(result['problems'])} problem(s)")
    return 1 if result["problems"] else 0

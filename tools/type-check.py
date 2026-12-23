"""Type-check bridgeforge/ with a pinned mypy; a file may not gain type errors (ROADMAP-3 105.4).

    python tools/type-check.py           # what CI runs
    python tools/type-check.py --write   # record lower counts after fixing errors; refuses a higher one

`tests/type_check_baseline.json` holds the number of errors per file. A file it does not list must have none, which covers every
new file. The version is pinned here, and the Python version and platform in `[tool.mypy]` of pyproject.toml, because each
changes the counts. Standard library only: mypy runs through `uvx`, as ruff does.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "type_check_baseline.json"
MYPY = "mypy==2.5.0"
ERROR = re.compile(r"^(?P<file>[^:\n]+\.pyi?):\d+: error: ")
# The last line of a run that finished; anything else (a crash, a bad option, no uvx) must not read as "no errors".
FINISHED = re.compile(r"^(Success: no issues found in \d+ source files?|Found (?P<errors>\d+) errors? in \d+ files? \(checked \d+ source files?\))$")


class TypeCheckError(RuntimeError):
    pass


def errors_by_file(output: str) -> dict[str, list[str]]:
    lines = output.strip().splitlines()
    finished = FINISHED.match(lines[-1].strip()) if lines else None
    if finished is None:
        raise TypeCheckError("mypy did not finish:\n" + "\n".join(lines[-15:]))
    found: dict[str, list[str]] = {}
    for line in lines:
        match = ERROR.match(line)
        if match:
            found.setdefault(match["file"].replace("\\", "/"), []).append(line)
    read, reported = sum(map(len, found.values())), int(finished["errors"] or 0)
    if read != reported:
        raise TypeCheckError(f"mypy reported {reported} error(s) and {read} could be read from its output")
    return found


def compare(found: dict[str, list[str]], baseline: dict[str, int]) -> tuple[list[str], list[str]]:
    """The files with more errors than the baseline allows, and those with fewer."""
    counts = Counter({name: len(lines) for name, lines in found.items()})
    names = sorted(set(counts) | set(baseline))
    return ([name for name in names if counts[name] > baseline.get(name, 0)],
            [name for name in names if counts[name] < baseline.get(name, 0)])


def run_mypy() -> str:
    try:
        done = subprocess.run(["uvx", MYPY], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise TypeCheckError("uvx is not on PATH; install uv (https://docs.astral.sh/uv/)") from exc
    return done.stdout if done.returncode in (0, 1) else f"{done.stdout}\n{done.stderr}\nexit code {done.returncode}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Type-check bridgeforge/; no file may gain type errors.")
    parser.add_argument("--write", action="store_true", help="record lower counts in the baseline")
    args = parser.parse_args(argv)
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["files"]
    try:
        found = errors_by_file(run_mypy())
    except TypeCheckError as exc:
        print(f"type-check: {exc}", file=sys.stderr)
        return 2
    grown, shrunk = compare(found, baseline)
    for name in grown:
        print(f"{name}: {len(found[name])} type error(s), {baseline.get(name, 0)} allowed. All of them, old and new:")
        print("\n".join(f"  {line}" for line in found[name]))
    if grown:
        print("type-check: fix the new errors; the baseline is not raised.")
        return 1
    if shrunk and args.write:
        counts = {name: len(lines) for name, lines in sorted(found.items())}
        BASELINE.write_text(json.dumps({"schema_version": 1, "files": counts}, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"type-check: recorded lower counts for {len(shrunk)} file(s)")
        return 0
    if shrunk:
        print("type-check: fewer errors than the baseline in " + ", ".join(shrunk) + "; run `python tools/type-check.py --write`")
        return 1
    print(f"type-check: OK, {sum(baseline.values())} known error(s) in {len(baseline)} file(s), none new")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

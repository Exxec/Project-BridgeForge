"""What does no test touch? (ROADMAP-3 114.1)

    python tests/behaviour_map.py RECORD.json... [--coverage coverage.json] [--report FILE] [--partial | --write]

The records come from `tests/run_partitioned.py --behaviour` (one per shard and system), the coverage from `python -m coverage json`. Every shard of every system the baseline names must
be there, or its tests would be missing without a word (`--partial`: look at what there is). The lists, each compared with `tests/behaviour_baseline.json`, which names what was
already so when this began:

- **commands never run**: a command of `bridgeforge` no test runs through its command line;
- **commands that never fail**: one that never ends with another code than 0, so no test says what it does with a bad input (a crash is no answer);
- **commands that never work**: one that never ends with 0, for example only run on an empty folder;
- **tests without a check**: a test that ran to its end and called no assertion: it only shows that nothing broke;
- **refusals no test reaches**: a `raise`, a `return 2` or a `parser.error(...)` that coverage never saw executed or was told to leave out, on Ubuntu, where it is measured. One
  on the line of its own `if` is named too: coverage cannot tell. `return 1` (mostly "findings") and `return 2 if ... else 0` are not looked at. Reached is not checked:
  whether a test would notice its absence is what `tests/run_mutants.py` asks.

Also shown, without a limit: the skipped tests, and the programs of `boundaries` that no test really starts, so that only stand-ins speak for them. Exit 1 when one of the
lists has something the baseline has not, 2 when a record cannot be read. `--write` puts today's lists in the baseline, for a person to review as a change.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASELINE = Path("tests") / "behaviour_baseline.json"
ON_ONE_LINE = " (on one line with its condition: coverage cannot tell)"
LISTS = {"commands_never_run": "command(s) no test runs", "commands_that_never_fail": "command(s) no test sees fail", "commands_that_never_work": "command(s) no test sees work",
         "tests_without_a_check": "test(s) that check nothing"}


def merged(records: list[Path], systems: list[str]) -> dict:
    """The records of all shards and systems as one; ValueError when one of `systems` is not there whole. A test that was skipped on one system and ran on the other did run."""
    there: dict[str, set[str]] = {}
    together: dict = {"commands": {}, "programs": set(), "checks": {}, "skipped": {}}
    for path in records:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("schema_version") != 1:
            raise ValueError(f"{path.name} is no record of schema version 1")
        there.setdefault(record["platform"], set()).add(record["shard"])
        for name, ends in record["commands"].items():
            together["commands"].setdefault(name, set()).update(ends)
        together["programs"].update(record["programs"])
        for name, count in record["checks"].items():
            if name not in record["skipped"]:
                together["checks"][name] = max(count, together["checks"].get(name, 0))
        together["skipped"].update(record["skipped"])
    for system in systems:
        found = there.get(system, set())
        number = max((int(shard.partition("/")[2]) for shard in found), default=1)
        if missing := {f"{index}/{number}" for index in range(1, number + 1)} - found:
            raise ValueError(f"no record of {system} shard {', '.join(sorted(missing))}: its tests would be missing without a word")
    together["skipped"] = {name: why for name, why in together["skipped"].items() if name not in together["checks"]}
    return together


def refusals(source: str) -> list[tuple[str, int]]:
    """(function and text, line) of each place where code refuses. A bare `raise` passes on what was refused elsewhere."""
    found: list[tuple[str, int]] = []

    def look(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            inside = f"{where}.{child.name}".lstrip(".") if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else where
            says_two = isinstance(child, ast.Return) and isinstance(child.value, ast.Constant) and child.value.value == 2
            stops = isinstance(child, ast.Expr) and isinstance(child.value, ast.Call) and isinstance(child.value.func, ast.Attribute) and child.value.func.attr == "error" and ast.unparse(child.value.func.value).endswith("parser")
            if isinstance(child, ast.Raise) and child.exc is not None or says_two or stops:
                assert isinstance(child, ast.stmt)
                hidden = isinstance(node, (ast.stmt, ast.ExceptHandler)) and node.lineno == child.lineno
                found.append((f"{where or '<module>'}: {' '.join(ast.unparse(child).split())[:100]}{ON_ONE_LINE if hidden else ''}", child.lineno))
            look(child, inside)

    look(ast.parse(source), "")
    return found


def unreached(coverage: dict, root: Path) -> dict[str, list[tuple[str, int]]]:
    result = {}
    for name, file in sorted(coverage["files"].items()):
        path = root / name.replace("\\", "/")  # stays as it is when the name is a whole path
        missing = {*file["missing_lines"], *file.get("excluded_lines", [])}
        if never := [(text, line) for text, line in refusals(path.read_text(encoding="utf-8-sig")) if line in missing or text.endswith(ON_ONE_LINE)]:
            result[path.relative_to(root).as_posix()] = never
    return result


def look(record: dict, commands: list[str], coverage: dict | None, root: Path) -> dict:
    run = record["commands"]
    return {"commands_never_run": sorted(set(commands) - set(run)), "commands_that_never_fail": sorted(name for name in commands if name in run and not run[name] - {"0", "raised"}),
            "commands_that_never_work": sorted(name for name in commands if name in run and "0" not in run[name]),
            "tests_without_a_check": sorted(name for name, count in record["checks"].items() if not count),
            "unreached_refusals": None if coverage is None else unreached(coverage, root)}


def compare(now: dict, baseline: dict) -> tuple[list[str], list[str]]:
    """(what is new, what the baseline need not name any more)."""
    new, gone = [], []
    for key, words in LISTS.items():
        new += [f"{words[0].upper()}{words[1:]}: {name}" for name in now[key] if name not in baseline[key]]
        gone += [f"{key}: {name}" for name in baseline[key] if name not in now[key]]
    if now["unreached_refusals"] is not None:
        for module in sorted({*now["unreached_refusals"], *baseline["unreached_refusals"]}):
            never, allowed = now["unreached_refusals"].get(module, []), Counter(baseline["unreached_refusals"].get(module, []))
            for text, line in never:
                if allowed[text]:
                    allowed[text] -= 1
                else:
                    new.append(f"Refusal no test reaches: {module} line {line}: {text}")
            gone += [f"unreached_refusals: {module}: {text}" for text in allowed.elements()]
    return new, gone


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("records", type=Path, nargs="+")
    parser.add_argument("--coverage", type=Path, metavar="FILE", help="from `python -m coverage json`; without it the refusals are not looked at")
    parser.add_argument("--report", type=Path, metavar="FILE")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--partial", action="store_true", help="the records are not all there: look at what there is")
    how.add_argument("--write", action="store_true", help="put today's lists in the baseline")
    args = parser.parse_args(argv)
    try:
        from bridgeforge.cli import build_parser
        from tests.behaviour import leaves

        coverage = json.loads(args.coverage.read_text(encoding="utf-8")) if args.coverage else None
        baseline = json.loads((root / BASELINE).read_text(encoding="utf-8"))
        record = merged(args.records, [] if args.partial else baseline["systems"])
        now = look(record, leaves(build_parser()), coverage, root)
        new, gone = compare(now, baseline)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError, SyntaxError) as exc:
        print(f"behaviour_map: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    stand_ins = sorted(set(baseline["boundaries"]) - record["programs"])
    summary = [f"{len(now[key])} {words}" for key, words in LISTS.items()]
    if now["unreached_refusals"] is not None:
        summary.append(f"{sum(map(len, now['unreached_refusals'].values()))} refusal(s) no test reaches")
    lines = [*new, *(f"No test really starts {name}: {baseline['boundaries'][name]}" for name in stand_ins), *(f"The baseline can lose {text}" for text in gone),
             f"{len(record['checks'])} test(s) ran, {len(record['skipped'])} were skipped on every system; " + ", ".join(summary)]
    print("\n".join(lines))
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(page, "a", encoding="utf-8") as out:
            out.write("\n## What no test touches\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
    if args.report:
        args.report.write_text(json.dumps({"schema_version": 1, **now, "stand_ins": stand_ins, "skipped": record["skipped"], "new": new, "gone": gone}, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.write:
        kept = {**baseline, **{key: now[key] for key in LISTS}}
        if now["unreached_refusals"] is not None:
            kept["unreached_refusals"] = {module: [text for text, _line in never] for module, never in now["unreached_refusals"].items()}
        (root / BASELINE).write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"written: {BASELINE.as_posix()}; look at the change before it is committed")
    return 1 if new and not args.write else 0


if __name__ == "__main__":
    raise SystemExit(main())

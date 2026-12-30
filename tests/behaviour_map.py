"""What does no test touch? (ROADMAP-3 114.1)

    python tests/behaviour_map.py RECORD.json... [--coverage coverage.json] [--report FILE] [--write]

The records come from `tests/run_partitioned.py --behaviour` (one per shard and system), the coverage from `python -m coverage json`. Four lists, each compared with
`tests/behaviour_baseline.json`, which names what was already so when this began and may only become shorter:

- **commands never run**: a command of `bridgeforge` no test runs through its command line;
- **commands that never fail**: one that is run and always ends with 0, so no test says what it does with a wrong or a bad input;
- **tests without a check**: a test that ran to its end and called no assertion: it only shows that nothing broke;
- **refusals no test reaches**, counted per module: a `raise`, a `return 2` or a `parser.error(...)` that coverage never saw executed. Reached is not checked: whether a
  test would notice its absence is what `tests/run_mutants.py` asks.

Also shown, without a limit: the skipped tests, and the programs of `boundaries` that no test really starts, so that only stand-ins speak for them. Exit 1 when one of the
lists has something the baseline has not, 2 when a record cannot be read. `--write` puts today's lists in the baseline, for a person to review as a change.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASELINE = Path("tests") / "behaviour_baseline.json"
LISTS = {"commands_never_run": "command(s) no test runs", "commands_that_never_fail": "command(s) no test sees fail", "tests_without_a_check": "test(s) that check nothing"}


def merged(records: list[Path]) -> dict:
    """The records of all shards and systems as one. A test that was skipped on one system and ran on the other did run."""
    together: dict = {"commands": {}, "programs": set(), "checks": {}, "skipped": {}}
    for path in records:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("schema_version") != 1:
            raise ValueError(f"{path.name} is no record of schema version 1")
        for name, ends in record["commands"].items():
            together["commands"].setdefault(name, set()).update(ends)
        together["programs"].update(record["programs"])
        for name, count in record["checks"].items():
            if name not in record["skipped"]:
                together["checks"][name] = max(count, together["checks"].get(name, 0))
        together["skipped"].update(record["skipped"])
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
                found.append((f"{where or '<module>'}: {' '.join(ast.unparse(child).split())[:100]}", child.lineno))
            look(child, inside)

    look(ast.parse(source), "")
    return found


def unreached(coverage: dict, root: Path) -> dict[str, list[str]]:
    result = {}
    for name, file in sorted(coverage["files"].items()):
        relative = Path(name.replace("\\", "/")).as_posix()
        missing = set(file["missing_lines"])
        if missing and (never := [f"line {line}: {text}" for text, line in refusals((root / relative).read_text(encoding="utf-8")) if line in missing]):
            result[relative] = never
    return result


def look(record: dict, commands: list[str], coverage: dict | None, root: Path) -> dict:
    run = record["commands"]
    return {"commands_never_run": sorted(set(commands) - set(run)), "commands_that_never_fail": sorted(name for name in commands if run.get(name) == {"0"}),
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
            never, allowed = now["unreached_refusals"].get(module, []), baseline["unreached_refusals"].get(module, 0)
            if len(never) > allowed:
                new.append(f"Refusal(s) no test reaches: {module} has {len(never)}, {allowed} allowed: " + "; ".join(never))
            elif len(never) < allowed:
                gone.append(f"unreached_refusals: {module} has {len(never)}, not {allowed}")
    return new, gone


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    from bridgeforge.cli import build_parser
    from tests.behaviour import leaves

    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("records", type=Path, nargs="+")
    parser.add_argument("--coverage", type=Path, metavar="FILE", help="from `python -m coverage json`; without it the refusals are not looked at")
    parser.add_argument("--report", type=Path, metavar="FILE")
    parser.add_argument("--write", action="store_true", help="put today's lists in the baseline")
    args = parser.parse_args(argv)
    try:
        record = merged(args.records)
        coverage = json.loads(args.coverage.read_text(encoding="utf-8")) if args.coverage else None
        baseline = json.loads((root / BASELINE).read_text(encoding="utf-8"))
        now = look(record, leaves(build_parser()), coverage, root)
        new, gone = compare(now, baseline)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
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
            kept["unreached_refusals"] = {module: len(never) for module, never in now["unreached_refusals"].items()}
        (root / BASELINE).write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"written: {BASELINE.as_posix()}; look at the change before it is committed")
    return 1 if new and not args.write else 0


if __name__ == "__main__":
    raise SystemExit(main())

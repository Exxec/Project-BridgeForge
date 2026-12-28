"""Every place each kind of fault from docs/WHOLE_REPO_REVIEW_PLAN.md could occur (ROADMAP-3 106.1).

A place listed here is not a fault: it is a place a reviewer must look at and give a verdict (sound, fault, unclear), so that the
review can say how much it covered. The rules are deliberately wide. They cannot see a fault of a kind that is written some other
way, so a reviewer also reads the area itself.

    python tools/review-suspects.py                     counts per area and kind
    python tools/review-suspects.py --area live,rig     the places in those areas, one line each
    python tools/review-suspects.py --kind K2           the places of one kind
    python tools/review-suspects.py --json              everything, for a script
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KINDS = {
    "K1": "nothing found in a file is taken as an answer",
    "K2": "a name is looked for as a piece of text",
    "K3": "a process, thread or pool is started",
    "K4": "a missing or unreadable file gives an empty result",
    "K5": "a stand-in in the tests",
    "K6": "callers of one function differ in an option they pass",
    "K7": "a data file is read without the shared reader",
    "K8": "a rule that sets a finding aside",
    "K9": "a test that also passes when nothing happened",
}
PACKAGES = ("fixers", "escalation", "scan", "save", "bytecode", "genome", "atlas", "corpus", "research", "live", "rig", "probe")
SKIPPED = {"__pycache__", "releases", ".git", ".venv"}

STARTERS = {"Popen", "Thread", "Timer", "Process", "ProcessPoolExecutor", "ThreadPoolExecutor", "Pool"}
READERS = {"read_text", "splitlines", "DictReader", "_log_text", "glob", "rglob", "readlines", "finditer", "findall"}
TEXT_NAMES = re.compile(r"text|line|hint|tag|name|log|message|title|stdout|stderr|output|body|content|source|lower|upper", re.IGNORECASE)
SET_ASIDE = re.compile(r"accept|ignor|exempt|allow|known|harmless|suppress|baseline|skip|benign|whitelist", re.IGNORECASE)
WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_ ]*$")
EMPTY_ASSERTS = {"assertFalse", "assertIsNone", "assertNotIn", "assertNotEqual"}
PATTERNS = {  # Java and PowerShell, read line by line
    ".java": (("K1", r"(isEmpty\(\)|==\s*null|size\(\)\s*==\s*0)"), ("K2", r"\.(contains|indexOf)\(\s*\""), ("K3", r"new Thread|ProcessBuilder|\.exec\("),
              ("K4", r"\bcatch\s*\(")),
    ".ps1": (("K2", r"-(like|match)\b"), ("K3", r"Start-(Process|Job|ThreadJob)"), ("K4", r"SilentlyContinue|catch\s*\{\s*\}")),
}


@dataclass(frozen=True)
class Suspect:
    kind: str
    area: str
    file: str
    line: int
    where: str
    what: str


def area_of(relative: str) -> str:
    parts = relative.split("/")
    if parts[0] == "bridgeforge":
        return parts[1] if len(parts) > 2 and parts[1] in PACKAGES else "root"
    return {"tests": "tests", "tools": "tools", "probe-mod": "probe-mod"}.get(parts[0], "other")


def _name(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _is_empty_value(node: ast.AST | None) -> bool:
    if node is None or isinstance(node, ast.Constant) and node.value in (None, False, "", 0, True):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return isinstance(node, ast.Call) and _name(node.func) in {"set", "dict", "list", "frozenset"} and not node.args


def _tests_absence(test: ast.AST) -> bool:
    """`not found`, `found is None` or `len(found) == 0`, anywhere in a condition."""
    for node in ast.walk(test):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and isinstance(node.operand, (ast.Name, ast.Attribute, ast.Call)):
            return True
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.Is, ast.Eq)) and _is_empty_value(node.comparators[0]):
            return True
    return False


def _tests_file(test: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and _name(n.func) in {"is_file", "exists", "is_dir"} for n in ast.walk(test))


def _gives_nothing(body: list[ast.stmt]) -> bool:
    last = body[-1]
    return isinstance(last, (ast.Continue, ast.Pass)) or isinstance(last, ast.Return) and _is_empty_value(last.value)


class _Module:
    """The suspects of one Python file. `calls` is kept for K6, which compares callers across files."""

    def __init__(self, relative: str, tree: ast.Module):
        self.relative, self.area, self.is_test = relative, area_of(relative), relative.startswith("tests/")
        self.found: list[Suspect] = []
        self.calls: list[tuple[str, frozenset[str], int, str]] = []
        self.functions: dict[str, set[str]] = {}
        self._walk(tree.body, "")

    def _add(self, kind: str, node: ast.AST, where: str, what: str) -> None:
        self.found.append(Suspect(kind, self.area, self.relative, node.lineno, where or "(module)", what))

    def _walk(self, body: list[ast.stmt], where: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                if self.is_test and re.search(r"fake|stub|dummy", node.name, re.IGNORECASE):
                    self._add("K5", node, where, f"class {node.name}")
                self._walk(node.body, f"{where}.{node.name}".strip("."))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(node, f"{where}.{node.name}".strip("."))
            else:
                self._expressions(node, where)

    def _function(self, node: ast.FunctionDef, where: str) -> None:
        if self.is_test:
            if re.match(r"_?(fake|stub)", node.name):
                self._add("K5", node, where, f"function {node.name}")
            if node.name.startswith("test") and self._only_absence(node):
                self._add("K9", node, where, "asserts only that something is absent or empty")
        elif not node.name.startswith("__"):
            self.functions[node.name] = {a.arg for a in [*node.args.kwonlyargs, *node.args.args[len(node.args.args) - len(node.args.defaults):]]}
        reads = any(isinstance(n, ast.Call) and _name(n.func) in READERS for n in ast.walk(node))
        self._expressions(node, where, reads)

    @staticmethod
    def _only_absence(node: ast.FunctionDef) -> bool:
        asserts = [n for n in ast.walk(node) if isinstance(n, ast.Call) and _name(n.func).startswith("assert")]
        return bool(asserts) and all(_name(n.func) in EMPTY_ASSERTS or _name(n.func) == "assertEqual" and any(_is_empty_value(a) for a in n.args[:2])
                                     for n in asserts)

    def _expressions(self, root: ast.AST, where: str, reads: bool = False) -> None:
        for node in ast.walk(root):
            if isinstance(node, ast.Call):
                self._call(node, where)
            elif self.is_test:
                continue
            elif isinstance(node, ast.If):
                self._condition(node, where, reads)
            elif isinstance(node, ast.ExceptHandler) and _gives_nothing(node.body):
                self._add("K4", node, where, "an error gives an empty result")
            elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
                self._membership(node, where)

    def _condition(self, node: ast.If, where: str, reads: bool) -> None:
        if _tests_file(node.test) and _gives_nothing(node.body):
            self._add("K4", node, where, "a missing file gives an empty result")
        elif reads and _tests_absence(node.test):
            self._add("K1", node, where, f"if {ast.unparse(node.test)[:90]}")

    def _membership(self, node: ast.Compare, where: str) -> None:
        left, right = node.left, node.comparators[0]
        text = ast.unparse(right)
        if isinstance(left, ast.Constant) and isinstance(left.value, str) and WORD.match(left.value) and TEXT_NAMES.search(text) and not isinstance(right, (ast.Set, ast.Tuple, ast.List)):
            self._add("K2", node, where, ast.unparse(node)[:110])
        elif SET_ASIDE.search(text):
            self._add("K8", node, where, ast.unparse(node)[:110])

    def _call(self, node: ast.Call, where: str) -> None:
        name = _name(node.func)
        owner = _name(node.func.value) if isinstance(node.func, ast.Attribute) else ""
        if not self.is_test:
            self.calls.append((name, frozenset(k.arg or "**" for k in node.keywords), node.lineno, where))
        if name in STARTERS or owner == "subprocess" and name in {"run", "call", "check_call", "check_output"}:
            self._add("K3", node, where, ast.unparse(node.func))
        elif owner == "csv" and name in {"reader", "DictReader"} and not self.is_test:
            self._add("K7", node, where, f"csv.{name}")


def _differing_callers(modules: list[_Module]) -> list[Suspect]:
    """K6: a function defined once in the package, called from two files or more, with an option only some of them pass."""
    defined = Counter(name for module in modules for name in module.functions)
    options = {name: optional for module in modules for name, optional in module.functions.items() if defined[name] == 1}
    callers: dict[str, list[tuple[_Module, frozenset[str], int, str]]] = defaultdict(list)
    for module in modules:
        for name, keywords, line, where in module.calls:
            if name in options:
                callers[name].append((module, keywords, line, where))
    found = []
    for name, sites in sorted(callers.items()):
        if len({module.relative for module, *_ in sites}) < 2:
            continue
        passed = frozenset().union(*(keywords for _, keywords, *_ in sites)) & options[name]
        for module, keywords, line, where in sites:
            if (missing := passed - keywords) and "**" not in keywords:
                found.append(Suspect("K6", module.area, module.relative, line, where or "(module)", f"{name}() without {', '.join(sorted(missing))}"))
    return found


def _by_pattern(relative: str, text: str, patterns: tuple[tuple[str, str], ...]) -> list[Suspect]:
    return [Suspect(kind, area_of(relative), relative, number, "", line.strip()[:110])
            for number, line in enumerate(text.splitlines(), 1) for kind, pattern in patterns if re.search(pattern, line)]


def suspects(root: Path) -> tuple[list[Suspect], list[str]]:
    """(every suspect, the files that could not be read)."""
    modules, found, unread = [], [], []
    for top in ("bridgeforge", "tests", "tools", "probe-mod"):
        for path in sorted((root / top).rglob("*")):
            relative = path.relative_to(root).as_posix()
            if path.suffix not in {".py", *PATTERNS} or SKIPPED & set(relative.split("/")) or relative.startswith("tests/fixtures/"):
                continue
            try:
                text = path.read_text(encoding="utf-8-sig")
                if path.suffix == ".py":
                    modules.append(_Module(relative, ast.parse(text)))
                else:
                    found += _by_pattern(relative, text, PATTERNS[path.suffix])
            except (OSError, ValueError, SyntaxError) as exc:
                unread.append(f"{relative}: {exc}")
    found += [suspect for module in modules for suspect in module.found]
    found += _differing_callers(modules)
    return sorted(found, key=lambda s: (s.area, s.kind, s.file, s.line)), unread


def table(found: list[Suspect]) -> str:
    counts = Counter((s.area, s.kind) for s in found)
    areas = sorted({s.area for s in found})
    lines = ["| Area | " + " | ".join(KINDS) + " | All |", "|---|" + "---|" * (len(KINDS) + 1)]
    for area in areas:
        row = [counts[area, kind] for kind in KINDS]
        lines.append(f"| {area} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")
    totals = [sum(counts[area, kind] for area in areas) for kind in KINDS]
    return "\n".join([*lines, "| **All** | " + " | ".join(map(str, totals)) + f" | {sum(totals)} |"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--area", help="only these areas, separated by commas (as the table names them)")
    parser.add_argument("--kind", help="only these kinds, separated by commas (K1 to K9)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    found, unread = suspects(args.root)
    areas, kinds = ({v.strip() for v in value.split(",")} if value else None for value in (args.area, args.kind))
    for given, valid, label in ((areas, {s.area for s in found}, "area"), (kinds, set(KINDS), "kind")):
        if given and given - valid:
            parser.error(f"unknown {label}: {', '.join(sorted(given - valid))}")
    chosen = [s for s in found if (not areas or s.area in areas) and (not kinds or s.kind in kinds)]
    if args.json:
        print(json.dumps({"suspects": [asdict(s) for s in chosen], "unread": unread}, indent=1))
    elif areas or kinds:
        for s in chosen:
            print(f"{s.kind} {s.file}:{s.line} {s.where}: {s.what}")
        print(f"{len(chosen)} places")
    else:
        print(table(found))
        print("\n".join(["", *(f"{kind}: {meaning}" for kind, meaning in KINDS.items())]))
    for problem in unread:
        print(f"could not read {problem}", file=sys.stderr)
    return 1 if unread else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Item 106.1: enumerate review candidates at HEAD, without running repository code from the scanned tree."""
import argparse
import ast
from collections import Counter, defaultdict
from io import BytesIO
import json
from pathlib import PurePosixPath, Path
import re
import subprocess

from tools.suite_handoff import save
from tools.suite_layout import ROOT
from tools.suite_review import filled
from tools.suite_session import git, git_environment
from tools.worktree_inventory import ERRORS

KINDS = tuple(f"K{i}" for i in range(1, 10))
EXTENSIONS = {".py", ".java", ".ps1", ".sh", ".bash", ".cmd", ".bat", ".yaml", ".yml"}
GROUPS = {"live": "pilot", "probe": "pilot", "rig": "pilot", "fixers": "writes", "escalation": "agents",
          "scan": "scan", "save": "save-bytecode", "bytecode": "save-bytecode", "genome": "genome",
          "atlas": "research", "research": "research", "corpus": "research"}
WRITERS = {"revive", "archive", "build", "safeio", "obf_relink", "signature_rewrites"}
SUPPRESS = re.compile(r"allow_?list|white_?list|suppress|ignored?|known_good|exempt|false_positive|baseline", re.I)
EVIDENCE = re.compile(r"log|probe|row|marker|evidence|manifest|event|verdict|record", re.I)
SHARED = re.compile(r"boot|launch|prepatch|probe|archive|deploy|compile_|restore|scan|run_game|mod_info|rig_|safeio|atomic_write")
PROCESS = {"Popen", "Thread", "Process", "ProcessPoolExecutor", "ThreadPoolExecutor", "Pool",
           "create_subprocess_exec", "create_subprocess_shell", "startfile", "spawn", "submit",
           "AnalysisProcess", "check_output", "check_call", "start_game", "start_new_thread"}
POOL_REVIEW = {("bridgeforge/target_impact.py", "target_impact"), ("bridgeforge/corpus/corpus_index.py", "build_index")}
FOREIGN = {
    "K1": r"readLine|readAllLines|Get-Content|Test-Path|\.exists\(|\bgrep\b",
    "K2": r"\.(contains|indexOf|startsWith|endsWith|matches)\(|-match\b",
    "K3": r"ProcessBuilder|Runtime\.getRuntime|new Thread|\.start\(|Start-(Process|Job)|\brun:|\b(java|python|bash)\b",
    "K4": r"\bcatch\b|return true|exit 0|continue-on-error",
    "K5": r"\b(mock|fake|stub|dummy)\w*",
    "K6": r"launch|bootTest|prepatch|probeGroup|archiveMod",
    "K7": r"\.split\(|parse\w*\(|CSV|JSONObject|ConvertFrom-Json",
    "K8": SUPPRESS.pattern,
    "K9": r"@Test\b|\bassert\w*\b|\bunittest\b",
}
PATTERNS = {k: re.compile(pattern, re.I) for k, pattern in FOREIGN.items()}


def area(name):
    path = PurePosixPath(name)
    if path.suffix.lower() == ".java":
        return "java"
    if name.startswith("tests/"):
        return "tests"
    if not name.startswith("bridgeforge/") or path.suffix != ".py":
        return "automation"
    if len(path.parts) == 2:
        if path.stem.startswith("agent_"):
            return "agents"
        if path.stem in WRITERS or path.stem.startswith(("archive_", "revive_", "jar_", "rebuild_")):
            return "writes"
    return GROUPS.get(path.parts[1], "other")


def blobs(repo, head):
    """Batch by object ID, never by a user-provided path. Keep excluded files in the denominator."""
    entries = git(repo, "ls-tree", "-rz", head).split("\0")
    wanted, excluded = [], []
    for entry in entries:
        if not entry:
            continue
        meta, name = entry.split("\t", 1)
        mode, _, oid = meta.split()
        if PurePosixPath(name).suffix.lower() not in EXTENSIONS and not name.startswith("tools/githooks/"):
            excluded.append(name)
        elif mode not in {"100644", "100755"}:
            raise ValueError(f"Unsupported source mode for {name}")
        else:
            wanted.append((name, oid))
    if not wanted:
        raise ValueError("No tracked source files")
    payload = "".join(oid + "\n" for _, oid in wanted).encode("ascii")
    stream = BytesIO(subprocess.run(["git", "cat-file", "--batch"], cwd=repo, input=payload,
                                    stdout=subprocess.PIPE, check=True, timeout=90, env=git_environment()).stdout)
    for name, oid in wanted:
        metadata = stream.readline().decode("ascii").split()
        if len(metadata) != 3 or metadata[:2] != [oid, "blob"]:
            raise ValueError(f"Missing blob for {name}")
        data = stream.read(int(metadata[2]))
        if stream.read(1) != b"\n":
            raise ValueError(f"Truncated blob for {name}")
        try:
            yield name, data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"Non-UTF8 source: {name}") from exc
    for name in excluded:
        yield name, None


def python_hits(name, text, callers):
    try:
        tree = ast.parse(text, filename=name)
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse {name} at line {exc.lineno}") from exc
    pilot = area(name) == "pilot"
    tests = name.startswith("tests/") or PurePosixPath(name).stem.startswith("test_")
    aliases = {a.asname: a.name for node in ast.walk(tree) if isinstance(node, (ast.ImportFrom, ast.Import))
               for a in node.names if a.asname}
    launches = {a.asname or a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                and node.module == "subprocess" for a in node.names if a.name in {"run", "call"}}
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for node in ast.walk(tree):
        if not hasattr(node, "lineno"):
            continue
        n = node.lineno
        line = lines[n - 1]
        if isinstance(node, ast.Call):
            fn = node.func
            key = fn.attr if isinstance(fn, ast.Attribute) else aliases.get(fn.id, fn.id) if isinstance(fn, ast.Name) else ""
            process_call = (isinstance(fn, ast.Name) and fn.id in launches) or (
                isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                and aliases.get(fn.value.id, fn.value.id) == "subprocess" and key in {"run", "call"})
            if key in PROCESS or process_call or (key == "start" and re.search(r"thread|worker|process", line, re.I)):
                yield n, "K3"
            if key in {"read_text", "read_bytes", "readlines", "readline", "exists", "is_file", "open"} and (pilot or EVIDENCE.search(line)):
                yield n, "K1"
            if key in {"startswith", "endswith", "find", "search", "match"} and re.search(r"tag|hint|name|_id|module|token", line, re.I):
                yield n, "K2"
            if key in {"load", "loads", "reader", "DictReader", "read_csv", "parse_csv", "read_mod_info",
                       "parse", "fromstring", "splitlines"} or (key == "split" and re.search(r"[,;]|csv|row", line)):
                yield n, "K7"
            if tests and key in {"patch", "Mock", "MagicMock", "create_autospec", "SimpleNamespace"}:
                yield n, "K5"
            if SHARED.search(key) and key not in {"read_text", "write_text", "compile"}:
                callers[key].append((name, n))
        elif isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
            if isinstance(node.comparators[0], (ast.List, ast.Tuple, ast.Dict, ast.Set)):
                continue
            if (isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)) or re.search(r"tag|hint|name|_id", line, re.I):
                yield n, "K2"
        elif isinstance(node, ast.Constant) and node.value == "mod_info.json":
            yield n, "K7"
        elif isinstance(node, ast.FunctionDef) and (name, node.name) in POOL_REVIEW:
            yield n, "K3"
        elif isinstance(node, ast.If):
            condition = ast.unparse(node.test)
            if (EVIDENCE.search(condition) or (pilot and ".get(" in condition)) and re.search(r"\bnot\b|None|== 0|\.get\(", condition):
                yield n, "K1"
            if SUPPRESS.search(condition):
                yield n, "K8"
        elif isinstance(node, ast.ExceptHandler):
            if any(isinstance(child, (ast.Continue, ast.Return, ast.Pass)) for child in ast.walk(node)):
                yield n, "K4"
        elif isinstance(node, ast.Return) and re.search(r"""return (?:True|['"](?:PASS|CLEAN)['"]|\[\]|\{\})""", line):
            yield n, "K4"
        elif tests and isinstance(node, ast.ClassDef) and re.search("fake|mock|stub|dummy", node.name, re.I):
            yield n, "K5"
        elif tests and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            yield n, "K9"


def inventory(repo, revision=None):
    if revision is not None and not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        raise ValueError("Expected the full revision from the first page")
    head = git(repo, "rev-parse", "--verify", (revision or "HEAD") + "^{commit}")
    files, excluded, callers = {}, [], defaultdict(list)
    for name, text in blobs(repo, head):
        if text is None:
            excluded.append(name)
            continue
        if name.endswith(".py"):
            hits = set(python_hits(name, text, callers))
        else:
            hits = {(n, k) for n, line in enumerate(text.splitlines(), 1) if not line.lstrip().startswith(("#", "//"))
                    for k, pattern in PATTERNS.items() if pattern.search(line)}
        files[name] = hits
    for calls in callers.values():
        if len({path for path, _ in calls}) > 1:
            for name, line in calls:
                files[name].add((line, "K6"))
    sites = [{"path": name, "line": line, "kind": k} for name in sorted(files) for line, k in sorted(files[name])]
    return {"revision": head, "files": sorted(files), "excluded": sorted(excluded), "sites": sites}


def summarize(report):
    counts = Counter(site["kind"] for site in report["sites"])
    areas = Counter(area(site["path"]) for site in report["sites"])
    matches = {site["path"] for site in report["sites"]}
    return {"revision": report["revision"], "scanned": len(report["files"]), "excluded": len(report["excluded"]),
            "without_matches": len(report["files"]) - len(matches), "sites": len(report["sites"]),
            "kinds": {key: counts[key] for key in KINDS},
            "areas": {a: {"files": count, "sites": areas[a]} for a, count in sorted(Counter(map(area, report["files"])).items())}}


def packet(report, group, author, *, kind=None, offset=0, limit=None):
    if not filled(author) or offset < 0 or (limit is not None and limit <= 0):
        raise ValueError("Provide author, nonnegative offset and positive limit")
    matches = [s for s in report["sites"] if area(s["path"]) == group and (kind is None or s["kind"] == kind)]
    sites = matches[offset:][:limit]
    if not sites:
        raise ValueError("Empty selection. Check area, kind and offset")
    return {"area": group, "author": author, "revision": report["revision"], "kind": kind,
            "offset": offset, "total_matching": len(matches), "sites": sites}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new local JSON file, never overwritten")
    parser.add_argument("--revision", help="full commit from the summary, required after page one")
    parser.add_argument("--area", help="emit an assignment inventory for one area from the summary")
    parser.add_argument("--author")
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.area and not (args.author and args.output):
        parser.error("--area requires --author and --output")
    if not args.area and (args.author or args.kind or args.offset or args.limit is not None):
        parser.error("Packet options require --area")
    try:
        if args.offset and not args.revision:
            parser.error("--offset requires --revision to pin the input")
        report = inventory(ROOT, args.revision)
        data = packet(report, args.area, args.author, kind=args.kind, offset=args.offset, limit=args.limit) if args.area else report
        if args.output:
            save(args.output, data)
        print(json.dumps(summarize(report) if not args.area else {**data, "sites": len(data["sites"])}, indent=2))
    except ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

"""Which test modules read a document of this repository? (ROADMAP-3 114.2)

    python tests/run_doc_readers.py [--jobs N] [--only MODULE ...] [--write]

A pull request that changes only documents runs only the modules in `tests/doc_tests.json`. That list was measured once, on 2026-11-17, and one module written later
was missing until somebody noticed. Here each test module runs in a process of its own with an audit hook that writes down every Markdown file of the checkout it
opens for reading, also in the Python programs it starts or copies (not seen: a Java, a git, a Python started with
a PYTHONPATH of its own, and a test that only asks whether a document exists or lists a folder). The result is compared with the list:

- NEW: it reads a document and is not in the list, so no documents-only pull request would run it;
- GONE: it is in the list and reads none any more, or is no module any more;
- a document that `not_by_content` names under a module, with the reason, is opened by it although its text cannot fail it.

It proposes; `--write` puts the proposal in the file, for a person to review as a change. A module that fails may have read less than it does otherwise: then nothing is
written and nothing is called GONE. One that skipped tests keeps what the list says. Exit 0 when the list is right, 1 when it is not, 2 when a module could not be run to its end.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = Path("tests") / "doc_tests.json"
MODULE_SECONDS = 3600
SHOWN_CHARACTERS = 4000
CODE_FOLDERS = ("bridgeforge", "tests", "probe-mod", "tools", ".github")  # as tools/ci-scope.py: Markdown there is input and runs everything
# Loaded by every Python started with this folder on PYTHONPATH. `mode` is None for os.open, whose flags then say whether it writes.
HOOK = '''import os, sys
def _hook(event, args, root=os.environ.get("BF_DOC_ROOT"), out=os.environ.get("BF_DOC_OUT"), os=os):
    copied = event in ("shutil.copyfile", "_winapi.CopyFile2")
    if event != "open" and not copied or not isinstance(args[0], (str, bytes, os.PathLike)):
        return
    name = os.fsdecode(args[0])
    if not name.lower().endswith(".md"):
        return
    if not copied and (args[1] and "+" not in args[1] and set(args[1]) & set("wax") or args[1] is None and args[2] & (os.O_WRONLY | os.O_CREAT)):
        return
    with open(out, "a", encoding="utf-8") as said:
        said.write(os.path.abspath(name) + "\\n")
if os.environ.get("BF_DOC_ROOT"):
    sys.addaudithook(_hook)
'''


def documents(lines: list[str], root: Path) -> list[str]:
    """The documentation files of the checkout among the opened ones."""
    found, home = set(), os.path.normcase(str(root)) + os.sep
    for line in lines:
        line = line.removeprefix("\\\\?\\")
        if os.path.normcase(line).startswith(home):
            path = Path(line)
            relative = (path.resolve() if path.is_file() else path).as_posix()[len(home):]  # as the file is really spelled
            if relative.partition("/")[0] not in CODE_FOLDERS and (root / relative).is_file():
                found.add(relative)
    return sorted(found)


def read_by(module: str, root: Path, work: Path) -> tuple[list[str], str | None, bool]:
    """(the documents a module read, why it did not end well, whether it skipped a test)."""
    out = work / f"{module}.txt"
    env = {**{name: value for name, value in os.environ.items() if name != "BRIDGEFORGE_DATA_ROOT"}, "BF_DOC_ROOT": str(root), "BF_DOC_OUT": str(out),
           "PYTHONPATH": os.pathsep.join(filter(None, [str(work), os.environ.get("PYTHONPATH")]))}
    skipped = False
    try:
        done = subprocess.run([sys.executable, "-m", "unittest", f"tests.{module}"], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=MODULE_SECONDS, check=False)
        skipped = re.search(r"skipped=\d", done.stderr) is not None
        problem = None if done.returncode == 0 else (done.stderr.strip().splitlines() or ["no output"])[-1]
        if problem:  # a test that fails here and nowhere else can only be explained from what it said here
            print(f"--- {module}\n{done.stderr.strip()[-SHOWN_CHARACTERS:]}\n---", flush=True)
    except subprocess.TimeoutExpired:
        problem = "it did not end"
    return documents(out.read_text(encoding="utf-8").splitlines(), root) if out.is_file() else [], problem, skipped


def compare(listed: dict, read: dict[str, list[str]], failed: dict[str, str], whole: bool) -> dict:
    """`whole`: every module ran, so one that is not among them does not exist."""
    exempt, old = listed.get("not_by_content", {}), listed["reads"]
    judged = {module: [name for name in found if name not in exempt.get(module, {})] for module, found in read.items()}
    readers = {module: found for module, found in judged.items() if found}
    gone = [module for module in old if module not in failed and (module in read and module not in readers or whole and module not in read)]
    kept = {module: old[module] for module in old if module not in gone}
    return {"new": sorted(set(readers) - set(old)), "gone": gone, "failed": failed, "changed": sorted(module for module in readers if module in old and readers[module] != old[module]),
            "exempt_without_need": [f"{module}: {name}" for module, names in exempt.items() for name in names if whole and module not in failed and name not in read.get(module, [])], "reads": dict(sorted({**kept, **readers}.items()))}


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--only", nargs="+", metavar="MODULE", help="look at these test modules alone")
    parser.add_argument("--write", action="store_true", help="put the proposal in tests/doc_tests.json")
    args = parser.parse_args(argv)
    modules = args.only or sorted(path.stem for path in (root / "tests").glob("test_*.py"))
    listed = json.loads((root / LIST).read_text(encoding="utf-8"))
    read: dict[str, list[str]] = {}
    failed: dict[str, str] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held, ThreadPoolExecutor(args.jobs) as pool:
        work = Path(held)
        (work / "sitecustomize.py").write_text(HOOK, encoding="utf-8")
        for number, (module, (found, problem, skipped)) in enumerate(zip(modules, pool.map(lambda name: read_by(name, root, work), modules)), 1):
            if skipped and set(listed["reads"].get(module, [])) - set(found):
                found = sorted({*found, *listed["reads"][module]})
                print(f"{module} skipped tests here: what the list says of it stays")
            read[module] = found
            if problem:
                failed[module] = problem
            if found or problem:
                print(f"[{number}/{len(modules)}] {module}: {', '.join(found) or 'no document'}{'; ' + problem if problem else ''}", flush=True)
    result = compare(listed, read, failed, whole=not args.only)
    for word, names in (("NEW", result["new"]), ("GONE", result["gone"]), ("NOT RUN TO ITS END", list(failed)), ("reads other documents than listed", result["changed"]), ("named in not_by_content without need", result["exempt_without_need"])):
        print("\n".join(f"{word}: {name}" for name in names), end="\n" if names else "")
    uneven = sorted(listed["modules"]) != sorted(listed["reads"])
    if uneven:
        print("`modules`, which CI runs, does not name the same modules as `reads`")
    wrong = bool(result["new"] or result["gone"] or uneven)
    if args.write and not failed and (wrong or result["changed"]):
        proposal = {**listed, "measured_on": time.strftime("%Y-%m-%d"), "reads": result["reads"], "modules": sorted(result["reads"])}
        (root / LIST).write_text(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"written: {LIST.as_posix()}; look at the change before it is committed")
    return 2 if failed else 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())

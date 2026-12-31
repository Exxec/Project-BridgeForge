"""Which other projects a change can reach, and why each of the others is spared (ROADMAP-3 111.2, first part).

It follows the links `suite_graph.EDGES` records. A change reaches a link when it touches a file the link names, a module the named
Python files import (directly or through others; for a consumer that imports the producer's code, also the modules its code and tests really import), or a data
file beside them, whose readers cannot be told from imports. A deleted module and a project that could not be read, on either side, count as reached: not knowing never
spares a consumer. It cannot see a command started by name (`-m bridgeforge ...`) or code that is not Python: such a use needs a link of its own in `EDGES`. From a consumer it goes on only when the files
that use the link lead into what that consumer itself hands on. Every link is reported once, reached or spared, with the reason.
"""
from __future__ import annotations

import ast
import posixpath
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from .suite_graph import COMMIT, GAME, NO_PIN, Edge

Behind = Callable[[Path, tuple[str, ...]], dict[str, str]]


def _under(path: str, names: tuple[str, ...]) -> str | None:
    """The name that is the path, holds it or lies in it: a changed path, and what one link hands to the next, may be a folder."""
    path = path.rstrip("/")
    return next((name for name in names if path == name.rstrip("/") or path.startswith(name.rstrip("/") + "/") or name.startswith(path + "/")), None)


def _modules(folder: Path) -> dict[str, str]:
    """{dotted module: its file} for every package at the top of a project."""
    found = {}
    for init in sorted(folder.glob("*/__init__.py")):
        for path in sorted(init.parent.rglob("*.py")):
            name = path.relative_to(folder).as_posix()
            found[name.removesuffix(".py").removesuffix("/__init__").replace("/", ".")] = name
    return found


def _imports(folder: Path, name: str) -> set[str]:
    """Every dotted name the file imports anywhere, as a module and as a module's member."""
    package = name.removesuffix(".py").split("/")[:-1]
    found: set[str] = set()
    for node in ast.walk(ast.parse((folder / name).read_text(encoding="utf-8-sig", errors="replace"), filename=name)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            source = ".".join([*base, *([node.module] if node.module else [])])
            found |= {source, *(f"{source}.{alias.name}" for alias in node.names)}
    # Importing a.b.c runs a/__init__.py and a/b/__init__.py too.
    return {".".join(parts[:end]) for parts in (dotted.split(".") for dotted in found) for end in range(1, len(parts) + 1)}


def taken_from(producer: Path, consumer: Path) -> tuple[str, ...]:
    """The producer's files that any Python file of the consumer imports: its packages, its tests and the scripts beside them (106.3)."""
    modules = _modules(producer)
    names = [path.relative_to(consumer) for path in sorted(consumer.rglob("*.py"))]
    files = [name.as_posix() for name in names if not any(part.startswith(".") for part in name.parts)]  # not .git or a .venv
    return tuple(sorted({modules[dotted] for name in files for dotted in _imports(consumer, name) if dotted in modules}))


def tests_that_use(producer: Path, consumer: Path, changed: list[str]) -> list[str]:
    """The consumer's test files that import a changed file of the producer, through its own code and the producer's too. When a change is not a module
    that is there (deleted, a data file, packaging) or some file does not parse: every test that imports the producer at all."""
    modules, own = _modules(producer), _modules(consumer)
    packages = {name.split("/")[0] for name in modules.values()}
    known = set(modules.values())
    unclear = any(path == "pyproject.toml" or path.split("/")[0] in packages and path not in known for path in changed)
    found = []
    for path in sorted((consumer / "tests").rglob("test_*.py")):
        test = path.relative_to(consumer).as_posix()
        seen, waiting, used = {test}, [test], set()
        try:
            while waiting:
                for dotted in _imports(consumer, waiting.pop()):
                    if dotted in modules:
                        used.add(modules[dotted])
                    elif dotted in own and own[dotted] not in seen:
                        seen.add(own[dotted])
                        waiting.append(own[dotted])
            reached = set(_behind(producer, tuple(sorted(used)))) if used else set()
        except SyntaxError:
            reached, unclear = {test}, True
        if reached and (unclear or reached & set(changed)):
            found.append(test)
    return found


@lru_cache(maxsize=256)
def _behind(folder: Path, names: tuple[str, ...]) -> dict[str, str]:
    return code_behind(folder, names)


def code_behind(folder: Path, names: tuple[str, ...]) -> dict[str, str]:
    """{file: the file that imports it} for the Python files under `names` and everything they import inside the project. Raises SyntaxError
    for a file that cannot be parsed: what it imports is not known."""
    modules = _modules(folder)
    reached = {name: name for name in modules.values() if _under(name, names)}
    waiting = sorted(reached)
    while waiting:
        name = waiting.pop()
        for module in sorted(_imports(folder, name)):
            file = modules.get(module)
            if file and file not in reached:
                reached[file] = name
                waiting.append(file)
    return reached


def reaches(edge: Edge, changed: list[str], folder: Path | None, consumer: Path | None = None, behind_of: Behind = code_behind) -> str | None:
    """Why the changed files of the producer can reach this link, or None. Names the first file that does."""
    if edge.producer == GAME:
        return "another game build"
    for path in changed:
        if named := _under(path, edge.produced):
            return path if path == named else f"{path} (in {named})"
    if edge.pin not in (COMMIT, NO_PIN):
        return None  # the consumer reads the named files, not the code that writes them; the producer's tests hold the two together
    if folder is None:
        return "the producer could not be read"
    try:
        used = taken_from(folder, consumer) if edge.pin == COMMIT and consumer is not None else ()
        behind = behind_of(folder, tuple(sorted({*used, *edge.produced})))
    except SyntaxError as error:
        return f"{error.filename} cannot be read as Python, so what it imports is not known"
    packages = {name.split("/")[0] for name in behind}
    if edge.pin == COMMIT and consumer is None and (inside := next((path for path in changed if path.split("/")[0] in packages), None)):
        return f"{inside}, and the consumer could not be read, so what it imports is not known"
    for path in changed:
        if path in behind:
            return f"{path} (imported by {behind[path]})"
        if path == "pyproject.toml" and behind:
            return "pyproject.toml (what is installed can change)"
        if path.split("/")[0] in packages:
            if not (folder / path).exists():
                return f"{path} is gone; what imported it is not known"
            if not path.endswith(".py"):
                return f"{path} (a data file beside the code; its readers are not known)"
    return None


def in_project(folder: Path | None, names: list[str], tracked: list[str]) -> list[str]:
    """The names as the project's own paths: a full or `./` path and Windows separators are accepted, and the spelling is git's. Raises ValueError for one outside the
    project and one it never had where it says: a mistyped path would spare every link."""
    known: dict[str, str] = {}
    for file in tracked:
        parts = file.split("/")
        known |= {"/".join(parts[:end]).lower(): "/".join(parts[:end]) for end in range(1, len(parts) + 1)}
    found = []
    for name in names:
        path = name.replace("\\", "/")
        if folder is not None and Path(name).is_absolute():
            if not Path(name).resolve().is_relative_to(folder.resolve()):
                raise ValueError(f"{name} is not in {folder}")
            path = Path(name).resolve().relative_to(folder.resolve()).as_posix()
        path = posixpath.normpath(path)
        if path.startswith(("..", "/")) or path == ".":
            raise ValueError(f"{name} is not a path in the project")
        if known and (path.lower() not in known) and not ((folder or Path()) / path).exists() and path.split("/")[0].lower() not in known:
            raise ValueError(f"{name}: the project has no such file or folder")
        head, _, rest = path.partition("/")
        found.append(known.get(path.lower()) or known.get(head.lower(), head) + (f"/{rest}" if rest else ""))
    return found


def impact(start: str, changed: list[str], folders: dict[str, Path | None], edges: tuple[Edge, ...]) -> dict:
    """The links a change in `start` reaches, nearest first, and the ones it does not, each with the reason."""
    changed = sorted({path.replace("\\", "/") for path in changed})
    reached: dict[int, dict] = {}
    spared: dict[int, str] = {}
    waiting = [(start, changed, [start])]
    behind_of = lru_cache(maxsize=None)(code_behind)  # several links hand on the same code
    while waiting:
        name, files, way = waiting.pop(0)
        for index, edge in enumerate(edges):
            if edge.producer != name or index in reached:
                continue
            why = reaches(edge, files, folders.get(name), folders.get(edge.consumer), behind_of)
            if why is None:
                spared[index] = f"nothing that changed in {name} leads to it"
                continue
            spared.pop(index, None)
            reached[index] = {"producer": name, "consumer": edge.consumer, "what": edge.what, "direct": len(way) == 1, "way": [*way, edge.consumer], "why": why, "tests": list(edge.tests)}
            waiting.append((edge.consumer, [*edge.used, *([edge.pin_path] if edge.pin_path else [])], [*way, edge.consumer]))
    rest = [{"producer": edge.producer, "consumer": edge.consumer, "what": edge.what, "why": spared.get(index, f"not downstream of {start} for this change")}
            for index, edge in enumerate(edges) if index not in reached]
    return {"schema_version": 1, "project": start, "changed": changed, "reached": list(reached.values()), "spared": rest}


def render(result: dict) -> str:
    def short(name: str) -> str:
        return name.removeprefix("Exxec/")

    lines = [f"{len(result['changed'])} changed file(s) in {short(result['project'])}: {len(result['reached'])} link(s) to test, {len(result['spared'])} spared"]
    for row in result["reached"]:
        lines.append(f"TEST  {' -> '.join(map(short, row['way']))}: {row['what']}: {row['why']}")
        lines.append(f"      in {short(row['consumer'])}: {', '.join(row['tests']) or 'no test is recorded'}")
    lines += [f"spare {short(row['producer'])} -> {short(row['consumer'])}: {row['what']}: {row['why'].replace('Exxec/', '')}" for row in result["spared"]]
    return "\n".join(lines) + "\n"

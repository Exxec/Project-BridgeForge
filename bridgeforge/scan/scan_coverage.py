"""What a scan really read: which check opened which file of the mod, and the files no check opened (ROADMAP-3 79.1).

"No findings" says nothing about a file nobody looked at. The checks open files in many ways, so the report does not ask them:
it watches Python's own `open` audit event while one real scan runs, and names the check (the function `scanner._scan_mod`
called) that was running. Its limits:

- A listing or parse several checks share is made once per scan (`scan_once`), and is counted for the check that asked first.
- Opening a file is not judging it: a check may read every script and look for one pattern. The event fires before the open, so
  a file that could not be opened counts as read; the scan has its own finding for that.
- Files read by another program (javac), or opened by another name (an 8.3 path, a link's target), are listed as unread.
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from types import FrameType
from typing import Any

from . import scanner

# Files the scan needs only to exist (a picture a ship names): never opened, and not a gap.
MEDIA = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".psd", ".xcf", ".ogg", ".wav", ".mp3", ".ttf", ".fnt"})
# What the game loads by its ending wherever it lies under data/ (the reads a gap would matter for).
GAME_DATA = frozenset({".json", ".csv", ".java", ".faction", ".ship", ".skin", ".variant", ".wpn", ".proj", ".system", ".skill", ".jar"})
_CHECK_NAME = re.compile(r"^_?scan_")
EXAMPLES = 5


class _Recorder:
    def __init__(self, root: Path) -> None:
        self.prefix = os.path.normcase(str(root)) + os.sep
        self.root = str(root)
        self.opened: dict[str, set[str]] = defaultdict(set)  # relative path (normcase) -> checks

    def note(self, target: Any, frame: FrameType | None) -> None:
        if not isinstance(target, (str, bytes, os.PathLike)):
            return  # an open by file descriptor
        path = os.path.normcase(os.path.abspath(os.fsdecode(target)))
        if path.startswith(self.prefix):
            self.opened[path[len(self.prefix):]].add(_check_of(frame))


_active: _Recorder | None = None
_hooked = False


def _check_of(frame: FrameType | None) -> str:
    """The function `_scan_mod` called that led to this frame; "other" when the open came from elsewhere (a worker thread)."""
    name = "other"
    while frame is not None:
        if frame.f_code is scanner._scan_mod.__code__:
            return name
        name = frame.f_code.co_name
        frame = frame.f_back
    return "other"


def _on_event(event: str, args: tuple) -> None:
    recorder = _active
    if recorder is not None and event == "open":
        recorder.note(args[0], sys._getframe(1))


@contextmanager
def _recording(root: Path) -> Iterator[_Recorder]:
    """Python has no way to take an audit hook out again, so one hook is installed once and does nothing outside this block."""
    global _active, _hooked
    if not _hooked:
        sys.addaudithook(_on_event)
        _hooked = True
    outer, _active = _active, _Recorder(root)
    try:
        yield _active
    finally:
        _active = outer


def _known_checks() -> list[str]:
    """Every check `_scan_mod` always calls, in its own source order as far as Python keeps it. A module's name in an import line
    is not one, and `_scan_compile_check` runs only on request."""
    code = scanner._scan_mod.__code__
    names = [*(name for name in code.co_names if callable(getattr(scanner, name, None))), *code.co_varnames]
    return [name for name in dict.fromkeys(names) if _CHECK_NAME.match(name) and name != "_scan_compile_check"]


def _kind(path: str) -> str:
    pure = PurePosixPath(path)
    suffix = pure.suffix.lower()
    if suffix in MEDIA:
        return "media"
    if ".bak" in pure.name.lower():  # an editor's or a fixer's backup, which the game does not load
        return "other"
    if pure.parts[0].lower() == "data" or suffix in GAME_DATA:
        return "game"
    return "other"


def scan_coverage(mod: Path, vanilla_core: Path | None = None, provider_roots: list[Path] | None = None) -> dict[str, Any]:
    """Scan `mod` once and report what was read. Read only."""
    root = Path(mod).expanduser().resolve()
    with _recording(root) as recorder:
        result = scanner.scan_mod(root, vanilla_core=vanilla_core, provider_roots=provider_roots)
    files = {os.path.normcase(str(Path(entry["path"]))): entry for entry in result.files}
    by_check: dict[str, list[str]] = defaultdict(list)
    for path, checks in recorder.opened.items():
        for check in checks if path in files else ():
            by_check[check].append(files[path]["path"].replace("\\", "/"))
    unread: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for path, entry in files.items():
        if path not in recorder.opened:
            name = entry["path"].replace("\\", "/")
            unread[_kind(name), PurePosixPath(name).suffix.lower() or "(none)"].append({"path": name, "size_bytes": entry["size_bytes"]})
    order = {"game": 0, "other": 1, "media": 2}
    return {
        "mode": "SCAN_COVERAGE", "mod": str(root), "vanilla_core": str(vanilla_core) if vanilla_core else None,
        "files": len(files), "read": sum(1 for path in files if path in recorder.opened), "findings": len(result.findings),
        "checks": {name: {"files": len(paths), "types": dict(Counter(PurePosixPath(p).suffix.lower() or "(none)" for p in paths).most_common()),
                          "paths": sorted(paths)} for name, paths in sorted(by_check.items())},
        "checks_that_read_nothing": [name for name in _known_checks() if name not in by_check],
        "unread": [{"kind": kind, "type": suffix, "count": len(items), "size_bytes": sum(i["size_bytes"] for i in items),
                    "paths": sorted(i["path"] for i in items)}
                   for (kind, suffix), items in sorted(unread.items(), key=lambda pair: (order[pair[0][0]], -len(pair[1]), pair[0][1]))],
    }


def render(report: dict[str, Any], *, checks: bool = False) -> str:
    """The report as text: the unread files first, since they are what a clean scan hides."""
    lines = [f"Read {report['read']} of {report['files']} file(s) in {report['mod']}; {report['findings']} finding(s)."]
    if report["vanilla_core"] is None:
        lines.append("No --vanilla-core: the checks that compare with the game did nothing.")
    titles = {"game": "Game data no check opened:", "other": "Other files no check opened:",
              "media": "Pictures, sounds and fonts not opened (a check may still see that they exist):"}
    for kind, title in titles.items():
        rows = [row for row in report["unread"] if row["kind"] == kind]
        if not rows:
            continue
        lines.append(title)
        for row in rows:
            shown = "" if kind == "media" else ": " + ", ".join(row["paths"][:EXAMPLES]) + (", ..." if row["count"] > EXAMPLES else "")
            lines.append(f"  {row['type']} {row['count']}{shown}")
    if not any(row["kind"] == "game" for row in report["unread"]):
        lines.append("Every game data file was opened by at least one check.")
    lines.append(f"{len(report['checks'])} check(s) opened files; {len(report['checks_that_read_nothing'])} opened none "
                 "(no file of their kind, no --vanilla-core, or they work from what an earlier check read).")
    if checks:
        lines += [f"  {name}: {row['files']} ({', '.join(f'{suffix} {count}' for suffix, count in row['types'].items())})"
                  for name, row in report["checks"].items()]
        lines.append("  none: " + ", ".join(report["checks_that_read_nothing"]))
    return "\n".join(lines)

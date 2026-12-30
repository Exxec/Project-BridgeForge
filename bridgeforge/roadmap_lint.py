"""`roadmap-lint`: a ROADMAP item that says it is Done must name what proves it (ROADMAP 70 H3.3).

Claims in this project need evidence (CLAUDE.md). A roadmap entry marked `**Done` counts as evidenced when its text names a test
file or `Tests:` line, or a live test id (`GRP...-20261011`, `REG-...`, `LOAD-...`), or a `docs/` evidence file. The existing roadmap
has older entries that do not; `tests/roadmap_lint_baseline.json` lists them so new ones cannot join, and it may only shrink.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .roadmap_status import DEFAULT_STATUS_BASELINE, SUB, TOP, done_archive, lint as status_lint, load_status_baseline, read_raw
from .safeio import atomic_write_json

# Pages 1-2 write `NN. **Title**` (indented `- NNa. **` for sub-items). ROADMAP-3 writes `**NN. Title.**` and column-0
# `- NN.M ...`, which `roadmap_status` parses (TOP, SUB); both forms are items here, so a Done claim on either needs evidence.
# Until 2026-12-18 only the first form was read and the ratchet saw 8 of ROADMAP-3's 298 items (ROADMAP-3 item 104.2).
HEADER = re.compile(r"^(?P<indent>\s*)(?:- )?(?P<id>\d+[a-z]?(?:\.\d+)?)\. \*\*")
DONE = re.compile(r"\*\*(?:[A-Za-z0-9 ,()'/\-]*\s)?Done\b|\bDone 20\d\d-\d\d-\d\d|\*\*Done")
EVIDENCE = (re.compile(r"tests/[\w/]*test_\w+|\bTests?:|`tests\.test_"), re.compile(r"\b[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-20\d{6}\b"),
            re.compile(r"docs/[\w\-/]+\.md"))
DEFAULT_ROADMAP = Path("ROADMAP.md")
BEHAVIOUR = Path("docs") / "RC8_BEHAVIOUR.md"
DEFAULT_BASELINE = Path("tests") / "roadmap_lint_baseline.json"
# The roadmap is paged to stay under 64k tokens per file (owner 2026-10-18): ROADMAP.md, ROADMAP-2.md, ... Navigation
# notes sit between these markers, and a page that starts inside a section repeats its heading with "(continued)".
NAV = re.compile(r"<!-- page-nav:start -->.*?<!-- page-nav:end -->\n?", re.S)
CONTINUED_HEADING = re.compile(r"\A\s*## [^\n]* \(continued\)\n\n?")


def roadmap_pages(first: Path) -> list[Path]:
    """`first` and its continuation pages `<stem>-2<suffix>`, `<stem>-3<suffix>`, ... in order."""
    first = Path(first)
    # B1 relocated historical pages; preserve the old default/explicit path and the full evidence ratchet.
    archived = first.parent / "docs" / "archive" / first.name
    if first.name == "ROADMAP.md" and not first.is_file() and archived.is_file():
        pages = roadmap_pages(archived)
        n = len(pages) + 1
    else:
        pages, n = [first], 2
    while (page := first.with_name(f"{first.stem}-{n}{first.suffix}")).is_file():
        pages.append(page)
        n += 1
    return pages


def roadmap_text(first: Path) -> str:
    """The whole roadmap as one text: every page joined, navigation notes and repeated '(continued)' headings removed."""
    parts = []
    for i, page in enumerate(roadmap_pages(first)):
        part = NAV.sub("", page.read_text(encoding="utf-8").replace("\r\n", "\n"))
        if i:
            part = CONTINUED_HEADING.sub("", part)
        parts.append(part.strip("\n"))
    for page in roadmap_pages(first):  # finished items moved out by `roadmap-archive-done` keep their evidence checks (item 101)
        if (done := done_archive(page)).is_file():
            parts.append(done.read_text(encoding="utf-8").replace("\r\n", "\n").strip("\n"))
    return "\n\n".join(parts) + "\n"


def items(text: str) -> list[dict]:
    """[{"key", "line", "text"}]: each numbered item with its continuation lines. `key` is the number plus the start of the title
    (the roadmap restarts numbering in later sections, and a key built from a count would shift when an item is inserted above)."""
    lines = text.splitlines()
    starts = [(i, m) for i, line in enumerate(lines) if (m := _header(line))]
    found = []
    for k, (i, m) in enumerate(starts):
        indent = _indent(m)
        end = next((j for j, n in starts[k + 1:] if _indent(n) <= indent), len(lines))
        title = re.sub(r"\s+", " ", lines[i][m.end():]).strip()[:60]
        found.append({"key": f"{m.group('id')}|{title}", "line": i + 1, "text": "\n".join(lines[i:end])})
    return found


def _header(line: str) -> re.Match | None:
    return HEADER.match(line) or TOP.match(line) or SUB.match(line)


def _indent(m: re.Match) -> int:
    return len(m.groupdict().get("indent") or "")


def violations(text: str) -> list[dict]:
    out = []
    for item in items(text):
        header = item["text"].split("\n", 1)[0]
        if DONE.search(header) and not any(p.search(item["text"]) for p in EVIDENCE):
            out.append({"key": item["key"], "line": item["line"], "title": header.strip()[:100]})
    return out


def repeated_rows(path: Path) -> list[str]:
    """The `RC8-NN` ids two rows of docs/RC8_BEHAVIOUR.md have. Branches add rows at the end of one table; when two take the same
    next number the merge conflicts, and settling it by keeping both rows leaves the id twice (ROADMAP-3 100.18)."""
    ids = re.findall(r"^\| (RC8-\d+) \|", path.read_text(encoding="utf-8"), re.M) if path.is_file() else []
    return sorted({ident for ident in ids if ids.count(ident) > 1})


def load_baseline(path: Path) -> set[str]:
    try:
        return set(json.loads(Path(path).read_text(encoding="utf-8")).get("items", []))
    except (OSError, ValueError):
        return set()


def add_parser(subcommands) -> None:
    lint = subcommands.add_parser("roadmap-lint", help="ROADMAP items marked Done must cite a test file, a Tests: line, a live test id or a docs/ evidence file; items listed in tests/roadmap_lint_baseline.json are tolerated")
    lint.add_argument("--roadmap", type=Path, default=DEFAULT_ROADMAP)
    lint.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    lint.add_argument("--all", action="store_true", help="also list the tolerated ones")
    lint.add_argument("--json", action="store_true")
    lint.add_argument("--status-baseline", type=Path, default=DEFAULT_STATUS_BASELINE, help="ids of the active page allowed to lack a Status: line (item 101; may only shrink)")


def run_cli(args: argparse.Namespace) -> int:
    if not roadmap_pages(Path(args.roadmap))[0].is_file():
        print(f"bridgeforge: no roadmap at {args.roadmap}", file=sys.stderr)
        return 2
    found = violations(roadmap_text(Path(args.roadmap)))
    tolerated = load_baseline(args.baseline)
    new = [v for v in found if v["key"] not in tolerated]
    active = roadmap_pages(Path(args.roadmap))[-1]  # Status lines live on the active (last) page only (item 101)
    status: dict = status_lint(read_raw(active), load_status_baseline(args.status_baseline)) if active.is_file() else \
        {"errors": [], "new": [], "stale": [], "statused": [], "tolerated": 0}
    repeated = repeated_rows(Path(args.roadmap).parent / BEHAVIOUR)
    if args.json:
        print(json.dumps({"new": new, "tolerated": [v for v in found if v["key"] in tolerated], "status": status, "repeated_behaviour_ids": repeated}, indent=2))
    else:
        print(f"{len(new)} new and {len(found) - len(new)} tolerated Done item(s) without evidence")
        for v in (found if args.all else new):
            print(f"  line {v['line']} item {v['key']}: {v['title']}")
        print(f"{active.name}: {len(status['errors'])} Status line error(s), {len(status['new'])} new item(s) without a Status "
              f"line, {status['tolerated']} tolerated, {len(status['stale'])} baseline id(s) to prune")
        for ident in repeated:
            print(f"  {BEHAVIOUR}: two rows have the id {ident}; give the later one the next free number")
        for error in status["errors"]:
            print(f"  line {error['line']}: {error['error']}")
        for item_id in status["new"]:
            print(f"  {item_id}: no Status line (add `  Status: OPEN` or another state as the item's last line)")
        if status["stale"]:
            print("  baseline ids no longer without a Status line; run `bridgeforge roadmap-status prune-baseline`: "
                  + ", ".join(status["stale"]))
    return 1 if new or repeated or status["errors"] or status["new"] or status["statused"] else 0


if __name__ == "__main__":
    if "--write-baseline" in sys.argv:
        found = violations(roadmap_text(DEFAULT_ROADMAP))
        atomic_write_json(DEFAULT_BASELINE, {"schema_version": 1, "items": sorted(v["key"] for v in found)})
        print("wrote", DEFAULT_BASELINE, len(found))

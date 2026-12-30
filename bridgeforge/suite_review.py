"""`suite-review`: which code an independent reviewer has read, what has changed since, and what is still open (ROADMAP-3 122.2).

A review is a file in `docs/reviews.d/`: the commit it was made at, the files it covered, what it did not look at, and its findings. Whether
it still holds is never written down: a file counts as reviewed only while it is byte for byte the file that was read, so any change to it
takes its review away, a fix included. A finding starts as UNVERIFIED and stays in the list until somebody has checked it and says with what.

    suite-review status              per area: reviewed, changed since, never read
    suite-review next                the brief for the next independent review, and an empty record for its answer
    suite-review record FILE         keep a reviewer's answer
    suite-review settle REVIEW ID    what checking or fixing a finding showed
    suite-review gaps                what is unverified or open, and what no review looked at
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path

from .paths import checkout_root
from .safeio import atomic_write_json
from .worktrees import git_of

FOLDER = Path("docs") / "reviews.d"
KIND = "code-review"
PACKAGES = ("fixers", "escalation", "scan", "save", "bytecode", "genome", "atlas", "corpus", "research", "live", "rig", "probe")
TOPS = ("bridgeforge", "tests", "tools", "probe-mod", ".claude", ".github")
CODE = {".py", ".java", ".sh", ".ps1", ".cmd", ".bat", ".yml", ""}  # a git hook has no suffix; tables and texts are read with the code that uses them
SAME, CHANGED, NEVER = "REVIEWED", "CHANGED", "NEVER"
UNVERIFIED, OPEN, FIXED, REFUTED, LEFT = "UNVERIFIED", "OPEN", "FIXED", "REFUTED", "LEFT"
SETTLED = (OPEN, FIXED, REFUTED, LEFT)
NOTHING = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's name for the empty tree, the same in every repository
LINES = 3000
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,30}")
KINDS = {
    "K1": "a missing log line, file or row is read as proof of something",
    "K2": "a name is matched as a piece of text, not as a whole word",
    "K3": "a process goes on after the one that started it has ended",
    "K4": "a check passes without having looked",
    "K5": "a test's stand-in behaves in a way the real thing cannot",
    "K6": "a fix is made in one caller, and another caller needs it too",
    "K7": "data is read differently from how the game reads it",
    "K8": "a rule that hides false alarms can also hide a true one",
    "K9": "a test still passes when the fix is taken out",
}


class ReviewError(ValueError):
    """The review cannot be kept, or there is none of that name."""


def area_of(relative: str) -> str:
    parts = relative.split("/")
    if parts[0] == "bridgeforge":
        return parts[1] if len(parts) > 2 and parts[1] in PACKAGES else "root"
    return parts[0].strip(".")


def covers(pattern: str, path: str) -> bool:
    """`folder/` is everything below it; otherwise a file, where * stays within one folder."""
    if pattern.endswith("/"):
        return path.startswith(pattern)
    ours, theirs = pattern.split("/"), path.split("/")
    return len(ours) == len(theirs) and all(fnmatchcase(name, part) for part, name in zip(ours, theirs, strict=True))


def _any(patterns: list[str], path: str) -> bool:
    return any(covers(pattern, path) for pattern in patterns)


@lru_cache(maxsize=256)
def code_at(repo: Path, commit: str) -> dict[str, str]:
    """{path: blob} of the code of a commit, given by its full name: what a name like HEAD means can change, a commit cannot."""
    found = {}
    for entry in git_of(repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *TOPS).split("\0"):
        if entry:
            about, _, path = entry.partition("\t")
            if Path(path).suffix.lower() in CODE and not path.startswith("tests/fixtures/"):
                found[path] = about.split()[2]
    return found


def _changed_lines(repo: Path, base: str, commit: str) -> dict[str, int]:
    """Lines added and taken out per path. A binary file counts as one."""
    rows = git_of(repo, "diff", "--no-renames", "--numstat", "-z", base, commit, "--", *TOPS).split("\0")
    counted = {}
    for row in filter(None, rows):
        added, removed, path = row.split("\t", 2)
        counted[path] = 1 if added == "-" else int(added) + int(removed)
    return counted


def _texts(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(text, str) and text.strip() for text in value):
        raise ReviewError(f"{what} must be a list of texts")
    return value


def checked(review: object, repo: Path) -> dict:
    """The review when it can be kept; a half-filled one would count files as read that nobody read."""
    if not isinstance(review, dict) or review.get("schema_version") != 1 or review.get("kind") != KIND:
        raise ReviewError("not a review of schema version 1")
    if not str(review.get("by") or "").strip():
        raise ReviewError("by: who reviewed it?")
    if not _COMMIT.fullmatch(str(review.get("commit"))):
        raise ReviewError(f"commit: the full 40 digits of the one that was read, not {review.get('commit')}: a name moves on to code nobody read")
    try:
        date.fromisoformat(str(review.get("date")))
        commit = git_of(repo, "rev-parse", "--verify", "--quiet", f"{review.get('commit')}^{{commit}}").strip()
    except ValueError as exc:
        raise ReviewError(f"date (YYYY-MM-DD) or commit cannot be used: {review.get('date')}, {review.get('commit')}") from exc
    scope, left = _texts(review.get("scope"), "scope"), _texts(review.get("not_looked_at", []), "not_looked_at")
    _texts(review.get("limits", []), "limits")
    there = code_at(repo, commit)
    unknown = [pattern for pattern in [*scope, *left] if not any(covers(pattern, path) for path in there)]
    if not scope or unknown:
        raise ReviewError(f"no code of {commit[:8]} is meant by: {', '.join(unknown) or 'an empty scope'}")
    findings = review.get("findings")
    if not isinstance(findings, list):
        raise ReviewError("findings must be a list; an empty one says that nothing was found")
    for finding in findings:
        _check_finding(finding, there)
    ids = [finding["id"] for finding in findings]
    if len(set(ids)) < len(ids):
        raise ReviewError("two findings have the same id")
    return {**review, "commit": commit}


def _check_finding(finding: object, there: dict[str, str]) -> None:
    if not isinstance(finding, dict) or not isinstance(finding.get("id"), str) or not _ID.fullmatch(finding["id"]):
        raise ReviewError(f"a finding needs an id, a text of letters, digits, '.' and '-': {finding}")
    name = finding["id"]
    if not isinstance(finding.get("file"), str) or finding["file"] not in there:
        raise ReviewError(f"{name}: {finding.get('file')} is no code of that commit")
    if not str(finding.get("fault") or "").strip() or not str(finding.get("case") or "").strip():
        raise ReviewError(f"{name}: say the fault, and the case in which it does harm")
    if finding.get("status", UNVERIFIED) not in (UNVERIFIED, *SETTLED):
        raise ReviewError(f"{name}: the status is one of {', '.join((UNVERIFIED, *SETTLED))}")
    if finding.get("status", UNVERIFIED) != UNVERIFIED and not str(finding.get("evidence") or "").strip():
        raise ReviewError(f"{name}: {finding['status']} needs its evidence")


def reviews(repo: Path) -> tuple[dict[str, dict], list[str]]:
    """({name: review}, oldest first; what could not be used). An unreadable review covers nothing."""
    found, unread = {}, []
    for path in sorted((repo / FOLDER).glob("*.json")):
        try:
            found[path.stem] = checked(json.loads(path.read_text(encoding="utf-8")), repo)
        except (OSError, ValueError) as exc:
            unread.append(f"{path.name}: {exc}")
    return dict(sorted(found.items(), key=lambda item: item[1]["date"])), unread


def judge(repo: Path, at: str = "HEAD") -> dict:
    """Each code file of a commit: REVIEWED while it is the very file somebody read, else CHANGED or NEVER, with the lines to read."""
    commit = git_of(repo, "rev-parse", "--verify", f"{at}^{{commit}}").strip()
    kept, unread = reviews(repo)
    now, read, lines = code_at(repo, commit), {}, {NEVER: _changed_lines(repo, NOTHING, commit)}
    for name, review in kept.items():
        if review["commit"] not in read:
            read[review["commit"]], lines[review["commit"]] = code_at(repo, review["commit"]), _changed_lines(repo, review["commit"], commit)
        review["files"] = {path for path in read[review["commit"]] if _any(review["scope"], path) and not _any(review.get("not_looked_at", []), path)}
    rows = []
    for path, blob in now.items():
        by = [(name, review["commit"]) for name, review in kept.items() if path in review["files"]]
        same = [name for name, base in by if read[base][path] == blob]
        if same:
            rows.append({"path": path, "area": area_of(path), "state": SAME, "review": same[-1], "lines": 0})
        elif by:
            name, base = by[-1]
            rows.append({"path": path, "area": area_of(path), "state": CHANGED, "review": name, "since": base, "lines": lines[base].get(path, 0)})
        else:
            rows.append({"path": path, "area": area_of(path), "state": NEVER, "review": None, "lines": lines[NEVER].get(path, 0)})
    findings = [{**finding, "status": finding.get("status", UNVERIFIED), "review": name} for name, review in kept.items() for finding in review["findings"]]
    return {"schema_version": 1, "mode": "SUITE_REVIEW", "commit": commit, "reviews": len(kept), "unread": unread, "files": rows, "findings": findings,
            "limits": [{"review": name, "text": text} for name, review in kept.items() for text in [*review.get("not_looked_at", []), *review.get("limits", [])]]}


def table(state: dict) -> list[str]:
    areas: dict[str, list[dict]] = defaultdict(list)
    for row in state["files"]:
        areas[row["area"]].append(row)
    lines = [f"{'area':12}{'reviewed':>9}{'changed':>9}{'lines':>8}{'never':>7}{'lines':>8}"]
    for area, rows in [*sorted(areas.items()), ("all", state["files"])]:
        groups = [[row for row in rows if row["state"] == name] for name in (SAME, CHANGED, NEVER)]
        lines.append(f"{area:12}{len(groups[0]):9}{len(groups[1]):9}{sum(r['lines'] for r in groups[1]):8}{len(groups[2]):7}{sum(r['lines'] for r in groups[2]):8}")
    open_ones = sum(finding["status"] in (UNVERIFIED, OPEN) for finding in state["findings"])
    return [*lines, "", f"At {state['commit'][:8]}, {state['reviews']} review(s); {open_ones} finding(s) unverified or open.", *(f"could not be used: {text}" for text in state["unread"])]


def choose(state: dict, area: str | None = None, budget: int = LINES) -> list[dict]:
    """The files of one area for one reviewer: the area with the most unread lines, its largest files first, at least one. Tests come when nothing
    else waits, or when asked for: they are four fifths of all lines, and a fault in them costs less."""
    waiting: dict[str, list[dict]] = defaultdict(list)
    for row in state["files"]:
        if row["state"] != SAME and area in (None, row["area"]):
            waiting[row["area"]].append(row)
    if not waiting:
        return []
    chosen: list[dict] = []
    total = 0
    largest = max(waiting, key=lambda name: (name != "tests", sum(row["lines"] for row in waiting[name])))
    for row in sorted(waiting[largest], key=lambda row: (-row["lines"], row["path"])):
        if not chosen or total + row["lines"] <= budget:
            chosen.append(row)
            total += row["lines"]
    return chosen


def template(state: dict, chosen: list[dict]) -> dict:
    return {"schema_version": 1, "kind": KIND, "commit": state["commit"], "date": date.today().isoformat(), "by": "", "scope": [row["path"] for row in chosen],
            "not_looked_at": [], "limits": [], "findings": []}


def brief(state: dict, chosen: list[dict], answer: Path | None) -> str:
    known = [finding for finding in state["findings"] if finding["file"] in {row["path"] for row in chosen} and finding["status"] in (UNVERIFIED, OPEN, LEFT)]
    lines = [f"# Independent review: {chosen[0]['area']}, {len(chosen)} file(s), {sum(row['lines'] for row in chosen)} lines", "",
             f"Read-only. Commit {state['commit']}. The reviewer has written none of this code and is not told what its author thinks of it.", "", "## Files", ""]
    lines += [f"- {row['path']}: never reviewed, read it whole ({row['lines']} lines)" if row["state"] == NEVER else
              f"- {row['path']}: `git diff {row['since'][:12]} {state['commit'][:12]} -- {row['path']}` ({row['lines']} lines), and what it touches" for row in chosen]
    lines += ["", "## Look for each of these", "", *(f"- {kind}: {text}" for kind, text in KINDS.items()),
              "- and anything else that gives a wrong answer, loses work, or leaves the rig, a record or a file in a wrong state"]
    if known:
        lines += ["", "## Known already", "", *(f"- {finding['file']}: {finding['fault']} ({finding['status']})" for finding in known)]
    lines += ["", "## Answer", "", "Report a fault only with the case in which it does harm, run on made-up files where that is possible. Say what you did not read."]
    if answer:
        lines += [f"Fill in {answer}: `by`; `not_looked_at` (files of the scope you did not read); `limits` (texts); and per finding `id`, `file`, `line`, `kind`, `fault`, `case`, `fix`.",
                  f"Then: bridgeforge suite-review record {answer}"]
    return "\n".join(lines)


def record(repo: Path, source: Path) -> Path:
    try:
        review = checked(json.loads(source.read_text(encoding="utf-8")), repo)
    except json.JSONDecodeError as exc:
        raise ReviewError(f"{source} is no JSON: {exc}") from exc
    judged = [finding["id"] for finding in review["findings"] if finding.get("status", UNVERIFIED) != UNVERIFIED]
    if judged:
        raise ReviewError(f"{', '.join(judged)}: a finding starts {UNVERIFIED}; whoever checks it says with `settle` what that showed")
    kept = {**review, "findings": [{**finding, "status": UNVERIFIED} for finding in review["findings"]]}
    slug = re.sub(r"[^a-z0-9]+", "-", str(review["by"]).lower()).strip("-")[:30] or "review"
    target = repo / FOLDER / f"{review['date']}-{review['commit'][:8]}-{slug}.json"
    if target.exists():
        raise ReviewError(f"{target.name} is there already; a second review by the same reviewer needs another `by`")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(target, kept)
    return target


def settle(repo: Path, name: str, finding_id: str, status: str, evidence: str) -> dict:
    """What checking a finding showed. What was said before stays in it."""
    path = repo / FOLDER / f"{name.removesuffix('.json')}.json"
    if path.parent != repo / FOLDER or not path.is_file():
        raise ReviewError(f"no review {name} in {FOLDER.as_posix()}")
    review = json.loads(path.read_text(encoding="utf-8"))
    found = next((finding for finding in review.get("findings", []) if finding.get("id") == finding_id), None)
    if found is None:
        raise ReviewError(f"{name} has no finding {finding_id}")
    earlier = [*found.get("earlier", []), *([{key: found[key] for key in ("status", "evidence", "settled") if key in found}] if found.get("evidence") else [])]
    made = {**found, "status": status, "evidence": evidence, "settled": date.today().isoformat(), **({"earlier": earlier} if earlier else {})}
    atomic_write_json(path, checked({**review, "findings": [made if finding is found else finding for finding in review["findings"]]}, repo))
    return made


def gap_lines(state: dict) -> list[str]:
    lines = []
    for status, title in ((UNVERIFIED, "Not verified yet"), (OPEN, "True and not fixed"), (LEFT, "Left as it is, with the reason")):
        found = [finding for finding in state["findings"] if finding["status"] == status]
        if found:
            lines += [f"{title}: {len(found)}", *(f"  {f['review']} {f['id']} {f['file']}: {f['fault']}" + (f" [{f['evidence']}]" if f.get("evidence") else "") for f in found), ""]
    if state["limits"]:
        lines += ["Not looked at, as each review said:", *(f"  {limit['review']}: {limit['text']}" for limit in state["limits"]), ""]
    never = [row for row in state["files"] if row["state"] == NEVER]
    return [*lines, f"Never in a review: {len(never)} file(s)", *(f"  {row['path']} ({row['lines']} lines)" for row in sorted(never, key=lambda row: -row["lines"])[:20]),
            *(["  ..."] if len(never) > 20 else []), *(f"could not be used: {text}" for text in state["unread"])]


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("suite-review", help="which code an independent reviewer has read, what changed since, the brief for the next review, and the findings nobody has checked yet")
    actions = parser.add_subparsers(dest="action", required=True)
    status = actions.add_parser("status", help="per area: files reviewed, changed since their review, and never reviewed")
    following = actions.add_parser("next", help="write the brief for the next independent review")
    following.add_argument("--area", help="this area instead of the one with the most unread lines (names as in `status`)")
    following.add_argument("--lines", type=int, default=LINES, help=f"about how many lines one reviewer gets (default {LINES})")
    following.add_argument("--write", type=Path, metavar="FILE", help="also write an empty record for the reviewer's answer")
    keep = actions.add_parser("record", help="check a reviewer's answer and keep it in docs/reviews.d")
    keep.add_argument("file", type=Path)
    say = actions.add_parser("settle", help="what checking or fixing a finding showed")
    say.add_argument("review", help="the review's file name in docs/reviews.d")
    say.add_argument("finding")
    say.add_argument("status", choices=SETTLED, help="OPEN: true, not fixed; FIXED; REFUTED: it is no fault; LEFT: true, and stays for a reason")
    say.add_argument("--evidence", required=True, help="the test, the commit, the run or the reason")
    gaps = actions.add_parser("gaps", help="findings nobody checked or fixed, and what no review looked at")
    for one in (status, following, keep, say, gaps):
        one.add_argument("--repo", type=Path, help="a checkout of the repository (default: this one)")
    for one in (status, following, gaps):
        one.add_argument("--at", default="HEAD", metavar="COMMIT", help="judge the code of this commit (default: HEAD)")
    for one in (status, gaps):
        one.add_argument("--json", action="store_true")


def _run(args: argparse.Namespace) -> int:
    repo = args.repo or checkout_root()
    if args.action == "record":
        print(f"kept in {record(repo, args.file)}")
        return 0
    if args.action == "settle":
        made = settle(repo, args.review, args.finding, args.status, args.evidence)
        print(f"{args.review} {made['id']}: {made['status']}, {made['evidence']}")
        return 0
    state = judge(repo, args.at)
    if args.action == "next":
        if args.area and args.area not in {row["area"] for row in state["files"]}:
            raise ReviewError(f"no area {args.area}: {', '.join(sorted({row['area'] for row in state['files']}))}")
        for text in state["unread"]:
            print(f"bridgeforge: this review could not be used, so what it read is called never reviewed: {text}", file=sys.stderr)
        code, chosen = 2 if state["unread"] else 0, choose(state, args.area, args.lines)
        if not chosen:
            print("Every file is as it was when it was reviewed.")
            return code
        if args.write:
            if args.write.exists():
                raise ReviewError(f"{args.write} is there already")
            atomic_write_json(args.write, template(state, chosen))
        print(brief(state, chosen, args.write))
        return code
    print(json.dumps(state, indent=2, ensure_ascii=False) if args.json else "\n".join(table(state) if args.action == "status" else gap_lines(state)))
    return 2 if state["unread"] else 0


def run_cli(args: argparse.Namespace) -> int:
    try:
        return _run(args)
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2

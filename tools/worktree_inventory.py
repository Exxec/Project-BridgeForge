"""Read-only worktree audit against each checkout's cached origin/HEAD."""
import argparse
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.suite_layout import ROOT, checkouts
from tools.suite_session import git, trusted

ERRORS = (OSError, subprocess.SubprocessError, ValueError)


def registrations(repo):
    raw = git(repo, "worktree", "list", "--porcelain", "-z")
    for index, block in enumerate(raw.rstrip("\0").split("\0\0")):
        fields = {}
        for field in block.split("\0"):
            key, _, value = field.partition(" ")
            fields[key] = value
        yield {"path": fields["worktree"], "primary": index == 0, "locked": "locked" in fields, "reason": fields.get("locked"),
               "detached": "detached" in fields, "branch": fields.get("branch", "").removeprefix("refs/heads/"),
               "head": fields.get("HEAD"), "prunable": "prunable" in fields}


def inspect_tree(repo, base, common, row):
    path = Path(row["path"])
    row.update(base=base, state="unknown", outside_base=None)
    try:
        if not path.is_dir():
            return dict(row, state="missing")
        if (path.resolve() != path or not (path / ".git").exists()
                or Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() != common):
            return dict(row, state="unverified path")
        status = git(path, "status", "--porcelain", "--untracked-files=normal")
        if git(path, "rev-parse", "HEAD") != row["head"]:
            return dict(row, state="head changed")
        if base:
            row["outside_base"] = int(git(repo, "rev-list", "--count", f"{base}..{row['head']}"))
        row["state"] = "dirty" if status else "clean"
    except ERRORS as exc:
        row["error"] = type(exc).__name__
    return row


def inventory(repo):
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    try:
        base = git(repo, "rev-parse", "--verify", "refs/remotes/origin/HEAD^{commit}")
    except subprocess.CalledProcessError:
        base = None
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda row: inspect_tree(repo, base, common, row), registrations(repo)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="store_true", help="include all recognized suite clones")
    parser.add_argument("--summary", action="store_true", help="omit individual paths")
    args = parser.parse_args()
    failures = False
    reports = {}
    projects = checkouts(ROOT.parent) if args.suite else [("Project-BridgeForge", [ROOT])]
    for project, paths in projects:
        if not paths:
            reports[project] = {"error": "missing checkout"}
            failures = True
        for repo in paths:
            try:
                if args.suite and not trusted(repo, project):
                    reports[repo.name] = {"error": "unexpected origin"}
                    failures = True
                    continue
                rows = inventory(repo)
                data = {"count": len(rows), "states": dict(Counter(r["state"] for r in rows)),
                        "locked": sum(r["locked"] for r in rows), "detached": sum(r["detached"] for r in rows),
                        "reachable": sum(r["outside_base"] == 0 for r in rows),
                        "outside": sum(bool(r["outside_base"]) for r in rows),
                        "unknown": sum(r["outside_base"] is None for r in rows)}
                failures |= bool(data["unknown"])
                if not args.summary:
                    data["worktrees"] = rows
                reports[repo.name] = data
            except ERRORS as exc:
                reports[repo.name] = {"error": type(exc).__name__}
                failures = True
    print(json.dumps(reports, indent=2))
    return int(failures)


if __name__ == "__main__":
    raise SystemExit(main())

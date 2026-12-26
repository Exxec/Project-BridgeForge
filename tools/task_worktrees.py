"""Plan or reserve an isolated task worktree. Retirement is a read-only preview."""
import argparse
import json
import re
from pathlib import Path

from tools.suite_layout import ROOT
from tools.suite_session import busy, git
from tools.worktree_inventory import ERRORS, inspect_tree, registrations


def location(repo, task):
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6})?", task):
        raise ValueError("Expected a numeric roadmap item or sub-item")
    primary = Path(next(registrations(repo))["path"])
    return primary.with_name(f"{primary.name}-task-{task}")


def allocate(repo, task, owner, *, apply=False, expected=None, source='refs/remotes/origin/HEAD'):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", owner):
        raise ValueError("Use a short owner identifier")
    path = location(repo, task)
    if path.exists() or path.is_symlink():
        raise FileExistsError(str(path))
    branch = f"task/{task}"
    base = git(repo, "rev-parse", "--verify", source + "^{commit}")
    if git(repo, "branch", "--list", branch):
        raise ValueError("Local task branch already exists")
    if apply:
        if expected != base:
            raise ValueError('Supply --expected with the current preview commit before allocating')
        # An exclusive directory claim prevents concurrent callers from entering the same checkout.
        # Leave it in place on a Git failure so partial work can be inspected.
        path.mkdir()
        git(repo, "worktree", "add", "--lock", "--reason", f"task {task} owner {owner}",
            "-b", branch, str(path), base)
    return {"task": task, "owner": owner, "path": str(path), "branch": branch, "base": base, "created": apply}


def preview(repo, task):
    path = location(repo, task)
    entries = [row for row in registrations(repo) if Path(row["path"]) == path]
    if len(entries) != 1:
        raise ValueError("Expected one registered task worktree")
    base = git(repo, "rev-parse", "--verify", "refs/remotes/origin/HEAD^{commit}")
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    row = inspect_tree(repo, base, common, entries[0])
    blockers = ["open PRs and active sessions require verification", "cached base requires verification"]
    for field in ("primary", "locked", "detached", "prunable"):
        if row[field]:
            blockers.append(field)
    if row["branch"] != f"task/{task}":
        blockers.append("unexpected branch")
    if row["state"] != "clean":
        blockers.append(row["state"])
    if row["outside_base"] is None:
        blockers.append("unknown history")
    elif row["outside_base"]:
        blockers.append("unmerged")
    if row["state"] in ("dirty", "clean"):
        if busy(path):
            blockers.append("unfinished Git operation")
        if git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory"):
            blockers.append("ignored files")
        if git(path, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none") and "dirty" not in blockers:
            blockers.append("dirty")
    return dict(row, blockers=blockers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("allocate")
    add.add_argument("task")
    add.add_argument("--owner", required=True)
    add.add_argument("--expected", help="full base commit from the preview, required with --apply")
    add.add_argument("--apply", action="store_true")
    commands.add_parser("preview").add_argument("task")
    args = parser.parse_args()
    try:
        if args.action == "allocate":
            data = allocate(ROOT, args.task, args.owner, apply=args.apply, expected=args.expected)
        else:
            data = preview(ROOT, args.task)
        print(json.dumps(data, indent=2))
    except ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

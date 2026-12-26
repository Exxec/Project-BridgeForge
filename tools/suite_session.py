"""Inventory sibling checkouts. Network access and updates are opt-in."""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from tools.suite_layout import ROOT, checkouts


def git_environment():
    local = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"}
    env = {k: v for k, v in os.environ.items() if k not in local}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return env


def run(path, *args):
    return subprocess.run(args, cwd=path, capture_output=True, text=True, encoding="utf8", errors="replace",
                          check=True, timeout=60, env=git_environment()).stdout.rstrip("\n")


def git(path, *args):
    return run(path, "git", *args)


def trusted(path, project):
    url = git(path, "remote", "get-url", "origin").removesuffix(".git")
    return url in (f"https://github.com/Exxec/{project}", f"git@github.com:Exxec/{project}")


def busy(path):
    return any((path / git(path, "rev-parse", "--git-path", f)).exists()
               for f in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_START", "index.lock"))


def inspect_checkout(path, project, apply=False, fetch=False):
    row = {"name": path.name, "fetched": False}
    try:
        if path.resolve() != path or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path or not trusted(path, project):
            return dict(row, state="unexpected origin")
        if fetch or apply:
            git(path, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-prune",
                "origin", "+refs/heads/*:refs/remotes/origin/*")
            row["fetched"] = True
        head = git(path, "rev-parse", "HEAD")
        branch = git(path, "branch", "--show-current")
        row.update(head=head, branch=branch, dirty=bool(git(path, "status", "--porcelain", "--untracked-files=normal")))
        if not branch:
            return dict(row, state="detached")
        upstream = git(path, "for-each-ref", "--format=%(upstream)", f"refs/heads/{branch}")
        row["tracking"] = upstream
        if upstream != f"refs/remotes/origin/{branch}":
            return dict(row, state="check tracking")
        target = git(path, "rev-parse", "--verify", upstream)
        if row["fetched"]:
            remote = git(path, "ls-remote", "--heads", "origin", f"refs/heads/{branch}")
            if not remote:
                return dict(row, state="upstream deleted")
            if remote.split()[0] != target:
                return dict(row, state="upstream changed")
        ahead, behind = map(int, git(path, "rev-list", "--left-right", "--count", f"{head}...{target}").split())
        row.update(ahead=ahead, behind=behind)
        if row["dirty"]:
            return dict(row, state="dirty")
        if busy(path):
            return dict(row, state="operation in progress")
        if ahead:
            return dict(row, state="diverged" if behind else "ahead")
        if not behind:
            return dict(row, state="current")
        if not apply:
            return dict(row, state="behind")
        if branch not in ("main", "master") or busy(path):
            return dict(row, state="protected")
        if (git(path, "rev-parse", "HEAD") != head or git(path, "branch", "--show-current") != branch
                or git(path, "status", "--porcelain", "--untracked-files=normal")):
            return dict(row, state="changed during check")
        git(path, "merge", "--ff-only", "--no-overwrite-ignore", "--no-autostash", target)
        return dict(row, state="updated", previous=head, head=git(path, "rev-parse", "HEAD"), behind=0)
    except (OSError, subprocess.SubprocessError) as exc:
        return dict(row, state="unavailable", error=type(exc).__name__)


def report(root, apply=False, fetch=False, github=False):
    projects = {}
    for project, paths in checkouts(root):
        rows = [inspect_checkout(path, project, apply, fetch) for path in paths]
        result = {"checkouts": rows, "duplicate": len(rows) > 1, "missing": not rows}
        projects[project] = result
        if github:
            try:
                result["prs"] = json.loads(run(root, "gh", "pr", "list", "--repo", f"Exxec/{project}",
                                              "--limit", "100", "--json", "number,title,headRefOid,statusCheckRollup,url"))
            except (OSError, subprocess.SubprocessError, ValueError):
                result["prs"] = "unavailable"
    return {"projects": projects, "logical_cpus": os.cpu_count(), "free_bytes": shutil.disk_usage(root).free}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="refresh tracking refs without changing checkouts")
    parser.add_argument("--apply", action="store_true", help="fetch and fast-forward clean main/master branches")
    parser.add_argument("--github", action="store_true", help="include up to 100 open PRs per project and check states")
    args = parser.parse_args()
    data = report(ROOT.parent, args.apply, args.fetch, args.github)
    print(json.dumps(data, indent=2))
    return int(any(p["missing"] or p.get("prs") == "unavailable" or
                   any(c["state"] not in ("current", "updated") for c in p["checkouts"])
                   for p in data["projects"].values()))


if __name__ == "__main__":
    raise SystemExit(main())

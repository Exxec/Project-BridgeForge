"""Prepare and verify item 106 review packets. No review or test is performed by this tool."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from tools.suite_handoff import save
from tools.suite_layout import ROOT
from tools.suite_session import git
from tools.worktree_inventory import ERRORS


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def sources(repo, inventory, reviewer):
    if not isinstance(inventory, dict) or not all(filled(v) for v in (inventory.get("area"), inventory.get("author"), reviewer)):
        raise ValueError("Require area, author and independent reviewer")
    if reviewer.strip().casefold() == inventory["author"].strip().casefold():
        raise ValueError("The author cannot review their own work")
    sites = inventory.get("sites")
    if not isinstance(sites, list) or not sites:
        raise ValueError("No sites to review")
    tracked = set(git(repo, "ls-files", "-z").split("\0"))
    tracked.discard("")
    files, seen = {}, set()
    for site in sites:
        if not isinstance(site, dict) or set(site) != {"path", "line", "kind"}:
            raise ValueError("Expected a path, line and fault kind for each site")
        name, line, kind = site["path"], site["line"], site["kind"]
        if not filled(name) or name not in tracked or not filled(kind) or not re.fullmatch(r"K[1-9]", kind):
            raise ValueError("Expected tracked file and kind K1–K9")
        path = repo / name
        if (path.resolve() != path or not path.is_relative_to(repo) or not path.is_file()
                or type(line) is not int or line < 1 or (name, line, kind) in seen):
            raise ValueError("Invalid or duplicate review site")
        seen.add((name, line, kind))
        if name not in files:
            data = path.read_bytes()
            files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "lines": len(data.splitlines())}
        if line > files[name]["lines"]:
            raise ValueError(f"Missing line in {name}")
    return files


def assign(repo, inventory, reviewer):
    head = git(repo, "rev-parse", "HEAD")
    if isinstance(inventory, dict) and inventory.get("revision", head) != head:
        raise ValueError("Inventory revision changed. Regenerate before assigning")
    files = sources(repo, inventory, reviewer)
    for name in files:
        if git(repo, "--literal-pathspecs", "status", "--porcelain", "--", name):
            raise ValueError(f"Commit or isolate edits before assigning {name}")
    return {"version": 1, "commit": head, "inventory": json.loads(json.dumps(inventory)),
            "reviewer": reviewer.strip(), "files": files}


def check(repo, inventory, assignment, results):
    if not isinstance(assignment, dict) or assignment.get("version") != 1 or assignment.get("inventory") != inventory:
        raise ValueError("Inventory differs from the assignment")
    files = sources(repo, inventory, assignment.get("reviewer"))
    stale = assignment.get("commit") != git(repo, "rev-parse", "HEAD") or files != assignment.get("files")
    if not stale:
        stale = any(git(repo, "--literal-pathspecs", "status", "--porcelain", "--", name) for name in files)
    if not isinstance(results, list) or len(results) != len(inventory["sites"]):
        raise ValueError("Keep a result slot for each site, using null for missing verdicts")
    gaps, faults, unconfirmed = [], [], []
    for index, result in enumerate(results, 1):
        if isinstance(result, dict) and result.get("verdict") == "fault":
            if filled(result.get("verification")) and filled(result.get("evidence")):
                faults.append(index)
            else:
                unconfirmed.append(index)
        elif not isinstance(result, dict) or not filled(result.get("evidence")) or result.get("verdict") != "sound":
            gaps.append(index)
    return {"area": inventory["area"], "commit": assignment.get("commit"), "reviewer": assignment["reviewer"],
            "sites": len(results), "gaps": gaps, "faults": faults, "stale": stale,
            "unconfirmed": unconfirmed, "clear": not (stale or gaps or faults or unconfirmed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["assign", "check"])
    parser.add_argument("inventory", type=Path)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--reviewer")
    args = parser.parse_args()
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf8"))
        if args.action == "assign":
            assignment = assign(ROOT, inventory, args.reviewer)
            save(args.packet, {"assignment": assignment, "results": [None] * len(inventory["sites"])})
            return 0
        packet = json.loads(args.packet.read_text(encoding="utf8"))
        if not isinstance(packet, dict):
            raise ValueError("Invalid review packet")
        summary = check(ROOT, inventory, packet.get("assignment"), packet.get("results"))
        print(json.dumps(summary, indent=2))
        return int(not summary["clear"])
    except ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())

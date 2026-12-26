"""Record a local handoff or compare its checkout identities without executing saved instructions."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from tools.suite_layout import ROOT, checkouts
from tools.suite_session import busy, git


def capture(path):
    if path.resolve() != path or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path:
        raise ValueError("checkout path mismatch")
    return {"path": str(path), "branch": git(path, "branch", "--show-current"),
            "head": git(path, "rev-parse", "HEAD"), "busy": busy(path),
            "status": git(path, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none")}


def compare(old, new):
    keys = ("path", "branch", "head", "busy", "status")
    if not all(isinstance(row, dict) and all(k in row for k in keys) for row in (old, new)):
        return ["unavailable"]
    reasons = [key for key in keys if old[key] != new[key]]
    if old["status"] or new["status"]:
        reasons.append("dirty")
    if old["busy"] or new["busy"]:
        reasons.append("unfinished Git operation")
    return reasons


def snapshot(extra=()):
    result = {}
    for project, paths in checkouts(ROOT.parent):
        if project == "Project-BridgeForge" and ROOT not in paths:
            paths.append(ROOT)
        if not paths:
            result[project] = {}
        for path in paths:
            try:
                result[path.name] = capture(path)
            except (OSError, subprocess.SubprocessError, ValueError):
                result[path.name] = {}
    for path in extra:
        path = path.resolve()
        try:
            result[str(path)] = capture(path)
        except (OSError, subprocess.SubprocessError, ValueError):
            result[str(path)] = {}
    return result


def validate(data):
    if (not isinstance(data, dict) or data.get("version") != 1 or data.get("root") != str(ROOT)
            or not isinstance(data.get("checkouts"), dict) or not data["checkouts"]
            or not isinstance(data.get("next"), str) or not data["next"].strip()
            or not isinstance(data.get("evidence"), list)
            or not all(isinstance(entry, str) for entry in data["evidence"])
            or not isinstance(data.get("created"), str)
            or datetime.fromisoformat(data["created"]).tzinfo is None):
        raise ValueError("incomplete handoff or different active checkout")


def save(dest, data):
    with dest.open("x", encoding="utf8") as out:
        json.dump(data, out, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["save", "check"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--next", help="next safe step")
    parser.add_argument("--evidence", action="append", default=[], help="verification result, PR or pending job")
    parser.add_argument("--worktree", type=Path, action="append", default=[], help="include a linked checkout on save and check")
    args = parser.parse_args()
    if args.action == "save" and not args.next:
        parser.error("save requires --next")
    try:
        now = snapshot(args.worktree)
        if args.action == "save":
            data = {"version": 1, "created": datetime.now(timezone.utc).isoformat(), "next": args.next,
                    "evidence": args.evidence, "root": str(ROOT), "checkouts": now}
            validate(data)
            save(args.file, data)
            print(f"Saved {args.file}")
        else:
            data = json.loads(args.file.read_text(encoding="utf8"))
        validate(data)
        old = data["checkouts"]
        changes = {name: reasons for name in sorted(old.keys() | now.keys())
                   if (reasons := compare(old.get(name), now.get(name)))}
        print(json.dumps({"review": changes, "recorded_next": data.get("next"),
                          "recorded_evidence": data.get("evidence")}, indent=2))
        return int(bool(changes))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())

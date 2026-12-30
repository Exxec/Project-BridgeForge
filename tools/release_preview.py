"""Is this commit ready to be released as version V, and what exactly would be published? (ROADMAP-3 125.4)

    python tools/release_preview.py V --packages FOLDER [--github] [--write FOLDER]

FOLDER is what `tools/package_smoke.py --keep FOLDER` left (or the weekly run's `package-smoke-...` artifact): the two packages, and `report.json` with the commit they were built from, their SHA-256
and whether they worked in a clean environment. A package of another commit or version, one that was changed after it was tried, or a third one beside them is refused.

Each line is OK, NO or NOT CHECKED (what only GitHub can say, without `--github`). Exit 0 only when every line is OK; 1 otherwise. It publishes nothing, tags nothing and changes nothing in the
checkout: it prints the commands that would, for the owner to say yes to. `--write` puts the notes and SHA256SUMS.txt in a new folder, for those commands.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridgeforge.release_notes import pending_fragments, record_fragments  # noqa: E402  (found through ROOT)

OK, NO, NOT_CHECKED = "OK", "NO", "NOT CHECKED"
REPOSITORY = "Exxec/Project-BridgeForge"
VERSION = re.compile(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?")
SECONDS = 120
Row = tuple[str, str]  # (OK, NO or NOT_CHECKED, what was looked at and what was found)


def ask(command: list[str], folder: Path) -> str:
    """What a program says; ValueError when it says no."""
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SECONDS, check=False)
    if done.returncode:
        raise ValueError(f"{' '.join(command[:3])}: {(done.stderr or done.stdout).strip()[-200:]}")
    return done.stdout


def _git(repo: Path, *words: str) -> str:
    return ask(["git", *words], repo).strip()


def notes_of(changelog: str, version: str) -> tuple[str | None, str]:
    """(the version's section, what is wrong with its heading)."""
    found = re.search(rf"^## {re.escape(version)} \(([^)\n]*)\)[ \t]*$(.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL)
    if found is None:
        return None, "it has no such heading"
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", found[1]):
        return None, f"it is still ({found[1]})"
    text = found[2].strip()
    return (text, "") if text else (None, "it is empty")


def look_at_commit(repo: Path, version: str) -> list[Row]:
    head, rows = _git(repo, "rev-parse", "HEAD"), []
    changed = _git(repo, "status", "--porcelain")
    rows.append((NO, f"{len(changed.splitlines())} file(s) are not committed") if changed else (OK, "everything is committed"))
    on_main = subprocess.run(["git", "merge-base", "--is-ancestor", head, "origin/main"], cwd=repo, capture_output=True, timeout=SECONDS, check=False).returncode == 0
    rows.append((OK if on_main else NO, f"commit {head[:12]} is {'' if on_main else 'not '}in origin/main as last fetched"))
    named = {"pyproject.toml": tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"],
             "bridgeforge/__init__.py": (re.search(r'^__version__ = "([^"]*)"', (repo / "bridgeforge" / "__init__.py").read_text(encoding="utf-8"), re.MULTILINE) or ["", "none"])[1],
             "uv.lock": next((row["version"] for row in tomllib.loads((repo / "uv.lock").read_text(encoding="utf-8"))["package"] if row["name"] == "bridgeforge"), "none")}
    wrong = [f"{name} says {said}" for name, said in named.items() if said != version]
    rows.append((NO, "; ".join(wrong)) if wrong else (OK, f"{', '.join(named)} say {version}"))
    _notes, problem = notes_of((repo / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    rows.append((NO, f"CHANGELOG.md, {version}: {problem}") if problem else (OK, f"CHANGELOG.md has the notes of {version}"))
    waiting = len(pending_fragments(repo)) + sum(len(paths) for paths in record_fragments(repo).values())
    rows.append((NO, f"{waiting} fragment(s) wait to be put together (`release-notes assemble`)") if waiting else (OK, "no fragment waits"))
    there = _git(repo, "tag", "--list", f"v{version}")
    rows.append((NO, f"the tag v{version} is there already") if there else (OK, f"no tag v{version} in this clone"))
    return rows


def look_at_packages(folder: Path, version: str, head: str) -> tuple[list[Row], list[Path]]:
    """(what was found, the packages that may be published: none unless all is well)."""
    try:
        report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        if report["mode"] != "PACKAGE_SMOKE" or report["schema_version"] != 1:
            raise ValueError("it is not package_smoke's")
        tried = {str(row["name"]): (str(row["sha256"]), row["problem"]) for row in report["packages"]}
        commit, passed = str(report["commit"]), report["passed"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return [(NO, f"{folder / 'report.json'} cannot be used: {type(exc).__name__}: {exc}")], []
    wanted = {f"bridgeforge-{version}-py3-none-any.whl", f"bridgeforge-{version}.tar.gz"}
    there = {path.name: path for path in sorted((folder / "dist").iterdir()) if path.name != ".gitignore"} if (folder / "dist").is_dir() else {}  # uv writes that file
    rows = [(OK if commit == head else NO, f"the packages were built from {commit[:12]}{'' if commit == head else f', not from {head[:12]}'}"),
            (OK if passed is True and not any(problem for _digest, problem in tried.values()) else NO, f"in a clean environment they {'worked' if passed is True else 'did not work'}"),
            (OK if set(there) == wanted == set(tried) else NO, f"packages: {', '.join(there) or 'none'}" + ("" if set(there) == wanted == set(tried) else f"; expected and tried must be {', '.join(sorted(wanted))}"))]
    for name in sorted(wanted & set(there) & set(tried)):
        same = hashlib.sha256(there[name].read_bytes()).hexdigest() == tried[name][0]
        rows.append((OK if same else NO, f"{name} is {'the file that was tried' if same else 'not the file that was tried: its SHA-256 differs'}"))
    return rows, [there[name] for name in sorted(wanted)] if all(row[0] == OK for row in rows) else []


def look_at_github(repo: Path, version: str, head: str, asked: Callable[[list[str], Path], str] = ask) -> list[Row]:
    rows: list[Row] = []
    try:
        tags = asked(["git", "ls-remote", "--tags", "origin", f"v{version}"], repo).strip()
        rows.append((NO, f"GitHub has the tag v{version} already") if tags else (OK, f"GitHub has no tag v{version}"))
        runs = json.loads(asked(["gh", "run", "list", "-R", REPOSITORY, "--commit", head, "--event", "push", "--json", "workflowName,status,conclusion"], repo))
        main = [run for run in runs if run["workflowName"] == "CI"]
        said = ", ".join(run["conclusion"] or run["status"] for run in main) or "no run"
        rows.append((OK if main and all(run["conclusion"] == "success" for run in main) else NO, f"CI of this commit on main: {said}"))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        rows.append((NOT_CHECKED, f"GitHub could not be asked: {exc}"))
    return rows


def commands_of(version: str, head: str, packages: list[Path], notes: str) -> list[str]:
    files = " ".join(f'"{path.as_posix()}"' for path in packages)
    return [f'git tag -a v{version} {head} -m "BridgeForge {version}"', f"git push origin v{version}",
            f'gh release create v{version} -R {REPOSITORY} --verify-tag --title "BridgeForge {version}" --notes-file "{notes}/NOTES.md" {files} "{notes}/SHA256SUMS.txt"']


def main(argv: list[str] | None = None, repo: Path = ROOT, asked: Callable[[list[str], Path], str] = ask) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("version")
    parser.add_argument("--packages", type=Path, required=True, metavar="FOLDER", help="what `package_smoke.py --keep` left")
    parser.add_argument("--github", action="store_true", help="also ask GitHub for the tag and the checks of this commit")
    parser.add_argument("--write", type=Path, metavar="FOLDER", help="a new folder for NOTES.md and SHA256SUMS.txt; only when every line is OK")
    args = parser.parse_args(argv)
    if not VERSION.fullmatch(args.version):
        parser.error(f"{args.version!r} is no version, such as 0.4.3")
    if args.write and args.write.exists():
        parser.error(f"{args.write} is there already")
    try:
        head = _git(repo, "rev-parse", "HEAD")
        found, packages = look_at_packages(args.packages.resolve(), args.version, head)
        rows = [*look_at_commit(repo, args.version), *found, *(look_at_github(repo, args.version, head, asked) if args.github else [(NOT_CHECKED, "GitHub's tags and the checks of this commit (--github)")])]
        notes, _problem = notes_of((repo / "CHANGELOG.md").read_text(encoding="utf-8"), args.version)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"release_preview: {exc}", file=sys.stderr)
        return 1
    print("\n".join(f"{state:11} {text}" for state, text in rows))
    if notes is None or not packages or any(state != OK for state, _text in rows):
        print("Not ready. Nothing was published.")
        return 1
    if args.write:
        args.write.mkdir(parents=True)
        (args.write / "NOTES.md").write_text(notes + "\n", encoding="utf-8", newline="\n")
        (args.write / "SHA256SUMS.txt").write_text("".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in packages), encoding="utf-8", newline="\n")
    print("Ready. Nothing was published. On the owner's yes to exactly this version, these commands do it:")
    print("\n".join(f"  {line}" for line in commands_of(args.version, head, packages, args.write.resolve().as_posix() if args.write else "<the folder of --write>")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

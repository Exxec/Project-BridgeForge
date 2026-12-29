"""`suite-snapshot verify|compare|restore`: use a record that `suite-snapshot` wrote (ROADMAP-3 113.2).

- compare A B: every part that differs between two records, and the reasons only one of them has.
- verify A: fetch the recorded commits into a temporary folder, make the record again from them and from the game, Java and libraries on this
  machine now, and compare. A file that differs although its version or commit is the same was SUBSTITUTED.
- restore A --to DIR: what would be fetched, and with --apply seven new clones at the recorded commits. DIR must be new or empty and outside every
  git checkout: no worktree or checkout that exists is opened. The game, Java and the libraries are never copied; what differs from the record is listed.

The gene contract is checked with the BridgeForge that runs the command. To repeat a record exactly, restore it and run `verify` from the restored copy.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .contract_check import LIMIT, Inaccessible, commit_of, git_environment
from .file_hash import sha256_file
from .suite_graph import BRIDGEFORGE, SUITE, _short

SUBSTITUTED, CHANGED = "SUBSTITUTED", "CHANGED"
SHA = re.compile(r"[0-9a-f]{40}")
FetchAt = Callable[[str, str, Path], None]  # repo, commit, folder


class RecordError(ValueError):
    """The file is not a record this command can use."""


def read_record(path: Path) -> dict:
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RecordError(f"{path} cannot be read: {error}") from None
    parts = {"projects": dict, "game": dict, "contracts": dict, "links": list, "reasons": list, "host": dict, "label": str}
    if not isinstance(record, dict) or record.get("schema_version") != 1 or any(not isinstance(record.get(key), kind) for key, kind in parts.items()):
        raise RecordError(f"{path} is not a suite snapshot of version 1")
    if unknown := sorted(set(record["projects"]) - set(SUITE)):  # their names become folders and addresses
        raise RecordError(f"{path} names projects that are not of the suite: {', '.join(unknown)}")
    return record


def _flat(value: Any, *names: str) -> dict[tuple[str, ...], Any]:
    if isinstance(value, dict):
        return {key: held for name, inner in value.items() for key, held in _flat(inner, *names, str(name)).items()}
    return {names: value}


def _facts(record: dict) -> dict[tuple[str, ...], Any]:
    """Every fact two records can be compared by, under the path of its place. Addresses and times of a test run are not among them."""
    facts: dict[tuple[str, ...], Any] = {}
    for repo in SUITE:
        row = record["projects"].get(repo) or {}
        name = _short(repo)
        facts[name, "commit"] = row.get("commit")
        facts[name, "changed files"] = row.get("changed_files")
        facts |= _flat(row.get("dependency_files") or {}, name, "file")
        ci = row.get("ci") or {}
        facts |= {(name, "test run", f"{run['workflow']} ({run['event']})"): run["outcome"] for run in ci.get("runs", [])}
        if ci.get("error"):
            facts[name, "test run", "all"] = ci["error"]
    game = record["game"]
    facts["game", "build"] = game.get("build")
    for part in ("core_files", "rig_core_files", "runtime"):
        facts |= _flat(game.get(part) or {}, "game", part)
    for name, library in (game.get("libraries") or {}).items():
        facts["library", name, "version"] = library["version"]
        facts |= _flat(library["jars"], "library", name, "jar")
    facts["contract", "gene"] = record["contracts"].get("gene_contract_sha256")
    facts |= {("contract", pair["contract"], _short(pair["repo"])): pair["outcome"] for pair in record["contracts"].get("pairs", [])}
    facts |= {("link", _short(link["producer"]), _short(link["consumer"]), link["what"]): link["outcome"] for link in record["links"]}
    facts["RevenantLib", "jar"] = record.get("revenantlib_jar_sha256")
    facts["host", "python"] = record["host"].get("python")
    facts["host", "system"] = record["host"].get("system")
    return facts


def _same_version(path: tuple[str, ...], before: dict, after: dict) -> bool:
    """Whether the version or commit that decides this file is known and the same in both records, so the file itself was exchanged."""
    decided: tuple[str, ...]
    if path[0] == "library" and path[2] == "jar":
        decided = ("library", path[1], "version")
    elif path[1] == "file" or path == ("RevenantLib", "jar"):
        decided = (path[0], "commit")
    elif path[:2] == ("game", "core_files"):
        decided = ("game", "build")
    else:
        return False
    return before.get(decided) is not None and before.get(decided) == after.get(decided)


def compare(before: dict, after: dict) -> list[dict]:
    """One row per difference: {"kind", "about", "before", "after"}; a part only one record has reads None in the other."""
    old, new = _facts(before), _facts(after)
    rows = [{"kind": SUBSTITUTED if _same_version(path, old, new) else CHANGED, "about": " / ".join(path), "before": old.get(path), "after": new.get(path)}
            for path in sorted({*old, *new}) if old.get(path) != new.get(path)]
    if before["label"] != after["label"]:
        rows.insert(0, {"kind": CHANGED, "about": "label", "before": before["label"], "after": after["label"]})
    return rows


def _reasons(record: dict) -> set[tuple[str, str, str]]:
    return {(row["kind"], row["about"], row["why"]) for row in record["reasons"]}


def render_compare(rows: list[dict], before: dict, after: dict) -> str:
    def short(value: Any) -> str:
        text = "nothing" if value is None else str(value)
        return text[:12] if re.fullmatch(r"[0-9a-f]{40,64}", text) else text

    lines = [f"{row['kind']:<12}{row['about']}: {short(row['before'])} -> {short(row['after'])}" for row in rows] or ["no difference"]
    old, new = _reasons(before), _reasons(after)
    lines += [f"no longer   {kind} {about}: {why}" for kind, about, why in sorted(old - new)] + [f"new         {kind} {about}: {why}" for kind, about, why in sorted(new - old)]
    return "\n".join(lines) + "\n"


def _run_git(*args: str) -> None:
    try:
        done = subprocess.run(["git", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=LIMIT, check=False, env={**git_environment(os.environ), "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError) as error:
        raise Inaccessible(str(error)) from None
    if done.returncode:
        said = done.stderr.strip().splitlines()
        raise Inaccessible(next((line for line in said if line.startswith("fatal:")), said[-1] if said else f"git {args[0]} failed"))


def address_of(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def clone_history(address: str, folder: Path) -> None:
    """A new clone with its history and no files checked out."""
    _run_git("clone", "-q", "--no-hardlinks", "--no-checkout", "--", address, str(folder))  # a hard link would share the files of a clone on this disk


def clone_at(source: Path, commit: str, folder: Path) -> None:
    """A new clone of a clone on this disk, at `commit`. It has its own settings and names, reads the history from `source`, and does not push there."""
    _run_git("clone", "-q", "--shared", "--no-checkout", "--", str(source), str(folder))
    _run_git("-C", str(folder), "config", "remote.origin.pushurl", "no-push")  # a branch pushed by one commit's test would be in the next one's clone
    _run_git("-C", str(folder), "checkout", "-q", "--detach", commit)


def fetch_at(repo: str, commit: str, folder: Path) -> None:
    """A new clone of `repo` with its history, at `commit`."""
    if not SHA.fullmatch(commit):
        raise Inaccessible(f"the record holds no commit but {commit[:40]!r}")
    clone_history(address_of(repo), folder)
    _run_git("-C", str(folder), "fetch", "-q", "origin", commit)  # a commit no branch holds any more is still kept by GitHub for a while
    _run_git("-C", str(folder), "checkout", "-q", "--detach", commit)


def problem_of(repo: str, row: dict, folder: Path) -> str | None:
    """Why a restored project is not what the record holds, or None."""
    if (now := commit_of(folder)) != row["commit"]:
        return f"it is at commit {now[:12]}"
    held = row.get("dependency_files") or {}
    wrong = [name for name, digest in sorted(held.items()) if not (folder / name).is_file() or sha256_file(folder / name) != digest]
    return f"not the recorded file: {', '.join(wrong)}" if wrong else None


def fetch_recorded(record: dict, target: Path, fetch: FetchAt = fetch_at) -> tuple[dict[str, Path | None], dict[str, str]]:
    """({project: its folder, None when it could not be fetched}, {project: what is wrong})."""
    def one(repo: str) -> tuple[Path | None, str | None]:
        row = record["projects"].get(repo) or {}
        if not isinstance(row.get("commit"), str):
            return None, "the record holds no commit"
        folder = target / _short(repo)
        try:
            fetch(repo, row["commit"], folder)
        except Inaccessible as error:
            return None, str(error)
        return folder, problem_of(repo, row, folder)

    with ThreadPoolExecutor(len(SUITE)) as pool:
        found = dict(zip(SUITE, pool.map(one, SUITE), strict=True))
    return {repo: folder for repo, (folder, _why) in found.items()}, {repo: why for repo, (_folder, why) in found.items() if why}


def refusal(target: Path) -> str | None:
    """Why nothing may be restored into `target`, or None. It may not exist yet."""
    target = Path(target).expanduser().absolute()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        return f"{target} is not empty"
    for folder in (target.resolve(), *target.resolve().parents):
        if (folder / ".git").exists():
            return f"{target} lies inside the git checkout {folder}"
    return None


def restore(record: dict, target: Path, fetch: FetchAt = fetch_at) -> dict[str, str]:
    """Seven clones in `target`; what is wrong with each one that is not as recorded."""
    if why := refusal(target):
        raise RecordError(why)
    target.mkdir(parents=True, exist_ok=True)
    return fetch_recorded(record, target.resolve(), fetch)[1]


def machine_rows(record: dict, game_now: dict) -> list[dict]:
    """How the game, Java and the libraries here differ from the record. A restore copies none of them."""
    return [row for row in compare(record, {**record, "game": game_now}) if row["about"].startswith(("game /", "library /"))]


def render_restore(record: dict, target: Path, wrong: dict[str, str], applied: bool, machine: list[dict]) -> str:
    lines = [f"{'restored' if applied else 'would restore'} {record.get('at')} ({record['label']}) to {target}"]
    for repo in SUITE:
        commit = (record["projects"].get(repo) or {}).get("commit") or "no commit recorded"
        lines.append(f"  {_short(repo):<20} {commit[:12]}{'  WRONG: ' + wrong[repo] if repo in wrong else ''}")
        if changed := (record["projects"].get(repo) or {}).get("changed_files"):  # the record has only their number
            lines.append(f"  {'':<20} NOT IN THE RECORD: {changed} file(s) had uncommitted changes, which a restore cannot give back")
    lines += [f"not restored, differs here: {row['about']}" for row in machine]
    if not applied:
        lines.append("nothing was written; give --apply to do it")
    return "\n".join(lines) + "\n"


def without_commit(record: dict) -> list[str]:
    """The projects a record cannot give back, for lack of a commit."""
    return [repo for repo in SUITE if not SHA.fullmatch(str((record["projects"].get(repo) or {}).get("commit")))]


def note_on_version(record: dict, here: Path) -> str | None:
    commit = (record["projects"].get(BRIDGEFORGE) or {}).get("commit")
    now = commit_of(here)
    return None if now == commit else f"the contracts are checked with BridgeForge {now[:12]}, the record's is {str(commit)[:12]}: for an exact repeat, restore it and verify from there"


__all__ = ["RecordError", "address_of", "clone_at", "clone_history", "compare", "fetch_at", "fetch_recorded", "machine_rows", "read_record", "render_compare", "render_restore", "refusal", "restore", "without_commit"]

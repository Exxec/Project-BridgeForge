"""Run tests while checking the checkout and ignored probe release stay unchanged.

The default full-suite run also records its result in bridgeforge-state/last-suite.json (gitignored), so a commit
message can quote it with `python -m bridgeforge.test_guard --suite-line` instead of from memory; the line says so when code
changed after the suite ran (2026-10-11: a commit message once claimed a failure count the run did not have).
`--jobs [N]` runs the same suite in N parts at once (129.8), by default half as many as the machine has cores.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from bridgeforge.machine_ready import low_space
from bridgeforge.suite_jobs import FINISHED_ENV, default_jobs, run_in_parts

RESULT_FILE = Path("bridgeforge-state") / "last-suite.json"
# Git does not see these (ignored), and they hold the owner's mods, archives and records. They are too large to hash, so the guard knows only
# whether a test run made one appear in a checkout that had none: every worktree and CI (106.3 area 9).
OWNERS_FOLDERS = ("In operation", "Done", "Genes", "bridgeforge-state")
# Changes to these do not make a suite result stale: records and prose, not code. Some tests do read them, and `suite_line` says so.
RECORD_ONLY_PREFIXES = ("docs/", "ROADMAP.md", "ROADMAP-", "CHANGELOG.md", "MOD_CHANGELOG.md", "README.md", ".gitignore",
                        "bridgeforge/release_policy.json", "bridgeforge/automation_tiers.json")


def snapshot(repo: Path) -> dict[str, str]:
    repo = repo.resolve()
    status = subprocess.check_output(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=repo)
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=repo)
    result = {"<git-status>": hashlib.sha256(status).hexdigest()}
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        name = raw.decode("utf-8", errors="surrogateescape")
        path = repo / name
        if path.is_symlink():
            result[name] = "link:" + str(path.readlink())
        elif path.is_file():
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            result[name] = "<missing>"
    for name in OWNERS_FOLDERS:
        result[f"<{name}>"] = "present" if (repo / name).exists() else "absent"
    release = repo / "probe-mod" / "releases" / "bridgeforge-probe"
    result["<probe-release>"] = "present" if release.exists() else "absent"
    if release.exists():
        for path in sorted(release.rglob("*")):
            name = path.relative_to(repo).as_posix()
            if path.is_symlink():
                result[name] = "link:" + str(path.readlink())
            elif path.is_file():
                result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            elif path.is_dir():
                result[name] = "<directory>"
    return result


def changed_paths(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def parse_unittest_output(lines: list[str]) -> dict:
    """Counts and failing tests from unittest's own summary lines. A test is named by its full id (`test_x.Class.test_y`): by its bare method name,
    a known failure excused every other class's test of that name (106.3 area 9)."""
    ran = next((m for m in (re.match(r"Ran (\d+) tests? in", line) for line in reversed(lines)) if m), None)
    verdict = next((line for line in reversed(lines) if line.startswith(("OK", "FAILED"))), "")
    failures = re.search(r"failures=(\d+)", verdict)
    errors = re.search(r"errors=(\d+)", verdict)
    skipped = re.search(r"skipped=(\d+)", verdict)
    unexpected = re.search(r"unexpected successes=(\d+)", verdict)
    named = (re.match(r"(?:FAIL|ERROR|UNEXPECTED SUCCESS): (\S+)(?: \(([\w.]+)\))?", line) for line in lines)
    failed = [m.group(2) or m.group(1) for m in named if m]
    return {"tests": int(ran.group(1)) if ran else None, "failures": int(failures.group(1)) if failures else 0,
            "errors": int(errors.group(1)) if errors else 0, "skipped": int(skipped.group(1)) if skipped else 0,
            "unexpected_successes": int(unexpected.group(1)) if unexpected else 0, "failed_tests": failed, "verdict": verdict}


KNOWN_FAILURES_FILE = Path("tests") / "known_failures.json"


def load_known_failures(repo: Path) -> list[dict]:
    """Tests allowed to fail on this machine, each by its full id with a reason, the date it was added and an expiry date (ROADMAP 70 H1.8). A bare
    environmental failure on every full run taught everyone to read 'FAILED (failures=1)' as normal, which hides a second failure."""
    path = repo / KNOWN_FAILURES_FILE
    if not path.is_file():
        return []
    try:
        entries = json.loads(path.read_text(encoding="utf-8")).get("failures", [])
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict) and e.get("test")]


def failure_count(counts: dict) -> int:
    return counts.get("failures", 0) + counts.get("errors", 0) + counts.get("unexpected_successes", 0)


def apply_known_failures(counts: dict, known: list[dict], today: str) -> dict:
    """Split a run's failures into expected and unexpected. A known entry that has expired counts as unexpected again; one whose test now
    passes is listed so it can be removed."""
    failed = list(counts.get("failed_tests", []))
    active = {e["test"]: e for e in known if str(e.get("expires", "")) >= today}
    expired = [e["test"] for e in known if str(e.get("expires", "")) < today and e["test"] in failed]
    expected = [t for t in failed if t in active]
    unexpected = [t for t in failed if t not in active]
    total = failure_count(counts)
    return {"expected": expected, "unexpected": unexpected, "expired": expired,
            "now_passing": [e["test"] for e in known if e["test"] not in failed],
            "uncounted": max(0, total - len(failed))}  # failures the summary reported but no FAIL/ERROR line named


def run_recorded_suite(repo: Path, command: list[str]) -> tuple[int, dict]:
    """Run the suite, echo its output as it comes, and return (exit code, parsed counts)."""
    # The suite never sees BRIDGEFORGE_DATA_ROOT: its defaults stay in the checkout, away from the owner's data (96.5 A2).
    env = {name: value for name, value in os.environ.items() if name != "BRIDGEFORGE_DATA_ROOT"}
    process = subprocess.Popen(command, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", env=env)
    lines: list[str] = []
    assert process.stdout is not None
    for line in process.stdout:
        lines.append(line.rstrip("\r\n"))
        print(line, end="", flush=True)
    return process.wait(), parse_unittest_output(lines)


def run_given_command(repo: Path, command: list[str]) -> int:
    """Run the command after `--`; `tests.run_partitioned` writes FINISHED_ENV's file when its last test is over, so a test run of ours that ends with 0 before its last test counts as a failure."""
    with tempfile.TemporaryDirectory() as folder:
        finished = Path(folder) / "finished"
        code = subprocess.call(command, cwd=repo, env={**os.environ, FINISHED_ENV: str(finished)})
        if code == 0 and "tests.run_partitioned" in command and not finished.is_file():
            print("The test run ended with exit code 0 before its last test: counted as a failure.", file=sys.stderr)
            return 1
    return code


def save_result(repo: Path, state: dict[str, str], counts: dict, code: int) -> None:
    path = repo / RESULT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    files = {name: digest for name, digest in state.items() if not name.startswith("<")}
    path.write_text(json.dumps({"finished": time.strftime("%Y-%m-%d %H:%M:%S"), "exit_code": code, **counts, "files": files}),
                    encoding="utf-8")


def suite_line(repo: Path) -> str:
    """The `Full suite:` line for a commit message, from the last recorded run; says so when code changed since it ran. OK needs a count of
    tests and exit code 0: a suite that died part-way was quoted as "None tests, OK" (106.3 area 9)."""
    path = repo / RESULT_FILE
    if not path.is_file():
        return "Full suite: no recorded run (run `python -m bridgeforge.test_guard` first)."
    saved = json.loads(path.read_text(encoding="utf-8"))
    now = {name: digest for name, digest in snapshot(repo).items() if not name.startswith("<")}
    moved = changed_paths(saved["files"], now)
    code_moved = [name for name in moved if not name.startswith(RECORD_ONLY_PREFIXES)]
    known = saved.get("known_failures") or []
    failed = failure_count(saved) - len(known)
    if not isinstance(saved["tests"], int):
        return f"Full suite: DID NOT FINISH (exit code {saved.get('exit_code')}, no count of tests; {saved['finished']})."
    verdict = f"{failed} failure(s)" if failed else "OK" if saved.get("exit_code") == 0 else f"NOT OK (exit code {saved.get('exit_code')})"
    text = f"{saved['tests']} tests, {verdict} (skipped={saved['skipped']})"
    if known:
        text += f", {len(known)} known environmental failure(s): " + ", ".join(known)
    elif saved["failed_tests"]:
        text += " [" + ", ".join(saved["failed_tests"]) + "]"
    if code_moved:
        shown = ", ".join(code_moved[:4]) + (" ..." if len(code_moved) > 4 else "")
        return f"Full suite: NOT RERUN since code changed (last run {saved['finished']}: {text}); changed since: {shown}."
    note = f"; records only changed since: {len(moved)} file(s), the tests that read documents not rerun" if moved else ""
    return f"Full suite: {text}; run {saved['finished']}{note}."


def missing_dependencies(repo: Path) -> list[str]:
    """What pyproject.toml's `dependencies` name and this interpreter has not. Without psutil a suite run made 141 import errors and
    replaced the last recorded result with them (ROADMAP-3 88.7)."""
    import tomllib
    from importlib.metadata import PackageNotFoundError, version

    project = repo / "pyproject.toml"
    declared = tomllib.loads(project.read_text(encoding="utf-8")).get("project", {}).get("dependencies", []) if project.is_file() else []
    missing = []
    for requirement in declared:
        name = re.match(r"[A-Za-z0-9._-]+", requirement)
        try:
            version(name.group()) if name else None
        except PackageNotFoundError:
            missing.append(requirement)
    return missing


def _parts_asked(args: list[str]) -> tuple[int, Path | None] | None:
    """`--jobs [N] [--timings FOLDER]`: (how many parts, where their timings go), or None for any other call. Raises ValueError."""
    if not args or args[0] != "--jobs":
        return None
    rest = args[1:]
    jobs = int(rest.pop(0)) if rest and not rest[0].startswith("--") else default_jobs()
    timings = Path(rest[1]).resolve() if len(rest) == 2 and rest[0] == "--timings" else None
    if jobs < 1 or rest and timings is None:
        raise ValueError("use --jobs [N] [--timings FOLDER], N at least 1")
    return jobs, timings


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        parts = _parts_asked(args)
    except ValueError as exc:
        print(f"test_guard: {exc}", file=sys.stderr)
        return 2
    if parts:
        args = []
    if args and args[0] == "--":
        args.pop(0)
    if args == ["--suite-line"]:
        print(suite_line(Path.cwd().resolve()))
        return 0
    command = args or [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    repo = Path.cwd().resolve()
    missing = [] if args else missing_dependencies(repo)
    if missing:
        print(f"Environment incomplete: {sys.executable} has no {', '.join(missing)}. The suite was not run and the last recorded result is "
              "kept; install it (`uv sync`) or use the project's .venv.", file=sys.stderr)
        return 2
    full = low_space([repo, Path(tempfile.gettempdir())]) if not args else None  # a command given after `--` is a small one
    if full:
        print(f"test_guard: {full}. The suite was not run and the last recorded result is kept.", file=sys.stderr)
        return 2
    before = snapshot(repo)
    counts: dict | None = None
    try:
        if args:
            code = run_given_command(repo, command)
        else:
            code, counts = run_in_parts(repo, parts[0], parse_unittest_output, timings=parts[1]) if parts else run_recorded_suite(repo, command)
            if code == 0 and counts["tests"] is None:
                print("The suite ended with exit code 0 and no count of tests: counted as a failure.", file=sys.stderr)
                code = 1
    finally:
        changes = changed_paths(before, snapshot(repo))
        if changes:
            print("Test hermeticity FAIL: checkout/probe release changed:", file=sys.stderr)
            for path in changes:
                print("  " + path, file=sys.stderr)
                if path.strip("<>") in OWNERS_FOLDERS:
                    print("    a test made this folder: remove it, or the next run finds it there and says nothing", file=sys.stderr)
        else:
            print("Test hermeticity PASS: checkout and probe release unchanged.", flush=True)
    if counts is not None and code != 0 and not changes:
        split = apply_known_failures(counts, load_known_failures(repo), time.strftime("%Y-%m-%d"))
        counts["known_failures"] = split["expected"]
        if split["expected"] and not split["unexpected"] and not split["uncounted"]:
            print(f"Known failure(s) only, not counted as a failure: {', '.join(split['expected'])} (tests/known_failures.json).", flush=True)
            code = 0
        for name in split["expired"]:
            print(f"Known failure EXPIRED, counts as a failure again: {name} (fix it or renew the entry with a reason).", file=sys.stderr)
        for name in split["now_passing"]:
            print(f"Known failure now passes: remove {name} from tests/known_failures.json.", flush=True)
    if counts is not None and not changes:
        save_result(repo, before, counts, code)
    return 1 if changes else code


if __name__ == "__main__":
    raise SystemExit(main())

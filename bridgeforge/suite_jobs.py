"""`python -m bridgeforge.test_guard --jobs N`: the full suite in N parts at once (ROADMAP-3 129.8).

One process needs over two hours for the suite's 7,600 s of tests. Each session therefore started CI's shards by hand from a script of its
own, eight of them on a machine with 36 cores, and `--suite-line` never knew about it. The parts are CI's (`tests.run_partitioned
--shard K/N`), so a part that ends early or chooses no test fails here as it does there."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from bridgeforge.agent_command import _Family, kill_tree, start_family
from bridgeforge.safeio import append_child_output

FINISHED_ENV = "BRIDGEFORGE_SUITE_FINISHED"
POLL_SECONDS = 0.5
TAIL_LINES = 40  # what is shown of a part that died without naming a failed test
SUMMED = ("failures", "errors", "skipped", "unexpected_successes")


def default_jobs() -> int:
    """Half the cores: most tests start a Java or a Python of their own beside the part that runs them."""
    return max(1, (os.cpu_count() or 2) // 2)


def merged(parts: Iterable[dict]) -> dict:
    """One count from those of all parts; no count of tests when one part has none."""
    parts = list(parts)
    tests = [part["tests"] for part in parts]
    return {"tests": None if None in tests or not tests else sum(tests), **{key: sum(part[key] for part in parts) for key in SUMMED},
            "failed_tests": [name for part in parts for name in part["failed_tests"]],
            "verdict": "FAILED" if any(part["verdict"].startswith("FAILED") for part in parts) else "OK"}


def _shown(lines: list[str], failed: bool) -> list[str]:
    """What a person needs of a failed part: from its first failure on, or its end when it names none."""
    if not failed:
        return []
    first = next((number for number, line in enumerate(lines) if line.startswith(("FAIL: ", "ERROR: ", "UNEXPECTED SUCCESS: "))), None)
    return lines[first:] if first is not None else lines[-TAIL_LINES:]


def run_in_parts(repo: Path, jobs: int, parse: Callable[[list[str]], dict], *, timings: Path | None = None) -> tuple[int, dict]:
    """Run all parts at once, print a line as each ends and what failed in it: (exit code, the parsed counts of all together).

    Each part is a family of its own: what its tests started ends with it, also when this process is killed (on Windows; 106.3)."""
    env = {name: value for name, value in os.environ.items() if name != "BRIDGEFORGE_DATA_ROOT"}  # as for the suite in one process
    started = time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        running: dict[int, subprocess.Popen] = {}
        families: dict[int, _Family] = {}
        try:
            for part in range(1, jobs + 1):
                command = [sys.executable, "-m", "tests.run_partitioned", "--shard", f"{part}/{jobs}"]
                if timings is not None:
                    command += ["--timings", str(timings / f"part-{part}.json")]
                with append_child_output(Path(folder) / f"{part}.txt") as said:
                    running[part], families[part] = start_family(command, cwd=repo, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT,
                                                                 env={**env, FINISHED_ENV: str(Path(folder) / f"{part}.finished")})
            codes, counts = {}, {}
            while running:
                for part in [part for part, process in running.items() if process.poll() is not None]:
                    codes[part] = running.pop(part).returncode
                    families.pop(part).end()
                    lines = (Path(folder) / f"{part}.txt").read_text(encoding="utf-8", errors="replace").splitlines()
                    counts[part] = parse(lines)
                    if not (Path(folder) / f"{part}.finished").is_file():
                        codes[part], counts[part]["tests"] = codes[part] or 1, None
                    verdict = "OK" if codes[part] == 0 else "FAILED" if counts[part]["tests"] is not None else "DID NOT FINISH"
                    print(f"[{jobs - len(running)}/{jobs}] part {part}: {counts[part]['tests']} tests, {verdict} ({time.monotonic() - started:.0f}s)", flush=True)
                    for line in _shown(lines, codes[part] != 0):
                        print(f"    {line}", flush=True)
                time.sleep(POLL_SECONDS)
        finally:
            for process in running.values():  # Ctrl+C: no part goes on in a checkout that is edited next
                kill_tree(process)
            for family in families.values():
                family.end()
    return max(codes.values(), key=abs, default=1), merged(counts[part] for part in sorted(counts))

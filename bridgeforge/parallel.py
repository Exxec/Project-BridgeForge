"""Independent items checked side by side in worker processes (ROADMAP-3 95.9; first built for `target-impact`, 96.5 P10).

For commands that walk a queue or an archive and only read each mod, or write only inside it. The caller keeps the checkpoint, the
progress lines and the order of the result: `side_by_side` hands back each item as it finishes, so an interrupted run still resumes
with every finished item, and a run with any number of jobs must give the same result.
"""
from __future__ import annotations

import argparse
import os
import time
from collections.abc import Callable, Iterator
from typing import Any

# The most workers unless asked for more. 48 archives of Done/ audited on Test1 (36 threads, 2026-12-24): 548 s one at a time, 230 s
# with 4, 141 s with 8, 83 s with 16, 69 s with 30. A worker peaked at 0.25 GB, a Java compiler it starts not counted.
DEFAULT_LIMIT = 16


def default_jobs() -> int:
    """Worker processes when none are asked for: half the CPUs, up to DEFAULT_LIMIT."""
    return max(1, min(DEFAULT_LIMIT, (os.cpu_count() or 2) // 2))


def _timed(worker: Callable[..., Any], args: tuple) -> tuple[Any, float]:
    started = time.monotonic()
    return worker(*args), time.monotonic() - started


def side_by_side(worker: Callable[..., Any], tasks: list[tuple[Any, tuple]], jobs: int) -> Iterator[tuple[Any, Any, float]]:
    """(key, worker(*args), seconds) for each (key, args), as they finish. One job, or one task, runs in this process and in order.
    `worker` is a module's own function and its arguments and result can be pickled. A worker's exception ends the run as a loop's
    would, and what has not started is not started."""
    if jobs <= 1 or len(tasks) < 2:
        for key, args in tasks:
            value, seconds = _timed(worker, args)
            yield key, value, seconds
        return
    from concurrent.futures import ProcessPoolExecutor, as_completed

    pool = ProcessPoolExecutor(max_workers=min(jobs, len(tasks)))
    try:
        futures = {pool.submit(_timed, worker, args): key for key, args in tasks}
        for future in as_completed(futures):
            value, seconds = future.result()
            yield futures[future], value, seconds
    finally:  # an error, an interrupt or a caller that stops reading: do not work through the rest first
        pool.shutdown(cancel_futures=True)


def _count(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def add_jobs_argument(command: argparse.ArgumentParser) -> None:
    command.add_argument("--jobs", type=_count, default=None, metavar="N",
                         help=f"worker processes checking mods side by side (default: half the CPUs, up to {DEFAULT_LIMIT}; 1 = one at a time)")


def jobs_of(args: argparse.Namespace) -> int:
    return args.jobs if args.jobs is not None else default_jobs()

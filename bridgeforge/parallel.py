"""Independent items checked side by side in worker processes (ROADMAP-3 95.9; first built for `target-impact`, 96.5 P10).

For commands that walk a queue or an archive and only read each mod, or write only inside it. The caller keeps the checkpoint, the
progress lines and the order of the result: `side_by_side` hands back each item as it finishes, so an interrupted run resumes with
the finished items, and a run with any number of jobs must give the same result.
"""
from __future__ import annotations

import argparse
import os
import threading
import time
from collections.abc import Callable, Iterator
from itertools import islice
from typing import Any

# The most workers unless asked for more. 48 archives of Done/ audited on Test1 (36 threads, 2026-12-24): 548 s one at a time, 230 s
# with 4, 141 s with 8, 83 s with 16, 69 s with 30. A worker peaked at 0.25 GB, a Java compiler it starts not counted.
DEFAULT_LIMIT = 16
WINDOWS_LIMIT = 61  # ProcessPoolExecutor takes no more on Windows


def default_jobs() -> int:
    """Worker processes when none are asked for: half the CPUs, up to DEFAULT_LIMIT."""
    return max(1, min(DEFAULT_LIMIT, (os.cpu_count() or 2) // 2))


def _timed(worker: Callable[..., Any], args: tuple) -> tuple[Any, float]:
    started = time.monotonic()
    return worker(*args), time.monotonic() - started


def _end_with_parent() -> None:
    """Run in each worker as it starts: the worker ends at once when the process that started it is gone. Without this a killed run's
    workers went on, one agent attempt after another, on a workspace whose lock already read as free (93.17's review, 2026-12-25)."""
    from multiprocessing import parent_process

    parent = parent_process()
    if parent is None:
        return

    def watch() -> None:
        parent.join()
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


def side_by_side(worker: Callable[..., Any], tasks: list[tuple[Any, tuple]], jobs: int) -> Iterator[tuple[Any, Any, float]]:
    """(key, worker(*args), seconds) for each (key, args), as they finish. One job, or one task, runs in this process and in order.
    `worker` is a module's own function and its arguments, result and exceptions can be pickled.

    No more tasks are handed out than there are workers. After a worker's exception no other starts; what is running is waited for
    and handed back, and then the exception is raised, so nothing finished is lost. An interrupt loses only what was running."""
    if jobs <= 1 or len(tasks) < 2:
        for key, args in tasks:
            value, seconds = _timed(worker, args)
            yield key, value, seconds
        return
    from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
    from multiprocessing import get_context

    workers = min(jobs, len(tasks), WINDOWS_LIMIT)
    waiting = iter(tasks)
    failed: BaseException | None = None
    # Started alike on every system, with this process's environment as it is now: Linux's default takes the one its fork server had.
    pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"), initializer=_end_with_parent)
    try:
        running: dict[Future, Any] = {pool.submit(_timed, worker, args): key for key, args in islice(waiting, workers)}
        while running:
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                key, error = running.pop(future), future.exception()
                failed = failed or error
                if failed is None:
                    for next_key, args in islice(waiting, 1):
                        running[pool.submit(_timed, worker, args)] = next_key
                if error is None:
                    yield key, *future.result()
        if failed is not None:
            raise failed
    finally:
        pool.shutdown(cancel_futures=True)


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def add_jobs_argument(command: argparse.ArgumentParser) -> None:
    command.add_argument("--jobs", type=positive_int, default=None, metavar="N",
                         help=f"worker processes checking mods side by side (default: half the CPUs, up to {DEFAULT_LIMIT}; 1 = one at a time)")


def jobs_of(args: argparse.Namespace) -> int:
    return args.jobs if args.jobs is not None else default_jobs()

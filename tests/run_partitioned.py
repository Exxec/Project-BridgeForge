"""B5: profile or partition unittest cases without changing normal discovery."""
from __future__ import annotations

import argparse
from collections.abc import Iterator
import functools
import json
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # the pre-push hook starts this file by its path
    sys.path.insert(0, str(ROOT))

from bridgeforge.test_guard import FINISHED_ENV
from tests.behaviour import Recorder

MANIFEST = ROOT / 'tests' / 'slow_tests.json'


def flatten(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def select(cases: list[unittest.TestCase], slow: set[str], partition: str, *, subset: bool = False) -> list[unittest.TestCase]:
    """`subset`: the cases are some modules only (the pre-push, 96.5 C5), so slow ids of other modules are not stale."""
    ids = [case.id() for case in cases]
    if len(ids) != len(set(ids)):
        twice = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"Duplicate discovered test IDs: {', '.join(twice[:5])}")
    stale = slow - set(ids)
    if stale and not subset:
        raise ValueError('Unknown slow-test IDs: ' + ', '.join(sorted(stale)))
    if partition not in {'all', 'fast', 'slow'}:
        raise ValueError('Unknown partition: ' + partition)
    return [case for case in cases if partition == 'all' or ((case.id() in slow) == (partition == 'slow'))]


def module_cases(modules: list[str]) -> list[unittest.TestCase]:
    """The cases of some test modules, named as discovery names them (`test_x.Class.method`, the ids slow_tests.json uses).
    Discovery imports them with tests/ first on sys.path, as here."""
    import sys

    for folder in (str(ROOT), str(ROOT / 'tests')):
        if folder not in sys.path:
            sys.path.insert(0, folder)
    names = [name.removeprefix('tests.') for name in modules]
    return list(flatten(unittest.defaultTestLoader.loadTestsFromNames(names)))


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, recorder: Recorder | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.recorder = recorder  # 114.1: with --behaviour, what the tests really do
        self.seconds: dict[str, float] = {}
        self.started: float = 0

    def startTest(self, test):
        self.started = time.perf_counter()
        if self.recorder:
            self.recorder.begin()
        super().startTest(test)

    def stopTest(self, test):
        self.seconds[test.id()] = time.perf_counter() - self.started
        if self.recorder:
            self.recorder.end(test.id())
        super().stopTest(test)


TIMINGS = ROOT / 'tests' / 'module_timings.json'


def module_of(case_id: str) -> str:
    """`test_x.Class.method` -> `test_x` (the module discovery names it by)."""
    return case_id.split('.', 1)[0]


def shard_modules(modules: list[str], weights: dict[str, float], count: int) -> list[list[str]]:
    """Whole modules dealt longest first to the least loaded of `count` shards (96.5 C2). Deterministic: ties go to the
    lower shard and equal weights by name. A module with no measured weight counts as the median, so a new test module
    neither vanishes nor lands everywhere."""
    if count < 1:
        raise ValueError('a shard count of at least 1 is needed')
    known = sorted(weights[m] for m in modules if m in weights)
    default = known[len(known) // 2] if known else 1.0
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for module in sorted(set(modules), key=lambda m: (-weights.get(m, default), m)):
        target = min(range(count), key=lambda i: (loads[i], i))
        shards[target].append(module)
        loads[target] += weights.get(module, default)
    return shards


def select_shard(cases: list[unittest.TestCase], spec: str, weights: dict[str, float]) -> list[unittest.TestCase]:
    """The cases of shard K of N (`spec` is "K/N", 1-based)."""
    try:
        index, count = (int(part) for part in spec.split('/'))
    except ValueError as exc:
        raise ValueError(f'shard must be K/N, got {spec!r}') from exc
    if not 1 <= index <= count:
        raise ValueError(f'shard {spec}: K must be between 1 and N')
    chosen = set(shard_modules([module_of(case.id()) for case in cases], weights, count)[index - 1])
    return [case for case in cases if module_of(case.id()) in chosen]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--partition', choices=('all', 'fast', 'slow'), default='all')
    parser.add_argument('--shard', metavar='K/N', help='only shard K of N, balanced by tests/module_timings.json (96.5 C2)')
    parser.add_argument('--timings', type=Path, help='JSON report outside the tracked checkout (CI uses runner.temp)')
    parser.add_argument('--modules', nargs='+', metavar='MODULE',
                        help='only these test modules (tests.test_x or test_x), as the pre-push selects them (96.5 C5)')
    parser.add_argument('--behaviour', type=Path, metavar='FILE', help='write down what the tests run, start and check, for tests/behaviour_map.py (114.1)')
    args = parser.parse_args(argv)
    recorder = Recorder() if args.behaviour else None
    if recorder:
        recorder.install()  # before discovery: a test module takes `main` by name
    finished = os.environ.pop(FINISHED_ENV, None)  # not for the test runs that tests start
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    cases = module_cases(args.modules) if args.modules else list(flatten(unittest.defaultTestLoader.discover(str(ROOT / 'tests'))))
    try:
        chosen = select(cases, set(manifest['tests']), args.partition, subset=bool(args.modules))
        if args.shard:
            weights = json.loads(TIMINGS.read_text(encoding='utf-8'))['modules'] if TIMINGS.is_file() else {}
            chosen = select_shard(chosen, args.shard, weights)
    except ValueError as exc:
        parser.error(str(exc))
    if not chosen and not args.modules:  # a pushed module may hold slow cases only; a whole run or a shard never chooses nothing (106.3)
        parser.error(f'no test chosen of {len(cases)} discovered: nothing would run')
    label = args.partition + (f' shard {args.shard}' if args.shard else '')
    print(f'{label}: {len(chosen)} / {len(cases)} discovered cases', flush=True)
    started = time.perf_counter()
    recording = functools.partial(TimedResult, recorder=recorder)
    result = unittest.TextTestRunner(verbosity=1, resultclass=recording, buffer=True).run(unittest.TestSuite(chosen))
    elapsed = time.perf_counter() - started
    if finished:  # test_guard looks for it: a test may end this process with exit code 0
        Path(finished).touch()
    print(f'{args.partition} suite wall time: {elapsed:.3f}s', flush=True)
    if recorder:
        recorder.shard = args.shard or '1/1'
        recorder.skipped = {test.id(): why for test, why in result.skipped}
        recorder.write(args.behaviour)
    if args.timings:
        report = {'partition': args.partition, 'discovered': len(cases), 'selected': len(chosen),
                  'run': result.testsRun, 'skipped': len(result.skipped), 'successful': result.wasSuccessful(),
                  'wall_seconds': elapsed, 'seconds': result.seconds}
        args.timings.parent.mkdir(parents=True, exist_ok=True)
        args.timings.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())

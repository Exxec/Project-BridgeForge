"""ROADMAP-3 95.9: mods checked side by side give the result one-at-a-time gives, in the same order, and resume the same way."""
from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.check_impact import check_impact
from bridgeforge.corpus.corpus_recheck import corpus_recheck
from bridgeforge.done_audit import CHECKPOINT, done_audit
from bridgeforge.finding_stats import finding_stats
from bridgeforge.parallel import default_jobs, side_by_side
from tests.support import resolved_temp_dir
from tests.support import write_text as _write


def _square(number: int, marks: str) -> tuple[int, int]:
    if number == 0:
        raise ValueError("zero")
    time.sleep(0.05)
    Path(marks, str(number)).write_text("", encoding="utf-8")
    return number * number, os.getpid()


class SideBySideTests(unittest.TestCase):
    def test_every_task_is_done_once_in_other_processes(self) -> None:
        with resolved_temp_dir() as root:
            tasks = [(n, (n, str(root))) for n in range(1, 7)]
            alone = list(side_by_side(_square, tasks, 1))
            pooled = list(side_by_side(_square, tasks, 3))
        self.assertEqual([(k, v[0]) for k, v, _ in alone], [(n, n * n) for n in range(1, 7)])
        self.assertEqual(sorted((k, v[0]) for k, v, _ in pooled), [(k, v[0]) for k, v, _ in alone])
        self.assertEqual({v[1] for _, v, _ in alone}, {os.getpid()})
        self.assertNotIn(os.getpid(), {v[1] for _, v, _ in pooled})

    def test_an_error_stops_the_run_without_working_through_the_rest(self) -> None:
        with resolved_temp_dir() as root:
            with self.assertRaisesRegex(ValueError, "zero"):
                list(side_by_side(_square, [(n, (n, str(root))) for n in range(200)], 2))
            self.assertLess(len(list(root.iterdir())), 100)

    def test_the_default_is_half_the_cpus_within_bounds(self) -> None:
        for cpus, jobs in ((None, 1), (1, 1), (4, 2), (36, 16)):
            with mock.patch("bridgeforge.parallel.os.cpu_count", return_value=cpus):
                self.assertEqual(default_jobs(), jobs)


def _mod(folder: Path, name: str, *, risky: bool) -> None:
    _write(folder / "mod_info.json", json.dumps({"id": name.lower(), "name": name, "version": "1", "gameVersion": "0.98.5a-RC10"}))
    if risky:
        _write(folder / "data/scripts/Loop.java", "package data.scripts;\npublic class Loop { Runnable r = () -> {}; }\n")


def _queue(root: Path) -> Path:
    queue = root / "In operation"
    for name, risky in (("Alpha", True), ("Beta", False), ("Gamma", True)):
        _mod(queue / name / "working", name, risky=risky)
        _write(queue / name / "reports/escalations/loose-script-janino-risk--1.json", json.dumps({"findings": [{}]}))
    return queue


class CommandTests(unittest.TestCase):
    def _same(self, run) -> dict:
        alone, pooled = run(1), run(3)
        self.assertEqual(json.dumps(pooled, sort_keys=True), json.dumps(alone, sort_keys=True))
        return alone

    def test_check_impact(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            result = self._same(lambda jobs: check_impact(queue, "loose-script-janino-risk", quiet=True, jobs=jobs))
        self.assertEqual([(m["workspace"], m["verdict"]) for m in result["mods"]], [("Alpha", "UNCHANGED"), ("Beta", "CLEARED"), ("Gamma", "UNCHANGED")])

    def test_finding_stats_with_a_workspace_that_cannot_be_read(self) -> None:
        with resolved_temp_dir() as root:
            queue = _queue(root)
            (queue / "Beta/reports/escalations/ledger.jsonl").write_bytes(b"\xff\xfe\xff")
            seen: list[int] = []
            result = self._same(lambda jobs: finding_stats([queue], scan=True, jobs=jobs, progress=lambda done, *_: seen.append(done)))
        self.assertEqual([m["workspace"] for m in result["mods"]], ["Alpha", "Gamma"])
        self.assertEqual([m["workspace"] for m in result["unscanned"]], ["Beta"])
        self.assertEqual(seen, [1, 2, 3] * 2)

    def test_corpus_recheck(self) -> None:
        with resolved_temp_dir() as root:
            _queue(root)
            result = self._same(lambda jobs: corpus_recheck(root, require_report=False, jobs=jobs))
        self.assertEqual([m["mod"] for m in result["mods"]], ["Alpha", "Beta", "Gamma"])

    def test_done_audit_and_its_resume(self) -> None:
        with resolved_temp_dir() as root:
            done, queue = root / "Done", root / "queue"
            queue.mkdir()
            for name in ("Alpha", "Beta", "Gamma"):
                _mod(done / name, name, risky=name != "Beta")
            result = self._same(lambda jobs: done_audit(done, queue, quiet=True, jobs=jobs))
            self.assertEqual([m["mod"] for m in result["mods"]], ["Alpha", "Beta", "Gamma"])
            real, called = side_by_side, []

            def cut_short(worker, tasks, jobs):
                called.append([key for key, _ in tasks])
                for number, item in enumerate(real(worker, tasks, jobs)):
                    if number == 2 and len(called) == 1:
                        raise KeyboardInterrupt
                    yield item

            with mock.patch("bridgeforge.parallel.side_by_side", cut_short):
                with self.assertRaises(KeyboardInterrupt):
                    done_audit(done, queue, quiet=True, jobs=3)
                self.assertTrue((done / CHECKPOINT).is_file())
                again = done_audit(done, queue, quiet=True, jobs=3)
            self.assertEqual([len(keys) for keys in called], [3, 1])  # only what had not finished
            self.assertEqual(again, result)


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 95.9: mods checked side by side give the result one-at-a-time gives, in the same order, and resume the same way."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode.helper_cache import HelperCacheUnsafe, build_helper
from bridgeforge.check_impact import check_impact
from bridgeforge.corpus.corpus_recheck import corpus_recheck
from bridgeforge.done_audit import CHECKPOINT, done_audit
from bridgeforge.finding_stats import finding_stats
from bridgeforge.parallel import IN_A_POOL, default_jobs, side_by_side
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write


def _square(number: int, marks: str) -> tuple[int, int]:
    if number == 0:
        raise ValueError("zero")
    time.sleep(0.05)
    Path(marks, str(number)).write_text("", encoding="utf-8")
    return number * number, os.getpid()


def _beat(marks: str, name: str) -> None:
    """Counts up in its own file for up to a minute, so a test sees whether the worker still runs."""
    for count in range(600):
        Path(marks, name).write_text(str(count), encoding="utf-8")
        time.sleep(0.1)


class SideBySideTests(unittest.TestCase):
    def test_workers_end_when_the_process_that_started_them_is_killed(self) -> None:
        # 93.17's review: a killed run's workers started new agents on a workspace whose lock already read as free.
        with resolved_temp_dir() as root:
            code = ("import sys; from bridgeforge.parallel import side_by_side; from tests.test_parallel import _beat\n"
                    "if __name__ == '__main__': list(side_by_side(_beat, [(n, (sys.argv[1], n)) for n in 'ab'], 2))")
            _write(root / "run.py", code)
            marks = root / "marks"
            marks.mkdir()
            checkout = str(Path(__file__).resolve().parents[1])
            with subprocess.Popen([sys.executable, str(root / "run.py"), str(marks)], cwd=checkout,
                                  env={**os.environ, "PYTHONPATH": checkout}) as parent:
                deadline = time.monotonic() + 60
                while len(list(marks.iterdir())) < 2 and time.monotonic() < deadline:
                    time.sleep(0.1)
                started = len(list(marks.iterdir()))
                parent.kill()
            time.sleep(2)
            before = [p.read_text(encoding="utf-8") for p in sorted(marks.iterdir())]
            time.sleep(1)
            after = [p.read_text(encoding="utf-8") for p in sorted(marks.iterdir())]
        self.assertEqual(started, 2)
        self.assertEqual(before, after)

    def test_every_task_is_done_once_in_other_processes(self) -> None:
        with resolved_temp_dir() as root:
            tasks = [(n, (n, str(root))) for n in range(1, 7)]
            alone = list(side_by_side(_square, tasks, 1))
            pooled = list(side_by_side(_square, tasks, 3))
        self.assertEqual([(k, v[0]) for k, v, _ in alone], [(n, n * n) for n in range(1, 7)])
        self.assertEqual(sorted((k, v[0]) for k, v, _ in pooled), [(k, v[0]) for k, v, _ in alone])
        self.assertEqual({v[1] for _, v, _ in alone}, {os.getpid()})
        self.assertNotIn(os.getpid(), {v[1] for _, v, _ in pooled})

    def test_after_an_error_nothing_starts_and_what_was_running_is_handed_back(self) -> None:
        with resolved_temp_dir() as root:
            got = []
            with self.assertRaisesRegex(ValueError, "zero"):
                for key, _value, _seconds in side_by_side(_square, [(n, (n, str(root))) for n in range(200)], 3):
                    got.append(key)
            started = sorted(int(p.name) for p in root.iterdir())
        self.assertEqual(sorted(got), started)  # nothing that finished is lost
        self.assertLess(len(started), 20)

    def test_more_workers_than_windows_allows_is_capped(self) -> None:
        self.assertEqual(len(list(side_by_side(abs, [(n, (n,)) for n in range(70)], 70))), 70)

    def test_the_default_is_half_the_cpus_within_bounds(self) -> None:
        for cpus, jobs in ((None, 1), (1, 1), (4, 2), (36, 16)):
            with mock.patch("bridgeforge.parallel.os.cpu_count", return_value=cpus), mock.patch("bridgeforge.parallel.free_share", return_value=(99, "")):
                self.assertEqual(default_jobs(), jobs)
                self.assertEqual(default_jobs(6), min(jobs, 6))

    def test_the_default_leaves_what_others_use(self) -> None:
        """110.6: another session's suite, a game or a pool inside a pool share this machine's processors and memory."""
        def jobs(busy: float = 0.0, free_gb: float = 64.0, *, live: bool = False, inside: str = "") -> tuple[int, str]:
            said = io.StringIO()
            with mock.patch("bridgeforge.parallel.os.cpu_count", return_value=36), mock.patch("psutil.cpu_percent", return_value=busy), \
                    mock.patch("psutil.virtual_memory", return_value=mock.Mock(available=free_gb * 2**30)), \
                    mock.patch("bridgeforge.live.idle_gate.queue_at_work", return_value=live), mock.patch.dict(os.environ, {IN_A_POOL: inside}), \
                    contextlib.redirect_stderr(said):
                return default_jobs(), said.getvalue()

        self.assertEqual((16, ""), jobs())
        self.assertEqual((16, ""), jobs(busy=50.0))  # half is free, and more than half is never taken
        self.assertEqual((9, "bridgeforge: 9 worker(s) and not 16: processors 75% busy (--jobs N decides it)\n"), jobs(busy=75.0))
        self.assertEqual(1, jobs(busy=100.0)[0])
        self.assertEqual((4, "bridgeforge: 4 worker(s) and not 16: 12 GB of memory left (--jobs N decides it)\n"), jobs(free_gb=12.0))
        self.assertEqual(1, jobs(free_gb=2.0)[0])
        self.assertIn("1 worker(s) and not 16: a live run has this machine", jobs(live=True)[1])
        self.assertIn("1 worker(s) and not 16: this is a worker itself", jobs(inside="1")[1])

    def test_a_worker_knows_that_it_is_one(self) -> None:
        self.assertNotIn(IN_A_POOL, os.environ)
        self.assertEqual({"1"}, {value for _, value, _ in side_by_side(os.getenv, [(n, (IN_A_POOL,)) for n in range(3)], 2)})
        self.assertNotIn(IN_A_POOL, os.environ)


def _mod(folder: Path, name: str, *, risky: bool) -> None:
    _write(folder / "mod_info.json", json.dumps({"id": name.lower(), "name": name, "version": "1", "gameVersion": "0.98.5a-RC10"}))
    if risky:
        _write(folder / "data/scripts/Loop.java", "package data.scripts;\npublic class Loop { Runnable r = () -> {}; }\n")


def _queue(root: Path) -> Path:
    queue = root / "In operation"
    for name, risky in (("Alpha", True), ("Beta", False), ("Gamma", True)):
        _mod(queue / name / "working", name, risky=risky)
        _write(queue / name / "reports/escalations/loose-script-janino-risk--1.json", json.dumps({"findings": [{"id": "loose-script-janino-risk"}]}))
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
        self.assertEqual([(m["workspace"], m["verdict"]) for m in result["mods"]], [("Alpha", "UNCHANGED"), ("Beta", "NOT_CHECKED"), ("Gamma", "UNCHANGED")])  # no core: nothing is cleared (106.3)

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

    def test_corpus_recheck_keeps_two_copies_of_one_name_apart(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root / "In operation/Mod/working", "Mod", risky=False)
            _mod(root / "Done/Mod/Mod", "Mod", risky=True)
            seen: list[int] = []
            result = self._same(lambda jobs: corpus_recheck(root, require_report=False, jobs=jobs, progress=lambda done, *_: seen.append(done)))
        self.assertEqual(sorted(m["by_classification"].get("REVIEW", 0) for m in result["mods"]), [1, 2])  # the risky copy has one more
        self.assertEqual(seen, [1, 2, 1, 2])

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


class HelperBuildTests(unittest.TestCase):
    def test_a_class_another_process_holds_for_a_moment_is_tried_again_and_one_held_for_good_is_reported(self) -> None:
        def compiled(folder: Path) -> None:
            _write(folder / "Main.class", "new")

        real = Path.read_bytes
        for refusals, works in ((2, True), (99, False)):
            with self.subTest(refusals=refusals), resolved_temp_dir() as root:
                folder, left = root / "ast" / "d", [refusals]
                _write(folder / "Main.class", "new")  # the other process was first

                def held(path: Path, folder: Path = folder, left: list[int] = left) -> bytes:
                    if path.parent == folder and left[0]:
                        left[0] -= 1
                        raise PermissionError(13, "Permission denied", str(path))
                    return real(path)

                def refused(source: Path, target: Path) -> None:  # as Windows does; POSIX would swap the file
                    raise FileExistsError(17, "exists", str(target))

                with mock.patch.object(Path, "read_bytes", held), mock.patch("bridgeforge.bytecode.helper_cache.os.rename", refused), \
                        mock.patch("bridgeforge.bytecode.helper_cache.REPLACE_WAITS", (0, 0, 0)):
                    if works:
                        self.assertEqual(build_helper(folder, folder / "Main.class", compiled), folder)
                    else:
                        with self.assertRaisesRegex(HelperCacheUnsafe, "Permission denied"):
                            build_helper(folder, folder / "Main.class", compiled)

    def test_workers_building_the_java_helper_at_once_never_load_half_a_class(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        jdk = {"JAVA_HOME": str(Path(javac).parent.parent)}  # the one found here: a worktree's product code may find none
        with resolved_temp_dir() as root:
            for number in range(8):
                _mod(root / "Done" / f"M{number}", f"M{number}", risky=True)
            (root / "queue").mkdir()
            for attempt in range(2):  # each time with nothing built yet
                empty = root / f"temp{attempt}"
                empty.mkdir()
                with mock.patch.dict(os.environ, {name: str(empty) for name in ("TMP", "TEMP", "TMPDIR")} | jdk):
                    result = done_audit(root / "Done", root / "queue", quiet=True, all_findings=True, jobs=8)
                broken = [finding for mod in result["mods"] for finding in mod["all_findings"] if finding["id"] == "source-ast-unavailable"]
                # It failed in 2 full suites under load (2026-12-29) and nothing said why: the next failure does.
                self.assertEqual([finding["explanation"] for finding in broken], [])
                self.assertTrue(list(empty.rglob("BridgeforgeAst.class")))
                self.assertEqual(list(empty.rglob(".build-*")), [])

    def test_a_finished_class_is_left_alone_and_a_failed_compile_leaves_no_marker(self) -> None:
        with resolved_temp_dir() as root:
            folder, marker = root / "ast/d", root / "ast/d/p/Main.class"

            def compiled(own: Path) -> None:
                _write(own / "p/Main.class", "main")
                _write(own / "p/Z.class", "z")

            real, moved = os.rename, []

            def renamed(source, target):
                moved.append(Path(target).name)
                if Path(target).exists():
                    raise FileExistsError(target)  # as Windows does, on every system
                real(source, target)

            with mock.patch("bridgeforge.bytecode.helper_cache.os.rename", renamed):
                _write(folder / "p/Z.class", "cut sh")  # left by a build that was stopped
                build_helper(folder, marker, compiled)
                self.assertEqual(moved, ["Z.class", "Main.class"])  # the marker last
                self.assertEqual([(folder / "p" / name).read_text(encoding="utf-8") for name in ("Z.class", "Main.class")], ["z", "main"])
                with mock.patch("bridgeforge.bytecode.helper_cache.os.replace", side_effect=AssertionError("a finished class was replaced")):
                    build_helper(folder, marker, compiled)  # a slower process finishing the same helper

            def broken(own: Path) -> None:
                _write(own / "p/Main.class", "half")
                raise HelperCacheUnsafe("javac failed")

            with self.assertRaisesRegex(HelperCacheUnsafe, "javac failed"):
                build_helper(root / "ast/e", root / "ast/e/p/Main.class", broken)
            self.assertFalse((root / "ast/e/p/Main.class").exists())


if __name__ == "__main__":
    unittest.main()

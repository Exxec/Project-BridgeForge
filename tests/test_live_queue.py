"""probe-group live-queue (ROADMAP-3 95.3): a plan's groups installed, played, judged and, with --archive, recorded in order."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.live_queue import CONFIG_RELATIVE, INTERRUPTED_LINE, live_queue
from tests.support import resolved_temp_dir, room_on_disk


def setUpModule() -> None:
    room_on_disk()


class LiveQueueTests(unittest.TestCase):
    PLAN = {"groups": [{"group": 1, "members": [{"workspace": "Vayra"}, {"workspace": "Yunru"}]},
                       {"group": 2, "members": [{"workspace": "BrokenStar"}]},
                       {"group": 3, "members": [{"workspace": "Other"}]}]}

    def _run(self, root: Path, outcomes: dict[int, str], verdicts: dict[str, str] | None = None, **options):
        """Run the queue with stand-ins; `outcomes` maps a group number to its live verdict (LIVE_DONE or LIVE_STUCK)."""
        rig = root / "rig"
        (rig / CONFIG_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
        (rig / CONFIG_RELATIVE).write_text("{}", encoding="utf-8")
        plan = root / "plan.json"
        plan.write_text(json.dumps(self.PLAN), encoding="utf-8")
        calls: list[tuple] = []
        installed: list[int] = []

        def install(_plan, number):
            installed.append(number)
            calls.append(("install", number))

        def play(_rig, test_id):
            number = installed[-1]
            log = root / f"{test_id}.stdout.log"
            log.write_text("log\n", encoding="utf-8")
            calls.append(("play", test_id))
            verdict = outcomes.get(number, "LIVE_DONE")
            return SimpleNamespace(verdict=verdict, stage=None if verdict == "LIVE_DONE" else "combat-round-1", detail="d", log=str(log))

        def judge(_log, _config):
            members = [m["workspace"] for g in self.PLAN["groups"] if g["group"] == installed[-1] for m in g["members"]]
            return {"members": {m: {"verdict": (verdicts or {}).get(m, "PASS")} for m in members}}

        def record(_log, _config, test_id):
            calls.append(("record", test_id))
            members = [m["workspace"] for g in self.PLAN["groups"] if g["group"] == installed[-1] for m in g["members"]]
            passed = [m for m in members if (verdicts or {}).get(m, "PASS") == "PASS"]
            return {"recorded": passed, "archived": passed, "skipped": [{"mod_id": m, "verdict": (verdicts or {}).get(m)} for m in members if m not in passed]}

        out = root / "out" / "lq.json"
        options.setdefault("quiet", True)
        result = live_queue(plan, root, rig, out, play=play, install=install, judge=judge, record=record, test_prefix="LQ", **options)
        return result, calls, out

    def test_lapsed_acceptances_are_said_before_the_run_that_would_archive(self) -> None:
        # 104.61 f: `record --archive` refused such a mod only after its run.
        with resolved_temp_dir() as root:
            working = root / "Vayra" / "working"
            (working / "reports").mkdir(parents=True)
            (working / "mod_info.json").write_text('{"id":"v","version":"2"}', encoding="utf-8")
            (working / "reports" / "baseline.json").write_text(json.dumps({"mod_version": "1", "findings": ["a|b"]}), encoding="utf-8")
            result, _calls, _out = self._run(root, {}, archive=True, groups=[1])
            self.assertEqual([w.partition(":")[0] for w in result["groups"][0]["baseline_warnings"]], ["Vayra"])
        with resolved_temp_dir() as root:
            result, _calls, _out = self._run(root, {}, archive=True, groups=[1])
            self.assertNotIn("baseline_warnings", result["groups"][0])
        from unittest import mock

        with resolved_temp_dir() as root, mock.patch("bridgeforge.baseline_audit.audit_workspace", side_effect=AttributeError("odd")):
            (root / "Vayra").mkdir()
            result, _calls, _out = self._run(root, {}, archive=True, groups=[1])
            self.assertEqual((result["groups"][0]["baseline_warnings"], result["groups"][0]["live"]["verdict"]),
                             (["the accepted findings could not be checked: odd"], "LIVE_DONE"))

    def test_the_library_folder_reaches_every_install(self) -> None:
        # 93.5: a queue started away from the desk must not stop on a library the folder has.
        with resolved_temp_dir() as root, mock.patch("bridgeforge.probe.probe_group.install_group", side_effect=ValueError("stop")) as ran:
            (root / "plan.json").write_text(json.dumps(self.PLAN), encoding="utf-8")
            live_queue(root / "plan.json", root, root / "rig", root / "lq.json", groups=[1], quiet=True, libs_from=root / "mods",
                       play=mock.Mock(), judge=mock.Mock(), record=mock.Mock())
        self.assertEqual(ran.call_args.kwargs["libs_from"], root / "mods")

    def test_a_resumed_queue_tries_a_failed_install_again_and_not_the_group_that_played(self) -> None:
        # Review of 93.5: rerun with --libs-from after an interruption, the group that lacked the library kept its old error.
        with resolved_temp_dir() as root:
            (root / "plan.json").write_text(json.dumps(self.PLAN), encoding="utf-8")
            installed: list[int] = []
            first = True

            def install(_plan, number):
                installed.append(number)
                if first and number == 1:
                    raise ValueError("the rig lacks lib")

            def play(_rig, _test_id):
                verdict = "LIVE_INTERRUPTED" if first and installed[-1] == 3 else "LIVE_STUCK"
                return SimpleNamespace(verdict=verdict, stage="x", detail="d", log=None)

            def run():
                return live_queue(root / "plan.json", root, root / "rig", root / "lq.json", quiet=True, test_prefix="LQ",
                                  install=install, play=play, judge=mock.Mock(), record=mock.Mock())

            run()
            first = False
            run()
        self.assertEqual(installed, [1, 2, 3, 1, 3])

    def test_passing_groups_are_archived_and_a_stuck_one_is_not(self) -> None:
        with resolved_temp_dir() as root:
            result, calls, out = self._run(root, {2: "LIVE_STUCK"}, archive=True)
            written = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([c for c in calls if c[0] == "record"], [("record", "LQ-G1"), ("record", "LQ-G3")])
        rows = {r["group"]: r for r in result["groups"]}
        self.assertEqual(rows[1]["archived"], ["Vayra", "Yunru"])
        self.assertNotIn("archived", rows[2])
        self.assertEqual(rows[2]["triage"]["log"], str(root / "LQ-G2.stdout.log"))
        self.assertEqual([r["group"] for r in result["attention"]], [2])
        self.assertEqual(written["groups"], result["groups"])

    def test_a_person_at_the_machine_stops_the_queue_and_the_next_run_plays_the_group(self) -> None:
        # 100.10 (owner 2026-12-18): LIVE_INTERRUPTED is inconclusive. Its group is not recorded or checkpointed and is not
        # replayed in the same invocation (the person is likely still there); the queue stops and says so, and the next
        # invocation, after the idle gate, plays that group and the rest.
        with resolved_temp_dir() as root:
            err = io.StringIO()
            with redirect_stderr(err):
                result, calls, out = self._run(root, {2: "LIVE_INTERRUPTED"}, archive=True, quiet=False)
            self.assertTrue(out.with_name("lq.partial.jsonl").is_file())
            self.assertEqual([c for c in calls if c[0] in ("play", "record")], [("play", "LQ-G1"), ("record", "LQ-G1"), ("play", "LQ-G2")])
            self.assertEqual(result["stopped"], f"group 2 {INTERRUPTED_LINE}")
            self.assertIn("[2/3] group 2: ", err.getvalue())
            self.assertIn("will be re-run by the next `live-queue` invocation, after the idle gate", err.getvalue())
            self.assertNotIn("[3/3]", err.getvalue())
            self.assertEqual([r["group"] for r in result["attention"]], [2])
            self.assertNotIn("verdicts", result["groups"][1])
            (root / "rig" / "logs").mkdir(parents=True)
            (root / "rig" / "logs" / "LQ-G2.manifest.json").write_text("{}", encoding="utf-8")  # the interrupted run's
            again, calls, _ = self._run(root, {}, archive=True)
        # A run id keeps one manifest, so the group's second run gets its own id.
        self.assertEqual([c for c in calls if c[0] == "play"], [("play", "LQ-G2-R2"), ("play", "LQ-G3")])
        self.assertNotIn("stopped", again)

    def test_without_archive_nothing_is_recorded(self) -> None:
        with resolved_temp_dir() as root:
            result, calls, _ = self._run(root, {})
        self.assertFalse([c for c in calls if c[0] == "record"])
        self.assertEqual(result["groups"][0]["verdicts"], {"Vayra": "PASS", "Yunru": "PASS"})

    def test_a_failing_member_is_left_out_and_listed(self) -> None:
        with resolved_temp_dir() as root:
            result, _, _ = self._run(root, {}, verdicts={"Yunru": "FAIL"}, archive=True, groups=[1])
        row = result["groups"][0]
        self.assertEqual((row["archived"], row["not_recorded"]), (["Vayra"], [{"mod_id": "Yunru", "verdict": "FAIL"}]))
        self.assertEqual([r["group"] for r in result["attention"]], [1])

    def test_a_pass_left_unarchived_is_listed_with_why(self) -> None:
        # Vayra's Sector, 2026-11-19: PASS live, then record stopped on an uncovered caught exception, and archive on
        # unexplained shipped files. A PASS is not done until it is archived.
        with resolved_temp_dir() as root:
            rig = root / "rig"
            (rig / CONFIG_RELATIVE).parent.mkdir(parents=True)
            (rig / CONFIG_RELATIVE).write_text("{}", encoding="utf-8")
            plan = root / "plan.json"
            plan.write_text(json.dumps({"groups": [self.PLAN["groups"][0]]}), encoding="utf-8")
            log = root / "x.log"
            log.write_text("x", encoding="utf-8")

            def record(_log, _config, _test_id):
                return {"recorded": ["Vayra", "Yunru"], "archived": ["Yunru"],
                        "skipped": [{"mod_id": "vayrasector", "verdict": "PASS", "archive": "shipped-copy audit FAIL: a.csv"}]}

            result = live_queue(plan, root, rig, root / "lq.json", archive=True, quiet=True, test_prefix="LQ",
                                install=lambda *_: None,
                                play=lambda *_: SimpleNamespace(verdict="LIVE_DONE", stage=None, detail=None, log=str(log)),
                                judge=lambda *_: {"members": {"Vayra": {"verdict": "PASS"}, "Yunru": {"verdict": "PASS"}}},
                                record=record)
        self.assertEqual([r["group"] for r in result["attention"]], [1])
        self.assertIn("not archived: vayrasector (shipped-copy audit FAIL: a.csv)", result["groups"][0]["summary"])

    def test_only_the_chosen_groups_run(self) -> None:
        with resolved_temp_dir() as root:
            _, calls, _ = self._run(root, {}, groups=[2, 3])
        self.assertEqual([c[1] for c in calls if c[0] == "install"], [2, 3])

    def test_an_interrupted_queue_resumes_after_its_last_finished_group(self) -> None:
        with resolved_temp_dir() as root:
            rig = root / "rig"
            (rig / CONFIG_RELATIVE).parent.mkdir(parents=True)
            (rig / CONFIG_RELATIVE).write_text("{}", encoding="utf-8")
            plan = root / "plan.json"
            plan.write_text(json.dumps(self.PLAN), encoding="utf-8")
            out = root / "lq.json"
            played: list[str] = []
            interrupt_at = {2}

            def install(_plan, number):
                if number in interrupt_at:
                    raise KeyboardInterrupt  # the operator stops the queue; not caught like a group's own error

            def play(_rig, test_id):
                played.append(test_id)
                return SimpleNamespace(verdict="LIVE_STUCK", stage="main-menu", detail="d", log=None)

            kwargs = dict(install=install, play=play, judge=None, record=None, quiet=True, test_prefix="LQ")
            with self.assertRaises(KeyboardInterrupt):
                live_queue(plan, root, rig, out, **kwargs)
            self.assertTrue(out.with_name("lq.partial.jsonl").is_file())
            interrupt_at.clear()
            result = live_queue(plan, root, rig, out, **kwargs)
            self.assertFalse(out.with_name("lq.partial.jsonl").exists())  # removed once the summary is written
        self.assertEqual(played, ["LQ-G1", "LQ-G2", "LQ-G3"])  # group 1 played once, then taken from the checkpoint
        self.assertEqual([r["group"] for r in result["groups"]], [1, 2, 3])

    def test_a_group_that_errors_does_not_stop_the_queue(self) -> None:
        with resolved_temp_dir() as root:
            rig = root / "rig"
            (rig / CONFIG_RELATIVE).parent.mkdir(parents=True)
            (rig / CONFIG_RELATIVE).write_text("{}", encoding="utf-8")
            plan = root / "plan.json"
            plan.write_text(json.dumps(self.PLAN), encoding="utf-8")
            played: list[str] = []

            def install(_plan, number):
                if number == 1:
                    raise RuntimeError("provider missing")

            def play(_rig, test_id):
                played.append(test_id)
                return SimpleNamespace(verdict="LIVE_STUCK", stage="main-menu", detail="d", log=None)

            result = live_queue(plan, root, rig, root / "lq.json", install=install, play=play, judge=None, record=None,
                                quiet=True, test_prefix="LQ")
        self.assertEqual(result["groups"][0]["error"], "RuntimeError: provider missing")
        self.assertEqual(played, ["LQ-G2", "LQ-G3"])

    def test_the_command_prints_why_the_queue_stopped_even_when_quiet(self) -> None:
        # 100.10: with --quiet there is no progress line, so the command itself says the group will be re-run next time.
        from bridgeforge.probe.cmd_probe_group import _probe_live_queue
        stopped = f"group 2 {INTERRUPTED_LINE}"
        args = SimpleNamespace(out=Path("lq.json"), refresh=False, archive=True, plan=Path("plan.json"), group=None, note=None,
                               test_prefix="LQ", bat=None, also_enable=[], quiet=True, json=False, libs_from=Path(__file__).parent, variant=[], without_last_pass_mods=True)
        out = io.StringIO()
        with mock.patch("bridgeforge.live_queue.live_queue", return_value={"groups": [], "attention": [], "stopped": stopped}) as ran, \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            _probe_live_queue(args, Path("queue"), Path("rig"))
        self.assertIn(f"STOPPED: {stopped}", out.getvalue())
        self.assertEqual(ran.call_args.kwargs["libs_from"], Path(__file__).parent)
        self.assertFalse(ran.call_args.kwargs["repeat_last_pass"])

    def test_a_wrong_library_folder_stops_the_command_before_any_group(self) -> None:
        from bridgeforge.probe.cmd_probe_group import _probe_live_queue

        args = SimpleNamespace(variant=[], out=None, refresh=False, archive=False, libs_from=Path("no-such-folder"))
        said = io.StringIO()
        with mock.patch("bridgeforge.live_queue.live_queue") as ran, redirect_stderr(said):
            self.assertEqual(_probe_live_queue(args, Path("queue"), Path("rig")), 2)
        ran.assert_not_called()
        self.assertIn("is not a folder", said.getvalue())


if __name__ == "__main__":
    unittest.main()

"""`escalation run --all --jobs N` (ROADMAP-3 93.17): agent packets side by side, checked and never applied."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import unittest
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from unittest import mock

from bridgeforge import cli, cmd_revive
from bridgeforge.escalation import escalation
from bridgeforge.revive import packet_id, revive
from tests.support import resolved_temp_dir
from tests.test_revive import AGENT_PACKET, SETTINGS, _agent, _workspace

OTHER = "data/config/other.json"
OTHER_PACKET = packet_id("json-empty-array-element", OTHER)
# Each agent says it has started and then waits for the other one, so the packets pass only when both run at once.
MEETING_FIX = """
import json, time
packet = json.loads(Path(os.environ['BF_PACKET']).read_text(encoding='utf-8'))
meeting = Path({meeting!r})
(meeting / packet['id']).write_text('here', encoding='utf-8')
for _ in range(600):
    if len(list(meeting.iterdir())) >= {expected}:
        break
    time.sleep(0.1)
else:
    sys.exit(3)
target = Path(packet['file'])
target.write_text(target.read_text(encoding='utf-8').replace('255,,0', '255,0'), encoding='utf-8')
Path(os.environ['BF_NOTE']).write_text('Removed the empty array element; the value is unchanged.', encoding='utf-8')
"""


def _args(workspace: Path, agent: list[str], **changes) -> argparse.Namespace:
    values = {"workspace": workspace, "all": True, "quiet": False, "agent": agent, "apply": False, "retries": 0, "timeout": 120,
              "auto_accept": False, "reference_core": None, "lib": [], "jobs": 2}
    return argparse.Namespace(**{**values, **changes})


def _two_packets(root: Path) -> Path:
    workspace = _workspace(root)
    (workspace / "working" / OTHER).write_text((workspace / "working" / SETTINGS).read_text(encoding="utf-8"), encoding="utf-8")
    revive(workspace)
    return workspace


def _ledger(workspace: Path) -> list[dict]:
    path = workspace / "reports" / "escalations" / "ledger.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


class ParallelPacketTests(unittest.TestCase):
    def test_two_packets_run_at_once_and_working_is_not_changed(self) -> None:
        with resolved_temp_dir() as root:
            workspace, meeting = _two_packets(root), root / "meeting"
            meeting.mkdir()
            before = {p: (workspace / "working" / p).read_bytes() for p in (SETTINGS, OTHER)}
            agent, err = _agent(root, MEETING_FIX.format(meeting=str(meeting), expected=2)), io.StringIO()
            with contextlib.redirect_stderr(err):
                results = cmd_revive.run_packets(_args(workspace, agent), [OTHER_PACKET, AGENT_PACKET])
            after = {p: (workspace / "working" / p).read_bytes() for p in before}
            entries = _ledger(workspace)
            leftover = (escalation.packets_dir(workspace) / "run-all.partial.jsonl").exists()
        self.assertEqual([(r["packet"], r["outcome"]) for r in results], [(OTHER_PACKET, "VERIFIED"), (AGENT_PACKET, "VERIFIED")])
        self.assertEqual(after, before)
        self.assertEqual(sorted(e["packet"] for e in entries), sorted([OTHER_PACKET, AGENT_PACKET]))
        self.assertTrue(all(e["outcome"] == "VERIFIED" and "at" in e and "attempt_dir" not in e for e in entries))
        self.assertIn("[2/2]", err.getvalue())
        self.assertFalse(leftover)

    def test_the_ledger_lines_are_those_of_a_run_one_at_a_time(self) -> None:
        with resolved_temp_dir() as root:
            workspace, meeting = _two_packets(root), root / "meeting"
            meeting.mkdir()
            agent = _agent(root, MEETING_FIX.format(meeting=str(meeting), expected=1))
            for jobs in (1, 2):
                with contextlib.redirect_stderr(io.StringIO()):
                    cmd_revive.run_packets(_args(workspace, agent, jobs=jobs), [AGENT_PACKET, OTHER_PACKET])
                shutil.rmtree(workspace / "scratch")  # else the second run counts on from the verified attempts that wait
            entries = [{k: v for k, v in e.items() if k != "at"} for e in _ledger(workspace)]
        self.assertEqual(len(entries), 4)
        self.assertEqual(sorted(entries[:2], key=lambda e: e["packet"]), sorted(entries[2:], key=lambda e: e["packet"]))

    def test_a_finished_packet_is_not_run_again(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _two_packets(root)
            asked: list[list[str]] = []

            def stopped(_worker, tasks, _jobs):
                asked.append([key for key, _ in tasks])
                yield tasks[0][0], {"packet": tasks[0][0], "outcome": "VERIFIED", "attempts": []}, 1.0
                if len(asked) == 1:
                    raise KeyboardInterrupt

            args, err = _args(workspace, ["x"]), io.StringIO()
            with mock.patch("bridgeforge.parallel.side_by_side", stopped), contextlib.redirect_stderr(err):
                with self.assertRaises(KeyboardInterrupt):
                    cmd_revive.run_packets(args, [AGENT_PACKET, OTHER_PACKET])
                results = cmd_revive.run_packets(args, [AGENT_PACKET, OTHER_PACKET])
        self.assertEqual(asked, [[AGENT_PACKET, OTHER_PACKET], [OTHER_PACKET]])
        self.assertEqual([r["packet"] for r in results], [AGENT_PACKET, OTHER_PACKET])
        self.assertIn(f"[1/2] {AGENT_PACKET}: VERIFIED (from checkpoint)", err.getvalue())

    def test_every_attempt_has_its_own_ledger_line_and_time(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _two_packets(root)
            with contextlib.redirect_stderr(io.StringIO()):
                results = cmd_revive.run_packets(_args(workspace, _agent(root, "import time; time.sleep(1.1)"), retries=1), [AGENT_PACKET, OTHER_PACKET])
            entries = [e for e in _ledger(workspace) if e["packet"] == AGENT_PACKET]
        self.assertEqual({r["outcome"] for r in results}, {"FAILED"})
        self.assertEqual([e["attempt"] for e in entries], [1, 2])
        self.assertLess(entries[0]["at"], entries[1]["at"])

    def test_a_worker_that_dies_is_an_error_message(self) -> None:
        with resolved_temp_dir() as root:
            workspace, err = _two_packets(root), io.StringIO()
            with mock.patch.object(cmd_revive, "run_packets", side_effect=BrokenProcessPool("a worker died")), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["escalation", "run", str(workspace), "--all", "--jobs", "2", "--agent", "x"]), 2)
        self.assertIn("a worker died", err.getvalue())

    def test_jobs_with_apply_or_one_packet_is_refused_before_any_agent_starts(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _two_packets(root)
            for extra in (["--all", "--apply"], [AGENT_PACKET]):
                err = io.StringIO()
                with self.subTest(extra), mock.patch.object(cmd_revive, "run_packets") as ran, contextlib.redirect_stderr(err):
                    self.assertEqual(cli.main(["escalation", "run", str(workspace), *extra, "--jobs", "2", "--agent", "x"]), 2)
                ran.assert_not_called()
                self.assertIn("--jobs", err.getvalue())


if __name__ == "__main__":
    unittest.main()

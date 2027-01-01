"""ROADMAP-3 106.3, review area 2: running an agent on a packet, applying its attempt, and pruning (C1, C2, C3, C6, C9, C11, C12)."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import unittest
import zipfile
from dataclasses import asdict
from pathlib import Path
from unittest import mock

from bridgeforge import cmd_revive
from bridgeforge.baseline import accept_findings, finding_dict_baseline_key
from bridgeforge.cli import main
from bridgeforge.escalation import attempt_state
from bridgeforge.escalation.escalation import (EscalationError, UsageLimitReached, _remove_attempts, apply_verified, list_packets, load_packet, run_lock, run_packet,
                                               verify)
from bridgeforge.escalation.escalation_policy import FAIL, PASS, _compile_check, evaluate_attempt
from bridgeforge.escalation.escalation_review import review_sheet
from bridgeforge.escalation.new_damage import added_damage
from bridgeforge.escalation.prune import prune_sandboxes
from bridgeforge.jsonl_log import read_records
from bridgeforge.models import Finding
from bridgeforge.revive import _scan, packet_id, revive
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_revive import AGENT_FIX, AGENT_PACKET, SETTINGS, _agent, _workspace

def _core(root: Path) -> Path:
    core = root / "core"
    slot = {"id": "WS1", "type": "ENERGY", "size": "SMALL"}
    for name, text in {"data/hullmods/hull_mods.csv": "name,id\nArmor,heavyarmor\n", "data/hulls/ship_data.csv": "name,id\nLasher,lasher\n",
                       "data/hulls/wing_data.csv": "id\ntalon_wing\n", "data/weapons/weapon_data.csv": "name,id\nBeam,vbeam\n",
                       "data/hulls/lasher.ship": json.dumps({"hullId": "lasher", "hullSize": "FRIGATE", "weaponSlots": [slot]}),
                       "data/weapons/vbeam.wpn": json.dumps({"id": "vbeam", "type": "ENERGY", "size": "SMALL"})}.items():
        _write(core / name, text)
    return core


NO_NOTE_FIX = AGENT_FIX.split("Path(os.environ['BF_NOTE'])")[0]
REFERENCES = "content-reference-unresolved"


def _revived(root: Path) -> Path:
    workspace = _workspace(root)
    revive(workspace)
    return workspace


def _attempt(workspace: Path, number: int = 1) -> Path:
    return workspace / "scratch" / "escalations" / AGENT_PACKET / f"attempt-{number}"


def _ledger_path(workspace: Path) -> Path:
    return workspace / "reports" / "escalations" / "ledger.jsonl"


def _ledger(workspace: Path) -> list[dict]:
    return [json.loads(line) for line in _ledger_path(workspace).read_text(encoding="utf-8").split("\n") if line] if _ledger_path(workspace).is_file() else []


def _forget_state(attempt: Path) -> None:
    """The attempt as one from before 2026-12-28 looks."""
    for name in (attempt_state.OUTCOME_FILE, attempt_state.START_FINDINGS_FILE):
        (attempt / name).unlink()


def _finding(finding: str, *evidence: str, file: str | None = None, classification: str = "REVIEW") -> dict:
    return {"id": finding, "file": file, "classification": classification, "severity": "high", "confidence": "HIGH", "explanation": "e", "evidence": list(evidence)}


@contextlib.contextmanager
def _other_process():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        yield process.pid
    finally:
        process.kill()
        process.wait()


def _hold_lock(workspace: Path, pid: int) -> None:
    _write(workspace / "scratch" / "escalations" / "RUN.lock", f"{pid}\n")


class ApplyTests(unittest.TestCase):
    def test_a_later_failed_run_is_not_applied_on_an_earlier_runs_verdict(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            self.assertEqual(run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))["outcome"], "VERIFIED")
            self.assertEqual(run_packet(workspace, AGENT_PACKET, _agent(root, NO_NOTE_FIX), retries=0)["outcome"], "FAILED")
            with self.assertRaises(EscalationError) as refused:
                apply_verified(workspace, AGENT_PACKET, attempt=2)
            self.assertIn("newest ledger entry is FAILED", str(refused.exception))
            again = _ledger(workspace)[-1]  # a run before 2026-12-28 numbered from 1 again and removed what was there
            _write(_ledger_path(workspace), json.dumps(_ledger(workspace)[0]) + "\n" + json.dumps({**again, "attempt": 1}) + "\n")
            for attempt in (None, 1):
                with self.subTest(attempt), self.assertRaises(EscalationError):
                    apply_verified(workspace, AGENT_PACKET, attempt=attempt)
            _forget_state(_attempt(workspace))  # and the ledger alone says so for an older attempt
            with self.assertRaises(EscalationError):
                apply_verified(workspace, AGENT_PACKET)
            self.assertIn("255,,0", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))

    def test_the_newest_run_decides_which_attempt_is_applied(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            second = f"if 'attempt-1' in os.getcwd(): sys.exit(0)\n{AGENT_FIX}"
            self.assertEqual(len(run_packet(workspace, AGENT_PACKET, _agent(root, second))["attempts"]), 2)
            attempts = _ledger_path(workspace).read_text(encoding="utf-8")
            _remove_attempts(workspace, AGENT_PACKET, keep=None)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))  # attempt 2 of the run before is gone, though its line says VERIFIED
            self.assertIn('"attempt": 2, "outcome": "VERIFIED"', attempts)
            self.assertEqual(apply_verified(workspace, AGENT_PACKET)["attempt"], 1)

    def test_a_verified_attempt_waits_through_a_run_that_ends_without_one(self) -> None:
        for body, ends in ((NO_NOTE_FIX, False), ("print('Claude usage limit reached')\nsys.exit(1)\n", True)):
            with self.subTest(body), resolved_temp_dir() as root:
                workspace = _revived(root)
                run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
                for _again in range(2):  # and through the next, whose leftovers go
                    with self.assertRaises(UsageLimitReached) if ends else contextlib.nullcontext():
                        self.assertEqual([a["attempt"] for a in run_packet(workspace, AGENT_PACKET, _agent(root, body))["attempts"]], [2, 3])
                    self.assertEqual(attempt_state.waiting_attempt(workspace, AGENT_PACKET), 1)
                sheet = Path(review_sheet(workspace, gate=False)["sheet"]).read_text(encoding="utf-8")
                self.assertIn("Attempt 1 of an earlier run is VERIFIED", sheet)
                states = {row["attempt"]: row["state"] for row in prune_sandboxes(workspace, apply=True)["attempts"]}
                self.assertEqual(states[1], "KEPT")
                self.assertEqual(apply_verified(workspace, AGENT_PACKET)["attempt"], 1)
                self.assertIn("[255,0]", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))

    def test_a_new_verified_attempt_replaces_the_waiting_one(self) -> None:
        for apply in (False, True):
            with self.subTest(apply=apply), resolved_temp_dir() as root:
                workspace = _revived(root)
                run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
                result = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX), apply=apply)
                self.assertEqual(result["attempts"][-1]["attempt"], 2)
                self.assertFalse(_attempt(workspace, 1).exists())
                self.assertEqual(attempt_state.waiting_attempt(workspace, AGENT_PACKET), None if apply else 2)

    def test_prune_lets_go_of_a_verified_attempt_a_later_one_replaced(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            second = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX), ledger=False)["attempts"][-1]  # as a --jobs worker runs it
            self.assertTrue((_attempt(workspace) / "working").is_dir())  # the caller may die before it records the new one
            recorded = {k: second[k] for k in ("packet", "attempt", "outcome", "agent_exit")}
            _write(_ledger_path(workspace), "".join(json.dumps(e) + "\n" for e in (*_ledger(workspace), recorded)))
            self.assertEqual([row["state"] for row in prune_sandboxes(workspace, apply=True)["attempts"]], ["PRUNED", "KEPT"])

    def test_an_attempt_from_before_the_applied_one_does_not_wait(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            self.assertEqual(attempt_state.waiting_attempt(workspace, AGENT_PACKET), 1)
            applied = {**_ledger(workspace)[0], "attempt": 2, "outcome": "APPLIED"}
            _write(_ledger_path(workspace), "".join(json.dumps(e) + "\n" for e in (*_ledger(workspace), applied)))
            self.assertIsNone(attempt_state.waiting_attempt(workspace, AGENT_PACKET))

    def test_an_attempt_that_never_finished_is_not_applied(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            (_attempt(workspace) / attempt_state.OUTCOME_FILE).unlink()  # the next run, killed while its agent worked
            with self.assertRaises(EscalationError) as refused:
                apply_verified(workspace, AGENT_PACKET)
            self.assertIn("UNFINISHED", str(refused.exception))

    def test_apply_waits_for_a_run_in_progress(self) -> None:
        with resolved_temp_dir() as root, _other_process() as pid:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            _hold_lock(workspace, pid)
            with self.assertRaises(EscalationError) as refused:
                apply_verified(workspace, AGENT_PACKET)
            self.assertIn(f"PID {pid}", str(refused.exception))
            self.assertIn("255,,0", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))

    def test_an_older_attempt_is_applied_unless_its_agent_failed_or_the_ledger_is_unreadable(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            _forget_state(_attempt(workspace))
            entry = _ledger(workspace)[-1]
            for agent_exit, said in ((None, "timeout"), (3, "exit code 3")):
                _write(_ledger_path(workspace), json.dumps({**entry, "agent_exit": agent_exit}) + "\n")
                with self.subTest(agent_exit), self.assertRaises(EscalationError) as refused:
                    apply_verified(workspace, AGENT_PACKET)
                self.assertIn(said, str(refused.exception))
            _write(_ledger_path(workspace), json.dumps(entry) + '\n{"packet": "cut sho\n')
            with self.assertRaises(EscalationError) as refused:
                apply_verified(workspace, AGENT_PACKET)
            self.assertIn("cannot be read", str(refused.exception))
            _write(_ledger_path(workspace), json.dumps(entry) + "\n")
            self.assertEqual(apply_verified(workspace, AGENT_PACKET)["attempt"], 1)
            self.assertIn("[255,0]", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))


class AgentEndTests(unittest.TestCase):
    def test_an_agent_killed_or_failed_after_its_edit_is_not_verified_and_its_files_stay(self) -> None:
        for ending, said, exit_code in (("import time\ntime.sleep(90)\n", "timeout of 4s", None), ("sys.exit(3)\n", "exit code 3", 3)):
            with self.subTest(said), resolved_temp_dir() as root:
                workspace = _revived(root)
                result = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX + ending), retries=0, timeout=4, apply=True)
                last = result["attempts"][-1]
                self.assertEqual((result["outcome"], last["agent_exit"]), ("FAILED", exit_code))
                self.assertIn(said, last["reasons"][0])
                self.assertIn("[255,0]", (_attempt(workspace) / "working" / SETTINGS).read_text(encoding="utf-8"))
                self.assertIn("255,,0", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))

    def test_the_gate_does_not_pass_an_attempt_that_failed(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX + "sys.exit(3)\n"), retries=0)
            gate = evaluate_attempt(load_packet(workspace, AGENT_PACKET), workspace, _attempt(workspace) / "working", [SETTINGS], [], {})
        status = {c["check"]: c["status"] for c in gate["checks"]}
        self.assertEqual((status["attempt"], status["verifier"]), (FAIL, PASS))

    def test_a_usage_limit_ends_the_run_without_a_failure_per_packet(self) -> None:
        for body in ("print(\"You've hit your session limit, resets 3pm\")\nsys.exit(1)\n", "print('Claude usage limit reached')\n"):
            with self.subTest(body), resolved_temp_dir() as root:
                workspace = _revived(root)
                with self.assertRaises(UsageLimitReached) as stopped:
                    run_packet(workspace, AGENT_PACKET, _agent(root, body))
                self.assertIn(AGENT_PACKET, str(stopped.exception))
                self.assertEqual(_ledger(workspace), [])
                self.assertFalse(_attempt(workspace, 2).exists())
                self.assertEqual(attempt_state.folder_outcome(_attempt(workspace))["outcome"], attempt_state.STOPPED)

    def test_a_usage_limit_stops_run_all_and_the_finished_packets_are_kept(self) -> None:
        for jobs in (1, 2):
            with self.subTest(jobs=jobs), resolved_temp_dir() as root:
                workspace = _workspace(root)
                for name in ("b", "c", "d"):
                    _write(workspace / "working" / f"data/config/{name}.json", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))
                revive(workspace)
                names = [packet_id("json-empty-array-element", f"data/config/{name}.json") for name in ("b", "c", "d")]
                calls = root / "calls.txt"
                body = ("import json, time\nname = json.loads(Path(os.environ['BF_PACKET']).read_text(encoding='utf-8'))['file']\n"
                        # c waits until b has started: on a slow machine its limit ended the run before b's agent began.
                        f"seen = Path({str(calls)!r})\n"
                        "while name.endswith('c.json') and not (seen.is_file() and 'b.json' in seen.read_text()): time.sleep(0.05)\n"
                        "with seen.open('a') as calls: calls.write(name + ' ')\n"
                        "if name.endswith('c.json'): print(\"You've hit your session limit\"); sys.exit(1)\n"
                        f"if name.endswith('b.json'): time.sleep({0 if jobs == 1 else 8})\n"
                        "Path(name).write_text(Path(name).read_text(encoding='utf-8').replace('255,,0', '255,0'), encoding='utf-8')\n"
                        "Path(os.environ['BF_NOTE']).write_text('why')\n")
                args = argparse.Namespace(workspace=workspace, all=True, quiet=True, agent=_agent(root, body), apply=False, retries=1, timeout=60,
                                          auto_accept=False, reference_core=None, lib=[], jobs=jobs)
                with self.assertRaises(UsageLimitReached):
                    cmd_revive.run_packets(args, names)
                self.assertEqual(sorted(calls.read_text(encoding="utf-8").split()), ["data/config/b.json", "data/config/c.json"])
                self.assertEqual([(e["packet"], e["outcome"]) for e in _ledger(workspace)], [(names[0], "VERIFIED")])
                partial = read_records(workspace / "reports/escalations/run-all.partial.jsonl").records[1:]
                self.assertEqual([record["key"] for record in partial], names[:1])

    def test_a_mods_own_words_about_a_limit_do_not_end_the_run(self) -> None:
        for body in ("print('the ship system usage limit is 3', flush=True)\nimport time\ntime.sleep(60)\n",
                     "print('the ship system usage limit is 3')\nsys.exit(1)\n",
                     "print('I did not fix the text about the usage limit reached by a ship system')\nsys.exit(1)\n",
                     "print('the hull mod has a usage limit. ' * 30)\nprint('usage limit reached')\nsys.exit(1)\n"):
            with self.subTest(body), resolved_temp_dir() as root:
                workspace = _revived(root)
                self.assertEqual(run_packet(workspace, AGENT_PACKET, _agent(root, body), retries=0, timeout=4)["outcome"], "FAILED")
                self.assertEqual(_ledger(workspace)[-1]["outcome"], "FAILED")

    def test_an_agent_that_did_its_work_may_speak_of_a_usage_limit(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            self.assertEqual(run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX + "print('the hull mod has a usage limit')\n"))["outcome"], "VERIFIED")
            idle = _agent(root, "print('the hull mod has a usage limit. ' + 'I could not find the array. ' * 20)\n")
            self.assertEqual(run_packet(workspace, AGENT_PACKET, idle, retries=0)["outcome"], "FAILED")


class NewDamageTests(unittest.TestCase):
    def _worse(self, before: list[dict], after: list[dict]) -> str:
        return " | ".join(text for entry in added_damage(before, after) for text in (["NEW " + entry["id"]] if entry["new"] else entry["worse"]))

    def test_what_counts_as_new_damage(self) -> None:
        one = _finding(REFERENCES, "common prefix: ab_ (2 ids)", "weapon:gun (1 file(s))", "hull:old (2 file(s))")
        line = _finding("x", "line:5", "call:get(a)", file="A.java")
        for name, before, after, said in (
            ("a new finding", [], [line], "NEW x"),
            ("one more id", [one], [_finding(REFERENCES, *one["evidence"], "hull:newly_broken (1 file(s))")], "hull:newly_broken (1 file(s))"),
            ("one id for another", [one], [_finding(REFERENCES, "weapon:other (1 file(s))", "hull:old (2 file(s))")], "weapon:other"),
            ("the same id in another file too", [one], [_finding(REFERENCES, "weapon:gun (2 file(s))", "hull:old (2 file(s))")], "weapon:gun (2 file(s)): 2, 1 before"),
            ("a higher classification", [one], [{**one, "classification": "MANUAL"}], "1 now MANUAL or UNKNOWN, 0 before"),
            ("a note that became work", [{**line, "classification": "SAFE"}], [line], "1 now REVIEW or higher"),
            ("the same call on one more line", [line], [line, {**line, "evidence": ["line:9", "call:get(a)"]}], "2 of them, 1 before"),
            ("one more line in one finding", [_finding("y", "line:5")], [_finding("y", "line:5", "line:9")], "listed 2 times, 1 before"),
            ("another value", [_finding("z", "fighter-bays:2")], [_finding("z", "fighter-bays:0")], "fighter-bays:0"),
            ("more hidden behind a cut list", [_finding("c", "a", "... 3 more")], [_finding("c", "a", "... 4 more")], "4, 3 before"),
            ("an item a cut list may have hidden", [_finding("c", "a", "... 3 more")], [_finding("c", "b", "... 2 more")], "b (that list was cut short"),
            ("a file more in a list of files", [_finding("l", "Old: New (2 file(s): A.java, B.java)")], [_finding("l", "Old: New (2 file(s): A.java, C.java)")], "Old: New in C.java"),
        ):
            with self.subTest(name):
                self.assertIn(said, self._worse(before, after))

    def test_what_does_not(self) -> None:
        for name, before, after in (
            ("moved lines", ["line:5", "line 12: cannot find symbol", "Foo.java:31: Carina", "Line 3, Column 7: x"],
             ["line:8", "line 14: cannot find symbol", "Foo.java:40: Carina", "Line 5, Column 9: x"]),
            ("fewer items and lower counts", ["common prefix: ab_ (3 ids)", "hull:a (2 file(s))", "hull:b (1 file(s))", "count:5", "... 9 more"],
             ["common prefix: ab_ (2 ids)", "hull:a (1 file(s))", "count:4", "... 1 more"]),
            ("a file less in a list of files", ["Old: New (2 file(s): A.java, B.java)"], ["Old: New (1 file(s): B.java)"]),
            ("other order", ["a", "b"], ["b", "a"]),
        ):
            with self.subTest(name):
                self.assertEqual(self._worse([_finding("x", *before)], [_finding("x", *after)]), "")
        self.assertEqual(self._worse([_finding("x", "a", classification="MANUAL")], [_finding("x", "a")]), "")

    def _scans(self, listed: list[str], added: str, classification: str = "REVIEW"):
        """A `_scan` that finds the packet's fault while it is in the settings, and `added` too once the agent wrote it."""
        def scan(working, *_args, **_kwargs):
            text = (Path(working) / SETTINGS).read_text(encoding="utf-8")
            broken = added in text
            return [*([_finding("json-empty-array-element", "line:2", file=SETTINGS)] if ",," in text else []),
                    _finding(REFERENCES, *listed, *([f"weapon:{added} (1 file(s))"] if broken else []), classification=classification if broken else "REVIEW")]
        return scan

    def test_an_agent_that_breaks_one_more_id_is_not_verified(self) -> None:
        breaks = AGENT_FIX.replace("'255,0')", "'255,0').replace('\"x\"', '\"newly_broken\"')")
        for body, outcome in ((breaks, "FAILED"), (AGENT_FIX, "VERIFIED")):
            with self.subTest(outcome), resolved_temp_dir() as root:
                workspace = _workspace(root)
                with mock.patch("bridgeforge.revive._scan", self._scans(["hull:gone (1 file(s))"], "newly_broken")):
                    revive_packet = {"id": AGENT_PACKET, "finding": "json-empty-array-element", "kind": "agent", "tier": "mechanical", "file": SETTINGS,
                                     "allowed_files": [SETTINGS], "workspace": str(workspace), "verify": "v", "excerpts": {}, "baseline_keys": [f"{REFERENCES}|"],
                                     "findings": [_finding("json-empty-array-element", "line:2", file=SETTINGS)]}
                    _write(workspace / "reports" / "escalations" / f"{AGENT_PACKET}.json", json.dumps(revive_packet))
                    result = run_packet(workspace, AGENT_PACKET, _agent(root, body), retries=0)
                    gate = evaluate_attempt(revive_packet, workspace, _attempt(workspace) / "working", [SETTINGS], [], {})
                self.assertEqual(result["outcome"], outcome, result["attempts"][-1]["reasons"])
                self.assertEqual("weapon:newly_broken" in " ".join(result["attempts"][-1]["reasons"]), outcome == "FAILED")
                checks = {c["check"]: c for c in gate["checks"]}
                self.assertEqual(checks["no-new-findings"]["status"], FAIL if outcome == "FAILED" else PASS, checks["no-new-findings"]["reason"])

    def test_verify_compares_with_what_the_packet_recorded(self) -> None:
        packet = {"finding": "json-empty-array-element", "file": SETTINGS, "baseline_keys": [f"{REFERENCES}|"],
                  "baseline_findings": [_finding(REFERENCES, "hull:gone (1 file(s))")]}
        worse = [_finding(REFERENCES, "hull:gone (1 file(s))", "weapon:newly_broken (1 file(s))", classification="MANUAL")]
        with resolved_temp_dir() as root:
            result = verify(packet, root / "working", scanned=worse)
            same = verify(packet, root / "working", scanned=packet["baseline_findings"])
            del packet["baseline_findings"]  # a packet from before 2026-12-28
            older = verify(packet, root / "working", scanned=worse)
        self.assertEqual((result["status"], result["new_findings"]), ("FAIL", []))
        self.assertIn("weapon:newly_broken", result["reasons"][0])
        self.assertIn("1 now MANUAL or UNKNOWN", result["reasons"][0])
        self.assertEqual((same["status"], same["notes"]), ("PASS", []))
        self.assertEqual(older["status"], "PASS")
        self.assertIn("does not say what each finding listed", older["notes"][0])

    def test_an_acceptance_does_not_cover_what_an_agent_adds(self) -> None:
        variant = "data/variants/l.variant"
        for recorded in (True, False):
            with self.subTest(recorded=recorded), resolved_temp_dir() as root:
                workspace, core = _workspace(root), _core(root)
                _write(workspace / "working" / variant, '{"variantId":"l", // the note\n"hullId":"lasher","hullMods":["a_missing"],'
                                                        '"weaponGroups":[{"weapons":{"WS1":"vbeam"}}]}')
                accepted = [f for f in _scan(workspace / "working", core) if f["id"] == REFERENCES]
                accept_findings(workspace / "working", [finding_dict_baseline_key(f) for f in accepted], "optional", accepted if recorded else None)
                revive(workspace, vanilla_core=core)
                packets = {p["finding"]: p for p in list_packets(workspace)}
                self.assertNotIn(REFERENCES, packets)  # nothing is asked about it
                packet = packets["json-slash-comment"]
                self.assertIn(REFERENCES, {f["id"] for f in packet["baseline_findings"]})
                edit = (f"p = Path({variant!r})\ntext = p.read_text(encoding='utf-8').replace('// the note', '')\n"
                        "p.write_text(BROKEN, encoding='utf-8')\nPath(os.environ['BF_NOTE']).write_text('why')\n")
                worse = run_packet(workspace, packet["id"], _agent(root, edit.replace("BROKEN", "text.replace('vbeam', 'flagship_gun')")),
                                   retries=0, apply=True)
                self.assertEqual(worse["outcome"], "FAILED")
                self.assertIn("weapon:flagship_gun", worse["attempts"][-1]["reasons"][0])
                gate = evaluate_attempt(packet, workspace, Path(worse["attempts"][-1]["attempt_dir"]) / "working", [variant], [], {})
                self.assertEqual({c["check"]: c["status"] for c in gate["checks"]}["no-new-findings"], FAIL)
                right = run_packet(workspace, packet["id"], _agent(root, edit.replace("BROKEN", "text")), retries=0, apply=True)
                self.assertEqual(right["outcome"], "APPLIED", right["attempts"][-1]["reasons"])
                self.assertEqual(verify(packet, workspace / "working")["status"], "PASS")

    def test_a_jar_class_an_accepted_source_covers_is_kept_as_accepted(self) -> None:
        source, twin, other = (Finding(finding, "c", "high", "REVIEW", "HIGH", "e", file) for finding, file in (
            ("hullmod-instance-state", "src/data/hullmods/A.java"), ("hullmod-instance-state", "jars/A.jar!data/hullmods/A.class"), ("x", "b.json")))
        with resolved_temp_dir() as root, mock.patch("bridgeforge.scan.scanner.scan_mod", return_value=mock.Mock(findings=[source, twin, other])):
            accept_findings(root, [finding_dict_baseline_key(asdict(source))], "optional", [asdict(source)])
            kept = _scan(root, None, keep_accepted=True)
            opened = _scan(root, None)
        self.assertEqual([bool(f.get("accepted")) for f in kept], [True, True, False])
        self.assertEqual([f["id"] for f in opened], ["x"])

    def test_an_accepted_finding_is_not_new_to_an_older_packet_nor_left_to_fix(self) -> None:
        accepted = {**_finding(REFERENCES, "hull:gone (1 file(s))"), "accepted": True}
        packet = {"finding": REFERENCES, "file": None, "baseline_keys": []}
        with resolved_temp_dir() as root:
            result = verify(packet, root / "working", scanned=[accepted])
        self.assertEqual((result["status"], result["remaining"]), ("PASS", 0))

    def test_the_folder_a_copy_lies_in_is_not_part_of_what_is_compared(self) -> None:
        with resolved_temp_dir() as root:
            spellings = [str(root), root.as_posix(), str(root).replace("\\", "\\\\"), *([str(root).upper()] if sys.platform == "win32" else [])]
            for spelling in spellings:
                found = attempt_state.without_root([_finding("x", f"{spelling}/data/A.java, Line 3: no lambda")], root)
                self.assertEqual(found[0]["evidence"], [f"{attempt_state.MOD_FOLDER}/data/A.java, Line 3: no lambda"], spelling)
            other = _finding("x", f"{root}2/data/A.java")
            self.assertEqual(attempt_state.without_root([other], root), [other])

    def test_a_second_attempt_is_not_blamed_for_the_path_of_its_copy(self) -> None:
        def scan(working, *_args, **_kwargs):
            text = (Path(working) / SETTINGS).read_text(encoding="utf-8")
            return [*([_finding("json-empty-array-element", "line:2", file=SETTINGS)] if ",," in text else []),
                    _finding("loose-script-janino-compile-error", f"{Path(working) / 'data' / 'A.java'}, Line 3: x", file="data/A.java", classification="MANUAL")]

        with resolved_temp_dir() as root:
            workspace = _revived(root)
            with mock.patch("bridgeforge.revive._scan", scan):
                result = run_packet(workspace, AGENT_PACKET, _agent(root, f"if 'attempt-1' in os.getcwd(): sys.exit(0)\n{AGENT_FIX}"))
        self.assertEqual([a["outcome"] for a in result["attempts"]], ["FAILED", "VERIFIED"], result["attempts"][-1]["reasons"])

    def test_revive_records_what_verify_needs(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            packet = load_packet(workspace, AGENT_PACKET)
            self.assertIn("json-empty-array-element", {f["id"] for f in packet["baseline_findings"]})
            self.assertEqual(verify(packet, workspace / "working")["worse_findings"], [])  # the untouched copy is no worse than itself

    def test_the_compile_gate_sees_every_error(self) -> None:
        error = _finding("loose-script-compile-error", "line 3: a", "line 9: b", file="data/A.java", classification="MANUAL")
        more = {**error, "evidence": ["line 4: a", "line 10: b", "line 12: c"]}
        moved = {**error, "evidence": ["line 4: a", "line 10: b"]}
        self.assertEqual(_compile_check(["data/A.java"], [error], [more], Path("core"), {})["status"], FAIL)
        self.assertNotEqual(_compile_check(["data/A.java"], [error], [moved], Path("core"), {})["status"], FAIL)
        jar = _compile_check(["source/A.java"], [], [], Path("core"), {}, {"source/A.java": ["m.jar"]})
        self.assertIn("jar source", jar["reason"])


class ConcurrentEditTests(unittest.TestCase):
    def test_an_edit_made_while_the_agent_worked_is_not_overwritten(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            real = workspace / "working" / SETTINGS
            owner = f"Path({str(real)!r}).write_text('owner edit', encoding='utf-8')\n"
            result = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX + owner), apply=True)
            self.assertEqual((result["outcome"], result["applied"]), ("VERIFIED", False))
            self.assertIn(SETTINGS, result["not_applied"])
            self.assertIn(SETTINGS, result["attempts"][-1]["reasons"][0])
            self.assertEqual(real.read_text(encoding="utf-8"), "owner edit")
            self.assertEqual(_ledger(workspace)[-1]["outcome"], "VERIFIED")
            self.assertTrue((_attempt(workspace) / "working" / SETTINGS).is_file())

    def test_the_command_says_so_and_exits_1(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            result = {"outcome": "VERIFIED", "packet": AGENT_PACKET, "not_applied": "NOT APPLIED: x", "attempts": [{"reasons": ["NOT APPLIED: x"]}]}
            out = io.StringIO()
            with mock.patch("bridgeforge.cmd_revive.run_packets", return_value=[result]), contextlib.redirect_stdout(out):
                code = main(["escalation", "run", str(workspace), AGENT_PACKET, "--apply", "--agent", "x"])
        self.assertEqual(code, 1)
        self.assertIn("NOT APPLIED", out.getvalue())

    def test_an_edit_to_another_file_is_not_the_agents(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            other = workspace / "working" / "data" / "notes.txt"
            result = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX + f"Path({str(other)!r}).write_text('mine', encoding='utf-8')\n"), apply=True)
            self.assertEqual(result["outcome"], "APPLIED", result["attempts"][-1]["reasons"])
            self.assertEqual(result["attempts"][-1]["changed"], [SETTINGS])
            self.assertEqual(other.read_text(encoding="utf-8"), "mine")


class SettingsBaselineTests(unittest.TestCase):
    OVERRIDES = AGENT_FIX.replace("'255,0')", "'255,0').replace('\"x\": 1', '\"x\": 1, \"y\": 99')")

    def _workspace(self, root: Path) -> Path:
        workspace = _workspace(root)
        _write(root / "starsector-core" / SETTINGS, '{"x": 5, "y": 6, "colors": [1, 2]}')
        revive(workspace, vanilla_core=root / "starsector-core")
        return workspace

    def test_an_added_override_is_judged_as_in_the_workspace(self) -> None:
        for recorded in (True, False):
            for body, outcome in ((self.OVERRIDES, "FAILED"), (AGENT_FIX, "VERIFIED")):
                with self.subTest(recorded=recorded, outcome=outcome), resolved_temp_dir() as root:
                    workspace = self._workspace(root)
                    baseline = workspace / "SETTINGS_BASELINE.json"
                    self.assertTrue(baseline.is_file())
                    if not recorded:
                        baseline.unlink()
                    result = run_packet(workspace, AGENT_PACKET, _agent(root, body), retries=0)
                    self.assertEqual(result["outcome"], outcome, result["attempts"][-1]["reasons"])
                    self.assertEqual("settings-json-override-breadth" in " ".join(result["attempts"][-1]["reasons"]), outcome == "FAILED")
                    self.assertEqual(baseline.is_file(), recorded)

    def test_an_attempt_records_no_baseline_of_what_its_agent_added(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _workspace(root)
            _write(root / "starsector-core" / SETTINGS, '{"y": 6}')  # the mod overrides nothing yet
            revive(workspace, vanilla_core=root / "starsector-core")
            run_packet(workspace, AGENT_PACKET, _agent(root, self.OVERRIDES), retries=0)
            self.assertFalse((_attempt(workspace) / "SETTINGS_BASELINE.json").exists())

    def test_a_baseline_an_old_attempts_scan_wrote_is_not_used(self) -> None:
        with resolved_temp_dir() as root:
            workspace = self._workspace(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, self.OVERRIDES), retries=0)
            attempt, packet = _attempt(workspace), load_packet(workspace, AGENT_PACKET)
            _write(attempt / "SETTINGS_BASELINE.json", '{"keys": ["x", "y"]}')
            found = {f["id"] for f in attempt_state.scan_packet_tree(packet, attempt / "working")}
            self.assertIn("settings-json-override-breadth", found)


class RunLockTests(unittest.TestCase):
    TAKE = ("import sys\nfrom pathlib import Path\nfrom bridgeforge.escalation import escalation\nhold = escalation.run_lock(Path(sys.argv[1]))\n"
            "print('ready', flush=True)\nsys.stdin.readline()\ntry:\n    with hold:\n        print('held', flush=True)\n        sys.stdin.readline()\n"
            "except escalation.EscalationError:\n    print('refused', flush=True)\n")

    def test_of_commands_started_together_one_holds_the_lock(self) -> None:
        with resolved_temp_dir() as root:
            for stale in (None, "999999999\n"):
                if stale:
                    _write(root / "scratch/escalations/RUN.lock", stale)
                started = [subprocess.Popen([sys.executable, "-c", self.TAKE, str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                           for _ in range(6)]
                try:
                    for process in started:
                        self.assertEqual(process.stdout.readline().strip(), "ready")
                    for process in started:
                        process.stdin.write("go\n")
                        process.stdin.flush()
                    said = sorted(process.stdout.readline().strip() for process in started)
                finally:
                    for process in started:
                        process.communicate("done\n", timeout=60)
                self.assertEqual(said, ["held"] + ["refused"] * 5)

    def test_a_lock_that_does_not_say_whose_it_is_is_not_free(self) -> None:
        for text in ("", "x"):  # as a command that is just writing it leaves it for a moment
            with self.subTest(text), resolved_temp_dir() as root, mock.patch("bridgeforge.escalation.escalation.LOCK_READ_PAUSE", 0.001):
                lock = root / "scratch/escalations/RUN.lock"
                _write(lock, text)
                with self.assertRaises(EscalationError) as refused, run_lock(root):
                    pass
                self.assertIn("delete it", str(refused.exception))
                self.assertEqual(lock.read_text(encoding="utf-8"), text)


class ReviewSheetTests(unittest.TestCase):
    def test_the_sheet_scans_for_the_packets_version(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            _forget_state(_attempt(workspace))  # so that working/ is what it is compared with
            targets = []
            with mock.patch("bridgeforge.revive._scan", side_effect=lambda _working, _core, target=None, **_kwargs: targets.append(target) or []):
                review_sheet(workspace)
            self.assertEqual(set(targets), {load_packet(workspace, AGENT_PACKET)["target"]})
            self.assertTrue(all(targets))


class PruneTests(unittest.TestCase):
    def _state(self, workspace: Path, **options) -> list[tuple[str, str]]:
        return [(row["state"], row.get("reason", "")) for row in prune_sandboxes(workspace, **options)["attempts"]]

    def test_a_verified_attempt_stays_until_it_is_applied(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))
            [(state, reason)] = self._state(workspace, apply=True)
            self.assertEqual(state, "KEPT")
            self.assertIn("escalation apply", reason)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["escalation", "prune", str(workspace), "--apply"]), 0)
            self.assertIn(f"{AGENT_PACKET} attempt 1", out.getvalue())
            apply_verified(workspace, AGENT_PACKET)
            self.assertEqual(self._state(workspace, apply=True), [("PRUNED", "")])
            self.assertFalse((_attempt(workspace) / "working").exists())

    def test_nothing_is_pruned_under_a_live_run(self) -> None:
        with resolved_temp_dir() as root, _other_process() as pid:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, NO_NOTE_FIX), retries=0)
            _hold_lock(workspace, pid)
            for apply in (False, True):
                [(state, reason)] = self._state(workspace, apply=apply)
                self.assertEqual(state, "KEPT")
                self.assertIn(str(pid), reason)
            self.assertTrue((_attempt(workspace) / "working").is_dir())

    def test_an_old_line_does_not_speak_for_an_unfinished_attempt(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            run_packet(workspace, AGENT_PACKET, _agent(root, NO_NOTE_FIX), retries=0)
            outcome = _attempt(workspace) / attempt_state.OUTCOME_FILE
            kept = outcome.read_bytes()
            outcome.unlink()
            self.assertEqual(self._state(workspace, apply=True)[0][0], "KEPT")
            outcome.write_bytes(kept)
            self.assertEqual(self._state(workspace, apply=True)[0][0], "PRUNED")


class JarSourceOutsideSrcTests(unittest.TestCase):
    def _attempt(self, root: Path, name: str, recorded: bool) -> Path:
        workspace = root / "In operation" / "M"
        _write(workspace / "working" / "mod_info.json", json.dumps({"id": "m", "name": "m", "version": "1", "gameVersion": "0.98a", "jars": ["m.jar"]}))
        _write(workspace / "working" / name, "package a;\npublic class C { }\n")
        with zipfile.ZipFile(workspace / "working" / "m.jar", "w") as jar:
            jar.writestr("a/C.class", b"\xca\xfe\xba\xbe")
        folder = workspace / "scratch" / "escalations" / "p" / "attempt-1"
        for source in ("mod_info.json", name):
            _write(folder / "working" / source, (workspace / "working" / source).read_text(encoding="utf-8"))
        (folder / "working" / "m.jar").write_bytes((workspace / "working" / "m.jar").read_bytes())
        _write(folder / attempt_state.START_TREE_FILE, json.dumps(attempt_state.tree(folder / "working")))
        _write(folder / "working" / name, "package a;\npublic class C { int fixed; }\n")
        packet = {"id": "p", "finding": "zzz", "tier": "code", "kind": "agent", "file": name, "allowed_files": [name], "baseline_keys": [], "baseline_findings": [],
                  "file_sha256": {name: hashlib.sha256((workspace / "working" / name).read_bytes()).hexdigest()}, **({"jar_sources": {name: ["m.jar"]}} if recorded else {})}
        _write(workspace / "reports" / "escalations" / "p.json", json.dumps(packet))
        _write(_ledger_path(workspace), json.dumps({"packet": "p", "attempt": 1, "outcome": "VERIFIED"}) + "\n")
        return workspace

    def test_a_source_the_jar_holds_is_not_applied_as_if_the_game_ran_it(self) -> None:
        for name, recorded, said in (("source/a/C.java", True, "--rebuild-jar"), ("source/a/C.java", False, "--rebuild-jar"), ("a/C.java", False, "--patch-class")):
            with self.subTest(name=name, recorded=recorded), resolved_temp_dir() as root, mock.patch("bridgeforge.revive._scan", return_value=[]):
                workspace = self._attempt(root, name, recorded)
                with self.assertRaises(EscalationError) as refused:
                    apply_verified(workspace, "p")
                self.assertIn(said, str(refused.exception))
                self.assertNotIn("fixed", (workspace / "working" / name).read_text(encoding="utf-8"))

    def test_with_rebuild_jar_its_own_folder_is_built(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.revive._scan", return_value=[]):
            workspace = self._attempt(root, "source/a/C.java", True)
            with mock.patch("bridgeforge.rebuild_jar.rebuild_jar", return_value={"status": "FAIL", "reason": "stop here"}) as rebuild, self.assertRaises(EscalationError):
                apply_verified(workspace, "p", rebuild_jar=True)
            self.assertEqual(rebuild.call_args.kwargs["sources"], "working/source")

    def test_a_source_no_jar_holds_is_applied(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.revive._scan", return_value=[]):
            workspace = self._attempt(root, "source/b/D.java", False)
            for tree in (workspace / "working", workspace / "scratch/escalations/p/attempt-1/working"):
                path = tree / "source/b/D.java"
                _write(path, path.read_text(encoding="utf-8").replace("package a", "package b").replace("class C", "class D"))
            folder = workspace / "scratch/escalations/p/attempt-1"
            start = attempt_state.tree(workspace / "working")
            _write(folder / attempt_state.START_TREE_FILE, json.dumps(start))
            packet = json.loads((workspace / "reports/escalations/p.json").read_text(encoding="utf-8"))
            _write(workspace / "reports/escalations/p.json", json.dumps({**packet, "file_sha256": {"source/b/D.java": start["source/b/D.java"]}}))
            self.assertEqual([w["path"] for w in apply_verified(workspace, "p")["written"]], ["source/b/D.java"])


if __name__ == "__main__":
    unittest.main()

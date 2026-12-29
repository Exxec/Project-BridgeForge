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
from pathlib import Path
from unittest import mock

from bridgeforge import cmd_revive
from bridgeforge.cli import main
from bridgeforge.escalation import attempt_state
from bridgeforge.escalation.escalation import EscalationError, UsageLimitReached, apply_verified, load_packet, run_packet, verify
from bridgeforge.escalation.escalation_policy import FAIL, PASS, _compile_check, evaluate_attempt
from bridgeforge.escalation.new_damage import added_damage
from bridgeforge.escalation.prune import prune_sandboxes
from bridgeforge.revive import revive
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_revive import AGENT_FIX, AGENT_PACKET, SETTINGS, _agent, _workspace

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
            for attempt in (None, 1):
                with self.subTest(attempt), self.assertRaises(EscalationError) as refused:
                    apply_verified(workspace, AGENT_PACKET, attempt=attempt)
                self.assertIn("newest ledger entry is FAILED", str(refused.exception))
            _forget_state(_attempt(workspace))  # and the ledger alone says so for an older attempt
            with self.assertRaises(EscalationError):
                apply_verified(workspace, AGENT_PACKET)
            self.assertIn("255,,0", (workspace / "working" / SETTINGS).read_text(encoding="utf-8"))

    def test_the_newest_run_decides_which_attempt_is_applied(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _revived(root)
            second = f"if 'attempt-1' in os.getcwd(): sys.exit(0)\n{AGENT_FIX}"
            self.assertEqual(len(run_packet(workspace, AGENT_PACKET, _agent(root, second))["attempts"]), 2)
            run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX))  # attempt 2 of the run before is gone, though its line says VERIFIED
            self.assertEqual(apply_verified(workspace, AGENT_PACKET)["attempt"], 1)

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
        calls = []

        def run(_workspace, name, _agent, **_kwargs):
            calls.append(name)
            if name == "p2":
                raise UsageLimitReached("limit")
            return {"packet": name, "outcome": "VERIFIED", "attempts": [{}]}

        with resolved_temp_dir() as root:
            args = argparse.Namespace(workspace=root, all=True, quiet=True, agent="x", apply=False, retries=1, timeout=1, auto_accept=False,
                                      reference_core=None, lib=[])
            with mock.patch("bridgeforge.escalation.escalation.run_packet", side_effect=run), self.assertRaises(UsageLimitReached):
                cmd_revive.run_packets(args, ["p1", "p2", "p3"])
            self.assertIn("p1", (root / "reports/escalations/run-all.partial.jsonl").read_text(encoding="utf-8").split("\n")[1])
        self.assertEqual(calls, ["p1", "p2"])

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
            ("the same id in another file too", [one], [_finding(REFERENCES, "weapon:gun (2 file(s))", "hull:old (2 file(s))")], "weapon:gun (<n> file(s)): 2, 1 before"),
            ("a higher classification", [one], [{**one, "classification": "MANUAL"}], "1 now MANUAL or UNKNOWN, 0 before"),
            ("a note that became work", [{**line, "classification": "SAFE"}], [line], "1 now REVIEW or higher"),
            ("the same call on one more line", [line], [line, {**line, "evidence": ["line:9", "call:get(a)"]}], "2 of them, 1 before"),
            ("one more line in one finding", [_finding("y", "line:5")], [_finding("y", "line:5", "line:9")], "listed 2 times, 1 before"),
            ("another value", [_finding("z", "fighter-bays:2")], [_finding("z", "fighter-bays:0")], "fighter-bays:0"),
            ("more hidden behind a cut list", [_finding("c", "a", "... 3 more")], [_finding("c", "a", "... 4 more")], "4, 3 before"),
            ("an item a cut list may have hidden", [_finding("c", "a", "... 3 more")], [_finding("c", "b", "... 2 more")], "b (that list was cut short"),
            ("a file more in a list of files", [_finding("l", "Old: New (2 file(s): A.java, B.java)")], [_finding("l", "Old: New (2 file(s): A.java, C.java)")], "in C.java"),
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

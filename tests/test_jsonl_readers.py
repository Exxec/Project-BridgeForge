"""Every record file is read and added to through one module (ROADMAP-3 106.3 C5).

`str.splitlines()` also splits at U+0085, U+2028 and U+2029, so a ruling or ledger line holding one was lost; a line added after a
cut-off one was lost with it. `jsonl_log` (and `progress.Checkpoint`, for checkpoints) handle both.
"""
from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

from tests.support import resolved_temp_dir
from tests.support import write_text as _write

PACKAGE = Path(__file__).resolve().parents[1] / "bridgeforge"
OWNERS = {"jsonl_log.py", "progress.py"}
# Not record files: a CSV or text file is added to, and `json.dumps` in the same function is for something else.
OTHER_APPENDS = {("genome/proof.py", "build_carrier")}
CUT = '{"cut": "of'
ODD = "a\u0085b\u2028c\u2029d"


def _reads_lines_as_json(tree: ast.AST) -> bool:
    """A loop or comprehension that hands its own variable to `json.loads`: a line-by-line reader."""
    for node in ast.walk(tree):
        targets = [node.target] if isinstance(node, ast.For) else [g.target for g in getattr(node, "generators", [])]
        names = {n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)}
        for call in ast.walk(node) if names else ():
            if isinstance(call, ast.Call) and ast.unparse(call.func) == "json.loads" and call.args \
                    and _root_name(call.args[0]) in names:
                return True
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "map" and node.args and ast.unparse(node.args[0]) == "json.loads":
            return True
    return False


def _root_name(argument: ast.AST) -> str | None:
    """`line` for `line`, `line.strip()` and `line[3:]`; None for `path.read_text()`, one whole document per file, and for
    `row["mods"]`, a named column of a database row."""
    while not isinstance(argument, ast.Name):
        if isinstance(argument, ast.Subscript) and isinstance(argument.slice, ast.Constant) and isinstance(argument.slice.value, str):
            return None
        if isinstance(argument, ast.Attribute) and argument.attr.startswith("read"):
            return None
        argument = getattr(argument, "func", None) or getattr(argument, "value", None)
        if argument is None:
            return None
    return argument.id


def _appending_functions(tree: ast.AST) -> set[str]:
    """Functions that open a file to add to it and write JSON."""
    found = set()
    for function in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        calls = [n for n in ast.walk(function) if isinstance(n, ast.Call)]
        modes = [value.value for call in calls if ast.unparse(call.func).rpartition(".")[2] == "open"
                 for value in [*call.args, *(k.value for k in call.keywords)] if isinstance(value, ast.Constant) and isinstance(value.value, str)]
        if any(mode[:1] == "a" and set(mode) <= set("abt+") for mode in modes) and any(ast.unparse(c.func) == "json.dumps" for c in calls):
            found.add(function.name)
    return found


class RatchetTests(unittest.TestCase):
    def test_no_module_reads_or_adds_to_a_record_file_by_itself(self) -> None:
        reads, adds = set(), set()
        for path in sorted(PACKAGE.rglob("*.py")):
            name = path.relative_to(PACKAGE).as_posix()
            if name in OWNERS:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if _reads_lines_as_json(tree):
                reads.add(name)
            adds |= {(name, function) for function in _appending_functions(tree)}
        self.assertEqual(set(), reads, "read it with jsonl_log.read_records")
        self.assertEqual(set(), adds - OTHER_APPENDS, "add to it with jsonl_log.append_record")

    def test_the_patterns_are_recognised(self) -> None:
        for source in ("for line in t.splitlines():\n    json.loads(line)", "[json.loads(x) for x in t.split('\\n') if x]",
                       "for line in f:\n    json.loads(line.strip())", "list(map(json.loads, f))"):
            self.assertTrue(_reads_lines_as_json(ast.parse(source)), source)
        self.assertFalse(_reads_lines_as_json(ast.parse("for p in d.glob('*.json'):\n    json.loads(p.read_text())")))
        self.assertFalse(_reads_lines_as_json(ast.parse("for row in rows:\n    json.loads(row['mods'])")))
        self.assertTrue(_reads_lines_as_json(ast.parse("for line in f:\n    json.loads(line[3:])")))
        self.assertEqual({"f"}, _appending_functions(ast.parse("def f(p):\n    with p.open('a') as h:\n        h.write(json.dumps(1))")))


class ReaderTests(unittest.TestCase):
    """Each reader finds the record with the odd line ends, and the one added after a cut-off line."""

    def _log(self, path: Path, *rows: dict) -> None:
        _write(path, "\n".join([CUT, *(json.dumps(row, ensure_ascii=False) for row in rows)]) + "\n")

    def test_the_ledger_readers(self) -> None:
        from bridgeforge.carry_records import _history_entries
        from bridgeforge.escalation.escalation_review import _auto_accepted, _outcomes
        from bridgeforge.finding_stats import read_ledger
        from bridgeforge.live.live_trust import _recorded_changes
        from bridgeforge.workspace_tools import _auto_accepted_since

        row = {"packet": "p1", "finding": ODD, "file": "data/x.csv", "outcome": "APPLIED", "runner": "agent", "auto_accepted": True, "at": "2026-12-01"}
        with resolved_temp_dir() as root:
            workspace = root / "A"
            (workspace / "working").mkdir(parents=True)
            self._log(workspace / "reports" / "escalations" / "ledger.jsonl", row)
            self.assertEqual([row], read_ledger(workspace))
            self.assertEqual([("ledger_applied", row)], _history_entries(workspace))
            self.assertEqual(({"p1": "APPLIED"}, {"p1"}), (_outcomes(workspace), _auto_accepted(workspace)))
            self.assertEqual({"data/x.csv": "escalation p1"}, _recorded_changes(workspace))
            self.assertEqual(["p1"], [entry["packet"] for entry in _auto_accepted_since(root, "2026-01-01")])

    def test_the_live_run_readers(self) -> None:
        from bridgeforge.live.live_trust import live_status
        from bridgeforge.master_log import _live_record
        from bridgeforge.previous_build import last_validation
        from bridgeforge.regress_changed import last_recorded_verdict

        row = {"test_id": "T1", "date": "2026-12-01", "verdict": "PASS", "shipped_sha256": "0" * 64, "version": ODD}
        with resolved_temp_dir() as root:
            _write(root / "A" / "working" / "mod_info.json", '{"id": "a", "version": "1"}')
            self._log(root / "A" / "reports" / "live_runs.jsonl", row)
            self.assertEqual(("2026-12-01", "T1"), _live_record(root, "A"))
            self.assertEqual("T1", last_validation(root / "A")["test_id"])
            self.assertEqual("PASS", last_recorded_verdict(root / "A"))
            self.assertEqual("STALE", live_status(root / "A")["status"])

    def test_the_ruling_readers(self) -> None:
        from bridgeforge.escalation.escalation_precedent import load_log
        from bridgeforge.shadow_triage import read_rulings

        row = {"finding": "x", "ruling": "accept", "reason": ODD}
        with resolved_temp_dir() as root:
            self._log(root / "ESCALATION_RULINGS.jsonl", row)
            self.assertEqual(([row], [row]), (load_log(root), read_rulings(root / "ESCALATION_RULINGS.jsonl")))

    def test_a_ledger_entry_after_a_cut_off_line_is_kept(self) -> None:
        from bridgeforge.finding_stats import read_ledger
        from bridgeforge.revive import append_ledger

        with resolved_temp_dir() as root:
            _write(root / "reports" / "escalations" / "ledger.jsonl", CUT)
            append_ledger(root, {"packet": "p1", "reason": ODD})
            self.assertEqual(["p1"], [entry["packet"] for entry in read_ledger(root)])


if __name__ == "__main__":
    unittest.main()

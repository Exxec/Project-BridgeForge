"""Played balance battles become a rated record (ROADMAP-3 110.9 a)."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from bridgeforge import balance_record as br
from bridgeforge.cli import main
from tests.support import resolved_temp_dir, write_text as _write

BELOW_30 = {"weak": 0.15, "balanced": 0.45, "strong": 0.7, "overtuned": 0.9}
BELOW_100 = {"weak": 0.05, "balanced": 0.15, "strong": 0.25, "overtuned": 0.4}
TARGETS = {"schema_version": 1, "subject": "Test system", "mod": "invented", "measured": "turned", "out_of": "salvo", "also_measured": ["left"],
           "targets": [{"when": {"salvo": 30}, "below": BELOW_30}, {"when": {"salvo": 100}, "below": BELOW_100}]}
HEAD = "0 [main] INFO - Starting Starsector 0.98.5a-RC10 launcher\n"


def line(kind: str, salvo: int, turned: int) -> str:
    return f"9 [Thread-3] INFO exotest - EXOTEST|INFO|BALANCE|type={kind} salvo={salvo} turned={turned} left={salvo - turned}\r\n"


class BalanceRecordTests(unittest.TestCase):
    def run_folder(self, root, run_id: str, body: str, sha: str = "aa", finished: bool = True):
        log = root / f"{run_id}.stdout.log"
        _write(log, HEAD + body)
        _write(root / f"{run_id}.manifest.json", json.dumps({"manifest_id": "m", "enabled": [{"id": "invented", "staged_sha256": sha}]}))
        if finished:
            _write(root / f"{run_id}.completed.json", "{}")
        return log

    def test_the_strongest_battle_decides_and_beyond_overtuned_is_said(self):
        with resolved_temp_dir() as root:
            body = "".join(line(k, s, t) for k, s, t in (("NORMAL", 30, 10), ("NORMAL", 100, 10), ("MIXED", 30, 10), ("MIXED", 100, 20), ("CHEAT", 30, 20), ("CHEAT", 100, 40)))
            record = br.build_record([self.run_folder(root, "R1", body)], TARGETS)
            self.assertEqual({"NORMAL": "balanced", "MIXED": "strong", "CHEAT": "beyond overtuned"}, {r["settings"]["type"]: r["rating"] for r in record["ratings"]})
            self.assertEqual("0.98.5a-RC10", record["game"])
            self.assertEqual({"left": 20, "turned": 10}, record["battles"][0]["measured"])

    def test_a_rating_ends_below_its_number(self):
        self.assertEqual(["weak", "balanced", "overtuned", "beyond overtuned"], [br.rate(share, BELOW_100) for share in (0.049, 0.05, 0.25, 0.4)])

    def test_a_target_nobody_played_gives_no_rating(self):
        with resolved_temp_dir() as root:
            record = br.build_record([self.run_folder(root, "R1", line("NORMAL", 30, 10))], TARGETS)
            self.assertEqual("not enough battles", record["ratings"][0]["rating"])
            self.assertIn("salvo 100: not played", br.render_text(record))

    def test_runs_of_one_build_are_combined_with_their_spread(self):
        with resolved_temp_dir() as root:
            logs = [self.run_folder(root, f"R{n}", line("NORMAL", 30, t) + line("NORMAL", 100, 10), finished=n != 3) for n, t in ((1, 9), (2, 12), (3, 15))]
            record = br.build_record(logs, TARGETS)
            self.assertEqual((3, 0.4, 0.3, 0.5), tuple(record["ratings"][0]["targets"][0][k] for k in ("battles", "share", "lowest", "highest")))
            self.assertFalse(record["ratings"][0]["few_battles"])
            self.assertIn("R3 did not finish", br.render_text(record))
            self.assertTrue(br.build_record(logs[:2], TARGETS)["ratings"][0]["few_battles"])

    def test_what_cannot_be_compared_is_refused(self):
        with resolved_temp_dir() as root:
            one = self.run_folder(root, "R1", line("NORMAL", 30, 9))
            other = self.run_folder(root, "R2", line("NORMAL", 30, 9), sha="bb")
            empty = self.run_folder(root, "R3", "")
            broken = self.run_folder(root, "R4", "x|BALANCE|type=NORMAL salvo=30\n")
            for logs, why in (([one, other], "different builds"), ([one, one], "given twice"), ([empty], "no BALANCE line"), ([broken], "lacks a number"), ([root / "R9.stdout.log"], "cannot read"), ([root / "x.txt"], "expected a rig log")):
                with self.subTest(why=why), self.assertRaisesRegex(br.BalanceError, why):
                    br.build_record(logs, TARGETS)
            with self.assertRaisesRegex(br.BalanceError, "not enabled"):
                br.build_record([one], {**TARGETS, "mod": "another"})

    def test_a_half_written_target_file_is_refused(self):
        row = TARGETS["targets"][0]
        bad = ([], {**TARGETS, "schema_version": 2}, {**TARGETS, "targets": []}, {k: v for k, v in TARGETS.items() if k != "mod"},
               {**TARGETS, "targets": [{**row, "below": {**BELOW_30, "strong": 0.1}}]}, {**TARGETS, "targets": [{"below": BELOW_30}]},
               {**TARGETS, "targets": [row, {"when": {"ships": 2}, "below": BELOW_30}]})
        with resolved_temp_dir() as root:
            for number, data in enumerate(bad):
                _write(root / "t.json", json.dumps(data))
                with self.subTest(number), self.assertRaises(br.BalanceError):
                    br.read_targets(root / "t.json")

    def test_the_command_writes_the_record_and_reports_a_refusal(self):
        with resolved_temp_dir() as root:
            log = self.run_folder(root, "R1", line("NORMAL", 30, 10) + line("NORMAL", 100, 10))
            _write(root / "t.json", json.dumps(TARGETS))
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(0, main(["balance-record", str(log), "--targets", str(root / "t.json"), "--to", str(root / "out")]))
            self.assertIn("BALANCED", out.getvalue())
            self.assertEqual("balance-record", json.loads(next((root / "out").glob("R1.*.json")).read_text(encoding="utf-8"))["kind"])
            with redirect_stderr(StringIO()) as err:
                self.assertEqual(2, main(["balance-record", str(root / "R9.stdout.log"), "--targets", str(root / "t.json"), "--to", str(root / "out")]))
            self.assertIn("cannot read the log", err.getvalue())


if __name__ == "__main__":
    unittest.main()

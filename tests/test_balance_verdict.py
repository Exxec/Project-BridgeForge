"""A person's verdict beside the measured rating (ROADMAP-3 110.9 b)."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from bridgeforge import balance_verdict as bv
from bridgeforge.balance_record import BalanceError
from bridgeforge.cli import main
from tests.support import resolved_temp_dir, write_text as _write


def _row(limit: int, kind: str, rating: str, share: float | None = 0.8, battles: int = 4) -> dict:
    return {"settings": {"limit": limit, "type": kind}, "rating": rating, "few_battles": False,
            "targets": [{"when": {"salvo": 30}, "battles": battles, "share": share, "rating": rating}, {"when": {"salvo": 100}, "battles": 4, "share": 0.2, "rating": "strong"}]}


RECORD = {"schema_version": 1, "kind": "balance-record", "subject": "Test system", "mod": "invented", "mod_sha256": "aa", "game": "0.98.5a-RC10", "runs": [{"run_id": "R1"}],
          "ratings": [_row(10, "PURE", "overtuned"), _row(50, "PURE", "beyond overtuned"), _row(10, "NORMAL", "balanced"), _row(5, "NORMAL", "not enough battles", None, 0)]}


def verdict(setting, said, when=(), by="owner", words="felt that way"):
    return bv.make_verdict(RECORD, list(setting), list(when), said, by, words, today="2026-12-28")


class BalanceVerdictTests(unittest.TestCase):
    def test_verdict_and_rating_are_compared_by_the_owners_scale(self):
        for setting, said, agrees in ((("limit=10", "type=pure"), "too-strong", True), (("limit=50",), "too-strong", True), (("limit=10", "type=PURE"), "right", False),
                                      (("limit=10", "type=NORMAL"), "right", True), (("limit=10", "type=NORMAL"), "too-weak", False), (("limit=5",), "right", None)):
            with self.subTest(setting=setting, said=said):
                self.assertIs(agrees, verdict(setting, said)["agrees"])

    def test_one_battle_is_judged_by_its_own_rating(self):
        found = verdict(("limit=10", "type=PURE"), "right", when=("salvo=100",))
        self.assertEqual(("strong", True, {"salvo": 100}, 1), (found["rating"], found["agrees"], found["when"], len(found["shares"])))

    def test_an_unclear_or_unplayed_setting_is_refused(self):
        for call, why in ((lambda: verdict(("limit=10",), "right"), "fits 2 played settings.*limit 50"), (lambda: verdict(("limit=11",), "right"), "fits 0"), (lambda: verdict(("limit",), "right"), "name=value"),
                          (lambda: verdict(("speed=10",), "right"), "fits 0"), (lambda: verdict(("limit=50",), "right", when=("salvo=7",)), "fits 0 of the record's battles"),
                          (lambda: verdict(("limit=5",), "right", when=("salvo=30",)), "not played"), (lambda: verdict(("limit=50",), "right", words=" "), "what they said"), (lambda: verdict(("limit=50",), "right", by=""), "who gave it")):
            with self.subTest(why=why), self.assertRaisesRegex(BalanceError, why):
                call()

    def test_the_newest_verdict_of_a_person_counts(self):
        first, second = verdict(("limit=50",), "right"), verdict(("limit=50",), "too-strong")
        other = verdict(("limit=50",), "right", by="Shark")
        self.assertEqual([second, other], bv.newest([first, other, second]))

    def run_cli(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["balance-verdict", *map(str, args)])
        return code, out.getvalue(), err.getvalue()

    def test_the_command_appends_and_lists(self):
        with resolved_temp_dir() as root:
            _write(root / "R1.json", json.dumps(RECORD))
            code, out, _ = self.run_cli(root / "R1.json", "--setting", "limit=10", "type=NORMAL", "--verdict", "too-weak", "--by", "owner", "--words", "hardly noticed it", "--to", root)
            self.assertEqual(0, code)
            self.assertIn("THEY DISAGREE", out)
            code, listed, _ = self.run_cli("--to", root)
            self.assertEqual((0, out), (code, listed))
            self.assertIn("hardly noticed it", listed)
            for args, why in (((root / "R1.json", "--setting", "limit=50"), "--verdict is missing"), (("--verdict", "right"), "name the balance record"), ((root / "none.json", "--verdict", "right"), "cannot read")):
                with self.subTest(why=why):
                    code, _, err = self.run_cli(*args, "--to", root)
                    self.assertEqual(2, code)
                    self.assertIn(why, err)
            self.assertEqual(1, len((root / bv.VERDICTS_FILE).read_text(encoding="utf-8").splitlines()))
            _write(root / "old.json", json.dumps({**RECORD, "schema_version": 9}))
            self.assertIn("not a balance record", self.run_cli(root / "old.json", "--verdict", "right", "--to", root)[2])

    def test_no_verdict_yet(self):
        with resolved_temp_dir() as root:
            self.assertEqual((0, "No verdict yet.\n", ""), self.run_cli("--to", root))


if __name__ == "__main__":
    unittest.main()

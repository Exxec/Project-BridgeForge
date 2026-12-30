"""`suite-review`: a file counts as reviewed only while it is the file somebody read (ROADMAP-3 122.2)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge import suite_review as sr
from bridgeforge.cli import main
from bridgeforge.paths import checkout_root
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write

git = made_there.git
FILES = {"bridgeforge/a.py": "one\n", "bridgeforge/b.py": "one\ntwo\n", "bridgeforge/scan/c.py": "one\n", "tests/test_a.py": "t\n" * 50,
         "bridgeforge/data.json": "{}", "tests/fixtures/x.py": "x\n"}


class SuiteReviewTests(unittest.TestCase):
    def repository(self, root: Path) -> Path:
        git(root, "init", "-q", "-b", "main", str(root / "repo"))
        self.commit(root / "repo", FILES)
        return root / "repo"

    def commit(self, repo: Path, files: dict[str, str]) -> str:
        for name, text in files.items():
            _write(repo / name, text)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "change")
        return git(repo, "rev-parse", "HEAD").strip()

    def answer(self, repo: Path, **changed: object) -> dict:
        finding = {"id": "1", "file": "bridgeforge/a.py", "line": 1, "kind": "K1", "fault": "says yes", "case": "no file", "fix": "look"}
        return {"schema_version": 1, "kind": sr.KIND, "commit": git(repo, "rev-parse", "HEAD").strip(), "date": "2026-12-29", "by": "Reader One",
                "scope": ["bridgeforge/*.py", "bridgeforge/scan/"], "not_looked_at": ["bridgeforge/b.py"], "limits": ["no game was run"], "findings": [finding], **changed}

    def keep(self, repo: Path, **changed: object) -> Path:
        path = repo.parent / "answer.json"
        _write(path, json.dumps(self.answer(repo, **changed)))
        return sr.record(repo, path)

    def states(self, repo: Path, at: str = "HEAD") -> dict[str, tuple[str, int]]:
        return {row["path"]: (row["state"], row["lines"]) for row in sr.judge(repo, at)["files"]}

    def test_a_change_takes_the_review_of_that_file_away_and_no_other(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            kept = self.keep(repo)
            read = git(repo, "rev-parse", "HEAD").strip()
            self.assertEqual(kept.name, f"2026-12-29-{read[:8]}-reader-one.json")
            self.assertEqual(self.states(repo), {"bridgeforge/a.py": (sr.SAME, 0), "bridgeforge/b.py": (sr.NEVER, 2), "bridgeforge/scan/c.py": (sr.SAME, 0), "tests/test_a.py": (sr.NEVER, 50)})
            self.commit(repo, {"bridgeforge/a.py": "one\nmore\n", "bridgeforge/new.py": "n\n"})
            now = self.states(repo)
            self.assertEqual((now["bridgeforge/a.py"], now["bridgeforge/scan/c.py"], now["bridgeforge/new.py"]), ((sr.CHANGED, 1), (sr.SAME, 0), (sr.NEVER, 1)))
            self.assertEqual(self.states(repo, read)["bridgeforge/a.py"], (sr.SAME, 0))
            self.keep(repo, by="Reader Two", scope=["bridgeforge/a.py"], not_looked_at=[], findings=[])
            self.assertEqual(self.states(repo)["bridgeforge/a.py"], (sr.SAME, 0))
            self.commit(repo, {"bridgeforge/a.py": "one\n"})  # as Reader One read it
            self.assertEqual(self.states(repo)["bridgeforge/a.py"], (sr.SAME, 0))

    def test_an_answer_that_does_not_say_enough_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            good = self.answer(repo)["findings"][0]
            for change, why in (({"by": " "}, "who reviewed"), ({"commit": "0" * 40}, "cannot be used"), ({"commit": None}, "full 40 digits"), ({"commit": "HEAD"}, "full 40 digits"), ({"date": "today"}, "cannot be used"), ({"scope": []}, "empty scope"),
                                ({"scope": ["bridgeforge/gone.py"]}, "gone.py"), ({"scope": "bridgeforge/"}, "list of texts"), ({"findings": None}, "must be a list"), ({"schema_version": 2}, "schema"),
                                ({"findings": [good, good]}, "same id"), ({"findings": [{**good, "file": "bridgeforge/data.json"}]}, "no code"), ({"findings": [{**good, "case": ""}]}, "the case"),
                                ({"findings": [{**good, "status": "FIXED"}]}, "needs its evidence"), ({"findings": [{**good, "status": "REFUTED", "evidence": "fine"}]}, "starts UNVERIFIED"),
                                ({"findings": [{**good, "id": 1}]}, "needs an id"), ({"findings": [{**good, "file": ["bridgeforge/a.py"]}]}, "no code"), ({"findings": [{**good, "status": "fine"}]}, "the status is one of"), ({"findings": [{**good, "id": "a b"}]}, "needs an id")):
                with self.subTest(change), self.assertRaisesRegex(sr.ReviewError, why):
                    self.keep(repo, **change)
            self.assertFalse((repo / sr.FOLDER).exists())
            self.keep(repo)
            with self.assertRaisesRegex(sr.ReviewError, "there already"):
                self.keep(repo)

    def test_a_finding_stays_open_until_somebody_says_what_checking_it_showed(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            name = self.keep(repo).stem
            self.assertIn("Not verified yet: 1", "\n".join(sr.gap_lines(sr.judge(repo))))
            sr.settle(repo, name, "1", sr.OPEN, "reproduced")
            made = sr.settle(repo, name, "1", sr.FIXED, "test_x in abc")
            self.assertEqual([entry["evidence"] for entry in made["earlier"]], ["reproduced"])
            text = "\n".join(sr.gap_lines(sr.judge(repo)))
            self.assertNotIn("says yes", text)
            self.assertIn(f"{name}: bridgeforge/b.py", text)
            self.assertIn(f"{name}: no game was run", text)
            for wrong in (("other", "1"), (name, "9"), ("../../x", "1")):
                with self.assertRaises(sr.ReviewError):
                    sr.settle(repo, *wrong, sr.FIXED, "e")

    def test_the_next_brief_names_what_to_read_and_what_is_known(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            self.keep(repo)
            self.commit(repo, {"bridgeforge/a.py": "one\n" * 9})
            chosen = sr.choose(sr.judge(repo))
            self.assertEqual([row["path"] for row in chosen], ["bridgeforge/a.py", "bridgeforge/b.py"])  # not the tests, although they are longer
            self.assertEqual([row["path"] for row in sr.choose(sr.judge(repo), budget=1)], ["bridgeforge/a.py"])
            answer, out = root / "next.json", io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                codes = [main(["suite-review", *words, "--repo", str(repo)]) for words in (("next", "--write", str(answer)), ("next", "--write", str(answer)), ("next", "--area", "nowhere"), ("next", "--area", "scan"), ("record", str(answer)))]
            self.assertEqual(codes, [0, 2, 2, 0, 2], out.getvalue())  # the last: nobody has filled in who reviewed it
            self.assertRegex(out.getvalue(), r"a\.py: `git diff \w{12} \w{12} -- bridgeforge/a\.py` \(8 lines\)")
            self.assertIn("b.py: never reviewed, read it whole (2 lines)", out.getvalue())
            self.assertIn("says yes (UNVERIFIED)", out.getvalue())
            self.assertIn("Every file is as it was", out.getvalue())
            filled = {**json.loads(answer.read_text(encoding="utf-8")), "by": "Reader Two"}
            _write(answer, json.dumps(filled))
            sr.record(repo, answer)
            self.assertEqual(sr.choose(sr.judge(repo))[0]["path"], "tests/test_a.py")

    def test_a_review_that_cannot_be_read_covers_nothing_and_is_named(self) -> None:
        with resolved_temp_dir() as root:
            repo = self.repository(root)
            _write(self.keep(repo), "{")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["suite-review", "status", "--repo", str(repo)]), 2)
            self.assertIn("could not be used: 2026-12-29-", out.getvalue())
            self.assertEqual(self.states(repo)["bridgeforge/a.py"][0], sr.NEVER)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(main(["suite-review", "next", "--repo", str(repo)]), 2)
            self.assertIn("so what it read is called never reviewed: 2026-12-29-", out.getvalue())


class KeptReviewsTests(unittest.TestCase):
    def test_the_kept_reviews_have_the_form(self) -> None:
        # Their commits are not asked for: CI checks out one commit only.
        paths = sorted((checkout_root() / sr.FOLDER).glob("*.json"))
        self.assertGreater(len(paths), 10)
        for path in paths:
            with self.subTest(path.name):
                review = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual((review["schema_version"], review["kind"], len(review["commit"])), (1, sr.KIND, 40))
                self.assertTrue(path.name.startswith(f"{review['date']}-{review['commit'][:8]}-"))
                self.assertTrue(review["scope"] and review["by"])
                self.assertTrue(all(finding.get("evidence") for finding in review["findings"] if finding["status"] != sr.UNVERIFIED))


if __name__ == "__main__":
    unittest.main()

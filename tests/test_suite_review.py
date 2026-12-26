import tempfile
import unittest
from pathlib import Path

from tools.suite_review import assign, check
from tools.suite_session import git


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        git(self.root, "init", "-qb", "main")
        self.file = self.root / "probe.py"
        self.file.write_text("first\nsecond\n")
        git(self.root, "add", "probe.py")
        self.commit()
        self.inventory = {"area": "pilot", "author": "dev",
                          "sites": [{"path": "probe.py", "line": 1, "kind": "K1"},
                                    {"path": "probe.py", "line": 2, "kind": "K2"}]}
        self.assignment = assign(self.root, self.inventory, "reviewer")
        self.sound = {"verdict": "sound", "evidence": "guard verified"}

    def commit(self):
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qam", "test")

    def status(self, *results):
        return check(self.root, self.inventory, self.assignment, list(results))

    def test_partial_review_and_stale_source(self):
        self.assertEqual(self.status(self.sound, None)["gaps"], [2])
        self.assertTrue(self.status(self.sound, self.sound)["clear"])
        self.file.write_text("other\nsecond\n")
        self.assertTrue(self.status(self.sound, self.sound)["stale"])
        self.commit()
        self.assertFalse(self.status(self.sound, self.sound)["clear"])

    def test_findings_stay_visible(self):
        issue = {"verdict": "fault", "evidence": "test_case fails"}
        initial = self.status(issue, self.sound)
        self.assertEqual(initial["unconfirmed"], [1])
        self.assertFalse(initial["clear"])
        self.assertEqual(initial["gaps"], [])
        issue["verification"] = "reproduced by test_case"
        result = self.status(issue, self.sound)
        self.assertEqual(result["faults"], [1])
        self.assertFalse(result["clear"])

    def test_independence_and_scope(self):
        with self.assertRaises(ValueError):
            assign(self.root, self.inventory, " DEV ")
        self.inventory["sites"].pop()
        with self.assertRaises(ValueError):
            self.status(self.sound)
        for path in ("../probe.py", "/probe.py", ".git/config", "missing"):
            self.inventory["sites"][0]["path"] = path
            with self.assertRaises(ValueError):
                assign(self.root, self.inventory, "reviewer")

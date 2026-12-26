import tempfile
import unittest
from pathlib import Path

from tools.suite_session import git

from tools.roadmap_executor import execute, plan, rules, schedule


class PlanTests(unittest.TestCase):
    def test_reserve_against_reviewed_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "checkout"
            root.mkdir()
            git(root, "init", "-qb", "main")
            (root / "ROADMAP-3.md").write_text(
                "**106. Review**\n- 106.1 **Inventory.** Count all cases.\n  Status: OPEN\n"
                "- 106.2 **Pilot.** Inspect a sample.\n  Status: OPEN\n")
            git(root, "add", "ROADMAP-3.md")
            git(root, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "base")
            result = plan(2, root=root)
            self.assertIn("106.1", result["selected"])
            self.assertIn("106.2", result["blocked"]["106.3"])
            self.assertIn("owner", result["blocked"]["106.3"])
            self.assertIn("Count all cases", result["selected"]["106.1"]["acceptance"])
            head = git(root, "rev-parse", "HEAD")
            with self.assertRaises(ValueError):
                execute(root, 1, False, "106.1", "one", "stale")
            execute(root, 1, False, "106.1", "one", head)
            self.assertIn("106.1", execute(root, 1, False)["reserved"])
            with self.assertRaises(ValueError):
                execute(root, 2, False, "106.1", "two", head)

    def test_conflicts_budget_and_existing_reservations(self):
        graph = {"1.1": ([], ["Tools"]), "1.2": ([], ["tools/file.py"]), "1.3": ([], ["tests"])}
        states = dict.fromkeys(graph, "OPEN")
        chosen, blocked = schedule(graph, states, 1, set())
        self.assertEqual(chosen, ["1.1"])
        self.assertIn("edit conflict with 1.1", blocked["1.2"])
        self.assertIn("budget", blocked["1.3"])
        chosen, blocked = schedule(graph, states, 2, {"1.1"})
        self.assertEqual(chosen, ["1.3"])
        self.assertIn("reserved", blocked["1.1"])

    def test_not_open_unknown_or_unapproved_never_selected(self):
        graph = {"106.3": ([], ["a"]), "2.1": (["2.2"], ["b"]), "2.2": ([], ["c"])}
        states = {"106.3": "OPEN", "2.1": "OPEN", "2.2": "NEEDS-OWNER"}
        self.assertEqual(schedule(graph, states, 3, set())[0], [])
        self.assertEqual(schedule(graph, states, 3, set(), pilot_approved=True)[0], ["106.3"])
        self.assertEqual(schedule(graph, states, 3, {"99.9"})[0], [])

    def test_no_dependency_cycles(self):
        from graphlib import TopologicalSorter
        graph = rules()
        order = list(TopologicalSorter({key: deps for key, (deps, _) in graph.items()}).static_order())
        self.assertEqual(set(order), set(graph))

    def test_archived_done_and_reopened(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "docs/archive/ROADMAP-3-done.md"
            archive.parent.mkdir(parents=True)
            archive.write_text("**106. Review**\n- 106.4 **Fix.**\n  Status: DONE 2026-12-26 (#404)\n")
            page = root / "ROADMAP-3.md"
            page.write_text("**107. Fixes**\n- 107.1 **Checkpoint.**\n  Status: OPEN\n")
            self.assertIn("107.1", plan(root=root)["selected"])
            page.write_text("**106. Review**\n- 106.4 **Fix.**\n  Status: OPEN\n" + page.read_text())
            self.assertIn("106.4", plan(root=root)["blocked"]["107.1"])

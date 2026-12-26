import tempfile
import unittest
from pathlib import Path

from tools.review_inventory import inventory, packet, summarize
from tools.suite_review import assign, check
from tools.suite_session import git


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        git(self.repo, "init", "-qb", "main")
        self.live = self.repo / "bridgeforge/live/example.py"
        self.live.parent.mkdir(parents=True)
        self.live.write_text("""from subprocess import Popen as launch
def run(log):
    if 'MODULE' in log.read_text():
        launch(['example'])
    try:
        return json.loads(payload)
    except ValueError:
        return []
    if item in allowlist:
        return True
    boot_test()
""", encoding="utf8")
        tests = self.repo / "tests"
        tests.mkdir()
        (tests / "test_live.py").write_text("""class FakeLauncher:
    def test_delivery(self):
        boot_test()
""", encoding="utf8")
        (self.repo / "Example.java").write_text("new ProcessBuilder(args).start();\n")
        (self.repo / "no_hits.py").write_text("# subprocess.Popen()\n")
        (self.repo / "notes.md").write_text("not executable\n")
        self.commit()
        (self.repo / "private.py").write_text("import broken !!!")

    def commit(self):
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "snapshot")

    def test_coverage_and_scope(self):
        report = inventory(self.repo)
        summary = summarize(report)
        self.assertEqual(summary["scanned"], 4)
        self.assertEqual(summary["excluded"], 1)
        self.assertEqual(summary["without_matches"], 1)
        self.assertTrue(all(summary["kinds"].values()))
        pilot = packet(report, "pilot", "dev")["sites"]
        self.assertEqual({s["path"] for s in pilot}, {"bridgeforge/live/example.py"})
        self.assertIn({"path": "bridgeforge/live/example.py", "line": 4, "kind": "K3"}, pilot)
        self.assertIn({"path": "bridgeforge/live/example.py", "line": 11, "kind": "K6"}, pilot)
        self.assertEqual(len(pilot), len({tuple(s.values()) for s in pilot}))
        self.assertEqual(packet(report, "java", "dev", kind="K3")["sites"][0]["line"], 1)

    def test_batches_and_assignment(self):
        source = inventory(self.repo)
        full = packet(source, "pilot", "dev")
        pages = [packet(source, "pilot", "dev", offset=i, limit=2)["sites"]
                 for i in range(0, len(full["sites"]), 2)]
        self.assertEqual(sum(pages, []), full["sites"])
        task = assign(self.repo, full, "reviewer")
        result = check(self.repo, full, task, [None] * len(full["sites"]))
        self.assertFalse(result["clear"])
        self.live.write_text("changed\n")
        self.assertEqual(source, inventory(self.repo))
        with self.assertRaises(ValueError):
            assign(self.repo, full, "reviewer")
        self.commit()
        with self.assertRaisesRegex(ValueError, "revision"):
            assign(self.repo, full, "reviewer")

    def test_empty_and_unparseable(self):
        source = inventory(self.repo)
        with self.assertRaises(ValueError):
            packet(source, "pilot", "dev", kind="K9")
        self.commit()
        with self.assertRaisesRegex(ValueError, "private.py"):
            inventory(self.repo)

    def test_review_carryovers_and_generic_calls(self):
        from tools.review_inventory import python_hits
        from collections import defaultdict
        callers = defaultdict(list)
        hits = set(python_hits("bridgeforge/target_impact.py",
                               'def target_impact():\n    return (folder / "mod_info.json").read_text()\n',
                               callers))
        self.assertEqual(hits, {(1, "K3"), (2, "K7")})
        self.assertFalse(callers)
        calls = "from subprocess import run as invoke\ninvoke(cmd)\nother.run()\nre.compile(pattern)\n"
        self.assertEqual(set(python_hits("tools/task.py", calls, callers)), {(2, "K3")})
        self.assertFalse(callers)

    def test_git_hook_environment_and_history(self):
        from unittest.mock import patch
        import os
        before = inventory(self.repo)
        self.commit()
        with patch.dict(os.environ, {"GIT_DIR": str(self.repo / "missing")}):
            self.assertEqual(inventory(self.repo, before["revision"]), before)
        with self.assertRaises(ValueError):
            inventory(self.repo, "HEAD")

    def test_area_routing_and_indirect_log_inputs(self):
        from tools.review_inventory import area, python_hits
        from collections import defaultdict
        for name in ("agent_command.py", "agent_diff_check.py"):
            self.assertEqual(area("bridgeforge/" + name), "agents")
        for name in ("archive_unpack.py", "revive_build.py", "revive_jars.py"):
            self.assertEqual(area("bridgeforge/" + name), "writes")
        body = 'data = json.loads(path.read_text())\nif not data.get("members"):\n    pass\n'
        hits = set(python_hits("bridgeforge/live/live_ledger.py", body, defaultdict(list)))
        self.assertTrue({(1, "K1"), (2, "K1")} <= hits)

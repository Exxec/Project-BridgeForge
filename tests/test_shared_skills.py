import tempfile
import unittest
from pathlib import Path

from tools.sync_skills import sync


class SkillTests(unittest.TestCase):
    def test_current(self):
        self.assertEqual(sync(Path(__file__).resolve().parents[1]), [])

    def test_drift_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / ".claude/skills/sample/SKILL.md"
            source.parent.mkdir(parents=True)
            source.write_text('---\nname: sample\ndescription: "Test: sync"\n---\nUse scripts/demo.py.')
            dest = root / ".agents/skills/sample/SKILL.md"
            self.assertTrue(sync(root, write=True))
            self.assertFalse(dest.exists())
            source.parent.joinpath("scripts").mkdir()
            source.parent.joinpath("scripts/demo.py").touch()
            self.assertTrue(sync(root))
            self.assertFalse(dest.exists())
            self.assertEqual(sync(root, write=True), [])
            self.assertIn(".claude/skills/sample/SKILL.md", dest.read_text())
            self.assertEqual(sync(root), [])
            dest.write_text("independent skill")
            self.assertTrue(sync(root, write=True))
            self.assertEqual(dest.read_text(), "independent skill")

    def test_inventory_excludes_unrelated_and_reports_conflicts(self):
        from tools.suite_layout import inventory
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("SpriteForge", "unrelated"):
                repo = root / name
                (repo / ".git").mkdir(parents=True)
                for folder in (".agents", ".claude"):
                    path = repo / folder / "skills/sample/SKILL.md"
                    path.parent.mkdir(parents=True)
                    path.write_text(folder)
            results = list(inventory(root, root))
            self.assertIn("SpriteForge/sample: different entries, review before adoption", results)
            self.assertIn("local/test1-run: missing", results)
            self.assertFalse(any("unrelated" in line for line in results))

"""One source per skill, an entry for Codex beside it, and what each project and machine offers (ROADMAP-3 119)."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from bridgeforge import suite_skills
from bridgeforge.cli import main
from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write
from tools.sync_skills import MARK, sync

git = made_there.git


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
            for by_hand in ("independent skill", f"---\nname: sample\n---\nnot {MARK}\n"):
                dest.write_text(by_hand)
                self.assertTrue(sync(root, write=True))
                self.assertEqual(dest.read_text(), by_hand)
            source.write_text('---\nname: sample\ndescription: "no end\n---\nText.')
            self.assertIn("Invalid description: sample", sync(root))

    def test_what_each_project_and_this_machine_offers(self):
        with resolved_temp_dir() as root:
            for name, address in (("any name", "https://github.com/Exxec/SpriteForge.git"), ("SPW", "https://github.com/somebody/else")):
                git(root, "init", "-q", str(root / name))
                git(root / name, "remote", "add", "origin", address)
                _write(root / name / ".claude/skills/one/SKILL.md", "Use scripts/a.py and ~/.claude/skills/other/scripts/b.py.")
            here = root / "any name"
            _write(here / ".agents/skills/one/SKILL.md", "by hand")
            _write(here / ".claude/skills/two/SKILL.md", "x")
            _write(here / ".agents/skills/two/SKILL.md", f"---\nname: two\n---\n\n{suite_skills.GENERATED}\n\ny")
            _write(here / ".claude/skills/five/SKILL.md", "x")
            _write(here / ".agents/skills/five/SKILL.md", f"by hand, not {suite_skills.GENERATED}")
            _write(here / ".claude/skills/three/SKILL.md", "x")
            _write(here / ".agents/skills/four/SKILL.md", "x")
            _write(root / "home/.claude/skills/test1-run/SKILL.md", "the text stays here")
            _write(root / "home/.claude/skills/live-run/SKILL.md", "run scripts/gate.sh")
            found = suite_skills.inventory([root], root / "home")
            self.assertEqual([row["path"] for row in found["projects"]], [str(here)])
            self.assertEqual({row["name"]: (row["state"], row["lacking"]) for row in found["projects"][0]["skills"]},
                             {"one": ("TWO SOURCES", ["scripts/a.py"]), "two": ("BOTH", []), "three": ("CLAUDE ONLY", []), "four": ("CODEX ONLY", []), "five": ("TWO SOURCES", [])})
            self.assertEqual([(row["name"], row["state"]) for row in found["machine"][:3]], [("test1-run", "THERE"), ("live-run", "INCOMPLETE"), ("bridgeforge-live-triage", "MISSING")])
            self.assertNotIn("the text stays here", str(found))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["suite-skills", "--in", str(root), "--home", str(root / "home")]), 1)
            self.assertIn("live-run INCOMPLETE (lacks scripts/gate.sh)", out.getvalue())
            self.assertIn("SPW: no clone here", out.getvalue())

    def test_the_mark_is_the_one_the_generator_writes(self):
        self.assertEqual(suite_skills.GENERATED, MARK)


if __name__ == "__main__":
    unittest.main()

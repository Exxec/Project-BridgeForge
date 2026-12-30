"""`skill-check`: what a skill tells a session to type must still exist, and must not go against the house rules (ROADMAP-3 126.1)."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import skill_check as sc
from bridgeforge.cli import main
from tests.support import resolved_temp_dir, write_text as _write

ROOT = Path(__file__).resolve().parent.parent


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bridgeforge")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan")
    scan.add_argument("mod")
    scan.add_argument("--core", required=True)
    scan.add_argument("--jobs", type=int)
    scan.add_argument("--mode", choices=("fast", "full"))
    live = commands.add_parser("live").add_subparsers(dest="action", required=True)
    live.add_parser("status").add_argument("--json", action="store_true")
    close = commands.add_parser("close")
    close.add_argument("--status", choices=("SUPERSEDED", "BROKEN"), required=True)
    either = close.add_mutually_exclusive_group()
    either.add_argument("--one", action="store_true")
    either.add_argument("--two", action="store_true")
    return parser


class SkillCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        _write(self.root / "pyproject.toml", '[tool.ruff]\nrequired-version = "==0.17.5"\n')
        _write(self.root / "tools" / "x.py", 'parser.add_argument("--write")\n')
        _write(self.root / "skill" / "scripts" / "go.sh", "")
        self.parser = _parser()

    def said(self, text: str) -> list[tuple[int, str, str]]:
        return [(row.line, row.kind, row.why) for row in sc.check_text("s.md", text, self.parser, self.root, self.root / "skill")]

    def block(self, *lines: str) -> list[tuple[int, str, str]]:
        return self.said("\n".join(["```bash", *lines, "```"]))

    def test_what_fits_is_left_alone(self) -> None:
        self.assertEqual(self.said("Run `bridgeforge scan` or `scan --core X`, look at\n`bridgeforge live\nstatus --json`; `live`, `git log --all` and `--jobs N` are only words, `--no-verify` is another program's."), [])
        self.assertEqual(self.block("bridgeforge scan M --core C > plan.json", "bridgeforge close --status SUPERSEDED|BROKEN [--one | --two]", "bridgeforge scan M --core C)", "bridgeforge scan M --core C --jobs n"), [])
        self.assertEqual(self.block('python -m bridgeforge scan "<a mod>" --core <core> [--jobs N] --mode fast|full   # why', "bridgeforge scan MOD... \\", "  --core C | tail --lines 3",
                                    "bridgeforge scan M `", "--core C; other --thing", "bridgeforge scan M", "  --core=C", "bridgeforge scan … --jobs 2", 'bridgeforge scan "..." --core "..."'), [])
        self.assertEqual(self.said("`bridgeforge scan -- --not-ours`"), [])
        self.assertEqual(self.said("`tools/x.py`, `python tools/x.py --write`, `tools/`, `scripts/go.sh`, `docs/<name>.md`, `docs/NAME/x.md`, `tools/*.ps1`, `tests/test_x.py`, `uvx ruff@0.17.5 check .`"), [])

    def test_a_removed_command_subcommand_or_flag_is_found(self) -> None:
        self.assertEqual(self.said("One\n\nthen `bridgeforge skan M` and `scan --deep`"), [(3, "command", "scan has no --deep"), (3, "command", "there is no command skan")])
        self.assertEqual(self.said("`bridgeforge live stats`"), [(1, "command", "there is no subcommand stats")])
        self.assertEqual(self.block("true", "python -m bridgeforge live status --jason"), [(3, "command", "live status has no --jason")])
        self.assertEqual(self.said("`live stats` or `--deep`, and `status --jason`"), [(1, "command", "no command has --deep"), (1, "command", "no command has --jason"), (1, "command", "there is no subcommand stats")])
        self.assertEqual(self.said("`mend-all --core X`"), [(1, "command", "there is no command mend-all")])
        self.assertEqual(self.said("`bridgeforge scan --cor X`"), [(1, "command", "scan has no --cor")])  # argparse would take it, by luck

    def test_a_name_that_was_taken_away_is_found_wherever_a_span_begins_with_it(self) -> None:
        _write(self.root / sc.RETIRED, json.dumps({"commands": ["mend", "live halt"]}))
        self.assertEqual([row[2] for row in self.said("`mend`\n`mend it`\n`live halt now`, `mending`")], ["mend was taken away", "mend was taken away", "live halt was taken away"])

    def test_every_way_to_start_the_program_is_seen(self) -> None:
        for before in ("uv run ", "uvx ", ".venv/Scripts/", "$PY -m ", '"C:/a b/python.exe" -m ', "python -X utf8 -m ", "FOO=1 ", "cd x && ", "cat x | ", "$ ", "bridgeforge scan M --core C; "):
            with self.subTest(before):
                self.assertEqual(self.block(f"{before}bridgeforge skan"), [(2, "command", "there is no command skan")])
        self.assertEqual(self.block("grep bridgeforge skan", "echo bridgeforge skan"), [])
        for alternatives in ("[--core C | --nope]", "[--core|--nope]", "--core/--nope", "{--core,--nope}"):
            with self.subTest(alternatives):
                self.assertEqual(self.said(f"`bridgeforge scan M {alternatives}`"), [(1, "command", "scan has no --nope")])

    def test_one_stray_mark_does_not_hide_the_rest(self) -> None:
        self.assertEqual(self.said("It's a ` tick.\n\n`bridgeforge skan`"), [(3, "command", "there is no command skan")])
        self.assertEqual(self.said("````\n```\n````\n`bridgeforge skan`"), [(4, "command", "there is no command skan")])
        self.assertEqual(self.said("~~~\nbridgeforge skan\n~~~\n1. ```bash\n   bridgeforge skan\n   ```"), [(2, "command", "there is no command skan"), (5, "command", "there is no command skan")])
        self.assertEqual([row[:2] for row in self.said("x\n```\nbridgeforge live status\n")], [(2, "text")])

    def test_a_whole_line_is_parsed_and_a_mention_is_not(self) -> None:
        self.assertEqual(self.block("bridgeforge scan M"), [(2, "command", "the following arguments are required: --core")])
        self.assertEqual(self.block("bridgeforge scan M --core C --mode slow")[0][1], "command")
        self.assertIn("invalid choice: 'slow'", self.block("bridgeforge scan M --core C --mode slow")[0][2])
        self.assertEqual(self.block("bridgeforge scan M --core C --mode <which> --jobs N"), [])
        self.assertEqual(self.said("`bridgeforge scan M`"), [])
        self.assertIn("invalid choice: 'SUPERSEEDED'", self.block("bridgeforge close --status SUPERSEEDED")[0][2])  # not a placeholder: the choices are written so too
        self.assertIn("invalid choice: 'SUPERSEDED|GONE'", self.block("bridgeforge close --status SUPERSEDED|GONE")[0][2])
        self.assertIn("required: --core", self.block("bridgeforge scan M --mode WHICH")[0][2])  # behind the placeholder
        with mock.patch.dict("os.environ", {"FORCE_COLOR": "1"}):
            self.assertEqual(self.block("bridgeforge scan M"), [(2, "command", "the following arguments are required: --core")])

    def test_scripts_and_paths_that_are_gone(self) -> None:
        self.assertEqual(self.said("`tools/gone.py`"), [(1, "path", "tools/gone.py is not there")])
        self.assertEqual(self.said("`scripts/gone.sh`"), [(1, "path", "scripts/gone.sh is not there")])
        self.assertEqual(self.block("python tools/x.py --wipe"), [(2, "script", "tools/x.py has no --wipe")])
        self.assertEqual(self.block("PYTHONPATH=. python tools/gone.py"), [(2, "path", "tools/gone.py is not there")])
        self.assertEqual(self.block("python -m tests.gone", "python tools/x.py --wipe=1", "bash scripts/gone.sh", "pwsh -File tools\\gone.ps1", "python tools/x.py && python ./tools/gone.py", "uv run x --write docs/new.md"),
                         [(2, "script", "tests/gone.py is not there"), (3, "script", "tools/x.py has no --wipe"), (4, "path", "scripts/gone.sh is not there"), (5, "path", "tools/gone.ps1 is not there"),
                          (6, "path", "tools/gone.py is not there")])
        self.assertEqual([row[2] for row in self.said("`docs/GONE.md:12`, `docs/GONE.md#x`, [x](docs/GONE.md#y), [y](https://a.b/docs/x.md), [z](#here)")], ["docs/GONE.md is not there"] * 3)
        _write(self.root / ".claude" / "skills" / "s" / "scripts" / "of_a_skill.sh", "")
        self.assertEqual(sc.check_text("CLAUDE.md", "`scripts/of_a_skill.sh`", self.parser, self.root, self.root), [])

    def test_another_ruff_than_the_pinned_one(self) -> None:
        self.assertEqual(self.said("x\n`uvx ruff@0.17.4 check .`"), [(2, "version", "pyproject.toml pins 0.17.5")])
        (self.root / "pyproject.toml").unlink()
        self.assertEqual(self.said("`uvx ruff@0.17.4 check .`"), [])

    def test_advice_against_the_house_rules(self) -> None:
        for wrong in ("git push --force", "git push origin x --force-with-lease", "git push -f", "git rebase origin/main", "gh pr merge 5 --merge", "gh pr merge 5 --match-head-commit X --admin",
                      "git stash", "git stash pop", "git stash; git pull", "git reset --hard origin/main", "git clean -fd", "git -C x push -uf", "git push origin +main", "git push --mirror", "git pull --rebase",
                      "git stash -u", "git stash clear", "git checkout -- .", "git restore .", "git reset -q --hard", "git clean -d --force", "git push --force  # not a problem"):
            with self.subTest(wrong):
                self.assertEqual([row[:2] for row in self.block("true", wrong)], [(3, "rule")])
        for fine in ("git push -u origin x", "git rebase --abort", 'gh pr merge 5 --merge --match-head-commit "$H"', "git stash push -u -m tag", "git stash apply abc", "git clean -n", "gh pr merge", "gh pr merge --help", "git rebase --continue", "git push --force  # never do this",
                     "git push origin fix-force", "git restore --staged ."):
            with self.subTest(fine):
                self.assertEqual(self.block(fine), [])
        self.assertEqual(self.said("Never use `git push --force` here."), [])
        self.assertEqual(self.block("gh pr merge 5 --merge \\", '   --match-head-commit "$H"'), [])
        for fine in ("Avoid `git rebase`.", "You cannot `git push --force`.", "`git push --force` is banned.", "Never, e.g. late at night, `git push --force`.", "Never:\n\n- `git push --force`\n- `git rebase`", "Merge, not `git rebase`."):
            with self.subTest(fine):
                self.assertEqual(self.said(fine), [])
        for wrong in ("If there is no conflict, run `git push --force`.", "When CI does not start, run `git rebase x`.", "`git push --force` works without asking.", "# Never wait\nRun `git push --force`.", "* Never wait\n* Run `git push --force`"):
            with self.subTest(wrong):
                self.assertEqual([row[1] for row in self.said(wrong)], ["rule"])
        self.assertEqual([row[1] for row in self.said("Never wait. Use `git push --force` here.")], ["rule"])  # forbidden is only what its own sentence forbids

    def run_it(self, *words: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return main(["skill-check", *words]), out.getvalue()

    def test_the_command(self) -> None:
        good, bad = self.root / "good.md", self.root / "bad.md"
        _write(good, "`bridgeforge skill-check --json`")
        _write(bad, "`bridgeforge skill-check --yaml`")
        self.assertEqual(self.run_it(str(good)), (0, "1 file(s), 0 problem(s)\n"))
        code, said = self.run_it(str(good), str(bad))
        self.assertEqual(code, 1)
        self.assertIn("bad.md:1: command: skill-check has no --yaml\n    bridgeforge skill-check --yaml\n2 file(s), 1 problem(s)", said)
        self.assertEqual(json.loads(self.run_it(str(bad), "--json")[1])["problems"][0]["kind"], "command")
        self.assertEqual(self.run_it(str(self.root / "none.md"))[0], 2)
        with mock.patch.object(sc, "default_files", return_value=[]):
            self.assertEqual(self.run_it()[0], 2)

    def test_the_defaults_are_the_guides_the_skills_and_this_machines_own(self) -> None:
        for place in ("CLAUDE.md", ".claude/skills/a/SKILL.md", "home/.claude/skills/b/SKILL.md"):
            _write(self.root / place, "`bridgeforge skan`")
        files = sc.default_files(self.root, self.root / "home")
        self.assertEqual([file.relative_to(self.root).as_posix() for file in files], ["CLAUDE.md", ".claude/skills/a/SKILL.md", "home/.claude/skills/b/SKILL.md"])
        self.assertEqual(len(sc.skill_check(self.root, files)["problems"]), 3)

    def test_a_skill_without_its_codex_entry_is_named(self) -> None:
        _write(self.root / "tools" / "sync_skills.py", (ROOT / "tools" / "sync_skills.py").read_text(encoding="utf-8"))
        _write(self.root / ".claude" / "skills" / "a" / "SKILL.md", "---\nname: a\ndescription: does a\n---\n\nText.\n")
        self.assertEqual([row["kind"] for row in sc.skill_check(self.root, [])["problems"]], ["discovery"])
        self.assertEqual(sc.skill_check(self.root, [], discovery=False)["problems"], [])
        self.assertEqual([path.name for path in (self.root / "tools").iterdir() if path.is_dir()], [])  # it leaves no cache behind

    def test_this_repositorys_skills_and_guides_fit_it(self) -> None:
        files = sc.default_files(ROOT, self.root)  # not the machine's own: another machine has others
        self.assertGreater(len(files), 8)
        self.assertEqual(sc.skill_check(ROOT, files)["problems"], [])


if __name__ == "__main__":
    unittest.main()

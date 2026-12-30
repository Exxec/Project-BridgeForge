"""`tools/release_preview.py`: only the packages that were tried, of this commit and version, are ready, and nothing is published (ROADMAP-3 125.4)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import unittest
from pathlib import Path

from tests import test_worktrees as made_there  # the module: its test class by name here would be found twice
from tests.support import resolved_temp_dir, write_text as _write
from tools import release_preview as rp

git = made_there.git
NAMES = ("bridgeforge-1.2.3-py3-none-any.whl", "bridgeforge-1.2.3.tar.gz")
CHANGELOG = "# Changelog\n\n## 1.2.3 (2026-12-30)\n\n- New: a thing.\n- Fix: another.\n\n## 1.2.2 (2026-01-01)\n\n- Old.\n"


class ReleasePreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.repo, self.packages = self.root / "repo", self.root / "smoke"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, capture_output=True)
        _write(self.repo / "pyproject.toml", '[project]\nname = "bridgeforge"\nversion = "1.2.3"\n')
        _write(self.repo / "bridgeforge/__init__.py", '__version__ = "1.2.3"\n')
        _write(self.repo / "bridgeforge/release_policy.json", "{}")
        _write(self.repo / "uv.lock", 'version = 1\n[[package]]\nname = "bridgeforge"\nversion = "1.2.3"\n')
        _write(self.repo / "CHANGELOG.md", CHANGELOG)
        _write(self.repo / "MOD_CHANGELOG.md", "# Mods\n")
        self.commit()
        self.pack()

    def commit(self) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def head(self) -> str:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def pack(self, **changes: object) -> None:
        for name in NAMES:
            _write(self.packages / "dist" / name, f"content of {name}")
        rows = [{"name": name, "sha256": hashlib.sha256((self.packages / "dist" / name).read_bytes()).hexdigest(), "steps": [], "problem": None} for name in NAMES]
        _write(self.packages / "report.json", json.dumps({"schema_version": 1, "mode": "PACKAGE_SMOKE", "commit": self.head(), "packages": rows, "passed": True, **changes}))

    def look(self, *words: str, conclusion: str | None = "success", tag: str = "") -> tuple[int, str]:
        def asked(command: list[str], _folder: Path) -> str:
            if command[0] == "git":
                return tag
            if conclusion == "offline":
                raise ValueError("no network")
            return json.dumps([{"workflowName": "CI", "status": "in_progress", "conclusion": conclusion}, {"workflowName": "Other", "status": "completed", "conclusion": "failure"}] if conclusion != "none" else [])

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = rp.main(["1.2.3", "--packages", str(self.packages), "--github", *words], self.repo, asked)
        return code, out.getvalue()

    def refused(self, why: str, **more: str) -> None:
        code, said = self.look("--write", str(self.root / "out"), **more)
        self.assertEqual(code, 1, said)
        self.assertIn(why, said)
        self.assertIn("Not ready. Nothing was published.", said)
        self.assertNotIn("gh release create", said)
        self.assertFalse((self.root / "out").exists())

    def test_what_is_ready_is_shown_and_not_done(self) -> None:
        code, said = self.look("--write", str(self.root / "out"))
        self.assertEqual(code, 0, said)
        self.assertNotIn(rp.NO + " ", said.replace(rp.NOT_CHECKED, ""))
        self.assertIn(f'git tag -a v1.2.3 {self.head()} -m "BridgeForge 1.2.3"', said)
        self.assertIn("--verify-tag", said)
        self.assertEqual((self.root / "out/NOTES.md").read_text(encoding="utf-8"), "- New: a thing.\n- Fix: another.\n")
        for line, name in zip((self.root / "out/SHA256SUMS.txt").read_text(encoding="utf-8").splitlines(), NAMES, strict=True):
            self.assertEqual(line, f"{hashlib.sha256((self.packages / 'dist' / name).read_bytes()).hexdigest()}  {name}")
            self.assertIn(name, said)
        self.assertEqual(subprocess.run(["git", "tag"], cwd=self.repo, check=True, capture_output=True, text=True).stdout, "")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.look("--write", str(self.root / "out"))

    def test_a_package_that_is_not_the_one_that_was_tried_is_refused(self) -> None:
        _write(self.packages / "dist" / NAMES[0], "changed since")
        self.refused(f"{NAMES[0]} is not the file that was tried")
        self.pack(commit="0" * 40)
        self.refused("built from 000000000000, not from")
        self.pack(passed=False)
        self.refused("did not work")
        self.pack(packages=[])
        self.refused("expected and tried")
        self.pack()
        _write(self.packages / "dist" / "bridgeforge-1.2.2.tar.gz", "older")
        self.refused("expected and tried")
        (self.packages / "dist" / "bridgeforge-1.2.2.tar.gz").unlink()
        (self.packages / "dist" / NAMES[1]).unlink()
        self.refused("expected and tried")
        for text in ("{", "[]", '{"mode": "OTHER", "schema_version": 1}', "{}"):
            _write(self.packages / "report.json", text)
            self.refused("report.json cannot be used")

    def test_a_commit_that_is_not_the_version_is_refused(self) -> None:
        for name, text, why in (("CHANGELOG.md", CHANGELOG.replace("(2026-12-30)", "(unreleased)"), "it is still (unreleased)"), ("CHANGELOG.md", "# Changelog\n", "it has no such heading"),
                                ("CHANGELOG.md", "## 1.2.3 (2026-12-30)\n\n## 1.2.2 (2026-01-01)\n- Old\n", "it is empty"), ("uv.lock", '[[package]]\nname = "bridgeforge"\nversion = "1.2.2"\n', "uv.lock says 1.2.2"),
                                ("bridgeforge/__init__.py", "", "__init__.py says none"), ("changelog.d/x.md", "- one more\n", "1 fragment(s) wait")):
            with self.subTest(why):
                before = (self.repo / name).read_text(encoding="utf-8") if (self.repo / name).is_file() else None
                _write(self.repo / name, text)
                self.commit()
                self.pack()
                self.refused(why)
                (self.repo / name).unlink() if before is None else _write(self.repo / name, before)
        self.commit()
        self.pack()
        _write(self.repo / "loose.py", "")
        self.refused("1 file(s) are not committed")
        (self.repo / "loose.py").unlink()
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD~1")
        self.refused("is not in origin/main")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.repo, "tag", "v1.2.3")
        self.refused("the tag v1.2.3 is there already")

    def test_what_github_does_not_confirm_is_not_ready(self) -> None:
        self.refused("GitHub has the tag v1.2.3 already", tag="abc refs/tags/v1.2.3")
        self.refused("CI of this commit on main: failure", conclusion="failure")
        self.refused("CI of this commit on main: in_progress", conclusion="")
        self.refused("CI of this commit on main: no run", conclusion="none")
        self.refused("NOT CHECKED GitHub could not be asked", conclusion="offline")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rp.main(["1.2.3", "--packages", str(self.packages)], self.repo), 1)
        self.assertIn("NOT CHECKED GitHub's tags", out.getvalue())

    def test_a_version_that_is_none_is_refused(self) -> None:
        for wrong in ("v1.2.3", "1.2", "1.2.3; rm"):
            with self.subTest(wrong), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                rp.main([wrong, "--packages", str(self.packages)], self.repo)


if __name__ == "__main__":
    unittest.main()

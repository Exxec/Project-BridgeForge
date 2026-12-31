"""Review area 9 (ROADMAP-3 106.3): the ratchets, CI, the git hooks and the scripts must not say more than they looked at."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
import venv
from pathlib import Path
from unittest import mock

from bridgeforge import checks_index
from bridgeforge import contract_check
from bridgeforge.scan.scanner import scan_mod
from tests import run_partitioned
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude" / "skills"
MERGE = SKILLS / "bridgeforge-pr" / "scripts" / "merge_when_clean.sh"
GATE = SKILLS / "bridgeforge-rule-experiment" / "scripts" / "gate_smoke.sh"
WINDOWS = os.name == "nt"
HEAD = "a" * 40


def _bash() -> str | None:
    """Git's own bash: on Windows a plain `bash` may be WSL's, which knows none of these paths."""
    if not WINDOWS:
        return shutil.which("bash")
    git = Path(subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip())
    return next((str(folder / "usr" / "bin" / "bash.exe") for folder in git.parents if (folder / "usr" / "bin" / "bash.exe").is_file()), None)


BASH = _bash()


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _environment(first_on_path: Path) -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_") and name.upper() != "PATH"}
    return {**kept, "PATH": os.pathsep.join([str(first_on_path), os.environ["PATH"]])}


@unittest.skipUnless(BASH, "no bash")
class ScriptTests(unittest.TestCase):
    def _merge(self, checks: list[str], *options: str) -> tuple[int, str, str]:
        """merge_when_clean.sh against a gh that answers `gh pr checks` with each text of `checks` in turn, then the last one."""
        with resolved_temp_dir() as root:
            for number, text in enumerate(checks):
                (root / f"checks.{number}").write_text(text, encoding="utf-8", newline="\n")
            _program(root / "bin" / "sleep", "exit 0\n")
            _program(root / "bin" / "gh", f"""case "$1 $2" in
"pr view") case "$*" in *headRefOid*) echo "{HEAD} CLEAN OPEN" ;; *) echo MERGED ;; esac ;;
"pr checks") n=$(cat asked 2>/dev/null || echo 0); [ "$n" -lt {len(checks)} ] || n={len(checks) - 1}; echo $((n + 1)) > asked; cat "checks.$n" ;;
"pr merge") echo "$*" > merged ;;
*) echo "unknown gh $*" >&2; exit 1 ;;
esac
""")
            _write(root / ".github" / "workflows" / "ci.yml", (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
            subprocess.run(["git", "init", "-q", str(root)], check=True, env=_environment(root / "bin"))
            done = subprocess.run([str(BASH), MERGE.as_posix(), "7", "--timeout", "90", *options], cwd=root, env=_environment(root / "bin"),
                                  capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
            merged = root / "merged"
            return done.returncode, done.stdout + done.stderr, merged.read_text(encoding="utf-8") if merged.is_file() else ""

    def test_a_merge_waits_for_the_last_job_when_it_is_not_there_yet(self) -> None:
        shards = "windows-latest / shard 1 of 4\tpass\t1m\turl\nDocumentation tests\tskipping\t0\turl\n"
        code, said, merged = self._merge([shards])
        self.assertEqual((code, merged), (124, ""), said)
        code, said, merged = self._merge([shards, shards + "Coverage (ubuntu / Python 3.15)\tpass\t1m\turl\n"])
        self.assertEqual((code, merged.strip()), (0, f"pr merge 7 --merge --match-head-commit {HEAD}"), said)

    def test_a_change_of_documents_ends_with_its_own_job_and_a_red_check_ends_the_wait(self) -> None:
        self.assertEqual(self._merge(["Lint\tpass\t1m\turl\nDocumentation tests\tpass\t1m\turl\nCoverage (ubuntu / Python 3.15)\tskipping\t0\turl\n"], "--no-merge")[0], 0)
        code, said, merged = self._merge(["windows-latest / shard 1 of 4\tfail\t1m\turl\n"])  # GitHub's state still reads CLEAN
        self.assertIn("shard 1 of 4\tfail", said)
        self.assertEqual((code, merged), (1, ""))

    def _gate(self, status: str) -> tuple[int, str, bool]:
        with resolved_temp_dir() as root:
            _program(root / ".venv" / "Scripts" / "python.exe", f'case "$*" in *"live status"*) {status} ;; *) echo launched > launched ;; esac\n')
            for name, text in {"sleep": "exit 0\n", "cygpath": 'echo "$2"\n', "cmd": 'echo "idle seconds: 900"; echo "game or java: 0"\n'}.items():
                _program(root / "bin" / name, text)
            done = subprocess.run([str(BASH), GATE.as_posix(), root.as_posix(), "rig", "LOG", "idle.cmd"], env=_environment(root / "bin"),
                                  capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
            return done.returncode, done.stdout + done.stderr, (root / "launched").is_file()

    def test_the_smoke_gate_launches_only_when_the_pause_flag_was_read(self) -> None:
        for status, expected, launched in (('echo "not paused"', 0, True), ('echo "PAUSED since today"', 4, False),
                                           ('echo "No module named bridgeforge" >&2; exit 1', 5, False), ("exit 1", 5, False)):
            with self.subTest(status=status):
                code, said, started = self._gate(status)
                self.assertEqual((code, started), (expected, launched), said)

    def test_a_push_of_another_commit_than_the_checked_out_one_is_said(self) -> None:
        with resolved_temp_dir() as root:
            _program(root / "bin" / "powershell.exe", "echo checked\n")
            environment = _environment(root / "bin")

            def git(*args: str) -> str:
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=root, env=environment, capture_output=True, text=True, check=True).stdout.strip()

            git("init", "-q")
            for message in ("one", "two"):
                git("commit", "-q", "--allow-empty", "-m", message)
            head, older = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^")
            for pushed, warned in ((head, False), (older, True), ("0" * 40, False)):
                with self.subTest(pushed=pushed):
                    done = subprocess.run([str(BASH), (ROOT / "tools" / "githooks" / "pre-push").as_posix(), "origin", "url"], cwd=root, env=environment,
                                          input=f"refs/heads/x {pushed} refs/heads/x {'0' * 40}\n", capture_output=True, text=True, timeout=60, check=False)
                    self.assertEqual((done.returncode, "NOT what is checked here" in done.stderr), (0, warned), done.stderr)
                    self.assertIn("checked", done.stdout)


@unittest.skipUnless(WINDOWS, "Windows PowerShell scripts")
class PowerShellTests(unittest.TestCase):
    def _run(self, script: Path, *args: str, cwd: Path, path: Path) -> tuple[int, str]:
        done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args], cwd=cwd, env=_environment(path),
                              capture_output=True, text=True, errors="replace", timeout=120, check=False)
        return done.returncode, done.stdout + done.stderr

    def _repository(self, root: Path) -> None:
        """A small repository with the real hook scripts and stand-ins for what they start."""
        for name in ("prepush-check.ps1", "precommit-check.ps1"):
            _write(root / "tools" / name, (ROOT / "tools" / name).read_text(encoding="utf-8"))
        _write(root / "pyproject.toml", 'required-version = "==1"\n')
        _write(root / "tools" / "report-status-check.py", "")
        _write(root / "tools" / "prepush-select.py", "print('tests.test_x')\n")
        _write(root / "tests" / "run_partitioned.py", "")
        _write(root / "bridgeforge" / "__init__.py", "")
        _write(root / "bridgeforge" / "__main__.py", "raise SystemExit(0)\n")
        _write(root / "docs" / "CHECKS.md", "one\n")
        _write(root / ".gitignore", "bin/\n__pycache__/\n")
        (root / "bin").mkdir()
        (root / "bin" / "uvx.cmd").write_text("@echo linted %*\r\n@exit /b 0\r\n", encoding="ascii")
        # The interpreter the hooks find when the checkout has no .venv.
        (root / "bin" / "python.cmd").write_text(f'@"{sys.executable}" %*\r\n', encoding="ascii")
        self._git(root, "init", "-q")
        self._git(root, "add", ".")
        self._git(root, "commit", "-q", "-m", "one")

    def _git(self, root: Path, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", "-c", "core.hooksPath=none", *args], cwd=root,
                       env=_environment(root / "bin"), capture_output=True, check=True)

    def test_the_push_check_says_what_it_did_not_see(self) -> None:
        with resolved_temp_dir() as root:
            self._repository(root)
            script = root / "tools" / "prepush-check.ps1"
            code, said = self._run(script, cwd=root, path=root / "bin")
            self.assertEqual(code, 0, said)
            self.assertIn("Pre-push limit: no origin/main here", said)
            self.assertNotIn("uncommitted", said)
            self._git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
            _write(root / "docs" / "CHECKS.md", "two\n")
            code, said = self._run(script, cwd=root, path=root / "bin")
            self.assertEqual(code, 0, said)
            self.assertIn("Pre-push limit: 1 uncommitted change(s)", said)
            self.assertNotIn("no origin/main", said)

    def test_the_commit_check_names_a_partly_staged_file_and_checks_staged_docs(self) -> None:
        with resolved_temp_dir() as root:
            self._repository(root)
            script = root / "tools" / "precommit-check.ps1"
            _write(root / "a.py", "x = 1\n")
            self._git(root, "add", "a.py")
            code, said = self._run(script, cwd=root, path=root / "bin")
            self.assertEqual(code, 0, said)
            self.assertIn("linted ruff@1 check -- a.py", said)
            self.assertNotIn("Pre-commit limit", said)
            _write(root / "a.py", "x = 2\n")
            self.assertIn("not as staged: a.py", self._run(script, cwd=root, path=root / "bin")[1])
            self._git(root, "commit", "-q", "-am", "two")
            # Only a generated document staged: it was let through unread.
            venv.create(root / ".venv", with_pip=False)
            _write(root / "bridgeforge" / "__main__.py", "raise SystemExit(1)\n")
            _write(root / "docs" / "CHECKS.md", "by hand\n")
            self._git(root, "add", "docs/CHECKS.md")
            code, said = self._run(script, cwd=root, path=root / "bin")
            self.assertEqual(code, 14, said)
            self.assertNotIn("linted", said)

    def test_the_rig_helper_ends_with_the_code_of_what_it_ran(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "tools" / "bf-test.ps1", (ROOT / "tools" / "bf-test.ps1").read_text(encoding="utf-8"))
            venv.create(root / ".venv", with_pip=False)
            _write(root / "bridgeforge" / "__init__.py", "")
            # Each command ends with the number codes.json gives it.
            _write(root / "bridgeforge" / "__main__.py", "import json, sys\nraise SystemExit(json.load(open('codes.json')).get(sys.argv[1], 0))\n")
            rig = root / "In operation" / "_rig"
            _write(rig / "logs" / "T1.stdout.log", "x\n")
            _write(rig / "saves" / "save_a" / "campaign.xml", "<a/>\n")
            (rig / "mods" / "Mod").mkdir(parents=True)
            cases = [(["doctor"], {"rig-doctor": 3}, 3), (["compat"], {"compat-set": 2}, 2), (["snaps"], {"save-snapshot": 2}, 2), (["snap", "t"], {"save-snapshot": 2}, 2),
                     (["restore", "t"], {"save-snapshot": 2}, 2), (["triage", "T1"], {"log-triage": 1}, 1), (["scenario", "s", "T1"], {"scenario": 1}, 1),
                     (["savecheck", "Mod"], {"save-content": 2, "save-scripts": 1}, 2), (["savecheck", "Mod"], {}, 0),
                     (["launch", "T1"], {"probe-group": 4, "log-triage": 1}, 4), (["launch", "T1"], {"log-triage": 1}, 1), (["launch", "T1"], {}, 0)]
            for command, codes, expected in cases:
                with self.subTest(command=command, codes=codes):
                    _write(root / "codes.json", json.dumps(codes))
                    code, said = self._run(root / "tools" / "bf-test.ps1", *command, cwd=root, path=root)
                    self.assertEqual(code, expected, said)


class ContractJobTests(unittest.TestCase):
    ROWS = {contract_check.SPW: "OK", "Exxec/RevenantLib": "INACCESSIBLE", "Exxec/Project-Go": "OK", "Exxec/Project-Salvor": "INACCESSIBLE"}

    def _run(self, *allowed: str, **changed: str) -> tuple[int, str]:
        from bridgeforge.cli import main

        rows = [{"contract": "c", "repo": repo, "bridgeforge_commit": HEAD, "commit": None, "detail": "d", "older_pin": repo == "Exxec/Project-Go", "outcome": changed.get(repo.rpartition("/")[2].replace("-", "_"), outcome)}
                for repo, outcome in self.ROWS.items()]
        with mock.patch.object(contract_check, "check", return_value=rows), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
            return main(["contract-check", *(word for name in allowed for word in ("--allow-unchecked", name))]), said.getvalue()

    def test_only_the_named_projects_may_go_unchecked(self) -> None:
        private = ("Exxec/RevenantLib", "Exxec/Project-Salvor")
        self.assertEqual(self._run()[0], 2)
        self.assertEqual(self._run(*private), (0, ""))
        self.assertEqual(self._run(private[0])[0], 2)
        for outcome in ("INACCESSIBLE", "NOT_RUN"):
            code, said = self._run(*private, SPW=outcome)
            self.assertEqual(code, 2)
            self.assertIn("not named by --allow-unchecked: Exxec/SPW\n", said)
        self.assertEqual(self._run(*private, Project_Go="INACCESSIBLE")[0], 2)
        self.assertEqual(self._run(*private, Project_Go="NOT_RUN")[0], 0)  # it pins the contract before this change: it cannot do otherwise yet
        self.assertEqual(self._run(*private, SPW="BROKEN")[0], 1)

    def test_the_job_names_the_private_projects(self) -> None:
        text = (ROOT / ".github" / "workflows" / "contracts.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"--allow-unchecked (\S+)", text), ["Exxec/RevenantLib", "Exxec/Project-Salvor", "Exxec/SpriteForge"])


class CiTests(unittest.TestCase):
    def test_every_action_is_pinned_by_commit_and_names_its_tag(self) -> None:
        files = sorted((ROOT / ".github").rglob("*.yml"))
        used = [(path.name, line.strip()) for path in files for line in path.read_text(encoding="utf-8").splitlines() if "uses: " in line and "uses: ./" not in line]
        self.assertGreater(len(used), 10)
        self.assertEqual([use for use in used if not re.search(r"uses: [\w./-]+@[0-9a-f]{40}  # v[\d.]+$", use[1])], [])

    def test_a_pull_request_that_touches_the_roadmap_checks_the_board(self) -> None:
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        lint = text[text.index("\n  lint:"):text.index("\n  docs:")]
        self.assertIn("fetch-depth: 2", lint)
        self.assertIn("python -m bridgeforge roadmap-board --check", lint)
        pattern = re.search(r"grep -qxE '(.+)'", lint)
        assert pattern
        for name, checked in (("ROADMAP-3.md", True), ("docs/ROADMAP_BOARD.md", True), ("docs/archive/ROADMAP-3-done.md", True), ("docs/archive/ROADMAP-2.md", False), ("README.md", False)):
            with self.subTest(name=name):
                self.assertEqual(bool(re.fullmatch(pattern.group(1), name)), checked)

    def test_ci_without_a_jdk_is_red(self) -> None:
        from tests import test_jdk_consistency as module

        for ci, java, bad in (("true", None, True), ("true", "17", True), ("", None, False), ("", "17", False)):
            with self.subTest(ci=ci, java=java), mock.patch.dict(os.environ, {"CI": ci}), mock.patch.object(module, "javac_path", return_value=java), \
                    mock.patch.object(module, "jdk_major", return_value=17):
                result = unittest.TestResult()
                module.SameJdkTests("test_the_local_jdk_is_the_one_ci_uses").run(result)
                self.assertEqual((bool(result.failures), bool(result.skipped)), (bad, not bad), result.errors)


class RatchetTests(unittest.TestCase):
    def test_a_test_that_only_says_an_id_is_absent_does_not_cover_it(self) -> None:
        texts = {"absent": 'self.assertNotIn("some-id", ids)\n', "never": 'self.assertFalse(any(f.id == "some-id" for f in found))\n',
                 "present": 'self.assertNotIn("some-id", clean)\nself.assertIn("some-id", ids)\n'}
        self.assertEqual(checks_index._tests_naming("some-id", texts), ["present"])

    def test_a_mod_that_declares_no_game_version_blocks_the_inference(self) -> None:
        # The one id only negative assertions named.
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id": "fixture", "name": "F"}')
            self.assertIn("version-inference-blocked", {finding.id for finding in scan_mod(root).findings})

    def test_a_run_that_chooses_no_test_is_an_error(self) -> None:
        with mock.patch.object(run_partitioned, "select", return_value=[]), contextlib.redirect_stderr(io.StringIO()) as said, \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            run_partitioned.main(["--partition", "fast"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("no test chosen", said.getvalue())

    def test_a_shared_fixture_that_only_project_go_has_is_a_difference(self) -> None:
        with resolved_temp_dir() as root:
            for folder in ("fixtures/runtime-context", "fixtures/translation-conformance"):
                shutil.copytree(ROOT / folder, root / folder)
            with mock.patch.dict(os.environ, {"PROJECT_GO_FIXTURES": str(root)}):
                spec = importlib.util.spec_from_file_location("shared_fixtures_for_area9", ROOT / "tests" / "test_shared_fixtures.py")
                assert spec and spec.loader
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                for extra, passes in ((None, True), ("fixtures/runtime-context/theirs.json", False)):
                    if extra:
                        _write(root / extra, "{}")
                    result = unittest.TestResult()
                    module.SharedFixturesTest("test_shared_fixture_files_are_byte_identical").run(result)
                    self.assertEqual((result.testsRun, result.wasSuccessful()), (1, passes), result.failures)
                self.assertIn("only in Project Go: fixtures/runtime-context/theirs.json", result.failures[0][1])


if __name__ == "__main__":
    unittest.main()

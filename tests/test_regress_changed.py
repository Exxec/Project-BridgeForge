"""ROADMAP item 73 G2: `probe-group regress --changed-since COMMIT` reruns only what needs it."""
from __future__ import annotations

import ast
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import regress_changed
from bridgeforge.live.live_trust import shipped_hash
from bridgeforge.regress_changed import RegressChangedError, decide_workspaces, run_changed, select_workspaces
from tests.support import link_dir, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_regress import _workspace

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "bridgeforge"


def _imported_modules(path: Path) -> set[str]:
    """The bridgeforge modules `path` imports anywhere, as dotted names without the package."""
    package = list(path.relative_to(PACKAGE).parent.parts)
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom):
            continue
        base = (package[:len(package) - node.level + 1] if node.level else []) + (node.module or "").split(".")
        parts = [p for p in base if p and p != "bridgeforge"]
        if not node.level and not (node.module or "").startswith("bridgeforge"):
            continue
        for candidate in [parts, *([*parts, alias.name] for alias in node.names)]:
            if candidate and PACKAGE.joinpath(*candidate).with_suffix(".py").is_file():
                found.add(".".join(candidate))
    return found


def _record_pass(queue: Path, name: str, verdict: str = "PASS") -> None:
    """A run record whose hash matches the files shipped now (CURRENT)."""
    log = queue / name / "reports" / "live_runs.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"test_id": "T-1", "date": "2026-10-01", "verdict": verdict,
                               "shipped_sha256": shipped_hash(queue / name / "working"), "version": "1"}) + "\n", encoding="utf-8")


def _git_stub(paths: list[str]):
    def run(args: list[str], cwd: Path) -> str:
        return "\n".join(paths) if args[0] == "diff" else "" if args[0] == "ls-files" else "abc123\n"
    return run


def _rig(root: Path) -> Path:
    rig = root / "rig"
    (rig / "mods").mkdir(parents=True)
    core = root / "core_real"
    core.mkdir()
    link_dir(core, rig / "starsector-core")
    return rig


class ChangedPathTests(unittest.TestCase):
    def test_probe_and_harness_paths_are_recognised(self) -> None:
        hits = regress_changed.probe_or_harness_changes(["probe-mod/src/Probe.java", "docs/X.md", "bridgeforge/live/live_run.py", "bridgeforge/scan/scanner.py"])
        self.assertEqual(hits, ["probe-mod/src/Probe.java", "bridgeforge/live/live_run.py"])

    def test_a_file_that_only_plans_or_reports_is_not_the_harness(self) -> None:
        self.assertEqual(regress_changed.probe_or_harness_changes(sorted(regress_changed.NOT_HARNESS)), [])

    def test_every_registered_path_exists(self) -> None:
        for path in (*regress_changed.PROBE_HARNESS_PREFIXES, *regress_changed.NOT_HARNESS, *regress_changed.SHARED_CODE):
            with self.subTest(path=path):
                target = REPO_ROOT / path
                self.assertTrue(target.is_dir() if path.endswith("/") else target.is_file())
                # A shim left behind by a move holds no harness code: name the module it points at.
                self.assertFalse(path.endswith(".py") and len(target.read_text(encoding="utf-8").splitlines()) < 10)

    def test_every_module_a_harness_file_imports_is_decided_about(self) -> None:
        files = [path.relative_to(REPO_ROOT).as_posix() for path in PACKAGE.rglob("*.py")]
        harness = set(regress_changed.probe_or_harness_changes(files))
        self.assertGreater(len(harness), 60)
        imported = {f"bridgeforge/{name.replace('.', '/')}.py" for path in harness for name in _imported_modules(REPO_ROOT / path)}
        self.assertEqual(sorted(imported - harness - set(regress_changed.NOT_HARNESS)), sorted(regress_changed.SHARED_CODE))
        self.assertEqual(harness & set(regress_changed.SHARED_CODE), set())

    def test_the_digest_changes_with_a_harness_file_only(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("bridgeforge/live/a.py", "bridgeforge/live/pause.py", "bridgeforge/other.py"):
                _write(root / name, "one")
            first = regress_changed.harness_digest(root)
            for name in ("bridgeforge/live/pause.py", "bridgeforge/other.py", "bridgeforge/live/__pycache__/a.pyc"):
                _write(root / name, "two")
            self.assertEqual(regress_changed.harness_digest(root), first)
            _write(root / "bridgeforge/live/a.py", "two")
            self.assertNotEqual(regress_changed.harness_digest(root), first)

    def test_a_harness_file_moved_away_is_listed_under_its_old_name(self) -> None:
        with resolved_temp_dir() as root:
            def git(*args: str) -> str:
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=root, check=True,
                                      capture_output=True, text=True).stdout
            git("init", "-q")
            source = root / "bridgeforge" / "live" / "x.py"
            source.parent.mkdir(parents=True)
            source.write_text("value = 1\n" * 20, encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", "one")
            commit = git("rev-parse", "HEAD").strip()
            source.rename(root / "elsewhere.py")
            git("add", "-A")
            self.assertEqual(regress_changed.changed_paths(root, commit), ["bridgeforge/live/x.py", "elsewhere.py"])
            (root / "n\u00e9w.py").write_text("", encoding="utf-8")  # not yet added to git, and a name git would quote
            self.assertIn("n\u00e9w.py", regress_changed.changed_paths(root, commit))

    def test_an_option_like_commit_is_refused(self) -> None:
        with self.assertRaises(RegressChangedError):
            regress_changed.changed_paths(Path("."), "--output=x", _git_stub([]))

    def test_windows_separators_are_normalised(self) -> None:
        self.assertEqual(regress_changed.changed_paths(Path("."), "abc", _git_stub(["probe-mod\\a.java"])), ["probe-mod/a.java"])


class SelectionTests(unittest.TestCase):
    def test_only_a_workspace_with_changed_shipped_files_reruns_when_the_harness_is_unchanged(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "q"
            for name, mod in (("A", "mod_a"), ("B", "mod_b")):
                _workspace(queue, name, mod, "LIVE_VALIDATED")
                _record_pass(queue, name)
            (queue / "B" / "working" / "data" / "hulls" / "ship_data.csv").write_text("id,hints\nchanged,\n", encoding="utf-8")
            chosen = select_workspaces(queue, ["README.md"])
        self.assertEqual(list(chosen), ["B"])
        self.assertIn("STALE", chosen["B"])

    def test_every_validated_workspace_is_chosen_or_skipped_with_a_reason(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "q"
            for name in ("A", "B", "C"):
                _workspace(queue, name, f"mod_{name}", "LIVE_VALIDATED")
                _record_pass(queue, name)
            _write(queue / "B" / "working" / "data" / "hulls" / "ship_data.csv", "id,hints\nchanged,\n")
            summary = {"providers": {}}
            with mock.patch.object(regress_changed, "last_manifest_summary", lambda _queue, ws: summary if ws.name == "C" else None), \
                    mock.patch("bridgeforge.run_manifest.environment_drift", return_value=[]):
                chosen, skipped = decide_workspaces(queue, ["README.md"], rig=root / "rig")
            bare = decide_workspaces(queue, ["README.md"])[1]
        self.assertEqual((sorted(chosen), sorted(skipped)), (["B"], ["A", "C"]))
        self.assertIn("recorded no environment to compare", skipped["A"])
        self.assertIn("files and environment are unchanged", skipped["C"])
        self.assertIn("the environment was not compared", bare["C"])

    def test_a_change_to_the_live_run_module_alone_reruns_every_validated_workspace(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "q"
            for name, mod in (("A", "mod_a"), ("B", "mod_b")):
                _workspace(queue, name, mod, "LIVE_VALIDATED")
                _record_pass(queue, name)
            self.assertEqual(select_workspaces(queue, ["docs/RC8_BEHAVIOUR.md"]), {})
            chosen = select_workspaces(queue, ["bridgeforge/live/live_run.py"])
        self.assertEqual(sorted(chosen), ["A", "B"])
        self.assertIn("bridgeforge/live/live_run.py", chosen["A"])

    def test_a_probe_change_reruns_every_validated_workspace(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "q"
            for name, mod in (("A", "mod_a"), ("B", "mod_b")):
                _workspace(queue, name, mod, "LIVE_VALIDATED")
                _record_pass(queue, name)
            _workspace(queue, "C", "mod_c", "READY_FOR_LIVE_TEST")
            chosen = select_workspaces(queue, ["probe-mod/x.java"])
        self.assertEqual(sorted(chosen), ["A", "B"])
        self.assertIn("probe/harness", chosen["A"])


class RunChangedTests(unittest.TestCase):
    def _fixture(self, root: Path):
        queue = root / "q"
        for name, mod in (("A", "mod_a"), ("B", "mod_b")):
            _workspace(queue, name, mod, "LIVE_VALIDATED")
            _record_pass(queue, name)
        return queue, _rig(root)

    @staticmethod
    def _runner(verdicts: dict[str, str], seen: list):
        def runner(queue, rig, out, **kwargs):
            seen.append(kwargs["only"])
            return {"mode": "PROBE_GROUP_REGRESS", "date": "2026-10-14", "unplaced": [], "attention": [],
                    "groups": [{"group": 1, "live": {"verdict": "LIVE_DONE"}, "members": dict(verdicts)}]}
        return runner

    def test_a_probe_change_runs_all_and_prints_only_changed_verdicts(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig = self._fixture(root)
            seen: list = []
            out = root / "out.json"
            result = run_changed(queue, rig, out, "abc", repo_root=root, git=_git_stub(["probe-mod/p.java"]),
                                 runner=self._runner({"mod_a": "PASS", "mod_b": "FAIL"}, seen))
            written = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(seen, [["A", "B"]])
        self.assertEqual(sorted(written["archives"]), ["A", "B"])
        self.assertEqual(list(result["changed_verdicts"]), ["B"])
        self.assertEqual(written["archives"]["B"]["previous"], "PASS")
        self.assertTrue(written["archives"]["B"]["regression"])

    def test_nothing_changed_runs_nothing(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig = self._fixture(root)
            seen: list = []
            result = run_changed(queue, rig, root / "out.json", "abc", repo_root=root, git=_git_stub(["README.md"]),
                                 runner=self._runner({}, seen))
        self.assertEqual(seen, [])
        self.assertEqual(result["selected"], {})
        self.assertEqual(sorted(result["skipped"]), ["A", "B"])
        self.assertEqual(result["groups"], [])

    def test_a_regression_writes_a_hold_that_blocks_the_next_run_until_cleared(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig = self._fixture(root)
            git = _git_stub(["probe-mod/p.java"])
            result = run_changed(queue, rig, root / "out.json", "abc", repo_root=root, git=git,
                                 runner=self._runner({"mod_a": "PASS", "mod_b": "FAIL"}, []))
            self.assertTrue(Path(result["hold"]).is_file())
            with self.assertRaises(RegressChangedError):
                run_changed(queue, rig, root / "out2.json", "abc", repo_root=root, git=git, runner=self._runner({}, []))
            again = run_changed(queue, rig, root / "out3.json", "abc", repo_root=root, git=git, clear_hold=True,
                                runner=self._runner({"mod_a": "PASS", "mod_b": "PASS"}, []))
        self.assertNotIn("hold", again)
        self.assertEqual(again["changed_verdicts"], {})

    def test_a_clean_pass_writes_no_hold(self) -> None:
        with resolved_temp_dir() as root:
            queue, rig = self._fixture(root)
            result = run_changed(queue, rig, root / "out.json", "abc", repo_root=root, git=_git_stub(["probe-mod/p.java"]),
                                 runner=self._runner({"mod_a": "PASS", "mod_b": "PASS"}, []))
            self.assertFalse(regress_changed.hold_path(queue).exists())
        self.assertNotIn("hold", result)

    def test_a_rig_without_a_junction_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            queue, _ = self._fixture(root)
            plain = root / "plain-rig"
            (plain / "starsector-core").mkdir(parents=True)
            with self.assertRaises(RegressChangedError):
                run_changed(queue, plain, root / "out.json", "abc", repo_root=root, git=_git_stub([]), runner=mock.Mock())


if __name__ == "__main__":
    unittest.main()

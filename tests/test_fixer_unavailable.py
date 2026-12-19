"""ROADMAP-3 104.6: a jar fixer that cannot run fails loudly.

On 2026-12-19 this machine's `%TEMP%\\bridgeforge-helpers-exxec\\bytecode` and `bytecode-rewrite` were access-denied (100.17).
`revive --apply --approve jar-call-signature-changed` then applied no jar fix, printed nothing about it and exited 0 on six
workspaces: #311 had turned BytecodeUnavailable into FIXER_REFUSED, but revive made the refusal an agent packet ("escalation
run"), never printed its reason, and exited 0. `fix` ended in a traceback. These tests lock the helper folders the way Windows
did and drive the real path: scan, fixer, helper build."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode import helper_cache
from bridgeforge.cli import main
from tests.support import javac_path, resolved_temp_dir
from tests.test_jar_call_rewrites import MOD, NEW, OLD
from tests.test_jar_linkage import _compile, _jar

FINDING = "jar-call-signature-changed"


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class LockedHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    @contextlib.contextmanager
    def _locked(self):
        """A workspace whose jar makes the old call, a new core, and a temp folder whose bytecode helper folders cannot be made."""
        with resolved_temp_dir() as root:
            old_classes = _compile(self.javac, root / "oldbuild", OLD)
            _jar(_compile(self.javac, root / "newbuild", NEW), root / "new" / "starfarer.api.jar")
            workspace = root / "In operation" / "Mod"
            _jar(_compile(self.javac, root / "modbuild", MOD, classpath=old_classes), workspace / "working" / "jars" / "m.jar")
            (workspace / "working" / "mod_info.json").write_text(
                json.dumps({"id": "m", "name": "m", "version": "1", "jars": ["jars/m.jar"]}), encoding="utf-8")
            temp = root / "temp"
            temp.mkdir()
            with mock.patch.object(helper_cache.tempfile, "gettempdir", return_value=str(temp)):
                for kind in ("bytecode", "bytecode-rewrite"):  # a file where the folder goes: mkdir fails, as access-denied did
                    (helper_cache.helper_cache_root() / kind).write_text("", encoding="utf-8")
                yield workspace, root / "new"

    def test_revive_reports_the_fixer_that_could_not_run_and_exits_1(self) -> None:
        with self._locked() as (workspace, core):
            jar = workspace / "working" / "jars" / "m.jar"
            raw = jar.read_bytes()
            code, out, err = _run("revive", str(workspace), "--apply", "--approve", FINDING, "--vanilla-core", str(core))
            unchanged = jar.read_bytes() == raw
            result = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 1, err)
        self.assertTrue(unchanged)
        self.assertIn(f"{FINDING} could not run", err)
        self.assertIn("helper folder", err)  # the reason, not just the fact
        self.assertIn("## Fixers that could not run (1)", out)
        self.assertEqual([(f["finding"], f["state"], f["fails_run"]) for f in result["fixers_not_run"]], [(FINDING, "FIXER_REFUSED", True)])
        packet = next(p for p in result["packets"] if p["finding"] == FINDING)
        self.assertEqual(packet["kind"], "owner")  # nothing for an agent to port: the tool must be made to run
        blocking = next(line for line in out.split("## Blocking UNATTENDED_DONE", 1)[1].splitlines() if line.startswith(f"- {FINDING}:"))
        self.assertIn("the fixer could not run (Could not make the helper folder", blocking)  # not "approve" or "escalation run"

    def test_a_dry_run_or_an_unapproved_fixer_reports_it_but_exits_0(self) -> None:
        # Owner 2026-12-19 ("Yes"): exit 1 only when revive applies (--apply) and the fixer would have run.
        for argv in (("--approve", FINDING), ("--apply",)):
            with self.subTest(argv=argv), self._locked() as (workspace, core):
                code, out, err = _run("revive", str(workspace), *argv, "--vanilla-core", str(core))
                result = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
            self.assertEqual(code, 0, err)
            self.assertIn("## Fixers that could not run (1)", out)
            self.assertEqual([(f["finding"], f["fails_run"]) for f in result["fixers_not_run"]], [(FINDING, False)])
            self.assertIn(f"{FINDING} could not run", err)
            self.assertIn("does not fail this run", err)

    def test_fix_reports_the_fixer_that_could_not_run_instead_of_a_traceback(self) -> None:
        with self._locked() as (workspace, core):
            code, _, err = _run("fix", str(workspace / "working"), "--finding", FINDING, "--vanilla-core", str(core), "--apply")
        self.assertEqual(code, 2)
        self.assertIn(f"{FINDING} could not run", err)
        self.assertIn("helper folder", err)


class ApprovedRebuildTests(unittest.TestCase):
    def test_an_approved_rebuild_whose_tool_cannot_run_is_refused_with_its_cause(self) -> None:
        # src-to-jar caught only SrcToJarError and OSError, relink and port-interfaces nothing: a crashed revive.
        from bridgeforge.bytecode.bytecode import BytecodeUnavailable
        from bridgeforge.revive_jars import TOOL_UNAVAILABLE, approved_rebuilds

        findings = [{"id": f} for f in ("jar-source-not-rebuilt", "jar-linkage-unresolved", "jar-interface-method-missing")]
        down = BytecodeUnavailable("helper locked")
        with resolved_temp_dir() as root:
            (root / "working" / "jars").mkdir(parents=True)
            (root / "working" / "jars" / "m.jar").write_bytes(b"PK")
            (root / "working" / "mod_info.json").write_text('{"id": "m", "jars": ["jars/m.jar"]}', encoding="utf-8")
            with mock.patch("bridgeforge.bytecode.src_to_jar.src_to_jar", side_effect=down), \
                    mock.patch("bridgeforge.bytecode.jar_batch.relink_workspace", side_effect=down), \
                    mock.patch("bridgeforge.bytecode.jar_batch.port_interfaces", side_effect=down):
                steps, after, refused = approved_rebuilds(root, findings, approved={f["id"] for f in findings}, apply=True,
                                                          vanilla_core=root, reference_core=None, libs=None, rescan=list)
        self.assertEqual((steps, after), ([], findings))
        self.assertEqual([(r["finding"], r["cause"], r["fails_run"]) for r in refused],
                         [(f["id"], TOOL_UNAVAILABLE, True) for f in findings])  # approved and applied: each fails the run
        self.assertTrue(all("helper locked" in r["reason"] for r in refused))


class HelperMarkerTests(unittest.TestCase):
    def test_a_helper_whose_marker_cannot_be_read_is_unavailable_not_a_permission_error(self) -> None:
        # Python before 3.14 raises PermissionError from is_file() inside an access-denied folder; it must not escape the fixer.
        from bridgeforge.bytecode import bytecode
        from bridgeforge.bytecode.bytecode import BytecodeUnavailable

        real = Path.is_file

        def is_file(path: Path) -> bool:
            if path.suffix == ".class":
                raise PermissionError(5, "Access is denied", str(path))
            return real(path)

        for build in (bytecode._helper, bytecode._rewrite_helper):
            with self.subTest(helper=build.__name__), mock.patch.object(Path, "is_file", is_file), \
                    self.assertRaisesRegex(BytecodeUnavailable, "Access is denied"):
                build()


if __name__ == "__main__":
    unittest.main()

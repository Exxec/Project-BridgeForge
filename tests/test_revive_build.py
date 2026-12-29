"""ROADMAP-3 item 96.11: revive runs obf-relink for calls into game internals the target renamed, named per run only.

Every RC10 break (Station Augments, Wide Horizons, CTB) was relinked by hand outside revive (100.8). The cores and the mod
come from `test_obf_relink`'s fixture: the new core renames a class and its members but keeps their code.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode.bytecode import BytecodeUnavailable
from bridgeforge.bytecode.java_toolchain import find_jdk
from bridgeforge.revive import _try_fixers, render, revive
from bridgeforge.revive_build import exact_core_for, internal_breaks, linked_core
from tests.support import resolved_temp_dir, stub_core
from tests import test_obf_relink
from tests.test_revive_target_92 import _core


class ReviveObfRelinkTests(unittest.TestCase):
    _compile = test_obf_relink.ObfRelinkTests.__dict__["_compile"]
    _jar = test_obf_relink.ObfRelinkTests.__dict__["_jar"]
    _build = test_obf_relink.ObfRelinkTests.__dict__["_build"]

    @classmethod
    def setUpClass(cls) -> None:
        cls.jdk = find_jdk()
        if cls.jdk is None or not cls.jdk.jar.is_file() or not cls.jdk.java.is_file():
            raise unittest.SkipTest("needs a JDK with javac, java and jar")
        cls._built = Path(tempfile.mkdtemp(prefix="bf-revive-obf-")).resolve()
        cls._build(cls._built)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._built, ignore_errors=True)

    def _setup(self, root: Path, source: str = "ws-chain") -> dict[str, Path]:
        for name in ("old-core", "new-core"):
            shutil.copytree(self._built / name, root / name)
            stub_core(root / name)
        workspace = root / "In operation" / "Mod"
        shutil.copytree(self._built / source, workspace)
        return {"old": root / "old-core", "new": root / "new-core", "ws": workspace, "jar": workspace / "working" / "jars" / "mod.jar"}

    def _run_main(self, core: Path, jar: Path) -> str:
        done = subprocess.run([str(self.jdk.java), "-cp", f"{core / 'starfarer_obf.jar'}{os.pathsep}{jar}", "mod.M"],
                              capture_output=True, text=True, check=False)
        return done.stdout.strip() or done.stderr.strip()

    def test_named_obf_relink_relinks_the_jar_and_it_runs_on_the_new_core(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            before = self._run_main(paths["old"], paths["jar"])
            result = revive(paths["ws"], vanilla_core=paths["new"], relink_from=paths["old"], approve=["obf-relink"], apply=True)
            after = self._run_main(paths["new"], paths["jar"])
            report = (paths["ws"] / "reports" / "revive" / "REVIVE.md").read_text(encoding="utf-8")
            backups = list((paths["ws"] / "scratch").rglob("mod.jar.before"))
        self.assertEqual(before, "101 201")
        self.assertEqual(after, before)
        self.assertEqual(result["obf_relink"]["state"], "APPLIED")
        self.assertIn({"finding": "jar-linkage-unresolved", "files": ["jars/mod.jar"], "why": "approved (obf-relink, REVIEW: live-test)"},
                      result["applied"])
        self.assertEqual(len(backups), 1)
        self.assertIn("## Renamed game internals: obf-relink APPLIED", report)
        self.assertNotIn("jar-linkage-unresolved", [p["finding"] for p in result["packets"]])  # the rescan sees the relinked jar

    def test_a_standing_approval_only_reports_the_plan(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            (paths["ws"].parent / "AUTOMATION_POLICY.json").write_text(
                json.dumps({"approved_fixers": {"obf-relink": "standing", "jar-linkage-unresolved": "relink, standing"}}), encoding="utf-8")
            raw = paths["jar"].read_bytes()
            result = revive(paths["ws"], vanilla_core=paths["new"], relink_from=paths["old"], apply=True)
            unchanged = paths["jar"].read_bytes() == raw
        self.assertTrue(unchanged)
        self.assertEqual(result["obf_relink"]["state"], "AWAITING_APPROVAL")
        self.assertEqual([(row["jar"], row["status"]) for row in result["obf_relink"]["jars"]], [("mod.jar", "READY")])
        self.assertIn("--approve obf-relink", render(result))

    def test_a_dry_run_changes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            raw = paths["jar"].read_bytes()
            result = revive(paths["ws"], vanilla_core=paths["new"], relink_from=paths["old"], approve=["obf-relink"])
            unchanged = paths["jar"].read_bytes() == raw
        self.assertTrue(unchanged)
        self.assertEqual(result["obf_relink"]["state"], "READY_NOT_APPLIED")

    def test_without_the_linked_core_nothing_is_guessed(self) -> None:
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            raw = paths["jar"].read_bytes()
            result = revive(paths["ws"], vanilla_core=paths["new"], approve=["obf-relink"], apply=True)
            unchanged = paths["jar"].read_bytes() == raw
        self.assertTrue(unchanged)
        self.assertEqual(result["obf_relink"]["state"], "NO_OLD_CORE")
        self.assertIn("--relink-from", result["obf_relink"]["reason"])

    def test_the_build_stamp_waits_for_the_relink(self) -> None:
        # A stamped RC10 label on jars that still name RC9's internals would hide the build the next run must relink from.
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            info_path = paths["ws"] / "working" / "mod_info.json"
            info_path.write_text(json.dumps({**json.loads(info_path.read_text(encoding="utf-8")), "gameVersion": "0.98a-RC7"}), encoding="utf-8")
            waiting = revive(paths["ws"], target="0.98a-RC8", vanilla_core=paths["new"], relink_from=paths["old"],
                             approve=["mod-info-game-version-inexact"], apply=True)
            declared_while_waiting = json.loads(info_path.read_text(encoding="utf-8"))["gameVersion"]
            done = revive(paths["ws"], target="0.98a-RC8", vanilla_core=paths["new"], relink_from=paths["old"],
                          approve=["mod-info-game-version-inexact", "obf-relink"], apply=True)
            declared_after = json.loads(info_path.read_text(encoding="utf-8"))["gameVersion"]
        self.assertEqual((waiting["build_stamp"]["state"], declared_while_waiting), ("HELD", "0.98a-RC7"))
        self.assertIn("relink first", render(waiting))
        self.assertEqual((done["obf_relink"]["state"], done["build_stamp"]["state"], declared_after), ("APPLIED", "APPLIED", "0.98a-RC8"))

    def test_an_other_base_game_version_fix_waits_for_the_relink_too(self) -> None:
        # Owner 2026-12-19 (96.11 question 3): the fixer that writes another base version (0.97a -> the target) ran in revive's
        # rounds, before the relink, so the jars got the target label while still naming the old build's internals.
        with resolved_temp_dir() as root:
            paths = self._setup(root)
            info_path = paths["ws"] / "working" / "mod_info.json"
            info_path.write_text(json.dumps({**json.loads(info_path.read_text(encoding="utf-8")), "gameVersion": "0.97a-RC11"}), encoding="utf-8")
            waiting = revive(paths["ws"], target="0.98a-RC8", vanilla_core=paths["new"], relink_from=paths["old"],
                             approve=["mod-info-game-version-inexact"], apply=True)
            declared_while_waiting = json.loads(info_path.read_text(encoding="utf-8"))["gameVersion"]
            done = revive(paths["ws"], target="0.98a-RC8", vanilla_core=paths["new"], relink_from=paths["old"],
                          approve=["mod-info-game-version-inexact", "obf-relink"], apply=True)
            declared_after = json.loads(info_path.read_text(encoding="utf-8"))["gameVersion"]
        self.assertEqual(declared_while_waiting, "0.97a-RC11")
        self.assertEqual(waiting["build_stamp"]["state"], "HELD")
        self.assertEqual(waiting["status"], "ESCALATED")
        self.assertEqual(done["obf_relink"]["state"], "APPLIED")
        self.assertEqual(declared_after, "0.98a-RC8")
        self.assertIn("mod-info-game-version-inexact", [a["finding"] for a in done["applied"]])

    def test_a_partial_relink_keeps_the_stamp_held(self) -> None:
        # Review of 96.11: one jar relinked while another stays REFUSED (an ambiguous or partial match) is not done.
        with resolved_temp_dir() as root:
            paths = self._setup(root, "ws")
            info_path = paths["ws"] / "working" / "mod_info.json"
            info_path.write_text(json.dumps({**json.loads(info_path.read_text(encoding="utf-8")), "gameVersion": "0.98a-RC7"}), encoding="utf-8")
            result = revive(paths["ws"], target="0.98a-RC8", vanilla_core=paths["new"], relink_from=paths["old"],
                            approve=["mod-info-game-version-inexact", "obf-relink"], apply=True)
            declared = json.loads(info_path.read_text(encoding="utf-8"))["gameVersion"]
        self.assertEqual((result["obf_relink"]["state"], result["obf_relink"]["changed_jars"]), ("PARTIAL", ["mod.jar"]))
        self.assertEqual((result["build_stamp"]["state"], declared), ("HELD", "0.98a-RC7"))


class LinkedCoreTests(unittest.TestCase):
    def test_the_linked_core_is_the_exact_declared_build_not_the_newest_of_its_base(self) -> None:
        with resolved_temp_dir() as root:
            installs = root / "Games"
            target = _core(installs / "Starsector-0.98.5a-RC10", "0.98.5a-RC10")
            rc9 = _core(installs / "Starsector-0.98.5a-RC9", "0.98.5a-RC9")
            rc7 = _core(installs / "Starsector-0.98.5a-RC7", "0.98.5a-RC7")
            self.assertEqual(linked_core("0.98.5a-RC7", target), rc7)
            self.assertEqual(linked_core("0.98.5a-RC9", target), rc9)
            self.assertIsNone(linked_core("0.98.5a-RC8", target))  # same base, no such build: never the newest
            self.assertIsNone(linked_core("0.98.5a-RC10", target))  # the target itself is not an old core
            self.assertEqual(linked_core("0.98.5a-RC10", target, explicit=rc9), rc9)
            self.assertIsNone(exact_core_for(None, [installs]))

    def test_only_a_linkage_finding_naming_a_game_internal_asks_for_a_plan(self) -> None:
        findings = [{"id": "jar-linkage-unresolved", "file": "jars/a.jar!A.class", "evidence": ["com.fs.starfarer.combat.ai.C.x()Z"]},
                    {"id": "jar-linkage-unresolved", "file": "jars/a.jar!B.class",
                     "evidence": ["com.fs.starfarer.api.ui.Tip.table(F)V (RC8: (F)Ljava/lang/Object;)"]},
                    {"id": "jar-interface-method-missing", "file": "jars/a.jar!C.class", "evidence": ["com.fs.starfarer.combat.D.y()V"]}]
        self.assertEqual(internal_breaks(findings), ["jars/a.jar!A.class"])


class FixerCrashTests(unittest.TestCase):
    def test_a_bytecode_helper_that_cannot_build_is_a_refusal_not_a_crash(self) -> None:
        # The Vayra's Sector rerun (2026-12-19) ended in a traceback with no REVIVE.json when javac could not write the helper.
        finding = {"id": "jar-call-signature-changed", "classification": "REVIEW", "file": "jars/m.jar!A.class", "evidence": []}
        with resolved_temp_dir() as root, mock.patch("bridgeforge.revive.compute_fix", side_effect=BytecodeUnavailable("no helper")):
            applied, pending = _try_fixers(root, [finding], target="0.98.5a-RC10", vanilla_core=root, approved={finding["id"]}, apply=True)
        self.assertEqual(applied, [])
        self.assertEqual([(p["finding"], p["state"], p["reason"]) for p in pending], [(finding["id"], "FIXER_REFUSED", "no helper")])


if __name__ == "__main__":
    unittest.main()

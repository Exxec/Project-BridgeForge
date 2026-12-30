"""ROADMAP-3 98.23 (i): revive finds the rig's libraries when the queue's rig is not named `_rig`, and `--providers` reaches the scan."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import revive as revive_module
from bridgeforge.bytecode.jar_patch import patch_jar_classes
from bridgeforge.done_audit import done_audit
from bridgeforge.escalation.escalation import load_packet, run_packet, verify
from bridgeforge.escalation.escalation_review import review_sheet
from bridgeforge.rig.queue_rig import queue_rig_mods
from tests.support import link_dir, resolved_temp_dir
from tests.test_revive import AGENT_FIX, AGENT_PACKET, SETTINGS, _addon_with_missing_content, _agent


def _rig(queue: Path, name: str, core: Path) -> Path:
    core.mkdir(parents=True, exist_ok=True)
    (queue / name / "mods").mkdir(parents=True)
    link_dir(core, queue / name / "starsector-core")
    return queue / name / "mods"


class QueueRigModsTests(unittest.TestCase):
    def test_a_rig_named_rig_wins_unless_another_one_is_on_the_core(self) -> None:
        # 104.71: Test1's `_rig` is on RC8, and the base mods of what is checked against RC10 are in the RC10 rig.
        with resolved_temp_dir() as root:
            first = _rig(root / "q", "_rig", root / "old")
            second = _rig(root / "q", "_rig-0985a", root / "new")
            self.assertEqual(queue_rig_mods(root / "q", root / "new"), second)
            self.assertEqual(queue_rig_mods(root / "q", root / "old"), first)
            self.assertEqual(queue_rig_mods(root / "q", root / "third"), first)
            self.assertEqual(queue_rig_mods(root / "q"), first)

    def test_a_rig_named_rig_on_the_core_comes_before_another_on_it(self) -> None:
        with resolved_temp_dir() as root:
            first = _rig(root / "q", "_rig", root / "new")
            _rig(root / "q", "_rig-0985a", root / "new")
            self.assertEqual(queue_rig_mods(root / "q", root / "new"), first)

    def test_the_rig_on_the_scanned_core_is_chosen_and_another_builds_rig_never_is(self) -> None:
        with resolved_temp_dir() as root:
            _rig(root / "q", "_rig-0985a", root / "other")
            wanted = _rig(root / "q", "_rig-genes", root / "new")
            self.assertEqual(queue_rig_mods(root / "q", root / "new"), wanted)
            self.assertIsNone(queue_rig_mods(root / "q", root / "third"))
            self.assertIsNone(queue_rig_mods(root / "q"))

    def test_the_only_rig_counts_whatever_its_core(self) -> None:
        with resolved_temp_dir() as root:
            only = _rig(root / "q", "_rig-0985a", root / "new")
            self.assertEqual(queue_rig_mods(root / "q", root / "installed-elsewhere"), only)
            self.assertEqual(queue_rig_mods(root / "q"), only)

    def test_a_queue_without_a_rig_has_none(self) -> None:
        with resolved_temp_dir() as root:
            (root / "_rig-notes").mkdir()
            self.assertIsNone(queue_rig_mods(root, root))


class ReviveProvidersTests(unittest.TestCase):
    def test_the_scan_looks_in_that_rig_and_in_the_folders_named_with_providers(self) -> None:
        with resolved_temp_dir() as root:
            mods = _rig(root / "q", "_rig-0985a", root / "new")
            extra = root / "extra-mods"
            extra.mkdir()
            working = root / "q" / "Mod" / "working"
            working.mkdir(parents=True)
            (working / "mod_info.json").write_text('{"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a"}', encoding="utf-8")
            seen: list = []

            def scan_mod(*_args, provider_roots=None, **_kwargs):
                seen.append(provider_roots)
                return mock.Mock(findings=[])

            with mock.patch("bridgeforge.scan.scanner.scan_mod", scan_mod):
                revive_module.revive(root / "q" / "Mod", providers=[extra], write=False)
            self.assertTrue(seen)
            for roots in seen:
                self.assertIn(mods, roots)
                self.assertIn(extra, roots)

    def test_a_correct_agent_fix_passes_with_the_library_wherever_revive_found_it(self) -> None:
        for where in ("--providers", "_rig-0985a", "_rig"):
            with self.subTest(where), resolved_temp_dir() as root:
                workspace, core = _addon_with_missing_content(root)
                working, provider = workspace / "working", workspace.parent / "OldProvider"
                library = root / "extra" if where == "--providers" else workspace.parent / where / "mods"
                library.mkdir(parents=True)
                if where != "--providers":
                    link_dir(core, workspace.parent / where / "starsector-core")
                (provider / "working").rename(library / "OldProvider")
                provider.rmdir()
                info = json.loads((working / "mod_info.json").read_text(encoding="utf-8"))
                (working / "mod_info.json").write_text(json.dumps({**info, "dependencies": [{"id": "oldprov", "name": "Old"}]}), encoding="utf-8")
                (working / SETTINGS).parent.mkdir(parents=True)
                (working / SETTINGS).write_text('{\n  "colors": [255,,0],\n  "x": 1\n}\n', encoding="utf-8")
                revive_module.revive(workspace, vanilla_core=core, providers=[library] if where == "--providers" else None)
                untouched = verify(load_packet(workspace, AGENT_PACKET), working)
                result = run_packet(workspace, AGENT_PACKET, _agent(root, AGENT_FIX), retries=0)
                gates = [r["gate"] for r in review_sheet(workspace, write=False)["reviews"]]
                self.assertEqual(untouched["new_findings"], [])
                self.assertEqual(result["outcome"], "VERIFIED", result["attempts"][-1]["reasons"])
                self.assertEqual([c["status"] for g in gates for c in g["checks"] if c["check"] in ("verifier", "no-new-findings")], ["PASS", "PASS"])

    def test_the_audit_and_the_jar_patcher_use_the_same_rig(self) -> None:
        with resolved_temp_dir() as root:
            mods = _rig(root / "q", "_rig-0985a", root / "new")
            (root / "Done" / "Mod").mkdir(parents=True)
            with mock.patch("bridgeforge.done_audit.audit_one", return_value={"mod": "Mod", "status": "CLEAN", "findings": []}) as audited:
                done_audit(root / "Done", root / "q", root / "new", quiet=True)
            self.assertIn(mods, audited.call_args.args[3])

            workspace = root / "q" / "Mod"
            (workspace / "working" / "jars").mkdir(parents=True)
            (workspace / "working" / "jars" / "m.jar").write_bytes(b"")
            (root / "A.java").write_text("class A {}", encoding="utf-8")
            with mock.patch("bridgeforge.bytecode.jar_patch.find_jdk"), \
                    mock.patch("bridgeforge.bytecode.jar_patch.assemble_classpath", side_effect=LookupError) as classpath, \
                    self.assertRaises(LookupError):
                patch_jar_classes(workspace, "jars/m.jar", [root / "A.java"], vanilla_core=root / "new")
            self.assertIn(mods, classpath.call_args.args[2])


if __name__ == "__main__":
    unittest.main()

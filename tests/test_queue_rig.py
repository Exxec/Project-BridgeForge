"""ROADMAP-3 98.23 (i): revive finds the rig's libraries when the queue's rig is not named `_rig`, and `--providers` reaches the scan."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import revive as revive_module
from bridgeforge.rig.queue_rig import queue_rig_mods
from tests.support import link_dir, resolved_temp_dir


def _rig(queue: Path, name: str, core: Path) -> Path:
    core.mkdir(parents=True, exist_ok=True)
    (queue / name / "mods").mkdir(parents=True)
    link_dir(core, queue / name / "starsector-core")
    return queue / name / "mods"


class QueueRigModsTests(unittest.TestCase):
    def test_a_rig_named_rig_wins_over_the_others(self) -> None:
        with resolved_temp_dir() as root:
            first = _rig(root / "q", "_rig", root / "old")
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


if __name__ == "__main__":
    unittest.main()

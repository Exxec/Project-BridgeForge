"""ROADMAP 70 H1.1/H1.2: atomic writes and guarded deletes."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from bridgeforge import safeio
from bridgeforge.safeio import UnsafePathError, WriteVerificationError, append_child_output, atomic_write_bytes, atomic_write_json, atomic_write_text, safe_rmtree, safe_unlink, verify_removed, verify_written
from tests.support import link_dir, resolved_temp_dir


class AtomicWriteTests(unittest.TestCase):
    def test_a_write_replaces_the_file_and_leaves_no_temp_file(self) -> None:
        with resolved_temp_dir() as root:
            target = root / "sub" / "state.json"
            atomic_write_text(target, "old", newline="")
            atomic_write_text(target, "new", newline="")
            self.assertEqual(target.read_text(encoding="utf-8"), "new")
            self.assertEqual([p.name for p in target.parent.iterdir()], ["state.json"])

    def test_a_failed_swap_keeps_the_old_file_and_removes_the_temp_file(self) -> None:
        with resolved_temp_dir() as root:
            target = root / "state.json"
            atomic_write_text(target, "old", newline="")
            with mock.patch.object(safeio.os, "replace", side_effect=OSError("disk gone")):
                with self.assertRaises(OSError):
                    atomic_write_text(target, "new", newline="")
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertEqual([p.name for p in root.iterdir()], ["state.json"])

    def test_json_round_trips_with_unicode(self) -> None:
        with resolved_temp_dir() as root:
            atomic_write_json(root / "a.json", {"name": "Zörg", "n": [1, 2]})
            self.assertEqual(json.loads((root / "a.json").read_text(encoding="utf-8")), {"name": "Zörg", "n": [1, 2]})

    def test_missing_folders_are_made_and_the_path_is_given_back(self) -> None:
        with resolved_temp_dir() as root:
            target = root / "a" / "b" / "c.bin"
            self.assertEqual(atomic_write_bytes(target, b"x"), target)

    def test_json_is_readable_and_the_same_on_every_system(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(atomic_write_json(root / "a.json", {"n": "Zö"}).read_bytes(), '{\n  "n": "Zö"\n}\n'.encode())
            self.assertEqual(atomic_write_json(root / "b.json", {"n": "Zö"}, indent=None, ensure_ascii=True).read_bytes(), b'{"n": "Z\\u00f6"}\n')

    def test_line_ends_are_kept_as_given_or_the_systems_own(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(safeio.os, "linesep", "\r\n"):
            self.assertEqual(atomic_write_text(root / "given.txt", "a\nb\r\n", newline="").read_bytes(), b"a\nb\r\n")
            self.assertEqual(atomic_write_text(root / "own.txt", "a\nb\r\n").read_bytes(), b"a\r\nb\r\n")


class VerifiedTests(unittest.TestCase):
    """What the callers rely on before they give up a backup (BUGS.md FIX-001)."""

    def test_a_write_that_did_not_land_is_told(self) -> None:
        with resolved_temp_dir() as root:
            (root / "a").write_bytes(b"planned")
            verify_written(root / "a", b"planned")
            with self.assertRaisesRegex(WriteVerificationError, "holds 7 bytes, not the 5 planned"):
                verify_written(root / "a", b"other")
            with self.assertRaisesRegex(WriteVerificationError, "missing after the write"):
                verify_written(root / "gone", b"")

    def test_a_removal_that_did_not_happen_is_told(self) -> None:
        with resolved_temp_dir() as root:
            verify_removed(root / "gone")
            (root / "a").write_bytes(b"x")
            with self.assertRaisesRegex(WriteVerificationError, "still there"):
                verify_removed(root / "a")

    def test_a_childs_output_is_added_never_replaced(self) -> None:
        with resolved_temp_dir() as root:
            for said in (b"one\n", b"two\n"):
                with append_child_output(root / "log.txt") as log:
                    log.write(said)
            self.assertEqual((root / "log.txt").read_bytes(), b"one\ntwo\n")


class GuardedDeleteTests(unittest.TestCase):
    def test_a_folder_inside_a_root_is_removed_and_the_root_survives(self) -> None:
        with resolved_temp_dir() as root:
            scratch = root / "scratch"
            (scratch / "a" / "b").mkdir(parents=True)
            (scratch / "a" / "b" / "f.txt").write_text("x", encoding="utf-8")
            self.assertTrue(safe_rmtree(scratch / "a", [scratch]))
            self.assertTrue(scratch.is_dir())
            self.assertFalse((scratch / "a").exists())
            self.assertFalse(safe_rmtree(scratch / "a", [scratch]))  # already gone
            with self.assertRaises(FileNotFoundError):
                safe_rmtree(scratch / "a", [scratch], missing_ok=False)

    def test_outside_the_roots_and_the_root_itself_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            allowed, other = root / "allowed", root / "other"
            allowed.mkdir()
            other.mkdir()
            (other / "keep.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(UnsafePathError):
                safe_rmtree(other, [allowed])
            with self.assertRaises(UnsafePathError):
                safe_rmtree(allowed, [allowed])
            with self.assertRaises(UnsafePathError):
                safe_unlink(other / "keep.txt", [allowed])
            with self.assertRaises(UnsafePathError):
                safe_rmtree(root / "allowed" / ".." / "other", [allowed])  # a '..' escape
            with self.assertRaises(UnsafePathError):
                safe_rmtree(other, [])
            self.assertTrue((other / "keep.txt").is_file())

    def test_a_link_to_the_outside_is_removed_as_a_link_and_the_target_is_never_entered(self) -> None:
        """Deleting through a rig's starsector-core junction would delete the real game install."""
        with resolved_temp_dir() as root:
            real, rig = root / "real_install", root / "rig"
            real.mkdir()
            (real / "game.jar").write_text("x", encoding="utf-8")
            rig.mkdir()
            link_dir(real, rig / "starsector-core")
            (rig / "mods").mkdir()
            self.assertTrue(safe_rmtree(rig / "starsector-core", [rig]))  # the link goes
            self.assertTrue((real / "game.jar").is_file())
            link_dir(real, rig / "mods" / "inner_link")
            self.assertTrue(safe_rmtree(rig / "mods", [rig]))  # a link inside a tree is removed, not followed
            self.assertTrue((real / "game.jar").is_file())
            self.assertFalse((rig / "mods").exists())

    def test_safe_unlink_removes_a_file_and_refuses_a_folder(self) -> None:
        with resolved_temp_dir() as root:
            (root / "d").mkdir()
            (root / "f.txt").write_text("x", encoding="utf-8")
            self.assertTrue(safe_unlink(root / "f.txt", [root]))
            self.assertFalse(safe_unlink(root / "f.txt", [root]))
            with self.assertRaises(UnsafePathError):
                safe_unlink(root / "d", [root])
            self.assertTrue(os.path.isdir(root / "d"))
            with self.assertRaises(FileNotFoundError):
                safe_unlink(root / "f.txt", [root], missing_ok=False)

    def test_a_file_is_not_a_tree(self) -> None:
        with resolved_temp_dir() as root:
            (root / "f.txt").write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(UnsafePathError, "use safe_unlink"):
                safe_rmtree(root / "f.txt", [root])
            self.assertTrue((root / "f.txt").is_file())

    def test_nothing_behind_a_link_out_of_the_root_is_deleted(self) -> None:
        """`rig/starsector-core/...` is written inside the rig and lies in the real install."""
        with resolved_temp_dir() as root:
            real, rig = root / "real_install", root / "rig"
            (real / "data").mkdir(parents=True)
            (real / "data" / "game.csv").write_text("x", encoding="utf-8")
            rig.mkdir()
            link_dir(real, rig / "starsector-core")
            for delete, what in ((safe_rmtree, "data"), (safe_unlink, "data/game.csv")):
                with self.subTest(what), self.assertRaisesRegex(UnsafePathError, "a link out of them"):
                    delete(rig / "starsector-core" / what, [rig])
            self.assertTrue((real / "data" / "game.csv").is_file())

    def test_a_path_or_a_link_outside_the_root_is_refused_though_it_leads_inside(self) -> None:
        with resolved_temp_dir() as root:
            allowed = root / "allowed"
            (allowed / "sub").mkdir(parents=True)
            (allowed / "sub" / "f.txt").write_text("x", encoding="utf-8")
            link_dir(allowed / "sub", root / "way_in")
            for delete, what in ((safe_unlink, root / "way_in" / "f.txt"), (safe_unlink, root / "way_in"), (safe_rmtree, root / "way_in")):
                with self.subTest(what=what.name, by=delete.__name__), self.assertRaisesRegex(UnsafePathError, "is outside the allowed roots"):
                    delete(what, [allowed])
            self.assertTrue((root / "way_in" / "f.txt").is_file())

    def test_a_link_goes_as_a_link_unless_it_is_the_root_itself(self) -> None:
        with resolved_temp_dir() as root:
            real, rig = root / "real", root / "rig"
            real.mkdir()
            rig.mkdir()
            (real / "keep.txt").write_text("x", encoding="utf-8")
            link_dir(real, rig / "link")
            for delete in (safe_unlink, safe_rmtree):
                with self.subTest(delete.__name__), self.assertRaises(UnsafePathError):
                    delete(rig / "link", [rig / "link"])
            self.assertTrue(safe_unlink(rig / "link", [rig]))
            self.assertFalse((rig / "link").exists())
            self.assertTrue((real / "keep.txt").is_file())

    def test_a_root_that_is_reached_through_a_link_still_counts(self) -> None:
        with resolved_temp_dir() as root:
            real = root / "real"
            (real / "old").mkdir(parents=True)
            link_dir(real, root / "short")
            self.assertTrue(safe_rmtree(root / "short" / "old", [root / "short"]))
            self.assertTrue(real.is_dir())

    def test_a_refusal_says_why(self) -> None:
        with resolved_temp_dir() as root:
            (root / "d").mkdir()
            with self.assertRaisesRegex(UnsafePathError, "no allowed roots were given"):
                safe_rmtree(root / "d", [])



class HeldFileTests(unittest.TestCase):
    """A file another program holds for a moment (WinError 32, three suite runs of 2026-12-28)."""

    def _write(self, refusals: int) -> tuple[bool, list[str], int]:
        real, calls = safeio.os.replace, []

        def held(source, target):
            calls.append(target)
            if len(calls) <= refusals:
                raise PermissionError(13, "held by another process")
            return real(source, target)

        with resolved_temp_dir() as root, mock.patch.object(safeio.os, "replace", held), mock.patch.object(safeio.time, "sleep"):
            (root / "a.txt").write_text("old", encoding="utf-8")
            try:
                safeio.atomic_write_text(root / "a.txt", "new")
            except PermissionError:
                pass
            return (root / "a.txt").read_text(encoding="utf-8") == "new", sorted(p.name for p in root.iterdir()), len(calls)

    def test_a_file_held_for_a_moment_is_written(self) -> None:
        self.assertEqual((True, ["a.txt"], 3), self._write(refusals=2))

    def test_a_file_that_stays_held_raises_and_leaves_the_old_one(self) -> None:
        self.assertEqual((False, ["a.txt"], len(safeio.REPLACE_WAITS) + 1), self._write(refusals=99))


if __name__ == "__main__":
    unittest.main()

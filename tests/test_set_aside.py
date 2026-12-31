"""`set-aside`: other people's mods in Done/ go to Done/_not-ours/ (owner 2026-12-31)."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import set_aside as sa
from bridgeforge.cli import main
from tests.support import link_dir, resolved_temp_dir, write_text as _write


class SetAsideTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = resolved_temp_dir()
        self.done = folder.__enter__() / "Done"
        self.addCleanup(folder.__exit__, None, None, None)
        _write(self.done / "Ours" / "ARCHIVE_NOTE.md", "archived")
        _write(self.done / "Theirs-1.0" / "mod_info.json", '{"id": "theirs"}')
        _write(self.done / "_replaced-2026-01-01" / "Old" / "mod_info.json", "{}")

    def _command(self, *args: str) -> tuple[int, str, str]:
        out, said = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(said):
            code = main(["set-aside", "--done", str(self.done), *args])
        return code, out.getvalue(), said.getvalue()

    def _names(self) -> list[str]:
        return sorted(folder.name for folder in self.done.iterdir())

    def test_it_only_lists_until_told_to_move(self) -> None:
        code, out, _said = self._command()
        self.assertEqual((code, self._names()), (0, ["Ours", "Theirs-1.0", "_replaced-2026-01-01"]))
        self.assertIn("1 folder(s) would be moved", out)
        self.assertIn("  Theirs-1.0", out)

    def test_a_copy_is_moved_whole_and_can_be_put_back(self) -> None:
        code, out, _said = self._command("--apply", "--json")
        self.assertEqual((code, json.loads(out)["moved"]), (0, ["Theirs-1.0"]))
        self.assertEqual(self._names(), ["Ours", "_not-ours", "_replaced-2026-01-01"])
        self.assertEqual((self.done / "_not-ours/Theirs-1.0/mod_info.json").read_text(encoding="utf-8"), '{"id": "theirs"}')
        self.assertEqual(self._command("--back", "Theirs-1.0")[0], 0)
        self.assertTrue((self.done / "Theirs-1.0/mod_info.json").is_file())

    def test_what_may_be_ours_and_what_is_a_link_stay(self) -> None:
        _write(self.done / "Half" / "workspace" / "REVIVAL_REPORT.md", "half an archive")
        _write(self.done / "Closed" / "workspace" / "reports" / "x.txt", "x")
        elsewhere = self.done.parent / "elsewhere"
        elsewhere.mkdir()
        link_dir(elsewhere, self.done / "Linked")
        with mock.patch.object(sa, "closed_archive_status", lambda folder: "SUPERSEDED" if folder.name == "Closed" else None):
            result = sa.set_aside(self.done, apply=True)
        self.assertEqual((result["moved"], sorted(result["left"])), (["Theirs-1.0"], ["Half", "Linked"]))
        self.assertIn("no ARCHIVE_NOTE.md", result["left"]["Half"])
        self.assertIn("a link", result["left"]["Linked"])
        self.assertTrue((self.done / "Closed").is_dir())

    def test_a_name_that_is_taken_or_a_locked_folder_is_left_and_said(self) -> None:
        _write(self.done / "_not-ours" / "Theirs-1.0" / "older.txt", "kept")
        _write(self.done / "Locked" / "mod_info.json", "{}")
        rename = Path.rename

        def refuse(folder: Path, target: Path) -> Path:
            if folder.name == "Locked":
                raise PermissionError("locked")
            return rename(folder, target)

        with mock.patch.object(Path, "rename", refuse):
            code, out, _said = self._command("--apply")
        self.assertEqual(code, 1)
        self.assertIn("LEFT Theirs-1.0:", out)
        self.assertIn("LEFT Locked: locked", out)
        self.assertEqual((self.done / "_not-ours/Theirs-1.0/older.txt").read_text(encoding="utf-8"), "kept")
        code, _out, said = self._command("--back", "Theirs-1.0")
        self.assertEqual((code, "is there already" in said), (2, True))

    def test_a_locked_folder_is_not_put_back_and_that_is_said(self) -> None:
        self._command("--apply")
        with mock.patch.object(Path, "rename", side_effect=PermissionError("locked")):
            code, _out, said = self._command("--back", "Theirs-1.0")
        self.assertEqual((code, said), (2, "set-aside: locked\n"))
        self.assertTrue((self.done / "_not-ours/Theirs-1.0").is_dir())

    def test_it_refuses_a_holder_that_is_a_link_a_missing_done_and_a_path_as_name(self) -> None:
        self.assertEqual(self._command("--back", "../Ours")[0], 2)
        self.assertEqual(self._command("--back", "Nobody")[0], 2)
        elsewhere = self.done.parent / "elsewhere"
        elsewhere.mkdir()
        link_dir(elsewhere, self.done / "_not-ours")
        self.assertEqual(self._command("--apply")[0], 2)
        self.assertTrue((self.done / "Theirs-1.0").is_dir())
        with self.assertRaises(sa.SetAsideError):
            sa.set_aside(self.done / "nowhere")

    def test_a_recorded_name_is_found_in_either_place(self) -> None:
        base = self.done.parent
        self.assertEqual(sa.find_recorded(base, "Done/Theirs-1.0"), self.done / "Theirs-1.0")
        self._command("--apply")
        self.assertEqual(sa.find_recorded(base, "Done/Theirs-1.0"), self.done / "_not-ours/Theirs-1.0")
        self.assertEqual(sa.find_recorded(base, "Done/Gone"), self.done / "Gone")
        self.assertEqual(sa.find_recorded(base, "In operation/Gone"), base / "In operation/Gone")
        self.assertEqual(sa.recorded_as("Done/_not-ours/Theirs-1.0"), "Done/Theirs-1.0")
        self.assertEqual(sa.recorded_as("Done/Ours/Ours"), "Done/Ours/Ours")


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 93.47: a name from a mod never reaches cmd.exe or a PowerShell script.

The mass test built its log name from the mod's id (`mass-<id>`). That name reached the raw `cmd.exe /c ""bat" > "log" ..."`
launch line and, through the window watcher's screenshot path, a PowerShell single-quoted string that doubled only `'`
(PowerShell also ends such a string at U+2018-U+201B). The security review of 93.45 ran an injected command through each
(2026-11-17).
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import game_click, launch, mass_test, window_watch
from tests.support import resolved_temp_dir

_HOSTILE_ID = 'x" & type nul > INJECTED.txt & rem ’; Write-Output INJECTED; \'%COMSPEC%!x!'


class _Stop(Exception):
    pass


class LaunchLineTests(unittest.TestCase):
    def test_a_path_that_could_change_the_launch_line_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            bat, err = root / "run.bat", root / "x.err"
            launch.command_line(bat, root / "SR6-LIVE-0985a-20261117.stdout.log", err)  # an ordinary name passes
            for name in ['mass-x" & type nul > INJECTED.txt & rem .log', "mass-%COMSPEC%.log", "mass-!x!.log", "mass-a\nb.log"]:
                with self.assertRaises(ValueError, msg=name):
                    launch.command_line(bat, root / name, err)

    def test_start_game_refuses_before_starting_anything(self) -> None:
        with resolved_temp_dir() as root, mock.patch.object(launch.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                launch.start_game(root, root / "run.bat", root / 'a" & calc & rem .log', root / "a.err")
        popen.assert_not_called()


class MassTestLogNameTests(unittest.TestCase):
    def test_a_mod_id_becomes_a_plain_log_name(self) -> None:
        seen: dict = {}

        def capture(*_args, **kwargs):
            seen.update(kwargs)
            raise _Stop

        target = {"name": "Hostile", "id": _HOSTILE_ID, "status": None}
        with resolved_temp_dir() as root, mock.patch.object(mass_test.java_matrix, "run_java_matrix", side_effect=capture):
            with self.assertRaises(_Stop):
                variant = {"id": "j25", "bat": "run.bat", "launcher": "direct", "major": 25, "java_version": "25"}
                mass_test._test_one(root, target, {"ids": [], "folders": []}, [variant], False, False, 1, 10, 1, None, False,
                                    root / "logs")
        self.assertRegex(seen["log_name"], r"\Amass-[A-Za-z0-9._-]+\Z")


class PowerShellPathTests(unittest.TestCase):
    """The screenshot path goes to PowerShell in an environment variable, never inside the script."""

    def _check(self, call, path: Path) -> None:
        recorded: dict = {}

        def run(args, **kwargs):
            recorded["script"], recorded["env"] = args[-1], kwargs.get("env") or {}
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with mock.patch.object(subprocess, "run", side_effect=run):
            call()
        self.assertNotIn(path.name, recorded["script"])
        self.assertIn(str(path), recorded["env"].values())

    def test_the_window_watchers_screenshot(self) -> None:
        with resolved_temp_dir() as root:
            path = root / f"{_HOSTILE_ID.replace(chr(34), '_').replace('>', '_')}-window1.png"
            self._check(lambda: window_watch.save_screenshot(path, 4242), path)

    def test_the_window_watchers_screenshot_is_one_window_never_the_screen(self) -> None:
        # ROADMAP-3 93.24: live tests run on the owner's desktop, which is never captured.
        recorded: dict = {}

        def run(args, **kwargs):
            recorded["script"], recorded["env"] = args[-1], kwargs.get("env") or {}
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with resolved_temp_dir() as root, mock.patch.object(subprocess, "run", side_effect=run) as ran:
            self.assertFalse(window_watch.save_screenshot(root / "x.png"))  # no window: nothing runs, nothing is captured
            self.assertFalse(window_watch.save_screenshot(root / "z.png", 0))  # nor for a null window handle
            ran.assert_not_called()
            window_watch.save_screenshot(root / "y.png", 4242)
        self.assertIn("GetWindowRect", recorded["script"])
        self.assertIn("PrintWindow($win, $dc, 2)", recorded["script"])  # drawn by the window itself: what covers it is not shown
        self.assertNotIn("VirtualScreen", recorded["script"])
        self.assertNotIn("CopyFromScreen", recorded["script"])
        self.assertEqual(recorded["env"]["BF_WINDOW"], "4242")

    def test_the_game_window_capture(self) -> None:
        with resolved_temp_dir() as root:
            for suffix in (".png", ".bmp"):
                path = root / f"it’s-{re.sub(r'[^A-Za-z]', '', suffix)}{suffix}"
                self._check(lambda path=path: game_click.capture_client((4242, 0, 0, 10, 10), path), path)

    def test_the_game_window_capture_is_drawn_by_the_window_never_copied_from_the_screen(self) -> None:
        # ROADMAP-3 98.23 k: a window over the game was in the menu reader's picture.
        recorded: dict = {}

        def run(args, **kwargs):
            recorded["script"], recorded["env"] = args[-1], kwargs.get("env") or {}
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with resolved_temp_dir() as root, mock.patch.object(subprocess, "run", side_effect=run) as ran:
            self.assertFalse(game_click.capture_client((0, 5, 5, 10, 10), root / "x.bmp"))  # no window: nothing runs
            ran.assert_not_called()
            game_click.capture_client((4242, 5, 5, 10, 10), root / "y.bmp")
        self.assertIn("PrintWindow([IntPtr][long]$env:BF_WINDOW, $dc, 3)", recorded["script"])  # 3: client area, full content
        self.assertNotIn("CopyFromScreen", recorded["script"])
        self.assertEqual(recorded["env"]["BF_WINDOW"], "4242")

    def test_a_picture_of_one_colour_is_not_a_capture(self) -> None:
        # Review of 98.23 k: PrintWindow may report success without drawing, and a blank picture was read as "no menu".
        from tests.test_screen_read import _bmp

        for bands, captured in ([], False), ([(110, 128)], True):
            def run(args, bands=bands, **kwargs):
                Path(kwargs["env"]["BF_IMAGE_PATH"]).write_bytes(_bmp(300, 400, bands))
                self.assertEqual(kwargs["timeout"], game_click.CAPTURE_SECONDS)
                return subprocess.CompletedProcess(args, 0, b"", b"")

            with self.subTest(bands=bands), resolved_temp_dir() as root, mock.patch.object(subprocess, "run", side_effect=run):
                self.assertIs(game_click.capture_client((4242, 0, 0, 300, 400), root / "x.bmp"), captured)

    def test_a_click_is_not_sent_to_a_window_lying_over_the_point(self) -> None:
        from bridgeforge.live.window_gone import GameNotInFront

        for looks, clicked in ([False], True), ([True, False], True), ([True, True, True], False):
            user32 = mock.Mock()
            with self.subTest(looks=looks), mock.patch.object(game_click, "_user32", return_value=user32), \
                    mock.patch.object(game_click, "_another_window_at", side_effect=looks), mock.patch.object(game_click.time, "sleep"):
                if clicked:
                    self.assertEqual(game_click.click_fraction((1, 100, 50, 200, 100), 0.5, 0.5), (200, 100))
                else:
                    with self.assertRaises(GameNotInFront):
                        game_click.click_fraction((1, 100, 50, 200, 100), 0.5, 0.5)
            self.assertEqual(user32.mouse_event.called, clicked)

    def test_no_tool_copies_the_screen(self) -> None:
        root = Path(__file__).resolve().parent.parent
        found = [path.name for folder in ("bridgeforge", "tools") for path in (root / folder).rglob("*")
                 if path.suffix in (".py", ".ps1") and re.search(r"\.CopyFromScreen\(", path.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()

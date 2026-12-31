"""Real mouse clicks into the running game window, for an unattended New Game (ROADMAP 60f(2)).

The in-game screens are drawn with OpenGL, so posted window messages are unverifiable; this moves the real cursor, so the
owner must leave the machine alone while it runs. Everything is in client-area fractions of the game window, because the
window is 1280x960 logical and 1920x1440 physical at the owner's 150% scaling (measured 2026-10-11): the process must be
DPI aware or every coordinate is off by that scale. Windows only; elsewhere the functions return None/False.
"""
from __future__ import annotations

import sys
from pathlib import Path
import time

# Client-area fractions measured on the RC8 main menu (1280x960 view of the 1920x1440 client, 2026-10-11).
COVERED_WAITS = (2.0, 4.0, 0.0)  # seconds after each look at a point another window covers
CAPTURE_SECONDS = 15  # a capture takes about 1.2 s; a window that does not answer would hold it for ever
MAIN_MENU_NEW_GAME = (0.7195, 0.4625)


def _user32():
    import ctypes

    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass
    return user32


def game_window(pids: set[int]) -> tuple[int, int, int, int, int] | None:
    """(hwnd, client left, client top, client width, client height) in physical pixels of the first 'Starsector' window."""
    if sys.platform != "win32" or not pids:
        return None
    import ctypes
    from ctypes import wintypes

    from .launcher_click import _windows_for

    user32 = _user32()
    for hwnd, title in _windows_for(pids):
        if "Starsector" not in title:
            continue
        client = wintypes.RECT()
        origin = wintypes.POINT(0, 0)
        user32.GetClientRect(hwnd, ctypes.byref(client))
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        if client.right > 0 and client.bottom > 0:
            return hwnd, origin.x, origin.y, client.right, client.bottom
    return None


def bring_to_front(hwnd: int) -> bool:
    """Foreground the window. A tap of Alt first lets SetForegroundWindow through when nothing else is being typed."""
    if sys.platform != "win32":
        return False
    user32 = _user32()
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)
    return user32.GetForegroundWindow() == hwnd


def _another_window_at(hwnd: int, x: int, y: int) -> bool:
    """Whether the window at a screen point belongs to another top-level window than `hwnd` (one kept on top, a notification)."""
    from ctypes import wintypes

    user32 = _user32()
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    found = user32.WindowFromPoint(wintypes.POINT(x, y))
    return bool(found) and user32.GetAncestor(found, 2) != user32.GetAncestor(hwnd, 2)  # 2: GA_ROOT


def _wait_until_free(hwnd: int, x: int, y: int) -> None:
    """Return when the game window is the one at this point. Another window over it is given a few seconds to go, then
    GameNotInFront ends the run: the click or the wheel would go to that window."""
    for wait in COVERED_WAITS:
        if not _another_window_at(hwnd, x, y):
            return
        time.sleep(wait)
    from .live.window_gone import GameNotInFront

    raise GameNotInFront("another window lies over the point to use in the game, so nothing was clicked or scrolled")


def click_fraction(geometry: tuple[int, int, int, int, int], fx: float, fy: float, settle: float = 0.4) -> tuple[int, int]:
    """Move the cursor to a client-area fraction of the game window and left-click; returns the physical point.
    The menu is read from the game's own drawing, so it reads well under another window too, and the click would land in that
    window (review of 98.23 k; `_wait_until_free`)."""
    hwnd, left, top, width, height = geometry
    x, y = left + int(width * fx), top + int(height * fy)
    user32 = _user32()
    _wait_until_free(hwnd, x, y)
    user32.SetCursorPos(x, y)
    time.sleep(settle)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    return x, y


def press_key(virtual_key: int, hold: float = 0.06) -> None:
    """Press and release one key (the game window must be in front; see bring_to_front). 0x20 is Space."""
    user32 = _user32()
    user32.keybd_event(virtual_key, 0, 0, 0)
    time.sleep(hold)
    user32.keybd_event(virtual_key, 0, 2, 0)


def scroll(geometry: tuple[int, int, int, int, int], fx: float, fy: float, notches: int) -> None:
    """Move the cursor over a point and turn the wheel; negative notches scroll down. Never over another window: that
    one would scroll (106.3)."""
    hwnd, left, top, width, height = geometry
    x, y = left + int(width * fx), top + int(height * fy)
    user32 = _user32()
    _wait_until_free(hwnd, x, y)
    user32.SetCursorPos(x, y)
    time.sleep(0.3)
    for _ in range(abs(notches)):
        user32.mouse_event(0x0800, 0, 0, (-120 if notches < 0 else 120) & 0xFFFFFFFF, 0)
        time.sleep(0.12)


def capture_client(geometry: tuple[int, int, int, int, int], path: Path) -> bool:
    """Save the game window's client area: a .bmp at full size for screen_read, anything else as a 1280x960 PNG to look at. The
    window draws itself (`PrintWindow`, client area and full content), so a window of the owner's over the game is not in the
    picture (ROADMAP-3 98.23 k); copying the game's rectangle from the screen showed it. False when the
    window does not answer, and for a .bmp of one colour: PrintWindow may report success without a picture, and a blank one would be
    read as a screen without a menu."""
    import os
    import subprocess

    from .screen_read import Bitmap

    hwnd, _left, _top, width, height = geometry
    if not hwnd or width <= 0 or height <= 0:
        return False
    # The path and the window go in environment variables, never inside the script (ROADMAP-3 93.47, as window_watch.save_screenshot).
    save = ("$b.Save($env:BF_IMAGE_PATH, [System.Drawing.Imaging.ImageFormat]::Bmp)" if str(path).lower().endswith(".bmp")
            else "$s=New-Object System.Drawing.Bitmap $b,1280,960; $s.Save($env:BF_IMAGE_PATH)")
    script = ("Add-Type -AssemblyName System.Drawing; Add-Type 'using System; using System.Runtime.InteropServices; public class D { "
              "[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware(); "
              "[DllImport(\"user32.dll\")] public static extern bool PrintWindow(IntPtr window, IntPtr dc, uint flags); "
              "[DllImport(\"user32.dll\")] public static extern bool IsHungAppWindow(IntPtr window); }'; "
              "if ([D]::IsHungAppWindow([IntPtr][long]$env:BF_WINDOW)) { exit 6 }; "
              "[D]::SetProcessDPIAware() | Out-Null; $b=New-Object System.Drawing.Bitmap " + str(int(width)) + "," + str(int(height)) + "; "
              "$g=[System.Drawing.Graphics]::FromImage($b); $dc=$g.GetHdc(); "
              "$ok=[D]::PrintWindow([IntPtr][long]$env:BF_WINDOW, $dc, 3); $g.ReleaseHdc($dc); if (-not $ok) { exit 4 }; "
              + save)
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=CAPTURE_SECONDS, check=True,
                       env={**os.environ, "BF_IMAGE_PATH": str(path), "BF_WINDOW": str(int(hwnd))})
        if str(path).lower().endswith(".bmp") and Bitmap.load(path).one_colour():
            return False
    except Exception:
        return False
    return Path(path).is_file()

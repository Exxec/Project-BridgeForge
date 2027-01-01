"""Read the game window's pixels to find buttons, so clicks do not depend on one measured layout (ROADMAP 65m).

One 2026-10-11 session found the main menu laid out with rows 28 px apart where earlier sessions had 23, and a fixed click at the
measured "Missions" position fell between two buttons (DUEL14-20261011). The capture covers only the game window's client area
(game_click.capture_client), is saved as a BMP and parsed here without any imaging library.
"""
from __future__ import annotations

import struct
from pathlib import Path


class Bitmap:
    """A 24- or 32-bit uncompressed BMP, as System.Drawing writes it."""

    def __init__(self, data: bytes) -> None:
        if data[:2] != b"BM":
            raise ValueError("not a BMP")
        offset = struct.unpack_from("<I", data, 10)[0]
        width, height = struct.unpack_from("<ii", data, 18)
        bpp = struct.unpack_from("<H", data, 28)[0]
        if bpp not in (24, 32):
            raise ValueError(f"unsupported BMP depth {bpp}")
        self.width, self.height = width, abs(height)
        self.bottom_up = height > 0
        self.step = bpp // 8
        self.row = (width * self.step + 3) & ~3
        self.data = data
        self.offset = offset

    @classmethod
    def load(cls, path: Path) -> "Bitmap":
        return cls(Path(path).read_bytes())

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        """(r, g, b) at x, y counted from the top left."""
        row = (self.height - 1 - y) if self.bottom_up else y
        i = self.offset + row * self.row + x * self.step
        b, g, r = self.data[i], self.data[i + 1], self.data[i + 2]
        return r, g, b

    def one_colour(self, steps: int = 48) -> bool:
        """Whether a grid of `steps` by `steps` points all have one colour: nothing was drawn."""
        first = self.pixel(0, 0)
        return all(self.pixel(x * (self.width - 1) // steps, y * (self.height - 1) // steps) == first
                   for y in range(steps + 1) for x in range(steps + 1))


# 104.12: how far a pixel may sit from a theme's blended fill. RC10LV-G14-0985a-20261221 read 48-51 for (48,48,45); its button
# edges read (37,36,36) and, counted at 12, joined neighbouring buttons into one band (four to eight read the menu's nine rows).
FILL_TOLERANCE = 6


def blended_fill(rgba: list[int] | tuple[int, ...]) -> tuple[int, int, int]:
    """A settings.json `buttonBgDark` [r, g, b, alpha] as the main menu shows it over its black backing: each channel times
    alpha/255. Vanilla's [31,94,112,175] gives the teal is_button_fill was tuned on; a UI theme's own colour gives its own fill."""
    r, g, b, alpha = (list(rgba) + [255])[:4]
    return round(r * alpha / 255), round(g * alpha / 255), round(b * alpha / 255)


Fills = tuple[tuple[int, int, int], ...]


def is_button_fill(r: int, g: int, b: int, fills: tuple[tuple[int, int, int], ...] = ()) -> bool:
    """RC8's teal button fill (main menu, mission list buttons): blue and green well above red, mid brightness; or, within
    FILL_TOLERANCE, one of `fills`, the blended fills of the UI themes the run enables (104.12)."""
    if b >= 70 and g >= 55 and b - r >= 35 and g - r >= 20 and r <= 110 and (r + g + b) <= 520:
        return True
    return any(abs(r - fr) <= FILL_TOLERANCE and abs(g - fg) <= FILL_TOLERANCE and abs(b - fb) <= FILL_TOLERANCE
               for fr, fg, fb in fills)


def bands(flags: list[bool], min_len: int, max_gap: int = 1) -> list[tuple[int, int]]:
    """Runs of True at least `min_len` long, bridging gaps of up to `max_gap` (text inside a button breaks the fill)."""
    found: list[tuple[int, int]] = []
    start = None
    gap = 0
    for i, flag in enumerate(flags + [False] * (max_gap + 1)):
        if flag:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap > max_gap:
                end = i - gap
                if end - start + 1 >= min_len:
                    found.append((start, end))
                start, gap = None, 0
    return found


FULL_ROW_SHARE = 0.8  # a band shorter than this share of its column's tallest band is a button cut by its own text


def _full_rows(found: list[tuple[int, int]], first: int, last: int) -> list[tuple[int, int]]:
    """The bands that span a whole button. Where a column crosses a button's text, the fill breaks and one button reads as two
    short bands (SALVOR-R2, 0.98.5a-RC7 at 1920x1080: New Game and Load Game at x 0.70). A band at either end of the scanned
    rows [first, last] may be clipped by the scan, not cut, and is kept."""
    if not found:
        return []
    tallest = max(e - s for s, e in found)
    return [(s, e) for s, e in found if e - s >= tallest * FULL_ROW_SHARE or s <= first or e >= last]


def main_menu_buttons(bitmap: Bitmap, fills: tuple[tuple[int, int, int], ...] = ()) -> list[tuple[float, float]]:
    """Centres of the main menu's buttons as client fractions, top to bottom. The menu sits right of centre; a few columns are sampled
    and the column with the most whole button rows wins, one spaced as the menu is before any other (98.11) (a column through button text counts cut rows twice, so short bands are
    not counted). `fills`: the enabled UI themes' button fills (is_button_fill, 104.12)."""
    best: list[tuple[int, int]] = []
    best_x, best_rank = 0, (False, 0)
    top = int(bitmap.height * 0.25)
    for fx in (0.66, 0.68, 0.70, 0.72):
        x = int(bitmap.width * fx)
        flags = [is_button_fill(*bitmap.pixel(x, y), fills) for y in range(top, int(bitmap.height * 0.80))]
        found = _full_rows([(s + top, e + top) for s, e in bands(flags, max(4, bitmap.height // 120), 3)], top, top + len(flags) - 1)
        rank = (main_menu_spaced([(fx, (s + e) / 2) for s, e in found]), len(found))
        if rank > best_rank:
            best, best_x, best_rank = found, x, rank
    return [(best_x / bitmap.width, (s + e) / 2 / bitmap.height) for s, e in best]


# The menu's row spacing, measured in the seven RC10HINT/RC10FIX-20261225 main-menu.png (1280x960, Fast Rendering): the eight fixed buttons
# are 22-23 pixels apart, and Continue stands 30-31 above Tutorials, 1.30 to 1.35 times as far.
MENU_GAP_TOLERANCE = 0.15
CONTINUE_GAP = (1.20, 1.45)
MAIN_MENU_ORDER = ("Tutorials", "Missions", "New Game", "Load Game", "Codex", "Settings", "Credits", "Quit")


def main_menu_spaced(buttons: list[tuple[float, float]]) -> bool:
    """Whether eight or nine bands are spaced as the main menu's buttons are (98.11): the last eight evenly, and a ninth, Continue, further
    above them. Eight buttons and a stray band below, or nine that lost one, have the right count and another spacing."""
    fixed = len(MAIN_MENU_ORDER)
    if len(buttons) not in (fixed, fixed + 1):
        return False
    gaps = [lower[1] - upper[1] for upper, lower in zip(buttons, buttons[1:])]
    even = gaps[-(fixed - 1):]
    usual = sorted(even)[len(even) // 2]
    if usual <= 0 or any(abs(gap - usual) > usual * MENU_GAP_TOLERANCE for gap in even):
        return False
    return len(buttons) == fixed or CONTINUE_GAP[0] <= gaps[0] / usual <= CONTINUE_GAP[1]


def main_menu_target(buttons: list[tuple[float, float]], name: str) -> tuple[float, float] | None:
    """The button by name from the RC8 main menu order: [Continue,] Tutorials, Missions, New Game, Load Game, Codex, Settings,
    Credits, Quit. Continue is only there with a save, so the list is read from the bottom. Only a reading of exactly eight
    buttons, or nine with Continue, names anything (98.11: in RC9NC-LIVE3-0985a-20261126 two extra bands below Load Game shifted
    "Missions" onto "Load Game", and the harness's next clicks loaded a save), and only when they are spaced as the menu's are."""
    order = MAIN_MENU_ORDER
    if not main_menu_spaced(buttons):
        return None
    if name == "Continue":  # first button, present only with a save (RC8-29: it loads the save the game last wrote or loaded)
        return buttons[0] if len(buttons) == len(order) + 1 else None
    return buttons[-len(order):][order.index(name)]


def main_menu_present(buttons: list[tuple[float, float]]) -> bool:
    """Whether a reading looks like the main menu at all (eight bands or more), even one too many to name a button: such a menu
    is up but misread, and leaving the campaign again would only send Escape and Exit clicks onto it (98.11)."""
    return len(buttons) >= len(MAIN_MENU_ORDER)


def nexerelin_fleet_select(bitmap: Bitmap, fx: float = 0.627, fills: tuple[tuple[int, int, int], ...] = ()) -> tuple[float, float] | None:
    """The first starting fleet's Select button on Nexerelin's faction page, as client fractions, or None when the page is not up.
    The buttons are teal fills in a column right of the dialog (four rows at y 0.31-0.42 of the client, EXPLORE-NEWGAME-20261011); no
    other New Game page has fills there, so their presence is the test (DEBUG-NEXSELECT: Nexerelin showed one page fewer than the
    run before, so a fixed number of key presses overshot the page). `fills`: the button colours of the enabled UI themes (104.12)."""
    x = int(bitmap.width * fx)
    top = int(bitmap.height * 0.25)
    flags = [is_button_fill(*bitmap.pixel(x, y), fills) for y in range(top, int(bitmap.height * 0.55))]
    found = bands(flags, max(4, bitmap.height // 240), 3)
    if len(found) < 2:
        return None
    start, end = found[0]
    return fx, ((start + end) / 2 + top) / bitmap.height


def _is_icon_pixel(r: int, g: int, b: int) -> bool:
    """Anything clearly brighter than the list's dark background: the mission thumbnails."""
    return r + g + b >= 90


def list_rows(bitmap: Bitmap, x_from: float = 0.235, x_to: float = 0.28, y_from: float = 0.2, y_to: float = 0.8) -> list[float]:
    """Centres (client fractions) of the mission list's rows, read from the column of thumbnails on the left of each row."""
    best: list[tuple[int, int]] = []
    top = int(bitmap.height * y_from)
    for step in range(6):
        x = int(bitmap.width * (x_from + (x_to - x_from) * step / 5))
        flags = [_is_icon_pixel(*bitmap.pixel(x, y)) for y in range(top, int(bitmap.height * y_to))]
        found = bands(flags, max(6, bitmap.height // 40), 2)
        if len(found) > len(best):
            best = found
    return [((s + e) / 2 + top) / bitmap.height for s, e in best]


# The mission screen's two buttons as client fractions, (first column, last column) clear of their text, and the rows to look in.
# DIAG-AITW-SEEKER-0985a-20261224.mission-list.png (RC10, 1920x1440): Back to Menu x 0.403-0.559 and Play Mission x 0.609-0.766,
# both about y 0.745-0.760.
MISSION_BUTTONS = ((0.415, 0.435), (0.625, 0.645))
MISSION_BUTTON_ROWS = (0.735, 0.770)
MISSION_BUTTON_GAP = 0.584  # between the two: a page-wide bar would fill it as well


def _over_scene(r: int, g: int, b: int) -> bool:
    """Whether a pixel can be the button colour [31, 94, 112, 175] over any background: the mission screen's buttons lie on the moving title
    scene, and an engine flare or a tan planet behind one turns it grey (74, 108, 108), which is_button_fill refuses."""
    return 15 <= r <= 107 and 58 <= g <= 150 and 70 <= b <= 163


def mission_list_shown(bitmap: Bitmap, fills: tuple[tuple[int, int, int], ...] = ()) -> bool:
    """Whether the mission screen is up: its Back to Menu and Play Mission buttons side by side, with a gap between them (98.11).
    In RC9NC-LIVE3-0985a-20261126 the Load Game screen was up instead, and the row, Play and Deploy clicks loaded a save. A column
    shows a button by its plain colour, or by the colour over a bright scene when the bar starts and ends inside the rows
    looked at, as a button does and a nebula does not."""
    top, bottom = (int(bitmap.height * y) for y in MISSION_BUTTON_ROWS)
    least = max(4, bitmap.height // 120)

    def button(fx: float) -> bool:
        pixels = [bitmap.pixel(int(bitmap.width * fx), y) for y in range(top, bottom)]
        if bands([is_button_fill(*p, fills) for p in pixels], least, 2):
            return True
        return any(start > 0 and end < len(pixels) - 1 for start, end in bands([_over_scene(*p) for p in pixels], least, 2))

    return all(button(fx) for pair in MISSION_BUTTONS for fx in pair) and not button(MISSION_BUTTON_GAP)


# The game draws a confirm button that spends story points green, (45, 65, 35), beside a teal Cancel: page 4 of RC10M-20261226-G22.
STORY_BUTTON_FILL = (45, 65, 35)
STORY_BUTTON_REACH = 0.20  # how far left of Cancel it is looked for, as a share of the window's width
STORY_BUTTON_MIN_WIDTH = 0.04


def _story_button_left_of(bitmap: Bitmap, left: int, y: int) -> float | None:
    """The centre column of a green story-point button in row y, left of the teal button that starts at column `left` (104.44)."""
    first = max(0, left - int(bitmap.width * STORY_BUTTON_REACH))
    flags = [all(abs(a - b) <= FILL_TOLERANCE for a, b in zip(bitmap.pixel(x, y), STORY_BUTTON_FILL)) for x in range(first, left)]
    found = bands(flags, int(bitmap.width * STORY_BUTTON_MIN_WIDTH), max(1, bitmap.width // 60))
    return first + (found[-1][0] + found[-1][1]) / 2 if found else None


# A confirm button is 0.077 of the window wide (UNGP's Confirm and Cancel, RC10X-20261226-ICE at 2560x1440). In the same run a station's
# teal map icon behind UNGP's menu, 0.02 wide, was clicked as one on every visit, and the New Game flow never left the menu (104.58).
CONFIRM_MIN_WIDTH = 0.035


def _fill_width(bitmap: Bitmap, x: int, y: int, fills: Fills = ()) -> int:
    """How many pixels of button fill lie side by side in row y around column x."""
    left = right = x
    while left > 0 and is_button_fill(*bitmap.pixel(left - 1, y), fills):
        left -= 1
    while right < bitmap.width - 1 and is_button_fill(*bitmap.pixel(right + 1, y), fills):
        right += 1
    return right - left + 1


def _is_wide(bitmap: Bitmap, x: int, start: int, end: int, fills: Fills = ()) -> bool:
    """Whether the fill in column x, rows start to end, is as wide as a button. Text cuts a button's middle rows, not all of them."""
    least = bitmap.width * CONFIRM_MIN_WIDTH
    return any(_fill_width(bitmap, x, y, fills) >= least for y in range(start, end + 1) if is_button_fill(*bitmap.pixel(x, y), fills))


def confirm_button(bitmap: Bitmap, fills: Fills = ()) -> tuple[float, float] | None:
    """The lowest teal button in the lower right of the window, centred, as client fractions; None when there is none.

    New Game pages that carry a confirm button (Nexerelin's Select, a total conversion's own screens) put it right of the dialog and
    low; the lowest fill wins because the page's Go back / Select pair stacks upward. Looks only at fills, so a text-only page
    gives None (ROADMAP item 73 G1), and a narrow fill is an icon, not a button (104.58). A green story-point button left of it is the confirm, and the teal one is Cancel (104.44).
    `fills`: the button colours of the enabled UI themes (104.12), looked for only when there is no teal one."""
    if fills and (teal := confirm_button(bitmap)) is not None:
        return teal
    top, bottom = int(bitmap.height * 0.50), int(bitmap.height * 0.95)
    best: tuple[int, int] | None = None
    best_y = -1
    for step in range(15):
        x = int(bitmap.width * (0.52 + 0.03 * step))
        flags = [is_button_fill(*bitmap.pixel(x, y), fills) for y in range(top, bottom)]
        for start, end in bands(flags, max(4, bitmap.height // 240), 3):
            centre = (start + end) // 2 + top
            if centre > best_y and _is_wide(bitmap, x, start + top, end + top, fills):
                best, best_y = (x, centre), centre
    if best is None:
        return None
    x, y = best
    left = right = x
    while left > 0 and is_button_fill(*bitmap.pixel(left - 1, y), fills):
        left -= 1
    while right < bitmap.width - 1 and is_button_fill(*bitmap.pixel(right + 1, y), fills):
        right += 1
    story = _story_button_left_of(bitmap, left, y)
    return (story if story is not None else (left + right) / 2) / bitmap.width, y / bitmap.height


# A text dialog's options are drawn in one light blue: (170, 222, 255) in RC10M-20261226-G20's pages at 1920x1440, with
# antialiased edges. Their numbers are yellow and the question is white. Nothing else in that part of the screen has the colour.
OPTION_TEXT = (170, 222, 255)
OPTION_TEXT_TOLERANCE = 45
OPTION_AREA = (0.26, 0.60, 0.60, 0.90)  # x0, y0, x1, y1: below the line under the question


def option_texts(bitmap: Bitmap) -> list[tuple[float, float]]:
    """The centre of each option line of a text dialog, top to bottom; [] on a page that lists no options (ROADMAP-3 104.43)."""
    x0, y0, x1, y1 = OPTION_AREA
    columns = range(int(x0 * bitmap.width), int(x1 * bitmap.width), max(1, bitmap.width // 960))
    lines: list[list[int]] = []  # [first y, last y, first x, last x] of each run of screen rows holding text
    for y in range(int(y0 * bitmap.height), int(y1 * bitmap.height)):
        lit = [x for x in columns if sum(abs(a - b) for a, b in zip(bitmap.pixel(x, y), OPTION_TEXT)) <= OPTION_TEXT_TOLERANCE]
        if not lit:
            continue
        if lines and y - lines[-1][1] <= 1:
            line = lines[-1]
            lines[-1] = [line[0], y, min(line[2], lit[0]), max(line[3], lit[-1])]
        else:
            lines.append([y, y, lit[0], lit[-1]])
    return [(round((left + right) / 2 / bitmap.width, 3), round((top + bottom) / 2 / bitmap.height, 3))
            for top, bottom, left, right in lines if bottom - top >= max(1, bitmap.height // 240)]


def page_fingerprint(bitmap: Bitmap, columns: int = 24, rows: int = 18) -> tuple[tuple[int, int, int], ...]:
    """A coarse grid of pixels, to tell whether a click changed the page."""
    return tuple(bitmap.pixel(int((c + 0.5) * bitmap.width / columns), int((r + 0.5) * bitmap.height / rows))
                 for r in range(rows) for c in range(columns))


def pages_differ(a: tuple, b: tuple, tolerance: int = 30, share: float = 0.04) -> bool:
    """True when more than `share` of the sampled points differ by more than `tolerance` (summed over r, g, b)."""
    if len(a) != len(b) or not a:
        return True
    changed = sum(1 for p, q in zip(a, b) if sum(abs(i - j) for i, j in zip(p, q)) > tolerance)
    return changed / len(a) > share

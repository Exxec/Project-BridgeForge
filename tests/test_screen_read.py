"""screen_read: BMP parsing and main-menu button detection on a synthetic menu."""
from __future__ import annotations

import struct
import unittest

from bridgeforge.screen_read import Bitmap, bands, main_menu_buttons, main_menu_spaced, main_menu_target, mission_list_shown
from tests.support import main_menu_rows

TEAL = (40, 95, 120)
DARK = (5, 8, 12)


def _bmp(width: int, height: int, rows_y: list[tuple[int, int]],
         holes: tuple[tuple[int, int, int, int], ...] = (), fill: tuple[int, int, int] = TEAL,
         edge: tuple[int, int, int] | None = None) -> bytes:
    """A dark screen with teal button rows; `holes` are dark (x0, x1, y0, y1) boxes, like button text over the fill; `edge`
    colours the row just above and just below each button, as the game's anti-aliased button edge."""
    row_bytes = (width * 3 + 3) & ~3
    pixels = bytearray()
    for y in reversed(range(height)):  # bottom-up
        line = bytearray()
        for x in range(width):
            inside = any(a <= y <= b for a, b in rows_y) and int(width * 0.62) <= x <= int(width * 0.76)
            inside = inside and not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, x1, y0, y1 in holes)
            rim = edge is not None and any(y in (a - 1, b + 1) for a, b in rows_y) and int(width * 0.62) <= x <= int(width * 0.76)
            r, g, b = fill if inside else (edge if rim else DARK)
            line += bytes((b, g, r))
        line += b"\x00" * (row_bytes - width * 3)
        pixels += line
    header = b"BM" + struct.pack("<IHHI", 54 + len(pixels), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(pixels), 0, 0, 0, 0)
    return header + info + bytes(pixels)


class NexerelinSelectTests(unittest.TestCase):
    """Nexerelin's faction page shows four teal Select buttons at y 0.31-0.42 (EXPLORE-NEWGAME-20261011)."""

    def test_the_first_select_button_is_found_only_when_the_fleet_panel_is_up(self) -> None:
        from bridgeforge.screen_read import nexerelin_fleet_select

        h = 960
        rows = [(int(h * y), int(h * y) + 18) for y in (0.30, 0.335, 0.37, 0.405)]
        found = nexerelin_fleet_select(Bitmap(_bmp(400, h, rows)))
        self.assertIsNotNone(found)
        self.assertAlmostEqual(found[1], (rows[0][0] + rows[0][1]) / 2 / h, places=2)
        self.assertIsNone(nexerelin_fleet_select(Bitmap(_bmp(400, h, []))))

    def test_a_ui_themes_button_colour_is_known_too(self) -> None:
        from bridgeforge.screen_read import nexerelin_fleet_select

        grey = (48, 48, 45)
        page = _screen([(0.6, 0.65, y, y + 0.02) for y in (0.30, 0.335, 0.37, 0.405)], fill=grey)
        self.assertIsNone(nexerelin_fleet_select(page))
        self.assertIsNotNone(nexerelin_fleet_select(page, fills=(grey,)))


def _screen(boxes: list[tuple[float, float, float, float]], fill: tuple[int, int, int] = TEAL, size: tuple[int, int] = (640, 480)) -> Bitmap:
    """A dark picture with filled boxes, each (x0, x1, y0, y1) in client fractions."""
    width, height = size
    row = (width * 3 + 3) & ~3
    pixels = bytearray(row * height)
    for y in range(height):
        for x in range(width):
            inside = any(x0 <= x / width <= x1 and y0 <= y / height <= y1 for x0, x1, y0, y1 in boxes)
            r, g, b = fill if inside else DARK
            at = (height - 1 - y) * row + x * 3
            pixels[at:at + 3] = bytes((b, g, r))
    header = b"BM" + struct.pack("<IHHI", 54 + len(pixels), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(pixels), 0, 0, 0, 0)
    return Bitmap(header + bytes(pixels))


def _menu_pixels(height: int) -> list[tuple[int, int]]:
    """The first and last row of the menu's nine buttons, 25 apart, Continue 33 above the rest (98.11)."""
    return [(112, 112 + height), *((145 + i * 25, 145 + i * 25 + height) for i in range(8))]


BACK_TO_MENU, PLAY_MISSION = (0.403, 0.559, 0.743, 0.763), (0.609, 0.766, 0.743, 0.763)


class MissionListTests(unittest.TestCase):
    """98.11, as DIAG-AITW-SEEKER-0985a-20261224.mission-list.png shows the screen."""

    def test_the_two_buttons_side_by_side_are_the_mission_screen(self) -> None:
        self.assertTrue(mission_list_shown(_screen([BACK_TO_MENU, PLAY_MISSION])))

    def test_one_button_a_bar_across_or_buttons_elsewhere_are_not(self) -> None:
        for boxes in ([], [BACK_TO_MENU], [PLAY_MISSION], [(0.3, 0.9, 0.743, 0.763)], [(0.0, 1.0, 0.0, 1.0)],
                      [(x0, x1, 0.60, 0.62) for x0, x1, _, _ in (BACK_TO_MENU, PLAY_MISSION)]):
            with self.subTest(boxes=boxes):
                self.assertFalse(mission_list_shown(_screen(boxes)))

    def test_a_bright_scene_behind_a_button_does_not_hide_it(self) -> None:
        # The engine flare in DIAG-AITW-SEEKER-0985a-20261224.mission-list.png made button pixels (74, 108, 108).
        self.assertTrue(mission_list_shown(_screen([BACK_TO_MENU, PLAY_MISSION], fill=(74, 108, 108))))
        self.assertFalse(mission_list_shown(_screen([(0.0, 1.0, 0.0, 1.0)], fill=(74, 108, 108))))  # a nebula of that colour
        self.assertFalse(mission_list_shown(_screen([(0.3, 0.9, 0.743, 0.763)], fill=(74, 108, 108))))  # a bar across

    def test_a_themed_screen_is_read_with_its_own_fill(self) -> None:
        grey = _screen([BACK_TO_MENU, PLAY_MISSION], fill=(48, 48, 45))
        self.assertFalse(mission_list_shown(grey))
        self.assertTrue(mission_list_shown(grey, ((48, 48, 45),)))


class ScreenReadTests(unittest.TestCase):
    def test_bands_bridge_small_gaps_and_drop_short_runs(self) -> None:
        flags = [False, True, True, False, True, True, False, False, False, True]
        self.assertEqual(bands(flags, 3, 1), [(1, 5)])

    def test_the_menu_is_read_from_the_bottom_with_or_without_continue(self) -> None:
        h = 440
        nine = _menu_pixels(18)  # Continue + the eight fixed buttons
        buttons = main_menu_buttons(Bitmap(_bmp(300, h, nine)))
        self.assertEqual(len(buttons), 9)
        missions = main_menu_target(buttons, "Missions")
        self.assertAlmostEqual(missions[1], (nine[2][0] + nine[2][1]) / 2 / h, places=2)
        eight = nine[1:]
        buttons = main_menu_buttons(Bitmap(_bmp(300, h, eight)))
        self.assertAlmostEqual(main_menu_target(buttons, "New Game")[1], (eight[2][0] + eight[2][1]) / 2 / h, places=2)

    def test_a_column_where_text_cuts_buttons_in_two_is_not_chosen(self) -> None:
        # SALVOR-R2 2026-11-17, 0.98.5a-RC7 at 1920x1080: at x 0.70 the text of New Game and Load Game cut their fill in two,
        # that column had 11 bands and won, and the Continue click landed on Missions. Columns 0.66 and 0.68 read nine rows.
        h, w = 440, 300
        nine = _menu_pixels(18)
        x = int(w * 0.70)
        cuts = tuple((x - 3, x + 3, a + 7, a + 11) for a, _b in nine[3:5])
        buttons = main_menu_buttons(Bitmap(_bmp(w, h, nine, cuts)))
        self.assertEqual(len(buttons), 9)
        self.assertAlmostEqual(main_menu_target(buttons, "Continue")[1], (nine[0][0] + nine[0][1]) / 2 / h, places=2)
        self.assertAlmostEqual(main_menu_target(buttons, "Missions")[1], (nine[2][0] + nine[2][1]) / 2 / h, places=2)

    def test_a_column_that_reads_as_the_menu_beats_one_with_a_stray_band(self) -> None:
        # Review of 98.11: without a save, a teal patch under Quit at x 0.70 made nine bands there and that column won.
        eight = _menu_pixels(18)[1:]
        w, h = 300, 440
        x, below = int(w * 0.70), eight[-1][0] + 25
        for wide in (2, w):  # only that column, then every column: nothing left to tell them apart
            bitmap = Bitmap(_bmp(w, h, [*eight, (below, below + 18)], ((0, x - 3, below, below + 18), (x + 3, w, below, below + 18)) if wide == 2 else ()))
            target = main_menu_target(main_menu_buttons(bitmap), "Missions")
            if wide == 2:
                self.assertAlmostEqual(target[1], (eight[1][0] + eight[1][1]) / 2 / h, places=2)
            else:
                self.assertIsNone(target)

    def test_too_few_buttons_gives_nothing(self) -> None:
        self.assertIsNone(main_menu_target([(0.7, 0.5)] * 3, "Missions"))

    def test_more_bands_than_the_menu_has_give_nothing(self) -> None:
        # 98.11, RC9NC-LIVE3-0985a-20261126: two extra bands below Load Game shifted "Missions" onto "Load Game", and the
        # harness's next clicks loaded a save. Only eight buttons, or nine with Continue, can be named.
        rows = main_menu_rows(11)
        for count in (10, 11):
            for name in ("Missions", "New Game", "Continue"):
                self.assertIsNone(main_menu_target(rows[:count], name), (count, name))
        self.assertEqual(main_menu_target(rows[:9], "Missions"), rows[2])
        self.assertEqual(main_menu_target(rows[:9], "Continue"), rows[0])
        eight = main_menu_rows(8)
        self.assertEqual(main_menu_target(eight, "Missions"), eight[1])
        self.assertIsNone(main_menu_target(eight, "Continue"))

    def test_the_spacing_measured_on_rc10_is_the_menus(self) -> None:
        # Tops of the button rows, 1280x960: RC10HINT-20261225-G6 and -G7.
        for tops in ((358, 388, 410, 433, 456, 478, 501, 524, 546), (357, 388, 410, 433, 456, 478, 501, 524, 546)):
            rows = [(0.7, y / 960) for y in tops]
            self.assertTrue(main_menu_spaced(rows))
            self.assertTrue(main_menu_spaced(rows[1:]))  # no save, so no Continue

    def test_a_stray_band_or_a_lost_one_is_not_the_menus_spacing(self) -> None:
        nine, eight = main_menu_rows(9), main_menu_rows(8)
        below = (0.72, eight[-1][1] + 0.05)
        wrong = {"a stray band below eight": [*eight, below], "a stray band far below": [*eight, (0.72, 0.99)], "a stray band far above": [(0.72, 0.05), *eight],
                 "a stray band between": [*eight[:4], (0.72, eight[3][1] + 0.025), *eight[4:]], "seven": eight[:7], "none": [],
                 "one place twice": [(0.72, 0.5)] * 8, **{f"nine without row {i}": nine[:i] + nine[i + 1:] for i in range(1, 9)}}
        for name, rows in wrong.items():
            with self.subTest(name):
                self.assertFalse(main_menu_spaced(rows))
                self.assertIsNone(main_menu_target(rows, "Missions"))
        self.assertTrue(main_menu_spaced(nine[1:]))  # Continue lost: the eight left still name every button rightly


class ThemedFillTests(unittest.TestCase):
    """104.12, RC10LV-G14-0985a-20261221: RemnantPad and S-TechPad set buttonBgDark [65,65,60,190]; the menu's buttons read
    (49,49,45) on screen, the teal test found no band, and the harness's retry quit the game from the main menu."""

    NINE = _menu_pixels(18)

    def test_a_fill_is_the_settings_colour_times_its_alpha(self) -> None:
        from bridgeforge.screen_read import blended_fill, is_button_fill

        self.assertEqual(blended_fill([65, 65, 60, 190]), (48, 48, 45))
        self.assertTrue(is_button_fill(*blended_fill([31, 94, 112, 175])))  # vanilla RC10's buttonBgDark passes the teal test

    def test_a_themed_menu_is_read_only_with_its_fill(self) -> None:
        from bridgeforge.screen_read import blended_fill

        grey = Bitmap(_bmp(300, 440, self.NINE, fill=(49, 49, 45)))
        self.assertEqual(main_menu_buttons(grey), [])
        buttons = main_menu_buttons(grey, (blended_fill([65, 65, 60, 190]),))
        self.assertEqual(len(buttons), 9)
        self.assertAlmostEqual(main_menu_target(buttons, "Missions")[1], (self.NINE[2][0] + self.NINE[2][1]) / 2 / 440, places=2)
        self.assertEqual(len(main_menu_buttons(Bitmap(_bmp(300, 440, self.NINE)), ((48, 48, 45),))), 9)  # teal still reads

    def test_a_buttons_anti_aliased_edge_does_not_join_it_to_the_next(self) -> None:
        # G14's screenshot: (37,36,36) at a button's edge, 3-5 dark rows between buttons. Counted as fill, the edges left gaps the
        # band reader bridges, two buttons read as one tall band, and the shorter bands were dropped as cut by text.
        rows = _menu_pixels(19)  # five rows between buttons: edge, three dark, edge
        edged = Bitmap(_bmp(300, 440, rows, fill=(49, 49, 45), edge=(37, 36, 36)))
        self.assertEqual(len(main_menu_buttons(edged, ((48, 48, 45),))), 9)

    def test_another_grey_is_not_taken_for_the_theme(self) -> None:
        light = Bitmap(_bmp(300, 440, self.NINE, fill=(90, 90, 85)))
        self.assertEqual(main_menu_buttons(light, ((48, 48, 45),)), [])


if __name__ == "__main__":
    unittest.main()

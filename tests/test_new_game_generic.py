"""ROADMAP item 73 G1: the generic New Game fallback, on synthetic screenshots and fake hands (no game)."""
from __future__ import annotations

import struct
import unittest
from unittest import mock

from bridgeforge.live import live_run
from bridgeforge.new_game_generic import OPTION_ROWS, OPTION_SPACING, run_pages
from bridgeforge.screen_read import OPTION_TEXT, Bitmap, confirm_button, option_texts, page_fingerprint, pages_differ
from tests.support import resolved_temp_dir

TEAL, DARK, GREY = (40, 95, 120), (5, 8, 12), (140, 140, 150)
W, H = 320, 240


def bmp(rects: list[tuple[float, float, float, float, tuple[int, int, int]]], base: tuple[int, int, int] = DARK) -> Bitmap:
    """A bottom-up 24-bit BMP with filled rectangles given as client fractions (x0, y0, x1, y1, colour)."""
    row_bytes = (W * 3 + 3) & ~3
    pixels = bytearray()
    for y in reversed(range(H)):
        line = bytearray()
        for x in range(W):
            r, g, b = base
            for x0, y0, x1, y1, colour in rects:
                if x0 * W <= x < x1 * W and y0 * H <= y < y1 * H:
                    r, g, b = colour
            line += bytes((b, g, r))
        pixels += line + b"\x00" * (row_bytes - W * 3)
    header = b"BM" + struct.pack("<IHHI", 54 + len(pixels), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(pixels), 0, 0, 0, 0)
    return Bitmap(header + info + bytes(pixels))


CONFIRM_PAGE = bmp([(0.60, 0.80, 0.80, 0.86, TEAL)])
TEXT_PAGE = bmp([(0.25, 0.55, 0.45, 0.70, GREY)])
THIRD_PAGE = bmp([(0.50, 0.10, 0.95, 0.50, GREY)])
OTHER_PAGE = bmp([(0.10, 0.10, 0.60, 0.40, GREY)])


PLANET = (150, 90, 20)


def dialog(widths: list[float], planet: float | None = None) -> Bitmap:
    """A text dialog with one option line per width (client fraction), and a planet drifting behind it at x `planet`."""
    behind = [(planet, 0.30, planet + 0.25, 0.95, PLANET)] if planet is not None else []
    return bmp(behind + [(0.28, 0.61 + n * 0.0201 * 2, 0.28 + w, 0.625 + n * 0.0201 * 2, OPTION_TEXT) for n, w in enumerate(widths)])


class ScreenTests(unittest.TestCase):
    def test_each_option_line_is_found_where_its_text_stands(self) -> None:
        found = option_texts(dialog([0.20, 0.06], planet=0.27))
        self.assertEqual(len(found), 2)
        self.assertAlmostEqual(found[0][0], 0.38, delta=0.01)
        self.assertAlmostEqual(found[1][0], 0.31, delta=0.01)
        self.assertAlmostEqual(found[1][1] - found[0][1], 0.04, delta=0.01)
        self.assertEqual(option_texts(TEXT_PAGE), [])

    def test_the_confirm_button_is_the_lowest_fill_in_the_lower_right_and_centred(self) -> None:
        page = bmp([(0.60, 0.60, 0.80, 0.66, TEAL), (0.60, 0.80, 0.80, 0.86, TEAL), (0.66, 0.30, 0.76, 0.36, TEAL)])
        x, y = confirm_button(page)
        self.assertAlmostEqual(x, 0.70, delta=0.02)
        self.assertAlmostEqual(y, 0.83, delta=0.02)

    def test_a_green_story_point_button_beside_a_teal_cancel_is_the_confirm(self) -> None:
        green, cancel = (45, 65, 35), (0.60, 0.60, 0.72, 0.66, TEAL)
        x, y = confirm_button(bmp([(0.46, 0.60, 0.58, 0.66, green), cancel]))
        self.assertAlmostEqual(x, 0.52, delta=0.02)
        self.assertAlmostEqual(y, 0.63, delta=0.02)
        for other in ((0.46, 0.80, 0.58, 0.86, green), (0.57, 0.60, 0.58, 0.66, green), (0.10, 0.60, 0.22, 0.66, green)):
            with self.subTest(other=other):  # another row, a sliver, too far away
                self.assertAlmostEqual(confirm_button(bmp([other, cancel]))[0], 0.66, delta=0.02)

    def test_no_button_on_a_text_page_or_for_a_fill_only_in_the_upper_half(self) -> None:
        self.assertIsNone(confirm_button(TEXT_PAGE))
        self.assertIsNone(confirm_button(bmp([(0.66, 0.30, 0.76, 0.36, TEAL)])))

    def test_a_teal_map_icon_behind_a_menu_is_no_button(self) -> None:
        icon = (0.63, 0.84, 0.65, 0.87, TEAL)  # RC10X-20261226-ICE: a station behind UNGP's menu, clicked as its Confirm on every visit
        self.assertIsNone(confirm_button(bmp([icon])))
        x, y = confirm_button(bmp([icon, (0.60, 0.60, 0.68, 0.66, TEAL)]))  # a real button above it is still found
        self.assertAlmostEqual(x, 0.64, delta=0.02)
        self.assertAlmostEqual(y, 0.63, delta=0.02)

    def test_a_button_cut_by_its_text_is_still_wide_enough(self) -> None:
        letters = [(0.60 + n * 0.01, 0.82, 0.605 + n * 0.01, 0.84, GREY) for n in range(8)]
        self.assertAlmostEqual(confirm_button(bmp([(0.60, 0.80, 0.68, 0.86, TEAL)] + letters))[1], 0.83, delta=0.02)

    def test_pages_differ_only_when_the_picture_changed(self) -> None:
        self.assertFalse(pages_differ(page_fingerprint(TEXT_PAGE), page_fingerprint(bmp([(0.25, 0.55, 0.45, 0.70, GREY)]))))
        self.assertTrue(pages_differ(page_fingerprint(TEXT_PAGE), page_fingerprint(OTHER_PAGE)))


class Script:
    """Serves the screens in order; a click moves to the next one unless `frozen`."""

    def __init__(self, screens: list[Bitmap], frozen: bool = False) -> None:
        self.screens, self.index, self.frozen = screens, 0, frozen
        self.clicks: list[tuple[float, float]] = []

    def capture(self) -> Bitmap:
        return self.screens[min(self.index, len(self.screens) - 1)]

    def click(self, fx: float, fy: float) -> None:
        self.clicks.append((fx, fy))
        if not self.frozen:
            self.index += 1


class RunPagesTests(unittest.TestCase):
    def _run(self, script: Script, done=lambda: False, **kwargs):
        return run_pages(script.click, lambda _s: None, script.capture, done, **kwargs)

    def test_a_confirm_button_is_clicked_then_the_first_option_row_of_a_text_page(self) -> None:
        script = Script([CONFIRM_PAGE, TEXT_PAGE, OTHER_PAGE])
        steps = self._run(script, done=lambda: script.index >= 3, max_pages=4)
        self.assertEqual([s.action for s in steps[:3]], ["confirm", "row", "row"])
        self.assertAlmostEqual(script.clicks[0][0], 0.70, delta=0.02)
        self.assertEqual(script.clicks[1], OPTION_ROWS[0])
        self.assertEqual(steps[-1].action, "done")

    def test_a_row_that_changes_nothing_moves_to_the_next_row_and_a_frozen_page_ends_the_loop(self) -> None:
        script = Script([TEXT_PAGE], frozen=True)
        steps = self._run(script, max_pages=12)
        self.assertEqual(steps[-1].action, "stuck")
        self.assertEqual(script.clicks[:3], list(OPTION_ROWS))
        self.assertLess(len(steps), 12)

    def test_a_confirm_button_that_does_nothing_falls_back_to_a_row(self) -> None:
        script = Script([CONFIRM_PAGE], frozen=True)
        steps = self._run(script, max_pages=4)
        self.assertEqual([s.action for s in steps[:4]], ["confirm", "row", "confirm", "row"])
        self.assertEqual(script.clicks[1], OPTION_ROWS[0])
        self.assertEqual(script.clicks[3], OPTION_ROWS[1])

    def test_an_option_that_comes_back_to_its_page_gets_the_next_option(self) -> None:
        # ROADMAP-3 104.36, RC10UNB-20261226-G2: the menu's first option opens a dialog whose confirm returns to the menu.
        class Menu(Script):
            started = False

            def click(self, fx: float, fy: float) -> None:
                self.clicks.append((fx, fy))
                if self.index == 1:
                    self.index = 0  # the dialog's confirm: back to the menu
                elif fy < OPTION_ROWS[0][1] + OPTION_SPACING / 2:
                    self.index = 1  # option 1 opens the dialog
                else:
                    self.started = True  # option 2 starts the game

        script = Menu([TEXT_PAGE, CONFIRM_PAGE])
        steps = self._run(script, done=lambda: script.started)
        self.assertEqual([s.action for s in steps], ["row", "confirm", "row", "done"])
        self.assertAlmostEqual(script.clicks[2][1], OPTION_ROWS[0][1] + OPTION_SPACING, places=3)

    def test_a_short_option_is_clicked_on_its_text_while_a_planet_drifts_behind_it(self) -> None:
        # ROADMAP-3 104.43, RC10M-20261226-G20: ten clicks at x 0.40 missed "Frigates (A-R)", which ends at 0.34.
        class Drifting(Script):
            drift = 0

            def capture(self) -> Bitmap:
                self.drift += 1
                return dialog([0.06, 0.05], planet=0.05 * self.drift)

            def click(self, fx: float, fy: float) -> None:
                self.clicks.append((fx, fy))
                self.index += 0.28 <= fx <= 0.34

        script = Drifting([])
        steps = self._run(script, done=lambda: script.index >= 1)
        self.assertEqual([s.action for s in steps], ["option", "done"])

    def test_a_dialog_that_comes_back_gets_its_next_option_and_ends_as_stuck(self) -> None:
        script = Script([dialog([0.06, 0.05])], frozen=True)
        steps = self._run(script)
        self.assertEqual([s.action for s in steps], ["option"] * 4 + ["stuck"])
        self.assertLess(script.clicks[0][1], script.clicks[1][1])
        self.assertEqual(script.clicks[:2], script.clicks[2:])

    def test_different_pages_each_get_their_first_option(self) -> None:
        script = Script([TEXT_PAGE, OTHER_PAGE, THIRD_PAGE])
        self._run(script, max_pages=3)
        self.assertEqual(script.clicks, [OPTION_ROWS[0]] * 3)

    def test_an_unreadable_screen_ends_the_loop_without_clicking(self) -> None:
        steps = run_pages(lambda *_: self.fail("clicked"), lambda _s: None, lambda: None, lambda: False)
        self.assertEqual([s.action for s in steps], ["unreadable"])

    def test_done_before_the_first_page_clicks_nothing(self) -> None:
        script = Script([TEXT_PAGE])
        steps = self._run(script, done=lambda: True)
        self.assertEqual([s.action for s in steps], ["done"])
        self.assertEqual(script.clicks, [])

    def test_one_screenshot_per_page_is_kept(self) -> None:
        script = Script([CONFIRM_PAGE, TEXT_PAGE, OTHER_PAGE])
        with resolved_temp_dir() as base:
            steps = self._run(script, max_pages=3, shots_dir=base / "shots")
            shots = sorted(p.name for p in (base / "shots").iterdir())
            self.assertEqual(shots, ["page-01.bmp", "page-02.bmp", "page-03.bmp"])
            self.assertEqual(Bitmap.load(base / "shots" / "page-01.bmp").width, W)
            self.assertTrue(all(s.shot for s in steps))


class DriveFallbackTests(unittest.TestCase):
    """live_run.drive: a default flow that stops on a mod's own page is continued by the generic flow."""

    def _drive(self, reaches_campaign: bool, flow: str = "default", armed: bool = False):
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            armed_line = "BF-PROBE|0.3.18|campaign-armed|INFO|campaign|first checks after 1 in-game day\n" if armed else ""
            log.write_text("1 [main] INFO  Reading save data from [x]\n" + armed_line, encoding="utf-8")
            script = Script([CONFIRM_PAGE, TEXT_PAGE], frozen=False)

            def click(fx: float, fy: float) -> None:
                script.click(fx, fy)
                if reaches_campaign and script.index >= 2:
                    with log.open("a", encoding="utf-8") as handle:
                        handle.write("BF-PROBE|0.2.23|probe|INFO|campaign|END\n")

            hands = live_run.Hands(click=click, key=lambda _vk: None, scroll=lambda *_a: None, sleep=lambda _s: None,
                                   geometry=lambda: (1, 0, 0, 1280, 960))
            with mock.patch.object(live_run, "_screen", lambda _h: script.capture()), \
                    mock.patch.object(live_run, "new_game", lambda *_a, **_k: None), \
                    mock.patch.object(live_run, "new_game_flow_for", lambda _text: flow), \
                    mock.patch.object(live_run, "wait_for", self._fake_wait(log)):
                result = live_run.drive(log, hands, menu_timeout=0.2, campaign_timeout=0.4, combat_timeout=0.2, new_game_grace=0.1)
            return result, script, base

    @staticmethod
    def _fake_wait(log):
        observe = live_run.wait_for
        def wait(_log, marker, _timeout, _hands, since=0, poll=1.0):
            return observe(log, marker, 0, _hands, since=since, poll=poll)
        return wait

    def test_the_generic_flow_runs_after_the_fixed_flow_and_its_stage_is_recorded(self) -> None:
        result, script, _ = self._drive(reaches_campaign=True)
        self.assertIn("new-game-generic", " ".join(result.stages))
        self.assertIn(OPTION_ROWS[0], script.clicks)

    def test_a_generic_flow_that_does_not_help_still_ends_as_stuck_naming_the_attempt(self) -> None:
        result, _, _ = self._drive(reaches_campaign=False)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))
        self.assertIn("generic New Game flow was tried", result.detail)

    def test_a_dialog_over_a_nexerelin_campaign_is_answered_but_not_nexerelins_own_pages(self) -> None:
        # 104.59, RC10X-20261226-TERRA2: "Your fleet does not have enough personnel" paused a campaign that was already up
        result, script, _ = self._drive(reaches_campaign=True, flow="nexerelin", armed=True)
        self.assertIn("campaign", result.stages)
        self.assertTrue(script.clicks)
        result, script, _ = self._drive(reaches_campaign=True, flow="nexerelin", armed=False)
        self.assertEqual((result.verdict, result.stage), ("LIVE_STUCK", "new-game"))
        self.assertEqual(script.clicks, [])
        self.assertNotIn("generic", result.detail)

    def test_an_unreadable_screen_gets_no_fallback(self) -> None:
        with resolved_temp_dir() as base:
            log = base / "run.stdout.log"
            log.write_text("1 [main] INFO  Reading save data from [x]\n", encoding="utf-8")
            hands = live_run.Hands(click=lambda *_: None, key=lambda _v: None, scroll=lambda *_: None, sleep=lambda _s: None)
            result = live_run.drive(log, hands, menu_timeout=0.2, campaign_timeout=0.4, new_game_grace=0.1)
        self.assertNotIn("generic", result.detail or "")


class LiveLimitTests(unittest.TestCase):
    def test_a_live_run_uses_the_walkers_own_page_limit(self) -> None:
        with mock.patch("bridgeforge.new_game_generic.run_pages", return_value=[]) as pages:
            live_run.generic_new_game(mock.Mock(geometry=(0, 0, 1, 1)), lambda: False)
        self.assertEqual((len(pages.call_args.args), set(pages.call_args.kwargs)), (4, {"shots_dir", "fills"}))


if __name__ == "__main__":
    unittest.main()

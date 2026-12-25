"""98.11: reading and clicking the main menu (bridgeforge/live/main_menu.py), against scripted screen readings."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.live import live_run, main_menu
from tests.support import main_menu_rows

FALLBACK = (0.5, 0.5)


def _bands(count: int) -> list[tuple[float, float]]:
    return main_menu_rows(count)


class _Screen:
    """Hands whose screen reads as the given band counts, one per read (the last repeats); clicks are recorded."""

    def __init__(self, counts: list[int | None]):
        self.counts, self.clicks = list(counts), []

    def read(self, _hands):
        count = self.counts.pop(0) if len(self.counts) > 1 else self.counts[0]
        return None if count is None else _bands(count)

    def hands(self) -> live_run.Hands:
        return live_run.Hands(click=lambda fx, fy: self.clicks.append((fx, fy)), key=lambda v: None, scroll=lambda *a: None,
                              sleep=lambda s: None, front=lambda: None, geometry=lambda: (0, 0, 0, 1920, 1440))


def _with(screen: _Screen):
    return mock.patch.object(main_menu, "_menu_buttons", screen.read)


class MenuPointTests(unittest.TestCase):
    def test_a_reading_that_is_not_a_menu_yet_is_read_again_not_refused(self) -> None:
        # Review of 98.11: a steady reading of a few bands (a menu sliding in, another screen) is not a misread menu.
        screen = _Screen([5, 5, 9, 9])
        with _with(screen):
            self.assertEqual(main_menu.menu_point(screen.hands(), "Missions", FALLBACK), _bands(9)[2])
        never = _Screen([3])
        with _with(never):
            self.assertEqual(main_menu.menu_point(never.hands(), "Missions", FALLBACK), FALLBACK)  # the old fallback stands

    def test_a_steady_menu_with_too_many_bands_is_refused(self) -> None:
        screen = _Screen([11])
        with _with(screen), self.assertRaisesRegex(main_menu.MenuMisread, "read as 11 buttons, not 8 or 9"):
            main_menu.menu_point(screen.hands(), "Missions", FALLBACK)

    def test_the_right_count_with_another_spacing_is_refused(self) -> None:
        # Eight buttons and a stray band below Quit would name "New Game" as "Missions"; nine that lost Quit, "Tutorials".
        for rows in ([*_bands(8), (0.72, 0.30 + 0.05 * 8)], _bands(9)[:8]):
            hands = _Screen([0]).hands()
            with self.subTest(rows=rows), mock.patch.object(main_menu, "_menu_buttons", lambda _hands, rows=rows: rows), \
                    self.assertRaisesRegex(main_menu.MenuMisread, f"{len(rows)} buttons that are not spaced as the menu's are"):
                main_menu.menu_point(hands, "Missions", FALLBACK)

    def test_a_misread_menu_that_never_holds_still_gets_no_blind_click(self) -> None:
        # Review of the spacing rule: ten unsteady readings fell through to the measured point, New Game at 1920x1080.
        shift = [0.0]

        def read(_hands):
            shift[0] += 0.0005
            return [(x, y + shift[0]) for x, y in [*_bands(8), (0.72, 0.30 + 0.05 * 8)]]

        with mock.patch.object(main_menu, "_menu_buttons", read), self.assertRaisesRegex(main_menu.MenuMisread, "never held still"):
            main_menu.menu_point(_Screen([0]).hands(), "Missions", FALLBACK)

    def test_a_window_that_cannot_be_read_gets_no_blind_click(self) -> None:
        with _with(_Screen([None])), self.assertRaisesRegex(main_menu.MenuMisread, "could not be read in 10 of 10 tries, so 'Missions' was not clicked"):
            main_menu.menu_point(_Screen([None]).hands(), "Missions", FALLBACK)
        with _with(_Screen([0, None])), self.assertRaisesRegex(main_menu.MenuMisread, "in 9 of 10 tries"):  # one read of nothing is no better
            main_menu.menu_point(_Screen([None]).hands(), "Missions", FALLBACK)

    def test_a_window_that_is_gone_is_not_called_unreadable(self) -> None:
        # Review of 98.11: a crash during these reads was reported as an unreadable screen, without the log's last lines (93.50).
        from bridgeforge.live.window_gone import GameWindowGone

        def gone():
            raise GameWindowGone("the game window is gone")

        hands = live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None, geometry=gone)
        for read in (lambda: main_menu.menu_point(hands, "Missions", FALLBACK), lambda: main_menu.mission_list_up(hands)):
            with self.assertRaises(GameWindowGone):
                read()

    def test_a_few_failed_pictures_are_read_past(self) -> None:
        screen = _Screen([None, None, 9, None, 9])
        with _with(screen):
            self.assertEqual(main_menu.menu_point(screen.hands(), "Missions", FALLBACK), _bands(9)[2])

    def test_without_a_window_to_read_the_measured_point_stands(self) -> None:
        hands = live_run.Hands(click=lambda *_: None, key=lambda _: None, scroll=lambda *_: None, sleep=lambda _: None)
        self.assertEqual(main_menu.menu_point(hands, "Missions", FALLBACK), FALLBACK)


class ClickMenuTests(unittest.TestCase):
    def test_a_menu_still_up_after_the_click_is_not_taken_for_gone(self) -> None:
        # Review of 98.11: after a good click the menu still read as ten bands; it is not gone, so the next attempt reads it
        # again, and a misread menu is refused instead of a Play click landing on it.
        screen = _Screen([9, 9, 10, 10, 10])
        with _with(screen), self.assertRaises(main_menu.MenuMisread):
            main_menu.click_menu(screen.hands(), "Missions", FALLBACK)
        self.assertEqual(screen.clicks, [_bands(9)[2]])

    def test_a_menu_that_gives_way_is_gone_after_one_click(self) -> None:
        screen = _Screen([9, 9, 0])
        with _with(screen):
            self.assertTrue(main_menu.click_menu(screen.hands(), "New Game", FALLBACK))
        self.assertEqual(screen.clicks, [_bands(9)[3]])


class MenuShownTests(unittest.TestCase):
    def test_eight_bands_or_more_are_a_menu_and_fewer_are_not(self) -> None:
        for count, shown in ((8, True), (9, True), (11, True), (7, False)):
            screen = _Screen([count])
            with self.subTest(count=count), _with(screen):
                self.assertIs(main_menu._main_menu_shown(screen.hands()), shown)

    def test_one_unreadable_picture_is_read_again_and_two_are_not_a_missing_menu(self) -> None:
        # Review of 98.23 k: "no menu" sends Escape, Exit and OK again, so a picture that failed must not mean that.
        for counts, shown in (([None, 9], True), ([None], None), ([0, None, 0], False)):
            screen = _Screen(counts)
            with self.subTest(counts=counts), _with(screen):
                self.assertIs(main_menu._main_menu_shown(screen.hands()), shown)


class ReadScreenTests(unittest.TestCase):
    def _read(self, outcomes: list[bool]):
        from tests.test_screen_read import _bmp

        calls: list[bool] = []

        def capture(_geometry, path) -> bool:
            calls.append(outcomes[len(calls)])
            if calls[-1]:
                path.write_bytes(_bmp(300, 400, [(110, 128)]))
            return calls[-1]

        with mock.patch("bridgeforge.game_click.capture_client", capture):
            return main_menu.read_screen(_Screen([None]).hands()), len(calls)

    def test_a_failed_capture_is_tried_again_and_then_given_up(self) -> None:
        bitmap, calls = self._read([False, True])
        self.assertEqual((bitmap.width if bitmap else None, calls), (300, 2))
        self.assertEqual(self._read([False] * 9), (None, main_menu.CAPTURE_TRIES))


THEME = ('{\n\t#"buttonBgDark":[200,0,0,255], # an old value, commented out\n\t# was: "buttonText":[1,1,1], "buttonBgDark":[90,10,10,255],\n'
         '\t"buttonBgDark":[65,65,60,190],\n}\n')


def _rig(root, mods: dict[str, str | None], enabled: list[str]):
    """A rig whose mods/ holds one folder per id, with a data/config/settings.json when its text is given."""
    import json

    from tests.support import write_text as _write

    for mod_id, settings in mods.items():  # mod_info with a trailing comma, as RemnantPad's and S-TechPad's (strict JSON fails)
        _write(root / "mods" / mod_id / "mod_info.json", '{\n\t"id":"%s",\n\t"name":"x",\n}\n' % mod_id)
        if settings is not None:
            _write(root / "mods" / mod_id / "data" / "config" / "settings.json", settings)
    _write(root / "mods" / "enabled_mods.json", json.dumps({"enabledMods": enabled}))
    return root


class ThemedFillsTests(unittest.TestCase):
    """104.12: the main menu's fill follows buttonBgDark, which a UI theme mod overrides (RC10LV-G14-0985a-20261221)."""

    def test_an_enabled_theme_gives_its_fill_and_a_disabled_one_does_not(self) -> None:
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as root:
            rig = _rig(root, {"pad": THEME, "plain": None, "off": THEME.replace("65,65,60", "90,10,10")}, ["pad", "plain"])
            self.assertEqual(main_menu.themed_button_fills(rig), ((48, 48, 45),))
            _rig(root, {}, ["plain"])
            self.assertEqual(main_menu.themed_button_fills(rig), ())

    def test_the_key_is_found_where_starsector_accepts_it(self) -> None:
        from tests.support import resolved_temp_dir

        for settings in ('{"buttonBgDark":[65,65,60,190]}', '{\n\t"a":1, "buttonBgDark":[65,65,60,190],\n}',
                         '{\n\tbuttonBgDark:[65.0, 65.0, 60.0, 190.0],\n}'):
            with self.subTest(settings=settings), resolved_temp_dir() as root:
                self.assertEqual(main_menu.themed_button_fills(_rig(root, {"pad": settings}, ["pad"])), ((48, 48, 45),))

    def test_a_near_black_theme_is_not_taken_for_a_fill(self) -> None:
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as root:
            rig = _rig(root, {"dark": '{"buttonBgDark":[65,65,60,10]}', "black": '{"buttonBgDark":[5,5,5,255]}'}, ["dark", "black"])
            self.assertEqual(main_menu.themed_button_fills(rig), ())

    def test_malformed_lists_and_ids_give_no_fill_and_never_raise(self) -> None:
        import json

        from tests.support import resolved_temp_dir
        from tests.support import write_text as _write

        with resolved_temp_dir() as root:
            rig = _rig(root, {"pad": THEME}, ["pad"])
            _write(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": [["pad"], {"a": 1}, "pad"]}))
            self.assertEqual(main_menu.themed_button_fills(rig), ((48, 48, 45),))
            _write(rig / "mods" / "odd" / "mod_info.json", '{"id": ["pad"]}')
            _write(rig / "mods" / "odd" / "data" / "config" / "settings.json", THEME.replace("65,65,60", "90,10,10"))
            self.assertEqual(main_menu.themed_button_fills(rig), ((48, 48, 45),))
            with mock.patch.object(main_menu, "_themed_button_fills", side_effect=PermissionError("denied")):
                self.assertEqual(main_menu.themed_button_fills(rig), ())
            with mock.patch.object(main_menu, "_themed_button_fills", side_effect=TypeError("unhashable type: 'list'")):
                self.assertEqual(main_menu.themed_button_fills(rig), ())

    def test_real_hands_carry_the_rigs_fills(self) -> None:
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as root:
            self.assertEqual(live_run.real_hands(_rig(root, {"pad": THEME}, ["pad"])).button_fills, ((48, 48, 45),))

    def test_a_rig_without_a_mod_list_gives_no_fill(self) -> None:
        from tests.support import resolved_temp_dir

        with resolved_temp_dir() as root:
            self.assertEqual(main_menu.themed_button_fills(root), ())

    def test_the_menu_check_reads_a_themed_menu_with_the_hands_fill(self) -> None:
        from bridgeforge.screen_read import blended_fill
        from tests.test_screen_read import _bmp

        def capture(_geometry, path) -> bool:
            path.write_bytes(_bmp(300, 400, [(110 + i * 25, 128 + i * 25) for i in range(9)], fill=(49, 49, 45)))
            return True

        screen = _Screen([None])
        plain = screen.hands()
        themed = live_run.Hands(**{**plain.__dict__, "button_fills": (blended_fill([65, 65, 60, 190]),)})
        with mock.patch("bridgeforge.game_click.capture_client", capture):
            self.assertIs(main_menu._main_menu_shown(themed), True)
            self.assertIs(main_menu._main_menu_shown(plain), False)
        # A live run reads the menu through the recording hands (96.9), which must carry the fills on.
        recorded = live_run.recording(themed, Path("no-such.log"), [])
        self.assertEqual(recorded.button_fills, themed.button_fills)


if __name__ == "__main__":
    unittest.main()

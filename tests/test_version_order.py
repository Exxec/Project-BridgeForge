"""One order for releases (ROADMAP-3 106.3, area 6 B1). The versions are real ones from the owner's release inventory."""
from __future__ import annotations

import unittest

from bridgeforge.version_order import (NEWER, OLDER, SAME, UNCLEAR, compare_releases, game_version_key, has_number, is_our_build,
                                       mod_version_key)


class ModVersionTests(unittest.TestCase):
    def assert_ascending(self, *versions: str) -> None:
        for older, newer in zip(versions, versions[1:]):
            with self.subTest(older=older, newer=newer):
                self.assertLess(mod_version_key(older), mod_version_key(newer))
                self.assertEqual(compare_releases(older, "", newer, ""), OLDER)
                self.assertEqual(compare_releases(newer, "", older, ""), NEWER)

    def test_numbers_letters_and_padding(self) -> None:
        self.assert_ascending("0", "0.0.1", "0.9.47", "1.9", "1.9f", "1.10", "1.10.2")
        self.assert_ascending("6.9", "6.9a", "6.9b", "6.9.1")
        self.assert_ascending("1.18", "1.18z", "1.18aa", "1.18.3af")
        self.assert_ascending("1.0a", "1.0a.2", "1.0.b")

    def test_a_padded_part_is_a_decimal_place(self) -> None:
        self.assert_ascending("1.0", "1.01", "1.07", "1.1", "1.2", "1.15.1")
        self.assert_ascending("2025-03-29", "2025-07-06", "2025-07-06b", "2025-10-01")

    def test_pre_releases_come_before_their_release(self) -> None:
        self.assert_ascending("0.8.3 Dev 2", "0.8.3 alpha", "0.8.3-beta.4", "0.8.3-beta.8", "0.8.3-RC1", "0.8.3rc2", "0.8.3", "0.8.3a", "0.8.3HF1")
        self.assert_ascending("1.5.1 Pre-Alpha", "1.5.1 alpha", "1.5.1")
        self.assert_ascending("Alpha 0.08", "0.08")
        self.assert_ascending("1.86", "1.87-RC3", "1.87-RC4.8", "1.87")

    def test_the_same_release_written_differently(self) -> None:
        for a, b in (("1", "1.0.0"), ("v1.2", "1.2"), ("v. 8.5", "8.5"), ("1.0.3 release", "1.0.3"), ("1.0", "1.0+bf.2"), ("2.1.b", "2.1b")):
            with self.subTest(a=a, b=b):
                self.assertEqual(compare_releases(a, "", b, ""), SAME)

    def test_words_no_order_is_known_for_are_unclear(self) -> None:
        for a, b in (("2.5", "2.5 Gramada"), ("1.3.4-Bugatti Edition", "1.3.4"), ("versions are for suckers", "1.0"), ("", ""),
                     ("0.2.1", "0.2.1-0.98a-revival")):
            with self.subTest(a=a, b=b):
                self.assertEqual(compare_releases(a, "", b, ""), UNCLEAR)
        self.assertFalse(has_number("tupac fan club"))
        self.assertLess(mod_version_key("tupac fan club"), mod_version_key("0.0"))

    def test_no_version_is_not_the_same_version(self) -> None:
        for text in ("unversioned", "final", "tupac fan club"):
            with self.subTest(text=text):
                self.assertEqual(compare_releases(text, "0.95.1a", text, "0.98a"), OLDER)  # the game says it
                self.assertEqual(compare_releases(text, "0.98a", text, "0.98a"), UNCLEAR if text == "unversioned" else SAME)
                self.assertEqual(compare_releases(text, "", text, "0.98a"), UNCLEAR)

    def assert_two_readings(self, a: str, b: str) -> None:
        """No game version settles it: a modpack may have edited it."""
        for a_game, b_game in (("0.98a", "0.98a"), ("0.95a", "0.98a"), ("0.98a", "0.95a")):
            with self.subTest(a=a, b=b, a_game=a_game):
                self.assertEqual(compare_releases(a, a_game, b, b_game), UNCLEAR)

    def test_a_decimal_or_a_count(self) -> None:
        self.assert_two_readings("1.2", "1.15")
        self.assert_two_readings("0.11 Alpha test", "0.4 Alpha test")
        self.assert_two_readings("1.1", "1.10")
        self.assert_ascending("1.9", "1.10", "1.11")
        self.assert_ascending("1.2.0", "1.15.0")  # three parts are counts
        self.assert_ascending("1.15", "2.2")

    def test_b2_beside_the_plain_release_may_be_a_beta(self) -> None:
        self.assert_two_readings("1.0", "1.0b2")
        self.assert_two_readings("1.0-RC1", "1.0b2")
        self.assert_ascending("0.9.5b2", "0.9.5b4", "0.9.6")
        self.assert_ascending("1.0", "1.0b", "1.0c2")

    def test_bare_dates(self) -> None:
        self.assert_ascending("02.04.2023", "15.05.2023")
        self.assert_ascending("15.03.2023", "02.04.2023")  # both have the form, and the first is day-first for certain
        self.assertEqual(compare_releases("02.04.2023", "", "03.15.2023", ""), OLDER)  # month-first for certain: February, then March
        self.assert_ascending("pre-alpha 15.03.2023", "20260116", "20260116.1")
        self.assert_ascending("15.03.2023", "2023-06-10")
        self.assert_two_readings("02.04.2023", "2023-06-10")  # alone, it could be February
        self.assert_two_readings("05-01-2024", "04-02-2024")
        self.assert_ascending("05-01-2023", "04-02-2024")  # either way

    def test_a_date_beside_a_number_names_no_order(self) -> None:
        self.assertEqual(compare_releases("2021.12.25", "0.98a", "4.0.6", "0.98a"), UNCLEAR)
        self.assertEqual(compare_releases("2021.12.25", "0.95.1a", "4.0.6", "0.98a"), OLDER)

    def test_a_game_version_written_before_the_mod_version(self) -> None:
        self.assertEqual(compare_releases("0.95.1a-2.0", "0.95.1a-RC6", "1.9", "0.98a"), UNCLEAR)
        self.assertEqual(compare_releases("0.95.1-2.6.0", "0.95.1a", "0.98-2.7.0", "0.98a"), OLDER)
        self.assertEqual(compare_releases("0.95.1a-2.0", "0.98a", "1.9", "0.98a"), UNCLEAR)  # an edited gameVersion
        self.assertEqual(compare_releases("0.95.1a-2.0", "0.98a", "0.95.1a-2.1", "0.98a"), OLDER)

    def test_numbers_after_the_same_words_do_order(self) -> None:
        self.assert_ascending("0.95.1-1.1", "0.95.1-2.5.9", "0.95.1-2.6.0")
        self.assert_ascending("0.9 C-4-2", "0.9 C-4-2-1", "0.9 C-4-3 bugfixed - EN1.1")

    def test_our_own_builds(self) -> None:
        self.assertEqual([is_our_build(v) for v in ("1.0+bf.2", "0.2.2-0.98a-revival-r13", "1.0b", "2.0 Revival", "2.0-Revival")],
                         [True, True, False, False, False])


class GameVersionTests(unittest.TestCase):
    def test_the_games_own_numbering(self) -> None:
        order = ["0.35a", "0.5a", "0.51a", "0.54.1a", "0.6a", "0.6.2a", "0.65a", "0.65.2a", "0.7a", "0.7.2a-RC3", "0.8.1a", "0.9.0a",
                 "0.9.1a-RC8", "0.95a-RC15", "0.95. 1a RC8", "0.96a", "0.97a-RC11", "0.98", "0.98.5a-RC10"]
        keys = [game_version_key(text) for text in order]
        self.assertEqual(keys, sorted(set(keys)))

    def test_the_short_writing_and_the_rc_name_the_same_release(self) -> None:
        self.assertEqual(game_version_key("0.91a"), game_version_key("0.9.1a-RC8"))
        self.assertEqual(game_version_key("0.98"), game_version_key("0.98a-RC5"))
        self.assertIsNone(game_version_key(""))
        self.assertIsNone(game_version_key("any"))


class ReleaseOrderTests(unittest.TestCase):
    def test_both_orders_agree(self) -> None:
        self.assertEqual(compare_releases("1.0", "0.95.1a", "2.0", "0.98a"), OLDER)
        self.assertEqual(compare_releases("2.0", "0.98a", "1.0", "0.95.1a"), NEWER)

    def test_disagreeing_orders_are_unclear(self) -> None:
        # Scy-Nation 1.66, Hiver-Swarm 1.07 (decimal places) and Orbital Manipulation 0.17A, all with a 0.98 copy installed.
        self.assertEqual(compare_releases("1.66", "0.95.1a-RC6", "1.6.6rc3", "0.98a"), UNCLEAR)
        self.assertEqual(compare_releases("V7d", "0.7.2a", "0.8.2b", "0.98a"), UNCLEAR)
        self.assertEqual(compare_releases("1.07", "0.95.1a", "1.3.4", "0.98a"), OLDER)
        self.assertEqual(compare_releases("0.17A", "0.95.1a", "0.9.0a", "0.98a"), UNCLEAR)

    def test_the_mod_version_decides_when_the_game_does_not(self) -> None:
        self.assertEqual(compare_releases("1.0-RC1", "0.98a-RC8", "1.0", "0.98"), OLDER)
        self.assertEqual(compare_releases("2.0", "", "1.0", "0.98a"), NEWER)

    def test_the_game_decides_when_the_mod_version_does_not(self) -> None:
        self.assertEqual(compare_releases("fan club", "0.95a", "3", "0.98a"), OLDER)

    def test_one_mod_version_is_one_release_whatever_the_game(self) -> None:
        self.assertEqual(compare_releases("1", "0.95a", "1.0", "0.98a"), SAME)


if __name__ == "__main__":
    unittest.main()

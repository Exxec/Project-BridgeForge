"""ROADMAP-3 104.23: what 0.98.5a newly asks of player.faction and the bounty settings (Ironclads, RC10LV-G38I/J-0985a-20261222)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.scan.scan_json import _parse_json
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

CRASH, NOT_OFFERED = "player-new-game-portraits-missing", "player-portraits-not-at-new-game"
RESPAWN, BOUNTIES = "player-respawn-fleet-missing", "event-minimum-above-maximum"
PLAYER, SETTINGS = "data/world/factions/player.faction", "data/config/settings.json"
FLEET = '{"displayName":"Fleet {x}", "ships":{"a_Std":[0, 1],},}'
CORE = {"portraits": {"player_male": ["m.png"], "player_female": ["f.png"], "standard_male": ["m.png"], "standard_female": ["f.png"]},
        "fleetCompositions": {"shuttle": {}, "shuttle_easy": {}, "ext_respawn": {}}}
MINE = ('{\r\n\t"portraits":{\r\n\t\t"standard_male":[\r\n\t\t\t"a.png",\r\n\t\t\t#"standard_male":["old.png"], ]\r\n\t\t\t"b].png",\r\n\t\t],\r\n'
        '\t\t"standard_female":["c.png"], # one line\r\n\t},\r\n\t"fleetCompositions":{\r\n\t\t"shuttle":' + FLEET + ',\r\n\t},\r\n},\r\n')


class PlayerFactionGapTests(unittest.TestCase):
    def _mod(self, root: Path, *, replaces: bool, player: str | None = MINE, settings: dict | None = None, core: dict | None = None) -> tuple[Path, Path]:
        core_dir, mod = root / "core", root / "mod"
        _write(core_dir / PLAYER, json.dumps(core or CORE))
        _write(core_dir / SETTINGS, json.dumps({"ext_respawnFleetId": "ext_respawn", "minPersonBounties": 9, "maxPersonBounties": 12,
                                                "minSystemBounties": 0, "maxSystemBounties": 4, "minPirateBases": 2, "maxPirateBases": 5}))
        info = {"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", **({"replace": [PLAYER]} if replaces else {})}
        _write(mod / "mod_info.json", json.dumps(info))
        if player is not None:
            (mod / PLAYER).parent.mkdir(parents=True)
            (mod / PLAYER).write_bytes(player.encode("utf-8"))
        if settings is not None:
            _write(mod / SETTINGS, json.dumps(settings))
        return mod, core_dir

    def _found(self, mod: Path, core: Path | None) -> dict[str, tuple[str, list[str]]]:
        return {f.id: (f.severity, list(f.evidence)) for f in scan_mod(mod, vanilla_core=core).findings if f.id in (CRASH, NOT_OFFERED, RESPAWN, BOUNTIES)}

    def test_a_replacing_mod_without_the_lists_and_fleets_is_high(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=True)
            found, without_core = self._found(mod, core), self._found(mod, None)
        self.assertEqual(found, {CRASH: ("high", ["empty:player_male", "empty:player_female"]), RESPAWN: ("high", ["fleet:shuttle_easy", "fleet:ext_respawn"])})
        self.assertEqual(without_core, {})

    def test_a_merging_mod_is_only_told_its_portraits_are_not_offered(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=False)
            found = self._found(mod, core)
        self.assertEqual(found, {NOT_OFFERED: ("low", ["not-offered:standard_male", "not-offered:standard_female"])})

    def test_a_target_without_the_new_lists_reports_no_portrait_gap(self) -> None:
        old = {"portraits": {"standard_male": ["m.png"]}, "fleetCompositions": {"shuttle": {}}}
        for replaces in (True, False):
            with self.subTest(replaces=replaces), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=replaces, core=old)
                self.assertFalse({CRASH, NOT_OFFERED} & set(self._found(mod, core)))

    def test_the_fixers_add_copies_and_change_nothing_else(self) -> None:
        for replaces, finding in ((True, CRASH), (False, NOT_OFFERED)):
            with self.subTest(finding), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=replaces)
                apply_fix(compute_fix(mod, finding, {"vanilla_core": str(core)}))
                after = (mod / PLAYER).read_bytes().decode("utf-8")
                left = self._found(mod, core)
            portraits = _parse_json(after)[0]["portraits"]
            self.assertEqual((portraits["player_male"], portraits["player_female"]), (["a.png", "b].png"], ["c.png"]))
            self.assertNotIn(finding, left)
            self.assertEqual(after.count("\n"), after.count("\r\n"))
            self.assertTrue(after.endswith(MINE[MINE.index('\t},\r\n\t"fleetCompositions"'):]))

    def test_the_respawn_fixer_copies_the_mods_own_shuttle(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=True)
            apply_fix(compute_fix(mod, RESPAWN, {"vanilla_core": str(core)}))
            fleets = _parse_json((mod / PLAYER).read_text(encoding="utf-8"))[0]["fleetCompositions"]
            left = self._found(mod, core)
        self.assertEqual(fleets, {name: fleets["shuttle"] for name in ("shuttle", "shuttle_easy", "ext_respawn")})
        self.assertNotIn(RESPAWN, left)

    def test_nothing_to_copy_is_refused(self) -> None:
        cases = {CRASH: '{"portraits":{"standard_male":["a.png"]}}', RESPAWN: '{"fleetCompositions":{"other":{}}}'}
        for finding, player in cases.items():
            with self.subTest(finding), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=True, player=player)
                with self.assertRaises(FixerError):
                    compute_fix(mod, finding, {"vanilla_core": str(core)})
                with self.assertRaises(FixerError):
                    compute_fix(mod, finding, {})

    def test_a_file_that_cannot_be_read_gives_no_finding_here(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=True, settings={"maxPersonBounties": 6})
            (mod / PLAYER).write_bytes(b'{"displayName":"\x92s"')
            (mod / SETTINGS).write_bytes(b'{"x":"\x92", "maxPersonBounties":')
            self.assertEqual(self._found(mod, core), {})

    def test_a_byte_that_is_not_utf8_does_not_hide_the_fault(self) -> None:
        # The game replaces such a byte and reads on (RC8-63), so the missing portraits still stop it.
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=True)
            (mod / PLAYER).write_bytes(b'{"displayName":"\x92s"}')
            self.assertIn(CRASH, self._found(mod, core))

    def test_portraits_the_game_already_offers_are_not_reported(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, replaces=False, player='{"portraits":{"standard_male":["m.png"],"standard_female":["f.png","new.png"]}}')
            self.assertEqual(self._found(mod, core), {NOT_OFFERED: ("low", ["not-offered:standard_female"])})

    def test_an_extended_respawn_fleet_named_in_settings(self) -> None:
        shuttle = '{"portraits":{"player_male":["a"],"player_female":["b"]},"fleetCompositions":{"shuttle":{}}}'
        cases = ((True, shuttle, "shuttle_easy", ["fleet:shuttle_easy"]), (True, shuttle, ["x"], ["fleet:shuttle_easy"]),
                 (False, None, "nope", ["fleet:nope"]), (False, None, "shuttle", None), (False, '{"fleetCompositions":{"mine":{}}}', "mine", None))
        for replaces, player, named, evidence in cases:
            with self.subTest(named=named), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=replaces, player=player, settings={"ext_respawnFleetId": named})
                self.assertEqual(self._found(mod, core), {RESPAWN: ("high", evidence)} if evidence else {})
                if evidence and not replaces:
                    with self.assertRaisesRegex(FixerError, "correct it by hand"):
                        compute_fix(mod, RESPAWN, {"vanilla_core": str(core)})

    def test_an_edit_the_game_would_not_load_is_refused(self) -> None:
        cases = {"#": '{"portraits":{"standard_male":[ # c\n\'it"s.png\']}}', "twice": '{"id":"a","id":"b","portraits":{"standard_male":["a.png"]}}'}
        for reason, player in cases.items():
            with self.subTest(reason), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=False, player=player)
                with self.assertRaisesRegex(FixerError, reason):
                    compute_fix(mod, NOT_OFFERED, {"vanilla_core": str(core)})

    def test_a_bounty_minimum_above_the_mods_maximum_is_high(self) -> None:
        for settings, evidence in (({"maxPersonBounties": 6}, ["minPersonBounties:9", "maxPersonBounties:6"]),
                                   ({"minSystemBounties": 5}, ["minSystemBounties:5", "maxSystemBounties:4"]),
                                   ({"maxPirateBases": 1}, ["minPirateBases:2", "maxPirateBases:1"]),
                                   ({"minPersonBounties": 9.9, "maxPersonBounties": 9.5}, None), ({"minPersonBounties": 3, "maxPersonBounties": 6}, None), ({"maxPersonBounties": 9}, None), ({}, None)):
            with self.subTest(settings), resolved_temp_dir() as root:
                mod, core = self._mod(root, replaces=False, player=None, settings=settings)
                self.assertEqual(self._found(mod, core), {BOUNTIES: ("high", evidence)} if evidence else {})


if __name__ == "__main__":
    unittest.main()

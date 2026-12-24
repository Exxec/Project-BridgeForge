"""ROADMAP-3 95.7: a question several checks ask is answered once per scan, and never from an earlier scan."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import substitutes
from bridgeforge.scan import scan_jarchecks
from bridgeforge.scan.scan_once import once_per_scan, one_scan
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write


def _mod(folder: Path, ident: str, **info: object) -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": ident, "name": ident, "version": "1.0", "gameVersion": "0.98.5a-RC10", **info}))
    return folder


class OncePerScanTests(unittest.TestCase):
    def test_once_in_a_scan_every_time_outside_and_each_caller_has_its_own_copy(self) -> None:
        asked: list[tuple[int, bool]] = []

        @once_per_scan
        def answer(number: int, *, flag: bool = False) -> list[int]:
            asked.append((number, flag))
            return [number]

        answer(1)
        answer(1)
        self.assertEqual(asked, [(1, False)] * 2)
        with one_scan():
            answer(1).append(99)
            self.assertEqual(answer(1), [1])
            answer(1, flag=True)
            answer(2)
            with one_scan():  # a scan inside another asks for itself
                answer(1)
            answer(1)
        self.assertEqual(asked[2:], [(1, False), (1, True), (2, False), (1, False)])
        with self.assertRaises(ValueError), one_scan():
            raise ValueError
        answer(1)
        self.assertEqual(len(asked), 7)  # the scope closed with the error

    def test_a_scan_lists_the_providers_once_and_the_next_scan_sees_what_changed(self) -> None:
        with resolved_temp_dir() as root:
            mods = root / "mods"
            library = _mod(mods / "Lib", "lib")
            for number in range(3):
                _mod(mods / f"Other{number}", f"other{number}")
            mod = _mod(mods / "Mod", "mod", dependencies=[{"id": "lib", "version": "1.0"}])
            _write(mod / "data/scripts/S.java", "package data.scripts;\npublic class S { }\n")
            with mock.patch.object(substitutes, "provider_for", wraps=substitutes.provider_for) as read:
                first = {f.id for f in scan_mod(mod, provider_roots=[mods]).findings}
                self.assertEqual(sorted(call.args[0].name for call in read.call_args_list), ["Lib", "Mod", "Other0", "Other1", "Other2"])
                _mod(library, "lib", version="2.0")
                second = {f.id for f in scan_mod(mod, provider_roots=[mods]).findings}
        self.assertEqual(second - first, {"dependency-version-major-mismatch"})

    def test_the_mod_itself_is_never_its_own_provider(self) -> None:
        with resolved_temp_dir() as root:
            mods, core = root / "mods", root / "game" / "starsector-core"
            core.mkdir(parents=True)
            for name in ("A", "B"):
                _mod(mods / name / "working", name.lower(), jars=["x.jar", "gone.jar"])
                _write(mods / name / "working/x.jar", "")
            _mod(root / "game/mods/Rig", "rig", jars=["r.jar"])
            _write(root / "game/mods/Rig/r.jar", "")
            a, b = mods / "A/working", mods / "B/working"
            with one_scan():
                self.assertEqual([p.mod_id for p in substitutes.provider_index([mods], exclude=a, contents=False)], ["b"])
                self.assertEqual([p.mod_id for p in substitutes.provider_index([mods], exclude=b, contents=False)], ["a"])
                self.assertEqual([p.mod_id for p in substitutes.provider_index([mods, mods], contents=False)], ["a", "b"])
                jars = scan_jarchecks.other_mod_jars(a, "a", core, [mods])
                self.assertEqual(jars, [root / "game/mods/Rig/r.jar", b / "x.jar"])
                self.assertEqual(scan_jarchecks.other_mod_jars(b, "a", core, [mods]), [root / "game/mods/Rig/r.jar"])  # another copy, by id


if __name__ == "__main__":
    unittest.main()

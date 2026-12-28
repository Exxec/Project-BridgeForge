"""weapon-fire-sound-undefined (ROADMAP-3 104.48, RC8-87): Antediluvians and Gekelonians, RC10P-20261226-G8 and G12."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

FINDING = "weapon-fire-sound-undefined"


class FireSoundTests(unittest.TestCase):
    def _case(self, root: Path, *, sounds: str = '{"own":[{"file":"a.ogg"}]}', core_spec: dict | None = None, **spec: object) -> tuple[Path, Path]:
        core, mod = root / "core", root / "mod"
        _write(core / "data" / "config" / "sounds.json", '{"laser_loop":[{"file":"l.ogg"}],"music":{"theme":[{"file":"m.ogg"}]},#"old_loop":[],\n}')
        _write(mod / "data" / "config" / "sounds.json", sounds)
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": "lib"}]}))
        _write(mod / "data" / "weapons" / "ray.wpn", json.dumps({"id": "ray", **spec}))
        if core_spec is not None:
            _write(core / "data" / "weapons" / "ray.wpn", json.dumps(core_spec))
        return mod, core

    def _found(self, mod: Path, core: Path | None, providers: list[Path] | None = None) -> list[tuple]:
        return [(f.severity, f.file, f.evidence) for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == FINDING]

    def test_either_sound_that_nothing_defines_is_reported(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, specClass="beam", fireSoundOne="gone_intro", fireSoundTwo="old_loop")
            self.assertEqual(self._found(mod, core), [("critical", "data/weapons/ray.wpn", ["fireSoundOne:gone_intro", "fireSoundTwo:old_loop"])])

    def test_defined_or_absent_sounds_are_fine(self) -> None:
        for spec in ({"fireSoundOne": "own", "fireSoundTwo": "laser_loop"}, {"fireSoundOne": "theme"}, {}):
            with self.subTest(spec=spec), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, specClass="beam", **spec)), [])

    def test_a_gun_counts_its_charge_up_sound_and_a_missile_its_launch_sound(self) -> None:
        for kind, fatal in (("projectile", "fireSoundOne"), ("missile", "fireSoundTwo")):
            with self.subTest(kind=kind), resolved_temp_dir() as root:
                found = self._found(*self._case(root, specClass=kind, fireSoundOne="gone", fireSoundTwo="gone"))
                self.assertEqual([evidence for _severity, _file, evidence in found], [[f"{fatal}:gone"]])

    def test_a_file_laid_over_a_vanilla_beam_is_read_as_a_beam(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, core_spec={"specClass": "beam", "fireSoundOne": "laser_loop"}, fireSoundTwo="gone")
            self.assertEqual([e for _s, _f, e in self._found(mod, core)], [["fireSoundTwo:gone"]])

    def test_a_declared_dependency_supplies_the_sound(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, specClass="beam", fireSoundTwo="lib_loop")
            _write(root / "mods" / "Lib" / "mod_info.json", json.dumps({"id": "lib", "name": "Lib", "version": "1", "gameVersion": "0.98.5a-RC10"}))
            _write(root / "mods" / "Lib" / "data" / "config" / "sounds.json", '{"lib_loop":[{"file":"x.ogg"}]}')
            self.assertEqual((len(self._found(mod, core)), self._found(mod, core, [root / "mods"])), (1, []))

    def test_an_unreadable_sounds_file_or_no_core_reports_nothing(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, sounds="[", specClass="beam", fireSoundTwo="gone")
            self.assertEqual((self._found(mod, core), self._found(mod, None)), ([], []))


class WeaponWithoutIdTests(unittest.TestCase):
    """weapon-spec-without-id (104.41 c): Dakkaholics restyles Iron Shell's eis_dualrailgun (RC10M-20261226-G9)."""

    def test_a_file_with_no_id_needs_one_below_it(self) -> None:
        info = {"name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}
        with resolved_temp_dir() as root:
            core, mod, lib = root / "core", root / "mod", root / "mods" / "Lib"
            _write(mod / "mod_info.json", json.dumps({"id": "m", **info, "dependencies": [{"id": "lib"}]}))
            _write(lib / "mod_info.json", json.dumps({"id": "lib", **info}))
            for source, name, spec in ((core, "railgun", {"id": "railgun"}), (lib, "libgun", {"id": "libgun"}), (mod, "own", {"id": "own"}),
                                       (mod, "railgun", {"glowColor": [1]}), (mod, "libgun", {"glowColor": [1]}), (mod, "gone", {"glowColor": [1]})):
                _write(source / "data" / "weapons" / f"{name}.wpn", json.dumps(spec))
            _write(mod / "data" / "weapons" / "broken.wpn", "{")

            def found(core_root: Path | None, providers: list[Path] | None = None) -> list[tuple]:
                return [(f.confidence, f.severity, f.file) for f in scan_mod(mod, vanilla_core=core_root, provider_roots=providers).findings if f.id == "weapon-spec-without-id"]

            self.assertEqual(found(core, [root / "mods"]), [("MEDIUM", "critical", "data/weapons/gone.wpn")])
            self.assertEqual(len(found(core)), 2)
            self.assertEqual(found(None), [])
            _write(mod / "mod_info.json", json.dumps({"id": "m", **info}))
            self.assertEqual({confidence for confidence, _severity, _file in found(core)}, {"HIGH"})  # no other mod could have the file


if __name__ == "__main__":
    unittest.main()

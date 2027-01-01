"""place-name-undefined and texture-name-undefined (ROADMAP-3 104.39, 104.41 b): Gekelonians and Scion Collective."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
import zipfile
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

PLACE, TEXTURE = "place-name-undefined", "texture-name-undefined"
STUB = """package api;
public interface Place { Object getEntityByName(String name); String getSpriteName(String category, String key); void setName(String name);
    void addRingBand(Object focus, String category, String key, float width, int index);
    void addRingBand(Object focus, String category, String key, float width, int index, Object color, float a, float b, float c, String terrain, String name); }
"""


class NamedLookupTests(unittest.TestCase):
    def _case(self, root: Path, code: str, name: str = "Gen", graphics: str = '"mine":{"glow":"g.png"}') -> tuple[Path, Path]:
        core, mod = root / "core", root / "mod"
        _write(core / "data" / "config" / "settings.json", '{"graphics":{"misc":{"rings_ice0":"r.png",#"rings1":"old.png",\n}}}')
        _write(core / "data" / "scripts" / "world" / "corvus" / "Corvus.java", 'class Corvus { // "Corvus I"\n Object a = add("asharu", "Asharu"); }')
        _write(core / "data" / "config" / "custom_entities.json", '{"gate":{"defaultName":"Old Gate"}}')
        _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}))
        _write(mod / "data" / "config" / "settings.json", '{"graphics":{' + graphics + '}}')
        _write(mod / "data" / "scripts" / "world" / f"{name}.java", f"class {name} {{ void g(P s) {{ {code} }} }}\n")
        return mod, core

    def _found(self, mod: Path, core: Path | None, finding: str, providers: list[Path] | None = None) -> list[tuple[str, str]]:
        return [(f.confidence, f.evidence[0]) for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == finding]

    def test_an_old_corvus_name_is_reported_with_its_present_one(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 'station(s.getEntityByName("Corvus I"), 50);')
            found = [f for f in scan_mod(mod, vanilla_core=core).findings if f.id == PLACE]
            self.assertEqual([(f.severity, f.confidence, f.evidence) for f in found],
                             [("high", "HIGH", ["name:Corvus I", "used-in:data/scripts/world/Gen.java"])])
            self.assertIn("'Asharu'", found[0].explanation)

    def test_a_name_the_game_or_the_mod_gives_is_fine(self) -> None:
        for code in ('s.getEntityByName("Asharu");', 's.getEntityByName("Old Gate");', 's.getEntityByName("Fleet");',
                     'x.setName("Home"); s.getEntityByName("Home");', '// s.getEntityByName("Corvus I");'):
            with self.subTest(code=code), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, code), PLACE), [])

    def test_an_unknown_name_is_only_a_medium_claim(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(self._found(*self._case(root, 's.getEntityByName("Nowhere");'), PLACE), [("MEDIUM", "name:Nowhere")])

    def test_a_texture_key_no_settings_file_has_is_reported(self) -> None:
        for code in ('s.addRingBand(p, "misc", "rings1", 256f, 2);', 'Helper.addRingBand(s, p, "misc", "rings1", 256);', 's.getSpriteName("misc", "rings1");'):
            with self.subTest(code=code), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, code), TEXTURE), [("HIGH", "texture:misc/rings1")])

    def test_a_defined_computed_guarded_or_harmless_texture_is_not(self) -> None:
        for code in ('s.addRingBand(p, "misc", "rings_ice0", 256f, 2);', 's.getSpriteName("mine", "glow");', 's.getSpriteName("misc", key);',
                     's.getSprite("misc", "rings1");', 'if (g.isModEnabled("lib")) { s.getSpriteName("lib", "x"); }'):
            with self.subTest(code=code), resolved_temp_dir() as root:
                self.assertEqual(self._found(*self._case(root, code), TEXTURE), [])

    def test_a_ring_s_own_name_is_not_a_texture_and_a_missing_category_is_low(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 's.addRingBand(p, category, key, 256f, 2, c, 256f, 1, 2, "ring", "Karic Ring"); s.getSpriteName("no_such", "1");')
            found = [(f.severity, f.evidence[0]) for f in scan_mod(mod, vanilla_core=core).findings if f.id == TEXTURE]
            self.assertEqual(found, [("low", "texture:no_such/1")])

    def test_an_unreadable_settings_file_or_no_core_reports_nothing(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 's.getSpriteName("misc", "rings1");', graphics='"mine":[')
            self.assertEqual((self._found(mod, core, TEXTURE), self._found(mod, None, TEXTURE)), ([], []))

    def test_a_place_that_asks_for_another_mod_first_is_a_medium_claim(self) -> None:
        # Review of PR 406: an early return the block rule cannot see.
        guard = 'if (!g.isModEnabled("lib")) return; '
        with resolved_temp_dir() as root:
            mod, core = self._case(root, guard + 's.getEntityByName("Corvus I"); s.getSpriteName("misc", "rings1");')
            self.assertEqual([self._found(mod, core, finding) for finding in (PLACE, TEXTURE)], [[("MEDIUM", "name:Corvus I")], [("MEDIUM", "texture:misc/rings1")]])
            _write(mod / "data" / "scripts" / "world" / "Plain.java", 'class Plain { void g(P s) { s.getSpriteName("misc", "rings1"); } }')
            self.assertEqual(self._found(mod, core, TEXTURE), [("HIGH", "texture:misc/rings1")])

    def test_a_check_for_the_mod_itself_hides_nothing(self) -> None:
        with resolved_temp_dir() as root:
            for mod_id, count in (("m", 1), ("lib", 0)):
                mod, core = self._case(root, f'if (g.isModEnabled("{mod_id}")) {{ s.getEntityByName("Corvus I"); }}')
                self.assertEqual(len(self._found(mod, core, PLACE)), count)

    def test_a_quote_character_does_not_shift_the_strings_after_it(self) -> None:
        for character in ("'\"'", "'\\\"'", "'\\''", "'\\\\'"):
            with self.subTest(character), resolved_temp_dir() as root:
                mod, core = self._case(root, "")  # outside data/scripts/world, whose files are also searched for the whole name
                _write(mod / "data" / "scripts" / "Q.java", f'class Q {{ void g(P s) {{ char q = {character}; x.setName("Home"); s.getEntityByName("Home"); }} }}')
                self.assertEqual(self._found(mod, core, PLACE), [])

    def test_a_name_in_a_class_of_the_games_api_counts(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 's.getEntityByName("Hades"); s.getEntityByName("Hade");')
            with zipfile.ZipFile(core / "starfarer.api.jar", "w") as jar:
                jar.writestr("com/fs/Limbo.class", b"\xca\xfe\xba\xbe\x01\x00\x05Hades")
            self.assertEqual(self._found(mod, core, PLACE), [("MEDIUM", "name:Hade")])

    def test_a_dependency_s_unreadable_settings_do_not_silence_the_mods(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 's.getSpriteName("misc", "rings1");')
            info = {"name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}
            _write(mod / "mod_info.json", json.dumps({"id": "m", **info, "dependencies": [{"id": "lib"}]}))
            _write(root / "mods" / "Lib" / "mod_info.json", json.dumps({"id": "lib", **info}))
            _write(root / "mods" / "Lib" / "data" / "config" / "settings.json", '{"graphics":{"lib":[')
            self.assertEqual(self._found(mod, core, TEXTURE, [root / "mods"]), [("MEDIUM", "texture:misc/rings1")])

    def test_a_declared_dependency_supplies_both(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._case(root, 's.getSpriteName("lib", "x"); s.getEntityByName("Lib Port");')
            _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "dependencies": [{"id": "lib"}]}))
            _write(root / "mods" / "Lib" / "mod_info.json", json.dumps({"id": "lib", "name": "Lib", "version": "1", "gameVersion": "0.98.5a-RC10"}))
            _write(root / "mods" / "Lib" / "data" / "config" / "settings.json", '{"graphics":{"lib":{"x":"x.png"}}}')
            _write(root / "mods" / "Lib" / "data" / "strings" / "names.csv", "id,name\nport,Lib Port\n")
            self.assertEqual([len(self._found(mod, core, finding)) for finding in (PLACE, TEXTURE)], [1, 1])
            self.assertEqual([self._found(mod, core, finding, [root / "mods"]) for finding in (PLACE, TEXTURE)], [[], []])

    @unittest.skipUnless(shutil.which("javac"), "javac not on PATH")
    def test_the_same_lookups_are_read_in_a_jar(self) -> None:
        code = ('package demo; public class Gen { void g(api.Place s, boolean b, String k) { s.getEntityByName("Corvus II"); s.addRingBand(s, "misc", "rings1", 256f, 2);'
                ' s.addRingBand(s, k, k, 1f, 2, null, 1f, 1f, 1f, "ring", "Karic Ring"); s.setName("Home"); s.getEntityByName("Home"); s.getSpriteName("misc", k); s.getSpriteName("misc", b ? "one" : "two"); s.getSpriteName("mine", "glow"); } }')
        with resolved_temp_dir() as root:
            mod, core = self._case(root, "")
            _write(mod / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10", "jars": ["jars/m.jar"]}))
            _write(root / "src" / "api" / "Place.java", STUB)
            _write(root / "src" / "demo" / "Gen.java", code)
            subprocess.run(["javac", "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), str(root / "src" / "api" / "Place.java"),
                            str(root / "src" / "demo" / "Gen.java")], check=True, capture_output=True)
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as jar:
                jar.write(root / "out" / "demo" / "Gen.class", "demo/Gen.class")
            self.assertEqual(self._found(mod, core, PLACE), [("HIGH", "name:Corvus II")])
            self.assertEqual(self._found(mod, core, TEXTURE), [("HIGH", "texture:misc/rings1")])
            guarded = code.replace("void g(", "boolean isModEnabled(String m) { return false; } void g(").replace(" s.getEntityByName(", ' if (!isModEnabled("lib")) return; s.getEntityByName(', 1)
            _write(root / "src" / "demo" / "Gen.java", guarded)
            subprocess.run(["javac", "-encoding", "UTF-8", "-proc:none", "-cp", str(root / "out"), "-d", str(root / "out"), str(root / "src" / "demo" / "Gen.java")],
                           check=True, capture_output=True)
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as jar:
                jar.write(root / "out" / "demo" / "Gen.class", "demo/Gen.class")
            self.assertEqual([self._found(mod, core, finding)[0][0] for finding in (PLACE, TEXTURE)], ["MEDIUM", "MEDIUM"])


if __name__ == "__main__":
    unittest.main()

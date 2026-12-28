"""P15 item 25: a mod's own star systems and body types (Zorg18's leaking artificial star, 2026-09-27)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from bridgeforge.campaign_layout import mod_body_types, mod_created_systems, mod_placed_types, mod_systems_by_reach, survey_systems
from bridgeforge.fixers import apply_fix, compute_fix
from bridgeforge.probe.probe_config import build_probe_config
from bridgeforge.scan.scanner import scan_mod
from tests.support import write_text as _write


def _mod(root: Path, star_weights: str = "40,35,30", planet_weight: str = "10") -> Path:
    mod = root / "zorg"
    _write(mod / "mod_info.json", '{"id": "zorg"}')
    _write(mod / "data" / "config" / "planets.json", json.dumps({
        "star_zorg": {"isStar": True, "texture": "t.jpg"}, "zorg_planet": {"isStar": False, "texture": "t.jpg"},
        "zorg_unused": {"isStar": False}}))
    _write(mod / "data" / "campaign" / "procgen" / "star_gen_data.csv",
           f"id,age,tags,freqYOUNG,freqAVERAGE,freqOLD,minRadius\nstar_zorg,ANY,,{star_weights},800\n")
    _write(mod / "data" / "campaign" / "procgen" / "planet_gen_data.csv",
           f"id,type,category,frequency,habOffsetMin\nzorg_planet,PLANET,cat_hab1,{planet_weight},1\n")
    _write(mod / "data" / "scripts" / "world" / "ZorgGen.java",
           'class ZorgGen { void g(SectorAPI s) { StarSystemAPI z = s.createStarSystem("Zorg Zeta");\n'
           '  z.initStar("zorg_star_000", "star_zorg", 800f, 500f); z.addPlanet("p", null, "Zeta I", "zorg_planet", 0f, 90f, 1000f, 30f); } }')
    return mod


class CampaignLayoutFactsTests(unittest.TestCase):
    def test_systems_types_weights_and_placement_from_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            types = mod_body_types(mod)
            self.assertEqual(mod_created_systems(mod), ["Zorg Zeta"])
            self.assertEqual(types["star_zorg"], {"star": True, "procgen_weight": 105.0})
            self.assertEqual(types["zorg_unused"]["procgen_weight"], 0.0)
            self.assertEqual(mod_placed_types(mod, set(types)), {"star_zorg", "zorg_planet"})

    def test_system_name_from_jar_bytecode(self) -> None:
        # Zorg ships only a jar: `ldc "Zorg Zeta"` right before `invokeinterface createStarSystem`.
        javac = shutil.which("javac") or next(iter(Path("In operation/_rig").glob("jdk-*/bin/javac.exe")), None)
        if javac is None:
            self.skipTest("no javac")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write(root / "src" / "api" / "SectorAPI.java", "package api; public interface SectorAPI { Object createStarSystem(String name); }")
            _write(root / "src" / "gen" / "Gen.java", 'package gen; public class Gen { void g(api.SectorAPI s) { s.createStarSystem("Zorg Zeta"); String other = "Zeta I"; } }')
            out = root / "classes"
            subprocess.run([str(javac), "-encoding", "UTF-8", "-d", str(out), *map(str, (root / "src").rglob("*.java"))], check=True, capture_output=True)
            mod = root / "mod"
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as jar:
                jar.write(out / "gen" / "Gen.class", "gen/Gen.class")
            self.assertEqual(mod_created_systems(mod), ["Zorg Zeta"])

    def test_only_generators_reachable_from_entry_points_are_expected(self) -> None:
        # EPTA 2.1.x: the plugin no longer calls sevencorpGenEpta -> sevencorp_alicerceGen, so "Alicerce" never exists
        # (probe FAIL on EPTA213-20261013 and EPTA213BF2-20261022). A generator named only in a data file still counts,
        # and an unloadable src/ copy of the dead generator is ignored because the mod ships jars.
        javac = shutil.which("javac") or next(iter(Path("In operation/_rig").glob("jdk-*/bin/javac.exe")), None)
        if javac is None:
            self.skipTest("no javac")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write(root / "src" / "api" / "SectorAPI.java", "package api; public interface SectorAPI { Object createStarSystem(String name); }")
            _write(root / "src" / "m" / "Plugin.java", "package m; public class Plugin { void g(api.SectorAPI s) { new LiveGen().g(s); } }")
            _write(root / "src" / "m" / "LiveGen.java", 'package m; public class LiveGen { void g(api.SectorAPI s) { s.createStarSystem("Proelefsi"); } }')
            _write(root / "src" / "m" / "DeadGen.java", "package m; public class DeadGen { void g(api.SectorAPI s) { new AlicerceGen().g(s); } }")
            _write(root / "src" / "m" / "AlicerceGen.java", 'package m; public class AlicerceGen { void g(api.SectorAPI s) { s.createStarSystem("Alicerce"); } }')
            _write(root / "src" / "m" / "DataGen.java", 'package m; public class DataGen { void g(api.SectorAPI s) { s.createStarSystem("Meiyo"); } }')
            out = root / "classes"
            subprocess.run([str(javac), "-encoding", "UTF-8", "-d", str(out), *map(str, (root / "src").rglob("*.java"))], check=True, capture_output=True)
            mod = root / "mod"
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"], "modPlugin": "m.Plugin"}')
            _write(mod / "data" / "config" / "settings.json", '{"plugins": {"meiyoGen": "m.DataGen"}}')
            _write(mod / "src" / "m" / "AlicerceGen.java", (root / "src" / "m" / "AlicerceGen.java").read_text(encoding="utf-8"))
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as jar:
                for name in ("Plugin", "LiveGen", "DeadGen", "AlicerceGen", "DataGen"):
                    jar.write(out / "m" / f"{name}.class", f"m/{name}.class")
            self.assertEqual(mod_systems_by_reach(mod), (["Meiyo", "Proelefsi"], ["Alicerce"]))
            self.assertEqual(mod_created_systems(mod), ["Meiyo", "Proelefsi"])
            config = build_probe_config(mod)
            self.assertEqual((config["mod_systems"], config["mod_systems_unreached"]), (["Meiyo", "Proelefsi"], ["Alicerce"]))
            # The plugin calling the old generator instead: Alicerce is expected and the now-unreached Proelefsi is not.
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"], "modPlugin": "m.DeadGen"}')
            self.assertEqual(mod_systems_by_reach(mod), (["Alicerce", "Meiyo"], ["Proelefsi"]))


class ProcgenLeakTests(unittest.TestCase):
    def test_placed_and_weighted_types_are_flagged_and_the_fixer_zeroes_them(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            hits = sorted(f.evidence[0] for f in scan_mod(mod).findings if f.id == "procgen-mod-body-leak")
            apply_fix(compute_fix(mod, "procgen-mod-body-leak"))
            star_row = (mod / "data" / "campaign" / "procgen" / "star_gen_data.csv").read_text(encoding="utf-8").splitlines()[1]
            planet_row = (mod / "data" / "campaign" / "procgen" / "planet_gen_data.csv").read_text(encoding="utf-8").splitlines()[1]
            after = [f for f in scan_mod(mod).findings if f.id == "procgen-mod-body-leak"]
        self.assertEqual(hits, ["type:star_zorg", "type:zorg_planet"])
        self.assertEqual(star_row, "star_zorg,ANY,,0,0,0,800")
        self.assertEqual(planet_row, "zorg_planet,PLANET,cat_hab1,0,1")
        self.assertEqual(after, [])

    def test_unweighted_types_are_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory), star_weights="0,0,0", planet_weight="0")
            self.assertEqual([f for f in scan_mod(mod).findings if f.id == "procgen-mod-body-leak"], [])

    def test_probe_config_carries_systems_and_body_weights(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = build_probe_config(_mod(Path(directory)))
        self.assertEqual(config["mod_systems"], ["Zorg Zeta"])
        self.assertEqual(config["mod_body_types"], {"star_zorg": 105.0, "zorg_planet": 10.0, "zorg_unused": 0.0})

    def test_a_mod_that_puts_system_names_together_is_marked(self) -> None:
        # 104.61 b: Tyrador and Vacuum pick their systems' names in code (RC10W-20261226-G25, G26).
        for code, composed in (('s.createStarSystem("Zeta Two");', False), ("s.createStarSystem(pick());", True), ("// s.createStarSystem(pick());", False),
                               ('createStarSystem(s); } void createStarSystem(SectorAPI s) { s.createStarSystem("Zeta");', False)):
            with self.subTest(code), tempfile.TemporaryDirectory() as directory:
                mod = _mod(Path(directory))
                _write(mod / "data" / "scripts" / "world" / "More.java", "class More { void g(SectorAPI s) {\n" + code + "\n} }")
                self.assertEqual(build_probe_config(mod)["mod_body_types_composed"], ["star_zorg", "zorg_planet", "zorg_unused"] if composed else [])

    def test_a_composed_name_is_seen_in_a_jar(self) -> None:
        javac = shutil.which("javac")
        if javac is None:
            self.skipTest("no javac")
        plugin = "class Plugin { void go(SectorAPI s) { %s } }"
        for argument, call, composed in (('"Zeta"', "new Gen().g(s, 1);", False), ('"Zeta " + n', "new Gen().g(s, 1);", True), ('"Zeta " + n', "", False),
                                         ('Txt.get("zeta_system")', "new Gen().g(s, 1);", False)):
            with self.subTest(argument, call=call), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                _write(root / "Gen.java", "interface SectorAPI { Object createStarSystem(String name); } class Txt { static String get(String k) { return k; } }"
                       " class Gen { void createStarSystem(int n) {} void g(SectorAPI s, int n) { createStarSystem(n); s.createStarSystem(" + argument + "); } } " + plugin % call)
                subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), str(root / "Gen.java")], check=True, capture_output=True)
                _write(root / "mod" / "mod_info.json", '{"id": "m", "jars": ["m.jar"], "modPlugin": "Plugin"}')
                _write(root / "mod" / "data" / "strings" / "strings.json", '{"m": {"zeta_system": "Zeta"}}')
                with zipfile.ZipFile(root / "mod" / "m.jar", "w") as jar:
                    for path in (root / "out").glob("*.class"):
                        jar.write(path, path.name)
                self.assertEqual(survey_systems(root / "mod")[2], composed)

    def test_a_type_the_game_itself_has_is_restyled_not_added(self) -> None:
        # Obvious Neutron redraws star_neutron, and the game's own neutron stars then failed it (RC10M-20261226-G5; 104.40).
        with tempfile.TemporaryDirectory() as directory:
            core = Path(directory) / "core"
            (core / "data" / "config").mkdir(parents=True)
            (core / "data" / "config" / "planets.json").write_text('{"star_zorg": {"isStar": true}, # the game\'s own\n}', encoding="utf-8")
            config = build_probe_config(_mod(Path(directory) / "mods"), vanilla_core=core)
        self.assertEqual(config["mod_body_types"], {"zorg_planet": 10.0, "zorg_unused": 0.0})


if __name__ == "__main__":
    unittest.main()

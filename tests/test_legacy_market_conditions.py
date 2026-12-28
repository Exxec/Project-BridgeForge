"""legacy-market-condition: pre-0.9 market conditions that RC8 removed (FlowerGod, FG-SOLO-20260928)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.test_personality_ids import _class_with_strings


def _mod(root: Path) -> Path:
    mod = root / "mod"
    mod.mkdir()
    (mod / "mod_info.json").write_text(json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a-RC8"}), encoding="utf-8")
    return mod


def _hits(mod: Path) -> list:
    return [f for f in scan_mod(mod).findings if f.id == "legacy-market-condition"]


class LegacyMarketConditionTests(unittest.TestCase):
    def test_jar_class_adding_a_removed_condition_is_manual(self) -> None:
        # FlowerGod's Shek_KongEvening adds antimatter_fuel_production and eight more; RC8 Fatal at New Game.
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as archive:
                archive.writestr("demo/Gen.class", _class_with_strings("demo/Gen", ["antimatter_fuel_production", "arid"], ["addCondition"]))
            hits = _hits(mod)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].classification, "MANUAL")
        self.assertIn("antimatter_fuel_production -> fuelprod", hits[0].explanation)

    def test_loose_source_hit_and_ported_code_is_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            source = mod / "data" / "scripts" / "Gen.java"
            source.parent.mkdir(parents=True)
            source.write_text('class Gen { void g(M m) { m.addCondition("ore_complex"); } }\n', encoding="utf-8")
            unported = _hits(mod)
            # Ported code maps the old ids and calls addIndustry, which 0.8.1a's MarketAPI lacked.
            source.write_text('class Gen { void g(M m) { if ("ore_complex".equals(x)) m.addIndustry("mining"); else m.addCondition(x); } }\n', encoding="utf-8")
            ported = _hits(mod)
        self.assertEqual(len(unported), 1)
        self.assertEqual(ported, [])

    def test_an_id_that_is_also_an_rc8_industry_alone_is_quiet(self) -> None:
        # The 2026-09-28 sweep: seven classes (Omega-Trauma's, live-validated) hold "spaceport" for industry lookups.
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as archive:
                archive.writestr("demo/Post.class", _class_with_strings("demo/Post", ["spaceport"], ["addCondition"]))
            hits = _hits(mod)
        self.assertEqual(hits, [])

    def test_a_condition_the_mod_defines_itself_is_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            source = mod / "data" / "scripts" / "Gen.java"
            source.parent.mkdir(parents=True)
            source.write_text('class Gen { void g(M m) { m.addCondition("spaceport"); } }\n', encoding="utf-8")
            (mod / "data" / "campaign").mkdir(parents=True)
            (mod / "data" / "campaign" / "market_conditions.csv").write_text("name,id\nPort,spaceport\n", encoding="utf-8")
            hits = _hits(mod)
        self.assertEqual(hits, [])

    def test_a_listed_market_file_with_removed_conditions_is_manual_and_an_unlisted_one_is_not_read(self) -> None:
        # ROADMAP-3 104.51: Firestorm Federation's procella_ignifera.json, a Fatal at New Game (RC10P-20261226-G11).
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            econ = mod / "data" / "campaign" / "econ"
            econ.mkdir(parents=True)
            (econ / "economy.json").write_text('{"starSystems":["a.json","ported.json",],}', encoding="utf-8")
            (econ / "a.json").write_text('{"markets":[{"startingConditions":[\n#"ore_complex",\n"spaceport","population_5",]},]}', encoding="utf-8")
            (econ / "ported.json").write_text('{"markets":[{"startingConditions":["population_3"],"industries":["spaceport"]}]}', encoding="utf-8")
            (econ / "unlisted.json").write_text('{"markets":[{"startingConditions":["military_base"]}]}', encoding="utf-8")
            hits = _hits(mod)
        self.assertEqual([(hit.classification, hit.file, hit.evidence) for hit in hits],
                         [("MANUAL", "data/campaign/econ/a.json", ["data/campaign/econ/a.json: spaceport"])])

    def test_a_list_handed_to_a_helper_that_adds_it_is_found_in_sources_and_jars(self) -> None:
        # ROADMAP-3 104.41 d: AI War and Thule Legacy, "Market condition [spaceport] not found" at New Game (RC10M-20261226-G10).
        helper = "class Markets { static void add(M m, List<String> all) { for (String c : all) m.addCondition(c); } }"
        lists = 'class Sys { void g(M m) { Markets.add(m, Arrays.asList("spaceport", Conditions.MILITARY_BASE)); } }'
        for name, sources, expected in (("split", (helper, lists), ["military_base, spaceport"]),
                                        ("ported helper", (helper.replace("m.addCondition(c)", "m.addIndustry(c)"), lists), []),
                                        ("a ported helper is named too", (helper, lists.replace("void g", "Ported p; void g")), []),
                                        ("helper not named", (helper, lists.replace("Markets", "Other")), []),
                                        ("only tested and removed", (helper, 'class Sys { void g(M m) { if (m.hasCondition("ore_complex")) m.removeCondition(Conditions.MILITARY_BASE); Markets.add(m, x); } }'), []),
                                        ("ambiguous id alone", (helper, lists.replace(", Conditions.MILITARY_BASE", "")), [])):
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                mod = _mod(Path(directory))
                (mod / "data" / "scripts").mkdir(parents=True)
                (mod / "data" / "scripts" / "Ported.java").write_text("class Ported { void a(M m) { m.addIndustry(x); } }", encoding="utf-8")
                for file, text in zip(("Markets", "Sys"), sources, strict=True):
                    (mod / "data" / "scripts" / f"{file}.java").write_text(text, encoding="utf-8")
                self.assertEqual([e.partition(": ")[2] for hit in _hits(mod) for e in hit.evidence], expected)
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as archive:
                archive.writestr("demo/Markets.class", _class_with_strings("demo/Markets", [], ["addCondition"]))
                archive.writestr("demo/Sys.class", _class_with_strings("demo/Sys", ["military_base"], ["demo/Markets"]))
            self.assertEqual([hit.evidence for hit in _hits(mod)], [["jars/m.jar!demo/Sys.class: military_base"]])

    @unittest.skipUnless(shutil.which("javac"), "javac not on PATH")
    def test_an_id_a_jar_only_tests_for_is_not_one_it_hands_over(self) -> None:
        # Review of PR 406.
        code = """package demo; interface M { boolean hasCondition(String c); void removeCondition(String c); void addCondition(String c); }
            class Markets { static void add(M m, String c) { m.addCondition(c); } }
            class Tests { void g(M m) { if (m.hasCondition("ore_complex")) m.removeCondition("ore_complex"); Markets.add(m, "ice"); } }
            class Gives { void g(M m) { if (!m.hasCondition("military_base")) Markets.add(m, "military_base"); } }"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mod = _mod(root)
            (root / "M.java").write_text(code, encoding="utf-8")
            subprocess.run(["javac", "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), str(root / "M.java")], check=True, capture_output=True)
            (mod / "jars").mkdir()
            with zipfile.ZipFile(mod / "jars" / "m.jar", "w") as archive:
                for path in (root / "out" / "demo").glob("*.class"):
                    archive.write(path, f"demo/{path.name}")
            self.assertEqual([hit.evidence for hit in _hits(mod)], [["jars/m.jar!demo/Gives.class: military_base"]])

    def test_a_malformed_economy_is_skipped_and_nothing_outside_the_mod_is_read(self) -> None:
        # Review of PR 405: each of these stopped the whole scan or read a file outside the mod.
        with tempfile.TemporaryDirectory() as directory:
            mod = _mod(Path(directory))
            econ = mod / "data" / "campaign" / "econ"
            econ.mkdir(parents=True)
            outside = Path(directory).resolve() / "outside.json"
            outside.write_text('{"markets":[{"startingConditions":["spaceport"]}]}', encoding="utf-8")
            up = "../" * (len(econ.relative_to(directory).parts)) + "outside.json"
            (econ / "a.json").write_text('{"markets":[{"startingConditions":5},7]}', encoding="utf-8")
            (econ / "economy.json").write_text(json.dumps({"starSystems": ["a.json", str(outside), up, 3]}), encoding="utf-8")
            self.assertEqual(_hits(mod), [])


if __name__ == "__main__":
    unittest.main()

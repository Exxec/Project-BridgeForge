"""ROADMAP-3 106.3, area 6: answers of the atlas that named the wrong id, the wrong mod or a fault that is none."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.atlas import atlas
from bridgeforge.atlas.atlas_census_libs_report import libraries
from bridgeforge.atlas.atlas_census_report import api_usage
from bridgeforge.atlas.atlas_report import diff_data, diff_text, id_data
from bridgeforge.atlas.atlas_rules import forecast
from tests.support import javac_path
from tests.test_atlas import build, class_bytes, make_mod, make_vanilla, temp_root, write
from tests.test_atlas_calls import jar_mod
from tests.test_jar_linkage import _compile, _jar

WEAPONS = "data/weapons/weapon_data.csv"
IDS = "com/fs/starfarer/api/impl/campaign/ids/"
GAME = {
    IDS + "Factions.java": "package com.fs.starfarer.api.impl.campaign.ids; public class Factions { public static final String DIKTAT = \"%s\"; }",
    "com/fs/starfarer/api/MarketAPI.java": "package com.fs.starfarer.api; public interface MarketAPI { void addIndustry(String id); boolean hasCondition(String id); boolean hasCondition(String note, String id); }",
    "com/fs/starfarer/api/Base.java": "package com.fs.starfarer.api; public class Base { public void keep() {} }",
}


def reads(conn, mod: str, kind: str) -> set[tuple[str, str]]:
    return {(r["id"], r["action"]) for r in conn.execute("SELECT id, action FROM facts WHERE mod = ? AND kind = ?", (mod, kind))}


def findings(conn, *mods: str) -> list:
    return forecast(conn, atlas.resolve_mods(conn, list(mods)))["findings"]


class CompiledTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _core(self, root: Path, diktat: str = "sindrian_diktat", tag: str = "") -> Path:
        classes = _compile(self.javac, root / f"game{tag}", {k: v % diktat if "%s" in v else v for k, v in GAME.items()})
        _jar(classes, make_vanilla(root, {"data/world/factions/d.faction": json.dumps({"id": diktat})}) / "starfarer.api.jar")
        return classes

    def test_a_game_constant_stands_for_its_value_and_follows_the_core(self) -> None:
        with temp_root() as root:
            self._core(root)
            make_mod(root / "mods", "m", {"data/scripts/A.java": "package data.scripts; class A { void f() { g.getFaction(Factions.DIKTAT); g.getFaction(Factions.LATER); } }"})
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual(reads(conn, "m", "faction"), {("sindrian_diktat", "reads"), ("later", "reads")})
            self.assertEqual(sorted(id_data(conn, "sindrian_diktat")["mods"]), ["m", "vanilla"])
            conn.close()
            self._core(root, "renamed_diktat", "2")
            _, stats = build(root)
            self.assertEqual((stats["unchanged"], reads(atlas.connect(db), "m", "faction")), (1, {("renamed_diktat", "reads"), ("later", "reads")}))
            (root / "starsector-core/starfarer.api.jar").unlink()  # a core without it: the name is all there is
            build(root)
            self.assertIn(("diktat", "reads"), reads(atlas.connect(db), "m", "faction"))

    def test_both_ids_of_a_choice_and_the_start_of_a_built_id_are_read_from_a_jar(self) -> None:
        source = ("package m; import com.fs.starfarer.api.*; public class U { void f(MarketAPI m, String x) {"
                  " m.hasCondition(x.isEmpty() ? \"cold\" : \"hot\"); m.addIndustry(\"farm\" + x); } }")
        with temp_root() as root:
            classes = self._core(root)
            write(root / "starsector-core/data/campaign/market_conditions.csv", "name,id\nC,cold\nH,hot\nO,other\n")
            mod = make_mod(root / "mods", "m", {"mod_info.json": json.dumps({"id": "m", "version": "1", "jars": ["m.jar"]})})
            _jar(_compile(self.javac, root / "own", {"m/U.java": source}, classpath=classes), mod / "m.jar")
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual({ident for ident, action in reads(conn, "m", "condition") if action == "reads"}, {"cold", "hot"})
            self.assertTrue([1 for ident, _ in reads(conn, "m", "industry") if ident.startswith("farm")], reads(conn, "m", "industry"))

    def test_a_choice_that_is_another_argument_is_not_the_id(self) -> None:
        source = ("package m; import com.fs.starfarer.api.*; public class U { void f(MarketAPI m, String x) {"
                  " m.hasCondition(x.isEmpty() ? \"cold\" : \"hot\", \"other\"); } }")
        with temp_root() as root:
            classes = self._core(root)
            mod = make_mod(root / "mods", "m", {"mod_info.json": json.dumps({"id": "m", "version": "1", "jars": ["m.jar"]})})
            _jar(_compile(self.javac, root / "own", {"m/U.java": source}, classpath=classes), mod / "m.jar")
            db, _ = build(root)
            self.assertEqual({ident for ident, action in reads(atlas.connect(db), "m", "condition") if action == "reads"}, {"other"})

    def test_a_game_method_called_on_the_mods_own_class_is_a_use_of_it(self) -> None:
        with temp_root() as root:
            classes = self._core(root)
            for mod_id, body in (("uses", "keep();"), ("has_its_own", "keep(); } public void keep() {")):
                source = f"package m; public class U extends com.fs.starfarer.api.Base {{ void f() {{ {body} }} }}"
                mod = make_mod(root / "mods", mod_id, {"mod_info.json": json.dumps({"id": mod_id, "version": "1", "jars": ["m.jar"]})})
                _jar(_compile(self.javac, root / f"own_{mod_id}", {"m/U.java": source}, classpath=classes), mod / "m.jar")
            db, _ = build(root)
            data = api_usage(atlas.connect(db), "com.fs.starfarer.api.Base.keep")
            self.assertEqual([m["mod"] for entry in data["shown"] for m in entry["mods"]], ["uses"])


class OwnConstantTests(unittest.TestCase):
    def test_a_mods_own_class_of_that_name_is_not_the_games(self) -> None:
        call = "class %s { void f() { g.getFaction(Factions.DIKTAT); } }"
        own = 'class Factions { public static final String DIKTAT = "my_dik"; }'
        with temp_root() as root:
            make_vanilla(root)
            make_mod(root / "mods", "m", {
                "data/scripts/Factions.java": f"package data.scripts; public {own}",
                "data/scripts/Near.java": "package data.scripts; " + call % "Near",
                "data/scripts/sub/Imports.java": "package data.scripts.sub;\nimport data.scripts.Factions;\n" + call % "Imports",
                "data/scripts/Game.java": "package data.scripts;\nimport com.fs.starfarer.api.impl.campaign.ids.Factions;\n" + call % "Game",
                "data/scripts/sub/Far.java": "package data.scripts.sub;\nimport com.fs.starfarer.api.impl.campaign.ids.*;\n" + call % "Far"})
            db, _ = build(root)
            rows = atlas.connect(db).execute("SELECT id, file FROM facts WHERE mod = 'm' AND kind = 'faction' AND action = 'reads'")
            self.assertEqual({r["file"].rpartition("/")[2]: r["id"] for r in rows},
                             {"Near.java": "my_dik", "Imports.java": "my_dik", "Game.java": "diktat", "Far.java": "diktat"})


class RuleTests(unittest.TestCase):
    def test_the_likely_winner_is_the_last_by_mod_name_not_by_folder(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            for folder, name, mod_id in (("aaa", "Zulu", "p1"), ("zzz", "Alpha", "p2"), ("mmm", "alpha lower", "p3")):
                make_mod(root / "mods", mod_id, {WEAPONS: f"name,id\n{name},g\n"}, name=name, folder=folder)
            db, _ = build(root)
            conn = atlas.connect(db)
            (pair,) = findings(conn, "p1", "p2")
            self.assertIn("'p1' (Zulu) likely wins", pair.summary)
            (three,) = findings(conn, "p1", "p2", "p3")
            self.assertIn("'p3' (alpha lower) likely wins", three.summary)  # `compareTo` puts lower case after upper case

    def test_a_script_and_its_own_compiled_class_are_no_shadowed_class(self) -> None:
        script = {"data/scripts/Z.java": "package data.scripts;\npublic class Z { }\n"}
        with temp_root() as root:
            make_vanilla(root)
            jar_mod(root / "mods", "both", {"data/scripts/Z.class": class_bytes("data/scripts/Z")}, script)
            jar_mod(root / "mods", "compiled", {"data/scripts/Z.class": class_bytes("data/scripts/Z")})
            make_mod(root / "mods", "loose", {"data/scripts/Z.java": "package data.scripts;\npublic class Z { int other; }\n"})
            make_mod(root / "mods", "loose2", script)
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual([f for f in findings(conn, "both") if f.rule == "ATLAS-SHADOW-CLASS"], [])
            differ = [f.level for f in findings(conn, "loose", "loose2") if f.rule == "ATLAS-SHADOW-CLASS"]
            unknown = [(f.level, "not known" in f.summary) for f in findings(conn, "compiled", "loose2") if f.rule == "ATLAS-SHADOW-CLASS"]
            self.assertEqual((differ, unknown), (["MANUAL"], [("REVIEW", True)]))

    def test_a_compiled_class_against_the_same_script_in_two_mods_is_still_reported(self) -> None:
        script = {"data/scripts/Z.java": "package data.scripts;\npublic class Z { }\n"}
        with temp_root() as root:
            make_vanilla(root)
            for mod_id, files in (("jar", None), ("ships_both", script)):
                jar_mod(root / "mods", mod_id, {"data/scripts/Z.class": class_bytes("data/scripts/Z")}, files)
            for mod_id in ("s1", "s2"):
                make_mod(root / "mods", mod_id, script)
            db, _ = build(root)
            conn = atlas.connect(db)
            for others, levels in ((["s1"], ["REVIEW"]), (["s1", "s2"], ["REVIEW"]), (["s1", "ships_both"], [])):  # it ships this script and class
                with self.subTest(others=others):
                    self.assertEqual([f.level for f in findings(conn, "jar", *others)], levels)

    def test_an_id_that_starts_with_a_digit_is_seen_as_a_mention(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            make_mod(root / "mods", "owner", {WEAPONS: "name,id\nW,7s_gun\nX,a-b.c\n"})
            make_mod(root / "mods", "user", {"data/scripts/A.java": 'package data.scripts; class A { String a = "7s_gun", b = "a-b.c", c = "7s_other"; }'})
            db, _ = build(root)
            self.assertEqual(reads(atlas.connect(db), "user", "weapon"), {("7s_gun", "references"), ("a-b.c", "references")})


class ReportTests(unittest.TestCase):
    def test_a_row_with_other_values_is_a_difference_and_an_equal_one_is_none(self) -> None:
        with temp_root() as root:
            for place, value in (("original", "1"), ("working", "9")):
                make_mod(root / place, "d", {WEAPONS: f"name,id,op\nW,changed,{value}\nS,same,1\n"})
            db = root / "a.sqlite"
            atlas.build_atlas([root / "working"], db, True, [root / "original"])
            conn = atlas.connect(db)
            data = diff_data(conn, atlas.resolve_mods(conn, ["d"])[0])
            self.assertEqual(len(data["changed"]), 1)
            self.assertIn("changed", diff_text(data, 9))
            self.assertNotIn("same", diff_text(data, 9))

    def test_a_script_that_imports_its_own_mods_jar_calls_no_library(self) -> None:
        script = ("package data.scripts;\nimport org.magiclib.util.MagicUI;\nimport data.scripts.util.Own;\n"
                  "class A { void f() { MagicUI.go(); Own.go(); } }\n")
        with temp_root() as root:
            make_vanilla(root)
            jar_mod(root / "mods", "m", {"data/scripts/util/Own.class": class_bytes("data/scripts/util/Own")}, {"data/scripts/A.java": script})
            db, _ = build(root)
            text = json.dumps(libraries(atlas.connect(db)))
            self.assertIn("MagicUI", text)
            self.assertNotIn("Own", text)


if __name__ == "__main__":
    unittest.main()

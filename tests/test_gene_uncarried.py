"""ROADMAP-3 106.3, second review of area 5: what a gene's closure used to leave out without a word."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.class_uses import ClassNames, used_by_source
from bridgeforge.genome.class_members import uncarried_classes
from bridgeforge.genome.dependents import graded
from bridgeforge.genome.gene import _one_per_file, describe
from bridgeforge.vendor_plan import vendor_plan
from tests.support import javac_path, resolved_temp_dir, write_text as _write

ROWS = {"hullmod": "data/hullmods/hull_mods.csv", "weapon": "data/weapons/weapon_data.csv", "hull": "data/hulls/ship_data.csv",
        "system": "data/shipsystems/ship_systems.csv"}


def _json(path: Path, data: object) -> None:
    _write(path, json.dumps(data))


def _mod(root: Path, files: dict[str, object], **info: object) -> Path:
    mod = root / "mod"
    _json(mod / "mod_info.json", {"id": "donor", "name": "Donor", "version": "1", **info})
    for name, content in files.items():
        _write(mod / name, content if isinstance(content, str) else json.dumps(content))
    return mod


def _core(root: Path) -> Path:
    core = root / "core"
    _write(core / ROWS["hull"], "name,id\nLasher,lasher\n")
    _json(core / "data/hulls/lasher.ship", {"hullId": "lasher"})
    _json(core / "data/weapons/proj/core_shot.proj", {"id": "core_shot"})
    _write(core / ROWS["system"], "name,id\nS,core_sys\n")
    _json(core / "data/config/custom_entities.json", {"core_base": {}})
    _json(core / "data/strings/strings.json", {"core": {"hello": "Hello"}})
    return core


def _jar(root: Path, target: Path, sources: dict[str, str]) -> None:
    """Compile `sources` ({class path without .java: text}) into the jar `target`."""
    work = root / f"build-{target.stem}-{len(sources)}"
    for name, text in sources.items():
        _write(work / "src" / f"{name}.java", text)
    subprocess.run([javac_path(), "-encoding", "UTF-8", "-proc:none", "--release", "17", "-d", str(work / "out"),
                    *(str(work / "src" / f"{name}.java") for name in sources)], check=True, capture_output=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as archive:
        for path in sorted((work / "out").rglob("*.class")):
            archive.write(path, path.relative_to(work / "out").as_posix())


def _paths(gene: dict) -> set[str]:
    return {member["path"] for member in gene["members"]}


def _hullmod(script: str) -> dict[str, object]:
    return {ROWS["hullmod"]: f"name,id,script\nX,x_mod,{script}\n"}


HELPER = {"data/scripts/util/Helper.java": "package data.scripts.util;\npublic class Helper { public static float x() { return 1f; } }\n",
          "data/scripts/util/Unused.java": "package data.scripts.util;\npublic class Unused { }\n"}


class SourceUseTests(unittest.TestCase):
    NAMES = ClassNames({"a.Me", "a.Near", "b.Far", "b.Other", "b.Near", "c.Nest", "c.Nest$In", "d.Text"})

    def _used(self, body: str) -> list[str]:
        return sorted(used_by_source("a.Me", f"package a;\n{body}", self.NAMES))

    def test_every_way_to_name_a_class(self) -> None:
        for body, wanted in ((  # what the source says, what it uses
                "import b.Far;\nclass Me { }", ["b.Far"]), ("import b.*;\nclass Me { Far f; }", ["b.Far"]),
                ("import static b.Far.RATE;\nclass Me { }", ["b.Far"]), ("import static b.Far.*;\nclass Me { }", ["b.Far"]),
                ("class Me { Object o = new b . Far(); }", ["b.Far"]), ("import c.Nest.In;\nclass Me { }", ["c.Nest", "c.Nest$In"]),
                ("class Me { float f = c.Nest.In.RATE; }", ["c.Nest", "c.Nest$In"]), ("class Me { Near n; }", ["a.Near"])):
            with self.subTest(body=body):
                self.assertEqual(self._used(body), wanted)

    def test_a_wildcard_import_does_not_bring_the_whole_package_nor_beat_a_nearer_class(self) -> None:
        self.assertEqual(self._used("import b.*;\nclass Me { Near n; Far f; }"), ["a.Near", "b.Far"])

    def test_comments_and_texts_are_not_code(self) -> None:
        self.assertEqual(self._used('// b.Far\n/* c.Nest */ class Me { String s = "d.Text"; String u = "http://x"; b.Far f; }'), ["b.Far"])


class ScriptClosureTests(unittest.TestCase):
    def test_wildcard_static_and_full_names_are_followed(self) -> None:
        script = ("package data.hullmods;\nimport data.scripts.util.*;\nimport static data.scripts.other.Consts.RATE;\n"
                  "public class M { float a() { return Helper.x() + RATE + new data.scripts.third.Third().y(); } }\n")
        with resolved_temp_dir() as root:
            mod = _mod(root, {**_hullmod("data.hullmods.M"), **HELPER, "data/hullmods/M.java": script,
                              "data/scripts/other/Consts.java": "package data.scripts.other;\npublic class Consts { }\n",
                              "data/scripts/third/Third.java": "package data.scripts.third;\npublic class Third { }\n"})
            gene = describe(mod, "hullmod:x_mod", vanilla_core=_core(root))
        self.assertLessEqual({"data/scripts/util/Helper.java", "data/scripts/other/Consts.java", "data/scripts/third/Third.java"}, _paths(gene))
        self.assertNotIn("data/scripts/util/Unused.java", _paths(gene))  # one import does not drag the package in
        self.assertEqual(gene["unknowns"]["missing"], [])

    def test_the_net_names_a_class_the_members_use_and_do_not_hold(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {**_hullmod("data.hullmods.M"), **HELPER, "data/hullmods/M.java":
                              "package data.hullmods;\nimport data.scripts.util.*;\npublic class M { float a() { return Helper.x(); } }\n"})
            members = describe(mod, "hullmod:x_mod", vanilla_core=_core(root))["members"]
            whole = uncarried_classes(mod, members)
            cut = uncarried_classes(mod, [m for m in members if "Helper" not in m["path"]])
        self.assertEqual(whole, [])
        self.assertEqual(cut, ["class data.scripts.util.Helper (used by data.hullmods.M; the gene does not hold it)"])

    def _absent(self, script: str, core: bool = True, **info: object) -> tuple[list[str], list[str]]:
        with resolved_temp_dir() as root:
            mod = _mod(root, _hullmod(script), **info)
            gene = describe(mod, "hullmod:x_mod", vanilla_core=_core(root) if core else None)
        return gene["unknowns"]["missing"], [s["path"] for s in gene["unknowns"]["suspects"]]

    def test_a_script_class_nobody_holds_is_missing_and_an_unknown_one_stays_unknown(self) -> None:
        missing, _suspects = self._absent("data.hullmods.Gone")
        self.assertEqual(len(missing), 1)
        self.assertIn("class data.hullmods.Gone", missing[0])
        self.assertEqual(self._absent("org.magiclib.X"), ([], ["org.magiclib.X"]))
        self.assertEqual(self._absent("data.hullmods.Gone", core=False), ([], ["data.hullmods.Gone"]))
        self.assertEqual(self._absent("data.hullmods.Gone", dependencies=[{"id": "somelib"}]), ([], ["data.hullmods.Gone"]))


@unittest.skipUnless(javac_path(), "needs javac")
class JarClosureTests(unittest.TestCase):
    MAIN = "package data.hullmods;\nimport data.scripts.util.*;\npublic class M { public Object a() { return %s; } }\n"

    def test_the_loaded_class_is_followed_not_an_older_source(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {**_hullmod("data.hullmods.M"), "src/data/hullmods/M.java": self.MAIN % "null"}, jars=["jars/m.jar"])
            _jar(root, mod / "jars/m.jar", {"data/hullmods/M": self.MAIN % "new Helper[2]", "data/scripts/util/Helper":
                                            "package data.scripts.util;\npublic class Helper { }\n"})
            gene = describe(mod, "hullmod:x_mod", vanilla_core=_core(root))
            for_revenantlib = vendor_plan(mod, ["hullmod:x_mod"])
        self.assertIn("jars/m.jar!data/scripts/util/Helper.class", _paths(gene))
        self.assertNotIn("Helper", json.dumps(for_revenantlib["include"]))  # RevenantLib rebuilds from the source, which has none

    def _two_jars(self, root: Path, spare: str, *, only_spare: bool = False) -> dict:
        mod = _mod(root, _hullmod("data.hullmods.M"), jars=["jars/mod.jar"])
        _jar(root / "old", mod / spare, {"data/hullmods/M": self.MAIN.replace("import data.scripts.util.*;\n", "") % '"old"'})
        other = "Else" if only_spare else "M"
        _jar(root / "new", mod / "jars/mod.jar", {f"data/hullmods/{other}": f"package data.hullmods;\npublic class {other} {{ }}\n"})
        return describe(mod, "hullmod:x_mod", vanilla_core=_core(root))

    def test_a_class_comes_from_the_listed_jar(self) -> None:
        for spare in ("jars/mod-old.jar", "backup/mod.jar"):  # each sorts before jars/mod.jar
            with self.subTest(spare=spare), resolved_temp_dir() as root:
                gene = self._two_jars(root, spare)
                self.assertEqual({p for p in _paths(gene) if ".class" in p}, {"jars/mod.jar!data/hullmods/M.class"})

    def test_a_class_only_an_unlisted_jar_holds_is_missing(self) -> None:
        with resolved_temp_dir() as root:
            gene = self._two_jars(root, "jars/mod-old.jar", only_spare=True)
        self.assertFalse([p for p in _paths(gene) if ".class" in p])
        self.assertIn("data.hullmods.M", gene["unknowns"]["missing"][0])

    def test_a_jar_class_using_the_id_is_a_dependent(self) -> None:
        user = 'package data.x;\npublic class %s { public String a() { return "%s"; } }\n'
        with resolved_temp_dir() as root:
            mod = _mod(root, _hullmod(""), jars=["jars/m.jar"])
            _jar(root, mod / "jars/m.jar", {"data/x/User": user % ("User", "x_mod"), "data/x/Near": user % ("Near", "x_mod_two")})
            core = _core(root)
            rows = graded(describe(mod, "hullmod:x_mod", vanilla_core=core), [], core, [], mod)
        self.assertEqual(rows, [{"from": "jars/m.jar!data/x/User.class", "to": "hullmod:x_mod", "grade": "mention", "loaded": "unknown"}])

    def test_texts_shown_by_a_compiled_class_are_needs(self) -> None:
        sources = {"com/fs/starfarer/api/SettingsAPI": "package com.fs.starfarer.api;\npublic interface SettingsAPI { String getString(String a, String b); }\n",
                   "data/hullmods/M": "package data.hullmods;\npublic class M { com.fs.starfarer.api.SettingsAPI s;\n"
                                      ' String a() { return s.getString("mine", "tip"); } String t(String id) { return s.getString("mine", id); }\n'
                                      ' String b() { return t("two"); } }\n'}
        with resolved_temp_dir() as root:
            mod = _mod(root, {**_hullmod("data.hullmods.M"), "data/strings/strings.json": {"mine": {"tip": "T", "two": "2", "three": "3"}}},
                       jars=["jars/m.jar"])
            _jar(root, mod / "jars/m.jar", sources)
            gene = describe(mod, "hullmod:x_mod", vanilla_core=_core(root))
        self.assertEqual(gene["needs"]["donor"], ["data/strings/strings.json#/mine/tip", "data/strings/strings.json#/mine/two"])
        self.assertTrue(any("at run time" in s["reason"] for s in gene["unknowns"]["suspects"]))


class ContentClosureTests(unittest.TestCase):
    def _gene(self, files: dict[str, object], anchor: str, *, core: bool = True) -> dict:
        with resolved_temp_dir() as root:
            return describe(_mod(root, files), anchor, vanilla_core=_core(root) if core else None)

    HULL = {ROWS["hull"]: "name,id,system id,defense id,travel drive,shield type\nX,x,,x_cloak,x_drive,%s\n",
            ROWS["system"]: "name,id\nC,x_cloak\nD,x_drive\n", "data/hulls/x.ship": {"hullId": "x"},
            "data/shipsystems/x_cloak.system": {"id": "x_cloak"}, "data/shipsystems/x_drive.system": {"id": "x_drive"}}

    def test_a_phase_hull_brings_its_cloak_and_every_hull_its_travel_drive(self) -> None:
        for shield, cloak in (("PHASE", True), ("NONE", False)):
            files = {**self.HULL, ROWS["hull"]: str(self.HULL[ROWS["hull"]]) % shield}
            with self.subTest(shield=shield):
                provides = self._gene(files, "hull:x")["provides"]
                self.assertIn("shipsystem:x_drive", provides)
                self.assertEqual("shipsystem:x_cloak" in provides, cloak)

    def test_skin_system_module_drone_and_weapon_fields_are_followed(self) -> None:
        files = {**self.HULL, ROWS["hull"]: "name,id\nX,x\nM,m\n", "data/hulls/m.ship": {"hullId": "m"},
                 ROWS["weapon"]: "name,id\nG,gun\n", "data/weapons/gun.wpn": {"id": "gun"},
                 ROWS["hullmod"]: "name,id,script\nR,gone_mod,\n",
                 "data/hulls/skins/s.skin": {"skinHullId": "s", "baseHullId": "x", "systemId": "x_drive", "removeBuiltInMods": ["gone_mod"]},
                 "data/shipsystems/x_drive.system": {"id": "x_drive", "droneVariant": "m_std", "weaponDataId": "gun"},
                 "data/variants/m_std.variant": {"variantId": "m_std", "hullId": "m"},
                 "data/variants/a.variant": {"variantId": "a", "hullId": "x", "modules": [{"S1": "m_std"}]},
                 "data/variants/b.variant": {"variantId": "b", "hullId": "x", "modules": {"S1": "m_std"}}}
        skin = self._gene(files, "hull:s")
        self.assertLessEqual({"shipsystem:x_drive", "variant:m_std", "weapon:gun", "hullmod:gone_mod"}, set(skin["provides"]))
        for variant in ("variant:a", "variant:b"):
            self.assertIn("variant:m_std", self._gene(files, variant)["provides"])

    def _gun(self, projectile: str, **more: object) -> dict[str, object]:
        return {ROWS["weapon"]: "name,id\nG,gun\n", "data/weapons/gun.wpn": {"id": "gun", "projectileSpecId": projectile}, **more}

    def test_projectiles_are_followed_to_their_children_and_an_undefined_one_is_missing(self) -> None:
        files = self._gun("shot", **{"data/weapons/proj/shot.proj": {"id": "shot", "behaviorSpec": {"projectileSpec": "child"}},
                                     "data/shipsystems/proj/child.proj": {"id": "child", "behaviorSpec": {"projectileSpec": "nobody"}}})
        gene = self._gene(files, "weapon:gun")
        self.assertIn("data/shipsystems/proj/child.proj", _paths(gene))
        self.assertEqual(gene["unknowns"]["missing"], ["projectile:nobody (projectile child behaviorSpec.projectileSpec)"])
        core = self._gene(self._gun("core_shot"), "weapon:gun")
        self.assertEqual((core["unknowns"]["missing"], core["needs"]["vanilla"]), ([], ["projectile:core_shot"]))

    def test_a_weapon_file_under_shipsystems_is_found_and_a_stray_one_is_missing(self) -> None:
        for path, found in (("data/shipsystems/wpn/gun.wpn", True), ("data/weapons/spare/gun.wpn", False)):
            with self.subTest(path=path):
                gene = self._gene({ROWS["weapon"]: "name,id\nG,gun\n", path: {"id": "gun"}}, "weapon:gun")
                self.assertEqual(path in _paths(gene), found)
                self.assertEqual(bool(gene["unknowns"]["missing"]), not found)

    def test_a_ship_file_whose_row_is_commented_out_defines_no_hull(self) -> None:
        files = {ROWS["hull"]: "name,id\n#X,x\n", "data/hulls/x.ship": {"hullId": "x"},
                 "data/variants/v.variant": {"variantId": "v", "hullId": "x"}}
        from bridgeforge.genome.isolation import missing_parts

        with resolved_temp_dir() as root:
            mod = _mod(root, files)
            gene = describe(mod, "variant:v", vanilla_core=_core(root))
            judged = missing_parts(mod, [gene], mod)
        self.assertEqual([part["donor"] for part in judged], ["lacks"])  # the donor has the file, and no hull either
        self.assertNotIn("hull:x", gene["provides"])
        self.assertIn("RC8-97", gene["unknowns"]["missing"][0])

    def test_a_changed_copy_of_a_vanilla_hull_or_system_stays_a_part(self) -> None:
        files = {"data/hulls/lasher.ship": {"hullId": "lasher", "spriteName": "graphics/l.png"}, "graphics/l.png": "x",
                 "data/shipsystems/core_sys.system": {"id": "core_sys"},
                 "data/hulls/skins/s.skin": {"skinHullId": "s", "baseHullId": "lasher", "systemId": "core_sys"},
                 "data/variants/v.variant": {"variantId": "v", "hullId": "s"}}
        parts = {"data/hulls/lasher.ship", "graphics/l.png", "data/shipsystems/core_sys.system"}
        gene = self._gene(files, "variant:v")
        self.assertLessEqual(parts, _paths(gene))
        self.assertEqual(gene["unknowns"], {"missing": [], "suspects": []})
        self.assertLessEqual({"hull:lasher", "shipsystem:core_sys"}, set(gene["needs"]["vanilla"]))  # their rows are the game's
        alone = self._gene(files, "variant:v", core=False)
        self.assertLessEqual(parts, _paths(alone))
        self.assertEqual(alone["unknowns"]["missing"], [])
        self.assertEqual({m for s in alone["unknowns"]["suspects"] if "undecided" in s["reason"] for m in s["mentions"]}, {"lasher", "core_sys"})

    def test_every_class_field_of_a_spec_is_judged(self) -> None:
        from bridgeforge.scan.scan_class_references import SPEC_CLASS_FIELDS, SYSTEM_CLASS_FIELDS

        fields = {"onHitEffect", "everyFrameEffect", "onFireEffect", "beamEffect", "onExplosionEffect", *SPEC_CLASS_FIELDS}
        gene = self._gene({ROWS["weapon"]: "name,id\nG,gun\n", "data/weapons/gun.wpn":
                           {"id": "gun", "behaviorSpec": {field: f"data.x.{field}" for field in fields}}}, "weapon:gun")
        self.assertEqual({m.split(" ")[1] for m in gene["unknowns"]["missing"]}, {f"data.x.{field}" for field in fields})
        fields = {"statsScript", "aiScript", *SYSTEM_CLASS_FIELDS}
        gene = self._gene({ROWS["system"]: "name,id\nS,sys\n", "data/shipsystems/sys.system":
                           {"id": "sys", **{field: f"data.x.{field}" for field in fields}}}, "shipsystem:sys")
        self.assertEqual({m.split(" ")[1] for m in gene["unknowns"]["missing"]}, {f"data.x.{field}" for field in fields})

    def test_an_entity_brings_the_chain_of_its_base_entries(self) -> None:
        code = {**_hullmod("data.hullmods.M"), "data/hullmods/M.java": 'package data.hullmods;\npublic class M { String a = "kid"; }\n', "graphics/b.png": "x"}
        table = "data/config/custom_entities.json"
        gene = self._gene({**code, table: {"kid": {"baseId": "mid"}, "mid": {"baseId": "top", "icon": "graphics/b.png"}, "top": {"baseId": "core_base"}}}, "hullmod:x_mod")
        self.assertLessEqual({f"{table}#/kid", f"{table}#/mid", f"{table}#/top", "graphics/b.png"}, _paths(gene))
        self.assertIn("entity-type:core_base", gene["needs"]["vanilla"])
        self.assertEqual(gene["unknowns"]["missing"], [])
        gone = self._gene({**code, table: {"kid": {"baseId": "nobody"}}}, "hullmod:x_mod")
        self.assertIn("entity-type:nobody", gone["unknowns"]["missing"][0])
        looped = self._gene({**code, table: {"kid": {"baseId": "mid"}, "mid": {"baseId": "kid"}}}, "hullmod:x_mod")
        self.assertIn(f"{table}#/mid", _paths(looped))

    def test_the_codex_loadout_is_named_and_not_carried(self) -> None:
        gene = self._gene({ROWS["hull"]: "name,id,codex variant id\nX,x,v\n", "data/hulls/x.ship": {"hullId": "x"},
                           "data/variants/v.variant": {"variantId": "v", "hullId": "x"}}, "hull:x")
        self.assertNotIn("variant:v", gene["provides"])
        self.assertEqual([s["mentions"] for s in gene["unknowns"]["suspects"]], [["v"]])

    def test_a_description_of_another_type_does_not_stand_for_the_kinds_own(self) -> None:
        table = "id,type,text1\nx,%s,first\nx,%s,second\n"
        base = {ROWS["hull"]: "name,id\nX,x\n", "data/hulls/x.ship": {"hullId": "x"}}
        wrong = self._gene({**base, "data/strings/descriptions.csv": table % ("SHIP_SYSTEM", "SHIP")}, "hull:x")
        self.assertNotIn("data/strings/descriptions.csv [x]", _paths(wrong))
        self.assertIn("of type SHIP", wrong["unknowns"]["missing"][0])
        right = self._gene({**base, "data/strings/descriptions.csv": table % ("SHIP", "SHIP_SYSTEM")}, "hull:x")
        self.assertIn("data/strings/descriptions.csv [x]", _paths(right))
        self.assertEqual(right["unknowns"]["missing"], [])

    def test_a_file_named_in_two_letter_cases_is_one_member(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {ROWS["weapon"]: "name,id\nG,gun\n", "graphics/Gun.png": "x", "data/weapons/gun.wpn":
                              {"id": "gun", "turretSprite": "graphics/Gun.png", "hardpointSprite": "graphics/gun.png"}})
            if not (mod / "graphics/gun.png").is_file():
                _write(mod / "graphics/gun.png", "y")  # a system that tells the cases apart: two files, two members
            one = (mod / "graphics/gun.png").samefile(mod / "graphics/Gun.png")
            sprites = [p for p in _paths(describe(mod, "weapon:gun", vanilla_core=_core(root))) if p.startswith("graphics/")]
        self.assertEqual(len(sprites), 1 if one else 2)

    def test_two_files_whose_names_differ_in_case_are_two_members(self) -> None:
        """An all-lowercase name is its own folded name: the second file took the first one's place, seen only on Linux."""
        with resolved_temp_dir() as root:
            for name in ("Gun.png", "gun.png", "GUN.png"):
                _write(root / name, name)
            members = [{"what": "file", "path": name} for name in ("Gun.png", "gun.png", "GUN.png", "Gun.png")]
            with mock.patch.object(Path, "samefile", lambda one, other: str(one) == str(other)):
                kept = _one_per_file(root, members)
            self.assertEqual([m["path"] for m in kept], ["Gun.png", "gun.png", "GUN.png"])

    def test_json_entries_bring_their_files_and_classes(self) -> None:
        files = {**_hullmod("data.hullmods.M"), "graphics/p.jpg": "x", "graphics/e.png": "x",
                 "data/hullmods/M.java": 'package data.hullmods;\npublic class M { String a = "my_planet"; String b = "my_station"; }\n',
                 "data/config/planets.json": {"my_planet": {"texture": "graphics/p.jpg"}},
                 "data/config/custom_entities.json": {"my_station": {"pluginClass": "data.campaign.P", "spriteName": "graphics/e.png"}},
                 "data/campaign/P.java": "package data.campaign;\npublic class P { }\n"}
        self.assertLessEqual({"graphics/p.jpg", "graphics/e.png", "data/campaign/P.java"}, _paths(self._gene(files, "hullmod:x_mod")))

    def test_texts_are_needs_and_an_undefined_one_is_missing(self) -> None:
        code = ('package data.hullmods;\npublic class M { static final String C = "mine"; SettingsAPI s; String a() { return s.getString(C, "tip")'
                ' + Global.getSettings().getString("core", "hello") + s.getString("mine", "gone") + s.getString("setting"); } }\n')
        gene = self._gene({**_hullmod("data.hullmods.M"), "data/hullmods/M.java": code,
                           "data/strings/strings.json": {"mine": {"tip": "T", "spare": "S"}}}, "hullmod:x_mod")
        self.assertEqual(gene["needs"]["donor"], ["data/strings/strings.json#/mine/tip"])
        self.assertIn("string:core/hello", gene["needs"]["vanilla"])
        self.assertEqual([m.split(" ")[0] for m in gene["unknowns"]["missing"]], ["setting:setting"])
        self.assertEqual([s["path"] for s in gene["unknowns"]["suspects"]], ["data/strings/strings.json#/mine/gone"])  # stops nothing

    def test_only_the_games_own_getstring_reads_texts(self) -> None:
        from bridgeforge.genome.game_texts import texts_read_by_source

        for call, wanted in (('Global.getSettings()\n  .getString("a", "b")', ({("a", "b")}, False)), ('LunaSettings.getString("a", "b")', (set(), False)),
                             ('lunalib.lunaSettings.LunaSettings.getString("a", id)', (set(), False)), ('MagicSettings.getString("a", "b")', (set(), False)),
                             ('api.getString("a", "b")', ({("a", "b")}, False)), ('other.getString("a", "b")', (set(), True)),
                             ('Global.getSettings().getString("a", id)', (set(), True)), ('json.getString("a")', (set(), False))):
            with self.subTest(call=call):
                self.assertEqual(texts_read_by_source(f"class M {{ SettingsAPI api; String a() {{ return {call}; }} }}", {}), wanted)


class SharedPartTests(unittest.TestCase):
    """What the gene takes from a neighbour is listed, whichever field names it (106.3)."""

    def _users(self, files: dict[str, object], anchor: str) -> set[tuple[str, str]]:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, files), _core(root)
            return {(row["from"], row["to"]) for row in graded(describe(mod, anchor, vanilla_core=core), [], core, [], mod)}

    def test_hulls_sharing_a_cloak_and_a_drive(self) -> None:
        row = "%s,%s,cloak,drive,PHASE\n"
        files = {ROWS["hull"]: "name,id,defense id,travel drive,shield type\n" + row % ("A", "a") + row % ("B", "b") + "C,c,cloak,,NONE\n",
                 "data/hulls/a.ship": {"hullId": "a"}, "data/hulls/b.ship": {"hullId": "b"}, "data/hulls/c.ship": {"hullId": "c"},
                 ROWS["system"]: "name,id\nC,cloak\nD,drive\n", "data/shipsystems/cloak.system": {"id": "cloak"},
                 "data/shipsystems/drive.system": {"id": "drive"}}
        b = f"{ROWS['hull']} [b]"
        self.assertEqual(self._users(files, "hull:a"), {(b, "shipsystem:cloak"), (b, "shipsystem:drive")})  # c's is read by nothing

    def test_specs_sharing_a_part(self) -> None:
        hulls = {ROWS["hull"]: "name,id\nH,h\n", "data/hulls/h.ship": {"hullId": "h"}}
        shot = {"data/weapons/proj/a.proj": {"id": "a", "behaviorSpec": {"projectileSpec": "kid", "payloadWeaponId": "gun", "targetingLaserId": "gun"}},
                "data/shipsystems/proj/b.proj": {"id": "b", "behaviorSpec": {"projectileSpec": "kid", "payloadWeaponId": "gun"}},
                "data/weapons/proj/c.proj": {"id": "c", "behaviorSpec": {"targetingLaserId": "gun"}}, "data/weapons/proj/kid.proj": {"id": "kid"},
                ROWS["weapon"]: "name,id\nG,gun\nM,main\n", "data/weapons/gun.wpn": {"id": "gun"},
                "data/weapons/main.wpn": {"id": "main", "projectileSpecId": "a"}, "data/weapons/spare.wpn": {"id": "spare", "projectileSpecId": "a"}}
        b, c = "data/shipsystems/proj/b.proj", "data/weapons/proj/c.proj"
        self.assertEqual(self._users(shot, "weapon:main"), {(b, "projectile:kid"), (b, "weapon:gun"), (c, "weapon:gun"),
                                                            ("data/weapons/spare.wpn", "projectile:a")})
        systems = {**hulls, ROWS["system"]: "name,id\nS,sys\nT,two\n", ROWS["weapon"]: "name,id\nG,gun\n", "data/weapons/gun.wpn": {"id": "gun"},
                   "data/shipsystems/sys.system": {"id": "sys", "droneVariant": "d", "weaponDataId": "gun"},
                   "data/shipsystems/two.system": {"id": "two", "droneVariant": "d", "weaponDataId": "gun"},
                   "data/variants/d.variant": {"variantId": "d", "hullId": "h"}, "data/variants/deep/m.variant": {"variantId": "m", "hullId": "h", "modules": [{"S": "d"}]},
                   "data/hulls/skins/k.skin": {"skinHullId": "k", "baseHullId": "h", "systemId": "sys"}}
        two = "data/shipsystems/two.system"
        self.assertEqual({user for user in self._users(systems, "shipsystem:sys") if user[1] != "hull:h"},
                         {(two, "variant:d"), (two, "weapon:gun"), ("data/variants/deep/m.variant", "variant:d"), ("data/hulls/skins/k.skin", "shipsystem:sys")})


class LibraryTests(unittest.TestCase):
    def _mods(self, code: str, declared: tuple[str, ...] = ("MagicLib",), **files: object) -> list[str]:
        with resolved_temp_dir() as root:
            mod = _mod(root, {**_hullmod("data.hullmods.M"), "data/hullmods/M.java": f"package data.hullmods;\n{code}\nclass M {{ MagicRender r; }}\n",
                              **files}, dependencies=[{"id": name} for name in declared])
            return describe(mod, "hullmod:x_mod", vanilla_core=_core(root))["needs"]["mods"]

    def test_a_wildcard_import_makes_its_library_a_need(self) -> None:
        self.assertEqual(self._mods("import org.magiclib.util.*;"), ["MagicLib"])
        self.assertEqual(self._mods("import data.scripts.util.*;"), ["MagicLib"])
        self.assertEqual(self._mods("import some.strange.lib.*;"), ["MagicLib"])  # unclear: the dependency stays

    def test_the_games_the_jdks_and_the_mods_own_packages_need_no_library(self) -> None:
        own = {"data/scripts/mine/A.java": "package data.scripts.mine;\nclass A { }\n"}
        self.assertEqual(self._mods("import java.util.*;\nimport com.fs.starfarer.api.*;\nimport data.scripts.mine.*;", **own), [])

    def test_a_librarys_class_named_by_the_table_is_a_need(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, _hullmod("org.magiclib.X"), dependencies=[{"id": "MagicLib"}])
            self.assertEqual(describe(mod, "hullmod:x_mod", vanilla_core=_core(root))["needs"]["mods"], ["MagicLib"])


class VendorPlanStaysQuietTests(unittest.TestCase):
    def test_without_a_core_the_newly_followed_fields_are_not_listed_as_missing(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, {ROWS["weapon"]: "name,id\nG,gun\n", "data/weapons/gun.wpn": {"id": "gun", "projectileSpecId": "core_shot"},
                              ROWS["hull"]: "name,id,shield type,defense id,travel drive\nX,x,PHASE,phasecloak,traveldrive\n",
                              "data/hulls/x.ship": {"hullId": "x"}})
            plan = vendor_plan(mod, ["weapon:gun", "hull:x"])
        self.assertEqual((plan["missing"], plan["suspects"]), ([], []))


class UnreadableCodeTests(unittest.TestCase):
    def test_code_that_cannot_be_read_is_not_code_without_texts(self) -> None:
        from bridgeforge.genome.game_texts import texts_read_by_class

        self.assertEqual(texts_read_by_class(b"\xca\xfe\xba\xbe\x00"), (set(), True))


if __name__ == "__main__":
    unittest.main()

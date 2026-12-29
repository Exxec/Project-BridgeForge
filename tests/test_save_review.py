"""ROADMAP-3 106.3, area 4 (`bridgeforge/save/`): a save or mod nobody looked into properly must not read as "loads", "safe", "clean" or
"no known problem", and a sound save with sound mods must still get the good word. Every save, mod and core here is made up."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path

from bridgeforge.save import cmd_save
from bridgeforge.save.save_compat import SaveCompatError, check_save_compat, compare_builds
from bridgeforge.save.save_content_compat import check_save_content, removal_safety
from bridgeforge.save.save_doctor import diagnose
from bridgeforge.save.save_inspect import audit_scripts, diff_saves, inspect_save, save_provenance
from bridgeforge.save.save_reader import iter_elements, parse_descriptor
from tests.save_fixtures import write_descriptor, write_jar, write_mod_class_jar, write_mod_data, write_mod_info, write_text
from tests.support import javac_path, resolved_temp_dir

CLASS = b"\xca\xfe\xba\xbe"  # only the names of a jar's entries are read


def _save(root: Path, body: str, mods: tuple[tuple[str, str], ...] = (), name: str = "save_Test_1") -> Path:
    save = root / name
    write_text(save / "campaign.xml", f'<?xml version="1.0" ?>\n<CampaignEngine z="1">\n{body}\n</CampaignEngine>\n')
    if mods:
        write_descriptor(save, [{"id": mod_id, "name": mod_id, "version": version} for mod_id, version in mods])
    return save


def _mod(root: Path, mod_id: str, classes: tuple[str, ...] = (), version: str = "1.0") -> Path:
    folder = root / "mods" / mod_id
    write_mod_info(folder, mod_id=mod_id, version=version)
    if classes:
        write_mod_class_jar(folder, list(classes))
    return folder


def _core(root: Path) -> Path:
    core = root / "core"
    write_mod_class_jar(core, ["com.fs.starfarer.api.Script"], jar_name="starfarer.api.jar")
    write_mod_data(core, hulls=("wolf",), industries=("mining",), factions=("pirates",))
    return core


def _run(*argv: str) -> tuple[int, str]:
    import argparse

    parser = argparse.ArgumentParser()
    cmd_save.add_parser(parser.add_subparsers(dest="command"))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cmd_save.run_cli(parser.parse_args(argv))
    return code, out.getvalue()


def _kinds(result: dict) -> list[str]:
    return [problem["class"] for problem in result["problems"]]


class ContentPlacesTests(unittest.TestCase):
    """S1: `SAFE_TO_REMOVE` for a save full of the mod's content; only `<st>` and `FMmbr sid=` were read."""

    PLACES = {
        "industry": '<industries z="2"><MyYard z="3" id="mm_yard"></MyYard></industries>',
        "market_condition": '<conditions z="2"><MCon z="3" i="mm_cond"></MCon></conditions>',
        "weapon": '<s z="2"><CIStack z="3"><d cl="st">mm_gun</d></CIStack></s>',
        "commodity": '<COMkt z="2" c="mm_goods"></COMkt>',
        "special_item": '<CIStack z="2"><d cl="SpID" z="3" i="mm_item"></d></CIStack>',
        "faction": '<Market z="2"><factionId>mm_faction</factionId></Market>',
        "hullmod": '<hM z="2"><st>mm_mod</st></hM>',
        "hull": '<savedVariant z="2" hId="mm_ship"></savedVariant>',
        "variant": '<PerShipData z="2" vId="mm_ship_Std"></PerShipData>',
    }

    def _full_mod(self, root: Path) -> Path:
        mod = _mod(root, "mm")
        write_mod_data(mod, hulls=("mm_ship",), variants=("mm_ship_Std",), weapons=("mm_gun",), hullmods=("mm_mod",), factions=("mm_faction",),
                       commodities=("mm_goods",), industries=("mm_yard",), market_conditions=("mm_cond",), special_items=("mm_item",))
        return mod

    def test_an_id_in_any_of_the_games_own_places_keeps_the_mod_in_the_save(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._full_mod(root), _core(root)
            for number, (category, body) in enumerate(self.PLACES.items()):
                with self.subTest(category):
                    save = _save(root, body, name=f"save_{number}")
                    self.assertEqual([row["category"] for row in check_save_content(save, mod, vanilla_core=core)["present"]["ids"]], [category])
                    self.assertEqual(removal_safety(save, mod, vanilla_core=core)["status"], "UNSAFE")

    def test_an_id_the_mod_dropped_is_missing_under_the_games_short_names(self) -> None:
        places = ('<hM z="2"><st>mm_gone</st></hM>', '<pM z="2"><st>mm_gone</st></pM>', '<wng z="2"><st>mm_gone</st></wng>',
                  '<conditions z="2"><MCon z="3" i="mm_gone"></MCon></conditions>', '<savedVariant z="2" hId="mm_gone"></savedVariant>',
                  '<industries z="2"><X z="3" id="mm_gone"></X></industries>', '<CIStack z="2"><d cl="st">mm_gone</d></CIStack>')
        with resolved_temp_dir() as root:
            mod, core = self._full_mod(root), _core(root)
            for number, body in enumerate(places):
                with self.subTest(body):
                    save = _save(root, body, (("mm", "1.0"),), name=f"save_{number}")
                    result = check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")
                    self.assertEqual((result["status"], [row["id"] for row in result["missing"]]), ("WILL_FAIL", ["mm_gone"]))

    def test_an_id_the_game_has_too_is_no_trace_of_the_mod(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, "mm"), _core(root)
            write_mod_data(mod, hulls=("wolf", "mm_ship"), industries=("mining",))
            save = _save(root, '<industries z="2"><Mining z="3" id="mining"></Mining></industries>\n<savedVariant z="4" hId="wolf"></savedVariant>', (("mm", "1.0"),))
            self.assertEqual(removal_safety(save, mod, vanilla_core=core)["status"], "SAFE_TO_REMOVE")

    def test_generated_hulls_and_display_names_are_no_missing_ids(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._full_mod(root), _core(root)
            body = ('<savedVariant z="2" hId="mm_ship_default_D"></savedVariant>\n<CCEnt z="3" n="mm_ship"></CCEnt>\n'
                    '<savedVariant z="4" hVId="mm_ship_Hull"></savedVariant>\n<CCEnt z="5" id="mm_made_at_runtime"></CCEnt>')
            result = check_save_content(_save(root, body), mod, vanilla_core=core)
        self.assertEqual((result["status"], result["missing"]), ("LOADS", []))
        self.assertEqual([row["category"] for row in result["present"]["ids"]], ["generated_variant", "generated_hull"])

    def test_the_other_things_a_save_can_hold_of_a_mod(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, "mm"), _core(root)
            write_text(mod / "data" / "config" / "custom_entities.json", '{"mm_gate": {}}')
            write_text(mod / "graphics" / "mm" / "face.png", "x")
            for number, (body, wanted) in enumerate((('<CCEnt z="2" type="mm_gate"></CCEnt>', "other data id"), ('<P z="2" spr="graphics/mm/face.png"></P>', "graphics file"),
                                                     ('<e z="2" k="$mm_seen"></e>', "persistent data key"))):
                with self.subTest(body):
                    result = removal_safety(_save(root, body, name=f"save_{number}"), mod, vanilla_core=core)
                    self.assertEqual(result["status"], "UNSAFE")
                    self.assertIn(wanted, result["reasons"][0])

    def test_a_folder_with_nothing_in_it_is_unknown_and_the_command_says_why(self) -> None:
        with resolved_temp_dir() as root:
            (root / "mods" / "empty").mkdir(parents=True)
            code, text = _run("save-removal", str(_save(root, "<x>1</x>")), str(root / "mods" / "empty"))
        self.assertEqual(code, 1)
        self.assertIn("UNKNOWN", text)
        self.assertIn("no class, no data id, no mod id", text)

    def test_a_sound_mod_that_left_nothing_is_safe(self) -> None:
        with resolved_temp_dir() as root:
            mod = self._full_mod(root)
            write_mod_class_jar(mod, ["mm.Plugin"])
            code, text = _run("save-removal", str(_save(root, '<Market z="2"><factionId>pirates</factionId></Market>', (("mm", "1.0"),))), str(mod), "--vanilla-core", str(_core(root)))
        self.assertEqual((code, text.splitlines()[0]), (0, "Status: SAFE_TO_REMOVE"))
        self.assertIn("not looked at: fields of the mod's classes", text)


class SwitchedOffRowTests(unittest.TestCase):
    """S17: the game drops a CSV line that starts with `#` (RC8-47), whichever column holds the id."""

    def test_a_row_switched_off_in_another_column_defines_nothing(self) -> None:
        from bridgeforge.substitutes import data_ids

        with resolved_temp_dir() as root:
            mod = _mod(root, "m8")
            write_text(mod / "data" / "hullmods" / "hull_mods.csv", "name,id\n#Old,m8_off\nNew,m8_on\n")
            self.assertEqual(data_ids(mod / "data")["hullmod"], {"m8_on"})
            result = check_save_content(_save(root, '<knownHullMods z="2"><st>m8_off</st><st>m8_on</st></knownHullMods>'), mod)
        self.assertEqual(result["open_ids"], ["m8_off"])
        self.assertEqual([row["id"] for row in result["present"]["ids"]], ["m8_on"])

    def test_a_faction_file_one_folder_down_is_seen(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "ru")
            write_text(mod / "data" / "world" / "factions" / "sub" / "dust.faction", '{"id": "ru_dust"}')
            result = check_save_content(_save(root, '<Market z="2"><factionId>ru_dust</factionId></Market>'), mod)
        self.assertEqual(result["status"], "LOADS")


class DoctorClassTests(unittest.TestCase):
    """S2 and the small ones: classes nobody has."""

    def test_a_class_an_update_dropped_from_a_shared_package_blocks(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("data.scripts.Plugin",), "2.0")
            _mod(root, "b", ("data.scripts.Other",))
            body = '<x cl="data.scripts.OldIntel" z="2"></x>\n<x cl="data.scripts.Plugin" z="3"></x>\n<x cl="data.scripts.Other" z="4"></x>'
            save = _save(root, body, (("a", "1.0"), ("b", "1.0")))
            result = diagnose(save, root / "mods", _core(root))
            code, text = _run("save-doctor", str(save), "--mods", str(root / "mods"))
        self.assertEqual((result["verdict"], _kinds(result)), ("WILL_LIKELY_FAIL", ["VERSION_CHANGED", "CLASS_MISSING"]))
        self.assertEqual((result["problems"][1]["classes"], result["problems"][1]["owners"]), (["data.scripts.OldIntel"], ["a", "b"]))
        self.assertEqual(code, 1)
        self.assertIn("its package belongs to a, b", text)
        self.assertIn("not checked: no vanilla core given", text)

    def test_a_sound_save_with_sound_mods_has_no_problem(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("data.scripts.Plugin", "data.scripts.Plugin$Part"))
            body = ('<x cl="data.scripts.Plugin" z="2"></x>\n<data.scripts.Plugin_-Part z="3"></data.scripts.Plugin_-Part>\n<WSR.V z="4"></WSR.V>\n'
                    '<Fader.State z="5"></Fader.State>\n<x cl="com.fs.starfarer.api.Script" z="6"></x>\n<x cl="if.new" z="7"></x>\n<val_-current z="8"></val_-current>')
            result = diagnose(_save(root, body, (("a", "1.0"),)), root / "mods", _core(root))
        self.assertEqual((result["verdict"], result["problems"], result["skipped"]), ("NO_KNOWN_PROBLEM", [], []))

    def test_a_package_in_capitals_is_a_package(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a")
            result = diagnose(_save(root, '<x cl="ORK.scripts.Foo" z="2"></x>', (("a", "1.0"),)), root / "mods")
        self.assertEqual(_kinds(result), ["CLASS_UNRESOLVED"])

    def test_the_classes_of_a_mod_that_cannot_be_read_are_not_offered_for_removal(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a")
            write_text(mod / "mod_info.json", json.dumps({"id": "a", "version": "1.0", "jars": ["jars/a.jar"]}))
            write_text(mod / "jars" / "a.jar", "damaged")
            result = diagnose(_save(root, '<x cl="a.Foo" z="2"></x>', (("a", "1.0"),)), root / "mods")
        self.assertEqual(_kinds(result), ["CLASS_MISSING"])
        self.assertTrue(any(text.startswith("a: its classes could not be read") for text in result["skipped"]), result["skipped"])

    def test_defined_in_and_enum_type_name_classes(self) -> None:
        """S4: XStream resolves both; a class missing there was never seen."""
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.b.Kept",))
            for number, attribute in enumerate(("defined-in", "enum-type", "resolves-to", "class")):
                with self.subTest(attribute):
                    save = _save(root, f'<x {attribute}="a.b.Gone" z="2"></x>\n<x cl="a.b.Kept" z="3"></x>', (("a", "1.0"),), name=f"save_{number}")
                    self.assertEqual(_kinds(diagnose(save, root / "mods")), ["CLASS_MISSING"])
                    self.assertEqual(check_save_compat(save, mod, mods_dir=root / "mods")["status"], "WILL_FAIL")

    def test_without_a_descriptor_every_installed_mod_counts(self) -> None:
        """S12: every installed mod's class was CLASS_UNRESOLVED."""
        with resolved_temp_dir() as root:
            _mod(root, "a", ("a.b.Kept",))
            result = diagnose(_save(root, '<x cl="a.b.Kept" z="2"></x>'), root / "mods")
            self.assertEqual(result["verdict"], "NO_KNOWN_PROBLEM")
            self.assertIn("descriptor.xml is missing", result["skipped"][0])

    def test_the_campaign_file_itself_finds_the_descriptor_beside_it(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("a.b.Kept",))
            save = _save(root, '<x cl="a.b.Kept" z="2"></x>', (("a", "1.0"), ("gone", "1.0")))
            result = diagnose(save / "campaign.xml", root / "mods")
        self.assertEqual((_kinds(result), result["enabled_mods"]), (["MOD_MISSING"], 2))
        self.assertFalse([text for text in result["skipped"] if "descriptor" in text])


class NonFiniteFieldTests(unittest.TestCase):
    """S11: most numbers are attributes, and vectors `x|y`."""

    def test_each_place_is_reported_for_review_and_does_not_block(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a")
            body = '<MStat z="2" b="NaN"></MStat>\n<orbit z="3" ca="-Infinity"></orbit>\n<loc>NaN|4.0</loc>\n<FMmbr z="4" sN="NaN"></FMmbr>'
            save = _save(root, body, (("a", "1.0"),))
            result = diagnose(save, root / "mods")
            _code, text = _run("save-doctor", str(save), "--mods", str(root / "mods"))
        self.assertEqual((result["verdict"], _kinds(result)), ("NO_KNOWN_PROBLEM", ["NON_FINITE_FIELD"]))
        problem = result["problems"][0]
        self.assertEqual((problem["severity"], problem["count"]), ("REVIEW", 3))
        self.assertEqual([(p["line"], p["element"], p["attribute"], p["value"]) for p in problem["places"]],
                         [(3, "MStat", "b", "NaN"), (4, "orbit", "ca", "-Infinity"), (5, "loc", None, "NaN|4.0")])
        self.assertIn("line 3 <MStat> b=NaN", text)

    def test_a_whole_leaf_still_blocks_and_counts_lines(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a")
            result = diagnose(_save(root, "<angle>NaN</angle>\n<angle>-Infinity</angle>\n<name>NaNcy</name>", (("a", "1.0"),)), root / "mods")
        self.assertEqual((result["verdict"], _kinds(result), result["problems"][0]["lines"]), ("WILL_LIKELY_FAIL", ["NON_FINITE"], 2))


class CompatStatusTests(unittest.TestCase):
    """S3 and the small ones: LOADS while the save names classes nobody has."""

    BODY = '<x cl="data.scripts.Plugin" z="2"></x>\n<x cl="data.scripts.intel.OldIntel" z="3"></x>'

    def test_a_dropped_package_is_named_and_is_not_plain_loads(self) -> None:
        with resolved_temp_dir() as root:
            mod, save = _mod(root, "a", ("data.scripts.Plugin",)), _save(root, self.BODY, (("a", "1.0"),))
            code, text = _run("save-compat", str(save), str(mod))
        self.assertEqual(code, 0)
        self.assertIn("Status: LOADS_WITH_LIMITATIONS", text)
        self.assertIn("data.scripts.intel.OldIntel", text)
        self.assertIn("RC8-32", text)

    def test_the_class_of_another_enabled_mod_is_no_limitation(self) -> None:
        with resolved_temp_dir() as root:
            mod, save = _mod(root, "a", ("data.scripts.Plugin",)), _save(root, self.BODY, (("a", "1.0"), ("b", "1.0")))
            _mod(root, "b", ("data.scripts.intel.OldIntel",))
            self.assertEqual(check_save_compat(save, mod, mods_dir=root / "mods", vanilla_core=_core(root))["status"], "LOADS")

    def test_another_mods_class_in_a_package_both_have_is_not_missing(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("data.scripts.Plugin",))
            _mod(root, "b", ("data.scripts.Theirs",))
            save = _save(root, '<x cl="data.scripts.Plugin" z="2"></x>\n<x cl="data.scripts.Theirs" z="3"></x>', (("a", "1.0"), ("b", "1.0")))
            self.assertEqual(check_save_compat(save, mod)["status"], "LOADS_WITH_LIMITATIONS")
            self.assertEqual(check_save_compat(save, mod, mods_dir=root / "mods")["status"], "LOADS")

    def test_a_class_named_like_the_games_alias_does_not_own_the_games_objects(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("data.scripts.Market",))
            save = _save(root, '<Market z="2"></Market>', (("a", "1.0"),))
            self.assertEqual(check_save_compat(save, mod)["status"], "UNKNOWN")
            self.assertEqual(removal_safety(save, mod)["status"], "SAFE_TO_REMOVE")

    def test_a_removed_class_under_its_short_name_is_a_limitation(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.Plugin",))
            result = check_save_compat(_save(root, '<x cl="a.Plugin" z="2"></x>\n<OldIntel z="3"></OldIntel>'), mod, vanilla_core=_core(root))
        self.assertEqual((result["status"], [row["reference"] for row in result["limitations"]]), ("LOADS_WITH_LIMITATIONS", ["OldIntel"]))


class UnreadableModTests(unittest.TestCase):
    """S9: a mod that could not be read counted as one the save does not need."""

    def test_a_damaged_listed_jar_raises(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a")
            write_text(mod / "mod_info.json", json.dumps({"id": "a", "jars": ["jars/a.jar"]}))
            write_text(mod / "jars" / "a.jar", "damaged")
            save = _save(root, '<x cl="a.Foo" z="2"></x>')
            for check in (removal_safety, check_save_compat):
                with self.assertRaises(SaveCompatError):
                    check(save, mod)
            with self.assertRaises(SaveCompatError):
                compare_builds(save, mod, mod)

    def test_a_listed_jar_that_is_not_there_makes_removal_unknown(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a")
            write_text(mod / "mod_info.json", json.dumps({"id": "a", "jars": ["jars/a.jar"]}))
            result = removal_safety(_save(root, "<x>1</x>", (("a", "1.0"),)), mod)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIn("jars/a.jar", result["unchecked"][0])

    def test_the_mod_one_folder_down_is_read(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.Foo",))
            write_mod_data(mod, hulls=("a_ship",))
            save = _save(root, '<x cl="a.Foo" z="2"></x>\n<knownShips z="3"><st>a_ship</st></knownShips>')
            result = removal_safety(save, root / "mods")
        self.assertEqual((result["status"], result["class_compat"]["status"], result["content_compat"]["status"]), ("UNSAFE", "LOADS", "LOADS"))

    def test_comparing_a_save_that_names_nothing_of_the_old_build_is_unknown(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.Foo",))
            self.assertEqual(compare_builds(_save(root, "<x>1</x>"), mod, mod)["status"], "UNKNOWN")


XSTREAM = """package com.thoughtworks.xstream;
public class XStream { public void alias(String n, Class c) {} public void aliasAttribute(Class c, String f, String n) {} }"""
PLUGIN = """package m;
import com.thoughtworks.xstream.XStream;
public class Plugin {
  public void configureXStream(XStream x) {
    x.alias("MyIntel", OldIntel.class); x.aliasAttribute(OldIntel.class, "field", "Fld");
    Class c = Kept.class; x.alias("faction.Law", c);
    Helper.more(x);
  }
}"""
HELPER = """package m;
public class Helper { static void more(com.thoughtworks.xstream.XStream x) { x.alias("Hlp", Third.class); } }"""


class PluginAliasTests(unittest.TestCase):
    """S10: the names a plugin registers, with the class each stands for."""

    def _built(self, root: Path, kept: tuple[str, ...]) -> Path:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        sources = {"com/thoughtworks/xstream/XStream": XSTREAM, "m/Plugin": PLUGIN, "m/Helper": HELPER,
                   **{f"m/{name}": f"package m; public class {name} {{}}" for name in ("OldIntel", "Kept", "Third")}}
        for name, text in sources.items():
            write_text(root / "src" / f"{name}.java", text)
        out = root / "classes"
        if not out.is_dir():
            subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-d", str(out), *(str(root / "src" / f"{name}.java") for name in sources)],
                           check=True, capture_output=True)
        mod = root / "mods" / ("build_" + "_".join(kept))
        write_text(mod / "mod_info.json", json.dumps({"id": "m", "version": "1.0", "jars": ["m.jar"], "modPlugin": "m.Plugin"}))
        write_jar(mod / "m.jar", {f"m/{name}.class": (out / "m" / f"{name}.class").read_bytes() for name in ("Plugin", "Helper", *kept)})
        return mod

    BODY = '<x cl="MyIntel" z="2"></x>\n<faction.Law z="3"></faction.Law>\n<Hlp z="4"></Hlp>'

    def test_names_resolve_to_their_own_class(self) -> None:
        with resolved_temp_dir() as root:
            mod, save = self._built(root, ("OldIntel", "Kept", "Third")), _save(root, self.BODY)
            result = check_save_compat(save, mod)
            self.assertEqual((result["status"], [row["class"] for row in result["referenced"]["classes"]]), ("LOADS", ["m.Kept", "m.OldIntel", "m.Third"]))
            self.assertEqual(removal_safety(save, mod)["status"], "UNSAFE")

    def test_a_name_whose_class_is_gone_is_missing(self) -> None:
        with resolved_temp_dir() as root:
            old, new, save = self._built(root, ("OldIntel", "Kept", "Third")), self._built(root, ("Third",)), _save(root, self.BODY)
            result = check_save_compat(save, new)
            self.assertEqual((result["status"], [row["reference"] for row in result["missing"]]), ("WILL_FAIL", ["MyIntel", "faction.Law"]))
            self.assertIn("m.OldIntel", result["missing"][0]["reason"])
            self.assertEqual(compare_builds(save, old, new)["dropped_in_new"], ["m.Kept", "m.OldIntel"])


class ScriptAuditTests(unittest.TestCase):
    """S6: scripts in the lists the game shortens, names with an underscore, and two holders with one path."""

    def test_two_copies_on_one_entity_or_location_are_found(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("my_mod.Tick",))
            for number, tag in enumerate(("scr", "sc", "scripts", "listeners")):
                with self.subTest(tag):
                    body = f'<ent z="2"><{tag} z="3">\n<my__mod.Tick z="4"></my__mod.Tick>\n<my__mod.Tick z="5"></my__mod.Tick>\n</{tag}></ent>'
                    result = audit_scripts(_save(root, body, name=f"save_{number}"), mod)
                    self.assertEqual((result["status"], result["duplicates"][0]["count"], result["duplicates"][0]["holder_z"]), ("DUPLICATES_FOUND", 2, "2"))

    def test_one_copy_on_each_of_two_entities_is_clean(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("m.Tick",))
            body = "".join(f'<ent z="{n}"><scr z="{n + 1}"><m.Tick z="{n + 2}"></m.Tick></scr></ent>\n' for n in (2, 5))
            result = audit_scripts(_save(root, body), mod)
        self.assertEqual((result["status"], result["total_instances"]), ("CLEAN", 2))

    def test_a_folder_without_a_mod_is_unknown(self) -> None:
        with resolved_temp_dir() as root:
            (root / "none").mkdir()
            self.assertEqual(audit_scripts(_save(root, "<x>1</x>"), root / "none")["status"], "UNKNOWN")
            self.assertEqual(audit_scripts(_save(root, "<x>1</x>", name="save_2"), _mod(root, "data_only"))["status"], "CLEAN")

    def test_objects_with_an_underscore_in_their_name_are_counted(self) -> None:
        with resolved_temp_dir() as root:
            save = _save(root, '<my__mod.Tick z="4"></my__mod.Tick>\n<x cl="my_mod.Tick" z="5"></x>')
            self.assertEqual(inspect_save(save, mod_dir=_mod(root, "a", ("my_mod.Tick",)))["mod_object_counts"]["total"], 2)


class InspectAndDiffTests(unittest.TestCase):
    def test_a_changed_second_object_and_an_added_third_are_reported(self) -> None:
        """S13: only the first object of a class and path was compared; the rest vanished."""
        def body(*values: int) -> str:
            return "".join(f'<T z="{n}">\n<v>{value}</v>\n</T>\n' for n, value in enumerate(values, 2))

        with resolved_temp_dir() as root:
            result = diff_saves(_save(root, body(1, 2), name="a"), _save(root, body(1, 9, 3), name="b"), track_classes=["T"])
        self.assertEqual([(row["index"], row["fields"]) for row in result["changed_objects"]], [(1, {"v": {"a": 2, "b": 9}})])
        self.assertEqual(([row["fields"] for row in result["added_objects"]], result["removed_objects"]), ([{"v": 3}], []))

    def test_known_list_sizes_are_compared_and_empty_ones_shown(self) -> None:
        with resolved_temp_dir() as root:
            a = _save(root, '<knownShips z="2"></knownShips>', name="a")
            b = _save(root, '<knownShips z="2">\n<st>wolf</st>\n</knownShips>', name="b")
            self.assertEqual([row["size"] for row in inspect_save(a)["known_lists"]], [0])
            changes = diff_saves(a, b)["known_list_changes"]
        self.assertEqual([(row["a"], row["b"]) for row in changes], [(0, 1)])

    def test_tracked_objects_named_by_cl_or_without_fields(self) -> None:
        with resolved_temp_dir() as root:
            save = _save(root, '<T z="2"></T>\n<x cl="T" z="3">\n<v>1</v>\n</x>\n<x cl="T" ref="2"></x>')
            self.assertEqual([(row["z"], row["fields"]) for row in inspect_save(save, track_classes=["T"])["tracked_objects"]], [("2", {}), ("3", {"v": 1})])

    def test_provenance_compares_a_version_in_parts(self) -> None:
        """S14: {"major": ...} read as no version, and no version as CURRENT."""
        with resolved_temp_dir() as root:
            save = _save(root, "", (("a", "1.0.0"),))
            mod = root / "mods" / "a"
            for version, status in (({"major": 2, "minor": 0, "patch": 0}, "STALE_BUILD"), ({"major": 1, "minor": 0, "patch": 0}, "CURRENT"), (None, "UNKNOWN")):
                with self.subTest(status):
                    write_text(mod / "mod_info.json", json.dumps({"id": "a", "version": version}))
                    self.assertEqual(save_provenance(save, mod_dirs=[mod])["status"], status)


class ReaderTests(unittest.TestCase):
    def test_names_attributes_and_text_are_decoded_once(self) -> None:
        with resolved_temp_dir() as root:
            save = _save(root, '<a__b_-C k="x &amp; y">\n<t>1 &lt; 2</t>\n</a__b_-C>\n<after>1</after>')
            found = [(e.path[1:], e.attrs, e.text) for e in iter_elements(save / "campaign.xml")][1:]
        self.assertEqual(found, [(("a_b$C",), {"k": "x & y"}, None), (("a_b$C", "t"), {}, "1 < 2"), (("after",), {}, "1")])

    def test_an_enabled_mod_written_in_place_is_kept(self) -> None:
        with resolved_temp_dir() as root:
            write_text(root / "descriptor.xml", '<SaveGameData><enabledMods><EnabledModData><spec z="5"><id>a</id><versionInfo><string>1.0</string>'
                                                "</versionInfo></spec></EnabledModData></enabledMods></SaveGameData>")
            self.assertEqual([(mod["id"], mod["version"]) for mod in parse_descriptor(root)["enabled_mods"]], [("a", "1.0")])


if __name__ == "__main__":
    unittest.main()

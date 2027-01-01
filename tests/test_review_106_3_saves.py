"""The save checks reviewed on 2026-12-31 (ROADMAP-3 106.3): one test for each fault repaired."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import cli
from bridgeforge.save import save_removal_plan
from bridgeforge.save.save_class_index import ModClassIndex
from bridgeforge.save.save_compat import check_save_compat, compare_builds
from bridgeforge.save.save_content_compat import check_save_content, removal_safety
from bridgeforge.save.save_doctor import diagnose
from bridgeforge.save.save_ids import LoadedContent
from bridgeforge.save.save_inspect import audit_scripts, growth_trend, inspect_save, save_provenance
from bridgeforge.save.save_reader import SaveTruncatedError, parse_descriptor, root_is_closed
from bridgeforge.save.save_snapshot import SaveSnapshotError, snapshot_restore, snapshot_tag
from bridgeforge.save.save_summary import redacted_summary
from tests.save_fixtures import write_jar, write_mod_class_jar, write_mod_data
from tests.support import javac_path, link_dir, resolved_temp_dir, write_text as _write
from tests.test_save_review import _core, _kinds, _mod, _run, _save as _campaign

DESCRIPTOR = "<SaveGameData><characterName>A</characterName><gameVersion>0.98.5a-RC10</gameVersion></SaveGameData>"
WHOLE = '<CampaignEngine z="0">\n<list>\n<mm.P z="1"></mm.P>\n<st>mm_ship</st>\n</list>\n</CampaignEngine>\n'


def _save(folder: Path, campaign: str) -> Path:
    _write(folder / "descriptor.xml", DESCRIPTOR)
    _write(folder / "campaign.xml", campaign)
    return folder


class CutOffTests(unittest.TestCase):
    def test_no_check_judges_a_plain_save_that_was_cut_off(self) -> None:
        with resolved_temp_dir() as root:
            mod = root / "mod"
            _write(mod / "mod_info.json", '{"id":"mm","name":"M","version":"1","gameVersion":"0.98.5a-RC10"}')
            whole, cut = _save(root / "whole", WHOLE), _save(root / "cut", WHOLE[:WHOLE.index("<mm.P")])
            for check in (check_save_compat, check_save_content, removal_safety, audit_scripts, lambda save, mod: inspect_save(save, mod_dir=mod)):
                with self.subTest(getattr(check, "__name__", "")):
                    check(whole, mod)
                    with self.assertRaises(SaveTruncatedError):
                        check(cut, mod)
            (root / "mods").mkdir()
            with self.assertRaises(SaveTruncatedError):
                save_removal_plan.plan_removal(cut, root / "mods")

    def test_where_a_campaign_ends(self) -> None:
        for text, closed in (("<A></A>\n", True), ("<A/>", True), ('<?xml version="1.0"?>\n<A z="1">x</A>', True), ("<A z='1'/>", True),
                             ("<A><B/>", False), ("<A><B></B>", False), ("<A", False), ("", False)):
            with self.subTest(text):
                self.assertEqual(root_is_closed(text.encode(), text.encode()), closed)

    def test_the_doctors_exit_code_is_the_same_with_json(self) -> None:
        with resolved_temp_dir() as root:
            (root / "mods").mkdir()
            for name, text, code in (("whole", WHOLE.replace("mm.P", "A"), 0), ("cut", "<CampaignEngine>\n<list>\n", 1)):
                save = _save(root / name, text)
                for more in ([], ["--json"]):
                    with self.subTest(name, more=more), contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(["save-doctor", str(save), "--mods", str(root / "mods"), *more]), code)


class NameTests(unittest.TestCase):
    """Which names of a save the installed classes answer for."""

    def _built(self, root: Path, folder: str, register: str) -> Path:
        """Mod `m`: `Plug extends Base`, and Base runs `register` on the XStream it is given."""
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        sources = {"com/thoughtworks/xstream/XStream": "package com.thoughtworks.xstream; public class XStream { public void alias(String n, Class c) {} }",
                   "m/Yard": "package m; public class Yard {}", "m/Plug": "package m; public class Plug extends Base {}",
                   "m/Base": "package m; public class Base { public void configureXStream(com.thoughtworks.xstream.XStream x) { %s } }" % register}
        for name, text in sources.items():
            _write(root / folder / f"{name}.java", text)
        out = root / folder / "classes"
        subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-d", str(out), *(str(root / folder / f"{name}.java") for name in sources)], check=True, capture_output=True)
        mod = root / folder / "mods" / "m"
        _write(mod / "mod_info.json", json.dumps({"id": "m", "version": "1.0", "jars": ["m.jar"], "modPlugin": "m.Plug"}))
        write_jar(mod / "m.jar", {f"m/{name}.class": (out / "m" / f"{name}.class").read_bytes() for name in ("Yard", "Plug", "Base")})
        return mod

    def test_a_name_registered_in_the_plugins_superclass_counts_until_it_is_dropped(self) -> None:
        with resolved_temp_dir() as root:
            old, new = self._built(root, "old", 'x.alias("Yard", Yard.class);'), self._built(root, "new", "")
            save = _campaign(root, '<x cl="Yard" z="2"></x>', (("m", "1.0"),))
            self.assertEqual(check_save_compat(save, old, mods_dir=old.parent)["status"], "LOADS")
            kept = check_save_compat(save, new, mods_dir=new.parent)  # the class is still there; only alias() is gone
            self.assertEqual((kept["status"], [row["reference"] for row in kept["missing"]]), ("WILL_FAIL", ["Yard"]))
            self.assertEqual(compare_builds(save, old, new)["dropped_in_new"], ["m.Yard"])
            self.assertEqual((_kinds(diagnose(save, old.parent)), _kinds(diagnose(save, new.parent))), ([], ["CLASS_MISSING"]))

    def test_a_class_attribute_nobody_provides_is_a_problem_and_xstreams_own_names_are_none(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            _mod(root, "a", ("a.P",))
            for name, kinds in (("nexData", ["CLASS_UNRESOLVED"]), ("OldIntel", ["CLASS_UNRESOLVED"]), ("linked-hash-map", []), ("a.P", []), ("st", [])):
                with self.subTest(name):
                    save = _campaign(root, f'<x cl="{name}" z="2"></x>', (("a", "1.0"),))
                    self.assertEqual(_kinds(diagnose(save, root / "mods", core)), kinds)

    def test_an_inner_class_of_a_script_must_be_in_its_text(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a")
            _write(mod / "data/scripts/Foo.java", "package data.scripts;\npublic class Foo {\n  // class Gone {}\n  static class Kept {}\n}\n")
            index = ModClassIndex(mod)
            there = {name: index.provides(f"data.scripts.Foo{name}") for name in ("", "$Kept", "$Gone", "$1")}
        self.assertEqual(there, {"": True, "$Kept": True, "$Gone": False, "$1": True})

    def test_without_a_core_a_class_of_the_games_packages_is_not_settled(self) -> None:
        package = "com.fs.starfarer.api.impl.campaign."
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", (package + "Mine",))
            save = _campaign(root, f'<x cl="{package}Mine" z="2"></x>\n<x cl="{package}Dropped" z="3"></x>', (("a", "1.0"),))
            blind, told = check_save_compat(save, mod, mods_dir=root / "mods"), check_save_compat(save, mod, mods_dir=root / "mods", vanilla_core=_core(root))
            doctor = diagnose(save, root / "mods")
        self.assertEqual((blind["status"], [row["reference"] for row in blind["limitations"]]), ("LOADS_WITH_LIMITATIONS", [package + "Dropped"]))
        self.assertIn("no core was given", blind["limitations"][0]["reason"])
        self.assertEqual((told["status"], [row["reference"] for row in told["missing"]]), ("WILL_FAIL", [package + "Dropped"]))
        self.assertTrue(any(package + "Dropped" in note for note in doctor["skipped"]))

    def test_a_class_written_as_text_is_looked_up(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            _mod(root, "a", ("a.P",))
            for body, kinds in (("<java-class>gone.Handler</java-class>", ["CLASS_UNRESOLVED"]), ("<java-class>[La.Gone;</java-class>", ["CLASS_MISSING"]),
                                ('<k cl="java-class">gone.Handler</k>', ["CLASS_UNRESOLVED"]), ("<java-class>a.P</java-class><java-class>[I</java-class>", [])):
                with self.subTest(body):
                    self.assertEqual(_kinds(diagnose(_campaign(root, body, (("a", "1.0"),)), root / "mods", core)), kinds)

    def test_a_backslash_in_an_entrys_name_is_no_folder(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.P", "a.Gone"))
            jar = mod / "jars" / "mod.jar"
            jar.write_bytes(jar.read_bytes().replace(b"a/Gone.class", b"a\\Gone.class"))
            self.assertEqual(ModClassIndex(mod).canonical, {"a.P"})


class ContentTests(unittest.TestCase):
    """Which ids the game has after loading."""

    FACTION = ('<Faction z="2">\n<id>pirates</id>\n<knownShips z="3">\n<st>mm_ship</st>\n</knownShips>\n'
               '<secondaryColorSegmentsOverride>0</secondaryColorSegmentsOverride>\n</Faction>')

    def _tables(self, root: Path) -> tuple[Path, Path]:
        core, mod = _core(root), _mod(root, "mm")
        write_mod_data(mod, hulls=("mm_ship",), weapons=("mm_gun",), factions=("mmf",))
        _write(core / "data/world/factions/factions.csv", "faction\ndata/world/factions/pirates.faction\n")
        _write(mod / "data/world/factions/factions.csv", "faction\ndata/world/factions/mmf.faction\n")
        _write(core / "data/hulls/ship_data.csv", "name,id\nWolf,wolf\n")
        _write(mod / "data/hulls/ship_data.csv", "name,id\nShip,mm_ship\nNo file,mm_rowonly\n")
        _write(mod / "data/weapons/weapon_data.csv", "name,id\nGun,mm_gun\n")
        return core, mod

    def test_a_file_without_its_row_and_a_row_without_its_file_define_nothing(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = self._tables(root)
            content = LoadedContent([core, mod])
            self.assertEqual((content.ids()["hull"], content.ids()["weapon"], set(content.factions())), ({"wolf", "mm_ship"}, {"mm_gun"}, {"pirates", "mmf"}))
            save = _campaign(root, self.FACTION, (("mm", "1.0"),))
            self.assertEqual(_kinds(diagnose(save, root / "mods", core)), [])
            for name, text in (("hulls/ship_data", "name,id\n#Ship,mm_ship\n"), ("weapons/weapon_data", "name,id\n#Gun,mm_gun\n"),
                               ("world/factions/factions", "faction\n#data/world/factions/mmf.faction\n")):
                _write(mod / "data" / f"{name}.csv", text)
            off = LoadedContent([core, mod])
            self.assertEqual((off.ids()["hull"], off.ids()["weapon"], set(off.factions())), ({"wolf"}, set(), {"pirates"}))
            self.assertEqual(_kinds(diagnose(save, root / "mods", core)), ["FACTION_LIST_UNDEFINED"])

    def test_an_id_the_factions_own_file_names_is_for_review_and_a_lost_one_blocks(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = self._tables(root)
            save = _campaign(root, self.FACTION.replace("<st>mm_ship</st>", "<st>mm_ship_default_D</st>\n<st>mm_never</st>\n<st>%s</st>"), (("mm", "1.0"),))
            whole = (save / "campaign.xml").read_text(encoding="utf-8")
            _write(mod / "data/world/factions/pirates.faction", '{"knownShips":{"hulls":["mm_never"],"tags":["x"]},"priorityShips":["mm_gone"]}')
            for other, verdict, rows in (("wolf", "NO_KNOWN_PROBLEM", [(["mm_never"], "REVIEW")]), ("mm_gone", "WILL_LIKELY_FAIL", [(["mm_gone"], None), (["mm_never"], "REVIEW")])):
                with self.subTest(other):
                    _write(save / "campaign.xml", whole % other)
                    result = diagnose(save, root / "mods", core)
                    self.assertEqual((result["verdict"], [(row["ids"], row.get("severity")) for row in result["problems"]]), (verdict, rows))

    def test_a_hull_is_known_by_the_id_in_its_file_not_by_the_files_name(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = self._tables(root)
            _write(mod / "data/hulls/mm_ship.ship", '{"hullId":"mm_other"}')
            self.assertEqual(LoadedContent([core, mod]).ids()["hull"], {"wolf"})
            save = _campaign(root, '<savedVariant z="2" hId="mm_ship"></savedVariant>\n<savedVariant z="3" hId="mm_other"></savedVariant>', (("mm", "1.0"),))
            result = check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")
        self.assertEqual([row["id"] for row in result["missing"]], ["mm_ship"])

    def test_a_total_conversion_replaces_the_games_table(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = self._tables(root)
            _write(mod / "mod_info.json", json.dumps({"id": "mm", "version": "1.0", "replace": ["data/hulls/ship_data.csv", "data/world/factions/factions.csv"]}))
            content = LoadedContent([core, mod])
            self.assertEqual((content.ids()["hull"], set(content.factions())), ({"mm_ship"}, {"mmf"}))

    def test_an_id_without_the_mods_prefix_is_named_where_only_an_id_can_stand(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(mod, hulls=("mmreaver",))
            body = '<savedVariant z="2" hId="mmreaver"></savedVariant>\n<savedVariant z="4" hId="%s"></savedVariant>\n<st>nothing</st>'
            for hull, status, ids in (("mmabyssal", "REVIEW", ["mmabyssal"]), ("wolf", "LOADS", [])):
                with self.subTest(hull):
                    save = _campaign(root, body % hull, (("mm", "1.0"),))
                    result = check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")
                    self.assertEqual((result["status"], result["undeclared_ids"]), (status, ids))
                    self.assertEqual(check_save_content(save, mod)["undeclared_ids"], [], "the other mods are not known")

    def test_what_the_game_makes_up_and_what_another_mod_lost_is_not_undeclared(self) -> None:
        """The places and values are those of real saves of 2026-12."""
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(mod, hulls=("mm_ship",))
            write_mod_data(_mod(root, "oo"), hulls=("oo_ship",))
            save = _campaign(root, '<FMmbr z="2" sid="286a_0" hId="mm_ship"></FMmbr>\n<d cl="SpID" z="3" i="" d="{&quot;id&quot;:&quot;foxtrot&quot;}"></d>\n'
                                   '<d z="4" d="1.0E7" c="true"></d>\n<savedVariant z="5" hId="oo_gone"></savedVariant>', (("mm", "1.0"), ("oo", "1.0")))
            ours, theirs = (check_save_content(save, root / "mods" / name, vanilla_core=core, mods_dir=root / "mods") for name in ("mm", "oo"))
        self.assertEqual((ours["status"], ours["undeclared_ids"]), ("LOADS", []))
        self.assertEqual([row["id"] for row in theirs["missing"]], ["oo_gone"])

    def test_a_prefix_the_core_has_too_makes_no_id_the_mods(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(core, hulls=("mm_wolf",))
            write_mod_data(mod, hulls=("mm_ship",))
            save = _campaign(root, '<savedVariant z="2" hId="mm_ship"></savedVariant>\n<savedVariant z="3" hId="mm_gone"></savedVariant>', (("mm", "1.0"),))
            result = check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")
        self.assertEqual((result["status"], result["missing"], result["open_ids"]), ("REVIEW", [], ["mm_gone"]))


class SaidTests(unittest.TestCase):
    """What a check did not look at is said, and nothing compared is no good answer."""

    def test_two_folders_with_one_id_are_named(self) -> None:
        with resolved_temp_dir() as root:
            for folder in ("new", "old"):
                _write(root / "mods" / folder / "mod_info.json", '{"id":"a","version":"1.0"}')
                write_mod_class_jar(root / "mods" / folder, ["a.P"])
            save = _campaign(root, '<x cl="a.P" z="2"></x>', (("a", "1.0"),))
            notes = diagnose(save, root / "mods")["skipped"]
            compat = check_save_compat(save, root / "mods" / "new", mods_dir=root / "mods")["notes"]
        for said in (notes, compat):
            self.assertTrue(any("installed more than once (new, old)" in note for note in said), said)

    def test_the_doctor_says_what_it_does_not_look_for(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("a.P",))
            args = ("save-doctor", str(_campaign(root, "<x>1</x>", (("a", "1.0"),))), "--mods", str(root / "mods"))
            plain, asked = _run(*args)[1], _run(*args, "--cycles")[1]
        self.assertIn("only class names are checked", plain)
        self.assertIn("MEMORY_CYCLE", plain)
        self.assertIn("only class names are checked", asked)
        self.assertNotIn("were not looked for", asked)

    def test_the_second_classes_of_two_mods_keep_their_owners(self) -> None:
        with resolved_temp_dir() as root:
            for name in "ab":
                _write(_mod(root, name) / f"data/scripts/F{name}.java", f"package data.scripts;\npublic class F{name} {{ }}\nclass H{name} {{ }}\n")
            save = _campaign(root, '<x cl="data.scripts.Ha" z="2"></x>\n<x cl="data.scripts.Hb" z="3"></x>', (("a", "1.0"), ("b", "1.0")))
            rows = diagnose(save, root / "mods", _core(root))["problems"]
        self.assertEqual([(row["class"], row["owners"], row["classes"]) for row in rows],
                         [("CLASS_IN_SCRIPT", ["a"], ["data.scripts.Ha"]), ("CLASS_IN_SCRIPT", ["b"], ["data.scripts.Hb"])])

    def test_an_enabled_mod_that_cannot_be_told_is_counted(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.P",))
            save = _campaign(root, '<x cl="a.P" z="2"></x>\n<y cl="gone.P" z="3"></y>', (("a", "1.0"),))
            text = (save / "descriptor.xml").read_text(encoding="utf-8")
            _write(save / "descriptor.xml", text.replace("</enabledMods>", '<EnabledModData z="98"><spec ref="999"></spec></EnabledModData><EnabledModData z="99"></EnabledModData></enabledMods>'))
            self.assertEqual(parse_descriptor(save)["unresolved_mods"], 2)
            self.assertTrue(any("2 enabled mod(s) of the save cannot be told" in note for note in diagnose(save, root / "mods")["skipped"]))
            _write(save / "campaign.xml", (save / "campaign.xml").read_text(encoding="utf-8").replace("gone.P", "a.Gone"))
            result = check_save_compat(save, mod, mods_dir=root / "mods")  # the class may be that mod's, so it is not called dropped
        self.assertEqual((result["status"], result["missing"]), ("LOADS_WITH_LIMITATIONS", []))
        self.assertIn("cannot be told", " ".join(result["notes"]))

    def test_the_listeners_of_the_listener_manager_are_counted(self) -> None:
        saved = '<saved z="5">\n<a.L z="6"></a.L>\n<a.L z="7"></a.L>\n</saved>'
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.L",))
            listeners = _campaign(root, f'<listenerManager z="2">\n<listeners z="3">\n{saved}\n</listeners>\n</listenerManager>')
            self.assertEqual(audit_scripts(listeners, mod)["status"], "DUPLICATES_FOUND")
            entities = _campaign(root, f'<LocationToken z="2">\n<o z="3">\n{saved}\n</o>\n</LocationToken>')
            self.assertEqual(audit_scripts(entities, mod)["status"], "CLEAN")

    def test_nothing_compared_is_unknown(self) -> None:
        with resolved_temp_dir() as root:
            mod, other = _mod(root, "a", ("a.P",)), _mod(root, "b", ("b.P",))
            one = _campaign(root, '<x cl="a.P" z="2"></x>', (("a", "1.0"),))
            none = _campaign(root, "<x>1</x>", (("a", "1.0"),), name="none")
            self.assertEqual(growth_trend([one], mod_dir=mod)["status"], "UNKNOWN")
            self.assertEqual(growth_trend([one, one], mod_dir=mod)["status"], "OK")
            self.assertEqual(growth_trend([none, one], mod_dir=mod)["status"], "UNKNOWN")
            provenance = save_provenance(one, mod_dirs=[mod, other])
            self.assertIn("not enabled in the save, so not compared: b", provenance["reasons"])

    def test_a_fingerprint_with_nothing_to_compare_is_no_pass(self) -> None:
        with resolved_temp_dir() as root:
            save = _campaign(root, "", (("a", "1.0"),))
            log = root / "p.log"
            _write(log, "BF-PROBE|0.3.20|fingerprint|INFO|save|cmdSave returned true;ts=1\n")
            with contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(_run("save-fingerprint", str(save), "--compare", str(log))[0], 1)
        self.assertIn("no section could be compared", said.getvalue())

    def test_a_summary_is_never_written_into_the_save(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.P",))
            save = _campaign(root, '<x cl="a.P" z="2"></x>', (("a", "1.0"),))
            before = (save / "campaign.xml").read_bytes()
            with self.assertRaisesRegex(ValueError, "inside the save"):
                redacted_summary(save, mod, out_path=save / "campaign.xml")
            self.assertEqual((save / "campaign.xml").read_bytes(), before)

    def test_a_listed_jar_that_is_not_there_is_said(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.P",))
            _write(mod / "mod_info.json", '{"id":"a","version":"1.0","jars":["jars/mod.jar","jars/gone.jar"]}')
            save = _campaign(root, "<x>1</x>", (("a", "1.0"),))
            self.assertTrue(any("jars/gone.jar" in note for note in diagnose(save, root / "mods")["skipped"]))
            self.assertIn("jars/gone.jar", " ".join(audit_scripts(save, mod)["notes"]))
            _write(mod / "mod_info.json", '{"id":"a","version":"1.0","jars":["jars/gone.jar"]}')
            (mod / "jars" / "mod.jar").unlink()
            self.assertEqual(audit_scripts(save, mod)["status"], "UNKNOWN", "no class was there to look for")


class SecondReadingTests(unittest.TestCase):
    """What a second reader found in the repairs above (2027-01-01): most of it sound saves that had become failures."""

    SOURCES = {"com/thoughtworks/xstream/XStream": "package com.thoughtworks.xstream; public class XStream { public void alias(String n, Class c) {} }",
               "m/Foo": "package m; public class Foo {}", "m/Holder": "package m; public class Holder { Foo Foo; }",
               "lib/Base": "package lib; public class Base { public void configureXStream(com.thoughtworks.xstream.XStream x) {} }"}

    def _built(self, root: Path, plugin: str) -> Path:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        folder = root / f"b{len(list(root.iterdir()))}"
        for name, text in {**self.SOURCES, "m/Plug": plugin}.items():
            _write(folder / f"{name}.java", text)
        out = folder / "classes"
        subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-nowarn", "-d", str(out), *map(str, sorted(folder.rglob("*.java")))], check=True, capture_output=True)
        mod = folder / "mods" / "m"
        _write(mod / "mod_info.json", json.dumps({"id": "m", "version": "1.0", "jars": ["m.jar"], "modPlugin": "m.Plug"}))
        write_jar(mod / "m.jar", {path.relative_to(out).as_posix(): path.read_bytes() for path in sorted((out / "m").iterdir())})
        return mod

    def test_names_a_plugin_works_out_are_not_called_missing(self) -> None:
        method = "package m; import com.thoughtworks.xstream.XStream; public class Plug { %s public void configureXStream(XStream x) { %s } }"
        plugins = {"a loop": method % ("", "for (Class c : new Class[] {Foo.class}) x.alias(c.getSimpleName(), c);"),
                   "a table": method % ('static Object[][] T = {{"Foo", Foo.class}};', "for (Object[] r : T) x.alias((String) r[0], (Class) r[1]);"),
                   "a lambda": method % ("", 'java.util.Map.of("Foo", Foo.class).forEach((k, v) -> x.alias(k, v));'),
                   "another mod's code": method % ("", "new lib.Base().configureXStream(x);"),
                   "another mod's superclass": "package m; public class Plug extends lib.Base {}"}
        with resolved_temp_dir() as root:
            save = _campaign(root, '<x cl="Foo" z="2"></x>', (("m", "1.0"),))
            for name, plugin in plugins.items():
                with self.subTest(name):
                    mod = self._built(root, plugin)
                    self.assertTrue(ModClassIndex(mod).aliases_unread)
                    self.assertEqual((check_save_compat(save, mod, mods_dir=mod.parent)["status"], _kinds(diagnose(save, mod.parent))), ("LOADS", []))
                    self.assertEqual(compare_builds(save, mod, mod)["status"], "LOADS")

    def test_a_field_named_like_a_class_drops_nothing(self) -> None:
        with resolved_temp_dir() as root:
            mod = self._built(root, "package m; public class Plug {}")
            save = _campaign(root, '<m.Holder z="2">\n<Foo z="3"></Foo>\n</m.Holder>', (("m", "1.0"),))
            self.assertEqual((compare_builds(save, mod, mod)["status"], _kinds(diagnose(save, mod.parent))), ("LOADS", []))

    def test_a_variable_of_a_script_is_a_field_too(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, "a", ("a.Goal", "a.Aim"))
            _write(mod / "data/scripts/Hold.java", "package data.scripts;\npublic class Hold {\n  a.Goal Goal;\n  // a.Aim Aim;\n}\n")
            save = _campaign(root, '<data.scripts.Hold z="2">\n<Goal z="3"></Goal>\n<Aim z="4"></Aim>\n</data.scripts.Hold>', (("a", "1.0"),))
            self.assertEqual([row["classes"] for row in diagnose(save, root / "mods", _core(root))["problems"]], [["Aim"]])

    def test_an_array_of_arrays_is_its_class(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            _mod(root, "a", ("a.P",))
            for name, kinds in (("int-array-array", []), ("a.P-array-array", []), ("a.Gone-array-array", ["CLASS_MISSING"])):
                with self.subTest(name):
                    self.assertEqual(_kinds(diagnose(_campaign(root, f'<x cl="{name}" z="2"></x>', (("a", "1.0"),)), root / "mods", core)), kinds)

    def test_tables_and_files_are_read_like_the_game_reads_them(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(mod, hulls=("mm_ship",), factions=("mmf",))
            _write(mod / "data/world/factions/factions.csv", " faction \ndata/world/factions/mmf.faction\n")
            for table in ("name, id\nA,mm_ship\n", 'name,note,id\nA, "x, y",mm_ship\n'):
                with self.subTest(table):
                    _write(mod / "data/hulls/ship_data.csv", table)
                    content = LoadedContent([core, mod])
                    self.assertEqual((content.ids()["hull"], set(content.factions())), ({"mm_ship"}, {"mmf"}))
            save = _campaign(root, '<savedVariant z="2" hId="mm_ship"></savedVariant>', (("mm", "1.0"),))
            for text in ('{\n #"hullId":"mm_old",\n "hullId":"mm_ship",\n}', '{"hullId":"mm_ship "}'):
                with self.subTest(text):
                    _write(mod / "data/hulls/mm_ship.ship", text)
                    self.assertEqual(check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")["status"], "LOADS")

    def test_the_content_check_agrees_with_the_doctor_on_an_authored_id(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(mod, hulls=("mm_ship",))
            _write(mod / "data/world/factions/mmf.faction", '{"id":"mmf","priorityShips":["mm_never"]}')
            result = {name: check_save_content(_campaign(root, ContentTests.FACTION.replace("mm_ship", name), (("mm", "1.0"),)), mod, vanilla_core=core, mods_dir=root / "mods")
                      for name in ("mm_never", "mm_gone")}
        self.assertEqual({name: row["status"] for name, row in result.items()}, {"mm_never": "REVIEW", "mm_gone": "WILL_FAIL"})
        self.assertTrue(any("own faction files name these" in note for note in result["mm_never"]["notes"]))

    def test_a_cut_off_campaign_in_whole_compressed_data_is_refused(self) -> None:
        import zipfile
        from compression import zstd

        with resolved_temp_dir() as root:
            mod = _mod(root, "mm", ("mm.P",))
            save = _save(root / "save", "")
            for text, whole in ((WHOLE, True), (WHOLE[:WHOLE.index("<mm.P")], False)):
                for form in ("zstd", "zip"):
                    with self.subTest(form, whole=whole):
                        for name in ("campaign.xml", "campaign.zip"):
                            (save / name).unlink(missing_ok=True)
                        if form == "zip":
                            with zipfile.ZipFile(save / "campaign.zip", "w") as archive:
                                archive.writestr("campaign.xml", text)
                        else:
                            (save / "campaign.xml").write_bytes(zstd.compress(text.encode()))
                        if whole:
                            self.assertEqual(removal_safety(save, mod)["status"], "UNSAFE")
                            continue
                        with self.assertRaises(SaveTruncatedError):
                            removal_safety(save, mod)

    def test_open_ids_are_printed_and_those_of_the_core_are_noted(self) -> None:
        with resolved_temp_dir() as root:
            core, mod = _core(root), _mod(root, "mm")
            write_mod_data(core, hulls=("heavy_one",))
            write_mod_data(mod, hulls=("mm_ship",))
            save = _campaign(root, '<savedVariant z="2" hId="mm_ship"></savedVariant>\n<savedVariant z="3" hId="nope"></savedVariant>\n'
                                   '<savedVariant z="4" hId="heavy_gone"></savedVariant>', (("mm", "1.0"),))
            text = _run("save-content", str(save), str(mod), "--vanilla-core", str(core), "--mods", str(root / "mods"))[1]
        self.assertIn("UNDECLARED_ID: nope", text)
        self.assertIn("heavy_gone", text)


class PlanTests(unittest.TestCase):
    def test_a_plan_says_what_it_leaves_out(self) -> None:
        rows = [{"state": "DROPPABLE", "class": "a.B", "parent": "l", "line": line, "ref_examples": []} for line in range(25)]
        doctor = {"save": "s", "verdict": "WILL_LIKELY_FAIL", "problems": [], "skipped": ["m: note"]}
        with resolved_temp_dir() as root, mock.patch.object(save_removal_plan, "diagnose", return_value=doctor), \
                mock.patch.object(save_removal_plan, "_rows", return_value=rows), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["save-removal-plan", str(_save(root, WHOLE)), "--mods", str(root)]), 0)
        self.assertIn("and 5 more", out.getvalue())
        self.assertIn("not checked: m: note", out.getvalue())


class SnapshotTests(unittest.TestCase):
    def test_a_linked_saves_folder_is_refused_and_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            player = _save(root / "player" / "saves" / "save_A", WHOLE)
            (root / "core").mkdir()
            (root / "rig").mkdir()
            link_dir(root / "core", root / "rig" / "starsector-core")
            link_dir(player.parent, root / "rig" / "saves")
            for act in (lambda: snapshot_tag(root / "rig", "save_A", "t1"), lambda: snapshot_restore(root / "rig", "t1", replace=True)):
                with self.assertRaisesRegex(SaveSnapshotError, "is a link"):
                    act()
            self.assertEqual((player / "campaign.xml").read_text(encoding="utf-8"), WHOLE)


if __name__ == "__main__":
    unittest.main()

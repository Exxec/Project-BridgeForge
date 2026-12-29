"""ROADMAP-3 106.3, area 4, second review: what still read as "safe", "loads" or "this mod's fault" without having been looked at.
Every save, mod and core here is made up."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.release import _save_corpus_gate
from bridgeforge.revision_renames import PACK_FIELDS, migration_requirement, write_evidence
from bridgeforge.save import save_snapshot
from bridgeforge.save.save_compat import check_save_compat
from bridgeforge.save.save_content_compat import check_save_content, removal_safety
from bridgeforge.save.save_doctor import diagnose
from bridgeforge.save.save_removal_plan import plan_removal
from bridgeforge.save.save_snapshot import SaveSnapshotError, snapshot_restore, snapshot_tag
from tests.save_fixtures import write_descriptor, write_jar, write_mod_class_jar, write_mod_data, write_mod_info, write_text
from tests.support import javac_path, link_dir, resolved_temp_dir
from tests.test_save_review import XSTREAM, _core, _kinds, _mod, _run, _save

ONE = (("mm", "1.0"),)
NOTHING = "<x>1</x>"


class UnreadableDataTests(unittest.TestCase):
    """Fault 1: a data file nobody could read gave no id, and the mod read as one that left nothing in the save."""

    FILES = {
        "world/factions/mm.faction": ('{"id":"mm_f", "x": [ }', '<Market z="2"><factionId>mm_f</factionId></Market>'),
        "config/custom_entities.json": ('{"mm_gate":{ [ }', '<CCEnt z="2" type="mm_gate"></CCEnt>'),
        "campaign/industries.csv": ('"name;id\nX,mm_y\n', '<industries z="2"><X z="3" id="mm_y"></X></industries>'),
        "campaign/submarkets.csv": ("name;id\nX;mm_s\n", '<Submarket z="2" s="mm_s"></Submarket>'),
    }

    def test_removal_is_unknown_and_names_the_file(self) -> None:
        for name, (text, body) in self.FILES.items():
            with self.subTest(name), resolved_temp_dir() as root:
                mod, core = _mod(root, "mm", ("a.P",)), _core(root)
                write_text(mod / "data" / name, text)
                result = removal_safety(_save(root, body, ONE), mod, vanilla_core=core)
                self.assertEqual(result["status"], "UNKNOWN", result)
                self.assertIn(name.rsplit("/", 1)[-1], " ".join(result["unchecked"]))

    def test_an_id_of_an_unreadable_file_is_not_called_dropped(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, "mm"), _core(root)
            write_mod_data(mod, hulls=("mm_ship",))
            write_text(mod / "data" / "world" / "factions" / "mm.faction", '{"id":"mm_f", "x": [ }')
            save = _save(root, '<Market z="2"><factionId>mm_f</factionId></Market>', ONE)
            self.assertEqual(check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")["status"], "REVIEW")


class DependantTests(unittest.TestCase):
    """Fault 2: a library no class of which is saved was SAFE_TO_REMOVE although enabled mods need it."""

    def _case(self, root: Path, needs: dict[str, tuple[str, ...]]) -> tuple[Path, Path]:
        library = _mod(root, "lib", ("lib.X",))
        save = _save(root, NOTHING)
        write_descriptor(save, [{"id": "lib"}, {"id": "dep", "name": "Dependant"}], needs=needs)
        return save, library

    def test_an_enabled_mod_that_needs_it_is_named(self) -> None:
        with resolved_temp_dir() as root:
            save, library = self._case(root, {"dep": ("lib",)})
            code, text = _run("save-removal", str(save), str(library), "--vanilla-core", str(_core(root)))
        self.assertEqual(code, 1)
        self.assertIn("Status: UNSAFE", text)
        self.assertIn("1 enabled mod(s) of the save need this one: Dependant", text)
        self.assertIn("persistent data", text)

    def test_what_the_installed_mod_says_now_counts_too(self) -> None:
        with resolved_temp_dir() as root:
            save, library = self._case(root, {})
            write_text(root / "mods" / "dep" / "mod_info.json", json.dumps({"id": "dep", "dependencies": [{"id": "lib"}]}))
            self.assertEqual(removal_safety(save, library)["status"], "SAFE_TO_REMOVE")
            self.assertEqual(removal_safety(save, library, mods_dir=root / "mods")["dependants"], ["Dependant"])

    def test_without_a_mod_list_it_is_unknown(self) -> None:
        with resolved_temp_dir() as root:
            result = removal_safety(_save(root, NOTHING), _mod(root, "lib", ("lib.X",)))
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIn("mod list", result["unchecked"][0])

    def test_persistent_data_under_the_mods_id_is_a_reason(self) -> None:
        with resolved_temp_dir() as root:
            save = _save(root, '<persistentData z="2"><e><st>mm_state</st><st>1</st></e></persistentData>', ONE)
            self.assertEqual(removal_safety(save, _mod(root, "mm", ("mm.P",)))["status"], "UNSAFE")

    def test_an_ordinary_word_that_is_an_id_proves_nothing(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, "w", ("w.P",)), _core(root)
            write_mod_data(mod, hulls=("station",), commodities=("military",))
            loose = _save(root, '<name>station</name>\n<x z="2" t="military"></x>', (("w", "1.0"),))
            placed = _save(root, '<COMkt z="2" c="military"></COMkt>', (("w", "1.0"),), name="save_placed")
            self.assertEqual(check_save_content(loose, mod, vanilla_core=core)["status"], "UNKNOWN")
            self.assertEqual(removal_safety(loose, mod, vanilla_core=core)["status"], "UNKNOWN")
            self.assertEqual(check_save_content(placed, mod, vanilla_core=core)["status"], "LOADS")


class DroppedIdPlaceTests(unittest.TestCase):
    """Fault 3: a dropped id in these places still gave LOADS, and the release gate said PASS."""

    PLACES = {
        "fitted weapon": '<savedVariant z="2" hId="mm_ship"><wpn z="3"><e><st>WS 001</st><st>mm_old</st></e></wpn></savedVariant>',
        "station module": '<v z="2"><sM z="3"><e><st>WS 026</st><st>mm_old</st></e></sM></v>',
        "recoverable ship": '<PerShipData z="2" vId="mm_old"></PerShipData>',
        "variant": '<savedVariant z="2" hVId="mm_old"></savedVariant>',
        "original variant": '<v z="2"><originalVariant>mm_old</originalVariant></v>',
        "terrain": '<CampaignTerrain z="2" type="mm_old"></CampaignTerrain>',
        "terrain plugin": '<plugin z="2" tid="mm_old"></plugin>',
        "planet": '<Plnt z="2"><type>mm_old</type></Plnt>',
        "submarket": '<Submarket z="2" s="mm_old"></Submarket>',
        "ability": '<Flt z="2"><abilities z="3"><e><st>mm_old</st><x>1</x></e></abilities></Flt>',
        "ability slot": '<AbilitySlot z="2"><abilityId>mm_old</abilityId></AbilitySlot>',
        "faction": '<Faction z="2"><id>mm_old</id></Faction>',
        "submarket faction": '<Submarket z="2"><f z="3"><id>mm_old</id></f></Submarket>',
        "condition": '<c z="2" i="mm_old"></c>',
        "surveyed condition": '<surveyed z="2"><st>mm_old</st></surveyed>',
        "AI core": '<Person z="2"><aiCoreId>mm_old</aiCoreId></Person>',
        "skill": '<SLvl z="2" sid="mm_old"></SLvl>',
    }
    KEPT = '\n<knownShips z="90"><st>mm_ship</st></knownShips>'

    def _mod(self, root: Path) -> tuple[Path, Path]:
        mod = _mod(root, "mm")
        write_mod_data(mod, hulls=("mm_ship",))
        return mod, _core(root)

    def test_the_answer_is_review_and_never_a_claim_about_the_load(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root)
            for number, (label, body) in enumerate(self.PLACES.items()):
                with self.subTest(label):
                    save = _save(root / f"corpus_{number}", body + self.KEPT, ONE)
                    alone = check_save_content(save, mod, vanilla_core=core)
                    self.assertEqual((alone["status"], alone["missing"], alone["open_ids"]), ("REVIEW", [], ["mm_old"]))
                    certain = check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")
                    self.assertEqual((certain["status"], [row["id"] for row in certain["missing"]]), ("REVIEW", ["mm_old"]))
                    self.assertIn("not known", " ".join(certain["notes"]))
                    for mods in (None, root / "mods"):
                        self.assertEqual(_save_corpus_gate(mod, "mm", save.parent, core, mods)["status"], "REVIEW")

    def test_the_same_places_with_declared_ids_load(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root)
            write_mod_data(mod, weapons=("mm_old",))
            for number, body in enumerate(self.PLACES.values()):
                save = _save(root / f"corpus_{number}", body, ONE)
                self.assertEqual(_save_corpus_gate(mod, "mm", save.parent, core, root / "mods")["status"], "PASS", body)

    def test_the_source_of_a_stat_change_is_free_text(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._mod(root)
            save = _save(root, '<fMs z="2" s="mm_bonus"></fMs>' + self.KEPT, ONE)
            self.assertEqual(check_save_content(save, mod, vanilla_core=core, mods_dir=root / "mods")["status"], "LOADS")


class OtherModsNamesTests(unittest.TestCase):
    """Fault 4: a second mod's ids and classes, with the same prefix or package, were this mod's missing ones."""

    BODY = '<x cl="data.scripts.P" z="2"></x>\n<x cl="data.scripts.Q" z="3"></x>\n<knownShips z="4"><st>yu_ship</st><st>yu_other</st></knownShips>'

    def _pair(self, root: Path) -> tuple[Path, Path]:
        for mod_id, name, hull in (("yu1", "data.scripts.P", "yu_ship"), ("yu2", "data.scripts.Q", "yu_other")):
            write_mod_data(_mod(root, mod_id, (name,)), hulls=(hull,))
        return root / "mods" / "yu1", _core(root)

    def test_the_gate_never_fails_without_a_mods_folder_and_passes_with_it(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._pair(root)
            _save(root / "corpus", self.BODY, (("yu1", "1.0"), ("yu2", "1.0")))
            alone = _save_corpus_gate(mod, "yu1", root / "corpus", core)
            self.assertEqual(alone["status"], "REVIEW")
            self.assertIn("--mods", str(alone["reason"]))
            self.assertEqual(_save_corpus_gate(mod, "yu1", root / "corpus", core, root / "mods")["status"], "PASS")

    def test_the_commands_take_the_folder(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._pair(root)
            save = _save(root, self.BODY, (("yu1", "1.0"), ("yu2", "1.0")))
            options = (str(save), str(mod), "--vanilla-core", str(core))
            self.assertIn("Status: REVIEW", _run("save-content", *options)[1])
            code, text = _run("save-content", *options, "--mods", str(root / "mods"))
            self.assertEqual((code, text.splitlines()[0]), (0, "Status: LOADS"))
            self.assertNotIn("already missing", _run("save-removal", *options, "--mods", str(root / "mods"))[1])

    def test_a_mod_the_save_never_held_can_go(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._pair(root)
            save = _save(root, '<x cl="data.scripts.Q" z="3"></x>\n<knownShips z="4"><st>yu_other</st></knownShips>', (("yu2", "1.0"),))
            for mods in (None, root / "mods"):
                self.assertEqual(removal_safety(save, mod, vanilla_core=core, mods_dir=mods)["status"], "SAFE_TO_REMOVE")

    def test_a_mod_the_save_once_had_may_own_the_name(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._pair(root)
            body = '<x cl="data.scripts.Gone" z="2"></x>\n<knownShips z="4"><st>yu_gone</st></knownShips>'
            for absent, wanted in ((("lost", "1.0"),), ("LOADS_WITH_LIMITATIONS", "REVIEW")), ((), ("WILL_FAIL", "WILL_FAIL")):
                with self.subTest(absent):
                    save = _save(root, body + '\n<x cl="data.scripts.P" z="5"></x>', (("yu1", "1.0"), *absent), name=f"save_{len(absent)}")
                    options = {"vanilla_core": core, "mods_dir": root / "mods"}
                    self.assertEqual((check_save_compat(save, mod, **options)["status"], check_save_content(save, mod, **options)["status"]), wanted)

    def test_a_name_of_this_mods_package_is_review_also_when_nothing_else_of_it_is_there(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = self._pair(root)
            _save(root / "corpus", '<x cl="data.scripts.Gone" z="2"></x>\n<knownShips z="4"><st>yu_ship</st></knownShips>', (("yu1", "1.0"),))
            self.assertEqual(_save_corpus_gate(mod, "yu1", root / "corpus", core)["status"], "REVIEW")

    def test_a_field_named_like_a_class_is_no_limitation(self) -> None:
        """AotD's `<IconId>` in a sound save (save_NoelKim, 2026-12-29)."""
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        with resolved_temp_dir() as root:
            write_text(root / "src" / "mm" / "Research.java", "package mm; public class Research { public String IconId; }")
            subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), str(root / "src" / "mm" / "Research.java")],
                           check=True, capture_output=True)
            mod, core = _mod(root, "mm"), _core(root)
            write_jar(mod / "jars" / "mm.jar", {"mm/Research.class": (root / "out" / "mm" / "Research.class").read_bytes()})
            save = _save(root, '<mm.Research z="2">\n<IconId>face</IconId>\n</mm.Research>', ONE)
            named = _save(root, '<mm.Research z="2">\n<x cl="IconId" z="3"></x>\n</mm.Research>', ONE, name="save_class")
            options = {"vanilla_core": core, "mods_dir": root / "mods"}
            self.assertEqual(check_save_compat(save, mod, **options)["status"], "LOADS")
            self.assertEqual(check_save_compat(named, mod, **options)["status"], "LOADS_WITH_LIMITATIONS")


class DoctorOwnerTests(unittest.TestCase):
    """Faults 5, 7 and 8."""

    def test_a_missing_mod_can_own_a_class_of_a_shared_package(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("data.scripts.Plugin",))
            save = _save(root, '<x cl="data.scripts.GoneModIntel" z="2"></x>', (("a", "1.0"), ("gone", "1.0")))
            result = diagnose(save, root / "mods", _core(root))
            plan = plan_removal(save, root / "mods")
            text = _run("save-removal-plan", str(save), "--mods", str(root / "mods"))[1]
        self.assertEqual(_kinds(result), ["MOD_MISSING", "CLASS_MISSING"])
        self.assertEqual(result["problems"][1]["owners"], ["a", "gone"])
        self.assertIn("install the mods the save lacks first", result["recovery"]["CLASS_MISSING"])
        self.assertEqual(plan["not_planned_owners"], ["a", "gone"])
        self.assertIn("they can belong to a, gone: data.scripts.GoneModIntel", text)
        self.assertNotIn("is installed", text)

    def test_a_class_under_a_game_name_that_the_core_lacks_blocks(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, "a", ("a.P",))
            save = _save(root, '<x cl="com.fs.starfarer.api.mymod.OldIntel" z="2"></x>', (("a", "1.0"),))
            result = diagnose(save, root / "mods", _core(root))
        self.assertEqual((result["verdict"], _kinds(result)), ("WILL_LIKELY_FAIL", ["CLASS_UNRESOLVED"]))

    def test_a_second_class_of_a_script_is_for_review(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, "a"), _core(root)
            write_text(mod / "data" / "scripts" / "Foo.java",
                       'package data.scripts;\n/* class NotOne { */\npublic class Foo { String s = "class Two {"; class In { } }\nclass FooHelper { }\n')
            save = _save(root, '<x cl="data.scripts.Foo" z="2"></x>\n<x cl="data.scripts.FooHelper" z="3"></x>', (("a", "1.0"),))
            result, compat = diagnose(save, root / "mods", core), check_save_compat(save, mod, vanilla_core=core, mods_dir=root / "mods")
            self.assertEqual((result["verdict"], _kinds(result)), ("NO_KNOWN_PROBLEM", ["CLASS_IN_SCRIPT"]))
            self.assertEqual((result["problems"][0]["severity"], result["problems"][0]["classes"]), ("REVIEW", ["data.scripts.FooHelper"]))
            self.assertIn("Foo.java", result["problems"][0]["reason"])
            self.assertEqual((compat["status"], compat["missing"]), ("LOADS_WITH_LIMITATIONS", []))
            gone = _save(root, '<x cl="data.scripts.NotOne" z="2"></x>\n<x cl="data.scripts.Two" z="3"></x>', (("a", "1.0"),), name="save_gone")
            self.assertEqual(diagnose(gone, root / "mods", core)["problems"][0]["classes"], ["data.scripts.NotOne", "data.scripts.Two"])


class AliasTableTests(unittest.TestCase):
    """Fault 6: names registered from a table in a loop were lost, all but the last."""

    def test_every_name_of_the_table_is_known(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac")
        plugin = ("package m;\npublic class Plugin { public void configureXStream(com.thoughtworks.xstream.XStream x) {\n"
                  '  Object[][] all = {{"LoopA", A.class}, {"LoopB", B.class}};\n'
                  "  for (Object[] row : all) x.alias((String) row[0], (Class) row[1]);\n} }")
        with resolved_temp_dir() as root:
            sources = {"com/thoughtworks/xstream/XStream": XSTREAM, "m/Plugin": plugin, "m/A": "package m; public class A {}", "m/B": "package m; public class B {}"}
            for name, text in sources.items():
                write_text(root / "src" / f"{name}.java", text)
            subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-d", str(root / "out"), *(str(root / "src" / f"{name}.java") for name in sources)],
                           check=True, capture_output=True)
            mod = root / "mods" / "m"
            write_text(mod / "mod_info.json", json.dumps({"id": "m", "version": "1.0", "jars": ["m.jar"], "modPlugin": "m.Plugin"}))
            write_jar(mod / "m.jar", {f"m/{name}.class": (root / "out" / "m" / f"{name}.class").read_bytes() for name in ("Plugin", "A", "B")})
            for name in ("LoopA", "LoopB"):
                with self.subTest(name):
                    save = _save(root, f'<x cl="{name}" z="2"></x>', (("m", "1.0"),), name=f"save_{name}")
                    self.assertEqual(check_save_compat(save, mod)["status"], "LOADS")
                    self.assertEqual(removal_safety(save, mod)["status"], "UNSAFE")


class RestoreTests(unittest.TestCase):
    """Fault 9: an interruption between the two renames, Windows' names, and read-only files."""

    def setUp(self) -> None:
        context = resolved_temp_dir()
        root = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (root / "core").mkdir()
        self.rig = root / "rig"
        self.rig.mkdir()
        link_dir(root / "core", self.rig / "starsector-core")
        self.saves = self.rig / "saves"
        self.save = _save(self.saves, "<v>old</v>", ONE, name="save_A")
        patcher = mock.patch.object(save_snapshot, "_running_java_under", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.save / "campaign.xml", "<new/>")

    def _interrupted(self, *targets: str):
        real = save_snapshot._replace

        def swap(source: str, target: Path) -> None:
            stage = "in" if ".restoring-" in source else "back" if ".replaced-" in source else "aside"
            if stage in targets:
                raise KeyboardInterrupt
            real(source, target)

        return mock.patch.object(save_snapshot, "_replace", swap)

    def test_ctrl_c_between_the_renames_puts_the_save_back(self) -> None:
        with self._interrupted("in"), self.assertRaises(KeyboardInterrupt):
            snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual(sorted(path.name for path in self.saves.iterdir()), ["save_A"])
        self.assertEqual((self.save / "campaign.xml").read_text(encoding="utf-8"), "<new/>")

    def test_a_second_ctrl_c_says_where_the_save_is(self) -> None:
        with self._interrupted("in", "back"), self.assertRaisesRegex(SaveSnapshotError, r"whole at .*\.save_A\.replaced-"):
            snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual([(path / "campaign.xml").read_text(encoding="utf-8") for path in self.saves.glob(".save_A.replaced-*")], ["<new/>"])

    def test_other_spellings_of_the_probes_folder_are_refused(self) -> None:
        write_text(self.saves / "common" / "probe.txt", "kept")
        for name in ("Common", "COMMON", "common.", "common ", "common. .", "common:x", "..", "save_A."):
            with self.subTest(name), self.assertRaises(SaveSnapshotError):
                snapshot_restore(self.rig, "t1", as_name=name, replace=True)
        self.assertEqual((self.saves / "common" / "probe.txt").read_text(encoding="utf-8"), "kept")
        with self.assertRaises(SaveSnapshotError):
            snapshot_tag(self.rig, "save_A", "t1.")

    def test_a_read_only_file_of_the_old_save_does_not_keep_it(self) -> None:
        outside = self.rig / "outside"
        write_text(outside / "theirs.txt", "x")
        for path in (self.save / "campaign.xml", outside / "theirs.txt"):
            path.chmod(stat.S_IREAD)
        self.addCleanup((outside / "theirs.txt").chmod, stat.S_IREAD | stat.S_IWRITE)
        link_dir(outside, self.save / "linked")
        result = snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual((result["old_save_left_at"], sorted(path.name for path in self.saves.iterdir())), (None, ["save_A"]))
        self.assertFalse(os.stat(outside / "theirs.txt").st_mode & stat.S_IWRITE)


class PackIdTests(unittest.TestCase):
    """The small one: a pack's save was compared with the removed classes, not with the removed ids."""

    def _problems(self, root: Path, body: str, **more: str) -> list[str]:
        old, new, workspace = root / "old", root / "ws" / "working", root / "ws"
        for mod, hulls in ((old, ("m_ship", "m_old")), (new, ("m_ship",))):
            write_mod_info(mod, mod_id="m")
            write_mod_class_jar(mod, ["data.scripts.Plugin"])
            write_mod_data(mod, hulls=hulls)
        pack = {**{field: "text" for field in PACK_FIELDS}, "save_compat": {"save": str(_save(root, body, (("m", "1.0"), ("o", "1.0")))), **more}}
        write_evidence(workspace, migration_requirement(workspace, old, new), pack=pack)
        return migration_requirement(workspace, old, new)["problems"]

    CLASS = '<x cl="data.scripts.Plugin" z="2"></x>\n'

    def test_a_removed_id_in_the_save_refuses_the_pack(self) -> None:
        with resolved_temp_dir() as root:
            self.assertIn("still names 1 id(s) this revision removes: m_old", " ".join(self._problems(root, self.CLASS + '<v z="3" hId="m_old"></v>')))

    def test_a_shared_package_needs_the_mods_folder(self) -> None:
        body = self.CLASS + '<x cl="data.scripts.Theirs" z="3"></x>'
        with resolved_temp_dir() as root:
            _mod(root, "o", ("data.scripts.Theirs",))
            self.assertIn("save_compat.mods", " ".join(self._problems(root, body)))
        with resolved_temp_dir() as root:
            _mod(root, "o", ("data.scripts.Theirs",))
            self.assertEqual(self._problems(root, body, mods=str(root / "mods")), [])


if __name__ == "__main__":
    unittest.main()

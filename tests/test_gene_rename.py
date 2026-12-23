"""94.G5: `gene rename-class`, a class renamed in a copy of a mod with its old name registered for saves.

The jars are compiled here, against a stub of the game's plugin class and of XStream, so names, descriptors and signatures are
javac's own.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import unittest
import zipfile
from pathlib import Path

from bridgeforge.bytecode.java_toolchain import find_jdk, run_javac
from bridgeforge.cli import main
from bridgeforge.genome.rename import PLUGIN_CLASS, RenameError, parse_pair, plugin_source, rename_classes
from bridgeforge.scan.scan_classfile import _parse_class_file
from tests.support import resolved_temp_dir, write_text as _write

OLD, NEW = "data.scripts.Old", "data.scripts.New"
PLUGIN_ENTRY = PLUGIN_CLASS.replace(".", "/") + ".class"
API = {"com/thoughtworks/xstream/XStream.java": "package com.thoughtworks.xstream;\npublic class XStream { public void alias(String n, Class c) {} }\n",
       "com/fs/starfarer/api/BaseModPlugin.java": "package com.fs.starfarer.api;\npublic class BaseModPlugin {\n"
                                                  "  public void configureXStream(com.thoughtworks.xstream.XStream x) {}\n}\n"}
MOD = {"data/scripts/Old.java": "package data.scripts;\npublic class Old {\n  public static class Part { public Old whole; }\n"
                                "  private static class Hidden {}\n  Object h = new Hidden();\n  Runnable r = new Runnable() { public void run() {} };\n}\n",
       "data/scripts/Older.java": "package data.scripts;\npublic class Older { }\n",
       "data/scripts/User.java": "package data.scripts;\nimport java.util.List;\npublic class User {\n  List<Old> many; Older other; Old[] row;\n"
                                 "  int f(int n, Old o, Old.Part p) { return n; }\n  String named() { return \"data.scripts.Old\"; }\n"
                                 "  String longer() { return \"data.scripts.Older\"; }\n  String part() { return \"data.scripts.Old$Part\"; }\n}\n",
       "data/scripts/Plug.java": "package data.scripts;\npublic class Plug extends com.fs.starfarer.api.BaseModPlugin { Old o = new Old(); }\n"}
INFO = '{\n\t# "modPlugin": "data.scripts.Plug",\n\t"id": "m", "name": "M", "version": "1",\n\t"jars": ["jars/m.jar"],\n\t"modPlugin": "data.scripts.Plug",\n}\n'


@functools.cache
def _compiled(sources: tuple[tuple[str, str], ...], classpath: bytes) -> bytes:
    """A jar of the sources, compiled once per run of this module; `classpath` is another jar's bytes."""
    with resolved_temp_dir() as work:
        for name, text in sources:
            _write(work / "src" / name, text)
        (work / "api.jar").write_bytes(classpath)
        run = run_javac(find_jdk().javac, str(work / "api.jar") if classpath else "", [work / "src" / name for name, _ in sources], work / "out")
        assert run.success, run.stderr
        made = io.BytesIO()
        with zipfile.ZipFile(made, "w") as jar:
            for path in sorted((work / "out").rglob("*.class")):
                jar.writestr(path.relative_to(work / "out").as_posix(), path.read_bytes())
        return made.getvalue()


def _jar(target: Path, sources: dict[str, str], classpath: Path | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_compiled(tuple(sources.items()), classpath.read_bytes() if classpath else b""))


def _read(jar: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(jar) as archive:
        return {name: archive.read(name) for name in archive.namelist()}  # a jar this test made


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


class PairTests(unittest.TestCase):
    def test_only_a_top_level_class_renamed_within_its_package_is_accepted(self) -> None:
        self.assertEqual(parse_pair("a.b.Old=a.b.New"), ("a.b.Old", "a.b.New"))
        for text in ("a.b.Old", "Old=New", "a.b.Old$X=a.b.New", "a.b.Old=a.c.New", "a.b.Old=a.b.Old", "a.b.Old=a.b.class", 'a.b.Old=a.b."x', "=a.b.New"):
            with self.subTest(text), self.assertRaises(RenameError):
                parse_pair(text)

    def test_the_mods_own_aliases_are_registered_after_the_generated_ones(self) -> None:
        text = plugin_source({"a.Old$Part": "a.New$Part"}, "a.Plug")
        self.assertIn('xstream.alias("a.Old$Part", a.New.Part.class);', text)
        self.assertLess(text.index("xstream.alias"), text.index("super.configureXStream"))


@unittest.skipUnless(find_jdk(), "needs a JDK")
class RenameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(resolved_temp_dir())).resolve()
        self.core = self.root / "game" / "starsector-core"
        _jar(self.core / "starfarer.api.jar", API)
        self.mod = self.root / "mod"
        self.make(MOD)
        _write(self.mod / "mod_info.json", INFO)
        (self.mod / "data/campaign").mkdir(parents=True)
        (self.mod / "data/campaign/submarkets.csv").write_bytes(b"id,script\r\na,data.scripts.Old\r\nb,data.scripts.Older\r\nc\xe9,data.scripts.Old$Part\r\n")
        _write(self.mod / "notes.txt", "data.scripts.Old is ours\n")
        self.out = self.root / "made" / "copy"

    def make(self, sources: dict[str, str]) -> None:
        _jar(self.mod / "jars/m.jar", sources, self.core / "starfarer.api.jar")

    def rename(self, **more) -> dict:
        return rename_classes(self.mod, self.out, self.core, {OLD: NEW}, **more)

    def refused(self, pattern: str, **more) -> None:
        before = _tree(self.mod)
        with self.assertRaisesRegex(RenameError, pattern):
            self.rename(**more)
        self.assertFalse(self.out.exists())
        self.assertEqual(_tree(self.mod), before)

    def save(self, body: str) -> Path:
        folder = self.root / "save_x"
        _write(folder / "campaign.xml", f"<CampaignEngine>{body}</CampaignEngine>\n")
        return folder

    def test_the_class_is_renamed_everywhere_and_its_old_name_is_registered(self) -> None:
        before = _tree(self.mod)
        result = self.rename()
        self.assertEqual(_tree(self.mod), before)
        entries = _read(self.out / "jars/m.jar")
        self.assertEqual(sorted(n for n in entries if n != PLUGIN_ENTRY),
                         ["data/scripts/New$1.class", "data/scripts/New$Hidden.class", "data/scripts/New$Part.class", "data/scripts/New.class",
                          "data/scripts/Older.class", "data/scripts/Plug.class", "data/scripts/User.class"])
        user = _parse_class_file(entries["data/scripts/User.class"])
        self.assertIn("(ILdata/scripts/New;Ldata/scripts/New$Part;)I", user.utf8_values)
        self.assertIn("Ljava/util/List<Ldata/scripts/New;>;", user.utf8_values)
        self.assertIn("[Ldata/scripts/New;", user.utf8_values)
        self.assertIn("Ldata/scripts/Older;", user.utf8_values)
        self.assertEqual({NEW, NEW + "$Part", "data.scripts.Older"}, {t for t in user.string_constants if t.startswith("data.")})
        self.assertEqual(entries["data/scripts/Older.class"], _read(self.mod / "jars/m.jar")["data/scripts/Older.class"])
        self.assertEqual((self.out / "data/campaign/submarkets.csv").read_bytes(),
                         b"id,script\r\na,data.scripts.New\r\nb,data.scripts.Older\r\nc\xe9,data.scripts.New$Part\r\n")
        info = (self.out / "mod_info.json").read_text(encoding="utf-8")
        self.assertEqual(info, INFO.replace('\t"modPlugin": "data.scripts.Plug"', f'\t"modPlugin": "{PLUGIN_CLASS}"'))
        plugin = _parse_class_file(entries[PLUGIN_ENTRY])
        self.assertTrue({OLD, OLD + "$Part"} <= set(plugin.string_constants))
        self.assertIn("data/scripts/Plug", plugin.utf8_values)
        self.assertEqual(result["aliases"], {OLD: NEW, OLD + "$Part": NEW + "$Part"})
        self.assertEqual(result["not_aliased"], [OLD + "$1", OLD + "$Hidden"])
        self.assertEqual(result["mentions_left"], ["notes.txt"])

    def test_a_mod_without_a_plugin_gets_one(self) -> None:
        self.make({k: v for k, v in MOD.items() if "Plug" not in k})
        _write(self.mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}\n')
        self.rename()
        self.assertEqual(json.loads((self.out / "mod_info.json").read_text(encoding="utf-8"))["modPlugin"], PLUGIN_CLASS)
        self.assertIn("com/fs/starfarer/api/BaseModPlugin", _parse_class_file(_read(self.out / "jars/m.jar")[PLUGIN_ENTRY]).utf8_values)

    def test_a_save_with_the_old_names_is_still_read_and_one_with_a_private_class_is_refused(self) -> None:
        result = self.rename(saves=[self.save('<data.scripts.Old z="1"/><x cl="data.scripts.Old$Part"/><data.scripts.Older z="2"/>')])
        self.assertEqual(result["saves"][0]["renamed_classes_in_it"], [OLD, OLD + "$Part"])
        self.out = self.root / "made" / "second"
        self.refused(r"would no longer find data\.scripts\.Old\$Hidden", saves=[self.save('<x cl="data.scripts.Old$Hidden"/>')])

    def test_a_nested_class_as_a_tag_is_found_through_its_alias(self) -> None:
        result = self.rename(saves=[self.save('<data.scripts.Old_-Part z="1"/>')])
        self.assertEqual(result["saves"][0]["renamed_classes_in_it"], [OLD + "$Part"])

    def test_names_that_are_taken_missing_or_the_plugins_are_refused(self) -> None:
        for pairs, pattern in (({OLD: "data.scripts.User"}, "already exists"), ({"data.scripts.Gone": NEW}, "in 0 of"),
                               ({"data.scripts.Plug": NEW}, "is the mod's plugin"), ({OLD: NEW, "data.scripts.Older": NEW}, "share a name"),
                               ({OLD: "data.scripts.Older", "data.scripts.Older": NEW}, "old name")):
            with self.subTest(pattern), self.assertRaisesRegex(RenameError, pattern):
                rename_classes(self.mod, self.out, self.core, pairs)
            self.assertFalse(self.out.exists())

    def test_a_class_the_game_has_too_is_refused(self) -> None:
        _jar(self.core / "other.jar", {"data/scripts/Old.java": MOD["data/scripts/Old.java"]})
        self.refused("the game itself has")

    def test_a_name_built_or_called_as_text_is_refused(self) -> None:
        self.make({**MOD, "data/scripts/Text.java": 'package data.scripts;\npublic class Text { String s = "load data.scripts.Old now"; }\n'})
        self.refused("inside a longer text")
        self.make(MOD)
        _write(self.mod / "data/campaign/rules.csv", "id,trigger,conditions,script\nr,T,,Old a b\n")
        self.refused("rule command")
        _write(self.mod / "data/campaign/rules.csv", "id,trigger,conditions,script\nr,T,,Older a b\n")
        _write(self.mod / "data/scripts/loose/Uses.java", "package data.scripts.loose;\nclass Uses { data.scripts.Old o; }\n")
        self.refused("loose script")

    def test_a_signed_jar_and_a_plugin_outside_the_jars_are_refused(self) -> None:
        with zipfile.ZipFile(self.mod / "jars/m.jar", "a") as jar:
            jar.writestr("META-INF/M.SF", "x")
        self.refused("is signed")
        self.make({k: v for k, v in MOD.items() if "Plug" not in k})
        self.refused("is not in a loaded jar")

    def test_a_renamed_copy_is_not_renamed_again(self) -> None:
        self.rename()
        with self.assertRaisesRegex(RenameError, "already has"):
            rename_classes(self.out, self.root / "again", self.core, {NEW: "data.scripts.Third"})

    def test_an_existing_folder_or_one_inside_the_mod_or_game_is_refused_and_kept(self) -> None:
        for out in (self.root / "made", self.mod / "copy", self.core.parent / "mods" / "copy"):
            if out.name == "made":
                out.mkdir()
            with self.subTest(out), self.assertRaisesRegex(RenameError, "name a new folder"):
                rename_classes(self.mod, out, self.core, {OLD: NEW})
        self.assertTrue((self.root / "made").is_dir())

    def test_the_command_reports_what_it_did_and_exits_2_on_a_refusal(self) -> None:
        argv = ["gene", "rename-class", str(self.mod), "--class", f"{OLD}={NEW}", "--out", str(self.out), "--vanilla-core", str(self.core)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            first = main([*argv, "--save", str(self.save("<data.scripts.Older/>"))])
            second = main(argv)
        self.assertEqual((first, second), (0, 2))
        self.assertIn("NOT registered", out.getvalue())
        self.assertIn("holds NONE of the renamed classes", out.getvalue())
        self.assertIn("name a new folder", err.getvalue())


if __name__ == "__main__":
    unittest.main()

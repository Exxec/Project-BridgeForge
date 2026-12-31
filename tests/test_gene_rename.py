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
import os
import subprocess
import unittest
import warnings
import zipfile
from compression import zstd
from pathlib import Path
from unittest import mock

from bridgeforge.atlas.atlas_classfile import parse_class
from bridgeforge.bytecode.java_toolchain import find_jdk, run_javac
from bridgeforge.save.save_class_index import ModClassIndex
from bridgeforge.cli import main
from bridgeforge.genome import rename
from bridgeforge.genome.rename import RenameError, parse_pair, plugin_class, plugin_source, rename_classes
from bridgeforge.scan.scan_classfile import _parse_class_file
from tests.support import link_dir, resolved_temp_dir, write_text as _write

OLD, NEW = "data.scripts.Old", "data.scripts.New"
TAILS = ("", "$1", "$Hidden", "$Part")
PLUGIN_CLASS = plugin_class("m")
PLUGIN_ENTRY = PLUGIN_CLASS.replace(".", "/") + ".class"
API = {"com/thoughtworks/xstream/XStream.java": "package com.thoughtworks.xstream;\npublic class XStream {\n  public void alias(String n, Class c) { System.out.println(n + \"=\" + c.getName()); }\n}\n",
       "com/fs/starfarer/api/BaseModPlugin.java": "package com.fs.starfarer.api;\npublic class BaseModPlugin {\n"
                                                  "  public void configureXStream(com.thoughtworks.xstream.XStream x) {}\n}\n"}
MOD = {"data/scripts/Old.java": "package data.scripts;\npublic class Old {\n  public static class Part { public Old whole; }\n"
                                "  private static class Hidden {}\n  Object h = new Hidden();\n  Runnable r = new Runnable() { public void run() {} };\n}\n",
       "data/scripts/Older.java": "package data.scripts;\npublic class Older { }\n",
       "data/scripts/User.java": "package data.scripts;\nimport java.util.List;\npublic class User {\n  List<Old> many; Older other; Old[] row;\n"
                                 "  int f(int n, Old o, Old.Part p) { return n; }\n  String named() { return \"data.scripts.Old\"; }\n"
                                 "  String longer() { return \"data.scripts.Older\"; }\n  String part() { return \"data.scripts.Old$Part\"; }\n}\n",
       "data/scripts/Plug.java": "package data.scripts;\npublic class Plug extends com.fs.starfarer.api.BaseModPlugin {\n  Old o = new Old();\n"
                               "  public void configureXStream(com.thoughtworks.xstream.XStream x) { x.alias(\"Short\", Old.class); }\n}\n"}
RUN = {"Run.java": "public class Run { public static void main(String[] a) throws Exception {\n  ((com.fs.starfarer.api.BaseModPlugin) "
                   "Class.forName(a[0]).getDeclaredConstructor().newInstance()).configureXStream(new com.thoughtworks.xstream.XStream());\n} }\n"}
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
        text = plugin_source({"a.Old$Part": "a.New$Part"}, "a.Plug", "bfgene.renamed_x.P")
        self.assertIn('xstream.alias("a.Old$Part", Class.forName("a.New$Part", false, loader));', text)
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

    def test_a_save_check_knows_which_class_each_old_name_stands_for(self) -> None:
        self.rename()
        index = ModClassIndex(self.out)
        self.assertEqual(index.explicit_aliases[OLD], NEW)
        self.assertEqual(index.resolve(OLD), {NEW})
        self.assertEqual({name for name in index.unpaired_aliases if name.startswith(("data.scripts.Old", "data.scripts.New"))}, set())

    def test_a_final_plugin_class_is_opened_in_the_copy_and_nothing_else_of_it_changes(self) -> None:
        self.assertFalse(self.rename()["plugin_opened"])
        self.out = self.root / "made" / "opened"
        plain = _read(self.mod / "jars/m.jar")["data/scripts/Plug.class"]
        source = MOD["data/scripts/Plug.java"].replace("Old o = new Old();", "Old o = new Old(); static final long L = 7L; final int kept = 3;")
        self.make({**MOD, "data/scripts/Plug.java": source.replace("public class", "public final class")})
        result = self.rename()
        self.assertTrue(result["plugin_opened"])
        self.assertIn("own plugin class was final", rename.render(result))
        before, after = (_read(root / "jars/m.jar")["data/scripts/Plug.class"] for root in (self.mod, self.out))
        self.assertEqual((parse_class(before).access & 0x10, parse_class(after).access), (0x10, parse_class(plain).access))
        self.assertEqual(parse_class(before).fields, [(name, kind.replace("New", "Old"), flags) for name, kind, flags in parse_class(after).fields])
        self.assertEqual(len(before), len(after))
        self.assertEqual(ModClassIndex(self.out).explicit_aliases[OLD], NEW)

    def test_a_plugin_whose_own_registration_is_final_is_refused(self) -> None:
        self.make({**MOD, "data/scripts/Plug.java": MOD["data/scripts/Plug.java"].replace("public void configure", "public final void configure")})
        self.refused("javac refused the alias plugin")

    def _aliases(self, body: str, more: str = "") -> ModClassIndex:
        self.make({**MOD, "data/scripts/Plug2.java": "package data.scripts;\npublic class Plug2 extends com.fs.starfarer.api.BaseModPlugin {\n"
                   f"  static String F = String.valueOf(\"lit.Name\"); static String[] A = {{F}};\n{more}\n"
                   "  void to(com.thoughtworks.xstream.XStream x, String n, Class c) {}\n"
                   f"  public void configureXStream(com.thoughtworks.xstream.XStream x) {{\n    try {{ {body} }}\n"
                   "    catch (ClassNotFoundException e) { throw new RuntimeException(e); }\n  }\n}\n"})
        _write(self.mod / "mod_info.json", '{"id": "m", "name": "M", "version": "1", "jars": ["jars/m.jar"], "modPlugin": "data.scripts.Plug2"}')
        return ModClassIndex(self.mod)

    def test_a_class_name_that_is_not_a_plain_text_leaves_the_alias_open(self) -> None:
        for name in ("F", "A[0]", 'F + ".Other"', "F, false, null", '"data.scripts.User", false, Plug2.class.getClassLoader()', "n()"):
            with self.subTest(name):
                index = self._aliases(f'Class k = Object.class; x.alias("was.Here", Class.forName({name}));', "  static String n() { return F; }")
                self.assertIn("was.Here", index.unpaired_aliases)
                self.assertEqual((index.explicit_aliases, index.broken_aliases), ({}, {}))

    def test_a_class_name_kept_in_a_local_or_given_a_loader_is_read(self) -> None:
        for code in ('String n = "data.scripts.User"; x.alias("was.Here", Class.forName(n));',
                     'ClassLoader l = Plug2.class.getClassLoader(); x.alias("was.Here", Class.forName("data.scripts.User", false, l));',
                     'to(x, "was.Here", Class.forName("data.scripts.User"));'):
            with self.subTest(code):
                self.assertEqual(self._aliases(code).explicit_aliases, {"was.Here": "data.scripts.User"})

    def test_a_name_registered_for_two_classes_is_marked(self) -> None:
        one, two = ('x.alias("was.Here", data.scripts.User.class);', 'x.alias("was.Here", data.scripts.Older.class);')
        self.assertEqual(self._aliases('if (F == null) throw new ClassNotFoundException();' + one + two).twice_registered, {"was.Here"})
        self.assertEqual(self._aliases('if (F == null) throw new ClassNotFoundException();' + one + one).twice_registered, set())

    def test_an_alias_for_a_class_that_is_gone_is_known_as_broken(self) -> None:
        self.make({**MOD, "data/scripts/Plug2.java": "package data.scripts;\npublic class Plug2 extends com.fs.starfarer.api.BaseModPlugin {\n"
                   "  public void configureXStream(com.thoughtworks.xstream.XStream x) {\n    try { x.alias(\"was.Here\", Class.forName(\"data.scripts.Gone\")); }\n"
                   "    catch (ClassNotFoundException e) { throw new RuntimeException(e); }\n  }\n}\n"})
        _write(self.mod / "mod_info.json", '{"id": "m", "name": "M", "version": "1", "jars": ["jars/m.jar"], "modPlugin": "data.scripts.Plug2"}')
        self.assertEqual(ModClassIndex(self.mod).broken_aliases, {"was.Here": "data.scripts.Gone"})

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
        self.assertEqual({name + tail for name in (OLD, NEW) for tail in TAILS}, set(plugin.string_constants))
        self.assertIn("data/scripts/Plug", plugin.utf8_values)
        self.assertEqual(result["aliases"], {OLD + tail: NEW + tail for tail in TAILS})
        self.assertEqual(result["mentions_left"], ["notes.txt"])

    def test_a_mod_without_a_plugin_gets_one(self) -> None:
        self.make({k: v for k, v in MOD.items() if "Plug" not in k})
        _write(self.mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}\n')
        self.rename()
        self.assertEqual(json.loads((self.out / "mod_info.json").read_text(encoding="utf-8"))["modPlugin"], PLUGIN_CLASS)
        self.assertIn("com/fs/starfarer/api/BaseModPlugin", _parse_class_file(_read(self.out / "jars/m.jar")[PLUGIN_ENTRY]).utf8_values)

    def test_the_generated_plugin_registers_the_old_names_then_does_what_the_mods_own_does(self) -> None:
        self.make({**MOD, "data/scripts/Plug.java": MOD["data/scripts/Plug.java"].replace("public class", "public final class")})  # opened in the copy
        self.rename()
        _jar(self.root / "run.jar", RUN, self.core / "starfarer.api.jar")
        classpath = os.pathsep.join(map(str, (self.out / "jars/m.jar", self.core / "starfarer.api.jar", self.root / "run.jar")))
        done = subprocess.run([str(find_jdk().java), "-cp", classpath, "Run", PLUGIN_CLASS], capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(done.stdout.split(), [*(f"{OLD}{tail}={NEW}{tail}" for tail in TAILS), f"Short={NEW}"], done.stderr)

    def test_a_save_is_accepted_only_where_every_mention_goes_through_a_registered_name(self) -> None:
        good = ('<data.scripts.Old z="1"></data.scripts.Old><x cl="data.scripts.Old$Part"/><data.scripts.Old_-Part/><data.scripts.Older z="2"/>'
                '<a cl="data.scripts.Old-array-array"/><s enum-type="data.scripts.Old$Part"/><o defined-in=\'data.scripts.Old\'/><Short/>'
                '<r z="3" resolves-to="data.scripts.Old$1"/><y cl="data.scripts.Old$Hidden"/>'
                "<data.scripts.Old__x/><t>data.scripts.Older, my.data.scripts.Old and Old</t>")
        result = self.rename(saves=[self.save(good)])
        self.assertEqual(result["saves"][0]["renamed_classes_in_it"], {OLD: 3, OLD + "$1": 1, OLD + "$Hidden": 1, OLD + "$Part": 3})
        self.out = self.root / "made" / "second"
        texts = ("data.scripts.Old", "key:data.scripts.Old$Part", "$data.scripts.Old", "$data.scripts.Old_storage_key", "data.scripts.Old_state",
                 "mymod_data.scripts.Old", "a/data.scripts.Old", "[Ldata.scripts.Old;", "data/scripts/Old.class", "x data.scripts.Old.")
        for body, pattern in (*((f"<st>{text}</st>", "as text") for text in texts), ('<x name="data.scripts.Old"/>', "as text"),
                              ('<x cl="data.scripts.Old$Gone"/>', "do not have"), ("<data.scripts.Old_-Gone/>", "do not have"),
                              ('<x cl="[Ldata.scripts.Old;"/>', "no alias covers"), ("<Old/>", "without its package"), ('<x cl="Old"/>', "without its package")):
            with self.subTest(body):
                self.refused(pattern, saves=[self.save("<data.scripts.Old/>" + body)])

    def test_a_compressed_save_is_read(self) -> None:
        folder = self.save("<data.scripts.Old/><st>data.scripts.Old</st>")
        (folder / "campaign.xml").write_bytes(zstd.compress((folder / "campaign.xml").read_bytes()))
        self.refused("as text", saves=[folder])

    def test_a_class_name_with_underscores_is_read_in_a_tag(self) -> None:
        self.make({**MOD, "data/scripts/a_b.java": "package data.scripts;\npublic class a_b { static class c_d {} }\n"})
        pairs = {"data.scripts.a_b": "data.scripts.z"}
        saved = rename_classes(self.mod, self.out, self.core, pairs, saves=[self.save('<data.scripts.a__b/><x cl="data.scripts.a_b"/>')])
        self.assertEqual(saved["saves"][0]["renamed_classes_in_it"], {"data.scripts.a_b": 2})
        again = rename_classes(self.mod, self.root / "b", self.core, pairs, saves=[self.save("<data.scripts.a__b_-c__d/>")])
        self.assertEqual(again["saves"][0]["renamed_classes_in_it"], {"data.scripts.a_b$c_d": 1})

    def test_a_jar_outside_the_mod_is_never_touched(self) -> None:
        other = self.root / "other" / "lib.jar"
        _jar(other, MOD, self.core / "starfarer.api.jar")
        before = other.read_bytes()
        # The game joins an entry to the mod folder, so "/tmp/lib.jar" (Linux) names a file inside the mod, "C:/lib.jar" does not (RC8-99).
        absolute = "a jar that is not there" if other.as_posix().startswith("/") else "a jar outside its own folder"
        for named, refusal in (("../../other/lib.jar", "a jar outside its own folder"), ("../other/lib.jar", "a jar outside its own folder"),
                               (other.as_posix(), absolute)):
            _write(self.mod / "mod_info.json", json.dumps({"id": "m", "jars": [named], "modPlugin": "data.scripts.Plug"}))
            with self.subTest(named):
                self.refused(refusal)
                self.assertEqual(other.read_bytes(), before)

    def test_a_missing_or_undeclared_jar_is_refused_and_a_stray_one_never_used(self) -> None:
        (self.mod / "jars/m.jar").rename(self.mod / "backup.jar")
        self.refused("a jar that is not there")
        _write(self.mod / "mod_info.json", '{"id": "m"}')
        self.refused("declares no jar")

    def test_a_class_in_two_jars_or_a_jar_holding_an_entry_twice_is_refused(self) -> None:
        _write(self.mod / "mod_info.json", INFO.replace('["jars/m.jar"]', '["jars/m.jar", "jars/n.jar"]'))
        (self.mod / "jars/n.jar").write_bytes((self.mod / "jars/m.jar").read_bytes())
        self.refused("in 2 of")
        _write(self.mod / "mod_info.json", INFO)
        with warnings.catch_warnings(), zipfile.ZipFile(self.mod / "jars/m.jar", "a") as jar:
            warnings.simplefilter("ignore")
            jar.writestr("data/scripts/Old.class", b"x")
        self.refused("an entry twice")

    def test_a_backslash_in_an_entry_name_is_refused(self) -> None:
        path = self.mod / "jars/m.jar"
        with zipfile.ZipFile(path, "a") as jar:
            jar.writestr("data/scripts/Zed.class", b"x")
        path.write_bytes(path.read_bytes().replace(b"data/scripts/Zed.class", b"data\\scripts\\Zed.class"))
        self.refused("a backslash")

    def test_a_link_inside_the_mod_is_refused(self) -> None:
        (self.root / "elsewhere").mkdir()
        link_dir(self.root / "elsewhere", self.mod / "linked")
        with self.assertRaisesRegex(RenameError, "is a link"):
            self.rename()

    def test_the_mods_own_loose_script_counts_as_taking_the_new_name(self) -> None:
        _write(self.mod / "data/scripts/New.java", "package data.scripts;\npublic class New {}\n")
        self.refused("already exists in the mod")

    def test_loose_scripts_of_a_provider_count(self) -> None:
        mods = self.root / "mods"
        _write(mods / "dep/mod_info.json", '{"id": "dep"}')
        _write(mods / "dep/data/scripts/Old.java", "package data.scripts;\npublic class Old {}\n")
        self.assertEqual(self.rename(providers=[mods])["old_class_also_in"], ["dep"])
        _write(mods / "dep/data/scripts/New.java", "package data.scripts;\npublic class New {}\n")
        self.out = self.root / "made" / "second"
        self.refused("dep already has", providers=[mods])

    def test_a_data_file_naming_the_class_as_a_path_is_refused(self) -> None:
        _write(self.mod / "data/config/x.json", '{"a": "data/scripts/Old"}')
        self.refused("as a path")

    def test_a_package_alias_is_refused(self) -> None:
        api = {**API, "com/thoughtworks/xstream/XStream.java": "package com.thoughtworks.xstream;\npublic class XStream { public void aliasPackage(String a, String b) {} }\n"}
        _jar(self.root / "api2.jar", api)
        _jar(self.mod / "jars/m.jar", {**MOD, "data/scripts/Plug.java": "package data.scripts;\npublic class Plug extends com.fs.starfarer.api.BaseModPlugin {\n"
                                       '  public void configureXStream(com.thoughtworks.xstream.XStream x) { x.aliasPackage("d", "data.scripts"); }\n}\n'}, self.root / "api2.jar")
        self.refused("package alias")

    def test_an_unreadable_core_is_refused(self) -> None:
        (self.core / "starfarer.api.jar").write_bytes(b"not a jar")
        self.refused("cannot be read")

    def test_the_proof_fails_when_a_class_still_names_the_old_one_or_another_file_changed(self) -> None:
        with mock.patch.object(rename, "rewrite_class", lambda data, *_: data):
            self.refused("still names data.scripts.Old")
        real = rename._set_plugin

        def meddle(copy: Path, *rest) -> None:
            real(copy, *rest)
            _write(copy / "stray.txt", "x")

        with mock.patch.object(rename, "_set_plugin", meddle):
            self.refused("exactly where it was written: stray.txt")

    def test_two_renamed_mods_do_not_share_a_plugin_name(self) -> None:
        self.assertNotEqual(plugin_class("a mod"), plugin_class("a-mod"))
        self.assertRegex(plugin_class("../x; class"), r"\Abfgene\.renamed_\w+\.RenamedClassesPlugin\Z")

    def test_files_in_a_jar_that_name_the_class_are_refused_and_its_sources_listed(self) -> None:
        for name, pattern in (("META-INF/services/x.Y", "names a renamed class"), ("META-INF/versions/9/data/scripts/Old.class", "multi-release")):
            self.make(MOD)
            with zipfile.ZipFile(self.mod / "jars/m.jar", "a") as jar:
                jar.writestr(name, "data.scripts.Old\n" if "services" in name else _read(self.mod / "jars/m.jar")["data/scripts/Old.class"])
            with self.subTest(name):
                self.refused(pattern)
        self.make(MOD)
        with zipfile.ZipFile(self.mod / "jars/m.jar", "a") as jar:
            jar.writestr("data/scripts/Old.java", MOD["data/scripts/Old.java"] + "// data.scripts.Old\n")
        self.assertIn("jars/m.jar!data/scripts/Old.java", self.rename()["mentions_left"])

    def test_a_provider_with_the_new_name_is_refused_and_one_with_the_old_is_named(self) -> None:
        mods = self.root / "mods"
        for folder, name in (("dep", "Old"), ("dep", "New")):
            _jar(mods / folder / "jars/d.jar", {f"data/scripts/{name}.java": f"package data.scripts;\npublic class {name} {{}}\n"})
            _write(mods / folder / "mod_info.json", '{"id": "dep", "jars": ["jars/d.jar"]}')
            if name == "Old":
                self.assertEqual(self.rename(providers=[mods])["old_class_also_in"], ["dep"])
                self.out = self.root / "made" / "second"
        self.refused("dep already has data.scripts.New", providers=[mods])

    def test_a_games_loose_script_counts_as_the_games(self) -> None:
        for name, pattern in (("New", "already exists"), ("Old", "the game itself has")):
            core = self.root / f"g{name}" / "starsector-core"
            _jar(core / "starfarer.api.jar", API)
            _write(core / f"data/scripts/{name}.java", f"package data.scripts;\npublic class {name} {{}}\n")
            with self.subTest(name), self.assertRaisesRegex(RenameError, pattern):
                rename_classes(self.mod, self.out, core, {OLD: NEW})

    def test_changed_texts_and_parts_of_the_name_are_listed(self) -> None:
        self.make({**MOD, "data/scripts/Parts.java": 'package data.scripts;\npublic class Parts { String a = "data.scripts.", b = "Old", c = "$data.scripts.Old_key"; }\n'})
        result = self.rename()
        self.assertEqual(result["may_build_a_name"], ["data/scripts/Parts.class: '$data.scripts.Old_key'", "data/scripts/Parts.class: 'Old'",
                                                      "data/scripts/Parts.class: 'data.scripts.'"])
        self.assertEqual(result["literals_changed"], [f"data/scripts/User.class: '{OLD}$Part'", f"data/scripts/User.class: '{OLD}'"])

    def test_a_plugin_that_is_not_a_class_name_is_refused(self) -> None:
        for named in ("", "a.B { } class x", 3):
            _write(self.mod / "mod_info.json", json.dumps({"id": "m", "jars": ["jars/m.jar"], "modPlugin": named}))
            with self.subTest(named):
                self.refused("is not a class name")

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
        for text in ("data/scripts/Old.class", "x data.scripts.Old$Part y", "data.scripts.Old$Part is broken", "[Ldata.scripts.Old;"):
            self.make({**MOD, "data/scripts/Text.java": f'package data.scripts;\npublic class Text {{ String s = "{text}"; }}\n'})
            self.refused("inside a longer text")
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
        self.assertIn("still name the old class (not changed; fix any the mod's code reads): notes.txt", out.getvalue())
        self.assertIn("holds NONE of the renamed classes", out.getvalue())
        self.assertIn("name a new folder", err.getvalue())


if __name__ == "__main__":
    unittest.main()

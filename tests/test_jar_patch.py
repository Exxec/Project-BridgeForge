"""`patch-jar-class`: recompile a few edited classes and swap them into a jar (2026-09-30)."""
from __future__ import annotations

import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode.jar_patch import patch_jar_classes
from tests.support import javac_path, resolved_temp_dir

ORIGINAL = (
    "package data.hullmods;\n"
    "public class Gantry {\n"
    "    private float check = 0f;\n"
    "    public Object anchor(java.util.Map<String, Object> m) { return m.get(\"a\").toString(); }\n"
    "    public float tick() { check += 1f; return check; }\n"
    "}\n"
)
GUARDED = ORIGINAL.replace('return m.get("a").toString();', 'Object a = m.get("a"); return a == null ? null : a.toString();')
PER_SHIP = ORIGINAL.replace("    private float check = 0f;\n", "").replace("check += 1f; return check;", "return 1f;")


class JarPatchTests(unittest.TestCase):
    """Real javac; skipped cleanly when no JDK is on PATH."""

    def setUp(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac on PATH")
        self.javac = javac

    def _workspace(self, root: Path) -> Path:
        ws = root / "In operation" / "Mod"
        (ws / "working" / "jars").mkdir(parents=True)
        (ws / "working" / "mod_info.json").write_text('{"id":"mod","name":"Mod","version":"1","gameVersion":"0.98a-RC8","jars":["jars/mod.jar"]}', encoding="utf-8")
        src = root / "orig" / "data" / "hullmods"
        src.mkdir(parents=True)
        (src / "Gantry.java").write_text(ORIGINAL, encoding="utf-8")
        classes = root / "orig-classes"
        done = subprocess.run([self.javac, "-encoding", "UTF-8", "--release", "17", "-d", str(classes), str(src / "Gantry.java")], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
            archive.write(classes / "data" / "hullmods" / "Gantry.class", "data/hullmods/Gantry.class")
            archive.writestr("README.txt", "kept")
        (ws / "working" / "src" / "data" / "hullmods").mkdir(parents=True)
        (ws / "working" / "src" / "data" / "hullmods" / "Gantry.java").write_text(ORIGINAL, encoding="utf-8")
        return ws

    def test_a_null_guard_passes_and_installs_with_backups(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            edited = root / "edit" / "Gantry.java"
            edited.parent.mkdir()
            edited.write_text(GUARDED, encoding="utf-8")
            result = patch_jar_classes(ws, "jars/mod.jar", [edited], source_root="src", install=True)
            jar_names = zipfile.ZipFile(ws / "working" / "jars" / "mod.jar").namelist()
            source_now = (ws / "working" / "src" / "data" / "hullmods" / "Gantry.java").read_text(encoding="utf-8")
            backup = Path(result["backup_jar"]).is_file()
        self.assertEqual(result["status"], "PASS", result)
        entry = result["classes"][0]
        self.assertEqual(entry["calls_changed"], {})
        self.assertEqual(entry["null_checks"][1] - entry["null_checks"][0], 1)
        self.assertTrue(result["installed"] and backup)
        self.assertIn("README.txt", jar_names)  # other entries kept
        self.assertIn("a == null", source_now)  # the edited source copied into the source tree

    def _shipped_as(self, root: Path, text: str) -> Path:
        """A workspace whose jar was built from ORIGINAL with `text` in place of "a"."""
        with mock.patch(f"{__name__}.ORIGINAL", ORIGINAL.replace('m.get("a")', f'm.get("{text}")')):
            return self._workspace(root)

    def _rebuilt(self, root: Path, ws: Path, text: str, **options) -> dict:
        edited = root / "edit" / "Gantry.java"
        edited.parent.mkdir(exist_ok=True)
        edited.write_text(ORIGINAL.replace('m.get("a")', f'm.get("{text}")'), encoding="utf-8")
        return patch_jar_classes(ws, "jars/mod.jar", [edited], **options)

    def test_a_source_that_would_undo_a_translation_is_refused(self) -> None:
        # 104.74: Mirfak's src/ is Chinese, its jar the English translation; a rebuild of one class put the Chinese back.
        with resolved_temp_dir() as root:
            ws = self._shipped_as(root, "Gantry crane")
            undone = self._rebuilt(root, ws, "\u9f99\u95e8\u540a", install=True)
            named = self._rebuilt(root, ws, "\u9f99\u95e8\u540a", allow_untranslated=["data/hullmods/Gantry"])
            reworded = self._rebuilt(root, ws, "Gantry")
        self.assertEqual((undone["status"], undone["installed"]), ("REFUSED", False))
        self.assertIn("it would undo a translation", undone["refusals"][0])
        self.assertEqual((undone["classes"][0]["text_lost"], undone["classes"][0]["text_added"]), (["Gantry crane"], ["\u9f99\u95e8\u540a"]))
        self.assertEqual((named["status"], reworded["status"]), ("PASS", "PASS"))

    def test_an_authors_own_edit_of_a_chinese_text_passes(self) -> None:
        with resolved_temp_dir() as root:
            result = self._rebuilt(root, self._shipped_as(root, "\u9f99\u95e8"), "\u9f99\u95e8\u540a")
        self.assertEqual(result["status"], "PASS", result)

    def test_what_is_and_what_is_not_an_undone_translation(self) -> None:
        # The cases of PR 496's review: each is (texts of the jar's nest, texts of the rebuild's).
        from bridgeforge.bytecode import jar_texts

        def undone(old: list[str], new: list[str]) -> bool:
            with mock.patch.object(jar_texts, "_class_string_constants", lambda data, _lone: dict(enumerate(data))):
                return bool(jar_texts._undone_translation("p/A", [old], [new]))  # type: ignore[list-item]

        for why, old, new, expected in (
                ("a word, in a class without other Chinese text", ["Gantry"], ["\u9f99\u95e8"], True),
                ("a sentence, in a class that is partly Chinese", ["\u6218", "Gantry crane"], ["\u6218", "\u9f99\u95e8"], True),
                ("the original stood in brackets", ["Gantry crane (\u9f99\u95e8)", "Gantry crane"], ["\u9f99\u95e8"], True),
                ("kana", ["Gantry"], ["\u30ac\u30f3"], True), ("Cyrillic", ["Gantry"], ["\u043a\u0440\u0430\u043d"], True),
                ("an author's edit beside a changed id", ["\u9f99\u95e8", "hm_old"], ["\u9f99\u95e8\u540a", "hm_new"], False),
                ("the same text put together another way", ["\u4f24\u5bb3 ", " su"], ["\u4f24\u5bb3 \x01 su"], False),
                ("an English text reworded", ["Gantry crane"], ["Crane"], False)):
            with self.subTest(why):
                self.assertIs(undone(old, new), expected)

    def test_half_a_surrogate_pair_does_not_hide_an_undone_translation(self) -> None:
        # A regular expression over surrogates, `[\\ud800-\\udbff]`, turned the comparison of its whole class off (review of 104.74's follow-up).
        half = '").toString() + m.get("[\\ud800-\\udbff]'
        with resolved_temp_dir() as root:
            ws = self._shipped_as(root, "Gantry crane" + half)
            same, undone = (self._rebuilt(root, ws, text + half) for text in ("Gantry crane", "\u9f99\u95e8\u540a"))
        self.assertEqual((same["status"], undone["status"]), ("PASS", "REFUSED"))
        self.assertEqual(undone["classes"][0]["text_lost"], ["Gantry crane"])

    def test_a_translation_in_a_nested_class_the_rebuild_no_longer_makes_counts(self) -> None:
        from bridgeforge.bytecode import jar_texts
        old, new = {"p/A$1.class": ["Gantry crane"], "p/A.class": [], "p/B.class": ["Other text"]}, {"p/A.class": ["\u9f99\u95e8"]}
        with mock.patch.object(jar_texts, "_class_string_constants", lambda data, _lone: dict(enumerate(data))):
            self.assertEqual(len(jar_texts.undone_translations(old, new)), 1)  # type: ignore[arg-type]
            self.assertEqual(jar_texts.undone_translations({"p/B.class": ["Other text"]}, new), [])  # type: ignore[arg-type,dict-item]

    def test_the_command_fails_and_shows_both_texts_of_an_undone_translation(self) -> None:
        import contextlib
        import io

        from bridgeforge import cli
        with resolved_temp_dir() as root:
            ws = self._shipped_as(root, "Gantry crane")
            self._rebuilt(root, ws, "\u9f99\u95e8\u540a")  # leaves the source to give the command
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                code = cli.main(["patch-jar-class", str(ws), str(root / "edit" / "Gantry.java"), "--jar", "jars/mod.jar", "--install"])
        self.assertEqual(code, 1)
        self.assertRegex(shown.getvalue(), r"REFUSED: jars/mod.jar\n[\s\S]*  refused: .*'\u9f99\u95e8\u540a'.*'Gantry crane'")

    def test_the_methods_whose_code_changed_are_named(self) -> None:
        import contextlib
        import io

        from bridgeforge import cli
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            same = self._rebuilt(root, ws, "a")
            result = self._rebuilt(root, ws, "b")
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                code = cli.main(["patch-jar-class", str(ws), str(root / "edit" / "Gantry.java"), "--jar", "jars/mod.jar"])
        self.assertNotIn("code_changed", same["classes"][0])
        self.assertEqual([member.partition(":")[0] for member in result["classes"][0]["code_changed"]], ["anchor"])
        self.assertEqual(code, 0)
        self.assertRegex(shown.getvalue(), r"code differs in: anchor\S*\n    text the jar has and the source lacks: 'a'\n    text only the source has: 'b'")

    def test_a_source_this_command_built_is_not_reported_as_unbuilt(self) -> None:
        # 104.61 d: Stinger Shipyards' two sources, edited in place or copied in from an edit folder.
        from bridgeforge.bytecode.src_to_jar import unbuilt_sources

        for in_place in (True, False):
            with self.subTest(in_place=in_place), resolved_temp_dir() as root:
                ws = self._workspace(root)
                source = ws / "working" / "src" / "data" / "hullmods" / "Gantry.java"
                source.with_name("Gantry.java.pre-bf-fix-x.bak").write_text(ORIGINAL, encoding="utf-8")
                edited = source if in_place else root / "edit" / "Gantry.java"
                edited.parent.mkdir(exist_ok=True)
                source.write_text(GUARDED, encoding="utf-8")
                edited.write_text(GUARDED, encoding="utf-8")
                before = unbuilt_sources(ws / "working")
                patch_jar_classes(ws, "jars/mod.jar", [edited], source_root="src")
                dry = unbuilt_sources(ws / "working")
                patch_jar_classes(ws, "jars/mod.jar", [edited], source_root="src", install=True)
                self.assertEqual((before, dry, unbuilt_sources(ws / "working")), (["src/data/hullmods/Gantry.java"],) * 2 + ([],))
                source.write_text(GUARDED + "// more\n", encoding="utf-8")
                self.assertEqual(unbuilt_sources(ws / "working"), ["src/data/hullmods/Gantry.java"])

    def test_a_later_edit_of_the_class_alone_still_stops_a_rebuild(self) -> None:
        # Review of PR 408: a source in the ledger was taken as built last, so a rebuild undid a translation made in the jar afterwards.
        import shutil

        from bridgeforge.bytecode.java_toolchain import find_jdk
        from bridgeforge.bytecode.src_to_jar import _lost_changes

        def _patched_apart(ws: Path, jar: str, _rel: str) -> bool:
            return bool(_lost_changes(ws / "working", jar, ws / "original" / "Mod" / jar, {"data/hullmods/Gantry.class": b"the next build"}, find_jdk(None).javap, set()))

        with resolved_temp_dir() as root:
            ws, rel = self._workspace(root), "src/data/hullmods/Gantry.java"
            shutil.copytree(ws / "working", ws / "original" / "Mod")
            (ws / "working" / rel).write_text(GUARDED, encoding="utf-8")
            patch_jar_classes(ws, "jars/mod.jar", [ws / "working" / rel], source_root="src", install=True)
            built = _patched_apart(ws, "jars/mod.jar", rel)
            for copy in (ws / "original" / "Mod", ws / "working"):  # a second jar with the same class, which nobody touched
                shutil.copy2(ws / "original" / "Mod" / "jars" / "mod.jar", copy / "jars" / "two.jar")
            self.assertFalse(_patched_apart(ws, "jars/two.jar", rel))
            shutil.copy2(ws / "original" / "Mod" / "jars" / "mod.jar", ws / "working" / "jars" / "mod.jar")
            self.assertEqual((built, _patched_apart(ws, "jars/mod.jar", rel)), (False, True))
            (ws / "working" / "reports" / "src-to-jar.json").write_text("[]", encoding="utf-8")  # malformed: as if nothing was built
            self.assertFalse(_patched_apart(ws, "jars/mod.jar", rel))

    def test_a_removed_field_is_refused_unless_allowed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            edited = root / "edit" / "Gantry.java"
            edited.parent.mkdir()
            edited.write_text(PER_SHIP, encoding="utf-8")
            refused = patch_jar_classes(ws, "jars/mod.jar", [edited], install=True)
            allowed = patch_jar_classes(ws, "jars/mod.jar", [edited], allow_removed=["check"])
        self.assertEqual(refused["status"], "REFUSED")
        self.assertFalse(refused["installed"])
        self.assertEqual(allowed["status"], "PASS", allowed)

    def test_a_new_nested_class_may_not_use_what_the_script_sandbox_refuses(self) -> None:
        nested = GUARDED.rstrip().removesuffix("}") + "    static class In { Object o = new java.io.File(\"x\"); }\n}\n"
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            edited = root / "Gantry.java"
            edited.write_text(nested, encoding="utf-8")
            result = patch_jar_classes(ws, "jars/mod.jar", [edited], provider_roots=[], install=True)
        self.assertEqual((result["status"], result["installed"]), ("REFUSED", False))
        self.assertTrue(any("Gantry$In" in text and "java/io/File" in text for text in result["refusals"]), result["refusals"])

    def test_intellij_null_instrumentation_may_disappear(self) -> None:
        # Exotica 2.1.1-RC3 (2026-10-26): IntelliJ adds $$$reportNull$$$0 for @NotNull; javac does not.
        instrumented = ORIGINAL.replace("public class Gantry {\n", "public class Gantry {\n"
                                        "    private static void $$$reportNull$$$0(int i) { throw new IllegalArgumentException(); }\n")
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            (root / "orig" / "data" / "hullmods" / "Gantry.java").write_text(instrumented, encoding="utf-8")
            done = subprocess.run([self.javac, "-encoding", "UTF-8", "--release", "17", "-d", str(root / "inst"), str(root / "orig" / "data" / "hullmods" / "Gantry.java")],
                                  capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
                archive.write(root / "inst" / "data" / "hullmods" / "Gantry.class", "data/hullmods/Gantry.class")
            edited = root / "edit" / "Gantry.java"
            edited.parent.mkdir()
            edited.write_text(GUARDED, encoding="utf-8")
            result = patch_jar_classes(ws, "jars/mod.jar", [edited])
        self.assertEqual(result["status"], "PASS", result)

    def test_a_changed_superclass_is_refused(self) -> None:
        # EPTA-20261013: another mod's data/hullmods/BaseHullMod on the classpath won over `import ...combat.*`.
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            edited = root / "edit" / "Gantry.java"
            edited.parent.mkdir()
            edited.write_text(ORIGINAL.replace("public class Gantry {", "public class Gantry extends java.util.ArrayList<Object> {"), encoding="utf-8")
            refused = patch_jar_classes(ws, "jars/mod.jar", [edited], install=True)
        self.assertEqual(refused["status"], "REFUSED")
        self.assertTrue(any("class header changed" in r for r in refused["refusals"]), refused["refusals"])
        self.assertFalse(refused["installed"])


if __name__ == "__main__":
    unittest.main()


class JarPacketsTests(JarPatchTests):
    """`jar-packets`: source lookup and the faithful check for jar-only packets."""

    def _packet(self, ws: Path, entry: str) -> None:
        import json
        packets = ws / "reports" / "escalations"
        packets.mkdir(parents=True)
        (packets / "hullmod-instance-state--1.json").write_text(json.dumps(
            {"id": "hullmod-instance-state--1", "finding": "hullmod-instance-state", "kind": "agent", "allowed_files": [entry]}), encoding="utf-8")

    def test_matching_source_is_faithful_and_copied_to_edit(self) -> None:
        from bridgeforge.bytecode.jar_patch import prepare_jar_packets
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._packet(ws, "jars/mod.jar!data/hullmods/Gantry.class")
            row = prepare_jar_packets(ws)["packets"][0]
            copied = Path(row["edit"]).is_file()
        self.assertEqual(row["state"], "FAITHFUL", row)
        self.assertTrue(copied)
        self.assertIn("--install", row["next"])

    def test_a_source_that_is_not_what_shipped_differs(self) -> None:
        from bridgeforge.bytecode.jar_patch import prepare_jar_packets
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            (ws / "working" / "src" / "data" / "hullmods" / "Gantry.java").write_text(PER_SHIP, encoding="utf-8")
            self._packet(ws, "jars/mod.jar!data/hullmods/Gantry.class")
            row = prepare_jar_packets(ws)["packets"][0]
        self.assertEqual(row["state"], "SOURCE_DIFFERS", row)

    def test_no_source_says_so(self) -> None:
        from bridgeforge.bytecode.jar_patch import prepare_jar_packets
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._packet(ws, "jars/mod.jar!data/hullmods/Missing.class")
            row = prepare_jar_packets(ws)["packets"][0]
        self.assertEqual(row["state"], "NO_SOURCE")


class RelinkAndDecompilerTests(unittest.TestCase):
    def test_a_return_type_change_alone_is_a_relink(self) -> None:
        from bridgeforge.bytecode.jar_patch import _only_return_type_relinks
        # Too Much Information (2026-09-30): RC8's TooltipMakerAPI.beginTable returns UIPanelAPI, the jar expects void.
        self.assertEqual(_only_return_type_relinks({"T.beginTable:(F)V": -2, "T.beginTable:(F)LUIPanelAPI;": 2}),
                         ["T.beginTable:(F)V -> LUIPanelAPI;"])
        self.assertEqual(_only_return_type_relinks({"T.a:(F)V": -1, "T.b:(F)V": 1}), [])
        self.assertEqual(_only_return_type_relinks({"T.a:(F)V": -1}), [])

    def test_decompiler_is_found_beside_the_queue(self) -> None:
        from bridgeforge.bytecode.jar_patch import find_decompiler
        with resolved_temp_dir() as root:
            (root / "_tools").mkdir()
            (root / "_tools" / "vineflower-1.12.0.jar").write_bytes(b"")
            found = find_decompiler(root / "Mod")
        self.assertEqual(found.name, "vineflower-1.12.0.jar")


class NestCallTests(unittest.TestCase):
    def test_calls_inside_the_class_nest_are_separated(self) -> None:
        from bridgeforge.bytecode.jar_patch import _in_nest
        # VayraGhostShip (2026-09-30): an old javac's access$000 bridge vs a Java 17 direct nestmate call.
        entry = "data/scripts/hullmods/VayraGhostShip.class"
        self.assertTrue(_in_nest("data/scripts/hullmods/VayraGhostShip$NanobotData.access$000:(I)V", entry))
        self.assertTrue(_in_nest("init:(Lcom/fs/starfarer/api/combat/ShipAPI;)V", entry))
        self.assertFalse(_in_nest("com/fs/starfarer/api/ui/TooltipMakerAPI.beginTable:(F)V", entry))

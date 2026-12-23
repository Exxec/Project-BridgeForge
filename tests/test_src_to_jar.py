"""`src-to-jar` and the `jar-source-not-rebuilt` check (ROADMAP-3 item 92.25, 2026-11-16): agent fixes to a jar mod's
src/ never reached the jar the game loads (Navarchy of Tania: 8 fixes; Eridani Combine: 1)."""
from __future__ import annotations

import hashlib
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode.jar_patch import non_ascii_constants
from bridgeforge.bytecode.src_to_jar import (SrcToJarError, _javap_text, _proven_encoding, changed_sources, layout_free_javap, read_ledger,
                                             src_to_jar, unbuilt_sources)
from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir

ORIGINAL = "package data.scripts;\npublic class Spawner {\n    public int count() { return 1; }\n}\n"
FIXED = ORIGINAL.replace("return 1;", "return 2;")
OTHER = ORIGINAL.replace("return 1;", "return 7;")  # what a jar built from different source holds
CLASS = "data/scripts/Spawner.class"


class SrcToJarTests(unittest.TestCase):
    """Real javac; skipped cleanly when no JDK is on PATH."""

    def setUp(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac on PATH")
        self.javac = javac

    def _compile(self, root: Path, text: str, release: str) -> bytes:
        src = root / f"build-{release}-{hashlib.md5(text.encode()).hexdigest()[:6]}"
        (src / "data" / "scripts").mkdir(parents=True)
        (src / "data" / "scripts" / "Spawner.java").write_text(text, encoding="utf-8")
        done = subprocess.run([self.javac, "--release", release, "-nowarn", "-encoding", "UTF-8", "-d", str(src / "out"), str(src / "data" / "scripts" / "Spawner.java")],
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return (src / "out" / CLASS).read_bytes()

    def _workspace(self, root: Path, *, shipped_from: str | None = None, release: str = "17", original: str = ORIGINAL) -> Path:
        ws = root / "In operation" / "Mod"
        info = '{"id":"mod","name":"Mod","version":"1","gameVersion":"0.98a-RC8","jars":["jars/mod.jar"]}'
        for base in (ws / "original" / "extracted" / "Mod", ws / "working"):
            (base / "src" / "data" / "scripts").mkdir(parents=True)
            (base / "jars").mkdir()
            (base / "mod_info.json").write_text(info, encoding="utf-8")
            (base / "src" / "data" / "scripts" / "Spawner.java").write_text(original, encoding="utf-8")
        with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
            archive.writestr(CLASS, self._compile(root, shipped_from or original, release))
            archive.writestr("README.txt", "kept")
        (root / "core").mkdir(exist_ok=True)
        return ws

    def _agent_edit(self, ws: Path, original: str = ORIGINAL, fixed: str = FIXED) -> None:
        source = ws / "working" / "src" / "data" / "scripts" / "Spawner.java"
        source.with_name("Spawner.java.pre-bf-escalation-x--1.bak").write_text(original, encoding="utf-8")
        source.write_text(fixed, encoding="utf-8")

    def _jar_class(self, ws: Path) -> bytes:
        with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar") as archive:
            return archive.read(CLASS)

    def test_a_jar_entry_cannot_write_outside_the_proofs_folder(self) -> None:
        """ROADMAP-3 93.48: `prove_authoritative` wrote each shipped inner class to `<scratch>/shipped/<entry name>` and checked
        only that `<scratch>/ref/<entry name>` existed. Both climb out by the same number of `..`.
        - With `/` separators javac refuses the jar ("cannot access data.scripts"), so the proof stopped first.
        - Stored with backslashes, the entry is a plain file name to javac, which compiled, while Python's zipfile on Windows
          reads it as `data/scripts/Spawner$/../../../../../../victim.class`: it overwrote a file outside the scratch folder
          (2026-11-17)."""
        from bridgeforge.bytecode import src_to_jar as module

        class FixedScratch:
            def __init__(self, path: Path) -> None:
                self.path = path

            def __enter__(self) -> str:
                self.path.mkdir(parents=True)
                return str(self.path)

            def __exit__(self, *_exc) -> bool:
                return False

        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            victim = root / "victim.class"
            victim.write_bytes(b"untouched")
            # <root>/scratch/proof/shipped/data/scripts/Spawner$ is six folders below <root>. ZipInfo turns "\" into "/" when
            # it is created, so the raw name is set afterwards.
            hostile = zipfile.ZipInfo("placeholder")
            hostile.filename = "data/scripts/Spawner$" + "\\.." * 6 + "\\victim.class"
            with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "a") as archive:
                archive.writestr(hostile, b"hostile bytes")
            with mock.patch.object(module.tempfile, "TemporaryDirectory", return_value=FixedScratch(root / "scratch" / "proof")):
                module.prove_authoritative(ws, "jars/mod.jar", ["data/scripts/Spawner.java"], reference_core=root / "core",
                                           jdk=Path(self.javac).resolve().parent.parent)
            self.assertEqual(victim.read_bytes(), b"untouched")

    def test_the_proof_writes_nothing_outside_its_folder_even_past_the_name_filter(self) -> None:
        """The second guard of 93.48, on its own: a name the filter let through still may not leave the scratch folder."""
        from bridgeforge.bytecode import src_to_jar as module

        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            victim = root / "victim.class"
            victim.write_bytes(b"untouched")
            real = module._class_entries(ws / "working" / "jars" / "mod.jar", "data/scripts/Spawner")
            hostile = "data/scripts/Spawner$/" + "../" * 12 + victim.relative_to(victim.anchor).as_posix()
            with mock.patch.object(module, "_class_entries", return_value={**real, hostile: b"hostile bytes"}), \
                    mock.patch.object(module, "_javap_text", return_value="same"), \
                    mock.patch.object(Path, "is_file", lambda path: True):
                problems = module.prove_authoritative(ws, "jars/mod.jar", ["data/scripts/Spawner.java"],
                                                      reference_core=root / "core", jdk=Path(self.javac).resolve().parent.parent)
            self.assertEqual(victim.read_bytes(), b"untouched")
        self.assertTrue(any("points outside the proof's folder" in problem for problem in problems), problems)

    def test_only_plain_class_entries_are_read_for_the_proof(self) -> None:
        from bridgeforge.bytecode.src_to_jar import _class_entries

        with resolved_temp_dir() as root:
            jar = root / "mod.jar"
            with zipfile.ZipFile(jar, "w") as archive:
                for name in ["data/scripts/Spawner.class", "data/scripts/Spawner$1.class",
                             "data/scripts/Spawner$/../../x.class", "data/scripts/Spawner$-J-x.class"]:
                    archive.writestr(name, b"\xca\xfe\xba\xbe")
            self.assertEqual(sorted(_class_entries(jar, "data/scripts/Spawner")),
                             ["data/scripts/Spawner$1.class", "data/scripts/Spawner.class"])

    def test_an_agent_edit_is_flagged_then_built_into_the_jar(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._agent_edit(ws)
            flagged = [f.id for f in scan_mod(ws / "working").findings]
            self.assertEqual(changed_sources(ws), ["data/scripts/Spawner.java"])
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", apply=True)
            after = [f.id for f in scan_mod(ws / "working").findings]
            fixed_class = self._compile(root, FIXED, "17")
            jar_class = self._jar_class(ws)
            ledger = read_ledger(ws / "working")
            readme = zipfile.ZipFile(ws / "working" / "jars" / "mod.jar").read("README.txt")
            backup = Path(result["backup_jar"]).is_file()
        self.assertIn("jar-source-not-rebuilt", flagged)
        self.assertEqual(result["status"], "PASS", result)
        self.assertTrue(result["installed"] and backup)
        self.assertEqual(jar_class, fixed_class)  # the jar now runs the fixed source
        self.assertEqual(readme, b"kept")
        self.assertIn("src/data/scripts/Spawner.java", ledger)
        self.assertNotIn("jar-source-not-rebuilt", after)
        self.assertEqual(unbuilt_sources(ws / "working"), [])

    def test_a_jar_not_built_from_src_is_refused_and_left_alone(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, shipped_from=OTHER)
            self._agent_edit(ws)
            before = self._jar_class(ws)
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", apply=True)
            after = self._jar_class(ws)
        self.assertEqual(result["status"], "REFUSED")
        self.assertIn("does not reproduce the jar class", " ".join(result["refusals"]))
        self.assertEqual(before, after)

    def test_a_java_8_jar_stays_java_8(self) -> None:
        # Eridani Combine's jar is class version 52 (2026-11-16): the proof and the patch compile for Java 8.
        with resolved_temp_dir() as root:
            ws = self._workspace(root, release="8")
            self._agent_edit(ws)
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", apply=True)
            major = int.from_bytes(self._jar_class(ws)[6:8], "big")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(major, 52)

    def test_no_reference_core_means_no_proof_and_no_patch(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._agent_edit(ws)
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=None, apply=True)
        self.assertEqual(result["status"], "REFUSED")

    def test_non_ascii_string_constants_do_not_break_the_proof(self) -> None:
        # Bultach Coalition: javap prints constants in the platform encoding; a text-mode read crashed on 'è' (2026-11-16).
        original = ORIGINAL.replace("return 1;", 'String s = "Caf\u00e8"; return s.length() > 0 ? 1 : 0;')
        fixed = original.replace("? 1 : 0", "? 2 : 0")
        with resolved_temp_dir() as root:
            ws = self._workspace(root, original=original)
            self._agent_edit(ws, original, fixed)
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", apply=True)
        self.assertEqual(result["status"], "PASS", result)

    def _platform_workspace(self, root: Path, text: str, saved_as: str, built_as: str, jar_text: str | None = None) -> Path:
        """A mod whose source is saved in `saved_as` and whose jar an author's javac built reading it as `built_as`."""
        ws = self._workspace(root)
        for base in (ws / "original" / "extracted" / "Mod", ws / "working"):
            (base / "src" / "data" / "scripts" / "Spawner.java").write_bytes(text.encode(saved_as))
        with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
            archive.writestr(CLASS, self._compile(root, jar_text or text.encode(saved_as).decode(built_as), "17"))
        return ws

    def _edit_bytes(self, ws: Path, before: str, after: str, saved_as: str) -> dict:
        source = ws / "working" / "src" / "data" / "scripts" / "Spawner.java"
        source.write_bytes(source.read_bytes().replace(before.encode(saved_as), after.encode(saved_as)))
        core = ws.parents[1] / "core"
        return src_to_jar(ws, "jars/mod.jar", vanilla_core=core, reference_core=core, apply=True)

    def test_a_source_in_the_authors_platform_encoding_is_proved_and_built_in_it(self) -> None:
        for text, saved_as, built_as, name in (("café – déjà", "cp1252", "cp1252", "windows-1252"),
                                               ("钒钛合金装甲", "gbk", "gbk", "GBK"),
                                               ("Щит и меч", "cp1251", "cp1251", "windows-1251"),
                                               ("シールド", "cp932", "cp932", "windows-31j"), ("방패 강화", "cp949", "cp949", "x-windows-949"),
                                               ("café déjà", "mac_roman", "mac_roman", "x-MacRoman"),
                                               ("naïve café", "utf-8", "cp1252", "windows-1252")):  # UTF-8 text a cp1252 javac misread
            with self.subTest(text=text, built_as=built_as), resolved_temp_dir() as root:
                source = ORIGINAL.replace("public int", f'public String n() {{ return "{text}"; }}\n    public int')
                ws = self._platform_workspace(root, source, saved_as, built_as)
                result = self._edit_bytes(ws, "return 1;", "return 2;", saved_as)
                self.assertEqual((result["status"], result["source_encoding"], result["installed"]), ("PASS", name, True), result)
                (root / "Spawner.class").write_bytes(self._jar_class(ws))
                code = _javap_text(Path(self.javac).with_name("javap.exe" if Path(self.javac).suffix else "javap"), root / "Spawner.class")
                self.assertIn(source.split('"')[1].encode(saved_as).decode(built_as), code)  # the string as the author's jar has it
                self.assertIn("iconst_2", code)

    def test_new_non_ascii_text_is_refused_when_the_jar_was_not_built_from_utf_8(self) -> None:
        with resolved_temp_dir() as root:
            source = ORIGINAL.replace("public int", 'public String n() { return "café"; }\n    public int')
            ws = self._platform_workspace(root, source, "cp1252", "cp1252")
            before = self._jar_class(ws)
            result = self._edit_bytes(ws, "return 1;", 'return "ñ".length();', "utf-8")
            self.assertEqual((result["status"], self._jar_class(ws)), ("REFUSED", before))
            self.assertIn("Spawner.java:4: new or changed non-ASCII text", result["refusals"][0])

    def test_text_javap_does_not_print_still_decides_the_encoding(self) -> None:
        # Review of 92.25: windows-1252 was taken for each of these, and garbled text was installed with status PASS.
        annotated = ('@java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME) @interface N {{ String value(); }}\n'
                     '    @N("{0}") public void q() {{}}')
        joined = 'public String n(int i) {{ return "{0} " + i; }}'
        for body, text, saved_as, built_as in ((joined, "Щит", "cp1251", "cp1251"), (joined, "钒钛合金", "gbk", "gbk"),
                                               (joined, "シールド", "cp932", "cp932"), (annotated, "Щит", "cp1251", "cp1251"),
                                               (joined, "café", "utf-8", "cp1252")):
            with self.subTest(text=text, body=body[:20]), resolved_temp_dir() as root:
                source = ORIGINAL.replace("public int", body.format(text) + "\n    public int")
                ws = self._platform_workspace(root, source, saved_as, built_as)
                before = non_ascii_constants([self._jar_class(ws)])
                result = self._edit_bytes(ws, "return 1;", "return 2;", saved_as)
                self.assertEqual(result["status"], "PASS", result)
                self.assertTrue(before)
                self.assertEqual(non_ascii_constants([self._jar_class(ws)]), before)

    def test_text_an_edit_takes_out_of_a_comment_is_refused(self) -> None:
        for live in ('public String m() { return "Щит"; }', "public char m() { return 'Щ'; }"):
            with self.subTest(live=live), resolved_temp_dir() as root:
                source = ORIGINAL.replace("public int", f"/*\n    {live}\n    */\n    public int")
                ws = self._platform_workspace(root, source, "cp1251", "cp1251")
                before = self._jar_class(ws)
                result = self._edit_bytes(ws, f"/*\n    {live}\n    */", live, "cp1251")  # the line itself is unchanged
                self.assertEqual((result["status"], self._jar_class(ws)), ("REFUSED", before), result)

    def test_an_ascii_edit_beside_a_comment_in_a_platform_encoding_is_built(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._platform_workspace(root, ORIGINAL.replace("public int", "// Щит\n    public int"), "cp1251", "cp1251")
            result = self._edit_bytes(ws, "return 1;", "return 2;", "cp1251")
        self.assertEqual(result["status"], "PASS", result)

    def test_the_patch_itself_refuses_text_the_shipped_classes_lack(self) -> None:
        # The last guard, whatever the checks before it missed.
        with resolved_temp_dir() as root:
            source = ORIGINAL.replace("public int", 'public String n() { return "café"; }\n    public int')
            ws = self._platform_workspace(root, source, "cp1252", "cp1252")
            before = self._jar_class(ws)
            with mock.patch("bridgeforge.bytecode.src_to_jar._new_non_ascii", return_value=[]):
                result = self._edit_bytes(ws, 'return "café";', 'return "ñandú";', "cp1252")
            self.assertEqual((result["status"], self._jar_class(ws)), ("REFUSED", before))
            self.assertIn("text the shipped classes do not hold, read as windows-1252: 'ñandú'", result["refusals"][0])

    def test_a_utf_8_source_the_jar_was_not_built_from_is_refused_not_a_crash(self) -> None:
        # The windows-1252 attempt fails to compile, and javac echoes bytes that are not UTF-8.
        with resolved_temp_dir() as root:
            source = ORIGINAL.replace("public int", 'public String n() { return "“護盾”"; }\n    public int')
            ws = self._platform_workspace(root, source, "utf-8", "utf-8", jar_text=OTHER)
            result = self._edit_bytes(ws, "return 1;", "return 2;", "utf-8")
        self.assertEqual(result["status"], "REFUSED")

    def test_non_ascii_source_that_no_encoding_reproduces_is_still_refused(self) -> None:
        with resolved_temp_dir() as root:
            source = ORIGINAL.replace("public int", 'public String n() { return "café"; }\n    public int')
            ws = self._platform_workspace(root, source, "cp1252", "cp1252", jar_text=OTHER)
            before = self._jar_class(ws)
            result = self._edit_bytes(ws, "return 1;", "return 2;", "cp1252")
            self.assertEqual((result["status"], self._jar_class(ws)), ("REFUSED", before))
            self.assertIn("none reproduces the jar", result["refusals"][-1])

    def test_ascii_sources_are_proved_once(self) -> None:
        tried = []
        encoding, problems = _proven_encoding({"A.java": b"class A {}"}, lambda name, _all_text: tried.append(name) or ["differs"])
        self.assertEqual((tried, encoding, problems), (["UTF-8"], "UTF-8", ["differs"]))

    def test_nothing_changed_is_nothing_to_build(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core")
            flagged = [f.id for f in scan_mod(ws / "working").findings]
        self.assertEqual(result["status"], "NOTHING_TO_BUILD")
        self.assertNotIn("jar-source-not-rebuilt", flagged)


# `src-to-jar`'s proof compares code, not the compiler's constant-pool layout (ROADMAP-3 item 100.24, 2026-12-19).
#
# The RC10 queue revive's dry runs refused Tore-Up-Plenty, Gensoukyou-Daze, Neutrino Nostalgia and Polaris-Prime with "the
# original source does not reproduce the jar class". Their jars were built by a Java 7 javac; JDK 25's javac (release 8)
# numbers the constant pool differently, so constants past index 255 load with `ldc_w`, every later offset shifts and javap's
# comment padding changes. With offsets, branch targets, `ldc_w` and padding normalised, all 16 refused classes were identical.
# The samples below have the shape of that diff (FM_Gensokyo); a real change must still differ.
SHIPPED = """Compiled from "Gen.java"
public class data.world.Gen {
  public void generate(com.fs.starfarer.api.campaign.StarSystemAPI);
    Code:
       0: aload_1
       1: ldc           #12                 // String FM_planet_kirisame
       3: ldc           #14                 // float 200.0f
       5: invokeinterface #16,  3           // InterfaceMethod com/fs/starfarer/api/campaign/StarSystemAPI.addPlanet:(Ljava/lang/String;F)V
      10: iload_2
      11: ifeq          18
      14: aload_1
      15: goto          19
      18: aconst_null
      19: astore_3
      20: iload_2
      21: tableswitch   { // 0 to 1
                     0: 44
                     1: 48
               default: 49
          }
      44: aload_1
      45: goto          49
      48: aconst_null
      49: return
    Exception table:
       from    to  target type
           0    20    49   Class java/lang/RuntimeException
}
"""

# The same code from a compiler that put both constants past index 255: ldc_w (3 bytes) shifts everything after it by 2.
BUILT = """Compiled from "Gen.java"
public class data.world.Gen {
  public void generate(com.fs.starfarer.api.campaign.StarSystemAPI);
    Code:
       0: aload_1
       1: ldc_w         #301                // String FM_planet_kirisame
       4: ldc_w         #303                // float 200.0f
       7: invokeinterface #305,  3          // InterfaceMethod com/fs/starfarer/api/campaign/StarSystemAPI.addPlanet:(Ljava/lang/String;F)V
      12: iload_2
      13: ifeq          20
      16: aload_1
      17: goto          21
      20: aconst_null
      21: astore_3
      22: iload_2
      23: tableswitch   { // 0 to 1
                     0: 48
                     1: 52
               default: 53
          }
      48: aload_1
      49: goto          53
      52: aconst_null
      53: return
    Exception table:
       from    to  target type
           0    22    53   Class java/lang/RuntimeException
}
"""


class LayoutFreeJavapTests(unittest.TestCase):
    def test_a_different_constant_pool_layout_reads_as_the_same_code(self) -> None:
        self.assertEqual(layout_free_javap(SHIPPED), layout_free_javap(BUILT))

    def test_a_branch_to_another_instruction_still_differs(self) -> None:
        # ifeq now lands on `aload_1` (index 6) instead of `aconst_null`: different control flow, same byte layout.
        moved = BUILT.replace("13: ifeq          20", "13: ifeq          16")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_a_switch_case_to_another_instruction_still_differs(self) -> None:
        moved = BUILT.replace("                     1: 52", "                     1: 48")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_another_exception_handler_range_still_differs(self) -> None:
        moved = BUILT.replace("           0    22    53", "           0    12    53")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_a_changed_constant_still_differs(self) -> None:
        # Tritachyon's drift: the same instructions with negated coordinates.
        changed = BUILT.replace("// float 200.0f", "// float -200.0f")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(changed))

    def test_spacing_inside_a_string_constant_still_counts(self) -> None:
        # Padding before `//` is layout; spaces inside the constant are the constant.
        changed = BUILT.replace("// String FM_planet_kirisame", "// String FM_planet  kirisame")
        shipped = SHIPPED.replace("// String FM_planet_kirisame", "// String FM_planet kirisame")
        self.assertNotEqual(layout_free_javap(shipped), layout_free_javap(changed))

    def test_a_target_that_is_no_instruction_is_not_matched_to_one(self) -> None:
        # A branch into the middle of an instruction cannot be mapped; it must not compare equal to a valid branch.
        # Offset 18 is inside the 3-byte `goto` at 17: it stays raw rather than borrowing a neighbour's label.
        broken = BUILT.replace("13: ifeq          20", "13: ifeq          18")
        text = layout_free_javap(broken)
        self.assertNotEqual(layout_free_javap(SHIPPED), text)
        self.assertIn("ifeq ?18", text)

    def test_another_opcode_still_differs(self) -> None:
        changed = BUILT.replace("20: aconst_null", "20: aload_2")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(changed))

    def test_the_source_file_line_is_ignored(self) -> None:
        renamed = BUILT.replace('Compiled from "Gen.java"', 'Compiled from "Other.java"')
        self.assertEqual(layout_free_javap(SHIPPED), layout_free_javap(renamed))

    def test_a_hash_and_digits_inside_a_string_constant_are_data(self) -> None:
        # Review of 100.24: `#\d+` was stripped from the whole line, so "#123456" and "#654321" both became "".
        shipped = SHIPPED.replace("// String FM_planet_kirisame", "// String #123456")
        built = BUILT.replace("// String FM_planet_kirisame", "// String #654321")
        self.assertNotEqual(layout_free_javap(shipped), layout_free_javap(built))
        self.assertIn("// String #123456", layout_free_javap(shipped))

    def test_an_invokedynamic_bootstrap_index_is_layout(self) -> None:
        call = "invokedynamic #{0},  0             // InvokeDynamic #{1}:run:()Ljava/lang/Runnable;"
        shipped = SHIPPED.replace("      10: iload_2", "      10: " + call.format(40, 0))
        built = BUILT.replace("      12: iload_2", "      12: " + call.format(311, 3))
        self.assertEqual(layout_free_javap(shipped), layout_free_javap(built))
        self.assertNotEqual(layout_free_javap(shipped), layout_free_javap(built.replace(":run:", ":call:")))

    def test_spacing_inside_a_declared_constant_still_counts(self) -> None:
        # `-constants` prints `static final` values on the declaration line; its inner spaces are data, not padding.
        shipped = SHIPPED.replace("public class data.world.Gen {", 'public class data.world.Gen {\n  static final java.lang.String S = "a b";')
        built = BUILT.replace("public class data.world.Gen {", 'public class data.world.Gen {\n  static final java.lang.String S = "a  b";')
        self.assertNotEqual(layout_free_javap(shipped), layout_free_javap(built))


class JavapTextTests(unittest.TestCase):
    """`_javap_text` on real classes (review of 100.24): what the proof sees must tell different constants apart."""

    def setUp(self) -> None:
        from bridgeforge.bytecode.java_toolchain import find_jdk

        javac = javac_path()
        jdk = find_jdk(None)
        if javac is None or jdk is None:
            self.skipTest("no JDK")
        self.javac, self.javap = javac, jdk.javap

    def _class(self, root: Path, name: str, body: str) -> Path:
        src = root / name
        src.mkdir()
        (src / "K.java").write_text("public class K {\n" + body + "\n}\n", encoding="utf-8")
        done = subprocess.run([self.javac, "--release", "8", "-nowarn", "-Xlint:-options", "-encoding", "UTF-8", "-d", str(src),
                               str(src / "K.java")], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return src / "K.class"

    def _differ(self, first: str, second: str) -> bool:
        with resolved_temp_dir() as root:
            return _javap_text(self.javap, self._class(root, "a", first)) != _javap_text(self.javap, self._class(root, "b", second))

    def test_non_ascii_strings_of_the_same_length_differ(self) -> None:
        # cp1252 javap output turned both CJK pairs into "??" and 'é'/'ê' into one replacement character.
        self.assertTrue(self._differ('String d() { return "東方 café"; }', 'String d() { return "西方 cafê"; }'))

    def test_hash_digit_strings_differ(self) -> None:
        self.assertTrue(self._differ('String c() { return "#123456"; }', 'String c() { return "#654321"; }'))

    def test_static_final_values_differ(self) -> None:
        # A compile-time constant is a ConstantValue attribute: only `-constants` shows it.
        self.assertTrue(self._differ("static final int K = 1;", "static final int K = 2;"))

    def test_the_same_source_reads_the_same(self) -> None:
        self.assertFalse(self._differ('String d() { return "東方 #1"; }', 'String d() { return "東方 #1"; }'))

    def test_a_class_javap_cannot_read_is_an_error_not_an_empty_match(self) -> None:
        with resolved_temp_dir() as root:
            broken = root / "K.class"
            broken.write_bytes(b"not a class")
            with self.assertRaises(SrcToJarError):
                _javap_text(self.javap, broken)


if __name__ == "__main__":
    unittest.main()

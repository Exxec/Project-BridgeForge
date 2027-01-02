"""`src-to-jar` and the `jar-source-not-rebuilt` check (ROADMAP-3 item 92.25, 2026-11-16): agent fixes to a jar mod's
src/ never reached the jar the game loads (Navarchy of Tania: 8 fixes; Eridani Combine: 1)."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.bytecode.class_code import ClassCodeError, differences, layout_free_javap
from bridgeforge.bytecode.src_to_jar import (changed_sources, confirm_built, read_ledger,
                                             src_to_jar, unbuilt_sources)
from bridgeforge.scan.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir, stub_core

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
        stub_core(root / "core")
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
            with mock.patch.object(module, "original_root", return_value=module.original_root(ws)), \
                    mock.patch.object(module, "_class_entries", return_value={**real, hostile: b"hostile bytes"}), \
                    mock.patch.object(module, "differences", return_value={}):
                problems = module.prove_authoritative(ws, "jars/mod.jar", ["data/scripts/Spawner.java"],
                                                      reference_core=root / "core", jdk=Path(self.javac).resolve().parent.parent)
            self.assertEqual(victim.read_bytes(), b"untouched")
        # Since 106.3 G5 the jar's classes reach the disk under a number (`class_code._listings`), never under their entry's name.
        self.assertEqual(problems, [f"{hostile}: in the jar but not produced by the original source"])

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

    def _loose_script(self, ws: Path, text: str) -> Path:
        """The same script as a loose file under data/, in the author's copy and (as `text`) in the working copy; no backup beside it."""
        shutil.copyfile(ws / "working" / "jars" / "mod.jar", ws / "original" / "extracted" / "Mod" / "jars" / "mod.jar")
        for base, body in ((ws / "original" / "extracted" / "Mod", ORIGINAL), (ws / "working", text)):
            (base / "data" / "scripts").mkdir(parents=True)
            (base / "data" / "scripts" / "Spawner.java").write_text(body, encoding="utf-8", newline="")
        return ws / "working" / "data" / "scripts" / "Spawner.java"

    def test_a_loose_script_changed_while_the_jar_keeps_the_old_class_is_flagged(self) -> None:
        """RC8-14: the jar's class wins over the loose file. Five archived mods shipped such a repair without effect (2027-01-02)."""
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._loose_script(ws, FIXED)
            flagged = [f for f in scan_mod(ws / "working").findings if f.id == "jar-source-not-rebuilt"]
            self.assertEqual([f.evidence for f in flagged], [["source:data/scripts/Spawner.java"]])
            result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", source_root=".", apply=True)
            self.assertEqual(result["status"], "PASS", result)
            self.assertEqual(self._jar_class(ws), self._compile(root, FIXED, "17"))
            self.assertEqual(unbuilt_sources(ws / "working"), [])

    def test_a_loose_script_the_game_does_read_or_nobody_changed_is_not_flagged(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            loose = self._loose_script(ws, ORIGINAL.replace("\n", "\r\n"))  # only its line ends differ
            self.assertEqual(unbuilt_sources(ws / "working"), [])
            loose.write_text(FIXED, encoding="utf-8")
            jar = ws / "working" / "jars" / "mod.jar"
            with zipfile.ZipFile(jar, "w") as archive:
                archive.writestr(CLASS, self._compile(root, FIXED, "17"))  # patched by hand: the class is no longer the author's
            self.assertEqual(unbuilt_sources(ws / "working"), [])
            with zipfile.ZipFile(jar, "w") as archive:
                archive.writestr("README.txt", "no class of that name")
            self.assertEqual(unbuilt_sources(ws / "working"), [])
            jar.write_bytes(b"not a jar")
            self.assertEqual(unbuilt_sources(ws / "working"), [])

    def test_a_loose_script_whose_class_did_not_change_is_confirmed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._loose_script(ws, ORIGINAL.rstrip("\n") + " // a remark\n")
            self.assertEqual(unbuilt_sources(ws / "working"), ["data/scripts/Spawner.java"])
            result = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", source_root=".", apply=True)
            self.assertEqual((result["status"], unbuilt_sources(ws / "working")), ("CONFIRMED", []), result)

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

    def _patched_before_the_ledger(self, root: Path, held: str) -> Path:
        """A working jar that holds `held` although the ledger says nothing, as the jars patched in 2026-10 do."""
        ws = self._workspace(root)
        self._agent_edit(ws)
        if held != ORIGINAL:  # `_workspace` ships the original
            with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
                archive.writestr(CLASS, self._compile(root, held, "17"))
        return ws

    def test_a_jar_that_already_holds_the_edit_is_confirmed_and_not_written(self) -> None:
        # ROADMAP-3 104.33: Tore Up Plenty, Polaris Prime, Gensoukyou Daze.
        with resolved_temp_dir() as root:
            ws = self._patched_before_the_ledger(root, FIXED)
            jar = ws / "working" / "jars" / "mod.jar"
            before = jar.read_bytes()
            dry = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core")
            still = unbuilt_sources(ws / "working")
            result = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", apply=True)
            left, same = unbuilt_sources(ws / "working"), jar.read_bytes() == before
        self.assertEqual((dry["status"], still), ("CONFIRMED", ["src/data/scripts/Spawner.java"]))
        self.assertEqual((result["confirmed"], left, same), (["src/data/scripts/Spawner.java"], [], True))

    def test_a_jar_without_the_edit_is_not_confirmed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._patched_before_the_ledger(root, ORIGINAL)
            result = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", apply=True)
            left = unbuilt_sources(ws / "working")
        self.assertEqual((result["status"], result["confirmed"]), ("DIFFERENT", []))
        self.assertIn("does not reproduce the jar class", result["different"]["src/data/scripts/Spawner.java"][0])
        self.assertEqual(left, ["src/data/scripts/Spawner.java"])

    def test_an_edit_that_was_taken_back_is_not_unbuilt(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._agent_edit(ws, fixed=ORIGINAL)
            self.assertEqual(unbuilt_sources(ws / "working"), [])
            source = ws / "working" / "src" / "data" / "scripts" / "Spawner.java"
            source.with_name("Spawner.java.pre-bf-escalation-y--2.bak").write_text(FIXED, encoding="utf-8")
            self.assertEqual(unbuilt_sources(ws / "working"), ["src/data/scripts/Spawner.java"])

    def test_a_source_of_comments_only_has_nothing_to_build_unless_the_jar_holds_its_class(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._patched_before_the_ledger(root, ORIGINAL)
            (ws / "working" / "src" / "data" / "scripts" / "Spawner.java").write_text("// package data;\n/* class Spawner {} */\n", encoding="utf-8")
            held = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", apply=True)
            with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
                archive.writestr("data/scripts/Other.class", b"x")
            gone = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core")
        self.assertEqual((held["status"], held["confirmed"]), ("DIFFERENT", []))
        self.assertEqual(gone["status"], "CONFIRMED")

    def test_a_second_top_level_class_the_jar_has_differently_is_not_confirmed(self) -> None:
        # Review of PR 405: only Spawner.class and Spawner$*.class were compared.
        def helper(value: int) -> str:
            return FIXED.rstrip() + f"\nclass Helper {{ static int v() {{ return {value}; }} }}\n"

        for shipped, source, reason in ((helper(1), helper(2), "does not reproduce the jar class"),
                                        (helper(1), FIXED, "in the jar but not produced"), (helper(1), helper(1), "")):
            with resolved_temp_dir() as root, self.subTest(reason):
                ws = self._workspace(root)
                self._agent_edit(ws, fixed=source)
                self._compile(root, shipped, "17")
                built = next(root.rglob("Helper.class")).parent
                with zipfile.ZipFile(ws / "working" / "jars" / "mod.jar", "w") as archive:
                    for name in ("Spawner", "Helper"):
                        archive.write(built / f"{name}.class", f"data/scripts/{name}.class")
                result = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", apply=True)
                self.assertEqual(result["status"], "DIFFERENT" if reason else "CONFIRMED", result)
                self.assertIn(reason, " ".join(result["different"].get("src/data/scripts/Spawner.java", [])))

    def test_an_edit_taken_back_after_it_was_built_is_unbuilt(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            self._agent_edit(ws, fixed=ORIGINAL)
            ledger = ws / "working" / "reports" / "src-to-jar.json"
            ledger.parent.mkdir(parents=True, exist_ok=True)
            rel = "src/data/scripts/Spawner.java"
            with mock.patch("bridgeforge.bytecode.src_to_jar.read_ledger", return_value={rel: "the edited source's hash"}):
                self.assertEqual(unbuilt_sources(ws / "working"), [rel])

    def test_an_inner_class_the_jar_lacks_or_a_source_that_does_not_compile_is_not_confirmed(self) -> None:
        for text, reason in ((FIXED.rstrip().removesuffix("}") + " static class Extra {} }", "made by the current source but not in the jar"),
                             ("package data.scripts; public class Spawner { nonsense }", "does not compile against the target core")):
            with resolved_temp_dir() as root, self.subTest(reason):
                ws = self._patched_before_the_ledger(root, FIXED)
                (ws / "working" / "src" / "data" / "scripts" / "Spawner.java").write_text(text, encoding="utf-8")
                result = confirm_built(ws, "jars/mod.jar", vanilla_core=root / "core", apply=True)
                self.assertEqual(result["confirmed"], [])
                self.assertIn(reason, " ".join(result["different"]["src/data/scripts/Spawner.java"]))

    def test_an_applied_agent_fix_reaches_the_jar_or_says_why_not(self) -> None:
        """ROADMAP-3 93.15: `escalation run --apply` rebuilds the jar when the fix verifies."""
        import json
        import sys

        from bridgeforge.escalation import escalation

        name = "src/data/scripts/Spawner.java"
        packet = {"id": "x--1", "finding": "x", "kind": "agent", "tier": "code", "file": name, "allowed_files": [name], "workspace": "w", "verify": "v", "excerpts": {},
                  "findings": [{"id": "x", "file": name, "classification": "REVIEW", "severity": "low", "confidence": "HIGH", "explanation": "e", "evidence": []}],
                  "jar_sources": {name: ["jars/mod.jar"]}}
        for shipped, reference, built, refused in ((ORIGINAL, True, ["jars/mod.jar"], 0), (OTHER, True, [], 1), (ORIGINAL, False, [], 1)):
            with self.subTest(shipped=shipped == ORIGINAL, reference=reference), resolved_temp_dir() as root:
                ws = self._workspace(root, shipped_from=shipped)
                before = self._jar_class(ws)
                (root / "agent.py").write_text(f"import os, pathlib\npathlib.Path({name!r}).write_text({FIXED!r})\npathlib.Path(os.environ['BF_NOTE']).write_text('why')\n",
                                               encoding="utf-8")
                folder = ws / "reports" / "escalations"
                folder.mkdir(parents=True)
                (folder / "x--1.json").write_text(json.dumps({**packet, "vanilla_core": str(root / "core")}), encoding="utf-8")
                with mock.patch.object(escalation, "verify", return_value={"status": "PASS", "reasons": []}), \
                        mock.patch("bridgeforge.revive_version._resolve_reference_core", return_value=root / "core" if reference else None):
                    result = escalation.run_packet(ws, "x--1", [sys.executable, str(root / "agent.py")], apply=True)
                self.assertEqual(result["outcome"], "APPLIED")
                self.assertEqual((result["jar_rebuild"]["built"], len(result["jar_rebuild"]["refused"])), (built, refused), result["jar_rebuild"])
                self.assertEqual(self._jar_class(ws), self._compile(root, FIXED, "17") if built else before)
                ledger = json.loads((folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
                self.assertEqual(ledger["jar_rebuild"], result["jar_rebuild"])
                self.assertEqual(bool(unbuilt_sources(ws / "working")), not built)  # the next scan still says so

    def _after_fix(self, ws: Path, root: Path, **packet: object) -> dict:
        from bridgeforge.revive_jars import rebuild_after_fix

        name = "src/data/scripts/Spawner.java"
        result = rebuild_after_fix(ws, {"findings": [], "vanilla_core": str(root / "core"), "reference_core": str(root / "core"), "jar_sources": {name: ["jars/mod.jar"]},
                                        **packet}, [name])
        assert result is not None
        return result

    def test_a_fix_brings_no_other_change_into_the_jar(self) -> None:
        """Review 2026-12-24: the rebuild also shipped every other edited source, and let a class lose a field another packet lists."""
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            other = ws / "working/src/data/scripts/Other.java"
            other.write_text("package data.scripts;\npublic class Other { this does not compile }\n", encoding="utf-8")
            self._agent_edit(ws)
            result = self._after_fix(ws, root)
            self.assertEqual((result["built"], result["classes"], result["refused"]), (["jars/mod.jar"], [CLASS], []))
            self.assertEqual(self._jar_class(ws), self._compile(root, FIXED, "17"))
        with resolved_temp_dir() as root:
            field = ORIGINAL.replace("public int count", "public float turn;\n    public int count")
            ws = self._workspace(root, original=field)
            self._agent_edit(ws, original=field, fixed=FIXED)
            folder = ws / "reports/escalations"
            folder.mkdir(parents=True)
            state = '[{"id": "hullmod-instance-state", "evidence": ["field:turn"]}]'
            (folder / "q--1.json").write_text('{"findings": ' + state + "}", encoding="utf-8")  # about another file
            self.assertIn("turn", self._after_fix(ws, root)["refused"][0])
            import json
            self.assertEqual(self._after_fix(ws, root, findings=json.loads(state))["built"], ["jars/mod.jar"])

    def test_a_rebuild_that_cannot_be_right_is_a_refusal_with_its_reason(self) -> None:
        with resolved_temp_dir() as root:  # the class was changed in the jar apart from its source
            ws = self._workspace(root)
            original = ws / "original/extracted/Mod/jars/mod.jar"
            original.write_bytes((ws / "working/jars/mod.jar").read_bytes())
            with zipfile.ZipFile(ws / "working/jars/mod.jar", "w") as jar:
                jar.writestr(CLASS, self._compile(root, OTHER, "17"))
            self._agent_edit(ws)
            self.assertIn("a rebuild would undo that", self._after_fix(ws, root)["refused"][0])
            original.write_bytes(b"not a zip")
            self.assertIn("BadZipFile", self._after_fix(ws, root)["refused"][0])
            original.unlink()
            with mock.patch("bridgeforge.revive_version._resolve_reference_core", return_value=None):
                self.assertIn("--reference-core", self._after_fix(ws, root, reference_core=None)["refused"][0])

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

    def test_a_proof_whose_javac_names_no_source_line_is_not_a_proof(self) -> None:
        # JDK 17 could not open a source under a Cyrillic folder: "error: file not found" is no `file:line: error:`, the list of
        # problems stayed empty, and a jar built from other source was patched (review of 92.25, 2026-12-23).
        from bridgeforge.bytecode.java_toolchain import JavacRun

        failed = JavacRun(command=[], returncode=2, stdout="", stderr="error: file not found: X.java\nUsage: javac <options>", errors=[])
        with resolved_temp_dir() as root:
            ws = self._workspace(root, shipped_from=OTHER)
            self._agent_edit(ws)
            before = self._jar_class(ws)
            with mock.patch("bridgeforge.bytecode.src_to_jar.run_javac", return_value=failed):
                result = src_to_jar(ws, "jars/mod.jar", vanilla_core=root / "core", reference_core=root / "core", apply=True)
            self.assertEqual((result["status"], self._jar_class(ws)), ("REFUSED", before))
            self.assertIn("javac exited 2: error: file not found: X.java", result["refusals"][0])

    def test_a_non_ascii_folder_changes_nothing(self) -> None:
        for shipped_from, status in ((None, "PASS"), (OTHER, "REFUSED")):
            with self.subTest(status=status), resolved_temp_dir() as root:
                ws = self._workspace(root / "José", shipped_from=shipped_from)
                self._agent_edit(ws)
                core = root / "José" / "core"
                result = src_to_jar(ws, "jars/mod.jar", vanilla_core=core, reference_core=core, apply=True)
                self.assertEqual(result["status"], status, result)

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
    """`class_code.differences` on real classes (review of 100.24): what the proof sees must tell different constants apart."""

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
            return bool(differences(self.javap, {"K": (self._class(root, "a", first).read_bytes(), self._class(root, "b", second).read_bytes())}))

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
        with self.assertRaises(ClassCodeError):
            differences(self.javap, {"K": (b"not a class", b"nor this one")})


if __name__ == "__main__":
    unittest.main()

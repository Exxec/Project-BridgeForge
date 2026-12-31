"""ROADMAP-3 item 106.3, area 1b: a workspace from intake to archive to snapshot (rows B1-B17 of docs/WHOLE_REPO_REVIEW_LOG.md)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import revise
from bridgeforge.archive import archive_mod
from bridgeforge.bytecode import src_to_jar as stj
from bridgeforge.bytecode.jar_patch import _package_path
from bridgeforge.copy_drift import _collect, _declared_jars
from bridgeforge.done_audit import done_audit
from bridgeforge.intake import zip_raw_folder
from bridgeforge.live.live_trust import comparison_root
from bridgeforge.rebuild_jar import RebuildJarError, rebuild_jar
from bridgeforge.revise import ReviseError, StepFailed
from bridgeforge.revision_renames import removed_since
from bridgeforge.snapshot_restore import RestoreRefused, restore_check
from bridgeforge.state_snapshot import take_snapshot
from bridgeforge.workspace_tools import bump_version, restore_from_done
from tests.support import javac_path, link_dir, resolved_temp_dir
from tests.support import write_text as _write
from tests.test_revise import MOD_ID, Fixture


def _info(mod_id: str, version: str = "1.0", **more: object) -> str:
    return json.dumps({"id": mod_id, "name": mod_id, "version": version, "gameVersion": "0.98a-RC8", **more})


def _jar(path: Path, entries: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def _names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return sorted(archive.namelist())


class SourceProofTests(unittest.TestCase):
    """B1: src-to-jar proved a source the author never shipped by leaving it out of the comparison."""

    def _workspace(self, root: Path) -> Path:
        ws = root / "Mod"
        for side in ("original/Mod", "working"):
            _write(ws / side / "mod_info.json", _info("mod", jars=["jars/m.jar"]))
            _jar(ws / side / "jars" / "m.jar", {"a/B.class": b"shipped", "a/C.class": b"shipped"})
        _write(ws / "original" / "Mod" / "src" / "a" / "C.java", "package a;\nclass C {}\n")
        _write(ws / "working" / "src" / "a" / "C.java", "package a;\nclass C { int x; }\n")
        _write(ws / "working" / "src" / "a" / "B.java", "package a;\nclass B {}\n")
        self.assertEqual(_package_path(ws / "working" / "src" / "a" / "B.java"), "a")
        return ws

    def test_a_source_without_an_original_refuses_the_build_and_is_named(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            patched = mock.Mock(side_effect=AssertionError("patched without proof"))
            for only in (["a/B.java"], None):  # alone, and beside a source that has an original
                with self.subTest(only=only), mock.patch.object(stj, "patch_jar_classes", patched):
                    result = stj.src_to_jar(ws, "jars/m.jar", vanilla_core=root, reference_core=root, only=only, apply=True)
                    self.assertEqual(result["status"], "REFUSED")
                    self.assertIn("src/a/B.java: original/ holds no such source", " ".join(result["refusals"]))
                    self.assertNotIn("C.java", " ".join(result["refusals"]))

    def test_sources_that_have_an_original_are_still_compared(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            seen: list[Path] = []
            with mock.patch.object(stj, "_jdk"), mock.patch.object(stj, "_reproduction_problems", side_effect=lambda _jar, sources, *_a: seen.extend(sources) or []):
                problems = stj.prove_authoritative(ws, "jars/m.jar", ["a/C.java"], reference_core=root)
        self.assertEqual((problems, [p.name for p in seen]), ([], ["C.java"]))


class PackOriginalTests(unittest.TestCase):
    """B3: in a mod pack the comparison took the first mod of original/, not the one with the working copy's id."""

    def _pack(self, ws: Path, holder: str, mod_id: str = "zzz") -> None:
        _write(ws / "working" / "mod_info.json", _info(mod_id))
        for name in ("aaa", "zzz"):
            _write(ws / "original" / holder / name / "mod_info.json", _info(name))
            _write(ws / "original" / holder / name / "data" / "hulls" / "ship_data.csv", f"id\n{name}_hull\n")

    def test_the_mod_with_the_working_id_is_compared_in_every_layout(self) -> None:
        from bridgeforge.supersession import _mod_root, _original_info

        for holder in ("pack", "extracted", "."):
            with self.subTest(holder=holder), resolved_temp_dir() as root:
                self._pack(root / "W", holder)
                expected = (root / "W" / "original" / holder / "zzz").resolve()
                self.assertEqual((comparison_root(root / "W") or root).resolve(), expected)
                self.assertEqual((stj.original_root(root / "W") or root).resolve(), expected)
                self.assertEqual(_mod_root(root / "W").resolve(), expected)
                self.assertEqual(_original_info(root / "W")["id"], "zzz")

    def test_no_mod_of_the_pack_is_taken_when_none_has_the_id(self) -> None:
        with resolved_temp_dir() as root:
            self._pack(root / "W", "pack", mod_id="other")
            self.assertIsNone(comparison_root(root / "W"))

    def test_a_single_original_counts_whatever_its_id_or_depth(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "W" / "working" / "mod_info.json", _info("renamed"))
            _write(root / "W" / "original" / "a" / "b" / "Mod" / "mod_info.json", _info("old"))
            _write(root / "W" / "original" / "a" / "b" / "Mod" / "docs" / "example" / "mod_info.json", _info("example"))
            self.assertEqual(comparison_root(root / "W"), root / "W" / "original" / "a" / "b" / "Mod")

    def test_the_archive_note_lists_what_differs_from_the_right_mod(self) -> None:
        with resolved_temp_dir() as root:
            fx = Fixture(root)
            shutil.move(str(fx.ws / "original" / "Radar"), str(root / "Radar"))
            shutil.move(str(root / "Radar"), str(fx.ws / "original" / "pack" / "Radar"))
            _write(fx.ws / "original" / "pack" / "Aaa" / "mod_info.json", _info("aaa"))
            result = archive_mod(fx.ws, fx.done, policy_path=fx.policy, today="2026-10-01")
        self.assertEqual((result["changed"], result["added"], result["jars_identical"]), ([], [], True))


class RebuildJarTests(unittest.TestCase):
    """B4 and B5: where rebuild-jar installs, and classes the sources do not hold. Real javac."""

    SOURCE = "package a;\npublic class A { public int one() { return 1; } }\n"

    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no javac on PATH")

    def _workspace(self, root: Path, *more: str) -> Path:
        ws, build = root / "W", root / "build"
        sources = [build / "A.java", *(build / f"{index}" / "More.java" for index in range(len(more)))]
        for path, text in zip(sources, [self.SOURCE, *more]):
            _write(path, text)
        done = subprocess.run([self.javac, "-encoding", "UTF-8", "--release", "8", "-nowarn", "-d", str(build / "out"), *map(str, sources)], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        classes = {p.relative_to(build / "out").as_posix(): p.read_bytes() for p in (build / "out").rglob("*.class")}
        for side in ("original/M", "working"):
            _write(ws / side / "mod_info.json", _info("m", jars=["jars/x.jar"]))
            _jar(ws / side / "jars" / "x.jar", classes)
        _write(ws / "working" / "src" / "a" / "A.java", self.SOURCE)
        return ws

    def _rebuild(self, ws: Path, jar: str) -> dict:
        return rebuild_jar(ws, "working/src", jar, install=True, provider_roots=[])

    def test_every_spelling_of_the_jar_installs_over_the_jar_the_game_loads(self) -> None:
        for spelling in ("jars/x.jar", "original/M/jars/x.jar", "working/jars/x.jar", "ABSOLUTE"):
            with self.subTest(spelling=spelling), resolved_temp_dir() as root:
                ws = self._workspace(root)
                before = (ws / "working" / "jars" / "x.jar").read_bytes()
                result = self._rebuild(ws, str(ws / "original" / "M" / "jars" / "x.jar") if spelling == "ABSOLUTE" else spelling)
                self.assertEqual((result["status"], result["installed"]), ("PASS", True), result)
                self.assertNotEqual((ws / "working" / "jars" / "x.jar").read_bytes(), before)
                self.assertEqual([p.relative_to(ws / "working").as_posix() for p in (ws / "working").rglob("*.jar")], ["jars/x.jar"])

    def test_a_jar_from_outside_the_mod_is_not_installed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            shutil.copy2(ws / "working" / "jars" / "x.jar", root / "x.jar")
            result = self._rebuild(ws, str(root / "x.jar"))
            jars = [p.relative_to(ws / "working").as_posix() for p in (ws / "working").rglob("*.jar")]
        self.assertFalse(result["installed"])
        self.assertIn("lies in no mod folder", result["install_note"])
        self.assertEqual(jars, ["jars/x.jar"])

    def test_a_class_the_sources_lack_is_named_and_not_installed(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, "package a;\npublic class More { }\n")
            result = self._rebuild(ws, "jars/x.jar")
            kept = _names(Path(result["new_jar"]))
        self.assertEqual((result["status"], result["installed"]), ("REVIEW", False))
        self.assertEqual(result["comparison"]["classes_without_source"], ["a/More.class"])
        self.assertIn("a/More.class", result["install_note"])
        self.assertIn("a/More.class", kept)  # the jar for a person to judge is complete

    def test_a_reused_output_folder_does_not_supply_the_class_of_a_deleted_source(self) -> None:
        more = "package a;\npublic class More { }\n"
        with resolved_temp_dir() as root:
            ws = self._workspace(root, more)
            source = ws / "working" / "src" / "a" / "More.java"
            _write(source, more)
            _write(root / "out" / "classes" / "note.txt", "not ours")
            first = rebuild_jar(ws, "working/src", "jars/x.jar", output=root / "out", provider_roots=[])
            source.unlink()
            second = rebuild_jar(ws, "working/src", "jars/x.jar", output=root / "out", install=True, provider_roots=[])
            self.assertTrue((root / "out" / "classes" / "note.txt").is_file())
        self.assertEqual((first["status"], second["status"], second["installed"]), ("PASS", "REVIEW", False))
        self.assertEqual(second["comparison"]["classes_without_source"], ["a/More.class"])

    LIBRARY = ("package lib;\nclass L { static class In { } }\n", "package a;\npublic class More { }\n")

    def test_only_a_named_library_is_taken_over_without_source(self) -> None:
        for keep, left in (([], ["a/More.class", "lib/L$In.class", "lib/L.class"]), (["lib/"], ["a/More.class"]), (["lib.L"], ["a/More.class"]),
                           (["li"], ["a/More.class", "lib/L$In.class", "lib/L.class"]), (["lib\\", "a/More.class"], [])):
            with self.subTest(keep=keep), resolved_temp_dir() as root:
                ws = self._workspace(root, *self.LIBRARY)
                result = rebuild_jar(ws, "working/src", "jars/x.jar", install=True, provider_roots=[], keep_classes=keep)
                self.assertEqual(result["comparison"]["classes_without_source"], left)
                self.assertEqual((result["status"], result["installed"]), ("REVIEW", False) if left else ("PASS", True))
                if left:
                    self.assertIn("--keep-class", result["install_note"])
                    continue
                self.assertEqual(result["comparison"]["classes_kept_on_request"], ["a/More.class", "lib/L$In.class", "lib/L.class"])
                self.assertIn("lib/L.class", _names(ws / "working" / "jars" / "x.jar"))
                self.assertIn("3 class(es) without source kept from the old jar: --keep-class lib/ a/More", (ws / "scratch" / "MOVES.log").read_text(encoding="utf-8"))

    def test_a_name_that_would_keep_everything_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            for keep in ("", "/", ".class"):
                with self.subTest(keep=keep), self.assertRaisesRegex(RebuildJarError, "names no package folder"):
                    rebuild_jar(self._workspace(root / f"w{len(keep)}"), "working/src", "jars/x.jar", keep_classes=[keep])

    def test_a_kept_class_patched_in_the_working_jar_is_not_put_back(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root, self.LIBRARY[0])
            jar = ws / "working" / "jars" / "x.jar"
            with zipfile.ZipFile(jar) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            _jar(jar, {**entries, "lib/L.class": entries["lib/L.class"] + b"\0"})
            before = jar.read_bytes()
            result = rebuild_jar(ws, "working/src", "jars/x.jar", install=True, provider_roots=[], keep_classes=["lib/"])
            self.assertEqual(jar.read_bytes(), before)
        self.assertFalse(result["installed"])
        self.assertIn("lib/L.class", result["install_note"])

    def test_in_a_pack_another_mods_jar_is_not_the_original(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._workspace(root)
            _write(ws / "original" / "M" / "mod_info.json", _info("zzz"))
            _write(ws / "original" / "A" / "mod_info.json", _info("aaa"))
            _jar(ws / "original" / "A" / "jars" / "x.jar", {"z/Z.class": b"other"})
            with self.assertRaisesRegex(RebuildJarError, "none is known to be this mod's.*original/A/jars/x.jar, original/M/jars/x.jar"):
                self._rebuild(ws, "jars/x.jar")
            self.assertEqual(self._rebuild(ws, "original/M/jars/x.jar")["status"], "PASS")  # named, it is taken
            _write(ws / "original" / "M" / "mod_info.json", _info("m"))
            (ws / "original" / "M" / "jars" / "x.jar").unlink()
            self.assertEqual(Path(self._rebuild(ws, "jars/x.jar")["original_jar"]), ws / "working" / "jars" / "x.jar")  # not A's

    def _attempt(self, root: Path, edited: str | None, *more: str) -> tuple[Path, Path]:
        """A workspace whose sources hold A.java and, as More.java, `more[0]`; the attempt has `edited` there instead, or nothing."""
        ws = self._workspace(root, *more)
        _write(ws / "working" / "src" / "a" / "More.java", more[0])
        attempt = ws / "scratch" / "attempt"
        shutil.copytree(ws / "working", attempt / "working")
        target = attempt / "working" / "src" / "a" / "More.java"
        target.unlink()
        if edited is not None:
            _write(target, edited)
        return ws, attempt

    def test_an_attempt_that_removes_a_class_with_its_source_is_refused(self) -> None:
        from bridgeforge.escalation.escalation import EscalationError, _rebuild_attempt_jar

        whole = "package a;\npublic class More { static class In { } }\nclass Second { }\n"
        for edited, lost in ((None, "a/More$In.class, a/More.class, a/Second.class"), ("package a;\npublic class More { }\nclass Second { }\n", "a/More$In.class"),
                             ("package a;\npublic class More { static class In { } }\n", "a/Second.class")):
            with self.subTest(lost=lost), resolved_temp_dir() as root:
                ws, attempt = self._attempt(root, edited, whole)
                with self.assertRaises(EscalationError) as refused:
                    _rebuild_attempt_jar(ws, {}, attempt, "src/")
                self.assertIn(f"still holds: {lost}.", str(refused.exception))

    def test_an_attempt_lists_the_classes_that_never_had_source(self) -> None:
        from bridgeforge.escalation.escalation import _rebuild_attempt_jar

        whole = "package a;\npublic class More { Object o = new Object() { }; }\n"
        with resolved_temp_dir() as root:
            ws, attempt = self._attempt(root, "package a;\npublic class More { Object o; }\n", whole, self.LIBRARY[0])
            result = _rebuild_attempt_jar(ws, {}, attempt, "src/")
        self.assertEqual(result["classes_without_source"], ["a/More$1.class", "lib/L$In.class", "lib/L.class"])  # an anonymous class may end with an edit

    def test_a_class_only_the_old_compiler_makes_does_not_block_the_install(self) -> None:
        nested = "package a;\npublic class More { static class In { private In() { } }\n  Object make() { return new In(); } }\n"
        with resolved_temp_dir() as root:
            ws = self._workspace(root, nested)
            _write(ws / "working" / "src" / "a" / "More.java", nested)
            result = self._rebuild(ws, "jars/x.jar")
        self.assertEqual(result["comparison"]["synthetic_classes_kept"], ["a/More$1.class"])
        self.assertEqual((result["status"], result["installed"]), ("PASS", True), result["comparison"])


class RawFolderTests(unittest.TestCase):
    def test_a_zip_of_the_same_names_but_older_bytes_is_not_reused(self) -> None:  # B6
        with resolved_temp_dir() as root:
            _write(root / "Mod" / "mod_info.json", _info("mod", "1.0"))
            first = zip_raw_folder(root / "Mod", root)
            again = zip_raw_folder(root / "Mod", root)
            _write(root / "Mod" / "mod_info.json", _info("mod", "2.0"))  # the same length
            with self.assertRaisesRegex(ValueError, "different content"):
                zip_raw_folder(root / "Mod", root)
            with zipfile.ZipFile(first) as archive:
                kept = archive.read("Mod/mod_info.json").decode()
        self.assertEqual(first, again)
        self.assertIn("1.0", kept)


class SnapshotTests(unittest.TestCase):
    """B7, B8 and B9."""

    def _root(self, base: Path) -> tuple[Path, Path]:
        root = base / "repo"
        _write(root / "Done" / "M" / "M" / "mod_info.json", _info("m", "1+bf.1"))
        _write(root / "Done" / "M" / "M-1+bf.1.zip", "zip one")
        _write(root / "Done" / "M" / "M" / "jars" / "old.jar", "jar")
        _write(root / "In operation" / "W" / "working" / "mod_info.json", _info("w"))
        return root, base / "backup"

    def _snap(self, root: Path, dest: Path, stamp: str) -> dict:
        return take_snapshot(root, dest, root.parent / "home", quiet=True, stamp=stamp)

    def test_a_new_archive_after_a_run_with_one_failed_file_is_copied(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            real = shutil.copy2

            def locked(source, target, *args, **kwargs):
                if Path(source).parent.name == "working":
                    raise PermissionError(13, "locked")
                return real(source, target, *args, **kwargs)

            with mock.patch("bridgeforge.state_snapshot.shutil.copy2", side_effect=locked):
                first = self._snap(root, dest, "s1")
                _write(root / "Done" / "New" / "New" / "mod_info.json", _info("new"))
                second = self._snap(root, dest, "s2")  # the file is still locked
            copied = (dest / "current" / "Done" / "New" / "New" / "mod_info.json").is_file()
        self.assertEqual((len(first["errors"]), len(second["errors"])), (1, 1))
        self.assertTrue(copied)

    def test_a_source_that_did_not_change_is_still_taken_from_the_checkpoint(self) -> None:
        from bridgeforge import state_snapshot

        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            real, walked = state_snapshot._copy_source, []

            def failing(label, *args):
                walked.append(label)
                stats = real(label, *args)
                return {**stats, "errors": ["x: locked"]} if label.startswith("In operation") else stats

            with mock.patch.object(state_snapshot, "_copy_source", side_effect=failing):
                self._snap(root, dest, "s1")
                self._snap(root, dest, "s2")
        self.assertEqual(walked, ["Done", "In operation/W/working", "In operation/W/working"])

    def _rearchive(self, root: Path) -> None:
        shutil.rmtree(root / "Done" / "M")
        _write(root / "Done" / "M" / "M" / "mod_info.json", _info("m", "1+bf.2"))
        _write(root / "Done" / "M" / "M-1+bf.2.zip", "zip two")

    def test_a_restore_leaves_out_what_was_deleted_and_the_snapshot_keeps_it(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            self._snap(root, dest, "s1")
            self._rearchive(root)
            taken = self._snap(root, dest, "s2")
            result = restore_check(dest, base / "restored", source_root=root, quiet=True)
            restore_check(dest, base / "everything", source_root=root, quiet=True, with_deleted=True)  # after a wrong delete
            self.assertTrue((base / "everything" / "Done" / "M" / "M-1+bf.1.zip").is_file())
            restored = sorted(p.relative_to(base / "restored" / "Done").as_posix() for p in (base / "restored" / "Done").rglob("*") if p.is_file())
            kept = (dest / "current" / "Done" / "M" / "M-1+bf.1.zip").is_file() and (dest / "current" / "Done" / "M" / "M" / "jars" / "old.jar").is_file()
        self.assertEqual(taken["gone"], {"Done": ["M/M-1+bf.1.zip", "M/M/jars/old.jar"]})
        self.assertEqual(restored, ["M/M-1+bf.2.zip", "M/M/mod_info.json"])
        self.assertTrue(kept)  # append-only: nothing is deleted from the copy
        self.assertEqual((result["verdict"], result["deleted_at_source"]["left_out"], result["deleted_at_source"]["recorded"]), ("RESTORED_OFFLINE", 2, True))

    def test_a_file_that_came_back_is_restored_again(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            jar = root / "Done" / "M" / "M" / "jars" / "old.jar"
            self._snap(root, dest, "s1")
            jar.unlink()
            self._snap(root, dest, "s2")
            _write(jar, "jar")
            back = self._snap(root, dest, "s3")
            restore_check(dest, base / "restored", source_root=root, quiet=True)
            there = (base / "restored" / "Done" / "M" / "M" / "jars" / "old.jar").is_file()
        self.assertEqual(back["gone"], {})
        self.assertTrue(there)

    def test_a_source_path_that_cannot_be_read_is_an_error_not_a_deletion(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            self._snap(root, dest, "s1")
            real = Path.lstat

            def denied(path, *args, **kwargs):
                if path.name == "old.jar" and "backup" not in path.parts:
                    raise PermissionError(13, "denied")
                return real(path, *args, **kwargs)

            from bridgeforge.state_snapshot import _gone

            with mock.patch.object(Path, "lstat", denied):
                gone, errors = _gone(root / "Done", dest / "current" / "Done")
        self.assertEqual(gone, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("cannot tell whether it was deleted", errors[0])

    def test_files_behind_a_link_whose_target_is_away_are_not_deleted(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            _write(base / "drive" / "sub" / "big.dat", "x")
            _write(base / "drive" / "sub" / "other.dat", "x")
            link_dir(base / "drive", root / "Done" / "M" / "linked")
            if not (root / "Done" / "M" / "linked" / "sub" / "big.dat").is_file():
                self.skipTest("no links here")
            self._snap(root, dest, "s1")
            if not (dest / "current" / "Done" / "M" / "linked" / "sub" / "big.dat").is_file():
                for name in ("big.dat", "other.dat"):  # this Python does not walk through the link; an earlier one copied them
                    _write(dest / "current" / "Done" / "M" / "linked" / "sub" / name, "x")
            (base / "drive").rename(base / "away")
            taken = self._snap(root, dest, "s2")
            self.assertEqual(taken["gone"], {})
            self.assertEqual(len(taken["errors"]), 1, taken["errors"])  # one for the link, not one for each file
            self.assertIn("a link whose target is not there now", taken["errors"][0])
            (base / "away").rename(base / "drive")
            (base / "drive" / "sub" / "big.dat").unlink()
            self.assertEqual(self._snap(root, dest, "s3")["gone"], {"Done": ["M/linked/sub/big.dat"]})

    def test_a_deleted_workspace_is_recorded_and_restored_only_when_asked(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            _write(root / "In operation" / "W2" / "working" / "mod_info.json", _info("w2"))
            self.assertEqual(self._snap(root, dest, "s1")["gone_sources"], [])
            shutil.rmtree(root / "In operation" / "W2")
            self._snap(root, dest, "s2")
            taken = self._snap(root, dest, "s3")  # named by every later snapshot, not only the first
            label = "In operation/W2/working"
            without = restore_check(dest, base / "without", source_root=root, quiet=True)
            restored = restore_check(dest, base / "with", source_root=root, quiet=True, with_deleted=True)
            self.assertEqual((taken["gone_sources"], taken["errors"]), ([label], []))
            self.assertFalse((base / "without" / "In operation" / "W2").exists())
            self.assertTrue((base / "with" / label / "mod_info.json").is_file())
            self.assertEqual([(r["deleted_at_source"]["sources"], r["deleted_at_source"]["sources_left_out"], r["verdict"]) for r in (without, restored)],
                             [([label], 1, "RESTORED_OFFLINE"), ([label], 0, "RESTORED_OFFLINE")])
            identity = dest / "snapshot-s3.json"
            data = json.loads(identity.read_text(encoding="utf-8"))
            for bad in (["../../outside"], "Done", [1]):
                _write(identity, json.dumps({**data, "gone_sources": bad}))
                with self.subTest(bad=bad), self.assertRaisesRegex(RestoreRefused, "list of deleted source folders is damaged"):
                    restore_check(dest, base / "bad", source_root=root, quiet=True, with_deleted=True)

    def test_a_source_that_could_not_be_looked_at_is_an_error_not_a_deletion(self) -> None:
        from bridgeforge.state_snapshot import _gone_sources

        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            self._snap(root, dest, "s1")
            current, label = dest / "current", "In operation/W/working"
            sources = {"Done": root / "Done"}
            gone, errors = _gone_sources(root, base / "home", sources, current)  # it is there, and was not read
            self.assertEqual((gone, len(errors)), ([], 1))
            self.assertIn("could not be read as a source folder", errors[0])
            with mock.patch.object(Path, "lstat", side_effect=PermissionError(13, "denied")):
                self.assertEqual(_gone_sources(root, base / "home", sources, current)[0], [])
            (root / "In operation").rename(base / "queue")
            link_dir(base / "queue", root / "In operation")
            (base / "queue").rename(base / "away")
            gone, errors = _gone_sources(root, base / "home", sources, current)
            self.assertEqual((gone, len(errors)), ([], 1), label)
            self.assertIn("a link whose target is not there now", errors[0])
            with self.assertRaisesRegex(ValueError, "is not a folder"):
                self._snap(root / "typo", dest, "s2")

    def test_a_snapshot_without_the_record_says_so_and_a_damaged_record_is_refused(self) -> None:
        with resolved_temp_dir() as base:
            root, dest = self._root(base)
            self._snap(root, dest, "s1")
            identity = dest / "snapshot-s1.json"
            data = json.loads(identity.read_text(encoding="utf-8"))
            _write(identity, json.dumps({key: value for key, value in data.items() if key != "gone"}))
            old = restore_check(dest, base / "old", source_root=root, quiet=True)
            _write(identity, json.dumps({**data, "gone": ["Done"]}))
            with self.assertRaisesRegex(RestoreRefused, "list of deleted files is damaged"):
                restore_check(dest, base / "damaged", source_root=root, quiet=True)
        self.assertEqual((old["verdict"], old["deleted_at_source"]["recorded"]), ("RESTORED_OFFLINE", False))
        self.assertIn("before deletions were recorded", old["deleted_at_source"]["note"])

    def test_archive_with_json_takes_the_snapshot_too(self) -> None:  # B9
        import io
        from contextlib import redirect_stdout

        from bridgeforge import cmd_archive

        args = mock.Mock(workspace=Path("W"), done=Path("Done"), json=True, readme_copy=False, policy=None, refresh=False, allow_unexplained=None)
        prepared = {"gate": {"allowed": True}, "standing_licence": None, "auto_explained": {}}
        out = io.StringIO()
        with mock.patch("bridgeforge.archive.prepare_archive", return_value=prepared), mock.patch("bridgeforge.archive.archive_mod", return_value={"archive": "Done/W"}), \
                mock.patch("bridgeforge.state_snapshot.snapshot_after_archive", return_value="snapshot X: 3 copied") as taken, redirect_stdout(out):
            code = cmd_archive._run_archive(args)
        self.assertEqual((code, taken.call_count, json.loads(out.getvalue())["snapshot"]), (0, 1, "snapshot X: 3 copied"))


class ResumeTests(unittest.TestCase):
    """B10: a resumed run kept results that no longer spoke of the same input."""

    def test_revive_queue_starts_over_for_another_core_or_draft_setting(self) -> None:
        from bridgeforge.revive_queue import revive_queue

        with resolved_temp_dir() as root:
            for name in ("A", "B"):
                _write(root / "queue" / name / "working" / "mod_info.json", _info(name))
            calls: list[str] = []

            def fake(workspace, **_kwargs):
                calls.append(workspace.name)
                if calls == ["A", "B"]:
                    raise KeyboardInterrupt
                return {"status": "UNATTENDED_DONE", "packets": []}

            with self.assertRaises(KeyboardInterrupt):
                revive_queue(root / "queue", vanilla_core=root / "RC9", quiet=True, revive_one=fake)
            revive_queue(root / "queue", vanilla_core=root / "RC10", quiet=True, revive_one=fake)
        self.assertEqual(calls, ["A", "B", "A", "B"])

    def _interrupted(self, run, changed, module: str, judge: str) -> tuple[list[str], dict]:
        """Run over Done/A and Done/B, stop at B, apply `changed`, run again: the mods judged, and the second result."""
        with resolved_temp_dir() as root:
            for name in ("A", "B"):
                _write(root / "Done" / name / name / "mod_info.json", _info(name))
            (root / "queue").mkdir()
            calls: list[str] = []

            def fake(folder, *_args):
                calls.append(folder.name)
                if calls == ["A", "B"]:
                    raise KeyboardInterrupt
                return {"mod": folder.name, "status": "CLEAN", "stale": None, "findings": [], "verdict": "CLEAN", "notes": [], "roots": [], "shipped": ""}

            with mock.patch(f"{module}.{judge}", side_effect=fake):
                with self.assertRaises(KeyboardInterrupt):
                    run(root / "Done", root / "queue")
                changed(root)
                return calls, run(root / "Done", root / "queue")
        raise AssertionError("not reached")

    def _runs(self):
        from bridgeforge.content_parity import content_parity

        yield lambda done, queue: done_audit(done, queue, quiet=True), "bridgeforge.done_audit", "audit_one"
        yield lambda done, queue: content_parity(done, queue, quiet=True), "bridgeforge.content_parity", "audit_done_folder"

    def test_an_archive_replaced_since_the_interruption_is_judged_again(self) -> None:
        for run, module, judge in self._runs():
            with self.subTest(module=module):
                calls, _result = self._interrupted(run, lambda root: _write(root / "Done" / "A" / "A" / "data" / "new.csv", "id\n"), module, judge)
                self.assertEqual(calls, ["A", "B", "A", "B"])

    def test_done_audit_reads_each_state_just_before_its_audit(self) -> None:
        from bridgeforge import done_audit as module

        with resolved_temp_dir() as root:
            for name in ("A", "B"):
                _write(root / "Done" / name / name / "mod_info.json", _info(name))
            (root / "queue").mkdir()
            order: list[str] = []
            real = module.tree_state
            with mock.patch.object(module, "tree_state", side_effect=lambda *roots: order.append(f"state {roots[0].name}") or real(*roots)), \
                    mock.patch.object(module, "audit_one", side_effect=lambda folder, *_a: order.append(f"audit {folder.name}")
                                      or {"mod": folder.name, "status": "CLEAN", "stale": None, "findings": []}):
                module.done_audit(root / "Done", root / "queue", quiet=True)
        # Twice each: with its workspace for a resumed run, and alone for `requalify`.
        self.assertEqual(order, ["state A", "state A", "audit A", "state B", "state B", "audit B"])

    def test_an_unchanged_archive_is_still_taken_from_the_checkpoint(self) -> None:
        for run, module, judge in self._runs():
            with self.subTest(module=module):
                calls, result = self._interrupted(run, lambda root: None, module, judge)
                self.assertEqual(calls, ["A", "B", "B"])
                self.assertNotIn("state", result["mods"][0])  # the checkpoint's own mark is not part of the result


class VersionTests(unittest.TestCase):
    """B11 and B12."""

    def test_a_failed_revise_leaves_the_version_and_the_next_one_bumps_once(self) -> None:
        with resolved_temp_dir() as root:
            fx = Fixture(root)
            info = fx.ws / "working" / "mod_info.json"
            before = info.read_bytes()
            for name in ("_migration_summary", "_save"):
                with self.subTest(step=name), mock.patch.object(revise, name, side_effect=OSError("disk full")), self.assertRaises(OSError):
                    fx.prepare()
                self.assertEqual(info.read_bytes(), before)
            _write(revise.revisions_dir(fx.ws) / f"{MOD_ID}-3.0_bf.1.json", json.dumps({"schema_version": 1, "state": "COMPLETE"}))
            with self.assertRaisesRegex(ReviseError, "already used"):
                fx.prepare()
            self.assertEqual(info.read_bytes(), before)
            (revise.revisions_dir(fx.ws) / f"{MOD_ID}-3.0_bf.1.json").unlink()
            self.assertEqual(fx.prepare()["new_version"], "3.0+bf.1")

    def test_revise_moves_the_build_tag_in_the_name(self) -> None:
        with resolved_temp_dir() as root:
            fx = Fixture(root, "3.0+bf.1")
            path = fx.ws / "working" / "mod_info.json"
            _write(path, path.read_text(encoding="utf-8").replace('"Radar"', '"Radar [BF r1]"'))
            journal = fx.prepare()
            name = json.loads(path.read_text(encoding="utf-8"))["name"]
        self.assertEqual((name, journal["mod_name"], journal["new_version"]), ("Radar [BF r2]", "Radar [BF r2]", "3.0+bf.2"))

    def test_a_failed_bump_leaves_the_version_and_the_report(self) -> None:
        with resolved_temp_dir() as root:
            working = root / "Mod" / "working"
            report = working / "reports" / "REVIVAL_REPORT.md"
            _write(working / "mod_info.json", _info("mod"))
            report.parent.mkdir()
            report.write_bytes("# Report by Andr\u00e9\n".encode("cp1252"))
            with self.assertRaisesRegex(ValueError, "not UTF-8"):
                bump_version(root / "Mod", "note", changelog=root / "CL.md")
            self.assertIn('"1.0"', (working / "mod_info.json").read_text(encoding="utf-8"))
            _write(report, "# Report\n")
            with mock.patch("bridgeforge.mod_changelog.add_entry", side_effect=OSError("locked")), self.assertRaises(OSError):
                bump_version(root / "Mod", "note", changelog=root / "CL.md")
            self.assertIn('"1.0"', (working / "mod_info.json").read_text(encoding="utf-8"))
            self.assertEqual(report.read_text(encoding="utf-8"), "# Report\n")
            self.assertEqual(bump_version(root / "Mod", "note", changelog=root / "CL.md")["new"], "1.0+bf.1")

    def test_the_previous_archive_is_found_under_another_folder_name(self) -> None:
        with resolved_temp_dir() as root:
            fx = Fixture(root, "3.0", archived=True)
            (fx.done / "Radar" / "Radar").rename(fx.done / "Radar" / "The Radar")
            (fx.ws / "working" / "data" / "hulls" / "radar_hull.ship").unlink()
            with self.assertRaisesRegex(ReviseError, "already archived"):
                fx.prepare(keep_version=True)
            journal = fx.prepare()
            result = archive_mod(fx.ws, fx.done, policy_path=fx.policy, today="2026-10-18", move_aside=True, allow_unexplained="a test of the previous archive's section")
            note = (fx.done / "Radar" / "ARCHIVE_NOTE.md").read_text(encoding="utf-8")
        self.assertEqual(journal["previous"]["version"], "3.0")
        self.assertTrue(journal["migration"]["required"])
        self.assertEqual(result["since_previous"]["removed"], ["data/hulls/radar_hull.ship"])
        self.assertIn("## Changes since the previous archive (3.0)", note)


    def test_another_mod_in_the_archive_folder_is_not_the_previous_archive(self) -> None:
        from bridgeforge.workspace_tools import previous_shipped_folder

        with resolved_temp_dir() as root:
            _write(root / "W" / "working" / "mod_info.json", _info("w"))
            for mod_id, name, taken in (("other", "Other", False), ("w", "Other", True), ("other", "W", True)):  # its own name is taken as before
                with self.subTest(mod_id=mod_id, name=name):
                    shutil.rmtree(root / "Done", ignore_errors=True)
                    _write(root / "Done" / "W" / name / "mod_info.json", _info(mod_id))
                    self.assertEqual(previous_shipped_folder(root / "Done" / "W", root / "W" / "working") is not None, taken)


class RemovedClassTests(unittest.TestCase):
    """B13: an old jar the game does not load hid a removed class from the migration check."""

    def test_only_jars_the_game_loads_provide_classes(self) -> None:
        for stray in ("build/x-old.jar", "scratch/x.jar", "jars/x-old.jar"):
            with self.subTest(stray=stray), resolved_temp_dir() as root:
                for side, entries in (("old", {"a/A.class": b"", "a/B.class": b""}), ("working", {"a/A.class": b""})):
                    _write(root / side / "mod_info.json", _info("m", jars=["Jars/x.jar"]))
                    _jar(root / side / "jars" / "x.jar", entries)
                _jar(root / "working" / stray, {"a/B.class": b""})
                self.assertEqual(removed_since(root / "old", root / "working")["classes"], ["a.B"])

    def test_without_a_jars_list_every_shipped_jar_counts(self) -> None:
        with resolved_temp_dir() as root:
            for side in ("old", "working"):
                _write(root / side / "mod_info.json", _info("m"))
                _jar(root / side / "jars" / "x.jar", {"a/A.class": b""})
                _write(root / side / "data" / "scripts" / "S.java", "class S {}")
            (root / "working" / "data" / "scripts" / "S.java").unlink()
            self.assertEqual(removed_since(root / "old", root / "working")["classes"], ["data.scripts.S"])


class FinalizeResumeTests(unittest.TestCase):
    def test_a_resume_after_the_archive_was_written_records_its_own_zip_and_finishes_the_copies(self) -> None:  # B14
        import bridgeforge.archive as archive

        with resolved_temp_dir() as root:
            fx = Fixture(root)
            strings = fx.ws / "working" / "data" / "strings"
            _write(strings / "descriptions.csv", "id,type,text1\na,SHIP,text\n")
            _write(fx.ws / "original" / "Radar" / "data" / "strings" / "descriptions.csv", "id,type,text1\na,SHIP,text\n")
            _write(fx.ws / "scratch" / "descriptions.csv.pre-bf-crafted", "id,type,text1\na,SHIP,text\n")
            revision = fx.prepare()["revision_id"]
            fx.test_and_accept()
            with mock.patch.object(archive, "write_readme_copies", side_effect=OSError("locked")), self.assertRaises(StepFailed):
                fx.finalize(revision)
            (fx.done / "Radar-3.0+bf.1.zip").unlink()  # as if it had stopped before this copy too
            with mock.patch.object(archive, "archive_mod", side_effect=AssertionError("archived twice")):
                step = fx.finalize(revision)["steps"]["archive"]
            zips = sorted(p.name for p in (fx.done / "Radar").glob("*.zip"))
            top = [p.name for p in fx.done.glob("*.zip")]
        self.assertEqual(Path(step["zip"]).name, "Radar-3.0+bf.1.zip")
        self.assertTrue(step["reconciled"])
        self.assertEqual(top, ["Radar-3.0+bf.1.zip"])
        self.assertIn("Radar-3.0+bf.1-original-descriptions.zip", zips)
        self.assertIn("Radar-3.0+bf.1-with-readme.zip", zips)


class ShippedJarTests(unittest.TestCase):
    """B15 and B16."""

    @unittest.skipUnless(os.name == "nt", "two spellings are two files where file names are case-sensitive")
    def test_a_jar_declared_in_another_case_is_collected_once(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", _info("m", jars=["Jars/X.jar", "jars//x.jar"]))
            _write(root / "jars" / "x.jar", "jar")
            self.assertEqual(sorted(_collect(root)), ["jars/x.jar", "mod_info.json"])
            _write(root / "mod_info.json", _info("m", jars=["build/z.jar", "Build/z.jar"]))  # in a folder the copy does not walk
            _write(root / "build" / "z.jar", "jar")
            self.assertEqual(sorted(_collect(root)), ["build/z.jar", "jars/x.jar", "mod_info.json"])

    def test_the_jars_line_the_game_reads_is_the_one_that_counts(self) -> None:
        with resolved_temp_dir() as root:
            for text in ('{\n"id":"m",\n#"jars":["build/old.jar"],\n"jars":["build/new.jar"],\n}\n',
                         '{\n"id" "broken",\n  # "jars":["build/old.jar"],\n"jars":["build/new.jar"]\n'):
                with self.subTest(text=text):
                    _write(root / "mod_info.json", text)
                    for name in ("old", "new"):
                        _write(root / "build" / f"{name}.jar", name)
                    self.assertEqual(sorted(_collect(root)), ["build/new.jar", "mod_info.json"])

    def test_a_declared_path_never_leaves_the_mod(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", _info("m", jars=["jars/../../secret.jar", "./jar/a.jar", 7]))
            self.assertEqual(_declared_jars(root / "mod_info.json"), ["jar/a.jar"])

    def test_one_broken_zip_is_a_packaging_problem_and_the_audit_goes_on(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("Broken", "Damaged", "Sound"):
                _write(root / "Done" / name / name / "mod_info.json", _info(name.lower()))
                _jar(root / "Done" / name / f"{name}-1.0.zip", {f"{name}/mod_info.json": _info(name.lower()).encode()})
            _write(root / "Done" / "Broken" / "Broken-1.0.zip", "not a zip")
            damaged = root / "Done" / "Damaged" / "Damaged-1.0.zip"
            damaged.write_bytes(damaged.read_bytes().replace(b'"damaged"', b'"dAmaged"'))  # stored bytes that no longer match their CRC
            (root / "queue").mkdir()
            result = {m["mod"]: m for m in done_audit(root / "Done", root / "queue", quiet=True)["mods"]}
        self.assertEqual({name: m["status"] for name, m in result.items()}, {"Broken": "PACKAGING", "Damaged": "PACKAGING", "Sound": "NO_CORE"})
        for name in ("Broken", "Damaged"):
            self.assertIn("cannot be read as a zip", result[name]["packaging"][0])


class KeptRecordTests(unittest.TestCase):
    def test_the_archive_keeps_the_records_a_restored_workspace_needs(self) -> None:  # B17
        from bridgeforge.bytecode.src_to_jar import read_ledger
        from bridgeforge.removals import add_removals, load_removals, make_entry

        with resolved_temp_dir() as root:
            fx = Fixture(root)
            working = fx.ws / "working"
            add_removals(working, [make_entry("files", item="data/old.csv", reason="replaced by the new table", source="owner", when="2026-10-01")])
            _write(working / "reports" / "src-to-jar.json", json.dumps({"schema_version": 1, "built": {"src/a/A.java": "ab"}}))
            archive_mod(fx.ws, fx.done, policy_path=fx.policy, today="2026-10-01")
            restore_from_done(fx.done / "Radar", root / "queue")
            restored = root / "queue" / "Radar" / "working"
            self.assertEqual(read_ledger(restored), {"src/a/A.java": "ab"})
            self.assertEqual(load_removals(restored), load_removals(working))

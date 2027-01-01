"""ROADMAP-3 item 106.3, row B17: files and records that lost lines, line ends or a byte order mark on the way."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import explain_proofs, migrate, mod_changelog
from bridgeforge.build import package_compiled_jar, run_compile
from bridgeforge.descriptions import CREDITS_FILE, apply_draft, rebuild_original_descriptions_copy
from bridgeforge.models import TargetProfile
from bridgeforge.move_machine import relocate
from bridgeforge.workspace import create_workspace
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write


class RelocateTests(unittest.TestCase):
    def test_line_ends_and_a_byte_order_mark_survive(self) -> None:
        with resolved_temp_dir() as root:
            files = {root / "config" / "x.psd1": b"@{\r\n Root = 'C:\\Old'\r\n}\r\n", root / "In operation" / "_rig" / "run.bat": b"@echo off\r\ncd C:\\Old\r\n",
                     root / "bridgeforge-state" / "s.json": b'\xef\xbb\xbf{\r\n"root": "C:\\\\Old"}\r\n'}
            for path, data in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            result = relocate(root, "C:\\Old", "D:\\New", apply=True)
            after = {path: path.read_bytes() for path in files}
        self.assertEqual(sum(change["applied"] for change in result["changes"]), 3)
        self.assertEqual(after, {path: data.replace(b"C:", b"D:").replace(b"Old", b"New") for path, data in files.items()})


class ModChangelogTests(unittest.TestCase):
    def test_later_lines_of_an_entry_survive_two_assembles(self) -> None:
        with resolved_temp_dir() as root:
            path = root / "MOD_CHANGELOG.md"
            mod_changelog.add_entry("Radar", "Fixed the ring.\nIt spawned twice.\n\nEvidence: the log.", version="1", day="2026-10-01", path=path)
            mod_changelog.assemble(path)
            mod_changelog.add_entry("Other", "Archived.", day="2026-10-02", path=path)
            mod_changelog.assemble(path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("- **Radar** 1: Fixed the ring.\nIt spawned twice.\n\nEvidence: the log.\n", text)
        self.assertIn("- **Other**: Archived.", text)

    def test_a_fragment_that_is_no_entry_is_left_where_it_is(self) -> None:
        with resolved_temp_dir() as root:
            path = root / "MOD_CHANGELOG.md"
            stray = mod_changelog.fragments_dir(path) / "2026-10-01-note.md"
            _write(stray, "Written by hand, no bullet.\n")
            mod_changelog.add_entry("Radar", "Fixed.", day="2026-10-01", path=path)
            folded = mod_changelog.assemble(path)
            self.assertEqual((len(folded), stray.name in folded, stray.is_file()), (1, False, True))
            self.assertEqual(mod_changelog.pending_fragments(path), [stray])

    def test_the_repositorys_own_changelog_reads_back_unchanged(self) -> None:
        text = mod_changelog.DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertEqual(mod_changelog.render(mod_changelog._parse(text)), text)


class DescriptionsTests(unittest.TestCase):
    AUTHOR = "id,type,text1\r\n#old,SHIP,off\r\nold,SHIP,\"By the\r\nauthor\"\r\n"

    def _applied(self, root: Path) -> Path:
        ws = root / "Mod"
        _write(ws / "working" / "mod_info.json", '{"id": "x", "name": "X"}')
        _write(ws / "working" / "data" / "strings" / "descriptions.csv", self.AUTHOR)
        _write(root / "draft.md", "| `new` | SHIP | A hull. |\n| `old` | WEAPON | A gun. |\n")
        apply_draft(ws, root / "draft.md")
        return ws

    def _alt(self, ws: Path) -> str:
        alt = rebuild_original_descriptions_copy(ws)
        assert alt is not None
        return (alt / "data" / "strings" / "descriptions.csv").read_bytes().decode("utf-8")

    def test_the_credits_have_plain_crlf_line_ends(self) -> None:
        with resolved_temp_dir() as root:
            data = (self._applied(root) / "working" / CREDITS_FILE).read_bytes()
        self.assertNotIn(b"\r\r\n", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))

    def test_a_later_repair_of_the_authors_rows_reaches_the_author_only_copy(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._applied(root)
            before = self._alt(ws)
            current = ws / "working" / "data" / "strings" / "descriptions.csv"
            _write(current, current.read_bytes().decode("utf-8").replace("By the", "Repaired, by the"))
            after = self._alt(ws)
        self.assertEqual(before, self.AUTHOR)
        self.assertEqual(after, self.AUTHOR.replace("By the", "Repaired, by the"))  # no crafted row, the comment and CRLF kept

    def test_a_row_filled_by_us_is_not_the_authors_in_the_author_only_copy(self) -> None:
        with resolved_temp_dir() as root:
            ws = root / "Mod"
            current = ws / "working" / "data" / "strings" / "descriptions.csv"
            saved = "id,type,text1,notes\r\nblank,SHIP,,n\r\ntaken,SHIP,Author words,\r\nkept,SHIP,By the author,\r\nlast,SHIP,,"
            _write(ws / "working" / "mod_info.json", '{"id": "x", "name": "X"}')
            _write(ws / "scratch" / "descriptions.csv.pre-bf-crafted", saved)
            _write(ws / "working" / CREDITS_FILE, "- SHIP         taken\r\n")
            _write(current, "id,type,text1,notes\r\nblank,SHIP,Ours,n\r\ntaken,SHIP,Ours too,\r\nkept,SHIP,Repaired,\r\nlast,SHIP,Ours,\r\nnew,SHIP,Ours,\r\n")
            self.assertEqual(self._alt(ws), saved.replace("By the author", "Repaired") + "\r\n")

    def test_an_author_row_the_current_file_lost_keeps_the_saved_file(self) -> None:
        with resolved_temp_dir() as root:
            ws = self._applied(root)
            _write(ws / "working" / "data" / "strings" / "descriptions.csv", "id,type,text1\r\nnew,SHIP,A hull.\r\n")
            self.assertEqual(self._alt(ws), self.AUTHOR)


class ExtractionTests(unittest.TestCase):
    def test_half_an_extraction_is_not_taken_as_the_original_next_time(self) -> None:
        with resolved_temp_dir() as root:
            (root / "original").mkdir()
            with zipfile.ZipFile(root / "original" / "Mod.zip", "w") as archive:
                archive.writestr("Mod/mod_info.json", "{}")
                archive.writestr("Mod/data/x.csv", "id\n")
            real, calls = explain_proofs.read_limited, []

            def failing(archive, info):
                calls.append(info)
                if len(calls) == 2:
                    raise OSError("disk full")
                return real(archive, info)

            with mock.patch.object(explain_proofs, "read_limited", side_effect=failing):
                said = explain_proofs.prepare_for_audit(root)
            extracted = root / "scratch" / "original-extracted"
            self.assertFalse(extracted.exists())
            self.assertIn("could not be extracted whole", said[0])
            again = explain_proofs.prepare_for_audit(root)
            self.assertIn("(2 files)", again[0])
            self.assertTrue((extracted / "Mod" / "Mod" / "data" / "x.csv").is_file())
            self.assertEqual([p.name for p in (root / "scratch").iterdir()], ["original-extracted"])


class CompiledClassesTests(unittest.TestCase):
    def test_the_class_of_a_deleted_source_is_not_packaged(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no javac on PATH")
        with resolved_temp_dir() as base:
            _write(base / "mod" / "mod_info.json", '{"id": "m"}')
            root = create_workspace(base / "mod", base / "ws")
            source, classes = root / "working-copy" / "src" / "Kept.java", root / "build" / "classes"
            _write(source, "class Kept {}\n")
            with zipfile.ZipFile(root / "working-copy" / "x.jar", "w") as jar:
                jar.writestr("readme.txt", "x")
            _write(classes / "Deleted.class", "old")
            _write(classes / "notes.txt", "not a class")
            _write(root / "build-profile.json", json.dumps({"jdk": {"javac": javac}, "classes_directory": str(classes),
                                                            "command_preview": ["javac", "-encoding", "UTF-8", "-d", str(classes), str(source)]}))
            self.assertTrue(run_compile(root)["success"])
            manifest = package_compiled_jar(root, "x.jar")
            with zipfile.ZipFile(manifest["output"]) as jar:
                names = sorted(jar.namelist())
            self.assertEqual(names, ["Kept.class", "readme.txt"])
            self.assertTrue((classes / "notes.txt").is_file())


class MigrationBytesTests(unittest.TestCase):
    def _workspace(self, base: Path, data: bytes) -> tuple[Path, Path]:
        (base / "mod").mkdir()
        (base / "mod" / "mod_info.json").write_bytes(data)
        root = create_workspace(base / "mod", base / "ws")
        return root, root / "working-copy" / "mod_info.json"

    def test_an_applied_plan_keeps_line_ends_and_the_byte_order_mark(self) -> None:
        for data in (b'{\n  "id": "m",\n  "gameVersion": "0.9a"\n}\n', b'\xef\xbb\xbf{\r\n  "id": "m",\r\n  "gameVersion": "0.9a"\r\n}\r\n'):
            with self.subTest(data=data), resolved_temp_dir() as base:
                root, path = self._workspace(base, data)
                with mock.patch.object(migrate, "analyze_sources", return_value=[]):
                    plan = migrate.build_plan(root, TargetProfile("0.98.5a-RC10", 17))
                [change] = plan["migrations"]
                migrate.apply_plan(root, {change["rule_id"]})
                self.assertEqual(path.read_bytes(), data.replace(b"0.9a", b"0.98.5a-RC10"))
                self.assertEqual(migrate.sha256_file(path), change["after_sha256"])

    def test_a_plan_that_lost_the_exact_bytes_is_refused(self) -> None:
        with resolved_temp_dir() as base:
            root, path = self._workspace(base, b'{\r\n  "gameVersion": "0.9a"\r\n}\r\n')
            with mock.patch.object(migrate, "analyze_sources", return_value=[]):
                [change] = migrate.build_plan(root, TargetProfile("0.98.5a-RC10", 17))["migrations"]
            plan = json.loads((root / "migration-plan.json").read_text(encoding="utf-8"))
            plan["migrations"][0]["before_content"] = change["before_content"].replace("\r\n", "\n")
            _write(root / "migration-plan.json", json.dumps(plan))
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "Re-plan"):
                migrate.apply_plan(root, {change["rule_id"]})
            self.assertEqual(path.read_bytes(), before)

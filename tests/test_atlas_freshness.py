"""ROADMAP-3 106.3, area 6: the atlas answers from what is there now, and re-reads what a changed file or reader touches."""
from __future__ import annotations

import ast
import importlib
import io
import json
import shutil
import sqlite3
import unittest
import zipfile
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import bridgeforge
from bridgeforge.atlas import atlas, atlas_sweep, atlas_unread
from bridgeforge.atlas.atlas_report import id_data
from bridgeforge.atlas.atlas_rules import forecast
from bridgeforge.cli import main
from tests.test_atlas import build, class_bytes, make_mod, make_vanilla, temp_root, write

HULLS = "data/hulls/ship_data.csv"


def hull(ident: str, name: str = "W") -> dict[str, str]:
    return {HULLS: f"name,id\n{name},{ident}\n"}


class GoneModTests(unittest.TestCase):
    def test_a_moved_mod_is_found_at_its_new_place_and_a_deleted_one_no_longer_answers(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "moved", hull("h1"), folder="aaa")
            make_mod(root / "mods", "deleted", hull("h1"))
            db, _ = build(root)
            (root / "mods" / "aaa").rename(root / "mods" / "zzz")
            shutil.rmtree(root / "mods" / "deleted")
            _, stats = build(root)
            conn = atlas.connect(db)
            (row,) = atlas.latest_mods(conn)
            self.assertEqual((stats["unchanged"], stats["gone"], row["folder"], row["path"]), (1, 1, "zzz", str(root / "mods" / "zzz")))
            self.assertEqual(list(id_data(conn, "h1")["mods"]), ["moved"])
            with self.assertRaisesRegex(atlas.AtlasError, "indexed before, but gone since: deleted 1.0"):
                atlas.resolve_mods(conn, ["deleted"])
            make_mod(root / "mods", "deleted", hull("h1"))
            _, back = build(root)
            self.assertEqual((back["gone"], {m["id"] for m in atlas.latest_mods(atlas.connect(db))}), (0, {"moved", "deleted"}))

    def test_a_lower_version_in_the_same_folder_is_the_one_answered_from(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "g", hull("new_hull"), version="1.10")
            db, _ = build(root)
            make_mod(root / "mods", "g", hull("old_hull"), version="1.9")
            build(root)
            conn = atlas.connect(db)
            self.assertEqual([(m["id"], m["version"]) for m in atlas.latest_mods(conn)], [("g", "1.9")])
            self.assertEqual((list(id_data(conn, "old_hull")["mods"]), id_data(conn, "new_hull")["mods"]), (["g"], {}))

    def test_what_a_build_did_not_look_at_or_could_not_read_is_not_gone(self) -> None:
        with temp_root() as root:
            make_mod(root / "here", "a", hull("h1"))
            make_mod(root / "elsewhere", "b", hull("h2"))
            original = make_mod(root / "here" / "deep" / "x" / "y", "c", hull("h3"))  # below what a build of here/ walks
            db = root / "a.sqlite"
            atlas.build_atlas([root / "here", root / "elsewhere", original], db, quiet=True)
            shutil.rmtree(root / "elsewhere")
            stats = atlas.build_atlas([root / "here"], db, quiet=True)
            self.assertEqual(stats["gone"], 0)
            self.assertEqual(atlas.build_atlas([root / "elsewhere"], db, quiet=True)["gone"], 0)  # the root is not there: a drive, perhaps
            shutil.rmtree(root / "here" / "a")
            with mock.patch.object(atlas, "_discover_all", return_value=[(root / "here", False, "PermissionError: denied")]):
                self.assertEqual(atlas.build_atlas([root / "here"], db, quiet=True)["gone"], 0)

    def test_the_default_build_forgets_a_workspace_that_is_gone_from_in_operation(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            for name in ("one", "two"):
                make_mod(root / "In operation" / name / "working", name, hull(name), folder=".")
            args = ["atlas", "build", "--base", str(root), "--db", str(root / "a.sqlite")]
            with mock.patch("bridgeforge.atlas.atlas_report.default_vanilla", return_value=(None, "none")):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(main([*args, "--quiet"]), 0)
                shutil.rmtree(root / "In operation" / "two")
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(main([*args, "--quiet"]), 0)
        self.assertIn("gone=1", out.getvalue())
        self.assertIn("two 1.0", err.getvalue())


    def test_a_mod_info_that_cannot_be_read_does_not_show_that_the_mod_is_gone(self) -> None:
        with temp_root() as root:
            mod = make_mod(root / "mods", "a", hull("h1"))
            make_mod(root / "mods", "b", hull("h1"))
            db, _ = build(root)
            good = (mod / "mod_info.json").read_text(encoding="utf-8")
            write(mod / "mod_info.json", '{"id": "a", ')
            err = io.StringIO()
            with redirect_stderr(err):
                _, stats = build(root, quiet=False)
            self.assertEqual((stats["gone"], [entry["kept"] for entry in stats["unreadable_folders"]]), (0, [["a 1.0"]]))
            self.assertIn("mod_info.json is not readable JSON", err.getvalue())
            self.assertEqual(sorted(id_data(atlas.connect(db), "h1")["mods"]), ["a", "b"])
            write(mod / "mod_info.json", "{}")  # no id: it does not name another mod
            self.assertEqual(build(root)[1]["gone"], 0)
            write(mod / "mod_info.json", good.replace('"a"', '"other"', 1))  # readable, and another mod
            self.assertEqual(build(root)[1]["gone_mods"], [f"a 1.0 ({mod})"])
            (root / "mods" / "b" / "mod_info.json").unlink()
            self.assertEqual(build(root)[1]["gone"], 1)

    def test_the_untouched_original_and_vanilla_are_no_gone_mods(self) -> None:
        with temp_root() as root:
            work = make_mod(root / "work", "a", hull("new"))
            original = make_mod(root / "original", "a", hull("old"))
            core, db = make_vanilla(root), root / "a.sqlite"
            atlas.build_atlas([core, work], db, True, [original])
            stats = atlas.build_atlas([work], db, quiet=True, covered=[root])
            self.assertEqual(stats["gone_mods"], [])
            shutil.rmtree(core)  # only another core takes vanilla's place
            shutil.rmtree(original)
            self.assertEqual(atlas.build_atlas([work], db, quiet=True, covered=[root])["gone_mods"], [f"a 1.0+original ({original})"])

    def test_an_id_only_a_gone_mod_defined_is_no_longer_a_known_id(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "owner", hull("lost_hull"))
            make_mod(root / "mods", "user", {"data/scripts/A.java": 'package data.scripts; class A { String a = "lost_hull"; }'})
            db, _ = build(root)
            self.assertEqual(list(id_data(atlas.connect(db), "lost_hull")["mods"]), ["owner", "user"])
            shutil.rmtree(root / "mods" / "owner")
            build(root)
            self.assertEqual(id_data(atlas.connect(db), "lost_hull")["mods"], {})

    def test_a_folder_whose_name_starts_with_a_roots_name_is_not_under_it(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "a", hull("h1"))
            make_mod(root / "mods2", "b", hull("h2"))
            db = root / "a.sqlite"
            atlas.build_atlas([root / "mods", root / "mods2"], db, quiet=True)
            shutil.rmtree(root / "mods2" / "b")
            self.assertEqual(atlas.build_atlas([root / "mods"], db, quiet=True)["gone"], 0)


class UnfinishedTests(unittest.TestCase):
    def test_a_build_cut_short_is_said_in_every_answer_until_one_finishes(self) -> None:
        with temp_root() as root:
            for name in ("a", "b"):
                make_mod(root / "mods", name, {**hull(name), "data/scripts/A.java": f'package {name}; class A {{ String a = "wolf"; }}'})
            make_vanilla(root)
            db, _ = build(root)
            whole = forecast(atlas.connect(db), atlas.resolve_mods(atlas.connect(db), ["a"]))["verdicts"]["a"]["status"]
            self.assertEqual(whole, "no static conflicts found")
            write(root / "mods/a/data/scripts/A.java", 'package a; class A { String b = "wolf"; }')
            with mock.patch.object(atlas, "resolve_references", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                build(root)
            conn = atlas.connect(db)
            self.assertNotIn("a", id_data(conn, "wolf")["mods"])  # what the warning is for: `a` still names it
            self.assertIn("did not finish", forecast(conn, atlas.resolve_mods(conn, ["a"]))["verdicts"]["a"]["status"])
            for command in (["id", "wolf"], ["show", "a"]):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(main(["atlas", *command, "--db", str(db)]), 0)
                self.assertIn("the last build did not finish", err.getvalue())
            conn.close()
            build(root)
            conn = atlas.connect(db)
            self.assertEqual((atlas_unread.not_read(conn, atlas.latest_mods(conn)), "a" in id_data(conn, "wolf")["mods"]), ({}, True))


class CopyTests(unittest.TestCase):
    def test_a_replaced_archive_is_not_indexed_and_two_differing_copies_are_named(self) -> None:
        with temp_root() as root:
            make_mod(root / "Done" / "_replaced-2026-11-17", "m", hull("replaced"))
            make_mod(root / "Done" / "Mod", "m", hull("current"))
            work = make_mod(root / "In operation" / "M", "m", hull("newer_work"), folder="working")
            twin = root / "rig" / "m"
            shutil.copytree(root / "Done" / "Mod" / "m", twin)
            db, err = root / "a.sqlite", io.StringIO()
            with redirect_stderr(err):
                stats = atlas.build_atlas([root / "Done", work, root / "rig"], db)
            conn = atlas.connect(db)
            self.assertEqual([r["id"] for r in conn.execute("SELECT id FROM facts WHERE kind = 'hull'")], ["current"])
            self.assertEqual(stats["duplicates"], 2)
            (copy,) = stats["differing_copies"]
            self.assertEqual((copy["indexed"], copy["ignored"], copy["difference"]), (str(root / "Done" / "Mod" / "m"), str(work), HULLS))
            self.assertIn("DIFFERS from the indexed one", err.getvalue())

    def test_a_row_from_a_replaced_archive_is_gone_at_the_next_build(self) -> None:
        with temp_root() as root:
            old = make_mod(root / "Done" / "_previous", "m", hull("h"))
            db = root / "a.sqlite"
            atlas.build_atlas([old], db, quiet=True)  # as the builds before 106.3 did
            self.assertEqual(atlas.build_atlas([root / "Done"], db, quiet=True)["gone"], 1)


class LayoutTests(unittest.TestCase):
    def test_an_older_atlas_asks_for_a_rebuild_and_the_build_keeps_its_runs(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "a", hull("h"))
            db, _ = build(root)
            with closing(sqlite3.connect(db)) as conn, conn:  # the layout before 106.3
                conn.executescript("DROP TABLE gone_mods; PRAGMA user_version = 0;"
                                   "CREATE TABLE runtime (test TEXT, probe TEXT, chk TEXT, status TEXT, subject TEXT, detail TEXT);"
                                   "INSERT INTO runtime VALUES ('T', '1', 'market-supply', 'OK', 'x', 'y')")
                conn.row_factory = sqlite3.Row
                with self.assertRaisesRegex(atlas.AtlasError, "rebuild needed"):
                    atlas.latest_mods(conn)  # opened without `connect`, as `gene collisions` does
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(main(["atlas", "id", "h", "--db", str(db)]), 2)
            self.assertIn("rebuild needed, run `bridgeforge atlas build`", err.getvalue())
            build(root)
            conn = atlas.connect(db)
            self.assertEqual((conn.execute("SELECT COUNT(*) FROM runtime").fetchone()[0], len(atlas.latest_mods(conn))), (1, 1))

    def test_a_newer_layout_and_a_file_that_is_no_database_are_refused(self) -> None:
        with temp_root() as root:
            db, _ = build(root)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute(f"PRAGMA user_version = {atlas.SCHEMA_VERSION + 1}")
            with self.assertRaisesRegex(atlas.AtlasError, "newer bridgeforge"):
                atlas.connect(db)
            write(root / "x.sqlite", "not a database, but long enough to be looked at by sqlite" * 20)
            with self.assertRaisesRegex(atlas.AtlasError, "not an atlas"):
                atlas.connect(root / "x.sqlite")


    def test_a_database_another_command_holds_is_in_use_not_damaged(self) -> None:
        with temp_root() as root:
            make_mod(root / "mods", "a")
            db, _ = build(root)
            real = sqlite3.connect
            with closing(sqlite3.connect(db)) as other:
                other.execute("BEGIN EXCLUSIVE")
                with mock.patch.object(atlas.sqlite3, "connect", lambda path: real(path, timeout=0.05)), \
                        self.assertRaisesRegex(atlas.AtlasError, "in use by another command"):
                    atlas.connect(db)


class HashTests(unittest.TestCase):
    def test_scripts_and_jars_in_a_folder_named_graphics_or_native_are_hashed(self) -> None:
        with temp_root() as root:
            script, jar = "data/scripts/graphics/A.java", "native/m.jar"
            mod = make_mod(root, "a", {script: "package a; class A {}", "graphics/ui/x.json": "{}", "mod_info.json": json.dumps(
                {"id": "a", "version": "1", "jars": [jar]}), jar: "one"})
            before = atlas.mod_hash(mod)
            write(mod / "graphics/ui/x.json", '{"a": 1}')  # nothing reads it
            self.assertEqual(atlas.mod_hash(mod), before)
            write(mod / script, "package a; class Other {}")
            changed = atlas.mod_hash(mod)
            self.assertNotEqual(changed, before)
            write(mod / jar, "another")
            self.assertNotEqual(atlas.mod_hash(mod), changed)

    def test_the_digest_covers_every_module_the_extractors_import(self) -> None:
        package = Path(bridgeforge.__file__).parent
        # None of them reads a mod: version_order.py only picks the newest copy when the atlas is asked, from versions already stored.
        no_facts = {"progress.py", "targets.py", "source_paths.py", "parallel.py", "version_order.py"}
        readers = ("atlas", "atlas_census", "atlas_census_libs", "atlas_census_save", "atlas_class_names", "atlas_classfile", "atlas_code",
                   "atlas_constants", "atlas_data", "atlas_jar", "atlas_links", "atlas_registrations")
        found = set()
        for name in readers:
            module = importlib.import_module(f"bridgeforge.atlas.{name}")
            for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
                if not isinstance(node, ast.ImportFrom):
                    continue
                source = importlib.import_module("." * node.level + (node.module or ""), "bridgeforge.atlas")
                if not source.__name__.startswith("bridgeforge"):
                    continue
                for item in node.names:
                    thing = getattr(source, item.name, None) or importlib.import_module(f"{source.__name__}.{item.name}")
                    owner = getattr(thing, "__module__", None) or (thing.__name__ if hasattr(thing, "__file__") else source.__name__)
                    owner = owner if owner.startswith("bridgeforge") else source.__name__  # a constant, or a compiled pattern
                    found.add(Path(importlib.import_module(owner).__file__).relative_to(package).as_posix())
        outside = {path for path in found if not path.startswith("atlas/")}
        self.assertEqual(sorted(outside - no_facts - set(atlas.EXTRACTOR_SOURCES)), [])
        self.assertEqual([name for name in atlas.EXTRACTOR_SOURCES if not (package / name).is_file()], [])

    def test_a_change_in_a_shared_reader_changes_the_digest(self) -> None:
        with temp_root() as root:
            write(root / "atlas" / "atlas.py", "x = 1\n")
            reader = write(root / "game_csv.py", "x = 1\n")
            with mock.patch.object(atlas, "__file__", str(root / "atlas" / "atlas.py")):
                before = atlas._extractor_digest()
                reader.write_text("x = 2\n", encoding="utf-8")
                self.assertNotEqual(atlas._extractor_digest(), before)


class SweepResumeTests(unittest.TestCase):
    def test_an_interrupted_sweep_starts_over_when_the_atlas_changed_and_resumes_when_not(self) -> None:
        real = atlas_sweep.forecast

        def interrupted(conn, checkpoint: Path) -> None:
            with mock.patch.object(atlas_sweep, "forecast", side_effect=[real(conn, atlas.resolve_mods(conn, ["s1"]), atlas.group_mods(conn, "aotd")),
                                                                         KeyboardInterrupt]), self.assertRaises(KeyboardInterrupt):
                atlas_sweep.sweep(conn, "aotd", checkpoint, quiet=True)

        with temp_root() as root:
            make_mod(root / "mods", "aotd_x", hull("h1"))
            for name in ("s1", "s2"):
                make_mod(root / "mods", name, hull(name))
            db, _ = build(root)
            conn, checkpoint = atlas.connect(db), root / "out" / "sweep.partial.jsonl"
            interrupted(conn, checkpoint)
            with mock.patch.object(atlas_sweep, "forecast", side_effect=real) as again:
                rows = atlas_sweep.sweep(conn, "aotd", checkpoint, quiet=True)["rows"]
            self.assertEqual((again.call_count, len(rows)), (1, 2))
            for change in ("INSERT INTO gone_mods VALUES ('x', '1', 'today')", "INSERT INTO runtime VALUES ('T', '1', 'c', 'FAIL', 's', 'd')"):
                interrupted(conn, checkpoint)
                with conn:
                    conn.execute(change)
                with mock.patch.object(atlas_sweep, "forecast", side_effect=real) as again:
                    atlas_sweep.sweep(conn, "aotd", checkpoint, quiet=True)
                self.assertEqual(again.call_count, 2, change)
            interrupted(conn, checkpoint)
            conn.close()
            make_mod(root / "mods", "s1", hull("h1", "Other"))
            build(root)
            rows = atlas_sweep.sweep(atlas.connect(db), "aotd", checkpoint, quiet=True)["rows"]
            self.assertEqual([r["status"] for r in rows], ["NEEDS PATCH (MANUAL findings)", "no static conflicts found"])


class UnlistedJarTests(unittest.TestCase):
    def test_a_jar_mod_info_does_not_name_is_never_loaded_so_it_gives_no_facts(self) -> None:
        with temp_root() as root:
            make_vanilla(root)
            caller = class_bytes("a/A", calls=("getSector",))
            for name, jars in (("listed", ["m.jar"]), ("unlisted", None)):
                mod = make_mod(root / "mods", name, {"mod_info.json": json.dumps({"id": name, "version": "1", **({"jars": jars} if jars else {})})})
                with zipfile.ZipFile(mod / "m.jar", "w") as jar:
                    jar.writestr("a/A.class", caller)
            db, _ = build(root)
            conn = atlas.connect(db)
            self.assertEqual([r["mod"] for r in conn.execute("SELECT mod FROM facts WHERE kind = 'class' AND mod != 'vanilla'")], ["listed"])
            self.assertEqual({r["mod"] for r in conn.execute("SELECT mod FROM census WHERE area != 'link'")} - {"listed"}, set())
            (note,) = conn.execute("SELECT mod, id, evidence FROM facts WHERE action = 'not-loaded'").fetchall()
            self.assertEqual((note["mod"], note["id"]), ("unlisted", "m.jar"))


if __name__ == "__main__":
    unittest.main()

"""Item 106.3, area 1: faults the whole-repository review found in the table, encoding and file writers. Each test names its row
(A1-A16) in docs/WHOLE_REPO_REVIEW_LOG.md; the Java, jar and translation rows are in test_review_106_3_code_rewriters.py."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.conversion_checks import vanilla_row_overrides
from bridgeforge.cli import main
from bridgeforge.fixers import FileChange, FixPlan, FixerError, apply_fix, compute_fix
from bridgeforge.game_csv import loader_rows
from bridgeforge.hand_remove import RemoveError, find_references, remove_files
from bridgeforge.strip_plan import vendor_copy
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

INFO = '{"id":"demo","name":"Demo","version":"1.0","gameVersion":"0.98a-RC8"}'
SHIPS = "data/hulls/ship_data.csv"


def _mod(root: Path, files: dict[str, str | bytes]) -> Path:
    mod = root / "mod"
    for name, content in {"mod_info.json": INFO, **files}.items():
        path = mod / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return mod


def _fixed(finding: str, files: dict[str, str | bytes], result: str, options: dict | None = None) -> tuple[str, list[str]]:
    """The text of `result` after the fix, and the plan's notes."""
    with resolved_temp_dir() as root:
        mod = _mod(root, files)
        plan = compute_fix(mod, finding, options or {})
        apply_fix(plan)
        return (mod / result).read_bytes().decode("utf-8"), plan.notes


class SuppliesColumnTests(unittest.TestCase):
    """A1."""
    FIX = "ship-data-supplies-legacy-column"
    HULL = '{"hullId":"%s","hullSize":"FRIGATE"}'

    def test_a_commented_out_hull_stays_commented_out_and_no_cell_is_lost(self) -> None:
        table = ('name,id,supplies/day\r\n#"Old Ship",old_hull,3\r\n"New, Ship",new_hull,3,keepme\r\nShort,short_hull\r\n\r\n"Two\r\nLines",two_hull,2\r\n')
        files = {SHIPS: table, **{f"data/hulls/{h}.ship": self.HULL % h for h in ("old_hull", "new_hull", "two_hull")}}
        text, notes = _fixed(self.FIX, files, SHIPS)
        self.assertEqual(text, ('name,id,supplies/day,supplies/rec,supplies/mo\r\n#"Old Ship",old_hull,3\r\n"New, Ship",new_hull,3,9,9,keepme\r\n'
                                'Short,short_hull,,,\r\n\r\n"Two\r\nLines",two_hull,2,6,6\r\n'))
        self.assertEqual([row["id"] for row in loader_rows(text)], ["new_hull", "short_hull", "two_hull"])
        self.assertEqual(notes, [])

    def test_a_hull_left_blank_is_named(self) -> None:
        files = {SHIPS: "name,id,supplies/day\nA,a,3\nB,b,3\n", "data/hulls/a.ship": self.HULL % "a"}
        text, notes = _fixed(self.FIX, files, SHIPS)
        self.assertEqual(text, "name,id,supplies/day,supplies/rec,supplies/mo\nA,a,3,9,9\nB,b,3,,\n")
        self.assertEqual(len(notes), 1)
        self.assertIn("b (no readable hull size", notes[0])


class ProcgenRowTests(unittest.TestCase):
    """A2."""
    PLANETS = "data/campaign/procgen/planet_gen_data.csv"

    def _run(self, own: str) -> tuple[str, list[str]]:
        with resolved_temp_dir() as root:
            mod, core = _mod(root, {self.PLANETS: own}), root / "core"
            _write(core / self.PLANETS, "id,category,frequency,probOrbits,newcol\nbarren,cat_barren,10,5,7\n")
            plan = compute_fix(mod, "procgen-planet-row-missing", {"vanilla_core": core, "type_id": "mine", "from_vanilla_id": "barren"})
            apply_fix(plan)
            return (mod / self.PLANETS).read_bytes().decode("utf-8"), plan.notes

    def test_the_row_follows_the_mods_own_columns_and_line_ends(self) -> None:
        text, notes = self._run("id,frequency,category,probOrbits\r\nother,1,cat_x,2")
        self.assertEqual(text, "id,frequency,category,probOrbits\r\nother,1,cat_x,2\r\nmine,0,cat_barren,5\r\n")
        self.assertIn("newcol", notes[0])

    def test_a_table_whose_first_line_is_no_header_is_refused(self) -> None:
        with self.assertRaisesRegex(FixerError, "by hand"):
            self._run("other,1,cat_x,2\n")

    def test_an_empty_table_gets_vanillas_header(self) -> None:
        self.assertEqual(self._run("")[0].splitlines(), ["id,category,frequency,probOrbits,newcol", "mine,cat_barren,0,5,7"])


class VendorCopyRowTests(unittest.TestCase):
    """A3."""
    MODS = "data/hullmods/hull_mods.csv"

    def _run(self, target: str | None, apply: bool = True) -> tuple[dict, str]:
        with resolved_temp_dir() as root:
            _write(root / "provider/mod_info.json", '{"id":"provider_mod","name":"provider_mod"}')
            _write(root / "provider" / self.MODS, 'name,id,tier,script,cost,desc\nShield,hm_shield,2,,9,"a, b"\n')
            to_mod = root / "target"
            _write(to_mod / "mod_info.json", INFO)
            if target is not None:
                _write(to_mod / self.MODS, target)
            result = vendor_copy("hullmod", "hm_shield", root / "provider", to_mod, apply=apply)
            table = to_mod / self.MODS
            return result, table.read_bytes().decode("utf-8") if table.is_file() else ""

    def test_the_row_follows_the_targets_columns_after_its_last_row(self) -> None:
        result, text = self._run("id,name,script,cost,tier\nmine,Mine,data.X,5,1")
        self.assertEqual(result["status"], "APPLIED")
        self.assertEqual(text, "id,name,script,cost,tier\nmine,Mine,data.X,5,1\nhm_shield,Shield,,9,2\n")
        self.assertEqual(result["dropped_csv_columns"], ["desc"])

    def test_a_table_with_only_a_header_keeps_it(self) -> None:
        self.assertEqual(self._run("id,name,cost\r\n")[1], "id,name,cost\r\nhm_shield,Shield,9\r\n")

    def test_a_dry_run_says_which_values_would_be_left_out(self) -> None:
        result, text = self._run("id,name\nmine,Mine\n", apply=False)
        self.assertEqual(result["dropped_csv_columns"], ["cost", "desc", "tier"])
        self.assertEqual(text, "id,name\nmine,Mine\n")

    def test_a_table_without_an_id_column_is_refused(self) -> None:
        for table in ("mine,Mine\n", "\nid,name\nmine,Mine\n"):
            self.assertEqual(self._run(table)[0]["status"], "REFUSED")

    def test_a_mod_without_the_table_gets_the_providers_header(self) -> None:
        self.assertEqual(self._run(None)[1].splitlines(), ["name,id,tier,script,cost,desc", 'Shield,hm_shield,2,,9,"a, b"'])


class NamedChineseEncodingTests(unittest.TestCase):
    """A6."""
    TIPS = "data/strings/tips.csv"

    def _run(self, raw: bytes, encoding: str) -> str:
        return _fixed("data-file-not-utf8", {self.TIPS: raw}, self.TIPS, {"encodings": {self.TIPS: encoding}})[0]

    def test_a_gbk_file_is_read_whole(self) -> None:
        text = "id,text\r\na,模型\r\nb,模\r\nc,plain\r\n"
        self.assertEqual("模".encode("gbk").decode("utf-8"), "ģ")  # valid UTF-8 by accident: it was kept as that letter
        for encoding in ("gbk", "gb18030"):
            with self.subTest(encoding):
                self.assertEqual(self._run(text.encode(encoding), encoding), text)

    def test_lines_that_are_utf8_already_stay(self) -> None:
        self.assertEqual(self._run("a,护卫舰\n".encode() + "b,护卫舰\n".encode("gbk"), "gbk"), "a,护卫舰\nb,护卫舰\n")

    def test_a_line_both_encodings_can_read_in_a_mixed_file_is_refused(self) -> None:
        with self.assertRaisesRegex(FixerError, "line 3 can be read as UTF-8 and as gbk"):
            self._run("a,护卫舰\n".encode() + "b,护卫舰\n".encode("gbk") + "c,模\n".encode("gbk"), "gbk")

    def test_a_line_of_both_encodings_is_refused(self) -> None:
        for mark in ("’", "…", "舰"):
            with self.subTest(mark), self.assertRaisesRegex(FixerError, f"line 2 seems to hold text in gbk and the UTF-8 character '{mark}'"):
                self._run("a,模型\nb,It".encode("gbk") + mark.encode() + "s ok 红队\n".encode("gbk"), "gbk")

    def test_gbk_text_that_holds_valid_utf8_bytes_by_accident_is_converted(self) -> None:
        text = "id,text\na,请输入一个数字；这个数字代表您对这个密钥的信任\nb,不是真正的错误，请按回车键继续\nc,浩瀚兵团\n"  # the bytes of 瀚兵 begin with UTF-8's 嫱
        self.assertRegex(text.encode("gbk"), rb"[\xe1-\xef][\x80-\xbf]{2}")
        self.assertEqual(self._run(text.encode("gbk"), "gbk"), text)

    def test_a_line_readable_both_ways_is_named(self) -> None:
        raw = "a,模型\n".encode("gbk") + "b,Café\n".encode()
        _, notes = _fixed("data-file-not-utf8", {self.TIPS: raw}, self.TIPS, {"encodings": {self.TIPS: "gbk"}})
        self.assertEqual(len(notes), 1)
        self.assertIn("line 2 ('b,Café')", notes[0])


class NewColumnTests(unittest.TestCase):
    """A7 and A8."""

    def test_an_approved_value_lands_under_its_column_when_the_row_is_too_long(self) -> None:
        table = "name,id,cost\nCarrier,carrier,2,,\nOther,other,1,x\n#Gone,carrier,1\n"
        text, _ = _fixed("carrier-bays-proposal", {SHIPS: table}, SHIPS, {"hulls": ["carrier=2"]})
        self.assertEqual({row["id"]: row["fighter bays"] for row in loader_rows(text)}, {"carrier": "2", "other": ""})
        self.assertIn("Other,other,1,,x\n", text)  # what was past the header still is
        self.assertIn("#Gone,carrier,1,\n", text)

    def test_a_hull_only_in_a_commented_row_is_unknown(self) -> None:
        with self.assertRaisesRegex(FixerError, "no row for hull id"):
            _fixed("carrier-bays-proposal", {SHIPS: "name,id\n#Gone,gone\n"}, SHIPS, {"hulls": ["gone=2"]})

    def test_a_blank_role_desc_does_not_push_extra_cells_into_its_column(self) -> None:
        wings = "data/hulls/wing_data.csv"
        text, _ = _fixed("wing-data-missing-role-desc-column", {wings: "id,variant\na_wing,v,note\nb_wing\n"}, wings)
        self.assertEqual(text, "id,variant,role desc\na_wing,v,,note\nb_wing,,\n")

    def test_design_types_are_placed_by_record_and_by_the_id_column(self) -> None:
        table = 'name,id,designation\n"Big\nShip",ab_big,Cruiser\nLong,ab_long,Frigate,,\nab_name,zz,Frigate\n'
        options = {"design_type": "AB", "id_prefixes": ["ab_"], "design_color": "1,2,3"}
        text, _ = _fixed("csv-missing-design-type-column", {SHIPS: table}, SHIPS, options)
        self.assertEqual(text, 'name,id,designation,tech/manufacturer\n"Big\nShip",ab_big,Cruiser,AB\nLong,ab_long,Frigate,AB,,\nab_name,zz,Frigate,\n')

    def test_a_stray_quote_is_refused(self) -> None:
        with self.assertRaisesRegex(FixerError, "stray quote"):
            _fixed("csv-missing-design-type-column", {SHIPS: 'name,id\n12" gun,a\nB,b\n'}, SHIPS, {"blank_design_type": True})

    def test_a_row_with_an_unpaired_quote_is_refused_wherever_it_stands(self) -> None:
        wings = "data/hulls/wing_data.csv"
        for finding, name, table, options in (
                ("carrier-bays-proposal", SHIPS, 'name,id,z\n15" Carrier,c,2\n', {"hulls": ["c=2"]}),
                ("wing-data-missing-role-desc-column", wings, 'id,variant\na_wing,5" v\n', {}),
                ("csv-missing-design-type-column", SHIPS, 'name,id\nB,b\n5" gun,g', {"blank_design_type": True}),
                ("wing-op-cost-blank", wings, 'id,variant,op cost\na_wing,v,\nb_wing,5" v,3', {"proposals": {"a_wing": 4}})):
            with self.subTest(finding), self.assertRaisesRegex(FixerError, "stray quote"):
                _fixed(finding, {name: table}, name, options)

    def test_wing_costs_are_placed_by_record(self) -> None:
        wings = "data/hulls/wing_data.csv"
        table = 'id,variant,desc\na_wing,v,"two\nlines"\nb_wing,v,x,,\n'
        text, _ = _fixed("wing-op-cost-blank", {wings: table}, wings, {"proposals": {"a_wing": 4, "b_wing": 5}})
        self.assertEqual(text, 'id,variant,desc,op cost\na_wing,v,"two\nlines",4\nb_wing,v,x,5,,\n')


class AllOrNothingTests(unittest.TestCase):
    """A9."""
    SCRIPT = "data/scripts/Gen.java"

    def test_a_failed_write_puts_every_file_back_and_a_rerun_does_the_whole_fix(self) -> None:
        java = 'package data.scripts;\nclass Gen { void go() { Global.getSector().createFleet("pirates", "raider"); } }\n'
        with resolved_temp_dir() as root:
            mod = _mod(root, {self.SCRIPT: java})
            before = {p.relative_to(mod).as_posix(): p.read_bytes() for p in mod.rglob("*") if p.is_file()}
            plan = compute_fix(mod, "removed-api-call", {})
            self.assertEqual([c.path.name for c in plan.changes], ["Gen.java", "mod_info.json"])
            real_write = Path.write_bytes

            def refusing(self: Path, data: bytes) -> int:
                if self.name == "mod_info.json":
                    raise PermissionError(13, "read-only", str(self))
                return real_write(self, data)

            with mock.patch.object(Path, "write_bytes", refusing):
                with self.assertRaisesRegex(FixerError, "put back as it was") as raised:
                    apply_fix(plan)
                self.assertIsInstance(raised.exception, OSError)  # revive reports a failed write by that type
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    self.assertEqual(main(["fix", str(mod), "--finding", "removed-api-call", "--apply"]), 2)
                self.assertIn("could not be written", errors.getvalue())
            after = {p.relative_to(mod).as_posix(): p.read_bytes() for p in mod.rglob("*") if p.is_file()}
            self.assertEqual(after, before)  # no half fix, and no backup without a change
            apply_fix(compute_fix(mod, "removed-api-call", {}))
            self.assertIn("revenantlib", (mod / "mod_info.json").read_text(encoding="utf-8"))


class NewFolderRollbackTests(unittest.TestCase):
    """A9: what a failed write made goes too."""

    def test_a_folder_the_fix_made_is_removed_again(self) -> None:
        with resolved_temp_dir() as root:
            (root / "old").mkdir()
            changes = [FileChange(path=root / name, before=b"", after=b"x", existed_before=False) for name in ("old/new/deep/a.txt", "old/b.txt")]
            real_write = Path.write_bytes

            def refusing(self: Path, data: bytes) -> int:
                if self.name == "b.txt":
                    raise PermissionError(13, "read-only", str(self))
                return real_write(self, data)

            with mock.patch.object(Path, "write_bytes", refusing), self.assertRaisesRegex(FixerError, "put back"):
                apply_fix(FixPlan(finding_id="demo", mod_root=root, changes=changes))
            self.assertEqual([p.name for p in root.rglob("*")], ["old"])


class VanillaRowOverrideTests(unittest.TestCase):
    """A11."""
    WEAPONS = "data/weapons/weapon_data.csv"

    def test_the_fixer_removes_the_rows_the_finding_lists(self) -> None:
        with resolved_temp_dir() as root:
            core = root / "core"
            _write(core / self.WEAPONS, 'name,id,cost\nGun,gun,1\n#Light Mortar F,mortar_f,2\n"#Quoted",quoted,3\n')
            mod = _mod(root, {self.WEAPONS: 'name,id,cost\nGun,gun,9\nMortar,mortar_f,9\nQuoted,quoted,9\n#Off,gun,9\nMine,mine,9\n'})
            listed = [row_id for row_id, _n in vanilla_row_overrides(mod, core)[self.WEAPONS]]
            apply_fix(compute_fix(mod, "csv-vanilla-row-override", {"vanilla_core": core}))
            text = (mod / self.WEAPONS).read_text(encoding="utf-8")
        self.assertEqual(listed, ["gun", "quoted"])  # vanilla's own `#` row is not there; its quoted one is (RC8-47)
        self.assertEqual(text, "name,id,cost\nMortar,mortar_f,9\n#Off,gun,9\nMine,mine,9\n")


class DependencyVersionTests(unittest.TestCase):
    """A12."""
    FIX = "dependency-version-major-mismatch"

    def _run(self, dependencies: str) -> str:
        with resolved_temp_dir() as root:
            _write(root / "providers/Lazy/mod_info.json", '{"id":"lw_lazylib","name":"LazyLib","version":"3.0"}')
            mod = _mod(root, {"mod_info.json": '{"id":"demo","name":"Demo","version":"1.0","gameVersion":"0.98a-RC8",\n"dependencies":[\n' + dependencies + "\n]}"})
            apply_fix(compute_fix(mod, self.FIX, {"provider_roots": [root / "providers"]}))
            return (mod / "mod_info.json").read_text(encoding="utf-8")

    def test_the_entry_the_game_reads_is_changed_not_a_commented_one(self) -> None:
        comment = '#{"id":"lw_lazylib","version":"2.0"},'
        text = self._run(comment + '\n{"id":"lw_lazylib","version":"2.0"}')
        self.assertIn(comment + '\n{"id":"lw_lazylib","version":"3.0"}', text)

    def test_a_version_only_in_a_comment_is_refused(self) -> None:
        with self.assertRaises(FixerError):
            self._run('{"id":"lw_lazylib","name":"LazyLib",#"version":"2.0"\n"version":2.0}')


class RemoveTests(unittest.TestCase):
    """A14."""

    def _workspace(self, root: Path) -> Path:
        _write(root / "working/mod_info.json", INFO)
        for name in ("first", "second"):
            _write(root / f"working/data/hulls/{name}_hull.ship", "x")
        return root

    def _remove(self, ws: Path) -> list[dict]:
        return remove_files(ws, ["data/hulls/first_hull.ship", "data/hulls/second_hull.ship"], reason="r", when="2026-12-28")

    def _assert_nothing_moved(self, ws: Path) -> None:
        self.assertEqual(sorted(p.name for p in (ws / "working/data/hulls").iterdir()), ["first_hull.ship", "second_hull.ship"])

    def test_a_taken_destination_refuses_before_anything_moves(self) -> None:
        with resolved_temp_dir() as ws:
            self._workspace(ws)
            _write(ws / "scratch/removed/2026-12-28/data/hulls/second_hull.ship", "earlier")
            with self.assertRaisesRegex(RemoveError, "already exists"):
                self._remove(ws)
            self._assert_nothing_moved(ws)

    def test_an_unreadable_record_refuses_before_anything_moves(self) -> None:
        with resolved_temp_dir() as ws:
            self._workspace(ws)
            _write(ws / "working/reports/REMOVALS.json", "{ not json")
            with self.assertRaises(ValueError):
                self._remove(ws)
            self._assert_nothing_moved(ws)

    def test_a_record_that_cannot_be_written_puts_the_files_back(self) -> None:
        with resolved_temp_dir() as ws:
            self._workspace(ws)
            with mock.patch("bridgeforge.hand_remove.add_removals", side_effect=PermissionError("locked")), self.assertRaisesRegex(RemoveError, "nothing was removed"):
                self._remove(ws)
            self._assert_nothing_moved(ws)

    def test_a_file_that_cannot_be_put_back_is_named_and_the_rest_return(self) -> None:
        with resolved_temp_dir() as ws:
            self._workspace(ws)
            real_move = shutil.move

            def refusing(source: str, destination: str) -> object:
                if source.endswith("second_hull.ship"):
                    raise PermissionError(13, "in use", source)
                return real_move(source, destination)

            with mock.patch("bridgeforge.hand_remove.add_removals", side_effect=PermissionError("record locked")), \
                    mock.patch("bridgeforge.hand_remove.shutil.move", refusing), \
                    self.assertRaisesRegex(RemoveError, "record locked; not recorded, .*second_hull.ship") as raised:
                self._remove(ws)
            self.assertNotIn("first_hull", str(raised.exception))
            self.assertEqual([p.name for p in (ws / "working/data/hulls").iterdir()], ["first_hull.ship"])


class RemoveJarReferenceTests(unittest.TestCase):
    """A14: a file only compiled code names."""

    def _class(self, name: str, strings: list[str], uses: list[str]) -> bytes:
        pool, count = b"", 1

        def add(entry: bytes) -> int:
            nonlocal pool, count
            pool, count = pool + entry, count + 1
            return count - 1

        def utf8(text: str) -> int:
            return add(b"\x01" + len(text).to_bytes(2, "big") + text.encode())

        this, parent, *_used = [add(b"\x07" + utf8(cls).to_bytes(2, "big")) for cls in (name, "java/lang/Object", *uses)]
        for text in strings:
            add(b"\x08" + utf8(text).to_bytes(2, "big"))
        return b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + count.to_bytes(2, "big") + pool + b"\x00\x21" + this.to_bytes(2, "big") + parent.to_bytes(2, "big") + b"\x00" * 8

    def test_strings_and_script_classes_in_loaded_jars_count(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", INFO[:-1] + ',"jars":["jars/mod.jar"]}')
            (root / "jars").mkdir()
            with zipfile.ZipFile(root / "jars/mod.jar", "w") as jar:
                jar.writestr("mod/Main.class", self._class("mod/Main", ["graphics/fx/glow.png", "lonely"], ["data/scripts/Used"]))
                jar.writestr("data/scripts/Held.class", self._class("data/scripts/Held", [], ["data/scripts/Held"]))
            hits = find_references(root, ["graphics/fx/glow.png", "data/scripts/Used.java", "data/scripts/Held.java", "data/hulls/other.ship"])
        main = ["jars/mod.jar!mod/Main.class"]
        self.assertEqual(hits, {"graphics/fx/glow.png": main, "data/scripts/Used.java": main})  # Held: the jar's own class runs

    def _hits(self, classes: dict[str, list[str]], removed: list[str]) -> set[str]:
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", INFO[:-1] + ',"jars":["jars/mod.jar"]}')
            (root / "jars").mkdir()
            with zipfile.ZipFile(root / "jars/mod.jar", "w") as jar:
                for name, strings in classes.items():
                    jar.writestr(f"{name}.class", self._class(name, strings, []))
            return set(find_references(root, removed))

    def test_the_source_of_a_class_in_the_jar_is_free_to_go(self) -> None:
        classes = {"com/x/Foo": ["Foo", "com.x.Foo"], "com/x/Main": ["com.x.Foo", "data.scripts.Loose"]}
        removed = ["src/com/x/Foo.java", "data/com/x/Foo.java", "data/scripts/Loose.java"]
        # Below data/ a script is its own class (data.com.x.Foo), not the source of com.x.Foo.
        self.assertEqual(self._hits(classes, removed), {"data/com/x/Foo.java", "data/scripts/Loose.java"})

    def test_a_word_in_a_message_is_no_reference_but_a_name_is(self) -> None:
        said = {"mod/A": ["see readme or notes. icon", "old_icon.png"]}
        self.assertEqual(self._hits(said, ["docs/readme.txt", "notes.txt", "graphics/ui/icon.png"]), set())
        files = {"graphics/ui/icon.png": ["icon", "graphics/ui/icon", "ui: icon.png", "a,graphics/ui/icon.png,b"]}
        for removed, strings in files.items():
            for string in strings:
                with self.subTest(string):
                    self.assertEqual(self._hits({"mod/A": [string]}, [removed]), {removed})

    def test_a_class_without_the_name_is_not_parsed(self) -> None:
        with mock.patch("bridgeforge.scan.scan_classfile._parse_class_file", side_effect=AssertionError("parsed")):
            self.assertEqual(self._hits({"mod/A": ["other"]}, ["graphics/ui/icon.png"]), set())


class SmallerDamageTests(unittest.TestCase):
    """A15."""

    def test_spaces_before_a_quote_inside_a_text_stay(self) -> None:
        table = 'id,text\na, "x, y\nz"\nb,"He paused, ""Go"" he said"\n'
        path = "data/strings/descriptions.csv"
        self.assertEqual(_fixed("csv-row-extra-columns", {path: table}, path)[0], 'id,text\na,"x, y\nz"\nb,"He paused, ""Go"" he said"\n')

    def test_the_evidence_note_holds_no_local_path_and_stays_a_comment(self) -> None:
        weapons = "data/weapons/weapon_data.csv"
        with resolved_temp_dir() as root:
            _write(root / "old, version/data/weapons/weapon_data.csv", "name,id,type\nGun,gun,KINETIC\n")
            mod = _mod(root, {weapons: "name,id,type\nOther,other,ENERGY\n", "data/weapons/gun.wpn": '{"id":"gun","type":"BALLISTIC","size":"SMALL"}'})
            findings = [{"id": "local-weapon-spec-unregistered", "file": "data/weapons/gun.wpn", "evidence": ["weapon:gun"]}]
            apply_fix(compute_fix(mod, "local-weapon-spec-unregistered", {"evidence_roots": [root / "old, version"], "scan_findings": findings}))
            text = (mod / weapons).read_text(encoding="utf-8")
        self.assertNotIn(root.as_posix(), text.replace("\\", "/"))
        self.assertIn("\n# BridgeForge: row for gun from old  version/data/weapons/weapon_data.csv", text)
        self.assertEqual([row["id"] for row in loader_rows(text)], ["other", "gun"])


class LeftAloneNoteTests(unittest.TestCase):
    """A16: a fixer names the files it left alone beside the ones it changed."""

    def test_a_repeated_json_key_with_another_value_is_named(self) -> None:
        files = {"data/config/a.json": '{"x":1,"x":1}', "data/config/b.json": '{"y":1,"y":2}'}
        text, notes = _fixed("json-duplicate-key", files, "data/config/a.json")
        self.assertEqual(text.count('"x"'), 1)
        self.assertEqual(len(notes), 1)
        self.assertIn("Left alone (json-duplicate-key): data/config/b.json: y", notes[0])

    def test_a_wing_list_that_is_not_all_hull_mods_is_named(self) -> None:
        findings = [{"id": "builtin-wing-is-hullmod", "file": f"data/hulls/{n}.ship", "evidence": ["hullmod:hm"]} for n in ("a", "b")]
        files = {"data/hulls/a.ship": '{"builtInWings":["hm"]}', "data/hulls/b.ship": '{"builtInWings":["hm","real_wing"]}'}
        text, notes = _fixed("builtin-wing-is-hullmod", files, "data/hulls/a.ship", {"scan_findings": findings})
        self.assertEqual(text, '{"builtInMods":["hm"]}')
        self.assertEqual(notes, ["Left alone (builtin-wing-is-hullmod): data/hulls/b.ship"])

    def test_a_shadowing_copy_whose_new_name_is_taken_is_named(self) -> None:
        with resolved_temp_dir() as root:
            folder, core = "data/shipsystems", root / "core"
            own = {"one": "mine_one", "two": "mine_two"}
            for name in own:
                _write(core / folder / f"{name}.system", json.dumps({"id": name}))
            files = {f"{folder}/{name}.system": json.dumps({"id": new}) for name, new in own.items()}
            mod = _mod(root, {**files, f"{folder}/mine_two.system": '{"id":"mine_two"}'})
            plan = compute_fix(mod, "vanilla-path-shadowing", {"vanilla_core": core})
        self.assertEqual(len(plan.notes), 1)
        self.assertIn("two.system", plan.notes[0])


if __name__ == "__main__":
    unittest.main()

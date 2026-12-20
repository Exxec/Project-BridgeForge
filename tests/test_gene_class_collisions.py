"""94.G5 slice 3: the class check. A banked gene's jar classes and loose scripts against the classes another mod or vanilla
defines, by binary name (genome/class_collisions.py), and the atlas facts it needs (atlas/atlas_class_names.py): vanilla's
class names, a host's jar class the extractor could not read, a host's loose script without a readable class header."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import sqlite3
import unittest
import zipfile
from pathlib import Path

from bridgeforge.atlas.atlas_class_names import (dropped_class_fact, entry_class_name, is_nested, source_class_names, top_level,
                                                 vanilla_class_facts)
from bridgeforge.genome.class_collisions import NO_BLOB, NO_DONOR_ID, NO_ENTRY, NO_VANILLA
from bridgeforge.genome.collisions import EXIT_NOT_ALL_CHECKED, collisions, render
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import build as build_atlas, class_bytes, make_jar, make_mod, make_vanilla
from tests.test_gene_collisions import _cli, _hand_bank, _snapshot

GUN = class_bytes("x/a/Gun", strings=("gene copy",))
GUN_HOST = class_bytes("x/a/Gun", strings=("host copy",))
BAR = class_bytes("y/Bar")
THING = class_bytes("com/fs/starfarer/api/Thing")
OUTER_INNER = class_bytes("z/Outer$Inner")
DROPPED = class_bytes("q/Dropped")
FOO_SOURCE = "/*\npackage wrong.place;\n*/\npackage data.scripts;\npublic class Foo {}\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jar_bytes(classes: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name, data in classes.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _bad_crc_jar(path: Path) -> None:
    """A jar whose directory reads but whose `p/Unread.class` fails its CRC (a stored entry with one byte flipped)."""
    data = bytearray(_jar_bytes({"p/Fine.class": class_bytes("p/Fine"), "p/Unread.class": b"\xca\xfe\xba\xbe" + b"\x07" * 40}))
    data[data.index(b"\x07" * 40)] ^= 0xFF
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(data))


def _odd_jar(path: Path, entry: str, how: str) -> None:
    """A one-class jar Python cannot read the entry of: compression method 99 (NotImplementedError) or a deflate stream that
    does not decode (zlib.error). Before slice 3 both escaped the atlas's jar extractor."""
    buffer = io.BytesIO()
    method = zipfile.ZIP_STORED if how == "method" else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(buffer, "w", method) as archive:
        archive.writestr(entry, b"\xca\xfe\xba\xbe" + bytes(range(256)) * 8)
    data = bytearray(buffer.getvalue())
    if how == "method":
        at = data.index(b"PK\x01\x02") + 10
        data[at:at + 2] = b"\x63\x00"
    else:
        start = 30 + len(entry)  # past the local header and its name
        data[start:start + 8] = b"\xff" * 8
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(data))


def _bad_name_jar() -> bytes:
    """Flag bit 11 (UTF-8 names) on a name that is not UTF-8: ZipFile() itself raises UnicodeDecodeError (a ValueError)."""
    bad = bytearray(_jar_bytes({"n/A.class": BAR}))
    at = bad.index(b"PK\x01\x02")
    bad[at + 8:at + 10] = b"\x00\x08"
    bad[at + 46:at + 51] = b"n/\xff\xfe."
    return bytes(bad)


def _jar_mod(root: Path, mod_id: str, files: dict[str, str] | None = None) -> Path:
    info = json.dumps({"id": mod_id, "name": mod_id, "version": "1.0", "jars": ["jars/m.jar"]})
    return make_mod(root / "mods", mod_id, {"mod_info.json": info, **(files or {})})


def _member(what: str, path: str, data: bytes) -> tuple[dict, bytes]:
    return {"what": what, "path": path, "sha256": _sha(data)}, data


def _class_bank(root: Path, members: list[tuple[dict, bytes]], mod_id: str | None = "donor", store: bool = True) -> Path:
    """A bank of one gene `hullmod:x_tanks` carrying `members`, their blobs stored beside it."""
    bank = root / "Genes"
    for member, data in members if store else []:
        _write(bank / "blobs" / member["sha256"][:2] / member["sha256"], "")
        (bank / "blobs" / member["sha256"][:2] / member["sha256"]).write_bytes(data)
    bank = _hand_bank(root, mod_id or "donor", "hullmod:x_tanks", ["hullmod:x_tanks"], [m for m, _ in members])
    if mod_id is None:  # a source without a mod id
        record = next((bank / "records").glob("*.json"))
        data = json.loads(record.read_text(encoding="utf-8"))
        data["source"].pop("mod_id")
        record.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    return bank


def _classes(report: dict) -> dict[str, dict]:
    return {row["id"]: row for row in report["ids"] if row["id"].startswith("class")}


class NameTests(unittest.TestCase):
    def test_entry_and_top_level_names(self) -> None:
        self.assertEqual(entry_class_name("a/b/C$D.class"), "a.b.C$D")
        self.assertEqual(entry_class_name("C.class"), "C")
        for bad in ("a/../C.class", "/a/C.class", "a//C.class", "a/C.txt"):
            self.assertIsNone(entry_class_name(bad), bad)
        self.assertEqual(top_level("a.b.C$D$E"), "a.b.C")
        self.assertEqual(top_level("C$D"), "C")
        self.assertIsNone(dropped_class_fact("a/C$D.class", "bad", {"a.C"}))  # its outer class has its own entry
        self.assertEqual(dropped_class_fact("a/C$D.class", "bad")[:3], ("class", "a.C$D", "defines"))  # no outer: top-level
        self.assertEqual(dropped_class_fact("a/C.class", "bad")[:3], ("class", "a.C", "defines"))
        self.assertEqual(entry_class_name("META-INF/versions/11/a/B.class"), "a.B")  # a multi-release entry
        self.assertFalse(is_nested("a.C$D", {"a.D"}))
        self.assertTrue(is_nested("a.C$D", {"a.C"}))

    def test_a_loose_script_gives_every_top_level_class_and_a_spaced_package(self) -> None:
        text = ('package  data. scripts ;\nimport a.b;\npublic class Main { class Inner {} String s = "class Fake {"; }\n'
                '@interface Note {}\nenum Mode { A }\ninterface Shape {}\n')
        self.assertEqual(source_class_names(text, "Main"),
                         ["data.scripts.Main", "data.scripts.Mode", "data.scripts.Note", "data.scripts.Shape"])

    def test_vanilla_class_names_come_from_every_core_jar_and_loose_script_and_an_unopenable_jar_says_so(self) -> None:
        with resolved_temp_dir() as root:
            core = make_vanilla(root, {"data/scripts/world/SectorGen.java": "package data.scripts.world;\nclass SectorGen {}\n"})
            make_jar(core / "starfarer.api.jar", {"com/fs/starfarer/api/Thing.class": THING,
                                                  "com/fs/starfarer/api/Thing$1.class": THING})
            make_jar(core / "xstream.jar", {"com/thoughtworks/X.class": class_bytes("com/thoughtworks/X")})
            (core / "broken.jar").write_bytes(b"PK\x03\x04 not a zip")
            _bad_crc_jar(core / "crc.jar")
            (core / "badname.jar").write_bytes(_bad_name_jar())
            facts = vanilla_class_facts(core)
        names = {f.id for f in facts if f.kind == "class"}
        self.assertEqual(names, {"com.fs.starfarer.api.Thing", "com.thoughtworks.X", "data.scripts.world.SectorGen", "p.Fine",
                                 "p.Unread"})  # an entry that cannot be read still names a class
        self.assertEqual([(f.kind, f.id, f.action) for f in facts if f.kind == "jar"],
                         [("jar", "badname.jar", "unreadable"), ("jar", "broken.jar", "unreadable")])


class ClassJoinTests(unittest.TestCase):
    """One atlas for the class, never written to; each test makes its own bank."""

    @classmethod
    def setUpClass(cls) -> None:
        stack = contextlib.ExitStack()
        cls.addClassCleanup(stack.close)
        root = stack.enter_context(resolved_temp_dir())
        core = make_vanilla(root)
        make_jar(core / "starfarer.api.jar", {"com/fs/starfarer/api/Thing.class": THING})
        donor = _jar_mod(root, "donor")
        make_jar(donor / "jars" / "m.jar", {"x/a/Gun.class": GUN})
        hosta = _jar_mod(root, "hosta", {"data/scripts/y/Bar.java": "package y;\npublic class Bar {}\n"})
        make_jar(hosta / "jars" / "m.jar", {"x/a/Gun.class": GUN_HOST, "data/scripts/Foo.class": class_bytes("data/scripts/Foo"),
                                            "z/Outer.class": class_bytes("z/Outer"), "q/Dropped.class": b"\xca\xfe\xba\xbe junk",
                                            "o/Gen$X.class": class_bytes("o/Gen$X")})  # a `$` class with no outer class
        _jar_mod(root, "pair", {"data/scripts/Pair.java": "package data.scripts;\nclass Pair {}\nclass Helper {}\n"})
        twin = _jar_mod(root, "twin", {"data/scripts/w/NoHead.java": "package w;\n// the header below is unreadable\nNoHead {}\n"})
        make_jar(twin / "jars" / "m.jar", {"x/a/Gun.class": GUN})
        _bad_crc_jar(_jar_mod(root, "crc") / "jars" / "m.jar")
        _odd_jar(_jar_mod(root, "method") / "jars" / "m.jar", "o/Odd.class", "method")
        _odd_jar(_jar_mod(root, "flate") / "jars" / "m.jar", "f/Flate.class", "flate")
        cls.db = build_atlas(root)[0]

    def _run(self, members: list[tuple[dict, bytes]], host: str | None = None, db: Path | None = None, **bank) -> dict:
        with resolved_temp_dir() as root:
            return collisions("hullmod:x_tanks", db=db or self.db, bank=_class_bank(root, members, **bank), host=host)

    def test_a_jar_class_collides_with_a_host_jar_class_and_identical_bytes_are_still_defines(self) -> None:
        report = self._run([_member("jar-class", "jars/m.jar!x/a/Gun.class", GUN),
                            _member("jar-class", "jars/m.jar!x/a/Gun$1.class", GUN)])
        row = _classes(report)["class:x.a.Gun"]
        self.assertTrue(row["checked"])
        self.assertEqual(row["members"], ["jars/m.jar!x/a/Gun$1.class", "jars/m.jar!x/a/Gun.class"])
        hits = {h["mod"]: (h["relation"], h["same_bytes"]) for h in row["collisions"]}
        self.assertEqual(hits, {"hosta": ("defines", False), "twin": ("defines", True)})  # the donor's own copy is left out
        self.assertEqual(report["counts"]["classes"], 1)
        self.assertIn("class:x.a.Gun  DEFINES  hosta", render(report))

    def test_loose_against_jar_and_jar_against_loose_join_by_binary_name(self) -> None:
        report = self._run([_member("file", "data/scripts/Foo.java", FOO_SOURCE.encode()),
                            _member("jar-class", "jars/m.jar!y/Bar.class", BAR)])
        rows = _classes(report)
        self.assertEqual([h["mod"] for h in rows["class:data.scripts.Foo"]["collisions"]], ["hosta"])  # the commented package is not read
        self.assertEqual([(h["mod"], h["same_bytes"]) for h in rows["class:y.Bar"]["collisions"]], [("hosta", None)])

    def test_a_dollar_class_without_its_outer_class_and_a_second_loose_class_collide(self) -> None:
        rows = _classes(self._run([_member("jar-class", "jars/m.jar!o/Gen$X.class", class_bytes("o/Gen$X")),
                                   _member("jar-class", "jars/m.jar!data/scripts/Helper.class", BAR),
                                   _member("file", "data/scripts/Foo.java", b"package data.scripts;\nclass Foo {}\nclass Pair {}\n")]))
        self.assertEqual([h["mod"] for h in rows["class:o.Gen"]["collisions"]], ["hosta"])  # found under o.Gen$X
        self.assertEqual([h["mod"] for h in rows["class:data.scripts.Helper"]["collisions"]], ["pair"])  # the host's second class
        self.assertEqual([h["mod"] for h in rows["class:data.scripts.Pair"]["collisions"]], ["pair"])  # the gene's second class
        self.assertEqual(rows["class:data.scripts.Pair"]["members"], ["data/scripts/Foo.java"])

    def test_a_gene_carrying_only_a_nested_class_collides_with_a_host_defining_its_outer_class(self) -> None:
        rows = _classes(self._run([_member("jar-class", "jars/m.jar!z/Outer$Inner.class", OUTER_INNER)]))
        self.assertEqual(list(rows), ["class:z.Outer"])
        self.assertEqual([h["mod"] for h in rows["class:z.Outer"]["collisions"]], ["hosta"])

    def test_vanilla_is_checked_even_against_one_named_host(self) -> None:
        report = self._run([_member("jar-class", "jars/m.jar!com/fs/starfarer/api/Thing.class", THING)], host="twin")
        row = _classes(report)["class:com.fs.starfarer.api.Thing"]
        self.assertEqual([(h["mod"], h["same_bytes"]) for h in row["collisions"]], [("vanilla", None)])  # core facts carry no digest
        self.assertTrue(row["checked"])

    def test_a_host_class_the_extractor_could_not_read_or_parse_still_collides(self) -> None:
        rows = _classes(self._run([_member("jar-class", "jars/m.jar!q/Dropped.class", DROPPED),
                                   _member("jar-class", "jars/m.jar!p/Unread.class", DROPPED),
                                   _member("jar-class", "jars/m.jar!w/NoHead.class", DROPPED),
                                   _member("jar-class", "jars/m.jar!o/Odd.class", DROPPED),
                                   _member("jar-class", "jars/m.jar!f/Flate.class", DROPPED)]))
        self.assertEqual([(h["mod"], h["rows"][0]["confidence"]) for h in rows["class:q.Dropped"]["collisions"]],
                         [("hosta", "UNKNOWN")])  # refused by the class parser
        self.assertEqual([h["mod"] for h in rows["class:p.Unread"]["collisions"]], ["crc"])  # a bad CRC
        self.assertEqual([h["mod"] for h in rows["class:w.NoHead"]["collisions"]], ["twin"])  # a loose script without a header
        self.assertEqual([h["mod"] for h in rows["class:o.Odd"]["collisions"]], ["method"])  # NotImplementedError
        self.assertEqual([h["mod"] for h in rows["class:f.Flate"]["collisions"]], ["flate"])  # zlib.error

    def test_a_clean_class_exits_zero_and_a_colliding_one_exits_one(self) -> None:
        with resolved_temp_dir() as root:
            bank = _class_bank(root, [_member("jar-class", "jars/m.jar!fresh/Only.class", class_bytes("fresh/Only"))])
            code, text = _cli("hullmod:x_tanks", bank, self.db)
            self.assertEqual((code, _classes(json.loads(text))["class:fresh.Only"]["collisions"]), (0, []))
        with resolved_temp_dir() as root:
            bank = _class_bank(root, [_member("jar-class", "jars/m.jar!y/Bar.class", BAR)])
            self.assertEqual(_cli("hullmod:x_tanks", bank, self.db)[0], 1)

    def test_the_bank_and_the_atlas_are_unchanged(self) -> None:
        with resolved_temp_dir() as root:
            bank = _class_bank(root, [_member("jar-class", "jars/m.jar!x/a/Gun.class", GUN)])
            before = (_snapshot(bank), _sha(self.db.read_bytes()), sorted(p.name for p in self.db.parent.iterdir()))
            _cli("hullmod:x_tanks", bank, self.db)
            after = (_snapshot(bank), _sha(self.db.read_bytes()), sorted(p.name for p in self.db.parent.iterdir()))
        self.assertEqual(before, after)

    def test_a_missing_loose_blob_and_a_donor_without_a_mod_id_are_not_checked(self) -> None:
        loose = _member("file", "data/scripts/Foo.java", FOO_SOURCE.encode())
        rows = _classes(self._run([loose], store=False))
        self.assertEqual(rows["class-member:data/scripts/Foo.java"]["reason"], NO_BLOB)
        rows = _classes(self._run([_member("jar-class", "jars/m.jar!y/Bar.class", BAR)], mod_id=None))
        self.assertEqual((rows["class:y.Bar"]["checked"], rows["class:y.Bar"]["reason"]), (False, NO_DONOR_ID))
        rows = _classes(self._run([_member("jar-class", "y/Bar.class", BAR)]))  # no `jar!entry`: not taken for a class
        self.assertEqual(rows["class-member:y/Bar.class"]["reason"], NO_ENTRY)
        self.assertNotIn("class:y.Bar", rows)


class UntrustedJarBuildTests(unittest.TestCase):
    """Jars that ended the whole `atlas build` before slice 3; built inside the test, so a regression fails it here."""

    def test_an_atlas_build_survives_jars_python_cannot_read_and_records_them(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            _odd_jar(_jar_mod(root, "method") / "jars" / "m.jar", "o/Odd.class", "method")
            _odd_jar(_jar_mod(root, "flate") / "jars" / "m.jar", "f/Flate.class", "flate")
            (_jar_mod(root, "badname") / "jars").mkdir(parents=True)
            (root / "mods" / "badname" / "jars" / "m.jar").write_bytes(_bad_name_jar())
            db, _ = build_atlas(root)
            with contextlib.closing(sqlite3.connect(db)) as conn:
                facts = set(conn.execute("SELECT mod, kind, id FROM facts WHERE kind IN ('class', 'jar')"))
        self.assertLessEqual({("method", "class", "o.Odd"), ("flate", "class", "f.Flate"), ("badname", "jar", "jars/m.jar")},
                             facts)


class UnanswerableAtlasTests(unittest.TestCase):
    """Atlases the check cannot trust: each test edits its own copy of a small atlas."""

    @classmethod
    def setUpClass(cls) -> None:
        stack = contextlib.ExitStack()
        cls.addClassCleanup(stack.close)
        root = stack.enter_context(resolved_temp_dir())
        make_vanilla(root)
        host = _jar_mod(root, "hosta")
        make_jar(host / "jars" / "m.jar", {"y/Bar.class": BAR})
        (_jar_mod(root, "broken") / "jars").mkdir(parents=True)
        (root / "mods" / "broken" / "jars" / "m.jar").write_bytes(b"PK\x03\x04 truncated")
        (_jar_mod(root, "badname") / "jars").mkdir(parents=True)
        (root / "mods" / "badname" / "jars" / "m.jar").write_bytes(_bad_name_jar())
        cls.db = build_atlas(root)[0]

    def test_no_collision_with_a_row_not_checked_exits_three(self) -> None:
        with resolved_temp_dir() as root:
            bank = _class_bank(root, [_member("jar-class", "jars/m.jar!fresh/Only.class", class_bytes("fresh/Only"))])
            code, text = _cli("hullmod:x_tanks", bank, self.db)  # the unopenable jars leave the row unchecked
        self.assertEqual((code, json.loads(text)["counts"]["colliding_ids"]), (EXIT_NOT_ALL_CHECKED, 0))

    def _report(self, sql: str | None) -> dict:
        with resolved_temp_dir() as root:
            db = root / "atlas.sqlite"
            shutil.copyfile(self.db, db)
            if sql:
                with contextlib.closing(sqlite3.connect(db)) as conn:
                    conn.execute(sql)
                    conn.commit()
            return collisions("hullmod:x_tanks", db=db, bank=_class_bank(root, [_member("jar-class", "jars/m.jar!y/Bar.class", BAR)]))

    def test_a_host_jar_the_atlas_could_not_open_leaves_class_rows_listed_but_not_checked(self) -> None:
        row = _classes(self._report(None))["class:y.Bar"]
        self.assertFalse(row["checked"])
        self.assertIn("broken", row["reason"])
        self.assertIn("badname", row["reason"])  # the build went on and recorded the jar as unreadable
        self.assertEqual([h["mod"] for h in row["collisions"]], ["hosta"])

    def test_an_atlas_indexed_before_class_names_or_without_vanilla_checks_no_class(self) -> None:
        stale = _classes(self._report("DELETE FROM facts WHERE kind = 'atlas-index' AND mod = 'hosta'"))["class:y.Bar"]
        self.assertEqual((stale["checked"], stale["collisions"]), (False, []))
        self.assertIn("rebuild the atlas", stale["reason"])
        slice2 = _classes(self._report("UPDATE facts SET id = 'registrations-1' WHERE kind = 'atlas-index'"))["class:y.Bar"]
        self.assertEqual(slice2["checked"], False)  # built by slice 2: no vanilla class names, no unread-class facts
        self.assertIn("rebuild the atlas", slice2["reason"])
        bare = _classes(self._report("DELETE FROM mods WHERE id = 'vanilla'"))["class:y.Bar"]
        self.assertEqual((bare["checked"], bare["reason"]), (False, NO_VANILLA))


if __name__ == "__main__":
    unittest.main()

"""94.G5 slice 2: atlas facts for what registers a combat plugin, a star system or a custom start, and nested settings keys
(atlas/atlas_registrations.py)."""
from __future__ import annotations

import sqlite3
import struct
import unittest

from bridgeforge.atlas import atlas
from bridgeforge.atlas.atlas_data import DATA_KINDS, extract_data_facts
from bridgeforge.atlas.atlas_jar import extract_jar
from bridgeforge.atlas.atlas_rules import _verdict
from bridgeforge.atlas.atlas_registrations import (INDEX_MARKER_ID, INDEX_MARKER_KIND, READ_MARKER_ID, REGISTRATION_KINDS, SPEC_MARKER_ID, indexed_setting_path,
                                                   pointer_token)
from bridgeforge.genome.closure import pointer
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import make_jar, make_mod

SECTOR = "com/fs/starfarer/api/campaign/SectorAPI"
CREATE = "(Ljava/lang/String;)Lcom/fs/starfarer/api/campaign/StarSystemAPI;"


def generator_class(name: str, system: str | None, descriptor: str = f"(L{SECTOR};)V") -> bytes:
    """A class whose `generate(SectorAPI)` passes `system` to createStarSystem through a local (as Eridani's generator does),
    or null when `system` is None (a name the scan cannot read). `descriptor` is the method's, for a malformed one."""
    pool: list[bytes] = []

    def add(raw: bytes) -> int:
        pool.append(raw)
        return len(pool)

    def utf8(text: str) -> int:
        data = text.encode("utf-8")
        return add(b"\x01" + struct.pack(">H", len(data)) + data)

    this = add(b"\x07" + struct.pack(">H", utf8(name)))
    base = add(b"\x07" + struct.pack(">H", utf8("java/lang/Object")))
    owner = add(b"\x07" + struct.pack(">H", utf8(SECTOR)))
    nat = add(b"\x0c" + struct.pack(">HH", utf8("createStarSystem"), utf8(CREATE)))
    method = add(b"\x0b" + struct.pack(">HH", owner, nat))
    constant = add(b"\x08" + struct.pack(">H", utf8(system))) if system is not None else 0
    gen, desc, code_name = utf8("generate"), utf8(descriptor), utf8("Code")
    push = (b"\x12" + bytes([constant]) + b"\x4d" + b"\x2b\x2c") if system is not None else b"\x2b\x01"
    code = push + b"\xb9" + struct.pack(">H", method) + b"\x02\x00" + b"\x57\xb1"
    body = struct.pack(">HHI", 3, 3, len(code)) + code + struct.pack(">HH", 0, 0)
    out = b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 52, len(pool) + 1) + b"".join(pool)
    out += struct.pack(">HHHH", 0x21, this, base, 0) + struct.pack(">H", 0)
    out += struct.pack(">HHHHH", 1, 0x0001, gen, desc, 1) + struct.pack(">HI", code_name, len(body)) + body
    return out + struct.pack(">H", 0)


def _rows(facts, kinds=REGISTRATION_KINDS) -> list[tuple[str, str, str]]:
    return sorted((f.kind, f.id, f.action) for f in facts if f.kind in kinds)


class SettingsPathTests(unittest.TestCase):
    def test_plugins_and_graphics_leaves_are_facts_with_the_full_pointer_and_categories_are_not(self) -> None:
        settings = ('{"plugins": {"x_Plug": "a.P", "a/b~c": "a.Q", "empty": ""},\n'
                    ' "graphics": {"intel": {"x_ill": "a.png"}, "loose": "b.png"},\n'
                    ' "designTypeColors": {"X": [1, 2, 3]}}')
        with resolved_temp_dir() as root:
            mod = make_mod(root, "m", {"data/config/settings.json": settings})
            facts = extract_data_facts(mod)
        self.assertEqual(_rows(facts), [("setting-path", "/graphics/intel/x_ill", "sets"),
                                        ("setting-path", "/plugins/a~1b~0c", "sets"),
                                        ("setting-path", "/plugins/empty", "sets"),
                                        ("setting-path", "/plugins/x_Plug", "sets")])
        line = next(f.line for f in facts if f.id == "/graphics/intel/x_ill")
        self.assertEqual(line, 2)

    def test_the_pointer_text_is_the_genes_own_and_only_the_indexed_shapes_are_checkable(self) -> None:
        for key in ("plain", "a/b", "t~ilde", "~/"):
            self.assertEqual("/" + pointer_token(key), pointer(key))
        self.assertTrue(indexed_setting_path(["plugins", "k"]))
        self.assertTrue(indexed_setting_path(["graphics", "intel", "k"]))
        for tokens in (["plugins"], ["plugins", "k", "x"], ["graphics", "intel"], ["graphics", "a", "b", "c"],
                       ["designTypeColors", "X"]):
            self.assertFalse(indexed_setting_path(tokens), tokens)


class CustomStartTests(unittest.TestCase):
    def test_every_start_id_in_nexerelins_file_is_a_fact_even_with_trailing_commas(self) -> None:
        text = '{"starts": [\n  {"id": "a_start", "className": "x.A",},\n  {"id": "b_start", "className": "x.B"},\n  {"name": "no id"},\n]}'
        with resolved_temp_dir() as root:
            mod = make_mod(root, "m", {"data/config/exerelin/customStarts.json": text})
            facts = extract_data_facts(mod)
            empty = make_mod(root, "n", {"data/config/exerelin/customStarts.json": "[1, 2]"})
            none = extract_data_facts(empty)
        self.assertEqual(_rows(facts), [("custom-start", "a_start", "defines"), ("custom-start", "b_start", "defines")])
        self.assertEqual(next(f.line for f in facts if f.id == "b_start"), 3)
        self.assertEqual(_rows(none), [])


class StarSystemTests(unittest.TestCase):
    def test_a_jar_generator_through_a_local_is_a_fact_and_a_computed_name_is_dynamic(self) -> None:
        with resolved_temp_dir() as root:
            jar = root / "m" / "jars" / "g.jar"
            make_jar(jar, {"g/Gen.class": generator_class("g/Gen", "Eridani Prime"), "g/Comp.class": generator_class("g/Comp", None)})
            facts = extract_jar(root / "m", jar).facts
        systems = [(f.id, f.action, f.file, f.confidence) for f in facts if f.kind == "star-system"]
        self.assertEqual(sorted(systems), [("<dynamic>", "defines", "jars/g.jar!g/Comp.class", "UNKNOWN"),
                                           ("Eridani Prime", "defines", "jars/g.jar!g/Gen.class", "REVIEW")])

    def test_a_class_naming_createstarsystem_that_cannot_be_read_is_dynamic_not_a_crash(self) -> None:
        with resolved_temp_dir() as root:
            jar = root / "m" / "jars" / "g.jar"
            refused = bytearray(generator_class("g/Cut", "Gone"))
            refused[10] = 0x63  # a constant-pool tag parse_class refuses
            make_jar(jar, {"g/Bad.class": generator_class("g/Bad", "Hidden", "(Lfoo)V"), "g/Cut.class": bytes(refused),
                           "g/Gen.class": generator_class("g/Gen", "Seen")})
            facts = extract_jar(root / "m", jar).facts
        self.assertEqual(sorted((f.id, f.file) for f in facts if f.kind == "star-system"),
                         [("<dynamic>", "jars/g.jar!g/Bad.class"), ("<dynamic>", "jars/g.jar!g/Cut.class"),
                          ("Seen", "jars/g.jar!g/Gen.class")])
        self.assertIn("g.Gen", [f.id for f in facts if f.kind == "class"])  # the rest of the jar is still indexed

    def test_vanillas_api_jar_systems_are_read_and_a_partial_core_copy_is_not_vanilla(self) -> None:
        with resolved_temp_dir() as root:
            core = root / "starsector-core"
            _write(core / "data" / "config" / "settings.json", "{}")
            make_jar(core / "starfarer.api.jar", {"w/Limbo.class": generator_class("w/Limbo", "Limbo")})
            facts, _ = atlas.index_mod(core)
            stub = root / "cache" / "starsector-core"
            _write(stub / "data" / "missions" / "m" / "descriptor.json", "{}")
            found = (atlas.discover_mods(core), atlas.discover_mods(root / "cache"))
        self.assertEqual([(f.id, f.file) for f in facts if f.kind == "star-system"], [("Limbo", "starfarer.api.jar!w/Limbo.class")])
        self.assertEqual(found, ([core], []))

    def test_a_loose_generator_is_a_fact_a_commented_call_is_not_and_vanilla_is_read_too(self) -> None:
        source = ('package data.scripts;\npublic class Gen {\n void g(SectorAPI s) {\n'
                  '  s.createStarSystem( "Al Gebbar" );\n  // s.createStarSystem("Ghost");\n  s.createStarSystem(NAME);\n }\n}\n')
        with resolved_temp_dir() as root:
            mod = make_mod(root / "mods", "m", {"data/scripts/Gen.java": source})
            core = root / "starsector-core"
            _write(core / "data" / "scripts" / "world" / "SectorGen.java", source.replace("Al Gebbar", "Corvus"))
            _write(core / "data" / "config" / "settings.json", "{}")
            mod_facts, _ = atlas.index_mod(mod)
            core_facts, literals = atlas.index_mod(core)
        self.assertEqual([(f.id, f.line) for f in mod_facts if f.kind == "star-system"], [("Al Gebbar", 4), ("<dynamic>", 6)])
        self.assertEqual([f.id for f in core_facts if f.kind == "star-system"], ["Corvus", "<dynamic>"])
        self.assertEqual(literals, [])  # vanilla's code is still not indexed beyond the systems it creates


class MarkerTests(unittest.TestCase):
    def test_every_indexed_mod_and_vanilla_carry_the_marker_and_the_new_kinds_stay_out_of_data_kinds(self) -> None:
        with resolved_temp_dir() as root:
            mod = make_mod(root / "mods", "m")
            core = root / "starsector-core"
            _write(core / "data" / "config" / "settings.json", "{}")
            marks = [[(f.kind, f.id) for f in atlas.index_mod(path)[0] if f.kind == INDEX_MARKER_KIND] for path in (mod, core)]
        self.assertEqual(marks, [[(INDEX_MARKER_KIND, INDEX_MARKER_ID), (INDEX_MARKER_KIND, SPEC_MARKER_ID),
                                  (INDEX_MARKER_KIND, READ_MARKER_ID)]] * 2)
        self.assertEqual(REGISTRATION_KINDS & DATA_KINDS, frozenset())  # rule_dup_define and `overrides` read DATA_KINDS

    def test_a_computed_star_system_name_is_not_counted_as_a_dynamic_id_lookup_in_the_atlas_verdict(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE facts (mod TEXT, version TEXT, kind TEXT, id TEXT, action TEXT)")
        conn.execute("INSERT INTO facts VALUES ('m', '1', 'star-system', '<dynamic>', 'defines')")
        quiet = _verdict(conn, {"id": "m", "version": "1"}, [])
        conn.execute("INSERT INTO facts VALUES ('m', '1', 'industry', '<dynamic>', 'reads')")
        lookup = _verdict(conn, {"id": "m", "version": "1"}, [])
        self.assertEqual((quiet["status"], lookup["dynamic_lookups"]), ("no static conflicts found", 1))


if __name__ == "__main__":
    unittest.main()

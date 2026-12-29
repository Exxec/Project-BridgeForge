"""94.G5 collision slices 1 and 2: a read-only join of Mod Atlas facts to banked genes (genome/collisions.py), with the
registration facts of slice 2 (atlas/atlas_registrations.py) for combat-plugin, star-system and custom-start anchors and
nested settings keys."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.atlas import atlas_report, atlas_unread
from bridgeforge.genome.bank import Bank, put
from bridgeforge.genome.collisions import collisions, gene_ids, render, run_cli
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import build as build_atlas, class_bytes, make_jar, make_mod, make_vanilla
from tests.test_atlas_registrations import generator_class
from tests.test_gene_bank import _base


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hand_bank(root: Path, mod_id: str, anchor: str, provides: list[str], members: list[dict] | None = None) -> Path:
    """A bank holding one current record whose manifest provides `provides`; ROOT and index.json by Bank.finish."""
    bank = root / "Genes"
    manifest = {"anchors": [anchor], "provides": provides, "members": members or [], "kind": anchor.split(":", 1)[0]}
    text = json.dumps(manifest, sort_keys=True)
    digest = _sha(text.encode("utf-8"))
    _write(bank / "manifests" / digest[:2] / f"{digest}.json", text)
    source = {"mod_id": mod_id, "mod_version": "1.0", "folder": "working", "path": f"In operation/{mod_id}/working"}
    record = {"manifest": digest, "identity": "e" * 64, "kind": manifest["kind"], "anchor": anchor, "source": source,
              "build": "0.98.5a-RC7", "licence": "UNRECORDED", "members": {}, "donor": {}, "needs_genes": [], "needs_refused": {}}
    _write(bank / "records" / f"{'a' * 64}.json", json.dumps(record, sort_keys=True))
    entries = [{"path": source["path"], "folder": "working", "anchor": anchor, "build": "0.98.5a-RC7", "records": ["a" * 64]}]
    _write(bank / "entries.json", json.dumps(entries))
    Bank(bank).finish()
    return bank


def _snapshot(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): _sha(p.read_bytes()) for p in sorted(folder.rglob("*")) if p.is_file()}


def _cli(gene: str, bank: Path, db: Path, host: str | None = None, as_json: bool = True) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = run_cli(SimpleNamespace(gene=gene, bank=bank, db=db, host=host, json=as_json))
    return code, out.getvalue()


def _by_id(report: dict) -> dict[str, dict]:
    return {row["id"]: row for row in report["ids"]}


class PlantedCollisionTests(unittest.TestCase):
    def test_a_planted_id_collision_with_a_host_is_found_and_neither_the_bank_nor_the_atlas_changes(self) -> None:
        with resolved_temp_dir() as root:
            base, working, core, _ = _base(root)
            put(working, "hull:fx_ship", core, bank=root / "Genes", base=base)
            make_vanilla(root)
            make_mod(root / "mods", "hostmod", {"data/hulls/ship_data.csv": "name,id\nPlanted,fx_ship\n"})
            make_mod(root / "mods", "bystander", {"data/hulls/ship_data.csv": "name,id\nOther,by_ship\n"})
            db, _ = build_atlas(root)
            with contextlib.closing(sqlite3.connect(db)) as conn:  # an atlas older than the schema: a write-mode open adds it back
                conn.execute("DROP INDEX census_by_symbol")
                conn.commit()
            bank = Bank(root / "Genes")
            before = (_snapshot(bank.root), bank.root_hash(), _sha(db.read_bytes()), sorted(p.name for p in db.parent.iterdir()))
            code, text = _cli("hull:fx_ship", bank.root, db, host="hostmod")
            after = (_snapshot(bank.root), bank.root_hash(), _sha(db.read_bytes()), sorted(p.name for p in db.parent.iterdir()))
            stored_root = (bank.root / "ROOT").read_text(encoding="utf-8").strip()
        report = json.loads(text)
        self.assertEqual(code, 1)
        self.assertEqual(before, after)
        self.assertEqual(report["bank_root"], stored_root)
        self.assertEqual(stored_root, before[1])
        (hit,) = _by_id(report)["hull:fx_ship"]["collisions"]
        self.assertEqual((hit["mod"], hit["relation"]), ("hostmod", "defines"))
        self.assertEqual(report["hosts"], [{"id": "hostmod", "version": "1.0", "name": "hostmod"}])
        self.assertNotIn("path", json.dumps(report["hosts"]))  # the atlas's mods.path never leaves it
        self.assertNotIn(str(root), text)


class JoinTests(unittest.TestCase):
    """One atlas for the class (no test writes to it; each makes its own bank): building it per test cost ~20s a module."""

    @classmethod
    def setUpClass(cls) -> None:
        stack = contextlib.ExitStack()
        cls.addClassCleanup(stack.close)
        cls.db = cls._build(stack.enter_context(resolved_temp_dir()))

    def _atlas(self, root: Path) -> Path:
        return self.db

    @staticmethod
    def _build(root: Path) -> Path:
        make_vanilla(root, {"data/scripts/world/SectorGen.java": 'public class SectorGen { void g() { s.createStarSystem("Corvus"); } }'})
        make_mod(root / "mods", "donor", {"data/hullmods/hull_mods.csv": "name,id\nTanks,x_tanks\n",
                                          "data/hulls/ship_data.csv": "name,id\nHull,x_hull\n"})
        make_mod(root / "mods", "hosta", {"data/hulls/ship_data.csv": "name,id\nSame,x_hull\n",
                                          "data/shipsystems/ship_systems.csv": "name,id\nSys,x_sys\n",
                                          "data/weapons/weapon_data.csv": "name,id\nGun,x_tanks\n",
                                          "data/config/settings.json": '{"x_rate": 2, "plugins": {"x_plug": "a.P", "a_other": "a.Q"}, '
                                                                       '"graphics": {"intel": {"x_ill": "a.png"}, "ships": {"a": "a.png"}}}',
                                          "data/config/exerelin/customStarts.json": '{"starts": [{"id": "x_start", "className": "a.S"},]}',
                                          "data/scripts/Gen.java": 'class Gen { void g() { s.createStarSystem("X Loose"); } }',
                                          "data/campaign/special_items.csv": "name,id\nItem,x_item\n"})
        hostb = make_mod(root / "mods", "hostb", {"data/hullmods/hull_mods.csv": "name,id\nAlso,x_tanks\n",
                                                  "mod_info.json": json.dumps({"id": "hostb", "name": "hostb", "version": "1.0",
                                                                               "jars": ["jars/g.jar"]})})
        make_jar(hostb / "jars" / "g.jar", {"g/Gen.class": generator_class("g/Gen", "X Jar")})
        make_mod(root / "mods", "reader", {"data/scripts/Reader.java": 'package data.scripts;\n'
                                           'public class Reader { static final String ID = "x_hull"; }\n'})
        return build_atlas(root)[0]

    def test_without_a_host_every_closure_id_is_joined_and_the_donor_is_left_out(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "hullmod:x_tanks", ["hull:x_hull", "hullmod:x_tanks"])
            report = collisions("hullmod:x_tanks", db=db, bank=bank)
        rows = _by_id(report)
        self.assertEqual([(c["mod"], c["relation"]) for c in rows["hull:x_hull"]["collisions"]],
                         [("hosta", "defines"), ("reader", "uses")])  # a closure id, not the anchor
        self.assertEqual([c["mod"] for c in rows["hullmod:x_tanks"]["collisions"]], ["hostb"])
        self.assertEqual(report["donor_mods"], ["donor"])
        self.assertEqual([c["mod"] for c in rows["hullmod:x_tanks"]["cross_kind"]], ["hosta"])  # a weapon of the same name
        self.assertEqual(report["counts"], {"ids": 2, "classes": 0, "files": 0, "entries": 0, "not_checked": 0, "colliding_ids": 2, "defines": 2, "uses": 1,
                                            "cross_kind": 1})

    def test_a_named_host_limits_the_join_to_that_mod(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "hullmod:x_tanks", ["hull:x_hull", "hullmod:x_tanks"])
            report = collisions("hullmod:x_tanks", db=db, bank=bank, host="hostb")
        rows = _by_id(report)
        self.assertEqual((rows["hull:x_hull"]["collisions"], [c["mod"] for c in rows["hullmod:x_tanks"]["collisions"]]),
                         ([], ["hostb"]))

    def test_a_ship_system_is_the_atlas_kind_system_and_a_settings_key_is_joined_too(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            members = [{"what": "json-entry", "path": "data/config/settings.json#/x_rate", "sha256": "0" * 64}]
            bank = _hand_bank(root, "donor", "shipsystem:x_sys", ["shipsystem:x_sys"], members)
            report = collisions("shipsystem:x_sys", db=db, bank=bank, host="hosta")
        rows = _by_id(report)
        self.assertEqual((rows["shipsystem:x_sys"]["collisions"][0]["relation"], rows["shipsystem:x_sys"]["cross_kind"]),
                         ("defines", []))
        self.assertEqual(rows["setting:x_rate"]["collisions"][0]["relation"], "defines")

    def test_a_special_item_is_the_atlas_kind_special_item_so_a_planted_collision_is_found(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "star-system:Foo", ["special-item:x_item", "star-system:Foo"])
            code, text = _cli("star-system:Foo", bank, db)
        row = _by_id(json.loads(text))["special-item:x_item"]
        self.assertEqual((code, [(c["mod"], c["relation"]) for c in row["collisions"]], row["cross_kind"]),
                         (1, [("hosta", "defines")], []))

    def test_a_kind_the_atlas_does_not_index_is_not_checked_rather_than_clean(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            provides = ["entity-type:x_hull", "star-system:Foo", "terrain-type:x_tanks"]
            bank = _hand_bank(root, "donor", "star-system:Foo", provides)
            report = collisions("star-system:Foo", db=db, bank=bank)
        rows = _by_id(report)
        self.assertEqual((report["counts"]["not_checked"], [rows[i]["checked"] for i in provides]), (2, [False, True, False]))
        self.assertEqual(report["counts"]["cross_kind"], 0)  # a hull and a hull mod of these names are not looked up at all
        self.assertIn("entity-type:x_hull  NOT CHECKED (the atlas does not index this kind)", render(report))

    def test_a_combat_plugin_anchor_and_its_registration_collide_with_a_host_registering_the_same_plugins_key(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            members = [{"what": "json-entry", "path": "data/config/settings.json#/plugins/x_plug", "sha256": "0" * 64}]
            bank = _hand_bank(root, "donor", "combat-plugin:x_plug", ["combat-plugin:x_plug"], members)
            report = collisions("combat-plugin:x_plug", db=db, bank=bank)
            other = _hand_bank(root / "o", "donor", "combat-plugin:y_plug", ["combat-plugin:y_plug"])
            clean = collisions("combat-plugin:y_plug", db=db, bank=other)
        rows = _by_id(report)
        for ident in ("combat-plugin:x_plug", "setting-path:/plugins/x_plug"):
            self.assertEqual([(c["mod"], c["relation"], c["rows"][0]["kind"]) for c in rows[ident]["collisions"]],
                             [("hosta", "defines", "setting-path")], ident)
        self.assertEqual(report["counts"]["not_checked"], 0)
        # hosta and vanilla both have a plugins block, and still neither touches y_plug: no top-level-key noise
        self.assertEqual((clean["counts"]["colliding_ids"], clean["counts"]["not_checked"]), (0, 0))

    def test_a_star_system_anchor_collides_with_a_jar_or_loose_generator_and_with_vanilla(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            provides = ["star-system:X Jar", "star-system:X Loose", "star-system:Corvus", "star-system:Nowhere"]
            bank = _hand_bank(root, "donor", "star-system:X Jar", provides)
            rows = _by_id(collisions("star-system:X Jar", db=db, bank=bank))
        self.assertEqual({i: [(c["mod"], c["relation"]) for c in rows[i]["collisions"]] for i in provides},
                         {"star-system:X Jar": [("hostb", "defines")], "star-system:X Loose": [("hosta", "defines")],
                          "star-system:Corvus": [("vanilla", "defines")], "star-system:Nowhere": []})
        self.assertTrue(all(rows[i]["checked"] for i in provides))

    def test_a_custom_start_anchor_collides_with_a_host_listing_the_same_start_id(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "custom-start:x_start", ["custom-start:x_start"])
            code, text = _cli("custom-start:x_start", bank, db)
        (hit,) = _by_id(json.loads(text))["custom-start:x_start"]["collisions"]
        self.assertEqual((code, hit["mod"], hit["relation"], hit["rows"][0]["file"]),
                         (1, "hosta", "defines", "data/config/exerelin/customStarts.json"))

    def test_a_graphics_key_is_joined_by_its_full_pointer_and_an_unindexed_nested_pointer_is_not_checked(self) -> None:
        pointers = ["/graphics/intel/x_ill", "/graphics/ships/x", "/graphics/ships", "/designTypeColors/x"]
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            members = [{"what": "json-entry", "path": f"data/config/settings.json#{p}", "sha256": "0" * 64} for p in pointers]
            bank = _hand_bank(root, "donor", "hullmod:x_alone", ["hullmod:x_alone"], members)
            report = collisions("hullmod:x_alone", db=db, bank=bank)
        rows = _by_id(report)
        self.assertEqual([(rows[f"setting-path:{p}"]["checked"], [c["mod"] for c in rows[f"setting-path:{p}"]["collisions"]])
                          for p in pointers], [(True, ["hosta"]), (True, []), (False, []), (False, [])])
        self.assertIn("setting-path:/designTypeColors/x  NOT CHECKED (the atlas indexes nested settings keys only under "
                      "/plugins/<key> and /graphics/<category>/<key>)", render(report))

    def test_a_gene_no_other_mod_touches_exits_0(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "hull:x_alone", ["hull:x_alone"])
            code, text = _cli("hull:x_alone", bank, db, as_json=False)
        self.assertEqual(code, 0)
        self.assertIn("0 id(s) collide", text)

    def test_a_malformed_record_or_manifest_is_refused_not_a_traceback(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "hull:x_hull", ["hull:x_hull"])
            record_file = bank / "records" / f"{'a' * 64}.json"
            record = json.loads(record_file.read_text(encoding="utf-8"))
            _write(record_file, json.dumps({k: v for k, v in record.items() if k != "source"}))
            no_source, _ = _cli("hull:x_hull", bank, db)
            _write(record_file, json.dumps(record))
            manifest_file = next((bank / "manifests").rglob("*.json"))
            _write(manifest_file, json.dumps({"provides": "hull:x_hull", "members": ["not a member"]}))
            odd_manifest, text = _cli("hull:x_hull", bank, db)
        self.assertEqual((no_source, odd_manifest, json.loads(text)["counts"]["ids"]), (2, 0, 0))

    def test_an_unknown_gene_or_a_missing_atlas_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            db = self._atlas(root)
            bank = _hand_bank(root, "donor", "hullmod:x_tanks", ["hullmod:x_tanks"])
            unknown, _ = _cli("hullmod:nothing", bank, db)
            no_atlas, _ = _cli("hullmod:x_tanks", bank, root / "none.sqlite")
            created = (root / "none.sqlite").exists()
        self.assertEqual((unknown, no_atlas, created), (2, 2, False))

    def test_gene_ids_join_a_top_level_settings_key_and_leave_a_nested_pointer_unchecked(self) -> None:
        manifest = {"provides": ["hull:a", "weapon:b"],
                    "members": [{"what": "json-entry", "path": "data/config/settings.json#/k~1x"},
                                {"what": "json-entry", "path": "data/config/settings.json#/graphics/ships/a"},
                                {"what": "json-entry", "path": "data/config/sounds.json#/snd"},
                                {"what": "file", "path": "data/config/settings.json"}]}
        self.assertEqual(gene_ids(manifest), ["hull:a", "setting-path:/graphics/ships/a", "setting:k/x", "weapon:b"])



class SpecFileTests(unittest.TestCase):
    """106.3: ids from spec files as the game lists them, and vanilla in every join."""

    @classmethod
    def setUpClass(cls) -> None:
        stack = contextlib.ExitStack()
        cls.addClassCleanup(stack.close)
        root = stack.enter_context(resolved_temp_dir())
        make_vanilla(root, {"data/variants/v_file.variant": '{"variantId": "van_var"}'})
        make_mod(root / "mods", "hosta", {
            "data/weapons/proj/other.proj": '{"id": "x_shot"}', "data/shipsystems/proj/f.proj": '{"id": "x_flare"}',
            "data/variants/file_a.variant": '{"variantId": "x_var"}', "data/variants/pack/file_b.variant": '{"variantId": "van_var"}',
            "data/variants/a/b/deep.variant": '{"variantId": "x_deep"}', "data/hulls/skins/pack/s.skin": '{"skinHullId": "x_skin"}'})
        make_mod(root / "mods", "hostb")
        cls.db = build_atlas(root)[0]

    def _run(self, provides: list[str], files: dict[str, str] | None = None, *, host: str | None = None, db: Path | None = None,
             settings: tuple[str, ...] = (), store: bool = True) -> tuple[int, dict[str, dict]]:
        with resolved_temp_dir() as root:
            members = [{"what": "file", "path": path, "sha256": _sha(text.encode())} for path, text in (files or {}).items()]
            for member, text in zip(members, (files or {}).values(), strict=True):
                if store:
                    _write(root / "Genes" / "blobs" / member["sha256"][:2] / member["sha256"], text)
            members += [{"what": "json-entry", "path": f"data/config/settings.json#/{key}", "sha256": "0" * 64} for key in settings]
            bank = _hand_bank(root, "donor", provides[0], provides, members)
            code, text = _cli(provides[0], bank, db or self.db, host=host)
        return code, _by_id(json.loads(text))

    def test_a_projectile_id_is_joined_wherever_the_game_reads_the_file(self) -> None:
        for ident in ("x_shot", "x_flare"):
            code, rows = self._run(["weapon:x"], {f"data/weapons/proj/{ident}.proj": f'{{"id": "{ident}"}}'})
            self.assertEqual((code, [(c["mod"], c["relation"]) for c in rows[f"projectile:{ident}"]["collisions"]]), (1, [("hosta", "defines")]))
        code, rows = self._run(["weapon:x"], {"data/weapons/proj/n.proj": '{"id": "x_new"}'})
        self.assertEqual((code, rows["projectile:x_new"]["checked"]), (0, True))

    def test_a_spec_file_missing_from_the_bank_is_not_checked(self) -> None:
        code, rows = self._run(["weapon:x"], {"data/weapons/proj/n.proj": '{"id": "x_new"}'}, store=False)
        self.assertEqual((code, rows["spec-file:data/weapons/proj/n.proj"]["checked"]), (3, False))

    def test_a_variant_goes_by_its_variant_id_and_a_skin_one_folder_down_counts(self) -> None:
        _, rows = self._run(["variant:x_var", "hull:x_skin", "variant:file_a", "variant:x_deep"])
        self.assertEqual({i: [c["mod"] for c in r["collisions"]] for i, r in rows.items()},
                         {"variant:x_var": ["hosta"], "hull:x_skin": ["hosta"], "variant:file_a": [], "variant:x_deep": []})
        with contextlib.closing(sqlite3.connect(self.db)) as conn:  # `overrides` compares the same ids
            self.assertEqual(conn.execute("SELECT mod, id FROM facts WHERE kind = 'variant' AND action = 'overrides'").fetchall(), [("hosta", "van_var")])

    def test_vanilla_is_joined_against_one_named_host_too(self) -> None:
        for host in ("hostb", None):
            code, rows = self._run(["hull:wolf"], host=host, settings=("maxShips",))
            self.assertEqual((code, [[c["mod"] for c in rows[i]["collisions"]] for i in ("hull:wolf", "setting:maxShips")]), (1, [["vanilla"]] * 2), host)
        self.assertEqual(self._run(["hull:x_new"], host="hostb")[0], 0)

    def test_an_older_atlas_or_one_without_vanilla_lists_its_hits_but_checks_nothing_off(self) -> None:
        with resolved_temp_dir() as root:
            for number, (sql, reason) in enumerate((("DELETE FROM facts WHERE id = 'spec-ids-1'", "3 indexed mod(s) were indexed before variants"),
                                                    ("DELETE FROM mods WHERE id = 'vanilla'", "holds no vanilla core"))):
                db = root / f"{number}.sqlite"
                db.write_bytes(self.db.read_bytes())
                with contextlib.closing(sqlite3.connect(db)) as conn:
                    conn.execute(sql)
                    conn.commit()
                _, rows = self._run(["variant:x_var", "wing:x"], db=db)
                self.assertEqual((rows["variant:x_var"]["checked"], [c["mod"] for c in rows["variant:x_var"]["collisions"]]), (False, ["hosta"]))
                self.assertIn(reason, rows["variant:x_var"]["reason"])
                self.assertEqual(rows["wing:x"]["checked"], number == 0)  # an old atlas still answers for a table's ids


class StaleAtlasTests(unittest.TestCase):
    def test_an_atlas_built_before_the_registration_facts_leaves_them_not_checked_rather_than_clean(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "hostc", {"data/config/settings.json": '{"plugins": {"x_plug": "c.P"}}',
                                              "data/hulls/ship_data.csv": "name,id\nH,x_hull\n"})
            make_mod(root / "mods", "hostd", {"data/config/settings.json": '{"plugins": {"d_plug": "d.P"}}'})
            db = build_atlas(root)[0]
            members = [{"what": "json-entry", "path": "data/config/settings.json#/plugins/x_plug", "sha256": "0" * 64}]
            provides = ["combat-plugin:x_plug", "custom-start:x_start", "hull:x_hull", "star-system:X"]
            bank = _hand_bank(root, "donor", "combat-plugin:x_plug", provides, members)
            fresh = collisions("combat-plugin:x_plug", db=db, bank=bank)
            with contextlib.closing(sqlite3.connect(db)) as conn:  # hostd as an older build indexed it: no marker, no new facts
                conn.execute("DELETE FROM facts WHERE mod = 'hostd' AND kind IN ('atlas-index', 'setting-path')")
                conn.commit()
            stale = collisions("combat-plugin:x_plug", db=db, bank=bank)
            other_host = collisions("combat-plugin:x_plug", db=db, bank=bank, host="hostc")
        self.assertEqual(fresh["counts"]["not_checked"], 0)
        rows = _by_id(stale)
        self.assertEqual([rows[i]["checked"] for i in sorted(rows)], [False, False, False, False, False])
        self.assertEqual(rows["hull:x_hull"]["collisions"][0]["mod"], "hostc")  # joined, but hostd's skins are not known (106.3)
        self.assertIn("were indexed before variants, skins and projectiles", rows["hull:x_hull"]["reason"])
        self.assertIn("1 indexed mod(s) were indexed before these facts (hostd); rebuild the atlas", rows["star-system:X"]["reason"])
        self.assertEqual(other_host["counts"]["not_checked"], 0)  # hostc itself carries the marker

    def test_a_table_or_class_of_a_host_that_could_not_be_read_leaves_its_kinds_not_checked(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "quote", {"data/weapons/weapon_data.csv": 'name,id\nOne,w1\n"never closed,w2\n'})
            cut = make_mod(root / "mods", "cut", {"mod_info.json": json.dumps({"id": "cut", "name": "cut", "version": "1", "jars": ["c.jar"]})})
            make_jar(cut / "c.jar", {"m/Gen.class": class_bytes("m/Gen")[:40]})
            make_mod(root / "mods", "whole", {"data/weapons/weapon_data.csv": "name,id\nOne,w9\n"})
            db = build_atlas(root)[0]
            bank = _hand_bank(root, "donor", "weapon:w1", ["weapon:w1", "weapon:w2", "star-system:X", "hullmod:h"])
            rows = _by_id(collisions("weapon:w1", db=db, bank=bank))
            alone = collisions("weapon:w1", db=db, bank=bank, host="whole")
        self.assertEqual({ident: row["checked"] for ident, row in rows.items()},
                         {"weapon:w1": False, "weapon:w2": False, "star-system:X": False, "hullmod:h": True})
        self.assertEqual([hit["mod"] for hit in rows["weapon:w1"]["collisions"]], ["quote"])  # a hit stays listed
        self.assertIn("quote: data/weapons/weapon_data.csv (a quote opened", rows["weapon:w2"]["reason"])
        self.assertIn("cut: c.jar (1 of 1 class entries could not be read", rows["star-system:X"]["reason"])
        self.assertEqual(alone["counts"]["not_checked"], 0)

    def test_what_could_not_be_read_is_looked_up_once_for_all_ids(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            db = build_atlas(root)[0]
            bank = _hand_bank(root, "donor", "weapon:w1", ["weapon:w1", "weapon:w2", "hullmod:h"])
            asked = mock.Mock(wraps=atlas_unread.not_read)
            with mock.patch.object(atlas_unread, "not_read", asked), mock.patch.object(atlas_report, "not_read", asked):
                collisions("weapon:w1", db=db, bank=bank)
        self.assertEqual(asked.call_count, 1)

    def test_a_host_that_may_create_a_system_under_an_unreadable_name_leaves_star_system_ids_not_checked(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "computed", {"data/scripts/Gen.java": "class Gen { void g() { s.createStarSystem(NAME); } }"})
            broken = make_mod(root / "mods", "broken", {"mod_info.json": json.dumps({"id": "broken", "name": "broken", "version": "1",
                                                                                     "jars": ["jars/b.jar"]})})
            _write(broken / "jars" / "b.jar", "not a zip")
            make_mod(root / "mods", "literal", {"data/scripts/Gen.java": 'class Gen { void g() { s.createStarSystem("X"); } }',
                                                "data/hulls/ship_data.csv": "name,id\nH,x_hull\n"})
            db = build_atlas(root)[0]
            bank = _hand_bank(root, "donor", "star-system:X", ["hull:x_hull", "star-system:X"])
            everyone = collisions("star-system:X", db=db, bank=bank)
            one = collisions("star-system:X", db=db, bank=bank, host="literal")
        row = _by_id(everyone)["star-system:X"]
        self.assertEqual((row["checked"], [c["mod"] for c in row["collisions"]]), (False, ["literal"]))  # hits still listed
        self.assertIn("1 indexed mod(s) may create star systems under names the scan cannot read (computed)", row["reason"])
        self.assertIn("1 indexed mod(s) could not be read whole (broken: jars/b.jar (BadZipFile", row["reason"])
        self.assertTrue(_by_id(everyone)["hull:x_hull"]["checked"])
        self.assertEqual((_by_id(one)["star-system:X"]["checked"], one["counts"]["not_checked"]), (True, 0))


if __name__ == "__main__":
    unittest.main()

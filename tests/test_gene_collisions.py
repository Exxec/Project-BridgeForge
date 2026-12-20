"""94.G5 first collision slice: a read-only join of Mod Atlas facts to banked genes (genome/collisions.py)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace

from bridgeforge.genome.bank import Bank, put
from bridgeforge.genome.collisions import collisions, gene_ids, render, run_cli
from tests.support import resolved_temp_dir, write_text as _write
from tests.test_atlas import build as build_atlas, make_mod, make_vanilla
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
        make_vanilla(root)
        make_mod(root / "mods", "donor", {"data/hullmods/hull_mods.csv": "name,id\nTanks,x_tanks\n",
                                          "data/hulls/ship_data.csv": "name,id\nHull,x_hull\n"})
        make_mod(root / "mods", "hosta", {"data/hulls/ship_data.csv": "name,id\nSame,x_hull\n",
                                          "data/shipsystems/ship_systems.csv": "name,id\nSys,x_sys\n",
                                          "data/weapons/weapon_data.csv": "name,id\nGun,x_tanks\n",
                                          "data/config/settings.json": '{"x_rate": 2}',
                                          "data/campaign/special_items.csv": "name,id\nItem,x_item\n"})
        make_mod(root / "mods", "hostb", {"data/hullmods/hull_mods.csv": "name,id\nAlso,x_tanks\n"})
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
        self.assertEqual(report["counts"], {"ids": 2, "not_checked": 0, "colliding_ids": 2, "defines": 2, "uses": 1,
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
        self.assertEqual((report["counts"]["not_checked"], [rows[i]["checked"] for i in provides]), (3, [False, False, False]))
        self.assertEqual(report["counts"]["cross_kind"], 0)  # a hull and a hull mod of these names are not looked up at all
        self.assertIn("star-system:Foo  NOT CHECKED", render(report))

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

    def test_a_nested_settings_pointer_is_not_checked_even_when_a_host_sets_its_top_level_key(self) -> None:
        with resolved_temp_dir() as root:
            make_vanilla(root)
            make_mod(root / "mods", "donor", {"data/hullmods/hull_mods.csv": "name,id\nTanks,x_tanks\n"})
            make_mod(root / "mods", "hostc", {"data/config/settings.json": '{"graphics": {"ships": {"c": "c.png"}}}'})
            db = build_atlas(root)[0]
            members = [{"what": "json-entry", "path": "data/config/settings.json#/graphics/ships/x", "sha256": "0" * 64}]
            bank = _hand_bank(root, "donor", "hullmod:x_tanks", ["hullmod:x_tanks"], members)
            report = collisions("hullmod:x_tanks", db=db, bank=bank)
        row = _by_id(report)["setting-path:/graphics/ships/x"]
        self.assertEqual((row["checked"], row["collisions"], report["counts"]["colliding_ids"]), (False, [], 0))


if __name__ == "__main__":
    unittest.main()

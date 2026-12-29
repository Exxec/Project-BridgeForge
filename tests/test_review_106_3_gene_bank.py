"""ROADMAP-3 106.3, review area 5: `gene impact` and `gene bank` reports that read clean over something gone, stale or damaged."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.genome import gene_set, impact
from bridgeforge.genome.bank import Bank, put, rebuild, run_bank_cli
from bridgeforge.genome.impact import gene_bank_impact, render
from bridgeforge.genome.vanilla_needs import need_hits
from tests.bound_runs import write_core_build
from tests.support import resolved_temp_dir, stub_core, write_text as _write
from tests.test_gene_bank import _base, _ship
from tests.test_gene_impact import _bank, _gene

SETTINGS = "data/config/settings.json"
NEEDS = ["commodity:food", "file graphics/v.png", "file:graphics/p.png", "graphics:misc/ring", "hullmod:vmod", "setting:vkey"]


def _core(folder: Path, build: str, *, whole: bool) -> Path:
    """A made-up core; without `whole` it lacks everything NEEDS names."""
    core = stub_core(folder)
    write_core_build(core, build)
    _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nK,kept\n" + ("V,vmod\n" if whole else ""))
    _write(core / "data" / "campaign" / "commodities.csv", "name,id\n" + ("F,food\n" if whole else ""))
    _write(core / SETTINGS, json.dumps({"vkey": 1, "graphics": {"misc": {"ring": "graphics/r.png"}}} if whole else {"graphics": {"misc": {}}}))
    if whole:
        _write(core / "graphics" / "v.png", "png")
        _write(core / "graphics" / "p.png", "png")
    return core


def _banked(root: Path, needs: list[str]) -> Path:
    donor = root / "donor"
    _write(donor / "mod_info.json", json.dumps({"id": "donor", "version": "1"}))
    _write(donor / "graphics" / "icon.png", "png")
    gene = _gene(donor, "hullmod:plain", [("file", "graphics/icon.png")])
    return _bank(root, donor, [{**gene, "needs": {**gene["needs"], "vanilla": needs}}])


def _record_file(bank: Path) -> Path:
    (path,) = (bank / "records").glob("*.json")
    return path


def _bank_cli(command: str, bank: Path, **more: object) -> tuple[int, str, str]:
    args = SimpleNamespace(**{"bank_command": command, "bank": bank, "kind": None, "anchor": None, "build": None, "licence": None, "history": False, **more})
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        code = run_bank_cli(args)
    return code, out.getvalue(), err.getvalue()


class VanillaNeedTests(unittest.TestCase):
    def test_a_gene_whose_vanilla_needs_are_gone_is_review_and_one_whose_needs_stand_is_clean(self) -> None:
        with resolved_temp_dir() as root:
            old, new, same = (_core(root / name, build, whole=whole) for name, build, whole in
                              (("old", "0.98.5a-RC7", True), ("new", "0.98.5a-RC10", False), ("same", "0.98.5a-RC10", True)))
            bank = _banked(root, [*NEEDS, "hullmod:kept"])
            (gone,), (clean,) = (gene_bank_impact(old, core, bank=bank)["records"] for core in (new, same))
        self.assertEqual((gone["verdict"], clean["verdict"], clean["data"]), ("REVIEW", "CLEAN", []))
        self.assertEqual(gone["data"], [{"kind": "vanilla-need-removed", "detail": need} for need in NEEDS])

    def test_a_need_neither_core_has_is_said_and_an_unknown_form_is_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            old, new = (_core(root / name, "0.98.5a-RC7", whole=False) for name in ("old", "new"))
            hits, unchecked = need_hits(["hullmod:vmod", "odd-kind:x", "no form"], old, new)
            text = render(gene_bank_impact(old, new, bank=_banked(root, ["odd-kind:x"])))
        self.assertEqual([h["detail"] for h in hits], ["hullmod:vmod (the old core lacks it too: described on another build)"])
        self.assertEqual(unchecked, ["no form", "odd-kind:x"])
        self.assertIn("not judged: odd-kind:x", text)


class DamagedRecordTests(unittest.TestCase):
    def test_a_damaged_current_record_or_manifest_is_unreadable_with_exit_1(self) -> None:
        for damage in ("record", "gone", "malformed", "manifest"):
            with self.subTest(damage=damage), resolved_temp_dir() as root:
                old, new = (_core(root / name, "0.98.5a-RC7", whole=True) for name in ("old", "new"))
                bank = _banked(root, [])
                record = _record_file(bank)
                manifest = next((bank / "manifests").rglob("*.json"))
                if damage == "gone":
                    record.unlink()
                else:
                    (manifest if damage == "manifest" else record).write_text("{}" if damage == "malformed" else "{ cut", encoding="utf-8")
                result = gene_bank_impact(old, new, bank=bank)
                args = SimpleNamespace(old_core=old, new_core=new, bank=bank, gene=None, write=None, restart=False, quiet=True, json=False)
                with contextlib.redirect_stdout(io.StringIO()):
                    code = impact.run_cli(args)
                named = gene_bank_impact(old, new, bank=bank, only="hullmod:plain")
            self.assertEqual((result["genes"], result["verdicts"]["UNREADABLE"], code), (1, 1, 1))
            self.assertEqual([(r["anchor"], r["worst"]) for r in result["by_source"]], [("hullmod:plain", "UNREADABLE")])
            self.assertEqual(named["verdicts"]["UNREADABLE"], 1)

    def test_bank_list_says_a_current_record_is_unreadable(self) -> None:
        with resolved_temp_dir() as root:
            bank = _banked(root, [])
            whole = _bank_cli("list", bank)
            _record_file(bank).write_text("{ cut", encoding="utf-8")
            damaged = _bank_cli("list", bank)
        self.assertEqual((whole[0], whole[2]), (0, ""))
        self.assertIn("hullmod:plain", whole[1])
        self.assertEqual(damaged[0], 1)
        self.assertIn("is missing or unreadable", damaged[2])

    def test_verify_compares_a_records_members_and_donor_needs_with_its_manifest(self) -> None:
        with resolved_temp_dir() as root:
            bank = _banked(root, [])
            target, path = Bank(bank), _record_file(bank)
            clean, record = target.verify(), json.loads(path.read_text(encoding="utf-8"))
            for field, words in (("members", "its members are not its manifest's"), ("donor", "its donor needs are not its manifest's")):
                other = {**record[field], "graphics/other.png": record["members"]["graphics/icon.png"]}
                path.write_text(json.dumps({**record, field: other}), encoding="utf-8")
                target.finish()  # the ROOT is right for the changed record: only the comparison can tell
                self.assertEqual([p for p in target.verify() if words in p], target.verify())
                self.assertEqual(len(target.verify()), 1)
        self.assertEqual(clean, [])


class MissingPartTests(unittest.TestCase):
    def test_put_list_and_verify_show_the_parts_a_gene_lists_as_missing(self) -> None:
        with resolved_temp_dir() as root:
            base, working, core, _ = _base(root)
            _write(working / "data" / "hulls" / "fx_ship.ship", json.dumps({"hullId": "fx_ship", "style": "LOW_TECH", "builtInMods": ["nope"]}))
            result = put(working, "hull:fx_ship", core, bank=root / "Genes", base=base)
            with mock.patch("bridgeforge.paths.data_root", return_value=base):
                printed = _bank_cli("put", root / "Genes", mod=working, anchor="hull:fx_ship", vanilla_core=core, folder="working", quiet=True)
            listed, verified = _bank_cli("list", root / "Genes"), _bank_cli("verify", root / "Genes")
        self.assertEqual([p.split(" (")[0] for p in result["missing"]["hull:fx_ship"]], ["hullmod:nope"])
        self.assertIn("hull:fx_ship lacks 1 part(s): hullmod:nope", printed[1])
        self.assertIn("missing parts: 1", listed[1])
        self.assertEqual((verified[0], "1 gene(s) list missing parts" in verified[1]), (0, True))


class ResumeTests(unittest.TestCase):
    def _interrupted(self, root: Path, change) -> tuple[int, str, str]:
        """(sources put again, the resumed rebuild's ROOT, a full rebuild's) after a rebuild stopped at its end and `change` ran."""
        base, working, core, _ = _base(root)
        bank = root / "Genes"
        put(working, "hull:fx_ship", core, bank=bank, base=base)
        with mock.patch("bridgeforge.progress.Checkpoint.finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            rebuild(core, bank=bank, quiet=True, base=base)
        with change(working, core):
            with mock.patch("bridgeforge.genome.bank.put", wraps=put) as again:
                resumed = rebuild(core, bank=bank, quiet=True, base=base)
            return again.call_count, resumed["root"], rebuild(core, bank=bank, quiet=True, base=base)["root"]

    def test_a_resumed_rebuild_puts_an_edited_source_again_and_skips_an_unchanged_one(self) -> None:
        @contextlib.contextmanager
        def edited(working, _core):
            _ship(working, 99)
            yield

        @contextlib.contextmanager
        def newer_code(_working, _core):
            with mock.patch("bridgeforge.scan.scan_registry.scanner_identity", return_value="other code"):
                yield

        @contextlib.contextmanager
        def other_core(_working, core):
            _write(core / "data" / "added.csv", "id\n")
            yield

        for name, change, puts in (("unchanged", lambda *_: contextlib.nullcontext(), 0), ("edited", edited, 1), ("code", newer_code, 1), ("core", other_core, 1)):
            with self.subTest(name=name), resolved_temp_dir() as root:
                count, resumed, full = self._interrupted(root, change)
                self.assertEqual((count, resumed), (puts, full))

    def test_a_walk_checkpoint_of_other_code_is_not_resumed(self) -> None:
        gene = {"members": [], "needs": {}}
        with resolved_temp_dir() as root, mock.patch.object(gene_set, "describe", return_value=gene) as described:
            _write(root / "mod" / "mod_info.json", "{}")
            for identity in ("a", "a", "b"):
                with mock.patch("bridgeforge.scan.scan_registry.scanner_identity", return_value=identity):
                    gene_set.walk(root / "mod", "hull:x", None, checkpoint_path=root / "walk.jsonl", quiet=True)
        self.assertEqual(described.call_count, 2)


if __name__ == "__main__":
    unittest.main()

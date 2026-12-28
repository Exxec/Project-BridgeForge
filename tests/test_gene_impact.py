"""94.G4, BridgeForge slice 1: `gene impact`, target-impact at gene scope over the gene bank (read-only).

The cores are test_target_impact's tiny fake ones (RC8's ShipAIConfig() and isBeingIgnored() against 0.98.5a-RC3's), plus a
hull_mods.csv whose columns differ. The donor jar holds a member class and a non-member class that both break: only the
member's may be reported.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.genome import impact
from bridgeforge.genome.bank import SOURCES, Bank, member_bytes
from bridgeforge.genome.impact import _inside, gene_bank_impact, render
from bridgeforge.target_impact_inputs import checkpoint_header
from tests.bound_runs import write_core_build
from tests.support import javac_path, resolved_temp_dir, write_text as _write
from tests.test_jar_linkage import _compile, _jar
from tests.test_target_impact import LOOSE, NEW_CORE, OLD_CORE

TABLE = "data/hullmods/hull_mods.csv"
MEMBER_AI = {"mod/Ai.java": "package mod; import com.fs.starfarer.api.combat.*;\n"
                            "public class Ai { Object make() { return new ShipAIConfig(); } void t(Tip t) { t.table(); } }"}
OUTSIDER = {"mod/Other.java": "package mod; import com.fs.starfarer.api.combat.*;\n"
                              "public class Other { boolean i(ShipAPI s) { return s.isBeingIgnored(); } }"}
BUILD = "0.98.5a-RC7"


def _core(root: Path, sources: dict[str, str], header: str, build: str) -> tuple[Path, Path]:
    classes = _compile(javac_path(), root / f"{root.name}build", sources)
    _jar(classes, root / "starfarer.api.jar")
    _write(root / TABLE, header + "\n")
    write_core_build(root, build)
    return root, classes


def _gene(donor: Path, anchor: str, members: list[tuple[str, str]]) -> dict:
    return {"schema": "bridgeforge-gene", "schema_version": 4, "identity": hashlib.sha256(anchor.encode()).hexdigest(),
            "kind": anchor.split(":")[0], "anchors": [anchor], "provides": [anchor],
            "members": [{"what": what, "path": path, "sha256": hashlib.sha256(member_bytes(donor, what, path)).hexdigest()}
                        for what, path in members],
            "needs": {"vanilla": [], "mods": [], "genes": []}, "build": {"game_version": BUILD, "mod_version": "1"},
            "provenance": {"mod_id": "donor", "mod_name": "Donor"}, "licence": {"decision": "LOCAL_ONLY"}}


def _bank(root: Path, donor: Path, genes: list[dict], one_row: bool = False) -> Path:
    """A bank of `genes` from one source; with `one_row`, the first gene's entries row holds every gene (a gene set)."""
    bank = Bank(root / "Genes")
    source = {"mod_id": "donor", "mod_version": "1", "folder": "working", "path": "In operation/Donor/working"}
    entries = []
    rids = [bank.store(gene, donor, source, BUILD, {}) for gene in genes]
    for gene, rid in zip(genes, rids, strict=True):
        entry = {"path": source["path"], "folder": "working", "anchor": gene["anchors"][0], "build": BUILD}
        if one_row and entries:
            continue
        bank.set_entry(entry, rids if one_row else [rid])
        entries.append(entry)
    bank._write_list(SOURCES, entries)
    bank.finish()
    return bank.root


class GeneImpactTests(unittest.TestCase):
    def setUp(self) -> None:
        if javac_path() is None:
            self.skipTest("no JDK found")

    def _fixture(self, root: Path) -> tuple[Path, Path, Path]:
        old, old_classes = _core(root / "old", OLD_CORE, "id,name,tier,oldcol", BUILD)
        new, _ = _core(root / "new", NEW_CORE, "id,name,tier,newcol", "0.98.5a-RC10")
        donor = root / "donor"
        _jar(_compile(javac_path(), root / "donorbuild", {**MEMBER_AI, **OUTSIDER}, classpath=old_classes), donor / "jars" / "donor.jar")
        _write(donor / "mod_info.json", json.dumps({"id": "donor", "version": "1", "jars": ["jars/donor.jar"]}))
        _write(donor / "data" / "scripts" / "Brain.java", LOOSE)
        _write(donor / TABLE, "id,name,tier,oldcol\ng_mod,Gene Mod,1,x\n")
        _write(donor / "graphics" / "icon.png", "png")
        _write(donor / "data" / "config" / "settings.json", json.dumps({"donorKey": {"inner": 3}}))
        broken = _gene(donor, "hullmod:g_mod", [("csv-row", f"{TABLE} [g_mod]"), ("jar-class", "jars/donor.jar!mod/Ai.class"),
                                                ("file", "data/scripts/Brain.java")])
        plain = _gene(donor, "hullmod:plain", [("file", "graphics/icon.png"), ("json-entry", "data/config/settings.json#/donorKey/inner")])
        return old, new, _bank(root, donor, [broken, plain])

    def test_only_the_genes_own_members_are_judged_with_target_impacts_verdicts(self) -> None:
        with resolved_temp_dir() as root:
            old, new, bank = self._fixture(root)
            result = gene_bank_impact(old, new, bank=bank)
        by_anchor = {r["anchor"]: r for r in result["records"]}
        gene = by_anchor["hullmod:g_mod"]
        self.assertEqual(gene["verdict"], "BREAKS")
        self.assertEqual({p["class"] for p in gene["linkage"]}, {"donor.jar!mod/Ai.class"})  # mod/Other is no member
        self.assertEqual({(p["name"], p["descriptor"], p["return_type_only"]) for p in gene["linkage"]},
                         {("<init>", "()V", False), ("table", "()V", True)})
        self.assertEqual(sorted(s["call"] for s in gene["sources"]), ["ShipAIConfig", "isBeingIgnored"])
        self.assertIn({"kind": "csv-column-removed", "detail": f"{TABLE}: oldcol"}, gene["data"])
        self.assertIn({"kind": "csv-columns-added", "detail": f"{TABLE}: newcol"}, gene["data"])
        self.assertEqual(gene["fixers"], ["rc8-signature-changed", "jar-call-signature-changed"])
        self.assertFalse(gene["fixers_only"])  # the return-type-only call needs a relink
        self.assertEqual(gene["checked"], {"classes": 1, "files": 1, "rows": 1})
        self.assertEqual(by_anchor["hullmod:plain"]["verdict"], "CLEAN")
        self.assertEqual(result["verdicts"], {"BREAKS": 1, "RELINK": 0, "REVIEW": 0, "CLEAN": 1, "UNREADABLE": 0})
        self.assertEqual((result["old_build"], result["new_build"], result["described_on_other_build"]), (BUILD, "0.98.5a-RC10", []))
        self.assertEqual(sorted((r["anchor"], r["worst"]) for r in result["by_source"]), [("hullmod:g_mod", "BREAKS"), ("hullmod:plain", "CLEAN")])
        members = {e["member"]: e["mods"] for e in result["by_member"]}
        self.assertEqual(members["com.fs.starfarer.api.combat.ShipAIConfig.<init>()V"], [gene["gene"]])
        self.assertIn("### hullmod:g_mod", render(result))

    def test_a_column_the_row_leaves_blank_is_no_review(self) -> None:
        rows = {TABLE: [{"id": "g", "name": "G"}]}
        with resolved_temp_dir() as root:
            old, _ = _core(root / "old", OLD_CORE, "id,name,oldcol", BUILD)
            new, _ = _core(root / "new", NEW_CORE, "id,name", BUILD)
            self.assertEqual(impact.column_hits(rows, old, new), [])
            filled = impact.column_hits({TABLE: [{"id": "g", "oldcol": "v"}]}, old, new)
        self.assertEqual(filled, [{"kind": "csv-column-removed", "detail": f"{TABLE}: oldcol"}])

    def test_a_dropped_filled_column_alone_is_review_and_a_source_row_takes_its_worst_gene(self) -> None:
        with resolved_temp_dir() as root:
            old, _ = _core(root / "old", OLD_CORE, "id,name,oldcol", BUILD)
            new, _ = _core(root / "new", NEW_CORE, "id,name", "0.98.5a-RC10")
            donor = root / "donor"
            _write(donor / "mod_info.json", json.dumps({"id": "donor", "version": "1"}))
            _write(donor / TABLE, "id,name,oldcol\ng_row,Row,x\n")
            _write(donor / "graphics" / "icon.png", "png")
            genes = [_gene(donor, "hullmod:g_row", [("csv-row", f"{TABLE} [g_row]")]), _gene(donor, "hullmod:plain", [("file", "graphics/icon.png")])]
            result = gene_bank_impact(old, new, bank=_bank(root, donor, genes, one_row=True))
        self.assertEqual({r["anchor"]: r["verdict"] for r in result["records"]}, {"hullmod:g_row": "REVIEW", "hullmod:plain": "CLEAN"})
        (row,) = result["by_source"]
        self.assertEqual((row["anchor"], row["worst"], row["verdicts"]), ("hullmod:g_row", "REVIEW", {"REVIEW": 1, "CLEAN": 1}))

    def test_the_bank_is_unchanged_and_a_bad_blob_is_unreadable_never_clean(self) -> None:
        with resolved_temp_dir() as root:
            old, new, bank = self._fixture(root)
            root_before = (bank / "ROOT").read_text(encoding="utf-8")
            listing = sorted(p.relative_to(bank).as_posix() for p in bank.rglob("*"))
            gene_bank_impact(old, new, bank=bank)
            self.assertEqual(((bank / "ROOT").read_text(encoding="utf-8"), Bank(bank).verify()), (root_before, []))
            self.assertEqual(sorted(p.relative_to(bank).as_posix() for p in bank.rglob("*")), listing)
            png = hashlib.sha256(b"png").hexdigest()
            (bank / "blobs" / png[:2] / png).write_bytes(b"changed")
            result = gene_bank_impact(old, new, bank=bank, only="hullmod:plain")
        (record,) = result["records"]
        self.assertEqual(record["verdict"], "UNREADABLE")
        self.assertEqual(record["problems"], ["graphics/icon.png: its blob is missing or does not hash to the manifest"])

    def test_cli_writes_outside_the_bank_resumes_and_filters(self) -> None:
        with resolved_temp_dir() as root:
            old, new, bank = self._fixture(root)
            args = dict(old_core=old, new_core=new, bank=bank, gene=None, write=root / "out", restart=False, quiet=True, json=False)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                code = impact.run_cli(SimpleNamespace(**args))
                refused = impact.run_cli(SimpleNamespace(**{**args, "write": bank / "report"}))
                unknown = impact.run_cli(SimpleNamespace(**{**args, "write": None, "gene": "hullmod:none"}))
            written = json.loads((root / "out" / "GENE_IMPACT.json").read_text(encoding="utf-8"))
            left = (root / "out" / impact.CHECKPOINT_NAME).exists()
            self.assertFalse((bank / "report").exists())
            # A checkpoint holding one gene: the resumed run computes only the other.
            first = written["records"][0]
            header = {**checkpoint_header(old.resolve(), new.resolve(), []), "genes": impact.SCHEMA_VERSION,
                      "bank": str(Bank(bank).root), "root": (bank / "ROOT").read_text(encoding="utf-8").strip()}
            partial = root / "resume" / impact.CHECKPOINT_NAME
            _write(partial, json.dumps(header) + "\n" + json.dumps({"key": first["manifest"], "value": first}) + "\n")
            with mock.patch.object(impact, "gene_impact", wraps=impact.gene_impact) as computed:
                resumed = gene_bank_impact(old, new, bank=bank, checkpoint=partial)
                # The same checkpoint after the core at that path was replaced: both genes are computed again
                _write(partial, json.dumps(header) + "\n" + json.dumps({"key": first["manifest"], "value": first}) + "\n")
                _write(new / "extra.jar", "another build")
                gene_bank_impact(old, new, bank=bank, checkpoint=partial)
        self.assertEqual((code, refused, unknown, left), (0, 2, 2, False))
        self.assertIn("inside the bank", err.getvalue())
        self.assertEqual(written["genes"], 2)
        self.assertEqual(computed.call_count, 1 + 2)
        self.assertEqual([r["manifest"] for r in resumed["records"]], [r["manifest"] for r in written["records"]])


class InsideTests(unittest.TestCase):
    def test_member_paths_must_stay_in_the_folder(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(_inside(root, "data/a.csv"), root / "data" / "a.csv")
            for bad in ("../x", "/etc/x", "C:/x", "data/../../x", "", "a//b"):
                self.assertIsNone(_inside(root, bad), bad)


if __name__ == "__main__":
    unittest.main()

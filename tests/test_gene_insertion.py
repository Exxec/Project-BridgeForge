"""94.G5: `gene insert`, one banked gene into a new copy of a host mod.

The bank is a real one (`put` from a donor folder), so the last step, describing the gene again from the copy, is real too.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import stat
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.genome import insertion
from bridgeforge.genome.bank import Bank, put
from bridgeforge.genome.evidence import header
from bridgeforge.genome.insertion import InsertionError, add_keys, add_row, differences, insert, unsupported
from bridgeforge.scan.scan_json_load import comment_load_problems
from tests.bound_runs import write_core_build
from tests.support import resolved_temp_dir, stub_core, write_text as _write

BUILD = "0.98.5a-RC10"
LOG = "boot/R1/R1.stdout.log"
TABLE = "data/hullmods/hull_mods.csv"
SCRIPT = "data/hullmods/don_tanks.java"
SETTINGS = "data/config/settings.json"
ANCHOR = "hullmod:don_tanks"
JAVA = ('package data.hullmods;\nimport com.fs.starfarer.api.Global;\npublic class don_tanks {\n'
        '  float a = Global.getSettings().getFloat("don_tanks_rate");\n}\n')
HOST_SETTINGS = '# the host\'s own notes {\n{\n\t"host_key": 1, # kept\n}\n'


def _tree(root: Path) -> str:
    rows = [f"{p.relative_to(root).as_posix()} {hashlib.sha256(p.read_bytes()).hexdigest()}" for p in sorted(root.rglob("*")) if p.is_file()]
    return "\n".join(rows)


class InsertionCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = self.enterContext(resolved_temp_dir())
        self.root = Path(temp).resolve()
        self.core = self.root / "game" / "starsector-core"
        _write(self.core / TABLE, "name,id,tier,cost_frigate,script,desc,sprite\nVanilla,vanilla_mod,1,2,,text,\n")
        _write(self.core / SETTINGS, '{"vanilla_key": 1}\n')
        write_core_build(stub_core(self.core), BUILD)
        self.donor = self.root / "donor"
        _write(self.donor / "mod_info.json", json.dumps({"id": "don", "name": "Donor", "author": "Ann", "version": "1.2", "gameVersion": BUILD}))
        _write(self.donor / TABLE, 'name,id,script,desc,cost_frigate,sprite\n'
                                   'Tanks,don_tanks,data.hullmods.don_tanks,"Breeds, slowly",3,graphics/hullmods/don_tanks.png\n')
        _write(self.donor / SCRIPT, JAVA)
        _write(self.donor / SETTINGS, '{"don_tanks_rate": 2.5}\n')
        (self.donor / "graphics/hullmods").mkdir(parents=True)
        (self.donor / "graphics/hullmods/don_tanks.png").write_bytes(b"\x89PNG donor")
        self.host = self.root / "host"
        _write(self.host / "mod_info.json", json.dumps({"id": "hst", "name": "Host", "version": "3", "gameVersion": BUILD}))
        self.host_table = b"id,name,tier,cost_frigate,script,desc,sprite\r\nhst_mod,Own,1,,,\"two\r\nlines\","
        (self.host / "data/hullmods").mkdir(parents=True)
        (self.host / TABLE).write_bytes(self.host_table)
        _write(self.host / SETTINGS, HOST_SETTINGS)
        _write(self.host / "data/other.txt", "untouched  \r\n")
        self.policy = self.root / "policy.json"
        _write(self.policy, json.dumps({"mods": {}}))
        self.bank = self.root / "Genes"
        self.out = self.root / "made" / "copy"

    def bank_it(self) -> dict:
        put(self.donor, ANCHOR, self.core, bank=self.bank, quiet=True, base=self.root)
        return insertion.choose(Bank(self.bank), ANCHOR)

    def boot(self, gene: dict, *, build: str = BUILD, verdict: str = "PASS", half: str = "carrier") -> Path:
        proof = self.root / "proof"
        _write(proof / LOG, f"545  [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector {build} launcher\n")
        made = header("gene-boot", gene, root=proof, inputs=[("boot-log", LOG)], verdict=verdict)
        _write(proof / "boot-carrier-R1.json", json.dumps({**made, "boot_half": half, "test_id": "R1"}))
        return proof / "boot-carrier-R1.json"

    def run_insert(self, evidence: Path | None = None, query: str = ANCHOR) -> dict:
        gene = self.bank_it()
        return insert(query, self.host, self.out, self.core, evidence or self.boot(gene), bank_folder=self.bank, policy_path=self.policy)

    def refused(self, pattern: str, **kwargs) -> None:
        before = _tree(self.host)
        with self.assertRaisesRegex(InsertionError, pattern):
            self.run_insert(**kwargs)
        self.assertFalse(self.out.exists())
        self.assertEqual(_tree(self.host), before)


class InsertTests(InsertionCase):
    def test_the_gene_is_in_the_copy_and_nothing_else_changed(self) -> None:
        before = _tree(self.host)
        result = self.run_insert()
        self.assertEqual(_tree(self.host), before)
        self.assertEqual(result["written"], sorted([TABLE, SCRIPT, SETTINGS, "graphics/hullmods/don_tanks.png", insertion.CREDITS]))
        self.assertEqual(differences(self.host, self.out), set(result["written"]))
        table = (self.out / TABLE).read_bytes()
        self.assertTrue(table.startswith(self.host_table + b"\r\n"))
        self.assertEqual(table[len(self.host_table) + 2:],
                         b'don_tanks,Tanks,,3,data.hullmods.don_tanks,"Breeds, slowly",graphics/hullmods/don_tanks.png\r\n')
        settings = (self.out / SETTINGS).read_text(encoding="utf-8")
        self.assertTrue(settings.startswith("# the host's own notes {\n{"))
        self.assertIn('"host_key": 1, # kept', settings)
        self.assertIn('"don_tanks_rate": 2.5', settings)
        self.assertIn("made by Ann for Donor 1.2", (self.out / insertion.CREDITS).read_text(encoding="utf-8"))
        self.assertEqual(result["carrier_boot"]["build"], BUILD)

    def test_a_host_without_the_table_or_settings_gets_them_with_vanillas_header(self) -> None:
        (self.host / TABLE).unlink()
        (self.host / SETTINGS).unlink()
        self.run_insert()
        self.assertEqual((self.out / TABLE).read_text(encoding="utf-8").splitlines()[0], "name,id,tier,cost_frigate,script,desc,sprite")
        self.assertEqual(json.loads((self.out / SETTINGS).read_text(encoding="utf-8")), {"don_tanks_rate": 2.5})

    def test_the_hosts_own_spelling_of_a_path_is_used(self) -> None:
        (self.host / TABLE).rename(self.host / "data/hullmods/Hull_Mods.csv")
        with contextlib.suppress(InsertionError):  # on a case-sensitive file system the describer does not find the table
            self.run_insert()
            self.assertEqual([p.name for p in (self.out / "data/hullmods").glob("*.csv")], ["Hull_Mods.csv"])

    def test_a_byte_order_mark_the_host_has_is_kept(self) -> None:
        (self.host / TABLE).write_bytes(b"\xef\xbb\xbf" + self.host_table)
        self.run_insert()
        self.assertTrue((self.out / TABLE).read_bytes().startswith(b"\xef\xbb\xbfid,name"))

    def test_read_only_host_files_can_be_written_in_the_copy(self) -> None:
        for path in (self.host / TABLE, self.host / "data/other.txt"):
            path.chmod(stat.S_IREAD)
            self.addCleanup(path.chmod, stat.S_IREAD | stat.S_IWRITE)
        self.run_insert()
        self.assertIn(b"don_tanks", (self.out / TABLE).read_bytes())

    def test_new_files_go_into_the_folders_the_host_has(self) -> None:
        _write(self.host / "Graphics/HullMods/own.png", "x")
        self.assertEqual(insertion._spelled(self.host, "graphics/hullmods/new/a.png"), "Graphics/HullMods/new/a.png")

    def test_a_hosts_own_unknown_dependency_is_not_the_genes_need(self) -> None:
        info = json.loads((self.host / "mod_info.json").read_text(encoding="utf-8"))
        _write(self.host / "mod_info.json", json.dumps({**info, "dependencies": [{"id": "some_other_mod"}]}))
        self.run_insert()
        self.assertTrue(self.out.is_dir())

    def test_a_vanilla_id_the_gene_did_not_need_before_fails_the_proof(self) -> None:
        gene = self.bank_it()
        with mock.patch.object(insertion, "choose", lambda *a: {**gene, "needs": {**gene["needs"], "vanilla": ["commodity:x"]}}), \
                self.assertRaisesRegex(InsertionError, "in the copy the gene needs"):
            insert(ANCHOR, self.host, self.out, self.core, self.boot(gene), bank_folder=self.bank, policy_path=self.policy)
        self.assertFalse(self.out.exists())

    def test_the_credits_file_the_host_has_is_kept(self) -> None:
        _write(self.host / insertion.CREDITS, "Host credits")
        self.run_insert()
        self.assertTrue((self.out / insertion.CREDITS).read_text(encoding="utf-8").startswith("Host credits\n\nContent from Donor\n"))


class RefusalTests(InsertionCase):
    def test_a_member_the_host_has_is_refused(self) -> None:
        cases = {TABLE: "name,id\nx,don_tanks\n", SETTINGS: '{"don_tanks_rate": 1}', SCRIPT.upper(): "x"}
        for path, text in cases.items():
            with self.subTest(path):
                target = self.host / path
                kept = target.read_bytes() if target.is_file() else None
                _write(target, text)
                self.refused("the host already has")
                target.unlink() if kept is None else target.write_bytes(kept)

    def test_the_genes_own_spelling_of_a_path_does_not_hide_the_hosts_file(self) -> None:
        members = [{"what": "file", "path": "Data/HullMods/Don_Tanks.java"}]
        _write(self.host / SCRIPT, "x")
        self.assertEqual(len(insertion.occupied(self.host, members, {}, jars=False)), 1)

    def test_a_gene_that_needs_more_than_copying_is_refused(self) -> None:
        with mock.patch.object(insertion, "unsupported", lambda gene: ["it has registrations (1)"]):
            self.refused("cannot be inserted by copying its members: it has registrations")

    def test_a_class_in_a_host_jar_is_refused(self) -> None:
        with zipfile.ZipFile(self.host / "h.jar", "w") as jar:
            jar.writestr("data/hullmods/don_tanks.class", b"x")
        self.refused("the host already has data/hullmods/don_tanks.java")

    def test_a_commented_rows_id_counts_as_taken(self) -> None:
        _write(self.host / TABLE, "id,name,tier,cost_frigate,script,desc,sprite\nhst,x,,,,,\n#,y,,,,,\n")
        self.assertEqual(insertion._table_ids(self.host / TABLE, "name"), {"x", "y"})

    def test_a_spec_id_declared_in_a_file_of_another_name_is_refused(self) -> None:
        # Two files declaring one id are two definitions of it; describe reads the first by name, so the proof cannot tell.
        cases = {"data/variants/don_wolf.variant": ("variantId", "data/variants/sub/other.variant", "variantId"),
                 "data/hulls/don.skin": ("skinHullId", "data/hulls/other.ship", "hullId"),
                 "data/weapons/proj/don.proj": ("id", "data/shipsystems/proj/other.proj", "id"),  # a hull system's shots (RC8-100, 106.3)
                 "data/weapons/don.wpn": ("id", "data/shipsystems/wpn/other.wpn", "id")}
        bank = Bank(self.bank)
        self.bank_it()
        for path, (key, taken, taken_key) in cases.items():
            data = json.dumps({key: "don_spec"}).encode()
            digest = hashlib.sha256(data).hexdigest()
            bank._put_bytes("blobs", digest, data)
            members = [{"what": "file", "path": path, "sha256": digest}]
            specs = insertion.spec_ids(bank, members)
            with self.subTest(path):
                self.assertEqual(insertion.occupied(self.host, members, specs, jars=False), [])
                _write(self.host / taken, json.dumps({taken_key: "don_spec"}))
                self.assertIn("the id don_spec", insertion.occupied(self.host, members, specs, jars=False)[0])

    def test_a_file_the_game_never_lists_declares_no_id(self) -> None:
        for spare in ("data/weapons/proj/old/a.proj", "data/weapons/b.proj", "data/variants/a/b/c.variant"):
            _write(self.host / spare, json.dumps({"id": "spare", "variantId": "spare"}))
        _write(self.host / "data/weapons/proj/a.proj", json.dumps({"id": "real"}))
        self.assertEqual(insertion._declared_ids(self.host, ".proj"), {"real"})
        self.assertEqual(insertion._declared_ids(self.host, ".variant"), set())

    def test_an_edited_manifest_is_refused(self) -> None:
        gene = self.bank_it()
        evidence = self.boot(gene)
        manifest = next((self.bank / "manifests").rglob("*.json"))
        _write(manifest, manifest.read_text(encoding="utf-8").replace('"don"', '"oth"'))
        with self.assertRaisesRegex(InsertionError, "does not hash to its name"):
            insert(ANCHOR, self.host, self.out, self.core, evidence, bank_folder=self.bank, policy_path=self.policy)

    def test_a_folder_that_appears_meanwhile_is_never_removed(self) -> None:
        real = insertion._check_host

        def appear(*args):
            _write(self.out / "precious.txt", "x")
            return real(*args)

        evidence = self.boot(self.bank_it())
        with mock.patch.object(insertion, "_check_host", appear), self.assertRaises(FileExistsError):
            insert(ANCHOR, self.host, self.out, self.core, evidence, bank_folder=self.bank, policy_path=self.policy)
        self.assertTrue((self.out / "precious.txt").is_file())

    def test_a_member_vanilla_has_is_refused(self) -> None:
        gene = self.bank_it()
        evidence = self.boot(gene)
        _write(self.core / "graphics/hullmods/don_tanks.png", "vanilla's")
        self.refused("vanilla already has graphics/hullmods/don_tanks.png", evidence=evidence)

    def test_a_table_without_a_column_the_row_fills_is_refused(self) -> None:
        _write(self.host / TABLE, "id,name,script,sprite\nx,y,,\n")
        self.refused("no single column for cost_frigate, desc")

    def test_a_table_that_is_not_utf8_is_refused(self) -> None:
        (self.host / TABLE).write_bytes(b"id,name,tier,cost_frigate,script,desc,sprite\nx,\xe9,,,,,\n")
        self.refused("cannot be read as a table")

    def test_a_needed_mod_the_host_does_not_declare_is_refused(self) -> None:
        _write(self.donor / "mod_info.json", json.dumps({"id": "don", "name": "Donor", "version": "1", "dependencies": [{"id": "lw_lazylib"}]}))
        _write(self.donor / SCRIPT, JAVA.replace("import com", "import org.lazywizard.lazylib.MathUtils;\nimport com"))
        self.refused("needs lw_lazylib")

    def test_local_only_content_needs_a_local_only_host(self) -> None:
        def policy(*names: str) -> None:
            _write(self.policy, json.dumps({"mods": {n: {"release": False, "local_only": True, "reason": "owner"} for n in names}}))

        policy("don")
        self.refused("local-only")
        policy("don", "hst")
        self.assertTrue(self.run_insert()["host"]["must_stay_local_only"])

    def test_an_out_folder_that_exists_or_lies_in_the_host_is_refused(self) -> None:
        evidence = self.boot(self.bank_it())
        self.out.mkdir(parents=True)
        for out in (self.out, self.host / "copy", self.core.parent / "mods/copy", self.bank / "copy", self.donor / "data/copy"):
            with self.subTest(out), self.assertRaisesRegex(InsertionError, "name a new folder"):
                insert(ANCHOR, self.host, out, self.core, evidence, bank_folder=self.bank, policy_path=self.policy)
        self.assertTrue(self.out.is_dir())

    def test_a_failed_proof_removes_the_copy(self) -> None:
        real_row, real_credit = insertion.add_row, insertion._credit

        def stray_file(copy: Path, gene: dict) -> str:
            _write(copy / "stray.txt", "x")
            return real_credit(copy, gene)

        with mock.patch.object(insertion, "add_row", lambda text, cells, label: real_row(text, {**cells, "tier": "9"}, label)):
            self.refused("not the banked one: data/hullmods/hull_mods.csv")
        with mock.patch.object(insertion, "_credit", stray_file):
            self.refused("exactly where it was written: stray.txt")

    def test_an_altered_blob_is_refused(self) -> None:
        gene = self.bank_it()
        evidence = self.boot(gene)
        blob = next(m["sha256"] for m in gene["members"] if m["path"] == SCRIPT)
        (self.bank / "blobs" / blob[:2] / blob).write_bytes(b"altered")
        with self.assertRaisesRegex(InsertionError, "missing or altered"):
            insert(ANCHOR, self.host, self.out, self.core, evidence, bank_folder=self.bank, policy_path=self.policy)
        self.assertFalse(self.out.exists())

    def test_two_versions_of_the_gene_must_be_told_apart(self) -> None:
        self.bank_it()
        other = self.root / "donor2"
        _write(other / "mod_info.json", json.dumps({"id": "don", "name": "Donor", "version": "2"}))
        for rel in (TABLE, SCRIPT, SETTINGS, "graphics/hullmods/don_tanks.png"):
            (other / rel).parent.mkdir(parents=True, exist_ok=True)
            (other / rel).write_bytes((self.donor / rel).read_bytes())
        put(other, ANCHOR, self.core, bank=self.bank, quiet=True, base=self.root)
        with self.assertRaisesRegex(InsertionError, "names 2 genes"):
            insertion.choose(Bank(self.bank), ANCHOR)
        with self.assertRaisesRegex(InsertionError, "no current gene"):
            insertion.choose(Bank(self.bank), "hullmod:none")


class CarrierBootTests(InsertionCase):
    def test_only_a_passing_carrier_boot_on_the_banks_build_qualifies(self) -> None:
        gene = self.bank_it()
        self.refused("not a passing carrier boot", evidence=self.boot(gene, verdict="FAIL"))
        self.refused("not a passing carrier boot", evidence=self.boot(gene, half="subtraction"))
        self.refused("another gene", evidence=self.boot({**gene, "identity": "0" * 64}))
        self.refused("its log names 0.98.5a-RC7", evidence=self.boot(gene, build="0.98.5a-RC7"))
        self.refused("its log names no game build", evidence=self.boot(gene, build=""))
        evidence = self.boot(gene)
        _write(self.root / "proof" / LOG, "edited")
        self.refused("changed since the evidence was made", evidence=evidence)


class PartTests(unittest.TestCase):
    def test_genes_that_need_more_than_copying_are_named(self) -> None:
        gene = {"members": [{"what": "file", "path": "a"}], "needs": {"mods": []}, "unknowns": {"missing": []}}
        self.assertEqual(unsupported(gene), [])
        for key in ("registrations", "conditions", "persistent_state"):
            self.assertEqual(len(unsupported({**gene, key: [{}]})), 1, key)
        for key in ("genes", "donor"):
            self.assertEqual(len(unsupported({**gene, "needs": {key: ["x"]}})), 1, key)
        self.assertEqual(len(unsupported({**gene, "unknowns": {"missing": ["x"]}})), 1)
        self.assertIn("jar-class", unsupported({**gene, "members": [{"what": "jar-class", "path": "a.jar!b"}]})[0])
        self.assertIn("nested", unsupported({**gene, "members": [{"what": "json-entry", "path": "s.json#/plugins/x"}]})[0])

    def test_keys_go_after_the_real_opening_brace(self) -> None:
        self.assertEqual(json.loads(add_keys("{}", {"a": "é"}, "s")), {"a": "é"})
        made = add_keys("\r\n# {\r\n{\"b\":[1,],}", {"a": 1}, "s")
        self.assertEqual(made, '\r\n# {\r\n{\r\n\t"a": 1,\r\n"b":[1,],}')
        with self.assertRaisesRegex(InsertionError, "no opening brace"):
            add_keys("[1]", {"a": 1}, "s")
        with self.assertRaisesRegex(InsertionError, "would change"):
            add_keys('{"a": 2}', {"a": 1}, "s")

    def test_quotes_and_hashes_are_written_so_the_game_keeps_them(self) -> None:
        value = {"x": 'it"s #5 \\', "y": ['5" gun', "#ff0000"]}
        made = add_keys("{}", {"a": value}, "s")
        self.assertEqual(json.loads(made), {"a": value})
        self.assertEqual(comment_load_problems(made), {})
        self.assertNotIn("#", made)
        with self.assertRaisesRegex(InsertionError, "the game would reject it"):
            add_keys('{\n"b": 1 // no\n}', {"a": 1}, "s")

    def test_a_lone_carriage_return_is_refused(self) -> None:
        with self.assertRaisesRegex(InsertionError, "carriage return"):
            add_row("a,b\r\n1,2\r", {"a": "x"}, "t")

    def test_a_row_lands_under_the_hosts_header(self) -> None:
        self.assertEqual(add_row("b, a ,c\n1,2,3", {"a": "x", "b": 'q"'}, "t"), 'b, a ,c\n1,2,3\n"q""",x,\n')
        with self.assertRaisesRegex(InsertionError, "no single column for a"):
            add_row("a,a\n", {"a": "x"}, "t")


class CommandTests(InsertionCase):
    def test_a_refusal_exits_2_and_says_why(self) -> None:
        gene = self.bank_it()
        evidence = self.boot(gene, verdict="FAIL")
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = main(["gene", "insert", ANCHOR, "--host", str(self.host), "--out", str(self.out), "--vanilla-core", str(self.core),
                         "--carrier-boot", str(evidence), "--bank", str(self.bank)])
        self.assertEqual(code, 2)
        self.assertIn("not a passing carrier boot", errors.getvalue())


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, review area 5: what a gene's proofs and boots said PASS to without having looked."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.genome import made_against
from bridgeforge.genome.boot import BootError, evaluate, stage
from bridgeforge.genome.compose_checks import prove as prove_composed
from bridgeforge.genome.evidence import check
from bridgeforge.genome.isolation import classify_isolation, judge_missing, missing_parts, references, stated_of
from bridgeforge.genome.proof import cut_json_key, prove, subtract, work_tree
from bridgeforge.models import Finding
from tests.bound_runs import MENU, make_rig, write_core_build
from tests.support import resolved_temp_dir, stub_core, write_text as _write
from tests.test_gene_boot import boot_run, make_proof

SHIP = "data/hulls/ship_data.csv"
UNRESOLVED = "content-reference-unresolved"


def _core(root: Path, build: str = "0.98.5a-RC10") -> Path:
    """A made-up core that defines one of each kind the scan looks up, so content references are judged."""
    core = stub_core(root / "core")
    _write(core / SHIP, "name,id\nVan,van_hull\n")
    _write(core / "data" / "hulls" / "van_hull.ship", json.dumps({"hullId": "van_hull"}))
    _write(core / "data" / "hulls" / "wing_data.csv", "variant,id\nx,van_wing\n")
    _write(core / "data" / "weapons" / "weapon_data.csv", "name,id\nGun,van_gun\n")
    _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nMod,van_mod\n")
    write_core_build(core, build)
    return core


def _variant(mod: Path, name: str, **fields: object) -> None:
    _write(mod / "data" / "variants" / f"{name}.variant", json.dumps({"variantId": name, "hullId": "van_hull", **fields}))


def _mod(root: Path) -> Path:
    mod = root / "mod"
    _write(mod / "mod_info.json", json.dumps({"id": "fx", "name": "Fx", "version": "1.0", "gameVersion": "0.95a-RC15"}))
    _write(mod / "data" / "hullmods" / "hull_mods.csv", "name,id\nMine,mymod\n")
    return mod


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _finding(ident: str, file: str, *evidence: str) -> Finding:
    return Finding(id=ident, category="c", severity="medium", classification="REVIEW", confidence="high", explanation=f"about {ident}",
                   file=file, evidence=list(evidence))


def _scan(*findings: Finding, unresolved: dict | None = None):
    return SimpleNamespace(findings=list(findings), migration_context={"unresolved_content_references": unresolved} if unresolved else {})


GENE = {"provides": ["hullmod:mine"], "needs": {"vanilla": [], "mods": []}, "members": []}


class InheritedTests(unittest.TestCase):
    def test_an_unrelated_bad_id_in_the_donor_does_not_excuse_a_hole_in_the_carrier(self) -> None:
        donor = _scan(_finding(UNRESOLVED, "", "hullmod:other_lib (1 file(s))"), unresolved={"hullmod": {"other_lib": ["a"]}})
        carrier = _scan(_finding(UNRESOLVED, "", "hullmod:mymod (1 file(s))"), unresolved={"hullmod": {"mymod": ["b"]}})
        judged = classify_isolation(donor, carrier, GENE)
        self.assertEqual((judged["verdict"], [f["reference"] for f in judged["failures"]]), ("FAIL", ["hullmod:mymod (1 file(s))"]))

    def test_the_same_id_is_the_donors_own_in_fewer_files_and_beyond_the_25_the_evidence_shows(self) -> None:
        many = {f"gone_{n:02}": ["a", "b"] for n in range(30)}
        donor = _scan(_finding(UNRESOLVED, "", *[f"weapon:gone_{n:02} (2 file(s))" for n in range(25)], "... 5 more"), unresolved={"weapon": many})
        carrier = _scan(_finding(UNRESOLVED, "", "weapon:gone_29 (1 file(s))"), unresolved={"weapon": {"gone_29": ["a"]}})
        judged = classify_isolation(donor, carrier, GENE)
        self.assertEqual((judged["verdict"], judged["inherited"]), ("PASS", [{"finding": UNRESOLVED, "file": "", "references": ["weapon:gone_29"]}]))

    def test_an_id_that_only_begins_like_a_provided_one_is_a_hole(self) -> None:
        carrier = _scan(_finding(UNRESOLVED, "", "hullmod:mine-mk2 (1 file(s))"), unresolved={"hullmod": {"mine-mk2": ["b"]}})
        self.assertEqual(classify_isolation(_scan(), carrier, GENE)["verdict"], "FAIL")
        allowed = _scan(_finding(UNRESOLVED, "", "hullmod:mine (1 file(s))"), unresolved={"hullmod": {"mine": ["b"]}})
        self.assertEqual(classify_isolation(_scan(), allowed, GENE)["verdict"], "PASS")

    def test_other_findings_compare_items_without_line_numbers_and_counts(self) -> None:
        donor = _scan(_finding("odd", "data/x.csv", "line 40: bad cell", "count:7"))
        self.assertEqual(classify_isolation(donor, _scan(_finding("odd", "data/x.csv", "line 2: bad cell", "count:1")), GENE)["verdict"], "PASS")
        judged = classify_isolation(donor, _scan(_finding("odd", "data/x.csv", "line 2: another cell")), GENE)
        self.assertEqual((judged["verdict"], judged["failures"][0]["reference"]), ("FAIL", "line 2: another cell"))

    def test_a_list_cut_short_is_undecided_and_said_never_a_fault(self) -> None:
        donor = _scan(_finding("odd", "", "a", "... 3 more"))
        judged = classify_isolation(donor, _scan(_finding("odd", "", "a", "z")), GENE)
        self.assertEqual((judged["verdict"], [u["reference"] for u in judged["undecided"]]), ("PASS", ["z"]))

    def test_a_new_finding_that_names_only_a_note_still_fails(self) -> None:
        self.assertEqual(classify_isolation(_scan(), _scan(_finding("odd", "x", "guard:present")), GENE)["verdict"], "FAIL")

    def test_the_declared_dependencies_of_the_generated_mod_info_are_the_carriers_own(self) -> None:
        judged = classify_isolation(_scan(), _scan(_finding("declared-library-unreferenced", "", "Nexerelin")), GENE)
        self.assertEqual((judged["verdict"], len(judged["carrier_own"])), ("PASS", 1))

    def test_references_reads_the_full_list_and_a_scan_without_one(self) -> None:
        self.assertEqual(set(references(_scan(_finding(UNRESOLVED, "", "x"), unresolved={"hull": {"h": ["a"]}})).items[(UNRESOLVED, "")]), {"hull:h"})
        self.assertFalse(references(_scan()).full_ids)

    def test_a_composition_is_judged_by_the_same_items(self) -> None:
        genes = [{"provides": [], "anchors": ["hull:x"], "needs": {"vanilla": [], "mods": []}}]
        scans = {"donor": _scan(_finding(UNRESOLVED, "", "hullmod:lib (3 file(s))"), unresolved={"hullmod": {"lib": ["a", "b", "c"]}}),
                 "mod": _scan(_finding(UNRESOLVED, "", "hullmod:lib (1 file(s))", "weapon:hole (1 file(s))"),
                              unresolved={"hullmod": {"lib": ["a"]}, "weapon": {"hole": ["a"]}})}
        with resolved_temp_dir() as root, mock.patch("bridgeforge.scan.scanner.scan_mod", side_effect=lambda folder, *_: scans[folder.name]), \
                mock.patch("bridgeforge.genome.carrier_load.load_gaps", return_value=[]):
            proof, inherited, _undecided = prove_composed(root / "mod", genes, root, [], [root / "donor"])
        self.assertEqual([f["reference"] for f in proof["failures"]], ["weapon:hole (1 file(s))"])
        self.assertEqual([i["reference"] for i in inherited], ["hullmod:lib (1 file(s))"])


class MissingPartTests(unittest.TestCase):
    def test_a_part_the_donor_lacks_too_is_never_a_plain_pass(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _variant(mod, "fx_X", hullMods=["nope"], weaponGroups=[{"weapons": {"W1": "no_such_gun"}}])
            result = prove(mod, "variant:fx_X", root / "p", vanilla_core=core)
            proof = _json(root / "p" / "isolation-proof.json")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["gene", "prove", str(mod), "variant:fx_X", "--out", str(root / "q"), "--vanilla-core", str(core)])
        said = "PASS, the donor lacks these too: hullmod:nope, weapon:no_such_gun"
        self.assertEqual((result["verdicts"]["isolation-proof"], result["stated"]["isolation-proof"], proof["stated"]), ("PASS", said, said))
        self.assertEqual({p["donor"] for p in proof["missing_parts"]}, {"lacks"})
        self.assertIn(f"isolation-proof: {said} (static half", out.getvalue())
        self.assertEqual(code, 0)

    def test_a_part_the_donor_has_and_the_gene_lists_as_missing_fails_isolation(self) -> None:
        from bridgeforge.genome import proof as module

        real = module.describe

        def missing_one(*args, **kwargs):
            gene = real(*args, **kwargs)
            return {**gene, "unknowns": {**gene["unknowns"], "missing": ["hullmod:mymod (removeBuiltInMods)"]}}

        with resolved_temp_dir() as root, mock.patch.object(module, "describe", side_effect=missing_one):
            mod = _mod(root)
            _variant(mod, "fx_X")
            result = prove(mod, "variant:fx_X", root / "p", vanilla_core=_core(root))
        self.assertEqual(result["verdicts"]["isolation-proof"], "FAIL")
        self.assertIn("lists as missing: hullmod:mymod", result["stated"]["isolation-proof"])

    def test_whether_the_donor_has_a_part_is_asked_by_its_form(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _write(mod / "data" / "scripts" / "Here.java", "package data.scripts;\npublic class Here { }\n")
            _write(mod / "graphics" / "a.png", "png")
            _write(mod / "data" / "config" / "settings.json", '{"held": 1}')
            _write(mod / "data" / "strings" / "strings.json", '{"pack": {"tip": "t"}}')
            _write(root / "carrier" / "data" / "scripts" / "Other.java", "package data.scripts;\npublic class Other { }\n")
            entries = {"class data.scripts.Here (x)": "has", "class data.scripts.Gone (x)": "lacks", "file graphics/a.png (x)": "has",
                       "file graphics/b.png (x)": "lacks", "setting:held (x)": "has", "setting:gone (x)": "lacks", "hullmod:mymod (x)": "has",
                       "commodity:gone (x)": "lacks", "projectile:shot (x)": "lacks", "sound s (hull style X): no sounds.json defines it (RC8-53)": "lacks",
                       "weapon:w: defined by a file this tracer does not read (x)": "has", "something nobody foresaw": "unknown",
                       "string:pack/tip (x)": "has", "string:pack/gone (x)": "lacks", "class data.scripts.Other (used by a.B; the gene does not hold it)": "carried",
                       "weapon:v: it has a table row but no .wpn in a folder the game reads (RC8-100)": "lacks"}
            found = {row["part"]: row["donor"] for row in missing_parts(mod, [{"unknowns": {"missing": list(entries)}}], root / "carrier")}
        self.assertEqual(found, entries)

    def test_a_part_another_gene_of_the_set_carries_is_neither_a_fault_nor_named(self) -> None:
        judged = judge_missing({"verdict": "PASS"}, [{"part": "class a.B (used by a.C; the gene does not hold it)", "donor": "carried"}])
        self.assertEqual((judged["verdict"], judged["stated"]), ("PASS", "PASS"))

    def test_a_proof_made_before_says_that_missing_parts_are_not_recorded(self) -> None:
        said = stated_of({"verdict": "PASS"}, [{"unknowns": {"missing": ["weapon:x (y)"]}}])
        self.assertEqual(said, "PASS, missing parts not recorded (made before 106.3); the gene lists 1 missing part(s)")


class CutSettingTests(unittest.TestCase):
    def test_a_neighbour_a_nested_key_or_a_brace_is_never_cut_along(self) -> None:
        for text in ('{\n  "mk": 1, "oth": 2,\n  "z": 3\n}\n', '{\n  "mk": {"a": 1},\n  "in": {\n    "mk": 5\n  }\n}\n', '{ "z": 1,\n  "mk": 2}\n'):
            with self.subTest(text=text):
                self.assertIsNone(cut_json_key(text, "mk"))
        self.assertEqual(cut_json_key('{\n  "mk": 1, # why\n\n  "z": 3\n}\n', "mk"), '{\n\n  "z": 3\n}\n')

    def test_the_rest_of_a_settings_file_survives_and_crlf_files_stay_crlf(self) -> None:
        for body, rewritten in (('{\r\n  "mk": 1, "oth": 2,\r\n  "z": 3\r\n}\r\n', True), ('{\r\n  "mk": 1,\r\n  "oth": 2,\r\n  "z": 3\r\n}\r\n', False)):
            with self.subTest(rewritten=rewritten), resolved_temp_dir() as root:
                mod = root / "mod"
                (mod / "data" / "config").mkdir(parents=True)
                (mod / "data" / "config" / "settings.json").write_bytes(body.encode())
                (mod / "data" / "t.csv").write_bytes(b"name,id\r\nA,a\r\nB,b\r\n")
                gene = {"members": [{"what": "json-entry", "path": "data/config/settings.json#/mk"}, {"what": "csv-row", "path": "data/t.csv [a]"}]}
                notes = subtract(mod, gene, root / "copy")
                left = (root / "copy" / "data" / "config" / "settings.json").read_bytes()
                table = (root / "copy" / "data" / "t.csv").read_bytes()
            self.assertEqual((json.loads(left.replace(b"3\r\n}", b"3}")), table), ({"oth": 2, "z": 3}, b"name,id\r\nB,b\r\n"))
            self.assertEqual(left.count(b"\n"), left.count(b"\r\n"))
            self.assertEqual(bool(notes), rewritten)


class MadeAgainstTests(unittest.TestCase):
    def test_a_proof_names_its_core_and_libraries_and_check_compares_them(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, mods = _mod(root), _core(root), root / "mods"
            info = _json(mod / "mod_info.json")
            _write(mod / "mod_info.json", json.dumps({**info, "dependencies": [{"id": "private_lib"}]}))
            _write(mods / "lib" / "mod_info.json", json.dumps({"id": "private_lib", "name": "L", "version": "2.1"}))
            _variant(mod, "fx_X")
            prove(mod, "variant:fx_X", root / "p", vanilla_core=core, provider_roots=[mods])
            proof, gene = _json(root / "p" / "isolation-proof.json"), _json(root / "p" / "gene.json")
            against = proof[made_against.FIELD]
            clean = check(proof, gene, mod, core=core, provider_roots=[mods])
            old = check({k: v for k, v in proof.items() if k != made_against.FIELD}, gene, mod, core=core)
            old_unasked = check({k: v for k, v in proof.items() if k != made_against.FIELD}, gene, mod)
            _write(mods / "lib" / "data" / "new.csv", "id\n")
            library = check(proof, gene, mod, provider_roots=[mods])
            _write(core / "data" / "hullmods" / "hull_mods.csv", "name,id\nMod,van_mod\nNew,new_mod\n")
            same_build = check(proof, gene, mod, core=core)
            write_core_build(core, "0.98.5a-RC11")
            other_build = made_against.problems(against, core, None)
        self.assertEqual(against["core_build"], "0.98.5a-RC10")
        self.assertEqual([(p["id"], p["version"]) for p in against["providers"]], [("private_lib", "2.1")])
        self.assertEqual(proof["build"]["game_version"], "0.95a-RC15")  # the mod's own, as the contract says
        self.assertEqual((clean, old_unasked), ([], []))
        self.assertIn("does not record which game core", old[0])
        self.assertIn("library private_lib changed", library[0])
        self.assertIn("its jars or data differ", same_build[0])
        self.assertIn("made against core 0.98.5a-RC10; the core given is 0.98.5a-RC11", other_build[0])

    def test_evidence_without_inputs_is_not_compared_clean(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _variant(mod, "fx_X")
            prove(mod, "variant:fx_X", root / "p", vanilla_core=_core(root))
            proof, gene = _json(root / "p" / "isolation-proof.json"), _json(root / "p" / "gene.json")
            self.assertEqual(check({**proof, "inputs": []}, gene, mod), ["the evidence names no inputs, so nothing shows which files it was made from"])
            self.assertEqual(check({**proof, "inputs": [], "verdict": "NOT_RUN"}, gene, mod), [])

    def test_the_cli_says_the_core_or_that_none_was_recorded(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _variant(mod, "fx_X")
            prove(mod, "variant:fx_X", root / "p", vanilla_core=core)
            path, gene = root / "p" / "isolation-proof.json", root / "p" / "gene.json"
            with contextlib.redirect_stdout(io.StringIO()) as new:
                code = main(["gene", "evidence", "check", str(path), "--gene", str(gene), "--root", str(mod), "--vanilla-core", str(core)])
            old_fields = {k: v for k, v in _json(path).items() if k not in (made_against.FIELD, "stated", "work_tree_sha256")}
            _write(path, json.dumps(old_fields))
            with contextlib.redirect_stdout(io.StringIO()) as old:
                main(["gene", "evidence", "check", str(path), "--gene", str(gene)])
        self.assertEqual(code, 0)
        self.assertIn("made against core 0.98.5a-RC10, compared", new.getvalue())
        self.assertIn("missing parts not recorded", old.getvalue())
        self.assertIn("core not recorded (made before 106.3)", old.getvalue())


class WorkCopyTests(unittest.TestCase):
    @staticmethod
    def _hashed(root: Path, **fields: object) -> Path:
        proof = make_proof(root)
        for half, name in (("carrier", "isolation-proof.json"), ("subtraction", "subtraction-proof.json")):
            _write(proof / name, json.dumps({**_json(proof / name), "work_tree_sha256": work_tree(proof / "work" / half), **fields}))
        return proof

    def test_prove_records_the_hash_of_each_copy_it_scanned(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _variant(mod, "fx_X")
            prove(mod, "variant:fx_X", root / "p", vanilla_core=_core(root))
            for name, half in (("isolation-proof", "carrier"), ("subtraction-proof", "subtraction")):
                self.assertEqual(_json(root / "p" / f"{name}.json")["work_tree_sha256"], work_tree(root / "p" / "work" / half))

    def test_a_copy_edited_by_hand_after_the_proof_is_neither_staged_nor_evaluated(self) -> None:
        for half in ("carrier", "subtraction"):
            with self.subTest(half=half), resolved_temp_dir() as root:
                proof = self._hashed(root)
                _write(proof / "work" / half / "data" / "config" / "hull_styles.json", "{}")
                with self.assertRaisesRegex(BootError, "not the copy the static half scanned"):
                    stage(proof, half, root / "queue", make_rig(root))
                self.assertFalse((root / "queue").exists())

    def test_evaluate_refuses_a_run_of_a_copy_the_proof_did_not_scan(self) -> None:
        with resolved_temp_dir() as root:
            proof = make_proof(root)  # staged as an old proof is, then given another copy's hash
            rig, _ = boot_run(root, proof, "subtraction", "SUB-1", [MENU])
            path = proof / "subtraction-proof.json"
            _write(path, json.dumps({**_json(path), "work_tree_sha256": "0" * 64}))
            with self.assertRaisesRegex(BootError, "not the copy the static half scanned"):
                evaluate(proof, "subtraction", rig, "SUB-1")

    def test_the_scanned_copy_boots_and_the_record_names_the_runs_core(self) -> None:
        with resolved_temp_dir() as root:
            proof = self._hashed(root, made_against={"core_build": "0.98.5a-RC9", "core_sha256": "1" * 64})
            rig, _ = boot_run(root, proof, "subtraction", "SUB-1", [MENU], providers={"lw_lazylib": []})
            result = evaluate(proof, "subtraction", rig, "SUB-1")
        self.assertEqual((result["verdict"], result["work_copy"]), ("PASS", "the one the static half scanned"))
        self.assertEqual([p["id"] for p in result["made_against"]["other_mods"]], ["lw_lazylib"])  # the gene does not need it
        self.assertEqual(len(result["made_against"]["core_sha256"]), 64)
        self.assertTrue(result["cores"].startswith("NOTE: the static half was made against core 0.98.5a-RC9"))

    def test_an_old_proof_still_boots_and_says_what_was_not_recorded(self) -> None:
        with resolved_temp_dir() as root:
            proof = make_proof(root)
            staged = stage(proof, "carrier", root / "queue", make_rig(root))
        self.assertIn("not recorded in the static proof", staged["work_copy"])
        self.assertEqual(staged["static"], "PASS, missing parts not recorded (made before 106.3)")


if __name__ == "__main__":
    unittest.main()

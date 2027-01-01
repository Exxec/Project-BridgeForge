"""ROADMAP-3 106.3, second review of genome/: what a gene lost without a word, and what its proofs passed without having looked."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.genome import made_against
from bridgeforge.genome.bank import put, rebuild
from bridgeforge.genome.boot import _judge_carrier
from bridgeforge.genome.compose import CompositionError, compose
from bridgeforge.genome.evidence import DONOR_TREE, check
from bridgeforge.genome.gene import describe
from bridgeforge.genome.gene_set import prove_set
from bridgeforge.genome.proof import ProofError, build_carrier, prove
from bridgeforge.genome.settings_keys import Constants, keys_read_by_class, keys_read_by_source
from bridgeforge.genome.subtraction import classify_subtraction
from tests.support import resolved_temp_dir, stub_core, write_text as _write
from tests.test_gene_bank import _base
from tests.test_gene_compose import _core as _compose_core
from tests.test_review_106_3_gene_proofs import _core, _finding, _json, _mod, _scan, _variant

HULLMODS = "data/hullmods/hull_mods.csv"
SETTINGS = "data/config/settings.json"
STRINGS = "data/strings/strings.json"
INDUSTRIES = "data/campaign/industries.csv"
SOURCE = "package data.hullmods;\nimport com.fs.starfarer.api.Global;\npublic class %s {\n %s\n}\n"
READS = "float f() { return Global.getSettings().getFloat(%s); }"


def _tank(mod: Path, body: str) -> None:
    """The hull mod `tank`, whose script has `body`."""
    _write(mod / HULLMODS, "name,id,script\nA,tank,data.hullmods.TankS\n")
    _write(mod / "data/hullmods/TankS.java", SOURCE % ("TankS", body))


def _paths(gene: dict) -> list[str]:
    return [member["path"] for member in gene["members"]]


class SettingsKeyTests(unittest.TestCase):
    def test_a_key_held_by_a_constant_of_another_class_of_the_gene_is_a_member(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _write(mod / SETTINGS, '{"dmg_mult": 2.5,\n"x": 1}')
            _write(mod / "data/hullmods/Ids.java", SOURCE % ("Ids", 'public static final String KEY = "dmg_mult";'))
            _tank(mod, READS % "Ids.KEY")
            gene = describe(mod, "hullmod:tank", vanilla_core=_core(root))
        self.assertIn(f"{SETTINGS}#/dmg_mult", _paths(gene))
        self.assertEqual(gene["unknowns"]["suspects"], [])

    def test_constants_are_resolved_by_the_class_that_is_named(self) -> None:
        here = 'class A { private final static String KEY = "mine"; float f(SettingsAPI s) { return s.getFloat(%s); } }'
        other = 'package demo; class Ids { static final String KEY = "theirs"; static final String ONLY = "only"; }'
        known = Constants([here, other], {"demo/Outer$Jar": {"KEY": "jars"}})
        for name, wanted in (("KEY", ({"mine"}, False)), ("this.KEY", ({"mine"}, False)), ("A.KEY", ({"mine"}, False)), ("Ids.KEY", ({"theirs"}, False)),
                             ("demo.Ids.KEY", ({"theirs"}, False)), ("Jar.KEY", ({"jars"}, False)), ("ONLY", (set(), True)),
                             ("Nobody.KEY", (set(), True)), ("parameter", (set(), True))):
            with self.subTest(name):
                self.assertEqual(keys_read_by_source(here % name, known), wanted)

    def test_a_name_two_classes_could_mean_is_not_guessed(self) -> None:
        asks = "float f(SettingsAPI s%s) { return s.getFloat(%s); } }"
        aa, bb = ('package data.%s;\npublic class Ids { public static final String K = "%s"; }' % pair for pair in (("aa", "a"), ("bb", "b")))
        sole = 'package data.x;\npublic class Sole { public static final String ONE = "one", TWO; public static final String KEY = "key"; static class Keys { static final String K = "sole"; } }'
        nested = 'class A { static class Keys { static final String K = "mine"; } ' + asks % ("", "Keys.K")
        kin = ['package data.x;\npublic class Heir extends Sole { }', 'package data.x;\ninterface Rival { static final String KEY = "rival"; }']
        cases = {
            "own nested class first": (nested, ({"mine"}, False)),
            "the imported one of two": ("import data.aa.Ids;\nclass A { " + asks % ("", "Ids.K"), ({"a"}, False)),
            "the same package's": ("package data.bb;\nclass A { " + asks % ("", "Ids.K"), ({"b"}, False)),
            "named in full": ("class A { " + asks % ("", "data.bb.Ids.K"), ({"b"}, False)),
            "either of two": ("class A { " + asks % ("", "Ids.K"), (set(), True)),
            "an import nobody holds": ("import data.cc.Ids;\nclass A { " + asks % ("", "Ids.K"), (set(), True)),
            "a parameter": ("class A { " + asks % (", String K", "K"), (set(), True)),
            "a parameter over its own constant": ('class A { static final String K = "own"; ' + asks % (", String K", "K"), (set(), True)),
            "this over a parameter": ('class A { static final String K = "own"; ' + asks % (", String K", "this.K"), ({"own"}, False)),
            "two values in its own file": ('class A { static final String K = "1"; static class N { static final String K = "2"; } ' + asks % ("", "K"), (set(), True)),
            "inherited": ("class A extends data.x.Sole { " + asks % ("", "KEY"), ({"key"}, False)),
            "inherited through another": ("package data.x;\nclass A extends Heir { " + asks % ("", "KEY"), ({"key"}, False)),
            "inherited from two": ("package data.x;\nclass A extends Heir implements Rival { " + asks % ("", "KEY"), (set(), True)),
            "of something else": ("class A { float f(JSONObject row) { return row.getFloat(data.x.Sole.KEY); } }", (set(), False)),
            "static import": ("import static data.x.Sole.KEY;\nclass A { " + asks % ("", "KEY"), ({"key"}, False)),
            "static import of all": ("import static data.x.Sole.*;\nclass A { " + asks % ("", "KEY"), ({"key"}, False)),
            "no kin of this class": ("class A { " + asks % ("", "KEY"), (set(), True)),
        }
        for name, (text, wanted) in cases.items():
            with self.subTest(name):
                self.assertEqual(keys_read_by_source(text, Constants([aa, bb, sole, *kin, text])), wanted)

    def test_a_text_named_by_a_parameter_is_said(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / STRINGS, '{"cat": {"range": "R", "tip": "T"}, "Ids": {"tip": "other"}}')
            _write(mod / "data/hullmods/Ids.java", SOURCE % ("Ids", 'public static final String id = "range"; public static final String CAT = "cat";'))
            _tank(mod, 'int q = Ids.class.hashCode(); String read(String id) { return Global.getSettings().getString(Ids.CAT, id); } String f() { return read("tip"); }')
            gene = describe(mod, "hullmod:tank", vanilla_core=core)
            _tank(mod, 'String f() { return Global.getSettings().getString(Ids.CAT, "tip"); }')
            plain = describe(mod, "hullmod:tank", vanilla_core=core)
        self.assertEqual([s["path"] for s in gene["unknowns"]["suspects"]], ["data/hullmods/TankS.java"])
        self.assertIn(f"{STRINGS}#/cat/tip", gene["needs"]["donor"])
        self.assertEqual((plain["needs"]["donor"], plain["unknowns"]["suspects"]), ([f"{STRINGS}#/cat/tip"], []))

    def test_a_key_that_cannot_be_read_is_said_and_other_calls_are_not(self) -> None:
        text = "class A { float f(SettingsAPI api, JSONObject row, String k) { return %s; } }"
        for call, wanted in (('api.getFloat("dmg_" + "mult")', (set(), True)), ("api.getInt(k)", (set(), True)), ("api.getFloat(name(1, 2))", (set(), True)),
                             ('api.getFloatFromArray("arr", 1)', ({"arr"}, False)), ("api.getIntFromArray(k, 1)", (set(), True)),
                             ("row.getFloat(k)", (set(), False)), ('LunaSettings.getFloatFromArray("arr", 1)', (set(), False)), ("api.getString(k, k)", (set(), False)), ("api.getSprite(k)", (set(), False)),
                             ("0; // api.getFloat(k)", (set(), False))):
            with self.subTest(call):
                self.assertEqual(keys_read_by_source(text % call), wanted)

    def test_the_member_that_reads_such_a_key_is_a_suspect_when_the_mod_has_settings(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _tank(mod, READS % '"dmg_" + "mult"')
            without = describe(mod, "hullmod:tank", vanilla_core=core)["unknowns"]["suspects"]
            _write(mod / SETTINGS, '{"dmg_mult": 2.5,\n"x": 1}')
            suspects = describe(mod, "hullmod:tank", vanilla_core=core)["unknowns"]["suspects"]
        self.assertEqual(without, [])  # only the game's own keys are left to read
        self.assertEqual([s["path"] for s in suspects], ["data/hullmods/TankS.java"])
        self.assertIn("whose key it builds at run time", suspects[0]["reason"])

    @unittest.skipUnless(shutil.which("javac"), "needs javac")
    def test_a_compiled_class_says_a_key_it_builds(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "s/com/fs/starfarer/api/SettingsAPI.java", "package com.fs.starfarer.api;\npublic interface SettingsAPI { float getFloat(String k); "
                                                                   "float getFloatFromArray(String k, int i); Object getSprite(String k); }\n")
            read = {}
            for name, call in (("Built", 's.getFloat("dmg_" + n)'), ("Plain", 's.getFloat("plain")'), ("InArray", 's.getFloatFromArray("arr", n)'), ("Art", 's.getSprite("a" + n)')):
                _write(root / f"s/{name}.java", f"public class {name} {{ Object f(com.fs.starfarer.api.SettingsAPI s, int n) {{ return {call}; }} }}\n")
            subprocess.run([shutil.which("javac"), "-encoding", "UTF-8", "-proc:none", "-d", str(root / "o"), *map(str, sorted((root / "s").rglob("*.java")))],
                           check=True, capture_output=True)
            for name in ("Built", "Plain", "InArray", "Art"):
                read[name] = keys_read_by_class((root / f"o/{name}.class").read_bytes())
        self.assertEqual(read, {"Built": (set(), True), "Plain": ({"plain"}, False), "InArray": (set(), True), "Art": (set(), False)})
        self.assertEqual(keys_read_by_class(b"no class"), (set(), True))


class WholeFileTests(unittest.TestCase):
    def test_a_text_file_the_gene_loads_whole_is_not_cut_down_to_the_one_text_it_shows(self) -> None:
        whole = '{"cat": {"a": "A", "b": "B"}}'
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / STRINGS, whole)
            _tank(mod, f'void f() throws Exception {{ Global.getSettings().getString("cat", "a"); Global.getSettings().loadJSON("{STRINGS}"); }}')
            prove(mod, "hullmod:tank", root / "p", vanilla_core=core)
            prove_set(mod, "hullmod:tank", root / "q", vanilla_core=core, quiet=True)
            carried = [(root / proof / "work/carrier" / STRINGS).read_text(encoding="utf-8") for proof in "pq"]
            left = (root / "p/work/subtraction" / STRINGS).is_file()
            notes = _json(root / "p/subtraction-proof.json")["rewritten"]
        self.assertEqual(carried, [whole, whole])
        self.assertTrue(left)  # another part of the donor shows a text of it
        self.assertTrue(any(note.startswith(f"{STRINGS} kept: the gene's code reads the whole file") for note in notes), notes)

    def test_the_settings_file_read_whole_stays_in_the_donor_without_the_genes_own_key(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / SETTINGS, '{"dmg_mult": 2.5,\n"x": 1}')
            _tank(mod, f'void f() throws Exception {{ Global.getSettings().getFloat("dmg_mult"); Global.getSettings().loadJSON("{SETTINGS}"); }}')
            result = prove(mod, "hullmod:tank", root / "p", vanilla_core=core)
            whole = prove_set(mod, "hullmod:tank", root / "q", vanilla_core=core, quiet=True)  # named in conflict with itself until 106.3
            left, carried = _json(root / "p/work/subtraction" / SETTINGS), _json(root / "p/work/carrier" / SETTINGS)
        self.assertEqual((left, carried), ({"x": 1}, {"dmg_mult": 2.5, "x": 1}))
        self.assertEqual((result["verdicts"]["isolation-proof"], whole["verdict"]), ("PASS", "PASS"))

    def test_a_table_the_gene_reads_whole_stays_for_the_rest_of_the_donor(self) -> None:
        planets, sounds = "data/config/planets.json", "data/config/sounds.json"
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / planets, '{"fx_p": {"name": "a"},\n"fx_other": {"name": "b"}}')
            _write(mod / sounds, '{"fx_other_snd": [{"file": "sounds/a.ogg"}]}')
            _write(mod / SETTINGS, '{"dmg_mult": 2.5,\n"x": 1}')
            loads = " ".join(f'Global.getSettings().loadJSON("{path}");' for path in (planets, sounds, "data/config/Settings.json"))
            _tank(mod, f'void f() throws Exception {{ String a = "fx_p"; Global.getSettings().getFloat("dmg_mult"); {loads} }}')
            prove(mod, "hullmod:tank", root / "p", vanilla_core=core)
            left = [_json(root / "p/work/subtraction" / path) for path in (planets, sounds, SETTINGS)]
        self.assertEqual(left, [{"fx_other": {"name": "b"}}, {"fx_other_snd": [{"file": "sounds/a.ogg"}]}, {"x": 1}])

    def test_a_file_the_gene_takes_whole_and_in_part_stays_without_the_part(self) -> None:
        from bridgeforge.genome.proof import subtract

        with resolved_temp_dir() as root:
            mod = _mod(root)
            _write(mod / "data/own.json", '{"k": 1,\n"other": 2}')
            notes = subtract(mod, {"members": [{"what": "json-entry", "path": "data/own.json#/k"}, {"what": "file", "path": "data/own.json"}]}, root / "copy")
            self.assertEqual((len(notes), _json(root / "copy/data/own.json")), (2, {"other": 2}))

    def test_a_carrier_whose_part_is_not_the_donors_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            gene = {**describe(mod, "hullmod:mymod"), "members": [{"what": "csv-row", "path": f"{HULLMODS} [mymod]", "sha256": "0" * 64}]}
            with self.assertRaisesRegex(ProofError, r"not as in the donor: data/hullmods/hull_mods.csv \[mymod\]"):
                build_carrier(mod, gene, root / "carrier")


class DescriptionTests(unittest.TestCase):
    def test_a_text_of_another_type_with_the_same_id_is_not_the_genes(self) -> None:
        text = "data/strings/descriptions.csv"
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / "data/shipsystems/ship_systems.csv", "name,id\nMine,foo\n")
            _write(mod / "data/shipsystems/foo.system", json.dumps({"id": "foo", "type": "STAT_MOD"}))
            _write(mod / HULLMODS, "name,id\nMine,foo\n")
            _write(mod / text, "id,type,text1\nfoo,WEAPON,a gun\n")
            genes = {anchor: describe(mod, anchor, vanilla_core=core) for anchor in ("shipsystem:foo", "hullmod:foo")}
            taken = {anchor: f"{text} [foo]" in _paths(gene) for anchor, gene in genes.items()}
            _write(mod / text, "id,type,text1\nfoo,SHIP_SYSTEM,a system\n")
            own = f"{text} [foo]" in _paths(describe(mod, "shipsystem:foo", vanilla_core=core))
        self.assertEqual([gene["unknowns"]["missing"] for gene in genes.values()], [[], []])
        # A script may show it all the same (`getDescription("foo", Description.Type.CUSTOM)`), so a person is told.
        self.assertEqual([[s["path"] for s in gene["unknowns"]["suspects"]] for gene in genes.values()], [[f"{text} [foo]"], ["data/shipsystems/foo.system", f"{text} [foo]"]])
        self.assertEqual((taken, own), ({"shipsystem:foo": False, "hullmod:foo": False}, True))

    def test_the_text_of_a_wings_own_hull_is_carried_and_no_question(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(mod / "data/hulls/ship_data.csv", "name,id\nF,fx\n")
            _write(mod / "data/hulls/fx.ship", json.dumps({"hullId": "fx"}))
            _variant(mod, "fx_Std", hullId="fx")
            _write(mod / "data/hulls/wing_data.csv", "id,variant\nfx,fx_Std\n")
            _write(mod / "data/strings/descriptions.csv", "id,type,text1\nfx,SHIP,a fighter\n")
            gene = describe(mod, "wing:fx", vanilla_core=core)
        self.assertIn("data/strings/descriptions.csv [fx]", _paths(gene))
        self.assertEqual(gene["unknowns"]["suspects"], [])


class SubtractionTests(unittest.TestCase):
    def test_a_second_file_or_row_with_the_genes_id_fails_the_subtraction(self) -> None:
        for second in (False, True):
            with self.subTest(second=second), resolved_temp_dir() as root:
                mod, core = _mod(root), _core(root)
                _variant(mod, "fx")
                if second:
                    _write(mod / "data/variants/old/fx_copy.variant", json.dumps({"variantId": "fx", "hullId": "van_hull"}))
                result = prove(mod, "variant:fx", root / "p", vanilla_core=core)
                proof = _json(root / "p/subtraction-proof.json")
                self.assertEqual((result["verdicts"]["subtraction-proof"], proof["still_defined"]), ("FAIL", ["variant:fx"]) if second else ("PASS", []))

    def test_a_change_elsewhere_in_the_donor_makes_every_static_proof_old(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            prove(mod, "hullmod:mymod", root / "p", vanilla_core=core)
            prove_set(mod, "hullmod:mymod", root / "q", vanilla_core=core, quiet=True)
            gene = _json(root / "p/gene.json")
            made = [_json(path) for path in (root / "p/subtraction-proof.json", root / "p/isolation-proof.json", root / "q/set-isolation-proof.json")]
            before = [check(one, gene, mod) for one in made]
            _variant(mod, "later", hullMods=["mymod"])
            after = [check(one, gene, mod) for one in made]
            old = check({key: value for key, value in made[0].items() if key != DONOR_TREE}, gene, mod)
        self.assertEqual(before, [[], [], []])
        self.assertEqual(after, [["another part of the mod changed since the evidence was made: prove it again"]] * 3)
        self.assertEqual(old, ["the evidence does not record the whole mod it was judged by (made before 106.3): prove it again"])

    def test_code_the_donor_does_not_ship_is_part_of_what_was_judged(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            prove(mod, "hullmod:mymod", root / "p", vanilla_core=core)
            gene, made = _json(root / "p/gene.json"), _json(root / "p/subtraction-proof.json")
            _write(mod / "reports/later.json", "{}")
            reports = check(made, gene, mod)
            _write(mod / "src/data/Other.java", 'package data; class Other { String a = "mymod"; }')
            self.assertEqual((reports, len(check(made, gene, mod))), ([], 1))

    def test_an_input_that_changed_is_named_alone(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            prove(mod, "hullmod:mymod", root / "p", vanilla_core=core)
            gene, made = _json(root / "p/gene.json"), _json(root / "p/subtraction-proof.json")
            _write(mod / HULLMODS, (mod / HULLMODS).read_text(encoding="utf-8") + "\n")
            self.assertEqual(check(made, gene, mod), [f"input {HULLMODS} changed since the evidence was made"])

    def test_an_industry_that_leads_to_the_removed_one_is_named(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(core / INDUSTRIES, "id,name,upgrade,downgrade\nfarming,F,,\n")
            _write(mod / INDUSTRIES, "id,name,upgrade,downgrade\nfx_a,A,,\nfx_z,Z,fx_a,\n")
            _tank(mod, 'String a = "fx_a";')
            prove(mod, "hullmod:tank", root / "p", vanilla_core=core)
            users = [(d["from"], d["to"], d["loaded"]) for d in _json(root / "p/subtraction-proof.json")["dependents"]]
        self.assertIn((f"{INDUSTRIES} [fx_z]", "industry:fx_a", "always"), users)

    def test_one_word_alone_may_be_an_id_and_is_no_prose(self) -> None:
        gene = {"provides": ["hullmod:tank"], "needs": {"mods": []}, "registrations": [], "members": []}
        for line, verdict in (("Wolfpack", "FAIL"), ("no mod defines it", "PASS")):
            with self.subTest(line):
                self.assertEqual(classify_subtraction(_scan(), _scan(_finding("some-list", "data/x.csv", "hullmod:tank", line)), gene, [])["verdict"], verdict)


class BankTests(unittest.TestCase):
    def test_a_rebuild_that_resumes_still_names_the_sources_refused_since_it_began(self) -> None:
        with resolved_temp_dir() as root:
            base, working, core, _ = _base(root)
            bank = root / "Genes"
            put(working, "hull:fx_ship", core, bank=bank, base=base)
            _write(working / "data/hulls/ship_data.csv", "name,id\n")
            for path in list(working.rglob("*.ship")):
                path.unlink()
            with mock.patch("bridgeforge.progress.Checkpoint.finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                rebuild(core, bank=bank, quiet=True, base=base)
            result = rebuild(core, bank=bank, quiet=True, base=base)
        self.assertEqual([row["anchor"] for row in result["newly_refused"]], ["hull:fx_ship"])

    def test_also_when_the_code_changed_between_the_two_runs(self) -> None:
        with resolved_temp_dir() as root:
            base, working, core, _ = _base(root)
            bank = root / "Genes"
            put(working, "hull:fx_ship", core, bank=bank, base=base)
            _write(working / "data/hulls/ship_data.csv", "name,id\n")
            for path in list(working.rglob("*.ship")):
                path.unlink()
            with mock.patch("bridgeforge.progress.Checkpoint.finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                rebuild(core, bank=bank, quiet=True, base=base)
            with mock.patch("bridgeforge.scan.scan_registry.scanner_identity", return_value="newer"):
                result = rebuild(core, bank=bank, quiet=True, base=base)
            again = rebuild(core, bank=bank, quiet=True, base=base)
        self.assertEqual([row["anchor"] for row in result["newly_refused"]], ["hull:fx_ship"])
        self.assertEqual(again["newly_refused"], [])  # said once: the next rebuild begins with what the bank holds then


class CampaignTests(unittest.TestCase):
    def _industries(self, root: Path, table: str) -> dict:
        mod, core = _mod(root), _core(root)
        _write(core / INDUSTRIES, "id,name,upgrade,downgrade\nfarming,F,,\n")
        _write(mod / INDUSTRIES, "id,name,upgrade,downgrade\n" + table)
        _tank(mod, 'String a = "fx_a";')
        return {"known": describe(mod, "hullmod:tank", vanilla_core=core), "no core": describe(mod, "hullmod:tank")}

    def test_an_industrys_upgrades_and_downgrades_come_with_it(self) -> None:
        with resolved_temp_dir() as root:
            gene = self._industries(root, "fx_a,A,fx_b,farming\nfx_b,B,fx_c,fx_a\nfx_c,C,,fx_b\n")["known"]
        self.assertEqual([p for p in _paths(gene) if p.startswith(INDUSTRIES)], [f"{INDUSTRIES} [{i}]" for i in ("fx_a", "fx_b", "fx_c")])
        self.assertIn("industry:farming", gene["needs"]["vanilla"])
        self.assertEqual(sorted(s["name"] for s in gene["persistent_state"]), ["industry fx_a", "industry fx_b", "industry fx_c"])

    def test_the_games_industry_the_mod_changed_is_no_part_of_the_gene(self) -> None:
        with resolved_temp_dir() as root:
            gene = self._industries(root, "fx_a,A,farming,\nfarming,F2,fx_b,\nfx_b,B,,\n")["known"]
        self.assertEqual([p for p in gene["provides"] if p.startswith("industry:")], ["industry:fx_a"])
        self.assertIn("industry:farming", gene["needs"]["vanilla"])
        self.assertIn(f"{INDUSTRIES} [farming]", [s["path"] for s in gene["unknowns"]["suspects"]])

    def test_an_upgrade_nothing_defines_is_missing_and_unknown_without_the_core(self) -> None:
        with resolved_temp_dir() as root:
            genes = self._industries(root, "fx_a,A,gone,\n")
        self.assertTrue(any(m.startswith("industry:gone (an upgrade or downgrade of fx_a") for m in genes["known"]["unknowns"]["missing"]))
        self.assertIn(["gone"], [s["mentions"] for s in genes["no core"]["unknowns"]["suspects"]])

    def test_a_picture_key_of_the_games_other_category_is_a_need(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(core / SETTINGS, '{"graphics": {"intel": {"buoy": "graphics/v.png"}, "misc": {"buoy": "graphics/w.png"}}}')
            _write(mod / SETTINGS, '{"graphics": {"misc": {"buoy": "graphics/m.png"}}}')
            _tank(mod, 'String[] a = {"misc", "intel", "buoy"};')
            needs = describe(mod, "hullmod:tank", vanilla_core=core)["needs"]
        self.assertEqual([n for n in needs["vanilla"] if n.startswith("graphics:")], ["graphics:intel/buoy"])

    def test_a_changed_row_of_a_vanilla_weapon_needs_the_games_file(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _write(core / "data/weapons/van_gun.wpn", json.dumps({"id": "van_gun"}))
            _write(mod / "data/weapons/weapon_data.csv", "name,id,OPs\nGun,van_gun,3\n")
            gene = describe(mod, "weapon:van_gun", vanilla_core=core)
        self.assertIn("weapon:van_gun", gene["needs"]["vanilla"])


class ComposeTests(unittest.TestCase):
    def _composed(self, root: Path, one: dict, two: dict) -> dict:
        core = _compose_core(root)
        stub_core(core)
        for mod, hull, style in (("ma", "ha", one), ("mb", "hb", two)):
            home = root / mod / "working"
            _write(home / "mod_info.json", json.dumps({"id": mod, "name": mod, "author": "x", "version": "1", "gameVersion": "0.98.5a-RC10"}))
            _write(home / "data/hulls/ship_data.csv", f"name,id\nN,{hull}\n")
            _write(home / f"data/hulls/{hull}.ship", json.dumps({"hullId": hull, "style": "SHARED"}))
            _write(home / "data/config/hull_styles.json", json.dumps({"SHARED": style}))
        _write(root / "design.json", json.dumps({"schema": "bridgeforge-composition", "schema_version": 1, "id": "bf_comp_fx", "name": "F", "version": "1",
                                                 "requested_by": "me", "genes": [{"mod": "ma", "anchor": "hull:ha"}, {"mod": "mb", "anchor": "hull:hb"}]}))
        return compose(root / "design.json", root / "out", core, quiet=True)

    def test_two_donors_styles_of_one_name_are_not_mixed_into_a_third(self) -> None:
        with resolved_temp_dir() as root, self.assertRaisesRegex(CompositionError, "not the donors' any more: data/config/hull_styles.json#/SHARED"):
            self._composed(root, {"color": 1, "glow": 2}, {"color": 1, "rim": 3})
        with resolved_temp_dir() as root:  # the same style in both is one style
            result = self._composed(root, {"color": 1}, {"color": 1})
            self.assertEqual(_json(Path(result["mod"]) / "data/config/hull_styles.json"), {"SHARED": {"color": 1}})
            made, gene = _json(root / "out/set-isolation-proof.json"), _json(root / "out/gene.json")
            before = check(made, gene, Path(result["mod"]))
            _write(Path(result["mod"]) / "data/variants/later.variant", "{}")
            self.assertEqual((before, check(made, gene, Path(result["mod"]))), ([], ["data/variants/later.variant was not in the mod when the evidence was made"]))


class RunTests(unittest.TestCase):
    def test_another_api_source_zip_beside_the_core_is_no_other_game(self) -> None:
        now = {"core_build": "0.98.5a-RC10", "core_sha256": "a", "core_parts": {"core": "1", "api sources": "2"}}
        for made, said in (({**now, "core_sha256": "b", "core_parts": {"core": "1", "api sources": "3"}}, 0), ({**now, "core_sha256": "b", "core_parts": {"core": "9", "api sources": "2"}}, 1)):
            with self.subTest(said=said), mock.patch.object(made_against, "core_record", return_value=now):
                self.assertEqual(len(made_against.problems(made, Path("core"), None)), said)

    def test_a_carrier_booted_without_a_mod_that_did_not_load_shows_nothing(self) -> None:
        facts = {"main_menu": True, "found": True, "load_failures": [], "other_load_failures": [{"folder": "LazyLib"}], "dialogs_watched": True, "fatal": [], "mod_errors": []}
        self.assertEqual(_judge_carrier(facts, {"verdict": "PASS"})["boot_verdict"], "OTHER_NOT_LOADED")
        self.assertEqual(_judge_carrier({**facts, "other_load_failures": []}, {"verdict": "PASS"})["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()

"""ROADMAP-3 106.3, second review of area 5: a donor part that correctly uses the gene, a list cut short, a part a library holds, and
what a boot record says of the run's core."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.genome import gene_set, made_against
from bridgeforge.genome.bank_plan import put_plan
from bridgeforge.genome.boot import _cores_words, evaluate, stage
from bridgeforge.genome.compose import CompositionError, compose
from bridgeforge.genome.compose_checks import prove as prove_composed
from bridgeforge.genome.evidence import check
from bridgeforge.genome.holder import Holder
from bridgeforge.genome.isolation import from_libraries, missing_parts
from bridgeforge.genome.proof import prove, work_tree
from bridgeforge.genome.subtraction import classify_subtraction, split_gaps
from tests.bound_runs import MENU, make_rig
from tests.support import resolved_temp_dir, write_text as _write
from tests import test_gene_bank_put_plan
from tests.test_gene_bank_put_plan import ANCHOR, _walk
from tests.test_gene_boot import boot_run, make_proof
from tests.test_gene_compose import _core as _compose_core, _design, _ships, _tanks
from tests.test_gene_set import _vanilla, _with_faction
from tests.test_review_106_3_cut_lists import _hull
from tests.test_review_106_3_gene_proofs import UNRESOLVED, _core, _finding, _json, _mod, _scan, _variant

GENE = {"provides": ["shipsystem:my_sys", "variant:mine_Std", "hull:mine"], "needs": {"vanilla": [], "mods": ["MagicLib"]}, "registrations": [],
        "members": [{"what": "file", "path": "graphics/mine.png"}, {"what": "file", "path": "data/hulls/mine.ship"},
                    {"what": "file", "path": "data/shipsystems/scripts/MyStats.java"}]}
SHIPS, ROLES = "data/hulls/ship_data.csv", "data/world/factions/default_ship_roles.json"


def _judge(*findings, before=()) -> dict:
    return classify_subtraction(_scan(*before), _scan(*findings), GENE, [])


def _system_mod(root: Path) -> tuple[Path, Path]:
    mod, core = _mod(root), _core(root)
    _write(core / "data" / "shipsystems" / "van.system", json.dumps({"id": "van_sys"}))
    _write(mod / "data" / "shipsystems" / "ship_systems.csv", "name,id\nMine,my_sys\n")
    _write(mod / "data" / "shipsystems" / "my_sys.system", json.dumps({"id": "my_sys", "type": "STAT_MOD"}))
    return mod, core


class DependentTests(unittest.TestCase):
    def test_a_hull_that_uses_the_system_is_its_dependent_and_no_fault(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _system_mod(root)
            _hull(mod, "ha", "my_sys")
            result = prove(mod, "shipsystem:my_sys", root / "p", vanilla_core=core)
            proof = _json(root / "p" / "subtraction-proof.json")
        self.assertEqual((result["verdicts"]["subtraction-proof"], proof["unexplained"], proof["leaks"]), ("PASS", [], []))
        self.assertIn(("data/hulls/ship_data.csv", "shipsystem:my_sys", "hull:ha"), {(d["from"], d["to"], d.get("at")) for d in proof["dependents"]})
        self.assertNotIn("(not located)", {d["from"] for d in proof["dependents"]})

    def test_each_known_check_names_the_user_of_the_gene(self) -> None:
        cases = {
            ("hull-system-missing", SHIPS, "system:my_sys", "hull:ha", "hull:hb"): (SHIPS, "hull:ha, hull:hb"),
            ("wing-variant-missing", "data/hulls/wing_data.csv", "variant:mine_Std", "wing:w"): ("data/hulls/wing_data.csv", "wing:w"),
            ("module-variant-missing", "data/variants/big.variant", "variant:mine_Std", "slot:WS0010"): ("data/variants/big.variant", "slot:WS0010"),
            ("ship-role-variant-missing", ROLES, "variant:mine_Std", "role:data/world/factions/x.faction:combatSmall"):
                ("data/world/factions/x.faction", "role:data/world/factions/x.faction:combatSmall"),
            ("mission-variant-not-defined", "data/missions/a/M.java", "SHIP:mine_Std", "mission:data/missions/b/M.java"):
                ("data/missions/b/M.java", "mission:data/missions/b/M.java"),
            ("mission-local-variant-hull-missing", "data/variants/v.variant", "variant:v", "hull:mine", "resolution: missing-local"):
                ("data/variants/v.variant", "variant:v"),
            # A skin of the gene's hull: only a note names the gene.
            ("mission-local-variant-hull-missing", "data/variants/v.variant", "variant:v", "hull:other_skin", "resolution: missing-local",
             "resolved-via-skin:mine"): ("data/variants/v.variant", "hull:other_skin, variant:v"),
            ("mission-local-fleet-reference-missing", "data/missions/a/M.java", "SHIP:mine_Std", "resolution: missing-local"): ("data/missions/a/M.java", None)}
        for (ident, file, *lines), (source, at) in cases.items():
            with self.subTest(ident, lines=lines):
                result = _judge(_finding(ident, file, *lines))
                self.assertEqual((result["verdict"], result["unexplained"]), ("PASS", []), result)
                self.assertEqual([(d["from"], d.get("at")) for d in result["dependents"]], [(source, at)])

    def test_a_true_leak_or_another_missing_part_beside_it_still_fails(self) -> None:
        used = _finding("hull-system-missing", SHIPS, "system:my_sys", "hull:ha")
        other = _finding("hull-system-missing", SHIPS, "system:foreign_sys", "hull:hb")  # same check and file, not the gene's system
        result = _judge(used, other)
        self.assertEqual((result["verdict"], [u["reference"] for u in result["unexplained"]]), ("FAIL", ["hull:hb", "system:foreign_sys"]))
        script = _finding("class-missing", "data/x.java", "data.shipsystems.scripts.MyStats not found")
        self.assertEqual([row["reference"] for row in _judge(used, script)["leaks"]], ["data.shipsystems.scripts.MyStats not found"])
        weapon = _finding("mission-local-variant-weapon-missing", "data/variants/v.variant", "variant:v", "weapon:foreign", "resolution: missing-local")
        self.assertEqual(_judge(weapon)["verdict"], "FAIL")  # nothing of the gene in it

    def test_a_check_nobody_listed_stays_strict(self) -> None:
        result = _judge(_finding("some-new-check", SHIPS, "system:my_sys", "hull:ha"))
        self.assertEqual((result["verdict"], [u["reference"] for u in result["unexplained"]]), ("FAIL", ["hull:ha"]))

    def test_a_picture_the_gene_took_is_a_leak_even_under_the_genes_own_name(self) -> None:
        result = _judge(_finding("startup-asset-missing", "data/hullmods/hull_mods.csv", "field:sprite", "path:graphics/mine.png"))
        self.assertEqual((result["verdict"], [r["reference"] for r in result["leaks"]], result["unexplained"]), ("FAIL", ["path:graphics/mine.png"], []))

    def test_the_genes_own_library_left_without_a_user_is_no_fault_another_one_is(self) -> None:
        self.assertEqual(_judge(_finding("declared-library-unreferenced", "", "MagicLib"))["verdict"], "PASS")
        self.assertEqual(_judge(_finding("declared-library-unreferenced", "", "LazyLib"))["verdict"], "FAIL")

    def test_a_fixers_backup_of_a_file_the_gene_took_is_no_leak_another_files_is_a_fault(self) -> None:
        # Real anchors: leonind_driver_large and tsa_fluxflares failed on the backup BridgeForge itself had left beside the script.
        left = _finding("fixer-backup-orphaned", "", "data/shipsystems/scripts/MyStats.java.pre-bf-fix-some-id.bak")
        self.assertEqual((_judge(left)["verdict"], _judge(left)["leaks"]), ("PASS", []))
        self.assertEqual(_judge(_finding("fixer-backup-orphaned", "", "data/Other.java.pre-bf-fix-some-id.bak"))["verdict"], "FAIL")

    def test_a_phase_hull_that_uses_the_genes_system_or_hull_is_no_load_gap(self) -> None:
        def gap(hull, why, finding="hull-phase-unresolved"):
            return {"finding": finding, "file": f"data/hulls/{hull}.x", "hull": hull, "reason": f"{why} is defined nowhere, so its phase sprites cannot be checked"}

        dependents = [{"from": "data/hulls/skinned.x", "to": "hull:mine"}, {"from": "data/hulls/orphan.x", "to": "variant:mine_Std"}]
        ours = [gap("diver", "its ship system my_sys"), gap("skinned", "its base hull")]
        others = [gap("other", "its ship system my_sys_2"), gap("orphan", "its base hull"), gap("bare", "its ship system my_sys", "hull-phase-sprite-missing")]
        faults, context = split_gaps([*ours, *others], GENE, dependents)
        self.assertEqual((faults, [row["file"] for row in context]), (others, ["data/hulls/diver.x", "data/hulls/skinned.x"]))
        with resolved_temp_dir() as root:
            mod, core = _system_mod(root)
            _write(mod / "data" / "hulls" / "ha.ship", json.dumps({"hullId": "ha", "spriteName": "graphics/ha.png", "style": "MIDLINE"}))
            _write(mod / "data" / "hulls" / "ship_data.csv", "name,id,system id,defense id,shield type,hints\nHa,ha,my_sys,,NONE,PHASE\n")
            result = prove(mod, "shipsystem:my_sys", root / "p", vanilla_core=core)
            proof = _json(root / "p" / "subtraction-proof.json")
        self.assertEqual((result["verdicts"]["subtraction-proof"], proof["load_gaps"]), ("PASS", []), proof)
        self.assertIn("hull-phase-unresolved", {row["finding"] for row in proof["context"]})

    def test_an_import_reported_at_the_next_file_is_not_new(self) -> None:
        lines = ("MagicLib", "org.magiMagicLib.util.MagicRender")
        before = [_finding("external-mod-api-import-declared", "src/Mine.java", *lines)]
        self.assertEqual(_judge(_finding("external-mod-api-import-declared", "src/Next.java", *lines), before=before)["verdict"], "PASS")
        self.assertEqual(_judge(_finding("external-mod-api-import-declared", "src/Next.java", "GraphicsLib"), before=before)["verdict"], "FAIL")


class CutListTests(unittest.TestCase):
    @staticmethod
    def _unresolved(first: int, end: int):
        ids = {f"lib_{number:02}": ["a"] for number in range(first, end)}
        shown = [f"hullmod:{ident} (1 file(s))" for ident in sorted(ids)][:25]
        return _scan(_finding(UNRESOLVED, "", *shown, f"... {len(ids) - 25} more"), unresolved={"hullmod": ids})

    def test_an_id_that_moves_into_the_shown_25_is_not_new(self) -> None:
        result = classify_subtraction(self._unresolved(0, 30), self._unresolved(1, 30), GENE, [])  # lib_25 is shown for the first time
        self.assertEqual((result["verdict"], result["unexplained"], result["undecided"]), ("PASS", [], []))

    def test_what_a_cut_list_may_have_hidden_is_undecided_and_a_name_of_the_gene_is_not(self) -> None:
        before = _finding("skill-unregistered", "x", "a: s", "... 5 more")
        result = _judge(_finding("skill-unregistered", "x", "b: s", "MyStats: s", "... 4 more"), before=[before])
        self.assertEqual([r["reference"] for r in result["undecided"]], ["... 4 more", "b: s"])
        self.assertEqual([r["reference"] for r in result["leaks"]], ["MyStats: s"])

    def test_compose_and_prove_judge_a_cut_list_alike(self) -> None:
        genes = [{"provides": [], "anchors": ["hull:x"], "needs": {"vanilla": [], "mods": []}}]
        scans = {"donor": _scan(_finding("csv-number", "t.csv", "a: blank", "... 3 more")),
                 "mod": _scan(_finding("csv-number", "t.csv", "z: blank"), _finding("declared-library-unreferenced", "", "MagicLib"))}
        with resolved_temp_dir() as root, mock.patch("bridgeforge.scan.scanner.scan_mod", side_effect=lambda folder, *_: scans[folder.name]), \
                mock.patch("bridgeforge.genome.carrier_load.load_gaps", return_value=[]):
            proof, inherited, undecided = prove_composed(root / "mod", genes, root, [], [root / "donor"])
        self.assertEqual((proof["failures"], inherited, [r["reference"] for r in undecided]), ([], [], ["z: blank"]))

    def test_the_cli_shows_the_lines_that_were_not_compared(self) -> None:
        with resolved_temp_dir() as root:
            mod, core = _system_mod(root)
            for number in range(12):
                _hull(mod, f"sh{number:02}", "lib_sys")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["gene", "prove", str(mod), "hull:sh11", "--out", str(root / "p"), "--vanilla-core", str(core)])
        self.assertEqual(code, 0)
        self.assertIn("not compared: hull-system-missing data/hulls/ship_data.csv: hull:sh11", out.getvalue())


class LibraryTests(unittest.TestCase):
    @staticmethod
    def _setup(root: Path) -> tuple[Path, Path, Path]:
        mod, core, mods = _mod(root), _core(root), root / "mods"
        info = _json(mod / "mod_info.json")
        _write(mod / "mod_info.json", json.dumps({**info, "dependencies": [{"id": "MagicLib"}]}))
        _variant(mod, "fx_X", hullMods=["lib_mod", "nope"])
        for ident in ("MagicLib", "stranger"):
            _write(mods / ident / "mod_info.json", json.dumps({"id": ident, "name": ident, "version": "1.0", "gameVersion": "0.95a-RC15"}))
        _write(mods / "MagicLib" / "data" / "hullmods" / "hull_mods.csv", "name,id\nLib,lib_mod\n")
        _write(mods / "stranger" / "data" / "hullmods" / "hull_mods.csv", "name,id\nNope,nope\n")  # holds it, but the donor does not declare it
        return mod, core, mods

    def test_a_part_a_declared_library_holds_is_named_from_it_and_the_carrier_declares_it(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, mods = self._setup(root)
            result = prove(mod, "variant:fx_X", root / "p", vanilla_core=core, provider_roots=[mods])
            proof, info = _json(root / "p" / "isolation-proof.json"), _json(root / "p" / "work" / "carrier" / "mod_info.json")
            gene = _json(root / "p" / "gene.json")
            problems = check(proof, gene, mod, provider_roots=[mods])
        self.assertEqual(result["stated"]["isolation-proof"], "PASS, the donor lacks these too: hullmod:nope, from a library: hullmod:lib_mod (MagicLib)")
        self.assertEqual((info["dependencies"], [p["id"] for p in proof["made_against"]["providers"]]), ([{"id": "MagicLib"}], ["MagicLib"]))
        self.assertEqual((gene["needs"]["mods"], problems), ([], []))  # gene.json stays what describe wrote

    def test_without_its_folder_or_when_the_folder_lacks_it_the_part_stays_missing(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, mods = self._setup(root)
            alone = prove(mod, "variant:fx_X", root / "p", vanilla_core=core)
            _write(mods / "MagicLib" / "data" / "hullmods" / "hull_mods.csv", "name,id\nLib,renamed\n")
            renamed = prove(mod, "variant:fx_X", root / "q", vanilla_core=core, provider_roots=[mods])
        said = "PASS, the donor lacks these too: hullmod:lib_mod, hullmod:nope"
        self.assertEqual((alone["stated"]["isolation-proof"], renamed["stated"]["isolation-proof"]), (said, said))

    def test_compose_takes_a_gene_whose_missing_part_a_library_holds_and_no_other(self) -> None:
        with resolved_temp_dir() as root:
            _ships(root), _tanks(root)
            _mod_folder, _core_folder, mods = self._setup(root / "lib")
            donor = root / "ships" / "working"
            _write(donor / "mod_info.json", json.dumps({**_json(donor / "mod_info.json"), "dependencies": [{"id": "MagicLib"}]}))
            path = donor / "data/variants/fx_ship_Std.variant"
            _write(path, json.dumps({**_json(path), "hullMods": ["lib_mod"]}))
            core = _compose_core(root)
            with self.assertRaisesRegex(CompositionError, "misses a part"):
                compose(_design(root), root / "out", core, quiet=True)
            result = compose(_design(root), root / "out", core, quiet=True, provider_roots=[mods])
            info = _json(Path(result["mod"]) / "mod_info.json")
        self.assertEqual((result["verdict"], result["needs_mods"], info["dependencies"]), ("PASS", ["MagicLib"], [{"id": "MagicLib"}]), result["failures"])

    def test_the_boot_asks_the_rig_for_the_library_the_carrier_declares(self) -> None:
        with resolved_temp_dir() as root:
            proof = make_proof(root)
            info = proof / "work" / "carrier" / "mod_info.json"
            _write(info, json.dumps({**_json(info), "dependencies": [{"id": "MagicLib"}]}))
            with self.assertRaisesRegex(ValueError, "lacks mod.s. the gene needs: MagicLib"):
                stage(proof, "carrier", root / "queue", make_rig(root))


class LoadedClassTests(unittest.TestCase):
    def test_a_class_the_game_does_not_load_is_not_held_and_is_said_so(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            info = _json(mod / "mod_info.json")
            _write(mod / "mod_info.json", json.dumps({**info, "jars": ["jars/main.jar"]}))
            _write(mod / "data" / "scripts" / "Here.java", "package data.scripts;\npublic class Here { }\n")
            _write(mod / "data" / "scripts" / "sub" / "Lost.java", "package data.scripts;\npublic class Lost { }\n")
            (mod / "jars").mkdir()
            for jar in ("main.jar", "old.jar"):
                with zipfile.ZipFile(mod / "jars" / jar, "w") as out:
                    out.writestr("data/In.class" if jar == "main.jar" else "data/Old.class", _class_bytes("data/In" if jar == "main.jar" else "data/Old"))
            holder = Holder(mod)
            held = {name: (holder.has(f"class {name}"), holder.not_loaded(f"class {name}"))
                    for name in ("data.scripts.Here", "data.In", "data.scripts.Lost", "data.Old", "data.Gone")}
            _write(root / "carrier" / "mod_info.json", "{}")
            parts = missing_parts(mod, [{"unknowns": {"missing": ["class data.scripts.Lost (x)", "class data.Old (x)"]}}], root / "carrier")
        self.assertEqual(held, {"data.scripts.Here": (True, False), "data.In": (True, False), "data.scripts.Lost": (False, True),
                                "data.Old": (False, True), "data.Gone": (False, False)})
        self.assertEqual({part["donor"] for part in parts}, {"not loaded"})
        from bridgeforge.genome.isolation import judge_missing

        self.assertEqual(judge_missing({"verdict": "PASS"}, parts)["stated"],
                         "PASS, the game does not load these from the donor either: class data.Old, class data.scripts.Lost")


def _class_bytes(name: str) -> bytes:
    """The smallest class file: `name`, extending Object."""
    def utf8(text: str) -> bytes:
        return b"\x01" + len(text).to_bytes(2, "big") + text.encode()

    pool = utf8(name) + b"\x07\x00\x01" + utf8("java/lang/Object") + b"\x07\x00\x03"
    return b"\xca\xfe\xba\xbe\x00\x00\x00\x3d\x00\x05" + pool + b"\x00\x21\x00\x02\x00\x04" + b"\x00\x00" * 4


class SetTests(unittest.TestCase):
    def test_prove_set_fails_on_a_part_its_genes_miss_and_records_the_copy(self) -> None:
        real = gene_set.walk

        def missing_one(*args, **kwargs):
            genes, refused = real(*args, **kwargs)
            gene = genes["weapon:rebal_rail"]
            # the donor holds this file and no gene carries it
            genes["weapon:rebal_rail"] = {**gene, "unknowns": {**gene["unknowns"], "missing": ["file mod_extra.txt (x)"]}}
            return genes, refused

        with resolved_temp_dir() as root, contextlib.redirect_stderr(io.StringIO()):
            ws, core = _with_faction(root), _vanilla(root)
            _write(ws / "working" / "mod_extra.txt", "x")
            gene_set.prove_set(ws, "faction:rebal_faction", root / "whole", vanilla_core=core)
            whole, tree = _json(root / "whole" / "set-isolation-proof.json"), work_tree(root / "whole" / "work" / "carrier")
            with mock.patch.object(gene_set, "walk", missing_one):
                result = gene_set.prove_set(ws, "faction:rebal_faction", root / "part", vanilla_core=core)
        self.assertEqual((whole["verdict"], whole["work_tree_sha256"]), ("PASS", tree))
        self.assertEqual((result["verdict"], result["missing"]), ("FAIL", 1))
        self.assertIn("lists as missing: file mod_extra.txt", result["stated"])


class PutPlanHeadTests(unittest.TestCase):
    def _calls(self, change) -> int:
        """How many copies a second run puts again after `change(core)`; the third copy is refused and the fourth fails each time."""
        from bridgeforge.genome import bank as bank_module

        with resolved_temp_dir() as root:
            base, _, core, plan_file = test_gene_bank_put_plan.PutPlanTests()._setup(root)
            real, calls = bank_module.put, []

            def counting(source, *args, **kwargs):
                calls.append(source)
                return real(source, *args, **kwargs)

            with mock.patch.object(bank_module, "put", counting), _walk():
                put_plan(plan_file, core, bank=root / "Genes", quiet=True, base=base)
                first = len(calls)
                with change(core):
                    put_plan(plan_file, core, bank=root / "Genes", quiet=True, base=base)
            self.assertEqual(first, 4)
            return len(calls) - first

    def test_a_changed_check_or_core_puts_every_copy_again(self) -> None:
        def other_core(core: Path):
            _write(core / "data" / "config" / "added.json", "{}")
            return contextlib.nullcontext()

        self.assertEqual(self._calls(lambda _core: contextlib.nullcontext()), 1)  # only the copy that fails
        self.assertEqual(self._calls(lambda _core: mock.patch("bridgeforge.scan.scan_registry.scanner_identity", return_value="other")), 4)
        self.assertEqual(self._calls(other_core), 4)

    def test_the_report_names_the_missing_parts_put_returned(self) -> None:
        from bridgeforge.genome import bank as bank_module

        real = bank_module.put
        with resolved_temp_dir() as root:
            base, _, core, plan_file = test_gene_bank_put_plan.PutPlanTests()._setup(root)
            with mock.patch.object(bank_module, "put", lambda *a, **k: {**real(*a, **k), "missing": {ANCHOR: ["weapon:gone (x)"]}}), \
                    _walk(refuse=(), fail=()), contextlib.redirect_stderr(io.StringIO()) as said:
                result = put_plan(plan_file, core, bank=root / "Genes", base=base)
        self.assertEqual({tuple(row["missing"][ANCHOR]) for row in result["items"]}, {("weapon:gone (x)",)})
        self.assertEqual(result["anchors"][ANCHOR]["with_missing_parts"], 4)
        self.assertIn("missing parts: 1", said.getvalue())


class CoreWordsTests(unittest.TestCase):
    RC10 = {"core_build": "RC10", "core_sha256": "a", "core_parts": {"core": "1", "api sources": "2"}}

    def _words(self, run: dict, made: dict | None = None) -> str:
        return _cores_words({"made_against": made or self.RC10}, {"rig_core": "", **run})

    def test_an_unreadable_core_is_not_called_another_one(self) -> None:
        said = self._words({"core_build": None, "core_sha256": None, "rig_core": "Z:/gone/starsector-core"})
        self.assertIn("the run's core cannot be read here (Z:/gone/starsector-core)", said)
        self.assertNotIn("another core", said)

    def test_two_cores_of_one_build_say_which_part_differs(self) -> None:
        self.assertEqual(self._words(self.RC10), "static half and run had the same core, RC10")
        zipped = {**self.RC10, "core_sha256": "b", "core_parts": {"core": "1", "api sources": "none"}}
        self.assertEqual(self._words(zipped), "static half and run had the same core, RC10 (only the API source zip beside it differs)")
        game = {**self.RC10, "core_sha256": "b", "core_parts": {"core": "9", "api sources": "2"}}
        self.assertEqual(self._words(game), "NOTE: the static half and the run both had core RC10, but not the same one: its jars or data differ")
        old = {"core_build": "RC10", "core_sha256": "c"}  # recorded before the parts were
        self.assertIn("its jars, its data or the API source zip beside it differ", self._words(game, old))
        self.assertIn("the run had another core, RC9", self._words({**self.RC10, "core_build": "RC9", "core_sha256": "b"}))

    def test_a_recorded_core_names_its_parts_and_keeps_its_hash(self) -> None:
        from bridgeforge.target_impact_inputs import core_inputs

        with resolved_temp_dir() as root:
            core = _core(root)
            record = made_against.core_record(core)
            self.assertEqual((record["core_sha256"], record["core_parts"]["api sources"]), (core_inputs(core), "none"))


class BootProviderTests(unittest.TestCase):
    def test_only_the_genes_mods_are_providers_so_another_mods_change_is_no_problem(self) -> None:
        with resolved_temp_dir() as root:
            proof = make_proof(root, needs_mods=["lw_lazylib"])
            rig, _ = boot_run(root, proof, "subtraction", "SUB-1", [MENU], providers={"lw_lazylib": [], "other": []})
            result = evaluate(proof, "subtraction", rig, "SUB-1")
            against = result["made_against"]
            self.assertEqual(([m["id"] for m in against["providers"]], [m["id"] for m in against["other_mods"]], against["providers_not_given"]),
                             (["lw_lazylib"], ["other"], []))
            _write(rig / "mods" / "other" / "payload.txt", "updated")
            self.assertEqual(made_against.problems(against, None, [rig / "mods"]), [])
            _write(rig / "mods" / "lw_lazylib" / "payload.txt", "updated")
            self.assertEqual(len(made_against.problems(against, None, [rig / "mods"])), 1)


class ChecksWordsTests(unittest.TestCase):
    def test_other_checks_are_said_and_are_no_problem(self) -> None:
        from bridgeforge.scan.scan_registry import scanner_identity

        self.assertEqual(made_against.checks_words({"checks": scanner_identity()}), "")
        self.assertIn("checks changed since", made_against.checks_words({"checks": "old"}))
        with resolved_temp_dir() as root:
            mod, core = _mod(root), _core(root)
            _variant(mod, "fx_X")
            prove(mod, "variant:fx_X", root / "p", vanilla_core=core)
            path = root / "p" / "isolation-proof.json"
            made = _json(path)
            _write(path, json.dumps({**made, "made_against": {**made["made_against"], "checks": "old"}}))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["gene", "evidence", "check", str(path), "--gene", str(root / "p" / "gene.json"), "--vanilla-core", str(core)])
        self.assertEqual(code, 0)
        self.assertIn("BridgeForge's checks changed since", out.getvalue())


class FromLibrariesTests(unittest.TestCase):
    def test_a_part_the_donor_holds_is_never_read_from_a_library(self) -> None:
        with resolved_temp_dir() as root:
            mod, _core_folder, mods = LibraryTests._setup(root)
            _write(mods / "MagicLib" / "data" / "hullmods" / "hull_mods.csv", "name,id\nLib,lib_mod\nMine,mymod\n")
            genes = [{"unknowns": {"missing": ["hullmod:mymod (x)", "hullmod:lib_mod (x)"]}}]
            self.assertEqual(from_libraries(mod, genes, [mods]), {"hullmod:lib_mod (x)": "MagicLib"})
            self.assertEqual(from_libraries(mod, [SimpleNamespace(get=lambda _k: None)], [mods]), {})


if __name__ == "__main__":
    unittest.main()

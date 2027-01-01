"""Repairs of the third scanner review (106.3, 2027-01-01): what the checks read from classes, tables and JSON."""
from __future__ import annotations

import unittest
import zipfile
from pathlib import Path

from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.models import Finding
from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
from bridgeforge.scan.scan_combat import _source_fields
from bridgeforge.scan.scan_settings import _mod_declared_script_rows
from bridgeforge.scan.scanner import scan_mod
from tests.save_fixtures import build_class_file
from tests.support import resolved_temp_dir, stub_core, write_text as _write

COMBAT = "package data.scripts;\nimport com.fs.starfarer.api.combat.*;\n"
H = "data/scripts/H.java"
INFO = '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"%s}'


def _mod(root: Path, files: dict[str, str], info: str = "") -> None:
    _write(root / "mod_info.json", INFO % info)
    for name, text in files.items():
        _write(root / name, text)


def _found(files: dict[str, str], finding_id: str, info: str = "", **options) -> list[Finding]:
    with resolved_temp_dir() as root:
        _mod(root / "mod", files, info)
        return [f for f in scan_mod(root / "mod", **options).findings if f.id == finding_id]


class InheritedCallbackTests(unittest.TestCase):
    MISSING = "target-interface-method-missing"

    def test_a_base_class_the_mod_does_not_hold_leaves_the_question_open(self) -> None:
        open_question, = _found({H: COMBAT + "import com.lib.BaseHit;\npublic class H extends BaseHit implements OnHitEffectPlugin { }"}, self.MISSING)
        certain, = _found({H: COMBAT + "public class H implements OnHitEffectPlugin { }"}, self.MISSING)
        self.assertEqual((open_question.classification, open_question.confidence, open_question.severity), ("UNKNOWN", "LOW", "medium"))
        self.assertIn("superclass-not-seen:BaseHit", open_question.evidence)
        self.assertEqual((certain.classification, certain.severity), ("MANUAL", "critical"))

    def test_the_fixer_writes_nothing_over_what_a_library_base_may_return(self) -> None:
        inherits = COMBAT + "import org.magiclib.util.LibHullMod;\npublic class H extends LibHullMod implements HullModEffect { }"
        plain = COMBAT + "public class K implements HullModEffect { }"
        with resolved_temp_dir() as root:
            _mod(root, {H: inherits})
            with self.assertRaisesRegex(FixerError, "extends LibHullMod"):
                compute_fix(root, self.MISSING)
            _write(root / "data/scripts/K.java", plain)
            plan = compute_fix(root, self.MISSING)
            self.assertEqual([change.path.name for change in plan.changes], ["K.java"])
            self.assertIn("extends LibHullMod", " ".join(plan.notes))

    def test_the_fixer_writes_only_what_the_base_lacks(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root, {H: COMBAT + "public class H extends Own implements ShipSystemStatsScript { }"})
            _write(root / "data/scripts/Own.java", "package data.scripts;\npublic class Own { public int getUsesOverride(ShipAPI s) { return 7; } }")
            written = compute_fix(root, self.MISSING).changes[0].after.decode()
        self.assertNotIn("getUsesOverride", written)
        self.assertEqual(written.count("Override("), 5)

    def test_a_class_of_the_same_name_elsewhere_is_not_the_base(self) -> None:
        here = "public class H extends X implements HullModEffect { }"
        for imported, unseen in (("import com.lib.X;\n", True), ("import data.aa.X;\n", False), ("", False)):
            with self.subTest(imported), resolved_temp_dir() as root:
                _mod(root, {H: COMBAT + imported + here})
                _write(root / "data/aa/X.java", "package data.aa;\npublic class X { }")
                found = [f for f in scan_mod(root).findings if f.id == self.MISSING]
                self.assertTrue(found)
                self.assertEqual({"superclass-not-seen:X" in f.evidence for f in found}, {unseen})

    def test_classes_that_extend_each_other_end_the_search(self) -> None:
        found = _found({H: COMBAT + "public class H extends K implements HullModEffect { }\nclass K extends H { }"}, self.MISSING)
        self.assertEqual({f.classification for f in found}, {"MANUAL"})

    def test_a_base_of_java_or_of_the_game_has_no_method_of_another_interface(self) -> None:
        old = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, CombatEngineAPI e) {}"
        bases = ("BaseEveryFrameCombatPlugin", "BaseHullMod", "Object", "java.util.ArrayList<String>", "com.fs.starfarer.api.combat.BaseHullMod")
        for base in bases:
            with self.subTest(base), resolved_temp_dir() as root:
                _mod(root, {H: COMBAT + f"public class H extends {base} implements OnHitEffectPlugin {{ {old} }}"})
                self.assertEqual([f.classification for f in scan_mod(root).findings if f.id == self.MISSING], ["MANUAL"])
                self.assertIn(b"ApplyDamageResultAPI", compute_fix(root, self.MISSING).changes[0].after)

    def test_a_base_that_may_have_it_stays_open(self) -> None:
        kin = COMBAT + "import com.fs.starfarer.api.impl.hullmods.BaseLogisticsHullMod;\npublic class H extends BaseLogisticsHullMod implements HullModEffect { }"
        unknown_package = COMBAT + "import com.lib.*;\npublic class H extends BaseHit implements OnHitEffectPlugin { }"
        for text in (kin, unknown_package):
            self.assertEqual({f.classification for f in _found({H: text}, self.MISSING)}, {"UNKNOWN"})

    def test_behind_an_import_of_a_package_only_the_games_known_bases_are_its_own(self) -> None:
        for base, seen in (("BaseEveryFrameCombatPlugin", True), ("BaseFaction", False)):
            found = _found({H: COMBAT + f"public class H extends {base} implements OnHitEffectPlugin {{ }}"}, self.MISSING)
            self.assertEqual([f"superclass-not-seen:{base}" in f.evidence for f in found], [not seen])

    def test_one_unseen_base_does_not_stop_the_other_classes_of_the_file(self) -> None:
        both = COMBAT + "import com.lib.X;\npublic class H extends X implements HullModEffect { }\nclass K implements ShipSystemStatsScript { }"
        with resolved_temp_dir() as root:
            _mod(root, {H: both})
            plan = compute_fix(root, self.MISSING)
        after = plan.changes[0].after.decode()
        self.assertIn("getActiveOverride", after)
        self.assertNotIn("isSModEffectAPenalty", after)
        self.assertIn("(HullModEffect) extends X", " ".join(plan.notes))

    def test_an_old_hit_effect_is_rewritten_beside_a_class_with_an_unseen_base(self) -> None:
        old = "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, boolean s, CombatEngineAPI e) {}"
        both = COMBAT + f"import com.lib.X;\npublic class H implements OnHitEffectPlugin {{ {old} }}\nclass K extends X implements OnHitEffectPlugin {{ }}"
        with resolved_temp_dir() as root:
            _mod(root, {H: both})
            self.assertIn(b"ApplyDamageResultAPI", compute_fix(root, self.MISSING).changes[0].after)

    def test_an_unnamed_class_surely_lacks_it(self) -> None:
        both = COMBAT + "import com.lib.X;\npublic class H extends X implements OnHitEffectPlugin { Object o = new OnHitEffectPlugin() { }; }"
        self.assertEqual([f.classification for f in _found({H: both}, self.MISSING)], ["MANUAL"])

    def test_a_final_parameter_is_the_same_method(self) -> None:
        system = ("public class H implements ShipSystemStatsScript { public float getActiveOverride(final ShipAPI ship){return 1;}"
                  " public float getInOverride(final ShipAPI s){return 1;} public float getOutOverride(final ShipAPI s){return 1;}"
                  " public int getUsesOverride(final ShipAPI s){return 1;} public float getRegenOverride(final ShipAPI s){return 1;}"
                  " public String getDisplayNameOverride(final State st, final float e){return null;} }")
        hull_mod = ("public class H implements HullModEffect { public boolean isSModEffectAPenalty(){return false;}"
                    " public boolean showInRefitScreenModPickerFor(final ShipAPI s){return true;} }")
        levels = "public class H implements LevelupPlugin { public final int getBonusXPUseMultAtMaxLevel(){return 1;} }"
        self.assertEqual([_found({H: COMBAT + text}, self.MISSING) for text in (system, hull_mod, levels)], [[], [], []])


class NullCheckPlaceTests(unittest.TestCase):
    def _guarded(self, body: str) -> list[bool]:
        text = "package data.scripts;\npublic class L { " + body + " }"
        return ["null-guarded" in f.evidence for f in _found({"data/scripts/L.java": text}, "hard-coded-campaign-entity-reference")]

    def test_only_a_check_that_comes_first_counts(self) -> None:
        look = 'SectorEntityToken t = sector.getEntityById("qq"); '
        self.assertEqual(self._guarded(f"void a() {{ {look} if (t != null) t.b(); }}"), [True])
        self.assertEqual(self._guarded(f"void a() {{ {look} t.b(); if (t != null) t.c(); }}"), [False])
        self.assertEqual(self._guarded(f"void a() {{ {look} t = other(); if (t != null) t.c(); }}"), [False])

    def test_a_check_covers_its_own_block_or_what_follows_a_way_out(self) -> None:
        asks = 'sector.getEntityById("qq")'
        look, use = f"SectorEntityToken t = {asks}; ", f"{asks}.b();"
        cases = {  # {body: the lookups it uses are all checked}
            f"void a() {{ if ({asks} != null) {{ log(); }} {use} }}": False,
            f"void a() {{ if ({asks} != null) {{ {use} }} }}": True,
            f"void a() {{ if ({asks} == null) {{ {use} }} }}": False,
            f"void a() {{ if ({asks} == null) {{ log(); }} {use} }}": False,
            f"void a() {{ if ({asks} == null) {{ log(); }} else {{ {use} }} }}": True,
            f"void a() {{ if ({asks} == null) log(); else {use} }}": True,
            f"void a() {{ if ({asks} == null) return; {use} }}": True,
            f'void a() {{ if ({asks} == null) {{ system.addCustomEntity("qq"); }} {use} }}': True,
            f"void a() {{ {look} if (t != null) {{ log(); }} t.b(); }}": False,
            f"void a() {{ {look} if (t == null) return; t.b(); }}": True,
            f"void a() {{ {look} t = t == null ? other() : t; t.b(); }}": True,
            f"void a() {{ {look} while (t.x()) {{ }} if (t != null) t.b(); }}": False,
            f"void a() {{ {look} if (t != null) t.b(); SectorEntityToken u = {asks}; u.c(); }}": False,
            f"void a() {{ {look} if (t == null || t.x()) return; t.b(); }}": True,
            f"void a() {{ {look} if (t == null) return; {use} }}": True,
            f"void a() {{ if ({asks} == null) {{ {use} return; }} }}": False,
            f"void a() {{ if ({asks} == null) {{ log(); }} else {{ log(); {use} }} }}": True,
        }
        self.assertEqual({body: all(self._guarded(body)) for body in cases}, cases)

    def test_only_a_method_that_answers_checks_for_another(self) -> None:
        asks, use = 'sector.getEntityById("qq")', 'sector.getEntityById("qq").b();'
        looks = f"void check() {{ if ({asks} == null) return; log(); }} void a() {{ check(); {use} }}"
        namesake = f"boolean add() {{ return {asks} != null; }} void a() {{ if (list.add(1)) {use} }}"
        unasked = f"boolean has() {{ return {asks} != null; }} void a() {{ has(); {use} }}"
        text = f'String name() {{ if ({asks} == null) return ""; return "x"; }} void a() {{ if (name().isEmpty()) log(); {use} }}'
        beside = f"boolean has() {{ return {asks} != null; }} void a() {{ if (ready) {{ log(); }} log(has()); {use} }}"
        left = f"boolean has() {{ return {asks} != null; }} void a() {{ if (!this.has()) return; {use} }}"
        self.assertEqual([all(self._guarded(body)) for body in (looks, namesake, unasked, text, beside, left)], [False] * 5 + [True])

    def test_a_check_in_a_method_nothing_here_calls_does_not(self) -> None:
        check = 'boolean has() { return sector.getEntityById("qq") != null; } '
        use = 'sector.getEntityById("qq").b();'
        self.assertFalse(all(self._guarded(check + "void a() { " + use + " }")))
        self.assertEqual(self._guarded("void a() { " + use + ' if (sector.getEntityById("qq") != null) go(); }'), [False, True])
        self.assertTrue(all(self._guarded(check + "void a() { if (has()) " + use + " }")))


class JarPlaceTests(unittest.TestCase):
    SCRIPT = "package data.scripts;\npublic class X { public void r() { } }"

    def _shadowed(self, entry: str) -> bool:
        with resolved_temp_dir() as root:
            _mod(root, {"data/scripts/X.java": self.SCRIPT}, ', "jars": ["jars/a.jar"]')
            (root / "jars").mkdir()
            with zipfile.ZipFile(root / "jars/a.jar", "w") as jar:
                info = zipfile.ZipInfo("x")
                info.filename = entry
                jar.writestr(info, build_class_file("data/scripts/X"))
            return any(f.id == "loose-script-shadowed-by-jar" for f in scan_mod(root).findings)

    def test_only_a_class_java_finds_stands_for_a_loose_script(self) -> None:
        places = ("data/scripts/X.class", "data\\scripts\\X.class", "bin/data/scripts/X.class")
        self.assertEqual([self._shadowed(entry) for entry in places], [True, False, False])


    def test_an_entry_without_the_utf8_flag_is_named_as_java_names_it(self) -> None:
        with resolved_temp_dir() as root:
            jar = root / "a.jar"
            with zipfile.ZipFile(jar, "w") as archive:
                archive.writestr("data/\u00c4.class", build_class_file("data/\u00c4"))
            raw = bytearray(jar.read_bytes())
            raw[raw.find(b"PK\x03\x04") + 7] &= 0xF7
            raw[raw.find(b"PK\x01\x02") + 9] &= 0xF7
            jar.write_bytes(raw)
            self.assertEqual([name for _jar, name, _data in iter_class_files_in_jars([jar])], ["data/\u00c4.class"])


class RowsTheGameKeepsTests(unittest.TestCase):
    def test_only_a_row_that_starts_with_a_hash_is_dropped(self) -> None:
        weapon = {"data/weapons/w.wpn": '{"id": "tm_w", "specClass": "projectile"}'}
        seen = [bool(_found({**weapon, "data/weapons/weapon_data.csv": f"name,id,tier\n{start},tm_w,0\n"}, "local-weapon-spec-unregistered"))
                for start in ('"#1 Gun"', " #1 Gun", "#1 Gun")]
        self.assertEqual(seen, [False, False, True])

    def test_a_dropped_wing_row_is_not_judged(self) -> None:
        def roles(start: str) -> int:
            table = f"name,id,variant,tags,role desc,role,num\n{start},tm_wing,v,,x,BOGUS,3\n"
            return len([f for f in _all({"data/hulls/wing_data.csv": table}) if "tm_wing" in str(f.evidence) and "role" in f.id])
        self.assertEqual((roles("#Old"), roles("Old") > 0), (0, True))

    def test_a_condition_counts_where_a_loaded_table_has_it(self) -> None:
        script = {"data/scripts/A.java": 'package data.scripts;\npublic class A { void x(MarketAPI m) { m.addCondition("aquaculture"); } }'}
        table, found = "data/campaign/market_conditions.csv", "legacy-market-condition"
        self.assertEqual([len(_found({**script, table: f"name,id\n{row}aquaculture\n"}, found)) for row in ("Aq,", "#Aq,")], [0, 1])
        with resolved_temp_dir() as root:
            _mod(root / "mods/dep", {table: "name,id\nAq,aquaculture\n"})
            _write(root / "mods/dep/mod_info.json", (INFO % "").replace('"tm"', '"dep"'))
            self.assertEqual(_found(script, found, ', "dependencies": [{"id": "dep"}]', provider_roots=[root / "mods"]), [])


def _all(files: dict[str, str], info: str = "") -> list[Finding]:
    with resolved_temp_dir() as root:
        _mod(root, files, info)
        return scan_mod(root).findings


class WrongValuesTests(unittest.TestCase):
    def test_a_dependency_value_that_is_no_list_is_reported(self) -> None:
        found = [f.evidence for f in _all({}, ', "dependencies": 7') if f.id == "invalid-mod-info"]
        self.assertEqual(found, [["not-a-list:dependencies"]])

    def test_a_number_where_a_list_belongs_does_not_end_the_scan(self) -> None:
        cases = {
            "data/characters/skills/s.skill": '{"id": "s", "effectGroups": 7}',
            "data/characters/skills/t.skill": '{"id": "t", "effectGroups": [{"effects": 7}]}',
            "data/config/exerelin/customStarts.json": '{"starts": 7}',
            "data/weapons/w.wpn": '{"id": ["w"], "specClass": "projectile", "projectileSpecId": "p"}',
            "data/weapons/proj/p.proj": '{"id": ["p"]}',
            "data/world/factions/f.faction": '{"id": "f", "knownShips": {"tags": 7}}',
            "data/world/factions/factions.csv": "faction\ndata/world/factions/f.faction\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertIsInstance(_all({name: text, "data/world/factions/factions.csv": cases["data/world/factions/factions.csv"]}), list)
        self.assertIsInstance(_all({}, ', "replace": 7'), list)

    def test_nor_beside_the_games_own_files(self) -> None:
        with resolved_temp_dir() as root:
            core = stub_core(root / "starsector-core")
            _write(core / "data/weapons/weapon_data.csv", "name,id\nLaser,laser\n")
            _mod(root / "mod", {
                "data/weapons/weapon_data.csv": "name,id\nGun,gun\n",
                "data/weapons/gun.wpn": '{"id": "gun", "specClass": "projectile", "projectileSpecId": "p"}',
                "data/weapons/proj/p.proj": '{"id": ["p"]}',
                "data/world/factions/factions.csv": "faction\ndata/world/factions/f.faction\n",
                "data/world/factions/f.faction": '{"id": "f", "knownShips": {"tags": 7}}'})
            self.assertIn("weapon-projectile-undefined", {f.id for f in scan_mod(root / "mod", vanilla_core=core).findings})

    def test_a_cell_too_long_to_read_does_not_end_the_scan(self) -> None:
        big = "x" * 140_000
        _all({"data/campaign/rules.csv": f"id,trigger,conditions,script,text,options,notes\nr,T,,,{big},,\n",
              "data/hullmods/hull_mods.csv": f"name,id,script\nA,tm_h,{big}\n"})
        with resolved_temp_dir() as root:
            _write(root / "data/hullmods/hull_mods.csv", f"name,id,script\nA,tm_h,data.A\nB,tm_b,{big}\n")
            self.assertEqual(_mod_declared_script_rows(root), {"A": "data/hullmods/hull_mods.csv id=tm_h"})


class TwoFieldsInOneStatementTests(unittest.TestCase):
    def test_a_statement_over_lines_and_a_bracket_in_a_value(self) -> None:
        statements = ("private float t,\n  u;", "private char t = '(', u = 1;", 'private String t = "a, b(", u = "x";')
        self.assertEqual([[name for _kind, name, _text in _source_fields(one)] for one in statements], [["t", "u"]] * 3)

    def test_fields_that_are_only_read_are_constants_also_two_in_a_statement(self) -> None:
        text = COMBAT + "public class H extends BaseHullMod {\nprivate float t = 1f, u = 2f;\npublic void advanceInCombat(ShipAPI s, float a) { float z = t + u; }\n}"
        self.assertEqual(_found({H: text}, "hullmod-instance-state"), [])

    def test_an_array_written_after_the_name_is_a_field_too(self) -> None:
        self.assertEqual([name for _kind, name, _text in _source_fields("private float t[], u;")], ["t", "u"])

    def test_a_local_of_the_same_name_does_not_write_the_field(self) -> None:
        # The Maelstrom pack's LuddEnhance_ShieldBlock: `private String id, ERROR="..."` and `String id = "LE_CHARGES";` in a method.
        method = "public void advanceInCombat(ShipAPI s, float a) { %s }"
        fields = COMBAT + 'public class H extends BaseHullMod {\nprivate String id, ERROR="x";\n' + method + "\n}"
        self.assertEqual(_found({H: fields % 'String id = "LE";'}, "hullmod-instance-state"), [])
        self.assertEqual([f.evidence for f in _found({H: fields % 'if (a > 1) id = "b"; else id = "c";'}, "hullmod-instance-state")], [["field:id"]])

    def test_an_empty_line_an_annotation_and_a_semicolon_in_a_string(self) -> None:
        for declared in ("private float t,\n\n // note\n u;", "@Deprecated private float t, u;", 'private String n = "a,b;c"; \nprivate float t, u;'):
            with self.subTest(declared):
                text = COMBAT + f"public class H extends BaseHullMod {{\n{declared}\npublic void advanceInCombat(ShipAPI s, float a) {{ t += a; u += a; }}\n}}"
                self.assertEqual([f.evidence for f in _found({H: text}, "hullmod-instance-state")], [["field:t", "field:u"]])

    def test_a_brace_in_a_string_hides_no_field(self) -> None:
        for said in ('"{"', "'{'", '"}"'):
            with self.subTest(said):
                text = COMBAT + f"public class H extends BaseHullMod {{\npublic void q() {{\nlog({said});\n}}\nprivate float t;\npublic void advanceInCombat(ShipAPI s, float a) {{\nt += a;\n}}\n}}"
                self.assertEqual([f.evidence for f in _found({H: text}, "hullmod-instance-state")], [["field:t"]])

    def test_only_the_field_whose_value_is_a_call_is_left_out(self) -> None:
        text = COMBAT + "public class H extends BaseHullMod {\nprivate float t = f(1), u;\npublic void advanceInCombat(ShipAPI s, float a) { t += a; u += a; }\n}"
        self.assertEqual([f.evidence for f in _found({H: text}, "hullmod-instance-state")], [["field:u"]])

    def test_each_field_is_named(self) -> None:
        text = COMBAT + ("public class H extends BaseHullMod {\nprivate float t, u = 0f;\nprivate java.util.Map<String, Float> kept = new java.util.HashMap<String, Float>();\n"
                         "public void advanceInCombat(ShipAPI s, float a) { t += a; u += a; }\n}")
        found, = _found({H: text}, "hullmod-instance-state")
        self.assertEqual([line for line in found.evidence if line.startswith("field:")], ["field:t", "field:u"])


if __name__ == "__main__":
    unittest.main()

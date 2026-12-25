from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod


class RevivalLessonsScannerTests(unittest.TestCase):
    def test_csv_spill_is_not_treated_as_structurally_valid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            (data / "descriptions.csv").write_text(
                "id,type,text1\nship,SHIP,expected,spilled\n",
                encoding="utf-8",
            )
            finding = next(item for item in scan_mod(root).findings if item.id == "csv-row-extra-columns")
            self.assertEqual(finding.classification, "MANUAL")
            self.assertEqual(finding.file, "data/descriptions.csv")
            self.assertEqual(finding.evidence[:3], ["line:2", "header-columns:3", "row-columns:4"])

    def test_a_bare_quote_pair_rc8_reads_whole_is_not_a_spilled_row(self) -> None:
        # New Galactic Order's descriptions.csv (2026-10-26); RC8-39: the live quote probe loaded these rows whole.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data" / "strings").mkdir(parents=True)
            (root / "data" / "strings" / "descriptions.csv").write_bytes((
                'id,type,text1,text2,text3,notes\r\n'
                'bfq_spill,SHIP,"One. The Vidar is the "little" brother, of the Donar. End one.",,,\r\n'
                'real_spill,SHIP,a,b,c,d,e\r\n').encode("utf-8"))
            findings = scan_mod(root).findings
            bare = [item for item in findings if item.id == "csv-field-bare-quote"]
            spilled = [item for item in findings if item.id == "csv-row-extra-columns"]
        self.assertEqual([item.evidence for item in bare], [["line:2", "id:bfq_spill"]])
        self.assertEqual([item.evidence[0] for item in spilled], ["line:3"])
        self.assertEqual(spilled[0].classification, "MANUAL")

    def test_a_space_before_an_opening_quote_is_no_finding(self) -> None:
        # RC8-62 (b): the game drops the space and reads `, "a, b"` as `a, b`; only Python's reader splits it.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data" / "strings").mkdir(parents=True)
            (root / "data" / "strings" / "descriptions.csv").write_text(
                'id,type,text1,notes\nspaced,SHIP, "One, two.",\nbare,SHIP,"The "little" one, here.",\nreal_spill,SHIP, "a, b",c,d\n',
                encoding="utf-8")
            found = [(item.id, item.evidence[0]) for item in scan_mod(root).findings if item.id.startswith("csv-")]
        self.assertEqual(found, [("csv-field-bare-quote", "line:3"), ("csv-row-extra-columns", "line:4")])

    def test_rc8_csv_widths_toggle_on_bare_quotes_and_keep_doubled_ones(self) -> None:
        from bridgeforge.scan.scan_content import _game_csv_records

        records = _game_csv_records('id,a,b\nx,"say "hi", ok",z\ny,"say ""hi"", ok",z\nz,"multi\nline",q\n')
        self.assertEqual({start: (r.cells[0], len(r.cells), r.end_line, r.closed) for start, r in records.items()},
                         {1: ("id", 3, 1, True), 2: ("x", 3, 2, True), 3: ("y", 3, 3, True), 4: ("z", 3, 5, True)})

    def test_a_row_is_judged_by_itself_and_only_a_harmless_space_is_silent(self) -> None:
        # Review of 99.3 (2026-12-24): rows were judged by id, so an earlier row with the same id hid a spilled one.
        header = "id,type,text1,notes\n"
        cases = {
            "same id": ('foo,SHIP,"ok",n\nfoo,WEAPON,One, two, three,n\n', ["csv-row-extra-columns"]),
            "blank id": (',,ok,\n,SHIP,One, two, three,n\n', ["csv-row-extra-columns"]),
            "id inside a text": ('a,SHIP,"x\nfoo,y",n\nfoo,SHIP,One, two, three,n\n', ["csv-row-extra-columns"]),
            "quote never closed": ('foo,SHIP, "One, two, three,n\nbar,SHIP,ok,n\n', ["csv-field-bare-quote"]),
            "quote closed by a later row": ('foo,SHIP, "One, two, three,n\nbar,SHIP,"ok",n\nbaz,SHIP,"ok",n\n', ["csv-field-bare-quote"]),
            "space and a bare quote pair": ('foo,SHIP, "One, two, the "little" one",n\n', ["csv-field-bare-quote"]),
            "space, same id twice": ('foo,SHIP,ok,n\nfoo,WEAPON, "One, two",n\n', []),
            "space, text over two lines": ('foo,SHIP, "One, two, three\nfour, five",n\n', []),
        }
        for name, (rows, expected) in cases.items():
            for ending in ("\n", "\r\n"):
                with self.subTest(name, ending=ending), tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "data" / "strings" / "descriptions.csv"
                    path.parent.mkdir(parents=True)
                    path.write_bytes((header + rows).replace("\n", ending).encode("utf-8"))
                    found = [item.id for item in scan_mod(Path(directory)).findings if item.id.startswith(("csv-field", "csv-row", "invalid"))]
                    self.assertEqual(found, expected)

    def test_a_comment_row_with_commas_is_not_a_spilled_row(self) -> None:
        # Magellan Protectorate's indEvo/printing_whitelist.csv (2026-09-30): a "# ..." note line containing commas.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data" / "config").mkdir(parents=True)
            (root / "data" / "config" / "printing_whitelist.csv").write_text(
                'id\n# "This is hard to get working, and lorewise, allows duplication."\nsome_ship\n', encoding="utf-8")
            hits = [item for item in scan_mod(root).findings if item.id == "csv-row-extra-columns"]
        self.assertEqual(hits, [])

    def test_local_weapon_spec_missing_from_local_registry_is_review(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            weapons = root / "data" / "weapons"
            weapons.mkdir(parents=True)
            (weapons / "weapon_data.csv").write_text(
                "name,id\nRegistered,fixture_registered\n",
                encoding="utf-8",
            )
            (weapons / "fixture_registered.wpn").write_text("{}", encoding="utf-8")
            (weapons / "fixture_orphan.wpn").write_text("{}", encoding="utf-8")

            result = scan_mod(root)
            findings = [item for item in result.findings if item.id == "local-weapon-spec-unregistered"]
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].classification, "REVIEW")
            self.assertEqual(findings[0].file, "data/weapons/fixture_orphan.wpn")
            self.assertEqual(
                result.migration_context["content_graph"]["locally_registered_weapons"],
                ["fixture_registered"],
            )

    def test_variant_id_in_weapon_slot_is_manual(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            variants = root / "data" / "variants"
            variants.mkdir(parents=True)
            (variants / "fixture_child.variant").write_text("{}", encoding="utf-8")
            (variants / "fixture_parent.variant").write_text(
                '{"weaponGroups":[{"weapons":{"MODULE1":"fixture_child"}}],'
                '"modules":[{"MODULE2":"fixture_child"}]}',
                encoding="utf-8",
            )

            result = scan_mod(root)
            findings = [item for item in result.findings if item.id == "variant-id-in-weapon-slot"]
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].classification, "MANUAL")
            self.assertEqual(
                findings[0].evidence,
                ["group:0", "slot:MODULE1", "variant:fixture_child"],
            )

    def test_known_target_interface_expansions_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "src"
            sources.mkdir()
            (sources / "OldOnHit.java").write_text(
                "class OldOnHit implements OnHitEffectPlugin { "
                "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, "
                "boolean shield, CombatEngineAPI engine) {} }",
                encoding="utf-8",
            )
            (sources / "OldAutofire.java").write_text(
                "class OldAutofire implements AutofireAIPlugin {}",
                encoding="utf-8",
            )
            (sources / "OldSystem.java").write_text(
                "class OldSystem implements ShipSystemStatsScript { "
                "public float getRegenOverride(ShipAPI ship) { return -1f; } }",
                encoding="utf-8",
            )
            (sources / "OldHullMod.java").write_text(
                "class OldHullMod implements HullModEffect {}",
                encoding="utf-8",
            )

            missing = {
                tuple(item.evidence)
                for item in scan_mod(root).findings
                if item.id == "target-interface-method-missing"
            }
            self.assertIn(
                ("OnHitEffectPlugin", "void onHit(..., ApplyDamageResultAPI, CombatEngineAPI)"),
                missing,
            )
            self.assertIn(("AutofireAIPlugin", "MissileAPI getTargetMissile()"), missing)
            self.assertIn(("ShipSystemStatsScript", "float getActiveOverride(ShipAPI)"), missing)
            self.assertNotIn(("ShipSystemStatsScript", "float getRegenOverride(ShipAPI)"), missing)
            self.assertIn(("HullModEffect", "boolean showInRefitScreenModPickerFor(ShipAPI)"), missing)
            self.assertIn(("HullModEffect", "boolean isSModEffectAPenalty()"), missing)

    def test_current_on_hit_signature_satisfies_target_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "src"
            sources.mkdir()
            (sources / "CurrentOnHit.java").write_text(
                "class CurrentOnHit implements OnHitEffectPlugin { "
                "public void onHit(DamagingProjectileAPI p, CombatEntityAPI t, Vector2f v, "
                "boolean shield, ApplyDamageResultAPI result, CombatEngineAPI engine) {} }",
                encoding="utf-8",
            )
            missing = [
                item
                for item in scan_mod(root).findings
                if item.id == "target-interface-method-missing"
                and item.evidence[0] == "OnHitEffectPlugin"
            ]
            self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()

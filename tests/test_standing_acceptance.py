"""ROADMAP-3 98.23 (l): revive applies the owner's standing slot-rule acceptance by itself.

RC9 keeps and fires a weapon larger than its slot (RC8-56) or of the wrong type (RC8-57), and keeps wings beyond the bays,
launching as many as there are bays (RC8-58). The owner ruled "Keep as authored" for all three (99.1), so
`variant-weapon-slot-mismatch` and `variant-wings-exceed-bays` are no longer questions: revive records them as accepted as
authored, with the rule and the evidence, and never trims them. `variant-weapon-slot-missing` (a Fatal, RC8-17) is still
fixed when approved and asked about when not. On 2026-12-17 the owner added `csv-missing-design-type-column` (RC8-62 c);
`csv-row-extra-columns` joined for its SAFE padding only on 2026-12-17 (100.8): spilled (MANUAL) rows load into the wrong columns.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from bridgeforge.automation import tier_for
from bridgeforge.revive import next_action, revive
from bridgeforge.escalation.escalation import verify
from bridgeforge.standing_acceptance import acceptance_for, accepted_records, accepts, blocks_when_new, standing_acceptances
from tests.support import resolved_temp_dir, stub_core, write_text as _write
from tests.test_rc8_variant_and_asset_checks import (
    SHIP_DATA_HEADER,
    WEAPON_DATA_HEADER,
    _basic_ship_json,
    _basic_variant,
    _ship_data_row,
    _weapon_data_row,
)

MISMATCH, WINGS, MISSING = "variant-weapon-slot-mismatch", "variant-wings-exceed-bays", "variant-weapon-slot-missing"
# The fixture's ship_data.csv and weapon_data.csv have no tech/manufacturer column, so each also carries one of these.
LIBRARY = "undeclared-library-dependency"
DESIGN, EXTRA = "csv-missing-design-type-column", "csv-row-extra-columns"
VARIANT = "data/variants/demo_variant.variant"
BEHAVIOUR = Path(__file__).resolve().parent.parent / "docs" / "RC8_BEHAVIOUR.md"


def _json(path: Path, data: object) -> None:
    _write(path, json.dumps(data))


def _workspace(root: Path, *, slot_missing: bool = False) -> Path:
    """A mod whose one variant has a weapon too large for its slot, a missile in a ballistic slot and three wings on a
    one-bay hull; with `slot_missing`, also a weapon in a slot the hull lacks."""
    workspace = root / "In operation" / "SlotMod"
    working = workspace / "working"
    _json(working / "mod_info.json", {"id": "slotmod", "name": "Slot Mod", "version": "1", "gameVersion": "0.98a-RC8"})
    _write(working / "data" / "hulls" / "ship_data.csv", SHIP_DATA_HEADER + _ship_data_row("demo_hull", 100, 1))
    _write(working / "data" / "weapons" / "weapon_data.csv",
           WEAPON_DATA_HEADER + _weapon_data_row("big_gun", "5") + _weapon_data_row("small_gun", "5")
           + _weapon_data_row("rocket", "5", "MISSILE"))
    _json(working / "data" / "weapons" / "big_gun.wpn", {"id": "big_gun", "type": "BALLISTIC", "size": "LARGE"})
    _json(working / "data" / "weapons" / "small_gun.wpn", {"id": "small_gun", "type": "BALLISTIC", "size": "SMALL"})
    _json(working / "data" / "weapons" / "rocket.wpn", {"id": "rocket", "type": "MISSILE", "size": "SMALL"})
    slots = [{"id": f"WS{n}", "type": "BALLISTIC", "size": "SMALL"} for n in (1, 2, 3)]
    _json(working / "data" / "hulls" / "demo_hull.ship", _basic_ship_json("demo_hull", slots=slots))
    weapons = {"WS1": "big_gun", "WS2": "rocket", "WS3": "small_gun"}
    if slot_missing:
        weapons["WS 009"] = "small_gun"
    _json(working / VARIANT, _basic_variant("demo_hull", "demo_variant", wings=["wing_a", "wing_b", "wing_c"],
                                            weapon_groups=[{"weapons": weapons}]))
    return workspace


def _approve(workspace: Path, *fixers: str) -> None:
    _json(workspace.parent / "AUTOMATION_POLICY.json", {"approved_fixers": {f: "test approval" for f in fixers}})


class StandingAcceptanceTableTests(unittest.TestCase):
    def test_slot_rules_are_accepted_with_the_owners_words_and_evidence(self) -> None:
        for finding, rows in ((MISMATCH, {"RC8-56", "RC8-57"}), (WINGS, {"RC8-58"})):
            entry = acceptance_for(finding)
            self.assertIsNotNone(entry, finding)
            self.assertIn("Keep as authored", entry["owner_ruling"])
            self.assertTrue(rows <= set(entry["evidence"]), finding)
            self.assertEqual(entry["roadmap"], "99.1")

    def test_missing_design_type_column_is_accepted_on_rc8_62(self) -> None:
        # Owner 2026-12-17: the 99.3 ruling (2026-11-27) joins the table. RC9 loads the file and shows "Common" (RC8-62 c).
        entry = acceptance_for(DESIGN)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["evidence"], ["RC8-62"])
        self.assertEqual(entry["roadmap"], "99.3")
        self.assertIn("2026-12-17", entry["owner_ruling"])

    def test_extra_columns_covers_only_padding_a_spilled_row_loads_into_the_wrong_columns(self) -> None:
        # RC8-62 (a) proves only that trailing cells are ignored; a row with content past the header (MANUAL) has its
        # earlier cells shifted, so the id keeps tier `auto` and its entry covers only SAFE findings (100.8, 2026-12-17).
        self.assertEqual(acceptance_for(EXTRA)["classifications"], ["SAFE"])
        self.assertEqual(tier_for(EXTRA), "auto")

    def test_slot_missing_is_not_accepted_it_is_a_fatal(self) -> None:
        self.assertIsNone(acceptance_for(MISSING))
        self.assertEqual(tier_for(MISSING), "auto")

    def test_every_accepted_finding_is_tier_none_and_cites_a_proven_row(self) -> None:
        proven = set(re.findall(r"^\| (RC8-\d+) \|", BEHAVIOUR.read_text(encoding="utf-8"), re.M))
        self.assertTrue(standing_acceptances())
        for entry in standing_acceptances():
            # An entry for some classifications only leaves the rest of its id as work, so the id keeps its tier (100.8).
            self.assertEqual(tier_for(entry["finding"]), "auto" if entry.get("classifications") or entry.get("evidence_has") else "none", entry["finding"])
            self.assertTrue(entry["evidence"])
            self.assertEqual(set(entry["evidence"]) - proven, set(), f"{entry['id']} cites rows docs/RC8_BEHAVIOUR.md lacks")

    def test_a_library_is_accepted_only_when_every_use_seen_is_checked(self) -> None:
        # Owner 2026-12-30: "yes to all three", to "accept safely checked optional libraries for all mods" (104.72).
        def found(*lines: str) -> dict:
            return {"id": LIBRARY, "classification": "REVIEW", "evidence": ["library:Nexerelin", *lines]}

        self.assertTrue(accepts(found("guard:present", "jars/demo.jar")))
        self.assertFalse(accepts(found("jars/demo.jar")))
        self.assertFalse(accepts({"id": LIBRARY}))
        for line in ("required:throws-without", "jar-class-without-source:demo.Unseen", "probe-present-but-unguarded-use:src/Demo.java",
                     "unchecked-use:src/Demo.java", "guard-not-followed:src/Demo.java"):
            self.assertFalse(accepts(found("guard:present", line)), line)

    def test_a_guarded_library_is_not_asked_about_and_a_required_one_is(self) -> None:
        plugin = "package demo;\nimport exerelin.utilities.NexConfig;\npublic class %s {{ void a() {{ {} NexConfig.x(); }} }}\n"
        check = 'if (com.fs.starfarer.api.Global.getSettings().getModManager().isModEnabled("nexerelin"))'
        for name, body, asked in (("guarded elsewhere", "", 0), ("not guarded", None, 1)):
            with self.subTest(name), resolved_temp_dir() as root:
                working = root / "In operation" / "Lib" / "working"
                _json(working / "mod_info.json", {"id": "lib", "name": "Lib", "version": "1", "gameVersion": "0.98a-RC8"})
                _write(working / "src/demo/A.java", plugin.replace("%s", "A").format(""))
                if body is not None:
                    _write(working / "src/demo/B.java", plugin.replace("%s", "B").format(check + " { new A().a(); } " + check))  # the only way to A
                result = revive(working.parent, apply=False)
            self.assertEqual(len([p for p in result["packets"] if p["finding"] == LIBRARY]), asked)
            self.assertEqual([r["roadmap"] for r in result["standing_acceptances"] if r["finding"] == LIBRARY], [] if asked else ["104.72"])

    def test_records_group_findings_per_acceptance(self) -> None:
        findings = [{"id": MISMATCH, "file": VARIANT}, {"id": MISMATCH, "file": VARIANT}, {"id": WINGS, "file": VARIANT},
                    {"id": MISSING, "file": VARIANT}]
        records = {r["finding"]: r for r in accepted_records(findings)}
        self.assertEqual(sorted(records), [MISMATCH, WINGS])
        self.assertEqual(records[MISMATCH]["count"], 2)
        self.assertEqual(records[MISMATCH]["files"], [VARIANT])


class ReviveAppliesStandingAcceptanceTests(unittest.TestCase):
    def test_mismatch_and_extra_wings_raise_no_question_and_are_recorded(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _workspace(root)
            before = (workspace / "working" / VARIANT).read_bytes()
            result = revive(workspace, apply=True)
            after = (workspace / "working" / VARIANT).read_bytes()
            markdown = (workspace / "reports" / "revive" / "REVIVE.md").read_text(encoding="utf-8")
            stored = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
        self.assertEqual(after, before)  # kept as authored
        self.assertEqual([p for p in result["packets"] if p["finding"] in (MISMATCH, WINGS)], [])
        accepted = {r["finding"]: r for r in result["standing_acceptances"]}
        self.assertEqual(sorted(accepted), [DESIGN, MISMATCH, WINGS])
        self.assertEqual(accepted[MISMATCH]["count"], 2)  # the oversize gun and the missile in a ballistic slot
        self.assertIn("RC8-56", accepted[MISMATCH]["evidence"])
        self.assertEqual(stored["standing_acceptances"], result["standing_acceptances"])
        self.assertIn("Accepted as authored", markdown)
        self.assertIn("Keep as authored", markdown)
        self.assertIn("RC8-58", markdown)

    def test_a_left_over_fixer_approval_does_not_trim_them(self) -> None:
        # Test1's 2026-09-29 approvals were withdrawn (98.23 h); a queue that still carries one must not undo the ruling.
        with resolved_temp_dir() as root:
            workspace = _workspace(root)
            _approve(workspace, MISMATCH, WINGS)
            before = (workspace / "working" / VARIANT).read_bytes()
            result = revive(workspace, apply=True)
            after = (workspace / "working" / VARIANT).read_bytes()
        self.assertEqual(after, before)
        self.assertEqual([a for a in result["applied"] if a["finding"] in (MISMATCH, WINGS)], [])

    def test_slot_missing_is_still_asked_without_approval(self) -> None:
        with resolved_temp_dir() as root:
            result = revive(_workspace(root, slot_missing=True), apply=True)
        self.assertEqual([p["finding"] for p in result["packets"] if p["finding"].startswith("variant-")], [MISSING])
        self.assertIn("approve the fixer", next_action(next(p for p in result["packets"] if p["finding"] == MISSING), Path(".")))

    def test_slot_missing_is_still_fixed_when_approved_and_the_rest_kept(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _workspace(root, slot_missing=True)
            _approve(workspace, MISSING)
            result = revive(workspace, apply=True)
            data = json.loads((workspace / "working" / VARIANT).read_text(encoding="utf-8"))
        self.assertEqual([a["finding"] for a in result["applied"] if a["finding"].startswith("variant-")], [MISSING])
        self.assertEqual(data["weaponGroups"], [{"weapons": {"WS1": "big_gun", "WS2": "rocket", "WS3": "small_gun"}}])
        self.assertEqual(data["wings"], ["wing_a", "wing_b", "wing_c"])
        self.assertEqual(sorted(r["finding"] for r in result["standing_acceptances"]), [DESIGN, MISMATCH, WINGS])


class NewFindingTests(unittest.TestCase):
    """The ruling keeps the author's mismatches; one a fixer or an agent introduces is still new work (review of 6d030304)."""

    def test_a_standing_accepted_id_still_blocks_when_new(self) -> None:
        self.assertTrue(blocks_when_new(MISMATCH))
        self.assertTrue(blocks_when_new(WINGS))
        self.assertTrue(blocks_when_new(MISSING))
        self.assertTrue(blocks_when_new(DESIGN))
        self.assertFalse(blocks_when_new("variant-built-in-wings-exceed-bays"))  # tier none, not a ruling

    def _packet(self, *baseline: str) -> dict:
        return {"id": "p", "finding": MISSING, "file": VARIANT, "vanilla_core": None, "baseline_keys": list(baseline)}

    def test_an_agent_that_introduces_a_mismatch_fails_verify(self) -> None:
        # The slot-missing fixer refused; the agent moved a LARGE gun from the missing slot into a SMALL one.
        introduced = [{"id": MISMATCH, "file": VARIANT, "classification": "REVIEW", "evidence": ["variant:demo_variant"]}]
        with resolved_temp_dir() as root:
            result = verify(self._packet(f"{MISSING}|{VARIANT}"), root, scanned=introduced)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["new_findings"], [f"{MISMATCH}|{VARIANT}"])

    def test_the_authors_own_mismatch_does_not_fail_verify(self) -> None:
        authored = [{"id": MISMATCH, "file": VARIANT, "classification": "REVIEW", "evidence": ["variant:demo_variant"]}]
        with resolved_temp_dir() as root:
            result = verify(self._packet(f"{MISSING}|{VARIANT}", f"{MISMATCH}|{VARIANT}"), root, scanned=authored)
        self.assertEqual(result["status"], "PASS")

    def test_an_agent_that_drops_the_design_type_column_fails_verify(self) -> None:
        ship_data = "data/hulls/ship_data.csv"
        introduced = [{"id": DESIGN, "file": ship_data, "classification": "REVIEW", "evidence": ["columns:9"]}]
        with resolved_temp_dir() as root:
            result = verify(self._packet(f"{MISSING}|{VARIANT}"), root, scanned=introduced)
            authored = verify(self._packet(f"{MISSING}|{VARIANT}", f"{DESIGN}|{ship_data}"), root, scanned=introduced)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["new_findings"], [f"{DESIGN}|{ship_data}"])
        self.assertEqual(authored["status"], "PASS")


class ReportDraftTests(unittest.TestCase):
    def test_draft_lists_them_as_accepted_not_as_review_items(self) -> None:
        from bridgeforge.revival_report_draft import draft_revival_report

        with resolved_temp_dir() as root:
            workspace = _workspace(root)
            core = root / "core"
            stub_core(core)
            text = draft_revival_report(workspace / "working", core)["report_text"]
        review, _, accepted = text.partition("## Accepted as authored by standing rule (5)")
        self.assertIn(DESIGN, accepted)  # both CSVs of the fixture lack the tech/manufacturer column
        self.assertNotIn(DESIGN, review)
        self.assertNotIn(MISMATCH, review)
        self.assertNotIn(WINGS, review)
        self.assertIn(MISMATCH, accepted)
        self.assertIn("RC8-58", accepted)
        # The counts say what the list shows: the REVIEW items listed, and the standing ones apart.
        listed = review.split("## Review items (non-blocking)", 1)[1].split("\n## ", 1)[0].count("\n- [")
        self.assertIn(f"{listed} REVIEW item(s) noted below, 5 accepted by standing rule", review)
        self.assertIn(f"{listed} REVIEW item(s) below, 5 accepted by standing rule", review)


if __name__ == "__main__":
    unittest.main()
